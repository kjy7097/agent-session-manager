"""Watch herdr on this machine, read-only.

herdr is a terminal multiplexer for coding agents: it knows, per pane, which
agent is running and whether it is idle, working, blocked (an approval or a
question is on screen), done or unknown. This module finds a herdr install,
asks every running herdr server for its agents, and remembers when a pane's
status changed so the control plane can tell the user an agent is waiting.

It never types into a pane, focuses one or changes herdr state.

Config (csm.config.json, all optional):
  "herdr": {"enabled": false}        turn the watcher off
  "herdr": {"path": "/x/herdr"}      the binary, when it is not found
  "herdr": {"configDir": "/x/herdr"} herdr's config dir, when XDG_CONFIG_HOME
                                     differs between the user's shell and this
                                     agent's service environment
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

IS_WIN = os.name == "nt"

POLL_RUNNING = 5      # a server answered: one `agent list` per server
POLL_STOPPED = 30     # installed, no server: look for a socket again
POLL_MISSING = 300    # not installed: look for the binary again
CALL_TIMEOUT = 5
CONFIRM_POLLS = 2     # a status must hold this many polls before it is a change
MAX_EVENTS = 200

NOT_RUNNING = "server_not_running"


class HerdrError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def find_binary(override: str | None = None) -> str | None:
    """The herdr executable. A service (launchd, a scheduled task) has a bare
    PATH, so the usual install locations are checked by hand."""
    if override:
        return override if os.path.isfile(override) else None
    found = shutil.which("herdr")
    if found:
        return found
    home = Path.home()
    if IS_WIN:
        local = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        # install.ps1 puts it in Programs\Herdr\bin and adds that to the user
        # PATH, which a scheduled task started before the install never sees
        places = [local / "Programs" / "Herdr" / "bin" / "herdr.exe",
                  local / "herdr" / "bin" / "herdr.exe", local / "Programs" / "herdr" / "herdr.exe",
                  home / ".local" / "bin" / "herdr.exe", home / ".cargo" / "bin" / "herdr.exe"]
    else:
        places = [Path("/opt/homebrew/bin/herdr"), Path("/usr/local/bin/herdr"),
                  home / ".local" / "bin" / "herdr", home / ".cargo" / "bin" / "herdr",
                  home / ".local" / "share" / "mise" / "shims" / "herdr"]
    for p in places:
        if p.is_file():
            return str(p)
    return None


def config_dir(override: str | None = None) -> Path:
    """Where herdr keeps its sockets; mirrors herdr's own resolution."""
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "herdr"
    if IS_WIN and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "herdr"
    if IS_WIN:
        return Path.home() / "AppData" / "Roaming" / "herdr"
    return Path.home() / ".config" / "herdr"


def socket_paths(cdir: Path) -> list[tuple[str, Path]]:
    """(session name, socket path) for every herdr server that may be up: the
    default session ("") and each named one.

    A Unix server leaves a socket file, so only those are returned. A Windows
    server listens on a named pipe that has no file; there every session
    directory is a candidate and the call itself says whether it is up."""
    out = []
    if not cdir.is_dir():
        return out
    cands = [("", cdir / "herdr.sock")]
    sdir = cdir / "sessions"
    if sdir.is_dir():
        cands += [(d.name, d / "herdr.sock") for d in sorted(sdir.iterdir()) if d.is_dir()]
    for name, sock in cands:
        if IS_WIN or sock.exists():
            out.append((name, sock))
    return out


