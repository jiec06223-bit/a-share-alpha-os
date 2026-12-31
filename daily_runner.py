"""
A-Share Alpha OS — Autonomous Daily Trader & Self-Evolution CLI Runner
Called by the 3 scheduled Antigravity automations (09:40 / 14:35 / 15:20 Mon-Fri CST)
or manually from the terminal. All state persists under E:\\A-Share-Alpha-OS\\evolution\\.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Ensure UTF-8 stdout on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

import alpha_engine as ae
import market_data as md
import sim_broker as sb
import state_store as ss


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _check_market_open(force: bool = False) -> Dict[str, Any]:
    """Compare live sh000001 quote timestamp date against today's CST date."""
    today_ymd = dt.datetime.now().strftime("%Y%m%d")
    today_iso = dt.datetime.now().strftime("%Y-%m-%d")
    quotes = md.fetch_tencent_quotes(["sh000001", "sh000300", "sz399006", "sh000852"])
    sh = quotes.get("sh000001", {})
    hs = quotes.get("sh000300", {})
    q_ts = str(sh.get("timestamp", ""))
    q_ymd = q_ts[:8] if len(q_ts) >= 8 else ""
    is_open = (q_ymd == today_ymd)
    if not force and not is_open:
        return {
            "open": False,
            "today": today_iso,
            "quote_date": f"{q_ymd[:4]}-{q_ymd[4:6]}-{q_ymd[6:8]}" if len(q_ymd) == 8 else q_ymd,
            "quotes": quotes,
            "hs300_price": float(hs.get("price", 0.0)),
        }
    return {
        "open": True,
        "today": today_iso,
        "quote_date": f"{q_ymd[:4]}-{q_ymd[4:6]}-{q_ymd[6:8]}" if len(q_ymd) == 8 else today_iso,
        "quotes": quotes,
        "hs300_price": float(hs.get("price", 0.0)),
    }


