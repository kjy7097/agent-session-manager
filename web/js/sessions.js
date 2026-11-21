// One session: how it is drawn in a list, and everything that can be done to it.
import { t, lang } from "./i18n.js";
import {
  $, S, esc, sleep, mById, osIcon, baseName, shortModel, relTime, apiM, post, toast, fail, busy, idle,
  copyText, confirmDlg, on, run, menu, openSheet, closeSheet, onSheetClose, settled, go, folderHash,
  changed, topSessions, toggleTopSession,
} from "./core.js";

// ---- registry --------------------------------------------------------------
// Rows are drawn from several lists (now, recent, a folder, a search); buttons
// refer to a session by key and the row data is looked up here.
const ROWS = new Map();
const keyOf = (mid, sid) => mid + "\u0001" + sid;
export function remember(s, mid) {
  const k = keyOf(mid, s.session_id);
  ROWS.set(k, { s, mid });
  return k;
}
const rowOf = d => ROWS.get(d.key);

// ---- state of a running session -------------------------------------------
const WAIT_KIND = { "permission prompt": "승인 요청", "input needed": "질문", "dialog open": "대화상자" };
export function stateOf(s) {
  if (!s.is_live) return null;
  const h = s.herdr && s.herdr.status;
  if (s.status === "waiting" || h === "blocked")
    return { k: "wait", label: t(WAIT_KIND[s.waiting_for] || "응답 필요") };
  if (s.status === "busy" || h === "working") return { k: "busy", label: t("작업 중") };
  if (s.status === "idle" || h === "idle" || h === "done") return { k: "idle", label: t("대기 중") };
  return { k: "live", label: t("실행 중") };
}
const isCodex = s => s.agent === "codex";
// What a tap on the row's main button does.
function primaryOf(s) {
  if (isCodex(s)) return { label: t("대화"), kind: "chat" };
  if (s.is_live && s.bridge_url) return { label: t("열기"), kind: "open", primary: true };
  if (s.is_live) return { label: t("보기"), kind: "view" };
  return { label: t("이어가기"), kind: "resume" };
}

export function herdrChip(a, mid) {
  if (!a) return "";
  const blocked = a.status === "blocked";
  const label = { blocked: t("응답 필요"), working: t("작업 중"), idle: t("대기 중"), done: t("완료") }[a.status] || a.status || "?";
  return `<button class="chip herdr${blocked ? " wait" : ""}" data-act="herdr-screen" data-mid="${esc(mid)}"
    data-session="${esc(a.session || "")}" data-pane="${esc(a.pane_id)}" title="herdr ${esc(a.pane_id)}">herdr ${esc(a.pane_id)} · ${esc(label)}</button>`;
}

// opts.place: show machine and folder (lists that span folders);
// opts.detail: show the first prompt and the counts (a folder's own list).
export function sessionRow(s, mid, opts = {}) {
  const key = remember(s, mid), m = mById(mid), st = stateOf(s), pr = primaryOf(s);
  const cur = S.acct[mid];
  const stale = !isCodex(s) && s.account !== undefined && s.account !== null && cur !== undefined && s.account !== cur;
  const bits = [];
  if (st) bits.push(`<span class="st ${st.k}">${esc(st.label)}</span>`);
  if (opts.place) bits.push(`${osIcon(m.os)} ${esc(m.name || mid)}`, esc(baseName(s.cwd)));
  bits.push(esc(relTime(s.last_activity)));
  const chips = [
    isCodex(s) ? `<span class="chip codex">codex</span>` : "",
    stale ? `<span class="chip warn" title="${esc(t("이 세션은 다른 계정으로 실행됐습니다"))}">👤 ${esc(s.account || t("머신 기본"))}</span>` : "",
    herdrChip(s.herdr, mid),
  ].join("");
  const detail = opts.detail ? `
      ${s.first_prompt && s.first_prompt !== s.title ? `<span class="srow-prompt">${esc(s.first_prompt)}</span>` : ""}
      <span class="srow-meta">${s.msg_count || 0}${esc(t("개 메시지"))}${s.git_branch ? " · " + esc(s.git_branch) : ""}${
        s.model ? " · " + esc(shortModel(s.model)) : ""} · <code>${esc(s.session_id.slice(0, 8))}</code></span>` : "";
  const snip = s.snippet ? `<span class="srow-snip">…${esc(s.snippet)}</span>` : "";
  return `<div class="srow${st ? " " + st.k : ""}" data-sid="${esc(s.session_id)}">
    <button class="srow-main" data-act="s-sheet" data-key="${esc(key)}">
      <span class="dot ${st ? st.k : "off"}"></span>
      <span class="srow-text">
        <span class="srow-title">${opts.pinned ? "📌 " : ""}${esc(s.title || t("(제목 없음)"))}</span>
        <span class="srow-sub">${bits.filter(Boolean).join(" · ")}</span>${detail}${snip}
      </span>
    </button>
    ${chips ? `<div class="srow-chips">${chips}</div>` : ""}
    <div class="srow-side">
      <button class="btn sm${pr.primary ? " primary" : ""}" data-act="s-primary" data-key="${esc(key)}">${esc(pr.label)}</button>
      <button class="icon" data-act="s-menu" data-key="${esc(key)}" title="${esc(t("더 보기"))}" aria-label="${esc(t("더 보기"))}">⋯</button>
    </div>
  </div>`;
}

