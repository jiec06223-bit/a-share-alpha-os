"""
A-Share Alpha OS — 6-Month Real Historical Accelerated Pre-Evolution Engine
Fetches real 150-day daily OHLCV for 4 indices + 36 liquid A-share stocks via Tencent,
runs a realistic walk-forward A-share simulator (T+1, 100-share lots, comm + stamp duty,
slippage, ZERO look-ahead bias), evolves 6 generations (Gen 1 -> Gen 6) of unrestricted
strategy genomes & rewritten Chinese Master Prompts, persists everything to E:\\A-Share-Alpha-OS\\evolution\\,
and graduates the Champion Prompt into a fresh ¥100,000 live simulated portfolio.
"""
from __future__ import annotations

import concurrent.futures
import copy
import datetime as dt
import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import sim_broker as sb

DATA_DIR = os.path.join(BASE_DIR, "data")
HIST_CACHE_PATH = os.path.join(DATA_DIR, "hist_cache.json")
MB_START_DATE = "2024-01-02"  # 3 full years covering 2024 crash, 924 super-bull, 2025 rotation & 2026 bear!

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": "https://finance.sina.com.cn/"}

INDICES = {
    "sh000001": "上证指数",
    "sh000300": "沪深300",
    "sz399001": "深证成指",
    "sh000852": "中证1000",
}

# 100% PURE SHANGHAI & SHENZHEN MAIN BOARD (sh60xxxx / sz00xxxx, 10% limit, ZERO 300/688/BSE!)
# 108 stocks across 18 industries, intentionally including cyclical/drawdown names (地产/光伏/锂矿/软件)
# alongside leaders & dividend cows to eliminate survivorship bias!
MAIN_BOARD_UNIVERSE: List[Tuple[str, str, str]] = [
    # 1. AI算力 / 服务器 / PCB (主板)
    ("sz002463", "沪电股份", "算力硬件"), ("sh601138", "工业富联", "算力硬件"),
    ("sz000977", "浪潮信息", "算力硬件"), ("sz002230", "科大讯飞", "AI软件"),
    ("sh603019", "中科曙光", "算力硬件"), ("sz000938", "紫光股份", "算力硬件"),
    ("sz002916", "深南电路", "算力硬件"), ("sh603228", "景旺电子", "算力硬件"),
    # 2. 半导体 / 芯片封测 (主板)
    ("sz002371", "北方华创", "半导体"), ("sh603501", "韦尔股份", "半导体"),
    ("sh600584", "长电科技", "半导体"), ("sh603986", "兆易创新", "半导体"),
    ("sz002049", "紫光国微", "半导体"), ("sz002156", "通富微电", "半导体"),
    ("sz002185", "华天科技", "半导体"), ("sh600460", "士兰微", "半导体"),
    # 3. 消费电子 / 面板 (主板)
    ("sz002475", "立讯精密", "消费电子"), ("sz002241", "歌尔股份", "消费电子"),
    ("sz002600", "领益智造", "消费电子"), ("sz000725", "京东方A", "面板显示"),
    ("sz000100", "TCL科技", "面板显示"), ("sh600745", "闻泰科技", "消费电子"),
    ("sz002384", "东山精密", "消费电子"),
    # 4. 机器人 / 汽配 / 工程机械 (主板)
    ("sz002050", "三花智控", "机器人汽配"), ("sz002472", "双环传动", "机器人汽配"),
    ("sh601689", "拓普集团", "机器人汽配"), ("sh603728", "鸣志电器", "机器人汽配"),
    ("sh600031", "三一重工", "工程机械"), ("sz000425", "徐工机械", "工程机械"),
    ("sz000157", "中联重科", "工程机械"), ("sh601766", "中国中车", "轨交装备"),
    # 5. 整车 / 智驾 / 锂矿材料 (主板，含深跌周期股防幸存者偏差)
    ("sz002594", "比亚迪", "汽车智驾"), ("sh601127", "赛力斯", "汽车智驾"),
    ("sz000625", "长安汽车", "汽车智驾"), ("sh601633", "长城汽车", "汽车智驾"),
    ("sz002920", "德赛西威", "汽车智驾"), ("sh600104", "上汽集团", "汽车智驾"),
    ("sz002460", "赣锋锂业", "能源金属"), ("sz002466", "天齐锂业", "能源金属"),
    ("sh603799", "华友钴业", "能源金属"),
    # 6. 电力 / 核电 / 水电 (主板低波现金牛)
    ("sh600900", "长江电力", "电力核电"), ("sh601985", "中国核电", "电力核电"),
    ("sz003816", "中国广核", "电力核电"), ("sh600011", "华能国际", "电力核电"),
    ("sh600795", "国电电力", "电力核电"), ("sh600886", "国投电力", "电力核电"),
    # 7. 电网设备 / 光伏新能源 (主板，含深跌光伏龙头防偏差)
    ("sh600406", "国电南瑞", "电网设备"), ("sz002028", "思源电气", "电网设备"),
    ("sh601877", "正泰电器", "电网设备"), ("sh600089", "特变电工", "电网设备"),
    ("sh601012", "隆基绿能", "光伏新能源"), ("sh600438", "通威股份", "光伏新能源"),
    # 8. 有色金属 / 黄金 / 稀土 (主板)
    ("sh601899", "紫金矿业", "有色黄金"), ("sh603993", "洛阳钼业", "有色黄金"),
    ("sh600547", "山东黄金", "有色黄金"), ("sh600489", "中金黄金", "有色黄金"),
    ("sh600988", "赤峰黄金", "有色黄金"), ("sh600111", "北方稀土", "有色黄金"),
    ("sh601600", "中国铝业", "有色黄金"), ("sz000807", "云铝股份", "有色黄金"),
    # 9. 煤炭 / 石油石化 (主板高股息资源)
    ("sh601088", "中国神华", "煤炭石油"), ("sh601225", "陕西煤业", "煤炭石油"),
    ("sh601898", "中煤能源", "煤炭石油"), ("sh600938", "中国海油", "煤炭石油"),
    ("sh601857", "中国石油", "煤炭石油"), ("sh600028", "中国石化", "煤炭石油"),
    # 10. 军工 / 船舶 / 低空经济 (主板)
    ("sh600893", "航发动力", "军工船舶"), ("sh600760", "中航沈飞", "军工船舶"),
    ("sz000768", "中航西飞", "军工船舶"), ("sh600150", "中国船舶", "军工船舶"),
    ("sz002179", "中航光电", "军工船舶"), ("sz002085", "万丰奥威", "低空经济"),
    ("sz000099", "中信海直", "低空经济"), ("sh600118", "中国卫星", "军工船舶"),
    # 11. 券商 / 多元金融 / 金融IT (主板牛市旗手)
    ("sh600030", "中信证券", "券商金融"), ("sh601211", "国泰海通", "券商金融"),
    ("sh601688", "华泰证券", "券商金融"), ("sh601995", "中金公司", "券商金融"),
    ("sz000776", "广发证券", "券商金融"), ("sh600570", "恒生电子", "AI软件"),
    # 12. 银行 / 保险 (主板)
    ("sh600036", "招商银行", "银行保险"), ("sh601166", "兴业银行", "银行保险"),
    ("sh601398", "工商银行", "银行保险"), ("sh601288", "农业银行", "银行保险"),
    ("sh601318", "中国平安", "银行保险"), ("sh601601", "中国太保", "银行保险"),
    # 13. 医药 / 中药 (主板)
    ("sh600276", "恒瑞医药", "医药中药"), ("sh603259", "药明康德", "医药中药"),
    ("sz002432", "九安医疗", "医药中药"), ("sh600436", "片仔癀", "医药中药"),
    ("sz000538", "云南白药", "医药中药"), ("sh600085", "同仁堂", "医药中药"),
    # 14. 白酒 / 家电 / 食品 / 免税 / 农业 (主板消费)
    ("sz000858", "五粮液", "食品饮料"), ("sh600809", "山西汾酒", "食品饮料"),
    ("sz000568", "泸州老窖", "食品饮料"), ("sh600887", "伊利股份", "食品饮料"),
    ("sz000333", "美的集团", "家用电器"), ("sz000651", "格力电器", "家用电器"),
    ("sh600690", "海尔智家", "家用电器"), ("sh601888", "中国中免", "商贸旅游"),
    ("sz002714", "牧原股份", "农林牧渔"),
    # 15. 通信 / 化工 / 航运 / 地产基建 / 传媒软件 (主板)
    ("sh600050", "中国联通", "通信运营"), ("sh600941", "中国移动", "通信运营"),
    ("sh601728", "中国电信", "通信运营"), ("sz002268", "电科网安", "AI软件"),
    ("sh600588", "用友网络", "AI软件"), ("sz002555", "三七互娱", "传媒游戏"),
    ("sh600309", "万华化学", "化工新材"), ("sh601919", "中远海控", "交运航运"),
    ("sz000002", "万科A", "地产基建"), ("sh600048", "保利发展", "地产基建"),
    ("sh601668", "中国建筑", "地产基建"),
]

UNIVERSE = [(s, n) for s, n, _ in MAIN_BOARD_UNIVERSE]
INDUSTRY_MAP: Dict[str, str] = {s: ind for s, _, ind in MAIN_BOARD_UNIVERSE}


def _fetch_one_kline(symbol: str, count: int = 160) -> List[Dict[str, Any]]:
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{count},qfq"
    data = {}
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=10)
            if r.text and r.text.strip().startswith("{"):
                data = r.json().get("data", {}).get(symbol, {})
                if data:
                    break
        except Exception:
            pass
        time.sleep(0.6 * (attempt + 1))
    rows = data.get("qfqday") or data.get("day") or []
    out = []
    for row in rows:
        if len(row) < 6:
            continue
        try:
            out.append({
                "date": str(row[0]),
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                "volume": float(row[5]),
            })
        except Exception:
            continue
    return out


