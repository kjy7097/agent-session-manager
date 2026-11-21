// Shared plumbing: state, the two APIs (control plane and a machine's agent
// through it), and the small UI pieces every view uses.
import { t } from "./i18n.js";

export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];
export const sleep = ms => new Promise(r => setTimeout(r, ms));
export const esc = s => String(s ?? "").replace(/[&<>"']/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---- state -----------------------------------------------------------------
export const S = {
  machines: [],
  folders: {},      // machine id -> folder rows (pins merged in)
  folderErr: {},    // machine id -> why its folders could not be read
  acct: {},         // machine id -> account new sessions start under
  herdr: {},        // machine id -> herdr agents
  live: {},         // machine id -> sessions running now
  recent: {},       // machine id -> sessions last active
  prefs: { model: "", effort: "high", showCodex: false },
};
export const mById = id => S.machines.find(m => m.id === id) || {};
export const usable = () => S.machines.filter(m => m.online && m.agentReady);
// usable and answering: the registry lists a machine as online before anyone
// has asked it anything, so a machine that is off is only known by its error
export const reachable = () => usable().filter(m => !S.folderErr[m.id]);
export const osIcon = os => os === "windows" ? "🖥️" : os === "macos" ? "🍎" : os === "linux" ? "🐧" : "💻";

// ---- formatting ------------------------------------------------------------
export const parts = p => String(p || "").split(/[\\/]/).filter(Boolean);
export const baseName = p => parts(p).pop() || p || "";
export const shortPath = p => { const a = parts(p); return a.length > 2 ? "…/" + a.slice(-2).join("/") : p; };
export const shortModel = m => (m || "").replace(/^claude-/, "").replace(/-\d{8}$/, "");
export const fmtSize = b => b == null ? "" : b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(1) + " KB"
  : b < 1073741824 ? (b / 1048576).toFixed(1) + " MB" : (b / 1073741824).toFixed(1) + " GB";
export function relTime(sec) {
  if (!sec) return "";
  const d = Date.now() / 1000 - sec;
  if (d < 60) return t("방금");
  if (d < 3600) return Math.floor(d / 60) + t("분 전");
  if (d < 86400) return Math.floor(d / 3600) + t("시간 전");
  if (d < 86400 * 7) return Math.floor(d / 86400) + t("일 전");
  return new Date(sec * 1000).toLocaleDateString();
}

// ---- api -------------------------------------------------------------------
async function readJson(r) {
  const txt = await r.text();
  let j;
  try { j = JSON.parse(txt); } catch (e) { j = { error: txt || r.statusText }; }
  if (!r.ok && j && j.error) { const err = new Error(j.error); err.status = r.status; throw err; }
  return j;
}
export const post = body => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
export const api = async (path, opts) => readJson(await fetch("/api/" + path, opts));
export const apiM = async (mid, path, opts) =>
  readJson(await fetch(`/api/m/${encodeURIComponent(mid)}/${path}`, opts));
// Codex sessions stay out of listings unless the user asked for them: listing
// them makes the agent read every rollout on the machine.
export const withCx = path => S.prefs.showCodex ? path : path + (path.includes("?") ? "&" : "?") + "codex=0";

// ---- local preferences (pins) ----------------------------------------------
const lsGet = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || "null") ?? d; } catch (e) { return d; } };
const lsSet = (k, v) => localStorage.setItem(k, JSON.stringify(v));
export const pins = mid => lsGet("csm.pins." + mid, []);
export const setPins = (mid, a) => lsSet("csm.pins." + mid, [...new Set(a)]);
export const topFolders = mid => new Set(lsGet("csm.topf." + mid, []));
export function toggleTopFolder(mid, cwd) {
  const s = topFolders(mid); s.has(cwd) ? s.delete(cwd) : s.add(cwd); lsSet("csm.topf." + mid, [...s]);
}
export const topSessions = () => new Set(lsGet("csm.tops", []));
export function toggleTopSession(sid) {
  const s = topSessions(); s.has(sid) ? s.delete(sid) : s.add(sid); lsSet("csm.tops", [...s]);
}

// ---- toast / busy overlay --------------------------------------------------
export function toast(msg, ms = 3000) {
  const el = $("#toast");
  el.textContent = msg; el.classList.add("show");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("show"), ms);
}
export const fail = e => toast(t("오류: ") + (e && e.message || e));
export function busy(msg) {
  $("#busy-msg").textContent = msg || t("처리 중…");
  $("#busy").classList.add("show");
}
export const idle = () => $("#busy").classList.remove("show");

export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* http page: no clipboard API */ }
  try {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    const ok = document.execCommand("copy"); ta.remove();
    return ok;
  } catch (e) { return false; }
}

// ---- confirm / prompt ------------------------------------------------------
let dlgDone = null, dlgIsPrompt = false;
function openDlg(title, msg, isPrompt, def, okLabel, danger) {
  return new Promise(res => {
    dlgDone = res; dlgIsPrompt = isPrompt;
    $("#dlg-title").textContent = title;
    $("#dlg-msg").textContent = msg;
    $("#dlg-inwrap").hidden = !isPrompt;
    const inp = $("#dlg-input"); inp.value = def || "";
    const ok = $("#dlg-ok");
    ok.textContent = okLabel || t("확인");
    ok.className = danger ? "btn danger-fill" : "btn primary";
    $("#dlg").classList.add("show");
    setTimeout(() => (isPrompt ? (inp.focus(), inp.select()) : ok.focus()), 40);
  });
}
function closeDlg(v) {
  $("#dlg").classList.remove("show");
  const cb = dlgDone; dlgDone = null;
  if (cb) cb(v);
}
export const confirmDlg = (msg, o = {}) => openDlg(o.title || t("확인"), msg, false, "", o.ok, o.danger);
export const promptDlg = (msg, def, o = {}) => openDlg(o.title || t("입력"), msg, true, def, o.ok);
export const dlgOpen = () => $("#dlg").classList.contains("show");
export const dlgCancel = () => closeDlg(dlgIsPrompt ? null : false);
export const dlgOk = () => closeDlg(dlgIsPrompt ? $("#dlg-input").value : true);

