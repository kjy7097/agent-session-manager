// Things set once and left alone: defaults for new sessions, the machines,
// the Claude accounts on each of them, and the manager session.
import { t, lang, setLang } from "./i18n.js";
import {
  $, S, esc, sleep, mById, usable, osIcon, api, apiM, post, toast, fail, confirmDlg, promptDlg, copyText,
  on, run, menu, openSheet, closeSheet, onSheetClose, changed,
} from "./core.js";
import { modelOptions, effortOptions } from "./sessions.js";

// ---- preferences -----------------------------------------------------------
export async function loadPrefs() {
  try {
    const ui = (await api("prefs")).ui || {};
    if (ui.defaultModel !== undefined) S.prefs.model = ui.defaultModel || "";
    if (ui.defaultEffort !== undefined) S.prefs.effort = ui.defaultEffort || "";
    if (ui.showCodex !== undefined) S.prefs.showCodex = !!ui.showCodex;
    return ui;
  } catch (e) { return {}; }
}
async function savePref(body, done) {
  try { await api("prefs", post(body)); if (done) toast(done); } catch (e) { fail(e); }
}
on("settings", () => {
  modelOptions($("#set-model"), S.prefs.model, t("머신 설정"));
  effortOptions($("#set-effort"), S.prefs.effort);
  $("#set-lang").value = lang();
  $("#set-codex").checked = S.prefs.showCodex;
  openSheet("settings");
});
on("settings-close", () => closeSheet("settings"));
on("set-model", (d, el) => { S.prefs.model = el.value; savePref({ defaultModel: el.value }, t("기본 모델 저장됨: ") + (el.value || t("머신 설정"))); });
on("set-effort", (d, el) => { S.prefs.effort = el.value; savePref({ defaultEffort: el.value }, t("기본 노력 저장됨: ") + (el.value || t("머신 설정"))); });
on("set-lang", async (d, el) => { await api("prefs", post({ lang: el.value })).catch(() => {}); setLang(el.value); location.reload(); });
on("set-codex", async (d, el) => { S.prefs.showCodex = el.checked; await savePref({ showCodex: el.checked }); changed(); });

// ---- manager session -------------------------------------------------------
// The manager is opened in a tab from the tap; it can take a few seconds.
on("manager", () => openManager(false));
async function openManager(fresh) {
  if (fresh && !await confirmDlg(t("현재 매니저 세션을 종료하고 새 세션으로 초기화할까요?"))) return;
  let w = null;
  try { w = window.open("", "_blank"); if (w) w.opener = null; } catch (e) { /* blocked */ }
  toast(fresh ? t("매니저 세션 초기화 중…") : t("매니저 세션 여는 중…"));
  try {
    const r = await api("manager" + (fresh ? "?fresh=1" : ""));
    if (!r.bridgeUrl) throw new Error(r.error || "unknown");
    if (w && !w.closed) w.location.href = r.bridgeUrl; else window.open(r.bridgeUrl, "_blank");
    toast(fresh ? t("매니저 세션 초기화됨") : t("매니저 세션 열림"));
  } catch (e) { if (w && !w.closed) w.close(); toast(t("실패: ") + e.message); }
}
on("manager-menu", () => menu(t("매니저 세션"), [
  { icon: "🎯", label: t("열기"), act: () => openManager(false) },
  { icon: "♻️", label: t("초기화 — 종료 후 새로 시작"), act: () => openManager(true) },
  { icon: "🗑", label: t("삭제 — 대화 기록 삭제"), danger: true, act: deleteManager },
]));
async function deleteManager() {
  if (!await confirmDlg(t("매니저 세션을 삭제할까요? (대화 기록 삭제)"), { ok: t("삭제"), danger: true })) return;
  try {
    const r = await api("manager?delete=1");
    toast(r.ok ? t("매니저 세션 삭제됨") : t("실패: ") + (r.error || "unknown"));
    changed();
  } catch (e) { fail(e); }
}

