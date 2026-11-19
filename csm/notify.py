"""Tell the user's phone when an agent on any machine is waiting for them.

The control plane reads each machine agent's /waits feed and, for every
session or herdr pane that became blocked (a permission prompt, a question,
a dialog), sends one ntfy notification. It stays quiet for:
  - a session connected to Remote Control: the Claude app notifies for it;
  - a machine the user is sitting at (recent keyboard/mouse input there);
  - whatever was already blocked when the control plane or the agent started,
    so a restart does not replay old prompts;
  - the same pane or session again within COOLDOWN seconds.

Config (csm.config.json on the control machine):
  "notify": {
    "ntfy": {"url": "http://host:2586", "topic": "csm-...", "token": "..."},
    "clickUrl": "http://host:8765/",     tapped notification opens this
    "quietIfActiveSeconds": 60           0 = notify even at the machine
  }
Notifications carry the machine, the agent, where it runs and what kind of
prompt it is, never transcript text.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request

POLL = 10
COOLDOWN = 60   # a screen-read status can flicker; one notice per pane a minute
KIND = {"permission prompt": "승인 요청", "input needed": "질문", "dialog open": "대화상자"}


def message(machine: str, e: dict) -> dict:
    agent = e.get("agent") or "agent"
    where = (e.get("cwd") or "").rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1] or e.get("cwd") or ""
    if e.get("source") == "herdr":
        what = "응답 대기"
        detail = f"herdr {e.get('herdr_session') + ' ' if e.get('herdr_session') else ''}{e.get('pane_id')}"
        if e.get("name"):
            detail += f" ({e['name']})"
    else:
        what = KIND.get(e.get("waiting_for") or "", "응답 대기")
        detail = (e.get("session_id") or "")[:8]
    return {"title": f"{machine} · {agent} {what}",
            "message": f"{where} · {detail}" if where else detail}


def send_ntfy(conf: dict, msg: dict, click: str | None = None, timeout: float = 10) -> None:
    body = {"topic": conf["topic"], "title": msg["title"], "message": msg["message"],
            "tags": ["warning"], "priority": 4}
    if click:
        body["click"] = click
    req = urllib.request.Request(conf["url"].rstrip("/") + "/", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    if conf.get("token"):
        req.add_header("Authorization", f"Bearer {conf['token']}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        r.read()


class Notifier:
    """`machines()` -> [{id, name}] that have an agent; `fetch(mid, since)` ->
    that agent's /waits feed; `idle(mid)` -> seconds since input there or
    None; `send(msg, click)` delivers one notification."""

    def __init__(self, conf: dict, machines, fetch, idle, send):
        self.conf = conf
        self.machines, self.fetch, self.idle, self.send = machines, fetch, idle, send
        self.cursor: dict[str, tuple[str, int]] = {}   # machine id -> (boot, seq)
        self.sent: list[dict] = []                     # last few, for debugging
        self.last: dict[str, float] = {}               # event key -> when notified

    def _quiet(self, mid: str) -> bool:
        limit = self.conf.get("quietIfActiveSeconds", 60)
        if not limit:
            return False
        try:
            s = self.idle(mid)
        except Exception:
            return False
        return s is not None and s < limit

    def tick(self) -> int:
        n = 0
        for m in self.machines():
            mid = m["id"]
            boot, seq = self.cursor.get(mid, (None, 0))
            try:
                feed = self.fetch(mid, seq)
            except Exception:
                continue          # offline or an agent without /waits
            if feed.get("boot") != boot:
                # first contact, or the agent restarted: start from now
                self.cursor[mid] = (feed.get("boot"), feed.get("seq", 0))
                continue
            self.cursor[mid] = (boot, feed.get("seq", seq))
            now = time.time()
            todo = [e for e in feed.get("events") or []
                    if e.get("to") == "blocked" and not e.get("bridged") and not e.get("baseline")
                    and now - self.last.get(f"{mid}/{e.get('key')}", 0) >= COOLDOWN]
            if not todo or self._quiet(mid):
                continue
            for e in todo:
                msg = message(m.get("name") or mid, e)
                try:
                    self.send(msg, self.conf.get("clickUrl"))
                except Exception as ex:
                    _log(f"send failed: {ex!r}")
                    continue
                n += 1
                self.last[f"{mid}/{e.get('key')}"] = now
                self.sent = (self.sent + [dict(msg, at=time.time(), machine=mid)])[-20:]
        return n

    def run(self):
        while True:
            try:
                self.tick()
            except Exception as e:
                _log(f"tick failed: {e!r}")
            time.sleep(POLL)

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="notify").start()


def _log(s: str):
    try:
        if sys.stderr:
            sys.stderr.write(f"[notify] {s}\n")
    except Exception:
        pass
