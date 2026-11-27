// What is on the page: the machine/folder tree, the "now" screen, one folder's
// sessions, and search.
import { t } from "./i18n.js";
import {
  $, S, esc, mById, usable, reachable, osIcon, baseName, shortPath, relTime, api, apiM, post, withCx, toast, fail,
  confirmDlg, on, menu, openSheet, closeSheet, onSheetClose, go, folderHash, changed,
  pins, setPins, topFolders, toggleTopFolder, topSessions,
} from "./core.js";
import { sessionRow, stateOf, newSession } from "./sessions.js";

// ---- loading ---------------------------------------------------------------
export async function loadMachines() {
  S.machines = (await api("machines")).machines || [];
}
export async function loadFolders(mid) {
  try {
    const r = await apiM(mid, withCx("folders"));
    const rows = r.folders || [], have = new Set(rows.map(f => f.cwd));
    for (const p of pins(mid)) if (!have.has(p)) rows.push({ cwd: p, session_count: 0, last_activity: 0 });
    S.folders[mid] = rows;
    delete S.folderErr[mid];
    if (r.activeAccount !== undefined) S.acct[mid] = r.activeAccount;
  } catch (e) { S.folders[mid] = []; S.folderErr[mid] = e.message; }
}
// An agent older than /live and /recent answers 404; the same lists are then
// put together from the per-folder calls it does have.
async function sessionsOf(mid, cwd) {
  const r = await apiM(mid, withCx(`sessions?cwd=${encodeURIComponent(cwd)}`));
  if (r.activeAccount !== undefined) S.acct[mid] = r.activeAccount;
  return r.sessions || [];
}
export async function loadLive(mid) {
  try {
    S.live[mid] = (await apiM(mid, "live")).sessions || [];
  } catch (e) {
    if (e.status !== 404) return;                // offline for a moment: keep what we had
    const rows = [];
    for (const f of (S.folders[mid] || []).filter(f => f.live))
      try { rows.push(...(await sessionsOf(mid, f.cwd)).filter(s => s.is_live)); } catch (e2) { /* skip the folder */ }
    S.live[mid] = rows;
  }
}
export async function loadRecent(mid) {
  try {
    S.recent[mid] = (await apiM(mid, "recent?limit=15")).sessions || [];
  } catch (e) {
    if (e.status !== 404) return;
    const rows = [], newest = [...(S.folders[mid] || [])].sort((a, b) => (b.last_activity || 0) - (a.last_activity || 0)).slice(0, 3);
    for (const f of newest) try { rows.push(...await sessionsOf(mid, f.cwd)); } catch (e2) { /* skip */ }
    S.recent[mid] = rows.sort((a, b) => (b.last_activity || 0) - (a.last_activity || 0)).slice(0, 15);
  }
}
export async function loadHerdr(mid) {
  try {
    const h = await apiM(mid, "herdr");
    S.herdr[mid] = h && h.running ? (h.agents || []) : [];
  } catch (e) { S.herdr[mid] = []; }
}

// ---- derived ---------------------------------------------------------------
// herdr panes CSM has no session row for: a folder-trust prompt shown before
// the session exists, an agent CSM does not read.
const loosePanes = () => reachable().flatMap(m => (S.herdr[m.id] || []).filter(a => !a.known).map(a => ({ a, mid: m.id })));
export function waitingCount() {
  const sess = reachable().flatMap(m => S.live[m.id] || []).filter(s => (stateOf(s) || {}).k === "wait").length;
  return sess + loosePanes().filter(x => x.a.status === "blocked").length;
}

// ---- rail: machines and folders -------------------------------------------
const expanded = new Set();          // machine ids whose folder list is fully open
let railFilter = "", ACTIVE = null;  // ACTIVE: {mid, cwd} of the folder on screen
export const setActiveFolder = f => { ACTIVE = f; };
const SHOWN = 5;

