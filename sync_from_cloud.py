"""
Sync latest cloud evolution state (evolution/ folder: portfolio, evolution_log,
active_strategy, ACTIVE_PROMPT.md, llm_status, prompt_history, daily_journals,
weekly_reports) from GitHub (jiec06223-bit/a-share-alpha-os@main) into local
E:\\A-Share-Alpha-OS\\evolution\\ so local http://127.0.0.1:8788 always matches cloud.
"""
from __future__ import annotations

import base64
import concurrent.futures
import json
import os
import subprocess
import sys
import time
import urllib.request
from typing import Any, Dict, List

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EVO_DIR = os.path.join(BASE_DIR, "evolution")
OWNER = "jiec06223-bit"
REPO = "a-share-alpha-os"
GH_CMD = r"C:\Users\天天\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"


def _gh_api_json(endpoint: str) -> Any:
    exe = GH_CMD if os.path.isfile(GH_CMD) else "gh"
    last_err = ""
    for attempt in range(4):
        p = subprocess.run([exe, "api", endpoint], capture_output=True)
        if p.returncode == 0:
            raw = p.stdout.decode("utf-8", "replace").strip()
            return json.loads(raw) if raw else {}
        last_err = p.stderr.decode("utf-8", "replace").strip()
        if any(c in last_err for c in ("502", "503", "504", "500", "timeout")):
            time.sleep(1.5 * (attempt + 1))
            continue
        break
    raise RuntimeError(f"gh api {endpoint} failed: {last_err}")


def _fetch_raw_bytes(repo_path: str) -> bytes:
    # Try public raw GitHub first (fast, no API quota), fallback to gh contents API
    raw_url = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/main/{repo_path}"
    for attempt in range(2):
        try:
            req = urllib.request.Request(raw_url, headers={"User-Agent": "A-Share-Alpha-OS-Sync/1.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.read()
        except Exception:
            time.sleep(0.8)
    d = _gh_api_json(f"repos/{OWNER}/{REPO}/contents/{repo_path}?ref=main")
    return base64.b64decode(d["content"])


def sync_cloud_evolution() -> Dict[str, Any]:
    os.makedirs(EVO_DIR, exist_ok=True)
    # Get full tree of main branch in 1 API call
    tree_resp = _gh_api_json(f"repos/{OWNER}/{REPO}/git/trees/main?recursive=1")
    tree = tree_resp.get("tree") or []
    evo_blobs = [
        item for item in tree
        if item.get("type") == "blob" and str(item.get("path", "")).startswith("evolution/")
    ]

    synced: List[str] = []
    errors: List[str] = []

    def _download_one(rel_path: str):
        local_path = os.path.join(BASE_DIR, *rel_path.split("/"))
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        try:
            content = _fetch_raw_bytes(rel_path)
            with open(local_path, "wb") as f:
                f.write(content)
            return rel_path, None
        except Exception as e:
            return rel_path, str(e)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for rel_path, err in ex.map(_download_one, [item["path"] for item in evo_blobs]):
            if err:
                errors.append(f"{rel_path}: {err}")
            else:
                synced.append(rel_path)
    synced.sort()

    active_gen = 0
    evo_log_path = os.path.join(EVO_DIR, "evolution_log.json")
    if os.path.isfile(evo_log_path):
        try:
            with open(evo_log_path, "r", encoding="utf-8") as f:
                active_gen = int(json.load(f).get("active_gen", 0))
        except Exception:
            pass

    return {
        "ok": len(synced) > 0 and len(errors) == 0,
        "synced_count": len(synced),
        "active_gen": active_gen,
        "synced_files": synced,
        "errors": errors,
    }


if __name__ == "__main__":
    res = sync_cloud_evolution()
    print(json.dumps(res, ensure_ascii=False, indent=2))
