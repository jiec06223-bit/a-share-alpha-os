"""
A-Share Alpha OS — 24/7 Cloud Dual-Engine Autonomous Trader, Genetic Strategy Evolver & Static Site Exporter
Designed to run unattended on GitHub Actions (or any Linux/Windows cloud cron) with PC completely off:
1. Pulls real-time A-share market data (Asia/Shanghai UTC+8 clock, auto-skips holidays).
2. Executes simulated T+1 trades at 09:40 & 14:35 on the ¥100,000 paper account.
3. Runs Dual-Engine Self-Evolution at 15:20:
   - Engine 1: Rolling Walk-Forward Genetic Parameter Optimizer (recency-weighted 6m + 35d tournament, works with 0 API keys).
   - Engine 2: Cloud LLM Brain (DeepSeek / Gemini / Qwen / OpenAI) for unrestricted prompt rewriting & deep post-market reflection.
4. Pushes Markdown reports to WeChat (PushPlus / ServerChan / WeChat Work).
5. Compiles serverless static + live-tick dashboard bundle into docs/ for GitHub Pages / Cloudflare Pages.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import datetime as dt
import json
import os
import random
import shutil
import sys
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

import alpha_engine as ae
import backtest_evolve as be
import daily_runner as dr
import llm_client as lc
import market_data as md
import prompt_builder as pb
import server as srv
import sim_broker as sb
import state_store as ss
import tushare_client as tsc
import wechat_notifier as wn

DOCS_DIR = os.path.join(BASE_DIR, "docs")
STATIC_DIR = os.path.join(BASE_DIR, "static")
LLM_STATUS_PATH = os.path.join(sb.EVO_DIR, "llm_status.json")


def load_llm_status() -> Dict[str, Any]:
    if os.path.isfile(LLM_STATUS_PATH):
        try:
            with open(LLM_STATUS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    _, chain_lbl = lc.has_llm_key()
    return {
        "updated_at": "",
        "chain_label": chain_lbl,
        "last_used": "待首次云端调用",
        "fallback_triggered": False,
        "last_attempts": [],
        "deepseek_balance": None,
        "billing_alerts": [],
        "wechat_channels": wn.configured_channels(),
    }


def save_llm_status_and_alert(phase_label: str, ds_balance: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    _, chain_lbl = lc.has_llm_key()
    rep = lc.get_call_report()
    prev = load_llm_status()

    used_p = rep.get("used_provider")
    used_m = rep.get("used_model")
    if used_p:
        last_used = f"{used_p} ({used_m})" + (" [Gemini额度耗尽/异常→已自动切换]" if rep.get("fallback_triggered") else " [免费优先直连]")
    elif rep.get("attempts"):
        last_used = "大模型均未响应 → 已回退纯量化遗传引擎"
    else:
        last_used = prev.get("last_used") or "纯量化遗传引擎"

    alerts = rep.get("billing_alerts") or []
    bal_obj = ds_balance if ds_balance is not None else prev.get("deepseek_balance")

    status = {
        "updated_at": now_cst().strftime("%Y-%m-%d %H:%M:%S CST"),
        "phase": phase_label,
        "chain_label": chain_lbl,
        "last_used": last_used,
        "fallback_triggered": bool(rep.get("fallback_triggered")),
        "last_attempts": rep.get("attempts") or [],
        "deepseek_balance": bal_obj,
        "billing_alerts": alerts,
        "tushare_status": tsc.probe_capabilities(),
        "wechat_channels": wn.configured_channels(),
    }
    os.makedirs(sb.EVO_DIR, exist_ok=True)
    with open(LLM_STATUS_PATH, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)

    # Write GitHub Actions warning annotation & step summary when running in CI
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    summary_lines = [
        f"### A-Share Alpha OS ({phase_label}) · 大脑路由状态",
        f"- **调度链路**：`{chain_lbl}`",
        f"- **本次实际执行**：`{last_used}`",
    ]
    if bal_obj and bal_obj.get("ok"):
        summary_lines.append(f"- **DeepSeek 备用余额**：`{bal_obj.get('symbol', '¥')}{bal_obj.get('total_balance', 0):.2f}` (`{'可用' if bal_obj.get('is_available') else '不可用'}`)")
    if alerts:
        summary_lines.append("")
        summary_lines.append("#### ⚠️ 额度 / 余额充值提醒")
        for a in alerts:
            msg = a.get("message", "")
            url = a.get("top_up_url", "")
            print(f"::warning title=AI API 充值/额度提醒 ({a.get('provider')})::{msg} {url}")
            summary_lines.append(f"- **[{a.get('provider')}]** {msg}" + (f" → [立即充值]({url})" if url else ""))

        # Immediately push WeChat recharge notification (deduplicated per run)
        wc_lines = [f"- **[{a.get('provider')}]** {a.get('message')}" + (f"\n  - 充值入口：{a.get('top_up_url')}" if a.get("top_up_url") else "") for a in alerts]
        wn.send_wechat_markdown("⚠️ 【A股AI提醒】大模型额度/余额告警（请及时充值）", "\n".join(wc_lines))

    if step_summary:
        try:
            with open(step_summary, "a", encoding="utf-8") as sf:
                sf.write("\n".join(summary_lines) + "\n\n")
        except Exception:
            pass

    return status


def now_cst() -> dt.datetime:
    return md.now_cst()


def detect_auto_phase() -> str:
    now = now_cst()
    hm = now.hour * 60 + now.minute
    if hm < 12 * 60 + 30:
        return "morning_0940"
    if hm < 14 * 60 + 58:
        return "afternoon_1435"
    return "review_1520"


def check_trading_day(force: bool = False) -> Dict[str, Any]:
    now = now_cst()
    today_ymd = now.strftime("%Y%m%d")
    today_iso = now.strftime("%Y-%m-%d")
    quotes = md.fetch_tencent_quotes(["sh000001", "sh000300", "sz399006", "sh000852"])
    sh = quotes.get("sh000001", {})
    hs = quotes.get("sh000300", {})
    q_ts = str(sh.get("timestamp", ""))
    q_ymd = q_ts[:8] if len(q_ts) >= 8 else ""
    is_open = (now.weekday() < 5) and (q_ymd == today_ymd)
    return {
        "open": True if force else is_open,
        "real_open": is_open,
        "today": today_iso,
        "quote_date": f"{q_ymd[:4]}-{q_ymd[4:6]}-{q_ymd[6:8]}" if len(q_ymd) == 8 else q_ymd,
        "quotes": quotes,
        "hs300_price": float(hs.get("price", 0.0)),
    }


# ---------------------------------------------------------------------------
# Engine 1: Rolling Walk-Forward Genetic Strategy Optimizer (Zero-API-Key Capable)
# ---------------------------------------------------------------------------

def _score_genome_3split(g: Dict[str, Any], feat: Dict[str, Any]) -> Tuple[float, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """
    Evolution 2.0 3-Split Anti-Overfitting Evaluator across 3-Year BaoStock Pure Main-Board Dataset:
    - Full Multi-Year Cycle (2024 Crash + 924 Super-Bull + 2025 Rotation + 2026 Bear)
    - Out-of-Sample Blind Holdout (Latest 30% of timeline, ~2026 full year)
    - Recent Regime Window (Latest 50 trading days)
    """
    n_days = len(feat["dates"])
    oos_start = max(30, int(n_days * 0.68)) if n_days >= 300 else max(30, n_days - 65)
    rec_start = max(30, n_days - 50)
    m_full = be.simulate_genome(g, feat, warmup=30)
    m_oos = be.simulate_genome(g, feat, warmup=oos_start)
    m_rec = be.simulate_genome(g, feat, warmup=rec_start)
    comp = round(0.42 * m_full["fitness_score"] + 0.36 * m_oos["fitness_score"] + 0.22 * m_rec["fitness_score"], 2)
    return comp, m_full, m_oos, m_rec


def run_rolling_genetic_tournament(
    active_genome: Dict[str, Any],
    portfolio_stats: Dict[str, Any],
    force_refresh_data: bool = False,
) -> Dict[str, Any]:
    """
    Runs a 3-split walk-forward tournament across pure Main-Board (60/00) 3-year multi-cycle data.
    Calibrated for faster doubling under <= 15% max drawdown, 万1.5 min ¥5 fees, and industry mutex.
    """
    dataset = be.fetch_or_load_dataset(force_refresh=force_refresh_data)
    feat = be._precompute_features(dataset)

    base_g = copy.deepcopy(active_genome)
    base_g.pop("active_gen", None)
    base_g.pop("updated_at", None)
    defaults = {
        "style_name": "双子舱全天候主板翻倍策略",
        "max_positions": 2,
        "single_pos_pct": 48,
        "sector_mutex": True,
        "stop_loss_pct": 5.5,
        "take_profit_pct": 22.0,
        "trailing_trigger_pct": 7.5,
        "trailing_dd_pct": 3.2,
        "breakeven_trigger_pct": 4.2,
        "max_hold_days": 15,
        "market_filter": "adaptive_all_weather",
        "ma20_tolerance": 0.988,
        "red_override_breadth": 58.0,
        "entry_mode": "dual_pod_doubler",
        "max_bias5": 4.8,
        "min_vol_ratio": 0.5,
        "min_mom20": 0.0,
        "rs_vs_hs300_min": -99.0,
        "require_ma20_rising": False,
        "max_atr_pct": 4.2,
        "bear_pos_scale": 0.75,
        "rsi_max": 68,
        "score_threshold": 66,
        "exit_on_mkt_break": False,
        "weights": {"macro": 0.20, "sentiment": 0.18, "industry": 0.24, "flow": 0.22, "technical": 0.16},
    }
    for k, v in defaults.items():
        base_g.setdefault(k, copy.deepcopy(v))

    base_comp, base_full, base_oos, base_rec = _score_genome_3split(base_g, feat)

    missed = int(portfolio_stats.get("missed_rally_hits", 0))
    avoided = int(portfolio_stats.get("avoided_drop_hits", 0))

    candidates_patches: List[Tuple[str, Dict[str, Any]]] = [
        ("主板低波双擎跨牛熊复利(3×33%/ATR≤2.6%/同业互斥)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "hybrid",
            "max_positions": 3,
            "single_pos_pct": 33,
            "sector_mutex": True,
            "max_atr_pct": 2.6,
            "min_mom20": 0.0,
            "max_bias5": 3.5,
            "min_vol_ratio": 0.5,
            "rsi_max": 65,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.5,
            "breakeven_trigger_pct": 4.0,
            "take_profit_pct": 15.0,
            "trailing_trigger_pct": 6.5,
            "trailing_dd_pct": 3.0,
            "max_hold_days": 16,
            "bear_pos_scale": 0.80,
            "score_threshold": 61,
            "exit_on_mkt_break": False,
        }),
        ("双子舱主板加速翻倍(2×48%/回撤≤15%)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "dual_pod_doubler",
            "max_positions": 2,
            "single_pos_pct": 48,
            "sector_mutex": True,
            "max_atr_pct": 4.2,
            "min_mom20": -15.0,
            "max_bias5": 4.8,
            "min_vol_ratio": 0.5,
            "rsi_max": 68,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.5,
            "breakeven_trigger_pct": 4.2,
            "take_profit_pct": 24.0,
            "trailing_trigger_pct": 8.0,
            "trailing_dd_pct": 3.5,
            "max_hold_days": 15,
            "bear_pos_scale": 0.75,
            "score_threshold": 66,
            "exit_on_mkt_break": False,
        }),
        ("双子舱三核均衡翻倍(3×33%/同业互斥)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "dual_pod_doubler",
            "max_positions": 3,
            "single_pos_pct": 33,
            "sector_mutex": True,
            "max_atr_pct": 4.0,
            "min_mom20": -15.0,
            "max_bias5": 4.5,
            "min_vol_ratio": 0.5,
            "rsi_max": 67,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.2,
            "breakeven_trigger_pct": 4.0,
            "take_profit_pct": 22.0,
            "trailing_trigger_pct": 7.5,
            "trailing_dd_pct": 3.2,
            "max_hold_days": 15,
            "bear_pos_scale": 0.80,
            "score_threshold": 66,
            "exit_on_mkt_break": False,
        }),
        ("主板低波机构高胜率复利(3×33%/ATR≤2.6%)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "low_vol_steady",
            "max_positions": 3,
            "single_pos_pct": 33,
            "sector_mutex": True,
            "max_atr_pct": 2.6,
            "min_mom20": 0.0,
            "max_bias5": 2.0,
            "min_vol_ratio": 0.45,
            "rsi_max": 65,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.2,
            "breakeven_trigger_pct": 4.0,
            "take_profit_pct": 16.0,
            "trailing_trigger_pct": 6.5,
            "trailing_dd_pct": 3.0,
            "max_hold_days": 16,
            "bear_pos_scale": 0.85,
            "score_threshold": 65,
            "exit_on_mkt_break": False,
        }),
        ("主板双核重拳低波+顺风主升(2×48%)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "regime_dual_alpha",
            "max_positions": 2,
            "single_pos_pct": 48,
            "sector_mutex": True,
            "max_atr_pct": 3.6,
            "min_mom20": 0.0,
            "max_bias5": 3.8,
            "min_vol_ratio": 0.5,
            "rsi_max": 66,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.2,
            "breakeven_trigger_pct": 4.0,
            "take_profit_pct": 18.0,
            "trailing_trigger_pct": 7.0,
            "trailing_dd_pct": 3.2,
            "max_hold_days": 15,
            "bear_pos_scale": 0.80,
            "score_threshold": 66,
            "exit_on_mkt_break": False,
        }),
        ("全天候三核低波+牛市领涨(3×33%)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "regime_dual_alpha",
            "max_positions": 3,
            "single_pos_pct": 33,
            "sector_mutex": True,
            "max_atr_pct": 3.5,
            "min_mom20": 0.0,
            "max_bias5": 3.8,
            "min_vol_ratio": 0.5,
            "rsi_max": 66,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 5.0,
            "breakeven_trigger_pct": 4.0,
            "take_profit_pct": 15.0,
            "trailing_trigger_pct": 6.5,
            "trailing_dd_pct": 3.0,
            "max_hold_days": 14,
            "bear_pos_scale": 0.80,
            "score_threshold": 66,
            "exit_on_mkt_break": False,
        }),
        ("恐慌错杀均值回归反抽(2×45%/BIAS5≤-4%)", {
            "market_filter": "adaptive_all_weather",
            "entry_mode": "panic_snapback",
            "max_positions": 2,
            "single_pos_pct": 45,
            "sector_mutex": True,
            "max_atr_pct": 6.0,
            "min_mom20": -35.0,
            "max_bias5": -4.0,
            "min_vol_ratio": 0.4,
            "rsi_max": 38,
            "rs_vs_hs300_min": -99.0,
            "require_ma20_rising": False,
            "stop_loss_pct": 6.5,
            "breakeven_trigger_pct": 4.2,
            "take_profit_pct": 11.0,
            "trailing_trigger_pct": 6.0,
            "trailing_dd_pct": 2.8,
            "max_hold_days": 8,
            "bear_pos_scale": 0.80,
            "score_threshold": 68,
            "exit_on_mkt_break": False,
        }),
        ("主板强RS趋势领涨(2×48%/顺风出击)", {
            "market_filter": "ma20_slope_or_breadth",
            "ma20_tolerance": 0.992,
            "red_override_breadth": 58.0,
            "entry_mode": "rs_leader_pullback",
            "max_positions": 2,
            "single_pos_pct": 48,
            "sector_mutex": True,
            "rs_vs_hs300_min": 5.0,
            "require_ma20_rising": True,
            "max_atr_pct": 4.2,
            "breakeven_trigger_pct": 4.5,
            "bear_pos_scale": 0.5,
            "stop_loss_pct": 5.0,
            "take_profit_pct": 24.0,
            "trailing_trigger_pct": 8.5,
            "trailing_dd_pct": 3.8,
            "max_hold_days": 12,
            "min_vol_ratio": 0.95,
            "score_threshold": 64,
        }),
    ]

    if missed > avoided:
        candidates_patches.append(("纠偏踏空·适度降低准入阈值", {
            "score_threshold": max(55, int(base_g["score_threshold"]) - 4),
            "max_bias5": min(11.0, float(base_g["max_bias5"]) + 1.5),
            "entry_mode": "hybrid",
        }))
    else:
        candidates_patches.append(("强化避险·收紧回撤门控", {
            "score_threshold": min(72, int(base_g["score_threshold"]) + 3),
            "stop_loss_pct": max(3.8, round(float(base_g["stop_loss_pct"]) - 0.6, 1)),
            "exit_on_mkt_break": True,
        }))

    # Add 3 reproducible date-seeded random genetic perturbations
    rng = random.Random(int(now_cst().strftime("%Y%m%d")))
    for idx in range(1, 4):
        rw = {
            "macro": rng.uniform(0.12, 0.28),
            "sentiment": rng.uniform(0.12, 0.26),
            "industry": rng.uniform(0.15, 0.32),
            "flow": rng.uniform(0.18, 0.32),
            "technical": rng.uniform(0.12, 0.24),
        }
        s_rw = sum(rw.values())
        rw = {k: round(v / s_rw, 2) for k, v in rw.items()}
        rw["flow"] = round(rw["flow"] + (1.0 - sum(rw.values())), 2)
        candidates_patches.append((f"遗传随机突变子代#{idx}", {
            "stop_loss_pct": rng.choice([4.0, 4.5, 5.0, 5.5, 6.0]),
            "take_profit_pct": rng.choice([12.0, 15.0, 18.0, 22.0]),
            "trailing_trigger_pct": rng.choice([5.0, 6.0, 7.0, 8.5]),
            "trailing_dd_pct": rng.choice([2.5, 3.0, 3.5, 4.2]),
            "max_hold_days": rng.choice([6, 8, 10, 14]),
            "breakeven_trigger_pct": rng.choice([0.0, 4.0, 4.5, 5.0]),
            "rs_vs_hs300_min": rng.choice([-2.0, 2.0, 4.0, 6.0]),
            "require_ma20_rising": rng.choice([True, False]),
            "bear_pos_scale": rng.choice([0.5, 0.7, 0.85, 1.0]),
            "market_filter": rng.choice(["adaptive_all_weather", "ma20_slope_or_breadth", "trend_or_rebound"]),
            "entry_mode": rng.choice(["dual_pod_doubler", "low_vol_steady", "regime_dual_alpha", "rs_leader_pullback"]),
            "score_threshold": rng.choice([63, 65, 67]),
            "weights": rw,
        }))

    best_label = base_g["style_name"]
    best_g = base_g
    best_comp = base_comp
    best_full = base_full
    best_oos = base_oos
    best_rec = base_rec
    tested_rows = []

    for label, patch in candidates_patches:
        cand = copy.deepcopy(base_g)
        cand.update(patch)
        if "weights" in patch:
            cand["weights"] = copy.deepcopy(patch["weights"])
        cand["style_name"] = label
        comp, mf, mo, mr = _score_genome_3split(cand, feat)
        tested_rows.append({
            "label": label,
            "comp_fitness": comp,
            "full_ret_pct": mf["total_return_pct"],
            "full_alpha_pct": mf["alpha_vs_hs300_pct"],
            "full_wr_pct": mf["win_rate_pct"],
            "full_pf": mf["profit_factor"],
            "full_dd_pct": mf["max_drawdown_pct"],
            "oos_ret_pct": mo["total_return_pct"],
            "oos_pf": mo["profit_factor"],
            "recent_35d_ret_pct": mr["total_return_pct"],
            "recent_35d_dd_pct": mr["max_drawdown_pct"],
            "regime_breakdown": mf.get("regime_breakdown"),
        })
        # STRICT 3-SPLIT GUARD: 3-Year MaxDD must stay within user's -15.0% limit AND OOS PF >= 1.15!
        dd_ok = (mf["max_drawdown_pct"] >= -15.0) and (mr["max_drawdown_pct"] >= base_rec["max_drawdown_pct"] - 4.0)
        oos_ok = (mo["profit_factor"] >= 1.15) or (mo["total_return_pct"] > base_oos["total_return_pct"])
        if dd_ok and oos_ok and comp > best_comp:
            best_label, best_g, best_comp, best_full, best_oos, best_rec = label, cand, comp, mf, mo, mr

    tested_rows.sort(key=lambda x: x["comp_fitness"], reverse=True)
    beat_margin = round(best_comp - base_comp, 2)
    should_promote = (best_g is not base_g) and (beat_margin >= 1.5)

    mutations = []
    if best_g is not base_g:
        for k in best_g:
            if k != "style_name" and best_g[k] != base_g.get(k):
                mutations.append(f"`{k}`: `{base_g.get(k)}` → `{best_g[k]}`")

    return {
        "should_promote": should_promote,
        "beat_margin": beat_margin,
        "base_comp_fitness": base_comp,
        "base_full_metrics": {k: v for k, v in base_full.items() if k not in ("equity_curve", "sample_trades")},
        "base_oos_metrics": {k: v for k, v in base_oos.items() if k not in ("equity_curve", "sample_trades")},
        "base_recent_metrics": {k: v for k, v in base_rec.items() if k not in ("equity_curve", "sample_trades")},
        "best_label": best_label,
        "best_genome": best_g,
        "best_comp_fitness": best_comp,
        "best_full_metrics": {k: v for k, v in best_full.items() if k not in ("equity_curve", "sample_trades")},
        "best_oos_metrics": {k: v for k, v in best_oos.items() if k not in ("equity_curve", "sample_trades")},
        "best_recent_metrics": {k: v for k, v in best_rec.items() if k not in ("equity_curve", "sample_trades")},
        "mutations": mutations,
        "top_tested": tested_rows[:5],
    }


# ---------------------------------------------------------------------------
# Serverless GitHub Pages Static Snapshot Compiler (docs/)
# ---------------------------------------------------------------------------

def export_cloud_site() -> str:
    """
    Exports static frontend (index.html, styles.css, app.js, .nojekyll) plus
    a comprehensive cloud_snapshot.json into docs/ so GitHub Pages / Cloudflare Pages
    renders the entire 5-tab live dashboard without needing a running Python server.
    """
    os.makedirs(DOCS_DIR, exist_ok=True)
    for fname in ("index.html", "styles.css", "app.js"):
        src = os.path.join(STATIC_DIR, fname)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(DOCS_DIR, fname))

    with open(os.path.join(DOCS_DIR, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")

    ov = srv.build_live_overview(include_funnel=True)
    log = sb.load_evolution_log()
    portfolio = sb.load_portfolio()
    strat = sb.load_active_strategy()
    today_str = now_cst().strftime("%Y-%m-%d")

    # Enrich simulated open positions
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

    # Embed all generations' full prompt text & diff so Prompt Evolution Tree works 100% offline/static
    gen_prompts: Dict[str, Any] = {}
    gens_compact = []
    for g in log.get("generations", []):
        gid = int(g["gen_id"])
        gen_prompts[str(gid)] = {
            "meta": g,
            "prompt": sb.load_generation_prompt(gid),
        }
        gens_compact.append({
            "gen_id": gid,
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
        })

    # Embed latest 20 daily journals + weekly reports + active gen's verified trade history
    journals_meta = sb.list_journals()[:20]
    journal_contents = {j["date"]: sb.read_journal(j["date"]) for j in journals_meta}
    weekly_meta = sb.list_weekly_reports()[:12]
    weekly_contents = {w["id"]: sb.read_weekly_report(w["id"]) for w in weekly_meta}

    evo_trades_history = sb.load_evo_trades_history()
    if (not evo_trades_history or int(evo_trades_history.get("gen_id", -1)) != int(log.get("active_gen", 0))) and os.path.isfile(be.HIST_CACHE_PATH):
        try:
            evo_trades_history = be.export_evo_trades_history(gen_id=log.get("active_gen", 0), strat=strat)
        except Exception as e:
            print(f"[CloudAutonomy] Warning: export_evo_trades_history skipped: {e}")

    # Pre-score top 10 radar/held stocks so Tab 2 K-line & 5-factor radar work seamlessly on static Pages!
    pre_syms = []
    for p in live_pos:
        if p["symbol"] not in pre_syms:
            pre_syms.append(p["symbol"])
    for item in (ov.get("funnel", {}).get("all_radar") or [])[:10]:
        if item["symbol"] not in pre_syms:
            pre_syms.append(item["symbol"])
    for anchor in ("sh600900", "sz002463", "sh600036"):
        if anchor not in pre_syms:
            pre_syms.append(anchor)
    pre_syms = pre_syms[:12]

    stock_snapshots: Dict[str, Any] = {}

    def _snap_one(sym: str):
        try:
            b = md.get_stock_bundle(sym)
            return sym, ae.score_stock(
                b, ov["macro"], ov["sectors"], ov["state"]["weights"],
                ov["market_gate"], ov["state"].get("account_config"),
            )
        except Exception:
            return sym, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for sym, analysis in ex.map(_snap_one, pre_syms):
            if analysis:
                stock_snapshots[sym] = analysis
                stock_snapshots[analysis["code"]] = analysis

    llm_ok, engine_label = lc.has_llm_key()
    llm_status = load_llm_status()
    ts_status = tsc.probe_capabilities()
    llm_status["tushare_status"] = ts_status
    print(f"[CloudAutonomy] Tushare Pro status: {ts_status.get('summary')}")
    default_prompt = pb.build_dynamic_prompt("scan_now", ov["state"], ov)

    snapshot = {
        "ok": True,
        "cloud_mode": True,
        "generated_at": now_cst().strftime("%Y-%m-%d %H:%M:%S CST"),
        "engine_label": engine_label,
        "llm_enabled": llm_ok,
        "llm_status": llm_status,
        "tushare_status": ts_status,
        "wechat_channels": wn.configured_channels(),
        "overview": ov,
        "funnel_response": {
            "ok": True,
            "market_gate": ov["market_gate"],
            "macro": ov["macro"],
            "funnel": ov["funnel"],
            "picks": ov["funnel"]["all_radar"],
        },
        "evolution": {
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
            "journals": journals_meta,
            "weekly_reports": weekly_meta,
            "evo_trades_history": evo_trades_history,
            "graduation_readiness": sb.compute_graduation_readiness(portfolio),
            "knowledge_base": sb.load_knowledge_base(),
            "llm_status": llm_status,
            "storage_root": "GitHub Cloud Auto-Sync (evolution/)",
        },
        "gen_prompts": gen_prompts,
        "journal_contents": journal_contents,
        "weekly_contents": weekly_contents,
        "stock_snapshots": stock_snapshots,
        "default_prompt": default_prompt,
    }

    snap_path = os.path.join(DOCS_DIR, "cloud_snapshot.json")
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False)
    print(f"[CloudAutonomy] Exported static GitHub Pages bundle -> {snap_path} ({os.path.getsize(snap_path) // 1024} KB)")
    return snap_path


# ---------------------------------------------------------------------------
# Phase Execution Orchestrators
# ---------------------------------------------------------------------------

def run_morning_0940(force: bool = False) -> Dict[str, Any]:
    mkt = check_trading_day(force=force)
    if not mkt["open"]:
        print(f"[09:40] Market closed ({mkt['today']}, latest quote {mkt['quote_date']}). Skipping.")
        return {"status": "SKIPPED_HOLIDAY", **mkt}

    today = mkt["today"]
    strat = sb.load_active_strategy()
    portfolio = sb.load_portfolio()
    pos_list = dr._enrich_positions(portfolio, strat, today)
    executed_sells = []

    for pos in pos_list:
        if pos["sellable_shares"] <= 0 or pos.get("limit_down_locked"):
            continue
        sigs = [s for s in pos.get("signals", []) if any(k in s for k in ("刚性止损", "保本止损", "移动止盈", "目标止盈", "最大持股"))]
        if sigs:
            try:
                res = sb.execute_sell(
                    symbol=pos["symbol"],
                    price=float(pos["current_price"]),
                    reason=f"09:40早盘风控自动触发: {'; '.join(sigs)}",
                    trade_date=today,
                    quote=pos.get("live_quote"),
                    slippage_pct=0.1,
                )
                executed_sells.append(res["fill"])
            except Exception as e:
                print(f"[09:40] Sell blocked/skipped ({pos['symbol']}): {e}")

    export_cloud_site()

    if executed_sells or pos_list:
        lines = [
            f"- **时间**：`{today} 09:40` (Gen {sb.get_active_gen_id()})",
            f"- **上证指数**：`{mkt['quotes'].get('sh000001', {}).get('price', '--')}` (`{mkt['quotes'].get('sh000001', {}).get('change_pct', 0):+.2f}%`)",
        ]
        if executed_sells:
            for s in executed_sells:
                lines.append(f"- **⚡ 自动卖出**：`{s['name']}({s['code']})` 成交价 `{s['price']}` × `{s['shares']}股`，盈亏 **`¥{s['realized_pnl']:+.2f}` (`{s['realized_pct']:+.2f}%`)** — {s['reason']}")
        else:
            for p in pos_list:
                lines.append(f"- **持仓正常持有**：`{p['name']}({p['code']})` 现价 `{p['current_price']}`，浮盈 `{p['pnl_pct']:+.2f}%` (止损 `{p['stop_loss']}`)")
        wn.send_wechat_markdown(f"【A股AI早盘盯盘】{'卖出' + str(len(executed_sells)) + '笔' if executed_sells else '持仓正常'}", "\n".join(lines))

    return {"status": "OK", "phase": "morning_0940", "sells": executed_sells}


def run_intraday_guard(force: bool = False) -> Dict[str, Any]:
    """
    Lightweight 10:30 / 13:30 intraday stop-loss & trailing-profit guard.
    When cash-only (no positions), exits immediately in <1s with 0 LLM spend and 0 git noise.
    """
    portfolio = sb.load_portfolio()
    if not portfolio.get("positions"):
        print("[IntradayGuard] No open positions -> fast exit (0 cost).")
        return {"status": "NO_POSITIONS_FAST_EXIT", "phase": "intraday_guard", "sells": []}

    mkt = check_trading_day(force=force)
    if not mkt["open"]:
        print(f"[IntradayGuard] Market closed ({mkt['today']}). Skipping.")
        return {"status": "SKIPPED_HOLIDAY", **mkt}

    today = mkt["today"]
    strat = sb.load_active_strategy()
    pos_list = dr._enrich_positions(portfolio, strat, today)
    executed_sells = []
    ts_hm = now_cst().strftime("%H:%M")

    for pos in pos_list:
        if pos["sellable_shares"] <= 0 or pos.get("limit_down_locked"):
            continue
        sigs = [s for s in pos.get("signals", []) if any(k in s for k in ("刚性止损", "保本止损", "移动止盈", "目标止盈"))]
        if sigs:
            try:
                res = sb.execute_sell(
                    symbol=pos["symbol"],
                    price=float(pos["current_price"]),
                    reason=f"{ts_hm}盘中风控及时触发: {'; '.join(sigs)}",
                    trade_date=today,
                    quote=pos.get("live_quote"),
                    slippage_pct=0.12,
                )
                executed_sells.append(res["fill"])
            except Exception as e:
                print(f"[IntradayGuard] Sell blocked ({pos['symbol']}): {e}")

    if executed_sells:
        export_cloud_site()
    return {"status": "OK", "phase": "intraday_guard", "sells": executed_sells}


def run_afternoon_1435(force: bool = False) -> Dict[str, Any]:
    mkt = check_trading_day(force=force)
    if not mkt["open"]:
        print(f"[14:35] Market closed ({mkt['today']}, latest quote {mkt['quote_date']}). Skipping.")
        return {"status": "SKIPPED_HOLIDAY", **mkt}

    today = mkt["today"]
    strat = sb.load_active_strategy()
    portfolio = sb.load_portfolio()
    gen_id = sb.get_active_gen_id()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        f_idx = ex.submit(md.get_indices_and_turnover)
        f_br = ex.submit(md.get_market_breadth)
        f_sec = ex.submit(md.get_sectors_and_flows)
        f_news = ex.submit(md.get_news_feed)
        idx_d, breadth, sectors, news = f_idx.result(), f_br.result(), f_sec.result(), f_news.result()

    macro = ae.analyze_macro_and_sentiment(idx_d, breadth, sectors, news)
    gate = ae.evaluate_market_gate(macro, idx_d, breadth, ss.compute_ledger_stats(ss.load_state()))

    # 1. Check existing T+1 sellable positions first (with breakeven & limit-down lock realism)
    pos_list = dr._enrich_positions(portfolio, strat, today)
    executed_sells = []
    for pos in pos_list:
        if pos["sellable_shares"] <= 0 or pos.get("limit_down_locked"):
            continue
        sigs = [s for s in pos.get("signals", []) if any(k in s for k in ("刚性止损", "保本止损", "移动止盈", "目标止盈", "最大持股"))]
        if not sigs and strat.get("exit_on_mkt_break") and gate["light"] == "RED" and breadth["up_ratio"] < 32.0:
            sigs = ["大盘红灯破位保护离场"]
        if sigs:
            try:
                res = sb.execute_sell(
                    pos["symbol"], float(pos["current_price"]),
                    f"14:35尾盘风控卖出: {'; '.join(sigs)}",
                    trade_date=today, quote=pos.get("live_quote"), slippage_pct=0.1,
                )
                executed_sells.append(res["fill"])
                portfolio = res["portfolio"]
            except Exception as e:
                print(f"[14:35] Sell blocked ({pos['symbol']}): {e}")

    pos_list = dr._enrich_positions(portfolio, strat, today)
    max_positions = int(strat.get("max_positions", 2))
    open_slots = max(0, max_positions - len(pos_list))
    cands = dr._score_live_candidates(strat, portfolio, macro, sectors, breadth, gate)

    # Dynamic strategy-driven market gate (CLOSING THE AI PROMPT-TO-EXECUTION LOOP!)
    # Reads evolved ma20_tolerance & red_override_breadth directly from active_strategy.json,
    # while keeping a hard nuclear-crash circuit breaker (limit_down >= 25 or up_ratio < 24% or COOLING_3D).
    mkt_filter = str(strat.get("market_filter", "trend_or_rebound"))
    ma20_tol = float(strat.get("ma20_tolerance", 0.985) or 0.985)
    red_override_br = float(strat.get("red_override_breadth", 58.0) or 58.0)
    sh_p = float(macro.get("sh_price") or 0.0)
    sh_ma20 = float(macro.get("sh_ma20") or 0.0)
    sh_near_ma20 = (sh_p >= sh_ma20 * ma20_tol) if (sh_p > 0 and sh_ma20 > 0) else bool(macro.get("above_ma20"))
    nuclear_crash = (
        gate.get("breaker_code") == "COOLING_3D"
        or int(breadth.get("limit_down_non_st", 0)) >= 25
        or float(breadth.get("up_ratio", 50.0)) < 24.0
        or macro.get("phase_code") == "P5"  # >78° climax: never chase
    )
    if nuclear_crash:
        mkt_ok = False
    elif mkt_filter == "adaptive_all_weather":
        mkt_ok = float(breadth["up_ratio"]) >= 24.0
    elif mkt_filter == "none":
        mkt_ok = breadth["up_ratio"] >= 35.0
    elif mkt_filter in ("trend_or_rebound", "ma20_slope_or_breadth"):
        mkt_ok = sh_near_ma20 or (float(breadth["up_ratio"]) >= red_override_br)
    elif mkt_filter == "breadth_gt_40":
        mkt_ok = float(breadth["up_ratio"]) >= 40.0 and gate["light"] != "RED"
    else:
        mkt_ok = sh_near_ma20 and gate["light"] != "RED"

    score_thresh = float(strat.get("score_threshold", 62.0))
    max_bias5 = float(strat.get("max_bias5", 8.5))
    max_atr_pct = float(strat.get("max_atr_pct", 99.0) or 99.0)
    min_vr = float(strat.get("min_vol_ratio", 0.85) or 0.85)
    min_mom20 = float(strat.get("min_mom20", -2.0) if strat.get("min_mom20") is not None else -2.0)
    rs_min = float(strat.get("rs_vs_hs300_min", -99.0) if strat.get("rs_vs_hs300_min") is not None else -99.0)
    req_ma20_rising = bool(strat.get("require_ma20_rising", False))
    rsi_max = float(strat.get("rsi_max", 75.0))
    entry_mode = str(strat.get("entry_mode", ""))
    sector_mutex = bool(strat.get("sector_mutex", True))

    kb = sb.refresh_stock_memory(portfolio)
    blacklisted_syms = set(kb.get("stock_blacklist") or [])
    held_inds = {p.get("industry") or be.INDUSTRY_MAP.get(p["symbol"], "") for p in pos_list}
    held_inds.discard("")

    # Filter cands for Main-Board permission, blacklist, industry mutex & intraday VWAP trap protection!
    cands = [
        c for c in cands
        if md.is_tradable_main_board(c["symbol"], c["name"])
        and c["symbol"] not in blacklisted_syms
        and not c.get("intraday_trap", False)
        and (not sector_mutex or not c.get("industry") or c.get("industry") not in held_inds)
    ]

    quant_eligible = [
        c for c in cands
        if c["affordable_lots"] >= 1
        and c["mine_penalty"] == 0
        and bool(c.get("above_vwap", True))
        and c["alpha_score"] >= score_thresh
        and c["bias5"] <= max_bias5
        and float(c.get("atr_pct", 3.5)) <= max_atr_pct
        and c["rsi14"] <= rsi_max
        and float(c.get("vol_ratio", 1.0)) >= min_vr
        and float(c.get("pct_20d", 0.0)) >= min_mom20
        and float(c.get("rs_vs_hs300_20d", 0.0)) >= rs_min
        and (not req_ma20_rising or bool(c.get("ma20_rising")))
        and (entry_mode != "low_vol_steady" or (bool(c.get("above_ma20")) and float(c.get("upper_shadow_pct", 0.0)) <= 2.4))
    ]

    executed_buys = []
    cash_reason = ""
    lc.reset_call_report()
    llm_ok, engine_lbl = lc.has_llm_key()
    llm_responded = False

    if open_slots > 0 and mkt_ok and cands:
        if llm_ok:
            sys_p = sb.load_active_prompt()
            usr_p = json.dumps({
                "task": "14:35尾盘模拟实盘下单决策。请严格按照你当前进化代际的提示词与策略参数，结合实时炸板率、昨日连板溢价率、公告排雷与相对强度 RS，决定是否买入候选标的（必须 affordable_lots >= 1 且无重大公告雷）或坚决空仓。只返回严格 JSON。",
                "date": today,
                "cash": portfolio["cash"],
                "open_slots": open_slots,
                "active_strategy_params": strat,
                "market": {
                    "regime": macro["regime_name"],
                    "sentiment_temp": macro["sentiment_temp"],
                    "phase": macro["phase_name"],
                    "gate": gate["light_label"],
                    "sh_price": sh_p,
                    "sh_ma20": sh_ma20,
                    "up_ratio": breadth["up_ratio"],
                    "median_chg": breadth["median_chg"],
                    "broken_limit_rate": breadth.get("broken_limit_rate", 0.0),
                    "sealed_vs_broken": f"{breadth.get('sealed_limit_up', 0)}/{breadth.get('broken_limit_up', 0)}",
                    "yesterday_lianban_chg": breadth.get("yesterday_lianban_chg", 0.0),
                    "relay_health": breadth.get("relay_health", ""),
                    "net_sector_flow_yi": macro["net_sector_flow_yi"],
                },
                "quant_shortlist": quant_eligible[:5],
                "all_top_candidates": cands[:6],
                "required_json_schema": {
                    "action": "BUY or CASH",
                    "buys": [{"symbol": "sz002463", "lots": 2, "stop_loss": 75.0, "target_price": 88.0, "pattern": "形态名", "reason": "具体买入逻辑"}],
                    "cash_reason": "若空仓请写具体原因",
                },
            }, ensure_ascii=False)
            decision = lc.call_llm_json(sys_p, usr_p)
            if decision:
                llm_responded = True
                used_rep = lc.get_call_report()
                used_tag = f"{used_rep['used_provider']}({used_rep['used_model']})" if used_rep.get("used_provider") else engine_lbl
                if decision.get("action") == "BUY":
                    cand_map = {c["symbol"]: c for c in cands}
                    for b_item in (decision.get("buys") or [])[:open_slots]:
                        sym = md.normalize_symbol(str(b_item.get("symbol", "")))
                        c_info = cand_map.get(sym)
                        if not c_info or c_info["affordable_lots"] < 1 or not md.is_tradable_main_board(sym, c_info["name"]):
                            continue
                        if sector_mutex and c_info.get("industry") and c_info.get("industry") in held_inds:
                            continue
                        lots = min(int(b_item.get("lots") or c_info["affordable_lots"]), c_info["affordable_lots"])
                        if lots < 1:
                            continue
                        try:
                            res = sb.execute_buy(
                                symbol=sym, code=c_info["code"], name=c_info["name"], price=c_info["price"],
                                lots=lots,
                                stop_loss=float(b_item.get("stop_loss") or c_info["suggested_stop"]),
                                target_price=float(b_item.get("target_price") or c_info["suggested_target"]),
                                reason=str(b_item.get("reason") or f"{used_tag} 尾盘VWAP之上共振买入"),
                                pattern=str(b_item.get("pattern") or c_info["swing_pattern"]),
                                trade_date=today,
                                industry=str(c_info.get("industry") or ""),
                            )
                            if c_info.get("industry"):
                                held_inds.add(c_info["industry"])
                            executed_buys.append(res["fill"])
                            portfolio = res["portfolio"]
                        except Exception as e:
                            print(f"[14:35] Buy skipped ({sym}): {e}")
                else:
                    cash_reason = str(decision.get("cash_reason") or f"{used_tag} 评估风险收益比不足，保持空仓")

        # Fallback / Quantitative execution if no LLM key (or ALL LLMs failed/out of quota) and quant_eligible exists
        if (not llm_ok or not llm_responded) and not executed_buys and quant_eligible:
            for c_info in quant_eligible[:min(open_slots, 1)]:
                try:
                    res = sb.execute_buy(
                        symbol=c_info["symbol"], code=c_info["code"], name=c_info["name"], price=c_info["price"],
                        lots=c_info["affordable_lots"],
                        stop_loss=c_info["suggested_stop"],
                        target_price=c_info["suggested_target"],
                        reason=f"量化引擎(Gen {gen_id})评分 {c_info['alpha_score']} 达标(站稳VWAP) · {c_info['flow_note']}",
                        pattern=c_info["swing_pattern"],
                        trade_date=today,
                        industry=str(c_info.get("industry") or ""),
                    )
                    executed_buys.append(res["fill"])
                    portfolio = res["portfolio"]
                except Exception as e:
                    print(f"[14:35] Quant buy skipped: {e}")

    ds_bal = lc.check_deepseek_balance() if lc.get_call_report().get("fallback_triggered") or lc.get_call_report().get("billing_alerts") else None
    llm_st = save_llm_status_and_alert("afternoon_1435", ds_balance=ds_bal)

    if not executed_buys and not portfolio.get("positions"):
        if not cash_reason:
            if not mkt_ok:
                cash_reason = f"大盘门控未放行 ({gate['light_label']} · 情绪 {macro['sentiment_temp']}° {macro['phase_name']} · 上涨占比 {breadth['up_ratio']}%)"
            else:
                cash_reason = f"活跃候选池未出现同时满足 Score≥{score_thresh}、0排雷、BIAS5≤{max_bias5}% 且可买≥1手的极品买点"
        sb.log_shadow_cash_day(cash_reason, mkt["hs300_price"], cands[:3], trade_date=today)

    export_cloud_site()

    # WeChat 14:35 Push
    sh_q = mkt["quotes"].get("sh000001", {})
    md_lines = [
        f"- **日期 / 大脑**：`{today} 14:35` · **Gen {gen_id}** ({llm_st['last_used']})",
        f"- **大盘与情绪**：上证 `{sh_q.get('price', '--')}` (`{sh_q.get('change_pct', 0):+.2f}%`) ｜ `{gate['light_label']}` ｜ `{macro['sentiment_temp']}° {macro['phase_name']}`",
        f"- **市场宽度**：上涨 `{breadth['up_count']}` ({breadth['up_ratio']}%) / 下跌 `{breadth['down_count']}` ｜ 中位数 `{breadth['median_chg']:+.2f}%`",
    ]
    if executed_buys:
        for b in executed_buys:
            md_lines.append(f"- **🟢 今日模拟买入**：**`{b['name']}({b['code']})`** 现价 `{b['price']}` × `{b['shares']}股` (耗资 `¥{-b['net_amount']:,.0f}`)，止损 `{b['stop_loss']}`，目标 `{b['target_price']}`\n  - 理由：{b['reason']}")
    elif executed_sells:
        for s in executed_sells:
            md_lines.append(f"- **🔴 今日模拟卖出**：**`{s['name']}({s['code']})`** `{s['price']}` × `{s['shares']}股`，盈亏 `¥{s['realized_pnl']:+.2f}` (`{s['realized_pct']:+.2f}%`)")
    else:
        md_lines.append(f"- **🛡️ 今日尾盘指令**：**继续空仓 / 持币观望**\n  - 原因：{cash_reason or '持仓未达调仓条件'}")
    md_lines.append(f"- **账户可用现金**：`¥{portfolio['cash']:,.2f}`")

    title_act = f"买入{executed_buys[0]['name']}" if executed_buys else (f"卖出{len(executed_sells)}笔" if executed_sells else "空仓观望")
    wn.send_wechat_markdown(f"【A股AI 14:35决策】{title_act} (Gen {gen_id})", "\n".join(md_lines))

    return {"status": "OK", "phase": "afternoon_1435", "buys": executed_buys, "sells": executed_sells, "cash_reason": cash_reason}


def run_review_1520(force: bool = False) -> Dict[str, Any]:
    mkt = check_trading_day(force=force)
    if not mkt["open"]:
        print(f"[15:20] Market closed ({mkt['today']}, latest quote {mkt['quote_date']}). Skipping.")
        return {"status": "SKIPPED_HOLIDAY", **mkt}

    today = mkt["today"]
    portfolio = sb.load_portfolio()
    strat = sb.load_active_strategy()
    old_gen_id = sb.get_active_gen_id()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        f_idx = ex.submit(md.get_indices_and_turnover)
        f_br = ex.submit(md.get_market_breadth)
        f_sec = ex.submit(md.get_sectors_and_flows)
        f_news = ex.submit(md.get_news_feed)
        idx_d, breadth, sectors, news = f_idx.result(), f_br.result(), f_sec.result(), f_news.result()

    macro = ae.analyze_macro_and_sentiment(idx_d, breadth, sectors, news)
    gate = ae.evaluate_market_gate(macro, idx_d, breadth, ss.compute_ledger_stats(ss.load_state()))

    # 1. Settle shadow watch & daily NAV
    syms = set(p["symbol"] for p in portfolio.get("positions", []))
    for sw in portfolio.get("shadow_watch", []):
        if not sw.get("evaluated"):
            for c in sw.get("candidates", []):
                syms.add(c["symbol"])
    live_q = md.fetch_tencent_quotes(list(syms)) if syms else {}
    hs_price = mkt["hs300_price"]

    newly_eval_shadow = sb.evaluate_shadow_watch(live_q, hs_price, today)
    today_trades = [t for t in portfolio.get("trades", []) if t.get("date") == today]
    act_sum = f"成交{len(today_trades)}笔" if today_trades else ("持仓过夜" if portfolio.get("positions") else "空仓避险")
    nav_res = sb.record_daily_nav(today, live_q, hs_price, act_sum)
    portfolio = nav_res["portfolio"]
    nav_pt = nav_res["nav_point"]

    # 1b. P2 Auto-Rollback Safety Valve (if live gen suffered >=3 consecutive losses or -5% drawdown)
    auto_rb = sb.check_and_auto_rollback()
    if auto_rb:
        print(f"[15:20] AUTO-ROLLBACK TRIGGERED: {auto_rb['note']}")
        strat = sb.load_active_strategy()
        old_gen_id = sb.get_active_gen_id()

    graduation = sb.compute_graduation_readiness(portfolio)
    kb = sb.refresh_stock_memory(portfolio)

    # Check minimum observation cooldown (prevent daily random thrashing when 0 new closed trades)
    evo_log = sb.load_evolution_log()
    gens_all = evo_log.get("generations") or []
    cur_gen_entry = next((g for g in gens_all if int(g.get("gen_id", -1)) == int(old_gen_id)), {})
    days_since_last_evo = 99
    if cur_gen_entry.get("date_label"):
        try:
            d_last = dt.datetime.strptime(str(cur_gen_entry["date_label"])[:10], "%Y-%m-%d")
            d_now = dt.datetime.strptime(today[:10], "%Y-%m-%d")
            days_since_last_evo = max(0, (d_now - d_last).days)
        except Exception:
            pass
    in_cooldown = (days_since_last_evo < int(kb.get("min_cooldown_days", 3))) and (len(today_trades) == 0)

    # 2. Engine 1: Rolling Walk-Forward Genetic Tournament (3-Year BaoStock Pure Main-Board 108-stock universe, incremental update)
    print("[15:20] Running Engine 1: 3-Split Multi-Year Main-Board Genetic Tournament...")
    quant_res = run_rolling_genetic_tournament(strat, portfolio["stats"], force_refresh_data=False)
    # During cooldown, only promote if candidate achieves a decisive structural breakthrough (beat_margin >= 8.0)
    if in_cooldown and quant_res["beat_margin"] < 8.0:
        quant_res["should_promote"] = False

    # 3. Engine 2: Cloud LLM Self-Reflection & Backtest-Gated Evolution (Evolution 2.0)
    lc.reset_call_report()
    ds_bal = lc.check_deepseek_balance()
    llm_ok, engine_lbl = lc.has_llm_key()
    evolved_entry = None
    gate_rejection_note = ""
    journal_md = ""

    if llm_ok:
        print(f"[15:20] Running Engine 2: Cloud LLM Self-Evolution 2.0 ({engine_lbl})...")
        cur_prompt = sb.load_active_prompt()
        llm_input = json.dumps({
            "date": today,
            "current_gen": old_gen_id,
            "in_observation_cooldown": in_cooldown,
            "auto_rollback_event": auto_rb,
            "graduation_readiness": graduation,
            "knowledge_base": {
                "account_hard_rules": kb.get("account_hard_rules", []),
                "falsified_hypotheses": (kb.get("falsified_hypotheses") or [])[:8],
                "stock_blacklist": kb.get("stock_blacklist", []),
            },
            "current_strategy": strat,
            "nav_point": nav_pt,
            "portfolio_stats": portfolio["stats"],
            "today_trades": today_trades,
            "recent_closed_trades": [t for t in portfolio.get("trades", []) if t.get("side") == "SELL"][:8],
            "shadow_verdicts_today": newly_eval_shadow,
            "market_close": {
                "regime": macro["regime_name"],
                "sentiment_temp": macro["sentiment_temp"],
                "phase": macro["phase_name"],
                "gate": gate["light_label"],
                "up_count": breadth["up_count"],
                "down_count": breadth["down_count"],
                "median_chg": breadth["median_chg"],
                "lu_non_st": breadth["limit_up_non_st"],
                "ld_non_st": breadth["limit_down_non_st"],
                "broken_limit_rate": breadth.get("broken_limit_rate", 0.0),
                "yesterday_lianban_chg": breadth.get("yesterday_lianban_chg", 0.0),
                "relay_health": breadth.get("relay_health", ""),
                "hk_tech_chg": macro.get("hk_tech_chg", 0.0),
                "amount_yi": idx_d["total_amount_yi"],
                "net_sector_flow_yi": macro["net_sector_flow_yi"],
                "top_industries": [x["name"] for x in sectors["industries"][:4]],
            },
            "quant_genetic_tournament": quant_res,
            "instructions": (
                "你是绑定真实实盘账户约束的 A 股进化 2.0 量化基金经理！硬约束：100%纯沪深主板(60/00)、万1.5不免五、支持券商条件单、同行业互斥、最大回撤严控≤15%、追求更快复利翻倍！\n"
                "1) 严禁重复 knowledge_base.falsified_hypotheses 中已被证伪的错误修改！\n"
                "2) 注意：你提交的任何 new_params 都会在上线前自动进入【3年跨牛熊三段回测验算门禁】——若3年回撤超过 -15.0% 或综合适应度不如当前策略，系统会自动拦截驳回并记入证伪库！因此只有在 in_observation_cooldown=false 且确有实证提升（如采纳锦标赛优胜基因）时才设 should_evolve: true。\n"
                "3) 无论是否升级代数，都必须输出详实深刻的中文复盘日记 daily_journal_md（若有持仓，必须在日记末尾附上明日券商条件单精确触发价）。\n"
                "请只输出合法 JSON 对象，字段包含: should_evolve (bool), summary (str), lessons (list[str]), mutations (list[str]), new_params (dict), new_prompt_md (str), daily_journal_md (str)。"
            ),
        }, ensure_ascii=False)
        evo_resp = lc.call_llm_json(
            "你是完全自主进化且严守样本外实证门禁的A股主板量化基金经理，严格输出 JSON。",
            f"当前激活提示词全文：\n{cur_prompt}\n\n今日收盘数据包：\n{llm_input}",
            temperature=0.25,
            timeout=95,
        )
        if evo_resp:
            journal_md = str(evo_resp.get("daily_journal_md") or "").strip()
            if evo_resp.get("should_evolve") and str(evo_resp.get("new_prompt_md") or "").strip() and not auto_rb:
                merged_params = copy.deepcopy(quant_res["best_genome"] if quant_res["should_promote"] else strat)
                merged_params.pop("active_gen", None)
                merged_params.pop("updated_at", None)
                if isinstance(evo_resp.get("new_params"), dict):
                    merged_params.update(evo_resp["new_params"])

                # MANDATORY PRE-COMMIT 3-SPLIT BACKTEST VERIFICATION GATE!
                ds_check = be.fetch_or_load_dataset(force_refresh=False)
                feat_check = be._precompute_features(ds_check)
                cand_comp, cand_full, cand_oos, _ = _score_genome_3split(merged_params, feat_check)
                min_acceptable_comp = quant_res["base_comp_fitness"] + (0.8 if not quant_res["should_promote"] else 0.0)
                if cand_full["max_drawdown_pct"] < -15.0 or cand_oos["profit_factor"] < 1.10 or cand_comp < min_acceptable_comp:
                    why_rej = (
                        f"3年回测验算未过关：综合适应度 {cand_comp} (需≥{min_acceptable_comp:.2f})，"
                        f"3年回撤 {cand_full['max_drawdown_pct']}% (红线-15%)，盲测PF {cand_oos['profit_factor']} (红线1.10)。"
                    )
                    sb.record_falsified_hypothesis(
                        hypothesis=str(evo_resp.get("summary") or f"{today} LLM参数提案")[:90],
                        why_rejected=why_rej,
                        date_str=today,
                    )
                    gate_rejection_note = f"🛡️ **进化2.0回测门禁已自动拦截未达标改参**：{why_rej}（已记入永久证伪记忆库 `knowledge_base.json`，保留更优策略）"
                    print(f"[15:20] {gate_rejection_note}")
                else:
                    evolved_entry = sb.evolve_generation(
                        new_prompt_md=str(evo_resp["new_prompt_md"]).strip(),
                        new_params=merged_params,
                        summary=str(evo_resp.get("summary") or f"{today} 双擎收盘复盘通过3年门禁自主进化"),
                        lessons=[str(x) for x in (evo_resp.get("lessons") or [])[:5]] or ["通过3年跨周期三段回测门禁，持续提升胜率与翻倍效率"],
                        mutations=[str(x) for x in (evo_resp.get("mutations") or quant_res["mutations"])[:6]],
                        source="live",
                        metrics=cand_full,
                        kept=True,
                        date_label=today,
                    )

    # Pure Quantitative Auto-Evolution (when no LLM key or LLM skipped while Quant found clear winner)
    if evolved_entry is None and quant_res["should_promote"]:
        best_g = quant_res["best_genome"]
        bm = quant_res["best_full_metrics"]
        rm = quant_res["best_recent_metrics"]
        next_gen_num = max((int(g["gen_id"]) for g in sb.load_evolution_log().get("generations", [])), default=0) + 1
        bm_with_dates = {
            **bm,
            "test_start": bm.get("test_start", "近6个月"),
            "test_end": today,
            "test_days": bm.get("test_days", 130),
        }
        lessons = [
            f"滚动遗传锦标赛（近6月42% + 近35日58%近期权重）从 12 组突变子代中筛出新优胜策略「{best_g['style_name']}」，综合适应度提升 +{quant_res['beat_margin']}。",
            f"近35日近期体制表现：收益 {rm['total_return_pct']:+.2f}%（超额 {rm['alpha_vs_hs300_pct']:+.2f}%，最大回撤 {rm['max_drawdown_pct']}%）；全6月累计超额 {bm['alpha_vs_hs300_pct']:+.2f}%。",
        ]
        if newly_eval_shadow:
            lessons.append("影子决策反馈：" + "；".join(s.get("detail", "") for s in newly_eval_shadow[:2]))

        new_prompt_txt = be._build_chinese_prompt(next_gen_num, best_g, bm_with_dates, lessons, quant_res["mutations"])
        evolved_entry = sb.evolve_generation(
            new_prompt_md=new_prompt_txt,
            new_params=best_g,
            summary=f"{today} 量化遗传引擎自主晋升 [{best_g['style_name']}] (适应度 +{quant_res['beat_margin']})",
            lessons=lessons,
            mutations=quant_res["mutations"],
            source="live",
            metrics=bm,
            kept=True,
            date_label=today,
        )

    active_gen_now = sb.get_active_gen_id()
    llm_st = save_llm_status_and_alert("review_1520", ds_balance=ds_bal)
    bal_line = ""
    if ds_bal and ds_bal.get("ok"):
        bal_line = f" ｜ DeepSeek 备用余额 `{ds_bal.get('symbol', '¥')}{ds_bal.get('total_balance', 0):.2f}`"
    alert_block = ""
    if llm_st.get("billing_alerts"):
        alert_block = "\n\n> **⚠️ 额度/余额充值提醒**：\n" + "\n".join(
            f"> - [{a['provider']}] {a['message']} ({a.get('top_up_url', '')})" for a in llm_st["billing_alerts"]
        )

    # Build comprehensive daily journal if LLM didn't write one
    if not journal_md:
        sh_idx = next((x for x in idx_d["indices"] if x["symbol"] == "sh000001"), {})
        cyb_idx = next((x for x in idx_d["indices"] if x["symbol"] == "sz399006"), {})
        top_t = "\n".join(
            f"  - `{r['label']}`：综合适应度 `{r['comp_fitness']}` ｜ 近35日 `{r['recent_35d_ret_pct']:+.2f}%` (DD `{r['recent_35d_dd_pct']}%`) ｜ 6月超额 `{r['full_alpha_pct']:+.2f}%`"
            for r in quant_res["top_tested"]
        )
        shadow_md = "\n".join(f"- `{s['date']}`：{s['detail']}" for s in newly_eval_shadow) or "- 今日暂无到期需核验的历史影子记录。"
        evo_md = (
            f"✅ **已自动进化至 `Gen {evolved_entry['gen_id']}`（{evolved_entry['style_name']}）**\n- 摘要：{evolved_entry['summary']}\n- 参数突变：{', '.join(evolved_entry['mutations']) or '微调'}"
            if evolved_entry
            else f"🛡️ **保持当前最优 `Gen {active_gen_now}`**（12 组挑战子代最高提升 `{quant_res['beat_margin']:+.2f}`，未超防过拟合晋升阈值 `+1.20`，拒绝无效频繁改写）"
        )
        journal_md = f"""# AI 云端自主复盘与策略进化日记 · {today}