export function renderRail() {
  const terms = railFilter.split(/\s+/).filter(Boolean);
  let any = false;
  const html = S.machines.map(m => {
    const ok = m.online && m.agentReady, down = ok && !!S.folderErr[m.id];
    const tops = topFolders(m.id);
    let rows = [...(S.folders[m.id] || [])].map(f => ({ ...f, top: tops.has(f.cwd) }))
      .sort((a, b) => (b.top - a.top) || ((b.last_activity || 0) - (a.last_activity || 0)));
    if (terms.length) rows = rows.filter(f => terms.every(w => f.cwd.toLowerCase().includes(w)));
    if (terms.length && !rows.length) return "";
    any = true;
    const open = expanded.has(m.id) || terms.length > 0;
    const hidden = rows.filter((f, i) => i >= SHOWN && !f.top).length;
    const shown = open ? rows : rows.filter((f, i) => i < SHOWN || f.top);
    const agents = S.herdr[m.id] || [], blocked = agents.filter(a => a.status === "blocked").length;
    const chips = [
      !m.online ? `<span class="chip off">${esc(t("오프라인"))}</span>` : !m.agentReady ? `<span class="chip off">${esc(t("에이전트 없음"))}</span>`
        : down ? `<span class="chip off" title="${esc(S.folderErr[m.id])}">${esc(t("연결 안 됨"))}</span>` : "",
      ok && S.acct[m.id] ? `<span class="chip acct" title="${esc(t("이 머신이 쓰는 계정"))}">👤 ${esc(S.acct[m.id])}</span>` : "",
      agents.length ? `<span class="chip herdr${blocked ? " wait" : ""}" title="herdr">herdr ${agents.length}${blocked ? " · ⚠" + blocked : ""}</span>` : "",
    ].join("");
    const body = !ok || down ? ""
      : !rows.length ? `<div class="empty sm">${esc(t("폴더 없음 — ＋로 추가"))}</div>`
      : shown.map(f => folderRow(m.id, f)).join("")
        + (hidden && !terms.length ? `<button class="more" data-act="rail-more" data-mid="${esc(m.id)}">${open ? esc(t("접기")) : `${esc(t("더보기"))} (${hidden})`}</button>` : "");
    return `<section class="mach${ok && !down ? "" : " off"}">
      <div class="mach-head">
        <span class="mach-name" title="${esc(m.name)}">${osIcon(m.os)} ${esc(m.name)}</span>
        <span class="mach-chips">${chips}</span>
        ${ok && !down ? `<button class="icon" data-act="folder-add" data-mid="${esc(m.id)}" title="${esc(t("폴더 추가"))}" aria-label="${esc(t("폴더 추가"))}">＋</button>` : ""}
        <button class="icon" data-act="mach-menu" data-mid="${esc(m.id)}" title="${esc(t("더 보기"))}" aria-label="${esc(t("더 보기"))}">⋯</button>
      </div>${body}</section>`;
  }).join("");
  $("#rail-tree").innerHTML = html || `<div class="empty sm">${esc(terms.length && !any ? t("검색 결과 없음") : t("머신이 없습니다 — 설정에서 추가하세요"))}</div>`;
}
function folderRow(mid, f) {
  const active = ACTIVE && ACTIVE.mid === mid && ACTIVE.cwd === f.cwd;
  const meta = f.session_count ? `${f.session_count}${t("개")} · ${relTime(f.last_activity)}` : t("추가됨");
  return `<div class="frow${active ? " active" : ""}">
    <button class="frow-main" data-act="folder-open" data-mid="${esc(mid)}" data-cwd="${esc(f.cwd)}" title="${esc(f.cwd)}">
      <span class="frow-name">${f.top ? "📌 " : ""}${esc(shortPath(f.cwd))}</span>
      <span class="frow-meta">${esc(meta)}${f.codex_count ? " · codex" : ""}</span>
    </button>
    ${f.live ? `<span class="pill live" title="${esc(t("실행 중"))}">● ${f.live}</span>` : ""}
    <button class="icon" data-act="folder-menu" data-mid="${esc(mid)}" data-cwd="${esc(f.cwd)}" title="${esc(t("더 보기"))}" aria-label="${esc(t("더 보기"))}">⋯</button>
  </div>`;
}
on("rail-filter", (d, el) => { railFilter = el.value.trim().toLowerCase(); renderRail(); });
on("rail-more", d => { expanded.has(d.mid) ? expanded.delete(d.mid) : expanded.add(d.mid); renderRail(); });
on("folder-open", d => go(folderHash(d.mid, d.cwd)));
on("folder-menu", d => folderMenu(d.mid, d.cwd));
function folderMenu(mid, cwd) {
  const f = (S.folders[mid] || []).find(x => x.cwd === cwd) || { cwd, session_count: 0 };
  const top = topFolders(mid).has(cwd), pinned = pins(mid).includes(cwd);
  menu(cwd, [
    { icon: "＋", label: t("새 세션"), act: () => newSession(mid, cwd) },
    { icon: "📌", label: top ? t("상단 고정 해제") : t("상단 고정"), act: () => { toggleTopFolder(mid, cwd); renderRail(); } },
    pinned ? { icon: "✕", label: t("목록에서 제거"), act: () => { setPins(mid, pins(mid).filter(p => p !== cwd)); changed(mid); } } : undefined,
    null,
    { icon: "🗑", label: t("이 폴더 세션 전체 삭제"), danger: true, disabled: !f.session_count, act: () => deleteFolder(mid, cwd, f.session_count) },
  ]);
}
async function deleteFolder(mid, cwd, count) {
  const msg = `${t("이 폴더의 세션을 모두 삭제할까요?")} (${count})\n${cwd}\n\n${t("실행 중인 세션은 건너뜁니다. 되돌릴 수 없습니다.")}`;
  if (!await confirmDlg(msg, { ok: t("삭제"), danger: true })) return;
  try {
    const r = await apiM(mid, "folder/delete", post({ cwd }));
    toast(`${t("삭제")} ${r.deleted} · ${t("건너뜀")} ${r.skipped_live}`);
    changed(mid);
  } catch (e) { fail(e); }
}

