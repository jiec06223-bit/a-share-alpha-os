"""
A-Share Alpha OS — ALPHA-SWING-CN v4.0
Small-Capital Steady Mid-Short Swing (2~10d) Decision Engine:
- Daily Market One-Vote Switch (GREEN / YELLOW / RED -> BUY vs CASH)
- Full-Market Funnel Screener (5500+ -> Mainline -> Minefield -> Swing Patterns -> Top 1~3)
- Risk-Based Sizing (Max Loss <= 2% Total Capital) + Half-Kelly + +5% Breakeven / +10% Trim
- Live Open Holdings Guard (Real-time P&L & Discipline Alerts)
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import math
from typing import Any, Dict, List, Optional

import market_data as md


def _clamp(lo: float, hi: float, val: float) -> float:
    return max(lo, min(hi, val))


# ---------------------------------------------------------------------------
# 1. Macro Regime & 7-Stage Sentiment Cycle Engine
# ---------------------------------------------------------------------------

def analyze_macro_and_sentiment(
    indices_data: Dict[str, Any],
    breadth_data: Dict[str, Any],
    sectors_data: Dict[str, Any],
    news_data: Dict[str, Any],
) -> Dict[str, Any]:
    idx_map = {x["symbol"]: x for x in indices_data.get("indices", [])}
    sh = idx_map.get("sh000001", {})
    cyb = idx_map.get("sz399006", {})
    kc50 = idx_map.get("sh000688", {})
    hs300 = idx_map.get("sh000300", {})
    csi1000 = idx_map.get("sh000852", {})

    sh_price = sh.get("price", 0.0)
    sh_chg = sh.get("change_pct", 0.0)
    cyb_chg = cyb.get("change_pct", 0.0)
    sh_ma5 = indices_data.get("sh_ma5", sh_price)
    sh_ma20 = indices_data.get("sh_ma20", sh_price)
    proj_amt = indices_data.get("projected_amount_yi", 0.0)
    vol_ratio = indices_data.get("market_vol_ratio", 1.0)
    style_spread = indices_data.get("style_spread", 0.0)

    up_ratio = breadth_data.get("up_ratio", 50.0)
    median_chg = breadth_data.get("median_chg", 0.0)
    lu = breadth_data.get("limit_up_non_st", 0)
    ld = breadth_data.get("limit_down_non_st", 0)
    gt5 = breadth_data.get("gt5_count", 0)
    lt_m5 = breadth_data.get("lt_m5_count", 0)
    broken_rate = float(breadth_data.get("broken_limit_rate", 0.0) or 0.0)
    sealed_lu = int(breadth_data.get("sealed_limit_up", lu) or 0)
    broken_lu = int(breadth_data.get("broken_limit_up", 0) or 0)
    ylb_chg = float(breadth_data.get("yesterday_lianban_chg", 0.0) or 0.0)
    relay_health = str(breadth_data.get("relay_health") or "短线接力分化")
    hk_hsi_chg = float(indices_data.get("hk_hsi_chg", 0.0) or 0.0)
    hk_tech_chg = float(indices_data.get("hk_tech_chg", 0.0) or 0.0)

    # Aggregate visible top sector inflow vs outflow to gauge institutional money direction
    in_sum = sum(x.get("net_yi", 0.0) for x in sectors_data.get("sector_inflows", [])[:10])
    out_sum = sum(x.get("net_yi", 0.0) for x in sectors_data.get("sector_outflows", [])[:8])
    net_sector_flow_yi = round(in_sum + out_sum, 2)

    etf_watch = indices_data.get("etf_watch", [])
    etf_spike = bool(news_data.get("etf_national_team_signal"))
    for e in etf_watch:
        if e.get("vol_ratio", 0.0) >= 1.55 or e.get("amount_yi", 0.0) >= 55.0:
            etf_spike = True

    # Sentiment Temperature (0..100) enhanced with real A-share relay premium & broken-limit rate
    s_breadth = _clamp(0, 32, (up_ratio / 100.0) * 32.0)
    s_median = _clamp(0, 22, 11.0 + median_chg * 4.4)
    s_limit = _clamp(0, 24, 10.0 + (lu - ld * 2.2) * 0.18)
    s_liq = _clamp(0, 14, (proj_amt - 5000.0) / 1100.0)
    s_tail = _clamp(0, 8, (gt5 / max(1, gt5 + lt_m5)) * 8.0)
    s_relay_adj = 0.0
    if (sealed_lu + broken_lu) >= 10:
        if broken_rate >= 45.0:
            s_relay_adj -= 7.0
        elif broken_rate >= 36.0:
            s_relay_adj -= 3.5
        elif broken_rate <= 22.0 and sealed_lu >= 25:
            s_relay_adj += 3.0
    if ylb_chg <= -3.0:
        s_relay_adj -= 6.0
    elif ylb_chg >= 2.0:
        s_relay_adj += 4.0
    if hk_tech_chg <= -2.8:
        s_relay_adj -= 3.5
    elif hk_tech_chg >= 2.5:
        s_relay_adj += 2.5
    temp = round(_clamp(5, 98, s_breadth + s_median + s_limit + s_liq + s_tail + s_relay_adj), 1)

    # 7-Stage Sentiment Phase
    if temp < 22 or (ld >= 35 and up_ratio < 20):
        phase_code, phase_name, phase_color = "P1", "① 绝对冰点", "cyan"
        phase_advice = "亏钱效应极致释放，切勿抄底老龙头；耐心等待次日与指数共振破局的新周期先锋。"
    elif temp < 38 and ld >= 12:
        phase_code, phase_name, phase_color = "P7", "⑦ 退潮补跌", "red"
        phase_advice = "亏钱效应扩散、高位风险大，小资金坚决空仓保本，反抽均以减仓离场对待。"
    elif temp < 45:
        phase_code, phase_name, phase_color = "P2", "② 混沌试错", "amber"
        phase_advice = "主线未完全确立，电风扇轮动特征明显；绝不追高，只做核心回踩低吸或 14:30 尾盘确认。"
    elif temp < 60:
        if sh_chg >= -0.35 and proj_amt >= 11000 and lu >= 40:
            phase_code, phase_name, phase_color = "P3", "③ 共振启动", "emerald"
            phase_advice = "情绪温和抬头且量能达标，中短线最佳出击窗口！聚焦真主线核心回踩低吸与先手波段。"
        else:
            phase_code, phase_name, phase_color = "P6", "⑥ 分歧检验", "amber"
            phase_advice = "多空分歧加剧、强弱分化；去弱留强，仅保留强承接主线核心，淘汰后排跟风。"
    elif temp < 78:
        phase_code, phase_name, phase_color = "P4", "④ 发酵主升", "emerald"
        phase_advice = "赚钱效应良性扩散、梯队完整；持仓沿5/10日线坐享波段，新开仓只做低吸不追高。"
    else:
        phase_code, phase_name, phase_color = "P5", "⑤ 加速高潮", "purple"
        phase_advice = "全市场情绪极度亢奋（>78°），次日分歧概率极大！执行『高潮只卖不买』铁律，禁止开新仓。"

    # 5-Regime Macro Classification (Small-capital steady ceilings)
    above_ma5 = sh_price >= sh_ma5 > 0
    above_ma20 = sh_price >= sh_ma20 > 0
    bull_trend = above_ma5 and above_ma20
    bear_trend = (not above_ma5) and (not above_ma20)

    if bull_trend and proj_amt >= 15000 and temp >= 58 and vol_ratio >= 1.05:
        regime_code, regime_name = "M1", "M1 增量主升"
        regime_gate, max_pos = 1.10, 90
        tactical_mode = "顺风主升 · 聚焦1~3只主线核心波段持股"
    elif (above_ma20 or sh_chg > 0.25) and proj_amt >= 11500 and temp >= 48 and ld < 15:
        regime_code, regime_name = "M2", "M2 结构性慢牛/主线抱团"
        regime_gate, max_pos = 1.00, 70
        tactical_mode = "主线中短线 · 围绕真主线做回踩低吸与尾盘建仓"
    elif temp < 24 or (bear_trend and etf_spike and up_ratio < 32):
        regime_code, regime_name = "M5", "M5 恐慌冰点/政策底博弈"
        regime_gate, max_pos = 0.85, 30
        tactical_mode = "极轻仓试错 · 等共振破局新龙，绝不接老周期飞刀"
    elif (bear_trend and temp < 42) or (proj_amt < 9500 and temp < 40) or ld >= 18:
        regime_code, regime_name = "M4", "M4 缩量阴跌/退潮防守"
        regime_gate, max_pos = 0.55, 15
        tactical_mode = "红灯防守 · 强制空仓休息，保护小资金本金"
    else:
        regime_code, regime_name = "M3", "M3 存量电风扇轮动"
        regime_gate, max_pos = 0.82, 40
        tactical_mode = "防量化收割 · 严禁早盘追高，只做核心回踩或14:30尾盘"

    # Macro score
    macro_score = 52.0
    macro_score += 10 if above_ma5 else -7
    macro_score += 10 if above_ma20 else -9
    macro_score += _clamp(-14, 14, sh_chg * 6.0 + cyb_chg * 3.0)
    if proj_amt >= 15500:
        macro_score += 12
    elif proj_amt >= 11500:
        macro_score += 7
    elif proj_amt < 8800:
        macro_score -= 10
    if net_sector_flow_yi > 30:
        macro_score += 5
    elif net_sector_flow_yi < -60:
        macro_score -= 6
    if etf_spike and sh_chg < 0:
        macro_score += 4
    macro_score = round(_clamp(10, 96, macro_score), 1)

    if style_spread > 0.45:
        style_label = "大盘权重占优 (沪深300护盘)"
    elif style_spread < -0.45:
        style_label = "中小盘成长占优 (主线弹性活跃)"
    else:
        style_label = "大小盘均衡博弈"

    index_distortion = (sh_chg >= 0.0 and up_ratio < 38.0) or (hs300.get("change_pct", 0) - median_chg > 1.2)
    top_hy = sectors_data.get("industries", [])[:3]
    top_gn = sectors_data.get("concepts", [])[:3]
    main_themes = [x["name"] for x in top_hy[:2]] + [x["name"] for x in top_gn[:2]]

    return {
        "regime_code": regime_code,
        "regime_name": regime_name,
        "regime_gate": regime_gate,
        "max_position_cap": max_pos,
        "tactical_mode": tactical_mode,
        "macro_score": macro_score,
        "sentiment_temp": temp,
        "phase_code": phase_code,
        "phase_name": phase_name,
        "phase_color": phase_color,
        "phase_advice": phase_advice,
        "style_label": style_label,
        "style_spread": style_spread,
        "etf_national_team_signal": etf_spike,
        "index_distortion_alert": index_distortion,
        "above_ma5": above_ma5,
        "above_ma20": above_ma20,
        "sh_price": sh_price,
        "sh_ma5": sh_ma5,
        "sh_ma20": sh_ma20,
        "broken_limit_rate": broken_rate,
        "sealed_limit_up": sealed_lu,
        "broken_limit_up": broken_lu,
        "yesterday_lianban_chg": ylb_chg,
        "relay_health": relay_health,
        "hk_hsi_chg": hk_hsi_chg,
        "hk_tech_chg": hk_tech_chg,
        "main_themes": main_themes,
        "net_sector_flow_yi": net_sector_flow_yi,
        "sh_chg": sh_chg,
        "kc50_chg": kc50.get("change_pct", 0.0),
        "csi1000_chg": csi1000.get("change_pct", 0.0),
    }


# ---------------------------------------------------------------------------
# 2. Daily Market One-Vote Switch (GREEN / YELLOW / RED -> BUY vs CASH)
# ---------------------------------------------------------------------------

def evaluate_market_gate(
    macro_ctx: Dict[str, Any],
    indices_data: Dict[str, Any],
    breadth_data: Dict[str, Any],
    ledger_stats: Dict[str, Any],
) -> Dict[str, Any]:
    red_flags: List[str] = []
    yellow_flags: List[str] = []
    pass_checks: List[str] = []

    regime = macro_ctx["regime_code"]
    phase = macro_ctx["phase_code"]
    temp = macro_ctx["sentiment_temp"]
    up_ratio = breadth_data.get("up_ratio", 50.0)
    median_chg = breadth_data.get("median_chg", 0.0)
    ld = breadth_data.get("limit_down_non_st", 0)
    proj_amt = indices_data.get("projected_amount_yi", 0.0)
    vol_ratio = indices_data.get("market_vol_ratio", 1.0)
    sh_chg = macro_ctx.get("sh_chg", 0.0)
    net_flow = macro_ctx.get("net_sector_flow_yi", 0.0)
    breaker_code = ledger_stats.get("breaker_code", "NORMAL")
    breaker_mult = float(ledger_stats.get("breaker_cap_mult", 1.0))

    # 1. Account Drawdown Circuit Breaker
    if breaker_code == "COOLING_3D":
        red_flags.append(f"账户月回撤达 {ledger_stats.get('month_pnl_pct')}%（≥7%熔断线），强制进入3日空仓冷静期")
    elif breaker_code == "HALF_POS":
        yellow_flags.append(f"账户周回撤达 {ledger_stats.get('week_pnl_pct')}%（≥4%警戒线），总仓位上限减半")

    # 2. Regime & Sentiment hard gates
    if regime == "M4" or phase == "P7":
        red_flags.append(f"大盘处于 {macro_ctx['regime_name']} / {macro_ctx['phase_name']}，亏钱效应主导")
    elif phase == "P5" or temp >= 78.0:
        red_flags.append(f"情绪温度 {temp}° 进入加速高潮期（>78°只卖不买，严禁开新仓接最后一棒）")
    elif regime in ("M3", "M5") or phase in ("P1", "P2", "P6"):
        yellow_flags.append(f"当前处于 {macro_ctx['regime_name']} · {macro_ctx['phase_name']}，仅限低吸或14:30尾盘确认")
    else:
        pass_checks.append(f"大盘体制 {macro_ctx['regime_name']} + 情绪 {macro_ctx['phase_name']}({temp}°) 顺风共振")

    # 3. Breadth & Crash Check
    if up_ratio < 35.0 and median_chg <= -0.8:
        red_flags.append(f"全市场普跌失血（仅 {up_ratio}% 上涨，中位数 {median_chg:+.2f}%）")
    elif up_ratio < 42.0:
        yellow_flags.append(f"市场赚钱宽度偏窄（上涨占比 {up_ratio}%，中位数 {median_chg:+.2f}%）")
    else:
        pass_checks.append(f"市场宽度健康（上涨 {up_ratio}%，中位数 {median_chg:+.2f}%）")

    if ld >= 18:
        red_flags.append(f"非ST跌停达 {ld} 家（≥18家风险阈值），核按钮风险扩散")
    else:
        pass_checks.append(f"非ST跌停仅 {ld} 家，无系统性核按钮")

    # 3b. Short-term relay & broken-limit rate guard (炸板率 + 昨日连板溢价率)
    broken_rate = float(macro_ctx.get("broken_limit_rate", 0.0) or 0.0)
    touched_lu = int(macro_ctx.get("sealed_limit_up", 0) or 0) + int(macro_ctx.get("broken_limit_up", 0) or 0)
    ylb_chg = float(macro_ctx.get("yesterday_lianban_chg", 0.0) or 0.0)
    if touched_lu >= 12 and broken_rate >= 48.0:
        yellow_flags.append(f"盘中炸板率高达 {broken_rate}%（封{macro_ctx.get('sealed_limit_up',0)}/炸{macro_ctx.get('broken_limit_up',0)}），量化砸盘高危，严禁打板追高")
    elif ylb_chg <= -3.5:
        yellow_flags.append(f"昨日连板指数大跌 {ylb_chg:+.2f}%（接力亏钱效应爆发），短线高位切忌接力")
    elif ylb_chg >= 1.5 and broken_rate <= 28.0:
        pass_checks.append(f"短线接力健康（昨日连板 {ylb_chg:+.2f}% · 炸板率 {broken_rate}%）")

    hk_tech_chg = float(macro_ctx.get("hk_tech_chg", 0.0) or 0.0)
    if hk_tech_chg <= -2.8:
        yellow_flags.append(f"港股恒生科技盘中大跌 {hk_tech_chg:+.2f}%（外资风险偏好骤降），尾盘忌追高成长股")

    # 4. Liquidity & Main-Force Flow Check
    if sh_chg <= -1.0 and vol_ratio < 0.88:
        red_flags.append(f"指数大跌 ({sh_chg:+.2f}%) 且缩量失血 (量比 {vol_ratio}x)")
    elif proj_amt < 9500:
        yellow_flags.append(f"两市预测成交额偏低 ({proj_amt:.0f}亿 < 9500亿)，难撑大主线连续走强")
    else:
        pass_checks.append(f"两市量能充裕（预测全日 {proj_amt:.0f}亿，量比 {vol_ratio}x）")

    if net_flow < -90.0:
        yellow_flags.append(f"头部行业主力资金呈净流出 ({net_flow:+.1f}亿)，警惕拉指数出货")
    else:
        pass_checks.append(f"核心行业主力资金流向正常 ({net_flow:+.1f}亿)")

    if macro_ctx.get("index_distortion_alert"):
        yellow_flags.append("权重护盘导致指数失真，切勿看指数红盘盲目追高小票")

    # Final Gate Light Decision
    if red_flags:
        light = "RED"
        light_label = "🔴 红灯 · 强制空仓"
        allowed_max_pos = 0
        single_cap = 0.0
        min_buy_score = 999.0
    elif yellow_flags:
        light = "YELLOW"
        light_label = "🟡 黄灯 · 谨慎低吸/尾盘确认"
        allowed_max_pos = int(round(min(45, macro_ctx["max_position_cap"]) * breaker_mult))
        single_cap = round(min(25.0, allowed_max_pos * 0.7), 1)
        min_buy_score = 74.0
    else:
        light = "GREEN"
        light_label = "🟢 绿灯 · 顺风中短线出击"
        allowed_max_pos = int(round(macro_ctx["max_position_cap"] * breaker_mult))
        single_cap = round(min(35.0, allowed_max_pos * 0.55), 1)
        min_buy_score = 72.0

    return {
        "light": light,
        "light_label": light_label,
        "allowed_max_pos": allowed_max_pos,
        "single_stock_cap": single_cap,
        "min_buy_score": min_buy_score,
        "red_flags": red_flags,
        "yellow_flags": yellow_flags,
        "pass_checks": pass_checks,
        "net_sector_flow_yi": net_flow,
        "breaker_code": breaker_code,
        "breaker_label": ledger_stats.get("breaker_label", "🟢 风控正常"),
    }


# ---------------------------------------------------------------------------
# 3. Technicals, Chip Microstructure & Swing Pattern Detection
# ---------------------------------------------------------------------------

def _ema(values: List[float], span: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (span + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def compute_technicals(kline: List[Dict[str, Any]], quote: Dict[str, Any]) -> Dict[str, Any]:
    bars = [dict(b) for b in kline]
    today_str = dt.datetime.now().strftime("%Y-%m-%d")
    live_p = quote.get("price", 0.0)
    if bars and live_p > 0:
        if bars[-1]["date"] == today_str:
            bars[-1]["close"] = live_p
            bars[-1]["high"] = max(bars[-1]["high"], quote.get("high", live_p))
            bars[-1]["low"] = min(bars[-1]["low"], quote.get("low", live_p)) if quote.get("low", 0) > 0 else bars[-1]["low"]
            bars[-1]["volume"] = max(bars[-1]["volume"], quote.get("volume", bars[-1]["volume"]))
        elif quote.get("volume", 0) > 0:
            bars.append({
                "date": today_str,
                "open": quote.get("open", live_p),
                "close": live_p,
                "high": quote.get("high", live_p),
                "low": quote.get("low", live_p),
                "volume": quote.get("volume", 0.0),
            })

    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    vols = [b["volume"] for b in bars]
    n = len(closes)
    price = closes[-1] if closes else live_p

    def sma(arr: List[float], w: int) -> float:
        if not arr:
            return 0.0
        sub = arr[-w:] if len(arr) >= w else arr
        return round(sum(sub) / len(sub), 3)

    ma5, ma10, ma20, ma60 = sma(closes, 5), sma(closes, 10), sma(closes, 20), sma(closes, 60)
    bias5 = round((price - ma5) / ma5 * 100, 2) if ma5 > 0 else 0.0
    bias20 = round((price - ma20) / ma20 * 100, 2) if ma20 > 0 else 0.0

    # MACD (12, 26, 9)
    ema12, ema26 = _ema(closes, 12), _ema(closes, 26)
    dif_list = [a - b for a, b in zip(ema12, ema26)]
    dea_list = _ema(dif_list, 9)
    macd_hist = [(d - e) * 2.0 for d, e in zip(dif_list, dea_list)]
    dif = round(dif_list[-1], 3) if dif_list else 0.0
    dea = round(dea_list[-1], 3) if dea_list else 0.0
    hist = round(macd_hist[-1], 3) if macd_hist else 0.0
    prev_hist = macd_hist[-2] if len(macd_hist) >= 2 else 0.0
    if dif > dea and prev_hist <= 0 < hist:
        macd_signal = "金叉启动"
    elif dif > dea and hist > prev_hist:
        macd_signal = "多头加速"
    elif dif > dea:
        macd_signal = "多头震荡"
    elif dif < dea and prev_hist >= 0 > hist:
        macd_signal = "死叉转弱"
    else:
        macd_signal = "空头绿柱"

    # RSI(14)
    gains, losses = [], []
    for i in range(max(1, n - 14), n):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_g = sum(gains) / max(1, len(gains))
    avg_l = sum(losses) / max(1, len(losses))
    rsi14 = round(100.0 - 100.0 / (1.0 + avg_g / avg_l), 1) if avg_l > 0 else (100.0 if avg_g > 0 else 50.0)

    # ATR(14)
    trs = []
    for i in range(max(1, n - 14), n):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    atr14 = round(sum(trs) / max(1, len(trs)), 3) if trs else round(price * 0.03, 3)
    atr_pct = round(atr14 / price * 100, 2) if price > 0 else 3.0

    # Multi-day gains (regulatory redline check)
    pct_5d = round((price / closes[-6] - 1) * 100, 2) if n >= 6 and closes[-6] > 0 else 0.0
    pct_10d = round((price / closes[-11] - 1) * 100, 2) if n >= 11 and closes[-11] > 0 else 0.0
    pct_20d = round((price / closes[-21] - 1) * 100, 2) if n >= 21 and closes[-21] > 0 else 0.0
    pct_30d = round((price / closes[-31] - 1) * 100, 2) if n >= 31 and closes[-31] > 0 else 0.0

    sym = quote.get("symbol", "")
    lu_thresh = 0.195 if sym.startswith(("sz30", "sh68")) else (0.29 if sym.startswith("bj") else 0.097)
    recent_lu_days = 0
    for i in range(max(1, n - 10), n):
        if closes[i - 1] > 0 and (closes[i] / closes[i - 1] - 1.0) >= lu_thresh:
            recent_lu_days += 1

    # 60-day Chip Profit Ratio
    chip_bars = bars[-60:] if n >= 60 else bars
    tot_v = sum(b["volume"] for b in chip_bars) or 1.0
    win_v = 0.0
    vwap_num = 0.0
    for b in chip_bars:
        typ = (b["high"] + b["low"] + b["close"]) / 3.0
        vwap_num += typ * b["volume"]
        if typ <= price:
            win_v += b["volume"]
    chip_profit_ratio = round(win_v / tot_v * 100, 1)
    avg_cost_60d = round(vwap_num / tot_v, 2)

    recent_lows = lows[-20:] if n >= 20 else lows
    recent_highs = highs[-20:] if n >= 20 else highs
    support_20d = round(min(recent_lows), 2) if recent_lows else round(price * 0.94, 2)
    resist_20d = round(max(recent_highs), 2) if recent_highs else round(price * 1.08, 2)
    key_support = round(max(support_20d, min(ma5, ma10) if ma10 > 0 else support_20d), 2)

    vol_5d = sum(vols[-6:-1]) / max(1, len(vols[-6:-1])) if n >= 6 else (vols[-1] if vols else 1.0)
    vr = quote.get("vol_ratio") or (round(vols[-1] / vol_5d, 2) if vol_5d > 0 else 1.0)
    upper_shadow_pct = (
        round((quote.get("high", price) - max(price, quote.get("open", price))) / price * 100, 2)
        if price > 0
        else 0.0
    )
    chg = quote.get("change_pct", 0.0)
    if vr >= 1.4 and chg >= 2.8 and upper_shadow_pct < 2.2:
        vp_pattern = "放量真突破"
    elif vr >= 1.6 and (chg < 1.5 or upper_shadow_pct >= 3.2):
        vp_pattern = "放量滞涨/长上影派发预警"
    elif vr <= 0.95 and -3.0 <= chg <= 2.0 and price >= ma20:
        vp_pattern = "缩量回踩洗盘"
    elif vr >= 1.2 and chg <= -3.5:
        vp_pattern = "放量破位杀跌"
    elif vr <= 0.75 and chg < 0:
        vp_pattern = "缩量阴跌/地量筑底"
    else:
        vp_pattern = "量价温和上攻" if chg > 0 else "量价温和震荡"

    chart_bars = []
    start_idx = max(0, n - 60)
    for i in range(start_idx, n):
        c5 = round(sum(closes[max(0, i - 4): i + 1]) / min(5, i + 1), 2)
        c10 = round(sum(closes[max(0, i - 9): i + 1]) / min(10, i + 1), 2)
        c20 = round(sum(closes[max(0, i - 19): i + 1]) / min(20, i + 1), 2)
        chart_bars.append({
            "date": bars[i]["date"],
            "open": bars[i]["open"],
            "close": bars[i]["close"],
            "high": bars[i]["high"],
            "low": bars[i]["low"],
            "volume": bars[i]["volume"],
            "ma5": c5,
            "ma10": c10,
            "ma20": c20,
        })

    return {
        "ma5": round(ma5, 2),
        "ma10": round(ma10, 2),
        "ma20": round(ma20, 2),
        "ma60": round(ma60, 2),
        "ma_bull_aligned": ma5 > ma10 > ma20 > 0,
        "bias5": bias5,
        "bias20": bias20,
        "dif": dif,
        "dea": dea,
        "macd_hist": hist,
        "macd_signal": macd_signal,
        "rsi14": rsi14,
        "atr14": atr14,
        "atr_pct": atr_pct,
        "pct_5d": pct_5d,
        "pct_10d": pct_10d,
        "pct_20d": pct_20d,
        "pct_30d": pct_30d,
        "recent_lu_days": recent_lu_days,
        "chip_profit_ratio": chip_profit_ratio,
        "avg_cost_60d": avg_cost_60d,
        "support_20d": support_20d,
        "resist_20d": resist_20d,
        "key_support": key_support,
        "upper_shadow_pct": upper_shadow_pct,
        "vp_pattern": vp_pattern,
        "chart_bars": chart_bars,
    }


# ---------------------------------------------------------------------------
# 4. Individual Stock ALPHA-SWING-CN v4.0 Scorer + Risk-Based Position Sizing
# ---------------------------------------------------------------------------

def score_stock(
    stock_bundle: Dict[str, Any],
    macro_ctx: Dict[str, Any],
    sectors_data: Dict[str, Any],
    weights: Dict[str, float],
    market_gate: Optional[Dict[str, Any]] = None,
    account_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    q = stock_bundle["quote"]
    kl = stock_bundle["kline"]
    mf = stock_bundle.get("moneyflow")
    ev = stock_bundle.get("events") or {}
    m5_prof = stock_bundle.get("intraday_m5") or {}
    ts_data = stock_bundle.get("tushare") or {}
    tech = compute_technicals(kl, q)
    cfg = account_config or {"capital_wan": 10.0, "max_risk_per_trade_pct": 2.0, "single_pos_cap_pct": 35.0}
    gate = market_gate or {
        "light": "GREEN",
        "allowed_max_pos": macro_ctx.get("max_position_cap", 70),
        "single_stock_cap": 35.0,
        "min_buy_score": 72.0,
    }

    sym = q["symbol"]
    name = q["name"]
    price = q["price"]
    chg = q["change_pct"]
    amt_yi = q["amount_yi"]
    hsl = q["turnover_rate"]
    vr = q["vol_ratio"]
    pe = q["pe_ttm"]
    fmv = q["float_mv_yi"]
    weibi = q["weibi"]
    active_buy = q["active_buy_ratio"]

    matched_sectors = []
    for s in sectors_data.get("industries", [])[:12] + sectors_data.get("concepts", [])[:12]:
        if s.get("leader", {}).get("symbol") == sym:
            matched_sectors.append(f"{s['name']}(领涨龙 {s['change_pct']:+.2f}%)")
    top_flow_hit = next((x for x in sectors_data.get("stock_inflows", []) if x.get("symbol") == sym), None)

    # -------- Factor 1: Macro Resonance (S_macro) --------
    s_macro = float(macro_ctx["macro_score"])
    macro_notes = [f"大盘体制 `{macro_ctx['regime_name']}` (门控 {macro_ctx['regime_gate']}x)"]
    style_sp = macro_ctx.get("style_spread", 0.0)
    if fmv >= 400 and style_sp > 0.3:
        s_macro += 6
        macro_notes.append("顺应大盘权重审美")
    elif fmv < 300 and style_sp < -0.3:
        s_macro += 6
        macro_notes.append("契合中小盘成长弹性风格")
    elif fmv < 120 and style_sp > 0.6:
        s_macro -= 6
        macro_notes.append("权重虹吸小票环境，小市值略承压")
    s_macro = round(_clamp(10, 98, s_macro), 1)

    # -------- Factor 2: Sentiment & Ecological Role (S_sent) --------
    s_sent = float(macro_ctx["sentiment_temp"]) * 0.45 + 30.0
    sent_notes = [f"情绪 {macro_ctx['sentiment_temp']}° ({macro_ctx['phase_name']})"]
    if matched_sectors or tech["recent_lu_days"] >= 2:
        eco_role = "S/A级 · 主线核心龙头"
        s_sent += 17
        sent_notes.append("具备领涨辨识度与资金记忆")
    elif amt_yi >= 20.0 and fmv >= 250:
        eco_role = "A级 · 容量中军(稳健首选)"
        s_sent += 15
        sent_notes.append(f"日成交 {amt_yi}亿，容量大、几乎无核按钮风险")
    elif sym.startswith(("sz30", "sh68")) and chg >= 3.5 and amt_yi >= 8.0:
        eco_role = "A-级 · 20cm 弹性中坚"
        s_sent += 12
        sent_notes.append("弹性板块放量核心，波段爆发力强")
    elif amt_yi >= 5.0 and tech["ma_bull_aligned"]:
        eco_role = "B级 · 趋势活跃中短线"
        s_sent += 9
        sent_notes.append("均线多头且成交活跃")
    else:
        eco_role = "C/D级 · 常规/后排标的"
        s_sent -= 5
        sent_notes.append("辨识度偏弱，不建议追高")

    if macro_ctx["phase_code"] == "P5" and chg >= 4.0:
        s_sent -= 15
        sent_notes.append("高潮期禁止追高开新仓")
    elif macro_ctx["phase_code"] in ("P3", "P4") and -1.0 <= chg <= 6.5:
        s_sent += 6
        sent_notes.append("顺风窗口且位置可控")
    s_sent = round(_clamp(10, 98, s_sent), 1)

    # -------- Factor 3: Industry Mainline & Fundamentals (S_ind) --------
    s_ind = 55.0
    ind_notes = []
    if matched_sectors:
        s_ind += 24
        ind_notes.append(f"领涨热点核心: {', '.join(matched_sectors[:2])}")
    if top_flow_hit:
        s_ind += 16
        ind_notes.append(f"登榜全市场主力净流入TOP (+{top_flow_hit['net_yi']}亿)")
    if 3.0 <= tech["pct_20d"] <= 28.0 and (tech["ma_bull_aligned"] or price > tech["ma20"]):
        s_ind += 12
        ind_notes.append(f"20日趋势温和上行 (+{tech['pct_20d']}%)，适合中短线主升波段")
    elif tech["pct_20d"] < -10:
        s_ind -= 12
        ind_notes.append(f"20日趋势走弱 ({tech['pct_20d']}%)，暂非主线强势方向")
    if 0 < pe <= 50:
        s_ind += 8
        ind_notes.append(f"估值稳健 (PE-TTM {pe:.1f}x)，具基本面安全垫")
    elif 50 < pe <= 110:
        s_ind += 2
        ind_notes.append(f"成长估值 (PE-TTM {pe:.1f}x)")
    elif pe <= 0:
        s_ind -= 10
        ind_notes.append("亏损股(PE为负)，中短线安全边际偏低")
    bull_ev = ev.get("bull_hits") or []
    if bull_ev:
        s_ind += 6
        ind_notes.append(f"近期正向公告催化: {bull_ev[0].get('title', '')[:28]}")
    # Tushare Pro fundamental quality: exact TTM dividend yield, ROE/OCFPS & positive forecast
    ts_basic = ts_data.get("daily_basic") or {}
    dv_ttm = float(ts_basic.get("dv_ttm") or 0.0)
    if dv_ttm >= 4.0:
        s_ind += 7
        ind_notes.append(f"Tushare高股息现金牛护城河 (TTM股息率 {dv_ttm:.2f}%)")
    elif dv_ttm >= 2.5:
        s_ind += 4
        ind_notes.append(f"Tushare稳健股息安全垫 (TTM股息率 {dv_ttm:.2f}%)")
    ts_qual = ts_data.get("quality") or {}
    if ts_qual:
        roe_v = float(ts_qual.get("roe") or 0.0)
        ocf_v = float(ts_qual.get("ocfps") or 0.0)
        if roe_v >= 12.0 and ocf_v > 0:
            s_ind += 5
            ind_notes.append(f"Tushare优质财务质量 (ROE {roe_v:.1f}%, 经营现金流/股 +{ocf_v:.2f})")
    ts_fc = ts_data.get("forecast") or {}
    if ts_fc and ts_fc.get("type") in ("预增", "扭亏", "略增") and float(ts_fc.get("p_change_min") or 0.0) >= 30.0:
        s_ind += 7
        ind_notes.append(f"Tushare业绩预告高增催化 ({ts_fc.get('type')} +{ts_fc.get('p_change_min')}%)")
    s_ind = round(_clamp(10, 98, s_ind), 1)

    # -------- Factor 4: Capital Flow & Order Book (S_flow) --------
    s_flow = 50.0
    flow_notes = []
    today_str = dt.datetime.now().strftime("%Y-%m-%d")

    if top_flow_hit:
        net_yi = top_flow_hit["net_yi"]
        r0_yi = top_flow_hit.get("r0_net_yi", net_yi)
        net_r = top_flow_hit.get("net_ratio", 0.0)
        s_flow += 26 if (net_yi >= 3.0 or net_r >= 10.0) else 18
        flow_notes.append(f"今日实时主力净流入 +{net_yi:.2f}亿 (超大单 {r0_yi:+.2f}亿, 占比 {net_r:+.1f}%)")
        if mf and mf.get("r0_net_5d_wan", 0) > 4000:
            s_flow += 8
            flow_notes.append(f"近5日历史超大单延续净流入 {mf['r0_net_5d_wan']/10000:+.2f}亿")
    elif mf:
        r0 = mf["r0_net_wan"]
        r0_5d = mf["r0_net_5d_wan"]
        r0_ratio = mf["r0_ratio"]
        is_today = mf.get("date") == today_str
        day_lbl = "今日" if is_today else f"近结算日({mf.get('date','')})"
        if r0 > 4000 or r0_ratio >= 5.0:
            s_flow += 16 if is_today else 10
            flow_notes.append(f"{day_lbl}超大单净流入 {r0/10000:+.2f}亿 (占比 {r0_ratio:+.1f}%)")
        elif r0 > 0:
            s_flow += 8 if is_today else 5
            flow_notes.append(f"{day_lbl}主力小幅净流入 {r0/10000:+.2f}亿")
        elif r0 < -5000 or r0_ratio <= -8.0:
            s_flow -= 14 if is_today else 8
            flow_notes.append(f"{day_lbl}超大单净流出 {r0/10000:+.2f}亿")
        else:
            s_flow -= 4
            flow_notes.append(f"{day_lbl}主力资金小幅净流出 {r0/10000:+.2f}亿")
        if r0_5d > 6000:
            s_flow += 8
            flow_notes.append(f"近5日主力累计净流入 {r0_5d/10000:+.2f}亿")
        elif r0_5d < -6000:
            s_flow -= 7
            flow_notes.append(f"近5日主力累计净流出 {r0_5d/10000:+.2f}亿")

    if active_buy >= 55:
        s_flow += 10
        flow_notes.append(f"主动买盘占优 (外盘 {active_buy}%)")
    elif active_buy >= 50:
        s_flow += 4
    elif active_buy <= 43:
        s_flow -= 8
        flow_notes.append(f"主动抛压偏重 (外盘 {active_buy}%)")

    if 2.0 <= hsl <= 16.0 and 0.9 <= vr <= 3.5:
        s_flow += 8
        flow_notes.append(f"换手({hsl}%)与量比({vr})处于稳健活跃区间")
    elif hsl > 25.0:
        s_flow -= 8
        flow_notes.append(f"换手过高({hsl}%)，筹码分歧剧烈")
    if weibi >= 18:
        s_flow += 4
        flow_notes.append(f"盘口买盘承接偏强 (委比 {weibi:+.1f}%)")
    elif weibi <= -25:
        s_flow -= 5
    msig = ev.get("margin_signal")
    if isinstance(msig, dict):
        m_yi = float(msig.get("net_yi", 0.0))
        if m_yi >= 0.5:
            s_flow += 5
            flow_notes.append(f"融资盘加仓 ({msig.get('date','')} 净买入 +{m_yi:.2f}亿)")
        elif m_yi <= -0.8:
            s_flow -= 5
            flow_notes.append(f"融资盘撤离 ({msig.get('date','')} 净卖出 {m_yi:.2f}亿)")
    # Intraday VWAP & 5-minute afternoon承接 verification
    vwap_val = float(q.get("vwap") or 0.0)
    vwap_gap = float(q.get("vwap_gap_pct") or 0.0)
    if vwap_val > 0:
        if vwap_gap >= 0.15 and not m5_prof.get("intraday_trap"):
            s_flow += 6
            flow_notes.append(f"站稳分时均价线之上 (VWAP {vwap_val:.2f}, +{vwap_gap:.2f}%)，日内承接有力")
        elif vwap_gap <= -0.8:
            s_flow -= 8
            flow_notes.append(f"被压制在分时均价线下方 (VWAP {vwap_val:.2f}, {vwap_gap:+.2f}%)，日内买盘偏弱")
    # Tushare Pro Dragon-Tiger List institutional seat signal (机构专用净买入加分)
    ts_lhb = ts_data.get("lhb_inst") or {}
    if ts_lhb:
        inst_net = float(ts_lhb.get("inst_net_wan") or 0.0)
        if inst_net >= 2500.0:
            s_flow += 8
            flow_notes.append(f"Tushare近3日龙虎榜机构专用席位净买入 +{inst_net:.0f}万")
    s_flow = round(_clamp(10, 98, s_flow), 1)

    # -------- Factor 5: Swing Tech & Chip Safety (S_tech) --------
    s_tech = 52.0
    tech_notes = [f"量价：{tech['vp_pattern']} | MACD：{tech['macd_signal']}"]
    if tech["ma_bull_aligned"]:
        s_tech += 16
        tech_notes.append("均线标准多头排列 (MA5>MA10>MA20)")
    elif price >= tech["ma20"] > 0:
        s_tech += 8
        tech_notes.append("站稳20日波段生命线")
    else:
        s_tech -= 14
        tech_notes.append("跌破20日生命线，中短线趋势偏弱")

    if tech["dif"] > tech["dea"] and tech["macd_hist"] > 0:
        s_tech += 10
    elif tech["dif"] < tech["dea"]:
        s_tech -= 8

    if -2.0 <= tech["bias5"] <= 5.5 and price >= tech["ma10"]:
        s_tech += 12
        tech_notes.append(f"5日线乖离极健康 ({tech['bias5']:+.1f}%)，低吸安全垫厚")
    elif 5.5 < tech["bias5"] <= 8.8:
        s_tech += 4
        tech_notes.append(f"5日线乖离 {tech['bias5']:+.1f}%，尚在可控区间但忌盲目追高")
    elif tech["bias5"] > 9.0:
        s_tech -= 12
        tech_notes.append(f"5日线乖离过高 ({tech['bias5']:+.1f}% > 9%)，等回踩再看")

    if 55 <= tech["chip_profit_ratio"] <= 95:
        s_tech += 8
        tech_notes.append(f"60日近似获利盘 {tech['chip_profit_ratio']}%，上方套牢轻")
    elif tech["chip_profit_ratio"] < 30:
        s_tech -= 8
        tech_notes.append(f"上方套牢筹码沉重 (获利盘仅 {tech['chip_profit_ratio']}%)")
    s_tech = round(_clamp(10, 98, s_tech), 1)

    # -------- Small-Capital Steady Minefield Scanner (P_mine) --------
    mines: List[Dict[str, Any]] = []
    p_mine = 0.0
    if "ST" in name.upper() or "退" in name:
        mines.append({"severity": "一票否决", "penalty": 35, "msg": "ST/*ST/退市风险雷，小资金严禁触碰"})
        p_mine += 35
    if bool(cfg.get("main_board_only", True)) and not md.is_tradable_main_board(sym, name):
        mines.append({
            "severity": "一票否决",
            "penalty": 40,
            "msg": f"账户仅限沪深主板(60/00)，未开通创业板/科创板/北交所权限 ({sym})，实盘不可买",
        })
        p_mine += 40
    if m5_prof.get("intraday_trap") or (float(q.get("vwap") or 0) > 0 and float(q.get("vwap_gap_pct") or 0) <= -1.2 and tech["upper_shadow_pct"] >= 2.5):
        mines.append({
            "severity": "诱多预警",
            "penalty": 15,
            "msg": f"盘中冲高回落破分时均价线 (VWAP偏离 {q.get('vwap_gap_pct', 0):+.2f}%, 午后斜率 {m5_prof.get('pm_slope_pct', 0):+.2f}%)，防量化一日游派发",
        })
        p_mine += 15
    if tech["pct_10d"] >= 80 or tech["pct_30d"] >= 160:
        mines.append({
            "severity": "高危禁追",
            "penalty": 20,
            "msg": f"逼近交易所严重异动红线 (10日 {tech['pct_10d']:+.1f}% / 30日 {tech['pct_30d']:+.1f}%)",
        })
        p_mine += 20
    now_dt = md.now_cst()
    cur_month, cur_day = now_dt.month, now_dt.day
    is_jan_preannounce = (cur_month == 1 and cur_day >= 8) or (cur_month == 12 and cur_day >= 28)
    if is_jan_preannounce and (pe <= 0 or pe >= 135):
        mines.append({
            "severity": "一票否决",
            "penalty": 30,
            "msg": f"跨年/1月年报业绩预告暴雷高发期，严禁触碰亏损或极高估值股 (PE={pe:.1f}) 防一字跌停",
        })
        p_mine += 30
    elif cur_month in (1, 4, 8, 10) and pe <= 0:
        mines.append({
            "severity": "高危排雷",
            "penalty": 18,
            "msg": f"{cur_month}月财报窗口期且标的PE为负，防业绩爆雷",
        })
        p_mine += 18
    if amt_yi < 3.0:
        mines.append({
            "severity": "流动性雷",
            "penalty": 15,
            "msg": f"日成交额仅 {amt_yi}亿 (<3亿小资金稳健底线)，进出易滑点",
        })
        p_mine += 15
    if "滞涨" in tech["vp_pattern"] and tech["pct_20d"] > 12:
        mines.append({
            "severity": "出货预警",
            "penalty": 12,
            "msg": f"高位放量滞涨/长上影 ({tech['upper_shadow_pct']}%)，疑似主力派发",
        })
        p_mine += 12
    if tech["bias5"] > 9.0 or tech["bias20"] > 22.0:
        mines.append({
            "severity": "追高预警",
            "penalty": 12,
            "msg": f"乖离率超中短线红线 (BIAS5={tech['bias5']}% / BIAS20={tech['bias20']}%)，只等回踩绝不追高",
        })
        p_mine += 12
    # Official announcement & news hard-event minefield checks (立案/退市/业绩雷/减持/解禁/监管函/强赎)
    for hit in (ev.get("critical_hits") or [])[:2]:
        mines.append({
            "severity": "一票否决",
            "penalty": 28,
            "msg": f"重大公告雷 ({hit.get('date','')})：{hit.get('title','')[:42]}",
        })
        p_mine += 28
    for hit in (ev.get("high_risk_hits") or [])[:2]:
        mines.append({
            "severity": "高危排雷",
            "penalty": 14,
            "msg": f"减持/解禁/监管风险 ({hit.get('date','')})：{hit.get('title','')[:42]}",
        })
        p_mine += 14
    # Tushare Pro institutional hard-mine checks: upcoming 35d lockup unlock, earnings warning, Lhasa/inst dump, cashflow
    for ul in (ts_data.get("upcoming_unlocks") or [])[:2]:
        fr = float(ul.get("float_ratio_pct") or 0.0)
        if fr >= 5.0:
            mines.append({
                "severity": "一票否决",
                "penalty": 26,
                "msg": f"Tushare限售解禁巨雷 ({ul.get('float_date','')} 将解禁 {fr:.1f}% {ul.get('share_type','')})",
            })
            p_mine += 26
        elif fr >= 2.0:
            mines.append({
                "severity": "高危排雷",
                "penalty": 14,
                "msg": f"Tushare近期限售解禁预警 ({ul.get('float_date','')} 将解禁 {fr:.1f}%)",
            })
            p_mine += 14
    if ts_fc and ts_fc.get("type") in ("首亏", "续亏", "预减", "略减"):
        mines.append({
            "severity": "一票否决",
            "penalty": 28,
            "msg": f"Tushare官方业绩预告雷 ({ts_fc.get('type')} {ts_fc.get('p_change_min')}%~{ts_fc.get('p_change_max')}%)",
        })
        p_mine += 28
    if ts_lhb:
        inst_net = float(ts_lhb.get("inst_net_wan") or 0.0)
        if inst_net <= -2500.0:
            mines.append({
                "severity": "机构出货",
                "penalty": 14,
                "msg": f"Tushare龙虎榜机构专用席位大幅净卖出 {inst_net:.0f}万",
            })
            p_mine += 14
        if int(ts_lhb.get("lhasa_buy_seats") or 0) >= 2 and int(ts_lhb.get("inst_buy_seats") or 0) == 0:
            mines.append({
                "severity": "散户接盘雷",
                "penalty": 14,
                "msg": "Tushare龙虎榜呈拉萨散户席位扎堆接盘且无机构承接，防次日核按钮",
            })
            p_mine += 14
    if ts_qual and float(ts_qual.get("ocfps") or 0.0) < -0.2 and float(ts_qual.get("roe") or 0.0) < 3.0:
        mines.append({
            "severity": "财务质量雷",
            "penalty": 12,
            "msg": f"Tushare财务预警 (ROE仅 {ts_qual.get('roe')}% 且经营现金流/股为负 {ts_qual.get('ocfps')})",
        })
        p_mine += 12

    # -------- Composite ALPHA-SWING-CN Score --------
    w_m = float(weights.get("macro", 0.22))
    w_s = float(weights.get("sentiment", 0.18))
    w_i = float(weights.get("industry", 0.22))
    w_f = float(weights.get("flow", 0.23))
    w_t = float(weights.get("technical", 0.15))
    raw_weighted = w_m * s_macro + w_s * s_sent + w_i * s_ind + w_f * s_flow + w_t * s_tech
    gated = raw_weighted * float(macro_ctx["regime_gate"])
    alpha_score = round(_clamp(0.0, 99.0, gated - p_mine), 1)

    # -------- Mid-Short Swing Pattern Classification --------
    if (tech["ma_bull_aligned"] or price >= tech["ma20"] > 0) and (-2.5 <= tech["bias5"] <= 5.0) and (-3.0 <= chg <= 5.5) and amt_yi >= 3.0:
        swing_pattern = "形态① 主线核心回踩低吸"
        pattern_hit = True
    elif (tech["vp_pattern"] == "放量真突破" or bool(matched_sectors)) and (2.5 <= chg <= 9.5) and tech["bias5"] <= 8.8 and tech["pct_20d"] <= 24.0 and amt_yi >= 3.0:
        swing_pattern = "形态② 共振启动领涨先手"
        pattern_hit = True
    elif price >= tech["ma5"] > 0 and price >= tech["ma20"] > 0 and (0.3 <= chg <= 7.5) and s_flow >= 68 and tech["upper_shadow_pct"] <= 2.4 and tech["bias5"] <= 8.8 and amt_yi >= 3.0:
        swing_pattern = "形态③ 14:30尾盘确定性建仓"
        pattern_hit = True
    else:
        swing_pattern = "观察预备池（待回踩/放量确认）"
        pattern_hit = False

    # -------- Tight Swing Stop-Loss + Risk-Based Sizing (以损定仓 <= 2%) --------
    atr = tech["atr14"] if tech["atr14"] > 0 else price * 0.03
    # Tight swing stop clamped strictly in [3.5%, 6.5%] so small-cap NEVER takes a fatal blow
    raw_stop = min(price - 1.35 * atr, tech["key_support"] * 0.992) if tech["key_support"] > 0 else price - 1.35 * atr
    stop_loss = round(_clamp(price * 0.935, price * 0.965, raw_stop), 2)
    risk_pct = max(0.035, (price - stop_loss) / max(0.01, price))

    # Ideal entry zone anchored near MA5 / slight dip
    anchor_lo = max(stop_loss * 1.015, tech["ma5"] * 0.992 if tech["ma5"] > 0 else price * 0.98)
    ideal_entry_lo = round(min(price * 0.985, anchor_lo), 2)
    ideal_entry_hi = round(min(price * 1.012, tech["ma5"] * 1.045 if tech["ma5"] > 0 else price * 1.012), 2)
    if ideal_entry_lo > ideal_entry_hi:
        ideal_entry_lo = round(price * 0.98, 2)
        ideal_entry_hi = round(price * 1.008, 2)
    no_chase_price = round(price * (1.025 if chg < 3.5 else 1.012), 2)

    # Swing Targets (2~10d wave aiming for R:R >= 2.0)
    breakeven_trigger = round(price * 1.05, 2)
    half_trim_trigger = round(price * 1.10, 2)
    target_1 = round(max(price * (1.0 + risk_pct * 2.15), half_trim_trigger), 2)
    target_2 = round(max(tech["resist_20d"] * 1.08, price * (1.0 + risk_pct * 3.5)), 2)

    reward_pct = max(0.08, (target_1 - price) / max(0.01, price))
    rr_ratio = round(reward_pct / risk_pct, 2)

    est_win_rate = round(_clamp(0.34, 0.72, 0.35 + (alpha_score / 100.0) * 0.36), 3)
    ev_pct = round((est_win_rate * reward_pct - (1.0 - est_win_rate) * risk_pct) * 100, 2)
    kelly_full = (est_win_rate * rr_ratio - (1.0 - est_win_rate)) / max(0.1, rr_ratio)
    half_kelly_pct = max(0.0, 0.5 * kelly_full * 100.0)

    # Risk-Based Position Sizing: Max single-trade account loss <= 2.0%
    max_risk_acct_pct = float(cfg.get("max_risk_per_trade_pct", 2.0))
    risk_capped_pos_pct = (max_risk_acct_pct / (risk_pct * 100.0)) * 100.0
    single_cap = float(gate.get("single_stock_cap", 35.0))
    allowed_total = float(gate.get("allowed_max_pos", 70.0))

    # Exact yuan & lots for user's small-capital account (A-share min unit = 100 shares / 1 hand)
    capital_yuan = float(cfg.get("capital_wan", 10.0)) * 10000.0
    one_lot_cost = price * 100.0
    max_single_yuan = capital_yuan * (min(single_cap, allowed_total) / 100.0)
    unaffordable_for_capital = one_lot_cost > max_single_yuan > 0

    qualifies_buy = (
        gate.get("light") != "RED"
        and alpha_score >= float(gate.get("min_buy_score", 72.0))
        and p_mine == 0
        and rr_ratio >= 2.0
        and ev_pct > 0
        and pattern_hit
        and (not unaffordable_for_capital)
    )

    if qualifies_buy:
        suggested_pos_pct = round(min(risk_capped_pos_pct, half_kelly_pct, single_cap, allowed_total), 1)
        suggested_pos_pct = max(10.0, suggested_pos_pct) if allowed_total >= 15 else round(allowed_total, 1)
    else:
        suggested_pos_pct = 0.0

    raw_buy_yuan = capital_yuan * (suggested_pos_pct / 100.0)
    lots_100 = int(raw_buy_yuan // max(1.0, one_lot_cost)) if (qualifies_buy and price > 0) else 0
    if qualifies_buy and lots_100 == 0 and one_lot_cost <= max_single_yuan:
        lots_100 = 1
    actual_buy_yuan = round(lots_100 * one_lot_cost, 0)
    if qualifies_buy and actual_buy_yuan > 0:
        suggested_pos_pct = round(actual_buy_yuan / max(1.0, capital_yuan) * 100.0, 1)
    max_loss_yuan = round(actual_buy_yuan * risk_pct, 0)
    max_loss_acct_pct = round(max_loss_yuan / max(1.0, capital_yuan) * 100, 2)

    if unaffordable_for_capital and alpha_score >= float(gate.get("min_buy_score", 72.0)) and p_mine == 0 and pattern_hit:
        grade, verdict = "A", f"🎯 形态达标但单手需 ¥{int(one_lot_cost):,}，超当前 {cfg.get('capital_wan', 10)}万 账户单票上限，移入观察池"
    elif qualifies_buy and alpha_score >= 82:
        grade, verdict = "S", "🟢 黄金中短线买点 · 符合以损定仓出击"
    elif qualifies_buy:
        grade, verdict = "A", "🟢 高胜率中短线买点 · 严格按计划建仓"
    elif alpha_score >= 64 and p_mine <= 12:
        grade, verdict = "B", "🎯 放入狙击预备池 · 等回踩低吸绝不追高"
    elif alpha_score >= 48:
        grade, verdict = "C", "⏳ 盈亏比平庸 · 暂时观望"
    else:
        grade, verdict = "D", "🛑 触发排雷/弱势 · 坚决空仓规避"

    # Next-day T+1 3-Scenario Playbook
    t1_playbook = {
        "gap_up": f"若次日高开 +2%~+5%：冲高至 {breakeven_trigger:.2f} (+5%) 以上立即把止损上移至成本保本；若放量冲涨停则格局持有，冲高回落破分时均线可先锁一半利润。",
        "flat_open": f"若次日平开/微调 (-1.5%~+2%)：只要不破 {stop_loss:.2f} 且承接稳健，按中短线节奏沿 5日线 ({tech['ma5']:.2f}) 持有 2~10 日波段。",
        "gap_down": f"若次日低开超过 -2.5% 且早盘 30 分钟无量反抽，或收盘跌破紧止损位 {stop_loss:.2f}：无条件止损离场（最大亏锁定约 ¥{int(max_loss_yuan)} / 总资金 {max_loss_acct_pct}%），绝不补仓摊平！",
    }

    invalidation_triggers = [
        f"有效跌破紧止损位 {stop_loss:.2f} 元（单笔风险硬止损 -{risk_pct*100:.1f}%）",
        f"买入后 3 个交易日未能脱离成本且跌破 5/10 日均线，主线板块退潮",
    ]
    if mines:
        invalidation_triggers.append(f"排雷阻断: {mines[0]['msg']}")

    return {
        "symbol": sym,
        "code": q["code"],
        "name": name,
        "quote": q,
        "moneyflow": mf,
        "live_flow_today": top_flow_hit,
        "tushare": ts_data if ts_data.get("enabled") else None,
        "technicals": tech,
        "alpha_score": alpha_score,
        "raw_weighted_score": round(raw_weighted, 1),
        "regime_gate": macro_ctx["regime_gate"],
        "mine_penalty": p_mine,
        "grade": grade,
        "verdict": verdict,
        "qualifies_buy": qualifies_buy,
        "swing_pattern": swing_pattern,
        "pattern_hit": pattern_hit,
        "ecological_role": eco_role,
        "matched_sectors": matched_sectors,
        "factors": {
            "macro": {"label": "大盘体制共振", "score": s_macro, "weight": w_m, "notes": macro_notes},
            "sentiment": {"label": "市场与个股情绪", "score": s_sent, "weight": w_s, "notes": sent_notes},
            "industry": {"label": "行业主线与景气", "score": s_ind, "weight": w_i, "notes": ind_notes},
            "flow": {"label": "主力资金与盘口", "score": s_flow, "weight": w_f, "notes": flow_notes},
            "technical": {"label": "中短线技术安全", "score": s_tech, "weight": w_t, "notes": tech_notes},
        },
        "mines": mines,
        "plan": {
            "ideal_entry_lo": ideal_entry_lo,
            "ideal_entry_hi": ideal_entry_hi,
            "no_chase_price": no_chase_price,
            "stop_loss": stop_loss,
            "stop_loss_pct": round(-risk_pct * 100, 1),
            "breakeven_trigger": breakeven_trigger,
            "half_trim_trigger": half_trim_trigger,
            "target_1": target_1,
            "target_1_pct": round(reward_pct * 100, 1),
            "target_2": target_2,
            "target_2_pct": round((target_2 - price) / max(0.01, price) * 100, 1),
            "rr_ratio": rr_ratio,
            "est_win_rate_pct": round(est_win_rate * 100, 1),
            "ev_pct": ev_pct,
            "suggested_position_pct": suggested_pos_pct,
            "risk_capped_pos_pct": round(risk_capped_pos_pct, 1),
            "buy_lots_100": lots_100,
            "buy_amount_yuan": actual_buy_yuan,
            "one_lot_cost_yuan": round(one_lot_cost, 0),
            "unaffordable_for_capital": unaffordable_for_capital,
            "max_loss_yuan": max_loss_yuan,
            "max_loss_acct_pct": max_loss_acct_pct,
            "t1_playbook": t1_playbook,
            "invalidation_triggers": invalidation_triggers,
        },
    }


# ---------------------------------------------------------------------------
# 5. Daily Full-Market Mid-Short Swing Funnel -> Definitive BUY or CASH
# ---------------------------------------------------------------------------

def run_daily_swing_funnel(
    market_gate: Dict[str, Any],
    macro_ctx: Dict[str, Any],
    sectors_data: Dict[str, Any],
    breadth_data: Dict[str, Any],
    state: Dict[str, Any],
) -> Dict[str, Any]:
    weights = state.get("weights", {})
    account_cfg = state.get("account_config", {})

    seen = set()
    candidates: List[str] = []

    def _add(sym: str, name: str = ""):
        if not sym or sym in seen:
            return
        if md.is_tradable_main_board(sym, name):
            seen.add(sym)
            candidates.append(sym)

    # Gather diverse high-liquidity mainline pool (~20 candidates)
    for x in sectors_data.get("stock_inflows", [])[:14]:
        _add(x.get("symbol", ""), x.get("name", ""))
    for s in sectors_data.get("industries", [])[:8] + sectors_data.get("concepts", [])[:6]:
        lzg = s.get("leader") or {}
        _add(lzg.get("symbol", ""), lzg.get("name", ""))
    for x in breadth_data.get("turnover_leaders", [])[:8]:
        _add(x.get("symbol", ""), x.get("name", ""))

    candidates = candidates[:20]

    def _eval_one(sym: str) -> Optional[Dict[str, Any]]:
        try:
            b = md.get_stock_bundle(sym)
            return score_stock(b, macro_ctx, sectors_data, weights, market_gate, account_cfg)
        except Exception:
            return None

    scored: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_eval_one, candidates):
            if res:
                scored.append(res)

    scored.sort(key=lambda x: (1 if x["qualifies_buy"] else 0, x["alpha_score"]), reverse=True)

    zero_mine_count = sum(1 for x in scored if x["mine_penalty"] == 0)
    buy_full = [x for x in scored if x["qualifies_buy"]][:2]  # Strictly Top 1~2 elite picks!
    buy_syms = {x["symbol"] for x in buy_full}
    watchlist_full = [x for x in scored if x["symbol"] not in buy_syms and x["alpha_score"] >= 60][:4]

    def _compact(res: Dict[str, Any]) -> Dict[str, Any]:
        p = res["plan"]
        q = res["quote"]
        t = res["technicals"]
        return {
            "symbol": res["symbol"],
            "code": res["code"],
            "name": res["name"],
            "price": q["price"],
            "change_pct": q["change_pct"],
            "amount_yi": q["amount_yi"],
            "turnover_rate": q["turnover_rate"],
            "alpha_score": res["alpha_score"],
            "grade": res["grade"],
            "verdict": res["verdict"],
            "qualifies_buy": res["qualifies_buy"],
            "swing_pattern": res["swing_pattern"],
            "ecological_role": res["ecological_role"],
            "vp_pattern": t["vp_pattern"],
            "bias5": t["bias5"],
            "mine_count": len(res["mines"]),
            "mines_brief": [m["msg"] for m in res["mines"][:2]],
            "ideal_entry_lo": p["ideal_entry_lo"],
            "ideal_entry_hi": p["ideal_entry_hi"],
            "no_chase_price": p["no_chase_price"],
            "stop_loss": p["stop_loss"],
            "stop_loss_pct": p["stop_loss_pct"],
            "breakeven_trigger": p["breakeven_trigger"],
            "half_trim_trigger": p["half_trim_trigger"],
            "target_1": p["target_1"],
            "target_1_pct": p["target_1_pct"],
            "rr_ratio": p["rr_ratio"],
            "est_win_rate_pct": p["est_win_rate_pct"],
            "ev_pct": p["ev_pct"],
            "suggested_position_pct": p["suggested_position_pct"],
            "buy_lots_100": p["buy_lots_100"],
            "buy_amount_yuan": p["buy_amount_yuan"],
            "one_lot_cost_yuan": p["one_lot_cost_yuan"],
            "unaffordable_for_capital": p["unaffordable_for_capital"],
            "max_loss_yuan": p["max_loss_yuan"],
            "max_loss_acct_pct": p["max_loss_acct_pct"],
            "t1_playbook": p["t1_playbook"],
            "factors_compact": {k: v["score"] for k, v in res["factors"].items()},
            "flow_note": (res["factors"]["flow"]["notes"] or [""])[0],
        }

    buy_picks = [_compact(x) for x in buy_full]
    watchlist = [_compact(x) for x in watchlist_full]
    all_radar = [_compact(x) for x in scored[:12]]

    # Definitive BUY or CASH verdict
    if market_gate["light"] == "RED":
        action = "CASH"
        headline = "🔴 今日最高指令：空仓休息 · 严禁开新仓"
        subline = "大盘一票开关触发红灯风控：" + "；".join(market_gate["red_flags"][:2])
    elif len(buy_picks) == 0:
        action = "CASH"
        headline = "🔴 今日最高指令：暂时空仓观望 · 宁缺毋滥"
        subline = (
            f"虽大盘为 {market_gate['light_label']}，但全市场初筛 {len(scored)} 只活跃主力标的中，"
            f"暂无同时满足『AlphaScore≥{int(market_gate['min_buy_score'])} + 0排雷 + 盈亏比≥2:1 + 中短线黄金形态』的完美买点，已将接近标的放入预备池等回踩。"
        )
    else:
        action = "BUY"
        names = "、".join(f"{x['name']}({x['code']})" for x in buy_picks)
        headline = f"🟢 今日最高指令：可果断介入 · 精选 {len(buy_picks)} 只中短线高胜率标的"
        subline = (
            f"大盘 {market_gate['light_label']}（总仓上限 {market_gate['allowed_max_pos']}%），"
            f"经漏斗筛选锁定：{names}。请严格按『以损定仓(单笔亏≤2%) + 紧止损』执行，绝不超红线追高！"
        )

    return {
        "action": action,
        "headline": headline,
        "subline": subline,
        "buy_picks": buy_picks,
        "watchlist": watchlist,
        "all_radar": all_radar,
        "funnel_counts": {
            "market_total": breadth_data.get("total", 5500),
            "mainline_pool": len(scored),
            "zero_mine_passed": zero_mine_count,
            "final_buy_count": len(buy_picks),
        },
    }


# ---------------------------------------------------------------------------
# 6. Live Open Holdings Guard (1~3 Mid-Short Swing Positions)
# ---------------------------------------------------------------------------

def evaluate_open_holdings(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    open_preds = [p for p in state.get("predictions", []) if p.get("status") == "OPEN"]
    if not open_preds:
        return []
    syms = list({p["symbol"] for p in open_preds if p.get("symbol")})
    quotes = md.fetch_tencent_quotes(syms) if syms else {}
    now = dt.datetime.now()
    cap_yuan = float(state.get("account_config", {}).get("capital_wan", 10.0)) * 10000.0

    guarded = []
    for p in open_preds:
        q = quotes.get(p["symbol"], {})
        cur_p = float(q.get("price") or p.get("entry_price") or 0)
        entry = float(p.get("entry_price") or cur_p or 1)
        stop = float(p.get("stop_price") or round(entry * 0.95, 2))
        be = float(p.get("breakeven_trigger") or round(entry * 1.05, 2))
        trim = float(p.get("half_trim_trigger") or round(entry * 1.10, 2))
        tgt = float(p.get("target_price") or round(entry * 1.12, 2))
        pos_pct = float(p.get("position_pct") or 20.0)

        pnl_pct = round((cur_p - entry) / max(0.01, entry) * 100, 2)
        est_pos_yuan = cap_yuan * (pos_pct / 100.0)
        pnl_yuan = round(est_pos_yuan * (pnl_pct / 100.0), 0)

        try:
            d0 = dt.datetime.strptime(p["created_at"][:10], "%Y-%m-%d")
            hold_days = max(0, (now - d0).days)
        except Exception:
            hold_days = 0

        if cur_p <= stop:
            alert_level, alert_msg = "danger", f"🚨 触及紧止损位 ({stop})！立即无条件止损，严禁补仓！"
        elif cur_p >= trim:
            alert_level, alert_msg = "profit", f"💰 浮盈超 +10% (已过 {trim})！建议先卖半仓锁利，余仓沿5日线博弈！"
        elif cur_p >= be:
            alert_level, alert_msg = "protect", f"🛡️ 浮盈超 +5% (已过 {be})！请立刻将止损上移至成本价 {entry} 保本！"
        elif hold_days >= 10:
            alert_level, alert_msg = "warn", f"⏰ 已持有 {hold_days} 天（达中短线周期上限），若无加速建议逢高兑现换股！"
        else:
            alert_level, alert_msg = "normal", f"⏳ 正常波段持有（距保本触发 {be} 还差 {round((be-cur_p)/max(0.01,cur_p)*100,1)}%）"

        guarded.append({
            **p,
            "current_price": cur_p,
            "day_change_pct": q.get("change_pct", 0.0),
            "pnl_pct": pnl_pct,
            "pnl_yuan": pnl_yuan,
            "hold_days": hold_days,
            "alert_level": alert_level,
            "alert_msg": alert_msg,
            "target_price": tgt,
            "stop_price": stop,
            "breakeven_trigger": be,
            "half_trim_trigger": trim,
        })
    return guarded
