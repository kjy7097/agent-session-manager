"""Plan usage per Claude login: 5-hour, weekly (all models) and weekly Fable.

Read from the same source the /usage screen uses (api.anthropic.com/api/oauth/usage)
with that account's own login token. The token is only read, never refreshed:
refreshing belongs to Claude Code. Results are cached for two minutes in
~/.claude/orch-state/usage.json, the file the herdr-orchestrate status line and
account pool also read and write, so the three never disagree or triple the calls.
Keys there are account names, with "default" for the machine's own ~/.claude.

Machines whose login is a long-lived token (no refresh token, expiresAt 0) get
401 from this endpoint; that is reported, and retried at most every 30 minutes.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

URL = "https://api.anthropic.com/api/oauth/usage"
TTL = 120
RETRY_401 = 1800


def _state() -> Path:
    return Path.home() / ".claude" / "orch-state"


def _cache() -> Path:
    return _state() / "usage.json"


def _key(name: str) -> str:
    return name or "default"


def _config_dir(name: str) -> Path:
    return Path.home() / ".claude" if not name else Path.home() / ".claude-accounts" / name


def _creds(name: str) -> str | None:
    if sys.platform == "darwin":
        svc = "Claude Code-credentials"
        if name:
            svc += "-" + hashlib.sha256(str(_config_dir(name)).encode()).hexdigest()[:8]
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", svc, "-w"],
                               capture_output=True, text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        return (_config_dir(name) / ".credentials.json").read_text(encoding="utf-8")
    except OSError:
        return None


def _ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None
    except ValueError:
        return None


def fetch(name: str) -> dict:
    now = int(time.time())
    raw = _creds(name)
    if not raw:
        return {"ok": False, "error": "no credentials", "ts": now}
    try:
        oa = json.loads(raw)["claudeAiOauth"]
    except (ValueError, KeyError):
        return {"ok": False, "error": "bad credentials", "ts": now}
    if oa.get("expiresAt") and oa["expiresAt"] / 1000 < time.time():
        return {"ok": False, "error": "token expired (refreshes on next use)", "ts": now}
    req = urllib.request.Request(URL, headers={
        "Authorization": "Bearer " + oa["accessToken"], "anthropic-beta": "oauth-2025-04-20",
        "Content-Type": "application/json", "User-Agent": "csm-usage/1"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
    except Exception as e:
        code = getattr(e, "code", "")
        out = {"ok": False, "error": f"api: {code or type(e).__name__}", "ts": now}
        if code == 401:
            out["api_401_ts"] = now
        return out
    out = {"ok": True, "src": "api", "ts": now}
    for lim in d.get("limits") or []:
        kind, pct, rs = lim.get("kind"), lim.get("percent"), _ts(lim.get("resets_at"))
        model = ((lim.get("scope") or {}).get("model") or {}).get("display_name") or ""
        if kind == "session":
            out["session"], out["session_reset_ts"] = pct, rs
        elif kind == "weekly_all":
            out["week"], out["week_reset_ts"] = pct, rs
        elif kind == "weekly_scoped" and model.lower().startswith("fable"):
            out["fable"], out["fable_reset_ts"] = pct, rs
    if "session" not in out or "week" not in out:
        return {"ok": False, "error": "usage shape changed", "ts": now}
    out.setdefault("fable", 0)
    out.setdefault("fable_reset_ts", out.get("week_reset_ts"))
    return out


def _load() -> dict:
    try:
        return json.loads(_cache().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _store(key: str, val: dict) -> None:
    try:
        _state().mkdir(parents=True, exist_ok=True)
        c = _load()
        c[key] = val
        tmp = _cache().with_name(f"usage.json.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _cache())
    except OSError:
        pass


def get(name: str) -> dict:
    """Cached usage for one account, fetched when older than two minutes."""
    key = _key(name)
    old = _load().get(key) or {}
    if time.time() - old.get("ts", 0) <= TTL:
        return old
    if time.time() - (old.get("api_401_ts") or 0) < RETRY_401:
        return old
    new = fetch(name)
    if not new.get("ok") and old.get("ok"):
        old = dict(old)
        old["stale_error"] = new.get("error")
        if new.get("api_401_ts"):
            old["api_401_ts"] = new["api_401_ts"]
        new = old
    _store(key, new)
    return new