// ---- home: now -------------------------------------------------------------
let moreRecent = false, lastHome = "";
const section = (title, n, rows, cls = "") => rows.length
  ? `<section class="block ${cls}"><h3>${esc(title)}${n ? ` <span class="count">${n}</span>` : ""}</h3>${rows.join("")}</section>` : "";
function paneRow({ a, mid }) {
  const m = mById(mid), wait = a.status === "blocked";
  const label = wait ? t("응답 필요") : a.status === "working" ? t("작업 중") : t("대기 중");
  const data = `data-act="herdr-screen" data-mid="${esc(mid)}" data-session="${esc(a.session || "")}" data-pane="${esc(a.pane_id)}"`;
  return `<div class="srow ${wait ? "wait" : a.status === "working" ? "busy" : "idle"}">
    <button class="srow-main" ${data}>
      <span class="dot ${wait ? "wait" : a.status === "working" ? "busy" : "idle"}"></span>
      <span class="srow-text"><span class="srow-title">${esc(a.agent || "agent")}${a.name ? " · " + esc(a.name) : ""}</span>
        <span class="srow-sub"><span class="st ${wait ? "wait" : "idle"}">${esc(label)}</span> · ${osIcon(m.os)} ${esc(m.name || mid)} · ${esc(baseName(a.cwd))} · herdr ${esc(a.pane_id)}</span></span>
    </button>
    <div class="srow-side"><button class="btn sm" ${data}>${esc(t("화면 보기"))}</button></div></div>`;
}
export function renderHome(force) {
  const ms = reachable();
  const live = ms.flatMap(m => (S.live[m.id] || []).map(s => ({ s, mid: m.id })));
  const kind = x => (stateOf(x.s) || {}).k;
  const byTime = (a, b) => (b.s.last_activity || 0) - (a.s.last_activity || 0);
  const waiting = live.filter(x => kind(x) === "wait").sort(byTime);
  const running = live.filter(x => kind(x) !== "wait").sort((a, b) => (kind(b) === "busy") - (kind(a) === "busy") || byTime(a, b));
  const panes = loosePanes();
  const liveIds = new Set(live.map(x => x.s.session_id)), tops = topSessions();
  const recentAll = ms.flatMap(m => (S.recent[m.id] || []).map(s => ({ s, mid: m.id })))
    .filter(x => !x.s.is_live && !liveIds.has(x.s.session_id))
    .sort((a, b) => (tops.has(b.s.session_id) - tops.has(a.s.session_id)) || byTime(a, b));
  const recent = recentAll.slice(0, moreRecent ? 30 : 6);
  const row = x => sessionRow(x.s, x.mid, { place: true, pinned: tops.has(x.s.session_id) });
  const strip = S.machines.map(m => {
    const ok = m.online && m.agentReady && !S.folderErr[m.id], n = (S.live[m.id] || []).length;
    return `<span class="mchip${ok ? "" : " off"}">${osIcon(m.os)} ${esc(m.name)}${ok ? (n ? ` <b>● ${n}</b>` : "") : ` · ${esc(t("연결 안 됨"))}`}</span>`;
  }).join("");
  const usageStrip = accountUsageStrip();
  const waitRows = [...waiting.map(row), ...panes.filter(x => x.a.status === "blocked").map(paneRow)];
  const runRows = [...running.map(row), ...panes.filter(x => x.a.status !== "blocked").map(paneRow)];
  const html = `<div class="page">
    <div class="page-head"><h2>${esc(t("지금"))}</h2><span class="grow"></span>
      <button class="btn primary" data-act="new-anywhere">${esc(t("＋ 새 세션"))}</button>
      <button class="icon" data-act="refresh" title="${esc(t("새로고침"))}" aria-label="${esc(t("새로고침"))}">↻</button></div>
    ${usageStrip}
    <div class="strip">${strip}</div>
    ${section(t("응답 필요"), waitRows.length, waitRows, "wait")}
    ${section(t("실행 중"), runRows.length, runRows)}
    ${!waitRows.length && !runRows.length ? `<div class="empty">${esc(S.loaded ? t("실행 중인 세션이 없습니다.") : t("불러오는 중…"))}</div>` : ""}
    ${section(t("최근"), 0, recent.map(row))}
    ${recentAll.length > 6 ? `<button class="more" data-act="home-more">${moreRecent ? esc(t("접기")) : esc(t("더보기"))}</button>` : ""}
  </div>`;
  // the list is redrawn on a timer; leave the page alone when nothing changed
  if (!force && html === lastHome && $("#view").dataset.view === "home") return;
  lastHome = html;
  $("#view").dataset.view = "home";
  $("#view").innerHTML = html;
}
on("home-more", () => { moreRecent = !moreRecent; renderHome(true); });

