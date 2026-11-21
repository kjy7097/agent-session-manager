# Agent Session Manager

**English** | [한국어](README.ko.md)

A self-hosted web control center for **CLI coding-agent sessions across multiple
machines**. It drives **Claude Code** (`claude --remote-control`) and **OpenAI
Codex** behind one control plane — folders and session lists merge both agents,
with per-agent actions on each session.

Open a remote session in any folder on any of your computers, browse / search /
resume / delete past sessions per folder, and keep your custom skills in sync —
all from one browser tab. No more SSHing into each box and typing
`claude --remote-control` by hand.

> Works over **any SSH-reachable network** — LAN, a VPN/mesh (e.g. Tailscale), or
> public IPs. There is **no dependency on Tailscale**; a machine is just a host +
> SSH user.

## Features

- **Multi-machine** — register machines by host + SSH user (Windows **and Linux**
  targets); reach each agent over an auto-reconnecting SSH tunnel.
- **Multi-agent** — Claude Code and OpenAI Codex sessions side by side
  (🟧 / 🟢 badges), one unified "＋ New session" button — then pick the agent.
- **Claude sessions** open in a `claude.ai/code` tab (bridge URL); resume / fork /
  stop / delete.
- **Codex sessions** run through the **Codex app-server** so they also appear in
  the **Codex desktop app** (see below). Continue a session in the in-app **chat
  panel** or in an **interactive terminal**, preview the transcript, delete.
- **Terminal hand-off** — open a codex TUI on **the PC your browser is on**
  (the control plane detects the client machine by its tailnet IP; remote targets
  are reached with `ssh -t`).
- **Model and effort selection** — choose both per new session / per resume, and
  set server-saved defaults from the header. Effort is passed as `--effort`, so a
  session runs at the level you picked regardless of what that machine's
  `effortLevel` setting says.
- **Move a session to another machine or folder** — a Claude session can be
  picked up and continued elsewhere: another machine (macOS ↔ Windows works), or
  another folder on the same one. The transcript is copied over and its working
  folder re-pointed; the project's files themselves are not copied, so the
  folder must already exist there. To another machine it is a copy: the session
  stays where it was too, even while it is running, and the two carry on
  separately, each with its own remote-control link. Within one machine it is a move.
- **Machines keep themselves up to date** — each agent runs `claude update`
  as soon as its machine is online after a boot, then every 6 hours. The
  control plane checks every 30s whether each remote agent runs the
  *committed* code here (`git HEAD`, never a half-edited working tree); one that
  was off and comes back behind gets the changed `csm/*.py` copied over SSH and
  is restarted, once it has no launch or move in flight. If the new agent does
  not answer within two minutes the previous files are put back. Status is at
  `GET /api/updates`. Opt out with `"autoUpdateClaude": false` in a machine's
  agent config, or `"autoUpdate": false` on a machine entry in the control
  config.
- **Forgotten sessions close themselves** — a session left running with nothing
  written to it for 3 days is stopped by its machine's agent, since every one
  holds a claude process and they add up to a machine short of memory. One that
  is mid-turn is left alone, and the transcript stays, so it resumes as before.
  What was closed shows as `autoClosed` in the agent's `/health`. Change the
  days with `"closeIdleDays"` in a machine's agent config (`0` turns it off).
- **Rewind & cross-agent switch** — branch a new session from any point in a
  transcript, or continue the conversation in the *other* agent (🟧 Claude ↔ 🟢 Codex).
- **Now** — the first screen lists what is running on every machine, the
  sessions waiting for an answer on top, then the ones last worked on. One tap
  opens or resumes one; everything else about a session is in its `⋯` menu.
- **Browse by folder**, per machine; **search sessions** by title *and conversation
  content*; **preview** a transcript before resuming.
- **Claude accounts** — keep several logins per machine and switch which one new
  sessions use from the web UI; sign in there too, by opening the link and
  pasting the code back. Session history stays shared across accounts. Each
  machine shows its account next to its name, and a session opened under an
  older account can be moved onto the current one in one click.
- **Search everything** — one box on the Search page. Typing lists the matching
  folders of every machine at once and then searches *all sessions on all machines*, each
  agent scanning its own disk in parallel and returning only the hits, with a
  snippet showing where the term appeared. It looks at what was said and done
  — the conversation, thinking, tool calls and their output — not at the
  images and logged API requests that make up most of a transcript; each agent
  keeps that text extracted under `~/.claude/.csm-cache/text/`, so a search
  reads about 2% of the bytes.
- **Automatic skill sync** — your `~/.claude/skills` converge to the newest version
  of each skill across all machines (last-write-wins by mtime), excluding
  credential/encrypted files. Edit anywhere; it propagates.
- **Survives reboots** — agents run as OS services (Windows Task Scheduler /
  Linux systemd / macOS launchd); the control plane + tunnels run under launchd.
- **Korean/English UI** — chosen in Settings; the preference persists server-side.
- Static web UI (plain JS modules, no build step), laid out for a phone first:
  a tab bar, sheets that the back button closes, light and dark. The previous
  single-file UI stays at `/classic`. Pure Python 3 standard
  library on the backend (plus `pywinpty` on Windows agents).

### Duplicate Codex sessions

Codex Desktop can mirror a Claude Code conversation into its own history
("external agent import"). ASM reads both stores, so those copies would list
every mirrored conversation twice. They are filtered out using the import
manifest Codex writes (`~/.codex/external_agent_session_imports.json`); set
`CSM_SHOW_IMPORTED_CODEX=1` on an agent to list them again. To stop the copies
at the source, set `external-agent-import-sync-enabled = false` under
`[desktop]` in `~/.codex/config.toml`.