> **大脑路由**：`{llm_st['last_used']}`{bal_line} ｜ **当前激活代数**：`Gen {active_gen_now}`
> **模拟总资产**：`¥{nav_pt['equity']:,.2f}`（现金 `¥{nav_pt['cash']:,.2f}` / 持仓 `¥{nav_pt['holdings_val']:,.2f}`）
> **累计收益率**：**`{nav_pt['cum_return_pct']:+.2f}%`** vs 同期沪深300 **`{nav_pt['hs300_cum_pct']:+.2f}%`**{alert_block}

---

## 一、今日收盘大盘与资金全景
- **指数表现**：上证 `{sh_idx.get('price', '--')} ({sh_idx.get('change_pct', 0):+.2f}%)` ｜ 创业板 `{cyb_idx.get('price', '--')} ({cyb_idx.get('change_pct', 0):+.2f}%)` ｜ 沪深300 `{hs_price} ({nav_pt['hs300_cum_pct']:+.2f}%)`
- **情绪与宽度**：`{macro['sentiment_temp']}° {macro['phase_name']}` ｜ `{gate['light_label']}` ｜ 上涨 `{breadth['up_count']}` (`{breadth['up_ratio']}%`) vs 下跌 `{breadth['down_count']}` ｜ 中位数 `{breadth['median_chg']:+.2f}%` ｜ 涨停 `{breadth['limit_up_non_st']}` / 跌停 `{breadth['limit_down_non_st']}`
- **量能与主力流向**：两市成交 `{idx_d['total_amount_yi']} 亿` ｜ 头部行业主力净流 `{macro['net_sector_flow_yi']:+.2f} 亿` ｜ 领涨主线：`{'、'.join(x['name'] for x in sectors['industries'][:4])}`