def _enrich_positions(portfolio: Dict[str, Any], strat: Dict[str, Any], today_str: str) -> List[Dict[str, Any]]:
    positions = portfolio.get("positions", [])
    if not positions:
        return []
    syms = list({p["symbol"] for p in positions})
    quotes = md.fetch_tencent_quotes(syms)
    trail_trig = float(strat.get("trailing_trigger_pct", 6.0)) / 100.0
    trail_dd = float(strat.get("trailing_dd_pct", 3.5)) / 100.0
    be_trig = float(strat.get("breakeven_trigger_pct", 4.5) or 0.0) / 100.0
    max_hold = int(strat.get("max_hold_days", 10))
    changed = False

    out = []
    for pos in positions:
        q = quotes.get(pos["symbol"], {})
        cur_p = float(q.get("price") or pos.get("avg_cost") or 0)
        avg_cost = float(pos.get("avg_cost") or cur_p or 1)
        shares = int(pos.get("shares", 0))
        sellable = sb.get_sellable_shares(pos, today_str)
        hi_p = float(q.get("high") or cur_p)
        peak = max(float(pos.get("peak_price", cur_p)), cur_p, hi_p)
        if peak > float(pos.get("peak_price", 0)):
            pos["peak_price"] = round(peak, 3)
            changed = True

        pnl_pct = round((cur_p - avg_cost) / max(0.01, avg_cost) * 100.0, 2)
        pnl_yuan = round((cur_p - avg_cost) * shares, 2)
        try:
            d0 = dt.datetime.strptime(pos["buy_date"][:10], "%Y-%m-%d")
            d1 = dt.datetime.strptime(today_str, "%Y-%m-%d")
            hold_days = max(0, (d1 - d0).days)
        except Exception:
            hold_days = 0

        stop_p = float(pos.get("stop_loss", avg_cost * 0.95))
        tgt_p = float(pos.get("target_price", avg_cost * 1.14))

        # Breakeven stop protection: once peak >= avg_cost*(1+be_trig), ratchet stop to cost+0.3%
        breakeven_armed = bool(pos.get("breakeven_armed", False))
        if be_trig > 0 and peak >= avg_cost * (1.0 + be_trig):
            be_line = round(avg_cost * 1.003, 2)
            if be_line > stop_p:
                stop_p = be_line
                pos["stop_loss"] = be_line
                pos["breakeven_armed"] = True
                breakeven_armed = True
                changed = True

        trail_active = peak >= avg_cost * (1.0 + trail_trig)
        trail_line = round(peak * (1.0 - trail_dd), 2) if trail_active else 0.0
        limit_down_locked = sb.is_quote_limit_down_locked(q)

        signals = []
        if sellable <= 0:
            signals.append("T+1锁定(今日不可卖)")
        elif limit_down_locked:
            signals.append("⛔ 跌停封死(当前无法成交)")
        else:
            if cur_p <= stop_p:
                signals.append(f"🛡️ 触发保本止损 ({stop_p})" if breakeven_armed else f"🚨 触发刚性止损 ({stop_p})")
            if trail_active and cur_p <= trail_line:
                signals.append(f"💰 触发移动止盈 (高点{peak:.2f}回撤至{trail_line:.2f})")
            if cur_p >= tgt_p:
                signals.append(f"🎯 触及目标止盈 ({tgt_p})")
            if hold_days >= max_hold:
                signals.append(f"⏰ 达到最大持股周期 ({hold_days}/{max_hold}天)")

        cond_orders = sb.build_conditional_orders(
            symbol=pos["symbol"],
            code=pos["code"],
            name=pos["name"],
            entry_or_cost=avg_cost,
            current_price=cur_p,
            stop_loss=stop_p,
            target_price=tgt_p,
            peak_price=peak,
            breakeven_trig_pct=float(strat.get("breakeven_trigger_pct", 4.0) or 4.0),
            trailing_trig_pct=float(strat.get("trailing_trigger_pct", 6.5) or 6.5),
            trailing_dd_pct=float(strat.get("trailing_dd_pct", 3.0) or 3.0),
            shares=shares,
            sellable_shares=sellable,
        )

        out.append({
            **pos,
            "current_price": cur_p,
            "day_change_pct": float(q.get("change_pct", 0.0)),
            "market_value": round(cur_p * shares, 2),
            "sellable_shares": sellable,
            "pnl_pct": pnl_pct,
            "pnl_yuan": pnl_yuan,
            "hold_days": hold_days,
            "peak_price": round(peak, 3),
            "breakeven_armed": breakeven_armed,
            "trailing_active": trail_active,
            "trailing_line": trail_line,
            "limit_down_locked": limit_down_locked,
            "conditional_orders": cond_orders,
            "live_quote": q,
            "signals": signals or ["正常持有"],
        })
    if changed:
        sb.save_portfolio(portfolio)
    return out