def call_env(sock: Path) -> dict:
    """The environment for one herdr CLI call: aimed at `sock` and nothing
    else. Inherited HERDR_* (this agent started from inside a herdr pane) would
    otherwise pick the server for us."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
    env["HERDR_SOCKET_PATH"] = str(sock)
    return env


def _run(binary: str, sock: Path, args) -> subprocess.CompletedProcess:
    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x08000000   # CREATE_NO_WINDOW: no console flash
    try:
        p = subprocess.run([binary, *args], env=call_env(sock), capture_output=True,
                           timeout=CALL_TIMEOUT, stdin=subprocess.DEVNULL, **kw)
    except subprocess.TimeoutExpired:
        raise HerdrError("timeout", f"herdr {' '.join(args)} timed out")
    except OSError as e:
        raise HerdrError("exec_failed", str(e))
    return p


def _error(p: subprocess.CompletedProcess) -> HerdrError | None:
    for raw in (p.stdout, p.stderr):
        try:
            err = json.loads(raw.decode("utf-8", "replace")).get("error")
        except (ValueError, AttributeError):
            continue
        if isinstance(err, dict):
            return HerdrError(str(err.get("code") or "error"), str(err.get("message") or ""))
    return None


def call(binary: str, sock: Path, *args: str) -> dict:
    """Run one herdr CLI command against one server; return its `result`."""
    p = _run(binary, sock, args)
    # errors come as JSON too, on stdout or stderr depending on the command
    for raw in (p.stdout, p.stderr):
        try:
            obj = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        err = obj.get("error")
        if isinstance(err, dict):
            raise HerdrError(str(err.get("code") or "error"), str(err.get("message") or ""))
        if isinstance(obj.get("result"), dict):
            return obj["result"]
    raise HerdrError("bad_output", f"herdr exited {p.returncode} without JSON")


def call_text(binary: str, sock: Path, *args: str) -> str:
    """Run a herdr command that prints plain text (pane read)."""
    p = _run(binary, sock, args)
    if p.returncode != 0:
        raise _error(p) or HerdrError("failed", f"herdr exited {p.returncode}")
    return p.stdout.decode("utf-8", "replace")


def parse_agents(result: dict, session: str = "") -> list[dict]:
    """Rows from an `agent list` result. `session_id` is the agent's own
    session id (the Claude sessionId, the Codex thread id) when herdr's
    integration for that agent reported one; that is what ties a pane to a
    session CSM already lists."""
    rows = []
    for a in result.get("agents") or []:
        if not isinstance(a, dict) or not a.get("pane_id"):
            continue
        ref = a.get("agent_session") or {}
        rows.append({
            "session": session,
            "pane_id": a["pane_id"],
            "workspace_id": a.get("workspace_id"),
            "tab_id": a.get("tab_id"),
            "agent": a.get("agent") or "",
            "name": a.get("name") or "",
            "status": a.get("agent_status") or "unknown",
            "cwd": a.get("foreground_cwd") or a.get("cwd") or "",
            "session_id": ref.get("value") if ref.get("kind") == "id" else None,
            # still starting: no session exists yet (a folder-trust prompt)
            "launch_pending": bool(a.get("launch_pending")),
        })
    return rows


class Tracker:
    """Turns successive agent lists into status-change events.

    herdr reads state off the screen, so one poll can catch a status that is
    gone by the next. Becoming blocked counts once it has been seen
    CONFIRM_POLLS polls in a row, so a passing frame does not notify anyone;
    any other change counts at once, so answering one prompt and getting the
    next a few seconds later is two waits, not one. `since` is when the
    status was first seen."""

    def __init__(self):
        self.panes: dict[tuple, dict] = {}
        self.events: list[dict] = []
        self.seq = 0

    def _emit(self, row: dict, old, new, at: float):
        self.seq += 1
        self.events.append({**{k: v for k, v in row.items() if k not in ("status", "since")},
                            "seq": self.seq, "at": at, "from": old, "to": new})
        del self.events[:-MAX_EVENTS]

    def observe(self, rows: list[dict], now: float) -> list[dict]:
        seen = set()
        for r in rows:
            key = r.get("key") or (r["session"], r["pane_id"])
            seen.add(key)
            st = self.panes.get(key)
            if st is None:
                st = self.panes[key] = {"status": None, "since": now, "cand": None,
                                        "cand_since": now, "n": 0, "row": r}
            st["row"] = r
            cur = r["status"]
            if cur == st["status"]:
                st["cand"], st["n"] = None, 0
            else:
                if cur != st["cand"]:
                    st["cand"], st["cand_since"], st["n"] = cur, now, 0
                st["n"] += 1
                if st["n"] >= (CONFIRM_POLLS if cur == "blocked" else 1):
                    old, st["status"], st["since"] = st["status"], cur, st["cand_since"]
                    st["cand"], st["n"] = None, 0
                    self._emit(r, old, cur, st["since"])
            # what a reader sees is the live status; `since` belongs to it only
            # once confirmed
            r["since"] = st["since"] if cur == st["status"] else st["cand_since"]
        for key in [k for k in self.panes if k not in seen]:
            st = self.panes.pop(key)
            if st["status"] is not None:
                self._emit(st["row"], st["status"], "gone", now)
        return rows

    def since(self, seq: int) -> list[dict]:
        return [e for e in self.events if e["seq"] > seq]


class Watcher:
    def __init__(self, cfg: dict | None = None):
        self.cfg = (cfg or {}).get("herdr") or {}
        self.enabled = self.cfg.get("enabled", True) is not False
        self.lock = threading.Lock()
        self.tracker = Tracker()
        self._versions: dict[str, str] = {}
        self.state = {"enabled": self.enabled, "installed": False, "running": False,
                      "version": None, "sessions": [], "agents": [], "checked_at": 0}

    def _version(self, binary: str) -> str | None:
        if binary not in self._versions:
            try:
                out = subprocess.run([binary, "--version"], capture_output=True,
                                     timeout=CALL_TIMEOUT, stdin=subprocess.DEVNULL,
                                     **({"creationflags": 0x08000000} if IS_WIN else {}))
                self._versions[binary] = out.stdout.decode("utf-8", "replace").strip().split()[-1]
            except (OSError, subprocess.SubprocessError, IndexError):
                return None
        return self._versions[binary]

    def poll(self, now: float | None = None) -> float:
        """Refresh the cached state once; returns seconds until the next poll."""
        now = time.time() if now is None else now
        binary = find_binary(self.cfg.get("path"))
        if not binary:
            with self.lock:
                self.tracker.observe([], now)
                self.state = {"enabled": True, "installed": False, "running": False,
                              "version": None, "sessions": [], "agents": [], "checked_at": now}
            return POLL_MISSING
        sessions, agents = [], []
        for name, sock in socket_paths(config_dir(self.cfg.get("configDir"))):
            try:
                rows = parse_agents(call(binary, sock, "agent", "list"), name)
            except HerdrError as e:
                if e.code != NOT_RUNNING:   # a dead server is not an error to show
                    sessions.append({"name": name, "ok": False, "error": e.code})
                continue
            sessions.append({"name": name, "ok": True, "agents": len(rows)})
            agents += rows
        running = any(s["ok"] for s in sessions)
        with self.lock:
            self.tracker.observe(agents, now)
            self.state = {"enabled": True, "installed": True, "running": running,
                          "version": self._version(binary), "path": binary,
                          "sessions": sessions, "agents": agents, "checked_at": now}
        return POLL_RUNNING if running else POLL_STOPPED

    def status(self) -> dict:
        with self.lock:
            return dict(self.state, seq=self.tracker.seq)

    def summary(self) -> dict:
        """The few numbers /health carries so a caller can badge a machine
        without asking for every pane."""
        with self.lock:
            s = self.state
            return {"installed": s["installed"], "running": s["running"],
                    "agents": len(s["agents"]),
                    "blocked": sum(1 for a in s["agents"] if a["status"] == "blocked")}

    def screen(self, session: str, pane_id: str, lines: int = 40) -> str:
        """What a pane shows right now: the approval or question an agent is
        blocked on. Visible rows only, so the pane's viewport never moves."""
        binary = find_binary(self.cfg.get("path"))
        if not binary:
            raise HerdrError("not_installed")
        sock = dict(socket_paths(config_dir(self.cfg.get("configDir")))).get(session)
        if sock is None:
            raise HerdrError(NOT_RUNNING)
        lines = max(1, min(int(lines), 200))
        return call_text(binary, sock, "pane", "read", pane_id, "--source", "visible",
                         "--lines", str(lines))

    def events(self, since: int = 0) -> dict:
        with self.lock:
            return {"seq": self.tracker.seq, "events": self.tracker.since(since)}

    def _loop(self):
        while True:
            try:
                wait = self.poll()
            except Exception as e:      # never let the watcher die quietly
                wait = POLL_STOPPED
                try:
                    if sys.stderr:
                        sys.stderr.write(f"[herdr] poll failed: {e!r}\n")
                except Exception:
                    pass
            time.sleep(wait)

    def start(self):
        if self.enabled:
            threading.Thread(target=self._loop, daemon=True, name="herdr").start()
