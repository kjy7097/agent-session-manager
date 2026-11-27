"""Control plane — registry + UI host + authenticated proxy to agents.

The browser talks only to this server (no secret in the browser). It serves the
static UI, exposes the machine registry, and proxies /api/m/<machine_id>/<path>
to that machine's agent, attaching the shared bearer secret. In Phase 1 the
only machine is the local agent; Phase 2 adds tailnet peers to the registry.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import __version__, notify, updater
from .config import load_config

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# PowerShell run (elevated) on a new Windows machine to authorize this mac + prep.
_ENROLL_PS1 = r"""# CSM enroll — run in an ELEVATED PowerShell on the NEW machine
$ErrorActionPreference='Continue'
$key='__PUBKEY__'
Write-Host '== OpenSSH Server =='
Get-WindowsCapability -Online -Name OpenSSH.Server* 2>$null | Where-Object State -ne Installed | ForEach-Object { Add-WindowsCapability -Online -Name $_.Name | Out-Null }
Set-Service sshd -StartupType Automatic -EA SilentlyContinue; Start-Service sshd -EA SilentlyContinue
Write-Host '== authorize mac key =='
$f="$env:ProgramData\ssh\administrators_authorized_keys"
if(!(Test-Path $f)){ New-Item -ItemType File -Force -Path $f | Out-Null }
if(-not (Select-String -Path $f -SimpleMatch $key -Quiet)){ Add-Content -Path $f -Value $key -Encoding ascii }
icacls $f /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F" | Out-Null
Write-Host '== python check =='
$py=(Get-Command python.exe -All -EA SilentlyContinue | Where-Object { $_.Source -notlike '*WindowsApps*' } | Select-Object -First 1).Source
if($py){ Write-Host "python OK: $py" } else { Write-Host 'WARNING: real Python not found — install from https://python.org first' }
$ip=(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue | Where-Object { $_.IPAddress -like '100.*' } | Select-Object -First 1).IPAddress
Write-Host ''
Write-Host "DONE  tailnetIP=$ip  hostname=$env:COMPUTERNAME"
Write-Host 'Now register this machine in the web UI (Add machine).'
"""

# Bash run on a new LINUX machine (sudo prompts) to authorize this host + prep.
_ENROLL_SH = r"""# CSM enroll — run on the NEW Linux machine (sudo will prompt)
key='__PUBKEY__'
echo '== OpenSSH server =='
if command -v apt-get >/dev/null 2>&1; then sudo apt-get update -qq && sudo apt-get install -y openssh-server >/dev/null
elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y openssh-server >/dev/null
elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm openssh >/dev/null; fi
sudo systemctl enable --now ssh 2>/dev/null || sudo systemctl enable --now sshd 2>/dev/null || true
echo '== authorize control host key =='
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
grep -qF "$key" "$HOME/.ssh/authorized_keys" 2>/dev/null || echo "$key" >> "$HOME/.ssh/authorized_keys"
chmod 600 "$HOME/.ssh/authorized_keys"
echo '== python check =='
command -v python3 >/dev/null 2>&1 && echo "python3 OK: $(command -v python3)" || echo 'WARNING: python3 missing — apt/dnf install python3'
ip=$(ip -4 addr 2>/dev/null | grep -oE '100\.[0-9.]+' | head -1)
echo ''
echo "DONE  tailnetIP=${ip:-?}  hostname=$(hostname)  user=$USER"
echo 'Now register this machine in the web UI (Add machine) — deploy auto-detects Linux.'
"""


def build_registry(cfg: dict) -> list[dict]:
    """Registry from config: the local machine (control host) + each entry in
    config['machines'] (registered by host + SSH user, reached via a local SSH
    tunnel on its localPort). No dependency on Tailscale — host can be any IP or
    hostname the control machine can SSH to."""
    agent_port = cfg["agent"]["port"]
    self_name = cfg.get("selfName") or socket.gethostname().split(".")[0]
    import getpass
    ctl_host = (cfg.get("control") or {}).get("host") or ""
    self_ssh_host = ctl_host if ctl_host and ctl_host not in ("127.0.0.1", "0.0.0.0", "localhost") else ""
    machines = [{
        "id": cfg.get("selfId", "local"), "name": self_name, "os": "macos",
        "host": "localhost", "online": True, "is_self": True, "agentReady": True,
        "sshUser": cfg.get("selfSshUser") or getpass.getuser(),
        "sshHost": self_ssh_host, "sshPort": 22,
        "baseUrl": f"http://127.0.0.1:{agent_port}",
    }]
    for m in cfg.get("machines", []):
        if not m.get("id") or not m.get("localPort"):
            continue
        machines.append({
            "id": m["id"], "name": m.get("name", m["id"]), "os": m.get("os", "linux"),
            "host": m.get("host"), "online": True, "is_self": False, "agentReady": True,
            "sshUser": m.get("sshUser") or "", "sshPort": int(m.get("sshPort") or 22),
            "baseUrl": f"http://127.0.0.1:{m['localPort']}",
        })
    return machines


# ---- moving a session between machines ----------------------------------
# token -> {state: running|done|failed, stage, bytes, total, cwd, error}
_moves: dict = {}
_usage_cache: dict = {}   # /api/usage, 30 s
_MOVE_MSG = {
    "live": "실행 중인 세션입니다. 먼저 종료하세요",
    "not found": "세션을 찾을 수 없습니다",
}


class _Counted:
    """File wrapper that tells the job how much has gone over the wire."""

    def __init__(self, fh, job):
        self.fh, self.job = fh, job

    def read(self, n=-1):
        b = self.fh.read(n)
        self.job["bytes"] += len(b)
        return b


def _agent_call(registry, mid, method, path, data=None, headers=None, timeout=60):
    m = registry["by_id"].get(mid)
    if not m or not m.get("baseUrl"):
        raise RuntimeError(f"unknown machine {mid}")
    secret = registry["cfg"]["secret"]
    for mm in registry["cfg"].get("machines", []):
        if mm.get("id") == mid and mm.get("secret"):
            secret = mm["secret"]
    req = urllib.request.Request(m["baseUrl"].rstrip("/") + "/" + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {secret}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        return e      # agents answer errors as JSON; the caller reads it


def _agent_json(registry, mid, method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"Content-Type": "application/json"} if data is not None else None
    with _agent_call(registry, mid, method, path, data, hdr, timeout) as r:
        return json.loads(r.read() or b"{}")


def _move_job(job, registry, src, dst, sid, cwd):
    from urllib.parse import quote
    tmp = Path.home() / ".csm-run" / f"move-{sid}.tar.gz"

    def fail(msg):
        job.update(state="failed", error=_MOVE_MSG.get(msg, msg))

    try:
        job["stage"] = "check"
        si = _agent_json(registry, src, "GET", f"session/info?sessionId={sid}")
        if si.get("error") or not si.get("found"):
            return fail(si.get("error") or "not found")
        if si.get("live") and src == dst:
            return fail("live")
        ti = _agent_json(registry, dst, "GET", f"session/info?sessionId={sid}&cwd={quote(cwd)}")
        if not ti.get("dir_ok"):
            return fail(f"대상 폴더가 없습니다: {cwd}")
        if ti.get("live"):
            return fail("대상 머신에서 같은 세션이 실행 중입니다")
        job["total"] = si.get("size") or 0
        if src == dst:
            job["stage"] = "relocate"
            r = _agent_json(registry, dst, "POST", "session/relocate",
                            {"sessionId": sid, "cwd": cwd}, timeout=900)
            if r.get("error"):
                return fail(r["error"])
            return job.update(state="done", cwd=r["cwd"])
        job["stage"] = "pack"   # the source packs it before the first byte comes back
        with _agent_call(registry, src, "GET", f"session/export?sessionId={sid}", timeout=900) as r:
            if r.getcode() != 200:
                return fail(json.loads(r.read() or b"{}").get("error") or f"HTTP {r.status}")
            job["stage"], job["bytes"] = "download", 0
            job["total"] = int(r.headers.get("Content-Length") or 0)
            with tmp.open("wb") as fh:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    fh.write(b)
                    job["bytes"] += len(b)
        job["stage"], job["bytes"] = "upload", 0
        q = (f"sessionId={sid}&cwd={quote(cwd)}&srcCwd={quote(si.get('cwd') or '')}"
             f"&name={quote(si.get('name') or '')}")
        with tmp.open("rb") as fh:
            with _agent_call(registry, dst, "POST", f"session/import?{q}", _Counted(fh, job),
                             {"Content-Type": "application/gzip",
                              "Content-Length": str(tmp.stat().st_size)}, timeout=900) as r:
                res = json.loads(r.read() or b"{}")
        if res.get("error"):
            return fail(res["error"])
        # a copy: the session stays on the source machine as well
        job.update(state="done", cwd=res["cwd"])
    except Exception as e:
        fail(f"{type(e).__name__}: {e}")
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


def static_file(name: str) -> Path | None:
    """A file of the web UI by its path under web/, or None: only the kinds
    the UI is made of, and nothing outside that folder."""
    try:
        f = (WEB_DIR / name).resolve()
        f.relative_to(WEB_DIR.resolve())
    except (OSError, ValueError):
        return None
    return f if f.suffix in STATIC_TYPES and f.is_file() else None


def _make_handler(cfg: dict):
    registry = {"by_id": {}, "cfg": cfg}

    def refresh():
        c = load_config()  # re-read so newly deployed agents appear w/o a restart
        registry["cfg"] = c
        machines = build_registry(c)
        registry["by_id"] = {m["id"]: m for m in machines}
        return machines

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            try:
                if sys.stderr:
                    sys.stderr.write("control %s - %s\n" % (self.address_string(), fmt % args))
            except Exception:
                pass

        # ---- static + api routing --------------------------------------
        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._serve_static("index.html")
            if u.path == "/rb":
                return self._serve_static("rb.html")
            # The rebuilt UI is tried at /next while the single-file one stays
            # the default; once they trade places the old one answers /classic.
            if u.path == "/next":
                return self._serve_static("next.html" if static_file("next.html") else "index.html")
            if u.path == "/classic":
                return self._serve_static("classic.html" if static_file("classic.html") else "index.html")
            if u.path.startswith("/static/"):
                return self._serve_static(u.path[len("/static/"):])
            if u.path == "/api/machines":
                return self._json({"machines": refresh()})
            if u.path == "/enroll":
                return self._enroll()
            if u.path == "/api/manager":
                return self._manager()
            if u.path == "/api/prefs":
                return self._json({"ui": load_config().get("ui") or {}})
            if u.path == "/api/move":
                from urllib.parse import parse_qs
                tok = parse_qs(u.query).get("token", [""])[0]
                job = _moves.get(tok)
                return self._json(job if job else {"error": "unknown move"}, 200 if job else 404)
            if u.path == "/api/updates":
                return self._json({"machines": updater.status})
            if u.path == "/api/presence":
                return self._json(self._presence())
            if u.path == "/api/usage":
                return self._json(self._usage())
            if u.path.startswith("/api/m/"):
                return self._proxy("GET")
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            p = urlparse(self.path).path
            if p == "/api/prefs":
                b = self._read_body() or {}
                cfg = load_config()
                ui = cfg.setdefault("ui", {})
                if b.get("lang") in ("ko", "en"):
                    ui["lang"] = b["lang"]
                if "defaultModel" in b:
                    ui["defaultModel"] = str(b["defaultModel"] or "")[:40]
                if "showCodex" in b:
                    ui["showCodex"] = bool(b["showCodex"])
                if "defaultEffort" in b:
                    v = str(b["defaultEffort"] or "")
                    if v in ("", "low", "medium", "high", "xhigh", "max"):
                        ui["defaultEffort"] = v
                self._save_cfg(cfg)
                return self._json({"ok": True, "ui": ui})
            if p == "/api/terminal":
                return self._terminal()
            if p == "/api/move":
                return self._move()
            if p == "/api/deploy":
                return self._deploy()
            if p == "/api/machines/add":
                return self._m_add()
            if p == "/api/machines/rename":
                return self._m_rename()
            if p == "/api/machines/remove":
                return self._m_remove()
            if p.startswith("/api/m/"):
                return self._proxy("POST")
            return self._json({"error": "not found"}, 404)

        def _usage(self):
            """Plan usage per Claude account across every machine. The same login on
            several machines shares one quota, so rows are merged by (email,
            organization) and the freshest readable value wins. Cached 30 seconds:
            the Now page asks on every redraw."""
            from concurrent.futures import ThreadPoolExecutor
            now = time.time()
            if now - _usage_cache.get("at", 0) < 30 and "data" in _usage_cache:
                return _usage_cache["data"]
            machines = [m for m in refresh() if m.get("baseUrl") and m.get("online")]

            def one(m):
                try:
                    return m, _agent_json(registry, m["id"], "GET", "usage", timeout=20).get("accounts") or []
                except Exception:
                    return m, []

            with ThreadPoolExecutor(max(1, len(machines))) as ex:
                got = list(ex.map(one, machines))
            merged = {}
            for m, rows in got:
                for r in rows:
                    key = (r.get("email"), r.get("orgUuid") or r.get("orgName"))
                    cur = merged.setdefault(key, {"email": r.get("email"), "orgName": r.get("orgName"),
                                                  "orgUuid": r.get("orgUuid"), "usage": None, "machines": []})
                    cur["machines"].append({"id": m["id"], "name": m.get("name") or m["id"], "account": r.get("name") or ""})
                    u = r.get("usage") or {}
                    best = cur["usage"] or {}
                    if (u.get("ok"), u.get("ts", 0)) > (best.get("ok", False), best.get("ts", 0)):
                        cur["usage"] = u
            data = {"accounts": sorted(merged.values(), key=lambda a: (a.get("orgName") or "", a.get("email") or "")),
                    "at": int(now)}
            _usage_cache.update(at=now, data=data)
            return data

        def _presence(self):
            """Which machine the user is sitting at: the one with the most recent
            keyboard/mouse input. Sessions on any machine use this to open browser
            tabs where the user is, not where the session runs."""
            from concurrent.futures import ThreadPoolExecutor
            machines = [m for m in refresh() if m.get("baseUrl")]

            def idle(m):
                try:
                    return _agent_json(registry, m["id"], "GET", "idle", timeout=6).get("idleSeconds")
                except Exception:
                    return None

            with ThreadPoolExecutor(max(1, len(machines))) as ex:
                idles = list(ex.map(idle, machines))
            rows = sorted(({"id": m["id"], "name": m.get("name") or m["id"], "idleSeconds": s}
                           for m, s in zip(machines, idles)),
                          key=lambda r: (r["idleSeconds"] is None, r["idleSeconds"] or 0))
            here = rows[0] if rows and rows[0]["idleSeconds"] is not None else None
            # Claude in Chrome extension device per machine, set in csm.config.json
            devices = load_config().get("chromeDevices") or {}
            return {"machine": here and here["id"],
                    "idleSeconds": here and here["idleSeconds"],
                    "chromeDevice": here and devices.get(here["id"]),
                    "machines": rows}

        def _read_body(self):
            n = int(self.headers.get("Content-Length", 0) or 0)
            try:
                return json.loads(self.rfile.read(n) or b"{}") if n else {}
            except json.JSONDecodeError:
                return None

        def _save_cfg(self, cfg):
            from .config import config_path
            config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            registry["cfg"] = cfg

        def _ssh_cmd(self, target, run, cwd):
            """Build an ssh -t command from the client machine to `target`."""
            cfgm = next((x for x in registry["cfg"].get("machines", []) if x.get("id") == target["id"]), {})
            user, host = cfgm.get("sshUser") or "", target.get("host") or ""
            port = int(cfgm.get("sshPort") or 22)
            pflag = f" -p {port}" if port != 22 else ""
            if not user or not host:
                return None
            bq = "\\\""
            if target.get("os") == "windows":
                return f'ssh -t{pflag} {user}@{host} "cd /d {bq}{cwd}{bq} && {run}"'
            return f"ssh -tt{pflag} {user}@{host} 'bash -lc \"cd {bq}{cwd}{bq} && exec {run}\"'"

        def _client_machine(self, machines):
            """Which registered machine is the browser on? Match the HTTP client
            IP against each machine's tailnet host; fall back to the control mac."""
            ip = self.client_address[0]
            for m in machines:
                if not m.get("is_self") and m.get("host") == ip:
                    return m
            return next((m for m in machines if m.get("is_self")), None)

        def _terminal(self):
            """Open a codex terminal on the PC the browser is actually on.

            The control host identifies the client machine by its tailnet IP. If
            that's the mac, it opens Terminal.app here; if it's a remote PC, it
            asks that PC's agent to open a window on its own desktop. The codex
            command runs locally when the session lives on the client machine,
            otherwise via ssh -t to the target."""
            b = self._read_body() or {}
            mid = b.get("mid") or ""
            cwd = (b.get("cwd") or "").strip()
            sid = (b.get("sessionId") or "").strip()
            model = (b.get("model") or "").strip()
            machines = refresh()
            target = registry["by_id"].get(mid)
            if not target or not cwd:
                return self._json({"error": "mid/cwd required"}, 400)
            run = f"codex resume {sid}" if sid else "codex"
            if model:
                run += f" -m {model}"

            client = self._client_machine(machines)
            on_client = client and client["id"] == target["id"]
            if on_client:
                cmd = f'cd "{cwd}" && {run}'      # session lives on the client PC
            else:
                cmd = self._ssh_cmd(target, run, cwd)   # client ssh's into the target
                if not cmd:
                    return self._json({"error": "target machine has no ssh info"}, 400)

            # Open the window on the client PC: the mac opens it directly,
            # a remote client PC opens it via its own agent.
            if client and client.get("is_self"):
                try:
                    import tempfile
                    f = tempfile.NamedTemporaryFile("w", suffix=".command", prefix="csm-codex-",
                                                    delete=False, encoding="utf-8")
                    f.write('#!/bin/zsh -l\nexport PATH="$HOME/.local/bin:$PATH"\nclear\n' + cmd + "\n")
                    f.close()
                    import os as _os
                    _os.chmod(f.name, 0o755)
                    subprocess.run(["open", "-a", "Terminal", f.name], capture_output=True, timeout=10)
                except Exception as e:
                    return self._json({"ok": False, "error": str(e), "cmd": cmd})
                return self._json({"ok": True, "where": client["name"], "cmd": cmd})

            # remote client PC → ask its agent to open a window
            secret = registry["cfg"]["secret"]
            for mm in registry["cfg"].get("machines", []):
                if mm.get("id") == client["id"] and mm.get("secret"):
                    secret = mm["secret"]
                    break
            try:
                req = urllib.request.Request(
                    client["baseUrl"].rstrip("/") + "/termopen",
                    data=json.dumps({"cmd": cmd}).encode(), method="POST")
                req.add_header("Authorization", f"Bearer {secret}")
                req.add_header("Content-Type", "application/json")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    r = json.loads(resp.read() or b"{}")
                r.setdefault("where", client["name"])
                r.setdefault("cmd", cmd)
                return self._json(r)
            except Exception as e:
                return self._json({"ok": False, "error": str(e), "cmd": cmd})

        def _move(self):
            import secrets as _secrets
            import threading
            b = self._read_body() or {}
            src, dst = b.get("from") or "", b.get("to") or ""
            sid, cwd = (b.get("sessionId") or "").strip(), (b.get("cwd") or "").strip()
            refresh()
            if src not in registry["by_id"] or dst not in registry["by_id"] or not sid or not cwd:
                return self._json({"error": "from/to/sessionId/cwd required"}, 400)
            if any(j["sessionId"] == sid and j["state"] == "running" for j in _moves.values()):
                return self._json({"error": "이 세션은 이미 옮기는 중입니다"}, 409)
            tok = _secrets.token_hex(8)
            _moves[tok] = {"state": "running", "stage": "start", "bytes": 0, "total": 0,
                           "sessionId": sid, "from": src, "to": dst, "cwd": cwd, "error": ""}
            threading.Thread(target=_move_job, args=(_moves[tok], registry, src, dst, sid, cwd),
                             daemon=True).start()
            return self._json({"ok": True, "token": tok})

        def _m_add(self):
            import re as _re
            import secrets as _secrets
            b = self._read_body() or {}
            host, user = (b.get("host") or "").strip(), (b.get("sshUser") or "").strip()
            name = (b.get("name") or host).strip()
            if not host or not user:
                return self._json({"error": "host + sshUser required"}, 400)
            cfg = load_config()
            machines = cfg.setdefault("machines", [])
            base = _re.sub(r"[^a-z0-9-]+", "-", (b.get("id") or name or host).lower()).strip("-") or "machine"
            mid, i = base, 2
            taken = {m["id"] for m in machines} | {cfg.get("selfId", "local")}
            while mid in taken:
                mid, i = f"{base}-{i}", i + 1
            used = {m.get("localPort") for m in machines}
            port = next(p for p in range(9101, 9200) if p not in used)
            machines.append({"id": mid, "name": name, "host": host, "sshUser": user,
                             "sshPort": int(b.get("sshPort") or 22), "os": b.get("os", "windows"),
                             "agentPort": 8766, "localPort": port, "secret": _secrets.token_hex(32)})
            self._save_cfg(cfg)
            log = Path.home() / ".csm-run" / f"deploy-{mid}.log"
            script = Path(__file__).resolve().parent.parent / "scripts" / "deploy_agent.py"
            subprocess.Popen([sys.executable, str(script), mid, host, user, "",
                              str(int(b.get("sshPort") or 22))],
                             stdout=open(log, "wb"), stderr=subprocess.STDOUT,
                             start_new_session=True, close_fds=True)
            refresh()
            return self._json({"ok": True, "id": mid, "deploying": True, "log": str(log)})

        def _m_rename(self):
            b = self._read_body() or {}
            mid, name = b.get("id"), (b.get("name") or "").strip()
            if not mid or not name:
                return self._json({"error": "id + name required"}, 400)
            cfg = load_config()
            if mid == cfg.get("selfId", "local"):
                cfg["selfName"] = name
            else:
                for m in cfg.get("machines", []):
                    if m.get("id") == mid:
                        m["name"] = name
                        break
                else:
                    return self._json({"error": "unknown machine"}, 404)
            self._save_cfg(cfg)
            refresh()
            return self._json({"ok": True})

        def _m_remove(self):
            b = self._read_body() or {}
            mid = b.get("id")
            cfg = load_config()
            cfg["machines"] = [m for m in cfg.get("machines", []) if m.get("id") != mid]
            self._save_cfg(cfg)
            import os as _os
            subprocess.run(["launchctl", "kickstart", "-k", f"gui/{_os.getuid()}/com.csm.tunnels"],
                           capture_output=True)
            refresh()
            return self._json({"ok": True})

        def _manager(self):
            # open/continue (or, with ?fresh=1, reset) the persistent orchestration
            # manager on the control host
            cfg = load_config()
            import os as _os
            from urllib.parse import parse_qs
            qs = parse_qs(urlparse(self.path).query)
            fresh = qs.get("fresh", ["0"])[0] in ("1", "true")
            delete = qs.get("delete", ["0"])[0] in ("1", "true")
            mdir = _os.path.expanduser("~/.csm-manager")
            target = f"http://127.0.0.1:{cfg['agent']['port']}/manager"
            body = json.dumps({"cwd": mdir, "fresh": fresh, "delete": delete}).encode()
            req = urllib.request.Request(target, data=body, method="POST")
            req.add_header("Authorization", f"Bearer {cfg['secret']}")
            req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data, status = resp.read(), resp.status
            except urllib.error.URLError as e:
                return self._json({"error": f"manager agent unreachable: {e.reason}"}, 502)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _enroll(self):
            try:
                pub = (Path.home() / ".ssh/id_ed25519.pub").read_text(encoding="utf-8").strip()
            except OSError:
                return self._json({"error": "no mac pubkey"}, 500)
            from urllib.parse import parse_qs
            target_os = parse_qs(urlparse(self.path).query).get("os", ["windows"])[0]
            tmpl = _ENROLL_SH if target_os == "linux" else _ENROLL_PS1
            script = tmpl.replace("__PUBKEY__", pub)
            data = script.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _deploy(self):
            n = int(self.headers.get("Content-Length", 0) or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "bad json"}, 400)
            name = body.get("name")
            refresh()
            entry = next((mm for mm in registry["cfg"].get("machines", []) if mm.get("id") == name), None)
            if not entry or not entry.get("host") or not entry.get("sshUser"):
                return self._json({"error": f"machine '{name}' needs host+sshUser in config"}, 400)
            log = Path.home() / ".csm-run" / f"deploy-{name}.log"
            script = Path(__file__).resolve().parent.parent / "scripts" / "deploy_agent.py"
            args = [sys.executable, str(script), name, entry["host"], entry["sshUser"]]
            if entry.get("pythonExe"):
                args.append(entry["pythonExe"])
            subprocess.Popen(args, stdout=open(log, "wb"), stderr=subprocess.STDOUT,
                             start_new_session=True, close_fds=True)
            return self._json({"ok": True, "started": name, "log": str(log)})

        def do_DELETE(self):
            if urlparse(self.path).path.startswith("/api/m/"):
                return self._proxy("DELETE")
            return self._json({"error": "not found"}, 404)

        # ---- proxy -----------------------------------------------------
        def _proxy(self, method):
            # /api/m/<machine_id>/<rest...>?<query>
            u = urlparse(self.path)
            parts = u.path[len("/api/m/"):].split("/", 1)
            mid = parts[0]
            rest = parts[1] if len(parts) > 1 else ""
            m = registry["by_id"].get(mid)
            if m is None:
                refresh()
                m = registry["by_id"].get(mid)
            if not m:
                return self._json({"error": f"unknown machine {mid}"}, 404)
            if not m.get("agentReady") or not m.get("baseUrl"):
                return self._json(
                    {"error": f"'{m['name']}' 에 에이전트가 아직 배포되지 않았습니다 (Phase 2)"}, 503
                )
            # per-machine secret from config['machines']; self/local uses cfg['secret']
            agent_secret = registry["cfg"]["secret"]
            for mm in registry["cfg"].get("machines", []):
                if mm.get("id") == mid and mm.get("secret"):
                    agent_secret = mm["secret"]
                    break
            target = m["baseUrl"].rstrip("/") + "/" + rest
            if u.query:
                target += "?" + u.query
            body = None
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n:
                body = self.rfile.read(n)
            req = urllib.request.Request(target, data=body, method=method)
            req.add_header("Authorization", f"Bearer {agent_secret}")
            if body is not None:
                req.add_header("Content-Type", "application/json")
            try:
                tmo = 300 if rest.split("?", 1)[0] in ("run", "handoff") else 60
                with urllib.request.urlopen(req, timeout=tmo) as resp:
                    data = resp.read()
                    status = resp.status
            except urllib.error.HTTPError as e:
                data = e.read()
                status = e.code
            except urllib.error.URLError as e:
                return self._json({"error": f"agent unreachable: {e.reason}"}, 502)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        # ---- helpers ---------------------------------------------------
        def _json(self, obj, status=200):
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _serve_static(self, name):
            f = static_file(name)
            if f is None:
                return self._json({"error": "ui not found"}, 404)
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", STATIC_TYPES[f.suffix])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(data)

    return Handler


