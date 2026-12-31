"""
A-Share Alpha OS — ALPHA-SWING-CN v4.0 Live Local Tactical Server
Endpoints:
- GET  /api/overview      : Live indices, breadth, sectors, news, market gate, open holdings guard, state
- GET  /api/funnel        : Full-market mid-short swing funnel -> Definitive BUY (Top 1~2) vs CASH + Watchlist
- GET  /api/stock?q=...   : Single-stock ALPHA-SWING-CN v4.0 deep scanner + Risk-based sizing
- GET  /api/search?q=...  : Autocomplete search by code / name / pinyin
- GET  /api/prompt        : Dynamic live-injected v4.0 Master Prompt compiler
- POST /api/account       : Update small-capital account config (capital_wan, max_risk_per_trade_pct)
- POST /api/cashday       : Log today's disciplined CASH avoidance day
- POST /api/weights       : Save / reset 5-factor algorithm weights
- POST /api/predictions   : Add new tracked holding/prediction
- POST /api/predictions/settle : Settle trade & trigger automatic weight evolution
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import mimetypes
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

import alpha_engine as ae
import market_data as md
import prompt_builder as pb
import sim_broker as sb
import state_store as ss

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def build_live_overview(include_funnel: bool = False) -> Dict[str, Any]:
    state = ss.load_state()
    ledger_stats = ss.compute_ledger_stats(state)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        f_idx = ex.submit(md.get_indices_and_turnover)
        f_br = ex.submit(md.get_market_breadth)
        f_sec = ex.submit(md.get_sectors_and_flows)
        f_news = ex.submit(md.get_news_feed)
        f_hold = ex.submit(ae.evaluate_open_holdings, state)
        indices_data = f_idx.result()
        breadth = f_br.result()
        sectors = f_sec.result()
        news = f_news.result()
        open_holdings = f_hold.result()

    macro = ae.analyze_macro_and_sentiment(indices_data, breadth, sectors, news)
    market_gate = ae.evaluate_market_gate(macro, indices_data, breadth, ledger_stats)

    out: Dict[str, Any] = {
        "ok": True,
        "indices_data": indices_data,
        "breadth": breadth,
        "sectors": sectors,
        "news": news,
        "macro": macro,
        "market_gate": market_gate,
        "open_holdings": open_holdings,
        "state": state,
        "ledger_stats": ledger_stats,
    }
    if include_funnel:
        out["funnel"] = ae.run_daily_swing_funnel(market_gate, macro, sectors, breadth, state)
    return out


class AlphaRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        print(f"[AlphaSwing v4] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "/index.html"
        safe_path = os.path.normpath(rel_path.lstrip("/"))
        if safe_path.startswith(".."):
            self.send_error(403, "Forbidden")
            return
        full_path = os.path.join(STATIC_DIR, safe_path)
        if not os.path.isfile(full_path):
            self.send_error(404, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(full_path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript", "application/json")):
            ctype += "; charset=utf-8"
        with open(full_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path == "/cloud_snapshot.json":
                snap_file = os.path.join(BASE_DIR, "docs", "cloud_snapshot.json")
                if not os.path.isfile(snap_file):
                    self._send_json({"ok": False, "error": "cloud_snapshot.json not exported yet"}, status=404)
                    return
                with open(snap_file, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/health":
                self._send_json({"ok": True, "service": "A-Share Alpha OS v4.0 (ALPHA-SWING-CN)"})
                return

            if path == "/api/overview":
                self._send_json(build_live_overview(include_funnel=False))
                return

            if path in ("/api/funnel", "/api/scan"):
                ov = build_live_overview(include_funnel=True)
                self._send_json({
                    "ok": True,
                    "market_gate": ov["market_gate"],
                    "macro": ov["macro"],
                    "funnel": ov["funnel"],
                    "picks": ov["funnel"]["all_radar"],
                })
                return

            if path == "/api/search":
                q = (qs.get("q") or [""])[0]
                self._send_json({"ok": True, "items": md.search_stocks(q)})
                return

            if path == "/api/stock":
                q = (qs.get("q") or ["sh600519"])[0]
                ov = build_live_overview(include_funnel=False)
                bundle = md.get_stock_bundle(q)
                analysis = ae.score_stock(
                    bundle,
                    ov["macro"],
                    ov["sectors"],
                    ov["state"]["weights"],
                    ov["market_gate"],
                    ov["state"].get("account_config"),
                )
                self._send_json({
                    "ok": True,
                    "analysis": analysis,
                    "macro": ov["macro"],
                    "market_gate": ov["market_gate"],
                })
                return

            if path == "/api/state":
                st = ss.load_state()
                self._send_json({
                    "ok": True,
                    "state": st,
                    "ledger_stats": ss.compute_ledger_stats(st),
                    "open_holdings": ae.evaluate_open_holdings(st),
                    "attributions": ss.ATTRIBUTION_MAP,
                })
                return

            if path == "/api/prompt":
                mode = (qs.get("mode") or ["scan_now"])[0]
                style = (qs.get("style") or ["swing_steady"])[0]
                include_live = (qs.get("live") or ["1"])[0] != "0"
                include_patches = (qs.get("patches") or ["1"])[0] != "0"
                stock_q = (qs.get("stock") or [""])[0].strip()

                state = ss.load_state()
                overview = build_live_overview(include_funnel=True) if (include_live or stock_q) else None
                stock_analysis = None
                if stock_q and overview:
                    try:
                        bundle = md.get_stock_bundle(stock_q)
                        stock_analysis = ae.score_stock(
                            bundle,
                            overview["macro"],
                            overview["sectors"],
                            state["weights"],
                            overview["market_gate"],
                            state.get("account_config"),
                        )
                    except Exception:
                        stock_analysis = None

                res = pb.build_dynamic_prompt(
                    mode=mode,
                    state=state,
                    overview=overview,
                    stock_analysis=stock_analysis,
                    include_live_market=include_live,
                    include_patches=include_patches,
                    style_profile=style,
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/evolution":
                log = sb.load_evolution_log()
                portfolio = sb.load_portfolio()
                strat = sb.load_active_strategy()
                today_str = os.environ.get("ALPHA_TODAY") or __import__("datetime").datetime.now().strftime("%Y-%m-%d")
                # Enrich open simulated positions with live quotes
                pos_list = portfolio.get("positions", [])
                live_pos = []
                holdings_val = 0.0
                if pos_list:
                    quotes = md.fetch_tencent_quotes(list({p["symbol"] for p in pos_list}))
                    for pos in pos_list:
                        q = quotes.get(pos["symbol"], {})
                        cur_p = float(q.get("price") or pos.get("avg_cost") or 0)
                        avg_cost = float(pos.get("avg_cost") or cur_p or 1)
                        shares = int(pos.get("shares", 0))
                        mv = round(cur_p * shares, 2)
                        holdings_val += mv
                        sellable_sh = sb.get_sellable_shares(pos, today_str)
                        cond_ord = sb.build_conditional_orders(
                            symbol=pos["symbol"], code=pos["code"], name=pos["name"],
                            entry_or_cost=avg_cost, current_price=cur_p,
                            stop_loss=float(pos.get("stop_loss") or avg_cost * 0.945),
                            target_price=float(pos.get("target_price") or avg_cost * 1.18),
                            peak_price=float(pos.get("peak_price") or cur_p),
                            breakeven_trig_pct=float(strat.get("breakeven_trigger_pct", 4.0) or 4.0),
                            trailing_trig_pct=float(strat.get("trailing_trigger_pct", 7.0) or 7.0),
                            trailing_dd_pct=float(strat.get("trailing_dd_pct", 3.2) or 3.2),
                            shares=shares, sellable_shares=sellable_sh,
                        )
                        live_pos.append({
                            **pos,
                            "current_price": cur_p,
                            "day_change_pct": float(q.get("change_pct", 0.0)),
                            "market_value": mv,
                            "sellable_shares": sellable_sh,
                            "pnl_pct": round((cur_p - avg_cost) / max(0.01, avg_cost) * 100.0, 2),
                            "pnl_yuan": round((cur_p - avg_cost) * shares, 2),
                            "conditional_orders": cond_ord,
                        })
                total_eq = round(float(portfolio["cash"]) + holdings_val, 2)
                gens_compact = [
                    {
                        "gen_id": g["gen_id"],
                        "parent_gen": g.get("parent_gen"),
                        "date_label": g.get("date_label", ""),
                        "created_at": g.get("created_at", ""),
                        "source": g.get("source", "live"),
                        "kept": g.get("kept", True),
                        "style_name": g.get("style_name", ""),
                        "summary": g.get("summary", ""),
                        "metrics": g.get("metrics", {}),
                        "lessons": g.get("lessons", []),
                        "mutations": g.get("mutations", []),
                    }
                    for g in log.get("generations", [])
                ]
                self._send_json({
                    "ok": True,
                    "active_gen": log.get("active_gen", 0),
                    "active_strategy": strat,
                    "active_prompt": sb.load_active_prompt(),
                    "backtest_summary": log.get("backtest_summary"),
                    "generations": list(reversed(gens_compact)),
                    "rollbacks": log.get("rollbacks", [])[:10],
                    "sim_portfolio": {
                        **portfolio,
                        "holdings_val": round(holdings_val, 2),
                        "total_equity": total_eq,
                        "live_cum_return_pct": round((total_eq / max(1.0, float(portfolio.get("initial_cash", 100000.0))) - 1.0) * 100.0, 2),
                        "live_positions": live_pos,
                    },
                    "journals": sb.list_journals(),
                    "weekly_reports": sb.list_weekly_reports(),
                    "evo_trades_history": sb.load_evo_trades_history(),
                    "graduation_readiness": sb.compute_graduation_readiness(portfolio),
                    "knowledge_base": sb.load_knowledge_base(),
                    "llm_status": (
                        json.load(open(os.path.join(sb.EVO_DIR, "llm_status.json"), "r", encoding="utf-8"))
                        if os.path.isfile(os.path.join(sb.EVO_DIR, "llm_status.json"))
                        else None
                    ),
                    "storage_root": sb.EVO_DIR,
                })
                return

            if path == "/api/evolution/prompt":
                gen_id = int((qs.get("gen") or [str(sb.get_active_gen_id())])[0] or 0)
                log = sb.load_evolution_log()
                meta = next((g for g in log.get("generations", []) if int(g["gen_id"]) == gen_id), None)
                if not meta:
                    self._send_json({"ok": False, "error": f"未找到 Gen {gen_id}"}, status=404)
                    return
                txt = sb.load_generation_prompt(gen_id)
                self._send_json({"ok": True, "meta": meta, "prompt": txt})
                return

            if path == "/api/evolution/journal":
                date_str = (qs.get("date") or [""])[0]
                if not date_str:
                    js = sb.list_journals()
                    date_str = js[0]["date"] if js else ""
                txt = sb.read_journal(date_str) if date_str else ""
                self._send_json({"ok": True, "date": date_str, "content": txt})
                return

            if path == "/api/evolution/weekly":
                rep_id = (qs.get("id") or [""])[0]
                if not rep_id:
                    ws = sb.list_weekly_reports()
                    rep_id = ws[0]["id"] if ws else ""
                txt = sb.read_weekly_report(rep_id) if rep_id else ""
                self._send_json({"ok": True, "id": rep_id, "content": txt})
                return

            if path == "/api/prompt/download":
                raw = pb.load_raw_master_prompt().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="ALPHA_SWING_CN_v4_PROMPT.md"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self._serve_static(path)

        except Exception as e:
            traceback.print_exc()
            self._send_json({"ok": False, "error": str(e)}, status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()

            if path == "/api/bind-wechat":
                import subprocess
                import wechat_notifier as wn
                token = str(body.get("pushplus_token") or "").strip()
                gemini_key = str(body.get("gemini_key") or "").strip()
                deepseek_key = str(body.get("deepseek_key") or "").strip()
                if not token and not gemini_key and not deepseek_key:
                    raise ValueError("请至少输入一项密钥 (PushPlus Token / Gemini Key / DeepSeek Key)")
                gh_cmd = r"C:\Users\天天\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"
                repo_slug = "jiec06223-bit/a-share-alpha-os"
                synced = []
                if token:
                    p = subprocess.run([gh_cmd, "secret", "set", "PUSHPLUS_TOKEN", "-R", repo_slug], input=token.encode("utf-8"), capture_output=True)
                    if p.returncode != 0:
                        raise RuntimeError("同步 PUSHPLUS_TOKEN 到 GitHub 失败: " + p.stderr.decode("utf-8", "replace"))
                    synced.append("PUSHPLUS_TOKEN")
                    os.environ["PUSHPLUS_TOKEN"] = token
                    os.environ["DASHBOARD_PUBLIC_URL"] = "https://jiec06223-bit.github.io/a-share-alpha-os/"
                    wn.send_wechat_markdown(
                        "🎉 A-Share Alpha OS 云端微信推送绑定成功！",
                        "- **状态**：已加密写入你的 GitHub 云端仓库 (`jiec06223-bit/a-share-alpha-os`)\n"
                        "- **自动播报时间**：每个交易日 **14:35 尾盘操作决策** + **15:20 收盘净值与策略自进化报告**\n"
                        "- **当前大脑**：`Gen 7 · 弱市超跌冰点狙击`（10万模拟本金）",
                    )
                if gemini_key:
                    pg = subprocess.run([gh_cmd, "secret", "set", "GEMINI_API_KEY", "-R", repo_slug], input=gemini_key.encode("utf-8"), capture_output=True)
                    if pg.returncode != 0:
                        raise RuntimeError("同步 GEMINI_API_KEY 失败: " + pg.stderr.decode("utf-8", "replace"))
                    synced.append("GEMINI_API_KEY")
                if deepseek_key:
                    p2 = subprocess.run([gh_cmd, "secret", "set", "DEEPSEEK_API_KEY", "-R", repo_slug], input=deepseek_key.encode("utf-8"), capture_output=True)
                    if p2.returncode != 0:
                        raise RuntimeError("同步 DEEPSEEK_API_KEY 失败: " + p2.stderr.decode("utf-8", "replace"))
                    synced.append("DEEPSEEK_API_KEY")
                self._send_json({"ok": True, "synced": synced})
                return

            if path == "/api/sync-cloud":
                import sync_from_cloud as sfc
                res = sfc.sync_cloud_evolution()
                self._send_json(res)
                return

            if path == "/api/evolution/rollback":
                target_gen = int(body.get("gen", 0))
                res = sb.rollback_generation(target_gen)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/account":
                st = ss.update_account_config(
                    capital_wan=float(body.get("capital_wan", 10.0)),
                    max_risk_pct=float(body.get("max_risk_per_trade_pct", 2.0)),
                )
                self._send_json({
                    "ok": True,
                    "state": st,
                    "ledger_stats": ss.compute_ledger_stats(st),
                    "open_holdings": ae.evaluate_open_holdings(st),
                })
                return

            if path == "/api/cashday":
                st = ss.log_cash_day(
                    reason=str(body.get("reason", "大盘/漏斗未达开仓标准，执行空仓纪律")),
                    sh_chg=float(body.get("sh_chg", 0.0)),
                    sentiment_temp=float(body.get("sentiment_temp", 50.0)),
                )
                self._send_json({
                    "ok": True,
                    "state": st,
                    "ledger_stats": ss.compute_ledger_stats(st),
                })
                return

            if path == "/api/weights":
                if body.get("reset"):
                    st = ss.reset_weights()
                else:
                    st = ss.update_weights_manual(
                        body.get("weights", {}),
                        body.get("note", "手动调优 ALPHA-SWING-CN 五因子权重"),
                    )
                self._send_json({
                    "ok": True,
                    "state": st,
                    "ledger_stats": ss.compute_ledger_stats(st),
                })
                return

            if path == "/api/predictions":
                pred = ss.add_prediction(body)
                st = ss.load_state()
                self._send_json({
                    "ok": True,
                    "prediction": pred,
                    "state": st,
                    "ledger_stats": ss.compute_ledger_stats(st),
                    "open_holdings": ae.evaluate_open_holdings(st),
                })
                return

            if path == "/api/predictions/settle":
                pred_id = body.get("id", "")
                exit_price = body.get("exit_price")
                attribution = body.get("attribution", "S1_RESONANCE")
                note = body.get("note", "")

                if exit_price is None or float(exit_price) <= 0:
                    st_cur = ss.load_state()
                    rec = next((p for p in st_cur.get("predictions", []) if p["id"] == pred_id), None)
                    if not rec:
                        raise ValueError("未找到该持仓/预测记录")
                    qt = md.fetch_tencent_quotes([rec["symbol"]]).get(rec["symbol"])
                    if not qt:
                        raise ValueError("无法拉取最新实盘价格，请手动输入结算价")
                    exit_price = qt["price"]

                res = ss.settle_prediction_and_evolve(
                    pred_id=pred_id,
                    exit_price=float(exit_price),
                    attribution=attribution,
                    custom_note=note,
                )
                self._send_json({
                    "ok": True,
                    **res,
                    "ledger_stats": ss.compute_ledger_stats(res["state"]),
                    "open_holdings": ae.evaluate_open_holdings(res["state"]),
                })
                return

            self._send_json({"ok": False, "error": f"Unknown POST endpoint: {path}"}, status=404)
        except Exception as e:
            traceback.print_exc()
            self._send_json({"ok": False, "error": str(e)}, status=400)


def main() -> None:
    parser = argparse.ArgumentParser(description="A-Share Alpha OS v4.0 Live Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    args = parser.parse_args()

    srv = ThreadingHTTPServer((args.host, args.port), AlphaRequestHandler)
    print("=======================================================")
    print("  A-Share Alpha OS v4.0 (ALPHA-SWING-CN 小资金稳健中短线)")
    print(f"  URL: http://{args.host}:{args.port}")
    print("=======================================================")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        srv.server_close()


if __name__ == "__main__":
    main()
