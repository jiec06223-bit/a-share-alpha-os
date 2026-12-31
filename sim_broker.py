"""
A-Share Alpha OS — Realistic A-Share Simulated Broker & Unrestricted Prompt Evolution Store
All persistent files live strictly under E:\\A-Share-Alpha-OS\\evolution\\
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import threading
import uuid
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EVO_DIR = os.path.join(BASE_DIR, "evolution")
ACTIVE_PROMPT_PATH = os.path.join(EVO_DIR, "ACTIVE_PROMPT.md")
ACTIVE_STRATEGY_PATH = os.path.join(EVO_DIR, "active_strategy.json")
SIM_PORTFOLIO_PATH = os.path.join(EVO_DIR, "sim_portfolio.json")
EVO_LOG_PATH = os.path.join(EVO_DIR, "evolution_log.json")
KNOWLEDGE_BASE_PATH = os.path.join(EVO_DIR, "knowledge_base.json")
EVO_TRADES_HISTORY_PATH = os.path.join(EVO_DIR, "evo_trades_history.json")
PROMPT_HIST_DIR = os.path.join(EVO_DIR, "prompt_history")
JOURNALS_DIR = os.path.join(EVO_DIR, "daily_journals")
WEEKLY_DIR = os.path.join(EVO_DIR, "weekly_reports")

_LOCK = threading.Lock()

COMMISSION_RATE = 0.00015   # 万1.5 实盘佣金（买卖双边，最低5元不免五 -> 单笔≥3.34万达最优费率）
MIN_COMMISSION = 5.0
STAMP_DUTY_RATE = 0.0005    # 千0.5 印花税（仅卖出）


def _ensure_dirs() -> None:
    os.makedirs(EVO_DIR, exist_ok=True)
    os.makedirs(PROMPT_HIST_DIR, exist_ok=True)
    os.makedirs(JOURNALS_DIR, exist_ok=True)


def calc_buy_fee(gross: float) -> float:
    return round(max(MIN_COMMISSION, gross * COMMISSION_RATE), 2) if gross > 0 else 0.0


def calc_sell_fee(gross: float) -> Dict[str, float]:
    comm = round(max(MIN_COMMISSION, gross * COMMISSION_RATE), 2) if gross > 0 else 0.0
    duty = round(gross * STAMP_DUTY_RATE, 2) if gross > 0 else 0.0
    return {"commission": comm, "stamp_duty": duty, "total": round(comm + duty, 2)}


def _read_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path: str, data: Any) -> None:
    _ensure_dirs()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def default_portfolio(initial_cash: float = 100000.0, hs300_base_price: float = 0.0, start_date: str = "") -> Dict[str, Any]:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    d0 = start_date or dt.datetime.now().strftime("%Y-%m-%d")
    return {
        "initial_cash": round(float(initial_cash), 2),
        "cash": round(float(initial_cash), 2),
        "start_date": d0,
        "updated_at": now,
        "hs300_base_price": round(float(hs300_base_price), 2),
        "positions": [],       # open positions
        "trades": [],          # closed & executed fills
        "shadow_watch": [],    # skipped candidates / cash days for hindsight scoring
        "equity_curve": [],    # daily NAV points
        "stats": {
            "total_buys": 0,
            "total_sells": 0,
            "closed_trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "realized_pnl": 0.0,
            "total_fees": 0.0,
            "max_drawdown_pct": 0.0,
            "peak_equity": round(float(initial_cash), 2),
            "cash_days": 0,
            "avoided_drop_hits": 0,
            "missed_rally_hits": 0,
        },
    }


def load_portfolio() -> Dict[str, Any]:
    with _LOCK:
        _ensure_dirs()
        p = _read_json(SIM_PORTFOLIO_PATH, None)
        if not p:
            p = default_portfolio()
            _write_json(SIM_PORTFOLIO_PATH, p)
        p.setdefault("positions", [])
        p.setdefault("trades", [])
        p.setdefault("shadow_watch", [])
        p.setdefault("equity_curve", [])
        p.setdefault("stats", default_portfolio()["stats"])
        return p


def save_portfolio(portfolio: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        portfolio["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_json(SIM_PORTFOLIO_PATH, portfolio)
        return portfolio


def reset_live_portfolio(initial_cash: float = 100000.0, hs300_base_price: float = 0.0, start_date: str = "") -> Dict[str, Any]:
    with _LOCK:
        _ensure_dirs()
        p = default_portfolio(initial_cash=initial_cash, hs300_base_price=hs300_base_price, start_date=start_date)
        if hs300_base_price > 0:
            p["equity_curve"].append({
                "date": start_date or dt.datetime.now().strftime("%Y-%m-%d"),
                "equity": round(float(initial_cash), 2),
                "cash": round(float(initial_cash), 2),
                "holdings_val": 0.0,
                "cum_return_pct": 0.0,
                "hs300_price": round(float(hs300_base_price), 2),
                "hs300_cum_pct": 0.0,
                "active_gen": get_active_gen_id(),
                "action_summary": "完成6个月历史加速预进化，实盘模拟仓 ¥100,000 正式起航",
            })
        _write_json(SIM_PORTFOLIO_PATH, p)
        return p


def _recompute_portfolio_stats(p: Dict[str, Any], cur_equity: Optional[float] = None) -> None:
    trades = p.get("trades", [])
    sells = [t for t in trades if t.get("side") == "SELL"]
    buys = [t for t in trades if t.get("side") == "BUY"]
    wins = [t for t in sells if float(t.get("realized_pnl", 0)) > 0]
    losses = [t for t in sells if float(t.get("realized_pnl", 0)) <= 0]
    win_sum = sum(float(t.get("realized_pnl", 0)) for t in wins)
    loss_sum = sum(abs(float(t.get("realized_pnl", 0))) for t in losses)
    pf = round(win_sum / loss_sum, 2) if loss_sum > 0 else (round(win_sum / 100.0, 2) if win_sum > 0 else 0.0)
    realized = round(sum(float(t.get("realized_pnl", 0)) for t in sells), 2)
    fees = round(sum(float(t.get("fee_total", 0)) for t in trades), 2)

    peak = float(p.get("initial_cash", 100000.0))
    max_dd = 0.0
    curve_vals = [float(pt.get("equity", peak)) for pt in p.get("equity_curve", [])]
    if cur_equity is not None:
        curve_vals.append(float(cur_equity))
    for eq in curve_vals:
        if eq > peak:
            peak = eq
        dd = (eq - peak) / peak * 100.0 if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    shadow = p.get("shadow_watch", [])
    avoided = sum(1 for s in shadow if s.get("evaluated") and s.get("verdict") == "AVOIDED_DROP")
    missed = sum(1 for s in shadow if s.get("evaluated") and s.get("verdict") == "MISSED_RALLY")
    avoided_loss_yuan = round(
        sum(abs(float(s.get("opp_yuan", 0.0))) for s in shadow if s.get("evaluated") and s.get("verdict") == "AVOIDED_DROP"),
        2,
    )
    missed_gain_yuan = round(
        sum(max(0.0, float(s.get("opp_yuan", 0.0))) for s in shadow if s.get("evaluated") and s.get("verdict") == "MISSED_RALLY"),
        2,
    )

    p["stats"] = {
        "total_buys": len(buys),
        "total_sells": len(sells),
        "closed_trades": len(sells),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(sells) * 100.0, 1) if sells else 0.0,
        "profit_factor": pf,
        "realized_pnl": realized,
        "total_fees": fees,
        "max_drawdown_pct": round(max_dd, 2),
        "peak_equity": round(peak, 2),
        "cash_days": len(shadow),
        "avoided_drop_hits": avoided,
        "missed_rally_hits": missed,
        "avoided_loss_yuan": avoided_loss_yuan,
        "missed_gain_yuan": missed_gain_yuan,
    }


def execute_buy(
    symbol: str,
    code: str,
    name: str,
    price: float,
    lots: int,
    stop_loss: float,
    target_price: float,
    reason: str,
    pattern: str = "自主策略买点",
    trade_date: Optional[str] = None,
    industry: str = "",
) -> Dict[str, Any]:
    """Execute simulated A-share buy (pure Main-Board 60/00, 100-share lots, 万1.5 min ¥5 commission, T+1 lock)."""
    if not str(symbol).startswith(("sh60", "sz00")):
        raise ValueError(f"账户权限拦截：仅允许买入沪深主板(60/00)股票，禁止买入 {symbol} ({name})")
    if lots < 1:
        raise ValueError("买入最低必须为 1 手 (100 股)")
    if price <= 0:
        raise ValueError(f"无效买入价: {price}")

    p = load_portfolio()
    shares = int(lots) * 100
    gross = round(shares * price, 2)
    fee = calc_buy_fee(gross)
    total_cost = round(gross + fee, 2)

    if total_cost > float(p["cash"]) + 1e-6:
        raise ValueError(f"可用现金不足：需要 ¥{total_cost:.2f}（含佣金 ¥{fee:.2f}），当前现金 ¥{p['cash']:.2f}")

    today = trade_date or dt.datetime.now().strftime("%Y-%m-%d")
    now_ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    gen_id = get_active_gen_id()

    p["cash"] = round(float(p["cash"]) - total_cost, 2)

    # Merge into existing position if same symbol, else append
    existing = next((pos for pos in p["positions"] if pos["symbol"] == symbol), None)
    if existing:
        old_shares = int(existing["shares"])
        new_shares = old_shares + shares
        new_avg = round((old_shares * float(existing["avg_cost"]) + gross + fee) / new_shares, 3)
        existing["shares"] = new_shares
        existing["avg_cost"] = new_avg
        existing["buy_date"] = today  # newly added lot resets T+1 note; keep separate lot tracking minimal
        existing["last_add_date"] = today
        existing["today_bought_shares"] = int(existing.get("today_bought_shares", 0)) + shares if existing.get("last_add_date") == today else shares
        existing["stop_loss"] = round(float(stop_loss), 2)
        existing["target_price"] = round(float(target_price), 2)
        existing["peak_price"] = max(float(existing.get("peak_price", price)), price)
        existing["reason"] = reason
    else:
        p["positions"].append({
            "id": str(uuid.uuid4())[:8],
            "symbol": symbol,
            "code": code,
            "name": name,
            "shares": shares,
            "today_bought_shares": shares,
            "avg_cost": round((gross + fee) / shares, 3),
            "entry_price": round(price, 3),
            "buy_date": today,
            "last_add_date": today,
            "stop_loss": round(float(stop_loss), 2),
            "target_price": round(float(target_price), 2),
            "peak_price": round(price, 3),
            "pattern": pattern,
            "industry": industry,
            "reason": reason,
            "entry_gen": gen_id,
            "created_at": now_ts,
        })

    fill = {
        "id": str(uuid.uuid4())[:8],
        "time": now_ts,
        "date": today,
        "side": "BUY",
        "symbol": symbol,
        "code": code,
        "name": name,
        "price": round(price, 3),
        "lots": int(lots),
        "shares": shares,
        "gross": gross,
        "commission": fee,
        "stamp_duty": 0.0,
        "fee_total": fee,
        "net_amount": -total_cost,
        "stop_loss": round(float(stop_loss), 2),
        "target_price": round(float(target_price), 2),
        "pattern": pattern,
        "reason": reason,
        "gen_id": gen_id,
    }
    p["trades"].insert(0, fill)
    p["trades"] = p["trades"][:500]
    _recompute_portfolio_stats(p)
    save_portfolio(p)
    return {"fill": fill, "portfolio": p}


def get_sellable_shares(pos: Dict[str, Any], cur_date: str) -> int:
    total = int(pos.get("shares", 0))
    if pos.get("buy_date") == cur_date and not pos.get("last_add_date"):
        return 0
    if pos.get("last_add_date") == cur_date:
        locked = int(pos.get("today_bought_shares", total))
        return max(0, total - locked)
    if pos.get("buy_date") == cur_date:
        return 0
    return total


def is_quote_limit_down_locked(quote: Optional[Dict[str, Any]]) -> bool:
    """Return True if stock is currently locked at A-share limit-down with no intraday bounce."""
    if not quote:
        return False
    ld = float(quote.get("limit_down") or 0.0)
    cur = float(quote.get("price") or 0.0)
    hi = float(quote.get("high") or cur)
    if ld <= 0 or cur <= 0:
        return False
    eps = max(0.01, ld * 0.0015)
    return (cur <= ld + eps) and (hi <= ld + eps)


def execute_sell(
    symbol: str,
    price: float,
    reason: str,
    lots: Optional[int] = None,
    trade_date: Optional[str] = None,
    quote: Optional[Dict[str, Any]] = None,
    slippage_pct: float = 0.0,
) -> Dict[str, Any]:
    """Execute simulated A-share sell enforcing strict T+1 lock, limit-down lock, and stamp duty + commission."""
    if price <= 0:
        raise ValueError(f"无效卖出价: {price}")
    if is_quote_limit_down_locked(quote):
        raise ValueError(f"触及跌停封死（{symbol} 现价 {price} = 跌停价），按真实A股规则当前无法成交，顺延观察")
    if slippage_pct > 0:
        price = round(price * (1.0 - slippage_pct / 100.0), 3)

    p = load_portfolio()
    today = trade_date or dt.datetime.now().strftime("%Y-%m-%d")
    now_ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pos = next((x for x in p["positions"] if x["symbol"] == symbol or x["code"] == symbol), None)
    if not pos:
        raise ValueError(f"当前持仓中未找到标的: {symbol}")

    sellable = get_sellable_shares(pos, today)
    if sellable < 100:
        raise ValueError(f"触发 A 股 T+1 锁定：{pos['name']} ({pos['code']}) 今日买入股数不可当日卖出 (可卖 {sellable} 股)")

    if lots is None or int(lots) <= 0:
        sell_shares = sellable
    else:
        sell_shares = min(sellable, int(lots) * 100)
    if sell_shares < 100:
        raise ValueError("卖出数量不足 1 手 (100 股)")

    gross = round(sell_shares * price, 2)
    fees = calc_sell_fee(gross)
    net_proceeds = round(gross - fees["total"], 2)
    cost_basis = round(float(pos["avg_cost"]) * sell_shares, 2)
    realized_pnl = round(net_proceeds - cost_basis, 2)
    realized_pct = round(realized_pnl / max(1.0, cost_basis) * 100.0, 2)

    p["cash"] = round(float(p["cash"]) + net_proceeds, 2)
    remaining = int(pos["shares"]) - sell_shares
    if remaining <= 0:
        p["positions"] = [x for x in p["positions"] if x["id"] != pos["id"]]
    else:
        pos["shares"] = remaining

    try:
        d0 = dt.datetime.strptime(pos["buy_date"][:10], "%Y-%m-%d")
        d1 = dt.datetime.strptime(today[:10], "%Y-%m-%d")
        hold_days = max(1, (d1 - d0).days)
    except Exception:
        hold_days = 1

    gen_id = get_active_gen_id()
    fill = {
        "id": str(uuid.uuid4())[:8],
        "time": now_ts,
        "date": today,
        "side": "SELL",
        "symbol": pos["symbol"],
        "code": pos["code"],
        "name": pos["name"],
        "price": round(price, 3),
        "entry_avg_cost": round(float(pos["avg_cost"]), 3),
        "lots": sell_shares // 100,
        "shares": sell_shares,
        "gross": gross,
        "commission": fees["commission"],
        "stamp_duty": fees["stamp_duty"],
        "fee_total": fees["total"],
        "net_amount": net_proceeds,
        "realized_pnl": realized_pnl,
        "realized_pct": realized_pct,
        "hold_days": hold_days,
        "pattern": pos.get("pattern", ""),
        "reason": reason,
        "entry_gen": pos.get("entry_gen", gen_id),
        "gen_id": gen_id,
    }
    p["trades"].insert(0, fill)
    p["trades"] = p["trades"][:500]
    _recompute_portfolio_stats(p)
    save_portfolio(p)
    return {"fill": fill, "portfolio": p}


def log_shadow_cash_day(
    reason: str,
    hs300_price: float,
    candidates: List[Dict[str, Any]],
    trade_date: Optional[str] = None,
) -> Dict[str, Any]:
    p = load_portfolio()
    today = trade_date or dt.datetime.now().strftime("%Y-%m-%d")
    sw = [x for x in p.get("shadow_watch", []) if x.get("date") != today]
    sw.insert(0, {
        "date": today,
        "time": dt.datetime.now().strftime("%H:%M:%S"),
        "reason": reason,
        "hs300_price": round(float(hs300_price), 2),
        "candidates": [
            {
                "symbol": c.get("symbol", ""),
                "code": c.get("code", ""),
                "name": c.get("name", ""),
                "price": float(c.get("price", 0)),
            }
            for c in candidates[:3]
        ],
        "evaluated": False,
        "verdict": None,
        "detail": None,
    })
    p["shadow_watch"] = sw[:120]
    _recompute_portfolio_stats(p)
    save_portfolio(p)
    return p


def evaluate_shadow_watch(live_quotes: Dict[str, Dict[str, Any]], hs300_now: float, today_str: str) -> List[Dict[str, Any]]:
    p = load_portfolio()
    evaluated_now = []
    changed = False
    for entry in p.get("shadow_watch", []):
        if entry.get("evaluated") or entry.get("date") >= today_str:
            continue
        hs_base = float(entry.get("hs300_price") or 0)
        hs_chg = round((hs300_now - hs_base) / hs_base * 100.0, 2) if hs_base > 0 else 0.0
        cand_changes = []
        for c in entry.get("candidates", []):
            q = live_quotes.get(c["symbol"])
            if q and c.get("price", 0) > 0:
                ch = round((float(q["price"]) - float(c["price"])) / float(c["price"]) * 100.0, 2)
                cand_changes.append({"name": c["name"], "code": c["code"], "chg_pct": ch})
        avg_cand_chg = round(sum(x["chg_pct"] for x in cand_changes) / len(cand_changes), 2) if cand_changes else hs_chg
        # Quantify ¥ opportunity cost / ¥ loss avoided on a standard 35% single position
        est_pos_yuan = float(p.get("initial_cash", 100000.0)) * 0.35
        opp_yuan = round(est_pos_yuan * avg_cand_chg / 100.0, 2)
        if avg_cand_chg <= -0.5 or hs_chg <= -0.5:
            verdict = "AVOIDED_DROP"
            detail = f"空仓避险成功！沪深300 {hs_chg:+.2f}%，跳过标的均值 {avg_cand_chg:+.2f}%（约规避亏损 ¥{abs(opp_yuan):,.0f}）"
        elif avg_cand_chg >= 4.0:
            verdict = "MISSED_RALLY"
            detail = f"踏空预警！跳过标的均值飙涨 {avg_cand_chg:+.2f}%（沪深300 {hs_chg:+.2f}%，约错失收益 ¥{max(0.0, opp_yuan):,.0f}）"
        else:
            verdict = "NEUTRAL"
            detail = f"震荡合理空仓。沪深300 {hs_chg:+.2f}%，跳过标的均值 {avg_cand_chg:+.2f}%"

        entry["evaluated"] = True
        entry["evaluated_on"] = today_str
        entry["hs300_chg_pct"] = hs_chg
        entry["cand_results"] = cand_changes
        entry["avg_cand_chg_pct"] = avg_cand_chg
        entry["opp_yuan"] = opp_yuan
        entry["verdict"] = verdict
        entry["detail"] = detail
        evaluated_now.append(entry)
        changed = True

    if changed:
        _recompute_portfolio_stats(p)
        save_portfolio(p)
    return evaluated_now


def record_daily_nav(
    trade_date: str,
    live_quotes: Dict[str, Dict[str, Any]],
    hs300_price: float,
    action_summary: str,
) -> Dict[str, Any]:
    p = load_portfolio()
    holdings_val = 0.0
    for pos in p.get("positions", []):
        q = live_quotes.get(pos["symbol"])
        cur_p = float(q["price"]) if q and q.get("price", 0) > 0 else float(pos["avg_cost"])
        if cur_p > float(pos.get("peak_price", 0)):
            pos["peak_price"] = round(cur_p, 3)
        holdings_val += cur_p * int(pos["shares"])
    holdings_val = round(holdings_val, 2)
    equity = round(float(p["cash"]) + holdings_val, 2)
    init_cash = float(p.get("initial_cash", 100000.0))
    cum_ret = round((equity - init_cash) / max(1.0, init_cash) * 100.0, 2)

    hs_base = float(p.get("hs300_base_price") or hs300_price or 1.0)
    if float(p.get("hs300_base_price") or 0) <= 0 and hs300_price > 0:
        p["hs300_base_price"] = round(hs300_price, 2)
        hs_base = hs300_price
    hs_cum = round((hs300_price - hs_base) / max(1.0, hs_base) * 100.0, 2) if hs300_price > 0 else 0.0

    pt = {
        "date": trade_date,
        "equity": equity,
        "cash": round(float(p["cash"]), 2),
        "holdings_val": holdings_val,
        "cum_return_pct": cum_ret,
        "hs300_price": round(float(hs300_price), 2),
        "hs300_cum_pct": hs_cum,
        "active_gen": get_active_gen_id(),
        "action_summary": action_summary,
    }
    curve = [x for x in p.get("equity_curve", []) if x.get("date") != trade_date]
    curve.append(pt)
    curve.sort(key=lambda x: x["date"])
    p["equity_curve"] = curve[-365:]
    _recompute_portfolio_stats(p, cur_equity=equity)
    save_portfolio(p)
    return {"nav_point": pt, "portfolio": p}


# ---------------------------------------------------------------------------
# Evolution Lineage, Prompt Versioning & Rollback
# ---------------------------------------------------------------------------

def load_evolution_log() -> Dict[str, Any]:
    with _LOCK:
        _ensure_dirs()
        log = _read_json(EVO_LOG_PATH, None)
        if not log:
            log = {
                "active_gen": 0,
                "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "backtest_summary": None,
                "generations": [],
            }
        return log


def save_evolution_log(log: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        log["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_json(EVO_LOG_PATH, log)
        return log


def get_active_gen_id() -> int:
    log = _read_json(EVO_LOG_PATH, {})
    return int(log.get("active_gen", 0) or 0)


def load_active_strategy() -> Dict[str, Any]:
    return _read_json(ACTIVE_STRATEGY_PATH, {})


def load_active_prompt() -> str:
    if os.path.exists(ACTIVE_PROMPT_PATH):
        with open(ACTIVE_PROMPT_PATH, "r", encoding="utf-8") as f:
            return f.read()
    fallback = os.path.join(BASE_DIR, "A_SHARE_MASTER_PROMPT.md")
    if os.path.exists(fallback):
        with open(fallback, "r", encoding="utf-8") as f:
            return f.read()
    return "# A-Share Alpha OS"


def load_generation_prompt(gen_id: int) -> str:
    path = os.path.join(PROMPT_HIST_DIR, f"gen_{int(gen_id):03d}.md")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def _compute_diff(old_txt: str, new_txt: str, old_gen: int, new_gen: int) -> str:
    if not old_txt.strip():
        return f"（初始基线代 Gen {new_gen}，无上一代对比）"
    diff_lines = list(difflib.unified_diff(
        old_txt.splitlines(),
        new_txt.splitlines(),
        fromfile=f"Gen {old_gen}",
        tofile=f"Gen {new_gen}",
        lineterm="",
        n=2,
    ))
    if not diff_lines:
        return "（正文无字符级变化）"
    return "\n".join(diff_lines[:180])


def evolve_generation(
    new_prompt_md: str,
    new_params: Dict[str, Any],
    summary: str,
    lessons: List[str],
    mutations: List[str],
    source: str = "live",
    metrics: Optional[Dict[str, Any]] = None,
    kept: bool = True,
    date_label: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create next prompt generation Gen N+1 (completely unrestricted self-modification).
    Saves gen_XXX.md, stores diff vs previous active generation, updates ACTIVE_PROMPT.md
    and active_strategy.json when kept=True, and syncs factor weights to state_store.py.
    """
    _ensure_dirs()
    log = load_evolution_log()
    gens = log.get("generations", [])
    prev_gen_id = int(log.get("active_gen", 0))
    new_gen_id = (max((int(g["gen_id"]) for g in gens), default=0) + 1)

    old_prompt = load_generation_prompt(prev_gen_id) if prev_gen_id > 0 else ""
    diff_text = _compute_diff(old_prompt, new_prompt_md, prev_gen_id, new_gen_id)

    prompt_path = os.path.join(PROMPT_HIST_DIR, f"gen_{new_gen_id:03d}.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(new_prompt_md)

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "gen_id": new_gen_id,
        "parent_gen": prev_gen_id if prev_gen_id > 0 else None,
        "created_at": now,
        "date_label": date_label or dt.datetime.now().strftime("%Y-%m-%d"),
        "source": source,          # "backtest" | "live" | "rollback"
        "kept": bool(kept),
        "style_name": new_params.get("style_name", "自主进化策略"),
        "summary": summary,
        "lessons": lessons,
        "mutations": mutations,
        "params": new_params,
        "metrics": metrics or {},
        "prompt_file": f"prompt_history/gen_{new_gen_id:03d}.md",
        "diff": diff_text,
    }
    gens.append(entry)
    log["generations"] = gens

    if kept:
        log["active_gen"] = new_gen_id
        with open(ACTIVE_PROMPT_PATH, "w", encoding="utf-8") as f:
            f.write(new_prompt_md)
        _write_json(ACTIVE_STRATEGY_PATH, {
            "active_gen": new_gen_id,
            "updated_at": now,
            **new_params,
        })
        # Sync factor weights back to state_store.py if weights provided
        if isinstance(new_params.get("weights"), dict):
            try:
                import state_store as ss
                ss.update_weights_manual(
                    new_params["weights"],
                    f"同步自主进化 Gen {new_gen_id} ({source}): {summary[:60]}",
                )
            except Exception:
                pass

    save_evolution_log(log)
    return entry


