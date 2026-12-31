"""
A-Share Alpha OS — Live Market Data Connector
Pulls real-time A-share indices, market breadth, sector/concept heat,
capital flows, 7x24 financial news, K-lines, and individual stock order books
from Tencent Finance and Sina Finance public market feeds.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import math
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
}

_SESSION = requests.Session()
_SESSION.headers.update(HEADERS)

_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[float, Any]] = {}


def _get_cached(key: str, ttl: float, fn):
    now = time.time()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and (now - item[0]) < ttl:
            return item[1]
    val = fn()
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), val)
    return val


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except Exception:
        return default


def is_tradable_main_board(symbol: str, name: str = "") -> bool:
    """
    Strictly enforce user's real brokerage permissions:
    ONLY Shanghai Main Board (sh60xxxx) and Shenzhen Main Board (sz00xxxx), non-ST, non-delisting.
    Blocks ChiNext (sz300/301), STAR Market (sh688/689), and BSE (bj8/4/92).
    """
    sym = normalize_symbol(symbol)
    nm = (name or "").upper()
    if "ST" in nm or "退" in nm:
        return False
    return bool(re.match(r"^(sh60\d{4}|sz00\d{4})$", sym))


def normalize_symbol(raw: str) -> str:
    """Convert 6-digit A-share code to Tencent prefixed symbol (sh/sz/bj)."""
    s = raw.strip().lower()
    if re.match(r"^(sh|sz|bj)\d{6}$", s):
        return s
    digits = re.sub(r"\D", "", s)
    if len(digits) == 6:
        if digits.startswith(("6", "5", "9")):
            # 920xxx is Beijing Stock Exchange; 6xx/5xx is Shanghai
            if digits.startswith("92"):
                return f"bj{digits}"
            return f"sh{digits}"
        if digits.startswith(("0", "3", "1", "2")):
            return f"sz{digits}"
        if digits.startswith(("8", "4")):
            return f"bj{digits}"
        return f"sh{digits}"
    return s


def search_stocks(query: str) -> List[Dict[str, str]]:
    """Search A-share stocks by code, name, or pinyin via Tencent smartbox."""
    q = query.strip()
    if not q:
        return []
    try:
        url = f"https://smartbox.gtimg.cn/s3/?v=2&t=gp&q={quote(q)}"
        r = _SESSION.get(url, timeout=5)
        text = r.text
        m = re.search(r'v_hint="([^"]*)"', text)
        if not m:
            return []
        raw = m.group(1)
        if not raw or raw == "N":
            return []
        results: List[Dict[str, str]] = []
        for entry in raw.split("^"):
            parts = entry.split("~")
            if len(parts) < 5:
                continue
            mkt, code, name_raw, py, kind = parts[0], parts[1], parts[2], parts[3], parts[4]
            if mkt not in ("sh", "sz", "bj"):
                continue
            if not kind.startswith(("GP", "ZS", "ETF")):
                continue
            try:
                name = name_raw.encode("utf-8").decode("unicode_escape")
            except Exception:
                name = name_raw
            results.append(
                {
                    "symbol": f"{mkt}{code}",
                    "code": code,
                    "name": name,
                    "pinyin": py,
                    "type": kind,
                }
            )
            if len(results) >= 12:
                break
        return results
    except Exception:
        return []


def parse_tencent_quote_line(line: str) -> Optional[Dict[str, Any]]:
    m = re.match(r'^v_([a-z0-9_]+)="([^"]*)"', line.strip())
    if not m:
        return None
    sym = m.group(1)
    body = m.group(2)
    if not body or body == "1":
        return None
    p = body.split("~")
    if len(p) < 46:
        return None

    price = _to_float(p[3])
    prev_close = _to_float(p[4])
    open_p = _to_float(p[5])
    vol = _to_float(p[6])
    outer_vol = _to_float(p[7])  # 主动买
    inner_vol = _to_float(p[8])  # 主动卖

    bids = []
    asks = []
    for i in range(5):
        bp = _to_float(p[9 + i * 2])
        bv = _to_float(p[10 + i * 2])
        ap = _to_float(p[19 + i * 2])
        av = _to_float(p[20 + i * 2])
        bids.append({"price": bp, "vol": bv})
        asks.append({"price": ap, "vol": av})

    bid_total = sum(x["vol"] for x in bids)
    ask_total = sum(x["vol"] for x in asks)
    weibi = (
        round((bid_total - ask_total) / (bid_total + ask_total) * 100, 2)
        if (bid_total + ask_total) > 0
        else 0.0
    )
    active_buy_ratio = (
        round(outer_vol / (outer_vol + inner_vol) * 100, 2)
        if (outer_vol + inner_vol) > 0
        else 50.0
    )

    amount_wan = _to_float(p[37])
    amount_yi = round(amount_wan / 10000.0, 2)
    # Exact intraday VWAP (分时均价线 = 成交额(元) / 成交股数) for A-share stocks
    is_ashare_stk = bool(re.match(r"^(sh6|sz0|sz3|bj)", sym))
    vwap = round((amount_wan * 10000.0) / (vol * 100.0), 3) if (is_ashare_stk and vol > 0 and amount_wan > 0) else 0.0
    vwap_gap_pct = round((price - vwap) / vwap * 100.0, 2) if (vwap > 0 and price > 0) else 0.0

    return {
        "symbol": sym,
        "code": p[2],
        "name": p[1],
        "price": price,
        "prev_close": prev_close,
        "open": open_p,
        "vwap": vwap,
        "vwap_gap_pct": vwap_gap_pct,
        "above_vwap": bool(vwap <= 0 or price >= vwap * 0.997),
        "change": _to_float(p[31]),
        "change_pct": _to_float(p[32]),
        "high": _to_float(p[33]),
        "low": _to_float(p[34]),
        "volume": vol,
        "outer_vol": outer_vol,
        "inner_vol": inner_vol,
        "active_buy_ratio": active_buy_ratio,
        "amount_wan": amount_wan,
        "amount_yi": amount_yi,
        "turnover_rate": _to_float(p[38]),
        "pe_ttm": _to_float(p[39]),
        "amplitude": _to_float(p[43]),
        "float_mv_yi": _to_float(p[44]),
        "total_mv_yi": _to_float(p[45]),
        "pb": _to_float(p[46]),
        "limit_up": _to_float(p[47]) if len(p) > 47 else 0.0,
        "limit_down": _to_float(p[48]) if len(p) > 48 else 0.0,
        "vol_ratio": _to_float(p[49]) if len(p) > 49 else 0.0,
        "timestamp": p[30],
        "bids": bids,
        "asks": asks,
        "weibi": weibi,
    }


def fetch_tencent_quotes(symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    if not symbols:
        return {}
    url = f"https://qt.gtimg.cn/q={','.join(symbols)}"
    r = _SESSION.get(url, timeout=6)
    r.encoding = "gbk"
    out: Dict[str, Dict[str, Any]] = {}
    for line in r.text.strip().splitlines():
        item = parse_tencent_quote_line(line)
        if item:
            out[item["symbol"]] = item
    return out


def fetch_kline(symbol: str, count: int = 120) -> List[Dict[str, Any]]:
    """Fetch daily qfq K-lines from Tencent ifzq."""
    sym = normalize_symbol(symbol)

    def _load():
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{count},qfq"
        data = {}
        for attempt in range(2):
            try:
                r = requests.get(url, headers=HEADERS, timeout=7)
                if r.text and r.text.strip().startswith("{"):
                    data = r.json().get("data", {}).get(sym, {})
                    break
            except Exception:
                pass
            time.sleep(0.35 * (attempt + 1))
        rows = data.get("qfqday") or data.get("day") or []
        out = []
        for row in rows:
            if len(row) < 6:
                continue
            out.append(
                {
                    "date": str(row[0]),
                    "open": _to_float(row[1]),
                    "close": _to_float(row[2]),
                    "high": _to_float(row[3]),
                    "low": _to_float(row[4]),
                    "volume": _to_float(row[5]),
                }
            )
        return out

    return _get_cached(f"kline:{sym}:{count}", ttl=45.0, fn=_load)


CST = dt.timezone(dt.timedelta(hours=8))


def now_cst() -> dt.datetime:
    return dt.datetime.now(CST).replace(tzinfo=None)


def _trading_progress_ratio() -> Tuple[float, str]:
    """
    Estimate fraction of the 240-minute A-share trading session elapsed (CST UTC+8).
    Returns (ratio in [0.08, 1.0], session_label).
    """
    now = now_cst()
    hm = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return 1.0, "休市(周末)"
    if hm < 9 * 60 + 15:
        return 1.0, "盘前准备"
    if hm < 9 * 60 + 30:
        return 0.08, "集合竞价"
    if hm <= 11 * 60 + 30:
        elapsed = max(5, hm - (9 * 60 + 30))
        return min(0.5, elapsed / 240.0), "早盘交易中"
    if hm < 13 * 60:
        return 0.5, "午间休市"
    if hm <= 15 * 60:
        elapsed = 120 + (hm - 13 * 60)
        return min(1.0, elapsed / 240.0), "午盘交易中"
    return 1.0, "已收盘"


def get_indices_and_turnover() -> Dict[str, Any]:
    def _load():
        idx_syms = [
            "sh000001",  # 上证指数
            "sz399001",  # 深证成指
            "sz399006",  # 创业板指
            "sh000688",  # 科创50
            "sh000300",  # 沪深300
            "sh000852",  # 中证1000
            "sz399303",  # 国证2000
            "bj899050",  # 北证50
            "sh510300",  # 沪深300ETF (国家队风向标)
            "sh512100",  # 中证1000ETF (小盘护盘风向标)
            "hkHSI",     # 恒生指数 (港股联动领先风向标)
            "hkHSTECH",  # 恒生科技指数 (外资/科技风险偏好领先风向标)
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            f_quotes = ex.submit(fetch_tencent_quotes, idx_syms)
            f_sh_k = ex.submit(fetch_kline, "sh000001", 30)
            f_cyb_k = ex.submit(fetch_kline, "sz399006", 30)
            f_hs300_k = ex.submit(fetch_kline, "sh000300", 30)
            quotes = f_quotes.result()
            sh_k = f_sh_k.result()
            cyb_k = f_cyb_k.result()
            hs300_k = f_hs300_k.result()

        ordered = []
        etf_watch = []
        hk_watch = []
        for s in idx_syms:
            q = quotes.get(s)
            if not q:
                continue
            if s in ("sh510300", "sh512100"):
                etf_watch.append(q)
            elif s in ("hkHSI", "hkHSTECH"):
                hk_watch.append(q)
            else:
                ordered.append(q)

        sh = quotes.get("sh000001", {})
        sz = quotes.get("sz399001", {})
        bj = quotes.get("bj899050", {})
        total_amount_yi = round(
            sh.get("amount_yi", 0.0) + sz.get("amount_yi", 0.0) + bj.get("amount_yi", 0.0),
            2,
        )
        progress, session_label = _trading_progress_ratio()
        projected_amount_yi = (
            round(total_amount_yi / max(progress, 0.08), 1)
            if progress < 0.99 and total_amount_yi > 0
            else total_amount_yi
        )

        # Estimate volume ratio of SH index vs its 5-day avg volume
        sh_vol_5d = 0.0
        sh_ma5 = 0.0
        sh_ma20 = 0.0
        if len(sh_k) >= 6:
            recent = sh_k[-6:-1] if sh_k[-1]["date"] == now_cst().strftime("%Y-%m-%d") else sh_k[-5:]
            sh_vol_5d = sum(x["volume"] for x in recent) / max(1, len(recent))
        if len(sh_k) >= 20:
            closes = [x["close"] for x in sh_k]
            sh_ma5 = round(sum(closes[-5:]) / 5, 2)
            sh_ma20 = round(sum(closes[-20:]) / 20, 2)

        projected_sh_vol = (sh.get("volume", 0.0) / max(progress, 0.08)) if progress < 0.99 else sh.get("volume", 0.0)
        market_vol_ratio = round(projected_sh_vol / sh_vol_5d, 2) if sh_vol_5d > 0 else 1.0

        hs300_chg = quotes.get("sh000300", {}).get("change_pct", 0.0)
        csi1000_chg = quotes.get("sh000852", {}).get("change_pct", 0.0)
        gz2000_chg = quotes.get("sz399303", {}).get("change_pct", 0.0)
        style_spread = round(hs300_chg - csi1000_chg, 2)  # >0 大盘权重占优; <0 小盘成长活跃

        return {
            "indices": ordered,
            "etf_watch": etf_watch,
            "hk_watch": hk_watch,
            "hk_hsi_chg": quotes.get("hkHSI", {}).get("change_pct", 0.0),
            "hk_tech_chg": quotes.get("hkHSTECH", {}).get("change_pct", 0.0),
            "total_amount_yi": total_amount_yi,
            "projected_amount_yi": projected_amount_yi,
            "market_vol_ratio": market_vol_ratio,
            "session_label": session_label,
            "progress_ratio": round(progress, 3),
            "style_spread": style_spread,
            "gz2000_chg": gz2000_chg,
            "sh_ma5": sh_ma5,
            "sh_ma20": sh_ma20,
            "sh_kline": sh_k[-20:],
            "cyb_kline": cyb_k[-20:],
            "hs300_kline": hs300_k[-20:],
            "updated_at": now_cst().strftime("%Y-%m-%d %H:%M:%S"),
        }

    return _get_cached("indices_turnover", ttl=12.0, fn=_load)


def _qq_rank_page(direct: str, offset: int, count: int, sort_type: str = "priceRatio") -> Dict[str, Any]:
    url = (
        "https://proxy.finance.qq.com/cgi/cgi-bin/rank/hs/getBoardRankList"
        f"?_appver=11.17.0&board_code=aStock&sort_type={sort_type}"
        f"&direct={direct}&offset={offset}&count={count}"
    )
    r = _SESSION.get(url, timeout=6)
    return r.json().get("data", {})


def _is_limit_up(item: Dict[str, Any]) -> bool:
    code = str(item.get("code", ""))
    name = str(item.get("name", ""))
    zdf = _to_float(item.get("zdf"))
    if "ST" in name.upper():
        return zdf >= 4.85
    if code.startswith("bj"):
        return zdf >= 29.5
    if code.startswith(("sz30", "sh68")):
        return zdf >= 19.75
    return zdf >= 9.85


def _is_limit_down(item: Dict[str, Any]) -> bool:
    code = str(item.get("code", ""))
    name = str(item.get("name", ""))
    zdf = _to_float(item.get("zdf"))
    if "ST" in name.upper():
        return zdf <= -4.85
    if code.startswith("bj"):
        return zdf <= -29.5
    if code.startswith(("sz30", "sh68")):
        return zdf <= -19.75
    return zdf <= -9.85


def _binary_search_threshold(total: int, threshold: float, strict_gt: bool = True) -> int:
    """
    Find how many stocks have zdf > threshold (if strict_gt) or zdf >= threshold
    in the descending-sorted Tencent aStock list. ~12 tiny API calls, < 0.7s.
    """
    lo, hi = 0, total
    while lo < hi:
        mid = (lo + hi) // 2
        d = _qq_rank_page("down", mid, 1)
        rl = d.get("rank_list") or []
        if not rl:
            hi = mid
            continue
        val = _to_float(rl[0].get("zdf"))
        cond = (val > threshold) if strict_gt else (val >= threshold)
        if cond:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _fetch_short_term_microstructure(top_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Compute exact real-time A-share short-term relay & emotion microstructure:
    - sealed_limit_up / broken_limit_up / broken_limit_rate (炸板率) via 1 batch Tencent quote call
    - yesterday_lianban_chg (昨日连板指数实时溢价率 via pt02031398)
    - relay_health label
    """
    # Collect up to 95 non-ST top gainers (plus pt02031398) in one fast HTTP call
    check_syms = []
    for x in top_list[:110]:
        sym = str(x.get("code", ""))
        name = str(x.get("name", ""))
        if not sym or "ST" in name.upper():
            continue
        if _to_float(x.get("zdf")) < 3.0 and len(check_syms) >= 60:
            break
        check_syms.append(sym)
        if len(check_syms) >= 90:
            break

    query_syms = check_syms + ["pt02031398"]
    sealed = 0
    broken = 0
    ylb_chg = 0.0
    try:
        # Tencent supports up to ~100 symbols per request cleanly
        qmap = fetch_tencent_quotes(query_syms)
        pt_q = qmap.get("pt02031398")
        if pt_q:
            ylb_chg = round(float(pt_q.get("change_pct", 0.0)), 2)
        for sym in check_syms:
            q = qmap.get(sym)
            if not q:
                continue
            lu_p = float(q.get("limit_up") or 0.0)
            hi_p = float(q.get("high") or 0.0)
            cur_p = float(q.get("price") or 0.0)
            if lu_p <= 0 or cur_p <= 0:
                continue
            eps = max(0.01, lu_p * 0.0012)
            if cur_p >= lu_p - eps:
                sealed += 1
            elif hi_p >= lu_p - eps:
                broken += 1
    except Exception:
        pass

    touched = sealed + broken
    broken_rate = round(broken / touched * 100.0, 1) if touched > 0 else 0.0
    if ylb_chg <= -3.0 or (broken_rate >= 45.0 and touched >= 12):
        relay_health = "接力核按钮/高炸板风险"
    elif ylb_chg >= 2.0 and broken_rate <= 28.0:
        relay_health = "连板接力强赚钱效应"
    elif ylb_chg >= 0.3 and broken_rate <= 36.0:
        relay_health = "接力温和偏暖"
    else:
        relay_health = "短线接力分化"

    return {
        "sealed_limit_up": sealed,
        "broken_limit_up": broken,
        "broken_limit_rate": broken_rate,
        "yesterday_lianban_chg": ylb_chg,
        "relay_health": relay_health,
    }