def _score_live_candidates(strat: Dict[str, Any], portfolio: Dict[str, Any], macro: Dict[str, Any], sectors: Dict[str, Any], breadth: Dict[str, Any], gate: Dict[str, Any]) -> List[Dict[str, Any]]:
    weights = strat.get("weights") or ss.load_state().get("weights", {})
    max_single_pct = float(strat.get("single_pos_pct", 35.0))
    stop_pct = float(strat.get("stop_loss_pct", 5.0)) / 100.0
    tp_pct = float(strat.get("take_profit_pct", 14.0)) / 100.0
    cash = float(portfolio.get("cash", 0.0))

    # Approximate total equity from cash + position cost/mark
    pos_val = sum(float(p.get("avg_cost", 0)) * int(p.get("shares", 0)) for p in portfolio.get("positions", []))
    equity = max(1000.0, cash + pos_val)
    single_budget = min(cash, equity * (max_single_pct / 100.0))
    held_syms = {p["symbol"] for p in portfolio.get("positions", [])}

    seen = set()
    cands: List[str] = []

    def _add(sym: str, name: str = ""):
        if not sym or sym in seen or sym in held_syms:
            return
        # STRICT MAIN-BOARD ONLY (sh60xxxx / sz00xxxx) — blocks 300 ChiNext, 688 STAR, BSE, ST!
        if md.is_tradable_main_board(sym, name):
            seen.add(sym)
            cands.append(sym)

    for x in sectors.get("stock_inflows", [])[:12]:
        _add(x.get("symbol", ""), x.get("name", ""))
    for s in sectors.get("industries", [])[:6] + sectors.get("concepts", [])[:5]:
        lzg = s.get("leader") or {}
        _add(lzg.get("symbol", ""), lzg.get("name", ""))
    for x in breadth.get("turnover_leaders", [])[:6]:
        _add(x.get("symbol", ""), x.get("name", ""))

    # When strategy uses low_vol_steady / regime_dual_alpha, ALSO inject liquid institutional low-vol core pool
    # so live screening aligns 1:1 with the empirically validated +13.5% / 60% WR / PF 2.22 alpha!
    entry_mode = str(strat.get("entry_mode", ""))
    if entry_mode in ("low_vol_steady", "regime_dual_alpha", "dual_pod_doubler") or float(strat.get("max_atr_pct", 99.0) or 99.0) <= 4.5:
        low_vol_core = [
            ("sh600900", "长江电力"), ("sh601985", "中国核电"), ("sz003816", "中国广核"),
            ("sh600406", "国电南瑞"), ("sz002028", "思源电气"), ("sh601088", "中国神华"),
            ("sh601225", "陕西煤业"), ("sh600938", "中国海油"), ("sh601857", "中国石油"),
            ("sh600036", "招商银行"), ("sh601166", "兴业银行"), ("sh601318", "中国平安"),
            ("sh600941", "中国移动"), ("sh600050", "中国联通"), ("sz000538", "云南白药"),
            ("sh600887", "伊利股份"), ("sz000333", "美的集团"), ("sz000651", "格力电器"),
            ("sh600690", "海尔智家"), ("sh601766", "中国中车"), ("sh601919", "中远海控"),
            ("sh600547", "山东黄金"), ("sh601899", "紫金矿业"), ("sz002463", "沪电股份"),
            ("sz002371", "北方华创"), ("sh601138", "工业富联"), ("sz002594", "比亚迪"),
        ]
        for l_sym, l_name in low_vol_core:
            _add(l_sym, l_name)

    cands = cands[:30]

    # Compute HS300 20-day return for live relative strength (RS vs HS300)
    hs_20d_pct = 0.0
    try:
        hs_kl = md.fetch_kline("sh000300", 25)
        if len(hs_kl) >= 21 and hs_kl[-21]["close"] > 0:
            hs_20d_pct = round((hs_kl[-1]["close"] / hs_kl[-21]["close"] - 1.0) * 100.0, 2)
    except Exception:
        pass

    # Weak-regime position scaling (matches active_strategy.json bear_pos_scale)
    bear_scale = float(strat.get("bear_pos_scale", 1.0) or 1.0)
    eff_single_pct = max_single_pct * (bear_scale if not macro.get("above_ma20", True) else 1.0)
    single_budget = min(cash, equity * (eff_single_pct / 100.0))

    def _eval(sym: str):
        try:
            b = md.get_stock_bundle(sym)
            sc = ae.score_stock(
                b, macro, sectors, weights, gate,
                {"capital_wan": equity / 10000.0, "max_risk_per_trade_pct": 2.5, "single_pos_cap_pct": eff_single_pct},
            )
            q = sc["quote"]
            t = sc["technicals"]
            ev = b.get("events") or {}
            kl = b.get("kline") or []
            p_cur = float(q["price"])
            if p_cur <= 0:
                return None
            # Check MA20 rising slope (current MA20 vs 5 trading days ago)
            ma20_rising = False
            if len(kl) >= 25:
                closes = [bar["close"] for bar in kl]
                m20_now = sum(closes[-20:]) / 20.0
                m20_prev = sum(closes[-25:-5]) / 20.0
                ma20_rising = m20_now > m20_prev * 1.001
            one_lot = p_cur * 100.0 + 5.0
            affordable_lots = int(single_budget // (p_cur * 100.0 + 1.0)) if single_budget >= one_lot else 0
            rs_vs_hs300 = round(float(t["pct_20d"]) - hs_20d_pct, 2)
            import backtest_evolve as be
            m5_prof = b.get("intraday_m5") or {}
            ind_tag = be.INDUSTRY_MAP.get(sc["symbol"], "")
            if not ind_tag and sc["matched_sectors"]:
                ind_tag = sc["matched_sectors"][0].split("(")[0]
            ts_d = b.get("tushare") or {}
            ts_b = ts_d.get("daily_basic") or {}
            ts_q = ts_d.get("quality") or {}
            ts_f = ts_d.get("forecast") or {}
            ts_l = ts_d.get("lhb_inst") or {}
            return {
                "symbol": sc["symbol"],
                "code": sc["code"],
                "name": sc["name"],
                "industry": ind_tag or "其他主板",
                "price": p_cur,
                "vwap": q.get("vwap", 0.0),
                "vwap_gap_pct": q.get("vwap_gap_pct", 0.0),
                "above_vwap": bool(q.get("above_vwap", True)),
                "pm_slope_pct": m5_prof.get("pm_slope_pct", 0.0),
                "intraday_trap": bool(m5_prof.get("intraday_trap", False)),
                "dv_ttm": ts_b.get("dv_ttm", 0.0),
                "roe": ts_q.get("roe"),
                "ocfps": ts_q.get("ocfps"),
                "forecast_type": ts_f.get("type", ""),
                "lhb_inst_net_wan": ts_l.get("inst_net_wan"),
                "upcoming_unlock_pct": max((float(u.get("float_ratio_pct") or 0) for u in (ts_d.get("upcoming_unlocks") or [])), default=0.0),
                "change_pct": q["change_pct"],
                "amount_yi": q["amount_yi"],
                "turnover_rate": q["turnover_rate"],
                "vol_ratio": float(q.get("vol_ratio") or 1.0),
                "alpha_score": sc["alpha_score"],
                "grade": sc["grade"],
                "bias5": t["bias5"],
                "atr_pct": t.get("atr_pct", 3.5),
                "above_ma20": bool(t.get("ma20", 0) > 0 and p_cur >= t["ma20"] * 0.99),
                "pct_20d": t["pct_20d"],
                "rs_vs_hs300_20d": rs_vs_hs300,
                "ma20_rising": ma20_rising,
                "above_ma60": bool(t.get("ma60", 0) <= 0 or p_cur >= t["ma60"] * 0.99),
                "rsi14": t["rsi14"],
                "upper_shadow_pct": t.get("upper_shadow_pct", 0.0),
                "vp_pattern": t["vp_pattern"],
                "swing_pattern": sc["swing_pattern"],
                "ecological_role": sc["ecological_role"],
                "mine_penalty": sc["mine_penalty"],
                "mines": [m["msg"] for m in sc["mines"][:3]],
                "event_alerts": [x.get("title", "")[:36] for x in (ev.get("critical_hits") or []) + (ev.get("high_risk_hits") or [])][:2],
                "bull_catalysts": [x.get("title", "")[:36] for x in (ev.get("bull_hits") or [])][:2],
                "affordable_lots": affordable_lots,
                "one_lot_cost": round(one_lot, 0),
                "suggested_stop": round(p_cur * (1.0 - stop_pct), 2),
                "suggested_target": round(p_cur * (1.0 + tp_pct), 2),
                "flow_note": (sc["factors"]["flow"]["notes"] or [""])[0],
            }
        except Exception:
            return None

    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(_eval, cands):
            if r:
                rows.append(r)

    rows.sort(key=lambda x: (1 if x["affordable_lots"] >= 1 else 0, x["alpha_score"]), reverse=True)
    return rows


def cmd_phase(phase: str, force: bool = False) -> None:
    mkt = _check_market_open(force=force)
    if not mkt["open"]:
        _print_json({
            "status": "MARKET_CLOSED_HOLIDAY",
            "phase": phase,
            "today": mkt["today"],
            "latest_quote_date": mkt["quote_date"],
            "message": f"今日 ({mkt['today']}) A股未开市（最新行情日期 {mkt['quote_date']}），跳过本次自动交易/进化。",
        })
        return

    today = mkt["today"]
    strat = sb.load_active_strategy()
    portfolio = sb.load_portfolio()
    gen_id = sb.get_active_gen_id()

    if phase == "morning_0940":
        pos_list = _enrich_positions(portfolio, strat, today)
        _print_json({
            "status": "OK",
            "phase": phase,
            "date": today,
            "active_gen": gen_id,
            "style_name": strat.get("style_name", ""),
            "cash": portfolio["cash"],
            "indices": {k: {"name": v["name"], "price": v["price"], "chg": v["change_pct"]} for k, v in mkt["quotes"].items()},
            "open_positions": pos_list,
            "active_prompt_path": sb.ACTIVE_PROMPT_PATH,
        })
        return

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        f_idx = ex.submit(md.get_indices_and_turnover)
        f_br = ex.submit(md.get_market_breadth)
        f_sec = ex.submit(md.get_sectors_and_flows)
        f_news = ex.submit(md.get_news_feed)
        idx_d, breadth, sectors, news = f_idx.result(), f_br.result(), f_sec.result(), f_news.result()

    macro = ae.analyze_macro_and_sentiment(idx_d, breadth, sectors, news)
    gate = ae.evaluate_market_gate(macro, idx_d, breadth, ss.compute_ledger_stats(ss.load_state()))
    pos_list = _enrich_positions(portfolio, strat, today)
    holdings_val = sum(p["market_value"] for p in pos_list)
    total_equity = round(float(portfolio["cash"]) + holdings_val, 2)

    if phase == "afternoon_1435":
        cands = _score_live_candidates(strat, portfolio, macro, sectors, breadth, gate)
        _print_json({
            "status": "OK",
            "phase": phase,
            "date": today,
            "active_gen": gen_id,
            "active_strategy": strat,
            "active_prompt_path": sb.ACTIVE_PROMPT_PATH,
            "portfolio": {
                "cash": portfolio["cash"],
                "holdings_val": round(holdings_val, 2),
                "total_equity": total_equity,
                "open_slots": max(0, int(strat.get("max_positions", 2)) - len(pos_list)),
                "open_positions": pos_list,
            },
            "market": {
                "regime": macro["regime_name"],
                "sentiment_temp": macro["sentiment_temp"],
                "phase": macro["phase_name"],
                "gate_light": gate["light"],
                "gate_label": gate["light_label"],
                "up_ratio": breadth["up_ratio"],
                "median_chg": breadth["median_chg"],
                "lu_non_st": breadth["limit_up_non_st"],
                "ld_non_st": breadth["limit_down_non_st"],
                "total_amount_yi": idx_d["total_amount_yi"],
                "projected_amount_yi": idx_d["projected_amount_yi"],
                "net_sector_flow_yi": macro["net_sector_flow_yi"],
                "indices": [{"name": x["name"], "price": x["price"], "chg": x["change_pct"]} for x in idx_d["indices"][:6]],
                "top_industries": sectors["industries"][:5],
                "top_concepts": sectors["concepts"][:5],
                "news_headlines": [n["text"][:80] for n in news["items"][:5]],
            },
            "top_candidates": cands[:8],
        })
        return

    if phase == "review_1520":
        # Collect live quotes for open positions + pending shadow candidates
        syms = set(p["symbol"] for p in portfolio.get("positions", []))
        for sw in portfolio.get("shadow_watch", []):
            if not sw.get("evaluated"):
                for c in sw.get("candidates", []):
                    syms.add(c["symbol"])
        live_q = md.fetch_tencent_quotes(list(syms)) if syms else {}
        hs_price = mkt["hs300_price"]

        # Evaluate skipped shadow decisions
        newly_eval = sb.evaluate_shadow_watch(live_q, hs_price, today)
        today_trades = [t for t in portfolio.get("trades", []) if t.get("date") == today]
        action_summary = (
            f"成交{len(today_trades)}笔" if today_trades
            else ("持仓观望" if pos_list else "空仓休息")
        )
        nav_res = sb.record_daily_nav(today, live_q, hs_price, action_summary)
        portfolio = nav_res["portfolio"]
        cands = _score_live_candidates(strat, portfolio, macro, sectors, breadth, gate)
        log = sb.load_evolution_log()

        _print_json({
            "status": "OK",
            "phase": phase,
            "date": today,
            "active_gen": gen_id,
            "active_strategy": strat,
            "active_prompt_path": sb.ACTIVE_PROMPT_PATH,
            "nav_point": nav_res["nav_point"],
            "portfolio_stats": portfolio["stats"],
            "open_positions": _enrich_positions(portfolio, strat, today),
            "today_trades": today_trades,
            "recent_closed_trades": [t for t in portfolio.get("trades", []) if t.get("side") == "SELL"][:10],
            "newly_evaluated_shadow": newly_eval,
            "market": {
                "regime": macro["regime_name"],
                "sentiment_temp": macro["sentiment_temp"],
                "phase": macro["phase_name"],
                "gate_label": gate["light_label"],
                "up_count": breadth["up_count"],
                "down_count": breadth["down_count"],
                "up_ratio": breadth["up_ratio"],
                "median_chg": breadth["median_chg"],
                "lu_non_st": breadth["limit_up_non_st"],
                "ld_non_st": breadth["limit_down_non_st"],
                "total_amount_yi": idx_d["total_amount_yi"],
                "net_sector_flow_yi": macro["net_sector_flow_yi"],
                "indices": [{"name": x["name"], "price": x["price"], "chg": x["change_pct"]} for x in idx_d["indices"][:6]],
                "top_industries": sectors["industries"][:5],
                "top_concepts": sectors["concepts"][:5],
                "stock_inflows": sectors["stock_inflows"][:6],
                "news_headlines": [n["text"][:90] for n in news["items"][:6]],
            },
            "top_candidates": cands[:6],
            "recent_generations": [
                {"gen_id": g["gen_id"], "style_name": g["style_name"], "source": g["source"], "kept": g["kept"], "summary": g["summary"]}
                for g in log.get("generations", [])[-5:]
            ],
        })
        return


def main() -> None:
    parser = argparse.ArgumentParser(description="A-Share Alpha OS Autonomous Daily Runner")
    parser.add_argument("--phase", choices=["morning_0940", "afternoon_1435", "review_1520"])
    parser.add_argument("--force", action="store_true", help="Ignore market-closed/holiday guard")

    # Execution actions
    parser.add_argument("--exec-buy", metavar="SYMBOL")
    parser.add_argument("--exec-sell", metavar="SYMBOL")
    parser.add_argument("--lots", type=int, default=0)
    parser.add_argument("--stop", type=float, default=0.0)
    parser.add_argument("--target", type=float, default=0.0)
    parser.add_argument("--reason", default="")
    parser.add_argument("--pattern", default="自主进化买点")

    # Cash / shadow logging
    parser.add_argument("--log-cash", action="store_true")

    # Self-evolution apply
    parser.add_argument("--apply-evolution", action="store_true")
    parser.add_argument("--prompt-file", default="")
    parser.add_argument("--params-file", default="")
    parser.add_argument("--summary", default="")
    parser.add_argument("--lessons", default="", help="Double-pipe || separated list")
    parser.add_argument("--mutations", default="", help="Double-pipe || separated list")

    # Daily journal
    parser.add_argument("--write-journal", action="store_true")
    parser.add_argument("--file", default="")
    parser.add_argument("--date", default="")

    args = parser.parse_args()

    if args.phase:
        cmd_phase(args.phase, force=args.force)
        return

    if args.exec_buy:
        sym = md.normalize_symbol(args.exec_buy)
        qt = md.fetch_tencent_quotes([sym]).get(sym)
        if not qt or qt.get("price", 0) <= 0:
            raise SystemExit(f"无法获取 {sym} 实时报价")
        price = float(qt["price"])
        stop_p = args.stop if args.stop > 0 else round(price * 0.95, 2)
        tgt_p = args.target if args.target > 0 else round(price * 1.14, 2)
        res = sb.execute_buy(
            symbol=sym, code=qt["code"], name=qt["name"], price=price,
            lots=max(1, args.lots), stop_loss=stop_p, target_price=tgt_p,
            reason=args.reason or "自主策略触发买入", pattern=args.pattern,
        )
        _print_json({"ok": True, "action": "BUY", "fill": res["fill"], "cash_after": res["portfolio"]["cash"]})
        return

    if args.exec_sell:
        sym = md.normalize_symbol(args.exec_sell)
        qt = md.fetch_tencent_quotes([sym]).get(sym)
        if not qt or qt.get("price", 0) <= 0:
            raise SystemExit(f"无法获取 {sym} 实时报价")
        res = sb.execute_sell(
            symbol=sym, price=float(qt["price"]),
            reason=args.reason or "自主策略触发卖出",
            lots=args.lots if args.lots > 0 else None,
        )
        _print_json({"ok": True, "action": "SELL", "fill": res["fill"], "cash_after": res["portfolio"]["cash"]})
        return

    if args.log_cash:
        hs = md.fetch_tencent_quotes(["sh000300"]).get("sh000300", {})
        sectors = md.get_sectors_and_flows()
        top_skipped = sectors.get("stock_inflows", [])[:3]
        p = sb.log_shadow_cash_day(
            reason=args.reason or "未达自主进化策略开仓阈值，坚决空仓",
            hs300_price=float(hs.get("price", 0.0)),
            candidates=top_skipped,
        )
        _print_json({"ok": True, "action": "CASH_LOGGED", "cash_days": p["stats"]["cash_days"]})
        return

    if args.apply_evolution:
        if not args.prompt_file or not os.path.isfile(args.prompt_file):
            raise SystemExit("缺少有效的 --prompt-file")
        with open(args.prompt_file, "r", encoding="utf-8") as f:
            new_prompt = f.read()
        if args.params_file and os.path.isfile(args.params_file):
            with open(args.params_file, "r", encoding="utf-8") as f:
                new_params = json.load(f)
        else:
            new_params = sb.load_active_strategy()
            new_params.pop("active_gen", None)
            new_params.pop("updated_at", None)
        lessons = [x.strip() for x in args.lessons.split("||") if x.strip()]
        mutations = [x.strip() for x in args.mutations.split("||") if x.strip()]
        entry = sb.evolve_generation(
            new_prompt_md=new_prompt,
            new_params=new_params,
            summary=args.summary or "每日收盘复盘自主迭代新提示词",
            lessons=lessons,
            mutations=mutations,
            source="live",
            kept=True,
        )
        _print_json({"ok": True, "action": "EVOLVED", "new_gen": entry["gen_id"], "style_name": entry["style_name"], "prompt_file": entry["prompt_file"]})
        return

    if args.write_journal:
        if not args.file or not os.path.isfile(args.file):
            raise SystemExit("缺少有效的 --file")
        with open(args.file, "r", encoding="utf-8") as f:
            txt = f.read()
        d = args.date or dt.datetime.now().strftime("%Y-%m-%d")
        saved = sb.write_journal(d, txt, append=False)
        _print_json({"ok": True, "action": "JOURNAL_WRITTEN", "path": saved})
        return

    parser.print_help()


if __name__ == "__main__":
    main()