// ---- model / effort pickers -----------------------------------------------
const MODELS = [["fable", "Fable"], ["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]];
export const EFFORTS = ["low", "medium", "high", "xhigh", "max"];
export function modelOptions(sel, cur, defLabel) {
  if (!sel) return;
  const d = defLabel || (t("기본값") + (S.prefs.model ? ` (${S.prefs.model})` : ""));
  sel.innerHTML = `<option value="">${esc(d)}</option>` + MODELS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
  sel.value = cur || "";
}
export function effortOptions(sel, cur) {
  if (!sel) return;
  sel.innerHTML = `<option value="">${esc(t("노력: 머신 설정"))}</option>` + EFFORTS.map(e => `<option value="${e}">${e}</option>`).join("");
  sel.value = cur || "";
}

// ---- opening a session in a new tab ---------------------------------------
// A phone browser only lets a tab open from the tap itself, and a session
// takes seconds to minutes to be ready. So the tab is opened at once, shows
// that it is waiting, and is sent to the session when there is a URL. If even
// that is refused, the link is offered to tap.
function preTab(msg) {
  let w = null;
  try { w = window.open("", "_blank"); } catch (e) { /* blocked */ }
  if (w) {
    try {
      w.opener = null;
      w.document.write(`<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>…</title>
        <body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#0d1117;color:#e6edf3;font:16px -apple-system,sans-serif">
        <div style="text-align:center;padding:24px">${esc(msg)}</div>`);
    } catch (e) { /* still usable */ }
  }
  return {
    go(url) {
      if (w && !w.closed) { w.location.href = url; return; }
      if (!window.open(url, "_blank")) offerLink(url);
    },
    close() { if (w && !w.closed) w.close(); },
  };
}
function offerLink(url) {
  const a = $("#ready-link"); a.href = url;
  openSheet("ready");
}
on("ready-close", () => closeSheet("ready"));

// ---- launch / resume -------------------------------------------------------
export async function launch(mid, body, tab) {
  tab = tab || preTab(t("세션 여는 중…"));
  busy(t("세션 여는 중…"));
  try {
    const r = await apiM(mid, "launch", post(body));
    if (r.error) throw new Error(r.error);
    // The agent says how long this may take (resuming a large transcript
    // needs minutes); wait that long plus a margin.
    const limit = Math.max(45, r.timeout || 45) + 15, t0 = Date.now();
    if (r.attached) busy(t("이미 실행 중인 세션에 연결하는 중…"));
    while ((Date.now() - t0) / 1000 < limit) {
      await sleep(1500);
      const st = await apiM(mid, `launch?token=${encodeURIComponent(r.token)}`);
      if (st.state === "ready") { tab.go(st.url); toast(t("열렸습니다")); changed(mid); return true; }
      if (st.state === "failed") throw new Error(st.error || "unknown");
      const sec = Math.round((Date.now() - t0) / 1000);
      if ((r.timeout || 45) > 45 && sec > 20) busy(`${t("큰 대화를 불러오는 중…")} ${sec}/${r.timeout}${t("초")}`);
    }
    throw new Error(t("시간 초과 — 로그인이나 폴더 신뢰 확인이 필요할 수 있습니다"));
  } catch (e) {
    tab.close(); toast(t("실패: ") + e.message, 6000); changed(mid);
    return false;
  } finally { idle(); }
}
export function resume(mid, cwd, sid, fork, model, effort, tab) {
  const b = { cwd, resumeId: sid, fork: !!fork };
  const m = model !== undefined ? model : S.prefs.model; if (m) b.model = m;
  const e = effort !== undefined ? effort : S.prefs.effort; if (e) b.effort = e;
  return launch(mid, b, tab);
}

// ---- stop / delete / account ----------------------------------------------
function markStopping(sid, flag) {
  for (const card of document.querySelectorAll(`.srow[data-sid="${CSS.escape(sid)}"]`)) {
    card.classList.toggle("stopping", flag);
    card.querySelectorAll("button").forEach(b => { b.disabled = flag; });
  }
}
async function waitGone(mid, sid) {
  for (let i = 0; i < 15; i++) {
    await sleep(1000);
    try { if (!(await apiM(mid, `alive?sessionId=${encodeURIComponent(sid)}`)).alive) return; } catch (e) { /* keep waiting */ }
  }
}
async function stop(mid, s) {
  if (!await confirmDlg(t("실행 중인 이 세션을 종료할까요?") + "\n\n" + (s.title || ""), { ok: t("종료"), danger: true })) return;
  markStopping(s.session_id, true);
  try {
    const r = await apiM(mid, "stop", post({ sessionId: s.session_id }));
    if (!r.ok) throw new Error(r.reason || "");
  } catch (e) { toast(t("종료 실패: ") + e.message); markStopping(s.session_id, false); return; }
  toast(t("종료 중…"));
  // stopping is a signal, not a wait: settle the lists in the background
  waitGone(mid, s.session_id).then(() => changed(mid));
}
async function remove(mid, s) {
  if (s.is_live) return toast(t("실행 중인 세션은 먼저 종료한 뒤 삭제하세요"));
  if (!await confirmDlg(t("이 세션을 삭제할까요? 되돌릴 수 없습니다.") + "\n\n" + (s.title || ""), { ok: t("삭제"), danger: true })) return;
  try {
    const r = await apiM(mid, `session?sessionId=${encodeURIComponent(s.session_id)}${isCodex(s) ? "&agent=codex" : ""}`, { method: "DELETE" });
    if (r.ok) { toast(t("삭제됨")); changed(mid); } else toast(t("삭제 거부: ") + (r.reason || ""));
  } catch (e) { fail(e); }
}
// Claude cannot change the login of a running process: stop it and resume the
// same transcript, which starts under the machine's current account.
async function switchAccount(mid, s) {
  const cur = S.acct[mid];
  if (!await confirmDlg(t("이 세션을 종료하고 현재 계정으로 다시 열까요?") + "\n\n👤 " + (cur || t("머신 기본")))) return;
  const tab = preTab(t("세션 여는 중…"));     // stopping takes seconds; the tab has to open from this tap
  markStopping(s.session_id, true);
  try {
    const r = await apiM(mid, "stop", post({ sessionId: s.session_id }));
    if (!r.ok && r.reason !== "not live") throw new Error(r.reason || "stop failed");
  } catch (e) { tab.close(); fail(e); markStopping(s.session_id, false); return; }
  await waitGone(mid, s.session_id);
  resume(mid, s.cwd, s.session_id, false, undefined, undefined, tab);
}

// ---- terminal --------------------------------------------------------------
function termCmd(m, cwd, sid, agent) {
  const r = agent === "claude" ? (sid ? `claude --remote-control --resume ${sid}` : "claude --remote-control")
    : (sid ? `codex resume ${sid}` : "codex");
  const host = (m.host && m.host !== "localhost") ? m.host : (m.sshHost || "");
  if (!m.sshUser || !host) return `cd "${cwd}" && ${r}`;
  const port = (m.sshPort && m.sshPort !== 22) ? ` -p ${m.sshPort}` : "";
  if (m.os === "windows") return `ssh -t${port} ${m.sshUser}@${host} "cd /d \\"${cwd}\\" && ${r}"`;
  return `ssh -tt${port} ${m.sshUser}@${host} 'bash -lc "cd \\"${cwd}\\" && exec ${r}"'`;
}
async function copyTermCmd(mid, s) {
  const cmd = termCmd(mById(mid), s.cwd, s.session_id, isCodex(s) ? "codex" : "claude");
  if (await copyText(cmd)) toast(t("터미널 명령을 복사했습니다"));
  else { $("#cmd-text").textContent = cmd; openSheet("cmd"); }
}
on("cmd-close", () => closeSheet("cmd"));
async function openTerm(mid, s) {
  toast(t("터미널 세션 여는 중…"));
  try {
    const r = await (await fetch("/api/terminal", post({ mid, cwd: s.cwd, sessionId: s.session_id || "", model: "" }))).json();
    if (r.ok) return toast(t("이 PC에 터미널 창이 열렸습니다"));
    await copyText(r.cmd || termCmd(mById(mid), s.cwd, s.session_id, "codex"));
    toast(t("터미널 명령을 복사했습니다"));
  } catch (e) { fail(e); }
}

// ---- row buttons -----------------------------------------------------------
on("s-primary", d => {
  const r = rowOf(d); if (!r) return;
  const { s, mid } = r, kind = primaryOf(s).kind;
  if (kind === "open") window.open(s.bridge_url, "_blank");
  else if (kind === "resume") resume(mid, s.cwd, s.session_id, false);
  else openTranscript(mid, s);
});
on("s-sheet", d => { const r = rowOf(d); if (r) openTranscript(r.mid, r.s); });
on("s-menu", d => { const r = rowOf(d); if (r) sessionMenu(r.mid, r.s); });

function sessionMenu(mid, s) {
  const cx = isCodex(s), cur = S.acct[mid];
  const stale = !cx && s.account !== undefined && s.account !== null && cur !== undefined && s.account !== cur;
  const pinned = topSessions().has(s.session_id);
  const items = [
    s.is_live && s.bridge_url ? { icon: "↗", label: t("열기"), act: () => window.open(s.bridge_url, "_blank") } : undefined,
    { icon: "👁", label: cx ? t("대화") : t("미리보기"), act: () => openTranscript(mid, s) },
    cx ? undefined : { icon: "▶", label: t("이어가기"), act: () => resume(mid, s.cwd, s.session_id, false) },
    cx ? undefined : { icon: "⑂", label: t("갈라서 새 세션 (Fork)"), act: () => resume(mid, s.cwd, s.session_id, true) },
    cx ? { icon: "⌨", label: t("터미널에서 열기"), act: () => openTerm(mid, s) } : undefined,
    { icon: "📋", label: t("터미널 명령 복사"), act: () => copyTermCmd(mid, s) },
    cx ? undefined : { icon: "⇄", label: t("다른 머신·폴더로 옮기기"), act: () => run("move-open", { mid, cwd: s.cwd, sid: s.session_id }) },
    stale ? { icon: "👤", label: t("현재 계정으로 다시 열기"), note: cur || t("머신 기본"), act: () => switchAccount(mid, s) } : undefined,
    null,
    { icon: "📁", label: t("폴더 보기"), note: baseName(s.cwd), act: () => go(folderHash(mid, s.cwd)) },
    { icon: "📌", label: pinned ? t("상단 고정 해제") : t("상단 고정"), act: () => { toggleTopSession(s.session_id); changed(); } },
    null,
    s.is_live && !cx ? { icon: "■", label: t("종료"), danger: true, act: () => stop(mid, s) } : undefined,
    { icon: "🗑", label: t("삭제"), danger: true, disabled: !!s.is_live, note: s.is_live ? t("종료 후 가능") : "", act: () => remove(mid, s) },
  ];
  menu(s.title || "", items);
}

// ---- new session -----------------------------------------------------------
let NS = null;
export function newSession(mid, cwd) {
  NS = { mid, cwd, agent: "claude" };
  const m = mById(mid);
  $("#ns-where").textContent = `${osIcon(m.os)} ${m.name || mid} · ${cwd}`;
  $("#ns-name").value = ""; $("#ns-first").value = "";
  modelOptions($("#ns-model"), "");
  effortOptions($("#ns-effort"), S.prefs.effort);
  $("#ns-agents").hidden = !S.prefs.showCodex;
  nsAgent("claude");
  openSheet("newsess");
  setTimeout(() => $("#ns-name").focus(), 60);
}
function nsAgent(kind) {
  if (!NS) return;
  NS.agent = kind;
  const cx = kind === "codex";
  for (const b of document.querySelectorAll("#ns-agents [data-agent]")) b.classList.toggle("on", b.dataset.agent === kind);
  $("#ns-claude").hidden = cx; $("#ns-codex").hidden = !cx;
}
on("ns-agent", d => nsAgent(d.agent));
on("ns-cancel", () => closeSheet("newsess"));
on("ns-start", async () => {
  if (!NS) return;
  const { mid, cwd, agent } = NS;
  if (agent === "codex") {
    const first = $("#ns-first").value.trim();
    if (!first) return toast(t("첫 메시지를 입력하세요"));
    const model = $("#ns-cxmodel").value || undefined;
    closeSheet("newsess");
    busy(t("Codex 세션 생성 중… 응답까지 1~2분 걸릴 수 있습니다"));
    try {
      const r = await apiM(mid, "run", post({ agent: "codex", cwd, prompt: first, model }));
      if (!r.ok) throw new Error(r.error || "unknown");
      toast(t("Codex 세션 생성됨")); changed(mid);
      openTranscript(mid, { session_id: r.sessionId, cwd, agent: "codex", title: first });
    } catch (e) { toast(t("실패: ") + e.message); } finally { idle(); }
    return;
  }
  const body = { cwd }, name = $("#ns-name").value.trim();
  if (name) body.name = name;
  const model = $("#ns-model").value || S.prefs.model; if (model) body.model = model;
  const effort = $("#ns-effort").value || S.prefs.effort; if (effort) body.effort = effort;
  closeSheet("newsess");
  launch(mid, body);          // opens its tab from this same tap
});

// ---- transcript sheet ------------------------------------------------------
let TX = null;
onSheetClose("tx", () => { TX = null; });
export async function openTranscript(mid, s) {
  const agent = isCodex(s) ? "codex" : "claude";
  TX = { mid, s, agent, msgs: [], attachments: [] };
  const m = mById(mid), st = stateOf(s);
  $("#tx-title").textContent = s.title || t("대화 미리보기");
  $("#tx-where").innerHTML = `${st ? `<span class="st ${st.k}">${esc(st.label)}</span> · ` : ""}${osIcon(m.os)} ${esc(m.name || mid)} · ${esc(s.cwd || "")}`;
  $("#tx-body").innerHTML = `<div class="empty">${esc(t("불러오는 중…"))}</div>`;
  $("#tx-count").textContent = "";
  $("#tx-claude").hidden = agent === "codex";
  $("#tx-codex").hidden = agent !== "codex";
  modelOptions($("#tx-model"), "");
  effortOptions($("#tx-effort"), S.prefs.effort);
  const openNow = s.is_live && s.bridge_url;
  $("#tx-go").textContent = openNow ? t("열기") : t("이어가기");
  $("#tx-go").dataset.kind = openNow ? "open" : "resume";
  $("#tx-opts").hidden = !!openNow;
  renderAttach();
  openSheet("tx");
  await loadTranscript();
}
async function loadTranscript() {
  if (!TX) return;
  const cur = TX;
  try {
    const d = await apiM(cur.mid, `transcript?sessionId=${encodeURIComponent(cur.s.session_id)}${cur.agent === "codex" ? "&agent=codex" : ""}`);
    if (TX !== cur) return;
    if (d.error) throw new Error(d.error);
    renderTranscript(d);
  } catch (e) {
    // a session that has just started has written nothing to read yet
    if (TX === cur) $("#tx-body").innerHTML = `<div class="empty">${esc(cur.s.msg_count ? e.message : t("아직 대화 기록이 없습니다"))}</div>`;
  }
}
function renderTranscript(d) {
  const bot = TX.agent === "codex" ? "Codex" : "Claude";
  if (d.title) $("#tx-title").textContent = d.title;
  $("#tx-count").textContent = (lang() === "en" ? `${d.total} total · ${d.messages.length} recent` : `총 ${d.total}개 · 최근 ${d.messages.length}개`)
    + (d.model ? ` · ${shortModel(d.model)}` : "");
  TX.msgs = d.messages;
  const body = $("#tx-body");
  body.innerHTML = d.messages.length ? d.messages.map((x, i) => `<div class="msg ${x.role === "user" ? "user" : "assistant"}">
      <div class="who"><span>${x.role === "user" ? esc(t("나")) : bot}${x.ts ? " · " + esc(new Date(x.ts).toLocaleString()) : ""}</span>
        <button class="rw" data-act="tx-rewind" data-i="${i}" title="${esc(t("여기서 되감아 새 세션으로 이어가기"))}">↶</button></div>
      <div class="bubble">${esc(x.text)}</div></div>`).join("") : `<div class="empty">${esc(t("표시할 대화가 없습니다"))}</div>`;
  body.scrollTop = body.scrollHeight;
}
on("tx-close", () => closeSheet("tx"));
on("tx-go", async (d, el) => {
  if (!TX) return;
  const { mid, s } = TX;
  if (el.dataset.kind === "open") { window.open(s.bridge_url, "_blank"); return; }
  const model = $("#tx-model").value || S.prefs.model, effort = $("#tx-effort").value || S.prefs.effort;
  closeSheet("tx");
  resume(mid, s.cwd, s.session_id, false, model, effort);
});
on("tx-more", () => {
  if (!TX) return;
  const { mid, s, agent } = TX;
  const model = () => $("#tx-model").value || S.prefs.model, effort = () => $("#tx-effort").value || S.prefs.effort;
  menu(s.title || "", [
    agent === "claude" ? { icon: "⑂", label: t("갈라서 새 세션 (Fork)"), act: () => { closeSheet("tx"); resume(mid, s.cwd, s.session_id, true, model(), effort()); } } : undefined,
    agent === "claude" && s.is_live && s.bridge_url ? { icon: "▶", label: t("이어가기"), act: () => { closeSheet("tx"); resume(mid, s.cwd, s.session_id, false, model(), effort()); } } : undefined,
    agent === "codex" ? { icon: "⌨", label: t("터미널에서 열기"), act: () => { closeSheet("tx"); openTerm(mid, s); } } : undefined,
    { icon: "📋", label: t("터미널 명령 복사"), act: () => copyTermCmd(mid, s) },
    { icon: "📁", label: t("폴더 보기"), note: baseName(s.cwd), act: () => go(folderHash(mid, s.cwd)) },
    agent === "codex" ? { icon: "⇆", label: t("Claude 새 세션으로 이어가기"), act: () => handoff("claude") }
      : S.prefs.showCodex ? { icon: "⇆", label: t("Codex 새 세션으로 이어가기"), act: () => handoff("codex") } : undefined,
  ]);
});
on("tx-rewind", d => handoff(TX && TX.agent, +d.i));
async function handoff(toAgent, upToIndex) {
  if (!TX) return;
  const cur = TX, { mid, s, agent } = cur, rewind = toAgent === agent;
  if (!await confirmDlg(rewind ? t("이 시점으로 되감아 새 세션을 만듭니다. 진행할까요?")
    : t("이 대화를 다른 에이전트의 새 세션으로 이어갑니다. 진행할까요?"))) return;
  const payload = { sessionId: s.session_id, fromAgent: agent, toAgent, cwd: s.cwd };
  if (Number.isInteger(upToIndex)) {
    payload.upToIndex = upToIndex;
    const m = cur.msgs[upToIndex]; if (m && m.ts) payload.upToTs = m.ts;
  }
  const tab = toAgent === "claude" ? preTab(t("세션 여는 중…")) : null;
  busy(rewind ? t("되감는 중…") : t("에이전트 전환 중…"));
  try {
    const r = await apiM(mid, "handoff", post(payload));
    if (!r.ok && !r.token) throw new Error(r.error || "unknown");
    if (toAgent === "codex") {
      toast(t("완료 — 새 Codex 세션")); changed(mid);
      closeSheet("tx"); await settled();
      return openTranscript(mid, { session_id: r.sessionId, cwd: s.cwd, agent: "codex", title: s.title });
    }
    for (let i = 0; i < 40; i++) {
      await sleep(1500);
      const st = await apiM(mid, `launch?token=${encodeURIComponent(r.token)}`);
      if (st.state === "ready") { tab.go(st.url); toast(t("완료 — 새 Claude 세션")); closeSheet("tx"); changed(mid); return; }
      if (st.state === "failed") throw new Error(st.error || "unknown");
    }
    throw new Error(t("시간 초과 — 로그인이나 폴더 신뢰 확인이 필요할 수 있습니다"));
  } catch (e) { if (tab) tab.close(); toast(t("실패: ") + e.message, 6000); } finally { idle(); }
}

// codex chat in the sheet
function renderAttach() {
  const box = $("#tx-attach"), a = (TX && TX.attachments) || [];
  box.hidden = !a.length;
  box.innerHTML = a.map((x, i) => `<span class="chip">🖼 ${esc(x.name)} <button class="x" data-act="tx-unattach" data-i="${i}">✕</button></span>`).join("");
}
on("tx-unattach", d => { if (TX) { TX.attachments.splice(+d.i, 1); renderAttach(); } });
on("tx-attach", () => $("#tx-file").click());
async function attachImage(file) {
  if (!file || !TX) return;
  const cur = TX;
  const b64 = await new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result.split(",", 2)[1]); r.readAsDataURL(file); });
  toast(t("이미지 업로드 중…"));
  try {
    const r = await apiM(cur.mid, "upload", post({ filename: file.name || "pasted.png", data: b64 }));
    if (!r.ok) return toast(t("업로드 실패: ") + (r.error || ""));
    cur.attachments.push({ name: file.name || "pasted.png", path: r.path });
    if (TX === cur) renderAttach();
    toast(t("이미지 첨부됨"));
  } catch (e) { fail(e); }
}
export function wireTranscript() {
  $("#tx-file").addEventListener("change", ev => { for (const f of ev.target.files) attachImage(f); ev.target.value = ""; });
  $("#tx-input").addEventListener("paste", ev => {
    for (const it of (ev.clipboardData || {}).items || [])
      if (it.type.startsWith("image/")) { attachImage(it.getAsFile()); ev.preventDefault(); }
  });
}
async function txSend() {
  if (!TX) return;
  const cur = TX, inp = $("#tx-input"), msg = inp.value.trim(), imgs = cur.attachments.map(a => a.path);
  if (!msg && !imgs.length) return;
  inp.value = ""; inp.disabled = true;
  busy(t("Codex 응답 대기 중… 몇 분 걸릴 수 있습니다"));
  $("#tx-body").insertAdjacentHTML("beforeend", `<div class="msg user"><div class="who"><span>${esc(t("나"))}</span></div>
    <div class="bubble">${esc(msg || t("(이미지)"))}${imgs.length ? ` 🖼×${imgs.length}` : ""}</div></div>`);
  $("#tx-body").scrollTop = $("#tx-body").scrollHeight;
  try {
    const r = await apiM(cur.mid, "run", post({ agent: "codex", cwd: cur.s.cwd, resumeId: cur.s.session_id,
      prompt: msg || t("첨부한 이미지를 봐줘"), images: imgs }));
    if (!r.ok) toast(t("실패: ") + (r.error || "unknown"));
    cur.attachments = [];
    if (TX === cur) { renderAttach(); await loadTranscript(); }
  } catch (e) { fail(e); }
  idle(); inp.disabled = false; inp.focus();
}
on("tx-send", txSend);
