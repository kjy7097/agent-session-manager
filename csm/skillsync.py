"""Automatic skill sync across all agents.

Periodically converges every machine's ~/.claude/skills to the newest version of
each skill (per-skill last-write-wins by mtime). The user edits skills anywhere;
this propagates the latest everywhere — no manual "what's newest / push where".

Secret/credential files are never compared or transferred (see skills.py).

Safeguards (after the 2026-11-25 incident, when 0-byte files won on mtime and
were copied to every machine):
- A version that empties a file another machine still has content for is not
  pushed. The skill is held back and reported, to be fixed by hand.
- If the local skills folder is a git repo, it is committed (and pushed) before
  and after every run, so any bad state is one `git checkout` away.
Run once: python -m csm.skillsync   |   periodically via a launchd StartInterval job.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request

from .common import skills_dir
from .config import load_config


def _machines(cfg: dict) -> list[dict]:
    """{id, base, secret} for the local agent + every provisioned remote agent."""
    out = [{"id": cfg.get("selfId", "local"),
            "base": f"http://127.0.0.1:{cfg['agent']['port']}", "secret": cfg["secret"]}]
    for m in cfg.get("machines", []):
        if m.get("localPort") and m.get("secret"):
            out.append({"id": m["id"], "base": f"http://127.0.0.1:{m['localPort']}", "secret": m["secret"]})
    return out


def _req(m: dict, path: str, method: str = "GET", payload=None, timeout: int = 180):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(m["base"].rstrip("/") + "/" + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + m["secret"])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def emptied(winner: dict, others: list[dict]) -> list[str]:
    """Files the winner has as 0 bytes while another machine has them with
    content. Such a version is a damaged copy, not an edit to spread."""
    sizes = {f["rel"]: f["size"] for f in winner.get("files") or []}
    bad = set()
    for o in others:
        for f in o.get("files") or []:
            if f["size"] > 0 and sizes.get(f["rel"]) == 0:
                bad.add(f["rel"])
    return sorted(bad)


def git_snapshot(msg: str, push: bool = True) -> str:
    """Commit the local skills folder if it is a git repo; push if asked.
    Best effort: a git problem never stops the sync."""
    d = skills_dir()
    if not (d / ".git").exists():
        return "no-repo"
    def git(*a, timeout=60):
        return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, timeout=timeout)
    try:
        git("add", "-A")
        if git("diff", "--cached", "--quiet").returncode == 0:
            return "clean"
        r = git("-c", "user.name=csm-skillsync", "-c", "user.email=csm@localhost",
                "commit", "-q", "-m", msg)
        if r.returncode != 0:
            return "commit failed: " + (r.stderr or r.stdout).strip()[:200]
        if push:
            r = git("push", "-q", timeout=120)
            if r.returncode != 0:
                return "committed, push failed: " + r.stderr.strip()[:200]
        return "committed"
    except Exception as e:
        return f"git error: {e}"


def sync(include_empty: bool = True) -> dict:
    cfg = load_config()
    before = git_snapshot("skillsync: 동기화 전 상태 " + time.strftime("%Y-%m-%d %H:%M"))
    if before not in ("clean", "no-repo", "committed"):
        print(f"[skillsync] git (before): {before}", file=sys.stderr)
    machines = _machines(cfg)
    lists = {}
    for m in machines:
        try:
            lists[m["id"]] = {s["name"]: s for s in _req(m, "skills")["skills"]}
        except Exception as e:
            print(f"[skillsync] skip {m['id']}: {e}", file=sys.stderr)
    online = [m for m in machines if m["id"] in lists]
    by_id = {m["id"]: m for m in online}
    # Skills the user removed. Sync only ever adds, so without this a machine
    # that still has one (often one that was off at the time) copies it
    # back to all the others. Remove it there instead.
    removed = set(cfg.get("skillsRemoved") or [])
    for mid in by_id:
        stale = sorted(removed & set(lists[mid]))
        if not stale:
            continue
        try:
            r = _req(by_id[mid], "skills/remove", "POST", {"names": stale})
            print(f"[skillsync] removed on {mid}: {r.get('moved')}", file=sys.stderr)
        except Exception as e:
            print(f"[skillsync] remove on {mid} failed: {e}", file=sys.stderr)
        for n in stale:
            lists[mid].pop(n, None)
    names = set().union(*[set(lists[m["id"]]) for m in online]) if online else set()

    pushes, errors, held = 0, 0, {}
    # Skills that stay on each machine as installed, e.g. gstack, which
    # carries 1.4GB of platform-specific binaries and breaks the transfer.
    local = set(cfg.get("skillsNoSync") or [])
    for name in sorted(names - local):
        owners = [mid for mid in by_id if name in lists[mid]]
        winner = max(owners, key=lambda mid: lists[mid][name]["mtime"])
        whash = lists[winner][name]["hash"]
        bad = emptied(lists[winner][name], [lists[m][name] for m in owners if m != winner])
        if bad:
            held[name] = {"winner": winner, "emptied": bad}
            print(f"[skillsync] HOLD {name}: newest copy on {winner} has emptied {bad}", file=sys.stderr)
            continue
        # all online machines converge to the newest version of each skill
        targets = [mid for mid in by_id
                   if (lists[mid].get(name) or {}).get("hash") != whash]
        if not targets:
            continue
        try:
            content = _req(by_id[winner], "skills/pull?name=" + urllib.parse.quote(name))["skills"]
        except Exception as e:
            print(f"[skillsync] pull {name} from {winner} failed: {e}", file=sys.stderr)
            errors += 1
            continue
        for mid in targets:
            try:
                _req(by_id[mid], "skills/apply", "POST", {"skills": content})
                pushes += 1
            except Exception as e:
                print(f"[skillsync] apply {name} -> {mid} failed: {e}", file=sys.stderr)
                errors += 1
    summary = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "machines": [m["id"] for m in online],
        "skills": len(names),
        "pushes": pushes,
        "errors": errors,
    }
    if held:
        summary["held"] = held
        ntfy = (cfg.get("notify") or {}).get("ntfy") or {}
        if ntfy.get("url") and ntfy.get("topic"):
            try:
                from .notify import send_ntfy
                send_ntfy(ntfy, {"title": "스킬 동기화 보류",
                                 "message": "; ".join(f"{n}: {h['winner']}에서 {', '.join(h['emptied'])}이(가) 비어 있음"
                                                      for n, h in held.items())})
            except Exception as e:
                print(f"[skillsync] notify failed: {e}", file=sys.stderr)
    after = git_snapshot("skillsync: 동기화 후 상태 " + time.strftime("%Y-%m-%d %H:%M"))
    if after not in ("clean", "no-repo", "committed"):
        summary["git"] = after
    print("[skillsync] " + json.dumps(summary, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    sync()