// ---- machines --------------------------------------------------------------
on("mach-menu", d => {
  const m = mById(d.mid), ok = m.online && m.agentReady;
  menu(`${osIcon(m.os)} ${m.name || d.mid}`, [
    ok ? { icon: "↻", label: t("새로고침"), act: () => changed(d.mid) } : undefined,
    ok ? { icon: "＋", label: t("폴더 추가"), act: () => run("folder-add", { mid: d.mid }) } : undefined,
    ok ? { icon: "👤", label: t("클로드 계정"), note: S.acct[d.mid] || t("머신 기본"), act: () => openAccounts(d.mid) } : undefined,
    { icon: "✎", label: t("이름 변경"), act: () => renameMachine(m) },
    m.is_self ? undefined : null,
    m.is_self ? undefined : { icon: "✕", label: t("머신 제거"), danger: true, act: () => removeMachine(m) },
  ]);
});
async function renameMachine(m) {
  const name = await promptDlg(t("새 이름"), m.name, { title: t("이름 변경") });
  if (!name || !name.trim()) return;
  try {
    const r = await api("machines/rename", post({ id: m.id, name: name.trim() }));
    if (r.ok) { toast(t("이름 변경됨")); changed("*"); } else toast(t("실패: ") + (r.error || ""));
  } catch (e) { fail(e); }
}
async function removeMachine(m) {
  if (!await confirmDlg(`'${m.name}' ${t("을(를) 목록에서 제거할까요?")}\n${t("원격 에이전트와 세션은 그대로 남고 등록만 해제됩니다.")}`,
    { ok: t("제거"), danger: true })) return;
  try {
    const r = await api("machines/remove", post({ id: m.id }));
    if (r.ok) { toast(t("제거됨")); changed("*"); } else toast(t("실패: ") + (r.error || ""));
  } catch (e) { fail(e); }
}
on("machine-add", () => {
  closeSheet("settings");
  $("#enroll-win").textContent = `irm http://${location.host}/enroll | iex`;
  $("#enroll-linux").textContent = `curl -fsSL http://${location.host}/enroll?os=linux | bash`;
  for (const id of ["am-name", "am-host", "am-user"]) $("#" + id).value = "";
  $("#am-port").value = "22";
  openSheet("addm");
});
on("addm-close", () => closeSheet("addm"));
on("copy-cmd", async (d, el) => toast(await copyText(el.textContent) ? t("복사됨") : t("선택해서 복사하세요")));
on("addm-submit", async () => {
  const name = $("#am-name").value.trim(), host = $("#am-host").value.trim(), user = $("#am-user").value.trim(),
    port = $("#am-port").value.trim() || "22";
  if (!host || !user) return toast(t("호스트/IP와 SSH 유저는 필수입니다"));
  closeSheet("addm");
  toast(t("등록 + 배포 시작… (수십 초)"), 6000);
  try {
    const r = await api("machines/add", post({ name: name || host, host, sshUser: user, sshPort: +port }));
    if (r.error) return toast(t("실패: ") + r.error);
    for (let i = 0; i < 40; i++) {
      await sleep(3000);
      changed("*");
      await sleep(500);
      const m = mById(r.id);
      if (m && m.agentReady) { try { await apiM(r.id, "folders?codex=0"); toast(t("배포 완료: ") + (m.name || r.id)); return; } catch (e) { /* not up yet */ } }
    }
    toast(t("배포 진행 중 — 잠시 후 새로고침하세요"));
  } catch (e) { fail(e); }
});

// ---- Claude accounts -------------------------------------------------------
// An account is a login the agent keeps on that machine; picking one changes
// what new sessions there start under.
let AC = { mid: "", token: "", orgs: [], rows: [], loginName: "" };
onSheetClose("acct", () => { AC.token = ""; });
const acctMsg = (msg, bad) => { const e = $("#acct-msg"); e.textContent = msg || ""; e.classList.toggle("bad", !!bad); };

export async function openAccounts(mid) {
  const ms = usable();
  AC.mid = ms.some(m => m.id === mid) ? mid : (ms[0] || {}).id || "";
  if (!AC.mid) return toast(t("쓸 수 있는 머신이 없습니다"));
  closeSheet("settings");
  $("#acct-machine").innerHTML = ms.map(m => `<option value="${esc(m.id)}">${osIcon(m.os)} ${esc(m.name)}</option>`).join("");
  $("#acct-machine").value = AC.mid;
  $("#acct-login").hidden = true; $("#acct-org").hidden = true;
  AC.token = ""; acctMsg("");
  $("#acct-list").innerHTML = `<div class="empty sm">${esc(t("불러오는 중…"))}</div>`;
  openSheet("acct");
  await acctRefresh();
}
on("accounts", d => openAccounts(d.mid));
on("acct-machine", (d, el) => openAccounts(el.value));
on("acct-close", () => closeSheet("acct"));

