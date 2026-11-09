"""Remote view of this machine's login browser, for logging in from a phone.

Sessions do background browser work in a Chrome with a fixed profile
(~/.claude/bin/login_browser.py, CDP on 127.0.0.1:9555), so a login made there
once sticks. When a site needs that login and the user is away from the PC,
they open the control UI's /rb page on their phone instead: it shows
screenshots of the real tab and sends taps and typing back as input events.
Passwords go phone -> control -> agent -> Chrome only; no model ever sees them.

Stdlib only, like the rest of the agent, so it carries its own tiny
WebSocket client for the DevTools protocol.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

PORT = int(os.environ.get("LOGIN_BROWSER_PORT", "9555"))
CDP = f"http://127.0.0.1:{PORT}"
SCRIPT = Path.home() / ".claude" / "bin" / "login_browser.py"
IDLE_CLOSE = 90          # drop a tab's DevTools link after this long without polling


class _WS:
    """Just enough of a WebSocket client for one DevTools page connection."""

    def __init__(self, url: str, timeout: float = 15):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("devtools closed during handshake")
            head += chunk
        head, self.buf = head.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.split(b"\r\n", 1)[0].decode(errors="replace"))

    def _exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise ConnectionError("devtools connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, op: int, payload: bytes):
        n = len(payload)
        if n < 126:
            hdr = struct.pack("!BB", 0x80 | op, 0x80 | n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x80 | op, 0x80 | 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x80 | op, 0x80 | 127, n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + body)

    def send(self, text: str):
        self._frame(1, text.encode())

    def recv(self) -> str:
        parts = []
        while True:
            b0, b1 = self._exact(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._exact(8))[0]
            mask = self._exact(4) if b1 & 0x80 else None
            data = self._exact(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 8:
                raise ConnectionError("devtools sent close")
            if op == 9:
                self._frame(10, data)
                continue
            if op in (0, 1, 2):
                parts.append(data)
                if b0 & 0x80:
                    return b"".join(parts).decode("utf-8", errors="replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class _Page:
    """One DevTools connection to one tab. Calls are serialized by a lock."""

    def __init__(self, target_id: str, ws_url: str):
        self.id = target_id
        self.ws = _WS(ws_url)
        self.lock = threading.Lock()
        self.n = 0
        self.used = time.time()
        self.view = None      # (w, h, dpr, mobile) currently emulated

    def call(self, method: str, params: dict | None = None, timeout: float = 20) -> dict:
        with self.lock:
            self.used = time.time()
            self.n += 1
            mid = self.n
            self.ws.sock.settimeout(timeout)
            self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(self.ws.recv())
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                    return msg.get("result") or {}

    def close(self):
        self.ws.close()


_pages: dict[str, _Page] = {}
_pages_lock = threading.Lock()


def _http(path: str, method: str = "GET"):
    req = urllib.request.Request(CDP + path, method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read() or b"null")


def _alive() -> bool:
    try:
        _http("/json/version")
        return True
    except Exception:
        return False


def ensure() -> dict:
    """Start the login browser if it is not running."""
    if _alive():
        return {"ok": True}
    if not SCRIPT.is_file():
        return {"error": f"{SCRIPT} 이 없습니다 (로그인 브라우저 미설치)"}
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, timeout=60,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    if r.returncode != 0 or not _alive():
        return {"error": (r.stderr or r.stdout or "login browser failed to start").strip()[-400:]}
    return {"ok": True}


def tabs() -> dict:
    e = ensure()
    if e.get("error"):
        return e
    out = [{"id": t["id"], "url": t.get("url", ""), "title": t.get("title", "")}
           for t in _http("/json/list") if t.get("type") == "page"]
    return {"tabs": out}


def open_tab(url: str) -> dict:
    e = ensure()
    if e.get("error"):
        return e
    from urllib.parse import quote
    t = _http("/json/new?" + quote(url or "about:blank", safe=":/?&=%#"), method="PUT")
    return {"id": t["id"], "url": t.get("url", ""), "title": t.get("title", "")}


def close_tab(target: str) -> dict:
    _drop(target)
    try:
        with urllib.request.urlopen(CDP + "/json/close/" + target, timeout=5):
            pass
    except Exception as e:
        return {"error": str(e)}
    return {"ok": True}


def _drop(target: str):
    with _pages_lock:
        p = _pages.pop(target, None)
    if p:
        p.close()


def _page(target: str) -> _Page:
    with _pages_lock:
        p = _pages.get(target)
        if p:
            return p
    e = ensure()
    if e.get("error"):
        raise RuntimeError(e["error"])
    for t in _http("/json/list"):
        if t.get("id") == target and t.get("webSocketDebuggerUrl"):
            p = _Page(target, t["webSocketDebuggerUrl"])
            break
    else:
        raise LookupError("tab not found")
    with _pages_lock:
        old = _pages.get(target)
        if old:
            p.close()
            return old
        _pages[target] = p
    _start_reaper()
    return p


def _with_page(target: str, fn):
    """Run fn(page); on a dead connection reconnect once."""
    try:
        return fn(_page(target))
    except (ConnectionError, OSError):
        _drop(target)
        return fn(_page(target))


_reaper = None


def _start_reaper():
    global _reaper
    if _reaper and _reaper.is_alive():
        return

    def loop():
        while True:
            time.sleep(15)
            now = time.time()
            with _pages_lock:
                stale = [k for k, p in _pages.items() if now - p.used > IDLE_CLOSE]
            # Closing the DevTools link also drops the phone-sized viewport,
            # so the tab is back to normal for the sessions that use it.
            for k in stale:
                _drop(k)

    _reaper = threading.Thread(target=loop, daemon=True, name="rb-reaper")
    _reaper.start()


def frame(target: str, w: int, h: int, dpr: float, last: str, wait: float = 8) -> dict:
    """A JPEG of the tab sized to the phone's viewport. If it looks the same as
    the one the phone already has (`last` hash), keep checking for up to `wait`
    seconds so the phone can poll without hammering."""
    w, h = max(200, min(w, 1600)), max(200, min(h, 2400))
    dpr = max(1.0, min(dpr, 2.0))

    def shot(p: _Page):
        view = (w, h, dpr)
        if p.view != view:
            p.call("Emulation.setDeviceMetricsOverride",
                   {"width": w, "height": h, "deviceScaleFactor": dpr, "mobile": w < 800})
            p.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
            p.view = view
        r = p.call("Page.captureScreenshot", {"format": "jpeg", "quality": 60})
        return r["data"]

    deadline = time.time() + wait
    while True:
        data = _with_page(target, shot)
        digest = hashlib.md5(data.encode()).hexdigest()[:16]
        if digest != last or time.time() >= deadline:
            break
        time.sleep(0.35)
    info = {}
    try:
        for t in _http("/json/list"):
            if t.get("id") == target:
                info = {"url": t.get("url", ""), "title": t.get("title", "")}
    except Exception:
        pass
    same = digest == last
    return {"hash": digest, "same": same, "jpeg": None if same else data, "w": w, "h": h, **info}


_KEYS = {
    "Enter": (13, "\r"), "Backspace": (8, ""), "Tab": (9, ""), "Escape": (27, ""),
    "ArrowLeft": (37, ""), "ArrowUp": (38, ""), "ArrowRight": (39, ""), "ArrowDown": (40, ""),
    "Delete": (46, ""),
}


def act(target: str, body: dict) -> dict:
    """Input from the phone, in CSS pixels of the emulated viewport."""
    kind = body.get("type")

    def run(p: _Page):
        if kind == "tap":
            x, y = float(body["x"]), float(body["y"])
            p.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            for t in ("mousePressed", "mouseReleased"):
                p.call("Input.dispatchMouseEvent",
                       {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1})
        elif kind == "scroll":
            p.call("Input.dispatchMouseEvent",
                   {"type": "mouseWheel", "x": float(body.get("x", 10)), "y": float(body.get("y", 10)),
                    "deltaX": float(body.get("dx", 0)), "deltaY": float(body.get("dy", 0))})
        elif kind == "text":
            p.call("Input.insertText", {"text": str(body.get("text", ""))})
        elif kind == "key":
            key = body.get("key", "")
            if key not in _KEYS:
                raise ValueError(f"unknown key {key}")
            vk, text = _KEYS[key]
            down = {"type": "keyDown", "key": key, "code": key, "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk}
            if text:
                down["text"] = text
            p.call("Input.dispatchKeyEvent", down)
            p.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": key,
                                              "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})
        elif kind == "navigate":
            url = str(body.get("url", "")).strip()
            if url and "://" not in url:
                url = "https://" + url
            p.call("Page.navigate", {"url": url})
        elif kind in ("back", "forward"):
            h = p.call("Page.getNavigationHistory")
            i = h["currentIndex"] + (-1 if kind == "back" else 1)
            if 0 <= i < len(h["entries"]):
                p.call("Page.navigateToHistoryEntry", {"entryId": h["entries"][i]["id"]})
        elif kind == "reload":
            p.call("Page.reload")
        else:
            raise ValueError(f"unknown action {kind}")
        return {"ok": True}

    try:
        return _with_page(target, run)
    except (LookupError, ValueError, RuntimeError, KeyError) as e:
        return {"error": str(e)}


def release(target: str) -> dict:
    """Phone left: give the tab its normal viewport back right away."""
    _drop(target)
    return {"ok": True}
