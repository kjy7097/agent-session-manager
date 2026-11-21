# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **`/live` and `/recent` on the agent.** What runs on a machine now, and the
  sessions last active there, across folders, in one call each. Rows of a
  running session carry its `status` and `waiting_for`.
- **herdr panes show up next to sessions.** Each agent watches
  [herdr](https://herdr.dev) when it is installed: the machine header counts
  its agents and how many are blocked on an approval or a question, a session
  running in a pane gets a badge with the pane and its status, and panes with
  no listed session (a folder-trust prompt, an agent CSM does not read) get
  their own list. Tapping one shows the pane's screen, read-only. Matching
  uses the session id herdr's Claude integration reports
  (`herdr integration install claude`), so nothing is listed twice.
- **Phone notifications when an agent waits for you.** With `notify.ntfy` set
  in the control config, a blocked herdr pane or a Claude session at a
  permission prompt, question or dialog sends one ntfy notification per wait.
  Sessions on Remote Control are left to the Claude app, and nothing is sent
  for the machine you are sitting at or for prompts that were already open when
  the agent or control plane started. No transcript text is sent.
- **Forgotten sessions close themselves.** Each agent stops a running session
  that has had nothing written to its transcript, and was not started, in the
  last 3 days (`closeIdleDays` in the agent config; `0` turns it off). Every
  live session holds a claude process, and sessions left open and forgotten
  added up until a machine ran short of memory. A session mid-turn is left
  alone; the transcript stays, so it resumes as before. Checked every 30
  minutes; what was closed is listed as `autoClosed` in `/health`.

### Changed
- **A new web UI, built for the phone.** The first screen is *Now*: every
  session running on any machine, the ones waiting for an answer on top, then
  the sessions last worked on; opening one is a single tap instead of machine,
  folder, card, button. A session card has one main button (Open while it
  runs, Resume otherwise) and a `⋯` menu for the rest, where there used to be
  nine buttons of equal weight. On a phone there is a tab bar (Now, Folders,
  Search), panels are bottom sheets that the back button closes, and the
  defaults, language, accounts and machines moved into one Settings sheet.
  Search has its own page and looks through folders and conversations as you
  type. A session's tab now opens from the tap itself and is sent to the
  session when it is ready, so phone browsers no longer block it. Light and
  dark follow the system. The UI is split into modules under `web/js`, with
  no handlers built into HTML strings (a quote in a path could break a
  button). The previous UI stays at `/classic`.
- **Moving a session to another machine now copies it.** The session stays on
  the machine it came from as well, instead of being put away in
  `~/.claude/.csm-moved/`, and from then on the two carry on separately. A
  running session can be copied too: it goes as it stands, up to its last
  whole record. The copy gets a remote-control link of its own (claude
  reconnects to the link the transcript names, so the records naming it are
  left out of the copy), and both can be open at once. Within one machine it
  is still a move, since two transcripts with one id on one machine would be
  the same session to claude.

### Added
- **Move a session to another machine or folder.** "⇄ Move" on a Claude
  session picks a machine and a folder there, copies the transcript (and its
  subagents/tool-results folder) across, re-points every record that ran in the
  old folder or below it at the new one, and resumes it there. Claude needs
  nothing more than the transcript to carry on, across operating systems too.
  The copy goes through a file on disk at each end, never memory, so
  near-gigabyte transcripts move as well; progress shows while it runs. The old
  copy moves to `~/.claude/.csm-moved/<id>/` rather than being deleted, so one
  session id is never live in two places. Moving within a machine re-points it
  in place, with no copy over the wire.
- **Machines update themselves.** Each agent runs `claude update` once its
  machine is online after a boot and every 6 hours after that, so a machine
  that was off — or only ever runs sessions launched from here — no longer
  falls behind. The control plane copies the committed `csm/*.py` over SSH to
  any remote agent that comes back running different code, restarts it when
  nothing is in flight, and restores the previous files if it does not come
  back. `GET /api/updates` shows where each machine stands.
- **Pick the organization at sign-in**, and accounts in an organization that
  blocks Remote Control are marked; opening a session with one is refused at
  once with the reason instead of timing out.

### Fixed
- **Opening a folder took seconds, however few sessions it had.** Every click
  read every Codex rollout in full (4.7GB over 643 files here, ~6s), and any
  Claude transcript that had changed since — a live session, hundreds of MB —
  from the start again. Each transcript's summary is now kept with how far into
  the file it got, so an unchanged file costs a stat and a growing one only its
  new lines, and the summaries are saved under `~/.claude/.csm-cache/` so a
  restart keeps them. A big folder went from 10s to 0.05s. The agent builds
  them in the background when it starts, so the one slow first pass on a
  machine (100s on one PC) is not spent with a page waiting on it.
- **Searching took up to 20s, and a common word matched every session.**
  Search read every byte of every transcript (5GB on one PC), most of it
  images and the API request claude logs on each turn — whose system prompt
  and skill list put almost any word in every session — then decoded each
  matched one in full to build its row. Each agent now keeps the searchable
  text (conversation, thinking, tool calls and output; about 2% of the bytes)
  extracted under `~/.claude/.csm-cache/text/`, updated with only what was
  appended, and rows come from the saved summaries. Searching all 363
  sessions on one machine: 7s, cut off by the time budget → 0.1–0.4s,
  complete. Folder search returns the same sessions as before.
- **Sessions in a not-yet-trusted folder exited at once on macOS.** The
  launcher's "1.5s since the last answer" guard started from 0.0, and on a
  clock that starts with the process the trust prompt arrived inside that
  window, after which nothing re-checked it. Before that it could answer the
  prompt's title before its options had drawn, a bare Enter on "No, exit".
- Claude's output is read as UTF-8 on Windows; an organization name in Korean
  made a successful sign-in look like a failed one.

## [0.7.0] - 2026-09-30

### Added
- **Claude accounts, switchable from the web UI.** Register several logins per
  machine and pick which one new sessions use, without opening a console to run
  `/login`. Sign-in happens in the dialog: it shows the OAuth link, you paste
  the code back. An account is a directory handed to claude as
  `CLAUDE_CONFIG_DIR`; session history (`projects/`, `sessions/`), settings,
  skills and `CLAUDE.md` are linked back to the real `~/.claude`, so folder
  lists, search and resume behave exactly as before and deleting an account
  never deletes history. `.claude.json` is deliberately per account — it holds
  `oauthAccount`.
- **Which account is in use, everywhere it matters.** The sidebar labels each
  machine with its account; a session started under a different account than
  the machine uses now gets a badge and a one-click switch, which stops it and
  resumes the same transcript under the current account.
- **Per-machine refresh** in the sidebar, re-reading that machine's folders and
  live counts without reloading the page.

### Changed
- **Stopping a session answers immediately.** The card dims and locks at once
  and the lists settle in the background, including the sidebar's live counts,
  which previously kept advertising sessions that had already exited.
- **Search results fold per machine.** Machines with a few hits open on their
  own, longer ones stay shut, with an expand/collapse-all toggle.
- Model picker labels: Opus 5.5.

### Fixed
- **Search now finds a session by the title shown in the list.** A name given
  in the UI is stored outside the transcript, so the scan never saw it; Korean
  matching now ignores spacing; and multi-word non-ASCII terms could never
  match an escaped record because the space was escaped too.
- **A fresh account could not launch anything.** It hit claude's first-run
  wizard, then an "allow external CLAUDE.md imports" prompt the launchers had no
  answer for. New accounts inherit the machine's onboarding state and folder
  trust, the launchers answer the import prompt, and accounts made before a
  shared entry existed repair themselves on next use.
- The sidebar and header no longer scroll sideways at narrow widths.

## [0.6.0] - 2026-09-11

### Added
- **Search every session on every machine.** One box in the sidebar: typing
  filters the folder lists of all machines live, Enter searches all sessions
  everywhere. Each agent scans its own disk (`GET /search-all?q=&limit=`) so the
  machines work in parallel and only the hits cross the network; results are
  grouped per machine, and a slow or unreachable one can't hold up the rest.
  Every result carries a snippet showing where the term appeared — the
  conversation when possible, otherwise the tool output, path or command that
  matched.
- **Effort selection.** Pick `low`…`max` per new session / per resume, with a
  server-saved default (high) in the header. Passed as claude's `--effort`, so a
  launch overrides whatever `effortLevel` that machine's settings hold.
- **Folder picker: create a subfolder in place** with the ＋ new-folder button.

### Changed
- **Codex rollouts that are imports of a Claude session are hidden.** Codex
  Desktop can mirror a Claude conversation into its own history, which listed
  every mirrored conversation twice. Filtered using Codex's own import manifest;
  `CSM_SHOW_IMPORTED_CODEX=1` restores them.
- Model picker labels follow the current lineup (Opus 5, Fable 5.1).

### Fixed
- **Sessions would not start on claude >= 2.1.25x.** The folder-trust dialog now
  highlights "No, exit" first, so the launchers' bare Enter quit the session and
  every launch into an untrusted folder timed out. Both launchers now move the
  selection before confirming. The marker is `❯` on a POSIX pty but a plain `>`
  on a Windows console, and stray `>` characters survive ANSI stripping, so the
  check reads the character right before each option label rather than the last
  marker on screen. Older claude builds keep the previous path.
- Launchers mirror the first 64KB of console output into the per-launch log,
  which was previously always empty and hid the failure above.

### Performance
- Session search reads a transcript once, not three times: the byte scan that
  selects a file, the parse that builds the row, and the snippet now share one
  pass, capped at 24MB per transcript. On an 830MB/76-session machine a common
  term went from 8 hits in a truncated 12s to all 21 in 7s.

## [0.5.0] - 2026-06-11

### Changed
- **Codex now runs through the Codex *app-server*** (`thread/start` + `turn/start`)
  instead of `codex exec`. Sessions created this way are tagged `source=vscode`
  with a preview, so they **show up in the Codex desktop app's project list**
  (an `codex exec` session is `source=exec` and the app filters it out). The app
  picks new sessions up on its next poll — no reconnect needed.

### Added
- **Terminal hand-off** — a codex session opens an interactive TUI on the PC your
  browser is on (the control plane detects the client machine by its tailnet IP;
  the mac opens Terminal.app, a remote PC opens a console via its own agent; the
  session runs locally or via `ssh -t` to the target).
- **Model selection** — pick a model per new session / per resume, and set a
  server-saved default from the header (Claude: fable / opus / sonnet / haiku;
  Codex: `gpt-5.5` etc.).
- **Per-session model badge** in the session list and transcript.
- **`codex.list_projects()` / `/codex/projects`** — the folders Codex knows as
  projects (`config.toml [projects]`), surfaced so new codex sessions land in a
  folder the desktop app already shows.

### Notes
- Adding a *project/folder* to the Codex desktop app must still be done **in the
  app** (it keeps that list internally; it is not writable from outside). Add the
  folder once in the app, then ASM sessions in that folder appear under it.

## [0.4.0] - 2026-06-09

### Added
- **Rewind & model switch from the transcript.** Each message in the session
  viewer has a ↶ button that branches a **new session from that point**, seeded
  with the context up to there. Footer buttons continue the whole conversation in
  the **other agent** (🟧 Claude ↔ 🟢 Codex). Both work cross-agent because the
  history is carried over as text into a fresh target session (`/handoff`).

## [0.3.1] - 2026-06-10

### Added
- **Korean/English UI** — 🌐 toggle in the header; the preference is saved
  server-side (`/api/prefs`) and the first visit follows the browser language.

### Fixed
- Codex sessions now have a Delete button (removes the rollout file).

## [0.3.0] - 2026-06-09

### Added
- **Codex CLI support — unified multi-agent session manager.** Folders and
  session lists now merge **Claude Code and OpenAI Codex** sessions per
  machine/folder, with 🟧 claude / 🟢 codex badges. (`csm/codex.py` adapter
  reads `~/.codex/sessions` rollouts.)
- **Codex chat** — open a Codex session in a 💬 chat modal: read the
  transcript and continue the conversation turn-by-turn
  (`codex exec resume`, non-interactive; uses the machine's own codex login
  or local provider).
- **Image input for Codex** — attach files (📎) or paste images from the
  clipboard into the chat; images upload to the target machine and pass via
  `codex exec -i`.
- **Unified "＋ New session"** — one button, then choose the agent
  (🟧 Claude / 🟢 Codex).
- **Linux machines** — enroll script (`curl .../enroll?os=linux | bash`) and
  agent deploy via a systemd user service (+ linger); deploy auto-detects the
  target OS. Verified on Ubuntu 22.04.
- **Folder picker upgrades** — Windows drive list as a side panel, and the
  path breadcrumb segments are clickable.

### Fixed
- Add-machine now respects a custom SSH port end-to-end (it previously
  deployed to port 22 regardless), and first connections auto-accept the
  host key.
- Deploy tolerates non-UTF-8 (e.g. CP949) output from Windows targets.

## [0.2.0] - 2026-06-04

### Added
- **Manager session** — open a persistent manager session from a fixed bar at the
  top of the sidebar, with **reset** (end it and start fresh) and **delete**
  (clear its history). Served via `/api/manager` (`?fresh=1`, `?delete=1`).
- **Session transcript view** (`/transcript`) — read a session's recent messages,
  read-only, without touching the running session.
- **Folder picker file preview** — the picker now lists the files in the browsed
  folder (name + size) so you can confirm it's the right one before adding it.
- **Pin to top** — pin folders (per machine) and sessions (📌); pinned items sort
  to the top of their list and stay visible above the "show more" fold.

### Changed
- "Show more / less" folder toggle is now sticky to the bottom of the list, so a
  long folder list can be collapsed without scrolling to the very end.
- Windows: the launcher no longer flashes a console window when a session starts
  (`pythonw` + `CREATE_NO_WINDOW`).

## [0.1.0] - 2026-06-03

### Added
- Initial release — a web control center for Claude Code (`--remote-control`)
  sessions across machines, over SSH.
- List nodes, folders, and sessions; open live sessions via their
  `claude.ai/code` URL; resume / fork / delete.
- Register machines over SSH with one-step agent deploy. English web UI. MIT.
- Live-session count dedupes by `sessionId` (a re-exec'd session is counted once).

[0.5.0]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.5.0
[0.4.0]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.4.0
[0.3.1]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.3.1
[0.3.0]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.3.0
[0.2.0]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.2.0
[0.1.0]: https://github.com/kjy7097/agent-session-manager/releases/tag/v0.1.0