def rollback_generation(target_gen_id: int, note: Optional[str] = None) -> Dict[str, Any]:
    """Restore an older generation prompt and parameters as the active brain."""
    log = load_evolution_log()
    gens = log.get("generations", [])
    target = next((g for g in gens if int(g["gen_id"]) == int(target_gen_id)), None)
    if not target:
        raise ValueError(f"未找到代数 Gen {target_gen_id}")
    prompt_txt = load_generation_prompt(target_gen_id)
    if not prompt_txt:
        raise ValueError(f"Gen {target_gen_id} 的提示词文件不存在")

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log["active_gen"] = int(target_gen_id)
    with open(ACTIVE_PROMPT_PATH, "w", encoding="utf-8") as f:
        f.write(prompt_txt)
    _write_json(ACTIVE_STRATEGY_PATH, {
        "active_gen": int(target_gen_id),
        "updated_at": now,
        **(target.get("params") or {}),
    })
    log.setdefault("rollbacks", []).insert(0, {
        "time": now,
        "restored_gen": int(target_gen_id),
        "note": note or f"手动回滚至 Gen {target_gen_id} ({target.get('style_name', '')})",
    })
    save_evolution_log(log)
    return {"active_gen": int(target_gen_id), "target": target}


def check_and_auto_rollback(
    max_consecutive_losses: int = 3,
    max_gen_drawdown_pct: float = -5.0,
) -> Optional[Dict[str, Any]]:
    """
    P2 Safety Valve: automatically roll back to the best prior historical generation if
    the currently active live generation suffers >= 3 consecutive losing closed trades
    OR loses more than 5% realized equity under this generation.
    """
    log = load_evolution_log()
    active_gen = int(log.get("active_gen", 0) or 0)
    gens = log.get("generations") or []
    if active_gen <= 1 or len(gens) < 2:
        return None

    p = load_portfolio()
    sells_this_gen = [
        t for t in p.get("trades", [])
        if t.get("side") == "SELL" and int(t.get("entry_gen") or t.get("gen_id") or 0) == active_gen
    ]
    if not sells_this_gen:
        return None

    # Trades are newest-first; count consecutive losing closed trades at the head
    consec_losses = 0
    for tr in sells_this_gen:
        if float(tr.get("realized_pnl", 0.0)) <= 0:
            consec_losses += 1
        else:
            break

    init_cash = float(p.get("initial_cash", 100000.0))
    gen_pnl_pct = round(sum(float(tr.get("realized_pnl", 0.0)) for tr in sells_this_gen) / max(1.0, init_cash) * 100.0, 2)

    trigger_reason = ""
    if consec_losses >= max_consecutive_losses:
        trigger_reason = f"Gen {active_gen} 实盘连续 {consec_losses} 笔平仓亏损"
    elif gen_pnl_pct <= max_gen_drawdown_pct:
        trigger_reason = f"Gen {active_gen} 实盘累计回撤达 {gen_pnl_pct:.2f}%（突破 {max_gen_drawdown_pct:.1f}% 熔断线）"

    if not trigger_reason:
        return None

    # Pick best prior kept generation (exclude current active_gen)
    prior_candidates = [
        g for g in gens
        if int(g.get("gen_id", 0)) < active_gen
        and g.get("kept", True)
        and load_generation_prompt(int(g.get("gen_id", 0)))
    ]
    if not prior_candidates:
        return None
    prior_candidates.sort(
        key=lambda g: float((g.get("metrics") or {}).get("fitness_score", -999.0)),
        reverse=True,
    )
    best_prior = prior_candidates[0]
    target_id = int(best_prior["gen_id"])
    note = f"🛡️ 自动风控熔断回滚：{trigger_reason} → 自动切回历史最优 Gen {target_id} ({best_prior.get('style_name', '')})"
    res = rollback_generation(target_id, note=note)
    return {
        "triggered": True,
        "from_gen": active_gen,
        "to_gen": target_id,
        "reason": trigger_reason,
        "note": note,
        "result": res,
    }


