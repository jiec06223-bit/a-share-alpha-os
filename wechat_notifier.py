"""
A-Share Alpha OS — Multi-Channel WeChat Push Notifier
Supports PushPlus (PUSHPLUS_TOKEN), ServerChan (SERVERCHAN_SENDKEY),
and Enterprise WeChat Webhook (WECHAT_WORK_WEBHOOK).
Configure any one (or multiple) in GitHub Repository Secrets or local .env.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

import requests


def get_public_dashboard_url() -> str:
    explicit = os.environ.get("DASHBOARD_PUBLIC_URL", "").strip()
    if explicit:
        return explicit
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/"
    return ""


def configured_channels() -> List[str]:
    ch = []
    if os.environ.get("PUSHPLUS_TOKEN", "").strip():
        ch.append("PushPlus")
    if os.environ.get("SERVERCHAN_SENDKEY", "").strip():
        ch.append("ServerChan")
    if os.environ.get("WECHAT_WORK_WEBHOOK", "").strip():
        ch.append("WeChatWork")
    return ch


def send_wechat_markdown(title: str, markdown_body: str) -> Dict[str, Any]:
    """
    Push a Markdown report to all configured WeChat channels.
    Never raises exceptions so trading/evolution jobs cannot be interrupted by push hiccups.
    """
    url = get_public_dashboard_url()
    full_md = markdown_body.strip()
    if url:
        full_md += f"\n\n---\n👉 [点击打开云端实时看板]({url})"

    results: Dict[str, Any] = {"sent": [], "errors": []}

    # 1. PushPlus (https://www.pushplus.plus)
    pp_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if pp_token:
        try:
            r = requests.post(
                "https://www.pushplus.plus/send",
                json={
                    "token": pp_token,
                    "title": title[:95],
                    "content": full_md,
                    "template": "markdown",
                },
                timeout=10,
            )
            results["sent"].append({"channel": "PushPlus", "status": r.status_code, "resp": r.text[:120]})
        except Exception as e:
            results["errors"].append({"channel": "PushPlus", "error": str(e)})

    # 2. Server酱 Turbo (https://sct.ftqq.com)
    sc_key = os.environ.get("SERVERCHAN_SENDKEY", "").strip()
    if sc_key:
        try:
            r = requests.post(
                f"https://sctapi.ftqq.com/{sc_key}.send",
                data={"title": title[:95], "desp": full_md},
                timeout=10,
            )
            results["sent"].append({"channel": "ServerChan", "status": r.status_code, "resp": r.text[:120]})
        except Exception as e:
            results["errors"].append({"channel": "ServerChan", "error": str(e)})

    # 3. 企业微信群机器人 Webhook
    ww_hook = os.environ.get("WECHAT_WORK_WEBHOOK", "").strip()
    if ww_hook:
        if not ww_hook.startswith("http"):
            ww_hook = f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={ww_hook}"
        try:
            r = requests.post(
                ww_hook,
                json={
                    "msgtype": "markdown",
                    "markdown": {"content": f"### {title}\n{full_md}"[:3900]},
                },
                timeout=10,
            )
            results["sent"].append({"channel": "WeChatWork", "status": r.status_code, "resp": r.text[:120]})
        except Exception as e:
            results["errors"].append({"channel": "WeChatWork", "error": str(e)})

    if not results["sent"] and not results["errors"]:
        results["skipped"] = "No WeChat token configured (set PUSHPLUS_TOKEN, SERVERCHAN_SENDKEY, or WECHAT_WORK_WEBHOOK)"
    return results
