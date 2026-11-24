"""Detached PTY supervisor for a single `claude --remote-control` launch.

Run as its own session-leader process (start_new_session=True) so the Claude
session survives the agent restarting. It owns the PTY for the lifetime of the
session, auto-confirms the one-time "trust this folder" prompt, then quietly
drains output until Claude exits. The agent does NOT read anything back from
here — it discovers the resulting session by polling ~/.claude/sessions/*.json.

Usage:
    python launcher.py <folder> <name> <resume_id|''> <0|1 fork> <claude_path>
                       [prompt] [model] [effort] [config_dir]

If [prompt] is given, it is typed into the session (PTY stdin) once the session
is ready — interactive, no `claude -p`. The session stays alive afterward.
"""

from __future__ import annotations

import os
import pty
import re
import select
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inbox  # noqa: E402  (run as a script, so not a package import)

ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
READY_NEEDLES = (b"remotecontrol", b"claude.ai/code")
# The picker's highlight marker: ❯ on POSIX, plain ">" on a Windows console.
POINTERS = ("\u276f", "\u203a", "\u25b6", ">")
# Prompts claude puts in front of a session that nobody is sitting at. Each is
# (text that identifies the prompt, the option we answer with). Answering the
# folder-trust prompt already commits to running here, so the import prompt —
# which only asks whether the CLAUDE.md files of that same trusted folder may
# be read — is not a wider decision than the one already made.
#
# A project's .mcp.json asks whether to start the servers it lists. That is a
# decision about running someone's program with their settings (the file often
# comes in with the repo), so it gets the answer claude itself defaults to —
# continue without — and only when that option is the highlighted one: a
# third entry of False means never move the highlight to get there.
PROMPTS = (
    ("quicksafetycheck", "yes,itrustthisfolder", True),
    ("allowexternalclaude.mdfileimports", "yes,allowexternalimports", True),
    ("newmcpserverfoundinthisproject", "continuewithoutusingthismcpserver", False),
)


def _wanted_option(norm):
    """The option to land on, for whichever known prompt is on screen."""
    for needle, want, may_move in PROMPTS:
        j = norm.rfind(want)
        if needle in norm and j != -1:
            if may_move or (j and norm[j - 1] in POINTERS):
                return want
    return None


def _needs_down(norm):
    """Whether to move the highlight before pressing Enter.

    Newer claude highlights the refusing option first, so a bare Enter quits or
    declines. The marker is read from the character immediately before the
    option label rather than the last marker on screen, because
    escape-sequence leftovers can strand a stray ">".
    """
    want = _wanted_option(norm)
    if want is None:
        return False          # unknown prompt: leave the old bare Enter alone
    j = norm.rfind(want)
    return not (j and norm[j - 1] in POINTERS)


