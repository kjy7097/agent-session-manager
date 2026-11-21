"""Filesystem-level reads of Claude Code's local session store.

Everything here is verified against claude 2.1.161 on macOS:

- Sessions live at ~/.claude/projects/<ENCODED_CWD>/<session-uuid>.jsonl
- ENCODED_CWD is LOSSY (every non [A-Za-z0-9-] char -> '-'), so we NEVER reverse
  the dir name; the authoritative cwd is read from the jsonl content.
- Live sessions are described by ~/.claude/sessions/<pid>.json (pid is the
  re-exec'd grandchild, so match by cwd + recency + liveness, never by pid).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))


def projects_dir() -> Path:
    return claude_home() / "projects"


def sessions_dir() -> Path:
    return claude_home() / "sessions"


def skills_dir() -> Path:
    return claude_home() / "skills"


def _names_file() -> Path:
    return claude_home() / ".csm-session-names.json"


def session_names() -> dict:
    """User-chosen session names {sessionId: name}, recorded by the agent at launch
    (the remote-control name isn't stored in the pidfile/jsonl)."""
    try:
        return json.loads(_names_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _accounts_file() -> Path:
    return claude_home() / ".csm-session-accounts.json"


def session_accounts() -> dict:
    """{sessionId: account name} for sessions this manager launched. Claude has
    no idea which of our accounts it was started under, so we record it at
    launch; "" means the machine's own login."""
    try:
        return json.loads(_accounts_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def set_session_account(session_id: str, account: str) -> None:
    d = session_accounts()
    if d.get(session_id) == account:
        return
    d[session_id] = account
    try:
        _accounts_file().write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def set_session_name(session_id: str, name: str) -> None:
    if not session_id or not name:
        return
    d = session_names()
    d[session_id] = name
    try:
        _names_file().write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def _text(content) -> str:
    """Normalize a message 'content' field (str or list of blocks) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return ""


def _iso(ms_or_str):
    """Best-effort millis-epoch -> iso string passthrough."""
    if isinstance(ms_or_str, (int, float)):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms_or_str / 1000))
    return ms_or_str


def _new_state() -> dict:
    return {"cwd": None, "ai_title": None, "first_prompt": None, "git_branch": None,
            "bridge_session_id": None, "is_remote_control": False, "msg_count": 0,
            "last_ts": 0.0, "model": None}


def _feed(st: dict, obj: dict) -> None:
    """Fold one transcript record into a session summary."""
    t = obj.get("type")
    if st["cwd"] is None and obj.get("cwd"):
        st["cwd"] = obj["cwd"]
    if st["git_branch"] is None and obj.get("gitBranch"):
        st["git_branch"] = obj["gitBranch"]
    ts = obj.get("timestamp")
    if isinstance(ts, str):
        st["last_ts"] = max(st["last_ts"], _epoch(ts))
    if t == "ai-title":
        st["ai_title"] = obj.get("aiTitle") or st["ai_title"]
    elif t == "user":
        st["msg_count"] += 1
        if st["first_prompt"] is None and not obj.get("isMeta"):
            msg = obj.get("message") or {}
            txt = _text(msg.get("content")).strip()
            if txt and not txt.startswith("<"):
                st["first_prompt"] = txt[:200]
    elif t == "assistant":
        st["msg_count"] += 1
        _m = (obj.get("message") or {}).get("model")
        if _m:
            st["model"] = _m   # last one wins = current model
    elif t == "bridge-session":
        st["is_remote_control"] = True
        st["bridge_session_id"] = obj.get("bridgeSessionId") or st["bridge_session_id"]
    elif t == "system" and obj.get("subtype") == "bridge_status":
        st["is_remote_control"] = True


def _row(path: Path, st: dict, snippet: str = "") -> dict:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return {
        "session_id": path.stem,
        "cwd": st["cwd"],
        "title": st["ai_title"] or st["first_prompt"] or "(no title)",
        "first_prompt": st["first_prompt"] or "",
        "snippet": snippet or "",
        "last_activity": st["last_ts"] or mtime,
        "msg_count": st["msg_count"],
        "git_branch": st["git_branch"] or "",
        "is_remote_control": st["is_remote_control"],
        "bridge_session_id": st["bridge_session_id"],
        "model": st["model"] or "",
    }


def parse_session(path: Path, find: str = "") -> dict:
    """One session jsonl -> a picker row.

    Returns keys: session_id, cwd, title, first_prompt, last_activity (epoch
    seconds), msg_count, git_branch, is_remote_control, bridge_session_id.

    Every folder click lists every session in it, and transcripts here reach
    hundreds of MB, so the summary is kept and only appended lines are read
    (scancache). `find` (already lowercased) adds a `snippet` showing where
    the term occurs.
    """
    from . import scancache
    st = scancache.scan("claude", path, _new_state, _feed)
    row = _row(path, st if st is not None else _new_state())
    if find:
        row["snippet"] = _text_snippet(path, find)
    return row


def _text_snippet(path: Path, q: str) -> str:
    """Where `q` (lowercased) shows up in a transcript's text: the
    conversation first, then thinking and tool calls."""
    from . import textindex
    other = ""
    qn = _norm(q)
    for kind, txt in textindex.lines(path):
        low = txt.lower()
        # cheap test first: _find_loose maps every character to find a match
        if q not in low and (not qn or qn not in low.replace(" ", "")):
            continue
        if kind == "C":
            return _snip(txt, q)
        if not other:
            other = _snip(txt, q)
    return other


def session_preview(session_id: str, limit: int = 40) -> dict:
    """Readable transcript preview (last `limit` real user/assistant messages)
    so the UI can show what a session was about before resuming it."""
    f = find_session_file(session_id)
    if f is None:
        return {"error": "not found"}
    title = None
    msgs = []
    model = None
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = obj.get("type")
                if t == "ai-title":
                    title = obj.get("aiTitle") or title
                elif t in ("user", "assistant"):
                    if obj.get("isMeta"):
                        continue
                    txt = _text((obj.get("message") or {}).get("content")).strip()
                    if not txt or txt.startswith("<"):
                        continue
                    msgs.append({"role": t, "text": txt[:4000], "ts": obj.get("timestamp")})
                    if t == "assistant":
                        model = (obj.get("message") or {}).get("model") or model
    except OSError as e:
        return {"error": str(e)}
    return {
        "session_id": session_id,
        "title": title or "(no title)",
        "total": len(msgs),
        "messages": msgs[-limit:],
        "model": model or "",
    }


DIALOG = "dialog open"           # waitingFor of a plain dialog (an offer, a notice,
                                 # the idle-cache quota warning): not a question,
                                 # Esc closes it
PROMPT_STATUSES = ("waiting",)   # pid-file status while a permission prompt or
                                 # AskUserQuestion menu is up (waitingFor is
                                 # "permission prompt" / "input needed")
_TAIL_START = 256 * 1024


def _is_real_user(obj: dict) -> bool:
    """A turn the person started: not meta, not a tool_result, not a hook or
    command envelope, not the marker Esc leaves behind."""
    if obj.get("type") != "user" or obj.get("isMeta"):
        return False
    txt = _text((obj.get("message") or {}).get("content")).strip()
    return bool(txt) and not txt.startswith(("<", "[Request interrupted"))


def _last_turn(path: Path) -> tuple[list[dict], str]:
    """Entries from the last real user turn to the end of the transcript, and
    the last ai-title seen in that window. Reads a bounded tail (growing
    until a real user turn shows up) instead of the whole file: transcripts
    run to hundreds of MB and this is polled."""
    size = path.stat().st_size
    window = _TAIL_START
    while True:
        start = max(0, size - window)
        with path.open("rb") as fh:
            fh.seek(start)
            data = fh.read()
        lines = data.split(b"\n")
        if start > 0:
            lines = lines[1:]            # first line is cut off
        objs = []
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                objs.append(json.loads(ln))
            except ValueError:
                continue                 # partial last line, still being written
        idx = next((i for i in range(len(objs) - 1, -1, -1) if _is_real_user(objs[i])), None)
        if idx is not None or start == 0:
            break
        window *= 4
    title = ""
    for o in objs:
        if o.get("type") == "ai-title":
            title = o.get("aiTitle") or title
    return (objs[idx:] if idx is not None else objs), title


def session_state(session_id: str) -> dict:
    """Where a session's turn stands, for a voice front end.

    status: the live pid-file status ("busy", "idle", "waiting", ...) or
      "offline". prompt_up: True while status is "waiting", i.e. Claude is
      showing a permission prompt or a menu. That is the only signal when
      `pending` is null: Claude flushes the tool_use to the transcript late,
      so a prompt can be on screen with pending still null ("a prompt is up
      but unreadable").
    pending: only while status is "waiting" (an open tool_use on an idle,
      busy or offline session is a stale leftover, not a prompt), and only
      tool_uses after the last real user turn (an orphan from a crashed turn
      never counts): {"kind":"question","questions":[...]} or
      {"kind":"permission","tool","summary"}.
    dialog: the prompt is a plain dialog (waitingFor "dialog open"), not a
      permission prompt or a question: typed text never reaches the input.
    talkable is filled in by the agent (it knows the launchers)."""
    status, waiting_for = "offline", None
    for x in live_sessions():
        if x.get("session_id") == session_id:
            status = x.get("status") or "unknown"
            waiting_for = x.get("waiting_for")
            break
    up = status in PROMPT_STATUSES
    out = {"status": status, "title": "", "last_user_ts": None,
           "last_assistant_text": "", "turn_done": False, "pending": None,
           "prompt_up": up, "waiting_for": waiting_for if up else None,
           "dialog": up and waiting_for == DIALOG, "talkable": False}
    f = find_session_file(session_id)
    if f is None:
        return out
    try:
        objs, title = _last_turn(f)
    except OSError:
        return out
    if not title:
        try:
            from . import scancache
            st = scancache.scan("claude", f, _new_state, _feed)
            title = (st or {}).get("ai_title") or ""
        except Exception:
            title = ""
    last_user_ts = None
    last_text = ""
    last_kind = None            # "text" if the final message entry ends in text
    open_uses: dict[str, dict] = {}
    for obj in objs:
        t = obj.get("type")
        if t not in ("user", "assistant"):
            continue
        content = (obj.get("message") or {}).get("content")
        blocks = content if isinstance(content, list) else []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("id"):
                open_uses[b["id"]] = b
            elif b.get("type") == "tool_result":
                open_uses.pop(b.get("tool_use_id"), None)
        if t == "user":
            if _is_real_user(obj):
                last_user_ts = obj.get("timestamp")
                last_text = ""
                last_kind = "other"
        else:
            txt = _text(content).strip()
            if txt:
                last_text = txt
            last = blocks[-1] if blocks and isinstance(blocks[-1], dict) else {}
            last_kind = "text" if last.get("type") == "text" and txt else "other"
    out["title"] = title
    out["last_user_ts"] = last_user_ts
    out["last_assistant_text"] = last_text
    out["turn_done"] = status != "busy" and last_kind == "text" and not open_uses
    pending = None
    waiting = status in PROMPT_STATUSES
    for b in open_uses.values() if waiting else ():   # newest open wins
        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
        if b.get("name") == "AskUserQuestion":
            qs = []
            for q in inp.get("questions") or []:
                if isinstance(q, dict):
                    qs.append({"question": str(q.get("question") or ""),
                               "multiSelect": bool(q.get("multiSelect")),
                               "options": [str(o.get("label") if isinstance(o, dict) else o)
                                           for o in q.get("options") or []]})
            if qs:
                pending = {"kind": "question", "questions": qs}
        else:
            detail = inp.get("command") or inp.get("file_path") or inp.get("path") or ""
            if not detail:
                detail = next((v for v in inp.values() if isinstance(v, str)), "")
            name = str(b.get("name") or "")
            pending = {"kind": "permission", "tool": name,
                       "summary": f"{name}: {str(detail)[:80]}" if detail else name}
    out["pending"] = pending
    return out


def _epoch(iso: str) -> float:
    """Parse an ISO-8601 timestamp to epoch seconds; 0 on failure."""
    try:
        from datetime import datetime

        s = iso.replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def _first_cwd(path: Path) -> str | None:
    """Read just enough lines to learn the session's launch cwd (fast)."""
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i > 50:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("cwd"):
                    return obj["cwd"]
    except OSError:
        pass
    return None


def list_folders() -> list[dict]:
    """Group every session by its real launch cwd.

    Returns [{cwd, session_count, last_activity}] sorted by recency.
    Dirs whose sessions have no recorded cwd are grouped under their dir name.
    Live-but-unwritten sessions (just opened, no jsonl yet) are folded in so a
    freshly launched folder shows up immediately.
    """
    groups: dict[str, dict] = {}
    seen_ids: dict[str, set] = {}
    pdir = projects_dir()
    if pdir.is_dir():
        for d in pdir.iterdir():
            if not d.is_dir():
                continue
            for f in d.glob("*.jsonl"):
                cwd = _first_cwd(f) or f"(unknown:{d.name})"
                try:
                    mtime = f.stat().st_mtime
                except OSError:
                    mtime = 0.0
                g = groups.setdefault(cwd, {"cwd": cwd, "session_count": 0, "last_activity": 0.0, "live": 0})
                g["session_count"] += 1
                g["last_activity"] = max(g["last_activity"], mtime)
                seen_ids.setdefault(cwd, set()).add(f.stem)
    for s in live_sessions():
        if not s.get("cwd"):
            continue
        cwd = s["cwd"]
        g = groups.setdefault(cwd, {"cwd": cwd, "session_count": 0, "last_activity": 0.0, "live": 0})
        g["live"] += 1
        if s.get("session_id") not in seen_ids.get(cwd, ()):  # not yet counted via jsonl
            g["session_count"] += 1
        g["last_activity"] = max(g["last_activity"], (s.get("updated_at") or 0) / 1000.0)
    return sorted(groups.values(), key=lambda g: g["last_activity"], reverse=True)


def list_sessions_for_cwd(cwd: str) -> list[dict]:
    """All sessions whose launch cwd == the given path (real path match)."""
    target = _realpath(cwd)
    # "(unknown:<dir>)" pseudo-folder groups cwd-less stub sessions by their
    # physical project dir so they remain listable/deletable.
    unknown_dir = cwd[len("(unknown:"):-1] if cwd.startswith("(unknown:") and cwd.endswith(")") else None
    live = {s["session_id"]: s for s in live_sessions() if s.get("session_id")}
    names = session_names()  # user-chosen names {sessionId: name}
    accts = session_accounts()
    rows = []
    seen = set()
    pdir = projects_dir()
    if pdir.is_dir():
        for d in pdir.iterdir():
            if not d.is_dir():
                continue
            for f in d.glob("*.jsonl"):
                fc = _first_cwd(f)
                if unknown_dir is not None:
                    if not (fc is None and d.name == unknown_dir):
                        continue
                elif fc is None or _realpath(fc) != target:
                    continue
                row = _session_row(f, live, names, accts)
                rows.append(row)
                seen.add(row["session_id"])
    # fold in just-opened live sessions that have no jsonl yet
    for sid, s in live.items():
        if sid in seen or not s.get("cwd") or _realpath(s["cwd"]) != target:
            continue
        rows.append(_stub_row(sid, s, names))
    rows.sort(key=lambda r: r["last_activity"], reverse=True)
    from . import scancache
    scancache.flush("claude")
    return rows


def _session_row(f: Path, live: dict, names: dict, accts: dict) -> dict:
    """A transcript's picker row plus what only this machine knows: whether it
    runs now and in what state, where to open it, the user's own name for it.
    `live` is {session id: live_sessions() entry}."""
    row = parse_session(f)
    sid = row["session_id"]
    row["account"] = accts.get(sid)
    ls = live.get(sid)
    row["is_live"] = ls is not None
    if ls:
        row["status"] = ls.get("status")
        row["waiting_for"] = ls.get("waiting_for")
    bridge = (ls or {}).get("bridge_session_id") or row.get("bridge_session_id")
    row["bridge_url"] = bridge_url(bridge) if bridge else None
    if names.get(sid):
        row["title"] = names[sid]
    return row


def _stub_row(sid: str, s: dict, names: dict) -> dict:
    """A session that runs but has written no transcript yet."""
    return {
        "session_id": sid,
        "cwd": s.get("cwd") or "",
        "title": names.get(sid) or "(활성 세션)",
        "first_prompt": "",
        "last_activity": (s.get("updated_at") or 0) / 1000.0,
        "msg_count": 0,
        "git_branch": "",
        "is_remote_control": bool(s.get("bridge_session_id")),
        "bridge_session_id": s.get("bridge_session_id"),
        "is_live": True,
        "status": s.get("status"),
        "waiting_for": s.get("waiting_for"),
        "bridge_url": bridge_url(s["bridge_session_id"]) if s.get("bridge_session_id") else None,
    }


def list_live() -> list[dict]:
    """Every session running on this machine now, whatever its folder, as
    picker rows. The first screen is "what is running and what waits for me",
    which the per-folder listing can only answer one folder at a time."""
    names, accts = session_names(), session_accounts()
    rows = []
    for s in live_sessions():
        sid = s.get("session_id")
        if not sid:
            continue
        f = find_session_file(sid)
        row = _session_row(f, {sid: s}, names, accts) if f else _stub_row(sid, s, names)
        row["cwd"] = row.get("cwd") or s.get("cwd") or ""
        row["started_at"] = (s.get("started_at") or 0) / 1000.0
        rows.append(row)
    rows.sort(key=lambda r: r["last_activity"] or 0, reverse=True)
    from . import scancache
    scancache.flush("claude")
    return rows


def list_recent(limit: int = 12) -> list[dict]:
    """The sessions last written to on this machine, across every folder,
    newest first. Only the newest `limit` transcripts are summarised; the rest
    cost one stat each."""
    pdir = projects_dir()
    if not pdir.is_dir():
        return []
    files = []
    for f in pdir.glob("*/*.jsonl"):
        try:
            files.append((f.stat().st_mtime, f))
        except OSError:
            continue
    files.sort(key=lambda x: x[0], reverse=True)
    live = {s["session_id"]: s for s in live_sessions() if s.get("session_id")}
    names, accts = session_names(), session_accounts()
    rows = []
    for _, f in files:
        if len(rows) >= limit:
            break
        row = _session_row(f, live, names, accts)
        if row.get("cwd"):          # a stub with no cwd cannot be opened from a list
            rows.append(row)
    from . import scancache
    scancache.flush("claude")
    return rows


DRIVES = "::drives::"  # virtual picker root listing Windows drive letters


def browse_dir(path: str | None = None) -> dict:
    """List subdirectories of `path` (default: home) so the UI can navigate the
    machine's filesystem and pick a folder. Hidden dirs are omitted. Entries are
    flagged with has_sessions when that folder already holds Claude sessions.

    On Windows, going UP from a drive root (C:\\) lands on a virtual drive list
    (D:\\, E:\\, ...) so other drives are reachable from the picker."""
    home = str(Path.home())
    if path == DRIVES and os.name == "nt":
        import string
        entries = [{"name": f"{d}:\\", "path": f"{d}:\\", "has_sessions": False}
                   for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        return {"path": "My PC (drives)", "parent": None, "home": home,
                "has_sessions": False, "entries": entries, "files": [], "file_count": 0,
                "drives": [], "error": None}
    base = _realpath(path) if path else home
    if not os.path.isdir(base):
        base = home
    session_cwds = {f["cwd"] for f in list_folders()}
    entries = []
    files = []
    err = None
    try:
        with os.scandir(base) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                try:
                    is_dir = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    full = os.path.join(base, e.name)
                    entries.append({"name": e.name, "path": full, "has_sessions": full in session_cwds})
                else:
                    try:
                        size = e.stat(follow_symlinks=False).st_size
                    except OSError:
                        size = None
                    files.append({"name": e.name, "size": size})
    except OSError as ex:
        err = str(ex)
    entries.sort(key=lambda d: d["name"].lower())
    files.sort(key=lambda f: f["name"].lower())
    drives = []
    if os.name == "nt":
        import string
        drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        # at a drive root (C:\) the parent is the virtual drive list
        parent = DRIVES if os.path.splitdrive(base)[1] in ("\\", "/", "") else os.path.dirname(base)
    else:
        parent = os.path.dirname(base) if base != "/" else None
    return {
        "path": base,
        "parent": parent,
        "home": home,
        "has_sessions": base in session_cwds,
        "entries": entries,
        "files": files[:300],       # current folder's files, so the user can confirm
        "file_count": len(files),
        "drives": drives,           # Windows drive letters for the picker's side list
        "error": err,
    }


def make_dir(parent: str | None, name: str) -> dict:
    """Create a new subfolder `name` under `parent` (default: home) and return a
    fresh browse_dir() of the newly-created folder so the picker lands inside it.

    `name` may contain nested segments (a/b/c) but is constrained to stay under
    `parent` — absolute paths and `..` escapes are rejected."""
    base = _realpath(parent) if parent else str(Path.home())
    if not os.path.isdir(base):
        return {"error": "상위 폴더가 존재하지 않습니다", "parent": parent}
    name = (name or "").strip().strip("/\\")
    if not name:
        return {"error": "폴더 이름을 입력하세요"}
    if os.path.isabs(name) or (os.name == "nt" and os.path.splitdrive(name)[0]):
        return {"error": "폴더 이름에 절대경로는 쓸 수 없습니다"}
    target = os.path.normpath(os.path.join(base, name))
    # confine to base: target must be base or a descendant of it
    if target != base and not target.startswith(base + os.sep):
        return {"error": "상위 폴더 밖으로 나갈 수 없습니다"}
    if os.path.exists(target):
        if os.path.isdir(target):
            return browse_dir(target)   # already there — just navigate into it
        return {"error": "같은 이름의 파일이 이미 있습니다"}
    try:
        os.makedirs(target, exist_ok=True)
    except OSError as ex:
        return {"error": f"폴더 생성 실패: {ex}"}
    return browse_dir(target)


def search_sessions(cwd: str, query: str) -> list[dict]:
    """Search sessions within a folder by title, first prompt, AND conversation
    content. Returns matching rows (same shape as list_sessions_for_cwd) plus a
    `snippet` showing the matched text."""
    rows = list_sessions_for_cwd(cwd)
    q = (query or "").strip().lower()
    if not q:
        return rows
    from . import textindex
    out = []
    for r in rows:
        snip = _match_snippet(r, q)
        if snip is not None:
            r = dict(r)
            r["snippet"] = snip
            out.append(r)
    textindex.flush()
    return out


def search_all_sessions(query: str, limit: int = 60,
                        budget_s: float = 12.0) -> dict:
    """Search every Claude session on this machine, not just one folder.

    The whole conversation lives in the session's jsonl — title, first prompt and
    every message — so one raw byte scan per file decides whether it can possibly
    match. Only files that hit get the expensive JSON parse. Files are visited
    newest-first, so a truncated run still returns the most recent matches.

    Returns {sessions, truncated, scanned, matched}. `truncated` means the result
    cap or the time budget stopped the walk, not that nothing else matches.
    """
    q = (query or "").strip()
    if not q:
        return {"sessions": [], "truncated": False, "scanned": 0, "matched": 0}
    from . import textindex
    lowq = q.lower()
    needles = [lowq.encode("utf-8")]
    # Korean is written with whatever spacing the writer chose, so a
    # non-ASCII term also matches with the spaces squeezed out
    loose = [needles[0].replace(b" ", b"")] if any(ord(c) > 127 for c in q) else []

    files = []
    pdir = projects_dir()
    if pdir.is_dir():
        for d in pdir.iterdir():
            if not d.is_dir():
                continue
            for f in d.glob("*.jsonl"):
                try:
                    files.append((f.stat().st_mtime, f))
                except OSError:
                    continue
    files.sort(key=lambda t: t[0], reverse=True)   # newest first

    live = {s["session_id"]: s for s in live_sessions() if s.get("session_id")}
    names = session_names()
    # A session renamed in the UI carries that name only here, never in the
    # transcript, so the byte scan below can't see the very title the user is
    # reading off the screen. Match it separately.
    named = {sid: nm for sid, nm in names.items() if _norm(q) in _norm(nm)}
    deadline = time.monotonic() + budget_s
    out, scanned, truncated = [], 0, False

    for _mtime, f in files:
        if len(out) >= limit or time.monotonic() > deadline:
            truncated = True
            break
        scanned += 1
        by_name = f.stem in named
        if not by_name and not textindex.has(f, needles, loose):
            continue
        row = parse_session(f, find=lowq)
        row["account"] = session_accounts().get(row["session_id"])
        ls = live.get(row["session_id"])
        row["is_live"] = ls is not None
        if ls and ls.get("bridge_session_id"):
            row["bridge_url"] = bridge_url(ls["bridge_session_id"])
        elif row.get("bridge_session_id"):
            row["bridge_url"] = bridge_url(row["bridge_session_id"])
        else:
            row["bridge_url"] = None
        if names.get(row["session_id"]):
            row["title"] = names[row["session_id"]]
        row["agent"] = "claude"
        if not row["snippet"]:   # matched in a name or title, not in the body
            for field in (named.get(f.stem), row.get("title"), row.get("first_prompt")):
                if field and _find_loose(field, lowq)[0] >= 0:
                    row["snippet"] = _snip(field, lowq)
                    break
        out.append(row)

    textindex.flush()
    out.sort(key=lambda r: r.get("last_activity") or 0, reverse=True)
    return {"sessions": out, "truncated": truncated,
            "scanned": scanned, "matched": len(out)}


def _norm(s: str) -> str:
    """Lowercased and space-free. Korean is written with the spaces the writer
    felt like using, so "과제찾기" has to find "과제 찾기"."""
    return (s or "").lower().replace(" ", "")


def _match_snippet(row: dict, q: str) -> str | None:
    """The snippet for a session whose title, first prompt or conversation
    holds `q`, or None. Reads the transcript's extracted text (textindex),
    not the transcript."""
    from . import textindex
    for field in (row.get("title"), row.get("first_prompt")):
        if field and q in field.lower():
            return _snip(field, q)
    f = find_session_file(row.get("session_id", ""))
    if f is None:
        return None
    for kind, txt in textindex.lines(f):
        if kind == "C" and q in txt.lower():
            return _snip(txt, q)
    return None


def _find_loose(text: str, q: str) -> tuple[int, int]:
    """Where `q` sits in `text`, ignoring case and spacing. Returns (-1, 0) when
    it isn't there."""
    low = text.lower()
    i = low.find(q)
    if i >= 0:
        return i, len(q)
    qn = _norm(q)
    if not qn:
        return -1, 0
    squeezed, back = [], []          # spaces dropped, plus a map to the original
    for j, ch in enumerate(low):
        if ch != " ":
            squeezed.append(ch)
            back.append(j)
    k = "".join(squeezed).find(qn)
    if k < 0:
        return -1, 0
    start = back[k]
    end = back[k + len(qn) - 1] + 1
    return start, end - start


def _snip(text: str, q: str, width: int = 140) -> str:
    i, n = _find_loose(text, q)
    if i < 0:
        return text[:width]
    start = max(0, i - width // 3)
    end = min(len(text), i + n + width // 2)
    s = text[start:end].replace("\n", " ").strip()
    return ("…" if start > 0 else "") + s + ("…" if end < len(text) else "")


def bridge_url(bridge_session_id: str) -> str:
    """A bridge id may be prefixed session_ (pidfile) or cse_ (jsonl); the
    claude.ai URL uses the session_ form. Normalize the suffix."""
    suffix = bridge_session_id.split("_", 1)[-1]
    return f"https://claude.ai/code/session_{suffix}"


def live_sessions() -> list[dict]:
    """Currently-running sessions, derived from ~/.claude/sessions/<pid>.json.

    Only includes pidfiles whose pid is alive (stale files linger). Deduped by
    sessionId: claude re-execs into a versioned binary, so one session can leave
    several alive pidfiles — count it once (prefer the one with a bridge / newest)."""
    by_sid: dict[str, dict] = {}
    extra = []
    sdir = sessions_dir()
    if not sdir.is_dir():
        return extra
    for f in sdir.glob("*.json"):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pid = obj.get("pid")
        if not pid or not _pid_alive(pid):
            continue
        entry = {
            "pid": pid,
            "session_id": obj.get("sessionId"),
            "cwd": obj.get("cwd"),
            "status": obj.get("status"),
            "waiting_for": obj.get("waitingFor"),
            "bridge_session_id": obj.get("bridgeSessionId"),
            "started_at": obj.get("startedAt", 0),
            "updated_at": obj.get("updatedAt", 0),
        }
        sid = entry["session_id"]
        if not sid:
            extra.append(entry)
            continue
        prev = by_sid.get(sid)
        if (prev is None
                or (entry["bridge_session_id"] and not prev["bridge_session_id"])
                or (entry.get("updated_at", 0) > prev.get("updated_at", 0))):
            by_sid[sid] = entry
    return list(by_sid.values()) + extra


def is_session_live(session_id: str) -> bool:
    return any(s["session_id"] == session_id for s in live_sessions())


def stop_session(session_id: str) -> dict:
    """Terminate a running session by SIGTERM-ing its process (the pidfile pid
    is the re-exec'd claude process). The PTY supervisor then exits on its own."""
    import signal

    for s in live_sessions():
        if s["session_id"] == session_id:
            pid = s["pid"]
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError as e:
                return {"ok": False, "reason": f"kill failed: {e}"}
            return {"ok": True, "pid": pid}
    return {"ok": False, "reason": "not live"}


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name == "nt":
        # os.kill(pid, 0) on Windows sends CTRL_C_EVENT — never use it for a
        # liveness probe. Query the process via OpenProcess instead.
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k = ctypes.windll.kernel32
        h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


def _realpath(p: str) -> str:
    try:
        return os.path.realpath(os.path.expanduser(p))
    except Exception:
        return p


def find_session_file(session_id: str) -> Path | None:
    pdir = projects_dir()
    if not pdir.is_dir():
        return None
    matches = list(pdir.glob(f"*/{session_id}.jsonl"))
    return matches[0] if matches else None


def delete_session(session_id: str) -> dict:
    """Delete a session unless it's live. Removes the jsonl, its companion
    per-session dir (subagents/workflows), and its session-env dir.
    Leaves file-history/ (shared, content-hashed) untouched."""
    if is_session_live(session_id):
        return {"ok": False, "refused": True, "reason": "session is live"}
    f = find_session_file(session_id)
    if f is None:
        # no transcript on disk (e.g. a session opened but never used); sweep any
        # stale pidfile referencing it so it stops showing as a ghost.
        removed = _sweep_stale_pidfiles(session_id)
        if removed:
            return {"ok": True, "removed": removed}
        return {"ok": False, "refused": False, "reason": "not found"}
    removed = []
    try:
        f.unlink()
        removed.append(str(f))
    except OSError as e:
        return {"ok": False, "refused": False, "reason": f"unlink failed: {e}"}
    companion = f.with_suffix("")  # projects/<dir>/<id>/
    _rmtree(companion, removed)
    _rmtree(claude_home() / "session-env" / session_id, removed)
    return {"ok": True, "removed": removed}


def delete_folder_sessions(cwd: str) -> dict:
    """Delete ALL non-live sessions in a folder at once. Live sessions are
    skipped (stop them first). Returns a summary."""
    rows = list_sessions_for_cwd(cwd)
    deleted, skipped, errors = 0, 0, []
    for r in rows:
        if r.get("is_live"):
            skipped += 1
            continue
        res = delete_session(r["session_id"])
        if res.get("ok"):
            deleted += 1
        else:
            errors.append({"id": r["session_id"], "reason": res.get("reason")})
    return {"ok": True, "total": len(rows), "deleted": deleted, "skipped_live": skipped, "errors": errors}


def _sweep_stale_pidfiles(session_id: str) -> list:
    """Remove dead-pid ~/.claude/sessions/<pid>.json files for this session."""
    removed = []
    sdir = sessions_dir()
    if not sdir.is_dir():
        return removed
    for f in sdir.glob("*.json"):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if obj.get("sessionId") == session_id and not _pid_alive(obj.get("pid", -1)):
            try:
                f.unlink()
                removed.append(str(f))
            except OSError:
                pass
    return removed


def _rmtree(path: Path, removed: list):
    if not path.exists():
        return
    import shutil

    try:
        shutil.rmtree(path)
        removed.append(str(path))
    except OSError:
        pass


# ---- presence: how long since the user touched this machine --------------

def _parse_quser_idle(tok: str) -> int | None:
    """`query user` idle column -> seconds. "none"/"." mean under a minute;
    otherwise "M", "H:MM" or "D+H:MM"."""
    tok = tok.strip()
    if tok in ("none", ".", "없음"):
        return 0
    days = 0
    if "+" in tok:
        d, tok = tok.split("+", 1)
        if not d.isdigit():
            return None
        days = int(d)
    if ":" in tok:
        h, m = tok.split(":", 1)
        if not (h.isdigit() and m.isdigit()):
            return None
        return ((days * 24 + int(h)) * 60 + int(m)) * 60
    return (days * 1440 + int(tok)) * 60 if tok.isdigit() else None


def _win_last_input_idle() -> int | None:
    """Seconds since the last input on this process's desktop (Windows), or None
    when this process has no interactive desktop (session 0)."""
    import ctypes
    from ctypes import wintypes
    try:
        sid = wintypes.DWORD()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)) or sid.value == 0:
            return None

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((now - li.dwTime) & 0xFFFFFFFF) // 1000
    except Exception:
        return None


def user_idle_seconds() -> int | None:
    """Seconds since the last keyboard/mouse input on this machine's desktop,
    or None when it cannot be read (no GUI, nobody logged in)."""
    import subprocess
    try:
        if os.name == "nt":
            # When the agent runs inside the user's desktop session (the normal
            # case: it starts at logon), GetLastInputInfo gives the real time since
            # the last keyboard/mouse input. `query user` cannot be trusted for the
            # console session: it always reports "none" (0), so every Windows
            # machine that is switched on looked as if someone had just used it.
            s = _win_last_input_idle()
            if s is not None:
                return s
            # Fallback for an agent outside the desktop session (session 0):
            # `query user` (minute resolution). Only trust it for remote sessions.
            out = subprocess.run(["query", "user"], capture_output=True, timeout=10,
                                 creationflags=0x08000000).stdout.decode("mbcs", "replace")
            best = None
            for line in out.splitlines()[1:]:
                toks = line.replace(">", " ").split()
                # USERNAME [SESSIONNAME] ID STATE IDLE LOGON...; a disconnected
                # session has no SESSIONNAME, so find the numeric ID column.
                i = next((k for k, t in enumerate(toks[1:4], 1) if t.isdigit()), None)
                if i is None or len(toks) < i + 3:
                    continue
                if toks[i + 1].lower() not in ("active", "활성"):
                    continue
                if toks[1].lower() == "console":
                    continue  # console idle is always "none"; see above
                s = _parse_quser_idle(toks[i + 2])
                if s is not None and (best is None or s < best):
                    best = s
            return best
        if os.uname().sysname == "Darwin":
            out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"],
                                 capture_output=True, text=True, timeout=10).stdout
            for line in out.splitlines():
                if '"HIDIdleTime"' in line:
                    return int(line.rsplit("=", 1)[1].strip()) // 1_000_000_000
    except Exception:
        pass
    return None
