// The folder browser of a machine. It answers two questions with the same
// screen: which folder to add to the list, and where a session should move to.
import { t } from "./i18n.js";
import {
  $, S, esc, sleep, mById, osIcon, parts, fmtSize, apiM, api, post, toast, fail, busy, idle,
  confirmDlg, promptDlg, on, openSheet, closeSheet, go, folderHash, changed, pins, setPins,
} from "./core.js";
import { resume } from "./sessions.js";

let PK = { mode: "add", mid: null, path: null, move: null };

export async function openPicker(mid) {
  const m = mById(mid);
  if (!m.agentReady) return toast(t("에이전트가 없는 머신입니다"));
  PK = { mode: "add", mid, path: null, move: null };
  modeUI();
  $("#pk-title").textContent = `${t("폴더 추가")} · ${m.name}`;
  $("#pk-path").value = "";
  openSheet("picker");
  codexProjects(mid);
  await nav(null);
}
on("folder-add", d => openPicker(d.mid));

on("move-open", async d => {
  const ms = S.machines.filter(m => m.agentReady && m.online);
  const to = (ms.find(m => m.id !== d.mid) || ms[0] || {}).id;
  if (!to) return;
  PK = { mode: "move", mid: to, path: null, move: { from: d.mid, cwd: d.cwd, sid: d.sid } };
  modeUI();
  $("#pk-machine").innerHTML = ms.map(m => `<option value="${esc(m.id)}"${m.id === to ? " selected" : ""}>${osIcon(m.os)} ${esc(m.name)}${
    m.id === d.mid ? " " + esc(t("(같은 머신)")) : ""}</option>`).join("");
  $("#pk-path").value = "";
  openSheet("picker");
  await switchMachine(to);
});
function modeUI() {
  const mv = PK.mode === "move";
  $("#pk-move").hidden = !mv;
  $("#pk-hint").hidden = mv || !S.prefs.showCodex;
  if (mv) $("#pk-codex").hidden = true;
  $("#pk-here").textContent = mv ? t("여기로 옮기기") : t("이 폴더 추가");
  $("#pk-typed").textContent = mv ? t("옮기기") : t("추가");
}
// Start where the session most likely belongs: a folder on that machine with
// the same name as the one it ran in.
async function switchMachine(mid) {
  PK.mid = mid;
  $("#pk-title").textContent = `${t("세션 옮기기")} → ${mById(mid).name}`;
  const base = (parts(PK.move.cwd).pop() || "").toLowerCase();
  let start = null;
  if (mid !== PK.move.from && base) {
    try {
      const fs = (await apiM(mid, "folders?codex=0")).folders || [];
      const hit = fs.find(f => (parts(f.cwd).pop() || "").toLowerCase() === base);
      if (hit) start = hit.cwd;
    } catch (e) { /* browse from home instead */ }
  }
  await nav(start);
}
on("pk-machine", (d, el) => switchMachine(el.value));

