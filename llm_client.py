"""
A-Share Alpha OS — Universal Cloud LLM Brain Adapter
Auto-detects DeepSeek, Google Gemini, Aliyun Qwen (DashScope), or any OpenAI-compatible API
from environment variables / GitHub Actions Secrets. Zero non-stdlib dependencies besides requests.
Falls back cleanly to None when no key is set so the Quantitative Genetic Engine still runs 100% autonomously.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, Optional, Tuple

import requests


def detect_llm_config() -> Optional[Dict[str, str]]:
    """Detect configured LLM provider from environment variables."""
    # 1. Explicit generic override
    if os.environ.get("LLM_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "name": os.environ.get("LLM_PROVIDER_NAME", "CustomLLM"),
            "api_key": os.environ["LLM_API_KEY"].strip(),
            "base_url": os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1").strip().rstrip("/"),
            "model": os.environ.get("LLM_MODEL", "deepseek-chat").strip(),
        }
    # 2. DeepSeek (high性价比中文量化推理首选)
    if os.environ.get("DEEPSEEK_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "name": "DeepSeek",
            "api_key": os.environ["DEEPSEEK_API_KEY"].strip(),
            "base_url": "https://api.deepseek.com/v1",
            "model": os.environ.get("LLM_MODEL", "deepseek-chat").strip(),
        }
    # 3. Google Gemini REST API
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return {
            "provider": "gemini",
            "name": "Gemini",
            "api_key": os.environ["GEMINI_API_KEY"].strip(),
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": os.environ.get("LLM_MODEL", "gemini-2.5-flash").strip(),
        }
    # 4. Aliyun DashScope (通义千问 Qwen)
    if os.environ.get("DASHSCOPE_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "name": "Qwen-DashScope",
            "api_key": os.environ["DASHSCOPE_API_KEY"].strip(),
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": os.environ.get("LLM_MODEL", "qwen-plus").strip(),
        }
    # 5. Standard OpenAI
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "name": "OpenAI",
            "api_key": os.environ["OPENAI_API_KEY"].strip(),
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            "model": os.environ.get("LLM_MODEL", "gpt-4o").strip(),
        }
    return None


def has_llm_key() -> Tuple[bool, str]:
    cfg = detect_llm_config()
    if not cfg:
        return False, "纯量化遗传进化引擎 (未配置大模型API Key)"
    return True, f"{cfg['name']} ({cfg['model']}) + 量化遗传双擎"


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


def call_llm_json(system_prompt: str, user_prompt: str, temperature: float = 0.25, timeout: int = 75) -> Optional[Dict[str, Any]]:
    """Call configured cloud LLM and parse structured JSON response. Returns None on absence/failure."""
    cfg = detect_llm_config()
    if not cfg:
        return None

    for attempt in range(2):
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
                r.raise_for_status()
                cands = r.json().get("candidates") or []
                if cands:
                    parts = cands[0].get("content", {}).get("parts") or []
                    txt = "".join(p.get("text", "") for p in parts)
                    parsed = _extract_json_block(txt)
                    if parsed is not None:
                        return parsed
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
                r = requests.post(url, headers=headers, json=payload, timeout=timeout)
                r.raise_for_status()
                choices = r.json().get("choices") or []
                if choices:
                    txt = choices[0].get("message", {}).get("content", "")
                    parsed = _extract_json_block(txt)
                    if parsed is not None:
                        return parsed
        except Exception as e:
            print(f"[LLMClient] Attempt {attempt + 1} failed ({cfg['name']}): {e}")
            time.sleep(1.5)
    return None
