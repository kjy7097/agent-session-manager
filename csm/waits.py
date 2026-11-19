"""What on this machine is waiting for the user.

Two sources, one feed of status changes for the control plane to notify on:
  - a herdr pane whose agent is blocked on an approval or a question
    (herdr reads it off the screen, so it covers any agent and the
    folder-trust prompt a Claude session shows before it exists);
  - a Claude session outside herdr whose pid file says it is waiting on a
    permission prompt, a question menu or a dialog.

A Claude session in a herdr pane shows up in both; it is reported once, as
the pane. A session connected to Remote Control is marked `bridged`: the
Claude app already tells the user about it.
"""

from __future__ import annotations

import secrets
import sys
import threading
import time
from pathlib import Path

from . import common
from .herdr import CONFIRM_POLLS, Tracker

POLL = 5
BOOT = secrets.token_hex(4)   # a new value tells the caller this agent restarted


def rows(herdr_agents: list[dict], live: list[dict]) -> list[dict]:
    bridged = {x["session_id"] for x in live if x.get("session_id") and x.get("bridge_session_id")}
    in_herdr = set()
    out = []
    for a in herdr_agents:
        sid = a.get("session_id")
        if sid:
            in_herdr.add(sid)
        out.append({"key": f"herdr:{a['session']}:{a['pane_id']}", "source": "herdr",
                    "status": "blocked" if a["status"] == "blocked" else a["status"],
                    "agent": a.get("agent") or "", "name": a.get("name") or "",
                    "cwd": a.get("cwd") or "", "session_id": sid,
                    "herdr_session": a["session"], "pane_id": a["pane_id"],
                    "bridged": sid in bridged})
    for x in live:
        sid = x.get("session_id")
        if not sid or sid in in_herdr:
            continue
        st = x.get("status") or "unknown"
        out.append({"key": f"claude:{sid}", "source": "claude",
                    "status": "blocked" if st in common.PROMPT_STATUSES else st,
                    "agent": "claude", "name": "", "cwd": x.get("cwd") or "",
                    "session_id": sid, "waiting_for": x.get("waiting_for"),
                    "bridged": bool(x.get("bridge_session_id"))})
    return out


class Waits:
    """Events made while the agent is still taking stock (until herdr has
    answered once and a blocked status could have been confirmed) describe
    prompts that were open before this agent started. They are marked
    `baseline`, so a restart does not notify about them again."""

    def __init__(self, herdr_watcher):
        self.herdr = herdr_watcher
        self.tracker = Tracker()
        self.lock = threading.Lock()
        self.current: list[dict] = []
        self.ready_polls = 0

    def poll(self, now: float | None = None):
        now = time.time() if now is None else now
        st = self.herdr.status()
        cur = rows(st["agents"], common.live_sessions())
        with self.lock:
            first = self.tracker.seq
            self.tracker.observe(cur, now)
            if self.ready_polls < CONFIRM_POLLS:
                for e in self.tracker.events:
                    if e["seq"] > first:
                        e["baseline"] = True
                if st.get("checked_at") or not st.get("enabled", True):
                    self.ready_polls += 1
            self.current = cur

    def feed(self, since: int = 0) -> dict:
        """Status changes after `since`, and what is blocked right now."""
        with self.lock:
            return {"boot": BOOT, "seq": self.tracker.seq, "events": self.tracker.since(since),
                    "blocked": [r for r in self.current if r["status"] == "blocked"]}

    def _loop(self):
        while True:
            try:
                self.poll()
            except Exception as e:
                try:
                    if sys.stderr:
                        sys.stderr.write(f"[waits] poll failed: {e!r}\n")
                except Exception:
                    pass
            time.sleep(POLL)

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="waits").start()


def place(cwd: str) -> str:
    return Path(cwd).name or cwd
