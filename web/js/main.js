// Start-up, the route (which page is showing) and keeping the lists current.
import { t, setLang, applyStatic } from "./i18n.js";
import { $, $$, S, usable, reachable, wire, on, go, dlgCancel, dlgOk, toast } from "./core.js";
import {
  loadMachines, loadFolders, loadLive, loadRecent, loadHerdr, waitingCount, renderRail, renderHome,
  renderFolder, loadFolderList, renderSearch, setActiveFolder, currentFolder,
} from "./views.js";
import { wireTranscript } from "./sessions.js";
import { loadPrefs } from "./settings.js";
import "./picker.js";

const phone = () => matchMedia("(max-width:859px)").matches;

// ---- route -----------------------------------------------------------------
// #/ now · #/browse the tree (a page of its own only on a phone) ·
// #/f/<machine>/<folder> one folder · #/search/<query>
function parse() {
  const h = location.hash || "#/";
  if (h.startsWith("#/f/")) {
    const [mid, cwd] = h.slice(4).split("/").map(decodeURIComponent);
    if (mid && cwd) return { view: "folder", tab: "browse", mid, cwd };
  }
  if (h.startsWith("#/search")) return { view: "search", tab: "search", q: decodeURIComponent(h.slice(9) || "") };
  if (h === "#/browse") return { view: "home", tab: "browse", rail: true };
  return { view: "home", tab: "home" };
}
let ROUTE = { view: "home", tab: "home" };
function route() {
  ROUTE = parse();
  document.body.dataset.show = ROUTE.rail ? "rail" : "view";
  for (const el of $$("[data-tab]")) el.classList.toggle("on", el.dataset.tab === ROUTE.tab);
  setActiveFolder(ROUTE.view === "folder" ? { mid: ROUTE.mid, cwd: ROUTE.cwd } : null);
  renderRail();
  if (ROUTE.view === "folder") renderFolder(ROUTE.mid, ROUTE.cwd);
  else if (ROUTE.view === "search") renderSearch(ROUTE.q);
  else renderHome(true);
  $("#view").scrollTop = 0;
}
window.addEventListener("hashchange", route);
on("nav-browse", () => go(phone() ? "#/browse" : "#/"));

// ---- painting --------------------------------------------------------------
function paint() {
  renderRail();
  if (ROUTE.view === "home") renderHome();
  const n = waitingCount();
  for (const b of $$(".badge", $(".tabs")).concat($$(".rail-nav .badge"))) { b.hidden = !n; b.textContent = n; }
  document.title = (n ? `(${n}) ` : "") + "Session Manager";
}

// ---- loading ---------------------------------------------------------------
async function refreshMachine(mid) {
  await loadFolders(mid);                       // the fallbacks of the next two read the folder list
  if (S.folderErr[mid]) { S.live[mid] = []; S.recent[mid] = []; S.herdr[mid] = []; return; }
  await Promise.all([loadLive(mid), loadRecent(mid), loadHerdr(mid)]);
}
async function refreshAll(registry) {
  if (registry) {
    try { await loadMachines(); } catch (e) { toast(t("머신 목록을 읽지 못했습니다")); }
    paint();
  }
  await Promise.all(usable().map(m => refreshMachine(m.id).then(paint)));   // each machine shows as it answers
  S.loaded = true;
  paint();
}
async function refreshLive() {
  // a machine that did not answer is asked again by the full refresh, not every few seconds
  await Promise.all(reachable().map(m => Promise.all([loadLive(m.id), loadHerdr(m.id)])));
  paint();
}
on("refresh", async (d, el) => {
  el.disabled = true;
  try { await refreshAll(true); if (currentFolder()) loadFolderList(true); } finally { el.disabled = false; }
});
window.addEventListener("csm:changed", async ev => {
  const mid = ev.detail && ev.detail.mid;
  if (mid === "*") await refreshAll(true);
  else if (mid) { await refreshMachine(mid); paint(); }
  else { await refreshAll(false); }
  const f = currentFolder();
  if (f && (!mid || mid === "*" || mid === f.mid)) loadFolderList(true);
});

// Running sessions change by themselves: re-read them every few seconds while
// the page is looked at, everything else once a minute and on coming back to
// the page (which on a phone is every return from the Claude app).
let lastFull = Date.now();
setInterval(() => {
  if (document.hidden) return;
  if (Date.now() - lastFull > 60000) { lastFull = Date.now(); refreshAll(true); } else refreshLive();
}, 10000);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  if (Date.now() - lastFull > 15000) { lastFull = Date.now(); refreshAll(true); } else refreshLive();
  if (currentFolder()) loadFolderList(true);
});

// ---- start -----------------------------------------------------------------
on("dlg-cancel", dlgCancel);
on("dlg-ok", dlgOk);
(async () => {
  wire();
  const ui = await loadPrefs();
  if (ui.lang) setLang(ui.lang);
  document.documentElement.lang = ui.lang || document.documentElement.lang;
  applyStatic();
  wireTranscript();
  route();
  await refreshAll(true);
})();