---

## 二、今日交易与影子决策复核
- **今日操作**：`{act_sum}`（成交 `{len(today_trades)}` 笔）
{shadow_md}

---

## 三、滚动遗传锦标赛与自主进化结论
{evo_md}

### 今日测试 Top 5 候选策略子代：
{top_t}
"""

    # Append LLM routing, auto-rollback notice, backtest-gate notice, conditional orders & weekly review
    if gate_rejection_note:
        journal_md = f"> {gate_rejection_note}\n\n" + journal_md
    if auto_rb:
        journal_md = f"> 🚨 **{auto_rb['note']}**\n\n" + journal_md

    # Append copy-ready Broker Conditional Order Cards whenever positions are open!
    open_pos_after = dr._enrich_positions(sb.load_portfolio(), sb.load_active_strategy(), today)
    if open_pos_after:
        co_lines = ["\n---\n\n## 📲 明日券商条件单精确挂单参数卡（支持自动止损 / 回落止盈）"]
        for p_item in open_pos_after:
            co = p_item.get("conditional_orders") or {}
            so = co.get("stop_order") or {}
            to = co.get("trailing_order") or {}
            tg = co.get("target_order") or {}
            co_lines.extend([
                f"### `{p_item['name']} ({p_item['code']})` · 持仓 `{p_item['shares']}股` · 成本 `{p_item['avg_cost']}` · 现价 `{p_item['current_price']}`",
                f"- **状态**：{co.get('status_note', '')}",
                f"- **① {so.get('type', '止损条件单')}**：`{so.get('trigger_cond', '')}` → 委托 `{so.get('entrust_price', '')}`（{so.get('note', '')}）",
                f"- **② {to.get('type', '回落止盈条件单')}**：`{to.get('trigger_cond', '')}` → 委托 `{to.get('entrust_price', '')}`",
                f"- **③ {tg.get('type', '目标止盈单')}**：`{tg.get('trigger_cond', '')}` → 委托 `{tg.get('entrust_price', '')}`",
            ])
        journal_md = journal_md.rstrip() + "\n" + "\n".join(co_lines) + "\n"

    if "大脑路由" not in journal_md:
        journal_md = journal_md.rstrip() + f"\n\n---\n> **本次大脑实际调用**：`{llm_st['last_used']}`{bal_line}{alert_block}\n"

    # P2 Weekly Health Check & Graduation Scorecard (Fridays or Dec 31)
    now_dt = now_cst()
    if now_dt.weekday() == 4 or (now_dt.month == 12 and now_dt.day == 31):
        st_p = portfolio.get("stats") or {}
        chk_lines = "\n".join(
            f"- {'✅' if c['passed'] else '⏳'} **{c['label']}**：当前 `{c['current']}`"
            for c in graduation["checks"]
        )
        weekly_md = f"""
