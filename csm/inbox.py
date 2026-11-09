"""File inbox between the agent and a launcher that owns a session's PTY.

The agent drops small JSON items into <log_dir>/inbox/<token>/; the launcher
(which holds the PTY master) takes them on its 1s tick and types them into
claude. The launcher also writes alive.json each tick so the agent can tell a
live launcher from a stale directory. Stdlib only; shared by both launchers.

Item shapes:  {"type": "text", "text": str}   {"type": "keys", "keys": [str]}
("Pause" among the keys waits PAUSE seconds instead of typing)
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

PASTE_START = "\x1b[200~"
PASTE_END = "\x1b[201~"
CHUNK = 1024
TEXT_PAUSE = 0.5      # between the paste and Enter
KEY_GAP = 0.15
HEARTBEAT_EVERY = 1.0  # refresh alive.json at least this often inside a long pump
PAUSE = 0.6           # the "Pause" key: lets a menu redraw before the next key

KEYS = {
    "Enter": "\r", "Esc": "\x1b", "Up": "\x1b[A", "Down": "\x1b[B",
    "Space": " ", "Tab": "\t",
    **{str(d): str(d) for d in range(1, 10)},
}


def inbox_dir(log_dir: Path, token: str) -> Path:
    return Path(log_dir) / "inbox" / token


def post(dirp: Path, item: dict) -> str:
    dirp = Path(dirp)
    dirp.mkdir(parents=True, exist_ok=True)
    name = f"{time.time_ns():020d}-{secrets.token_hex(3)}.json"
    tmp = dirp / (name + ".tmp")
    tmp.write_text(json.dumps(item), encoding="utf-8")
    os.replace(tmp, dirp / name)
    return name


def take(dirp: Path) -> list[dict]:
    out = []
    try:
        names = sorted(n for n in os.listdir(dirp)
                       if n.endswith(".json") and n != "alive.json")
    except OSError:
        return out
    for n in names:
        f = Path(dirp) / n
        try:
            item = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            item = None
        try:
            f.unlink()
        except OSError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def heartbeat(dirp: Path, launcher_pid: int) -> None:
    dirp = Path(dirp)
    try:
        dirp.mkdir(parents=True, exist_ok=True)
        tmp = dirp / "alive.json.tmp"
        tmp.write_text(json.dumps({"pid": launcher_pid, "ts": time.time()}),
                       encoding="utf-8")
        os.replace(tmp, dirp / "alive.json")
    except OSError:
        pass


def is_alive(dirp: Path, max_age: float = 10.0) -> bool:
    try:
        ts = json.loads((Path(dirp) / "alive.json").read_text(encoding="utf-8"))["ts"]
        return time.time() - float(ts) <= max_age
    except (OSError, ValueError, KeyError, TypeError):
        return False


def steps(item: dict) -> list[tuple[str, float]]:
    """What to write to the PTY for one item: [(text, pause after it)]."""
    if item.get("type") == "text":
        data = PASTE_START + str(item.get("text", "")) + PASTE_END
        out = [(data[i:i + CHUNK], 0.02) for i in range(0, len(data), CHUNK)]
        out[-1] = (out[-1][0], TEXT_PAUSE)
        return out + [("\r", 0.0)]
    if item.get("type") == "keys":
        out = []
        for k in item.get("keys") or []:
            if k == "Pause":             # nothing typed, just wait (kept short:
                out.append(("", PAUSE))  # the launcher loop is blocked meanwhile)
            elif k in KEYS:
                out.append((KEYS[k], KEY_GAP))
        return out
    return []


def pump(dirp: Path, launcher_pid: int, write, sleep=time.sleep, apply: bool = True) -> None:
    """One launcher tick: heartbeat, then (once `apply`) type pending items.
    `write` takes str; the POSIX launcher encodes it to bytes."""
    heartbeat(dirp, launcher_pid)
    if not apply:
        return
    last = time.monotonic()
    for item in take(dirp):
        for text, pause in steps(item):
            if text:
                write(text)
            if pause:
                sleep(pause)
            if time.monotonic() - last >= HEARTBEAT_EVERY:
                # a long plan must not make the launcher look dead (is_alive)
                heartbeat(dirp, launcher_pid)
                last = time.monotonic()


class Pacer:
    """Lets the launcher loop call pump() at most once per `interval` even
    though select() wakes on every chunk of PTY output."""

    def __init__(self, interval: float = 1.0, clock=time.monotonic):
        self.interval, self.clock, self.last = interval, clock, None

    def due(self) -> bool:
        now = self.clock()
        if self.last is not None and now - self.last < self.interval:
            return False
        self.last = now
        return True