def _start_code_sync():
    def machines():
        return load_config().get("machines", [])

    def health(mid):
        cfg = load_config()
        reg = {"cfg": cfg, "by_id": {m["id"]: m for m in build_registry(cfg)}}
        try:
            h = _agent_json(reg, mid, "GET", "health", timeout=8)
        except (OSError, ValueError, RuntimeError):
            return None
        return h if h.get("ok") else None

    def busy(mid):
        # a restart in the middle of a move breaks the transfer
        return any(j.get("state") == "running" and mid in (j.get("from"), j.get("to"))
                   for j in list(_moves.values()))

    updater.start_code_sync(machines, health, busy)


def _start_notify(cfg: dict):
    """Phone notifications for agents waiting on the user (see notify.py);
    off until csm.config.json has notify.ntfy."""
    conf = cfg.get("notify") or {}
    ntfy = conf.get("ntfy") or {}
    if not (ntfy.get("url") and ntfy.get("topic")):
        return

    def reg():
        c = load_config()
        return {"cfg": c, "by_id": {m["id"]: m for m in build_registry(c)}}

    def machines():
        return [m for m in build_registry(load_config()) if m.get("baseUrl")]

    def fetch(mid, since):
        return _agent_json(reg(), mid, "GET", f"waits?since={int(since)}", timeout=8)

    def idle(mid):
        return _agent_json(reg(), mid, "GET", "idle", timeout=6).get("idleSeconds")

    notify.Notifier(conf, machines, fetch, idle,
                    lambda msg, click: notify.send_ntfy(ntfy, msg, click)).start()


def main():
    cfg = load_config()
    host = cfg["control"]["host"]
    port = int(cfg["control"]["port"])
    httpd = ThreadingHTTPServer((host, port), _make_handler(cfg))
    _start_code_sync()
    _start_notify(cfg)
    n = len(build_registry(cfg))
    sys.stderr.write(
        f"csm-control {__version__} on http://{host}:{port}  ({n} machine(s))\n"
    )
    httpd.serve_forever()


if __name__ == "__main__":
    main()