def build_conditional_orders(
    symbol: str,
    code: str,
    name: str,
    entry_or_cost: float,
    current_price: float,
    stop_loss: float,
    target_price: float,
    peak_price: float = 0.0,
    breakeven_trig_pct: float = 4.0,
    trailing_trig_pct: float = 6.5,
    trailing_dd_pct: float = 3.0,
    shares: int = 100,
    sellable_shares: int = 100,
) -> Dict[str, Any]:
    """
    Generate copy-ready broker App Conditional Order (条件单) parameters for the user's real account:
    1) Rigid / Breakeven Stop-Loss Conditional Order (止损条件单)
    2) Trailing Pullback Take-Profit Conditional Order (回落止盈条件单)
    3) Target Limit Take-Profit Order (目标止盈条件单)
    """
    cost = max(0.01, float(entry_or_cost))
    peak = max(cost, float(current_price or cost), float(peak_price or 0.0))
    be_trigger_price = round(cost * (1.0 + breakeven_trig_pct / 100.0), 2)
    be_lock_price = round(cost * 1.004, 2)  # covers 万1.5×2 + 千0.5 stamp duty + slippage
    be_armed = peak >= be_trigger_price
    eff_stop = max(float(stop_loss), be_lock_price) if be_armed else round(float(stop_loss), 2)
    stop_order_limit = round(eff_stop * 0.988, 2)  # -1.2% aggressive limit price to guarantee fill without hitting limit-down
    trail_trigger_price = round(cost * (1.0 + trailing_trig_pct / 100.0), 2)

    t1_note = "今日T+1可卖，请立即在券商App设置以下条件单" if sellable_shares >= 100 else "今日新买T+1锁定，请于今晚收盘后/明早9:15前预先挂好明日生效条件单"
    return {
        "symbol": symbol,
        "code": code,
        "name": name,
        "shares": shares,
        "sellable_shares": sellable_shares,
        "status_note": t1_note,
        "breakeven_armed": be_armed,
        "stop_order": {
            "type": "保本止损条件单" if be_armed else "刚性止损条件单",
            "trigger_cond": f"最新价 ≤ {eff_stop:.2f} 元",
            "entrust_price": f"对手价/市价（或限价 {stop_order_limit:.2f} 元防踏空滑点）",
            "note": f"已越过+{breakeven_trig_pct}%保本线({be_trigger_price:.2f})，止损已锁死在成本+0.4%" if be_armed else f"一旦盘中冲上 {be_trigger_price:.2f} 元(+{breakeven_trig_pct}%)，请把止损触发价上移至 {be_lock_price:.2f} 元保本",
        },
        "trailing_order": {
            "type": "回落移动止盈条件单",
            "trigger_cond": f"基准触发价 ≥ {trail_trigger_price:.2f} 元 (+{trailing_trig_pct:.1f}%) 且自最高点累计回落 ≥ {trailing_dd_pct:.1f}%",
            "entrust_price": "五档即成剩撤 / 市价委托",
        },
        "target_order": {
            "type": "目标止盈条件单",
            "trigger_cond": f"最新价 ≥ {float(target_price):.2f} 元",
            "entrust_price": f"限价 {float(target_price):.2f} 元",
        },
    }


