"""
A-Share Alpha OS — Persistent State, Small-Capital Risk Breaker & Self-Evolution Engine (v4.0)
Manages ALPHA-SWING-CN v4.0 weights, small-capital account config, drawdown circuit breaker,
live 1~3 swing holdings ledger, cash-day avoidance tracking, and automatic weight evolution.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import uuid
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATE_PATH = os.path.join(DATA_DIR, "alpha_state.json")

_LOCK = threading.Lock()

# ALPHA-SWING-CN v4.0 default weights tailored for small-capital steady mid-short swing (2~10d)
DEFAULT_WEIGHTS = {
    "macro": 0.22,      # 大盘体制门控共振
    "sentiment": 0.18,  # 市场与个股情绪周期
    "industry": 0.22,   # 行业主线与景气持续性
    "flow": 0.23,       # 主力资金合力与盘口
    "technical": 0.15,  # 中短线均线与筹码安全度
}

ATTRIBUTION_MAP = {
    "S1_RESONANCE": {
        "label": "S1 中短线共振逻辑兑现（盈利强化）",
        "factor": "positive",
        "patch": "正向验证当前大盘门控与中短线击球形态有效，坚守『以损定仓 + 浮盈+5%移成本止损』纪律。",
    },
    "E1_MACRO": {
        "label": "E1 大盘门控误判（应空仓未空仓）",
        "factor": "macro",
        "patch": "收紧大盘红绿灯开关，两市缩量跌破均线或中位数走弱时坚决亮红灯空仓。",
    },
    "E2_SENTIMENT": {
        "label": "E2 情绪周期错位（高潮追高/退潮接刀）",
        "factor": "sentiment",
        "patch": "严格执行情绪>78°只卖不买、退潮期空仓保命，绝不逆情绪硬接后排。",
    },
    "E3_INDUSTRY": {
        "label": "E3 行业伪主线/量化一日游",
        "factor": "industry",
        "patch": "只做近5日资金持续流入且板块宽度>60%的真主线，坚决过滤小作文一日游。",
    },
    "E4_FLOW": {
        "label": "E4 资金假突破/量化早盘诱多",
        "factor": "flow",
        "patch": "规避早盘脉冲拉升与高位放量滞涨，优先等均线缩量回踩或14:30尾盘资金确认。",
    },
    "E5_TECH": {
        "label": "E5 买点乖离过高/位置欠佳",
        "factor": "technical",
        "patch": "严守 BIAS5 <= 9% 纪律，中短线只在启动初期或5日/10日线附近低吸拿先手。",
    },
    "E6_MINE": {
        "label": "E6 排雷盲区/止损纪律失守",
        "factor": None,
        "patch": "严守单笔最大亏损<=总资金2%与紧止损铁律，严禁亏损补仓摊平，避开业绩雷窗口亏损股。",
    },
}


def _default_state() -> Dict[str, Any]:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "version": "v4.0",
        "iteration_count": 0,
        "updated_at": now,
        "account_config": {
            "capital_wan": 10.0,            # 实盘本金 10 万元
            "max_risk_per_trade_pct": 2.4,  # 适配 15% 最大回撤预算与翻倍目标
            "max_holdings": 2,              # 万1.5不免五最优单笔≥3.34万 -> 聚焦 2~3 只主板核心
            "single_pos_cap_pct": 48.0,
            "main_board_only": True,        # 仅限沪深主板 (60/00)，禁买创业板(300)/科创板(688)/北交所
            "commission_rate": 0.00015,     # 万1.5 不免五
            "supports_conditional_orders": True,
            "max_drawdown_tolerance_pct": 15.0,
        },
        "weights": dict(DEFAULT_WEIGHTS),
        "rule_patches": [
            {
                "id": "patch-v4-1",
                "version": "v4.0",
                "time": now,
                "rule": "小资金保本第一：大盘亮红灯或全市场筛不出 AlphaScore>=75 且盈亏比>=2:1 的零雷标的时，坚决空仓休息。",
                "source": "ALPHA-SWING-CN v4.0 基线",
            },
            {
                "id": "patch-v4-2",
                "version": "v4.0",
                "time": now,
                "rule": "中短线纪律：以损定仓锁死单笔亏<=总资金2%；浮盈+5%移止损至成本保本，+10%减半锁利，剩余沿5/10日线持有。",
                "source": "ALPHA-SWING-CN v4.0 基线",
            },
            {
                "id": "patch-v4-3",
                "version": "v4.0",
                "time": now,
                "rule": "反量化收割：存量轮动市(M3)放弃早盘脉冲追高，主攻【形态①主线核心回踩】与【形态③14:30尾盘确定性建仓】。",
                "source": "ALPHA-SWING-CN v4.0 基线",
            },
        ],
        "changelog": [
            {
                "version": "v4.0",
                "time": now,
                "summary": "升级至 ALPHA-SWING-CN v4.0：小资金稳健中短线(2~10日) + 每日大盘红绿灯开关(买/空仓直出) + 以损定仓 + 回撤自动熔断。",
                "weights": dict(DEFAULT_WEIGHTS),
            }
        ],
        "predictions": [],
        "cash_days": [],  # 记录“空仓避险日”日志
    }


def _normalize_weights(w: Dict[str, float]) -> Dict[str, float]:
    keys = ["macro", "sentiment", "industry", "flow", "technical"]
    clamped = {k: max(0.10, min(0.35, float(w.get(k, DEFAULT_WEIGHTS[k])))) for k in keys}
    total = sum(clamped.values())
    norm = {k: round(clamped[k] / total, 4) for k in keys}
    diff = round(1.0 - sum(norm.values()), 4)
    if abs(diff) > 0:
        top_k = max(keys, key=lambda k: norm[k])
        norm[top_k] = round(norm[top_k] + diff, 4)
    return norm


def load_state() -> Dict[str, Any]:
    with _LOCK:
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(STATE_PATH):
            st = _default_state()
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=2)
            return st
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                st = json.load(f)
            # Seamless migration from v3.x to v4.0
            if str(st.get("version", "")).startswith("v3.") and not st.get("predictions"):
                st = _default_state()
                with open(STATE_PATH, "w", encoding="utf-8") as f:
                    json.dump(st, f, ensure_ascii=False, indent=2)
                return st
            st.setdefault("account_config", _default_state()["account_config"])
            st.setdefault("cash_days", [])
            st.setdefault("weights", dict(DEFAULT_WEIGHTS))
            return st
        except Exception:
            return _default_state()


def save_state(state: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        os.makedirs(DATA_DIR, exist_ok=True)
        state["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        return state


def update_account_config(capital_wan: float, max_risk_pct: float = 2.0) -> Dict[str, Any]:
    st = load_state()
    cfg = st.setdefault("account_config", _default_state()["account_config"])
    cfg["capital_wan"] = round(max(0.5, min(5000.0, float(capital_wan))), 2)
    cfg["max_risk_per_trade_pct"] = round(max(0.5, min(3.5, float(max_risk_pct))), 2)
    return save_state(st)


def log_cash_day(reason: str, sh_chg: float, sentiment_temp: float) -> Dict[str, Any]:
    st = load_state()
    today = dt.datetime.now().strftime("%Y-%m-%d")
    days: List[Dict[str, Any]] = st.setdefault("cash_days", [])
    days = [d for d in days if d.get("date") != today]
    days.insert(
        0,
        {
            "date": today,
            "time": dt.datetime.now().strftime("%H:%M:%S"),
            "reason": reason,
            "sh_chg": sh_chg,
            "sentiment_temp": sentiment_temp,
        },
    )
    st["cash_days"] = days[:90]
    return save_state(st)


def update_weights_manual(new_weights: Dict[str, float], note: str = "手动调优中短线因子权重") -> Dict[str, Any]:
    st = load_state()
    norm = _normalize_weights(new_weights)
    st["weights"] = norm
    st["iteration_count"] = int(st.get("iteration_count", 0)) + 1
    st["version"] = f"v4.{st['iteration_count']}"
    st.setdefault("changelog", []).insert(
        0,
        {
            "version": st["version"],
            "time": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "summary": note,
            "weights": dict(norm),
        },
    )
    st["changelog"] = st["changelog"][:35]
    return save_state(st)


def reset_weights() -> Dict[str, Any]:
    return update_weights_manual(DEFAULT_WEIGHTS, "重置为 ALPHA-SWING-CN v4.0 小资金中短线基准权重")


def add_prediction(payload: Dict[str, Any]) -> Dict[str, Any]:
    st = load_state()
    entry = float(payload.get("entry_price", 0))
    pred = {
        "id": str(uuid.uuid4())[:8],
        "created_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "symbol": payload.get("symbol", ""),
        "code": payload.get("code", ""),
        "name": payload.get("name", ""),
        "pattern": payload.get("pattern", "形态① 趋势回踩低吸"),
        "entry_price": entry,
        "target_price": float(payload.get("target_price", round(entry * 1.12, 2))),
        "stop_price": float(payload.get("stop_price", round(entry * 0.955, 2))),
        "breakeven_trigger": round(entry * 1.05, 2) if entry > 0 else 0.0,
        "half_trim_trigger": round(entry * 1.10, 2) if entry > 0 else 0.0,
        "position_pct": float(payload.get("position_pct", 20.0)),
        "alpha_score": float(payload.get("alpha_score", 0)),
        "grade": payload.get("grade", ""),
        "regime": payload.get("regime", ""),
        "factor_scores": payload.get("factor_scores", {}),
        "thesis": payload.get("thesis", ""),
        "status": "OPEN",
        "exit_price": None,
        "return_pct": None,
        "account_impact_pct": None,
        "outcome": None,
        "attribution": None,
        "settled_at": None,
    }
    st.setdefault("predictions", []).insert(0, pred)
    st["predictions"] = st["predictions"][:200]
    save_state(st)
    return pred


def settle_prediction_and_evolve(
    pred_id: str,
    exit_price: float,
    attribution: str,
    custom_note: str = "",
) -> Dict[str, Any]:
    st = load_state()
    preds: List[Dict[str, Any]] = st.get("predictions", [])
    target = next((p for p in preds if p["id"] == pred_id), None)
    if not target:
        raise ValueError(f"未找到持仓/预测记录: {pred_id}")

    entry = float(target.get("entry_price") or 0)
    pos_pct = float(target.get("position_pct") or 20.0)
    ret_pct = round((exit_price - entry) / entry * 100, 2) if entry > 0 else 0.0
    acct_impact = round(ret_pct * (pos_pct / 100.0), 2)
    outcome = "WIN" if ret_pct > 0.5 else ("FLAT" if abs(ret_pct) <= 0.5 else "LOSS")

    target["exit_price"] = round(exit_price, 3)
    target["return_pct"] = ret_pct
    target["account_impact_pct"] = acct_impact
    target["outcome"] = outcome
    target["attribution"] = attribution
    target["settled_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    target["status"] = "SETTLED"
    if custom_note:
        target["review_note"] = custom_note

    # Bounded adaptive weight evolution
    weights = dict(st.get("weights", DEFAULT_WEIGHTS))
    attr_info = ATTRIBUTION_MAP.get(attribution, ATTRIBUTION_MAP["E6_MINE"])
    delta_summary = ""

    if outcome == "LOSS":
        factor = attr_info.get("factor")
        if factor in weights:
            weights[factor] = round(weights[factor] + 0.03, 4)
            for k in weights:
                if k != factor:
                    weights[k] = round(weights[k] - 0.0075, 4)
            delta_summary = f"复盘亏损({ret_pct:+.2f}%, 账户影响 {acct_impact:+.2f}%)，归因[{attr_info['label']}] → 提升 `{factor}` 权重 +3%，强化过滤约束。"
        else:
            weights["macro"] = round(weights["macro"] + 0.015, 4)
            weights["flow"] = round(weights["flow"] + 0.015, 4)
            delta_summary = f"复盘亏损({ret_pct:+.2f}%)，归因[{attr_info['label']}] → 强化大盘门控与资金风控，写入止损排雷补丁。"
    elif outcome == "WIN":
        fs = target.get("factor_scores") or {}
        if fs:
            best_f = max(weights.keys(), key=lambda k: float(fs.get(k, 50)))
            weights[best_f] = round(weights[best_f] + 0.015, 4)
            delta_summary = f"复盘盈利({ret_pct:+.2f}%, 账户贡献 {acct_impact:+.2f}%)，正向强化最高贡献因子 `{best_f}` (+1.5%)。"
        else:
            delta_summary = f"复盘盈利({ret_pct:+.2f}%)，中短线筛选规则验证有效。"
    else:
        delta_summary = f"复盘保本/持平({ret_pct:+.2f}%)，保持权重稳健。"

    new_weights = _normalize_weights(weights)
    st["weights"] = new_weights
    st["iteration_count"] = int(st.get("iteration_count", 0)) + 1
    st["version"] = f"v4.{st['iteration_count']}"

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    patch_text = custom_note.strip() if custom_note.strip() else attr_info["patch"]
    if outcome == "LOSS" or custom_note.strip():
        st.setdefault("rule_patches", []).insert(
            0,
            {
                "id": f"patch-{str(uuid.uuid4())[:6]}",
                "version": st["version"],
                "time": now,
                "rule": f"[{target['name']} {ret_pct:+.1f}%] {patch_text}",
                "source": attr_info["label"],
            },
        )
        st["rule_patches"] = st["rule_patches"][:15]

    st.setdefault("changelog", []).insert(
        0,
        {
            "version": st["version"],
            "time": now,
            "summary": f"[{target['name']}] {delta_summary}",
            "weights": dict(new_weights),
        },
    )
    st["changelog"] = st["changelog"][:35]

    save_state(st)
    return {
        "prediction": target,
        "state": st,
        "evolution_summary": delta_summary,
    }


def compute_ledger_stats(state: Dict[str, Any]) -> Dict[str, Any]:
    preds = state.get("predictions", [])
    settled = [p for p in preds if p.get("status") == "SETTLED"]
    wins = [p for p in settled if p.get("outcome") == "WIN"]
    losses = [p for p in settled if p.get("outcome") == "LOSS"]
    win_rate = round(len(wins) / len(settled) * 100, 1) if settled else 0.0
    avg_win = round(sum(p["return_pct"] for p in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(abs(p["return_pct"]) for p in losses) / len(losses), 2) if losses else 0.0
    profit_factor = round(avg_win / avg_loss, 2) if avg_loss > 0 else (round(avg_win, 2) if avg_win > 0 else 0.0)
    cum_ret = round(sum(p.get("account_impact_pct") if p.get("account_impact_pct") is not None else (p.get("return_pct") or 0.0) * 0.25 for p in settled), 2)

    # Compute weekly & monthly account drawdown for circuit breaker
    now = dt.datetime.now()
    week_ago = now - dt.timedelta(days=7)
    month_ago = now - dt.timedelta(days=30)
    week_pnl = 0.0
    month_pnl = 0.0
    for p in settled:
        ts_str = p.get("settled_at") or p.get("created_at") or ""
        try:
            ts = dt.datetime.strptime(ts_str[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
        imp = float(p.get("account_impact_pct") if p.get("account_impact_pct") is not None else (p.get("return_pct") or 0.0) * 0.25)
        if ts >= week_ago:
            week_pnl += imp
        if ts >= month_ago:
            month_pnl += imp

    week_pnl = round(week_pnl, 2)
    month_pnl = round(month_pnl, 2)
    if month_pnl <= -7.0:
        breaker_code = "COOLING_3D"
        breaker_label = "🔴 月回撤触发熔断 (强制空仓冷静3日)"
        breaker_cap_mult = 0.0
    elif week_pnl <= -4.0:
        breaker_code = "HALF_POS"
        breaker_label = "🟡 周回撤触发降仓 (仓位上限减半)"
        breaker_cap_mult = 0.5
    else:
        breaker_code = "NORMAL"
        breaker_label = "🟢 风控正常 · 弹药健康"
        breaker_cap_mult = 1.0

    # Per-pattern performance breakdown
    pattern_stats: Dict[str, Dict[str, Any]] = {}
    for p in settled:
        pat = p.get("pattern") or "常规中短线"
        bucket = pattern_stats.setdefault(pat, {"count": 0, "wins": 0, "avg_ret": 0.0, "_sum": 0.0})
        bucket["count"] += 1
        if p.get("outcome") == "WIN":
            bucket["wins"] += 1
        bucket["_sum"] += float(p.get("return_pct") or 0.0)
    for k, v in pattern_stats.items():
        v["win_rate"] = round(v["wins"] / max(1, v["count"]) * 100, 1)
        v["avg_ret"] = round(v["_sum"] / max(1, v["count"]), 2)
        del v["_sum"]

    return {
        "total_predictions": len(preds),
        "open_count": len(preds) - len(settled),
        "settled_count": len(settled),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": win_rate,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "profit_factor": profit_factor,
        "cum_account_return_pct": cum_ret,
        "week_pnl_pct": week_pnl,
        "month_pnl_pct": month_pnl,
        "breaker_code": breaker_code,
        "breaker_label": breaker_label,
        "breaker_cap_mult": breaker_cap_mult,
        "cash_days_count": len(state.get("cash_days", [])),
        "pattern_stats": pattern_stats,
    }
