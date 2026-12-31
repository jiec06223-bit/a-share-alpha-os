"""
A-Share Alpha OS — Tushare Pro Institutional Data & Minefield Client (Zero Extra Dependencies)
Calls official Tushare Pro HTTP API (http://api.tushare.pro) directly via requests,
batch-fetching market-wide tables per trade_date to stay ultra-fast and well within rate limits.
Automatically degrades gracefully per-endpoint based on the user's Tushare points tier:
  - daily_basic   : Exact TTM dividend yield (dv_ttm), free-float turnover (turnover_rate_f), PE/PB
  - share_float   : Upcoming 35-day restricted-share lockup expirations (限售股解禁排雷)
  - top_inst      : Dragon-Tiger List institutional seats vs Lhasa/quant dump seats (龙虎榜机构席位)
  - forecast      : Official earnings pre-announcements (业绩预告预亏/预增排雷与催化)
  - fina_indicator: Quarterly ROE & operating cash flow per share (ocfps) quality filter

Also supports optional local E:\\A-Share-Alpha-OS\\.env (gitignored) so local 8788 works too.
Never logs or prints TUSHARE_TOKEN.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DISK_CACHE_PATH = os.path.join(BASE_DIR, "data", "tushare_cache.json")
TUSHARE_URL = "http://api.tushare.pro"
CST = dt.timezone(dt.timedelta(hours=8))

_LOCK = threading.Lock()
_KEY_LOCKS: Dict[str, threading.Lock] = {}
_CACHE: Dict[str, Any] = {}
_DENIED_APIS: Set[str] = set()
_UNLOCKED_APIS: Set[str] = set()
_ENV_LOADED = False


def _load_local_dotenv() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    env_path = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and v and not os.environ.get(k):
                    os.environ[k] = v
    except Exception:
        pass


def get_token() -> str:
    _load_local_dotenv()
    return (os.environ.get("TUSHARE_TOKEN") or "").strip()


def has_token() -> bool:
    return bool(get_token())


def to_ts_code(symbol: str) -> str:
    """Convert sh600900 / sz002463 / 600900 -> 600900.SH / 002463.SZ."""
    s = (symbol or "").strip().lower()
    if re.match(r"^\d{6}\.(sh|sz|bj)$", s):
        return s.upper()
    digits = re.sub(r"\D", "", s)
    if len(digits) != 6:
        return s.upper()
    if s.startswith("sh") or digits.startswith(("6", "5", "9")):
        if digits.startswith("92"):
            return f"{digits}.BJ"
        return f"{digits}.SH"
    if s.startswith("bj") or digits.startswith(("8", "4")):
        return f"{digits}.BJ"
    return f"{digits}.SZ"


def _now_cst() -> dt.datetime:
    return dt.datetime.now(CST).replace(tzinfo=None)


def _call_tushare(api_name: str, params: Dict[str, Any], fields: str = "", timeout: float = 8.0) -> Optional[List[Dict[str, Any]]]:
    token = get_token()
    if not token:
        return None
    with _LOCK:
        if api_name in _DENIED_APIS:
            return None

    payload = {
        "api_name": api_name,
        "token": token,
        "params": params,
        "fields": fields,
    }
    try:
        r = requests.post(TUSHARE_URL, json=payload, timeout=timeout)
        if r.status_code != 200:
            return None
        resp = r.json()
        code = int(resp.get("code", -1))
        msg = str(resp.get("msg") or "")
        if code != 0:
            # Distinguish permanent points/permission lock vs transient per-minute rate limit!
            is_rate_limit = any(k in msg for k in ("频率", "每分钟", "频次"))
            if is_rate_limit:
                print(f"[Tushare] API '{api_name}' rate-limited (code={code}): {msg[:80]}")
                return None
            if code in (40203, 40101) or any(k in msg for k in ("权限", "积分", "token", "不对", "无效")):
                with _LOCK:
                    _DENIED_APIS.add(api_name)
                print(f"[Tushare] API '{api_name}' locked on current points tier (code={code}): {msg[:80]}")
            return None
        with _LOCK:
            _UNLOCKED_APIS.add(api_name)
        data = resp.get("data") or {}
        flds = data.get("fields") or []
        items = data.get("items") or []
        return [dict(zip(flds, row)) for row in items]
    except Exception:
        return None


def _cached(key: str, ttl: float, fn):
    """Single-flight thread-safe cache: ensures N concurrent threads fire ONLY 1 Tushare API call!"""
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and (now - hit[0]) < ttl:
            return hit[1]
        klock = _KEY_LOCKS.setdefault(key, threading.Lock())
    with klock:
        now2 = time.time()
        with _LOCK:
            hit2 = _CACHE.get(key)
            if hit2 and (now2 - hit2[0]) < ttl:
                return hit2[1]
        val = fn()
        with _LOCK:
            _CACHE[key] = (time.time(), val)
        return val


def _recent_trade_dates(lookback: int = 8, settled_only: bool = False) -> List[str]:
    """
    Return recent weekday YYYYMMDD candidates descending.
    When settled_only=True and current CST time is before 16:30, skip today so we don't
    burn a 1-call/min quota querying today's unsettled daily_basic!
    """
    now = _now_cst()
    start_delta = 1 if (settled_only and (now.hour * 60 + now.minute) < 16 * 60 + 30) else 0
    out = []
    for delta in range(start_delta, start_delta + lookback + 6):
        d = now - dt.timedelta(days=delta)
        if d.weekday() < 5:
            out.append(d.strftime("%Y%m%d"))
            if len(out) >= lookback:
                break
    return out


def _load_disk_cache(slot: str, today_key: str) -> Optional[Any]:
    if not os.path.isfile(DISK_CACHE_PATH):
        return None
    try:
        import json
        with open(DISK_CACHE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        rec = d.get(slot)
        if isinstance(rec, dict) and rec.get("date") == today_key and rec.get("data"):
            return rec["data"]
    except Exception:
        pass
    return None


def _save_disk_cache(slot: str, today_key: str, data: Any) -> None:
    if not data:
        return
    try:
        import json
        os.makedirs(os.path.dirname(DISK_CACHE_PATH), exist_ok=True)
        d = {}
        if os.path.isfile(DISK_CACHE_PATH):
            try:
                with open(DISK_CACHE_PATH, "r", encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                d = {}
        d[slot] = {"date": today_key, "data": data}
        with open(DISK_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 1. Market-Wide Batch Caches (1 single API call covers ALL 5,500 A-shares!)
# ---------------------------------------------------------------------------

def get_daily_basic_map() -> Dict[str, Dict[str, Any]]:
    """
    Fetch latest full-market daily_basic in ONE call and persist daily to data/tushare_cache.json
    so free/basic 1-call/hour Tushare tiers NEVER hit hourly rate limits across multiple runs!
    """
    if not has_token():
        return {}

    def _load():
        today_key = _now_cst().strftime("%Y-%m-%d")
        disk_hit = _load_disk_cache("daily_basic", today_key)
        if isinstance(disk_hit, dict) and len(disk_hit) >= 500:
            with _LOCK:
                _UNLOCKED_APIS.add("daily_basic")
            return disk_hit
        for td in _recent_trade_dates(5, settled_only=True):
            rows = _call_tushare(
                "daily_basic",
                {"trade_date": td},
                "ts_code,trade_date,turnover_rate_f,pe_ttm,pb,dv_ttm,circ_mv",
                timeout=10.0,
            )
            if rows and len(rows) >= 500:
                mp = {}
                for x in rows:
                    tc = str(x.get("ts_code") or "")
                    if not tc:
                        continue
                    mp[tc] = {
                        "trade_date": td,
                        "dv_ttm": round(float(x.get("dv_ttm") or 0.0), 2),
                        "turnover_rate_f": round(float(x.get("turnover_rate_f") or 0.0), 2),
                        "pe_ttm": round(float(x.get("pe_ttm") or 0.0), 2),
                        "pb": round(float(x.get("pb") or 0.0), 2),
                        "circ_mv_yi": round(float(x.get("circ_mv") or 0.0) / 10000.0, 2),
                    }
                _save_disk_cache("daily_basic", today_key, mp)
                return mp
            break
        return {}

    return _cached("ts:daily_basic_map", ttl=3600.0, fn=_load)


def get_upcoming_float_unlock_map(horizon_days: int = 35) -> Dict[str, List[Dict[str, Any]]]:
    """
    Fetch ALL upcoming restricted-share lockup expirations (限售股解禁) across the entire market
    for the next 35 days in ONE call and cache daily to disk!
    """
    if not has_token():
        return {}

    def _load():
        today_key = _now_cst().strftime("%Y-%m-%d")
        disk_hit = _load_disk_cache("share_float", today_key)
        if isinstance(disk_hit, dict):
            with _LOCK:
                _UNLOCKED_APIS.add("share_float")
            return disk_hit
        now = _now_cst()
        start_d = now.strftime("%Y%m%d")
        end_d = (now + dt.timedelta(days=horizon_days)).strftime("%Y%m%d")
        rows = _call_tushare(
            "share_float",
            {"start_date": start_d, "end_date": end_d},
            "ts_code,float_date,float_share,float_ratio,share_type",
            timeout=10.0,
        )
        mp: Dict[str, List[Dict[str, Any]]] = {}
        for x in rows or []:
            tc = str(x.get("ts_code") or "")
            ratio = float(x.get("float_ratio") or 0.0)
            if not tc or ratio <= 0.1:
                continue
            mp.setdefault(tc, []).append({
                "float_date": str(x.get("float_date") or ""),
                "float_ratio_pct": round(ratio, 2),
                "share_type": str(x.get("share_type") or "限售股"),
            })
        if mp:
            _save_disk_cache("share_float", today_key, mp)
        return mp

    return _cached("ts:share_float_map", ttl=7200.0, fn=_load)


def get_recent_lhb_inst_map() -> Dict[str, Dict[str, Any]]:
    """
    Fetch recent 3 trading days of Dragon-Tiger List institutional & seat flows (top_inst)
    to distinguish genuine institutional accumulation (机构专用净买入) from Lhasa/quant retail traps!
    """
    if not has_token():
        return {}

    def _load():
        agg: Dict[str, Dict[str, Any]] = {}
        fetched_days = 0
        for td in _recent_trade_dates(6):
            if "top_inst" in _DENIED_APIS:
                break
            rows = _call_tushare(
                "top_inst",
                {"trade_date": td},
                "ts_code,trade_date,exalter,buy,sell,net_buy,side",
                timeout=9.0,
            )
            if not rows:
                continue
            fetched_days += 1
            for x in rows:
                tc = str(x.get("ts_code") or "")
                ex = str(x.get("exalter") or "")
                net_wan = float(x.get("net_buy") or 0.0) / 10000.0
                buy_wan = float(x.get("buy") or 0.0) / 10000.0
                if not tc:
                    continue
                rec = agg.setdefault(tc, {
                    "last_date": td,
                    "inst_net_wan": 0.0,
                    "inst_buy_seats": 0,
                    "lhasa_buy_seats": 0,
                    "quant_seats": 0,
                })
                if "机构专用" in ex:
                    rec["inst_net_wan"] = round(rec["inst_net_wan"] + net_wan, 1)
                    if buy_wan > 500:
                        rec["inst_buy_seats"] += 1
                if "拉萨" in ex and buy_wan > 300:
                    rec["lhasa_buy_seats"] += 1
                if any(k in ex for k in ("量化", "瑞银", "高盛", "华鑫上海分公司")):
                    rec["quant_seats"] += 1
            if fetched_days >= 3:
                break
        return agg

    return _cached("ts:lhb_inst_map", ttl=3600.0, fn=_load)


# ---------------------------------------------------------------------------
# 2. Per-Stock Earnings Forecast & Financial Quality (Cached 6 Hours)
# ---------------------------------------------------------------------------

def get_stock_forecast_and_quality(symbol: str) -> Dict[str, Any]:
    """
    Fetch latest earnings pre-announcement (forecast) + quarterly ROE & OCFPS (fina_indicator)
    for one shortlisted stock. Gracefully returns empty fields if points tier doesn't include them.
    """
    if not has_token():
        return {}
    tc = to_ts_code(symbol)

    def _load():
        out: Dict[str, Any] = {"ts_code": tc, "forecast": None, "quality": None}
        now = _now_cst()
        ann_cutoff = (now - dt.timedelta(days=120)).strftime("%Y%m%d")

        # Earnings forecast (业绩预告)
        f_rows = _call_tushare(
            "forecast",
            {"ts_code": tc},
            "ts_code,ann_date,end_date,type,p_change_min,p_change_max,summary",
            timeout=6.0,
        )
        if f_rows:
            f_rows.sort(key=lambda r: str(r.get("ann_date") or ""), reverse=True)
            top = f_rows[0]
            if str(top.get("ann_date") or "") >= ann_cutoff:
                out["forecast"] = {
                    "ann_date": str(top.get("ann_date") or ""),
                    "end_date": str(top.get("end_date") or ""),
                    "type": str(top.get("type") or ""),
                    "p_change_min": round(float(top.get("p_change_min") or 0.0), 1),
                    "p_change_max": round(float(top.get("p_change_max") or 0.0), 1),
                    "summary": str(top.get("summary") or "")[:60],
                }

        # Financial quality (ROE + Operating Cash Flow per share)
        q_rows = _call_tushare(
            "fina_indicator",
            {"ts_code": tc},
            "ts_code,end_date,roe,ocfps,tr_yoy,netprofit_yoy",
            timeout=6.0,
        )
        if q_rows:
            q_rows.sort(key=lambda r: str(r.get("end_date") or ""), reverse=True)
            top_q = q_rows[0]
            out["quality"] = {
                "end_date": str(top_q.get("end_date") or ""),
                "roe": round(float(top_q.get("roe") or 0.0), 2),
                "ocfps": round(float(top_q.get("ocfps") or 0.0), 3),
                "tr_yoy": round(float(top_q.get("tr_yoy") or 0.0), 1),
                "netprofit_yoy": round(float(top_q.get("netprofit_yoy") or 0.0), 1),
            }
        return out

    return _cached(f"ts:fq:{tc}", ttl=21600.0, fn=_load)


def get_stock_tushare_enrichment(symbol: str, include_per_stock: bool = True) -> Dict[str, Any]:
    """Unified per-stock Tushare Pro intelligence bundle (fast, safe, gracefully degraded)."""
    if not has_token():
        return {"enabled": False}
    tc = to_ts_code(symbol)
    basic = get_daily_basic_map().get(tc)
    unlocks = get_upcoming_float_unlock_map().get(tc) or []
    lhb = get_recent_lhb_inst_map().get(tc)
    fq = get_stock_forecast_and_quality(symbol) if include_per_stock else {}
    return {
        "enabled": True,
        "ts_code": tc,
        "daily_basic": basic,
        "upcoming_unlocks": unlocks,
        "lhb_inst": lhb,
        "forecast": fq.get("forecast"),
        "quality": fq.get("quality"),
    }


def probe_capabilities() -> Dict[str, Any]:
    """
    Lightweight status probe (never exposes token!) reporting which Tushare Pro institutional
    modules are unlocked on the user's current points tier.
    """
    if not has_token():
        return {
            "configured": False,
            "unlocked_apis": [],
            "locked_apis": [],
            "summary": "未配置 TUSHARE_TOKEN（使用免费腾讯+新浪+BaoStock通道）",
        }
    # Trigger batch market caches + 1 anchor stock probe so unlocked/denied sets populate accurately
    db_map = get_daily_basic_map()
    ul_map = get_upcoming_float_unlock_map()
    lhb_map = get_recent_lhb_inst_map()
    fq = get_stock_forecast_and_quality("sh600900")
    with _LOCK:
        unlocked = sorted(_UNLOCKED_APIS)
        locked = sorted(_DENIED_APIS)
    labels = {
        "daily_basic": "精确股息率/自由换手",
        "share_float": "未来35天解禁日历",
        "top_inst": "龙虎榜机构/拉萨席位",
        "forecast": "年报业绩预告排雷",
        "fina_indicator": "ROE/经营现金流质量",
    }
    ok_cn = [labels.get(k, k) for k in unlocked]
    return {
        "configured": True,
        "unlocked_apis": unlocked,
        "locked_apis": locked,
        "daily_basic_rows": len(db_map),
        "upcoming_unlock_stocks": len(ul_map),
        "lhb_stocks": len(lhb_map),
        "sample_quality_ok": bool(fq.get("quality")),
        "summary": (
            f"Tushare Pro 已接入 · 解锁 {len(unlocked)}/5 项专业数据 ({' / '.join(ok_cn)})"
            if unlocked
            else "Tushare Pro Token 已配置但当前积分权限受限（已自动回退免费通道）"
        ),
    }
