"""
A-Share Alpha OS — Universal Cloud LLM Brain Adapter with Smart Failover & Billing Alerts
Priority chain (zero extra dependencies besides requests):
  1. Custom OpenAI-compatible override (LLM_API_KEY)
  2. Google Gemini API (GEMINI_API_KEY) — FREE TIER FIRST
  3. DeepSeek API (DEEPSEEK_API_KEY) — paid fallback when Gemini quota runs out or fails
  4. Aliyun DashScope Qwen (DASHSCOPE_API_KEY)
  5. OpenAI (OPENAI_API_KEY)
Detects quota exhaustion (HTTP 429 / RESOURCE_EXHAUSTED) and out-of-balance (HTTP 402 / Insufficient Balance),
checks DeepSeek account balance (0-token GET), and records billing_alerts for WeChat + Dashboard + GitHub Actions.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

CST = dt.timezone(dt.timedelta(hours=8))

DEEPSEEK_TOPUP_URL = "https://platform.deepseek.com/top_up"
GEMINI_STUDIO_URL = "https://aistudio.google.com/apikey"

_LAST_REPORT: Dict[str, Any] = {
    "used_provider": None,
    "used_model": None,
    "fallback_triggered": False,
    "attempts": [],
    "billing_alerts": [],
}


def _now_str() -> str:
    return dt.datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S CST")


def reset_call_report() -> None:
    global _LAST_REPORT
    _LAST_REPORT = {
        "used_provider": None,
        "used_model": None,
        "fallback_triggered": False,
        "attempts": [],
        "billing_alerts": [],
    }


def get_call_report() -> Dict[str, Any]:
    return {
        "used_provider": _LAST_REPORT.get("used_provider"),
        "used_model": _LAST_REPORT.get("used_model"),
        "fallback_triggered": bool(_LAST_REPORT.get("fallback_triggered")),
        "attempts": list(_LAST_REPORT.get("attempts") or []),
        "billing_alerts": list(_LAST_REPORT.get("billing_alerts") or []),
    }


def _add_billing_alert(provider: str, severity: str, code: str, message: str, top_up_url: str = "") -> None:
    alerts: List[Dict[str, Any]] = _LAST_REPORT["billing_alerts"]
    # Avoid duplicate alerts for the same provider+code in one run
    if any(a["provider"] == provider and a["code"] == code for a in alerts):
        return
    alerts.append({
        "provider": provider,
        "severity": severity,  # "danger" | "warn"
        "code": code,
        "message": message,
        "top_up_url": top_up_url,
        "time": _now_str(),
    })


def _env(key: str, default: str) -> str:
    val = (os.environ.get(key) or "").strip()
    return val if val else default


def list_llm_providers() -> List[Dict[str, str]]:
    """Return ordered failover list: Gemini free tier FIRST, then DeepSeek fallback."""
    chain: List[Dict[str, str]] = []

    if os.environ.get("LLM_API_KEY", "").strip():
        chain.append({
            "provider": "openai_compat",
            "name": _env("LLM_PROVIDER_NAME", "CustomLLM"),
            "api_key": os.environ["LLM_API_KEY"].strip(),
            "base_url": _env("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
            "model": _env("LLM_MODEL", "deepseek-flash"),
        })

    if os.environ.get("GEMINI_API_KEY", "").strip():
        g_model = _env("GEMINI_MODEL", "gemini-2.5-flash")
        chain.append({
            "provider": "gemini",
            "name": "Gemini",
            "api_key": os.environ["GEMINI_API_KEY"].strip(),
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": g_model,
        })
        # Secondary Gemini alias if primary model name returns 404
        alt_g = "gemini-2.5-flash-lite" if g_model != "gemini-2.5-flash-lite" else "gemini-flash-latest"
        chain.append({
            "provider": "gemini",
            "name": "Gemini",
            "api_key": os.environ["GEMINI_API_KEY"].strip(),
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": alt_g,
        })

    if os.environ.get("DEEPSEEK_API_KEY", "").strip():
        chain.append({
            "provider": "openai_compat",
            "name": "DeepSeek",
            "api_key": os.environ["DEEPSEEK_API_KEY"].strip(),
            "base_url": "https://api.deepseek.com/v1",
            "model": _env("DEEPSEEK_MODEL", "deepseek-flash"),
        })

    if os.environ.get("DASHSCOPE_API_KEY", "").strip():
        chain.append({
            "provider": "openai_compat",
            "name": "Qwen-DashScope",
            "api_key": os.environ["DASHSCOPE_API_KEY"].strip(),
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": _env("DASHSCOPE_MODEL", "qwen-plus"),
        })

    if os.environ.get("OPENAI_API_KEY", "").strip():
        chain.append({
            "provider": "openai_compat",
            "name": "OpenAI",
            "api_key": os.environ["OPENAI_API_KEY"].strip(),
            "base_url": _env("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            "model": _env("OPENAI_MODEL", "gpt-4o"),
        })

    return chain


def detect_llm_config() -> Optional[Dict[str, str]]:
    """Backwards-compatible helper returning the primary configured provider."""
    chain = list_llm_providers()
    return chain[0] if chain else None


def has_llm_key() -> Tuple[bool, str]:
    chain = list_llm_providers()
    if not chain:
        return False, "纯量化遗传进化引擎 (未配置大模型API Key)"
    uniq: List[str] = []
    for c in chain:
        lbl = f"{c['name']}(免费优先)" if c["name"] == "Gemini" and len(set(x["name"] for x in chain)) > 1 else c["name"]
        if lbl not in uniq:
            uniq.append(lbl)
    return True, f"{' → '.join(uniq)} → 量化遗传兜底"


def check_deepseek_balance(low_cny_threshold: float = 2.0, low_usd_threshold: float = 0.3) -> Optional[Dict[str, Any]]:
    """
    Query DeepSeek official GET /user/balance endpoint (0 tokens, free).
    Returns normalized balance info, or None if DEEPSEEK_API_KEY is not configured.
    """
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        r = requests.get(
            "https://api.deepseek.com/user/balance",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=10,
        )
        if r.status_code == 401:
            msg = "DeepSeek API Key 无效或已失效，请重新生成并在 GitHub Secrets 更新 DEEPSEEK_API_KEY。"
            _add_billing_alert("DeepSeek", "danger", "INVALID_KEY", msg, "https://platform.deepseek.com/api_keys")
            return {"ok": False, "is_available": False, "error": msg}
        r.raise_for_status()
        data = r.json()
        is_avail = bool(data.get("is_available", False))
        infos = data.get("balance_infos") or []
        chosen = None
        for bi in infos:
            if bi.get("currency") == "CNY":
                chosen = bi
                break
        if not chosen and infos:
            chosen = infos[0]
        currency = str((chosen or {}).get("currency", "CNY"))
        total_bal = float((chosen or {}).get("total_balance", 0.0) or 0.0)
        granted = float((chosen or {}).get("granted_balance", 0.0) or 0.0)
        topped_up = float((chosen or {}).get("topped_up_balance", 0.0) or 0.0)

        low_thresh = low_cny_threshold if currency == "CNY" else low_usd_threshold
        is_low = (not is_avail) or (total_bal < low_thresh)
        sym = "¥" if currency == "CNY" else "$"
        if not is_avail or total_bal <= 0.0:
            _add_billing_alert(
                "DeepSeek",
                "danger",
                "INSUFFICIENT_BALANCE",
                f"DeepSeek 账户余额已耗尽（当前 {sym}{total_bal:.2f}），请及时充值以确保 Gemini 免费额度用完后可无缝接管！",
                DEEPSEEK_TOPUP_URL,
            )
        elif total_bal < low_thresh:
            _add_billing_alert(
                "DeepSeek",
                "warn",
                "LOW_BALANCE",
                f"DeepSeek 账户余额偏低（当前 {sym}{total_bal:.2f}，低于警戒线 {sym}{low_thresh:.2f}），建议提前充值。",
                DEEPSEEK_TOPUP_URL,
            )

        return {
            "ok": True,
            "is_available": is_avail,
            "currency": currency,
            "symbol": sym,
            "total_balance": round(total_bal, 2),
            "granted_balance": round(granted, 2),
            "topped_up_balance": round(topped_up, 2),
            "low_balance": is_low,
            "checked_at": _now_str(),
        }
    except Exception as e:
        print(f"[LLMClient] DeepSeek balance check failed: {e}")
        return {"ok": False, "is_available": None, "error": str(e), "checked_at": _now_str()}


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.S)
    if m:
        cleaned = m.group(1).strip()
    else:
        idx1 = cleaned.find("{")
        idx2 = cleaned.rfind("}")
        if idx1 != -1 and idx2 > idx1:
            cleaned = cleaned[idx1: idx2 + 1]
    try:
        return json.loads(cleaned)
    except Exception:
        return None


def _classify_http_error(name: str, status_code: Optional[int], body_text: str) -> Tuple[str, str]:
    """Return (error_code, human_readable_reason)."""
    low = (body_text or "").lower()
    if status_code == 402 or "insufficient balance" in low or "arrearage" in low or "payment required" in low:
        return "INSUFFICIENT_BALANCE", f"{name} 余额不足（需要充值）"
    if status_code == 429 or "resource_exhausted" in low or "quota" in low or "rate limit" in low or "exceeded your current quota" in low:
        if name == "Gemini":
            return "QUOTA_EXHAUSTED", "Gemini 免费额度已用尽或触发限流，准备切换备用模型"
        return "QUOTA_EXHAUSTED", f"{name} 配额不足或限流"
    if status_code in (401, 403):
        return "AUTH_ERROR", f"{name} API Key 鉴权失败 (HTTP {status_code})"
    return "HTTP_ERROR", f"{name} 请求异常 (HTTP {status_code})"


def _invoke_single(cfg: Dict[str, str], system_prompt: str, user_prompt: str, temperature: float, timeout: int) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[str]]:
    """
    Invoke one provider once.
    Returns (parsed_json_or_none, error_code_or_none, error_detail_or_none).
    """
    try:
        if cfg["provider"] == "gemini":
            url = f"{cfg['base_url']}/models/{cfg['model']}:generateContent?key={cfg['api_key']}"
            payload = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "responseMimeType": "application/json",
                },
            }
            r = requests.post(url, json=payload, timeout=timeout)
            if r.status_code >= 400:
                code, reason = _classify_http_error(cfg["name"], r.status_code, r.text)
                return None, code, f"{reason}: {r.text[:220]}"
            cands = r.json().get("candidates") or []
            if not cands:
                return None, "EMPTY_RESPONSE", "Gemini 返回空 candidates"
            parts = cands[0].get("content", {}).get("parts") or []
            txt = "".join(p.get("text", "") for p in parts)
            parsed = _extract_json_block(txt)
            if parsed is None:
                return None, "PARSE_ERROR", f"Gemini JSON 解析失败: {txt[:160]}"
            return parsed, None, None
        else:
            url = f"{cfg['base_url']}/chat/completions"
            headers = {
                "Authorization": f"Bearer {cfg['api_key']}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": cfg["model"],
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
            }
            # DeepSeek & OpenAI support JSON mode cleanly
            if cfg["name"] in ("DeepSeek", "OpenAI"):
                payload["response_format"] = {"type": "json_object"}
            r = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code >= 400:
                code, reason = _classify_http_error(cfg["name"], r.status_code, r.text)
                return None, code, f"{reason}: {r.text[:220]}"
            choices = r.json().get("choices") or []
            if not choices:
                return None, "EMPTY_RESPONSE", f"{cfg['name']} 返回空 choices"
            txt = choices[0].get("message", {}).get("content", "")
            parsed = _extract_json_block(txt)
            if parsed is None:
                return None, "PARSE_ERROR", f"{cfg['name']} JSON 解析失败: {txt[:160]}"
            return parsed, None, None
    except Exception as e:
        return None, "NETWORK_ERROR", f"{cfg['name']} 网络/超时异常: {str(e)[:200]}"


def call_llm_json(system_prompt: str, user_prompt: str, temperature: float = 0.25, timeout: int = 75) -> Optional[Dict[str, Any]]:
    """
    Call configured cloud LLMs in priority order (Gemini free tier FIRST -> DeepSeek fallback -> ...).
    Automatically detects quota exhaustion (429) and switches cleanly to the next provider.
    Records billing alerts when DeepSeek runs out of balance (402) or keys fail.
    """
    chain = list_llm_providers()
    if not chain:
        return None

    skip_gemini = False
    for idx, cfg in enumerate(chain):
        if skip_gemini and cfg["name"] == "Gemini":
            continue
        # Retry only once for transient network/5xx errors; DO NOT retry 402/429/auth so failover is instant!
        parsed = None
        err_code = None
        err_detail = None
        for attempt in range(2):
            parsed, err_code, err_detail = _invoke_single(cfg, system_prompt, user_prompt, temperature, timeout)
            if parsed is not None:
                break
            if err_code in ("INSUFFICIENT_BALANCE", "QUOTA_EXHAUSTED", "AUTH_ERROR", "HTTP_ERROR"):
                break
            if attempt == 0:
                time.sleep(1.5)

        if parsed is not None:
            _LAST_REPORT["attempts"].append({
                "provider": cfg["name"],
                "model": cfg["model"],
                "status": "OK",
                "time": _now_str(),
            })
            _LAST_REPORT["used_provider"] = cfg["name"]
            _LAST_REPORT["used_model"] = cfg["model"]
            if cfg["name"] != "Gemini" and any(a["provider"] == "Gemini" for a in _LAST_REPORT["attempts"]):
                _LAST_REPORT["fallback_triggered"] = True
            print(f"[LLMClient] SUCCESS via {cfg['name']} ({cfg['model']})" + (" [fallback]" if _LAST_REPORT["fallback_triggered"] else " [primary]"))
            return parsed

        # Record failure and emit billing alert when relevant
        _LAST_REPORT["attempts"].append({
            "provider": cfg["name"],
            "model": cfg["model"],
            "status": "FAILED",
            "error_code": err_code,
            "detail": (err_detail or "")[:200],
            "time": _now_str(),
        })
        print(f"[LLMClient] FAILED {cfg['name']} ({cfg['model']}): {err_code} - {err_detail}")
        if cfg["name"] == "Gemini" and err_code in ("QUOTA_EXHAUSTED", "AUTH_ERROR"):
            skip_gemini = True

        if cfg["name"] == "DeepSeek" and err_code == "INSUFFICIENT_BALANCE":
            _add_billing_alert(
                "DeepSeek",
                "danger",
                "INSUFFICIENT_BALANCE",
                "DeepSeek 余额已耗尽（HTTP 402），调用失败！请前往官方充值页面充值后继续使用。",
                DEEPSEEK_TOPUP_URL,
            )
        elif cfg["name"] == "DeepSeek" and err_code == "AUTH_ERROR":
            _add_billing_alert(
                "DeepSeek",
                "danger",
                "AUTH_ERROR",
                "DeepSeek API Key 鉴权失败，请检查 GitHub Secrets 中的 DEEPSEEK_API_KEY。",
                "https://platform.deepseek.com/api_keys",
            )
        elif cfg["name"] == "Gemini" and err_code == "AUTH_ERROR":
            _add_billing_alert(
                "Gemini",
                "warn",
                "AUTH_ERROR",
                "Gemini API Key 无效或被拒，已自动切换备用 DeepSeek。",
                GEMINI_STUDIO_URL,
            )
        elif cfg["name"] == "Gemini" and err_code == "QUOTA_EXHAUSTED" and idx == len(chain) - 1:
            _add_billing_alert(
                "Gemini",
                "danger",
                "QUOTA_EXHAUSTED",
                "Gemini 免费额度已耗尽且无可用备用模型，请配置或充值 DeepSeek。",
                DEEPSEEK_TOPUP_URL,
            )

    # All LLM providers exhausted/failed -> alert clearly
    if not any(a["severity"] == "danger" for a in _LAST_REPORT["billing_alerts"]):
        _add_billing_alert(
            "ALL_LLM",
            "danger",
            "ALL_FAILED",
            "所有已配置的大模型（Gemini / DeepSeek）均调用失败，本次已自动回退到纯量化遗传引擎保底运行。请检查额度或余额！",
            DEEPSEEK_TOPUP_URL,
        )
    return None