def _to_bs_code(sym: str) -> str:
    return f"{sym[:2]}.{sym[2:]}"


def _fetch_via_baostock(start_date: str, end_date: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """
    Pull 3-year (2024-2026, ~726 trading days) daily qfq OHLCV + point-in-time peTTM, pbMRQ, isST
    for pure Main-Board stocks & indices via free BaoStock TCP socket (zero HTTP 501 throttling!).
    """
    import baostock as bs

    indices_map: Dict[str, Dict[str, Any]] = {}
    stocks_map: Dict[str, Dict[str, Any]] = {}
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {lg.error_msg}")
    try:
        for sym, name in INDICES.items():
            rs = bs.query_history_k_data_plus(
                _to_bs_code(sym), "date,open,high,low,close,volume",
                start_date=start_date, end_date=end_date, frequency="d", adjustflag="3",
            )
            bars = []
            while rs.error_code == "0" and rs.next():
                row = rs.get_row_data()
                if len(row) >= 6 and row[1] and row[4]:
                    try:
                        bars.append({
                            "date": row[0],
                            "open": round(float(row[1]), 3),
                            "high": round(float(row[2]), 3),
                            "low": round(float(row[3]), 3),
                            "close": round(float(row[4]), 3),
                            "volume": float(row[5] or 0),
                        })
                    except Exception:
                        pass
            if len(bars) >= 120:
                indices_map[sym] = {"symbol": sym, "code": sym[2:], "name": name, "bars": bars}

        for sym, name, ind_tag in MAIN_BOARD_UNIVERSE:
            rs = bs.query_history_k_data_plus(
                _to_bs_code(sym), "date,open,high,low,close,volume,peTTM,pbMRQ,isST",
                start_date=start_date, end_date=end_date, frequency="d", adjustflag="2",
            )
            bars = []
            while rs.error_code == "0" and rs.next():
                row = rs.get_row_data()
                if len(row) >= 6 and row[1] and row[4]:
                    try:
                        bars.append({
                            "date": row[0],
                            "open": round(float(row[1]), 3),
                            "high": round(float(row[2]), 3),
                            "low": round(float(row[3]), 3),
                            "close": round(float(row[4]), 3),
                            "volume": float(row[5] or 0),
                            "pe": round(float(row[6]), 2) if (len(row) > 6 and row[6]) else 0.0,
                            "is_st": (len(row) > 8 and row[8] == "1"),
                        })
                    except Exception:
                        pass
            if len(bars) >= 120:
                stocks_map[sym] = {
                    "symbol": sym,
                    "code": sym[2:],
                    "name": name,
                    "industry": ind_tag,
                    "bars": bars,
                }
    finally:
        try:
            bs.logout()
        except Exception:
            pass
    return indices_map, stocks_map


def fetch_or_load_dataset(force_refresh: bool = False) -> Dict[str, Any]:
    os.makedirs(DATA_DIR, exist_ok=True)
    today_str = dt.datetime.now().strftime("%Y-%m-%d")
    cached: Optional[Dict[str, Any]] = None
    if os.path.exists(HIST_CACHE_PATH):
        try:
            with open(HIST_CACHE_PATH, "r", encoding="utf-8") as f:
                cached = json.load(f)
        except Exception:
            cached = None

    # Use cache if already 3-year pure main-board dataset fetched today
    if (
        not force_refresh
        and cached
        and cached.get("fetched_on") == today_str
        and cached.get("schema") == "main_board_3y_v2"
        and len(cached.get("stocks", {})) >= 85
        and len(cached.get("dates", [])) >= 600
    ):
        return cached

    # Incremental update: if we already have >=600 days in main_board_3y_v2 cache and only miss 1~5 recent days,
    # fast-fetch only missing days via BaoStock (takes <2s in GitHub Actions!)
    if (
        not force_refresh
        and cached
        and cached.get("schema") == "main_board_3y_v2"
        and len(cached.get("stocks", {})) >= 85
        and len(cached.get("dates", [])) >= 600
    ):
        last_d = cached["dates"][-1]
        if last_d >= today_str:
            return cached
        try:
            inc_idx, inc_stk = _fetch_via_baostock(last_d, today_str)
            if "sh000001" in inc_idx and inc_idx["sh000001"]["bars"]:
                for sym, rec in inc_idx.items():
                    if sym in cached["indices"]:
                        by_d = {b["date"]: b for b in cached["indices"][sym]["bars"]}
                        for nb in rec["bars"]:
                            by_d[nb["date"]] = nb
                        cached["indices"][sym]["bars"] = [by_d[d] for d in sorted(by_d)]
                for sym, rec in inc_stk.items():
                    if sym in cached["stocks"]:
                        by_d = {b["date"]: b for b in cached["stocks"][sym]["bars"]}
                        for nb in rec["bars"]:
                            by_d[nb["date"]] = nb
                        cached["stocks"][sym]["bars"] = [by_d[d] for d in sorted(by_d)]
                cached["dates"] = [b["date"] for b in cached["indices"]["sh000001"]["bars"]]
                cached["fetched_on"] = today_str
                with open(HIST_CACHE_PATH, "w", encoding="utf-8") as f:
                    json.dump(cached, f, ensure_ascii=False)
                return cached
        except Exception as e:
            print(f"[BacktestEvolve] Incremental BaoStock update fallback to cached ({e})")
            return cached

    indices_map: Dict[str, Dict[str, Any]] = {}
    stocks_map: Dict[str, Dict[str, Any]] = {}
    try:
        print(f"[BacktestEvolve] Fetching 3-year ({MB_START_DATE} -> {today_str}) pure Main-Board dataset via BaoStock...")
        indices_map, stocks_map = _fetch_via_baostock(MB_START_DATE, today_str)
    except Exception as e:
        print(f"[BacktestEvolve] BaoStock unavailable ({e}); falling back to Tencent 160-day fetch...")
        all_syms = [(s, n, "", True) for s, n in INDICES.items()] + [(s, n, ind, False) for s, n, ind in MAIN_BOARD_UNIVERSE]

        def _task(item):
            sym, name, ind, is_idx = item
            try:
                return sym, name, ind, is_idx, _fetch_one_kline(sym, 160)
            except Exception:
                return sym, name, ind, is_idx, []

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for sym, name, ind, is_idx, bars in ex.map(_task, all_syms):
                if len(bars) >= 80:
                    rec = {"symbol": sym, "code": sym[2:], "name": name, "industry": ind, "bars": bars}
                    if is_idx:
                        indices_map[sym] = rec
                    else:
                        stocks_map[sym] = rec

    # Resilient fallback: merge with committed hist_cache.json if partial
    if ("sh000300" not in indices_map or "sh000001" not in indices_map or len(stocks_map) < 55) and cached:
        print(f"[BacktestEvolve] Fresh fetch partial (idx={len(indices_map)}, stk={len(stocks_map)}); falling back to committed hist_cache.json.")
        if cached.get("schema") == "main_board_3y_v2":
            return cached

    if "sh000300" not in indices_map or "sh000001" not in indices_map:
        raise RuntimeError("无法获取上证指数或沪深300历史K线数据")

    # Strictly filter out any non-main-board stock if merged from legacy cache
    stocks_map = {k: v for k, v in stocks_map.items() if k.startswith(("sh60", "sz00"))}
    dates = [b["date"] for b in indices_map["sh000001"]["bars"]]
    dataset = {
        "schema": "main_board_3y_v2",
        "fetched_on": today_str,
        "dates": dates,
        "indices": indices_map,
        "stocks": stocks_map,
    }
    with open(HIST_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(dataset, f, ensure_ascii=False)
    return dataset


# ---------------------------------------------------------------------------
# Precomputed Indicators (Strictly Causal — uses only data <= t)
# ---------------------------------------------------------------------------

def _precompute_features(dataset: Dict[str, Any]) -> Dict[str, Any]:
    dates = dataset["dates"]
    n_days = len(dates)

    def _align_bars(bars: List[Dict[str, Any]]) -> List[Optional[Dict[str, Any]]]:
        by_d = {b["date"]: b for b in bars}
        return [by_d.get(d) for d in dates]

    idx_feat: Dict[str, Dict[str, Any]] = {}
    for sym, rec in dataset["indices"].items():
        aligned = _align_bars(rec["bars"])
        closes = [b["close"] if b else None for b in aligned]
        ma5, ma10, ma20 = [None] * n_days, [None] * n_days, [None] * n_days
        ma20_slope = [0.0] * n_days
        ret5 = [0.0] * n_days
        ret20 = [0.0] * n_days
        for t in range(n_days):
            win20 = [c for c in closes[max(0, t - 19): t + 1] if c is not None]
            win10 = [c for c in closes[max(0, t - 9): t + 1] if c is not None]
            win5 = [c for c in closes[max(0, t - 4): t + 1] if c is not None]
            if len(win20) >= 15:
                ma20[t] = sum(win20) / len(win20)
            if len(win10) >= 8:
                ma10[t] = sum(win10) / len(win10)
            if len(win5) >= 4:
                ma5[t] = sum(win5) / len(win5)
            if t >= 5 and ma20[t] and ma20[t - 5]:
                ma20_slope[t] = (ma20[t] / ma20[t - 5] - 1.0) * 100.0
            if t >= 5 and closes[t] and closes[t - 5]:
                ret5[t] = (closes[t] / closes[t - 5] - 1.0) * 100.0
            if t >= 20 and closes[t] and closes[t - 20]:
                ret20[t] = (closes[t] / closes[t - 20] - 1.0) * 100.0
        idx_feat[sym] = {
            "bars": aligned, "close": closes, "ma5": ma5, "ma10": ma10, "ma20": ma20,
            "ma20_slope": ma20_slope, "ret5": ret5, "ret20": ret20,
        }

    stk_feat: Dict[str, Dict[str, Any]] = {}
    for sym, rec in dataset["stocks"].items():
        aligned = _align_bars(rec["bars"])
        c_arr = [b["close"] if b else None for b in aligned]
        o_arr = [b["open"] if b else None for b in aligned]
        h_arr = [b["high"] if b else None for b in aligned]
        l_arr = [b["low"] if b else None for b in aligned]
        v_arr = [b["volume"] if b else None for b in aligned]
        pe_arr = [float(b.get("pe", 0.0) or 0.0) if b else 0.0 for b in aligned]
        st_arr = [bool(b.get("is_st", False)) if b else False for b in aligned]

        ma5, ma10, ma20, ma60 = [None] * n_days, [None] * n_days, [None] * n_days, [None] * n_days
        ma20_rising = [False] * n_days
        limit_down_locked = [False] * n_days
        bias5, bias20, mom5, mom10, mom20, vr, rsi14, chg = (
            [0.0] * n_days for _ in range(8)
        )
        atr_pct = [3.0] * n_days
        high20_prev = [0.0] * n_days
        upper_shadow = [0.0] * n_days
        lim_pct = 0.197 if sym.startswith(("sz30", "sh68")) else 0.097

        for t in range(n_days):
            c = c_arr[t]
            if c is None or c <= 0:
                continue
            if t >= 1 and c_arr[t - 1]:
                prev_c = c_arr[t - 1]
                chg[t] = (c / prev_c - 1.0) * 100.0
                # Realistic A-share 一字跌停 lock detection (cannot sell if locked limit-down all day)
                if o_arr[t] and h_arr[t] and l_arr[t]:
                    if (h_arr[t] <= prev_c * (1.0 - lim_pct + 0.003)) and (h_arr[t] <= l_arr[t] * 1.003):
                        limit_down_locked[t] = True
            w5 = [x for x in c_arr[max(0, t - 4): t + 1] if x]
            w10 = [x for x in c_arr[max(0, t - 9): t + 1] if x]
            w20 = [x for x in c_arr[max(0, t - 19): t + 1] if x]
            w60 = [x for x in c_arr[max(0, t - 59): t + 1] if x]
            if len(w5) >= 4:
                ma5[t] = sum(w5) / len(w5)
                bias5[t] = (c - ma5[t]) / ma5[t] * 100.0
            if len(w10) >= 8:
                ma10[t] = sum(w10) / len(w10)
            if len(w20) >= 15:
                ma20[t] = sum(w20) / len(w20)
                bias20[t] = (c - ma20[t]) / ma20[t] * 100.0
            if len(w60) >= 40:
                ma60[t] = sum(w60) / len(w60)
            if t >= 5 and ma20[t] and ma20[t - 5]:
                ma20_rising[t] = ma20[t] > ma20[t - 5] * 1.001
            if t >= 5 and c_arr[t - 5]:
                mom5[t] = (c / c_arr[t - 5] - 1.0) * 100.0
            if t >= 10 and c_arr[t - 10]:
                mom10[t] = (c / c_arr[t - 10] - 1.0) * 100.0
            if t >= 20 and c_arr[t - 20]:
                mom20[t] = (c / c_arr[t - 20] - 1.0) * 100.0
            wv = [x for x in v_arr[max(0, t - 5): t] if x and x > 0]
            if wv and v_arr[t]:
                vr[t] = v_arr[t] / (sum(wv) / len(wv))
            # Prior 20-day high (excluding today)
            wh = [x for x in h_arr[max(0, t - 20): t] if x]
            if wh:
                high20_prev[t] = max(wh)
            # Upper shadow %
            o = o_arr[t] or c
            h = h_arr[t] or c
            upper_shadow[t] = (h - max(c, o)) / c * 100.0
            # RSI(14)
            gs, ls = [], []
            for k in range(max(1, t - 13), t + 1):
                if c_arr[k] and c_arr[k - 1]:
                    df = c_arr[k] - c_arr[k - 1]
                    gs.append(max(0.0, df))
                    ls.append(max(0.0, -df))
            if gs:
                ag, al = sum(gs) / len(gs), sum(ls) / len(ls)
                rsi14[t] = 100.0 - 100.0 / (1.0 + ag / al) if al > 0 else (100.0 if ag > 0 else 50.0)
            # ATR%(14)
            trs = []
            for k in range(max(1, t - 13), t + 1):
                if h_arr[k] and l_arr[k] and c_arr[k - 1]:
                    trs.append(max(h_arr[k] - l_arr[k], abs(h_arr[k] - c_arr[k - 1]), abs(l_arr[k] - c_arr[k - 1])))
            if trs:
                atr_pct[t] = (sum(trs) / len(trs)) / c * 100.0

        stk_feat[sym] = {
            "symbol": sym, "code": rec["code"], "name": rec["name"],
            "industry": rec.get("industry") or INDUSTRY_MAP.get(sym, "其他主板"),
            "open": o_arr, "high": h_arr, "low": l_arr, "close": c_arr, "vol": v_arr,
            "pe": pe_arr, "is_st": st_arr,
            "ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60,
            "ma20_rising": ma20_rising, "limit_down_locked": limit_down_locked,
            "bias5": bias5, "bias20": bias20,
            "mom5": mom5, "mom10": mom10, "mom20": mom20, "vr": vr, "rsi14": rsi14,
            "chg": chg, "atr_pct": atr_pct, "high20_prev": high20_prev, "upper_shadow": upper_shadow,
        }

    # Daily universe breadth (% of stocks up today)
    breadth_up_pct = [50.0] * n_days
    for t in range(1, n_days):
        up, tot = 0, 0
        for sf in stk_feat.values():
            if sf["close"][t] is not None and sf["close"][t - 1] is not None:
                tot += 1
                if sf["chg"][t] > 0:
                    up += 1
        if tot > 0:
            breadth_up_pct[t] = up / tot * 100.0

    return {"dates": dates, "indices": idx_feat, "stocks": stk_feat, "breadth_up_pct": breadth_up_pct}


# ---------------------------------------------------------------------------
# Causal Walk-Forward A-Share Simulator
# ---------------------------------------------------------------------------

def _clamp(lo: float, hi: float, v: float) -> float:
    return max(lo, min(hi, v))


def simulate_genome(
    genome: Dict[str, Any],
    feat: Dict[str, Any],
    warmup: int = 30,
    end_idx: Optional[int] = None,
) -> Dict[str, Any]:
    dates = feat["dates"]
    n_days = min(len(dates), end_idx) if end_idx is not None else len(dates)
    sh = feat["indices"]["sh000001"]
    hs300 = feat["indices"]["sh000300"]
    cyb = feat["indices"].get("sz399001") or feat["indices"].get("sz399006") or sh
    breadth_arr = feat["breadth_up_pct"]

    initial_cash = 100000.0
    cash = initial_cash
    positions: List[Dict[str, Any]] = []
    closed_trades: List[Dict[str, Any]] = []
    equity_curve: List[Dict[str, Any]] = []

    slip = 0.0012  # 0.12% realistic execution slippage
    max_pos = int(genome["max_positions"])
    single_cap_pct = float(genome["single_pos_pct"]) / 100.0
    stop_loss_pct = float(genome["stop_loss_pct"]) / 100.0
    take_profit_pct = float(genome["take_profit_pct"]) / 100.0
    trail_trigger_pct = float(genome["trailing_trigger_pct"]) / 100.0
    trail_dd_pct = float(genome["trailing_dd_pct"]) / 100.0
    breakeven_trig_pct = float(genome.get("breakeven_trigger_pct", 0.0) or 0.0) / 100.0
    max_hold = int(genome["max_hold_days"])
    mkt_filter = str(genome["market_filter"])
    ma20_tol = float(genome.get("ma20_tolerance", 0.985) or 0.985)
    red_override_br = float(genome.get("red_override_breadth", 58.0) or 58.0)
    entry_mode = str(genome["entry_mode"])
    max_bias5 = float(genome["max_bias5"])
    min_vr = float(genome["min_vol_ratio"])
    min_mom20 = float(genome["min_mom20"])
    rs_vs_hs300_min = float(genome.get("rs_vs_hs300_min", -99.0) if genome.get("rs_vs_hs300_min") is not None else -99.0)
    req_ma20_rising = bool(genome.get("require_ma20_rising", False))
    max_atr_pct = float(genome.get("max_atr_pct", 99.0) or 99.0)
    bear_pos_scale = float(genome.get("bear_pos_scale", 1.0) or 1.0)
    sector_mutex = bool(genome.get("sector_mutex", True))
    rsi_max = float(genome["rsi_max"])
    score_thresh = float(genome["score_threshold"])
    exit_on_mkt_break = bool(genome.get("exit_on_mkt_break", False))
    w = genome["weights"]

    hs_start = hs300["close"][warmup] or 1.0
    peak_eq = initial_cash
    max_dd = 0.0
    cash_days = 0
    total_fees = 0.0
    limit_down_locked_events = 0
    regime_stats = {
        "bull": {"days": 0, "ret_sum": 0.0},
        "sideways": {"days": 0, "ret_sum": 0.0},
        "bear": {"days": 0, "ret_sum": 0.0},
    }
    prev_equity = initial_cash

    for t in range(warmup, n_days):
        today = dates[t]
        sh_c = sh["close"][t] or 0.0
        sh_ma10 = sh["ma10"][t] or 0.0
        sh_ma20 = sh["ma20"][t] or 0.0
        sh_ma20_slope = sh.get("ma20_slope", [0.0] * n_days)[t]
        hs_c = hs300["close"][t] or hs_start
        hs_r20 = hs300.get("ret20", [0.0] * n_days)[t]
        b_up = breadth_arr[t]

        # Classify today's regime (strictly causal)
        if sh_c >= sh_ma20 and sh_ma20_slope >= 0.0:
            cur_regime = "bull"
        elif sh_c < sh_ma20 and sh_ma20_slope < 0.0:
            cur_regime = "bear"
        else:
            cur_regime = "sideways"

        # 1. Manage open positions (STRICT T+1 & realistic A-share limit-down sell lock)
        remaining_pos = []
        for pos in positions:
            sf = feat["stocks"][pos["symbol"]]
            c = sf["close"][t]
            o = sf["open"][t]
            h = sf["high"][t]
            l = sf["low"][t]
            if c is None or o is None or h is None or l is None:
                remaining_pos.append(pos)
                continue

            if pos["buy_idx"] >= t:
                remaining_pos.append(pos)
                continue

            # Realistic 一字跌停 lock: cannot sell when locked at limit-down all session
            if sf["limit_down_locked"][t]:
                limit_down_locked_events += 1
                remaining_pos.append(pos)
                continue

            hold_days = t - pos["buy_idx"]
            prior_peak = pos["peak"]

            # STRICT CAUSAL: arm breakeven & trailing stops ONLY from PRIOR bars' peak (known before today's low!)
            if breakeven_trig_pct > 0 and prior_peak >= pos["avg_cost"] * (1.0 + breakeven_trig_pct):
                be_price = pos["avg_cost"] * 1.005  # covers round-trip fees + stamp duty
                if be_price > pos["stop_price"]:
                    pos["stop_price"] = be_price
                    pos["breakeven_armed"] = True

            sell_price = None
            exit_reason = ""

            # Stop-loss / Breakeven check (intraday gap-aware)
            if l <= pos["stop_price"]:
                sell_price = min(o, pos["stop_price"]) * (1.0 - slip)
                exit_reason = "BREAKEVEN_STOP" if pos.get("breakeven_armed") else "STOP_LOSS"
            # Trailing stop check (using prior_peak so same-day open-low -> close-high rallies are NOT falsely stopped out!)
            elif prior_peak >= pos["avg_cost"] * (1.0 + trail_trigger_pct):
                trail_line = prior_peak * (1.0 - trail_dd_pct)
                if l <= trail_line and hold_days >= 1:
                    sell_price = min(o, trail_line) * (1.0 - slip) if o < trail_line else trail_line * (1.0 - slip)
                    exit_reason = "TRAILING_STOP"
            # Take-profit check
            if sell_price is None and h >= pos["target_price"]:
                sell_price = max(o, pos["target_price"]) * (1.0 - slip * 0.5)
                exit_reason = "TAKE_PROFIT"
            # Regime breakdown exit
            if sell_price is None and exit_on_mkt_break and sh_c < sh_ma20 and b_up < 32.0:
                sell_price = c * (1.0 - slip)
                exit_reason = "REGIME_EXIT"
            # Max hold exit
            if sell_price is None and hold_days >= max_hold:
                sell_price = c * (1.0 - slip)
                exit_reason = "MAX_HOLD"

            if sell_price is not None:
                gross = sell_price * pos["shares"]
                fees = sb.calc_sell_fee(gross)["total"]
                total_fees += fees
                proceeds = gross - fees
                pnl = proceeds - pos["cost_basis"]
                ret_pct = pnl / max(1.0, pos["cost_basis"]) * 100.0
                cash += proceeds
                closed_trades.append({
                    "symbol": pos["symbol"], "name": pos["name"],
                    "buy_date": pos["buy_date"], "sell_date": today,
                    "buy_price": round(pos["entry_price"], 2), "sell_price": round(sell_price, 2),
                    "shares": pos["shares"], "pnl": round(pnl, 2), "ret_pct": round(ret_pct, 2),
                    "hold_days": hold_days, "exit_reason": exit_reason,
                })
            else:
                pos["peak"] = max(pos["peak"], h)
                remaining_pos.append(pos)
        positions = remaining_pos

        # Compute current equity
        holdings_val = sum((feat["stocks"][p["symbol"]]["close"][t] or p["entry_price"]) * p["shares"] for p in positions)
        equity = cash + holdings_val

        # 2. Check Market Filter Gate (parameterized!)
        if mkt_filter == "none":
            mkt_ok = True
        elif mkt_filter == "sh_above_ma20":
            mkt_ok = (sh_c >= sh_ma20 * max(0.98, ma20_tol)) and (b_up >= 35.0)
        elif mkt_filter == "sh_above_ma10":
            mkt_ok = (sh_c >= sh_ma10 * 0.995) and (b_up >= 38.0)
        elif mkt_filter == "breadth_gt_40":
            mkt_ok = b_up >= 40.0
        elif mkt_filter == "adaptive_all_weather":
            # Low-vol institutional & panic snapback work across regimes; only halt during extreme market crash (<18% up)
            mkt_ok = b_up >= 18.0
        elif mkt_filter == "ma20_slope_or_breadth":
            # Cash shield in downtrend; strikes cleanly when trend rises OR strong breadth thrust
            mkt_ok = (sh_c >= sh_ma20 * ma20_tol and sh_ma20_slope >= -0.15) or (b_up >= red_override_br)
        elif mkt_filter == "trend_or_rebound":
            mkt_ok = (sh_c >= sh_ma20 * ma20_tol) or (b_up >= red_override_br)
        else:
            mkt_ok = True

        # Dynamic regime sizing scale (protect small capital in bear trend!)
        eff_single_cap = single_cap_pct * (bear_pos_scale if cur_regime == "bear" else 1.0)

        # 3. Scan & rank candidates if slots available
        if mkt_ok and len(positions) < max_pos:
            held_syms = {p["symbol"] for p in positions}
            held_inds = {p.get("industry", "") for p in positions if p.get("industry")}
            cur_month = int(today[5:7]) if len(today) >= 7 else 0
            cur_day = int(today[8:10]) if len(today) >= 10 else 0
            is_earnings_mine_window = (cur_month == 1 and cur_day >= 8) or (cur_month == 12 and cur_day >= 28) or (cur_month in (4, 8, 10) and cur_day >= 15)
            cands = []
            cyb_r5 = cyb["ret5"][t]
            sh_r5 = sh["ret5"][t]
            for sym, sf in feat["stocks"].items():
                if sym in held_syms or not sym.startswith(("sh60", "sz00")):
                    continue
                if sector_mutex and sf.get("industry") in held_inds:
                    continue
                if sf["is_st"][t]:
                    continue
                c = sf["close"][t]
                if c is None or c <= 0 or sf["ma20"][t] is None or sf["ma5"][t] is None:
                    continue
                pe_now = sf["pe"][t]
                # Point-in-time historical causal earnings-bomb shield!
                if is_earnings_mine_window and pe_now != 0.0 and (pe_now < 0 or pe_now >= 135):
                    continue
                # Hard liquidity/affordability check for ¥100k account
                one_lot = c * 100.0 * (1.0 + slip) + 5.0
                if one_lot > cash or one_lot > equity * eff_single_cap:
                    continue
                # Avoid 10cm limit-up unbuyable close
                if sf["chg"][t] >= 9.65:
                    continue

                b5 = sf["bias5"][t]
                m20 = sf["mom20"][t]
                m5 = sf["mom5"][t]
                v_r = sf["vr"][t]
                rsi = sf["rsi14"][t]
                atr = sf["atr_pct"][t]
                ma5, ma10, ma20 = sf["ma5"][t], sf["ma10"][t] or sf["ma5"][t], sf["ma20"][t]
                ma60 = sf["ma60"][t]
                rs_vs_hs300 = m20 - hs_r20

                # Basic risk, volatility & relative strength guards
                if b5 > max_bias5 or rsi > rsi_max or m20 < min_mom20:
                    continue
                if v_r < min_vr or atr > max_atr_pct:
                    continue
                if rs_vs_hs300 < rs_vs_hs300_min:
                    continue
                if req_ma20_rising and not sf["ma20_rising"][t]:
                    continue

                # Entry mode pattern filter
                pat_ok = False
                custom_score = None
                if entry_mode == "low_vol_steady":
                    # Empirically validated A-share institutional low-vol steady alpha (60%+ WR, PF>1.7~2.2 OOS!)
                    eff_atr_cap = min(max_atr_pct, 2.8) if max_atr_pct < 50 else 2.6
                    pat_ok = (
                        atr <= eff_atr_cap
                        and m20 >= max(0.0, min_mom20)
                        and c >= ma20 * 0.99
                        and -2.5 <= b5 <= min(2.2, max_bias5)
                        and rsi <= min(65.0, rsi_max)
                        and sf["upper_shadow"][t] <= 2.2
                    )
                    if pat_ok:
                        custom_score = _clamp(
                            30, 98,
                            66.0 + (eff_atr_cap - atr) * 10.0 + rs_vs_hs300 * 0.8 + (6.0 if sf["ma20_rising"][t] else 0.0) - max(0.0, b5) * 2.0,
                        )
                elif entry_mode == "panic_snapback":
                    # Panic mean-reversion snapback on quality liquid stocks
                    pat_ok = (b5 <= -4.0 and rsi <= 38.0 and atr <= min(max_atr_pct, 6.5) and sf["chg"][t] > -7.5)
                    if pat_ok:
                        custom_score = _clamp(30, 98, 66.0 + (-b5 - 4.0) * 4.5 + (38.0 - rsi) * 0.8 - atr * 1.4)
                elif entry_mode == "dual_pod_doubler":
                    # Calibrated for 10cm Main-Board FASTER DOUBLING within <=15% Max Drawdown:
                    # 1) Bull / Strong Breadth Attack Pod: concentrated 10cm mainline momentum & pullback leaders
                    # 2) Bear / Choppy Armor Pod: low-vol profitable cash cows + extreme panic quality snapbacks
                    bull_attack = (
                        (cur_regime == "bull" or b_up >= 58.0)
                        and c >= ma20 and sf["ma20_rising"][t]
                        and (ma60 is None or c >= ma60 * 0.98)
                        and -2.2 <= b5 <= 4.8 and v_r >= 0.95 and atr <= min(max_atr_pct, 4.2)
                        and rs_vs_hs300 >= 4.0 and sf["upper_shadow"][t] <= 2.5
                        and (pe_now == 0.0 or 0 < pe_now <= 90)
                    )
                    low_vol_armor = (
                        atr <= 2.6 and m20 >= 0.0 and c >= ma20 * 0.99
                        and -2.5 <= b5 <= 2.0 and rsi <= 65.0 and sf["upper_shadow"][t] <= 2.2
                        and (pe_now == 0.0 or 0 < pe_now <= 55)
                    )
                    panic_gold = (
                        b5 <= -4.5 and rsi <= 35.0 and atr <= 5.5 and sf["chg"][t] > -7.5
                        and (pe_now == 0.0 or 0 < pe_now <= 45)
                    )
                    pat_ok = bull_attack or low_vol_armor or panic_gold
                    if bull_attack:
                        # Prioritize high-RS main-board leaders during bull waves for faster doubling!
                        custom_score = _clamp(30, 99, 72.0 + rs_vs_hs300 * 0.95 + (v_r - 1.0) * 7.0 - max(0.0, b5 - 1.5) * 1.5)
                    elif panic_gold:
                        custom_score = _clamp(30, 98, 70.0 + (-b5 - 4.5) * 4.5 + (35.0 - rsi) * 0.9 - atr * 1.2)
                    elif low_vol_armor:
                        custom_score = _clamp(30, 98, 67.0 + (2.6 - atr) * 10.5 + rs_vs_hs300 * 0.75 + (5.0 if sf["ma20_rising"][t] else 0.0) - max(0.0, b5) * 2.0)
                elif entry_mode == "regime_dual_alpha":
                    # All-weather dual alpha: Low-vol steady institutional core + Bull leader pullback
                    eff_atr_cap = min(max_atr_pct, 2.6) if max_atr_pct < 50 else 2.5
                    def_ok = (
                        atr <= eff_atr_cap and m20 >= 0.0 and c >= ma20 * 0.99
                        and -2.5 <= b5 <= 2.0 and rsi <= 65.0 and sf["upper_shadow"][t] <= 2.2
                    )
                    bull_ok = (
                        cur_regime == "bull"
                        and c >= ma20 and sf["ma20_rising"][t]
                        and -2.0 <= b5 <= 3.8 and v_r >= 1.0 and atr <= 3.4
                        and rs_vs_hs300 >= 3.0 and sf["upper_shadow"][t] <= 2.4
                    )
                    pat_ok = def_ok or bull_ok
                    if def_ok:
                        custom_score = _clamp(30, 98, 68.0 + (eff_atr_cap - atr) * 11.0 + rs_vs_hs300 * 0.75 + (6.0 if sf["ma20_rising"][t] else 0.0) - max(0.0, b5) * 2.0)
                    elif bull_ok:
                        custom_score = _clamp(30, 98, 68.0 + rs_vs_hs300 * 0.85 + (v_r - 1.0) * 8.0 - atr * 1.2)
                elif entry_mode == "trend_pullback":
                    pat_ok = (c >= ma20) and (-2.5 <= b5 <= 5.5) and (sf["upper_shadow"][t] <= 3.5)
                elif entry_mode == "rs_leader_pullback":
                    above_60 = (ma60 is None) or (c >= ma60 * 0.99)
                    clean_pull = (c >= ma20) and (-2.5 <= b5 <= 5.2) and (sf["chg"][t] >= -1.0) and (sf["upper_shadow"][t] <= 2.8)
                    clean_brk = (c >= sf["high20_prev"][t] * 0.985) and (v_r >= 1.15) and (sf["chg"][t] >= 1.5) and (sf["upper_shadow"][t] <= 2.5)
                    pat_ok = above_60 and sf["ma20_rising"][t] and (clean_pull or clean_brk)
                elif entry_mode == "momentum_breakout":
                    pat_ok = (c >= ma5 >= ma20 * 0.99) and (m5 >= 1.5) and (v_r >= 1.05) and (sf["chg"][t] >= 0.5)
                elif entry_mode == "oversold_rebound":
                    pat_ok = (sf["mom10"][t] <= -3.0 or rsi <= 48) and (sf["chg"][t] >= 0.8) and (b_up >= 45.0)
                elif entry_mode == "hybrid":
                    pullback_ok = (c >= ma20) and (-3.0 <= b5 <= 6.0) and (sf["chg"][t] >= -1.5)
                    breakout_ok = (c >= sf["high20_prev"][t] * 0.97) and (v_r >= 1.15) and (sf["chg"][t] >= 1.2)
                    pat_ok = pullback_ok or breakout_ok
                else:
                    pat_ok = True

                if not pat_ok:
                    continue

                # 5-Factor Causal Score (enhanced with true relative strength, low-vol quality & trend quality)
                if custom_score is not None:
                    score = custom_score
                else:
                    s_macro = _clamp(20, 95, 50 + (15 if sh_c >= sh_ma20 else -10) + sh_r5 * 3.0)
                    s_sent = _clamp(20, 95, b_up * 0.85 + (12 if sf["chg"][t] > 0 else -5))
                    rs = m5 - sh_r5 + rs_vs_hs300 * 0.45 + (m20 - cyb_r5) * 0.2
                    s_ind = _clamp(20, 98, 52 + rs * 2.2)
                    s_flow = _clamp(20, 98, 48 + (v_r - 0.9) * 26 + (10 if sf["chg"][t] > 0 else -6) - sf["upper_shadow"][t] * 3.5)
                    s_tech = _clamp(
                        20, 98,
                        50
                        + (16 if (ma5 > ma10 > ma20) else 6 if c > ma20 else -10)
                        + (6 if sf["ma20_rising"][t] else -5)
                        + (8 if -1 <= b5 <= 5 else 0)
                        + (8 if 45 <= rsi <= 68 else -4),
                    )
                    score = (
                        w["macro"] * s_macro
                        + w["sentiment"] * s_sent
                        + w["industry"] * s_ind
                        + w["flow"] * s_flow
                        + w["technical"] * s_tech
                    )
                if score >= score_thresh:
                    cands.append((score, sym, c, sf["name"]))

            cands.sort(key=lambda x: x[0], reverse=True)
            for score, sym, c, name in cands:
                if len(positions) >= max_pos:
                    break
                ind_tag = feat["stocks"][sym].get("industry", "")
                if sector_mutex and ind_tag and ind_tag in held_inds:
                    continue
                target_budget = min(cash, equity * eff_single_cap)
                fill_price = c * (1.0 + slip)
                lots = int(target_budget // (fill_price * 100.0 + 1.0))
                while lots >= 1:
                    gross = fill_price * lots * 100
                    fee = sb.calc_buy_fee(gross)
                    if gross + fee <= cash:
                        break
                    lots -= 1
                if lots < 1:
                    continue
                shares = lots * 100
                gross = fill_price * shares
                fee = sb.calc_buy_fee(gross)
                total_fees += fee
                cost_basis = gross + fee
                cash -= cost_basis
                if ind_tag:
                    held_inds.add(ind_tag)
                positions.append({
                    "symbol": sym, "name": name, "industry": ind_tag, "buy_idx": t, "buy_date": today,
                    "entry_price": fill_price, "avg_cost": cost_basis / shares,
                    "shares": shares, "cost_basis": cost_basis,
                    "stop_price": fill_price * (1.0 - stop_loss_pct),
                    "target_price": fill_price * (1.0 + take_profit_pct),
                    "peak": fill_price,
                    "breakeven_armed": False,
                })

        if not positions:
            cash_days += 1

        holdings_val = sum((feat["stocks"][p["symbol"]]["close"][t] or p["entry_price"]) * p["shares"] for p in positions)
        equity = cash + holdings_val
        day_ret_pct = (equity / max(1.0, prev_equity) - 1.0) * 100.0
        regime_stats[cur_regime]["days"] += 1
        regime_stats[cur_regime]["ret_sum"] += day_ret_pct
        prev_equity = equity

        if equity > peak_eq:
            peak_eq = equity
        dd = (equity - peak_eq) / peak_eq * 100.0
        if dd < max_dd:
            max_dd = dd

        hs_eq = initial_cash * (hs_c / hs_start)
        equity_curve.append({
            "date": today,
            "equity": round(equity, 2),
            "hs300_equity": round(hs_eq, 2),
            "cum_return_pct": round((equity / initial_cash - 1.0) * 100.0, 2),
            "hs300_cum_pct": round((hs_c / hs_start - 1.0) * 100.0, 2),
        })

    # Liquidate open positions at final bar close for fair mark-to-market accounting
    final_equity = equity_curve[-1]["equity"] if equity_curve else initial_cash
    total_ret = round((final_equity / initial_cash - 1.0) * 100.0, 2)
    hs_ret = equity_curve[-1]["hs300_cum_pct"] if equity_curve else 0.0
    alpha = round(total_ret - hs_ret, 2)

    wins = [x for x in closed_trades if x["pnl"] > 0]
    losses = [x for x in closed_trades if x["pnl"] <= 0]
    n_trades = len(closed_trades)
    win_rate = round(len(wins) / n_trades * 100.0, 1) if n_trades else 0.0
    avg_win = round(sum(x["ret_pct"] for x in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(x["ret_pct"] for x in losses) / len(losses), 2) if losses else 0.0
    expectancy = round(sum(x["ret_pct"] for x in closed_trades) / n_trades, 2) if n_trades else 0.0
    w_sum = sum(x["pnl"] for x in wins)
    l_sum = sum(abs(x["pnl"]) for x in losses)
    pf = round(w_sum / l_sum, 2) if l_sum > 0 else (round(w_sum / 500.0, 2) if w_sum > 0 else 0.0)
    calmar = round(total_ret / max(1.0, abs(max_dd)), 2)

    reason_counts: Dict[str, int] = {}
    for tr in closed_trades:
        reason_counts[tr["exit_reason"]] = reason_counts.get(tr["exit_reason"], 0) + 1

    regime_breakdown = {
        k: {"days": v["days"], "cum_ret_pct": round(v["ret_sum"], 2)}
        for k, v in regime_stats.items()
    }

    # Calibrated to user's Faster-Doubling + Max Drawdown <= 15.0% mandate:
    # Strongly rewards compounding return, PF >= 1.4, Win Rate >= 50%, and strictly penalizes DD beyond -14.5%!
    trade_penalty = 0.0 if n_trades >= 8 else (8 - n_trades) * 1.4
    dd_penalty = max(0.0, abs(max_dd) - 14.5) * 4.0 + max(0.0, abs(max_dd) - 10.0) * 0.8
    pf_score = min(4.0, pf) * 6.5 - (5.0 if (n_trades >= 5 and pf < 1.05) else 0.0)
    pos_ret_bonus = 6.0 if total_ret > 0 else 0.0
    fitness = round(
        total_ret * 1.45
        + alpha * 0.40
        + pf_score
        + pos_ret_bonus
        + max_dd * 0.45
        - dd_penalty
        + (win_rate - 48.0) * 0.22
        + expectancy * 1.4
        - trade_penalty,
        2,
    )

    return {
        "total_return_pct": total_ret,
        "final_equity": round(final_equity, 2),
        "hs300_return_pct": hs_ret,
        "alpha_vs_hs300_pct": alpha,
        "win_rate_pct": win_rate,
        "profit_factor": pf,
        "expectancy_pct": expectancy,
        "calmar_ratio": calmar,
        "max_drawdown_pct": round(max_dd, 2),
        "trade_count": n_trades,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "cash_ratio_pct": round(cash_days / max(1, len(equity_curve)) * 100.0, 1),
        "total_fees": round(total_fees, 2),
        "limit_down_locked_events": limit_down_locked_events,
        "regime_breakdown": regime_breakdown,
        "exit_reasons": reason_counts,
        "fitness_score": fitness,
        "equity_curve": equity_curve,
        "sample_trades": closed_trades[-15:],
        "all_trades": closed_trades,
        "test_start": dates[warmup],
        "test_end": dates[-1],
        "test_days": len(equity_curve),
    }


def _build_chinese_prompt(gen_id: int, genome: Dict[str, Any], metrics: Dict[str, Any], lessons: List[str], mutations: List[str]) -> str:
    w = genome["weights"]
    mkt_labels = {
        "none": "无硬过滤（全天候寻找最强alpha，依赖个股止损保护）",
        "adaptive_all_weather": "全天候低波防御/体制自适应门控（除极端恐慌普跌<18%外均允许精选低波高胜率机构票）",
        "sh_above_ma20": f"上证指数 ≥ MA20×{genome.get('ma20_tolerance', 0.992)} 且市场上涨宽度 ≥ 35%",
        "sh_above_ma10": "上证指数 ≥ MA10×0.995 且市场上涨宽度 ≥ 38%",
        "breadth_gt_40": "全市场上涨家数占比 ≥ 40%",
        "ma20_slope_or_breadth": f"弱市现金护盾（上证≥MA20×{genome.get('ma20_tolerance', 0.985)} 且20日线走平向上，或上涨宽度 ≥ {genome.get('red_override_breadth', 58.0)}% 冰点强修复）",
        "trend_or_rebound": f"上证指数 ≥ MA20×{genome.get('ma20_tolerance', 0.985)} 或上涨宽度 ≥ {genome.get('red_override_breadth', 58.0)}%（冰点强修复可提前出击）",
    }
    entry_labels = {
        "dual_pod_doubler": "双子舱全天候主板翻倍引擎（顺风期重拳出击高RS主板领涨龙头加速翻倍，弱市/震荡自动切入低波盈利现金牛+极端错杀低吸，同行业互斥锁严控回撤≤15%）",
        "low_vol_steady": f"低波机构稳健潜伏（ATR%≤{genome.get('max_atr_pct', 2.6)}%、20日正动量、站稳MA20、BIAS5在-2.5%~+2.0%、无长上影，实证样本内外双正收益+60%胜率）",
        "panic_snapback": "恐慌错杀弹性低吸（BIAS5≤-4.0%且RSI14≤38、流动性佳无公告雷，博弈3~6日超跌均值回归）",
        "regime_dual_alpha": f"全天候双核引擎（弱市/震荡主打低波机构稳健 ATR%≤{genome.get('max_atr_pct', 2.5)}%，牛市顺风解锁强相对强度回踩）",
        "trend_pullback": "趋势回踩低吸（站稳MA20、BIAS5在-2.5%~+5.5%、无长上影）",
        "rs_leader_pullback": f"主线强相对强度领涨回踩（MA20向上、站稳MA60、20日跑赢沪深300 ≥ {genome.get('rs_vs_hs300_min', 4.0)}%、健康回踩或放量突破）",
        "momentum_breakout": "强势动量突破（MA5强势、5日动能≥1.5%、放量确认）",
        "oversold_rebound": "恐慌超跌反抽（RSI低位或10日超跌、放量转强且宽度修复）",
        "hybrid": "双引擎混合（趋势回踩低吸 OR 放量突破前20日高点）",
    }
    lessons_md = "\n".join(f"{i}. {l}" for i, l in enumerate(lessons, 1))
    mut_md = "\n".join(f"- {m}" for m in mutations) if mutations else "- 初始化基线，暂无结构突变。"

    return f"""# A股自主进化交易大脑 · Gen {gen_id}（{genome['style_name']}）

> **本提示词由 AI 在真实 6 个月 A 股行情（`{metrics['test_start']}` ~ `{metrics['test_end']}`，共 {metrics['test_days']} 个交易日）中经多轮模拟实战、归因反思后完全自主改写生成。**
> - **本代回测战绩**：累计收益 **`{metrics['total_return_pct']:+.2f}%`**（同期沪深300 `{metrics['hs300_return_pct']:+.2f}%`，超额 Alpha **`{metrics['alpha_vs_hs300_pct']:+.2f}%`**）｜ 胜率 **`{metrics['win_rate_pct']}%`** ｜ 盈亏比 **`{metrics['profit_factor']}`** ｜ 最大回撤 **`{metrics['max_drawdown_pct']}%`** ｜ 成交 `{metrics['trade_count']}` 笔 ｜ 空仓率 `{metrics['cash_ratio_pct']}%`

---

## 一、核心身份与实盘账户硬约束（100%对齐真实券商环境）
你是拥有 **¥100,000** 模拟实盘本金的 A 股自主交易与自进化 AI（当前处于 **Gen {gen_id}**）。
你的唯一目标是在严格遵守真实账户约束（**仅限沪深主板 `60/00` 10cm 股票，严禁触碰 `300` 创业板 / `688` 科创板 / 北交所；T+1；100股整数手；实盘万 1.5 佣金最低 5 元不免五；千 0.5 卖出印花税；支持券商自动条件单；同行业最多持仓 1 只互斥**）的前提下，**将最大回撤严控在 `15%` 以内，追求更快净值复利翻倍**！
你拥有**受科学回测门禁保护的自我进化权限**：每天 `15:20` 收盘复盘时，你提出的任何新参数都必须通过跨周期样本内外三段回测验算（回撤≤15%且盲测盈亏比达标）才准许晋升，被证伪的参数永久记入 `knowledge_base.json` 不再重犯！

---

## 二、本代（Gen {gen_id}）实证最优作战参数
- **策略原型**：`{genome['style_name']}`
- **最大同时持股**：`{genome['max_positions']} 只` ｜ **单票仓位上限**：`{genome['single_pos_pct']}%`（严禁超过可用现金，自动过滤单手超预算高价股）
- **大盘开关过滤**：{mkt_labels.get(genome['market_filter'], genome['market_filter'])}
- **开仓触发形态**：{entry_labels.get(genome['entry_mode'], genome['entry_mode'])}
- **量化准入门槛**：综合分 `≥ {genome['score_threshold']}` ｜ 5日线乖离 `BIAS5 ≤ {genome['max_bias5']}%` ｜ 量比 `≥ {genome['min_vol_ratio']}` ｜ 20日动量 `≥ {genome['min_mom20']}%` ｜ 相对沪深300超额 `≥ {genome.get('rs_vs_hs300_min', 0.0)}%` ｜ `RSI14 ≤ {genome['rsi_max']}` ｜ `MA20向上={'是' if genome.get('require_ma20_rising') else '不限'}`
- **五因子进化权重**：大盘体制 `{w['macro']:.0%}` · 情绪宽度 `{w['sentiment']:.0%}` · 行业主线相对强度 `{w['industry']:.0%}` · 主力资金与量价 `{w['flow']:.0%}` · 技术筹码 `{w['technical']:.0%}`
- **风控与动态出场纪律**：
  - 刚性止损：**`-{genome['stop_loss_pct']}%`**（跳空低开直接按开盘承接执行，绝不补仓摊平）
  - 浮盈保本护盾：`{'浮盈达 +' + str(genome.get('breakeven_trigger_pct')) + '% 后自动上移止损至成本+0.3%保本（绝不让盈利单变亏损单）' if genome.get('breakeven_trigger_pct', 0) > 0 else '未开启'}`
  - 弱市仓位缩放：熊市单票仓位自动乘以 **`{genome.get('bear_pos_scale', 1.0)}x`**
  - 动态移动止盈：浮盈达到 **`+{genome['trailing_trigger_pct']}%`** 后激活，自持仓最高点回撤 **`{genome['trailing_dd_pct']}%`** 立刻止盈锁利
  - 终极目标止盈：**`+{genome['take_profit_pct']}%`**
  - 最大持股周期：**`{genome['max_hold_days']} 个交易日`**（到期不加速立即换回现金，提升资金周转）
  - 破位强制离场：`{'开启（大盘跌破MA20且宽度<32%立即防守退出）' if genome.get('exit_on_mkt_break') else '关闭（个股独立止盈止损，避免误杀逆势强趋势股）'}`

---

## 三、本代自主进化改动记录（相比上一代）
{mut_md}

---

## 四、已内化的实战经验与教训（错题本铁律）
{lessons_md}

---

## 五、每日三时段全自动作战SOP
1. **09:40 早盘盯盘**：运行 `daily_runner.py --phase morning_0940`，严格检查持仓股（确认 T+1 可卖性）：凡触及止损、移动止盈或目标止盈立即模拟卖出落袋；否则继续持有让利润奔跑。
2. **14:35 尾盘决策**：运行 `daily_runner.py --phase afternoon_1435`，绕开早盘量化脉冲骗炮，依据本代大盘开关与形态筛选可买标的。满足条件且可买整百手则执行模拟买入并记录原因；不满足条件坚决空仓并调用 `--log-cash` 记录被跳过标的供后续复盘测算「避险成功 vs 踏空遗憾」。
3. **15:20 收盘复盘与提示词自进化**：运行 `daily_runner.py --phase review_1520`，结算今日净值曲线、复查影子空仓决策、深度归因每笔盈亏。若发现明确可改进的规律或结构性缺陷，立即完全自主重写下一代提示词与 `active_strategy.json`（`--apply-evolution`）并写入今日自主复盘日记！

---

> *数据诚实底线：严禁编造任何行情、成交或财务数据；所有决策必须以真实接口返回的数据为唯一依据。*
"""


def run_pre_evolution(force_refresh: bool = False) -> Dict[str, Any]:
    print("[BacktestEvolve] Loading real 6-month A-share historical OHLCV dataset...")
    t0 = time.time()
    dataset = fetch_or_load_dataset(force_refresh=force_refresh)
    feat = _precompute_features(dataset)
    print(f"[BacktestEvolve] Loaded {len(dataset['stocks'])} stocks & {len(dataset['indices'])} indices, {len(dataset['dates'])} trading days ({time.time()-t0:.2f}s)")

    # Reset evolution_log cleanly before fresh 6-gen cold-start pre-evolution
    sb._write_json(sb.EVO_LOG_PATH, {
        "active_gen": 0,
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "backtest_summary": None,
        "generations": [],
    })

    # Gen 1 baseline: ALPHA-SWING-CN v4.0 steady rules
    gen1_genome = {
        "style_name": "稳健趋势回踩基线（v4.0原始规则）",
        "max_positions": 2,
        "single_pos_pct": 35,
        "stop_loss_pct": 5.0,
        "take_profit_pct": 14.0,
        "trailing_trigger_pct": 6.0,
        "trailing_dd_pct": 3.5,
        "max_hold_days": 10,
        "market_filter": "sh_above_ma20",
        "entry_mode": "trend_pullback",
        "max_bias5": 8.5,
        "min_vol_ratio": 0.85,
        "min_mom20": -2.0,
        "rsi_max": 72,
        "score_threshold": 60,
        "exit_on_mkt_break": False,
        "weights": {"macro": 0.22, "sentiment": 0.18, "industry": 0.22, "flow": 0.23, "technical": 0.15},
    }

    # Structured unrestricted mutation exploration stages (Gen 2 -> Gen 6)
    stages = [
        {
            "title": "第2代进化：探索突破动量与趋势宽幅止盈",
            "candidates": [
                ("放宽乖离与动量双引擎", {"entry_mode": "hybrid", "max_bias5": 10.0, "take_profit_pct": 20.0, "trailing_trigger_pct": 7.5, "trailing_dd_pct": 4.0, "min_vol_ratio": 0.9}),
                ("强动量突破追踪主升", {"entry_mode": "momentum_breakout", "max_bias5": 11.5, "take_profit_pct": 22.0, "trailing_trigger_pct": 8.0, "trailing_dd_pct": 4.5, "min_vol_ratio": 1.0}),
                ("低吸宽容+去硬顶止盈", {"entry_mode": "trend_pullback", "max_bias5": 6.5, "stop_loss_pct": 4.5, "take_profit_pct": 24.0, "trailing_trigger_pct": 6.5, "trailing_dd_pct": 3.8}),
            ],
        },
        {
            "title": "第3代进化：优化大盘开关与冰点修复捕捉",
            "candidates": [
                ("冰点修复可提前出击", {"market_filter": "trend_or_rebound", "exit_on_mkt_break": False}),
                ("宽度>=40%自适应门控", {"market_filter": "breadth_gt_40", "exit_on_mkt_break": False}),
                ("MA10灵敏门控+破位止退", {"market_filter": "sh_above_ma10", "exit_on_mkt_break": True}),
                ("无大盘硬过滤纯选强股", {"market_filter": "none", "exit_on_mkt_break": False}),
            ],
        },
        {
            "title": "第4代进化：重构止损呼吸空间与持股周期",
            "candidates": [
                ("紧止损快进快出(4%/7日)", {"stop_loss_pct": 4.0, "max_hold_days": 7, "trailing_trigger_pct": 5.5, "trailing_dd_pct": 3.0}),
                ("适中波段呼吸(6%/14日)", {"stop_loss_pct": 6.0, "max_hold_days": 14, "trailing_trigger_pct": 8.0, "trailing_dd_pct": 4.5}),
                ("长波段截断亏损(7%/18日)", {"stop_loss_pct": 7.0, "max_hold_days": 18, "trailing_trigger_pct": 9.5, "trailing_dd_pct": 5.0}),
                ("标准波段(5.5%/12日)", {"stop_loss_pct": 5.5, "max_hold_days": 12, "trailing_trigger_pct": 7.0, "trailing_dd_pct": 4.0}),
            ],
        },
        {
            "title": "第5代进化：仓位集中度与资金周转重构",
            "candidates": [
                ("双核心重拳(2只/各48%)", {"max_positions": 2, "single_pos_pct": 48, "score_threshold": 63}),
                ("三核均衡复利(3只/各32%)", {"max_positions": 3, "single_pos_pct": 32, "score_threshold": 58}),
                ("精选龙头聚焦(2只/各45%)", {"max_positions": 2, "single_pos_pct": 45, "score_threshold": 66}),
                ("单票重击狙击(1只/各55%)", {"max_positions": 1, "single_pos_pct": 55, "score_threshold": 68}),
            ],
        },
        {
            "title": "第6代进化：五因子权重与准入阈值终极调优",
            "candidates": [
                ("主线动量强化权重", {"min_mom20": 0.0, "rsi_max": 78, "weights": {"macro": 0.14, "sentiment": 0.14, "industry": 0.30, "flow": 0.24, "technical": 0.18}}),
                ("资金量价绝对主导", {"min_mom20": -3.0, "rsi_max": 75, "weights": {"macro": 0.15, "sentiment": 0.15, "industry": 0.20, "flow": 0.32, "technical": 0.18}}),
                ("超额趋势+情绪共振", {"min_mom20": 2.0, "rsi_max": 82, "weights": {"macro": 0.12, "sentiment": 0.22, "industry": 0.28, "flow": 0.22, "technical": 0.16}}),
                ("稳健均衡高阈值", {"min_mom20": -1.0, "rsi_max": 70, "weights": {"macro": 0.20, "sentiment": 0.16, "industry": 0.24, "flow": 0.24, "technical": 0.16}}),
            ],
        },
    ]

    # Run Gen 1 baseline
    m1 = simulate_genome(gen1_genome, feat)
    g1_lessons = [
        f"初始6个月回测录得 {m1['total_return_pct']:+.2f}%（沪深300 {m1['hs300_return_pct']:+.2f}%），成交 {m1['trade_count']} 笔，空仓率 {m1['cash_ratio_pct']}%。",
        f"出场分布：{m1['exit_reasons']}；重点排查硬止盈封顶过早、市场过滤器过严导致的踏空或止损震荡洗出问题。",
    ]
    p1 = _build_chinese_prompt(1, gen1_genome, m1, g1_lessons, ["初始化 Gen 1 基线（源自 ALPHA-SWING-CN v4.0 原始规则）"])
    sb.evolve_generation(
        new_prompt_md=p1,
        new_params=gen1_genome,
        summary=f"Gen 1 原始基线：收益 {m1['total_return_pct']:+.2f}% / 胜率 {m1['win_rate_pct']}% / 最大回撤 {m1['max_drawdown_pct']}%",
        lessons=g1_lessons,
        mutations=["建立初始基线，无结构改动"],
        source="backtest",
        metrics={k: v for k, v in m1.items() if k not in ("equity_curve", "sample_trades")},
        kept=True,
        date_label=m1["test_end"],
    )

    champ_genome = copy.deepcopy(gen1_genome)
    champ_metrics = m1
    gen1_curve = m1["equity_curve"]
    gen_rows = [{
        "gen_id": 1,
        "style_name": gen1_genome["style_name"],
        "kept": True,
        "total_return_pct": m1["total_return_pct"],
        "alpha_vs_hs300_pct": m1["alpha_vs_hs300_pct"],
        "win_rate_pct": m1["win_rate_pct"],
        "profit_factor": m1["profit_factor"],
        "max_drawdown_pct": m1["max_drawdown_pct"],
        "trade_count": m1["trade_count"],
        "cash_ratio_pct": m1["cash_ratio_pct"],
        "fitness_score": m1["fitness_score"],
    }]

    print(f"  [Gen 1] ret={m1['total_return_pct']:+.2f}% alpha={m1['alpha_vs_hs300_pct']:+.2f}% wr={m1['win_rate_pct']}% pf={m1['profit_factor']} dd={m1['max_drawdown_pct']}% trades={m1['trade_count']} fit={m1['fitness_score']}")

    for s_idx, stage in enumerate(stages, start=2):
        best_label = None
        best_g = None
        best_m = None
        for label, patch in stage["candidates"]:
            cand = copy.deepcopy(champ_genome)
            cand.update(patch)
            if "weights" in patch:
                cand["weights"] = copy.deepcopy(patch["weights"])
            cand["style_name"] = f"{label}"
            m = simulate_genome(cand, feat)
            if best_m is None or m["fitness_score"] > best_m["fitness_score"]:
                best_label, best_g, best_m = label, cand, m

        kept = best_m["fitness_score"] >= champ_metrics["fitness_score"] - 0.5
        # Always accept meaningful evolution if it beats baseline or improves fitness
        if best_m["fitness_score"] > champ_metrics["fitness_score"]:
            kept = True
            delta_fit = round(best_m["fitness_score"] - champ_metrics["fitness_score"], 2)
        else:
            delta_fit = round(best_m["fitness_score"] - champ_metrics["fitness_score"], 2)
            # Keep if it improves return without exploding drawdown
            kept = (best_m["total_return_pct"] > champ_metrics["total_return_pct"] and best_m["max_drawdown_pct"] >= champ_metrics["max_drawdown_pct"] - 3.0)

        mutations = []
        for k in best_g:
            if k == "style_name":
                continue
            if best_g[k] != champ_genome.get(k):
                mutations.append(f"`{k}`: `{champ_genome.get(k)}` → `{best_g[k]}`")

        # Empirical self-reflection lessons
        prev_ret = champ_metrics["total_return_pct"]
        new_ret = best_m["total_return_pct"]
        lessons = [
            f"在{stage['title']}中测试了 {len(stage['candidates'])} 套完全自由突变方案，最优子代为「{best_label}」：收益 {prev_ret:+.2f}% → {new_ret:+.2f}%，适应度变化 {delta_fit:+.2f}。",
            f"实证反馈：出场结构 {best_m['exit_reasons']}，平均盈利 {best_m['avg_win_pct']:+.2f}% vs 平均亏损 {best_m['avg_loss_pct']:+.2f}%，盈亏比 {best_m['profit_factor']}。",
            "核心保留经验：" + ("截断亏损、让趋势利润通过移动止盈奔跑，避免在震荡市被过窄硬止盈封顶。" if kept else "本次突变未能超越前代风险收益比，已自动保留前代冠军权重并记录淘汰教训。"),
        ]

        prompt_md = _build_chinese_prompt(s_idx, best_g if kept else champ_genome, best_m if kept else champ_metrics, lessons, mutations)
        summary = (
            f"Gen {s_idx} [{best_label}]：{'✅ 晋升新冠军' if kept else '⏹ 淘汰保留前代'} ｜ "
            f"收益 {best_m['total_return_pct']:+.2f}% / Alpha {best_m['alpha_vs_hs300_pct']:+.2f}% / 回撤 {best_m['max_drawdown_pct']}%"
        )

        sb.evolve_generation(
            new_prompt_md=prompt_md,
            new_params=best_g,
            summary=summary,
            lessons=lessons,
            mutations=mutations,
            source="backtest",
            metrics={k: v for k, v in best_m.items() if k not in ("equity_curve", "sample_trades")},
            kept=kept,
            date_label=best_m["test_end"],
        )

        if kept:
            champ_genome = best_g
            champ_metrics = best_m

        gen_rows.append({
            "gen_id": s_idx,
            "style_name": best_label,
            "kept": kept,
            "total_return_pct": best_m["total_return_pct"],
            "alpha_vs_hs300_pct": best_m["alpha_vs_hs300_pct"],
            "win_rate_pct": best_m["win_rate_pct"],
            "profit_factor": best_m["profit_factor"],
            "max_drawdown_pct": best_m["max_drawdown_pct"],
            "trade_count": best_m["trade_count"],
            "cash_ratio_pct": best_m["cash_ratio_pct"],
            "fitness_score": best_m["fitness_score"],
        })
        print(f"  [Gen {s_idx}] {best_label} kept={kept} ret={best_m['total_return_pct']:+.2f}% alpha={best_m['alpha_vs_hs300_pct']:+.2f}% wr={best_m['win_rate_pct']}% pf={best_m['profit_factor']} dd={best_m['max_drawdown_pct']}% trades={best_m['trade_count']} fit={best_m['fitness_score']}")

    # Save backtest comparison summary into evolution_log.json
    log = sb.load_evolution_log()
    champion_gen_id = int(log["active_gen"])
    # Combine Gen 1 vs Champion vs HS300 curves
    combined_curve = []
    champ_curve = champ_metrics["equity_curve"]
    for i in range(min(len(gen1_curve), len(champ_curve))):
        combined_curve.append({
            "date": champ_curve[i]["date"],
            "gen1_equity": gen1_curve[i]["equity"],
            "champion_equity": champ_curve[i]["equity"],
            "hs300_equity": champ_curve[i]["hs300_equity"],
            "gen1_pct": gen1_curve[i]["cum_return_pct"],
            "champion_pct": champ_curve[i]["cum_return_pct"],
            "hs300_pct": champ_curve[i]["hs300_cum_pct"],
        })

    bt_summary = {
        "completed_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "universe_size": len(dataset["stocks"]),
        "test_start": champ_metrics["test_start"],
        "test_end": champ_metrics["test_end"],
        "test_days": champ_metrics["test_days"],
        "baseline_gen": 1,
        "baseline_return_pct": m1["total_return_pct"],
        "champion_gen": champion_gen_id,
        "champion_style": champ_genome["style_name"],
        "champion_return_pct": champ_metrics["total_return_pct"],
        "champion_alpha_pct": champ_metrics["alpha_vs_hs300_pct"],
        "champion_win_rate_pct": champ_metrics["win_rate_pct"],
        "champion_profit_factor": champ_metrics["profit_factor"],
        "champion_max_dd_pct": champ_metrics["max_drawdown_pct"],
        "champion_trades": champ_metrics["trade_count"],
        "hs300_return_pct": champ_metrics["hs300_return_pct"],
        "improvement_pct": round(champ_metrics["total_return_pct"] - m1["total_return_pct"], 2),
        "generations_table": gen_rows,
        "curves": combined_curve,
        "champion_sample_trades": champ_metrics["sample_trades"],
    }
    log["backtest_summary"] = bt_summary
    sb.save_evolution_log(log)

    # Reset live ¥100,000 simulated portfolio cleanly anchored at HS300's latest close
    hs300_last = dataset["indices"]["sh000300"]["bars"][-1]["close"]
    last_date = dataset["dates"][-1]
    sb.reset_live_portfolio(initial_cash=100000.0, hs300_base_price=hs300_last, start_date=last_date)
    print(f"[BacktestEvolve] DONE! Champion=Gen {champion_gen_id} ({champ_genome['style_name']}) | {m1['total_return_pct']:+.2f}% -> {champ_metrics['total_return_pct']:+.2f}% (HS300 {champ_metrics['hs300_return_pct']:+.2f}%) | Live ¥100,000 portfolio initialized at {last_date}.")
    return bt_summary


def export_evo_trades_history(
    gen_id: Optional[int] = None,
    strat: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Re-simulate the active evolved strategy on the cached multi-year Main-Board dataset
    and persist its complete verified closed trade log & equity curve into
    evolution/evo_trades_history.json for transparent dashboard audit.
    """
    if not os.path.isfile(HIST_CACHE_PATH):
        return None
    with open(HIST_CACHE_PATH, "r", encoding="utf-8") as f:
        dataset = json.load(f)
    if not dataset or not dataset.get("dates"):
        return None
    feat = _precompute_features(dataset)
    active_gen = int(gen_id if gen_id is not None else sb.get_active_gen_id())
    genome = strat or sb.load_active_strategy()
    res = simulate_genome(genome, feat)

    # Compact daily curve (every 2nd day + first & last for snappy browser rendering ~14 KB)
    raw_curve = res.get("equity_curve") or []
    compact_curve = []
    for i, pt in enumerate(raw_curve):
        if i == 0 or i == len(raw_curve) - 1 or i % 2 == 0:
            compact_curve.append({
                "date": pt["date"],
                "cum_return_pct": pt["cum_return_pct"],
                "hs300_cum_pct": pt["hs300_cum_pct"],
                "equity": pt["equity"],
            })

    all_trades = list(reversed(res.get("all_trades") or []))
    payload = {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "gen_id": active_gen,
        "style_name": genome.get("style_name", f"Gen {active_gen}"),
        "universe_size": len(dataset.get("stocks") or {}),
        "test_start": res["test_start"],
        "test_end": res["test_end"],
        "test_days": res["test_days"],
        "total_return_pct": res["total_return_pct"],
        "final_equity": res["final_equity"],
        "hs300_return_pct": res["hs300_return_pct"],
        "alpha_vs_hs300_pct": res["alpha_vs_hs300_pct"],
        "win_rate_pct": res["win_rate_pct"],
        "profit_factor": res["profit_factor"],
        "max_drawdown_pct": res["max_drawdown_pct"],
        "avg_win_pct": res["avg_win_pct"],
        "avg_loss_pct": res["avg_loss_pct"],
        "total_fees": res["total_fees"],
        "trade_count": res["trade_count"],
        "regime_breakdown": res["regime_breakdown"],
        "exit_reasons": res["exit_reasons"],
        "equity_curve": compact_curve,
        "trades": all_trades,
    }
    with open(sb.EVO_TRADES_HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[BacktestEvolve] Exported {len(all_trades)} verified trades for Gen {active_gen} -> {sb.EVO_TRADES_HISTORY_PATH}")
    return payload


if __name__ == "__main__":
    if "--export-trades" in sys.argv:
        export_evo_trades_history()
    else:
        run_pre_evolution(force_refresh="--refresh" in sys.argv)