def get_market_breadth() -> Dict[str, Any]:
    """
    Compute real-time full-market A-share breadth across ~5,580 stocks:
    up / flat / down counts, median change %, limit-up & limit-down counts,
    +5% / -5% counts, exact broken-limit rate (炸板率), yesterday-lianban premium,
    and top gainers / losers / turnover leaders.
    """
    def _load():
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            f_top = ex.submit(_qq_rank_page, "down", 0, 160, "priceRatio")
            f_bot = ex.submit(_qq_rank_page, "up", 0, 160, "priceRatio")
            f_amt = ex.submit(_qq_rank_page, "down", 0, 20, "turnover")
            top_data = f_top.result()
            bot_data = f_bot.result()
            amt_data = f_amt.result()

        total = int(top_data.get("total", 5500))
        top_list = top_data.get("rank_list") or []
        bot_list = bot_data.get("rank_list") or []
        amt_list = amt_data.get("rank_list") or []

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            f_up = ex.submit(_binary_search_threshold, total, 0.0, True)
            f_nonneg = ex.submit(_binary_search_threshold, total, 0.0, False)
            f_gt5 = ex.submit(_binary_search_threshold, total, 5.0, True)
            f_lt_m5 = ex.submit(_binary_search_threshold, total, -5.0, False)
            f_mid = ex.submit(_qq_rank_page, "down", total // 2, 1, "priceRatio")
            f_micro = ex.submit(_fetch_short_term_microstructure, top_list)

            up_count = f_up.result()
            nonneg_count = f_nonneg.result()
            gt5_count = f_gt5.result()
            non_lt_m5_count = f_lt_m5.result()
            mid_data = f_mid.result()
            micro = f_micro.result()

        flat_count = max(0, nonneg_count - up_count)
        down_count = max(0, total - nonneg_count)
        lt_m5_count = max(0, total - non_lt_m5_count)
        mid_rl = mid_data.get("rank_list") or []
        median_chg = _to_float(mid_rl[0].get("zdf")) if mid_rl else 0.0

        limit_ups = [x for x in top_list if _is_limit_up(x)]
        limit_downs = [x for x in bot_list if _is_limit_down(x)]
        non_st_lu = [x for x in limit_ups if "ST" not in str(x.get("name", "")).upper()]
        non_st_ld = [x for x in limit_downs if "ST" not in str(x.get("name", "")).upper()]

        # Estimate short-term sentiment height via max 10-day gain among limit-up leaders
        max_d10 = max((_to_float(x.get("zdf_d10")) for x in non_st_lu[:30]), default=0.0)
        # Approximate implied streak height (rough proxy when exact streak pool is unavailable)
        est_height = max(1, int(round(math.log(1 + max(0, max_d10) / 100.0) / math.log(1.10)))) if non_st_lu else 0

        def _fmt_stock(x: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "symbol": x.get("code", ""),
                "code": re.sub(r"^[a-z]+", "", str(x.get("code", ""))),
                "name": x.get("name", ""),
                "price": _to_float(x.get("zxj")),
                "change_pct": _to_float(x.get("zdf")),
                "d5_pct": _to_float(x.get("zdf_d5")),
                "d10_pct": _to_float(x.get("zdf_d10")),
                "d20_pct": _to_float(x.get("zdf_d20")),
                "turnover_rate": _to_float(x.get("hsl")),
                "vol_ratio": _to_float(x.get("lb")),
                "amount_yi": round(_to_float(x.get("turnover")) / 10000.0, 2),
                "float_mv_yi": round(_to_float(x.get("ltsz")), 1),
                "pe_ttm": _to_float(x.get("pe_ttm")),
                "main_net_wan": round(_to_float(x.get("zljlr")), 1),
                "is_limit_up": _is_limit_up(x),
                "is_limit_down": _is_limit_down(x),
            }

        return {
            "total": total,
            "up_count": up_count,
            "flat_count": flat_count,
            "down_count": down_count,
            "up_ratio": round(up_count / max(1, total) * 100, 1),
            "median_chg": round(median_chg, 2),
            "limit_up_count": len(limit_ups),
            "limit_up_non_st": len(non_st_lu),
            "limit_down_count": len(limit_downs),
            "limit_down_non_st": len(non_st_ld),
            "sealed_limit_up": micro["sealed_limit_up"],
            "broken_limit_up": micro["broken_limit_up"],
            "broken_limit_rate": micro["broken_limit_rate"],
            "yesterday_lianban_chg": micro["yesterday_lianban_chg"],
            "relay_health": micro["relay_health"],
            "gt5_count": gt5_count,
            "lt_m5_count": lt_m5_count,
            "est_streak_height": min(12, est_height),
            "top_gainers": [_fmt_stock(x) for x in top_list[:18]],
            "top_losers": [_fmt_stock(x) for x in bot_list[:15]],
            "turnover_leaders": [_fmt_stock(x) for x in amt_list[:15]],
        }

    return _get_cached("market_breadth", ttl=20.0, fn=_load)


def _fetch_qq_plates(board_type: str, count: int = 16) -> List[Dict[str, Any]]:
    url = (
        "https://proxy.finance.qq.com/cgi/cgi-bin/rank/pt/getRank"
        f"?_appver=11.17.0&board_type={board_type}&sort_type=priceRatio"
        f"&direct=down&offset=0&count={count}"
    )
    r = _SESSION.get(url, timeout=6)
    items = r.json().get("data", {}).get("rank_list") or []
    out = []
    for x in items:
        lzg = x.get("lzg") or {}
        zgb = str(x.get("zgb", "0/0"))
        up_n, tot_n = 0, 1
        if "/" in zgb:
            a, b = zgb.split("/", 1)
            up_n, tot_n = int(_to_float(a)), max(1, int(_to_float(b)))
        out.append(
            {
                "code": x.get("code", ""),
                "name": x.get("name", ""),
                "change_pct": _to_float(x.get("zdf")),
                "d5_pct": _to_float(x.get("zdf_d5")),
                "d20_pct": _to_float(x.get("zdf_d20")),
                "turnover_rate": _to_float(x.get("hsl")),
                "vol_ratio": _to_float(x.get("lb")),
                "main_net_yi": round(_to_float(x.get("zljlr")) / 10000.0, 2),
                "main_net_d5_yi": round(_to_float(x.get("zljlr_d5")) / 10000.0, 2),
                "breadth_str": zgb,
                "breadth_pct": round(up_n / tot_n * 100, 1),
                "leader": {
                    "symbol": lzg.get("code", ""),
                    "name": lzg.get("name", ""),
                    "change_pct": _to_float(lzg.get("zdf")),
                    "price": _to_float(lzg.get("zxj")),
                },
            }
        )
    return out


def _fetch_sina_sector_flow() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    url_in = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_bk?page=1&num=12&sort=netamount&asc=0&fenlei=0"
    url_out = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_bk?page=1&num=8&sort=netamount&asc=1&fenlei=0"
    inflows, outflows = [], []
    try:
        r1 = _SESSION.get(url_in, timeout=6).json()
        for x in r1 or []:
            inflows.append(
                {
                    "name": x.get("name", ""),
                    "change_pct": round(_to_float(x.get("avg_changeratio")) * 100, 2),
                    "net_yi": round(_to_float(x.get("netamount")) / 1e8, 2),
                    "net_ratio": round(_to_float(x.get("ratioamount")) * 100, 2),
                    "leader_symbol": x.get("ts_symbol", ""),
                    "leader_name": x.get("ts_name", ""),
                    "leader_chg": round(_to_float(x.get("ts_changeratio")) * 100, 2),
                }
            )
    except Exception:
        pass
    try:
        r2 = _SESSION.get(url_out, timeout=6).json()
        for x in r2 or []:
            outflows.append(
                {
                    "name": x.get("name", ""),
                    "change_pct": round(_to_float(x.get("avg_changeratio")) * 100, 2),
                    "net_yi": round(_to_float(x.get("netamount")) / 1e8, 2),
                    "net_ratio": round(_to_float(x.get("ratioamount")) * 100, 2),
                }
            )
    except Exception:
        pass
    return inflows, outflows


def _fetch_sina_stock_flow(num: int = 18) -> List[Dict[str, Any]]:
    url = f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_ssggzj?page=1&num={num}&sort=netamount&asc=0&bankuai=&shichang="
    try:
        rows = _SESSION.get(url, timeout=6).json()
        out = []
        for x in rows or []:
            out.append(
                {
                    "symbol": x.get("symbol", ""),
                    "code": re.sub(r"^[a-z]+", "", str(x.get("symbol", ""))),
                    "name": x.get("name", ""),
                    "price": round(_to_float(x.get("trade")), 2),
                    "change_pct": round(_to_float(x.get("changeratio")) * 100, 2),
                    "amount_yi": round(_to_float(x.get("amount")) / 1e8, 2),
                    "net_yi": round(_to_float(x.get("netamount")) / 1e8, 2),
                    "r0_net_yi": round(_to_float(x.get("r0_net")) / 1e8, 2),
                    "net_ratio": round(_to_float(x.get("ratioamount")) * 100, 2),
                    "r0_ratio": round(_to_float(x.get("r0_ratio")) * 100, 2),
                }
            )
        return out
    except Exception:
        return []


def get_sectors_and_flows() -> Dict[str, Any]:
    def _load():
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            f_hy = ex.submit(_fetch_qq_plates, "hy", 16)
            f_gn = ex.submit(_fetch_qq_plates, "gn", 16)
            f_bkf = ex.submit(_fetch_sina_sector_flow)
            f_stkf = ex.submit(_fetch_sina_stock_flow, 18)
            industries = f_hy.result()
            concepts = f_gn.result()
            bk_inflows, bk_outflows = f_bkf.result()
            stock_inflows = f_stkf.result()
        return {
            "industries": industries,
            "concepts": concepts,
            "sector_inflows": bk_inflows,
            "sector_outflows": bk_outflows,
            "stock_inflows": stock_inflows,
        }

    return _get_cached("sectors_flows", ttl=20.0, fn=_load)


BULL_KW = [
    "降准", "降息", "政治局", "国常会", "利好", "回购", "增持", "净买入", "放量", "ETF",
    "平准", "汇金", "翻倍", "突破", "大涨", "涨停", "超预期", "国产替代", "算力", "AI",
    "人形机器人", "具身智能", "低空", "半导体", "商业航天", "涨价", "中标", "订单",
]
BEAR_KW = [
    "减持", "立案", "调查", "警示函", "退市", "ST", "亏损", "下修", "暴跌", "跌停",
    "核按钮", "加息", "制裁", "关税", "违约", "跳水", "净流出", "清仓", "风险提示", "停牌核查",
]


def get_news_feed() -> Dict[str, Any]:
    def _load():
        url = "https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=24&zhibo_id=152&tag_id=0&dire=f&dpc=1&pagesize=24"
        items: List[Dict[str, Any]] = []
        bull_hits = 0
        bear_hits = 0
        etf_alert = False
        try:
            r = _SESSION.get(url, timeout=6).json()
            raw_list = r.get("result", {}).get("data", {}).get("feed", {}).get("list") or []
            for x in raw_list:
                txt = re.sub(r"<[^>]+>", "", str(x.get("rich_text", ""))).strip()
                if not txt:
                    continue
                b_m = [k for k in BULL_KW if k.lower() in txt.lower()]
                r_m = [k for k in BEAR_KW if k.lower() in txt.lower()]
                if ("300ETF" in txt or "宽基ETF" in txt or "汇金" in txt) and ("放量" in txt or "成交" in txt):
                    etf_alert = True
                if len(b_m) > len(r_m):
                    sentiment = "bull"
                    bull_hits += 1
                elif len(r_m) > len(b_m):
                    sentiment = "bear"
                    bear_hits += 1
                else:
                    sentiment = "neutral"
                tags = [t.get("name", "") for t in (x.get("tag") or []) if isinstance(t, dict)]
                items.append(
                    {
                        "id": x.get("id"),
                        "time": x.get("create_time", ""),
                        "text": txt,
                        "sentiment": sentiment,
                        "signals": (b_m + r_m)[:4],
                        "tags": tags[:3],
                    }
                )
        except Exception:
            pass
        return {
            "items": items,
            "bull_hits": bull_hits,
            "bear_hits": bear_hits,
            "etf_national_team_signal": etf_alert,
        }

    return _get_cached("news_feed", ttl=25.0, fn=_load)


def fetch_stock_moneyflow_single(symbol: str) -> Optional[Dict[str, Any]]:
    """Lookup single-stock Sina moneyflow if present in top active inflows or via direct symbol endpoint."""
    sym = normalize_symbol(symbol)
    try:
        url = (
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            f"MoneyFlow.ssl_qsfx_zjlrqs?page=1&num=5&sort=opendate&asc=0&daima={sym}"
        )
        rows = _SESSION.get(url, timeout=5).json()
        if isinstance(rows, list) and rows:
            latest = rows[0]
            net_5d = sum(_to_float(x.get("r0_net")) for x in rows[:5])
            return {
                "date": latest.get("opendate", ""),
                "r0_net_wan": round(_to_float(latest.get("r0_net")) / 1e4, 1),
                "r0_net_5d_wan": round(net_5d / 1e4, 1),
                "r0_ratio": round(_to_float(latest.get("r0_ratio")) * 100, 2),
                "netamount_wan": round(_to_float(latest.get("netamount")) / 1e4, 1),
                "ratioamount": round(_to_float(latest.get("ratioamount")) * 100, 2),
                "history": [
                    {
                        "date": x.get("opendate", ""),
                        "r0_net_wan": round(_to_float(x.get("r0_net")) / 1e4, 1),
                        "netamount_wan": round(_to_float(x.get("netamount")) / 1e4, 1),
                    }
                    for x in rows[:5]
                ],
            }
    except Exception:
        pass
    return None


CRITICAL_EVENT_KW = (
    "立案调查", "证监会立案", "退市风险", "实施退市", "强制退市", "被实施ST", "被实施*ST",
    "业绩预亏", "业绩大幅下降", "业绩预告修正", "下修业绩", "商誉减值", "停牌核查",
    "重大违法", "债务违约", "留置", "无法表示意见", "被出具警示",
)
HIGH_RISK_EVENT_KW = (
    "减持计划", "拟减持", "减持股份预披露", "大股东减持", "清仓式减持", "减持数量",
    "限售股上市流通", "限售股解禁", "首发原股东限售股份", "解除限售",
    "监管工作函", "关注函", "问询函", "警示函", "行政处罚", "强赎", "提前赎回",
)
BULL_EVENT_KW = (
    "股份回购", "回购股份", "拟回购", "增持计划", "股东增持", "业绩预增",
    "业绩大幅上升", "净利润同比预增", "签订重大合同", "中标", "收到定点",
)


def fetch_stock_announcements_and_news(symbol: str, lookback_days: int = 25) -> Dict[str, Any]:
    """
    Fetch recent official company announcements (Sina Bulletin) + stock-specific news
    and margin financing signals (Tencent stock news type=2) for real event minefield scanning.
    """
    sym = normalize_symbol(symbol)
    code = re.sub(r"^[a-z]+", "", sym)

    def _load():
        cutoff = (now_cst() - dt.timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        bulletins: List[Dict[str, str]] = []
        news_items: List[Dict[str, str]] = []

        def _get_sina():
            out = []
            try:
                url = f"https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllBulletin/stockid/{code}.phtml"
                r = requests.get(url, headers=HEADERS, timeout=4.5)
                r.encoding = "gbk"
                for d_str, title in re.findall(r'(\d{4}-\d{2}-\d{2})\s*&nbsp;<a[^>]*>([^<]+)</a>', r.text)[:14]:
                    if d_str >= cutoff:
                        out.append({"date": d_str, "title": title.strip(), "source": "公告"})
            except Exception:
                pass
            return out

        def _get_qq():
            out = []
            try:
                url = f"https://proxy.finance.qq.com/ifzqgtimg/appstock/news/info/search?symbol={sym}&page=1&n=8&type=2"
                r = requests.get(url, headers=HEADERS, timeout=4.5).json()
                for x in ((r.get("data") or {}).get("data") or [])[:8]:
                    d_str = str(x.get("time", ""))[:10]
                    title = str(x.get("title", "")).strip()
                    if title and (not d_str or d_str >= cutoff):
                        out.append({"date": d_str, "title": title, "source": "快讯"})
            except Exception:
                pass
            return out

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f1 = ex.submit(_get_sina)
            f2 = ex.submit(_get_qq)
            bulletins = f1.result()
            news_items = f2.result()

        critical_hits: List[Dict[str, str]] = []
        high_risk_hits: List[Dict[str, str]] = []
        bull_hits: List[Dict[str, str]] = []
        margin_signal: Optional[Dict[str, Any]] = None

        seen_titles = set()
        for item in bulletins + news_items:
            t = item["title"]
            if t in seen_titles:
                continue
            seen_titles.add(t)

            # Margin financing signal detection (e.g., 融资净买入 / 融资净卖出)
            if margin_signal is None and ("融资净买入" in t or "融资净卖出" in t):
                m_amt = re.search(r"融资净(买入|卖出)([0-9.]+)(亿元|万元)", t)
                if m_amt:
                    direction = 1.0 if m_amt.group(1) == "买入" else -1.0
                    val = _to_float(m_amt.group(2))
                    yi = val if m_amt.group(3) == "亿元" else round(val / 10000.0, 3)
                    margin_signal = {
                        "date": item["date"],
                        "net_yi": round(direction * yi, 3),
                        "title": t,
                    }

            if any(k in t for k in CRITICAL_EVENT_KW):
                critical_hits.append(item)
            elif any(k in t for k in HIGH_RISK_EVENT_KW):
                high_risk_hits.append(item)
            elif any(k in t for k in BULL_EVENT_KW):
                bull_hits.append(item)

        return {
            "bulletins": bulletins[:6],
            "news": news_items[:6],
            "critical_hits": critical_hits[:3],
            "high_risk_hits": high_risk_hits[:3],
            "bull_hits": bull_hits[:3],
            "margin_signal": margin_signal,
        }

    return _get_cached(f"events:{sym}", ttl=300.0, fn=_load)


def fetch_5min_intraday_profile(symbol: str) -> Dict[str, Any]:
    """
    Fetch latest 5-minute intraday bars via Tencent mkline to check afternoon accumulation slope
    and detect morning-spike -> afternoon-below-VWAP distribution traps before 14:10~14:35 buy!
    """
    sym = normalize_symbol(symbol)

    def _load():
        try:
            url = f"https://ifzq.gtimg.cn/appstock/app/kline/mkline?param={sym},m5,,24"
            r = requests.get(url, headers=HEADERS, timeout=4.0).json()
            bars = ((r.get("data") or {}).get(sym) or {}).get("m5") or []
            if len(bars) < 6:
                return {"ok": False, "pm_slope_pct": 0.0, "intraday_trap": False}
            closes = [_to_float(b[2]) for b in bars if len(b) >= 5 and _to_float(b[2]) > 0]
            highs = [_to_float(b[3]) for b in bars if len(b) >= 5 and _to_float(b[3]) > 0]
            if len(closes) < 6:
                return {"ok": False, "pm_slope_pct": 0.0, "intraday_trap": False}
            pm_slope = round((closes[-1] / closes[-6] - 1.0) * 100.0, 2)  # last 30 min trajectory
            day_peak_drop = round((closes[-1] / max(highs) - 1.0) * 100.0, 2) if highs else 0.0
            # Distribution trap: dropped >= 3.2% from intraday spike AND afternoon still sliding
            trap = (day_peak_drop <= -3.2) and (pm_slope <= -0.6)
            return {
                "ok": True,
                "pm_slope_pct": pm_slope,
                "day_peak_drop_pct": day_peak_drop,
                "intraday_trap": trap,
            }
        except Exception:
            return {"ok": False, "pm_slope_pct": 0.0, "intraday_trap": False}

    return _get_cached(f"m5:{sym}", ttl=45.0, fn=_load)


def get_stock_bundle(query: str) -> Dict[str, Any]:
    """Resolve code or name, then concurrently fetch live quote, K-line, moneyflow, announcements & 5-min profile."""
    q = query.strip()
    sym = ""
    if re.match(r"^(sh|sz|bj)?\d{6}$", q.lower()):
        sym = normalize_symbol(q)
    else:
        hits = search_stocks(q)
        if hits:
            sym = hits[0]["symbol"]
        else:
            sym = normalize_symbol(q)

    import tushare_client as tsc

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        f_qt = ex.submit(fetch_tencent_quotes, [sym])
        f_kl = ex.submit(fetch_kline, sym, 120)
        f_mf = ex.submit(fetch_stock_moneyflow_single, sym)
        f_ev = ex.submit(fetch_stock_announcements_and_news, sym)
        f_m5 = ex.submit(fetch_5min_intraday_profile, sym)
        f_ts = ex.submit(tsc.get_stock_tushare_enrichment, sym, True)
        qt_map = f_qt.result()
        kline = f_kl.result()
        moneyflow = f_mf.result()
        events = f_ev.result()
        intraday_m5 = f_m5.result()
        ts_data = f_ts.result()

    quote_data = qt_map.get(sym)
    if not quote_data:
        raise ValueError(f"无法获取标的 `{query}` ({sym}) 的实时行情，请检查代码或名称。")

    return {
        "symbol": sym,
        "quote": quote_data,
        "kline": kline,
        "moneyflow": moneyflow,
        "events": events,
        "intraday_m5": intraday_m5,
        "tushare": ts_data,
    }