def compute_graduation_readiness(portfolio: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    P2 Live-Trading Graduation Scorecard (calibrated to user's 15% max drawdown & faster-doubling profile):
    Objective gates that the ¥100k paper AI must clear before scaling real capital.
    """
    p = portfolio or load_portfolio()
    stats = p.get("stats") or {}
    curve = p.get("equity_curve") or []
    days = len(curve)
    closed = int(stats.get("closed_trades", 0))
    win_rate = float(stats.get("win_rate_pct", 0.0))
    pf = float(stats.get("profit_factor", 0.0))
    max_dd = float(stats.get("max_drawdown_pct", 0.0))
    cum_ret = float(curve[-1].get("cum_return_pct", 0.0)) if curve else 0.0

    checks = [
        {"key": "trading_days", "label": "实盘模拟交易日 ≥ 20天", "current": f"{days} 天", "passed": days >= 20},
        {"key": "closed_trades", "label": "完整平仓闭环 ≥ 15笔", "current": f"{closed} 笔", "passed": closed >= 15},
        {"key": "positive_return", "label": "累计净值正收益 (> 0%)", "current": f"{cum_ret:+.2f}%", "passed": cum_ret > 0.0},
        {"key": "drawdown_guard", "label": "最大回撤严控 (≤ 15.0%)", "current": f"{max_dd:.2f}%", "passed": max_dd >= -15.0},
        {"key": "profit_factor", "label": "实盘盈亏比 PF ≥ 1.35", "current": f"{pf:.2f}", "passed": closed >= 5 and pf >= 1.35},
        {"key": "win_rate", "label": "实盘胜率 ≥ 45.0%", "current": f"{win_rate:.1f}%", "passed": closed >= 5 and win_rate >= 45.0},
    ]
    passed_n = sum(1 for c in checks if c["passed"])
    ready = passed_n == len(checks)
    return {
        "ready_for_real_money": ready,
        "passed_count": passed_n,
        "total_checks": len(checks),
        "progress_pct": round(passed_n / len(checks) * 100.0, 1),
        "verdict": "✅ 已通过实盘毕业门槛，可结合券商条件单跟单" if ready else f"🧪 模拟验证期 ({passed_n}/{len(checks)} 达标，纯主板+万1.5实盘校准中)",
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# Daily Journals
# ---------------------------------------------------------------------------

def write_journal(date_str: str, content: str, append: bool = False) -> str:
    _ensure_dirs()
    safe_date = date_str.strip()[:10]
    path = os.path.join(JOURNALS_DIR, f"{safe_date}.md")
    mode = "a" if (append and os.path.exists(path)) else "w"
    with open(path, mode, encoding="utf-8") as f:
        if mode == "a":
            f.write("\n\n---\n\n")
        f.write(content)
    return path


def list_journals() -> List[Dict[str, Any]]:
    _ensure_dirs()
    out = []
    for fname in sorted(os.listdir(JOURNALS_DIR), reverse=True):
        if fname.endswith(".md"):
            full = os.path.join(JOURNALS_DIR, fname)
            out.append({
                "date": fname[:-3],
                "filename": fname,
                "size_bytes": os.path.getsize(full),
                "updated_at": dt.datetime.fromtimestamp(os.path.getmtime(full)).strftime("%Y-%m-%d %H:%M"),
            })
    return out


def read_journal(date_str: str) -> str:
    safe_date = os.path.basename(date_str).replace(".md", "")
    path = os.path.join(JOURNALS_DIR, f"{safe_date}.md")
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def list_weekly_reports() -> List[Dict[str, Any]]:
    os.makedirs(WEEKLY_DIR, exist_ok=True)
    out = []
    for fn in sorted(os.listdir(WEEKLY_DIR), reverse=True):
        if fn.endswith(".md"):
            full = os.path.join(WEEKLY_DIR, fn)
            out.append({"id": fn[:-3], "filename": fn, "size_bytes": os.path.getsize(full)})
    return out


def read_weekly_report(report_id: str) -> str:
    safe = os.path.basename(report_id).replace(".md", "")
    path = os.path.join(WEEKLY_DIR, f"{safe}.md")
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def load_evo_trades_history() -> Optional[Dict[str, Any]]:
    return _read_json(EVO_TRADES_HISTORY_PATH, None)


# ---------------------------------------------------------------------------
# Evolution 2.0 Persistent Knowledge Base (Falsified Hypotheses & Stock Memory)
# ---------------------------------------------------------------------------

def load_knowledge_base() -> Dict[str, Any]:
    with _LOCK:
        _ensure_dirs()
        kb = _read_json(KNOWLEDGE_BASE_PATH, None)
        if not kb:
            now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            kb = {
                "updated_at": now,
                "account_hard_rules": [
                    "仅限沪深主板 (sh60xxxx / sz00xxxx, 10%涨跌幅)，严禁选入或推荐 300 创业板 / 688 科创板 / 北交所 / ST 股。",
                    "真实佣金万1.5不免五（最低5元）+ 卖出千0.5印花税：单笔建仓 ≥ 33,400 元（占10万本金 33%~48%）可达万1.5最优费率，严禁低于1.5万碎单交易。",
                    "支持券商自动条件单：每笔持仓必须同步生成【止损/保本条件单】+【回落移动止盈条件单】触发价。",
                    "风险预算与目标：最大回撤硬红线 ≤ 15.0%，同行业最多持仓 1 只（行业互斥），追求更高复利翻倍速度。",
                ],
                "falsified_hypotheses": [
                    {
                        "date": "2026-12-30",
                        "hypothesis": "将移动止盈收窄至 5% 触发 / 3% 回撤以提前锁利 (Gen 9)",
                        "why_rejected": "实证将平均盈利从 +3.36% 压缩至 +1.72%，PF 从 0.46 腰斩至 0.25，被正常盘中波动扫出。",
                    },
                    {
                        "date": "2026-12-31",
                        "hypothesis": "在弱市/存量轮动市无条件追涨 20 日新高突破 (momentum_breakout)",
                        "why_rejected": "实证 382 次样本 5 日胜率仅 35.3%、平均收益 -1.34%，遭遇 A 股 T+1 量化资金高开砸盘收割。",
                    },
                    {
                        "date": "2026-12-31",
                        "hypothesis": "同K线内用当日最高价触发保本止损再用当日最低价成交",
                        "why_rejected": "因果顺序失真且在实盘条件单中会误杀低开高走强势股；保本与移动止盈必须锚定已确认峰值并覆盖双边税费(+0.4%~0.5%)。",
                    },
                ],
                "stock_blacklist": [],
                "stock_stats": {},
                "min_cooldown_days": 3,
            }
            _write_json(KNOWLEDGE_BASE_PATH, kb)
        kb.setdefault("account_hard_rules", [])
        kb.setdefault("falsified_hypotheses", [])
        kb.setdefault("stock_blacklist", [])
        kb.setdefault("stock_stats", {})
        return kb


def record_falsified_hypothesis(hypothesis: str, why_rejected: str, date_str: Optional[str] = None) -> Dict[str, Any]:
    kb = load_knowledge_base()
    with _LOCK:
        d = date_str or dt.datetime.now().strftime("%Y-%m-%d")
        items = kb.get("falsified_hypotheses", [])
        if not any(x.get("hypothesis") == hypothesis for x in items):
            items.insert(0, {"date": d, "hypothesis": hypothesis, "why_rejected": why_rejected})
            kb["falsified_hypotheses"] = items[:40]
            kb["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _write_json(KNOWLEDGE_BASE_PATH, kb)
    return kb


def refresh_stock_memory(portfolio: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build per-stock win/loss memory & auto-blacklist repeat trap stocks (>=2 losses, 0 wins, net <= -2000)."""
    p = portfolio or load_portfolio()
    kb = load_knowledge_base()
    stats: Dict[str, Dict[str, Any]] = {}
    for tr in p.get("trades", []):
        if tr.get("side") != "SELL":
            continue
        sym = tr.get("symbol", "")
        if not sym:
            continue
        rec = stats.setdefault(sym, {"name": tr.get("name", ""), "trades": 0, "wins": 0, "net_pnl": 0.0})
        rec["trades"] += 1
        pnl = float(tr.get("realized_pnl", 0.0))
        if pnl > 0:
            rec["wins"] += 1
        rec["net_pnl"] = round(rec["net_pnl"] + pnl, 2)

    blacklist = []
    for sym, r in stats.items():
        if r["trades"] >= 2 and r["wins"] == 0 and r["net_pnl"] <= -2000.0:
            blacklist.append(sym)

    with _LOCK:
        kb["stock_stats"] = stats
        kb["stock_blacklist"] = blacklist
        kb["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_json(KNOWLEDGE_BASE_PATH, kb)
    return kb