## Codex desktop app integration

ASM creates Codex sessions through the **Codex app-server** (`thread/start` +
`turn/start`), so they are tagged `source=vscode` and **show up in the Codex
desktop app's project list** — a `codex exec` session would be `source=exec` and
the app hides it. The app picks new sessions up on its next poll (no reconnect
needed).

One thing ASM **cannot** do: **add a project/folder to the desktop app.** The app
keeps its project list internally (not in any file ASM can write), so:

1. **Add the folder once in the Codex desktop app** (as a project).
2. ASM then lists that folder under **`/codex/projects`** and creates sessions in
   it — and those sessions appear in the app under that project.

In other words: **projects are added in the app (one-time, manual); sessions are
created by ASM (unlimited, automatic).** There is no "open in app" button for
Codex — the app can't be driven from outside — but sessions ASM creates simply
appear there.

## herdr and phone notifications

When [herdr](https://herdr.dev) is installed on a machine, its agent polls
every running herdr server (`herdr agent list`, every 5s) and the UI shows
herdr panes next to sessions: a count on the machine header (`herdr ●3 ⚠1`),
a pane badge on sessions running in herdr, and a list of panes with no listed
session. Tapping one shows the pane's screen, read-only; answer in herdr.
Install herdr's Claude integration (`herdr integration install claude`) so
panes carry their Claude session id. Settings (agent config, optional):
`"herdr": {"enabled": false | "path": "..." | "configDir": "..."}`.

To get a phone notification whenever an agent waits for you, run an
[ntfy](https://ntfy.sh) server and add to the control config:

```json
"notify": {
  "ntfy": {"url": "http://127.0.0.1:2586", "topic": "csm-<random>", "token": "optional"},
  "clickUrl": "http://<control>:8765/",
  "quietIfActiveSeconds": 60
}
```

Then subscribe to the topic in the ntfy app. One notification is sent per
wait (permission prompt, question, dialog, herdr `blocked`); Remote Control
sessions are skipped because the Claude app notifies for them.

## Architecture

```
browser ──► control plane (this host) ──► SSH tunnel ──► agent (each machine)
            registry + UI + auth proxy                   ~/.claude + ~/.codex
```

- **agent** (`csm/agent.py`) — one per machine. Reads that machine's `~/.claude`
  **and `~/.codex`** (folders, sessions, transcripts, skills), launches detached
  `claude --remote-control` sessions in a real PTY (POSIX `pty.fork`, or ConPTY via
  `pywinpty` on Windows), and opens codex terminals on the machine's desktop.
  Bound to `127.0.0.1`; bearer-token (HMAC) auth.
- **codex adapter** (`csm/codex.py`) — parses Codex rollout JSONLs, drives the
  **codex app-server** (`thread/start` / `turn/start` / `thread/resume`) so sessions
  are app-visible, and reads `config.toml [projects]`.
- **control plane** (`csm/control.py`) — serves the web UI, holds the machine
  registry (from `csm.config.json`), proxies browser requests to each agent over
  its local SSH-tunnel port (attaching the per-machine secret), and routes the
  terminal hand-off to the right machine by client IP.
- **tunnels** (`csm/tunnels.py`) — keeps a forward-only SSH tunnel
  (`localPort → host:agentPort`) alive per machine.
- **skill sync** (`csm/skillsync.py`) — periodic per-skill convergence across machines.

## Requirements

- **Control host**: Python 3.10+, OpenSSH client, an SSH key.
- **Each machine**: Claude Code CLI installed and logged in (`claude auth`),
  Python 3, OpenSSH server, and the control host's SSH public key authorized.
  For Codex features: the Codex CLI installed and signed in (ChatGPT login or a
  local provider) — optional per machine.
- Windows agents additionally use `pywinpty` (installed automatically by the
  deploy script).

## Quick start

```bash
git clone <this-repo> && cd agent-session-manager
./run.sh                      # starts the local agent + control plane
# open http://127.0.0.1:8765
```

On first run a `csm.config.json` is created (random secret). See
`csm.config.example.json` for the schema. To expose it to your other devices,
bind the control plane to your VPN/LAN IP in `csm.config.json` (`control.host`).

### Add a machine

1. Authorize the control host's SSH key on the target (one-time), with the
   enroll script served by the control plane:
   - **Windows** (elevated PowerShell):
     ```powershell
     irm http://<control-host>:8765/enroll | iex
     ```
   - **Linux** (terminal; sudo will prompt):
     ```bash
     curl -fsSL http://<control-host>:8765/enroll?os=linux | bash
     ```
   (sets up the OpenSSH server, authorizes the key, checks Python).
2. From the control host, deploy the agent:
   ```bash
   python scripts/deploy_agent.py <id> <host> <ssh-user>
   ```
   The target OS is auto-detected; the agent autostarts via a Windows scheduled
   task or a Linux systemd user service, a tunnel opens, and the machine lands in
   `csm.config.json`. Refresh the UI — it appears. (Or use the **Add machine**
   dialog in the UI, which does the same.)

## Security

- Agents bind to `127.0.0.1` and are reached only via SSH tunnels; each agent
  requires a per-machine bearer secret. The web UI/secret never leave the control
  host. **Keep the control plane on a trusted network** (localhost/VPN/LAN) — an
  agent can launch processes in arbitrary folders, so treat access as you would
  shell access.
- `csm.config.json` holds secrets and is git-ignored. Never commit it.

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Current version: **0.7.0**.

## License

MIT — see [LICENSE](LICENSE).