// ---- plan usage per Claude account (top of the Now page) ---------------------
// One card per login (the same login on several machines shares one quota):
// 5-hour, weekly and weekly Fable use, each with the time left to its reset.
let USAGE = null, usageAt = 0, usageBusy = false;
function loadUsage() {
  if (usageBusy || Date.now() - usageAt < 60000) return;
  usageBusy = true;
  api("usage").then(r => { USAGE = r.accounts || []; usageAt = Date.now(); renderHome(true); })
    .catch(() => { usageAt = Date.now(); })
    .finally(() => { usageBusy = false; });
}
function resetIn(ts) {
  if (!ts) return "";
  const s = Math.floor(ts - Date.now() / 1000);
  if (s <= 0) return t("곧");
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d}d${h}h` : (h ? `${h}h${String(m).padStart(2, "0")}m` : `${m}m`);
}
function gauge(label, p, ts) {
  if (p == null) return "";
  const cls = p >= 90 ? "bad" : p >= 70 ? "warn" : "ok";
  return `<span class="ugauge ${cls}"><span class="ulabel">${esc(label)}</span><span class="ubar"><i style="width:${Math.min(100, p)}%"></i></span><b>${p}%</b><span class="muted">${esc(resetIn(ts))}</span></span>`;
}
function accountUsageStrip() {
  loadUsage();
  if (!USAGE || !USAGE.length) return "";
  const cards = USAGE.map(a => {
    const u = a.usage || {}, who = `${esc((a.email || "").split("@")[0])}<span class="muted"> · ${esc(a.orgName || "")}</span>`;
    const where = (a.machines || []).map(m => m.name).join(", ");
    const body = u.ok
      ? gauge(t("5시간"), u.session, u.session_reset_ts) + gauge(t("주간"), u.week, u.week_reset_ts) + (u.fable_unknown ? "" : gauge("Fable", u.fable, u.fable_reset_ts))
      : `<span class="muted">${esc(t("사용량 못 읽음"))}${u.error ? ": " + esc(u.error) : ""}</span>`;
    return `<div class="ucard" title="${esc(a.email || "")} · ${esc(where)}"><div class="ucard-who">${who}</div><div class="ucard-g">${body}</div></div>`;
  }).join("");
  return `<div class="ustrip">${cards}</div>`;
}

// "new session" with no folder in hand: offer the folders last worked in
let whereRows = [];
on("new-anywhere", () => {
  $("#where-q").value = "";
  renderWhere("");
  openSheet("where");
});
function renderWhere(q) {
  const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
  whereRows = reachable().flatMap(m => (S.folders[m.id] || []).map(f => ({ mid: m.id, f })))
    .filter(x => terms.every(w => x.f.cwd.toLowerCase().includes(w)))
    .sort((a, b) => (b.f.last_activity || 0) - (a.f.last_activity || 0)).slice(0, 15);
  $("#where-list").innerHTML = whereRows.map((x, i) => {
    const m = mById(x.mid);
    return `<button class="dir" data-act="where-pick" data-i="${i}" title="${esc(x.f.cwd)}"><span>📁</span>
      <span class="dir-name">${esc(shortPath(x.f.cwd))}<small>${osIcon(m.os)} ${esc(m.name)} · ${esc(relTime(x.f.last_activity) || t("추가됨"))}</small></span></button>`;
  }).join("") || `<div class="empty sm">${esc(t("검색 결과 없음"))}</div>`;
}
on("where-filter", (d, el) => renderWhere(el.value));
on("where-pick", async d => {
  const x = whereRows[+d.i]; if (!x) return;
  closeSheet("where");
  newSession(x.mid, x.f.cwd);
});
on("where-cancel", () => closeSheet("where"));

// ---- one folder ------------------------------------------------------------
let FV = null, fvSeq = 0, fvTimer = null;
export function renderFolder(mid, cwd) {
  FV = { mid, cwd, q: "" };
  const m = mById(mid);
  $("#view").dataset.view = "folder";
  $("#view").innerHTML = `<div class="page">
    <div class="page-head">
      <button class="icon back" data-act="nav-browse" aria-label="${esc(t("뒤로"))}">←</button>
      <div class="titles"><div class="over">${osIcon(m.os)} ${esc(m.name || mid)}</div><h2 class="path">${esc(cwd)}</h2></div>
      <button class="btn primary" data-act="folder-new">${esc(t("＋ 새 세션"))}</button>
      <button class="icon" data-act="folder-menu" data-mid="${esc(mid)}" data-cwd="${esc(cwd)}" aria-label="${esc(t("더 보기"))}">⋯</button>
    </div>
    <input class="field" id="fv-q" type="search" spellcheck="false" autocomplete="off" data-input="folder-search"
      placeholder="${esc(t("이 폴더에서 검색 (제목·대화 내용)"))}">
    <div id="fv-list"><div class="empty">${esc(t("불러오는 중…"))}</div></div></div>`;
  loadFolderList();
}
export async function loadFolderList(quiet) {
  if (!FV || !$("#fv-list")) return;
  const { mid, cwd, q } = FV, seq = ++fvSeq, box = $("#fv-list");
  if (!quiet) box.innerHTML = `<div class="empty">${esc(q ? t("검색 중…") : t("불러오는 중…"))}</div>`;
  let rows;
  try {
    const r = await apiM(mid, q ? `search?cwd=${encodeURIComponent(cwd)}&q=${encodeURIComponent(q)}` : withCx(`sessions?cwd=${encodeURIComponent(cwd)}`));
    rows = r.sessions || [];
    if (r.activeAccount !== undefined) S.acct[mid] = r.activeAccount;
  } catch (e) { if (seq === fvSeq) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (seq !== fvSeq || !$("#fv-list")) return;          // a newer query, or another view, took over
  const tops = topSessions();
  rows.sort((a, b) => tops.has(b.session_id) - tops.has(a.session_id));   // pinned first, else the agent's order
  box.innerHTML = rows.map(s => sessionRow(s, mid, { detail: true, pinned: tops.has(s.session_id) })).join("")
    || `<div class="empty">${esc(q ? t("검색 결과 없음") : t("세션이 없습니다. ＋ 새 세션으로 시작하세요."))}</div>`;
}
on("folder-search", (d, el) => {
  if (!FV) return;
  FV.q = el.value.trim();
  clearTimeout(fvTimer); fvTimer = setTimeout(() => loadFolderList(), 300);
});
on("folder-new", () => FV && newSession(FV.mid, FV.cwd));
export const currentFolder = () => $("#view").dataset.view === "folder" ? FV : null;

// ---- search ----------------------------------------------------------------
// Folders match as you type (they are already loaded); conversations are
// searched by each machine's own agent, in parallel, a moment after typing stops.
let SQ = "", sqSeq = 0, sqTimer = null;
export function renderSearch(q) {
  SQ = q || "";
  $("#view").dataset.view = "search";
  $("#view").innerHTML = `<div class="page">
    <div class="page-head"><h2>${esc(t("검색"))}</h2></div>
    <input class="field" id="sq" type="search" spellcheck="false" autocomplete="off" data-input="search-type" data-enter="search-now"
      placeholder="${esc(t("폴더 이름, 세션 제목, 대화 내용"))}" value="${esc(SQ)}">
    <div id="sq-folders"></div><div id="sq-status" class="empty sm"></div><div id="sq-results"></div></div>`;
  const inp = $("#sq");
  if (!matchMedia("(max-width:860px)").matches || !SQ) inp.focus();
  searchFolders(); if (SQ) searchSessions();
}
function searchFolders() {
  const terms = SQ.toLowerCase().split(/\s+/).filter(Boolean), box = $("#sq-folders");
  if (!box) return;
  if (!terms.length) { box.innerHTML = ""; return; }
  const hits = reachable().flatMap(m => (S.folders[m.id] || []).map(f => ({ mid: m.id, f })))
    .filter(x => terms.every(w => x.f.cwd.toLowerCase().includes(w)))
    .sort((a, b) => (b.f.last_activity || 0) - (a.f.last_activity || 0)).slice(0, 8);
  box.innerHTML = hits.length ? `<section class="block"><h3>${esc(t("폴더"))} <span class="count">${hits.length}</span></h3>` + hits.map(x => {
    const m = mById(x.mid);
    return `<button class="dir" data-act="folder-open" data-mid="${esc(x.mid)}" data-cwd="${esc(x.f.cwd)}" title="${esc(x.f.cwd)}"><span>📁</span>
      <span class="dir-name">${esc(shortPath(x.f.cwd))}<small>${osIcon(m.os)} ${esc(m.name)} · ${x.f.session_count || 0}${esc(t("개"))}</small></span>
      ${x.f.live ? `<span class="pill live">● ${x.f.live}</span>` : ""}</button>`;
  }).join("") + `</section>` : "";
}
async function searchSessions() {
  const q = SQ.trim(), seq = ++sqSeq, status = $("#sq-status"), host = $("#sq-results");
  if (!status) return;
  host.innerHTML = "";
  if (q.length < 2) { status.textContent = ""; return; }
  history.replaceState(history.state, "", "#/search/" + encodeURIComponent(q));
  const targets = reachable();
  if (!targets.length) { status.textContent = t("검색할 수 있는 머신이 없습니다"); return; }
  let done = 0, total = 0;
  const tick = () => { if (seq === sqSeq) status.textContent = `${t("대화 검색")} · ${done}/${targets.length} ${t("머신")} · ${total}${t("건")}`; };
  tick();
  await Promise.all(targets.map(async m => {
    let r;
    try { r = await apiM(m.id, `search-all?q=${encodeURIComponent(q)}`); } catch (e) { r = { error: e.message }; }
    if (seq !== sqSeq || !host.isConnected) return;
    done++;
    const rows = r.sessions || [];
    total += rows.length;
    if (rows.length || r.error) host.insertAdjacentHTML("beforeend", `<section class="block"><h3>${osIcon(m.os)} ${esc(m.name)}
        <span class="count">${r.error ? esc(r.error) : rows.length}</span>${r.truncated ? ` <span class="chip" title="${esc(t("결과가 많아 일부만 표시합니다"))}">${esc(t("일부만"))}</span>` : ""}</h3>
      ${rows.map(s => `<div class="gpath">${esc(s.cwd || "")}</div>` + sessionRow(s, m.id, {})).join("")}</section>`);
    tick();
  }));
  if (seq === sqSeq && total === 0) status.textContent = t("대화 검색 결과 없음");
}
on("search-type", (d, el) => {
  SQ = el.value;
  searchFolders();
  clearTimeout(sqTimer); sqTimer = setTimeout(searchSessions, 600);
});
on("search-now", () => { clearTimeout(sqTimer); searchSessions(); });

// ---- herdr screen ----------------------------------------------------------
let HS = null;
onSheetClose("hscr", () => { HS = null; });
on("herdr-screen", d => {
  HS = { mid: d.mid, session: d.session || "", pane: d.pane };
  $("#hscr-title").textContent = `${mById(d.mid).name || d.mid} · herdr ${HS.session ? HS.session + " · " : ""}${HS.pane}`;
  openSheet("hscr");
  loadScreen();
});
async function loadScreen() {
  if (!HS) return;
  const cur = HS, pre = $("#hscr-text");
  pre.textContent = t("불러오는 중…");
  try {
    const r = await apiM(cur.mid, `herdr/screen?session=${encodeURIComponent(cur.session)}&pane=${encodeURIComponent(cur.pane)}&lines=40`);
    if (HS !== cur) return;
    pre.textContent = r.text || "";
    pre.scrollTop = pre.scrollHeight;
  } catch (e) { if (HS === cur) pre.textContent = t("화면을 읽지 못했습니다: ") + e.message; }
}
on("hscr-reload", loadScreen);
on("hscr-close", () => closeSheet("hscr"));
