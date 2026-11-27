// Korean and English. The Korean text is the key, so the code reads as what
// the screen says; English is looked up here and falls back to the Korean.
const EN = {
  // time, counts
  "방금": "just now", "분 전": "m ago", "시간 전": "h ago", "일 전": "d ago", "초": "s",
  "개": "", "건": "", "개 메시지": " messages",
  // common
  "확인": "OK", "입력": "Input", "취소": "Cancel", "닫기": "Close", "삭제": "Delete", "추가": "Add", "제거": "Remove",
  "열기": "Open", "보기": "View", "대화": "Chat", "이어가기": "Resume", "종료": "Stop", "뒤로": "Back",
  "더 보기": "More", "더보기": "Show more", "접기": "Show less", "새로고침": "Refresh", "보내기": "Send",
  "오류: ": "Error: ", "실패: ": "Failed: ", "처리 중…": "Working…", "불러오는 중…": "Loading…", "검색 중…": "Searching…",
  "복사됨": "Copied", "선택해서 복사하세요": "Select the text and copy it", "검색 결과 없음": "No results",
  // navigation
  "지금": "Now", "폴더": "Folders", "검색": "Search", "설정": "Settings", "머신 · 폴더": "Machines · folders",
  "폴더 찾기": "Find a folder", "매니저": "Manager",
  "전 머신을 총괄하는 매니저 세션 열기": "Open the manager session, which oversees every machine",
  "매니저 세션 초기화·삭제": "Reset or delete the manager session",
  // session state
  "작업 중": "working", "대기 중": "idle", "실행 중": "Running", "응답 필요": "Needs you", "완료": "done",
  "승인 요청": "approval needed", "질문": "question", "대화상자": "dialog",
  "최근": "Recent", "실행 중인 세션이 없습니다.": "Nothing is running.", "화면 보기": "Screen",
  "오프라인": "offline", "연결 안 됨": "unreachable", "아직 대화 기록이 없습니다": "No conversation yet", "에이전트 없음": "no agent", "머신 기본": "machine default",
  "이 머신이 쓰는 계정": "Account this machine uses",
  "이 세션은 다른 계정으로 실행됐습니다": "Started under a different account",
  "(제목 없음)": "(no title)",
  // session actions
  "미리보기": "Preview", "갈라서 새 세션 (Fork)": "Fork into a new session", "터미널에서 열기": "Open in a terminal",
  "터미널 명령 복사": "Copy terminal command", "다른 머신·폴더로 옮기기": "Move to another machine or folder",
  "현재 계정으로 다시 열기": "Reopen under the current account", "폴더 보기": "Show folder",
  "상단 고정": "Pin to top", "상단 고정 해제": "Unpin", "종료 후 가능": "stop it first",
  "세션 여는 중…": "Opening the session…", "이미 실행 중인 세션에 연결하는 중…": "Attaching to the session that is already running…",
  "열렸습니다": "Opened", "큰 대화를 불러오는 중…": "Loading a large conversation…",
  "시간 초과 — 로그인이나 폴더 신뢰 확인이 필요할 수 있습니다": "Timed out — the sign-in or the folder trust prompt may need attention",
  "실행 중인 이 세션을 종료할까요?": "Stop this running session?", "종료 실패: ": "Could not stop: ", "종료 중…": "Stopping…",
  "실행 중인 세션은 먼저 종료한 뒤 삭제하세요": "Stop the running session before deleting it",
  "이 세션을 삭제할까요? 되돌릴 수 없습니다.": "Delete this session? This cannot be undone.",
  "삭제됨": "Deleted", "삭제 거부: ": "Delete refused: ",
  "이 세션을 종료하고 현재 계정으로 다시 열까요?": "Stop this session and reopen it under the current account?",
  "터미널 명령을 복사했습니다": "Terminal command copied", "터미널 세션 여는 중…": "Opening a terminal…",
  "이 PC에 터미널 창이 열렸습니다": "A terminal window opened on this computer",
  "세션이 준비됐습니다": "The session is ready",
  "브라우저가 새 탭을 막았습니다. 아래 버튼으로 여세요.": "The browser blocked the new tab. Open it with the button below.",
  "아래 명령을 복사해 터미널에서 실행하세요": "Copy this command and run it in a terminal",
  // new session
  "새 세션": "New session", "＋ 새 세션": "＋ New session", "이름 (선택)": "Name (optional)",
  "비우면 자동으로 붙습니다": "Left empty, one is made up", "모델": "Model", "노력": "Effort",
  "기본값": "Default", "기본값 (config.toml)": "default (config.toml)", "노력: 머신 설정": "Effort: machine default",
  "첫 메시지": "First message", "세션 시작": "Start session", "첫 메시지를 입력하세요": "Enter a first message",
  "Codex 세션 생성 중… 응답까지 1~2분 걸릴 수 있습니다": "Creating the Codex session… the reply can take a minute or two",
  "Codex 세션 생성됨": "Codex session created",
  "어느 폴더에서 시작할까요?": "Start in which folder?",
  "목록에 없는 폴더는 폴더 화면의 ＋로 추가하세요.": "A folder not listed here can be added with ＋ on the Folders page.",
  // conversation
  "대화 미리보기": "Conversation", "나": "You", "표시할 대화가 없습니다": "Nothing to show",
  "여기서 되감아 새 세션으로 이어가기": "Rewind to here and continue in a new session",
  "Claude 새 세션으로 이어가기": "Continue in a new Claude session", "Codex 새 세션으로 이어가기": "Continue in a new Codex session",
  "이 시점으로 되감아 새 세션을 만듭니다. 진행할까요?": "Rewind to this point and start a new session from here?",
  "이 대화를 다른 에이전트의 새 세션으로 이어갑니다. 진행할까요?": "Continue this conversation in a new session of the other agent?",
  "되감는 중…": "Rewinding…", "에이전트 전환 중…": "Switching agent…",
  "완료 — 새 Codex 세션": "Done — new Codex session", "완료 — 새 Claude 세션": "Done — new Claude session",
  "이미지 첨부": "Attach an image", "이미지 업로드 중…": "Uploading the image…", "업로드 실패: ": "Upload failed: ",
  "이미지 첨부됨": "Image attached", "Codex에게 보낼 메시지": "Message Codex",
  "Codex 응답 대기 중… 몇 분 걸릴 수 있습니다": "Waiting for Codex… this can take minutes",
  "(이미지)": "(image)", "첨부한 이미지를 봐줘": "Please look at the attached image",
  // folders
  "폴더 추가": "Add folder", "폴더 없음 — ＋로 추가": "No folders — add one with ＋", "추가됨": "added",
  "목록에서 제거": "Remove from the list", "이 폴더 세션 전체 삭제": "Delete every session in this folder",
  "이 폴더의 세션을 모두 삭제할까요?": "Delete every session in this folder?",
  "실행 중인 세션은 건너뜁니다. 되돌릴 수 없습니다.": "Running sessions are skipped. This cannot be undone.",
  "건너뜀": "skipped", "이 폴더에서 검색 (제목·대화 내용)": "Search this folder (titles and conversations)",
  "세션이 없습니다. ＋ 새 세션으로 시작하세요.": "No sessions yet. Start one with ＋ New session.",
  "폴더 이름, 세션 제목, 대화 내용": "Folder names, session titles, conversations",
  "검색할 수 있는 머신이 없습니다": "No machine can be searched", "대화 검색": "Conversations", "머신": "machines",
  "결과가 많아 일부만 표시합니다": "Too many matches — showing the most recent", "일부만": "partial",
  "대화 검색 결과 없음": "No conversation matches", "머신이 없습니다 — 설정에서 추가하세요": "No machines — add one in Settings",
  // folder browser, move
  "에이전트가 없는 머신입니다": "That machine has no agent", "(같은 머신)": "(same machine)",
  "여기로 옮기기": "Move here", "이 폴더 추가": "Add this folder", "옮기기": "Move", "세션 옮기기": "Move session",
  "⬆ 상위": "⬆ Up", "🏠 홈": "🏠 Home", "＋ 새 폴더": "＋ New folder", "세션 있음": "Has sessions",
  "하위 폴더 없음": "No subfolders", "이 폴더의 파일": "Files in this folder", "새 폴더 이름": "Name of the new folder",
  "폴더 생성됨": "Folder created", "Codex 프로젝트 (눌러서 추가)": "Codex projects (tap to add)", "폴더 추가됨": "Folder added",
  "같은 폴더입니다": "That is the same folder", "옮길 머신": "Machine", "또는 경로를 직접 입력": "or type a path",
  "옮긴 뒤 대상 머신에서 바로 이어갑니다.": "It is continued there right after the move.",
  "대상 머신에 복사한 뒤 바로 이어갑니다. 원래 세션도 그대로 남습니다.": "It is copied to the target machine and continued there. The original stays as it is.",
  "대상 머신에 같은 프로젝트 폴더가 있어야 합니다 (코드는 복사하지 않습니다). 다른 머신으로는 복사되어 원래 세션도 남고, 같은 머신의 다른 폴더로는 옮겨집니다.":
    "The project folder must already exist on the target machine (code is not copied). To another machine the session is copied and the original stays; to another folder on the same machine it is moved.",
  "Codex 세션이 앱에 뜨려면 그 폴더를 Codex 데스크톱 앱에서도 프로젝트로 추가해야 합니다.":
    "For a Codex session to show in the app, add that folder as a project in the Codex desktop app too.",
  "세션 옮기는 중…": "Moving the session…", "확인 중": "checking", "폴더 옮기는 중": "moving", "묶는 중": "packing",
  "가져오는 중": "fetching", "보내는 중": "sending", "정리 중": "tidying up",
  "옮겼습니다. 지금 이어갈까요?": "Moved. Continue it now?",
  "복사했습니다. 대상 머신에서 지금 이어갈까요?": "Copied. Continue it on the target machine now?",
  // herdr
  "읽기 전용 화면입니다. 응답은 herdr에서 하세요.": "Read-only. Answer in herdr.",
  "화면을 읽지 못했습니다: ": "Could not read the screen: ",
  // settings
  "새 세션 · 이어가기 기본값": "Defaults for new and resumed sessions", "화면": "Display", "언어": "Language",
  "Codex 세션도 표시 (목록이 느려질 수 있습니다)": "Show Codex sessions too (lists may get slower)",
  "관리": "Manage", "예전 화면 열기": "Open the previous UI", "머신 설정": "machine default",
  "기본 모델 저장됨: ": "Default model saved: ", "기본 노력 저장됨: ": "Default effort saved: ",
  // manager
  "매니저 세션": "Manager session", "매니저 세션 여는 중…": "Opening the manager session…",
  "매니저 세션 초기화 중…": "Resetting the manager session…", "매니저 세션 초기화됨": "Manager session reset",
  "매니저 세션 열림": "Manager session opened", "초기화 — 종료 후 새로 시작": "Reset — end it and start fresh",
  "삭제 — 대화 기록 삭제": "Delete — remove its history",
  "현재 매니저 세션을 종료하고 새 세션으로 초기화할까요?": "End the current manager session and start a fresh one?",
  "매니저 세션을 삭제할까요? (대화 기록 삭제)": "Delete the manager session? (clears its history)",
  "매니저 세션 삭제됨": "Manager session deleted",
  // machines
  "머신 추가": "Add machine", "이름 변경": "Rename", "머신 제거": "Remove machine", "새 이름": "New name", "이름": "Name",
  "이름 변경됨": "Renamed", "제거됨": "Removed", "을(를) 목록에서 제거할까요?": "— remove it from the list?",
  "원격 에이전트와 세션은 그대로 남고 등록만 해제됩니다.": "The remote agent and its sessions stay; only the registration is removed.",
  "머신 목록을 읽지 못했습니다": "Could not read the machine list",
  "1. 새 컴퓨터에서 한 번 실행합니다 (SSH 키, OpenSSH, Python 준비). 누르면 복사됩니다.":
    "1. Run once on the new computer (sets up the SSH key, OpenSSH and Python). Tap to copy.",
  "Windows — 관리자 PowerShell": "Windows — elevated PowerShell", "Linux — 터미널": "Linux — terminal",
  "2. 아래 정보로 등록하면 자동으로 배포합니다.": "2. Register it with the details below; deployment is automatic.",
  "예: 작업용 데스크탑": "e.g. work desktop", "호스트/IP": "Host/IP", "예: 192.168.1.50 또는 Tailscale IP": "e.g. 192.168.1.50 or a Tailscale IP",
  "SSH 유저": "SSH user", "SSH 포트": "SSH port", "등록 + 배포": "Register + deploy",
  "호스트/IP와 SSH 유저는 필수입니다": "Host/IP and SSH user are required",
  "등록 + 배포 시작… (수십 초)": "Registering and deploying… (tens of seconds)", "배포 완료: ": "Deployed: ",
  "배포 진행 중 — 잠시 후 새로고침하세요": "Still deploying — refresh in a moment",
  // accounts
  "5시간": "5h", "주간": "Week", "곧": "soon", "사용량 못 읽음": "usage unavailable", "분 전 값": " min old",
  "클로드 계정": "Claude accounts", "쓸 수 있는 머신이 없습니다": "No usable machine", "로그인 안 됨": "not signed in",
  "사용 중": "in use", "사용": "Use", "로그인": "Sign in", "다시 로그인": "Sign in again", "계정 없음": "No accounts",
  "원격 제어 막힘": "Remote Control blocked",
  "이 조직은 원격 제어를 막아 두어 이 매니저로 세션을 열 수 없습니다": "This organization blocks Remote Control, so this manager cannot open sessions with it",
  "이름을 입력하세요": "Enter a name", "만드는 중…": "Creating…", "계정 전환됨: ": "Switched to: ",
  "이 계정을 삭제할까요? 세션 기록은 공유라 지워지지 않습니다.": "Delete this account? Session history is shared and is not deleted.",
  "브라우저에서 선택": "Choose in the browser", "조직 ID 직접 입력…": "Enter an organization ID…", "지금 조직: ": "Current organization: ",
  "로그인할 조직": "Organization to sign in to", "로그인 주소 받기": "Get sign-in link",
  "로그인 주소를 받는 중…": "Getting the sign-in link…",
  "브라우저에서 로그인한 뒤 코드를 붙여넣으세요": "Sign in in the browser, then paste the code",
  "코드를 붙여넣으세요": "Paste the code", "확인 중…": "Checking…", "로그인 완료": "Signed in",
  "로그인 대기가 끊겼습니다 — 새 주소를 받아 다시 로그인해 주세요.": "That sign-in is no longer waiting — get a new link and sign in again.",
  "로그인 대기가 끝났습니다 (시간 초과 또는 에이전트 재시작) — 새 주소를 받아 다시 로그인해 주세요.":
    "That sign-in expired (timeout or agent restart) — get a new link and sign in again.",
  "코드가 틀렸거나 만료됐습니다. 로그인 주소를 다시 받아 주세요.": "The code was wrong or has expired. Get a new sign-in link.",
  "처음 쓰는 조직은 '브라우저에서 선택'으로 한 번 로그인하면 다음부터 목록에 나옵니다.":
    "Sign in once with 'Choose in the browser' and that organization joins this list.",
  "아래 주소를 열어 로그인한 뒤, 받은 코드를 붙여넣으세요.": "Open the link, sign in, then paste the code you get back.",
  "여기에 코드 붙여넣기": "Paste the code here", "새 계정 이름": "New account name", "＋ 추가": "＋ Add",
};

let LANG = localStorage.getItem("csm.lang") || ((navigator.language || "").startsWith("ko") ? "ko" : "en");
export const lang = () => LANG;
export function setLang(l) { LANG = l === "en" ? "en" : "ko"; localStorage.setItem("csm.lang", LANG); }
export const t = s => LANG === "en" && EN[s] !== undefined ? EN[s] : s;
export const hasEnglish = s => EN[s] !== undefined;

// Static markup carries its Korean text in data-i18n (content),
// data-i18n-ph (placeholder) and data-i18n-title (tooltip and label).
export function applyStatic(root = document) {
  for (const e of root.querySelectorAll("[data-i18n]")) e.textContent = t(e.dataset.i18n);
  for (const e of root.querySelectorAll("[data-i18n-ph]")) e.placeholder = t(e.dataset.i18nPh);
  for (const e of root.querySelectorAll("[data-i18n-title]")) { e.title = t(e.dataset.i18nTitle); e.setAttribute("aria-label", e.title); }
}