// ---- sheets ----------------------------------------------------------------
// A sheet is a panel over the page (a bottom sheet on a phone). Each one takes
// a history entry, so the phone's back button closes the sheet instead of
// leaving the app. History calls are asynchronous, so they are chained: a
// close followed at once by an open or a route change must not overtake it.
const open_ = [];
const closers = {};                 // sheet id -> called when it closes, however it closes
let chain = Promise.resolve(), backWaiters = [];
export const onSheetClose = (id, fn) => { closers[id] = fn; };
export const topSheet = () => open_[open_.length - 1];

export function openSheet(id) {
  const el = $("#" + id);
  if (el.classList.contains("show")) return;
  el.classList.add("show");
  open_.push(id);
  chain = chain.then(() => history.pushState({ sheet: id }, ""));
}
function hide(id) {
  $("#" + id).classList.remove("show");
  const i = open_.lastIndexOf(id);
  if (i >= 0) open_.splice(i, 1);
  if (closers[id]) closers[id]();
  return i >= 0;
}
export function closeSheet(id) {
  if (!$("#" + id).classList.contains("show")) return;
  if (hide(id)) chain = chain.then(() => new Promise(res => { backWaiters.push(res); history.back(); }));
}
export function closeAllSheets() { for (const id of [...open_].reverse()) closeSheet(id); }
export const settled = () => chain;
window.addEventListener("popstate", () => {
  if (backWaiters.length) return backWaiters.shift()();   // our own history.back()
  if (open_.length) hide(topSheet());                      // the user's back button
});

// ---- action menu -----------------------------------------------------------
// items: [{label, act, danger, disabled}] or null for a divider. `act` is a
// function; the menu closes first.
let menuItems = [];
export function menu(title, items) {
  menuItems = items.filter(x => x !== undefined);
  $("#menu-title").textContent = title || "";
  $("#menu-title").hidden = !title;
  $("#menu-list").innerHTML = menuItems.map((it, i) => it === null ? `<div class="menu-sep"></div>`
    : `<button class="menu-item${it.danger ? " danger" : ""}" data-act="menu-pick" data-i="${i}"${it.disabled ? " disabled" : ""}>
         <span class="mi-ic">${it.icon || ""}</span><span class="mi-tx">${esc(it.label)}</span>
         ${it.note ? `<span class="mi-note">${esc(it.note)}</span>` : ""}</button>`).join("");
  openSheet("menu");
}

// ---- actions ---------------------------------------------------------------
// Markup carries data-act="name" (click), data-input="name" (typing),
// data-change="name" (select), data-enter="name" (Enter in a field); handlers
// are registered here. Nothing is built into an onclick string, so a path or
// a title with a quote in it cannot break a button.
const acts = {};
export const on = (name, fn) => { acts[name] = fn; };
export const run = (name, d, el, ev) => acts[name] && acts[name](d || {}, el, ev);
// The choice runs inside the tap, not after the menu has finished closing: a
// phone browser only lets a tab open from the tap itself.
on("menu-pick", d => {
  const it = menuItems[+d.i];
  closeSheet("menu");
  if (it && it.act) it.act();
});

export function wire() {
  const dispatch = (attr, ev) => {
    const el = ev.target.closest(`[data-${attr}]`);
    if (!el || el.disabled) return;
    const fn = acts[el.dataset[attr]];
    if (fn) fn(el.dataset, el, ev);
  };
  document.addEventListener("click", ev => {
    const bg = ev.target.classList && ev.target.classList.contains("sheet-bg") ? ev.target : null;
    if (bg) return bg.id === "dlg" ? dlgCancel() : closeSheet(bg.id);
    dispatch("act", ev);
  });
  document.addEventListener("input", ev => dispatch("input", ev));
  document.addEventListener("change", ev => dispatch("change", ev));
  document.addEventListener("keydown", ev => {
    if (dlgOpen()) {
      if (ev.key === "Enter") { ev.preventDefault(); dlgOk(); }
      if (ev.key === "Escape") dlgCancel();
      return;
    }
    if (ev.key === "Escape" && topSheet()) return closeSheet(topSheet());
    if (ev.key === "Enter" && !ev.isComposing) dispatch("enter", ev);
  });
}

// ---- navigation ------------------------------------------------------------
export const folderHash = (mid, cwd) => `#/f/${encodeURIComponent(mid)}/${encodeURIComponent(cwd)}`;
export async function go(hash) {
  closeAllSheets();
  await settled();
  if (location.hash === hash) window.dispatchEvent(new Event("hashchange"));
  else location.hash = hash;
}
// Something on a machine changed (a session started, stopped, was deleted):
// whatever is on screen re-reads it.
export const changed = mid => window.dispatchEvent(new CustomEvent("csm:changed", { detail: { mid } }));