// Plan usage of one login (5-hour, weekly, weekly Fable) with time to reset.
// Shared by every machine signed in to the same account, so it reads the same everywhere.
function untilText(ts) {
  if (!ts) return "";
  let s = Math.floor(ts - Date.now() / 1000);
  if (s <= 0) return t("곧");
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d}d${h}h` : (h ? `${h}h${String(m).padStart(2, "0")}m` : `${m}m`);
}
function usageHtml(u) {
  if (!u) return "";
  if (!u.ok) return `<div class="arow-usage"><span class="muted">${esc(t("사용량 못 읽음"))}: ${esc(u.error || "?")}</span></div>`;
  const cell = (label, p, ts) => p == null ? "" : `<span class="ugauge ${p >= 90 ? "bad" : p >= 70 ? "warn" : "ok"}">
      <span class="ulabel">${esc(label)}</span><span class="ubar"><i style="width:${Math.min(100, p)}%"></i></span>
      <b>${p}%</b><span class="muted">${esc(untilText(ts))}</span></span>`;
  const age = Math.floor((Date.now() / 1000 - (u.ts || 0)) / 60);
  return `<div class="arow-usage">${cell(t("5시간"), u.session, u.session_reset_ts)}${cell(t("주간"), u.week, u.week_reset_ts)}${u.fable_unknown ? "" : cell("Fable", u.fable, u.fable_reset_ts)}
    ${age >= 5 || u.stale_error ? `<span class="muted">${age}${esc(t("분 전 값"))}</span>` : ""}</div>`;
}

async function acctRefresh() {
  let r;
  try { r = await apiM(AC.mid, "accounts"); }
  catch (e) { $("#acct-list").innerHTML = `<div class="empty sm">${esc(e.message)}</div>`; return; }
  AC.orgs = r.orgs || []; AC.rows = r.accounts || [];
  $("#acct-list").innerHTML = AC.rows.map((a, i) => {
    const who = a.loggedIn ? [a.email, a.orgName, a.subscriptionType].filter(Boolean).map(esc).join(" · ")
      : `<span class="warn-text">${esc(t("로그인 안 됨"))}</span>`;
    return `<div class="arow">
      <div class="arow-text"><div class="arow-name">${esc(a.label)}
          ${a.isDefault ? `<span class="chip">${esc(t("머신 기본"))}</span>` : ""}
          ${a.active ? `<span class="chip live">${esc(t("사용 중"))}</span>` : ""}
          ${a.loggedIn && a.remoteControl === false ? `<span class="chip warn" title="${esc(t("이 조직은 원격 제어를 막아 두어 이 매니저로 세션을 열 수 없습니다"))}">${esc(t("원격 제어 막힘"))}</span>` : ""}</div>
        <div class="arow-sub">${who}${a.error ? ` · <span class="warn-text">${esc(a.error)}</span>` : ""}</div>
        ${usageHtml(a.usage)}</div>
      <div class="arow-btns">
        ${a.active ? "" : `<button class="btn sm primary" data-act="acct-use" data-i="${i}">${esc(t("사용"))}</button>`}
        <button class="btn sm" data-act="acct-login" data-i="${i}">${esc(a.loggedIn ? t("다시 로그인") : t("로그인"))}</button>
        ${a.isDefault ? "" : `<button class="icon danger" data-act="acct-del" data-i="${i}" aria-label="${esc(t("삭제"))}">🗑</button>`}
      </div></div>`;
  }).join("") || `<div class="empty sm">${esc(t("계정 없음"))}</div>`;
}
const acctCall = (path, body) => apiM(AC.mid, "accounts/" + path, post(body)).then(r => { if (r.error) throw new Error(r.error); return r; });
on("acct-create", async () => {
  const el = $("#acct-new"), name = el.value.trim();
  if (!name) return acctMsg(t("이름을 입력하세요"), true);
  acctMsg(t("만드는 중…"));
  try {
    await acctCall("create", { name });
    el.value = ""; acctMsg("");
    await acctRefresh();
    startLogin(name);            // a new account is of no use until it has a login
  } catch (e) { acctMsg(e.message, true); }
});
on("acct-use", async d => {
  const a = AC.rows[+d.i];
  try {
    await acctCall("select", { name: a.name });
    toast(t("계정 전환됨: ") + (a.name || t("머신 기본")));
    S.acct[AC.mid] = a.name || "";
    await acctRefresh(); changed(AC.mid);
  } catch (e) { acctMsg(e.message, true); }
});
on("acct-del", async d => {
  const a = AC.rows[+d.i];
  if (!await confirmDlg(t("이 계정을 삭제할까요? 세션 기록은 공유라 지워지지 않습니다.") + "\n\n" + a.name, { ok: t("삭제"), danger: true })) return;
  try { await acctCall("delete", { name: a.name }); await acctRefresh(); } catch (e) { acctMsg(e.message, true); }
});
// Step 1: which organization. claude.com can show its own picker, or the
// sign-in can be pinned to an organization this machine has seen.
on("acct-login", d => startLogin(AC.rows[+d.i].name));
function startLogin(name) {
  AC.loginName = name;
  $("#acct-login").hidden = true;
  const cur = (AC.rows.find(a => a.name === name) || {}).orgUuid || "";
  const sel = $("#acct-org-sel");
  sel.innerHTML = `<option value="">${esc(t("브라우저에서 선택"))}</option>`
    + AC.orgs.map(o => `<option value="${esc(o.uuid)}">${esc(o.name || o.uuid)}</option>`).join("")
    + `<option value="__uuid">${esc(t("조직 ID 직접 입력…"))}</option>`;
  sel.value = "";
  $("#acct-org-uuid").hidden = true; $("#acct-org-uuid").value = "";
  $("#acct-org").hidden = false;
  acctMsg(cur ? t("지금 조직: ") + ((AC.orgs.find(o => o.uuid === cur) || {}).name || cur) : "");
}
on("acct-org-sel", (d, el) => { $("#acct-org-uuid").hidden = el.value !== "__uuid"; });
on("acct-login-go", async () => {
  let org = $("#acct-org-sel").value;
  if (org === "__uuid") org = $("#acct-org-uuid").value.trim();
  acctMsg(t("로그인 주소를 받는 중…"));
  $("#acct-org").hidden = true; $("#acct-login").hidden = true;
  try {
    const r = await acctCall("login", { name: AC.loginName, org });
    AC.token = r.token;
    const a = $("#acct-url"); a.href = r.url; a.textContent = r.url;
    $("#acct-login").hidden = false;
    $("#acct-code").value = ""; $("#acct-code").focus();
    acctMsg(t("브라우저에서 로그인한 뒤 코드를 붙여넣으세요"));
  } catch (e) { acctMsg(e.message, true); }
});
on("acct-code", async () => {
  const code = $("#acct-code").value.trim();
  if (!code) return acctMsg(t("코드를 붙여넣으세요"), true);
  // The waiting `claude auth login` is gone (sheet reopened, agent restarted,
  // 15 minutes passed): its code is of no use, so start a fresh sign-in.
  const restart = msg => { AC.token = ""; startLogin(AC.loginName); acctMsg(msg, true); };
  if (!AC.token) return restart(t("로그인 대기가 끊겼습니다 — 새 주소를 받아 다시 로그인해 주세요."));
  acctMsg(t("확인 중…"));
  let r;
  try { r = await apiM(AC.mid, "accounts/code", post({ token: AC.token, code })); } catch (e) { r = { error: e.message }; }
  if (r && !r.error) {
    AC.token = ""; $("#acct-login").hidden = true;
    acctMsg(t("로그인 완료"));
    return acctRefresh();
  }
  const err = (r && r.error) || "";
  if (/unknown or expired login|no longer running/.test(err))
    return restart(t("로그인 대기가 끝났습니다 (시간 초과 또는 에이전트 재시작) — 새 주소를 받아 다시 로그인해 주세요."));
  AC.token = "";               // claude has exited after a failed exchange; show its own reason
  const why = ((r && r.output) || "").match(/Login failed[^\r\n]*/);
  acctMsg((why ? why[0] : err) + " — " + t("코드가 틀렸거나 만료됐습니다. 로그인 주소를 다시 받아 주세요."), true);
});