async function nav(path) {
  const list = $("#pk-list");
  list.innerHTML = `<div class="empty">${esc(t("불러오는 중…"))}</div>`;
  let d;
  try { d = await apiM(PK.mid, `browse${path ? `?path=${encodeURIComponent(path)}` : ""}`); }
  catch (e) { list.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  PK.path = d.path;
  $("#pk-cur").textContent = d.path;
  const virtual = !d.path || d.path.startsWith("내 PC");
  // breadcrumb: every segment of the path is a way back up
  let crumbs = `<code>${esc(d.path)}</code>`;
  if (!virtual) {
    const win = d.path.includes("\\"), sep = win ? "\\" : "/", segs = win ? [] : [{ label: "/", path: "/" }];
    let acc = win ? "" : "/";
    for (const p of parts(d.path)) {
      acc = !acc ? p + sep : acc.endsWith(sep) ? acc + p : acc + sep + p;   // "C:" -> "C:\"
      segs.push({ label: p, path: acc });
    }
    crumbs = segs.map((s, i) => `${i > 1 || (i === 1 && win) ? `<span class="crumb-sep">${esc(sep)}</span>` : ""}<button class="crumb" data-act="pk-nav" data-path="${esc(s.path)}">${esc(s.label)}</button>`)
      .join("");
  }
  $("#pk-crumbs").innerHTML = `
    <button class="btn sm" data-act="pk-nav" data-path="${esc(d.parent || "")}"${d.parent ? "" : " disabled"}>${esc(t("⬆ 상위"))}</button>
    <button class="btn sm" data-act="pk-nav" data-path="${esc(d.home || "")}">${esc(t("🏠 홈"))}</button>
    <button class="btn sm" data-act="pk-mkdir"${virtual ? " disabled" : ""}>${esc(t("＋ 새 폴더"))}</button>
    <span class="crumbs-path">${crumbs}</span>`;
  const dv = $("#pk-drives"), drives = d.drives || [];
  dv.hidden = !drives.length;
  dv.innerHTML = drives.map(x => {
    const cur = d.path.toUpperCase().startsWith(x.toUpperCase().slice(0, 2));
    return `<button class="drive${cur ? " on" : ""}" data-act="pk-nav" data-path="${esc(x)}">💽 ${esc(x.replace("\\\\", ""))}</button>`;
  }).join("");
  const dirs = d.entries || [], files = d.files || [];
  list.innerHTML = (dirs.length ? dirs.map(e => `<button class="dir" data-act="pk-nav" data-path="${esc(e.path)}">
      <span>📁</span><span class="dir-name">${esc(e.name)}</span>${e.has_sessions ? `<span class="dot busy" title="${esc(t("세션 있음"))}"></span>` : ""}</button>`).join("")
    : `<div class="empty sm">${esc(t("하위 폴더 없음"))}</div>`)
    + (files.length ? `<div class="sec">${esc(t("이 폴더의 파일"))} (${d.file_count})</div>`
      + files.map(f => `<div class="file"><span>📄</span><span class="dir-name">${esc(f.name)}</span><span class="fsize">${fmtSize(f.size)}</span></div>`).join("") : "");
}
on("pk-nav", d => nav(d.path || null));
on("pk-mkdir", async () => {
  if (!PK.path) return;
  const name = await promptDlg(t("새 폴더 이름") + `\n${PK.path}`, "");
  if (!name || !name.trim()) return;
  try {
    const d = await apiM(PK.mid, "mkdir", post({ parent: PK.path, name: name.trim() }));
    if (d && d.error) return toast(t("실패: ") + d.error);
    toast(t("폴더 생성됨"));
    await nav((d && d.path) || PK.path);
  } catch (e) { fail(e); }
});

async function codexProjects(mid) {
  const box = $("#pk-codex");
  box.hidden = true; box.innerHTML = "";
  if (!S.prefs.showCodex) return;
  try {
    const ps = ((await apiM(mid, "codex/projects")) || {}).projects || [];
    if (!ps.length || PK.mode !== "add" || PK.mid !== mid) return;
    box.hidden = false;
    box.innerHTML = `<div class="sec">${esc(t("Codex 프로젝트 (눌러서 추가)"))} · ${ps.length}</div>` + ps.map(o => {
      const path = o.cwd || o;
      return `<button class="dir codex" data-act="pk-pick" data-path="${esc(path)}" title="${esc(path)}">
        <span>🟢</span><span class="dir-name">${esc(parts(path).pop() || path)}<small>${esc(path)}</small></span></button>`;
    }).join("");
  } catch (e) { /* no codex on that machine */ }
}

function pick(path) {
  if (!path) return;
  if (PK.mode === "move") return doMove(PK.mid, path);
  setPins(PK.mid, [...pins(PK.mid), path]);
  const mid = PK.mid;
  closeSheet("picker");
  toast(t("폴더 추가됨"));
  changed(mid);
  go(folderHash(mid, path));
}
on("pk-pick", d => pick(d.path));
on("pk-here", () => pick(PK.path));
on("pk-typed", () => pick($("#pk-path").value.trim()));
on("pk-cancel", () => closeSheet("picker"));

async function doMove(to, path) {
  const { from, cwd, sid } = PK.move, fm = mById(from), tm = mById(to);
  if (from === to && path === cwd) return toast(t("같은 폴더입니다"));
  const ok = await confirmDlg(`${fm.name}: ${cwd}\n→ ${tm.name}: ${path}\n\n${to === from ? t("옮긴 뒤 대상 머신에서 바로 이어갑니다.")
    : t("대상 머신에 복사한 뒤 바로 이어갑니다. 원래 세션도 그대로 남습니다.")}`, { title: t("세션 옮기기"), ok: t("옮기기") });
  if (!ok) return;
  closeSheet("picker");
  busy(t("세션 옮기는 중…"));
  let done = null;
  try {
    const r = await api("move", post({ from, to, sessionId: sid, cwd: path }));
    if (r.error) throw new Error(r.error);
    const stages = { check: t("확인 중"), relocate: t("폴더 옮기는 중"), pack: t("묶는 중"), download: t("가져오는 중"), upload: t("보내는 중"), archive: t("정리 중") };
    let j;
    for (;;) {
      await sleep(1000);
      j = await api(`move?token=${encodeURIComponent(r.token)}`);
      if (j.state !== "running") break;
      busy(`${t("세션 옮기는 중…")} ${stages[j.stage] || ""}${j.total ? ` ${fmtSize(j.bytes)} / ${fmtSize(j.total)}` : ""}`);
    }
    if (j.state !== "done") throw new Error(j.error || "unknown");
    if (j.warning) toast(j.warning);
    changed(from); if (to !== from) changed(to);
    done = j;
  } catch (e) { toast(t("실패: ") + e.message, 6000); } finally { idle(); }
  if (!done) return;
  // The move took a while, so no tab can be opened from the original tap:
  // ask once more, and open from that tap.
  if (await confirmDlg(to === from ? t("옮겼습니다. 지금 이어갈까요?") : t("복사했습니다. 대상 머신에서 지금 이어갈까요?"), { ok: t("이어가기") }))
    resume(to, done.cwd, sid, false);
}