def main() -> int:
    folder = sys.argv[1]
    name = sys.argv[2]
    resume_id = sys.argv[3]
    fork = sys.argv[4] == "1"
    claude_path = sys.argv[5]
    prompt = sys.argv[6] if len(sys.argv) > 6 else ""
    model = sys.argv[7] if len(sys.argv) > 7 else ""
    effort = sys.argv[8] if len(sys.argv) > 8 else ""
    config_dir = sys.argv[9] if len(sys.argv) > 9 else ""

    folder = os.path.realpath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        sys.stderr.write(f"launcher: folder does not exist: {folder}\n")
        return 2

    argv = ["claude", "--remote-control", name]
    # Sessions opened from the manager skip permission prompts (user's
    # standing choice, 2026-11-24). skipDangerousModePermissionPrompt in each
    # machine's settings.json keeps the bypass warning from blocking the launch.
    argv += ["--dangerously-skip-permissions"]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--effort", effort]
    if resume_id:
        argv += ["-r", resume_id]
        if fork:
            argv += ["--fork-session"]

    pid, fd = pty.fork()
    if pid == 0:
        # child
        os.chdir(folder)
        os.environ["TERM"] = "xterm-256color"
        # An account is a config dir; the default account is the *absence* of
        # the variable, since claude keeps its config file outside ~/.claude.
        if config_dir:
            os.environ["CLAUDE_CONFIG_DIR"] = config_dir
        else:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.execv(claude_path, argv)
        os._exit(127)  # unreachable on success

    # parent: drain pty, auto-confirm trust, optionally inject a prompt, stay alive
    buf = b""
    trust_sent = 0
    # not 0.0: monotonic() can start near zero with the process, and the
    # prompt shows up well inside the first 1.5s
    last_trust = float("-inf")
    start = time.monotonic()
    ready_at = None
    prompt_sent = not prompt  # nothing to send if no prompt
    logged = 0  # mirror the first 64KB of PTY output to stderr (the token log)
    norm = b""
    # inbox: the agent can type into this session through files (see inbox.py)
    token = os.environ.get("CSM_LAUNCH_TOKEN")
    log_dir = os.environ.get("CSM_LOG_DIR")
    ibox = inbox.inbox_dir(log_dir, token) if token and log_dir else None
    pacer = inbox.Pacer(1.0)   # select() wakes per output chunk; pump once a second
    while True:
        try:
            r, _, _ = select.select([fd], [], [], 1.0)
        except (OSError, ValueError):
            break
        if r:
            try:
                data = os.read(fd, 8192)
            except OSError:
                break
            if not data:
                break  # claude exited
            if logged < 65536:
                try:
                    sys.stderr.buffer.write(data)
                    sys.stderr.buffer.flush()
                except (OSError, ValueError):
                    pass
                logged += len(data)
            buf += data
            norm = ANSI.sub(b"", buf).lower().replace(b" ", b"").replace(b"\n", b"")
            if ready_at is None and any(n in norm for n in READY_NEEDLES):
                ready_at = time.monotonic()
            buf = buf[-8192:]  # bound memory over a long session
        # Checked on idle ticks too: a prompt that has finished drawing sends
        # nothing more, so waiting for the next chunk can mean waiting forever.
        if (
            # the title can arrive a chunk before the options; answering
            # then means a bare Enter on "No, exit"
            _wanted_option(norm.decode("utf-8", "replace"))
            and trust_sent < 6
            and time.monotonic() - last_trust > 1.5
        ):
            try:
                time.sleep(0.5)  # let the picker finish mounting
                if _needs_down(norm.decode("utf-8", "replace")):
                    os.write(fd, b"\x1b[B")  # move to "Yes, I trust this folder"
                    time.sleep(0.5)
                os.write(fd, b"\r")
            except OSError:
                pass
            trust_sent += 1
            last_trust = time.monotonic()
            # forget the dialog text we just answered: a retry must only fire
            # if claude re-renders the prompt (otherwise a 2nd Down wraps back
            # to "No, exit" and Enter quits the session)
            buf = norm = b""
        # fallback: if we never saw a READY marker (claude may emit little on the
        # PTY), assume ready ~8s after start so the seed still gets injected.
        if not prompt_sent and ready_at is None and time.monotonic() - start > 8:
            ready_at = time.monotonic()
        # inject the prompt a few seconds after the session is ready. Wrap it in
        # a bracketed paste so the seed's newlines don't each submit as Enter.
        if not prompt_sent and ready_at and time.monotonic() - ready_at > 4:
            try:
                data = b"\x1b[200~" + prompt.encode() + b"\x1b[201~"
                for i in range(0, len(data), 1024):   # chunk to avoid PTY limits
                    os.write(fd, data[i:i + 1024])
                    time.sleep(0.02)
                time.sleep(0.5)
                os.write(fd, b"\r")
            except OSError:
                pass
            prompt_sent = True
        # items are typed only once the seed prompt has gone in
        if ibox is not None and pacer.due():
            try:
                inbox.pump(ibox, os.getpid(), lambda t: os.write(fd, t.encode()),
                           apply=prompt_sent and (ready_at is not None
                                                  or time.monotonic() - start > 8))
            except OSError:
                pass
        # safety: if claude never produced output and is gone, exit
        if time.monotonic() - start > 5 and not _alive(pid):
            break

    try:
        os.close(fd)
    except OSError:
        pass
    return 0


def _alive(pid: int) -> bool:
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return False
    except OSError:
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    sys.exit(main())