---

## 📊 周度策略体检与实盘毕业进度（{today}）
- **当前毕业评级**：**{graduation['verdict']}**（进度 `{graduation['progress_pct']}%`）
- **机会成本金额归因**：空仓规避亏损约 **`¥{st_p.get('avoided_loss_yuan', 0):,.0f}`**（{st_p.get('avoided_drop_hits', 0)}次）｜ 踏空错失收益约 **`¥{st_p.get('missed_gain_yuan', 0):,.0f}`**（{st_p.get('missed_rally_hits', 0)}次）
- **当前激活策略**：`Gen {active_gen_now}`（`{sb.load_active_strategy().get('style_name', '')}`）{bal_line}

### 上真钱实盘 6 项硬毕业指标：
{chk_lines}
"""
        journal_md = journal_md.rstrip() + "\n" + weekly_md
        wk_dir = os.path.join(sb.EVO_DIR, "weekly_reports")
        os.makedirs(wk_dir, exist_ok=True)
        wk_name = now_dt.strftime("%Y-W%W.md")
        with open(os.path.join(wk_dir, wk_name), "w", encoding="utf-8") as wf:
            wf.write(f"# A股云端自进化周报 · {today}\n" + weekly_md)

    journal_path = sb.write_journal(today, journal_md, append=False)
    export_cloud_site()

    # Push 15:20 WeChat Evolution Report
    evo_badge = f"🧬 进化至 Gen {evolved_entry['gen_id']}" if evolved_entry else f"保持 Gen {active_gen_now}"
    wc_lines = [
        f"- **日期 / 大脑**：`{today} 15:20` · `{llm_st['last_used']}`{bal_line}",
        f"- **模拟仓总资产**：**`¥{nav_pt['equity']:,.2f}`** (`{nav_pt['cum_return_pct']:+.2f}%` vs 沪深300 `{nav_pt['hs300_cum_pct']:+.2f}%`)",
        f"- **今日盘面**：`{macro['sentiment_temp']}° {macro['phase_name']}` ｜ `{gate['light_label']}` ｜ 中位数 `{breadth['median_chg']:+.2f}%`",
        f"- **进化结果**：**{evo_badge}**" + (f" — `{evolved_entry['style_name']}`" if evolved_entry else "（当前参数在近期窗口仍为最优）"),
    ]
    if newly_eval_shadow:
        wc_lines.append(f"- **影子复核**：{newly_eval_shadow[0].get('detail', '')}")
    wn.send_wechat_markdown(f"【A股AI收盘进化】净值¥{nav_pt['equity']:,.0f} | {evo_badge}", "\n".join(wc_lines))

    return {
        "status": "OK",
        "phase": "review_1520",
        "date": today,
        "nav_point": nav_pt,
        "evolved": bool(evolved_entry),
        "active_gen": active_gen_now,
        "llm_status": llm_st,
        "quant_tournament": {
            "should_promote": quant_res["should_promote"],
            "beat_margin": quant_res["beat_margin"],
            "best_label": quant_res["best_label"],
        },
        "journal_path": journal_path,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="A-Share Alpha OS 24/7 Cloud Autonomous Runner")
    parser.add_argument("--phase", choices=["auto", "morning_0940", "intraday_guard", "afternoon_1435", "review_1520", "export_only"], default="auto")
    parser.add_argument("--force", action="store_true", help="Run even if market is closed / weekend / holiday")
    args = parser.parse_args()

    if args.phase == "export_only":
        path = export_cloud_site()
        print(json.dumps({"ok": True, "exported": path}, ensure_ascii=False))
        return

    phase = detect_auto_phase() if args.phase == "auto" else args.phase
    print(f"[CloudAutonomy] Starting phase={phase} at {now_cst().strftime('%Y-%m-%d %H:%M:%S CST')} (force={args.force})")

    if phase == "morning_0940":
        res = run_morning_0940(force=args.force)
    elif phase == "intraday_guard":
        res = run_intraday_guard(force=args.force)
    elif phase == "afternoon_1435":
        res = run_afternoon_1435(force=args.force)
    else:
        res = run_review_1520(force=args.force)

    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
