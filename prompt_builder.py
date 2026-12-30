"""
A-Share Alpha OS — Dynamic Live-Context Prompt Compiler (ALPHA-SWING-CN v4.0)
Injects Daily Market Gate (BUY vs CASH), Live Funnel Picks, Open Holdings Guard,
Small-Capital Account Config, Evolved Weights, and Optional Single-Stock Dossiers.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from typing import Any, Dict, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MASTER_PROMPT_PATH = os.path.join(BASE_DIR, "A_SHARE_MASTER_PROMPT.md")


def load_raw_master_prompt() -> str:
    try:
        active_path = os.path.join(BASE_DIR, "evolution", "ACTIVE_PROMPT.md")
        if os.path.isfile(active_path):
            with open(active_path, "r", encoding="utf-8") as f:
                txt = f.read().strip()
            if txt:
                return txt
        with open(MASTER_PROMPT_PATH, "r", encoding="utf-8") as f:
            raw = f.read()
        m = re.search(
            r"^--- PROMPT START ---\s*\n(.*?)\n--- PROMPT END ---\s*$",
            raw,
            re.S | re.M,
        )
        return m.group(1).strip() if m else raw.strip()
    except Exception:
        return "# Role: A-Share Alpha OS (ALPHA-SWING-CN v4.0)"


def build_dynamic_prompt(
    mode: str,
    state: Dict[str, Any],
    overview: Optional[Dict[str, Any]] = None,
    stock_analysis: Optional[Dict[str, Any]] = None,
    include_live_market: bool = True,
    include_patches: bool = True,
    style_profile: str = "swing_steady",
) -> Dict[str, Any]:
    base_prompt = load_raw_master_prompt()
    w = state.get("weights", {})
    cfg = state.get("account_config", {})
    version = state.get("version", "v4.0")

    evolved_block = (
        f"\n\n## [实时同步] 当前进化版本 `{version}` · 小资金账户参数与激活权重\n"
        f"- **小资金账户风控配置**：总本金 `{cfg.get('capital_wan', 10.0)} 万元` | 单笔最大亏损上限 `≤ 总资金 {cfg.get('max_risk_per_trade_pct', 2.0)}%` | 最大同时持股 `1~3 只` | 单票上限 `35%`\n"
        f"- **激活权重向量**：大盘体制 `{w.get('macro', 0.22):.0%}` | 情绪周期 `{w.get('sentiment', 0.18):.0%}` | "
        f"行业主线 `{w.get('industry', 0.22):.0%}` | 主力资金 `{w.get('flow', 0.23):.0%}` | 筹码技术 `{w.get('technical', 0.15):.0%}`\n"
    )
    style_desc = {
        "swing_steady": "【档位：小资金稳健中短线(2~10日)默认】大盘一票门控，只做主线核心回踩与14:30尾盘，以损定仓、严禁追高。",
        "fast_sniper": "【档位：机会闪电快攻】在单笔亏≤2%前提下，优先捕捉冰点共振首日领涨与20cm高弹性主线先锋。",
        "ultra_safe": "【档位：极度防守保本】仅在大盘绿灯且出现容量中军回踩时出手，仓位上限再打7折，绝不碰高波动小票。",
    }
    evolved_block += f"- {style_desc.get(style_profile, style_desc['swing_steady'])}\n"

    if include_patches and state.get("rule_patches"):
        evolved_block += "- **已固化的错题本进化补丁（必须严格执行）**：\n"
        for idx, p in enumerate(state["rule_patches"][:6], 1):
            evolved_block += f"  {idx}. ({p.get('version', version)}) {p.get('rule', '')}\n"

    live_block = ""
    if include_live_market and overview:
        macro = overview.get("macro", {})
        gate = overview.get("market_gate", {})
        funnel = overview.get("funnel", {})
        idx_d = overview.get("indices_data", {})
        br = overview.get("breadth", {})
        sec = overview.get("sectors", {})
        news = overview.get("news", {})
        holdings = overview.get("open_holdings", [])

        idx_lines = [f"{x['name']} {x['price']} ({x['change_pct']:+.2f}%)" for x in idx_d.get("indices", [])[:6]]
        hy_lines = [
            f"{x['name']}({x['change_pct']:+.2f}%, 主力{x['main_net_yi']:+.1f}亿, 宽度{x['breadth_str']}, 龙头:{x['leader']['name']})"
            for x in sec.get("industries", [])[:5]
        ]
        flow_lines = [
            f"{x['name']}({x['code']}, {x['change_pct']:+.2f}%, 主力净流入{x['net_yi']:+.2f}亿)"
            for x in sec.get("stock_inflows", [])[:5]
        ]
        buy_lines = [
            f"{x['name']}({x['code']}, 现价{x['price']}, Score {x['alpha_score']}, {x['swing_pattern']}, 建议仓{x['suggested_position_pct']}%, 止损{x['stop_loss']}, 目标{x['target_1']})"
            for x in funnel.get("buy_picks", [])
        ]
        watch_lines = [
            f"{x['name']}({x['code']}, 现价{x['price']}, Score {x['alpha_score']}, 等回踩 {x['ideal_entry_lo']}~{x['ideal_entry_hi']})"
            for x in funnel.get("watchlist", [])[:3]
        ]
        hold_lines = [
            f"{h['name']}({h['code']}, 成本{h['entry_price']}, 现价{h['current_price']}, 浮盈{h['pnl_pct']:+.2f}%, {h['alert_msg']})"
            for h in holdings
        ]
        news_lines = [f"[{n['time'][-8:]}] {n['text'][:90]}" for n in news.get("items", [])[:5]]

        live_block = (
            f"\n\n## [实时行情端口注入] 每日大盘开关与中短线漏斗快照 ({idx_d.get('updated_at', dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))})\n"
            f"- **今日大盘开关**：`{gate.get('light_label')}` | 允许总仓位上限 `{gate.get('allowed_max_pos')}%` | 账户熔断状态：`{gate.get('breaker_label')}`\n"
            f"- **系统初筛结论**：`{funnel.get('headline')}` — {funnel.get('subline')}\n"
            f"- **核心指数**：{' ; '.join(idx_lines)}\n"
            f"- **量能与资金**：实时成交 `{idx_d.get('total_amount_yi')}亿`（预测全日 `{idx_d.get('projected_amount_yi')}亿`，量比 `{idx_d.get('market_vol_ratio')}`）| 头部行业主力净流 `{macro.get('net_sector_flow_yi', 0):+.1f}亿` | 国家队ETF：`{'⚠️ 放量异动' if macro.get('etf_national_team_signal') else '常规'}`\n"
            f"- **情绪温度计**：`{macro.get('sentiment_temp')}°` · `{macro.get('phase_name')}` | 上涨 `{br.get('up_count')}` ({br.get('up_ratio')}%) / 下跌 `{br.get('down_count')}` | 中位数 `{br.get('median_chg'):+.2f}%` | 涨停(非ST) `{br.get('limit_up_non_st')}` vs 跌停 `{br.get('limit_down_non_st')}`\n"
            f"- **领涨行业主线TOP5**：{'；'.join(hy_lines)}\n"
            f"- **个股主力净流入TOP5**：{'；'.join(flow_lines)}\n"
            f"- **中短线漏斗精选买点**：{('；'.join(buy_lines)) if buy_lines else '无（建议空仓等待）'}\n"
            f"- **明日狙击预备池**：{('；'.join(watch_lines)) if watch_lines else '暂无'}\n"
            f"- **当前实时盯盘持仓**：{('；'.join(hold_lines)) if hold_lines else '当前空仓'}\n"
            f"- **最新7×24财讯要闻**：\n  - " + "\n  - ".join(news_lines) + "\n"
        )

    stock_block = ""
    if stock_analysis:
        q = stock_analysis["quote"]
        t = stock_analysis["technicals"]
        f = stock_analysis["factors"]
        p = stock_analysis["plan"]
        mines_txt = "0排雷通过 ✅" if not stock_analysis["mines"] else "；".join(
            f"[{m['severity']} -{m['penalty']}] {m['msg']}" for m in stock_analysis["mines"]
        )
        mf = stock_analysis.get("moneyflow")
        live_fl = stock_analysis.get("live_flow_today")
        mf_parts = []
        if live_fl:
            mf_parts.append(f"今日实时主力净流入 {live_fl['net_yi']:+.2f}亿 (超大单 {live_fl.get('r0_net_yi', live_fl['net_yi']):+.2f}亿, 占比 {live_fl.get('net_ratio', 0):+.1f}%)")
        if mf:
            mf_parts.append(f"历史结算日({mf.get('date', '')})超大单 {mf['r0_net_wan']/10000:+.2f}亿, 近5日累计 {mf['r0_net_5d_wan']/10000:+.2f}亿")
        mf_parts.append(f"外盘主动买比 {q['active_buy_ratio']}%, 委比 {q['weibi']:+.1f}%")

        stock_block = (
            f"\n\n## [个股实时深度快照] {q['name']} ({q['symbol']})\n"
            f"- **实时行情**：现价 `{q['price']}` ({q['change_pct']:+.2f}%) | 成交 `{q['amount_yi']}亿` | 换手 `{q['turnover_rate']}%` | 量比 `{q['vol_ratio']}` | 流通市值 `{q['float_mv_yi']}亿` | PE `{q['pe_ttm']}`\n"
            f"- **资金与盘口**：{' ｜ '.join(mf_parts)}\n"
            f"- **中短线技术**：MA5={t['ma5']}, MA10={t['ma10']}, MA20={t['ma20']} | BIAS5={t['bias5']:+.1f}%, BIAS20={t['bias20']:+.1f}% | MACD={t['macd_signal']} | ATR14={t['atr14']}({t['atr_pct']}%) | 60日获利盘={t['chip_profit_ratio']}% | 10日/30日涨幅={t['pct_10d']:+.1f}%/{t['pct_30d']:+.1f}%\n"
            f"- **ALPHA-SWING 评分**：`{stock_analysis['alpha_score']}` ({stock_analysis['grade']}级 · {stock_analysis['verdict']}) | 形态 `{stock_analysis['swing_pattern']}` | 排雷：`{mines_txt}`\n"
            f"- **以损定仓计划**：低吸 `{p['ideal_entry_lo']}~{p['ideal_entry_hi']}` | 禁追 `>{p['no_chase_price']}` | 紧止损 `{p['stop_loss']}({p['stop_loss_pct']}%)` | +5%保本 `{p['breakeven_trigger']}` | +10%减半 `{p['half_trim_trigger']}` | 目标1 `{p['target_1']}` | 建议仓 `{p['suggested_position_pct']}%` (约 {p['buy_lots_100']*100}股 / 最大亏¥{int(p['max_loss_yuan'])})\n"
        )

    task_triggers = {
        "scan_now": "\n---\n执行指令：`/盘中实时扫描`。请基于上方实时大盘红绿灯开关、主力资金流向与漏斗初筛结果，直接给我今日【🟢 买入执行卡（仅限1~2只极品）】或【🔴 强制空仓指令】及明日预备池！",
        "morning_0920": "\n---\n执行指令：`/0920竞价定调`。请基于上方数据定调今日大盘开关（红/黄/绿灯）、明确今日可关注的主线与昨日持仓的早盘竞价处理预案。",
        "tail_1430": "\n---\n执行指令：`/1430尾盘决策`。现在进入 14:30 尾盘确定性决策窗口，请最终拍板今天是否买入【形态③ 尾盘建仓】或【形态① 回踩低吸】标的，还是坚决空仓；若买入请给出精确挂单价、手数、止损与次日T+1三情景剧本。",
        "stock": (
            f"\n---\n执行指令：`/个股深度打分 {stock_analysis['name']}({stock_analysis['code']})`。请严格按小资金稳健中短线标准输出五维审计、是否值得立刻买入或等回踩、以损定仓计划与次日T+1三情景剧本。"
            if stock_analysis
            else "\n---\n执行指令：`/个股深度打分 [请填入代码或简称]`。请输出小资金稳健中短线深度打分与交易计划卡。"
        ),
        "holdings": "\n---\n执行指令：`/持仓急诊`。请逐一审查上方【当前实时盯盘持仓】，结合当前大盘与主线走势，明确每只持仓今天该「继续持股 / 上移止损保本 / 减半锁利 / 立即止损或兑现」。",
        "review_1505": "\n---\n执行指令：`/1505复盘进化`。请结合今日收盘全貌、空仓/买入决策验证与历史结算账本，执行六维归因并输出最新算法权重微调补丁（Weight Delta）与错题本升级日志。",
    }

    compiled = base_prompt + evolved_block + live_block + stock_block + task_triggers.get(mode, task_triggers["scan_now"])
    return {
        "mode": mode,
        "version": version,
        "char_count": len(compiled),
        "est_tokens": int(len(compiled) * 0.72),
        "prompt": compiled,
    }
