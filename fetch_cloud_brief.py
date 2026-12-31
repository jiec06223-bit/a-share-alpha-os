"""
Fetch the latest autonomous trading, self-evolution, journal, and LLM balance
status from GitHub cloud repo (jiec06223-bit/a-share-alpha-os) and print a
clean daily Chinese Markdown brief for Antigravity scheduled push.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import subprocess
import sys
import time
from typing import Any, Optional

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

OWNER = "jiec06223-bit"
REPO = "a-share-alpha-os"
GH_CMD = r"C:\Users\天天\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"
DASHBOARD_URL = f"https://{OWNER}.github.io/{REPO}/"
CST = dt.timezone(dt.timedelta(hours=8))


def _gh_exe() -> str:
    return GH_CMD if os.path.isfile(GH_CMD) else "gh"


def _gh_api_json(endpoint: str) -> Any:
    last_err = ""
    for attempt in range(5):
        p = subprocess.run([_gh_exe(), "api", endpoint], capture_output=True)
        if p.returncode == 0:
            raw = p.stdout.decode("utf-8", "replace").strip()
            return json.loads(raw) if raw else {}
        last_err = p.stderr.decode("utf-8", "replace").strip()
        if any(code in last_err for code in ("502", "503", "504", "500", "timeout")):
            time.sleep(2.0 * (attempt + 1))
            continue
        break
    raise RuntimeError(f"gh api {endpoint} failed: {last_err}")


def _read_repo_file(path: str) -> Optional[str]:
    try:
        d = _gh_api_json(f"repos/{OWNER}/{REPO}/contents/{path}?ref=main")
        if isinstance(d, dict) and d.get("content"):
            return base64.b64decode(d["content"]).decode("utf-8", "replace")
    except Exception:
        return None
    return None


def _read_repo_json(path: str) -> Optional[Any]:
    txt = _read_repo_file(path)
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


def main() -> None:
    now = dt.datetime.now(CST)
    today_str = now.strftime("%Y-%m-%d")

    portfolio = _read_repo_json("evolution/sim_portfolio.json") or {}
    evo_log = _read_repo_json("evolution/evolution_log.json") or {}
    llm_status = _read_repo_json("evolution/llm_status.json") or {}

    # Latest Actions runs (best effort)
    runs_info = []
    try:
        rd = _gh_api_json(f"repos/{OWNER}/{REPO}/actions/runs?per_page=3")
        for r in (rd.get("workflow_runs") or [])[:3]:
            runs_info.append(
                f"- `{r.get('created_at', '')[:16].replace('T', ' ')} UTC` · `{r.get('event')}` · **{r.get('conclusion') or r.get('status')}**"
            )
    except Exception:
        pass

    # Latest journal
    journal_date = today_str
    journal_txt = _read_repo_file(f"evolution/daily_journals/{today_str}.md")
    if not journal_txt:
        try:
            items = _gh_api_json(f"repos/{OWNER}/{REPO}/contents/evolution/daily_journals?ref=main")
            md_files = sorted([x["name"] for x in items if x.get("name", "").endswith(".md")], reverse=True)
            if md_files:
                journal_date = md_files[0][:-3]
                journal_txt = _read_repo_file(f"evolution/daily_journals/{md_files[0]}")
        except Exception:
            pass

    # Build portfolio summary
    cash = float(portfolio.get("cash", 0.0))
    init_cash = float(portfolio.get("initial_cash", 100000.0))
    curve = portfolio.get("equity_curve") or []
    last_nav = curve[-1] if curve else {}
    equity = float(last_nav.get("equity") or cash)
    cum_ret = float(last_nav.get("cum_return_pct") if last_nav.get("cum_return_pct") is not None else ((equity / max(1.0, init_cash)) - 1.0) * 100.0)
    hs_ret = float(last_nav.get("hs300_cum_pct") or 0.0)
    nav_date = last_nav.get("date", "暂无")
    stats = portfolio.get("stats") or {}

    positions = portfolio.get("positions") or []
    trades_today = [t for t in (portfolio.get("trades") or []) if t.get("date") == today_str]
    shadow_today = [s for s in (portfolio.get("shadow_watch") or []) if s.get("date") == today_str or s.get("evaluated_on") == today_str]

    active_gen = evo_log.get("active_gen", 0)
    gens = evo_log.get("generations") or []
    cur_gen = next((g for g in gens if int(g.get("gen_id", -1)) == int(active_gen)), gens[-1] if gens else {})

    lines = [
        f"## 📈 A股云端自进化每日简报 · `{today_str}`",
        "",
        f"> **最新净值日期**：`{nav_date}` ｜ **当前激活大脑**：**`Gen {active_gen}`**（{cur_gen.get('style_name', '未知')}）",
        f"> **在线实时看板**：{DASHBOARD_URL}",
        "",
        "### 1. 模拟账户与业绩（起投 ¥100,000）",
        f"- **总资产**：**`¥{equity:,.2f}`**（现金 `¥{cash:,.2f}` / 持仓 `¥{max(0.0, equity - cash):,.2f}`）",
        f"- **累计收益**：**`{cum_ret:+.2f}%`** vs 同期沪深300 **`{hs_ret:+.2f}%`**（超额 `{cum_ret - hs_ret:+.2f}%`）",
        f"- **统计指标**：平仓 `{stats.get('closed_trades', 0)}` 笔 ｜ 胜率 `{stats.get('win_rate_pct', 0)}%` ｜ 盈亏比 `{stats.get('profit_factor', 0)}` ｜ 最大回撤 `{stats.get('max_drawdown_pct', 0)}%`",
        f"- **机会成本归因**：空仓避险 `{stats.get('avoided_drop_hits', 0)}` 次（约省 `¥{stats.get('avoided_loss_yuan', 0):,.0f}`）｜ 踏空 `{stats.get('missed_rally_hits', 0)}` 次（约错失 `¥{stats.get('missed_gain_yuan', 0):,.0f}`）",
        f"- **上真钱实盘毕业进度**：交易日 `{len(curve)}/20` ｜ 平仓 `{stats.get('closed_trades', 0)}/15` ｜ 盈利 `{cum_ret:+.2f}%` ｜ 回撤 `{stats.get('max_drawdown_pct', 0)}%`（达标≥20天且≥15笔正收益PF≥1.3后建议跟单）",
        "",
        "### 2. 今日操作与当前持仓",
    ]
    rollbacks = evo_log.get("rollbacks") or []
    if rollbacks and str(rollbacks[0].get("time", "")).startswith(today_str):
        lines.insert(2, f"> 🚨 **自动回滚提醒**：{rollbacks[0].get('note', '')}")
    if trades_today:
        for t in trades_today:
            if t.get("side") == "BUY":
                lines.append(f"- 🟢 **买入** `{t.get('name')}({t.get('code')})` `{t.get('price')}` × `{t.get('shares')}股` — {t.get('reason', '')}")
            else:
                lines.append(f"- 🔴 **卖出** `{t.get('name')}({t.get('code')})` `{t.get('price')}` × `{t.get('shares')}股` · 盈亏 **`¥{t.get('realized_pnl', 0):+.2f}`** (`{t.get('realized_pct', 0):+.2f}%`) — {t.get('reason', '')}")
    else:
        lines.append(f"- 今日无新成交（最新状态：`{last_nav.get('action_summary', '空仓等待')}`）。")

    strat = _read_repo_json("evolution/active_strategy.json") or {}
    be_trig = float(strat.get("breakeven_trigger_pct", 4.0) or 4.0)
    tr_trig = float(strat.get("trailing_trigger_pct", 7.5) or 7.5)
    tr_dd = float(strat.get("trailing_dd_pct", 3.2) or 3.2)

    if positions:
        lines.append("- **当前持仓 & 券商条件单精确挂单卡（纯沪深主板 · 万1.5不免五）**：")
        for p in positions:
            cost = float(p.get("avg_cost") or 0)
            sl = float(p.get("stop_loss") or cost * 0.945)
            tp = float(p.get("target_price") or cost * 1.20)
            be_p = round(cost * (1.0 + be_trig / 100.0), 2)
            be_lock = round(cost * 1.004, 2)
            tr_p = round(cost * (1.0 + tr_trig / 100.0), 2)
            lines.append(f"  - **`{p.get('name')}({p.get('code')})`** `{p.get('shares')}股` · 成本 `{cost}` · 行业 `{p.get('industry', '主板')}`")
            lines.append(f"    - 📲 **止损条件单**：最新价 `≤ {sl:.2f}` 市价/对手价卖出（冲上 `{be_p:.2f}` 后改挂保本价 `≤ {be_lock:.2f}`）")
            lines.append(f"    - 📲 **回落止盈单**：最新价 `≥ {tr_p:.2f} (+{tr_trig}%)` 且自最高点回落 `≥ {tr_dd}%` 自动卖出 ｜ **目标止盈**：`≥ {tp:.2f}`")
    else:
        lines.append("- **当前持仓**：100% 空仓持币等待（无需挂卖出条件单）。")

    if shadow_today:
        lines.append("- **影子复核**：" + "；".join(str(s.get("detail") or s.get("reason") or "") for s in shadow_today[:2]))

    lines.extend([
        "",
        "### 3. 最新策略进化与大模型余额",
        f"- **最新代际摘要**：{cur_gen.get('summary', '暂无')}",
    ])
    if cur_gen.get("lessons"):
        for ls in cur_gen["lessons"][:2]:
            lines.append(f"  - 经验：{ls}")

    if llm_status:
        lines.append(f"- **大脑路由**：`{llm_status.get('chain_label', '')}`")
        lines.append(f"- **上次调用**：`{llm_status.get('last_used', '待调用')}`（{llm_status.get('updated_at', '')}）")
        bal = llm_status.get("deepseek_balance") or {}
        if bal.get("ok"):
            sym = bal.get("symbol", "¥")
            tot = float(bal.get("total_balance", 0.0))
            low_flag = " ⚠️ **余额偏低，请及时充值：https://platform.deepseek.com/top_up**" if bal.get("low_balance") else "（正常）"
            lines.append(f"- **DeepSeek 备用余额**：**`{sym}{tot:.2f}`** {low_flag}")
        if llm_status.get("tushare_status"):
            lines.append(f"- **Tushare Pro 数据源**：{llm_status['tushare_status'].get('summary', '')}")
        for al in llm_status.get("billing_alerts") or []:
            lines.append(f"- 🚨 **充值/额度告警 [{al.get('provider')}]**：{al.get('message')} {al.get('top_up_url', '')}")

    if runs_info:
        lines.extend(["", "### 4. 最近云端任务状态", *runs_info])

    if journal_txt:
        excerpt = "\n".join(journal_txt.strip().splitlines()[:38])
        lines.extend(["", f"### 5. 最新云端复盘日记（`{journal_date}`）", excerpt])

    print("\n".join(lines))


if __name__ == "__main__":
    main()
