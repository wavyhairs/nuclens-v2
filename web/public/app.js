"use strict";

const DATA_CONTRACT_VERSION = 1;

const TOPIC_LABELS = {
  smr: "SMR", newbuild: "신규 건설", restart_lto: "계속운전·재가동",
  fuel_cycle: "핵연료주기", waste: "사용후핵연료·방폐", finance: "원전금융·투자",
  regulation: "규제·인허가", power_market: "전력시장·요금", datacenter_ai: "데이터센터·AI 전력",
  fusion: "핵융합", security_trade: "에너지안보·통상", fukushima: "후쿠시마·처리수",
  operations: "원전 운영", safety: "안전·사건", decommissioning: "해체·폐로",
  workforce: "산업 인력", policy_general: "원자력 정책", research: "연구·기술",
  applications: "비발전 활용",
  // 해외 AI 레인의 적용 영역(ai_lane.APPLICATION_AREAS). fuel_cycle·decommissioning 은
  // 위 메인 주제와 키·뜻이 같아 그대로 쓴다.
  operations_maintenance: "운영·정비", inspection_diagnostics: "검사·진단",
  licensing_regulation: "인허가·규제", design_engineering: "설계·엔지니어링",
  safeguards_security: "안전조치·보안", workforce_governance: "인력·거버넌스",
  // 신규원전 공론화 레인의 국면(deliberation_lane.STAGES). 공론화 이슈의 topics 가 이 키다.
  pre_launch: "추진 결정", committee_setup: "위원회 구성", agenda_design: "의제·절차",
  panel_deliberation: "시민참여단 숙의", result: "결과·권고", plan_reflection: "정부안 반영",
  aftermath: "후속", reaction: "입장·반응",
};

const COUNTRY_LABELS = {
  KR: "한국", US: "미국", CA: "캐나다", FR: "프랑스", GB: "영국",
  DE: "독일", ES: "스페인", RS: "세르비아", HU: "헝가리", RO: "루마니아",
  CZ: "체코", PL: "폴란드", SE: "스웨덴", NL: "네덜란드", FI: "핀란드",
  SK: "슬로바키아", BG: "불가리아", UA: "우크라이나", BE: "벨기에",
  IT: "이탈리아", PT: "포르투갈", CH: "스위스", NO: "노르웨이",
  DK: "덴마크", JP: "일본", RU: "러시아", CN: "중국", AR: "아르헨티나",
  IN: "인도", AU: "호주", BR: "브라질", ZA: "남아공", SA: "사우디아라비아",
  AE: "아랍에미리트", TR: "튀르키예", KZ: "카자흐스탄", UZ: "우즈베키스탄",
  // 지도 격자에는 있는데 여기 없어서 타일 툴팁이 'MX 0건'·'AT 0건' 으로
  // 코드째 나가고 있었다(2026-08-11 라이브 실측). 세 표가 어긋나면 내부 코드가
  // 그대로 화면이 된다 — 아래 테스트가 그 어긋남을 잠근다.
  MX: "멕시코", AT: "오스트리아",
  EU: "EU(유럽연합)", EUROPE: "유럽", GLOBAL: "글로벌", UNSPECIFIED: "미분류",
};

// 타일 그리드 지도의 칸 좌표 [col, row], 18×9. 실제 투영이 아니라 대륙 덩어리만
// 맞춘 근사 배치다 — 국경 SVG 를 들이지 않고도 '어디서'를 한눈에 주는 게 목적이고,
// 칸이 전부 같은 크기라 작은 나라도 안 사라진다.
// COUNTRY_LABELS 의 EU·EUROPE·GLOBAL·UNSPECIFIED 는 지리 좌표가 없어 여기 없다.
// 여기 없는 코드는 지도에서 빠지고, 빠진 건수는 지도 아래에 적힌다.
// 검증 방법: 실제 중심좌표로 39개국 741쌍의 동서·남북 순서를 대조한다.
// 거리는 안 맞아도 순서는 맞아야 지도로 읽힌다(경도 15°, 위도 8° 이상 벌어진
// 쌍만 위반으로 셈). 현재 상태 — 경도 위반 0, 위도 위반 0.
// 유일한 예외는 러시아다: 30°~180° 에 걸쳐 있어 중심점(100°) 하나로는 어디에
// 둬도 누군가와 어긋난다. 북쪽 덩어리로 놓고 인도와의 경도 순서 1건을 받아들였다.
// 좌표를 옮길 때는 이 대조를 다시 돌릴 것 — 유럽을 세로로 늘리면 유럽 남쪽 줄이
// 한국·일본·미국보다 아래로 내려가 위도 위반이 한꺼번에 13건 났었다.
const COUNTRY_GRID = {
  CA: [1, 0], US: [1, 3], MX: [1, 6], BR: [3, 7], AR: [2, 8],
  GB: [5, 1], NO: [6, 0], SE: [7, 0], FI: [8, 0], DK: [6, 1],
  BE: [5, 2], NL: [6, 2], DE: [7, 2], CZ: [8, 2], PL: [9, 1],
  FR: [5, 3], CH: [6, 3], AT: [7, 3], SK: [8, 3], HU: [9, 3],
  PT: [4, 4], ES: [5, 4], IT: [7, 4], RS: [8, 4], RO: [10, 4],
  UA: [10, 2], BG: [9, 5], TR: [10, 5], RU: [12, 0], KZ: [12, 2],
  UZ: [12, 3], SA: [11, 6], AE: [12, 6], IN: [13, 6], CN: [14, 4],
  KR: [16, 4], JP: [17, 4], AU: [16, 7], ZA: [7, 8],
};
const COUNTRY_MAP_COLS = 18;
const COUNTRY_MAP_ROWS = 9;
// 대륙 묶음. 지도가 막대와 다른 말을 하는 지점이 여기다 — 막대는 건수순이라
// 유럽 국가들이 4~5건씩 흩어져 캐나다 6건보다 아래에 깔리지만 합치면 3배다.
// 러시아는 묶음 이름에 같이 적는다: 원자력 보도에서 유럽으로 뭉뚱그리면
// 로사톰 몫이 유럽 정책 흐름으로 오독된다.
const COUNTRY_REGION = {
  US: "북미", CA: "북미", MX: "북미",
  BR: "남미", AR: "남미",
  GB: "유럽·러시아", FR: "유럽·러시아", DE: "유럽·러시아", IT: "유럽·러시아",
  ES: "유럽·러시아", PT: "유럽·러시아", NL: "유럽·러시아", BE: "유럽·러시아",
  CH: "유럽·러시아", AT: "유럽·러시아", NO: "유럽·러시아", SE: "유럽·러시아",
  DK: "유럽·러시아", FI: "유럽·러시아", PL: "유럽·러시아", CZ: "유럽·러시아",
  SK: "유럽·러시아", HU: "유럽·러시아", RO: "유럽·러시아", BG: "유럽·러시아",
  RS: "유럽·러시아", UA: "유럽·러시아", RU: "유럽·러시아",
  KR: "아시아", JP: "아시아", CN: "아시아", IN: "아시아",
  SA: "중동", AE: "중동", TR: "중동",
  ZA: "아프리카",
  AU: "오세아니아",
  KZ: "중앙아시아", UZ: "중앙아시아",
};
// 표시 순서 고정. 건수순으로 정렬하면 '이번 달 0건'인 대륙이 목록 끝으로
// 밀리거나 사라져서, 지도가 가진 유일한 특기(부재를 보여주는 것)를 잃는다.
const COUNTRY_REGION_ORDER = ["북미", "아시아", "유럽·러시아", "중동", "남미", "아프리카", "중앙아시아", "오세아니아"];
// 지도 위 대륙 라벨. 등면적 타일은 정확한 대신 한눈에 세계지도로 안 읽힌다 —
// "이게 뭐지"가 먼저 오면 인코딩이 맞아도 소용없어서 덩어리마다 이름을 붙인다.
// 좌표는 COUNTRY_GRID 에 **국가가 배정된 적 없는 칸**만 고른다. 그래야 어느 날
// 브라질이나 사우디가 켜져도 라벨과 타일이 겹칠 수 없다(빈 칸을 골랐다가
// 데이터가 바뀌면 겹치는 게 이런 오버레이의 흔한 실패다).
// 이름은 옆 '대륙별 합계' 목록과 글자까지 같게 둔다 — 눈으로 이어져야 한다.
const COUNTRY_MAP_LABELS = [
  { text: "북미", col: 2.8, row: 3.0 },
  { text: "유럽·러시아", col: 4.0, row: 0.2 },
  { text: "아시아", col: 15.5, row: 5.3 },
];

const OFFICIAL_HINTS = ["go.kr", "khnp", "kaeri", "iaea.org", "energy.gov", "nrc.gov"];
// ── 판(edition) ──
// 화면 코드는 하나다. 안전 전용 사이트(V3)는 tools/build_v3_site.py 가 index.html 에
// data-edition="safety" 를 찍어 만든다. V3 는 자료를 따로 짓지 않고 이 사이트의 /data 를 읽는다
// (Pages 가 Access-Control-Allow-Origin: * 를 붙인다). 그래서 V3 는 화면 코드가 바뀔 때만 다시 올린다.
//
// index.html 의 nuclens-safety-site 에 V3 주소를 적으면 이 사이트는 산업·원자력안전 화면을 내리고
// 「안전」 메뉴를 「신규원전 공론화」로 되돌린다. 비우면 지금처럼 여기서도 보인다.
const SAFETY_EDITION = document.documentElement?.dataset?.edition === "safety";
const siteMeta = name => (document.querySelector(`meta[name="${name}"]`)?.content || "").trim().replace(/\/+$/, "");
const DATA_ORIGIN = SAFETY_EDITION ? siteMeta("nuclens-data-origin") : "";
const SAFETY_SITE = SAFETY_EDITION ? "" : siteMeta("nuclens-safety-site");
const HOME_VIEW = SAFETY_EDITION ? "safety" : "news";
const HOME_SCOPE = SAFETY_EDITION ? "safety" : "stories";
const VIEW_IDS = ["news", "safety", "deliberation", "ai", "trend", "search", "longterm", "report"];
const ISSUE_ROUTE = /^\/issue\/([^/]+)\/?$/;
const BRIEF_ROUTE = /^\/brief\/(\d{4}-\d{2}-\d{2})\/?$/;

const ENTITY_TYPE_LABELS = { plant: "원전", company: "기업", org: "기관", project: "프로젝트" };
// 리디자인에서 새로 들어오는 문구는 여기로 모은다 — 화면 하드코딩 786건(S3 부채)을
// 더 키우지 않기 위한 봉쇄선. 기존 문구는 옮기지 않는다(그건 S3 의 일).
const STRINGS = {
  entityUnknown: "등록되지 않은 대상입니다",
  entityClear: "탐색으로 돌아가기",
  recentCapture: "최근 포착",
  hubEmptyEntities: "아직 연결된 대상이 없습니다 — 데이터가 쌓이면 채워집니다.",
  draftAiNote: "*자료 : Nuclens AI 초안 — 수치·판단은 원문 대조 후 사용",
  draftHeading: "보고서 초안 (AI)",
  previewHeading: "보고서용 복사 내용 미리보기",
  agendaEmpty: "등록된 정책의제가 없습니다 — 의제가 등재되면 여기서 대응 자료를 관리합니다.",
  agendaNoLog: "(기록 없음 — 판단 로그는 운영 콘솔에서 기록)",
  libraryEmpty: "자료실이 비어 있습니다 — 과거 사례 브리핑이 검수를 통과하면 실립니다.",
};

const state = {
  news: [], briefings: [], issues: [], trend: null, insights: null, meta: null,
  pubs: null, pubsOrg: "전체", scraps: null,
  manifest: null, systemStatus: null, dataBase: "/data",
  briefingDate: "", region: "전체", topic: "전체", view: HOME_VIEW,
  issueSort: "importance", issueView: "card", issueId: "", railIssueId: "",
  agendas: null, precedents: null, agendaId: "",
  threads: null, threadId: "", longTermSort: "recent", longTermLimit: 20,
  archiveQuery: "", archiveRegion: "전체", archiveTopic: "전체", archiveDomain: "",
  archiveScope: HOME_SCOPE,
  archivePeriod: "all", archiveVerification: "전체", archiveSort: "updated", archiveLimit: 20,
  archiveEntity: "", entities: null,
  period: "7", keywordSort: "mentions", audioMode: "fast", audioFailures: new Set(), savedIds: new Set(), savedMeta: {}, follows: new Set(), followSeen: {},
  offline: !navigator.onLine, pendingGeneration: "",
  // 1단계 부팅 — today.json 한 벌로 첫 화면을 먼저 그린 상태. 축약본으로는
  // 말할 수 없는 것들(전체 카탈로그를 훑는 '변화', 다른 날짜, 다른 탭)을
  // 이 깃발로 가른다. 2단계가 도착하면 false 가 된다.
  partial: false,
  // 날짜 칸과 호수는 briefings.json 없이도 맞아야 한다. today.json 이 60일치
  // 목록을 따로 싣는 이유이고, 전체 데이터가 오면 같은 값으로 덮인다.
  briefingDates: [],
  // 2단계에서 '변화' 칸만 다시 그릴 때 쓰는 첫 화면의 문맥. 목록 전체를 다시
  // 그리지 않으려는 것 — 다시 그리면 사용자가 펼쳐 둔 목차가 도로 접힌다.
  homeShownIds: new Set(), homePickCount: 0,
  // 해외 AI 탭(ai_issues.json). 회차·필터는 이 탭 안에서만 산다.
  // aiScope: 기술 범위 칩(전체·AI·디지털, 4단계). aiSpan: "day" | "week" | ""(미정 — 첫 렌더가
  // 오늘 회차 유무로 정한다).
  ai: null, aiDate: "", aiArea: "전체", aiMaturity: "전체", aiScope: "전체", aiSpan: "",
  // 신규원전 공론화 탭(deliberation_issues.json). dlMode: "events"(사건) | "articles"(기사 전체).
  dl: null, dlDate: "", dlSpan: "", dlMode: "events", dlStage: "전체", dlActor: "전체", dlStance: "전체",
  // 산업·원자력안전 탭(safety_issues.json). sfField: "all" | "industrial" | "nuclear" — 「둘 다」 사건은 어느 쪽에도 나온다.
  // sfOpen: 「더 보기」로 펼친 구역. archiveField 는 탐색의 같은 필터다.
  sf: null, sfDate: "", sfSpan: "", sfField: "all", sfRegion: "전체", sfType: "전체", sfOpen: new Set(),
  archiveField: "all",
};

let eventsBound = false;
let appReady = false;
let initLoading = false;
let initRetryTimer = 0;
let initRetryCount = 0;
let generationTimer = 0;
let issueHistoryOwned = false;
let toastTimer = 0;
const briefRouteOwned = BRIEF_ROUTE.test(location.pathname);

function issueIdFromPath(pathname) {
  const match = pathname.match(ISSUE_ROUTE);
  if (!match) return "";
  try { return decodeURIComponent(match[1]); } catch { return ""; }
}

function issueIdFromLocation() {
  return issueIdFromPath(location.pathname);
}

function issuePath(issueId) {
  return `/issue/${encodeURIComponent(issueId)}`;
}

// 남에게 건네는 상세 주소. 레인 이슈(해외 AI·공론화·안전)에는 /issue/<id>/ 정적 페이지가 없어
// 그 경로를 주면 404 다 — 화면 주소에 issue 를 실어 연다.
function issueLink(issueId) {
  if (!isLaneIssueId(issueId)) return new URL(issuePath(issueId), location.origin).href;
  const view = isAiIssueId(issueId) ? "ai" : isDlIssueId(issueId) ? "deliberation" : "safety";
  const params = new URLSearchParams();
  if (view !== HOME_VIEW) params.set("view", view);
  params.set("issue", issueId);
  return `${location.origin}/?${params}`;
}

function briefDateFromLocation() {
  return location.pathname.match(BRIEF_ROUTE)?.[1] || "";
}

function briefPath(briefingDate) {
  return `/brief/${encodeURIComponent(briefingDate)}`;
}

async function loadJSON(name) {
  const response = await fetch(`${DATA_ORIGIN}${state.dataBase}/${name}`, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${name} ${response.status}`);
  const ctype = response.headers.get("content-type") || "";
  if (!ctype.includes("json")) throw new Error(`${name} 응답이 JSON이 아님`);
  return response.json();
}

async function loadRootJSON(name, optional = false) {
  const response = await fetch(`${DATA_ORIGIN}/data/${name}`, { cache: "no-cache" });
  if (!response.ok) {
    if (optional) return null;
    throw new Error(`${name} ${response.status}`);
  }
  try { return await response.json(); } catch (error) {
    if (optional) return null;
    throw error;
  }
}

async function loadNewsShards() {
  const manifest = await loadJSON("news-manifest.json");
  const parts = await Promise.all(
    (manifest?.shards || []).map(row => loadJSON(row.file))
  );
  return parts.flat();
}

// shard 이름은 내용 지문이다(build_data.write_news_payload). 배포 전환 창에는
// 새 manifest 가 아직 안 퍼진 shard 를 가리켜 404 가 날 수 있다 — 틀린 데이터가
// 아니라 '아직 없음'이므로, 잠깐 뒤 manifest 부터 다시 받으면 한 세대로 맞는다.
const NEWS_RETRY_DELAY_MS = 1500;

async function loadNewsPayload() {
  try {
    return await loadNewsShards();
  } catch (first) {
    try {
      await new Promise(resolve => setTimeout(resolve, NEWS_RETRY_DELAY_MS));
      return await loadNewsShards();
    } catch (error) {
      // One rolling-deploy generation may still expose the legacy payload.
      // 그것도 없으면 legacy 404 가 아니라 **원래 실패**를 올린다 — 진단이 그쪽에 있다.
      return loadJSON("news.json").catch(() => { throw error; });
    }
  }
}

async function initializeDataBase() {
  if (initRetryCount > 0) {
    state.manifest = null;
    state.dataBase = "/data";
    state.systemStatus = await loadRootJSON("status.json", true);
    return;
  }
  const manifest = await loadRootJSON("manifest.json", true);
  const basePath = String(manifest?.base_path || "");
  if (manifest && /^generations\/[0-9A-Za-z-]+$/.test(basePath)) {
    state.manifest = manifest;
    state.dataBase = `/data/${basePath}`;
  } else {
    state.manifest = manifest?.generation_id ? manifest : null;
    state.dataBase = "/data";
  }
  state.systemStatus = await loadRootJSON("status.json", true);
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

function safeUrl(value) {
  try {
    const url = new URL(String(value || ""));
    return ["http:", "https:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

// CSS의 prefers-reduced-motion 전역 오버라이드는 JS 주도 스크롤·모션에는
// 적용되지 않는다 — JS 쪽 모션은 전부 이 헬퍼를 거친다.
function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function normalizedSearch(value) {
  return String(value || "").toLowerCase().replace(/\s+/g, " ").trim();
}

function dateLabel(value) {
  if (!value) return "-";
  const [, month, day] = value.split("-");
  return `${Number(month)}월 ${Number(day)}일`;
}

function dateWeekdayLabel(value) {
  if (!value) return "-";
  const parsed = new Date(`${value}T00:00:00+09:00`);
  const weekday = parsed.toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", weekday: "short" });
  return `${dateLabel(value)} (${weekday})`;
}

function dateTimeLabel(value) {
  if (!value) return "-";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value).replace("T", " ").slice(0, 16);
  return parsed.toLocaleString("ko-KR", {
    timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

// 시:분만 찍어도 되는 건 그게 오늘일 때뿐이다.
//
// 실측 2026-08-10: status.json 의 last_success_at 이 08-09 06:54 에 멈춰 있었는데
// 화면은 '정상 · 마지막 수집 06:54' 라고 썼다. 47시간 낡은 값이 오늘 아침으로
// 읽혔다 — 실제 수집기는 정상이었으므로 방향까지 반대인 거짓말이었다.
// 날짜가 오늘이 아니면 날짜를 같이 말한다. 같은 파일 아래쪽 briefingStaleDays()
// 분기가 '오류가 아니라 기준 시각을 말해 준다'로 쓰는 규칙과 같다.
function timeLabel(value) {
  if (!value) return "-";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value).slice(11, 16);
  const dateKST = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(parsed);
  if (dateKST !== todayKST()) return dateTimeLabel(value);
  return parsed.toLocaleTimeString("ko-KR", {
    timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

function relativeArticleDate(articleDate, briefingDate) {
  const article = new Date(`${articleDate}T00:00:00+09:00`);
  const briefing = new Date(`${briefingDate}T00:00:00+09:00`);
  const days = Math.round((briefing - article) / 86400000);
  if (days === 0) return "당일 보도";
  if (days === 1) return "전날 보도";
  if (days > 1) return `${days}일 전 보도`;
  return dateLabel(articleDate);
}

function sourceLabel(article) {
  const raw = article.publisher || article.domain || "출처 미상";
  // 수집기가 매체명 뒤에 도메인을 이어붙인 값("동아경제신문 & daenews.co.kr")이
  // 각주·타임라인에 그대로 나가던 것을 걷는다 — 표시층 정리다.
  return String(raw).replace(/\s*&\s*[a-z0-9.-]+\.[a-z]{2,}$/i, "");
}

function isOfficial(article) {
  const domain = String(article.domain || "").toLowerCase();
  return article.evidence_role === "primary"
    || article.source_tier === 1
    || article.article_type === "official_doc"
    || OFFICIAL_HINTS.some(hint => domain.includes(hint));
}

function officialSourceCount(issue) {
  return (issue.related_articles || []).filter(isOfficial).length;
}

function primaryTopicLabel(issue) {
  const topic = (issue.topics || [])[0];
  return topic ? TOPIC_LABELS[topic] || topic : "";
}

function briefingDates() {
  // 1단계에는 회차 객체가 하나뿐이지만 날짜 목록은 60일치가 온다. 목록을 따로
  // 보는 이유 — 이 값이 날짜 칸과 '제N호'를 동시에 정하기 때문이다.
  return state.briefingDates.length
    ? state.briefingDates
    : state.briefings.map(briefing => briefing.date);
}

function currentBriefing() {
  return state.briefings.find(briefing => briefing.date === state.briefingDate) || null;
}

// 오래된 날짜의 이슈는 briefings.json 이 아니라 그날 조각(briefings/<날짜>-<지문>.json)에
// 있다(build_data.split_briefings_payload, 2026-10-15). 60일치를 한 파일에 담다가
// Cloudflare 파일 상한의 80% 를 넘겨 배포가 막혔다. 그날을 열 때 그 조각만 받는다.
const briefingShardRequests = new Map();

function briefingNeedsShard(briefing) {
  return Boolean(briefing?.issues_in_shard && briefing.issues_shard);
}

function loadBriefingShard(briefing) {
  const key = briefing.issues_shard;
  if (!briefingShardRequests.has(key)) {
    briefingShardRequests.set(key, loadJSON(key).then(full => {
      if (String(full?.date || "") !== briefing.date) throw new Error(`${key} 날짜가 다르다`);
      briefing.issues = Array.isArray(full.issues) ? full.issues : [];
      briefing.issues_in_shard = false;
    }).catch(error => {
      // 실패는 기억하지 않는다 — 다음에 그 날짜를 열면 다시 받는다.
      briefingShardRequests.delete(key);
      throw error;
    }));
  }
  return briefingShardRequests.get(key);
}

const VERIFICATION_ORDER = ["official", "corroborated", "partial", "unverified"];
const VERIFICATION_VIEW = {
  official: { mark: "✓", label: "공식 원문 포함", detail: "이 이슈의 근거에 규제기관 또는 사업자 공식 문서가 포함돼 있습니다" },
  corroborated: { mark: "✓", label: "독립 출처 2곳+", detail: "이 이슈에 재인용 관계를 제외한 독립 출처가 2곳 이상 연결돼 있습니다" },
  partial: { mark: "·", label: "단일 출처", detail: "독립 출처 1곳이 보도했습니다" },
  unverified: { mark: "○", label: "확인 중", detail: "아직 독립·공식 근거가 확인되지 않았습니다" },
};
// 배지는 예외를 표시할 때만 정보가 된다. 단일 출처는 전체의 대다수라(실측 84%)
// 배지로 달면 신호가 죽고 사이트 전체가 미심쩍어 보인다. 근거 줄의 '독립 출처
// 1곳' 표기가 같은 사실을 이미 전달한다.
const BADGE_STATUSES = new Set(["official", "corroborated", "unverified"]);

// 검증 상태는 빌드가 판정한다. 값이 없는 구버전 데이터에서는 문장을 지어내지 않고
// 공식 출처 유무만으로 보수적으로 폴백한다.
function verificationState(issue) {
  const state = issue.verification;
  if (state && VERIFICATION_VIEW[state.status]) return state;
  const official = officialSourceCount(issue);
  return {
    status: official > 0 ? "official" : "unverified",
    source_count: (issue.related_articles || []).length,
    independent_source_count: 0,
    official_source_count: official,
    checked_at: "",
  };
}

function issueToneClass(issue) {
  const classes = [];
  if (issue.lifecycle === "quiet") classes.push("state-quiet");
  if (verificationState(issue).status === "unverified") classes.push("state-unverified");
  if (issue.importance === "must_read") classes.push("importance-high");
  else if (issue.status === "ongoing" || (issue.tracked_briefings || issue.briefing_count || 1) > 1) classes.push("importance-updated");
  else classes.push("importance-standard");
  return classes.join(" ");
}

function verificationBadge(issue, { always = false } = {}) {
  const state = verificationState(issue);
  if (!always && !BADGE_STATUSES.has(state.status)) return "";
  const view = VERIFICATION_VIEW[state.status] || VERIFICATION_VIEW.unverified;
  return `<span class="verification-badge v-${esc(state.status)}" title="${esc(view.detail)}">${view.mark} ${esc(view.label)}</span>`;
}

// 부서 보고서로 다룰 만하다고 판정된 이슈에 붙는 표식. 판정은 화면이 아니라
// 발송 파이프라인이 한다(daily_brief.build_report_recs) — 여기서는 그 결과만 옮긴다.
//
// 라벨 하나로 끝낸다. 텔레그램은 '왜'와 '추천 각도'까지 펼치지만 그건 개인
// 브리핑의 판단이고, 웹은 동료가 함께 보는 화면이다. 무엇이 후보인지는 공유할
// 수 있어도 어떻게 쓰라는 조언까지 화면이 대신 말할 자리는 아니다.
function reportPickBadge(issue) {
  const topic = (issue.report_pick || "").trim();
  if (!topic) return "";
  return `<span class="report-pick-badge" title="${esc(topic)}">📝 보고서 검토 추천</span>`;
}

// 카드 앞면의 귀속 — Semafor 철칙("무출처 관점 금지")과 Carbon Brief 발췌 공식의
// 최소 이식이다. 요약은 AI가 쓰지만 사실의 출처는 매체다. 기자명은 RSS 에 없으므로
// 매체명만 쓴다(없는 것을 만들지 않는다).
//
// 배지를 새로 만들지 않는 이유: '복수 출처'는 이미 '독립 출처 2곳+' 배지가 말한다.
// 여기서 더할 정보는 **누가 보도했나**뿐이라 이름만 얹고, 매체가 여럿일 때만
// '외 N'을 붙인다.
function issueSourceText(issue) {
  const names = [];
  for (const article of issue.related_articles || []) {
    if ((article.member_role || "card") !== "card") continue;
    const name = (article.publisher || article.domain || "").trim();
    if (name && !names.includes(name)) names.push(name);
  }
  if (!names.length) return "";
  return names.length > 1 ? `${names[0]} 외 ${names.length - 1}` : names[0];
}

// ── 변화 이력 ─────────────────────────────────────────────────────────────
//
// 발송 **전에** 내려진 판정이다. `issue_continuity` 가 "어제 대비 단계가 넘어갔나"를
// 보고 material/minor/none 을 매기고, build_data 가 그중 **같은 이슈 안에서 확인된
// 것만** change_log 로 싣는다(issue_change_log.py 에 게이트의 실측 근거가 있다).
//
// 이 화면이 하는 일은 라벨 두 칸뿐이다. 빌드가 함께 실어 보내는 `reason`
// (stage_flip·scale_advance…)과 판정 문구는 **쓰지 않는다** — 그건 event_stage 의
// 어휘 라벨이라 사건 설명이 아니고, 실측에서 「예타 면제」기사에 '정지·가동중단'이
// 붙어 있었다. 여기서 말할 수 있는 것은 "그 회차에 단계가 움직였다"까지다.
const CHANGE_LOG_LABELS = { material: "단계 이동", minor: "후속 보도" };

function changeLog(issue) {
  return (issue.change_log || []).filter(entry => CHANGE_LOG_LABELS[entry.kind]);
}

// 판정은 회차와 회차 사이에서 내려지지만 **기사일로 적는다.** 바로 아래 타임라인이
// 기사일로 서 있어서다 — 회차를 적으면 두 블록이 같은 사건을 하루 어긋나게 말하고
// (실측 그라블린: 회차 8/28 · 기사일 8/27), 읽는 사람은 가리키는 줄을 못 찾는다.
// 회차는 payload(date·prior_date)에 그대로 남아 감사에서 쓰인다.
function changeLogSpan(entry) {
  const before = entry.prior_article_date || entry.prior_date;
  const after = entry.article_date || entry.date;
  return `${dateLabel(before)} → ${dateLabel(after)}`;
}

function issueEvidenceText(issue) {
  const state = verificationState(issue);
  const articleCount = issue.article_count || (issue.related_articles || []).length;
  const parts = [`근거 ${articleCount}건`];
  if (state.independent_source_count > 0) parts.push(`독립 출처 ${state.independent_source_count}곳`);
  if (state.official_source_count > 0) parts.push(`공식 출처 ${state.official_source_count}건`);
  // 확인 시각은 빌드 시각이라 모든 카드가 같은 값이다. 상단 상태줄이 이미
  // 같은 정보를 보여주므로 여기서는 빼고 출처 구성만 남긴다.
  return parts.join(" · ");
}

// '달라진 점'은 **확인된 전이(change_log)만** 말한다 (2026-09-24 결정).
//
// 예전에는 latest_change/change_display 였다 — 최신 기사 요약과 과거 기사 요약을
// 빌드가 즉석에서 이어 붙인 "A → B" 라, 그 사이에 정말 무엇이 달라졌는지는 아무도
// 확인하지 않았다. 이 줄은 실무자가 보고서의 (변화) 칸으로 그대로 옮긴다(복사 기능).
// 틀린 변화가 보고서에 들어가는 것은 칸이 비는 것보다 나쁘다.
//
// 라이브 실측(20260924T030934Z): 이 기준으로 상세의 변화 블록 102 → 18, 오늘 카드
// 8 → 2, 첫 화면 '진행 중 이슈 변화' 13 → 2. 빈 날은 칸이 숨는다(renderContinuing).
//
// 문장은 새로 짓지 않는다 — 두 기사의 **실제 제목**을 잇는다. 판정 문구(reason)를
// 쓰지 않는 이유는 CHANGE_LOG_LABELS 주석과 같다.
function confirmedChange(issue) {
  const log = changeLog(issue);
  if (!log.length) return null;
  const entry = log.reduce((best, row) =>
    String(row.date || "") > String(best.date || "") ? row : best);
  const before = String(entry.prior_title || "").trim();
  const after = String(entry.title || "").trim();
  if (!after) return null;
  return { entry, text: before ? `${before} → ${after}` : after };
}

function issueChangeText(issue) {
  return confirmedChange(issue)?.text || "";
}

// 확인된 전이는 앞뒤 두 기사를 다 싣는다 — 예전의 '직전까지'(앞쪽만 남은 문장) 라벨은
// 더 이상 필요 없다. 라벨은 그 전이가 단계 이동인지 후속 보도인지를 말한다.
function issueChangeLabel(issue, fallback) {
  const kind = confirmedChange(issue)?.entry?.kind;
  return kind === "material" ? `${fallback} · 단계 이동` : fallback;
}

// 근거 패널과 이슈 다이얼로그가 같은 내용을 보이게 하는 단일 조립 지점.
// 두 화면을 따로 만들면 금방 갈라진다 — 컨테이너만 다르고 데이터는 여기서만 만든다.
//
// 라벨은 값에 따라 바뀐다. 고정 라벨을 쓰면 데이터가 뒷받침하지 못하는 주장을
// 하게 된다: 공식 출처가 없는데 "공식 출처"라 부르거나, 기사 1건짜리에
// "관련 보도"를 켜서 교차 확인된 것처럼 보이게 만든다.
function issueDetailModel(issue, contextDate) {
  const verification = verificationState(issue);
  const articles = [...(issue.related_articles || [])].sort((a, b) => (
    Number(isOfficial(b)) - Number(isOfficial(a)) || String(b.article_date).localeCompare(String(a.article_date))
  ));
  const officialArticles = articles.filter(isOfficial);
  const articleCount = issue.article_count || articles.length;
  const changeText = issueChangeText(issue);
  return {
    issue,
    articles,
    verification,
    evidenceText: issueEvidenceText(issue),
    // 라벨만 바꾸면 안 된다 — 공식이라 부르면 실제 공식 문서를 가리켜야 한다.
    source: officialArticles.length
      ? { label: "공식 출처", official: true, article: officialArticles[0] }
      : { label: "대표 출처", official: false, article: issue.representative_article || articles[0] || null },
    // 1건짜리는 노드를 아예 숨긴다. 켜두면 여러 출처가 교차 확인됐다는 오해를 만든다.
    media: articleCount >= 2 ? { label: `관련 보도 ${articleCount}건`, count: articleCount } : null,
    // implication(시사점)과 why_important(왜 중요한가)는 다른 축이고, 이제 각자
    // 선다. 예전에는 둘 중 하나를 골라 '산업 영향'이라는 제3의 이름으로 내보냈다 —
    // 텔레그램이 같은 문장을 '시사점'이라 부르는데 웹만 다른 이름이었고, 그 라벨이
    // 서비스의 정체성을 지웠다(docs/2026-08-04-gap-review.md).
    // 겹치는 날 한 줄을 비우는 판단은 빌드(split_interpretation)가 이미 했다.
    why: issue.why_important ? { label: "왜 중요한가", text: issue.why_important } : null,
    impact: issue.implication ? { label: "시사점", text: issue.implication } : null,
    // latest_change 는 최신 기사와 과거 기사의 요약을 즉석 비교해 만든다 — 그 변화가
    // '오늘' 생겼다는 보장이 없다. 근거일을 확인할 수 없으면 '최근'으로 둔다.
    change: changeText
      ? {
          label: issueChangeLabel(
            issue,
            contextDate && issue.last_seen === contextDate ? "오늘의 변화" : "최근 변화"),
          text: changeText,
        }
      : null,
    openQuestion: (issue.open_question || "").trim() || null,
  };
}

function setPressed(container, activeButton) {
  if (!container || !activeButton) return;
  container.querySelectorAll("button").forEach(button => {
    const active = button === activeButton;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

// 질의를 낱말로 쪼개 각각을 찾는다.
//
// 예전에는 이어 붙인 텍스트 한 덩어리에 대한 substring 이었다. 그래서 낱말 사이에
// 구두점 하나만 끼어도 통째로 빗나갔다 — `원안위 계속운전` 이 **0건**이었는데
// 제목은 `원안위, 계속운전 원전의…` 였다(2026-08-11 실측: 계속운전 11건 /
// 원안위 계속운전 0건). 검색에서 0건은 "그런 이슈가 없다"로 읽히므로 거짓 음성이
// 권위 있게 보인다 — 리서치 도구에서 가장 나쁜 실패다.
//
// 정규화는 드롭다운과 같은 `searchNormalize` 를 쓴다. 두 경로가 다른 정규화를
// 쓰고 있어서 같은 질의가 목록과 결과 페이지에서 다르게 나왔다.
function queryTokens(query) {
  return String(query || "").trim().split(/\s+/).filter(Boolean);
}

function matchesQuery(text, query) {
  const tokens = queryTokens(query);
  if (!tokens.length) return true;
  const haystack = searchNormalize(text);
  return tokens.every(token => haystack.includes(searchNormalize(token)));
}

function markMatch(value, query) {
  const text = String(value || "");
  const tokens = queryTokens(query);
  if (!tokens.length) return esc(text);
  // 긴 낱말부터 시도해야 짧은 것이 긴 것 안쪽을 먼저 먹지 않는다.
  const pattern = tokens
    .slice()
    .sort((a, b) => b.length - a.length)
    .map(token => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|");
  const regex = new RegExp(pattern, "gi");
  let cursor = 0;
  let output = "";
  let hit;
  while ((hit = regex.exec(text)) !== null) {
    if (hit.index < cursor) continue;          // 겹치는 표시는 건너뛴다
    output += esc(text.slice(cursor, hit.index));
    output += `<mark>${esc(hit[0])}</mark>`;
    cursor = hit.index + hit[0].length;
    if (hit[0].length === 0) regex.lastIndex += 1;
  }
  return output + esc(text.slice(cursor));
}

function scrollToPageTop() {
  const root = document.documentElement;
  const previousBehavior = root.style.scrollBehavior;
  root.style.scrollBehavior = "auto";
  window.scrollTo(0, 0);
  root.style.scrollBehavior = previousBehavior;
}

function showToast(message, actionLabel = "", action = null) {
  const toast = document.getElementById("toast");
  window.clearTimeout(toastTimer);
  toast.innerHTML = `<span>${esc(message)}</span>${actionLabel ? `<button type="button">${esc(actionLabel)}</button>` : ""}`;
  toast.hidden = false;
  const button = toast.querySelector("button");
  if (button && action) button.addEventListener("click", () => { action(); toast.hidden = true; }, { once: true });
  toastTimer = window.setTimeout(() => { toast.hidden = true; }, 4000);
  toast.addEventListener("mouseenter", () => window.clearTimeout(toastTimer), { once: true });
}

function loadSaved() {
  try {
    state.savedIds = new Set(JSON.parse(localStorage.getItem("nuclens-saved-issues") || "[]"));
  } catch {
    state.savedIds = new Set();
  }
  // 저장 시점 스냅샷(제목·날짜) — issue_id 는 클러스터 재계산에서 깨질 수 있는
  // 파생 키다(알려진 결함). 스냅샷이 있으면 깨진 저장을 톰스톤으로 보여주고
  // 제목 검색으로 다시 찾게 한다 — 조용한 소실 대신 비파괴 안내.
  try {
    const raw = JSON.parse(localStorage.getItem("nuclens-saved-meta") || "{}");
    state.savedMeta = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  } catch {
    state.savedMeta = {};
  }
  renderSavedCount();
}

/* ── 저장한 이슈의 옛 주소 복구 ────────────────────────────────────
   `issue_id` 는 예전에 클러스터 재계산마다 옮겨 다녔다(실측 2026-09-12: 11일에
   16.8%). PR #107 이 원장에서 신원을 물려받게 해 이동을 멈췄지만, **그 전에
   저장된 id 는 이미 옛 주소다** — 리다이렉트는 주소를 직접 열 때만 작동하고
   localStorage 에 키로 박힌 값은 구해 주지 못한다.

   그래서 원장의 별칭표(`issue_aliases.json`)로 옮겨 적는다. 순수 함수로 두는
   이유는 이 자리가 사용자의 의도(저장)를 다루는 곳이라 node 검사로 잠가야
   하기 때문이다.

   사슬은 따라간다 — A→B→C 로 두 번 옮겨간 저장도 C 에 닿아야 한다. 고리를
   만나면 멈춘다(원장도 같은 규칙: `issue_ledger.alias_target`). */
const ALIAS_CHAIN_LIMIT = 8;

function resolveAlias(issueId, aliases) {
  let current = issueId;
  const seen = new Set([current]);
  for (let step = 0; step < ALIAS_CHAIN_LIMIT; step += 1) {
    const next = aliases?.[current];
    if (!next || seen.has(next)) break;
    seen.add(next);
    current = next;
  }
  return current;
}

function migrateSavedIds(savedIds, savedMeta, aliases, liveIds) {
  const source = [...savedIds];
  // 살아 있는 id 는 건드리지 않는다 — 별칭표에 옛 항목이 남아 있어도
  // 현재 카탈로그가 이긴다.
  const targets = source.map(
    id => (liveIds?.has?.(id) ? id : resolveAlias(id, aliases)));
  const ids = [];
  targets.forEach(target => { if (!ids.includes(target)) ids.push(target); });
  const moved = targets.filter((target, index) => target !== source[index]).length;

  // 스냅샷은 두 번에 걸쳐 옮긴다. **그 id 로 직접 저장한 것이 먼저다** — 옛 id 와
  // 새 id 를 둘 다 저장해 둔 사람에게, 옮겨 온 옛 스냅샷이 직접 저장한 값을
  // 덮으면 제목·날짜가 과거로 되돌아간다.
  const meta = {};
  ids.forEach(id => { if (savedMeta?.[id]) meta[id] = savedMeta[id]; });
  source.forEach((id, index) => {
    const target = targets[index];
    if (!meta[target] && savedMeta?.[id]) meta[target] = savedMeta[id];
  });
  return { ids, meta, moved };
}

// 저장·공유·최근 본 이슈가 함께 쓰는 조회. 레인 이슈는 state.issues 에 없어서, 거기서만 찾으면
// 저장 목록에 「제목을 알 수 없는 이슈」로 서고 공유 단추는 아무 일도 하지 않는다.
function catalogIssueById(issueId) {
  if (isLaneIssueId(issueId)) return currentIssueById(issueId);
  return state.issues.find(issue => issue.issue_id === issueId) || null;
}

function savedLiveIssues() {
  const lanes = [...state.savedIds].filter(isLaneIssueId).map(catalogIssueById).filter(Boolean);
  return [...state.issues.filter(issue => state.savedIds.has(issue.issue_id)), ...lanes];
}

function persistSaved() {
  try {
    localStorage.setItem("nuclens-saved-issues", JSON.stringify([...state.savedIds]));
    const meta = {};
    state.savedIds.forEach(id => {
      const issue = catalogIssueById(id);
      meta[id] = issue
        ? { title: issue.title || "", last_seen: issue.last_seen || "" }
        : state.savedMeta?.[id] || { title: "", last_seen: "" };
    });
    state.savedMeta = meta;
    localStorage.setItem("nuclens-saved-meta", JSON.stringify(meta));
  } catch { /* 저장 실패가 화면을 죽이면 안 된다 */ }
  renderSavedCount();
}

function renderSavedCount() {
  // 데스크톱 탭·모바일 탭 배지를 함께 갱신한다. 0이면 데스크톱 배지는 숨긴다
  // (숫자 0 배지는 정보가 아니라 소음이다 — 모바일 탭은 자리 유지를 위해 남긴다).
  document.querySelectorAll("[data-saved-count]").forEach(badge => {
    badge.textContent = String(state.savedIds.size);
    if (badge.dataset.savedCount === "desktop") badge.hidden = state.savedIds.size === 0;
  });
}

/* ── 엔티티 팔로우 ──────────────────────────────────────────────────
   이번 범위의 팔로우는 **엔티티 한정**이다(주제·국가는 필터로 충분 — 후속).
   확인 시각은 엔티티별 개별 저장(nuclens-follow-seen) — 단일 last-visit 는
   저장 화면에 들어오기만 해도 모든 배지가 꺼지는 구조라 쓰지 않는다.
   갱신 시점: ①해당 엔티티 페이지를 실제로 열었을 때 ②팔로우 시작 시(보고
   있는 화면이 곧 그 페이지다). 저장 화면 진입은 갱신하지 않는다. */
function loadFollows() {
  try {
    const raw = JSON.parse(localStorage.getItem("nuclens-follows") || "[]");
    state.follows = new Set(Array.isArray(raw) ? raw.filter(id => typeof id === "string") : []);
  } catch {
    state.follows = new Set();
  }
  try {
    const seen = JSON.parse(localStorage.getItem("nuclens-follow-seen") || "{}");
    state.followSeen = seen && typeof seen === "object" && !Array.isArray(seen) ? seen : {};
  } catch {
    state.followSeen = {};
  }
}

function persistFollows() {
  try {
    localStorage.setItem("nuclens-follows", JSON.stringify([...state.follows]));
    localStorage.setItem("nuclens-follow-seen", JSON.stringify(state.followSeen));
  } catch { /* 저장 실패가 화면을 죽이면 안 된다 */ }
}

function markEntitySeen(entityId) {
  const stamp = state.meta?.latest_briefing_date || "";
  if (!entityId || !stamp) return;
  if (state.followSeen[entityId] === stamp) return;
  state.followSeen[entityId] = stamp;
  persistFollows();
}

function toggleFollow(entityId) {
  if (!entityId) return;
  if (state.follows.has(entityId)) {
    state.follows.delete(entityId);
    delete state.followSeen[entityId];
    showToast("팔로우를 해제했습니다");
  } else {
    state.follows.add(entityId);
    // 시작 시점 = 확인 시점 — 지금 보고 있는 것까지가 '본 것'이고,
    // 배지는 이후 도착분만 센다.
    state.followSeen[entityId] = state.meta?.latest_briefing_date || "";
    showToast("대상을 팔로우합니다 — 새 이슈가 저장 탭에 표시됩니다");
  }
  persistFollows();
  renderEntityHeader();
  if (state.view === "saved") renderSaved();
}

function entityNewIssueCount(entityId) {
  const seen = state.followSeen?.[entityId] || "";
  return state.issues.filter(issue =>
    (issue.entity_ids || []).includes(entityId)
    && issue.last_seen && issue.last_seen > seen).length;
}

function renderFollowPanel() {
  const panel = document.getElementById("followPanel");
  if (!panel) return;
  const followed = [...state.follows]
    .map(id => entityById(id))
    .filter(Boolean)
    .sort((a, b) => entityNewIssueCount(b.id) - entityNewIssueCount(a.id)
      || String(b.latest_issue_date).localeCompare(String(a.latest_issue_date)));
  // 머리는 두 상태 모두에서 선다. 빈 상태일 때만 생략하면 이 화면의 구역
  // 번호가 01 없이 02 부터 시작해 빠진 칸처럼 읽힌다(실측).
  const heading = `<div class="section-heading compact"><div class="section-title"><span class="sec-no" aria-hidden="true">01</span><h2>팔로우한 대상</h2></div></div>`;
  if (!followed.length) {
    panel.innerHTML = heading + `<p class="follow-empty">탐색에서 원전·기업·기관을 팔로우하면 새 이슈를 여기서 셉니다.
      <button type="button" data-go-view="search">탐색 열기</button></p>`;
    return;
  }
  panel.innerHTML = heading
    + followed.map(entity => {
      const fresh = entityNewIssueCount(entity.id);
      return `<div class="follow-row">
        <button type="button" class="follow-open" data-follow-open="${esc(entity.id)}">
          <small>${esc(ENTITY_TYPE_LABELS[entity.type] || "")}</small>
          <strong>${esc(entity.name_kr)}</strong>
          ${fresh ? `<span class="follow-fresh">새 이슈 ${fresh}</span>` : `<span class="follow-quiet">새 이슈 없음</span>`}
        </button>
        <button type="button" class="text-action" data-unfollow="${esc(entity.id)}" aria-label="${esc(entity.name_kr)} 팔로우 해제">해제</button>
      </div>`;
    }).join("");
}

/* ── 최근 본 이슈 ──────────────────────────────────────────────────
   상세(다이얼로그·근거 패널)를 연 이슈의 흔적, MRU 8. 저장과 다른 축이다 —
   저장은 의도, 이건 발자취. 그래서 재클러스터로 사라진 id 는 톰스톤 없이
   조용히 떨어진다(발자취는 복구 대상이 아니다). */
function loadRecentIssues() {
  try {
    const raw = JSON.parse(localStorage.getItem("nuclens-recent-issues") || "[]");
    return Array.isArray(raw) ? raw.filter(id => typeof id === "string").slice(0, 8) : [];
  } catch { return []; }
}

function recordRecentIssue(issueId) {
  if (!issueId) return;
  const rest = loadRecentIssues().filter(id => id !== issueId);
  try { localStorage.setItem("nuclens-recent-issues", JSON.stringify([issueId, ...rest].slice(0, 8))); }
  catch { /* 저장 실패가 화면을 죽이면 안 된다 */ }
}

function renderRecentIssues() {
  const panel = document.getElementById("recentPanel");
  if (!panel) return;
  const rows = loadRecentIssues()
    .map(catalogIssueById)
    .filter(Boolean);
  panel.hidden = rows.length === 0;
  document.getElementById("recentIssueList").innerHTML = rows.map(issue => `<li>
    <button type="button" class="recent-open" data-issue-id="${esc(issue.issue_id)}">
      <strong>${esc(issue.title)}</strong>
      <small>${esc(dateLabel(issue.last_seen))} · 근거 ${issue.article_count || 0}건</small>
    </button>
  </li>`).join("");
}

/* ── 지난 확인 이후 ────────────────────────────────────────────────
   방문 간격을 잇는 한 줄. 기준점은 '마지막으로 본 브리핑 날짜'(nuclens-last-visit)
   하나다 — 팔로우 배지처럼 엔티티별로 가르지 않는 건, 여기서 말하는 것이
   특정 대상이 아니라 지면 전체이기 때문이다. 렌더 즉시 기준점을 오늘로 옮기므로
   한 방문에 한 번만 뜬다. 숫자는 전부 로컬 데이터에서 센다(추정 0). */
function loadLastVisit() {
  try {
    const raw = JSON.parse(localStorage.getItem("nuclens-last-visit") || "null");
    return raw && typeof raw === "object" && typeof raw.date === "string" ? raw : null;
  } catch { return null; }
}

function renderReturnNote() {
  const box = document.getElementById("returnNote");
  if (!box) return;
  const latest = state.meta?.latest_briefing_date || "";
  const since = loadLastVisit()?.date || "";
  try { localStorage.setItem("nuclens-last-visit", JSON.stringify({ date: latest })); }
  catch { /* 저장 실패가 화면을 죽이면 안 된다 */ }
  if (!latest || !since || since >= latest) { box.hidden = true; return; }
  const missed = state.briefings
    .filter(briefing => briefing.date > since
      && ((briefing.issues || []).length || Number(briefing.issue_count || 0)))
    .sort((a, b) => a.date.localeCompare(b.date));
  const fresh = state.issues.filter(issue => (issue.first_seen || "") > since).length;
  const moved = state.issues.filter(issue =>
    (issue.first_seen || "") <= since && (issue.last_seen || "") > since).length;
  if (!missed.length && !fresh && !moved) { box.hidden = true; return; }
  const parts = [];
  if (missed.length) parts.push(`브리핑 <strong>${missed.length}건</strong>`);
  if (fresh) parts.push(`새 이슈 <strong>${fresh}</strong>`);
  if (moved) parts.push(`이어진 이슈 <strong>${moved}</strong>`);
  box.hidden = false;
  box.innerHTML = `<span>지난 확인 ${esc(dateLabel(since))} 이후 — ${parts.join(" · ")}</span>`
    + (missed.length > 1
      ? `<button type="button" data-return-date="${esc(missed[0].date)}">놓친 브리핑부터 보기 <span aria-hidden="true">→</span></button>`
      : "");
}

// 재클러스터로 목록에서 사라진 저장 이슈 — 스냅샷으로 세운 묘비 카드.
function savedTombstone(issueId, meta) {
  const title = meta?.title || "제목을 알 수 없는 이슈";
  const date = meta?.last_seen ? `${dateLabel(meta.last_seen)} 저장 당시` : "";
  return `<article class="issue-card tombstone-card">
    <div class="issue-body">
      <h3>${esc(title)}</h3>
      <p class="tombstone-note">이 이슈는 재구성되어 현재 목록에 없습니다.${date ? ` (${esc(date)})` : ""}</p>
    </div>
    <div class="issue-actions">
      ${meta?.title ? `<button class="text-action" type="button" data-requery="${esc(meta.title)}">제목으로 다시 찾기</button>` : ""}
      <button class="text-action" type="button" data-save-issue="${esc(issueId)}">저장 해제</button>
    </div>
  </article>`;
}

function toggleSaved(issueId) {
  const saved = state.savedIds.has(issueId);
  if (saved) state.savedIds.delete(issueId);
  else state.savedIds.add(issueId);
  persistSaved();
  if (!SAFETY_EDITION) renderBriefing();
  renderArchiveSearch();
  renderSaved();
  // 열려 있는 상세의 단추도 따라 바뀐다 — 「저장」인 채로 두면 다시 눌러 해제하게 된다.
  document.querySelectorAll("#issueDialog [data-save-issue]").forEach(button => {
    if (button.dataset.saveIssue === issueId) button.textContent = saved ? "저장" : "저장됨";
  });
  showToast(saved ? "저장을 해제했습니다" : "이슈를 저장했습니다");
}

async function shareIssue(issueId) {
  const issue = catalogIssueById(issueId)
    || currentBriefing()?.issues.find(item => item.issue_id === issueId);
  if (!issue) return;
  const url = issueLink(issueId);
  try {
    if (navigator.share) await navigator.share({ title: issue.title, text: issue.title, url });
    else {
      await navigator.clipboard.writeText(url);
      showToast("이슈 링크를 복사했습니다");
    }
  } catch (error) {
    if (error?.name !== "AbortError") showToast("공유 링크를 만들지 못했습니다");
  }
}

// 안전 전용 판의 상태. 브리핑 발행이 아니라 **수집이 제때 돌았는가**만 말한다. 수집은 3시간마다다.
const SAFETY_STALE_HOURS = 9;

function renderSafetyStatus() {
  const collectedAt = state.systemStatus?.collector_stamp || state.sf?.generated_at || state.meta?.generated_at;
  const age = (Date.now() - new Date(collectedAt).getTime()) / 3600000;
  const total = sfIssues().length;
  const latest = sfRounds()[0];
  let [status, lead, message] = ["ok", "정상", `마지막 수집 ${timeLabel(collectedAt)}`];
  if (state.offline) [status, lead, message] = ["warning", "연결 끊김", "마지막으로 불러온 안전 소식을 보고 있습니다"];
  else if (state.systemStatus?.state === "error") {
    [status, lead, message] = ["error", "수집 오류", `마지막 수집 ${dateTimeLabel(collectedAt)} · 원인을 확인하고 있습니다`];
  } else if (!(age <= SAFETY_STALE_HOURS)) {
    [status, lead, message] = ["warning", "업데이트 지연", `마지막 수집 ${dateTimeLabel(collectedAt)}의 소식을 보고 있습니다`];
  }
  const strip = document.getElementById("systemStatus");
  strip.className = `status-strip ${status}`;
  strip.innerHTML = `<div class="wrap status-strip-inner"><span class="status-lead"><span class="status-dot" aria-hidden="true"></span><strong>${lead}</strong></span>${
    message.split(" · ").map(part => `<span class="status-item">${esc(part)}</span>`).join("")}</div>`;
  const header = document.getElementById("headerStatus");
  header.className = `header-status ${status}`;
  header.innerHTML = `<i aria-hidden="true"></i><span>${esc(timeLabel(collectedAt))} · 사건 ${total}</span>`;
  header.setAttribute("aria-label", `데이터 상태 ${lead} · 마지막 수집 ${timeLabel(collectedAt)}`);
  document.getElementById("footerStatus").textContent = `서비스 상태 ${lead} · 마지막 갱신 ${dateTimeLabel(collectedAt)}`;
  const rows = [["상태", lead], ["마지막 수집", dateTimeLabel(collectedAt)],
    ["최근 회차", latest ? `${dateLabel(latest.date)} · 사건 ${latest.issue_ids.length}건` : "—"],
    ["모아 둔 사건", `${total}건`], ["갱신 주기", "3시간 간격"]];
  document.getElementById("statusDialogContent").innerHTML = `<dl class="status-details">${
    rows.map(([key, value]) => `<div><dt>${key}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>${status === "ok" ? "" : `<p>${esc(message)}</p>`}`;
}

function renderSystemStatus() {
  if (SAFETY_EDITION) { renderSafetyStatus(); return; }
  const strip = document.getElementById("systemStatus");
  const header = document.getElementById("headerStatus");
  const footer = document.getElementById("footerStatus");
  const briefing = currentBriefing() || state.briefings[0] || {};
  // '마지막 수집'은 **수집기가 마지막으로 돈 시각**이다(3시간마다). last_success_at
  // 은 build_data 가 "마지막 정상 **브리핑**"으로 정의한 값이라(하루 1회) 그걸
  // 수집 시각이라 부르면 오후 내내 아침 시각이 떠 있다 — 2026-08-11 21:49 KST 에
  // '마지막 수집 07:05' 였고, 실제 수집은 20:35 였다. 14.7시간 밀린 것처럼 읽힌다.
  // status.json 은 collector_stamp 를 이미 싣고 있었는데 화면이 안 쓰고 있었다.
  const collectedAt = state.systemStatus?.collector_stamp
    || state.manifest?.generated_at || state.meta?.generated_at;
  // 브리핑 쪽 문구가 쓰는 값 — 이쪽은 last_success_at 이 맞다.
  const briefedAt = state.systemStatus?.last_success_at || collectedAt;
  let status = "ok";
  let lead = "정상";
  // 정상일 때의 문구에서 뺀 둘: '1차 출처 0건' 은 값이 0 인 날이 대부분이라
  // 처음 온 사람에게 '출처 없는 사이트'로 읽혔고, '다음 갱신 2시간 이내' 는
  // 읽는 사람이 할 일이 없는 운영 일정이다. 둘 다 상태 다이얼로그에 남는다.
  let message = `마지막 수집 ${timeLabel(collectedAt)} · 오늘 기사 ${briefing.article_count || 0}건 · 이슈 ${briefing.issue_count || 0}건`;

  if (state.offline) {
    status = "warning";
    lead = "연결 끊김";
    message = `마지막으로 불러온 ${timeLabel(briefedAt)} 브리핑을 보고 있습니다`;
  } else if (state.systemStatus?.state === "error") {
    status = "error";
    lead = "수집 오류";
    message = `마지막 정상 브리핑 ${dateTimeLabel(briefedAt)} · ${state.systemStatus.message || "원인을 확인하고 있습니다"}`;
  } else if (state.systemStatus?.state === "refreshing") {
    status = "refreshing";
    lead = "검증 중";
    message = "새 데이터를 검증하고 있습니다 · 완료 전까지 마지막 정상 데이터를 표시합니다";
  } else if (state.systemStatus && !state.systemStatus.watcher_running) {
    // 이 분기에 오는 사태는 **브리핑** 쪽뿐이다. 수집이 멈춘 날은 build_data 가
    // state=error 로 올리므로 위 분기가 먼저 받는다(build_data.system_status).
    // 그런데 문구가 수집이 멈춘 것처럼 박혀 있어, 수집이 멀쩡한데도
    // 수집기를 의심하게 만들었다 — 2026-08-16: collector_stamp 는 1시간 전이고
    // state 도 ok 인데 배너는 수집 중지였다. 실제 사태는 브리핑이 36시간 넘게
    // 안 나온 것. build_data 는 '브리핑이 2일째 갱신되지 않았습니다'라는 정확한
    // 문장을 status.json 에 이미 싣고 있는데 여기서만 그걸 버렸다. 바로 위
    // error 분기는 같은 필드를 제대로 쓴다 — 어긋난 쪽은 이 분기다.
    status = "warning";
    lead = "업데이트 지연";
    message = `${state.systemStatus.message || "브리핑이 갱신되지 않았습니다"}`
      + ` · 마지막 정상 브리핑 ${dateTimeLabel(briefedAt)}`;
  } else if (briefingStaleDays() > 0) {
    // 수집기가 돌고 status.json 이 ok 인데도 새 브리핑이 안 나오는 날이 있다.
    // 그때 '정상'이라고 쓰면 사용자는 오늘 것을 보고 있다고 믿는다 — 가장 나쁜
    // 실패다. 오류가 아니라 **기준 시각**을 말해 준다.
    const days = briefingStaleDays();
    status = "warning";
    lead = "업데이트 지연";
    message = `${days}일 전(${dateLabel(state.meta.latest_briefing_date)}) 브리핑을 보고 있습니다 · 마지막 수집 ${timeLabel(collectedAt)}`;
  }

  strip.className = `status-strip ${status}`;
  // 한 줄 nowrap 이라 390px 에서 714px 중 절반이 잘렸고 스크롤 힌트도 없었다.
  // 항목마다 span 을 주면 좁은 화면에서 항목 단위로 접힌다 — '오늘 수집 기/사
  // 8건' 처럼 낱말이 갈라지지 않는다. 구분자 '·' 는 CSS ::before 가 그린다.
  const items = String(message).split(" · ").map(part => `<span class="status-item">${esc(part)}</span>`).join("");
  strip.innerHTML = `<div class="wrap status-strip-inner"><span class="status-lead"><span class="status-dot" aria-hidden="true"></span><strong>${lead}</strong></span>${items}</div>`;
  header.className = `header-status ${status}`;
  header.innerHTML = `<i aria-hidden="true"></i><span>${timeLabel(collectedAt)} · 이슈 ${state.issues.length}</span>`;
  // 좁은 화면에서는 위 span 이 숨겨져 이 버튼에 읽을 이름이 남지 않는다.
  header.setAttribute("aria-label", `데이터 상태 ${lead} · 마지막 수집 ${timeLabel(collectedAt)}`);
  footer.textContent = `서비스 상태 ${lead} · 마지막 갱신 ${dateTimeLabel(collectedAt)}`;
  // 정부·기관이 낸 원문은 0 건인 날이 대부분이다. 0 을 띄우면 결함으로 읽히므로
  // 있는 날에만 줄을 만든다 — 이 저장소가 검증 배지에 쓰는 규칙과 같다.
  const primaryCount = briefing.primary_source_count ?? 0;
  document.getElementById("statusDialogContent").innerHTML = `
    <dl class="status-details">
      <div><dt>상태</dt><dd>${esc(lead)}</dd></div>
      <div><dt>마지막 수집</dt><dd>${esc(dateTimeLabel(collectedAt))}</dd></div>
      <div><dt>마지막 정상 브리핑</dt><dd>${esc(dateTimeLabel(briefedAt))}</dd></div>
      <div><dt>보고 있는 브리핑</dt><dd>${esc(dateLabel(state.meta?.latest_briefing_date) || "—")}</dd></div>
      <div><dt>오늘 원문</dt><dd>${briefing.article_count || 0}건</dd></div>
      <div><dt>연결 이슈</dt><dd>${briefing.issue_count || 0}개</dd></div>
      ${primaryCount ? `<div><dt>정부·기관 원문</dt><dd>${primaryCount}건</dd></div>` : ""}
      <div><dt>갱신 주기</dt><dd>3시간 간격</dd></div>
    </dl>${status === "ok" ? "" : `<p>${esc(message)}</p>`}`;
  // 흐름 탭 방법론 단락의 수집원 수 — meta 가 실어 온 sources.json 카운트.
  const tiers = state.meta?.source_tiers;
  const methodologySources = document.getElementById("methodologySources");
  if (methodologySources && tiers) methodologySources.textContent = String((tiers.tier1 || 0) + (tiers.tier2 || 0));
}

async function checkForNewGeneration() {
  try {
    const meta = await loadRootJSON("meta.json", true);
    const current = state.meta?.generated_at || "";
    if (meta?.generated_at && current && meta.generated_at > current && state.pendingGeneration !== meta.generated_at) {
      state.pendingGeneration = meta.generated_at;
      showToast(SAFETY_EDITION ? "새 안전 소식이 들어왔습니다" : "새 브리핑이 추가됐습니다", "지금 보기", () => location.reload());
      return;
    }
    const manifest = await loadRootJSON("manifest.json", true);
    if (manifest?.generation_id && state.manifest?.generation_id
        && manifest.generation_id !== state.manifest.generation_id
        && state.pendingGeneration !== manifest.generation_id) {
      state.pendingGeneration = manifest.generation_id;
      showToast(SAFETY_EDITION ? "새 안전 소식이 들어왔습니다" : "새 브리핑이 추가됐습니다", "지금 보기", () => location.reload());
    }
  } catch {
    // 다음 확인 주기에서 다시 시도한다.
  }
}

function syncUrl(mode = "replace") {
  const params = new URLSearchParams();
  if (state.briefingDate) params.set("date", state.briefingDate);
  if (state.region !== "전체") params.set("region", state.region);
  if (state.topic !== "전체") params.set("topic", state.topic);
  if (state.view !== HOME_VIEW) params.set("view", state.view);
  if (state.archiveQuery) params.set("q", state.archiveQuery);
  if (state.archiveEntity) params.set("ent", state.archiveEntity);
  if (state.agendaId) params.set("agenda", state.agendaId);
  if (state.view === "longterm" && state.threadId) params.set("th", state.threadId);
  if (state.view === "ai" && state.aiDate && state.aiDate !== aiRounds()[0]?.date) params.set("aid", state.aiDate);
  if (state.view === "ai" && state.aiSpan === "week") params.set("aw", "1");
  if (state.view === "deliberation" && state.dlDate && state.dlDate !== dlRounds()[0]?.date) params.set("did", state.dlDate);
  if (state.view === "deliberation" && state.dlSpan === "week") params.set("dw", "1");
  if (state.view === "deliberation" && state.dlMode === "articles") params.set("dm", "a");
  if (state.view === "safety") {
    if (state.sfDate && state.sfDate !== sfRounds()[0]?.date) params.set("sd", state.sfDate);
    if (state.sfSpan === "week") params.set("sw", "1");
    if (state.sfField !== "all") params.set("sf", state.sfField);
    if (state.sfRegion !== "전체") params.set("sr", state.sfRegion);
    if (state.sfType !== "전체") params.set("st", state.sfType);
  }
  if (state.archiveScope === "safety" && state.archiveField !== "all") params.set("af", state.archiveField);
  // AI·공론화·안전 이슈에는 /issue/<id>/ 정적 페이지가 없다 — 그 경로를 쓰면 새로고침이 404 다.
  if (state.issueId && isLaneIssueId(state.issueId)) params.set("issue", state.issueId);
  if (state.archiveScope !== HOME_SCOPE) params.set("as", state.archiveScope);
  if (state.archiveRegion !== "전체") params.set("ar", state.archiveRegion);
  if (state.archiveTopic !== "전체") params.set("at", state.archiveTopic);
  if (state.archiveDomain) params.set("ad", state.archiveDomain);
  if (state.archivePeriod !== "all") params.set("ap", state.archivePeriod);
  if (state.archiveVerification !== "전체") params.set("av", state.archiveVerification);
  const query = params.toString();
  const path = state.issueId && state.view !== "trend" && !isLaneIssueId(state.issueId)
    ? issuePath(state.issueId)
    : (briefRouteOwned && state.view === "news" && state.briefingDate ? briefPath(state.briefingDate) : "/");
  const url = `${path}${query ? `?${query}` : ""}`;
  const historyState = { ...(history.state || {}), nuclensIssue: state.issueId || null };
  if (mode === "push") history.pushState(historyState, "", url);
  else history.replaceState(historyState, "", url);
}

function restoreUrlState() {
  const params = new URLSearchParams(location.search);
  const requestedDate = briefDateFromLocation() || params.get("date");
  if (briefingDates().includes(requestedDate)) state.briefingDate = requestedDate;
  const requestedRegion = params.get("region");
  if (["전체", "국내", "해외"].includes(requestedRegion)) state.region = requestedRegion;
  state.topic = params.get("topic") || "전체";
  const requestedView = ({ saved: "search", pubs: "report" })[params.get("view")] || params.get("view");
  state.view = briefDateFromLocation() ? "news" : (VIEW_IDS.includes(requestedView) ? requestedView : HOME_VIEW);
  state.issueId = issueIdFromLocation() || params.get("issue") || "";
  state.archiveQuery = normalizedSearch(params.get("q") || params.get("aq"));
  // ent 딥링크는 탐색 화면을 전제한다 — view 파라미터가 따로 없으면 그리로 간다.
  state.archiveEntity = params.get("ent") || "";
  if (state.archiveEntity && !params.get("view")) state.view = "search";
  // agenda 딥링크는 보고서 화면을 전제한다 (같은 규약).
  state.agendaId = params.get("agenda") || "";
  if (state.agendaId && !params.get("view")) state.view = "report";
  // `?th=` 딥링크는 장기 스토리 화면을 전제한다. 화면이 닫혀 있으면(데이터가
  // 낡았거나 계약이 달라졌으면) 조용히 오늘로 떨군다 — 빈 화면을 주지 않는다.
  state.threadId = resolveThreadId(params.get("th") || "");
  if (state.threadId && !params.get("view") && longTermReady()) state.view = "longterm";
  if (state.view === "longterm" && !longTermReady()) { state.view = "news"; state.threadId = ""; }
  state.archiveScope = ["all", "ai", "deliberation", "safety"].includes(params.get("as")) ? params.get("as") : HOME_SCOPE;
  if (SAFETY_EDITION) state.archiveScope = HOME_SCOPE;
  state.archiveField = SF_FIELDS.includes(params.get("af")) ? params.get("af") : "all";
  state.sfDate = params.get("sd") || "";
  state.sfSpan = params.get("sw") === "1" ? "week" : (state.sfDate ? "day" : "");
  state.sfField = SF_FIELDS.includes(params.get("sf")) ? params.get("sf") : "all";
  state.sfRegion = ["국내", "해외"].includes(params.get("sr")) ? params.get("sr") : "전체";
  state.sfType = params.get("st") || "전체";
  state.dlDate = params.get("did") || "";
  state.dlSpan = params.get("dw") === "1" ? "week" : (state.dlDate ? "day" : "");
  state.dlMode = params.get("dm") === "a" ? "articles" : "events";
  state.aiDate = params.get("aid") || "";
  state.aiSpan = params.get("aw") === "1" ? "week" : (state.aiDate ? "day" : "");
  state.archiveRegion = ["전체", "국내", "해외"].includes(params.get("ar")) ? params.get("ar") : "전체";
  state.archiveTopic = params.get("at") || "전체";
  state.archiveDomain = params.get("ad") || "";
  state.archivePeriod = ["7", "30", "all"].includes(params.get("ap")) ? params.get("ap") : "all";
  state.archiveVerification = ["verified", "unverified"].includes(params.get("av")) ? params.get("av") : "전체";
}

function renderTopicSelects() {
  const briefingCounts = new Map();
  state.briefings.forEach(briefing => briefing.issues.forEach(issue => {
    (issue.topics || []).forEach(topic => briefingCounts.set(topic, (briefingCounts.get(topic) || 0) + 1));
  }));
  const archiveCounts = new Map();
  archivePool().forEach(issue => (issue.topics || []).forEach(topic => {
    archiveCounts.set(topic, (archiveCounts.get(topic) || 0) + 1);
  }));
  [
    ["archiveTopic", archiveCounts, state.archiveTopic],
  ].forEach(([id, counts, selected]) => {
    const select = document.getElementById(id);
    const topics = [...counts].sort((a, b) => b[1] - a[1] || String(TOPIC_LABELS[a[0]] || a[0]).localeCompare(String(TOPIC_LABELS[b[0]] || b[0]), "ko"));
    select.innerHTML = '<option value="전체">전체 주제</option>' + topics.map(([topic, count]) => (
      `<option value="${esc(topic)}">${esc(TOPIC_LABELS[topic] || topic)} · ${count}</option>`
    )).join("");
    select.value = counts.has(selected) ? selected : "전체";
  });
}

function renderDateSelect() {
  const select = document.getElementById("dateSel");
  const dates = briefingDates();
  select.innerHTML = dates.map(date => (
    `<option value="${esc(date)}">${esc(dateWeekdayLabel(date))}</option>`
  )).join("");
  select.value = state.briefingDate;
  const index = dates.indexOf(state.briefingDate);
  // 1단계(축약본)에는 최신 회차 하나만 있다. 다른 날짜를 고를 수 있게 두면 빈
  // 화면이 뜬다 — 2단계가 도착할 때까지 잠근다(보통 1~3초). 잠그는 쪽이
  // 누르면 아무 일도 안 일어나는 쪽보다 정직하다.
  const locked = state.partial;
  select.disabled = locked;
  document.getElementById("prevDay").disabled = locked || index < 0 || index >= dates.length - 1;
  document.getElementById("nextDay").disabled = locked || index <= 0;
}

function issueMatchesRegion(issue) {
  if (state.region === "전체") return true;
  return (issue.related_articles || []).some(article => article.region === state.region);
}

function issueMatchesFilters(issue) {
  if (!issueMatchesRegion(issue)) return false;
  return state.topic === "전체" || (issue.topics || []).includes(state.topic);
}

function issueStatusText(issue, archive = false) {
  const parts = [];
  const tracked = issue.tracked_briefings || issue.briefing_count || 1;
  if (archive && issue.lifecycle === "quiet") parts.push(`종결 · ${dateLabel(issue.last_seen)}`);
  // 중요도가 추적 이력을 덮으면 '달라진 이슈'인데 무엇이 이어지는지 안 보인다.
  else if (issue.importance === "must_read") parts.push(tracked > 1 ? `주요 · ${tracked}회 추적` : "주요");
  else if (tracked > 1) parts.push(`업데이트 · ${tracked}회 추적`);
  // 검증 상태는 배지가 단독으로 책임진다. 여기서 다시 말하면 같은 줄에 두 번 뜬다.
  else parts.push("새 이슈");
  const storyArticles = Number(issue.story_article_count || 1);
  const storyOutlets = Number(issue.story_outlet_count || 1);
  if (storyArticles > 1) parts.push(`동일 사건 보도 ${storyArticles}건 통합`);
  if (storyOutlets > 1) parts.push(`보도 매체 ${storyOutlets}곳`);
  return parts.join(" · ");
}

function issueActions(issue) {
  const representativeUrl = safeUrl(issue.representative_article?.url);
  const saved = state.savedIds.has(issue.issue_id);
  return `<div class="issue-actions">
    <button class="issue-detail-button" type="button" data-issue-id="${esc(issue.issue_id)}">타임라인 <span>${issue.article_count || 0}</span></button>
    ${representativeUrl ? `<a class="source-link" href="${esc(representativeUrl)}" target="_blank" rel="noopener noreferrer">원문 <span aria-hidden="true">↗</span></a>` : ""}
    <button class="text-action ${saved ? "saved" : ""}" type="button" data-save-issue="${esc(issue.issue_id)}">${saved ? "저장됨" : "저장"}</button>
    <button class="text-action" type="button" data-share-issue="${esc(issue.issue_id)}">공유</button>
  </div>`;
}

function trackingPeriod(issue) {
  return `<div class="tracking-period" aria-label="${esc(dateLabel(issue.first_seen))}부터 ${esc(dateLabel(issue.last_seen))}까지 ${issue.briefing_count || 1}회 추적">
    <span>${esc(dateLabel(issue.first_seen))}</span><i><b></b></i><span>${esc(dateLabel(issue.last_seen))}</span><strong>${issue.briefing_count || 1}회 브리핑</strong>
  </div>`;
}

// 같은 사건을 KEEI 세계 원전시장 인사이트가 다뤘다면 그 호로 연결한다.
// 이건 예외적으로 붙는 표시라 정보가 된다 — 대다수가 다는 배지는 신호를 죽인다.
function keeiRefLine(issue) {
  const refs = (issue.keei_refs || []).filter(ref => ref && ref.url && ref.title);
  if (!refs.length) return "";
  const links = refs.map(ref => {
    const url = safeUrl(ref.url);
    // 날짜가 있으면 "6월 26일호", 없으면 제목 그대로. 제목에 '호'를 붙이면
    // "…인사이트호" 같은 문장이 나온다.
    const label = ref.date ? `${dateLabel(ref.date)}호` : ref.title;
    return url
      ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`
      : esc(label);
  }).join(" · ");
  return `<p class="issue-keei"><strong>에경연 인사이트</strong><span>${links}</span></p>`;
}

// 상세에서는 KEEI 가 이 사건을 어떤 목차 항목으로 다뤘는지까지 보여준다.
// 목차 제목 줄과 원문 링크만 — 본문은 싣지 않는다(저작권).
function keeiDialogSection(issue) {
  const refs = (issue.keei_refs || []).filter(ref => ref && ref.url && ref.title);
  if (!refs.length) return "";
  const rows = refs.map(ref => {
    const url = safeUrl(ref.url);
    const pubLabel = `${ref.org_kr || "에경연"}${ref.date ? ` · ${dateLabel(ref.date)}` : ""}`;
    return `<li>
      ${ref.item ? `<span class="keei-item">${esc(ref.item)}</span>` : ""}
      ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(ref.title)} <span aria-hidden="true">↗</span></a>` : `<span>${esc(ref.title)}</span>`}
      <small>${esc(pubLabel)}</small>
    </li>`;
  }).join("");
  return `<section class="dialog-keei" aria-labelledby="issueKeeiTitle">
    <div class="dialog-section-head"><h3 id="issueKeeiTitle">에경연 인사이트가 다룬 사건</h3><span>목차와 원문 링크만 제공합니다</span></div>
    <ul>${rows}</ul>
  </section>`;
}

// 카드에 거는 제목. `issue.title` 은 **신원**이라 건드리지 않는다 — dedup·
// event_stage·issue_continuity·story_fingerprint·asset_alias·thread_judge 가
// 전부 그 문자열에서 판정을 읽는다(issue_headline.py 의 docstring).
// build_data 가 `headline_display` 를 항상 채우므로 여기서 고를 것은 없다.
// `|| issue.title` 은 **낡은 페이로드**만을 위한 것이다 — 이 필드가 없던
// 빌드가 CDN 에 남아 있는 동안 제목 칸이 비지 않게 한다.
function issueHeadline(issue) {
  return String(issue.headline_display || issue.title || "");
}

// 지난 브리핑 카드가 발송 뒤 다른 사건으로 나뉘거나 합쳐졌을 때의 안내.
// 카드 문장은 그날 독자가 본 그대로 두고(briefing_snapshot.py), 지금 그 기사들이
// 어느 사건에 있는지만 링크로 알린다. 조용히 다시 그리면 그날의 기록이 사라진다.
function classificationNote(issue) {
  const note = issue?.classification_note;
  if (!note || note.status !== "corrected") return "";
  const now = (note.now || []).filter(row => row && row.issue_id);
  const links = now.map(row => (row.issue_id === issue.issue_id
    ? `<span>${esc(row.title)}</span>`
    : `<button type="button" class="classification-link" data-issue-id="${esc(row.issue_id)}" data-force-dialog="1">${esc(row.title)}</button>`)).join(" · ");
  return `<p class="classification-note"><span class="issue-line-label">이후 분류 정정됨</span><span>발송 뒤 사건 분류가 바뀌었습니다. 카드 문장은 발송 당시 그대로입니다.${
    links ? ` 지금은 ${now.length > 1 ? `${now.length}개 사건으로 나뉘어 있습니다: ` : "여기에 있습니다: "}${links}` : ""}</span></p>`;
}

// 갈라져 새 주소를 받은 사건의 계보(build_data.stamp_split_lineage) — 콘솔 나누기든 재묶음이든. 옛 주소는 이긴 쪽에
// 그대로 살아 있어서, 그 주소로 들어온 사람은 갈라져 나간 쪽이 있다는 것을 알 길이
// 없었다 — 원장의 넘김은 **사라진** 주소만 넘긴다.
function splitLineageNote(issue) {
  const link = row => `<button type="button" class="classification-link" data-issue-id="${esc(row.issue_id)}" data-force-dialog="1">${esc(row.title || row.issue_id)}</button>`;
  const children = (issue?.split_children || []).filter(row => row && row.issue_id);
  const parent = issue?.split_parent?.issue_id ? issue.split_parent : null;
  const lines = [];
  if (children.length) lines.push(`이 사건에서 갈라져 나간 사건: ${children.map(link).join(" · ")}`);
  if (parent) lines.push(`원래 한 사건이던 곳: ${link(parent)}`);
  if (!lines.length) return "";
  return `<p class="classification-note"><span class="issue-line-label">사건 분류 변경</span><span>${lines.join("<br>")}</span></p>`;
}

function issueCard(issue, index, archive = false, front = false) {
  const topic = primaryTopicLabel(issue);
  const selectionReason = (issue.selection_reasons || []).find(reason => String(reason || "").trim());
  const title = archive
    ? markMatch(issueHeadline(issue), state.archiveQuery)
    : esc(issueHeadline(issue));
  // '변화' 줄(= 직전 브리핑 문장)은 카드에서 뺐다. 사용자 지적(2026-08-05):
  // "직전 브리핑 내용이 왜 들어가, 그럴거면 그 전꺼를 보겠지 당연히." 맞는 말이다 —
  // 카드가 답해야 하는 것은 '이 뉴스가 무슨 뜻인가'이지 '어제 뭐라고 했나'가
  // 아니다. 상태는 이미 메타 줄('업데이트 · N회 추적')이 말하고, 지난 문장은
  // 상세의 사건 타임라인에 그대로 있다. 카드에서 뺀 것들과 같은 원칙.
  // (2026-08-17 갱신) 아래 두 문단은 "summary 는 제목의 재진술"이라는 8/3 판단
  // 위에 있었다. 271건 재측정에서 제목과의 자카드 중앙값 0.23, 재진술 의심(0.6+)
  // 0건 — 그 사이 큐레이션 프롬프트가 "제목에 없는 사실을 반드시 담을 것"으로
  // 바뀌었다. 그래서 사실 칸의 재료를 summary 로 되돌렸다. 기록으로 남긴다.
  //
  // **why_important 는 여기 쓰지 않는다.** 2026-08-04 에 두 해석이 갈라졌지만
  // 카드에 맞는 건 짧은 쪽뿐이다 — 실측 중앙값 implication 53자 / why_important
  // 124자인데 이 줄은 2줄(모바일 3줄)에서 잘린다. 잘린 분석문은 완결된 요약보다
  // 나쁘다. 대신 must_read 인데 implication 이 빈 17건은 summary 로 물러난다 —
  // 화면이 아니라 큐레이션 프롬프트에서 채울 구멍이다.
  //
  // 2026-08-08: 카드를 문단 하나에서 라벨 붙은 세 칸으로 바꿨다. 장문 summary 는
  // 카드에서 완전히 내려가 상세로만 간다 — 무엇을 읽을지 고르는 화면에서 문단을
  // 읽게 만들면 스캔이 안 된다. 세 칸의 역할 분리(사실 / 영향 / 앞으로)는
  // build_data.finalize_card_fields 가 확정해 둔다. 여기서 or 폴백을 쌓으면
  // 그 계약이 두 곳으로 흩어진다.
  // 사실 줄은 summary 다. 271건 전부 채워져 있고 말줄임 0%, 중앙값 73자로 세 줄에
  // 완결된다(실측 2026-08-16). 예전에는 이 자리를 change_display 가 차지했는데
  // 그건 13%만 채워지는 데다, 화살표 뒤쪽이 summary 와 같은 문장이라(자카드 1.00)
  // '달라진 것' 라벨을 달고 요약을 되풀이하고 있었다.
  const factText = String(issue.summary || "").trim();
  // 추적 이슈만 갖는 한 줄 — 화살표 **앞**쪽(직전 상태). 제목도 요약도 현재를
  // 말하므로, 카드에서 이 줄만이 '무엇으로부터' 달라졌는지를 알려준다.
  const priorText = String(issue.card_prior || "").trim();
  // 2026-08-16: 목록 카드의 해석 줄은 why_important 만 — implication(시사점)은
  // 스캔 화면에서 내리고 상세·rail 에서만 선다. 폴백도 계약과 같은 필드만 본다.
  const whyText = String(issue.card_why ?? (issue.why_important || "")).trim();
  const nextText = String(issue.open_question || "").trim();
  const sourceText = issueSourceText(issue);
  const mark = text => (archive ? markMatch(text, state.archiveQuery) : esc(text));
  const cardRow = (label, text, extra = "") => (text
    ? `<p class="issue-line"><span class="issue-line-label">${label}</span>${extra}<span class="issue-line-text">${mark(text)}</span></p>`
    : "");
  // 검색 하이라이트 판정도 화면에 실제로 뜨는 문장을 기준으로 해야 한다.
  const visibleMatch = matchesQuery(
    `${issue.title || ""} ${factText} ${priorText} ${whyText} ${nextText}`,
    state.archiveQuery);
  const matchContext = archive && state.archiveQuery && !visibleMatch
    ? `<p class="search-match">검색 조건 <mark>${esc(state.archiveQuery)}</mark>과 연결된 이슈입니다.</p>`
    : "";
  // 시안의 목록은 표다 — 순서 / 변화 / 이슈 / 근거 네 열. 그래서 '변화'와 '근거'는
  // .issue-body 밖으로 나와 각자 열이 된다. 이 둘을 body 안에 두고 CSS
  // display:contents 로 흩으면 제목과 요약이 서로 다른 그리드 행으로 갈라져,
  // 근거 열 높이(98px)가 그 사이 여백으로 배분된다(실측 42px). 열은 열로 나눈다.
  // data-issue-card: 행 전체를 상세 진입점으로 만드는 위임 표식. hover 가
  // 행 배경을 바꾸면서 클릭은 제목만 받던 어긋남을 접는다. 접근성 경로는
  // 그대로 제목 버튼이다 — 행에 tabindex 를 주면 탭 정지만 두 배가 된다.
  return `<article id="issue-card-${esc(issue.issue_id)}" class="issue-card ${archive ? "archive-card" : ""} ${front ? "front" : ""} ${issueToneClass(issue)}" data-issue-card="${esc(issue.issue_id)}">
    <div class="issue-index" aria-hidden="true">${String(index + 1).padStart(2, "0")}</div>
    <div class="issue-meta">
      ${archive && isSfIssueId(issue.issue_id) ? sfMarks(issue) : ""}
      <span class="issue-state">${esc(issueStatusText(issue, archive))}</span>
      <span>${esc(issue.region)}</span>
      ${topic ? `<span class="issue-topic">${esc(topic)}</span>` : ""}
      ${sourceText ? `<span class="issue-source">${esc(sourceText)}</span>` : ""}
      ${verificationBadge(issue)}
      ${reportPickBadge(issue)}
    </div>
    <div class="issue-body">
      <h3><button type="button" class="issue-title-button" data-issue-id="${esc(issue.issue_id)}">${title}</button></h3>
      ${cardRow("무슨 일", factText)}
      ${cardRow("직전까지", priorText)}
      ${cardRow("왜 중요한가", whyText, `<span class="ai-badge">AI</span>`)}
      ${cardRow("다음 확인", nextText)}
      ${classificationNote(issue)}
      ${selectionReason ? `<div class="issue-reason-row"><span class="issue-reason-chip topic-chip">${esc(selectionReason)}</span></div>` : ""}
      ${matchContext}
      ${archive ? trackingPeriod(issue) : ""}
    </div>
    ${issueActions(issue)}
  </article>`;
}

// 상위 1건만 받는 편집 카드. 표의 한 행이 요약 두 줄로 끝나는 데 반해 여기서는
// 무슨 일 / 왜 중요 / 무엇이 달라졌나 / 무엇이 아직 미확정인가를 각각 세운다.
// 라벨은 새로 짓지 않고 상세와 같은 것을 쓴다 — issueDetailModel 이 '오늘의 변화'
// 와 '최근 변화'를 근거일로 갈라 주므로, 여기서 "어제와 달라진 점"이라고 이름
// 붙이면 데이터가 보장하지 않는 것을 말하게 된다.
// 빈 블록은 세우지 않는다. '변화 없음'을 매일 한 줄 차지하게 두면 그 자리가
// 신호가 아니라 배경이 된다(카드에서 뺀 것들과 같은 원칙).
function leadCard(issue, briefing) {
  const model = issueDetailModel(issue, briefing.date);
  const topic = primaryTopicLabel(issue);
  // 국가는 대표 기사에서 온다 — 이슈 행(4열 표)에는 지역(국내/해외)만 있지만
  // 선두 카드는 판단을 펼치는 자리라 어느 나라 이야기인지까지 세운다.
  const countryChips = (issue.representative_article?.countries || [])
    .map(code => COUNTRY_LABELS[code] || code)
    .filter(label => label && label !== issue.region);
  // 제목은 항상 세운다. 원래는 히어로 h1 과 겹치는 날(headline_kind="issue")
  // 접었는데, h1 이 sr 전용 날짜 라벨이 된 뒤로 그 전제가 죽어 선두 이슈의
  // 제목이 화면 어디에도 없었다(실측 8/6 — 첫 화면이 '무슨 일' 본문으로 시작).
  // 이제 이 h3 가 이 문장이 페이지에 서는 유일한 자리다.
  // group 은 축을 가른다: fact = 무슨 일이 있었나, read = 그걸 어떻게 읽나.
  // 근거 패널이 이 이슈를 맡는 폭(≥1200px)에서는 read 를 여기서 되풀이하지
  // 않는다 — 같은 문장이 30cm 떨어져 두 번 서는 대신, 카드는 사실로 짧게 끝나고
  // 해석은 패널이 번호를 붙여 전개한다. 패널이 없는 폭에서는 전부 여기 선다
  // (모바일에서 해석 레이어가 잘리던 2026-08-03 감사의 재발 방지).
  // '무슨 일'(= summary) 은 세우지 않는다. 변화 문장이 그 요약의 첫 문장으로
  // 만들어지므로 두 블록이 구조적으로 같은 말이었다(실측 2026-08-08: 선두 카드
  // '무슨 일' 과 근거 패널 '오늘의 변화' 가 20자 넘게 동일). 사실은 제목과
  // '달라진 것' 이 말하고, 요약 전문은 상세에 그대로 있다.
  const blocks = [
    model.change ? { label: issueChangeLabel(issue, "달라진 것"), text: model.change.text, tone: "change", group: "fact" } : null,
    model.why ? { label: model.why.label, text: model.why.text, group: "read" } : null,
    // model.impact(시사점)는 선두 카드에서도 내린다(2026-08-16) — 스캔 화면의 해석은
    // '왜 중요한가' 한 줄까지, 시사점은 근거 패널(rail)과 상세가 편다.
    model.openQuestion ? { label: "다음 확인", text: model.openQuestion, tone: "open", group: "read" } : null,
  ].filter(Boolean);
  // 남는 게 없으면 요약이 바닥을 받친다.
  //
  // 위 규칙('무슨 일'을 안 세운다)은 **변화 문장이 있다**는 전제 위에 있었다.
  // 그 전제가 깨지는 날이 있다: 실측 2026-08-11 빌드에서 8/10 브리핑의
  // latest_change 가 12건 중 0건이었다(한 시간 전 같은 브리핑은 2건이었다 —
  // 코드가 아니라 데이터가 빌드마다 흔들린다). 그날 데스크톱 선두 카드는
  // 제목 하나만 남고 아래가 통째로 비었다. 82자짜리 summary 를 손에 쥔 채로.
  //
  // '가장 먼저 볼 이슈'라고 불러 놓고 무슨 일인지 안 적는 카드는 라벨을
  // 배신한다. 중복 금지는 겹칠 것이 있을 때만 성립한다.
  const shown = railIsActive() ? blocks.filter(block => block.group === "fact") : blocks;
  if (!shown.length && issue.summary) shown.push({ label: "무슨 일", text: issue.summary, group: "fact" });
  return `<article id="issue-card-${esc(issue.issue_id)}" class="lead-card ${issueToneClass(issue)}">
    <div class="lead-meta">
      <span class="issue-state">${esc(issueStatusText(issue))}</span>
      <span>${esc(issue.region)}</span>
      ${countryChips.map(label => `<span>${esc(label)}</span>`).join("")}
      ${topic ? `<span>${esc(topic)}</span>` : ""}
      ${issueSourceText(issue) ? `<span class="issue-source">${esc(issueSourceText(issue))}</span>` : ""}
      ${verificationBadge(issue)}
      ${reportPickBadge(issue)}
    </div>
    <h3><button type="button" class="issue-title-button" data-issue-id="${esc(issue.issue_id)}">${esc(issueHeadline(issue))}</button></h3>
    <dl class="lead-blocks">${shown.map(block => `<div class="lead-block${block.tone ? ` tone-${block.tone}` : ""}">
      <dt>${esc(block.label)}</dt><dd>${esc(block.text)}</dd>
    </div>`).join("")}</dl>
    ${keeiRefLine(issue)}
    ${issueActions(issue)}
  </article>`;
}

function renderBriefingSidebar(briefing, leadId = "") {
  // 근거 패널의 기본 선택 = **선두 이슈**.
  //
  // 예전에는 그다음 이슈를 잡았다. 선두 카드가 이미 해석을 펼쳐 놓았으니 같은
  // 문장을 두 번 세우지 않겠다는 뜻이었는데, 결과가 둘 다 나빴다. ①페이지가
  // 머리로 내세운 이슈와 바로 옆 패널이 말하는 이슈가 달라 "이 패널은 왜 다른
  // 이야기를 하나"가 된다 ②중복을 피하려고 선두 카드가 해석 5블록을 통째로
  // 들고 있어야 했고, 그 카드 하나가 1440×900 첫 화면을 다 먹어 목록이 한 행도
  // 안 보였다(실측 0행).
  //
  // 규칙을 뒤집는다: 패널이 선두 이슈의 해석을 맡고, 카드는 사실만 남긴다
  // (leadCard 의 railIsActive 분기). 중복 금지는 그대로 지켜지고, 두 요소가
  // 같은 이슈를 가리키므로 화면이 한 이야기를 한다.
  // 선택이 이번 브리핑에 없는 이슈를 가리키면(날짜 이동 등) 다시 잡는다.
  const inBriefing = briefing.issues.some(issue => issue.issue_id === state.railIssueId);
  if (!inBriefing) state.railIssueId = leadId || briefing.issues[0]?.issue_id || "";
  renderEvidenceRail();
  // 히어로가 이미 지표를 보여준다. 사이드에는 히어로에 없는 검증 분포를 둔다.
  const verified = new Map(VERIFICATION_ORDER.map(status => [status, 0]));
  briefing.issues.forEach(issue => {
    const { status } = verificationState(issue);
    verified.set(status, (verified.get(status) || 0) + 1);
  });
  document.getElementById("sideVerification").innerHTML = VERIFICATION_ORDER
    .filter(status => verified.get(status) > 0)
    .map(status => `<div class="v-row v-${status}">
      <span>${VERIFICATION_VIEW[status].mark} ${esc(VERIFICATION_VIEW[status].label)}</span><strong>${verified.get(status)}</strong>
    </div>`).join("")
    || '<p class="empty">오늘 판정할 이슈가 없습니다.</p>';
}

// 이전 브리핑 이후 상태가 실제로 움직인 이슈 — 히어로 아래 첫 구역의 재료다.
function changedIssues(briefing) {
  return briefing.issues
    .filter(issue => issue.status === "ongoing" || (issue.previous_article_count || 0) > 0)
    .slice(0, 5);
}

// 이슈 0건은 세 가지 서로 다른 상태다. 하나로 뭉뚱그리면 파이프라인 장애가
// '조용한 날'로 위장된다.
//   A 기준 미달  — 파이프라인 정상 + 하한에서 걸린 후보가 있음
//   B 후보 없음  — 파이프라인 정상 + 애초에 후보가 0건
//   C 지연·실패  — 파이프라인이 안 돌았거나 실패
// 판정 근거는 봇이 delivery_log 에 남긴 selection_stats 다. 그게 없는 구간(기능
// 도입 이전 날짜)에서는 단정하지 않고 중립 문구로 내려간다.
function pipelineTrouble() {
  const status = state.systemStatus;
  if (!status) return null;
  if (status.state === "error" || status.watcher_running === false) return status;
  return null;
}

// 오늘(KST). 브라우저 시간대가 무엇이든 서울 기준으로 읽는다 — 이 사이트의
// 하루는 브리핑 생성 시각(07:25 KST)을 기준으로 끊긴다.
function todayKST() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date());
}

function hourKST() {
  return Number(new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Seoul", hour: "2-digit", hour12: false,
  }).format(new Date()));
}

// 브리핑은 매일 07:25 KST 에 생성된다. 그 전까지 최신 브리핑이 어제 것인 건
// **정상**이므로 지연으로 부르면 매일 아침 거짓 경보가 뜬다. 유예를 09:00 까지
// 둔다(GitHub cron 지연이 실측 50~66분).
const STALE_GRACE_HOUR = 9;

function briefingStaleDays() {
  const latest = state.meta?.latest_briefing_date;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(latest || ""))) return 0;
  const today = todayKST();
  if (latest >= today) return 0;
  const days = Math.round(
    (new Date(`${today}T00:00:00+09:00`) - new Date(`${latest}T00:00:00+09:00`)) / 86400000);
  if (days === 1 && hourKST() < STALE_GRACE_HOUR) return 0;
  return days;
}

function emptyBriefingState(briefing) {
  const trouble = pipelineTrouble();
  if (trouble) {
    const stamp = trouble.last_success_at ? dateTimeLabel(trouble.last_success_at) : "";
    return {
      title: "브리핑 데이터가 아직 갱신되지 않았습니다",
      detail: `${esc(trouble.message || "자동 수집 상태를 확인하고 있습니다")}`
        + `${stamp ? ` · 마지막 정상 확인 ${esc(stamp)}` : ""}`,
    };
  }
  const below = briefing && Number(briefing.below_floor_count);
  if (Number.isFinite(below) && below > 0) {
    return {
      title: "오늘은 브리핑 기준을 넘는 이슈가 없습니다",
      detail: `검토한 후보 ${below}건은 기준에 미치지 못했습니다. `
        + `<button type="button" data-go-view="search">탐색에서 보기</button>`,
    };
  }
  if (briefing && briefing.candidate_count === 0) {
    return {
      title: "오늘 새로 확인된 브리핑 이슈가 없습니다",
      detail: '진행 중인 이슈는 <button type="button" data-go-view="search">탐색</button>에서 확인할 수 있습니다.',
    };
  }
  return {
    title: "오늘은 새로 연결된 이슈가 없습니다",
    detail: "가장 최근 브리핑을 확인해 보세요.",
  };
}

function renderEmptyBriefing(briefing, issueList) {
  const view = emptyBriefingState(briefing);
  document.getElementById("continuingSection").hidden = true;
  // 0건인 날에는 고를 것이 없다 — 카드도 머리도 걷는다.
  const pickList = document.getElementById("pickList");
  if (pickList) { pickList.innerHTML = ""; pickList.hidden = true; }
  document.getElementById("todayTitle").textContent = "오늘의 원전 현안";
  document.getElementById("todayLede").textContent = "";
  const panelTitle = document.getElementById("briefPanelTitle");
  if (panelTitle) panelTitle.hidden = true;
  document.getElementById("briefPanel").hidden = false;
  const agenda = document.getElementById("todayAgenda");
  if (agenda) agenda.hidden = true;
  const strip = document.getElementById("cardStrip");
  if (strip) strip.hidden = true;
  // 사유는 히어로가 말하고, 목록은 '그래서 어디로 가면 되는가'만 담당한다.
  // 그 전제가 코드에 없어서 emptyBriefingState 가 만든 title 이 아무 데도 안
  // 붙고 있었다 — 0건인 날 화면에는 고정 헤드라인("이번 주 원자력, 무엇이
  // 달라졌나")만 남아, 아래가 비었는데 위에서는 달라진 게 있다고 말했다.
  // 2026-08-16 라이브에서 실제로 그렇게 났다(발송 실패로 그날 이슈가 0건).
  document.getElementById("briefingDateLabel").textContent =
    briefing && briefing.date ? dateWeekdayLabel(briefing.date) : "";
  document.getElementById("statusLine").textContent = "";
  issueList.innerHTML = `<div class="empty-state"><strong>${esc(view.title)}</strong><p>${view.detail}</p></div>`;
}

// 날짜 문자열 산술은 UTC 자정 위에서만 한다.
//
// KST 자정(`T00:00:00+09:00`)으로 파싱한 뒤 `toISOString()` 으로 되돌리면 UTC 로
// 전날 15:00 이 되어 잘라낸 날짜가 하루 빠진다. '최근 7일'이 조용히 8일이 됐다 —
// 실측 2026-08-09 기준 창이 08-02~08-09 로 잡혀 주간 이슈 72건·근거확인 42건이
// 떴으나 참값(08-03~08-09)은 65건·39건이었다.
//
// 여기서 시간대는 애초에 필요 없다. 들어오는 것도 나가는 것도 `YYYY-MM-DD`
// 문자열이고, 오프셋을 붙였다 떼는 왕복이 유일한 오차원이었다.
function shiftDate(date, days) {
  const base = new Date(`${date}T00:00:00Z`);
  if (Number.isNaN(base.getTime())) return "";
  return new Date(base.getTime() + days * 86400000).toISOString().slice(0, 10);
}

function weekRange(date) {
  return { start: shiftDate(date, -6), end: date };
}

// 주간 리포트의 구간은 **토~금**이다. weekly_bot 이 금요일에 돌면서 직전 7일을
// 묶기 때문이고(week_start = 실행일 -6), 저장된 값도 8/1~8/7 · 8/8~8/14 로 그렇다.
// ISO 주차(월~일)로 계산하면 하루씩 어긋나 매칭이 통째로 빈다.
function briefingWeek(date) {
  const parsed = new Date(`${date}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return { start: "", end: "" };
  const toFriday = (5 - parsed.getUTCDay() + 7) % 7;   // 0=일 … 5=금 … 6=토
  const end = shiftDate(date, toFriday);
  return { start: shiftDate(end, -6), end };
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

// 리포트가 덮는 구간의 끝. 저장된 값에 week_end 가 있으면 그것이 정답이고,
// 없는 옛 레코드만 토~금(7일) 규칙으로 메운다.
function weeklyReportEnd(report, start) {
  const end = String(report?.week_end || "");
  return ISO_DATE_RE.test(end) ? end : shiftDate(start, 6);
}

// **선택한 날짜까지 이미 완성된 가장 최근 리포트**를 고른다.
//
// 예전에는 '선택 날짜가 속한 토~금 주차' 리포트만 찾았다. 그런데 리포트는 그 주
// **금요일 오후**에야 생긴다. 토요일 0시에 새 주차가 시작되므로 토·일·월·화·수·목
// 엿새 동안 그 주차 키는 비어 있고, 화면은 내내 '집계 중'이었다 — 바로 옆에 완성된
// 지난주 리포트를 들고서.
//
// 미래 리포트는 여전히 절대 고르지 않는다(week_end <= 선택일). 7월 브리핑에 8/8~14
// 결론이 붙던 2026-08-16 의 문제는 '직전으로 대체'가 아니라 '미래를 당겨 쓴 것'이
// 원인이었고, 그 문은 아래 부등호가 계속 닫아 둔다.
// 구버전 trend.json(weekly_reports 없음)만 예전 단일 리포트로 산다.
function weeklyReportFor(date) {
  const reports = state.trend?.weekly_reports;
  if (!reports || typeof reports !== "object") return state.trend?.weekly_report || null;
  if (!ISO_DATE_RE.test(String(date || ""))) return null;
  let best = null;
  let bestEnd = "";
  for (const [start, report] of Object.entries(reports)) {
    if (!report || typeof report !== "object" || !ISO_DATE_RE.test(start)) continue;
    const end = weeklyReportEnd(report, start);
    if (!end || end > date) continue;      // 아직 끝나지 않은 주 = 아직 없는 리포트
    if (!best || end > bestEnd) { best = report; bestEnd = end; }
  }
  return best;
}

// "8월 15일–21일" — 같은 달이면 뒤쪽 달 이름을 뺀다.
//
// 기간을 **고른 리포트가 말한다**. 화면이 선택 날짜에서 주차를 계산하면 8/22 에
// "한 주의 원자력 · 8월 22일–28일"이라 적어 놓고 8/15~21 내용을 보여주게 된다.
function weekRangeLabel(report) {
  const start = String(report?.week_start || "");
  const end = String(report?.week_end || "");
  if (!ISO_DATE_RE.test(start) || !ISO_DATE_RE.test(end)) return "";
  const tail = start.slice(0, 7) === end.slice(0, 7)
    ? `${Number(end.slice(8, 10))}일` : dateLabel(end);
  return `${dateLabel(start)}–${tail}`;
}

function weeklyChangedIssues(briefing) {
  const { start, end } = weekRange(briefing.date);
  return state.issues
    // 이번 주에 **확인된 전이**가 있는 이슈만. 없는 주는 칸이 숨는다.
    .filter(issue => {
      const day = String(confirmedChange(issue)?.entry?.date || "");
      return day && day >= start && day <= end;
    })
    .sort((a, b) => String(b.last_seen).localeCompare(String(a.last_seen))
      || (b.card_article_count || 0) - (a.card_article_count || 0))
    .slice(0, 5);
}

// 주간 표본이 서로 비교 가능한가 — 모수가 주마다 다르면 방향 판단이 '원자력
// 이슈가 늘었다'가 아니라 '데이터가 늘었다'가 된다.
//
// 원인은 빌드에서 고쳤다(build_topic_weeks: 기사×주제 쌍 → 이슈, 부분 주 제외).
// 실측 2026-08-08 주별 합계 22/59/86/580 → 80/85/102. 이 게이트는 그래도 남긴다 —
// 수집이 다시 기울면 화면이 먼저 입을 다무는 쪽이 낫다.
const TOPIC_WEEK_SAMPLE_RATIO = 2;

function topicWeeksComparable(totals) {
  const low = Math.min(...totals);
  const high = Math.max(...totals);
  return low > 0 && high / low <= TOPIC_WEEK_SAMPLE_RATIO;
}

// 주제 변화. 흐름 탭이 이 표의 주인이다 — 오늘 화면은 '오늘·이번 주'를,
// 흐름은 '몇 주간 어느 방향으로'를 맡는다.
//
// 폭은 고정 4주가 아니라 빌드가 넘겨준 '온전한 주'의 수다. 브리핑 6일 미만인
// 주는 빌드에서 이미 빠졌으므로(build_topic_weeks) 여기 오는 주는 전부 셀 수 있다.
// 3주 미만이면 방향이라 부를 게 없어서 표 자체를 내린다.
const TOPIC_FLOW_MIN_WEEKS = 3;
const TOPIC_FLOW_MAX_WEEKS = 4;

function topicFlowSpan() {
  const weeks = (state.trend?.weeks || []).length;
  return weeks < TOPIC_FLOW_MIN_WEEKS ? 0 : Math.min(TOPIC_FLOW_MAX_WEEKS, weeks);
}

function topicFlowRows() {
  const span = topicFlowSpan();
  if (!span) return [];
  const series = state.trend?.topic_series || {};
  const entries = Object.entries(series).filter(([, values]) => Array.isArray(values) && values.length >= span);
  if (!entries.length) return [];
  const recent = entries.map(([topic, values]) => ({ topic, values: values.slice(-span).map(Number) }));
  const totals = recent[0].values.map((_, index) => recent.reduce((sum, row) => sum + (row.values[index] || 0), 0));
  if (!topicWeeksComparable(totals)) return [];
  return recent.map(row => {
    const shares = row.values.map((value, index) => totals[index] ? value / totals[index] * 100 : 0);
    const delta = shares.at(-1) - shares[0];
    const sample = row.values.reduce((sum, value) => sum + value, 0);
    return { ...row, span, shares, delta, sample };
  });
}

// 인접한 두 주 사이의 차이가 잡음인지 신호인지 — 두 값 중 큰 쪽의 25%, 최소
// 2건. 절대치 하나로 고정하면 큰 주제(수십 건)에서는 잡음을 신호로 읽고
// 작은 주제(한두 건)에서는 반대로 진짜 등락을 잡음으로 지운다.
const TOPIC_FLOW_STEP_FLOOR = 2;
const TOPIC_FLOW_STEP_RATIO = 0.25;
function topicFlowStepSign(prev, curr) {
  const base = Math.max(prev, curr, 1);
  const gap = curr - prev;
  if (Math.abs(gap) < Math.max(TOPIC_FLOW_STEP_FLOOR, Math.round(base * TOPIC_FLOW_STEP_RATIO))) return 0;
  return gap > 0 ? 1 : -1;
}

// 표본이 작으면(주제 통틀어 8건 미만) 어떤 굴곡도 잡음이다 — 기존 방향
// 게이트(8건)를 그대로 물려받는다.
const TOPIC_FLOW_SAMPLE_MIN = 8;

// 첫 주와 마지막 주만 비교하면 '10 → 4 → 9 → 10'이 '변화 없음'이 된다 —
// 가운데 급락이 있었다는 사실이 통째로 사라진다. 그래서 주 사이 걸음(step)을
// 전부 보고 그 모양으로 패턴을 가른다. 값(row.values, 이슈 건수)으로 판단한다 —
// 이번 화면에서 그 값 자체를 막대 위에 그대로 보여주므로, 패턴 이름과 눈에
// 보이는 숫자가 어긋나지 않는다. 옆의 'span주 +Npp' 문구는 비중(shares)
// 기준으로 그대로 남는다 — 그건 '다른 주제 대비 몫이 얼마나 움직였나',
// 이 패턴은 '그 사이 모양이 어땠나'로 서로 다른 질문에 답한다.
function topicFlowPattern(values, sample) {
  if (sample < TOPIC_FLOW_SAMPLE_MIN) return { tone: "flat", label: "보합" };
  const steps = [];
  for (let i = 1; i < values.length; i += 1) steps.push(topicFlowStepSign(values[i - 1], values[i]));
  const signed = steps.filter(step => step !== 0);
  if (!signed.length) return { tone: "flat", label: "보합" };
  let reversals = 0;
  for (let i = 1; i < signed.length; i += 1) if (signed[i] !== signed[i - 1]) reversals += 1;
  if (reversals === 0) {
    return signed[0] > 0 ? { tone: "up", label: "지속 증가" } : { tone: "down", label: "지속 감소" };
  }
  if (reversals >= 2) return { tone: "mixed", label: "등락 반복" };
  // 반전 한 번 — 앞 구간과 뒤 구간의 방향으로 모양이 갈린다.
  const first = signed[0];
  const last = signed[signed.length - 1];
  if (first < 0 && last > 0) return { tone: "mixed", label: "감소 후 회복" };
  if (first > 0 && last < 0) {
    // 끝값이 시작값보다 뚜렷이 낮으면 둔화가 계속된 것이고, 시작값 언저리로
    // 돌아왔을 뿐이면 일시적으로 솟았다 가라앉은 것이다.
    return topicFlowStepSign(values[0], values[values.length - 1]) < 0
      ? { tone: "mixed", label: "증가 후 둔화" }
      : { tone: "mixed", label: "일시 급증" };
  }
  return { tone: "flat", label: "보합" };
}

const TOPIC_FLOW_ICON = { up: "▲", down: "▼", flat: "―", mixed: "↕" };

function topicFlowRow(row) {
  const pattern = topicFlowPattern(row.values, row.sample);
  const maxShare = Math.max(1, ...row.shares);
  // 막대 높이는 그대로 비중(shares) 기준 — 막대 위 숫자만 실제 건수(values)로
  // 바꿔, '몫이 얼마나 큰가'(높이)와 '실제 몇 건인가'(숫자)를 함께 준다.
  const bars = row.shares.map((value, index) => `<span class="topic-spark-col">`
    + `<b>${row.values[index]}</b>`
    + `<i style="height:${Math.max(8, Math.round(value / maxShare * 100))}%"></i>`
    + `</span>`).join("");
  return `<div class="home-topic-row">
    <strong>${esc(TOPIC_LABELS[row.topic] || row.topic)}</strong>
    <span class="topic-spark" aria-label="최근 ${row.span}주 이슈 ${row.values.join(" → ")}건 · 비중 ${row.shares.map(value => `${Math.round(value)}%`).join(", ")}">${bars}</span>
    <span class="topic-direction ${pattern.tone}"><i aria-hidden="true">${TOPIC_FLOW_ICON[pattern.tone]}</i>${esc(pattern.label)}</span>
    <small class="topic-figures">
      <!-- 이 두 줄은 비중(shares) 기준 — span 주 전체의 상대적 몫 변화를 말한다.
           옆 숫자를 '지난주 → 이번 주'로 두면 ▼ 옆에 오르는 두 수가 붙는다
           (실측: SMR ▼ / 18% → 19%). 같은 구간을 쓴다. -->
      <span class="topic-compare">${row.span}주 전 ${Math.round(row.shares[0])}% → 이번 주 ${Math.round(row.shares.at(-1))}%</span>
      <span class="topic-delta">${row.span}주 ${row.delta > 0 ? "+" : ""}${Math.round(row.delta)}pp</span>
      <!-- 이슈 단위다(build_topic_weeks). 한 이슈가 주제 둘이면 둘 다에 1건씩
           가므로 합계는 이슈 총수보다 클 수 있다. -->
      <span class="topic-sample">표본 이슈 ${row.sample}건</span>
    </small>
  </div>`;
}

function renderHomeIntelligence(briefing) {
  const { start, end } = weekRange(briefing.date);
  const weeklyIssues = state.issues.filter(issue => issue.last_seen >= start && issue.last_seen <= end);
  const confirmed = weeklyIssues.filter(issue => ["official", "corroborated"].includes(verificationState(issue).status));
  const metrics = document.getElementById("heroMetrics");
  const confirmedRate = weeklyIssues.length ? confirmed.length / weeklyIssues.length : 0;
  metrics.hidden = confirmedRate < 0.5;
  metrics.textContent = metrics.hidden ? "" : `근거 확인 ${confirmed.length}건 · 주간 이슈 ${weeklyIssues.length}건`;

  // 주간 리포트(weekly_intro · so_what)는 여기서 안 낸다 — 화면 맨 위
  // '한 주의 원자력'(renderTodayAgenda) 한 곳이 그 리포트를 통째로 소유한다.
  // 이 함수에 남은 몫은 히어로의 근거 확인 비율 한 줄이다.
  // weeklyReportFor 를 여기서 다시 부르지 않는 것이 중복 방지의 형태다.
}

// 카드가 이미 화면에 낸 문장은 '한 주의 원자력'에서 다시 내지 않는다. 정확히 같은 문장만
// 막는다 — 어순·어미만 바꾼 재진술은 문자열로 못 잡고(app.js 아래 주석 참조),
// 잘못 지우면 유일한 결론이 사라진다. 의미 중복은 fixture 와 수동 검토 몫이다.
function dropTextsAlreadyOnCards(lines, briefing) {
  const onScreen = new Set();
  for (const issue of (briefing?.issues || [])) {
    for (const text of [issue.title, issueChangeText(issue), issue.card_why, issue.open_question]) {
      const clean = String(text || "").trim();
      if (clean) onScreen.add(clean);
    }
  }
  const seen = new Set();
  return lines
    .map(line => String(line || "").trim())
    .filter(line => line && !onScreen.has(line) && !seen.has(line) && seen.add(line));
}

// 이 블록은 '오늘'이 아니라 **그 주**를 말한다. 재료가 weekly_bot 이 금요일에
// 한 번 쓰는 주간 리포트뿐이라 날짜별로 달라질 내용 자체가 없다. 그런데 이름이
// '오늘 3분'이라 매일 새 분석이 붙는 것처럼 읽혔고, 실제로는 어느 날짜를 열든
// 저장된 마지막 한 주가 붙어 있었다 — 7월 브리핑에도 8/8~14 결론이 떴다.
//
// 그래서 두 가지를 지킨다. ① 선택한 날짜까지 **완성된** 가장 최근 리포트를 고른다
// (weeklyReportFor — 미래 리포트는 안 고른다). ② 제목에 그 리포트가 말하는 구간을
// 그대로 적는다 — 며칠간 내용이 같은 이유가 화면에서 설명된다.
//
// 한 리포트를 여기 하나로 모았다. 그전에는 what·watchpoints 가 여기,
// weekly_intro·so_what 이 화면 아래 홈 인텔리전스에 있었다. 같은 금요일
// 리포트인데도 별개 기능처럼 보였고, 무엇보다 **무엇이 바뀌었나(what)와 그래서
// 무슨 의미인가(so_what)를 읽으려면 화면을 오르내려야 했다.** 네 영역의 순서가
// 곧 읽는 순서다 — 무엇이 바뀌었나 → 이번 주 흐름 → 그래서 어떤 의미 → 다음에 볼 것.
// 카드뉴스 띠 — /cards/index.json 의 최신 날짜 PNG 를 가로로 넘겨 본다. 보고 있는
// 브리핑 날짜의 카드가 있으면 그것, 없으면 최신 것을 날짜 표시와 함께.
let cardIndexPromise = null;
function cardIndex() {
  cardIndexPromise = cardIndexPromise
    || fetch(`/cards/index.json?cb=${Date.now()}`).then(r => (r.ok ? r.json() : null)).catch(() => null);
  return cardIndexPromise;
}
// ── 웹 푸시 ───────────────────────────────────────────────────────────
//
// 아침 브리핑이 나가고 사이트가 배포된 뒤, 그 워크플로가 이어서 보낸다
// (.github/workflows/daily-brief.yml 의 'Web push' 스텝 · tools/push_notify.py).
// 전용 07:00 cron 은 걷었다 — 알림이 와야 하는 때는 사람이 정한 시각이 아니라
// **오늘 브리핑이 실제로 올라온 때**다.
//
// 공개키를 상수로 박지 않는다. 박아 두면 키를 갈 때 앱을 다시 배포해야 하고,
// 더 나쁘게는 **서버에 키가 없는 배포에서도 버튼이 뜬다** — 눌러도 되는 게 없는
// 버튼이 정확히 2026-09-18 에 이 기능을 통째로 내리게 한 이유다. /push/key 가
// 404 면 버튼은 끝까지 숨어 있고, 그래서 '설정 안 함'과 '고장'이 갈린다.
let pushKeyPromise = null;
function pushPublicKey() {
  pushKeyPromise = pushKeyPromise || fetch("/push/key")
    .then(response => (response.ok ? response.json() : null))
    .then(payload => (payload && typeof payload.key === "string" ? payload.key : ""))
    .catch(() => "");
  return pushKeyPromise;
}
function urlBase64ToUint8Array(base64) {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const raw = atob((base64 + padding).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map(ch => ch.charCodeAt(0)));
}
function pushSupported() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}
function isStandalone() {
  return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
}

// 버튼은 **켤 수 있을 때만** 뜬다. 그 조건이 넷이라 하나씩 확인한다:
// 브라우저가 푸시를 하는가 · 서버에 공개키가 있는가 · 서비스워커가 붙었는가 ·
// 그리고 지금 켜져 있는가. 하나라도 아니면 아무것도 보이지 않는다 — iOS 만
// 예외로, 홈 화면에 추가하면 된다는 사실은 알려 줄 가치가 있다.
async function initPush() {
  const button = document.getElementById("pushToggle");
  const hint = document.getElementById("pushHint");
  if (!button || !hint) return;
  const isiOS = /iPhone|iPad|iPod/i.test(navigator.userAgent);
  if (!pushSupported()) {
    // iOS Safari 는 홈 화면에 추가하기 전엔 PushManager 가 없다 — 그 안내만 남긴다.
    if (isiOS && !isStandalone()) {
      hint.textContent = "iPhone: 공유 → '홈 화면에 추가' 한 뒤, 그 앱에서 알림을 켜세요.";
      hint.hidden = false;
    }
    return;
  }
  const publicKey = await pushPublicKey();
  if (!publicKey) return;          // 이 배포에는 푸시 설정이 없다. 조용히 없다.
  let registration;
  try { registration = await navigator.serviceWorker.register("/sw.js"); }
  catch { return; }
  button.hidden = false;

  // `on` 은 구독 객체의 유무가 아니라 **실제로 올 수 있는가**다. 사이트 설정에서
  // 권한만 철회한 브라우저는 구독 객체를 그대로 들고 있어서, 그것만 보면 화면이
  // '켜짐'이라 말하는데 알림은 영영 안 온다. 그 상태의 버튼은 끄기가 아니라
  // 다시 켜기여야 한다.
  let subscription = null;
  let on = false;
  const paint = async () => {
    subscription = await registration.pushManager.getSubscription();
    on = !!subscription && Notification.permission === "granted";
    button.textContent = on ? "🔔 아침 알림 켜짐 · 끄기" : "🔔 아침 알림 받기";
    button.setAttribute("aria-pressed", String(on));
    button.classList.toggle("is-on", on);
  };
  await paint();

  button.addEventListener("click", async () => {
    button.disabled = true;
    hint.hidden = true;
    try {
      if (on) {
        // 서버에서 먼저 지운다. 브라우저 쪽만 끊으면 서버에 죽은 구독이 남아
        // 매일 실패를 한 번씩 더 산다(발송이 404 로 걷기 전까지).
        await fetch("/push/subscribe", {
          method: "DELETE", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ endpoint: subscription.endpoint }),
        });
        await subscription.unsubscribe();
        hint.textContent = "껐습니다. 이 브라우저로는 더 이상 보내지 않습니다.";
        hint.hidden = false;
      } else {
        // 권한이 철회된 채 남아 있던 구독은 먼저 물린다 — 그 위에 다시
        // subscribe 하면 브라우저가 옛 구독을 그대로 돌려줘서 서버에 있는
        // 죽은 endpoint 가 되살아난다.
        if (subscription) {
          await subscription.unsubscribe().catch(() => {});
          subscription = null;
        }
        const permission = await Notification.requestPermission();
        if (permission !== "granted") {
          hint.textContent = "브라우저에서 알림이 차단돼 있습니다. 사이트 설정에서 허용으로 바꿔 주세요.";
          hint.hidden = false;
          return;
        }
        const created = await registration.pushManager.subscribe({
          userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(publicKey),
        });
        const response = await fetch("/push/subscribe", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ subscription: created.toJSON() }),
        });
        // 서버가 안 받았으면 브라우저 구독도 물린다. 남겨 두면 화면은 '켜짐'을
        // 말하는데 아무것도 오지 않는 상태가 된다 — 가장 나쁜 거짓말이다.
        if (!response.ok) {
          await created.unsubscribe().catch(() => {});
          throw new Error(`subscribe ${response.status}`);
        }
        hint.textContent = "켜졌습니다. 내일 아침 브리핑부터 알림이 옵니다.";
        hint.hidden = false;
      }
    } catch (error) {
      hint.textContent = `알림 설정 실패: ${String(error).slice(0, 80)}`;
      hint.hidden = false;
    } finally {
      button.disabled = false;
      await paint();
    }
  });
}

// 카드뉴스 띠. 자리는 index.html 의 마크업 순서가 정한다 — 넓은 화면에서는
// 먼저 볼 3건 위로, 좁은 화면에서는 목차 뒤로 옮기던 그 함수를
// 걷었다(2026-09-18). 폭에 따라 읽는 순서가 갈리면 같은 화면을 두 벌로
// 설명해야 하고, 실제로 폰 사용자만 카드뉴스를 '그 밖의 이슈' 아래에서
// 만났다. 순서는 하나다: 카드뉴스 → 오디오 → 먼저 볼 3건 → 그 밖의 이슈
// (2026-09-19). 읽지 않고 오늘을 아는 두 경로를 읽기 앞에 세운다.
function renderCardStrip(date) {
  const section = document.getElementById("cardStrip");
  if (!section) return;
  cardIndex().then(index => {
    const dates = (index && index.dates) || {};
    const pick = dates[date] ? date : (index && index.latest) || "";
    // 스토리(심층) 앨범이 있는 날은 일일 5장 뒤에 이어 붙인다. 폴더가 다르므로
    // 파일 이름만으로는 주소를 못 만든다 — 항목마다 폴더를 들고 다닌다.
    const story = ((index && index.stories) || {})[pick] || [];
    const items = [
      ...(dates[pick] || []).filter(Boolean).map(file => ({ dir: pick, file })),
      ...story.filter(Boolean).map(file => ({ dir: `${pick}-story`, file })),
    ];
    if (!pick || !items.length) { section.hidden = true; return; }
    const daily = items.length - story.length;
    document.getElementById("cardStripMeta").textContent =
      `${dateWeekdayLabel(pick)} · ${daily}장${story.length ? ` + 심층 ${story.length}장` : ""}` +
      `${pick === date ? "" : " (최신)"}`;
    document.getElementById("cardStripTrack").innerHTML = items.map((item, i) =>
      `<a class="card-strip-item" href="/cards/${encodeURIComponent(item.dir)}/${encodeURIComponent(item.file)}" target="_blank" rel="noopener" data-card-index="${i}">
        <img src="/cards/${encodeURIComponent(item.dir)}/${encodeURIComponent(item.file)}" alt="카드뉴스 ${i + 1}/${items.length}" loading="lazy" width="1080" height="1080">
      </a>`).join("");
    section.hidden = false;
    bindCardStripNav();
    bindCardViewer(items);
  });
}

// 띠에서 카드를 누르면 크게 본다. 좌우 버튼으로 다음 장, 터치는 스와이프 —
// 트랙이 한 칸 100% 인 scroll-snap 이라 넘김은 브라우저가 한다(지니 09-17).
// 원본 PNG 새 탭은 남긴다 — 가운데 클릭·Ctrl 클릭은 그대로 링크로 동작한다.
function bindCardViewer(items) {
  const dlg = document.getElementById("cardViewer");
  const track = document.getElementById("cardViewerTrack");
  const strip = document.getElementById("cardStripTrack");
  const prev = document.getElementById("cardViewerPrev");
  const next = document.getElementById("cardViewerNext");
  const count = document.getElementById("cardViewerCount");
  if (!dlg || !track || !strip || !prev || !next) return;

  const at = () => (track.clientWidth ? Math.round(track.scrollLeft / track.clientWidth) : 0);
  const sync = () => {
    const i = at();
    if (count) count.textContent = `${i + 1} / ${track.children.length}`;
    prev.disabled = i <= 0;
    next.disabled = i >= track.children.length - 1;
  };
  const move = (dir) => {
    track.scrollBy({ left: dir * track.clientWidth, behavior: prefersReducedMotion() ? "auto" : "smooth" });
    setTimeout(sync, 400);
  };
  const open = (index) => {
    track.innerHTML = items.map((item, i) =>
      `<div class="card-viewer-slide"><img src="/cards/${encodeURIComponent(item.dir)}/${encodeURIComponent(item.file)}" alt="카드뉴스 ${i + 1}/${items.length}"></div>`).join("");
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    // 열자마자 누른 장으로. 레이아웃이 선 뒤라야 clientWidth 가 나온다.
    const land = () => { track.scrollLeft = track.clientWidth * index; sync(); };
    land();
    setTimeout(land, 50);
  };

  strip.onclick = (event) => {
    const link = event.target.closest("[data-card-index]");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    open(Number(link.dataset.cardIndex) || 0);
  };

  if (!dlg.dataset.bound) {
    dlg.dataset.bound = "1";
    prev.addEventListener("click", () => move(-1));
    next.addEventListener("click", () => move(1));
    track.addEventListener("scroll", sync, { passive: true });
    document.getElementById("cardViewerClose")?.addEventListener("click", () => dlg.close());
    // 카드 바깥(어두운 여백)을 누르면 닫는다. 이미지 위는 그대로 둔다.
    track.addEventListener("click", (event) => {
      if (event.target.closest("img")) return;
      dlg.close();
    });
  }
}

// 넓은 화면엔 좌우 버튼으로 한 장씩 넘긴다(지니 09-17). 폰은 스와이프 — 트랙이
// 이미 scroll-snap 이라 손가락만으로 넘어간다. 한 번에 정확히 한 장 움직이도록
// 이동 폭은 카드 실제 너비 + 간격에서 잰다(CSS 가 flex-basis 를 바꿔도 따라온다).
function bindCardStripNav() {
  const track = document.getElementById("cardStripTrack");
  const prev = document.getElementById("cardStripPrev");
  const next = document.getElementById("cardStripNext");
  if (!track || !prev || !next) return;
  // 한 번에 카드 한 장. 이동 폭을 카드 실제 너비 + 간격에서 재면 스냅 지점에
  // 정확히 떨어지고, CSS 가 폭을 바꿔도(폰 84vw) 따라온다.
  const step = () => {
    const first = track.firstElementChild;
    if (!first) return track.clientWidth;
    const gap = parseFloat(getComputedStyle(track).columnGap || "0") || 0;
    return first.getBoundingClientRect().width + gap;
  };
  const sync = () => {
    const max = track.scrollWidth - track.clientWidth;
    prev.disabled = track.scrollLeft <= 1;
    next.disabled = track.scrollLeft >= max - 1;
  };
  // 끝에 닿았는지는 scroll 이벤트로 갱신한다. 다만 그 이벤트 하나에만 기대지
  // 않는다 — 렌더가 멈춘 탭에서는 scroll 이 아예 안 뜬다(실측 09-17). 버튼을
  // 누른 뒤에도 한 번 더 잰다.
  const move = (dir) => {
    track.scrollBy({ left: dir * step(), behavior: prefersReducedMotion() ? "auto" : "smooth" });
    setTimeout(sync, 400);
  };
  if (!track.dataset.navBound) {
    track.dataset.navBound = "1";
    prev.addEventListener("click", () => move(-1));
    next.addEventListener("click", () => move(1));
    track.addEventListener("scroll", sync, { passive: true });
    window.addEventListener("resize", sync);
  }
  sync();
}

// 데스크톱에서 카드뉴스는 '먼저 볼 3건' **위**에 선다(지니 09-17). 넓은 화면은
// 세로가 남아 가로 띠가 위에 있어도 3건을 밀어내지 않는데, 원래 자리(목차 아래)
// 에서는 1,238px 아래라 사실상 안 보였다. 폰은 원래 자리 그대로 — 거기서는 띠가
// 위에 오면 3건이 첫 화면 밖으로 나간다.
function renderTodayAgenda(briefing) {
  const agenda = document.getElementById("todayAgenda");
  const toggle = document.getElementById("agendaToggle");
  if (toggle && !toggle.dataset.bound) {
    toggle.dataset.bound = "1";
    toggle.addEventListener("click", () => {
      const body = document.getElementById("agendaBody");
      body.hidden = !body.hidden;
      toggle.setAttribute("aria-expanded", body.hidden ? "false" : "true");
    });
  }
  const report = weeklyReportFor(briefing.date);
  const label = weekRangeLabel(report);
  document.getElementById("todayAgendaTitle").textContent =
    label ? `한 주의 원자력 · ${label}` : "한 주의 원자력";

  // 한눈에 보기 = 판이 바뀐 것. theme_moves 는 4주 방향이라 흐름 탭의 몫이고,
  // 여기서 같이 내면 두 탭이 같은 답을 한다.
  const conclusions = dropTextsAlreadyOnCards(
    (report?.policy_shifts || []).map(row => row?.what), briefing
  ).slice(0, 3);
  // 한 주 해설 — 사건 사이의 연결. 카드가 낱개로는 못 하는 말이다.
  const narrative = dropTextsAlreadyOnCards([report?.weekly_intro], briefing);
  // 왜 중요한가 — 같은 policy_shifts 행의 파급. what 과 짝이라 바로 아래 온다.
  const soWhat = dropTextsAlreadyOnCards(
    (report?.policy_shifts || []).map(row => row?.so_what), briefing
  ).slice(0, 3);
  // '지금 확인할 것'은 카드의 open_question 이 사실상 비어 있어(실측 19건 중 0건) 주간
  // watchpoints 가 화면에서 이 질문에 답하는 유일한 자리다.
  const watch = dropTextsAlreadyOnCards(report?.watchpoints || [], briefing).slice(0, 3);

  // 영역별 채우기·숨기기는 한 곳에서 한다. 내용이 없는 영역은 라벨만 남기지 않고
  // 통째로 접는다 — 빈 제목은 '아직 안 나왔다'가 아니라 '고장'으로 읽힌다.
  const fill = (blockId, listId, rows, wrap) => {
    document.getElementById(blockId).hidden = rows.length === 0;
    document.getElementById(listId).innerHTML = rows.map(wrap).join("");
  };
  fill("agendaConclusions", "agendaConclusionList", conclusions,
    text => `<li>${esc(text)}</li>`);
  fill("agendaNarrative", "agendaNarrativeBody", narrative,
    text => `<p class="agenda-narrative">${esc(text)}</p>`);
  fill("agendaSoWhat", "agendaSoWhatList", soWhat,
    text => `<li>${esc(text)}</li>`);
  fill("agendaWatch", "agendaWatchList", watch,
    text => `<li>${esc(text)}</li>`);

  // 리포트가 있는데 문장이 전부 카드와 겹쳐 빈 경우와, 리포트 자체가 없는 경우를
  // 가른다. 앞은 조용히 접고, 뒤는 왜 비었는지 말한다.
  const pending = document.getElementById("agendaPending");
  const empty = conclusions.length === 0 && narrative.length === 0
    && soWhat.length === 0 && watch.length === 0;
  pending.hidden = !!report;
  pending.textContent = pending.hidden ? ""
    : "아직 완성된 주간 리포트가 없습니다 — 주간 리포트는 금요일 오후에 만들어집니다.";
  agenda.hidden = empty && pending.hidden;
  // 리포트가 하나도 없는 날은 이 블록의 내용이 펜딩 한 문장뿐이다. 그동안 상자
  // chrome 이 폴드에서 128px 을 먹는다(실측 2026-08-22 라이브). 문장은 남기고 상자만 벗긴다.
  agenda.classList.toggle("is-pending-only", empty && !pending.hidden);
  document.getElementById("todayAgendaMeta").textContent =
    empty ? "" : `한눈에 ${conclusions.length} · 확인 ${watch.length}`;
}

// 좁은 화면에서는 이 블록이 오늘의 선두 이슈 **아래**로 간다.
//
// 실측(2026-08-11) — 블록 높이 / 선두 이슈 위치:
//   1440×900  296px / 733px      768×1024  408px / 838px
//   375×812   700px / 1,105px  ← 1.36 화면
// 모바일만 이상치다. 글이 좁은 폭에서 접히며 블록이 두 배 넘게 불어 첫 화면이
// 통째로 '이번 주' 요약이 된다 — 그런데 탭 이름은 '오늘'이고, 안쪽 라벨은
// 요일과 무관하게 매일 `이번 주 결론`이다(8/5·8/7 동일).
//
// 내용은 하나도 안 숨긴다. 주간 watchpoints 는 카드의 open_question 이 실측
// 19건 중 0건이라 화면에서 그 질문에 답하는 유일한 자리다 — 접으면 모바일
// 사용자에게선 사실상 사라진다. 순서만 바꾼다.
function placeTodayAgenda() {
  const agenda = document.getElementById("todayAgenda");
  const lead = document.getElementById("leadIssue");
  const grid = document.querySelector(".briefing-content-grid");
  if (!agenda || !lead || !grid) return;
  if (narrowScreen.matches && !lead.hidden) {
    if (agenda.previousElementSibling !== lead) lead.after(agenda);
  } else if (agenda.nextElementSibling !== grid) {
    grid.before(agenda);          // 원래 자리 — 히어로 바로 다음
  }
}

// ── 목차형 홈 ───────────────────────────────────────────────────────
// 홈은 읽는 화면이 아니라 고르는 화면이다. 선두 카드·달라진 이슈·오늘 이슈로
// 갈려 있던 세 목록을 한 줄씩 세운 목차 하나로 합쳤다. 정렬·보기·필터는 걷었다
// — 9줄에는 거를 것이 없고, 거르고 싶으면 탐색 탭이 주인이다.
// 첫 화면은 4건 — 9건은 "잘 안 들어온다"(지니 09-16). 지역 맞물림이라 국내 2·해외 2.
// 나머지는 꼬리의 '펼치기'가 제자리에서 연다(옛 '전체 브리핑' 링크는 같은 화면을
// 다시 그릴 뿐이라 아무 일도 안 일어났다).
const TOC_LIMIT = 4;
// 오늘 먼저 볼 건수. 3은 "고른 것"으로 읽히는 최대치다 — 넷부터는 목록이 된다.
const PICK_LIMIT = 3;
const CONTINUING_LIMIT = 3;

// 행 전체가 진짜 <a href> 다. 새 탭·키보드 이동·뒤로가기 스크롤 복원이 전부
// 브라우저 기본 동작으로 따라온다 — pushState 로 가로채면 셋 다 직접 짜야 한다.
// 대분류 12개의 색 묶음. 열두 색을 다 주면 목록이 형광펜이 되므로 성격이 같은
// 것끼리 일곱 벌로 묶는다 — 라벨이 정확하니 색이 겹쳐도 글자가 가른다.
// 분류 칩 — 현안 대분류(khnp_domain) 하나. 없으면 아무것도 그리지 않는다:
// 옛 topics 로 근사하던 대역(2026-09-11)은 걷었다. 그 근사가 '에너지안보·통상'
// 같은 틀린 칩을 맞는 척 세웠다(지니 09-15). 빈칸이 틀린 칩보다 낫다.
//
// **지금 이 칩은 '가끔' 비는 게 아니라 늘 빈다.** v2 의 빌더는 khnp_domain 을
// 만들지 않는다 — 라이브 issues.json 587건 중 보유 0건(2026-09-19 실측).
// 그래서 아래 homeDomainFilter 와 탐색의 state.archiveDomain 도 함께 닿지
// 않는다. 셋은 한 기능이고 같이 살아난다.
//
// 되살리려면 **12개 현안 대분류 어휘를 먼저 정하고** 이슈마다 그 값을 매겨야
// 한다(v1 은 LLM 이 매겼다). topics 로 근사하지 말 것 — 그건 이미 한 번
// 되돌린 길이다. 근사를 다시 넣으면 tocChipsNeverApproximates 검사가 막는다.
//
// 칩은 버튼이다. 누르면 탐색 탭에서 같은 분류가 모인 목록으로 간다. 행 전체는
// 상세로 가는 링크이므로 둘은 겹치면 안 된다 — 링크 안에 버튼을 넣는 것은
// 유효하지 않은 마크업이라, 행은 <div> 로 두고 제목 링크를 늘여(stretched link)
// 행 전체를 덮는다. 칩은 그 위에 선다.
// 홈 목차의 분류 필터 — 칩을 누르면 그날 이슈 중 같은 분류만 제자리에서 보인다
// (지니 09-16: "분류를 누르면 연관된 것만 바로"). 탭을 옮기지 않는다.
let homeDomainFilter = "";
function tocChips(issue) {
  const domain = issue.khnp_domain || "";
  if (!domain) return "";
  const active = domain === homeDomainFilter;
  const title = active ? "필터 해제" : `${domain} 이슈만 보기`;
  return `<span class="toc-chips"><button type="button" class="chip chip--domain${active ? " is-active" : ""}"
    data-hub-domain="${esc(domain)}" aria-pressed="${active}" title="${esc(title)}">${esc(domain)}</button></span>`;
}

// 행 = 번호 · 지역 분류 · 제목 · 화살표. 요약·출처 줄은 없다 — "길게 요약을
// 띄우는 것 자체가 이상하다"(지니 09-15). 고르는 화면이지 읽는 화면이 아니다.
function tocRow(issue, index = 0) {
  return `<div class="toc-row">
  <span class="toc-num" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
  <span class="toc-body">
    <span class="toc-meta-line"><span class="toc-region">${esc(issue.region || "")}</span>${tocChips(issue)}</span>
    <span class="toc-title"><a class="toc-link" href="/issue/${encodeURIComponent(issue.issue_id)}/">${esc(issue.title)}</a></span>
  </span>
  <span class="toc-arrow" aria-hidden="true">→</span>
</div>`;
}
// 먼저 볼 3건. 목차 행(tocRow)과 같은 데이터인데 번호를 크게 쓰고 '왜 중요한가'
// 한 줄을 더한다 — 요약이 아니라 고른 이유다. 분류는 여기선 누를 수 없는 글자다:
// 링크 안에 버튼을 넣을 수 없고, 필터는 아래 목차 행이 이미 들고 있다.
// 시안(nuclens-today-mockup.html)의 2단계를 옮긴다. 누르면 카드가 제자리에서
// 펼쳐져 한 줄 요약·다음에 확인할 것·추적 기간과 **액션 세 개**를 보인다. 전체
// 상세는 그 다음 단계다 — 목록에서 바로 상세로 보내면 "이게 뭔지" 확인하는 한
// 걸음이 없어 아니면 되돌아 나와야 한다(지니 09-17 "눌렀을 때 버튼도 나오고").
function pickDetail(issue) {
  const tracked = issue.tracked_briefings || 1;
  const track = tracked > 1
    ? `${dateLabel(issue.first_seen)}부터 추적 중 · 브리핑 ${tracked}회`
    : "오늘 처음 잡힌 이슈";
  const question = (issue.open_question || "").trim();
  const url = safeUrl((issue.representative_article || {}).url || "");
  const saved = state.savedIds.has(issue.issue_id);
  // '전체 내용 보기'는 data-issue-id 위임을 탄다 — 폰은 바텀 시트, 데스크톱은
  // 근거 패널. 화면마다 맞는 쪽이 열리게 두고 여기서 강제하지 않는다.
  return `<p class="pick-sum">${esc(issue.summary || "")}</p>
  ${question ? `<p class="pick-q"><b>다음에 확인할 것</b>${esc(question)}</p>` : ""}
  <p class="pick-track">${esc(track)}</p>
  <div class="pick-actions">
    <button type="button" class="primary" data-issue-id="${esc(issue.issue_id)}">전체 내용 보기</button>
    ${url ? `<a href="${url}" target="_blank" rel="noopener">원문</a>` : ""}
    <button type="button" data-save-issue="${esc(issue.issue_id)}">${saved ? "저장됨" : "저장"}</button>
  </div>`;
}

// <a> 가 아니라 <button> 이다 — 펼침은 이동이 아니다. 원문으로 나가는 링크는
// 펼친 안에 따로 있다.
function pickCard(issue, index) {
  const meta = [issue.region || "", issue.khnp_domain || ""].filter(Boolean).join(" · ");
  // why_important 는 빈 날이 많다 — 빌드(split_interpretation)가 시사점과 겹치면
  // 한쪽을 비우기 때문이다(09-16 라이브 상위 3건 중 2건 공백). 카드의 이 줄에는
  // 라벨이 없으니 '시사점'으로 메워도 거짓말이 되지 않는다. 요약은 안 쓴다 —
  // 요약 줄 금지는 그대로다(지니 09-15).
  const why = (issue.why_important || issue.implication || "").trim();
  const panelId = `pickDetail-${index + 1}`;
  return `<li class="pick-card">
  <button class="pick-open" type="button" aria-expanded="false" aria-controls="${panelId}">
    <span class="pick-rank" aria-hidden="true">${index + 1}</span>
    <span class="pick-body">
      ${meta ? `<span class="pick-meta">${esc(meta)}</span>` : ""}
      <span class="pick-title">${esc(issue.title)}</span>
      ${why ? `<span class="pick-why">${esc(why)}</span>` : ""}
      <span class="pick-foot">
        <span class="pick-badge">${verificationBadge(issue, { always: true })}</span>
        <span class="pick-more">자세히<i aria-hidden="true">⌄</i></span>
      </span>
    </span>
  </button>
  <div class="pick-detail" id="${panelId}" hidden>${pickDetail(issue)}</div>
</li>`;
}

function applyCardLines(pickList, picks, date) {
  cardIndex().then(index => {
    const lines = (index && index.lines && index.lines[date]) || null;
    if (!lines) return;
    picks.forEach((issue, i) => {
      const line = String(lines[issue.issue_id] || "").trim();
      if (!line) return;
      const card = pickList.children[i];
      const slot = card && card.querySelector(".pick-why");
      if (slot) { slot.textContent = line; return; }
      // 사이트 문장이 비어 카드에 줄 자체가 없던 이슈 — 여기서 처음 생긴다
      const body = card && card.querySelector(".pick-body");
      const foot = body && body.querySelector(".pick-foot");
      if (!body) return;   // foot 앞에 끼워 넣는다 — 제목·이유·근거 순서를 지킨다
      const span = document.createElement("span");
      span.className = "pick-why";
      span.textContent = line;
      body.insertBefore(span, foot);
    });
  });
}

function continuingRow(issue) {
  // 변화 문장은 'A → B' 꼴이다. 목차에 이미 제목이 있으니 바뀐 쪽만 보인다.
  // 목차에 이미 제목이 있으니 바뀐 쪽(새 기사 제목)만 보인다.
  const change = String(confirmedChange(issue)?.entry?.title || "").trim();
  return `<a class="cont-row" href="/issue/${encodeURIComponent(issue.issue_id)}/">
  <span class="cont-title">${esc(issue.title)}</span>
  ${change ? `<span class="cont-change">${esc(change)}</span>` : ""}
</a>`;
}

function renderBriefing() {
  const briefing = currentBriefing();
  const tocList = document.getElementById("tocList");
  document.body.classList.remove("booting");
  renderAudioBrief(briefing);
  if (briefingNeedsShard(briefing)) {
    // 앞 날짜의 카드가 남아 이 날짜 것처럼 읽히지 않게 먼저 걷는다.
    const pickList = document.getElementById("pickList");
    if (pickList) { pickList.innerHTML = ""; pickList.hidden = true; }
    tocList.innerHTML = '<p class="empty">이날 브리핑을 불러오는 중입니다…</p>';
    const date = briefing.date;
    loadBriefingShard(briefing)
      .then(() => { if (state.briefingDate === date) renderBriefing(); })
      .catch(() => {
        if (state.briefingDate === date) {
          tocList.innerHTML = '<p class="empty">이날 브리핑을 불러오지 못했습니다. 잠시 뒤 다시 열어 주세요.</p>';
        }
      });
    return;
  }
  if (!briefing) {
    renderEmptyBriefing(null, tocList);
    return;
  }
  if (!briefing.issues.length) {
    renderEmptyBriefing(briefing, tocList);
    if (!state.partial) renderNewsFeed();   // 1단계에는 state.news 가 비어 있다
    return;
  }

  // 호수는 **날짜 목록**에서 센다. state.briefings 로 세면 1단계(축약본)에서
  // 회차가 하나뿐이라 60호가 '제1호'로 나온다 — 화면이 거짓말을 한다.
  const allDates = briefingDates();
  const issueNo = allDates.length - allDates.indexOf(briefing.date);
  document.getElementById("briefingDateLabel").textContent =
    `${dateWeekdayLabel(briefing.date)} · 제${issueNo}호`;

  const ordered = briefingIssuesForDisplay(briefing);
  const dateLabel = `${dateWeekdayLabel(briefing.date)} · 제${issueNo}호`;
  // 분류 필터가 걸려 있으면 그날 이슈 중 같은 분류 전부, 아니면 상위 TOC_LIMIT 건.
  if (homeDomainFilter && !ordered.some(issue => issue.khnp_domain === homeDomainFilter)) {
    homeDomainFilter = "";   // 날짜를 옮겨 그 분류가 없으면 필터는 조용히 풀린다
  }
  // 분류 필터가 걸리면 '고른 3건'이라는 말이 성립하지 않는다 — 그때는 카드를
  // 걷고 필터에 걸린 이슈 전부를 목차로만 보인다.
  const picks = homeDomainFilter ? [] : ordered.slice(0, PICK_LIMIT);
  const pickList = document.getElementById("pickList");
  pickList.innerHTML = picks.map(pickCard).join("");
  pickList.hidden = picks.length === 0;
  // 카드뉴스 카피의 '왜' 한 줄(≤40자)로 갈아 끼운다 — 사이트의 why_important 는
  // 36~143자 서술형이라 카드에 쓰기엔 길다. index.json 이 아직 안 왔으면 위에서
  // 그린 사이트 문장이 그대로 남는다.
  // ponytail: 늦게 도착하면 글자가 한 번 바뀐다. 첫 방문에만, 줄이 다를 때만.
  // 거슬리면 briefings.json 빌드에 이 줄을 실어 동기 렌더로 옮길 것.
  if (picks.length) applyCardLines(pickList, picks, briefing.date);

  const top = homeDomainFilter
    ? ordered.filter(issue => issue.khnp_domain === homeDomainFilter)
    : ordered.slice(PICK_LIMIT, PICK_LIMIT + TOC_LIMIT);
  const rowOffset = homeDomainFilter ? 0 : PICK_LIMIT;
  tocList.innerHTML = top.map((issue, index) => tocRow(issue, rowOffset + index)).join("");
  document.getElementById("briefPanelTitle").hidden = homeDomainFilter !== "";
  document.getElementById("briefPanel").hidden = top.length === 0;
  // 패널 꼬리 한 줄: 날짜·호수·건수. 머리는 없다(폰 첫 화면 확보).
  const foot = document.getElementById("briefPanelDate");
  const more = document.getElementById("briefPanelAll");
  const archive = document.getElementById("briefPanelArchive");
  if (homeDomainFilter) {
    foot.textContent = `${homeDomainFilter} ${top.length}건 · ${dateWeekdayLabel(briefing.date)}`;
    more.hidden = false;
    more.textContent = "전체 보기 ✕";
    more.onclick = () => { homeDomainFilter = ""; renderBriefing(); };
    archive.hidden = false;
    archive.onclick = event => {
      event.preventDefault();
      state.archiveDomain = homeDomainFilter;
      state.archiveQuery = ""; state.archiveEntity = ""; state.archiveTopic = "전체";
      renderArchiveSearch(true);
      switchView("search");
      syncUrl("push");
    };
  } else {
    const shownCount = picks.length + top.length;
    foot.textContent = `${dateLabel} · ${shownCount}건`;
    const rest = ordered.slice(PICK_LIMIT + TOC_LIMIT);
    more.hidden = rest.length === 0;
    more.textContent = `나머지 ${rest.length}건 펼치기 →`;
    more.onclick = () => {
      tocList.insertAdjacentHTML("beforeend",
        rest.map((issue, index) => tocRow(issue, PICK_LIMIT + TOC_LIMIT + index)).join(""));
      more.hidden = true;
      foot.textContent = `${dateLabel} · ${ordered.length}건`;
    };
    archive.hidden = true;
  }
  renderCardStrip(briefing.date);
  // 정책의제 '한 주의 원자력' — 목차 아래. 주간 리포트가 없으면 스스로 숨는다.
  renderTodayAgenda(briefing);

  state.homeShownIds = new Set([...picks, ...top].map(issue => issue.issue_id));
  state.homePickCount = picks.length;
  document.getElementById("todayTitle").textContent =
    picks.length ? `오늘 먼저 볼 ${picks.length}건` : "오늘의 원전 현안";
  renderContinuing(briefing);

  // '원문 N건'은 **그 회차에 나간** 기사 수다. 회차에 박힌 스냅샷 행은 그 값을
  // article_count 에 들고 있지만, 카탈로그 행의 article_count 는 **누적**이라
  // 같은 이름으로 다른 뜻을 나른다(실측 2026-09-19: 34 vs 187). 1단계 부팅은
  // today.json 의 카탈로그 행을 쓰므로 여기서 갈라진다.
  //
  // card_article_count 가 그 회차분이고, 두 값은 최신 회차에서 정확히 같다
  // (18건 대조 불일치 0). 옛 스냅샷 행에는 그 필드가 없어 article_count 로
  // 떨어진다 — 세 경로가 모두 같은 수를 말한다.
  const articles = briefing.issues.reduce(
    (sum, issue) => sum + (issue.card_article_count ?? issue.article_count ?? 0), 0);
  document.getElementById("statusLine").textContent =
    `이슈 ${briefing.issues.length}건 · 원문 ${articles}건`;

  // 수집 원문은 state.news 를 훑는다 — 1단계에는 그 배열이 비어 있어서, 그리면
  // 접힌 서랍의 제목이 '오늘 수집한 원문 0건'이 된다. 2단계가 채운다.
  if (!state.partial) renderNewsFeed();
}

// 진행 중 이슈의 변화 + 그 수를 안은 안내 한 줄. renderBriefing 에서 떼어낸
// 이유는 **2단계에서 이 칸만 다시 그리기 위해서**다 — 목록까지 다시 그리면
// 사용자가 펼쳐 둔 목차가 도로 접힌다.
//
// 1단계(축약본)에서는 아예 그리지 않는다. weeklyChangedIssues 는 전체 카탈로그를
// 훑어야 맞는 수가 나오는데 today.json 에는 그날 회차의 이슈만 있다. 적은 수를
// 먼저 보였다가 조용히 늘리면, 그 사이에 본 사람에게는 그냥 거짓말이다.
function renderContinuing(briefing) {
  // 목차와 겹치지 않을 때만 선다 — 같은 이슈가 한 화면에 두 번 서면 9줄이라는
  // 약속이 깨진다.
  const continuing = state.partial ? [] : weeklyChangedIssues(briefing)
    .filter(issue => !state.homeShownIds.has(issue.issue_id))
    .slice(0, CONTINUING_LIMIT);
  document.getElementById("continuingSection").hidden = continuing.length === 0;
  document.getElementById("continuingList").innerHTML = continuing.map(continuingRow).join("");
  document.getElementById("todayLede").textContent = state.homePickCount
    ? `이슈 ${briefing.issues.length}건 중 골랐습니다.`
      + (continuing.length ? ` 진행 중 이슈 ${continuing.length}건에 변화가 있습니다.` : "")
    : "";
}

// ── 오디오 브리핑 플레이어 ──────────────────────────────────
// 음원은 1.0x 원본 하나뿐이고 배속은 여기 playbackRate 가 맡는다.
// audio/audio.json 은 부가 데이터 — 없으면 플레이어가 통째로 숨는다.
const AUDIO_RATES = [1, 1.25, 1.5, 2];

function audioRate() {
  const saved = Number(localStorage.getItem("nuclens-audio-rate"));
  return AUDIO_RATES.includes(saved) ? saved : 1;
}

// 선택지 4개를 전부 펼치고 현재 값만 누른 상태로 — 순환 버튼 하나는
// "조절되는 것"이라는 게 안 읽혔다(사용자 피드백 8/5).
function syncAudioRateButtons() {
  const current = audioRate();
  document.querySelectorAll("#audioRates [data-rate]").forEach(button => {
    button.setAttribute("aria-pressed", Number(button.dataset.rate) === current ? "true" : "false");
  });
}

function fmtClock(value) {
  if (!Number.isFinite(value) || value < 0) return "0:00";
  return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
}

function audioPartialSuffix() {
  // TTS 가 중간에 멈춘 부분본 표시 — audio.json 에 partial 키가 있을 때만.
  // v2 는 variant 별로 partial 이 붙고, v1 구형은 최상위에 붙는다.
  const meta = activeAudioVariant() || state.audio;
  return meta && meta.partial
    ? ` · 부분 ${meta.chunks_done}/${meta.chunks_total}` : "";
}

function audioFailureKey(briefing, mode) {
  return `${briefing?.date || ""}:${mode || ""}`;
}

function audioVariantsFor(briefing) {
  const meta = state.audio;
  if (!meta || !briefing) return {};
  // 과거 날짜는 days(v2, 14일 창)에서 찾고, 오늘치는 종전 계약을 그대로 둔다 —
  // 구버전 audio.json(days 없음)에서도 오늘 것은 재생돼야 한다.
  const today = meta.date !== briefing.date ? null
    : (meta.variants && typeof meta.variants === "object"
      ? meta.variants
      : (meta.file ? { fast: { ...meta, label: "빠른 브리핑", description: "핵심 뉴스 요약" } } : {}));
  const raw = (meta.days && meta.days[briefing.date]) || today;
  if (!raw) return {};
  return Object.fromEntries(Object.entries(raw).filter(([mode, variant]) => (
    variant?.file && !state.audioFailures.has(audioFailureKey(briefing, mode))
  )));
}

function activeAudioVariant(briefing = currentBriefing()) {
  const variants = audioVariantsFor(briefing);
  if (variants[state.audioMode]?.file) return variants[state.audioMode];
  const fallback = ["fast", "expert"].find(key => variants[key]?.file);
  if (fallback) {
    state.audioMode = fallback;
    return variants[fallback];
  }
  return null;
}

function updateAudioModeButtons(briefing) {
  const variants = audioVariantsFor(briefing);
  document.querySelectorAll("#audioModes [data-audio-mode]").forEach(button => {
    const mode = button.dataset.audioMode;
    button.hidden = !variants[mode]?.file;
    button.setAttribute("aria-pressed", mode === state.audioMode ? "true" : "false");
  });
}

function updateAudioToggle(playing) {
  const button = document.getElementById("audioToggle");
  if (!button) return;
  const variant = activeAudioVariant();
  const label = variant?.label || (state.audioMode === "expert" ? "전문가 브리핑" : "빠른 브리핑");
  button.setAttribute("aria-pressed", playing ? "true" : "false");
  button.textContent = playing ? "⏸ 일시정지" : `▶ ${label} 듣기`;
}

// 시크바 상태 두 조각.
// audioSeekHeld — 손이 바를 잡고 있는 동안 timeupdate 가 손 위치를 덮지 않게.
//   예전 가드는 document.activeElement 기준이었는데, range 는 포인터를 떼도
//   포커스를 쥐고 있어 시크 한 번 뒤 진행바가 영구히 멈췄다.
// audioPendingSeek — preload="none" 이라 메타데이터가 없을 때 currentTime 대입은
//   조용히 무시된다. 목표를 여기 쥐고 있다가 메타데이터가 오면 적용한다.
let audioSeekHeld = false;
let audioPendingSeek = null;

function renderAudioBrief(briefing) {
  const box = document.getElementById("audioBrief");
  if (!box) return;
  const audio = document.getElementById("audioEl");
  const variants = audioVariantsFor(briefing);
  const show = Object.values(variants).some(item => item?.file);
  box.hidden = !show;
  if (!show) {
    // 다른 날짜로 넘어가면 그 날짜에 없는 오디오가 계속 재생되면 안 된다
    if (audio && !audio.paused) audio.pause();
    return;
  }
  const variant = activeAudioVariant(briefing);
  if (!variant) { box.hidden = true; return; }
  // activeAudioVariant가 저장된 모드 대신 실제 사용 가능한 fallback으로 바꿀 수 있다.
  // 그 뒤 버튼 상태를 갱신해야 aria-pressed와 재생 음원이 어긋나지 않는다.
  updateAudioModeButtons(briefing);
  // 파일명이 날짜를 품지만(briefing-<date>.mp3) 같은 날 재생성도 있어
  // generated_at 으로 캐시를 가른다 — manifest 구버전 캐시 사고(8/1)의 교훈.
  const stamp = variant.generated_at || state.audio?.generated_at || state.audio?.date;
  const src = `/data/audio/${encodeURIComponent(variant.file)}?v=${encodeURIComponent(stamp || "")}`;
  if (audio.dataset.src !== src) {
    if (!audio.paused) audio.pause();
    audio.dataset.src = src;
    audio.src = src;
    updateAudioToggle(false);
    // 배속 세그먼트는 재생을 시작해야 펼쳐진다(좁은 화면) — 날짜를 옮기면
    // 새 음원이므로 접힌 상태로 되돌린다.
    box.classList.remove("started");
    document.getElementById("audioTime").textContent =
      `0:00 / ${fmtClock(variant.duration_sec)}${audioPartialSuffix()}`;
    const seek = document.getElementById("audioSeek");
    seek.max = String(Math.ceil(variant.duration_sec || 0));
    seek.value = "0";
    // 다른 음원으로 갈아탄다 — 이전 음원을 향하던 드래그·대기 시크는 무효다.
    audioSeekHeld = false;
    audioPendingSeek = null;
  }
  const desc = document.getElementById("audioDescription");
  if (desc) desc.textContent = variant.description || (state.audioMode === "expert"
    ? "정책·사업 단계와 기술·운영 의미를 한 명의 수석 원자력 분석가가 통합해 설명합니다."
    : "오늘의 핵심 이슈를 빠르게 훑는 라디오형 브리핑입니다.");
  syncAudioRateButtons();
  updateAudioToggle(!audio.paused);
}

function articleCard(article) {
  const url = safeUrl(article.url);
  return `<article class="news-item">
    <div class="news-meta"><span>${isOfficial(article) ? "공식기관" : "언론"}</span><span>${esc(sourceLabel(article))}</span><span>${esc(article.region)}</span></div>
    <h3>${esc(article.title_kr)}</h3>
    ${article.summary ? `<p class="news-summary">${esc(article.summary)}</p>` : ""}
    ${url ? `<a class="source-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">원문 확인 <span aria-hidden="true">↗</span></a>` : ""}
  </article>`;
}

function renderNewsFeed() {
  const articles = state.news.filter(article => (
    article.article_date === state.briefingDate
    && (state.region === "전체" || article.region === state.region)
    && (state.topic === "전체" || (article.topics || []).includes(state.topic))
  ));
  document.getElementById("feedLabel").textContent = `오늘 수집한 원문 ${articles.length}건`;
  document.getElementById("feedTitle").textContent = `${dateLabel(state.briefingDate)} 발행`;
  document.getElementById("newsList").innerHTML = articles.length
    ? articles.map(articleCard).join("")
    : '<p class="empty">이 날짜에 발행된 수집 기사가 없습니다.</p>';
}

// 추적 자격 — "시간이 지나며 실제로 쌓였는가".
//
// 화면에는 '추적 중인 이슈'로 나간다. 식별자만 story* 로 남아 있다(2026-09-13
// 개명) — '스토리'는 이제 장기 스토리(Beta) 화면 하나를 가리키는 말이라, 같은
// 단어를 이 목록에도 쓰면 사용자가 두 화면을 구분할 수 없다.
//
// 카탈로그 전체를 자격 있는 것으로 볼 수는 없다. 실측(라이브 2026-09-12, 525건):
// 421건(80.2%)이 단 한 회차에만 나타났고 268건(51.0%)은 기사가 1건이다. 그런
// 이슈의 상세에는 타임라인도 변화도 설 자리가 없다.
//
// 두 조건을 OR 로 두는 이유: 회차는 '우리가 며칠에 걸쳐 다뤘나'이고 날짜는
// '사건이 며칠에 걸쳐 움직였나'다. 한 회차에만 실렸어도 서로 다른 날짜의 근거가
// 셋이면 타임라인이 선이 된다.
const STORY_MIN_BRIEFINGS = 2;
const STORY_MIN_DATES = 3;
const storyEligibility = new WeakMap();

function storyEligible(issue) {
  if (!issue) return false;
  const cached = storyEligibility.get(issue);
  if (cached !== undefined) return cached;
  let eligible = (issue.briefing_count || 0) >= STORY_MIN_BRIEFINGS;
  if (!eligible) {
    const days = new Set();
    (issue.related_articles || []).forEach(article => {
      if (article.article_date) days.add(article.article_date);
    });
    eligible = days.size >= STORY_MIN_DATES;
  }
  storyEligibility.set(issue, eligible);
  return eligible;
}

// 범위 전환은 필터 변경이 아니라 **화면 이동에 가깝다** — 목록의 단위가 바뀐다.
// 그래서 다른 탭에서 눌러도(빈 목록의 '모든 이슈 보기') 탐색으로 데려간다.
function setArchiveScope(scope) {
  if (!["stories", "all", "ai", "deliberation", "safety"].includes(scope) || state.archiveScope === scope) return;
  state.archiveScope = scope;
  renderTopicSelects();
  if (state.view !== "search") switchView("search");
  else renderArchiveSearch(true);
  syncUrl();
}

function archiveIssueMatches(issue) {
  // 범위가 맨 앞 — '추적 중인 이슈'는 목록의 성격이고, 아래 필터는 그 안에서의 교집합이다.
  if (state.archiveScope === "stories" && !storyEligible(issue)) return false;
  if (state.archiveScope !== "ai" && isAiIssueId(issue.issue_id)) return false;
  if (state.archiveScope !== "deliberation" && isDlIssueId(issue.issue_id)) return false;
  if (state.archiveScope !== "safety" && isSfIssueId(issue.issue_id)) return false;
  if (state.archiveScope === "safety" && !sfFieldMatch(issue, state.archiveField)) return false;
  // 엔티티 필터가 그 다음 — 엔티티 페이지는 "이 대상의 이슈"가 전제고,
  // 나머지 필터(주제·기간·검색어)는 그 안에서의 교집합이다.
  if (state.archiveEntity && !(issue.entity_ids || []).includes(state.archiveEntity)) return false;
  if (state.archiveRegion !== "전체" && !(issue.regions || []).includes(state.archiveRegion)) return false;
  if (state.archiveTopic !== "전체" && !(issue.topics || []).includes(state.archiveTopic)) return false;
  if (state.archiveDomain && issue.khnp_domain !== state.archiveDomain) return false;
  const confirmed = ["official", "corroborated"].includes(verificationState(issue).status);
  if (state.archiveVerification === "verified" && !confirmed) return false;
  if (state.archiveVerification === "unverified" && confirmed) return false;
  if (state.archivePeriod !== "all") {
    const latest = new Date(`${state.meta.latest_briefing_date}T00:00:00+09:00`);
    const updated = new Date(`${issue.last_seen}T00:00:00+09:00`);
    if ((latest - updated) / 86400000 >= Number(state.archivePeriod)) return false;
  }
  if (!state.archiveQuery) return true;
  const articleText = (issue.related_articles || []).map(article => (
    `${article.title_kr || ""} ${article.domain || ""} ${article.publisher || ""}`
  )).join(" ");
  const countryText = (issue.related_articles || []).flatMap(article => article.countries || [])
    .map(country => COUNTRY_LABELS[country] || country).join(" ");
  return matchesQuery([
    issue.title, issue.summary, issue.implication, issue.why_important, issue.region,
    isSfIssueId(issue.issue_id) ? sfSearchText(issue) : "",
    ...(issue.tags || []), ...(issue.topics || []).map(topic => TOPIC_LABELS[topic] || topic),
    articleText, countryText,
  ].join(" "), state.archiveQuery);
}

function sortArchiveIssues(issues) {
  const rows = [...issues];
  if (state.archiveSort === "tracked") {
    rows.sort((a, b) => (b.briefing_count || 1) - (a.briefing_count || 1) || String(b.last_seen).localeCompare(String(a.last_seen)));
  } else if (state.archiveSort === "sources") {
    rows.sort((a, b) => (b.article_count || 0) - (a.article_count || 0) || String(b.last_seen).localeCompare(String(a.last_seen)));
  } else {
    rows.sort((a, b) => String(b.last_seen).localeCompare(String(a.last_seen)) || (b.article_count || 0) - (a.article_count || 0));
  }
  return rows;
}

function entityById(entityId) {
  return (state.entities?.entities || []).find(entity => entity.id === entityId) || null;
}

// 탐색이 '검색 결과 화면'에서 '발견을 시작하는 화면'이 되도록, 랜딩(검색어·
// 필터·엔티티가 전부 기본값)에서만 시작점을 깐다. 순서는 엔티티 → 주제 →
// 국가 → 출처(접힘) — 이 화면의 새 용도(대상 추적)가 앞에 선다.
function renderExploreHub() {
  const box = document.getElementById("exploreHub");
  if (!box) return;
  const entityChips = (state.entities?.entities || [])
    .filter(entity => entity.issue_count > 0 || state.follows.has(entity.id))
    .slice(0, 12)
    .map(entity => `<button type="button" class="hub-chip" data-hub-ent="${esc(entity.id)}">
      <small>${esc(ENTITY_TYPE_LABELS[entity.type] || entity.type)}</small>${esc(entity.name_kr)}<b>${entity.issue_count}</b>
    </button>`).join("");
  document.getElementById("hubEntities").innerHTML =
    entityChips || `<p class="empty">${esc(STRINGS.hubEmptyEntities)}</p>`;
}

function renderEntityHeader() {
  const box = document.getElementById("entityHeader");
  if (!box) return;
  if (!state.archiveEntity) { box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  const entity = entityById(state.archiveEntity);
  if (!entity) {
    box.innerHTML = `<p class="entity-unknown">${esc(STRINGS.entityUnknown)}
      <button type="button" data-clear-entity>${esc(STRINGS.entityClear)}</button></p>`;
    return;
  }
  const connected = state.issues.filter(issue => (issue.entity_ids || []).includes(entity.id));
  // '자주 함께 등장한 주제'는 표본이 3건은 되어야 말할 수 있다 — 1건짜리
  // 엔티티에 주제 셋을 붙이면 그 이슈의 주제를 되풀이하는 장식이 된다.
  let topicLine = "";
  if (connected.length >= 3) {
    const together = new Map();
    connected.forEach(issue => (issue.topics || []).forEach(topic => {
      together.set(topic, (together.get(topic) || 0) + 1);
    }));
    const top = [...together].sort((a, b) => b[1] - a[1]).slice(0, 3)
      .map(([topic]) => `<button type="button" class="hub-chip" data-hub-topic="${esc(topic)}">${esc(TOPIC_LABELS[topic] || topic)}</button>`);
    if (top.length) topicLine = `<div class="entity-topics"><span>자주 함께 등장한 주제</span>${top.join("")}</div>`;
  }
  const countries = (entity.countries || [])
    .map(code => COUNTRY_LABELS[code] || code).join(" · ");
  const latest = entity.latest_issue_date ? ` · ${STRINGS.recentCapture} ${dateLabel(entity.latest_issue_date)}` : "";
  const following = state.follows.has(entity.id);
  box.innerHTML = `
    <p class="entity-kind">${esc(ENTITY_TYPE_LABELS[entity.type] || entity.type)}${countries ? ` · ${esc(countries)}` : ""}</p>
    <h2 class="entity-name">${esc(entity.name_kr)}${entity.name_en ? ` <span lang="en">${esc(entity.name_en)}</span>` : ""}</h2>
    <p class="entity-stats">이슈 ${connected.length}건 · 근거 기사 ${entity.article_count}건${latest}</p>
    ${topicLine}
    <div class="entity-actions">
      <button type="button" class="follow-button ${following ? "following" : ""}" data-follow-toggle="${esc(entity.id)}" aria-pressed="${following}">${following ? "팔로우 중" : "팔로우"}</button>
      <button type="button" class="text-action" data-clear-entity>${esc(STRINGS.entityClear)}</button>
    </div>`;
  // 이 페이지를 실제로 보고 있을 때만 확인 처리한다 — renderArchiveSearch 는
  // 다른 화면 갱신에도 불려서, 화면 조건 없이 찍으면 배지가 몰래 꺼진다.
  if (following && state.view === "search") markEntitySeen(entity.id);
}

function renderArchiveSearch(resetLimit = false) {
  if (resetLimit) state.archiveLimit = 20;
  const matches = sortArchiveIssues(archivePool().filter(archiveIssueMatches));
  const visible = matches.slice(0, state.archiveLimit);
  // 랜딩(모든 조건이 기본값)에서만 발견 허브를 깐다. 조건이 하나라도 서면
  // 이 화면은 결과 화면이고, 허브는 소음이다.
  const isLanding = !state.archiveQuery && !state.archiveEntity
    && state.archiveRegion === "전체" && state.archiveTopic === "전체" && !state.archiveDomain
    && state.archivePeriod === "all" && state.archiveVerification === "전체";
  const hub = document.getElementById("exploreHub");
  if (hub) {
    hub.hidden = !isLanding;
    if (isLanding) renderExploreHub();
  }
  renderEntityHeader();
  const entityName = state.archiveEntity ? (entityById(state.archiveEntity)?.name_kr || state.archiveEntity) : "";
  renderArchiveField();
  const activeFilters = [
    entityName,
    state.archiveScope === "safety" && state.archiveField !== "all" ? sfLabel(`field_${state.archiveField}`) : "",
    state.archiveQuery ? `“${state.archiveQuery}”` : "",
    state.archivePeriod !== "all" ? `최근 ${state.archivePeriod}일` : "",
    state.archiveRegion !== "전체" ? state.archiveRegion : "",
    state.archiveTopic !== "전체" ? TOPIC_LABELS[state.archiveTopic] || state.archiveTopic : "",
    state.archiveDomain || "",
    state.archiveVerification === "verified" ? "공식·복수 출처 확인" : state.archiveVerification === "unverified" ? "단일 출처·확인 중" : "",
  ].filter(Boolean);
  const matchedArticles = matches.reduce((sum, issue) => sum + (issue.article_count || 0), 0);
  const scale = `${matches.length}개 이슈 · ${matchedArticles}개 원문`;
  document.getElementById("archiveSummary").textContent = activeFilters.length
    ? `${activeFilters.join(" · ")} — ${scale}`
    : scale;
  setPressed(document.getElementById("archiveScope"),
    document.querySelector(`#archiveScope [data-scope="${state.archiveScope}"]`));
  document.getElementById("archiveQueryDisplay").textContent = state.archiveQuery ? `검색어 · ${state.archiveQuery}` : "검색어 없음";
  // '추적 중인 이슈' 범위에서 0건이면 원인이 필터가 아니라 **범위**일 수 있다. 그때는
  // 필터 해제보다 '모든 이슈 보기'가 맞는 출구다 — 필터를 다 풀어도 자격을
  // 못 넘은 이슈는 계속 안 보이므로, 그 안내만 주면 막다른 길이 된다.
  const emptyState = state.archiveScope === "stories"
    ? `<div class="empty-state"><strong>조건에 맞는 이슈가 없습니다</strong>
        <p>추적 중인 이슈는 여러 회차에 걸쳐 다뤘거나 서로 다른 날짜의 근거가 3건 이상인 이슈입니다.
        조건을 넓히거나 전체 이슈에서 찾아보세요.</p>
        <button type="button" data-archive-scope="all">모든 이슈 보기</button>
        ${activeFilters.length ? '<button type="button" data-clear-archive>필터 해제</button>' : ""}</div>`
    : '<div class="empty-state"><strong>조건에 맞는 이슈가 없습니다</strong><p>기간을 30일로 넓히거나 주제 필터를 해제해 보세요.</p><button type="button" data-clear-archive>필터 해제</button></div>';
  document.getElementById("archiveIssueList").innerHTML = visible.length
    ? visible.map((issue, index) => issueCard(issue, index, true)).join("")
    : emptyState;
  const more = document.getElementById("archiveMore");
  more.hidden = visible.length >= matches.length;
  more.textContent = more.hidden ? "더 보기" : `더 보기 · ${matches.length - visible.length}개 남음`;
  const clear = document.getElementById("archiveClear");
  clear.hidden = activeFilters.length === 0;
  clear.textContent = activeFilters.length ? `필터 해제 (${activeFilters.length})` : "필터 해제";
  document.getElementById("archiveSheetCount").textContent = `${matches.length}개 이슈`;
  // 접힌 서랍 안에 무엇이 걸려 있는지 열지 않고도 알아야 한다.
  const count = document.getElementById("archiveFilterCount");
  if (count) {
    count.textContent = activeFilters.length ? String(activeFilters.length) : "";
    count.hidden = activeFilters.length === 0;
  }
  const summary = document.querySelector("#archiveFilterDrawer > summary");
  if (summary) summary.setAttribute("aria-label", activeFilters.length ? `탐색 필터 ${activeFilters.length}개 적용됨` : "탐색 필터");
}

/* 별칭표는 **묘비가 생길 때만** 받는다. 원장은 계속 자라므로 첫 화면에서
   통째로 받는 파일(meta.json)에 넣으면 상한이 사라진다 — build_issue_pages 의
   보관 스냅샷과 같은 판단이다. 한 번 받으면 세션 동안 다시 받지 않고, 못 받으면
   예전처럼 묘비를 보여 준다(복구 실패가 화면을 죽이면 안 된다). */
let issueAliases = null;
let issueAliasesPending = null;

async function loadIssueAliases() {
  if (issueAliases) return issueAliases;
  if (!issueAliasesPending) {
    issueAliasesPending = (async () => {
      const payload = await loadRootJSON("issue_aliases.json", true);
      const raw = payload?.aliases;
      issueAliases = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
      return issueAliases;
    })();
  }
  return issueAliasesPending;
}

async function restoreSavedFromAliases() {
  const aliases = await loadIssueAliases();
  if (!aliases || !Object.keys(aliases).length) return false;
  const liveIds = new Set(state.issues.map(issue => issue.issue_id));
  const { ids, meta, moved } = migrateSavedIds(
    state.savedIds, state.savedMeta, aliases, liveIds);
  if (!moved) return false;
  state.savedIds = new Set(ids);
  state.savedMeta = meta;
  persistSaved();
  return true;
}

function renderSaved() {
  renderFollowPanel();
  renderRecentIssues();
  const issues = savedLiveIssues();
  const liveIds = new Set(issues.map(issue => issue.issue_id));
  // 재클러스터로 사라진 저장 — 먼저 원장 별칭으로 되살려 보고, 그래도 못 찾으면
  // 스냅샷 묘비로 남긴다(조용한 소실 금지).
  const missing = [...state.savedIds].filter(id => !liveIds.has(id));
  if (missing.length && !issueAliases) {
    restoreSavedFromAliases()
      .then(restored => { if (restored) renderSaved(); })
      .catch(() => { /* 복구 실패는 묘비로 흡수된다 */ });
  }
  const tombstones = missing.map(id => savedTombstone(id, state.savedMeta?.[id]));
  const cards = issues.map((issue, index) => issueCard(issue, index, true)).concat(tombstones);
  document.getElementById("savedIssueList").innerHTML = cards.length
    ? cards.join("")
    : '<div class="empty-state"><strong>저장한 이슈가 없습니다</strong><p>카드의 저장 버튼을 누르면 이 브라우저에서 다시 볼 수 있습니다.</p><button type="button" data-go-view="search">탐색에서 보기</button></div>';
  // 묶음 팩은 **살아 있는 이슈가 있을 때만** 낸다 — 묘비만 남은 목록에서
  // 누르면 빈 문서가 복사된다.
  const packButton = document.getElementById("savedPackButton");
  if (packButton) packButton.hidden = issues.length === 0;
}

function renderReportCandidates() {
  const box = document.getElementById("reportCandidateList");
  if (!box) return;
  const rows = state.issues.filter(issue => (issue.report_pick || "").trim()).slice(0, 6);
  box.innerHTML = rows.length ? rows.map(issue => {
    const reasons = (issue.report_pick_angles || issue.selection_reasons || []).slice(0, 3);
    const why = issue.report_pick_why || issue.why_important || issue.implication || "";
    return `<article class="report-candidate">
      <p class="report-candidate-topic">${esc(issue.report_pick)}</p>
      <h3><button type="button" data-issue-id="${esc(issue.issue_id)}">${esc(issue.title)}</button></h3>
      ${why ? `<p>${esc(why)}</p>` : ""}
      ${reasons.length ? `<div class="report-angle-row">${reasons.map(reason => `<span class="topic-chip">${esc(reason)}</span>`).join("")}</div>` : ""}
      ${draftPreviewBlock(issue, { withCopy: true })}
      <button type="button" class="secondary-button" data-pack-issue="${esc(issue.issue_id)}">보고서 자료팩 복사</button>
    </article>`;
  }).join("") : '<div class="empty-state"><strong>이번 주 보고 후보가 없습니다</strong><p>보고 후보로 분류된 이슈가 생기면 근거 자료와 함께 표시합니다.</p></div>';
}

// ── 정책의제 대응 + 대응 자료실 (보고서 탭 02·03) ────────────────────────────
//
// 카드는 상황 인지용(제목·다음 확인·미니 통계), 판단에 필요한 전체는 카드를
// 열어야 나온다. 자동 연결은 '후보'로만 표기한다 — 자동 연결 ≠ 사람이 확인한
// 연결. 진행형 경과는 이슈·판단 로그의 몫이고, 자료실 사례는 종결된 사실만.

function agendaList() { return state.agendas?.agendas || []; }

function agendaById(id) { return agendaList().find(agenda => agenda.id === id); }

function precedentsFor(agendaId) {
  return (state.precedents?.entries || [])
    .filter(entry => (entry.agenda_ids || []).includes(agendaId));
}

function agendaActiveLogs(agenda) {
  return (agenda.log || []).filter(log => !log.disabled);
}

// 이슈 → 의제 역인덱스. 핀(확인된 연결)과 자동 후보를 분리해 돌려준다.
function agendaLinksForIssue(issueId) {
  const pinned = [];
  const candidates = [];
  for (const agenda of agendaList()) {
    if ((agenda.pinned_issue_ids || []).includes(issueId)) pinned.push(agenda);
    else if ((agenda.candidate_issue_ids || []).includes(issueId)) candidates.push(agenda);
  }
  // 후보 정렬은 agendas.json 순서(핀·최신 활동순) 그대로, 최대 2개만 — 후보가
  // 줄줄이 붙으면 '관련 의제'라는 말의 신뢰가 죽는다.
  return { pinned, candidates: candidates.slice(0, 2) };
}

// 목록용 한 줄 요지 — 변화 문장의 "옛 → 새" 화살표는 한 줄 요지에선 장황하다.
// 화살표 뒤(현재 상태)만 취한다. 변화의 서사가 필요하면 이슈 상세로 간다.
function issueGist(issue) {
  const text = issueChangeText(issue) || issue.summary || "";
  const arrow = text.lastIndexOf("→");
  return arrow >= 0 ? text.slice(arrow + 1).trim() : text;
}

function agendaIssueRow(issueId) {
  const issue = state.issues.find(row => row.issue_id === issueId);
  if (!issue) return "";
  // 제목만 나열하면 목록이 아니라 목차다 — 내용 한 줄(요약·변화)을 같이 싣는다.
  const gist = issueGist(issue);
  return `<li><button type="button" data-issue-id="${esc(issueId)}" data-force-dialog="1">${esc(issue.title)}</button>
    <small>${esc(dateLabel(issue.last_seen))} · 근거 ${issue.article_count || 0}건</small>
    ${gist ? `<p class="agenda-issue-gist">${esc(gist)}</p>` : ""}</li>`;
}

// 의제의 타임라인 재료 — 핀(확인된 연결) 우선, 부족하면 자동 후보로 채운다.
// 콘솔(핀 입력)이 생기기 전에도 도구가 빈 껍데기가 되면 안 된다('26.9.8 판정:
// "내용도 없고 관련 기사 엮어놓은 것도 없다"). 자동 채움은 항상 그 사실을
// 표기한다 — 자동 연결 ≠ 확인된 연결 원칙은 라벨로 지킨다.
function agendaTimelineIssues(agenda, limit = 8) {
  const pinned = agenda.pinned_issue_ids || [];
  const fill = (agenda.candidate_issue_ids || []).slice(0, Math.max(0, limit - pinned.length));
  return { pinned: pinned.slice(0, limit), auto: fill };
}

function renderAgendaDetail(agenda) {
  const logs = agendaActiveLogs(agenda);
  const latestLog = logs.length ? logs[logs.length - 1] : null;
  const evidence = agenda.evidence || {};
  const cases = precedentsFor(agenda.id);
  const reviewed = agenda.bottleneck_reviewed_at ? ` <small>(검토일 ${reportDate(agenda.bottleneck_reviewed_at)})</small>` : "";
  const allLogs = agenda.log || [];
  return `<div class="agenda-detail">
    ${agenda.question ? `<p class="agenda-question">${esc(agenda.question)}</p>` : ""}
    <dl class="agenda-lines">
      ${agenda.bottleneck ? `<div><dt>현재 병목</dt><dd>${esc(agenda.bottleneck)}${reviewed}</dd></div>` : ""}
      ${agenda.latest_news ? `<div><dt>최신 관련 소식</dt><dd>${esc(agenda.latest_news)}${agenda.latest_news_issue_id ? ` <button type="button" class="text-action" data-issue-id="${esc(agenda.latest_news_issue_id)}" data-force-dialog="1">이슈 보기</button>` : ""}</dd></div>` : ""}
      <div><dt>최근 판단</dt><dd>${latestLog ? `${esc(latestLog.note)} <small>(${esc(dateLabel(latestLog.created_at))})</small>` : esc(STRINGS.agendaNoLog)}</dd></div>
      ${agenda.next_check ? `<div><dt>다음 확인</dt><dd>${esc(agenda.next_check)}</dd></div>` : ""}
      <div><dt>연결 근거 현황</dt><dd>이슈 ${evidence.issues || 0} · 확인 ${evidence.verified || 0} · 공식 출처 ${evidence.official_sources || 0}</dd></div>
    </dl>
    ${agenda.transfer_conditions ? `<details class="agenda-fold"><summary>적용 조건 — 해외·과거 사례를 가져올 때</summary><p>${esc(agenda.transfer_conditions)}</p></details>` : ""}
    ${agenda.pinned_issue_ids?.length ? `<div class="agenda-issues"><h4>의제 이슈 <small>확인된 연결 ${agenda.pinned_issue_ids.length}건</small></h4>
      <ul>${agenda.pinned_issue_ids.map(agendaIssueRow).join("")}</ul></div>` : ""}
    ${!agenda.pinned_issue_ids?.length && agenda.candidate_issue_ids?.length ? `<div class="agenda-issues"><h4>관련 이슈 <small>자동 연결 · 확인 전</small></h4>
      <ul>${agenda.candidate_issue_ids.slice(0, 6).map(agendaIssueRow).join("")}</ul></div>` : ""}
    ${agenda.candidate_issue_ids?.length ? `<details class="agenda-fold"><summary>관련 후보 전체 ${agenda.candidate_count}건 — 자동 연결, 확인 전</summary>
      <ul>${agenda.candidate_issue_ids.slice(0, 15).map(agendaIssueRow).join("")}</ul></details>` : ""}
    ${agenda.events?.length ? `<div class="agenda-events"><h4>향후 일정</h4>
      <ul>${agenda.events.map(ev => `<li>${esc(dateLabel(ev.date))} · ${esc(ev.label)}</li>`).join("")}</ul></div>` : ""}
    ${allLogs.length ? `<details class="agenda-fold"><summary>판단 이력 ${allLogs.length}건</summary>
      <ol class="agenda-log">${allLogs.map(log => `<li${log.disabled ? ' class="withdrawn"' : ""}>
        ${esc(dateLabel(log.created_at))} — ${esc(log.note)}
        ${log.evidence ? `<small>근거: 「${esc(log.evidence.issue_title)}」 (${esc(dateLabel(log.evidence.article_date))} 기준)</small>` : ""}
      </li>`).join("")}</ol></details>` : ""}
    ${cases.length ? `<div class="agenda-cases"><h4>연결 사례</h4>
      <ul>${cases.map(entry => `<li><button type="button" class="text-action" data-open-precedent="${esc(entry.id)}">${esc(entry.title)}</button>
        <small>${esc(entry.one_liner || "")}</small></li>`).join("")}</ul></div>` : ""}
    <details class="report-preview"><summary>${esc(STRINGS.previewHeading)}</summary>
      <pre class="report-preview-text">${esc(agendaReportText(agenda))}</pre>
      <button type="button" class="secondary-button" data-copy-agenda="${esc(agenda.id)}">대응 자료팩 복사</button>
    </details>
  </div>`;
}

function renderAgendaBlock() {
  const box = document.getElementById("agendaBlock");
  if (!box) return;
  const agendas = agendaList();
  if (!agendas.length) {
    box.innerHTML = `<p class="empty">${esc(STRINGS.agendaEmpty)}</p>`;
    return;
  }
  box.innerHTML = agendas.map(agenda => {
    const open = state.agendaId === agenda.id;
    const stats = `관련 이슈 ${(agenda.pinned_issue_ids || []).length + (agenda.candidate_count || 0)}`
      + ` · 판단 ${agendaActiveLogs(agenda).length} · 사례 ${precedentsFor(agenda.id).length}`;
    return `<article class="agenda-card${open ? " open" : ""}">
      <h3><button type="button" data-agenda-toggle="${esc(agenda.id)}" aria-expanded="${open}">${esc(agenda.title)}</button></h3>
      ${agenda.next_check ? `<p class="agenda-next"><strong>다음 확인</strong> ${esc(agenda.next_check)}</p>` : ""}
      <p class="agenda-stats">${esc(stats)}</p>
      ${open ? renderAgendaDetail(agenda) : ""}
    </article>`;
  }).join("");
}


// 대응 자료팩 — 관찰(현 상황·동향)→판단→대응의 3축을 명시한다. 문장은 원문
// 그대로(개조식 변환은 khnp-report 몫), 판단 기록이 없으면 없다고 쓴다 —
// 그럴듯한 판단을 지어 넣는 것보다 빈칸이 정직하다.
function agendaReportText(agenda) {
  const notes = footnoteBook();
  const byId = new Map(state.issues.map(issue => [issue.issue_id, issue]));
  const lines = [`□ 「${agenda.title} — 대응자료」 (${reportDate(state.meta?.latest_briefing_date || "")} 기준)`, ""];
  lines.push("1. 현 상황");
  if (agenda.question) lines.push(` ○ (문제) ${agenda.question}`);
  if (agenda.latest_news) lines.push(` ○ (확인된 것) ${agenda.latest_news}`);
  if (agenda.next_check) lines.push(` ○ (다음 확인) ${agenda.next_check}`);
  lines.push("", "2. 주요 쟁점");
  if (agenda.bottleneck) lines.push(` ○ (병목) ${agenda.bottleneck}`);
  if (agenda.transfer_conditions) lines.push(` ○ (적용 조건) ${agenda.transfer_conditions}`);
  // 핀이 없어도 동향 절이 비면 안 된다 — 자동 연결로 채우되 그 사실을 밝힌다.
  const picks = agendaTimelineIssues(agenda);
  const timelineRow = issue => {
    const gist = issueGist(issue);
    lines.push(` ○ ${reportDate(issue.last_seen)} ${issue.title}${notes.cite(issue.representative_article)}`);
    if (gist) lines.push(`  – ${gist}`);
  };
  const pinnedIssues = picks.pinned.map(id => byId.get(id)).filter(Boolean);
  const autoIssues = picks.auto.map(id => byId.get(id)).filter(Boolean);
  if (pinnedIssues.length || autoIssues.length || agenda.events?.length) {
    lines.push("", "3. 최근 동향");
    pinnedIssues.forEach(timelineRow);
    if (autoIssues.length) {
      lines.push(` ○ (자동 연결 · 확인 전 ${autoIssues.length}건)`);
      autoIssues.forEach(timelineRow);
    }
    (agenda.events || []).forEach(ev => lines.push(` ○ (예정) ${reportDate(ev.date)} ${ev.label}`));
  }
  lines.push("", "4. 현재 판단");
  const logs = agendaActiveLogs(agenda);
  if (logs.length) {
    logs.slice(-3).forEach(log => {
      lines.push(` ○ ${reportDate(log.created_at)} ${log.note}`);
      if (log.evidence) lines.push(`  – 근거: 「${log.evidence.issue_title}」 (${reportDate(log.evidence.article_date)})`);
    });
  } else {
    lines.push(" ○ (기록 없음)");
  }
  const cases = precedentsFor(agenda.id);
  if (cases.length) {
    lines.push("", "5. 과거 사례");
    cases.forEach(entry => {
      lines.push(` ○ ${entry.title}${entry.one_liner ? ` — ${entry.one_liner}` : ""}`);
      (entry.sections || []).forEach(section => {
        const head = String(section.h || "");
        if (head.includes("무엇이 다른가") || head.includes("어떻게 쓸 것인가")) {
          lines.push(`  – (${head.includes("다른가") ? "이번과의 차이" : "참고 범위"}) ${section.body || ""}`);
        }
      });
      if (entry.kind === "dossier" && entry.use_for) lines.push(`  – (용도) ${entry.use_for}`);
    });
  }
  lines.push("", "6. 대응 필요사항");
  if (agenda.next_check) lines.push(` ○ (추가 확인) ${agenda.next_check}`);
  if (cases.length) lines.push(` ○ (준비 자료) ${cases.map(entry => entry.title).join(" / ")}`);
  lines.push(" ○ (보고 필요 여부) □ (작성 필요)");
  lines.push("", "7. 시사점", " □ (작성 필요)");
  lines.push(...notes.lines());
  lines.push("", `*자료 : Nuclens ${location.origin}/?view=report&agenda=${agenda.id}`);
  return lines.join("\n");
}

async function copyAgendaPack(button, agendaId) {
  const agenda = agendaById(agendaId);
  if (!agenda) return;
  await copyToClipboard(button, agendaReportText(agenda), "대응 자료팩을 복사하지 못했습니다");
}

function openAgendaInReport(agendaId) {
  const dialog = document.getElementById("issueDialog");
  if (dialog?.open) dialog.close();
  state.agendaId = agendaId;
  if (state.view !== "report") switchView("report");
  else renderAgendaBlock();
  syncUrl();
  document.getElementById("agendaBlock")?.scrollIntoView({ block: "start", behavior: prefersReducedMotion() ? "auto" : "smooth" });
}

const PUB_KIND_LABELS = {
  publication: "간행물", report: "보고서", analysis: "분석", press: "보도자료",
  news_or_report: "소식·보고서", keei_insight: "정기간행물",
};

// 기관별 표지 스파인 클래스. 색은 잠금 팔레트의 차트 토큰만 재사용한다 —
// **장식이지 의미 체계가 아니다**(범례 없음). 기관을 외워 읽으라는 색이 아니라
// 서가에서 같은 기관 발간물이 한 무리로 보이게 하는 색이다.
const PUB_ORG_CLASS = {
  "IAEA": "org-iaea", "OECD-NEA": "org-nea", "OECD NEA": "org-nea",
  "KEEI": "org-keei", "EIA": "org-eia", "IEA": "org-iea",
};

// 표지 오브젝트 — 이미지 없는 발간물을 타이포그래피 표지로 세운다(CSS-only,
// WebGL·이미지 0). .pub-item 클래스는 렌더 스모크가 세므로 유지한다.
function pubRow(item) {
  const url = safeUrl(item.url);
  const pdfUrl = safeUrl(item.pdf_url || "");
  const kindLabel = PUB_KIND_LABELS[item.kind] || "";
  const tocIssue = item.toc && item.toc.issue_title ? item.toc.issue_title : "";
  // 한국어 제목이 있으면 그것이 표제다. 영문 원제는 아래에 작게 남겨
  // 원문을 찾을 때 대조할 수 있게 한다.
  const heading = item.title_kr || item.title;
  const original = item.title_kr && item.title_kr !== item.title ? item.title : "";
  const orgClass = PUB_ORG_CLASS[item.org] || "org-etc";
  const face = `
    <p class="cover-org">${esc(item.org_kr || item.org)}</p>
    <h3>${esc(heading)}</h3>
    ${item.gist ? `<p class="cover-gist">${esc(item.gist)}</p>` : ""}
    <p class="cover-foot">
      ${kindLabel ? `<span>${esc(kindLabel)}</span>` : ""}
      ${item.date ? `<span>${esc(dateLabel(item.date))}</span>` : ""}
      ${item.is_new ? `<span class="cover-new" aria-label="최근 14일 이내 발간"><i aria-hidden="true"></i>최근 발간</span>` : ""}
    </p>`;
  return `<article class="pub-item pub-cover ${orgClass}">
    ${url
      ? `<a class="cover-face" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${face}</a>`
      : `<div class="cover-face">${face}</div>`}
    ${original ? `<p class="pub-original" lang="en">${esc(original)}</p>` : ""}
    ${tocIssue ? `<p class="pub-toc">현안이슈: ${esc(tocIssue)}</p>` : ""}
    ${pdfUrl ? `<a class="source-link" href="${esc(pdfUrl)}" target="_blank" rel="noopener noreferrer">PDF 원문 <span aria-hidden="true">↗</span></a>` : ""}
  </article>`;
}

function renderPubs() {
  const listBox = document.getElementById("pubsList");
  const filterBox = document.getElementById("pubsFilters");
  if (!listBox || !filterBox) return;
  // 렌더러는 데이터를 신뢰하지 않는다. 배열 안에 null·문자열이 섞이면
  // item.org_kr 에서 TypeError 가 나고 탭이 통째로 멈춘다(실측). 빌드가
  // 걸러 주더라도 여기서 한 번 더 막는다 — 화면이 죽는 사고의 단골 경로다.
  const raw = (state.pubs && Array.isArray(state.pubs.items)) ? state.pubs.items : [];
  const items = raw
    .filter(item => item && typeof item === "object" && item.title && item.url)
    // date 가 숫자면 dateLabel 의 value.split 에서 죽는다 — 타입도 신뢰하지 않는다
    .map(item => (typeof item.date === "string" ? item : { ...item, date: String(item.date ?? "") }));
  if (!items.length) {
    filterBox.innerHTML = "";
    listBox.innerHTML = '<div class="empty-state"><strong>아직 수집된 발간물이 없습니다</strong><p>매일 새벽 IAEA·OECD NEA·IEA·EIA의 신규 발간물을 확인합니다.</p></div>';
    return;
  }
  const orgs = ["전체", ...new Set(items.map(item => item.org_kr || item.org).filter(Boolean))];
  if (!orgs.includes(state.pubsOrg)) state.pubsOrg = "전체";
  // 목록이 그대로면 버튼 DOM 을 다시 만들지 않는다. innerHTML 로 갈아끼우면
  // 방금 누른 버튼이 사라져 포커스가 <body> 로 날아가고, 키보드·스크린리더
  // 사용자는 필터를 고를 때마다 페이지 맨 위로 되돌아간다. 다른 필터 그룹은
  // 모두 setPressed 로 class/aria 만 갱신한다 — 같은 방식으로 맞춘다.
  const rendered = [...filterBox.querySelectorAll("button")].map(button => button.dataset.pubsOrg);
  if (rendered.join("\u0000") !== orgs.join("\u0000")) {
    filterBox.innerHTML = orgs.map(org =>
      `<button type="button" data-pubs-org="${esc(org)}">${esc(org)}</button>`
    ).join("");
  }
  // 기관명은 스크레이핑 데이터라 따옴표가 섞일 수 있다 — 셀렉터 문자열 대신 순회로 찾는다
  const activeButton = [...filterBox.querySelectorAll("button")]
    .find(button => button.dataset.pubsOrg === state.pubsOrg);
  setPressed(filterBox, activeButton);
  const visible = state.pubsOrg === "전체"
    ? items
    : items.filter(item => (item.org_kr || item.org) === state.pubsOrg);
  if (!visible.length) {
    listBox.innerHTML = '<div class="empty-state"><strong>이 기관의 발간물이 아직 없습니다</strong><p>다른 기관을 선택해 보세요.</p></div>';
    return;
  }
  // 정책·시장 자료를 먼저 세우고 연구 실무자용 기술문서는 접는다. 실측
  // 2026-08-05: off_topic 을 통과한 19건 중 12건이 전산유체역학 코드 검증·붕괴열
  // 시뮬레이션·흑연 조사 크리프 같은 기술문서였고, 그것이 서가 앞줄을 차지해
  // 정책 자료가 안 보였다. 지우지는 않는다 — 원자력 문서가 맞고, 찾는 사람이 있다.
  const technical = visible.filter(item => item.relevance === "technical");
  const primary = visible.filter(item => item.relevance !== "technical");
  const shelf = primary.length
    ? primary.map(pubRow).join("")
    : '<div class="empty-state"><strong>이 기관의 정책·시장 자료가 아직 없습니다</strong><p>아래 기술문서를 펼쳐 보세요.</p></div>';
  listBox.innerHTML = shelf + (technical.length
    ? `<details class="pub-technical">
         <summary>기술문서 ${technical.length}건 — 연구·설계 실무용</summary>
         <div class="pub-technical-shelf">${technical.map(pubRow).join("")}</div>
       </details>`
    : "");
}


function articleTimelineRow(article, briefingDate, currentStage = "이번 브리핑", shownDetail = "") {
  const url = safeUrl(article.url);
  // 근거 원문은 어느 브리핑에도 실린 적이 없다(briefing_date 가 비어 있다).
  // '이전 흐름'이라고 적으면 예전 브리핑에 나갔던 것처럼 읽힌다 — 자기 구역의
  // 제목이 이미 '추가 근거 원문'이라고 말하므로 여기서는 비운다.
  const stage = article.member_role === "evidence"
    ? ""
    : (article.briefing_date === briefingDate ? currentStage : "이전 흐름");
  // 원문 대신 읽는 기사 내용. 위 '기사 내용' 블록이 이미 보여 준 문장은 건너뛴다 —
  // 같은 문단을 한 화면에 두 번 두면 정보가 아니라 소음이다.
  const detail = String(article.detail || "").trim();
  const body = detail && detail !== shownDetail
    ? `<details class="timeline-detail"><summary>내용 보기</summary><p>${esc(detail)}</p></details>`
    : "";
  // 기준일보다 나중에 나온 기사는 상대 표기가 없어 relativeArticleDate 가 날짜로
  // 떨어진다 — 그러면 같은 날짜가 두 줄 연달아 선다. 근거 원문은 브리핑 이후에도
  // 계속 붙으므로 이 겹침이 줄줄이 보인다. 같으면 아랫줄을 비운다.
  const dateText = dateLabel(article.article_date);
  const relative = relativeArticleDate(article.article_date, briefingDate);
  return `<li>
    <div class="timeline-date"><span>${esc(dateText)}</span>${relative === dateText ? "" : `<small>${esc(relative)}</small>`}${stage ? `<em>${esc(stage)}</em>` : ""}</div>
    <div class="timeline-copy">
      ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(article.title_kr)}</a>` : `<span>${esc(article.title_kr)}</span>`}
      <small>${esc(sourceLabel(article))}${isOfficial(article) ? " · 1차 출처" : ""}${article.untranslated ? " · 번역 전" : ""}</small>
      ${article.line ? `<p class="timeline-line">${esc(article.line)}</p>` : ""}
      ${article.original_title ? `<small class="timeline-original">원제: ${esc(article.original_title)}</small>` : ""}
      ${body}
    </div>
  </li>`;
}

// 타임라인은 최신순이다. 같은 날짜 안에서만 1차 출처를 앞에 세운다 — 1차 출처를
// 통째로 위로 올리면 아래 '최근 5건'이 최근이 아니게 된다.
function byTimelineOrder(a, b) {
  return String(b.article_date).localeCompare(String(a.article_date))
    || Number(isOfficial(b)) - Number(isOfficial(a));
}

// V1 은 선정된 핵심 기사만 보여줬다. V2 는 장기 타임라인에 미선정 관련 보도까지
// 근거로 붙이면서 목록이 길어졌다 — 실측 2026-08-16 '테라파워 나트륨 SMR 공급망'
// 이슈는 선정 2건 + 근거 16건이 한 <ol> 에 18행으로 서서, 정작 브리핑에 나간 2건이
// 그 사이에 묻혔다.
//
// 정보를 버리지는 않는다. 목록을 '최근 것 몇 건 + 나머지 접기'로 편다. 대부분의
// 이슈는 애초에 이 한도에 걸리지 않아(250건 중 선정 5건 초과 1건) 아무것도 안 바뀐다.
const TIMELINE_HEAD = 5;

function timelineList(articles, options) {
  const row = article => articleTimelineRow(
    article, options.contextDate, options.stage, options.shownDetail);
  const head = articles.slice(0, TIMELINE_HEAD);
  const rest = articles.slice(TIMELINE_HEAD);
  return `<ol class="timeline dialog-timeline">${head.map(row).join("")}</ol>${rest.length
    ? `<details class="timeline-more"><summary>${esc(options.moreLabel)} ${rest.length}건 더 보기</summary>
        <ol class="timeline dialog-timeline">${rest.map(row).join("")}</ol>
      </details>`
    : ""}`;
}

function currentIssueById(issueId) {
  if (isAiIssueId(issueId)) return aiIssueById(issueId);
  if (isDlIssueId(issueId)) return dlIssueById(issueId);
  if (isSfIssueId(issueId)) return sfIssueById(issueId);
  const catalogIssue = state.issues.find(issue => issue.issue_id === issueId) || null;
  if (state.view !== "news") return catalogIssue;
  const briefingIssue = currentBriefing()?.issues.find(issue => issue.issue_id === issueId) || null;
  // 최신 브리핑과 탐색은 같은 현재 이슈를 가리킨다. 최신 날짜에서 브리핑 스냅샷을
  // 우선하면 검색으로 연 상세만 누적 1건, 탐색에서 연 상세는 누적 5건처럼 같은
  // issue_id가 진입 경로에 따라 달라진다. 과거 날짜만 당시 스냅샷을 보존한다.
  const latestDate = state.meta?.latest_briefing_date || state.briefings?.[0]?.date || "";
  if (state.briefingDate === latestDate) return catalogIssue || briefingIssue;
  return briefingIssue || catalogIssue;
}

function briefingIssuesForDisplay(briefing) {
  const issues = briefing?.issues || [];
  const latestDate = state.meta?.latest_briefing_date || state.briefings?.[0]?.date || "";
  if (briefing?.date !== latestDate) return issues;
  // 최신 카드의 타임라인 수와 배지는 상세가 쓰는 카탈로그와 같아야 한다.
  // 과거 브리핑은 그날의 스냅샷이므로 그대로 둔다.
  // 분류 정정 안내가 붙은 카드는 발송 당시 문장이 요점이라 카탈로그로 바꾸지 않는다.
  return issues.map(issue => (issue.classification_note ? issue :
    state.issues.find(candidate => candidate.issue_id === issue.issue_id) || issue)
  );
}

// 같은 주제·태그를 공유하는 다른 이슈. 상세를 막다른 길로 두지 않기 위한 출구다.
function relatedIssues(issue, limit = 3) {
  const topics = new Set(issue.topics || []);
  const tags = new Set(issue.tags || []);
  if (!topics.size && !tags.size) return [];
  // AI 이슈의 관련 이슈는 AI 카탈로그 안에서 찾는다 — 주제 키가 다른 체계다.
  const pool = isAiIssueId(issue.issue_id) ? aiIssues() : isDlIssueId(issue.issue_id) ? dlIssues()
    : isSfIssueId(issue.issue_id) ? sfIssues() : state.issues;
  return pool
    .filter(other => other.issue_id !== issue.issue_id)
    .map(other => {
      const topicHits = (other.topics || []).filter(topic => topics.has(topic)).length;
      const tagHits = (other.tags || []).filter(tag => tags.has(tag)).length;
      return { issue: other, score: topicHits * 2 + tagHits };
    })
    .filter(row => row.score > 0)
    .sort((a, b) => b.score - a.score || String(b.issue.last_seen).localeCompare(String(a.issue.last_seen)))
    .slice(0, limit)
    .map(row => row.issue);
}

// 사내 서식 표기 — '26.8.14. 꼴. 연도는 아포스트로피 두 자리, 월·일은 앞 0 을
// 떼고 마침표로 닫는다(khnp-report references/style-rules.md §2).
function reportDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
  if (!match) return "";
  return `'${match[1].slice(2)}.${Number(match[2])}.${Number(match[3])}.`;
}

// 출처 각주를 모으는 작은 누산기. 같은 기사가 여러 번 인용돼도 번호는 하나다.
function footnoteBook() {
  const rows = [];
  const index = new Map();
  return {
    // 반환값은 본문에 붙일 `[n]` — 붙일 게 없으면 빈 문자열이라 그냥 이어 쓴다.
    cite(article) {
      const url = safeUrl(article?.url);
      const title = String(article?.title_kr || article?.title || "").trim();
      if (!url && !title) return "";
      const key = url || title;
      if (!index.has(key)) {
        index.set(key, rows.length + 1);
        const parts = [sourceLabel(article), title ? `「${title}」` : "",
                       reportDate(article?.article_date), url];
        rows.push(`[${rows.length + 1}] ${parts.filter(Boolean).join(", ")}`);
      }
      return ` [${index.get(key)}]`;
    },
    lines() {
      return rows.length ? ["", "*출처 :", ...rows] : [];
    },
  };
}

// 보고 후보 이슈의 개조식 초안(report_draft.py 산출). 없으면 빈 문자열 —
// 호출부가 템플릿 복사로 물러난다.
function reportDraftFor(issueId) {
  return state.reportDrafts?.drafts?.[issueId]?.draft || "";
}

/* ── 같은 스토리의 다른 사건 ──────────────────────────────────────────────
   이슈 상세의 「주요 사건 타임라인」이 읽는 자리. 원장은 `thread_ledger.json`
   이고 화면 계약은 `data/threads.json` 이다 — 이슈는 `thread_id` 한 칸만 들고
   와서 그 파일을 찾아본다(`build_data.stamp_thread_ids`).

   **여기가 유일한 장기 흐름 계층이다.** 종전에 같은 자리를 노리던
   `chronicleDialogSection()` 은 생산자(`chronicles.json`)가 사라진 뒤로
   `state.chronicles` 가 어디에서도 채워지지 않아 항상 빈 문자열을 돌려주는
   죽은 코드였다(라이브 `/data/chronicles.json` 404). 두 계층을 나란히 두면
   어느 쪽이 정본인지 다음 사람이 알 수 없으므로 그쪽을 지우고 이 자리로 모았다.

   무엇을 하지 않는가
   ------------------
   **다른 사건의 기사를 이 이슈로 옮기지 않는다.** 사건(thread)과 근거(evidence)는
   다른 계층이다 — 8월 사건의 기사가 9월 이슈의 `related_articles` 로 섞이면
   그 이슈의 검증 수치가 거짓이 된다. 여기서 세우는 것은 **다른 사건으로 가는
   링크**뿐이고, 그 사건의 근거는 그 사건의 상세에 있다.

   **관계 문구를 새로 만들지 않는다.** 이음매의 말은 `thread_judge` 가 그 쌍을
   보고 고른 관계를 `thread_web.RELATION_LABELS` 가 옮긴 것뿐이다. 판정이 없는
   자리는 화살표만 남는다 — 빈칸을 '관련' 같은 말로 채우는 순간 화면이 없는
   근거를 주장한다. */

function threadForIssue(issue) {
  // 화면이 스스로 다시 재는 가시성 판정을 그대로 탄다. 판정 그래프가 반쪽인
  // 회차·배포가 멈춘 CDN 에서는 장기 스토리 화면과 **같이** 사라진다.
  if (!longTermVisible(state.threads)) return null;
  // 지난 브리핑에서 연 이슈는 그날의 모양(briefings.json)이라 스토리 주소 칸이 없다 —
  // 빌드는 그 칸을 이슈 목록(issues.json)에만 찍는다(build_data.stamp_thread_ids).
  // 그래서 날짜가 지나는 순간 같은 이슈의 타임라인이 사라졌다(실측 2026-10-10: 지난
  // 브리핑 이슈 440건, 「원안위, 한울 4호기 재가동 승인」이 10/8 화면에서 흐름을 잃음).
  // 같은 issue_id 의 목록 쪽 주소를 쓴다 — 흐름은 사건 계층이라 그날 모양과 무관하다.
  const listed = issue?.thread_id ? null
    : (state.issues || []).find(candidate => candidate.issue_id === issue?.issue_id);
  const threadId = resolveThreadId(issue?.thread_id || listed?.thread_id || "");
  if (!threadId) return null;
  return longTermThreads().find(thread => thread.thread_id === threadId) || null;
}

// 흐름 한 줄이 원래 어느 사건(들)이었나. `event_id` 는 **지금 열리는 주소**라
// 흡수된 사건은 흡수한 쪽의 id 를 달고 온다 — 그 값으로 "이번 사건"을 고르면
// 흡수된 옛 사건 행까지 현재로 칠해지거나(같은 라우트), 반대로 접힌 사본 쪽으로
// 들어온 이슈에서 현재 행이 사라진다. 신원은 `source_event_id(s)` 다
// (thread-web-v2). 칸이 없는 옛 계약에서만 라우트로 물러난다.
function threadStepSources(step) {
  const ids = [step.source_event_id, ...(step.source_event_ids || [])]
    .map(value => String(value || "")).filter(Boolean);
  return ids.length ? ids : [String(step.event_id || "")];
}

// 흐름을 **단계 행**으로 펼친다. 사건 하나가 여러 브리핑일에 걸쳐 있으면(이슈 판정
// 규칙상 진행 단계가 바뀐 후속도 같은 사건이다) 그 사건을 한 줄로 그릴 때 날짜는 첫
// 기사, 제목은 마지막 기사에서 와 어긋났다 — 2026-09-24 라이브에서 9/24 공론화가
// 7/30 자리에 7/30 날짜로 섰다. 이제 행 하나의 날짜와 제목은 **같은 기사**에서 오고,
// 행은 날짜 순서로 선다. `stages` 가 없는 사건(카탈로그 밖)은 예전처럼 한 줄이다.
//
// 이음매: 판정된 관계 라벨은 **그 사건의 마지막 단계 바로 다음이 다음 사건의 첫
// 단계일 때만** 붙인다. 날짜 순서로 섞이면 두 사건이 이웃하지 않을 수 있고, 그때
// 라벨을 달면 판정하지 않은 두 행 사이의 관계를 주장하게 된다.
//
// 날짜는 그 행 기사의 **보도일**이다(빌드가 `article_date` 로 싣는다) — 「이 사건의
// 근거」가 같은 기사를 보도일로 적으므로, 브리핑 첫 등장일을 쓰면 같은 기사가 두
// 목록에서 하루씩 어긋났다(2026-10-10 라이브: 단계 행 87%가 달랐다). 기사를 못 찾은
// 행만 브리핑 첫 등장일로 물러나고, 그 날짜에는 무슨 날짜인지 title 로 알린다.
function threadFlowRows(steps) {
  const rows = [];
  steps.forEach((step, stepIndex) => {
    const stages = (step.stages || []).filter(stage => stage && stage.date);
    const list = stages.length ? stages
      : [{ date: step.date, title: step.title, url: step.url, article_date: step.article_date }];
    list.forEach((stage, stageIndex) => rows.push({
      step, stepIndex, stageIndex, stageCount: list.length,
      date: String(stage.article_date || stage.date || ""),
      dateKind: stage.article_date ? "article" : "first_seen",
      title: String(stage.title || step.title || ""),
      url: safeUrl(stage.url),
    }));
  });
  // 흡수된 옛 사건은 단계 없이 한 줄로 오는데, 그 기사는 흡수한 사건의 단계에도
  // 있다 — 같은 날짜·같은 제목이 두 번 선다(실측 6260: 7/31 · 9/6). 단계 쪽을 남긴다.
  // 기사 자체는 그대로 보이므로 지워지는 기록은 없다.
  const staged = new Set(rows.filter(row => (row.step.stages || []).length)
    .map(row => `${row.date} ${row.title}`));
  const kept = rows.filter(row => (row.step.stages || []).length
    || !staged.has(`${row.date} ${row.title}`));
  rows.length = 0;
  rows.push(...kept);
  rows.sort((a, b) => a.date.localeCompare(b.date)
    || a.stepIndex - b.stepIndex || a.stageIndex - b.stageIndex);
  rows.forEach((row, index) => {
    const next = rows[index + 1];
    const endsStep = row.stageIndex === row.stageCount - 1;
    row.relationLabel = next && endsStep && next.stepIndex === row.stepIndex + 1 && next.stageIndex === 0
      ? String(row.step.relation_label || "") : "";
    row.isLast = !next;
  });
  return rows;
}

// 흐름 한 줄. **글을 누르면 그 행 기사의 원문**이 열린다 — 「이 사건의 근거」와
// 같은 동작이다. 예전에는 글이 다른 사건의 상세를 여는 버튼이었고, 지금 사건·흡수·
// 카탈로그 밖 행은 누를 수 없는 글자라 같은 모양의 행이 눌리기도 하고 안 눌리기도
// 했다(2026-10-10 라이브: 1,597행 중 기사로 가는 행 0, 누를 수 없는 행 513).
//
// 다른 사건의 상세로 가는 길은 **열 수 있는 다른 사건**에만, 그 사건의 마지막 행 끝에
// '사건 보기'로 남긴다. 지금 사건·흡수 행은 그 버튼이 없다 — 누르면 지금 이 화면이
// 다시 열릴 뿐이다. 행을 현재 행에 합치지는 않는다 — 흐름에서 그 사건이 언제
// 있었는지가 사라진다(2026-09-24 합의).
//
// 기사를 못 찾은 행(빌드가 url 을 못 붙인 행)은 예전 그대로다 — 다른 사건이면
// 상세 버튼, 아니면 글자.
// 인자를 구조분해로 받지 않는다 — web/tests 의 함수 추출기가 매개변수의 중괄호를
// 본문 시작으로 오해해서 블록을 반 토막 낸다(long_term_gate.mjs 와 같은 추출기).
function threadStepRow(row, currentId, isCurrentLatest) {
  const step = row.step;
  const inCurrent = threadStepSources(step).includes(currentId);
  const isCurrent = inCurrent && isCurrentLatest;
  const isAbsorbed = !inCurrent && step.event_id === currentId;
  const openable = !inCurrent && !isAbsorbed && threadEventOpenable(step);
  const rowState = inCurrent ? "is-current" : isAbsorbed ? "is-absorbed" : openable ? "" : "is-closed";
  const closedNote = rowState === "is-closed" ? ' title="이 사건은 현재 이슈 목록에 없습니다"' : "";
  let title;
  if (row.url) {
    title = `<a class="longterm-event is-article${rowState ? ` ${rowState}` : ""}" href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">${esc(row.title)}</a>`;
  } else if (inCurrent || isAbsorbed) {
    title = `<span class="longterm-event ${rowState}">${esc(row.title)}</span>`;
  } else if (!openable) {
    title = `<span class="longterm-event is-closed"${closedNote}>${esc(row.title)}</span>`;
  } else {
    title = `<button type="button" class="longterm-event" data-issue-id="${esc(step.event_id)}" data-force-dialog="1">${esc(row.title)}</button>`;
  }
  const openEvent = row.url && openable && row.stageIndex === row.stageCount - 1
    ? `<button type="button" class="longterm-open" data-issue-id="${esc(step.event_id)}" data-force-dialog="1">사건 보기</button>`
    : "";
  const dateTitle = row.dateKind === "article" ? ' title="보도일"'
    : step.date_kind === "first_seen" ? ' title="브리핑에 처음 오른 날"' : "";
  return `<li${isCurrent ? ' class="is-current"' : ""}>
    <div class="timeline-date"><span${dateTitle}>${esc(dateLabel(row.date))}</span></div>
    <div class="timeline-copy">
      ${title}${openEvent}
      ${isCurrent ? '<small>이번 사건</small>' : ""}
      ${isAbsorbed && row.stageIndex === 0 ? '<small class="longterm-absorbed">이 이슈에 합쳐진 사건</small>' : ""}
      ${row.isLast ? "" : `<p class="longterm-relation"><span aria-hidden="true">↓</span>${
        row.relationLabel ? ` ${esc(row.relationLabel)}` : ""}</p>`}
    </div>
  </li>`;
}

// '이번 사건' 표시는 현재 사건의 **가장 늦은 단계 행** 하나에만 단다 — 같은 사건의
// 앞 단계들도 버튼이 아니지만(지금 이 화면이다) '이번'이라 부르지는 않는다.
function threadDialogRows(steps, currentId) {
  const rows = threadFlowRows(steps);
  let latest = -1;
  rows.forEach((row, index) => {
    if (threadStepSources(row.step).includes(currentId)) latest = index;
  });
  return rows.map((row, index) => threadStepRow(row, currentId, index === latest)).join("");
}

function threadDialogSection(issue) {
  const thread = threadForIssue(issue);
  if (!thread) return "";
  // `flow` 는 시간순이고 `events` 는 최신순이다. 흐름은 처음부터 읽어야 흐름이라
  // 앞쪽을 쓰고, 계약이 바뀌어 비어 있으면 구역을 세우지 않는다.
  const steps = thread.flow || [];
  const currentId = String(issue.issue_id || "");
  const hasCurrent = steps.some(step => threadStepSources(step).includes(currentId));
  const others = steps.filter(step => !threadStepSources(step).includes(currentId)).length;
  // 이 이슈 하나뿐인 스토리는 보여 줄 흐름이 없다. 같은 목록을 두 번 두지 않는다.
  if (!others || (hasCurrent && steps.length < 2)) return "";
  // 이슈는 이 스토리를 가리키는데 흐름에 그 사건이 없다 — 사건을 나눈 직후처럼
  // 새 id 가 다음 흐름 판정(thread_judge) 전인 때다. 아무 행에나 '이번 사건'을
  // 붙이지 않고, 없다는 사실을 그대로 말한다.
  const missingNote = hasCurrent ? "" :
    '<p class="dialog-evidence-note longterm-missing">지금 보고 있는 사건은 아직 이 흐름에 자리 잡지 않았습니다 — 다음 흐름 판정 뒤에 들어갑니다.</p>';
  return `<section class="dialog-history dialog-thread" aria-labelledby="issueHistoryTitle">
      <div class="dialog-section-head"><h3 id="issueHistoryTitle">주요 사건 타임라인</h3><span>같은 흐름의 사건 ${steps.length}건 · ${esc(threadPeriodText(thread))}</span></div>
      ${missingNote}
      <ol class="timeline longterm-timeline longterm-flow">${threadDialogRows(steps, currentId)}</ol>
      <p class="dialog-evidence-note">서로 다른 사건이 시간에 따라 이어진 흐름입니다. 제목을 누르면 그 기사 원문이 열리고, 날짜는 보도일입니다. 각 사건의 근거 기사는 그 사건의 상세에 있습니다.</p>
    </section>`;
}

// 초안 뒤에 붙는 출처 목록 — 초안 본문은 LLM 산출이라 각주 번호가 없으므로,
// 근거가 된 카드 기사들을 결정적으로 나열한다(footnoteBook 형식 재사용).
function draftSourceLines(issue) {
  const notes = footnoteBook();
  (issue.related_articles || [])
    .filter(article => article.member_role !== "evidence")
    .slice(0, 6)
    .forEach(article => notes.cite(article));
  return notes.lines();
}

// 보고서용 복사 — 위계는 □ → ○ → – 로 옮긴다(사내 서식).
//
// 보고 후보(report_pick) 이슈는 개조식 초안이 있으면 초안을 내보낸다 — 카드
// 필드 나열은 "결국 기사 정리"라는 판정('26.9.7)을 받았다. 초안은 AI 산출이므로
// 머리에 그 사실을 밝힌다.
//
// 초안이 없는 이슈는 템플릿 그대로 — **문장은 원문 그대로** 둔다: 개조식 체언
// 종결로 바꾸는 것은 사람이나 khnp-report 스킬이 할 일이고, 여기서 어미를
// 기계적으로 자르면 근거 없는 문장이 된다. AI 가 쓴 문장에는 라벨을 남긴다.
function issueReportText(issue) {
  // 스토리 소속이면 경과 한 줄을 재료로 붙인다 — 보고서의 '경과' 칸이 이 이슈
  // 하나가 아니라 **그 앞의 사건들**까지 물고 들어가게 하는 최소 연결.
  //
  // 종전에는 `chronicle_narrative` 의 AI 문단을 붙였는데, 그 생산자가 사라진
  // 뒤로 늘 빈 줄이었다. 여기서는 지어내지 않고 원장이 아는 사실만 적는다 —
  // 언제부터 몇 건이 이어졌는가. 없는 해석에 AI 라벨을 달아 내보내지 않는다.
  const thread = threadForIssue(issue);
  const threadLines = thread
    ? ["", ` ○ (경과) ${dateLabel(thread.first_seen)}부터 이어진 사건 ${(thread.events || []).length}건`
       + ` — 「${thread.title || ""}」`]
    : [];
  const draft = reportDraftFor(issue.issue_id);
  if (draft) {
    return [`□ ${issue.title || ""}`, "", draft, ...threadLines,
            ...draftSourceLines(issue), "", STRINGS.draftAiNote].join("\n");
  }
  const notes = footnoteBook();
  const representative = issue.representative_article || {};
  const verState = verificationState(issue);
  const lines = [`□ ${issue.title || ""}${notes.cite(representative)}`];
  const add = (label, text) => { if (text) lines.push(` ○ (${label}) ${text}`); };
  add("사실", issue.summary);
  // (변화)가 (사실)을 그대로 품고 있으면 생략 — "옛 문장 → 새 문장" 이어붙이기가
  // 요약과 중복돼 보고서 재료에서 같은 말을 두 번 하게 된다(실측 '26.9.7).
  const change = issueChangeText(issue);
  if (change && !normalizedIncludes(change, issue.summary)) add("변화", change);
  add("왜 중요·AI", issue.why_important);
  add("시사점·AI", issue.implication);
  add("남은 확인", issue.open_question);
  add("검증", `${(VERIFICATION_VIEW[verState.status] || VERIFICATION_VIEW.unverified).label} — ${issueEvidenceText(issue)}`);
  return [...lines, ...threadLines, ...notes.lines()].join("\n");
}

// 공백·문장부호 차이를 무시한 포함 판정 — 중복 줄 제거 전용.
function normalizedIncludes(haystack, needle) {
  const norm = text => String(text || "").replace(/[\s.,'"“”‘’·]/g, "");
  const target = norm(needle);
  return Boolean(target) && norm(haystack).includes(target);
}

// 복사 전에 내용을 화면에서 읽게 한다 — "복사 말고 실제로도 어떤 내용인지 볼 수
// 있게"('26.9.7 사용자 요청). 미리보기와 복사는 같은 함수(issueReportText)를
// 쓴다 — 형식을 두 벌 지으면 금방 갈라진다(savedIssuesPack 주석과 같은 계약).
function draftPreviewBlock(issue, { withCopy = false } = {}) {
  const draft = reportDraftFor(issue.issue_id);
  return `<details class="report-preview"${draft ? " open" : ""}>
    <summary>${esc(draft ? STRINGS.draftHeading : STRINGS.previewHeading)}</summary>
    <pre class="report-preview-text">${esc(issueReportText(issue))}</pre>
    ${withCopy ? `<button type="button" class="secondary-button" data-copy-issue="${esc(issue.issue_id)}">보고서용 복사</button>` : ""}
  </details>`;
}

// 주간보고 골격 — THIS WEEK 코너 순서(①이번 주 ②국가별 ③발간물 ④예정)가 그대로
// 사내 주간보고의 목차다. 코너를 그 순서로 옮기고 각주만 붙인다.
//
// 시사점은 넣지 않는다. 3층 톤 분리(TODAY=사실 / THIS WEEK=변화·맥락 /
// 보고서=한수원 관점 시사점)에서 시사점은 사람이 쓰는 층이다 — 빈 칸으로 두고
// 자리만 표시한다.
function weeklyReportOutline() {
  const week = state.trend?.this_week;
  if (!week) return "";
  const notes = footnoteBook();
  const byId = new Map(state.issues.map(issue => [issue.issue_id, issue]));
  const cite = issueId => notes.cite(byId.get(issueId)?.representative_article);
  const lines = [
    `□ 「원자력 정책·산업 주간 동향」 (${reportDate(week.week_start)}~${reportDate(week.week_end)})`,
    "",
  ];

  if (week.top?.length) {
    lines.push("1. 이번 주 핵심");
    week.top.forEach(row => {
      lines.push(` □ ${row.title}${cite(row.issue_id)}`);
      if (row.summary) lines.push(`  ○ ${row.summary}`);
      lines.push(`  – 이번 주 ${row.week_article_count || 0}건`
        + `${row.publisher_count ? ` · 매체 ${row.publisher_count}곳` : ""}`
        + `${row.is_continuing ? " · 기존 이슈 후속" : " · 신규"}`);
    });
    lines.push("");
  }
  if (week.countries?.length) {
    lines.push("2. 국가별 동향");
    week.countries.forEach(row => {
      lines.push(` □ [${COUNTRY_LABELS[row.country] || row.country}] ${row.title}${cite(row.issue_id)}`);
    });
    lines.push("");
  }
  if (week.publications?.length) {
    lines.push("3. 발간물");
    week.publications.forEach(row => {
      const title = row.title_kr || row.title || "";
      // 발간물 제목은 발행일을 제목 안에 달고 오는 일이 잦다(KEEI 격주간 등).
      // 그 위에 또 붙이면 "인사이트(2026.08.14.) ('26.8.14.)" 가 된다.
      const when = /\d{4}[.\-/]\s?\d{1,2}/.test(title) ? "" : reportDate(row.date);
      lines.push(` □ ${row.org_kr || ""} ${title}${when ? ` (${when})` : ""}`);
      const url = safeUrl(row.url);
      if (url) lines.push(`  – ${url}`);
    });
    lines.push("");
  }
  if (week.upcoming?.length) {
    lines.push("4. 향후 일정");
    week.upcoming.forEach(row => {
      lines.push(` □ ${reportDate(row.date)}${row.type === "deadline" ? "(기한)" : ""} ${row.title}`);
    });
    lines.push("");
  }
  // 시사점 최종 문장은 사람 몫(3층 톤 분리)이되, 빈칸만 주지 않는다 — 주간
  // LLM 합성(policy_shifts.so_what·watchpoints)이 이미 있는데 복사본에 안 실려
  // "골격이 쓸 게 없다"는 판정('26.9.7)을 받았다. AI 초안으로 표시해 넘긴다.
  const weekly = weeklyReportFor(week.week_end) || {};
  const soWhats = (weekly.policy_shifts || [])
    .map(row => String(row?.so_what || "").trim()).filter(Boolean);
  const watchpoints = (weekly.watchpoints || [])
    .map(text => String(text || "").trim()).filter(Boolean).slice(0, 3);
  lines.push("5. 시사점");
  if (soWhats.length) {
    soWhats.forEach(text => lines.push(` □ (AI 초안) ${text}`));
    watchpoints.forEach(text => lines.push(` □ (확인 필요·AI) ${text}`));
    lines.push(" □ (작성 필요) 최종 시사점은 위 초안 검토 후 직접 작성");
  } else {
    lines.push(" □ (작성 필요)");
  }
  lines.push("");
  lines.push(...notes.lines());
  lines.push("", `*자료 : Nuclens ${location.origin} (${reportDate(week.week_end)} 기준)`);
  return lines.join("\n");
}

async function copyWeeklyOutline(button) {
  const text = weeklyReportOutline();
  if (!text) { showToast("이번 주 코너가 없습니다"); return; }
  await copyToClipboard(button, text, "주간보고 골격을 복사하지 못했습니다");
}

// 동향분석 보고서 초안을 쓸 때 필요한 재료를 한 번에 옮긴다. '보고서용 복사'가
// 카드 한 장짜리 요약이라면 이건 타임라인·출처·수치까지 담은 원재료다.
// AI 해석은 넣지 않는다 — 초안은 사람이 쓰고, 근거만 가져간다.
const NUMBER_RE = /\d/;

function issueMaterialPack(issue) {
  const lines = [`# ${issue.title || ""}`, ""];
  const meta = [
    issue.region ? `지역: ${issue.region}` : "",
    issue.first_seen ? `최초 확인: ${dateLabel(issue.first_seen)}` : "",
    issue.last_seen ? `최근 확인: ${dateLabel(issue.last_seen)}` : "",
    `근거 기사: ${issue.article_count || 0}건`,
  ].filter(Boolean);
  lines.push(meta.join(" · "), "");

  if (issue.summary) lines.push("## 한 줄 결론", issue.summary, "");
  if (issueChangeText(issue)) lines.push("## 이번에 달라진 점", issueChangeText(issue), "");

  const state = verificationState(issue);
  lines.push("## 검증 상태",
    `${(VERIFICATION_VIEW[state.status] || VERIFICATION_VIEW.unverified).label} — ${issueEvidenceText(issue)}`, "");

  const articles = [...(issue.related_articles || [])].sort((a, b) =>
    String(a.article_date).localeCompare(String(b.article_date)));
  if (articles.length) {
    lines.push("## 사건 타임라인");
    articles.forEach(article => {
      const marks = [sourceLabel(article), isOfficial(article) ? "1차 출처" : ""].filter(Boolean).join(" · ");
      lines.push(`- ${dateLabel(article.article_date)} · ${article.title_kr || ""} (${marks})`);
      const url = safeUrl(article.url);
      if (url) lines.push(`  ${url}`);
    });
    lines.push("");
  }

  // 수치가 든 문장만 따로 모은다 — 보고서에서 가장 먼저 필요한 재료다
  const figures = [];
  articles.forEach(article => {
    String(article.summary || "").split(/(?<=[.!?])\s+/).forEach(sentence => {
      const text = sentence.trim();
      if (text && NUMBER_RE.test(text) && !figures.includes(text)) figures.push(text);
    });
  });
  if (figures.length) {
    lines.push("## 수치·일정", ...figures.slice(0, 12).map(text => `- ${text}`), "");
  }

  const refs = (issue.keei_refs || []).filter(ref => ref && ref.url);
  if (refs.length) {
    lines.push("## 관련 발간물");
    refs.forEach(ref => {
      lines.push(`- ${ref.org_kr || ""} ${ref.title || ""}${ref.item ? ` — ${ref.item}` : ""}`);
      const url = safeUrl(ref.url);
      if (url) lines.push(`  ${url}`);  // 거부된 URL 이면 공백뿐인 줄이 남는다
    });
    lines.push("");
  }
  lines.push(`출처: Nuclens ${issueLink(issue.issue_id)}`);
  return lines.join("\n");
}

async function copyToClipboard(button, text, failMessage) {
  try {
    await navigator.clipboard.writeText(text);
    const original = button.textContent;
    button.textContent = "복사됨";
    window.setTimeout(() => { button.textContent = original; }, 1600);
  } catch {
    showToast(failMessage);
  }
}

async function copyIssueReport(button, issueId) {
  const issue = currentIssueById(issueId);
  if (!issue) return;
  await copyToClipboard(button, issueReportText(issue), "보고서용 텍스트를 복사하지 못했습니다");
}

async function copyIssuePack(button, issueId) {
  const issue = currentIssueById(issueId);
  if (!issue) return;
  await copyToClipboard(button, issueMaterialPack(issue), "자료 팩을 복사하지 못했습니다");
}

// 저장한 이슈를 **한 장으로** 묶는다.
//
// 브리핑은 이슈 하나로 끝나지 않는다 — 시나리오 D(정책 브리핑)를 실제로 해보니
// 계속운전 하나를 좇는데 관련 이슈가 3건이었고, 팩은 하나씩만 나와서 세 번
// 복사해 손으로 붙여야 했다. 붙이는 동안 순서·중복·출처가 흐트러진다.
//
// 조립만 한다 — 각 이슈의 본문은 issueMaterialPack 그대로다. 여기서 형식을
// 새로 지으면 단건 팩과 두 벌이 되고 금방 갈라진다.
function savedIssuesPack() {
  const issues = savedLiveIssues()
    .sort((a, b) => String(b.last_seen).localeCompare(String(a.last_seen)));
  if (!issues.length) return "";
  const today = state.meta?.latest_briefing_date || "";
  const head = [
    `# 저장한 이슈 ${issues.length}건`,
    "",
    `기준일: ${today ? dateLabel(today) : "-"} · 출처: Nuclens ${location.origin}`,
    "",
    "## 목차",
    ...issues.map((issue, index) =>
      `${String(index + 1).padStart(2, "0")}. ${issue.title || ""}`),
    "",
  ];
  const body = issues.map(issueMaterialPack).join("\n\n---\n\n");
  return `${head.join("\n")}\n${body}\n`;
}

async function copySavedPack(button) {
  const text = savedIssuesPack();
  if (!text) { showToast("저장한 이슈가 없습니다"); return; }
  await copyToClipboard(button, text, "자료 팩을 복사하지 못했습니다");
}

// '해석과 한계' 문장은 지웠다. 검증 상태를 산문으로 되풀이할 뿐이라 바로 위
// 배지("단일 출처"·"공식 확인")와 같은 말이었고, 뒤에 붙던 "확정된 사실로 읽지
// 마세요" 같은 훈수는 화면이 할 말이 아니다. 배지가 상태를 말하고, 근거 목록이
// 출처를 보여준다 — 그 사이에 설명문이 낄 자리는 없다.
//
// '변화' 블록도 같은 이유로 뺐다(2026-08-08). 카드가 '달라진 것' 을 이미 세우고
// 있어서 같은 문장이 30cm 떨어져 두 번 섰다. 패널이 담당하는 것은 근거·검증·출처다.

function renderEvidenceRail() {
  const rail = document.getElementById("evidenceRail");
  if (!rail) return;
  const issue = state.railIssueId ? currentIssueById(state.railIssueId) : null;
  if (!issue) { rail.hidden = true; rail.innerHTML = ""; return; }
  const model = issueDetailModel(issue, state.briefingDate);
  const sourceArticle = model.source.article;
  const selectionReasons = (issue.selection_reasons || [])
    .filter(reason => String(reason || "").trim())
    .map(reason => `<span class="topic-chip">${esc(reason)}</span>`).join("");
  const sourceUrl = sourceArticle ? safeUrl(sourceArticle.url) : "";
  // 블록이 조건부라 번호를 하드코딩하면 01 다음에 03 이 온다. 남은 것만 세어
  // 붙인다. 주의: no() 는 정의 시점에 소비되므로 const 정의 순서 = 화면 순서다.
  // 화면에 먼저 서는 블록을 나중에 정의하면 번호가 역전된다(실측 1회).
  let railNo = 0;
  const no = () => String(++railNo).padStart(2, "0");
  // 요지(= 상세의 '한 줄 결론', issue.summary). 실측 313건에서 why·impact·
  // openQuestion 셋 다 없는 이슈가 36% — 그런 날 레일은 제목·배지·출처 반복만
  // 남아 껍데기였다(사용자 지적 "상세 옆이 너무 짧다"). summary 는 사실상
  // 결측 0 이라 이 블록이 바닥을 받친다. 라벨은 상세와 같은 것을 쓴다(한 필드
  // 한 이름). AI 배지는 달지 않는다 — 카드·상세도 summary 엔 안 단다.
  const summaryBlock = issue.summary
    ? `<section class="rail-block">
        <p class="rail-no">${no()} / 한 줄 결론</p>
        <p class="rail-summary">${esc(issue.summary)}</p>
      </section>`
    : "";
  const readingBlock = model.why || model.impact || model.openQuestion
    ? `<section class="rail-block">
        <p class="rail-no">${no()} / 읽을 때</p>
        ${model.why ? `<p class="rail-impact"><strong>${esc(model.why.label)} <span class="ai-badge">AI</span></strong>${esc(model.why.text)}</p>` : ""}
        ${model.impact ? `<p class="rail-impact"><strong>${esc(model.impact.label)} <span class="ai-badge">AI</span></strong>${esc(model.impact.text)}</p>` : ""}
        ${model.openQuestion ? `<p class="rail-open"><strong>아직 확정되지 않은 것</strong>${esc(model.openQuestion)}</p>` : ""}
      </section>`
    : "";
  // 단일 기사 이슈(전수 62%)는 그 기사 제목이 이슈 제목과 같아, 목록이 위
  // h2 를 세 번째로 반복하는 자리였다. 그때는 제목 행을 접고 출처만 세운다.
  const soleArticle = model.articles.length === 1 ? model.articles[0] : null;
  const soleDuplicatesTitle = !!soleArticle
    && String(soleArticle.title_kr || "").replace(/\s+/g, "") === String(issue.title || "").replace(/\s+/g, "");
  rail.hidden = false;
  rail.innerHTML = `
    <div class="rail-head">
      <p class="rail-kicker">${esc(model.source.label)}${model.media ? ` · ${esc(model.media.label)}` : ""}</p>
      <h2>${esc(issue.title)}</h2>
      <p class="rail-badges">${verificationBadge(issue, { always: true })}${reportPickBadge(issue)}<span>${esc(model.evidenceText)}</span></p>
      ${selectionReasons ? `<div class="topic-row rail-reasons">${selectionReasons}</div>` : ""}
    </div>
    <div class="rail-body">
      ${summaryBlock}
      ${readingBlock}
      <section class="rail-block">
        <p class="rail-no">${no()} / 핵심 근거</p>
        ${soleDuplicatesTitle
          ? `<p class="rail-sole-source">${(() => {
              const url = safeUrl(soleArticle.url);
              const label = `${esc(sourceLabel(soleArticle))}${isOfficial(soleArticle) ? " · 1차 출처" : ""}`;
              return url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${label} — 원문 열기 ↗</a>` : label;
            })()}</p>`
          : `<ol class="rail-sources">${model.articles.slice(0, 4).map(article => {
              const url = safeUrl(article.url);
              return `<li>
                ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(article.title_kr)}</a>`
                      : `<span>${esc(article.title_kr)}</span>`}
                <small>${esc(sourceLabel(article))}${isOfficial(article) ? " · 1차 출처" : ""}</small>
              </li>`;
            }).join("")}</ol>`}
        ${sourceUrl && model.source.official ? `<p class="rail-primary"><a href="${esc(sourceUrl)}" target="_blank" rel="noopener noreferrer">공식 문서 열기 ↗</a></p>` : ""}
      </section>
      <div class="rail-actions">
        <button type="button" data-issue-id="${esc(issue.issue_id)}" data-force-dialog="1">전체 상세</button>
        <button type="button" data-save-issue="${esc(issue.issue_id)}">${state.savedIds.has(issue.issue_id) ? "저장됨" : "저장"}</button>
      </div>
    </div>`;
}

// 앱 안에서 연 옛 주소. 정적 `/issue/<id>/` 는 빌드가 만든 리다이렉트 페이지가
// 살리지만, `?issue=` 딥링크와 저장 목록에서 여는 길은 앱이 직접 풀어야 한다 —
// 종전에는 조용히 아무 일도 일어나지 않았다.
function reopenViaAlias(issueId, updateUrl) {
  loadIssueAliases().then(aliases => {
    const target = resolveAlias(issueId, aliases);
    // 사슬 끝이 지금 카탈로그에 있을 때만 연다. 없으면 종전처럼 조용히 만다 —
    // 없는 이슈를 억지로 열면 빈 다이얼로그가 뜬다.
    if (!target || target === issueId || !currentIssueById(target)) return;
    showToast("이 사건은 다른 이슈로 합쳐졌습니다. 현재 이슈를 엽니다.");
    openIssueDialog(target, updateUrl);
  }).catch(() => { /* 복구 실패가 화면을 죽이면 안 된다 */ });
}

function changeLogSection(issue) {
  const entries = changeLog(issue);
  if (!entries.length) return "";
  const moves = entries.filter(entry => entry.kind === "material").length;
  // 0건짜리 칸은 세지 않는다 — '후속 0건' 은 정보가 아니라 빈 자리의 이름이다.
  const note = [moves ? `단계 이동 ${moves}건` : "",
                entries.length - moves ? `후속 ${entries.length - moves}건` : ""]
    .filter(Boolean).join(" · ");
  return `<section class="dialog-changelog" aria-labelledby="issueChangeLogTitle">
    <div class="dialog-section-head"><h3 id="issueChangeLogTitle">변화 이력</h3><span>${esc(note)}</span></div>
    <ol class="change-log">${entries.map(entry => `<li class="t-${esc(entry.kind)}">
      <div class="change-log-head">
        <span class="change-log-kind">${esc(CHANGE_LOG_LABELS[entry.kind])}</span>
        <span class="change-log-span">${esc(changeLogSpan(entry))}</span>
      </div>
      <p class="change-log-before">${esc(entry.prior_title)}</p>
      <p class="change-log-after">${esc(entry.title)}</p>
    </li>`).join("")}</ol>
  </section>`;
}

function openIssueDialog(issueId, updateUrl = true) {
  const issue = currentIssueById(issueId);
  if (!issue) { reopenViaAlias(issueId, updateUrl); return; }
  recordRecentIssue(issueId);
  const dialog = document.getElementById("issueDialog");
  const topics = (issue.topics || []).map(topic => `<span class="topic-chip">${esc(TOPIC_LABELS[topic] || topic)}</span>`).join("");
  const selectionReasons = (issue.selection_reasons || [])
    .filter(reason => String(reason || "").trim())
    .map(reason => `<span class="topic-chip">${esc(reason)}</span>`).join("");
  const isAi = isAiIssueId(issue.issue_id);
  const isDl = isDlIssueId(issue.issue_id);
  const isSf = isSfIssueId(issue.issue_id);
  // 별도 레인(해외 AI·공론화·안전)은 브리핑 선정이 아니라 회차 대표로 읽는다.
  const isLane = isAi || isDl || isSf;
  const contextDate = isAi
    ? (state.view === "ai" && (issue.rounds || []).includes(state.aiDate) ? state.aiDate : issue.last_seen)
    : isDl
      ? (state.view === "deliberation" && (issue.rounds || []).includes(state.dlDate) ? state.dlDate : issue.last_seen)
      : isSf
        ? (state.view === "safety" && (issue.rounds || []).includes(state.sfDate) ? state.sfDate : issue.last_seen)
        : (state.view === "news" ? state.briefingDate : issue.last_seen);
  const stageLabel = isLane ? "이 회차" : (state.view === "news" ? "이번 브리핑" : "최근 브리핑");
  // member_role 이 두 종류를 가른다: card 는 실제로 브리핑에 나간 기사,
  // evidence 는 뒤에 매칭으로 붙은 미선정 보도다(build_data.py 가 그렇게 싣고,
  // test_global_issue_catalog_contains_each_delivered_article_once 가 잠근다).
  const allArticles = issue.related_articles || [];
  const cardArticles = allArticles
    .filter(article => (article.member_role || "card") !== "evidence").sort(byTimelineOrder);
  const evidenceArticles = allArticles
    .filter(article => article.member_role === "evidence").sort(byTimelineOrder);
  const related = relatedIssues(issue);
  // 원문(대개 영문)에 들어가지 않고도 읽히도록 만든 기사 요지. 2026-08-07 이전
  // 아카이브에는 없으므로 빈 값이 정상이고, 그때는 이 블록이 통째로 빠진다.
  const issueDetail = String(issue.detail || "").trim();
  document.getElementById("issueDialogContent").innerHTML = `
    <h2 id="issueDialogTitle" tabindex="-1">${esc(issue.title)}</h2>
    ${isSf ? `<p class="sf-dialog-marks">${sfMarks(issue)}</p>` : ""}
    <div class="dialog-meta"><span>${esc(issueStatusText(issue, state.view !== "news"))}</span><span>${dateLabel(issue.first_seen)} 시작</span><span>${
      evidenceArticles.length
        ? `${isLane ? "회차 대표" : "선정"} ${cardArticles.length}건 · 추가 근거 ${evidenceArticles.length}건`
        : `누적 ${issue.article_count}건`}</span></div>
    ${classificationNote(issue)}
    ${splitLineageNote(issue)}
    ${isSf ? sfDialogStory(issue) + sfDialogFacts(issue) : ""}
    <section class="dialog-update" aria-labelledby="issueUpdateTitle">
      <h3 id="issueUpdateTitle">${isSf ? "근거 상태" : "한 줄 결론"}</h3>
      ${isSf ? "" : issue.summary ? `<p>${esc(issue.summary)}</p>` : '<p class="empty">요약이 없습니다.</p>'}
      ${issueDetail ? `<div class="dialog-detail"><strong>${issue.detail_source ? "관련 기사 내용" : "기사 내용"}</strong>${issue.detail_source ? `<small>이 이슈의 다른 기사 「${esc(issue.detail_source)}」에서</small>` : ""}<p>${esc(issueDetail)}</p></div>` : ""}
      ${issueChangeText(issue) ? `<p class="dialog-change"><strong>이번에 달라진 점</strong>${esc(issueChangeText(issue))}</p>` : ""}
      <p class="dialog-verification">${verificationBadge(issue, { always: true })}${reportPickBadge(issue)}<span>${esc(issueEvidenceText(issue))}</span></p>
      ${isAi ? aiDialogFacts(issue) : isDl ? dlDialogFacts(issue) : ""}
      ${issue.why_important ? `<p class="dialog-meaning"><strong>왜 중요한가 <span class="ai-badge">AI</span></strong>${esc(issue.why_important)}</p>` : ""}
      ${issue.implication ? `<p class="dialog-meaning"><strong>시사점 <span class="ai-badge">AI</span></strong>${esc(issue.implication)}</p>` : ""}
      ${issue.open_question ? `<p class="dialog-open"><strong>아직 확정되지 않은 것</strong>${esc(issue.open_question)}</p>` : ""}
      ${selectionReasons ? `<div class="topic-row dialog-reasons" aria-label="선정 사유">${selectionReasons}</div>` : ""}
      ${topics ? `<div class="topic-row">${topics}</div>` : ""}
      ${(() => {
        // 이슈→의제 역링크 — 핀(사람이 확인한 연결)은 ●, 자동 후보는 ○·흐리게.
        // 자동 연결 ≠ 확인된 연결이라는 구분이 이 칩의 존재 이유다.
        const links = agendaLinksForIssue(issue.issue_id);
        if (!links.pinned.length && !links.candidates.length) return "";
        return `<div class="topic-row agenda-links" aria-label="관련 의제">
          ${links.pinned.map(agenda => `<button type="button" class="agenda-chip" data-open-agenda="${esc(agenda.id)}">● ${esc(agenda.title)}</button>`).join("")}
          ${links.candidates.map(agenda => `<button type="button" class="agenda-chip auto" data-open-agenda="${esc(agenda.id)}">○ ${esc(agenda.title)} · 자동</button>`).join("")}
        </div>`;
      })()}
      <div class="dialog-actions"><button type="button" data-copy-issue="${esc(issue.issue_id)}">보고서용 복사</button><button type="button" data-pack-issue="${esc(issue.issue_id)}">자료 팩 복사</button><button type="button" data-save-issue="${esc(issue.issue_id)}">${state.savedIds.has(issue.issue_id) ? "저장됨" : "저장"}</button><button type="button" data-share-issue="${esc(issue.issue_id)}">공유</button></div>
      ${draftPreviewBlock(issue)}
    </section>
    ${keeiDialogSection(issue)}
    ${threadDialogSection(issue)}
    <section class="dialog-history dialog-basis" aria-labelledby="issueBasisTitle">
      <div class="dialog-section-head"><h3 id="issueBasisTitle">이 사건의 근거</h3><span>${isLane ? `회차마다 근거가 가장 강한 기사 ${cardArticles.length}건` : `브리핑에 선정된 ${cardArticles.length}건`}</span></div>
      ${cardArticles.length
        ? timelineList(cardArticles, {
            contextDate,
            stage: stageLabel,
            shownDetail: issueDetail,
            moreLabel: "이전 사건",
          })
        : '<p class="empty">선정된 사건이 없습니다.</p>'}
    </section>
    ${evidenceArticles.length ? `<details class="dialog-evidence">
      <summary>추가 근거 원문 ${isSf && issue.evidence_article_count > evidenceArticles.length ? `${issue.evidence_article_count}건 중 최근 ${evidenceArticles.length}건` : `${evidenceArticles.length}건`}</summary>
      <p class="dialog-evidence-note">${isLane ? "같은 사건을 다룬 다른 매체·후속 보도입니다. 검증에는 함께 셉니다." : "브리핑에 선정되지는 않았지만 같은 사건을 다룬 보도입니다. 검증에는 함께 셉니다."}</p>
      ${timelineList(evidenceArticles, {
        contextDate,
        stage: stageLabel,
        shownDetail: issueDetail,
        moreLabel: "이전 근거",
      })}
    </details>` : ""}
    ${changeLogSection(issue)}
    ${related.length ? `<section class="dialog-related" aria-labelledby="issueRelatedTitle">
      <div class="dialog-section-head"><h3 id="issueRelatedTitle">관련 이슈</h3><span>같은 주제로 연결된 이슈입니다</span></div>
      <ul>${related.map(item => `<li>
        <button type="button" data-issue-id="${esc(item.issue_id)}">${esc(item.title)}</button>
        <small>${esc(dateLabel(item.last_seen))} · 근거 ${item.article_count || 0}건</small>
      </li>`).join("")}</ul>
    </section>` : ""}`;
  state.issueId = issueId;
  if (!dialog.open) dialog.showModal();
  requestAnimationFrame(() => document.getElementById("issueDialogTitle")?.focus());
  if (updateUrl) {
    const currentIssue = issueIdFromLocation() || new URLSearchParams(location.search).get("issue") || "";
    if (currentIssue !== issueId) {
      issueHistoryOwned = true;
      syncUrl("push");
    } else syncUrl();
  }
}

function dismissIssueDialog() {
  const dialog = document.getElementById("issueDialog");
  state.issueId = "";
  if (dialog.open) dialog.close();
}

function closeIssueDialog(useHistory = true) {
  if (useHistory && issueHistoryOwned) {
    issueHistoryOwned = false;
    history.back();
    return;
  }
  issueHistoryOwned = false;
  dismissIssueDialog();
  syncUrl();
}

function restoreIssueFromHistory() {
  const requestedIssue = issueIdFromLocation() || new URLSearchParams(location.search).get("issue") || "";
  if (requestedIssue && state.view !== "trend") {
    issueHistoryOwned = true;
    openIssueDialog(requestedIssue, false);
  } else {
    issueHistoryOwned = false;
    dismissIssueDialog();
  }
}

// 이번 주 움직인 이슈. 예전에는 **키워드마다** 흐름 해석을 한 편씩 만들었는데,
// 한 사건이 키워드를 여럿 달고 있으면 같은 이야기가 그 수만큼 재포장됐다
// (실측: 헝가리 가뭄 원전 중단 하나가 기후변화·원전운영·전력시장·에너지안보
// 네 흐름에 동시 등장). 이슈는 이미 사건 단위라 중복이 생기지 않는다.
// 수명 축의 공유 범위. meta 의 수집 구간을 그대로 쓴다 — 축을 이슈들의 최소·최대로
// 잡으면 날마다 축이 늘었다 줄었다 해서 어제와 오늘의 막대 길이를 못 비겨 본다.
function flowSpanRange() {
  const start = state.meta?.date_min || "";
  const end = state.meta?.date_max || state.meta?.latest_briefing_date || "";
  if (!start || !end || start >= end) return null;
  // 축 계산은 전부 UTC 자정으로 파싱한다. 여기서 쓰는 값은 차이와 비율뿐이라
  // 기준시가 무엇이든 결과가 같고, KST(+09:00)로 파싱해 두면 눈금을 찍을 때
  // getUTC* 가 9시간 앞선 날짜를 돌려줘 라벨이 하루씩 밀린다(실측: 7/17 → 7/16).
  const startMs = Date.parse(`${start}T00:00:00Z`);
  const endMs = Date.parse(`${end}T00:00:00Z`);
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return null;
  return { start, end, startMs, span: endMs - startMs };
}

function flowSpanTrack(item, range) {
  if (!range || !item.first_seen) return "";
  const firstMs = Date.parse(`${item.first_seen}T00:00:00Z`);
  const lastMs = Date.parse(`${item.last_seen || item.first_seen}T00:00:00Z`);
  if (!Number.isFinite(firstMs) || !Number.isFinite(lastMs)) return "";
  const clamp = value => Math.max(0, Math.min(100, value));
  const left = clamp((firstMs - range.startMs) / range.span * 100);
  const right = clamp((Math.max(lastMs, firstMs) - range.startMs) / range.span * 100);
  const days = Math.round((Math.max(lastMs, firstMs) - firstMs) / 86400000) + 1;
  // 하루짜리는 폭이 0 이라 선이 안 보인다 — 점으로 그려 '오늘 처음'을 형태로 구분한다.
  const seed = days <= 1;
  const width = seed ? 0 : right - left;
  return `<div class="flow-span"><span class="flow-span-track"><i class="${seed ? "seed" : ""}"
    style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%"></i></span><span class="flow-span-age">${
    seed ? "오늘 시작" : `${days}일째`}</span></div>`;
}

function renderFlowAxis(range) {
  const axis = document.getElementById("flowAxis");
  if (!axis) return;
  axis.hidden = !range;
  if (!range) return;
  const ticks = [0, 0.5, 1].map(fraction => {
    const at = new Date(range.startMs + range.span * fraction);
    const label = `${at.getUTCMonth() + 1}/${at.getUTCDate()}`;
    return `<span style="left:${(fraction * 100).toFixed(2)}%">${esc(label)}</span>`;
  }).join("");
  axis.innerHTML = `<span class="flow-axis-label">추적 구간</span><span class="flow-axis-scale">${ticks}</span>`;
}

function renderInsights() {
  const box = document.getElementById("insightList");
  const movers = (state.trend?.weekly_movers || []).filter(item => item && item.title);
  const range = flowSpanRange();
  renderFlowAxis(movers.length ? range : null);
  if (!movers.length) {
    box.innerHTML = '<div class="empty-state"><strong>이번 주 움직인 이슈를 준비하고 있습니다</strong><p>보도가 쌓이면 근거와 함께 표시합니다.</p></div>';
    return;
  }
  box.innerHTML = movers.map((item, index) => {
    const scale = [
      `원문 ${item.week_article_count}건`,
      item.week_days > 1 ? `${item.week_days}일간 보도` : "하루 보도",
      item.publisher_count > 1 ? `매체 ${item.publisher_count}곳` : "단일 매체",
    ].join(" · ");
    const topics = (item.topics || []).slice(0, 3)
      .map(topic => `<span>${esc(TOPIC_LABELS[topic] || topic)}</span>`).join("");
    const events = (item.events || []).map(event => {
      const url = safeUrl(event.url);
      const title = url
        ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(event.title)}</a>`
        : esc(event.title);
      return `<li><time>${esc(dateLabel(event.date))}</time><span>${title}</span></li>`;
    }).join("");
    return `<article class="flow-item">
      <div class="flow-rank">${String(index + 1).padStart(2, "0")}</div>
      <div class="flow-copy">
        <div class="flow-head">
          <h3><button type="button" class="issue-title-button" data-issue-id="${esc(item.issue_id)}">${esc(item.title)}</button></h3>
          <span>${esc(scale)}</span>
        </div>
        ${flowSpanTrack(item, range)}
        <p class="flow-keyword"><span>${esc(item.region || "지역 미분류")}</span><span>${item.is_continuing ? "이어지는 이슈" : "이번 주 신규"}</span>${topics}</p>
        ${item.summary ? `<p class="flow-summary">${esc(item.summary)}</p>` : ""}
        ${events ? `<div class="event-block"><strong>구성 사건</strong><ul>${events}</ul></div>` : ""}
      </div>
    </article>`;
  }).join("");
}

function trendRange() {
  const days = Number(state.period) || 7;
  const end = state.meta?.date_max || state.meta?.latest_briefing_date || "";
  const requestedStart = shiftDate(end, -(days - 1));
  const start = state.meta?.date_min && state.meta.date_min > requestedStart ? state.meta.date_min : requestedStart;
  return { start, end };
}

// 분류율은 분모를 밝히지 않으면 거짓말이 된다.
//
// build_data.py 는 topic_coverage 를 **큐레이션을 받은 기사**에 대해서만 잰다.
// 429 로 배치가 통째로 미큐레이션이 되면 분모만 커져 분류기 버그처럼 보이기
// 때문이고, 이건 그쪽 주석에 사유까지 박혀 있는 의도된 설계다.
//
// 문제는 화면이 그 분모를 안 말했다는 것이다. 실측 2026-08-10: 표시 889건 중
// 220건이 큐레이션 대기라 '주제 분류 99%' 는 669건 기준인데, 화면만 보면 889건의
// 99% 로 읽힌다. 그래서 여기서는 모수를 같이 쓴다 — build_data.py 가
// uncurated_count 를 굳이 따로 세어 내보내는 이유가 '눈에 보이게 두려고'다.
function renderTrendReadiness() {
  const ready = Boolean(state.meta?.trend_ready);
  const topicCoverage = Math.round((state.meta?.topic_coverage || 0) * 100);
  const countryCoverage = Math.round((state.meta?.country_coverage || 0) * 100);
  const uncurated = state.meta?.uncurated_count || 0;
  const visible = state.meta?.visible_total || 0;
  const curated = Math.max(0, visible - uncurated);
  const basis = uncurated && curated
    ? ` · 분류율은 큐레이션 ${curated}건 기준(대기 ${uncurated}건 제외)`
    : "";
  const coverage = `<div class="coverage"><span>주제 분류 <strong>${topicCoverage}%</strong></span><span>국가 분류 <strong>${countryCoverage}%</strong></span></div>`;
  const pdata = periodData();
  const { start, end } = pdata ? { start: pdata.start, end: pdata.end } : trendRange();
  const articleCount = pdata?.story_count ?? state.news.filter(article => article.article_date >= start && article.article_date <= end).length;
  const issueCount = pdata
    ? articleCount
    : state.issues.filter(issue => (issue.related_articles || []).some(article => article.article_date >= start && article.article_date <= end)).length;
  const panel = document.getElementById("trendReadiness");
  document.getElementById("trendData").hidden = !ready;
  panel.classList.toggle("ready", ready);
  panel.innerHTML = ready
    ? `<div><strong>분석 기간 ${dateLabel(start)}–${dateLabel(end)}</strong><p>${pdata ? `동일 사건 중복 보도 제거 적용 · 선정 사건 ${articleCount}건` : `중복 제거 적용 · 원본 ${articleCount}건 → 연결 이슈 ${issueCount}개`}${basis}</p></div>${coverage}`
    : `<div><strong>분류 기준을 확인하고 있습니다</strong><p>분류가 완료되면 분석 기간과 근거 데이터를 함께 표시합니다.${basis}</p></div>${coverage}`;
}

// 기간 토글은 이 표까지 와야 말이 된다.
//
// 실측 2026-08-10: '최근 30일'을 눌러도 위쪽 '분석 기간'만 7월 12일~로 바뀌고
// 표는 top_tags_7d 를 그대로 그렸다. 사용자에게 같은 숫자를 30일치라고 읽힌 셈이다.
//
// 비교 상대도 같은 기간으로 따라간다. build_data.py 는 기간마다 자기 직전 구간
// (30일이면 직전 30일, 분기면 직전 분기)의 tag 집계를 tag_comparison 에 실어 준다.
// 그래서 화면이 7일에만 비교를 붙일 이유는 없다 — 붙일지 말지는 기간이 아니라
// previous_period_complete 하나로 정한다.
//
// 없는 비교를 지어내지는 않는다. archive 가 직전 구간을 온전히 덮지 못하면
// (2026-08-16 실측: archive 시작 7/18 이라 30일 이상은 전부 previous 없음)
// 비교 열을 접고 선정 사건 건수만 남긴 뒤, 왜 접혔는지 해석문에 적는다.
function periodData(period = state.period) {
  return state.trend?.periods?.[String(period)] || null;
}

function isWeekPeriod(period = state.period) { return String(period) === "7"; }
function isMonthPeriod(period = state.period) { return String(period) === "30"; }
function isLongPeriod(period = state.period) { return Number(period) >= 90; }

function keywordRows(period = state.period) {
  const pdata = periodData(period);
  if (pdata?.tag_comparison?.length) return pdata.tag_comparison.map(row => ({
    tag: row.tag, now: row.count || 0, prev: row.previous_count,
    delta: row.delta, isNew: Boolean(row.new),
  }));
  if (pdata?.top_tags) return pdata.top_tags.map(row => ({ tag: row.tag, now: row.count, prev: null, delta: null, isNew: false }));
  // 구버전 trend.json 호환
  if (isMonthPeriod(period)) return (state.trend?.top_tags_30d || []).map(row => ({ tag: row.tag, now: row.count }));
  const week = new Map((state.trend?.top_tags_7d || []).map(row => [row.tag, row.count]));
  const rising = new Map((state.trend?.rising || []).map(row => [row.tag, row]));
  const newTags = new Set((state.trend?.new_tags || []).map(row => row.tag));
  const tags = new Set([...week.keys(), ...rising.keys(), ...newTags]);
  return [...tags].map(tag => {
    const rise = rising.get(tag);
    const now = week.get(tag) ?? rise?.now ?? 0;
    const prev = rise?.prev ?? (newTags.has(tag) ? 0 : now);
    return { tag, now, prev, delta: now - prev, isNew: newTags.has(tag) || (now > 0 && prev === 0) };
    // 0·0 행은 표에 앉을 자격이 없다 — 실측: 수집 키워드가 new_tags 에 올라오고
    // 언급이 0이면 '한수원 0 0 0 신규' 같은 행이 근거 0건 버튼까지 달고 섰다.
  }).filter(row => row.now > 0 || row.prev > 0);
}

function periodLabel(period = state.period) {
  return ({ "7": "최근 7일", "30": "최근 30일", "90": "최근 분기", "180": "최근 반기", "365": "최근 1년" })[String(period)] || `최근 ${period}일`;
}

// 비교 상대 구간의 이름. '전주'는 7일에서만 맞는 말이라 기간을 따라 바뀌어야 한다.
function previousPeriodLabel(period = state.period) {
  return ({ "7": "직전 7일", "30": "직전 30일", "90": "직전 분기", "180": "직전 반기", "365": "직전 1년" })[String(period)] || `직전 ${period}일`;
}

// 비교 구간의 실제 날짜. periods[*].requested_start 앞 하루가 직전 구간의 끝이다.
function previousPeriodRange(pdata) {
  if (!pdata?.previous_period_complete || !pdata.requested_start) return null;
  const end = shiftDate(pdata.requested_start, -1);
  return { start: shiftDate(end, -(Number(pdata.days || state.period) - 1)), end };
}

// '비교 가능한가'는 기간 전체의 사실 하나다 — 키워드 표와 워드 클라우드가 각자
// 다른 방식으로 판정하면(예: 표는 이 플래그, 구름은 row.prev 존재 여부) 어느
// 한쪽만 어긋나는 순간 같은 기간을 두고 표와 구름이 다른 말을 하게 된다.
// 옛 trend.json(구버전, periods 없음)에서는 weekMode 로 물러난다.
function comparisonModeFor(pdata, weekMode = isWeekPeriod()) {
  return pdata ? Boolean(pdata.previous_period_complete) : weekMode;
}

// 신규·증가·감소·보합 — 색만으로 가르던 상태를 아이콘·글자 배지로도 낸다.
// 예전 코드는 delta<0 을 '이어짐'(=변화 없음과 같은 문구)으로 묶어, 옆에는
// "−5"가 빨갛게 찍혀 있는데 상태 칸은 "변화 없다"고 말하는 모순이 있었다.
// 이제는 delta 부호 그대로 증가/감소/보합 셋으로 가르고, 신규가 가장 먼저다.
const KEYWORD_STATUS = {
  new: { icon: "●", label: "신규" },
  up: { icon: "▲", label: "증가" },
  down: { icon: "▼", label: "감소" },
  flat: { icon: "―", label: "보합" },
};
function keywordStatusTone(row) {
  if (row.isNew) return "new";
  const delta = row.delta || 0;
  return delta > 0 ? "up" : delta < 0 ? "down" : "flat";
}

function renderKeywordTable() {
  const weekMode = isWeekPeriod();
  const pdata = periodData();
  // 기간이 아니라 '직전 구간이 archive 에 온전히 있는가'로 정한다. 구버전
  // trend.json 에는 periods 가 없고 7일 rising/new_tags 만 있으므로 그때만 weekMode.
  // 워드 클라우드도 같은 판정을 쓴다(comparisonModeFor) — 표와 구름이 같은
  // 기간에서 서로 다른 비교 가능 여부를 말하지 않게.
  const comparisonMode = comparisonModeFor(pdata, weekMode);
  const sortBox = document.getElementById("keywordSort");
  for (const button of sortBox.querySelectorAll("[data-sort]")) {
    button.hidden = !comparisonMode && button.dataset.sort !== "mentions";
  }
  if (!comparisonMode && state.keywordSort !== "mentions") {
    state.keywordSort = "mentions";
    setPressed(sortBox, sortBox.querySelector('[data-sort="mentions"]'));
  }
  let rows = keywordRows();
  if (comparisonMode && state.keywordSort === "new") rows = rows.filter(row => row.isNew);
  rows.sort((a, b) => comparisonMode && state.keywordSort === "change"
    ? (b.delta || 0) - (a.delta || 0) || b.now - a.now
    : b.now - a.now);
  rows = rows.slice(0, 12);

  const nowLabel = periodLabel();
  const prevLabel = previousPeriodLabel();
  const head = comparisonMode
    ? `<span>키워드</span><span>${esc(nowLabel)}</span><span>${esc(prevLabel)}</span><span>변화</span><span>상태</span><span></span>`
    : `<span>키워드</span><span>${esc(nowLabel)}</span><span></span><span></span><span>기준</span><span></span>`;
  const body = rows.map(row => {
    if (!comparisonMode) {
      return `<div class="keyword-row"><strong>${esc(row.tag)}</strong><span>${row.now}</span><span></span><span></span><span>중복 제거</span><button type="button" data-keyword="${esc(row.tag)}">선정 사건 ${row.now}건 →</button></div>`;
    }
    const tone = keywordStatusTone(row);
    const status = KEYWORD_STATUS[tone];
    return `<div class="keyword-row"><strong>${esc(row.tag)}</strong><span>${row.now}</span><span>${row.prev ?? 0}</span><span class="${(row.delta || 0) > 0 ? "positive" : (row.delta || 0) < 0 ? "negative" : ""}">${(row.delta || 0) > 0 ? "+" : (row.delta || 0) < 0 ? "−" : ""}${Math.abs(row.delta || 0)}</span><span class="kw-status ${tone}"><i aria-hidden="true">${status.icon}</i>${status.label}</span><button type="button" data-keyword="${esc(row.tag)}">근거 ${row.now}건 →</button></div>`;
  }).join("");
  const table = document.getElementById("keywordTable");
  // 모바일은 머리줄을 접고 셀마다 ::before 라벨을 붙인다(style.css). 그 문구도
  // 기간을 따라야 하므로 CSS 문자열로 넘긴다 — JSON.stringify 가 곧 CSS 문자열 토큰.
  table.style.setProperty("--kw-now-label", JSON.stringify(nowLabel));
  table.style.setProperty("--kw-prev-label", JSON.stringify(prevLabel));
  table.innerHTML = rows.length
    ? `<div class="keyword-row keyword-head" aria-hidden="true">${head}</div>${body}`
    : '<p class="empty">조건에 맞는 키워드가 없습니다.</p>';

  // 어느 구간을 어느 구간과 비교했는지는 표 위에 날짜로 못 박는다 — '분기'를
  // 눌렀는데 archive 가 30일뿐이면 표에 뜨는 것은 분기가 아니라 그 30일이다.
  const meta = document.getElementById("keywordMeta");
  if (meta) {
    if (!pdata) meta.textContent = "";
    else {
      const prevRange = previousPeriodRange(pdata);
      const shortfall = pdata.complete_period ? "" : ` · ${nowLabel} 중 현재 축적 ${pdata.available_days || 0}일`;
      meta.textContent = `${dateLabel(pdata.start)}–${dateLabel(pdata.end)}${
        prevRange ? ` · ${prevLabel}(${dateLabel(prevRange.start)}–${dateLabel(prevRange.end)}) 대비` : " · 비교 구간 미축적"
      }${shortfall}`;
    }
  }

  const interpretation = document.getElementById("keywordInterpretation");
  if (comparisonMode) {
    const strongest = [...keywordRows()].sort((a, b) => (b.delta || 0) - (a.delta || 0))[0];
    interpretation.textContent = strongest
      ? `${strongest.tag}이(가) ${prevLabel}보다 ${Math.abs(strongest.delta || 0)}건 ${Number(strongest.delta || 0) >= 0 ? "늘어" : "줄어"} ${nowLabel} 변화가 가장 컸습니다.`
      : "비교할 키워드가 아직 충분하지 않습니다.";
  } else if (pdata && !pdata.previous_period_complete) {
    interpretation.textContent = `${prevLabel} 전체가 archive에 아직 축적되지 않아 ${nowLabel} 선정 사건 건수만 표시합니다.`;
  } else {
    const top = rows[0];
    interpretation.textContent = top
      ? `${nowLabel} 선정 사건에서 ${top.tag} 관련 이슈가 ${top.now}건으로 가장 많이 선정됐습니다.`
      : "비교할 키워드가 아직 충분하지 않습니다.";
  }
  document.getElementById("keywordEvidence").innerHTML = rows.map(row =>
    `<p><strong>${esc(row.tag)}</strong> · ${esc(nowLabel)} 선정 사건 ${row.now}건</p>`).join("");
}

function renderPeriodTimeline() {
  const box = document.getElementById("periodTimeline");
  const meta = document.getElementById("periodTimelineMeta");
  const interpretation = document.getElementById("periodTimelineInterpretation");
  if (!box) return;
  const pdata = periodData();
  const rows = pdata?.timeline || [];
  if (meta) {
    if (!pdata) meta.textContent = "";
    else {
      const contractCoverage = Number(pdata.story_contract_coverage ?? 1);
      const contractNote = contractCoverage < 0.999
        ? ` · 사건 단위 집계 적용 ${Math.round(contractCoverage * 100)}% (이전 구간은 기존 선정 단위)`
        : ` · 복수 매체 보도 사건 ${pdata.multi_source_story_count}건`;
      meta.textContent = `${dateLabel(pdata.start)}–${dateLabel(pdata.end)} · 선정 사건 ${pdata.story_count}건${contractNote}${pdata.complete_period ? "" : ` · ${periodLabel()} 중 현재 축적 ${pdata.available_days || 0}일`}`;
    }
  }
  if (!rows.length) {
    box.innerHTML = '<p class="empty">선택 기간에 표시할 흐름이 없습니다.</p>';
    if (interpretation) interpretation.textContent = "";
    return;
  }
  box.innerHTML = rows.map(row => {
    const topics = (row.top_topics || []).map(topic => TOPIC_LABELS[topic] || topic).join(" · ");
    const highlights = (row.highlights || []).map(item => `<li>${esc(item.title)}</li>`).join("");
    const range = row.start === row.end ? dateLabel(row.start) : `${dateLabel(row.start)}–${dateLabel(row.end)}`;
    return `<article class="period-timeline-row"><div class="period-timeline-date"><strong>${esc(range)}</strong><span>선정 사건 ${row.story_count}건${row.multi_source_story_count ? ` · 복수 매체 ${row.multi_source_story_count}` : ""}</span></div><div class="period-timeline-copy">${topics ? `<p>${esc(topics)}</p>` : ""}${highlights ? `<ul>${highlights}</ul>` : ""}</div></article>`;
  }).join("");
  const busiest = [...rows].sort((a, b) => b.story_count - a.story_count)[0];
  if (interpretation && busiest) interpretation.textContent = `${pdata?.complete_period ? periodLabel() : "현재 축적 구간"} 중 ${dateLabel(busiest.start)}${busiest.end !== busiest.start ? `–${dateLabel(busiest.end)}` : ""} 구간에 선정 사건 ${busiest.story_count}건으로 움직임이 가장 많았습니다.${pdata && !pdata.complete_period ? " 데이터가 누적되면 선택 기간 전체로 자동 확장됩니다." : ""}`;
}

function bars(element, rows, labelFn) {
  if (!rows?.length) {
    element.innerHTML = '<p class="empty">아직 데이터가 충분하지 않습니다.</p>';
    return;
  }
  const max = Math.max(...rows.map(row => row.count));
  element.innerHTML = rows.map(row => `<div class="bar-row"><span class="bar-name">${esc(labelFn(row))}</span><div class="bar-track"><span style="width:${Math.max(3, Math.round(row.count / max * 100))}%"></span></div><span class="bar-value">${row.count}</span></div>`).join("");
}

// 국가 타일 지도. 막대와 같은 countries_30d 를 쓰되 지리로 배치한다.
// 농도 4단은 절대 건수가 아니라 최댓값 대비 비율로 끊는다 — 하루 2건인 날과
// 53건인 날에 같은 임계값을 쓰면 조용한 주에는 지도가 통째로 비어 보인다.
function renderCountryMap() {
  const box = document.getElementById("countryMap");
  const note = document.getElementById("countryMapNote");
  if (!box) return;
  const rows = periodData()?.countries || state.trend?.countries_30d || [];
  const counts = new Map(rows.map(row => [row.country, row.count]));
  const max = Math.max(1, ...rows.filter(row => COUNTRY_GRID[row.country]).map(row => row.count));
  box.style.setProperty("--map-cols", COUNTRY_MAP_COLS);
  box.style.setProperty("--map-rows", COUNTRY_MAP_ROWS);
  box.innerHTML = Object.entries(COUNTRY_GRID).map(([code, [col, row]]) => {
    const count = counts.get(code) || 0;
    const ratio = count / max;
    const level = count === 0 ? 0 : (ratio <= 0.08 ? 1 : (ratio <= 0.3 ? 2 : (ratio <= 0.7 ? 3 : 4)));
    // 라벨은 자료가 있는 칸에만. 39칸에 코드를 다 적으면 켜진 9칸이 묻히고,
    // 빈 칸에는 애초에 할 말이 없다. 카드를 전체 폭으로 올려 칸이 ~52px 이
    // 되면서 12.5px 하한 안에서 코드와 건수가 둘 다 들어간다.
    const label = count ? `<span>${esc(code)}</span><b>${count}</b>` : "";
    return `<div class="country-tile level-${level}" style="grid-column:${col + 1};grid-row:${row + 1}"
      title="${esc(COUNTRY_LABELS[code] || code)} ${count}건">${label}</div>`;
  }).join("") + COUNTRY_MAP_LABELS.map(item => `<span class="country-map-label"
    style="left:${((item.col + 0.5) / COUNTRY_MAP_COLS * 100).toFixed(2)}%;top:${((item.row + 0.5) / COUNTRY_MAP_ROWS * 100).toFixed(2)}%"
    >${esc(item.text)}</span>`).join("");
  renderCountryMapLegend(max);
  renderCountryRegions(rows);
  // 지도에 못 올린 몫을 밝힌다. 조용한 누락은 '전부 담았다'로 읽힌다.
  const offMap = rows.filter(row => !COUNTRY_GRID[row.country]);
  const offCount = offMap.reduce((sum, row) => sum + row.count, 0);
  if (note) {
    note.hidden = !offCount;
    if (offCount) {
      const names = offMap.slice(0, 4).map(row => COUNTRY_LABELS[row.country] || row.country).join(" · ");
      // '지도 밖'이라고 쓰지 않는다 — 모바일에서는 지도를 접으므로 그때 말이 안 된다.
      // 어차피 이 몫은 대륙 합계에서도 빠지므로 '대륙 분류 밖'이 두 화면 모두에 맞다.
      note.textContent = `대륙 분류 밖 ${offCount}건 — ${names}${offMap.length > 4 ? " 외" : ""}. 아래 막대에는 포함됩니다.`;
    }
  }
}

// 범례. 농도가 최댓값 대비 비율이라 눈금도 그날의 최댓값으로 적는다 — 고정
// 숫자를 적어두면 조용한 달에 거짓말이 된다.
function renderCountryMapLegend(max) {
  const box = document.getElementById("countryMapLegend");
  if (!box) return;
  const swatches = [0, 1, 2, 3, 4].map(level => `<i class="level-${level}"></i>`).join("");
  box.innerHTML = `<span>0</span>${swatches}<span>${max}건</span>`;
}

// 대륙 합계. 지도의 존재 이유를 숫자로 확인시키는 자리다 — 0건인 대륙도
// 순서대로 남겨 '이번 달 중동 0건'이라는 사실이 보이게 한다.
function renderCountryRegions(rows) {
  const box = document.getElementById("countryRegions");
  const line = document.getElementById("countryMapInterpretation");
  if (!box) return;
  const totals = new Map(COUNTRY_REGION_ORDER.map(name => [name, 0]));
  let mapped = 0;
  for (const row of rows) {
    const region = COUNTRY_REGION[row.country];
    if (!region) continue;
    totals.set(region, (totals.get(region) || 0) + row.count);
    mapped += row.count;
  }
  box.innerHTML = COUNTRY_REGION_ORDER.map(name => {
    const count = totals.get(name) || 0;
    const share = mapped ? Math.round(count / mapped * 100) : 0;
    return `<li class="${count ? "" : "is-zero"}"><span>${esc(name)}</span>
      <span class="country-region-bar"><i style="width:${share}%"></i></span>
      <b>${count}</b></li>`;
  }).join("");
  if (!line) return;
  if (!mapped) {
    line.textContent = "국가로 분류된 이슈가 아직 없습니다.";
    return;
  }
  // 해석은 막대가 못 하는 두 가지만 말한다: 흩어진 것을 합치면 얼마인지, 그리고 없는 곳.
  const ranked = COUNTRY_REGION_ORDER
    .map(name => ({ name, count: totals.get(name) || 0 }))
    .filter(item => item.count)
    .sort((a, b) => b.count - a.count);
  const lead = ranked[0];
  const empty = COUNTRY_REGION_ORDER.filter(name => !totals.get(name));
  const spread = ranked.find(item => item.name === "유럽·러시아");
  const spreadCount = spread
    ? rows.filter(row => COUNTRY_REGION[row.country] === "유럽·러시아").length
    : 0;
  const parts = [`${periodLabel()}은 ${lead.name}가 ${lead.count}건으로 가장 많았습니다`];
  if (spread && spreadCount > 1) {
    parts.push(`유럽·러시아는 ${spreadCount}개국에 ${spread.count}건이 흩어져 있어 나라별로는 작아 보입니다`);
  }
  if (empty.length) parts.push(`${empty.join(" · ")}는 이슈가 없었습니다`);
  line.textContent = `${parts.join(". ")}.`;
}

function renderSlopeGraph() {
  const box = document.getElementById("topicChart");
  const series = state.trend?.topic_series || {};
  const topics = Object.entries(series).filter(([, values]) => values.length >= 2).map(([topic, values]) => ({
    topic, prev: values.at(-2), now: values.at(-1),
  }));
  if (!topics.length) {
    box.innerHTML = '<p class="empty">주간 데이터가 더 필요합니다.</p>';
    return;
  }
  // 위 주제 변화 표와 같은 재료(이슈 단위)를 쓴다. 게이트도 같다 — 수집이 다시
  // 기울면 두 화면이 같이 입을 다물어야 한다.
  const weekTotals = [
    topics.reduce((sum, row) => sum + row.prev, 0),
    topics.reduce((sum, row) => sum + row.now, 0),
  ];
  if (!topicWeeksComparable(weekTotals)) {
    box.innerHTML = '<p class="empty">두 주의 수집량 차이가 커서 아직 비교할 수 없습니다.</p>';
    document.getElementById("topicInterpretation").textContent = "";
    document.getElementById("topicEvidence").innerHTML = "";
    return;
  }
  topics.sort((a, b) => Math.max(b.prev, b.now) - Math.max(a.prev, a.now));
  const top = topics.slice(0, 4);
  if (topics.length > 4) {
    top.push({ topic: "other", prev: topics.slice(4).reduce((sum, row) => sum + row.prev, 0), now: topics.slice(4).reduce((sum, row) => sum + row.now, 0) });
  }
  const rootStyle = getComputedStyle(document.documentElement);
  const palette = [1, 2, 3, 4].map(index => rootStyle.getPropertyValue(`--c-chart-${index}`).trim());
  const mutedColor = rootStyle.getPropertyValue("--c-text-muted").trim();
  // '기타'는 나머지 주제의 합계다. 색을 돌려쓰면 상위 주제와 같은 색이 나와
  // 선이 구분되지 않으므로 회색으로 따로 뗀다.
  const colorFor = (row, index) => (row.topic === "other" ? mutedColor : palette[index % palette.length]);
  // 주제명을 선 오른쪽에 붙이면 가장 긴 라벨이 그래프 최소 폭을 정해버려서 좁은
  // 화면이 가로 스크롤된다. 이름은 아래 범례로 빼고 그래프는 값만 그린다.
  const width = 560, height = 260, left = 74, right = 486, topPad = 26, bottom = 40;
  const maxValue = Math.max(1, ...top.flatMap(row => [row.prev, row.now]));
  const y = value => height - bottom - (value / maxValue) * (height - topPad - bottom);
  const ticks = [...new Set([0, Math.ceil(maxValue / 2), maxValue])].sort((a, b) => a - b);
  const grid = ticks.map(value => `<g><line x1="${left}" x2="${right}" y1="${y(value)}" y2="${y(value)}"/><text x="${left - 16}" y="${y(value) + 4}" text-anchor="end">${value}</text></g>`).join("");
  const lines = top.map((row, index) => {
    const color = colorFor(row, index);
    const label = row.topic === "other" ? "기타" : TOPIC_LABELS[row.topic] || row.topic;
    return `<g class="slope-series"><line x1="${left}" y1="${y(row.prev)}" x2="${right}" y2="${y(row.now)}" style="stroke:${color}"/><circle cx="${left}" cy="${y(row.prev)}" r="5" style="fill:${color}"/><circle cx="${right}" cy="${y(row.now)}" r="5" style="fill:${color}"/><text x="${left - 10}" y="${y(row.prev) - 9}" text-anchor="end">${row.prev}</text><text x="${right + 10}" y="${y(row.now) + 4}" style="fill:${color}">${row.now}</text><title>${esc(label)} · 전주 ${row.prev}건 → 이번 주 ${row.now}건</title></g>`;
  }).join("");
  const legend = top.map((row, index) => {
    const color = colorFor(row, index);
    const label = row.topic === "other" ? "기타" : TOPIC_LABELS[row.topic] || row.topic;
    return `<li><i style="background:${color}"></i><span>${esc(label)}</span><small>${row.prev} → ${row.now}</small></li>`;
  }).join("");
  box.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="전주와 이번 주의 주제별 이슈 수 비교"><g class="slope-grid">${grid}</g>${lines}<text class="axis-label" x="${left}" y="${height - 10}" text-anchor="middle">전주</text><text class="axis-label" x="${right}" y="${height - 10}" text-anchor="middle">이번 주</text></svg>
    <ul class="slope-legend">${legend}</ul>`;
  const strongest = [...top].sort((a, b) => Math.abs(b.now - b.prev) - Math.abs(a.now - a.prev))[0];
  const label = strongest.topic === "other" ? "기타 주제" : TOPIC_LABELS[strongest.topic] || strongest.topic;
  const delta = strongest.now - strongest.prev;
  document.getElementById("topicInterpretation").textContent = `${label} 이슈가 전주 ${strongest.prev}건에서 이번 주 ${strongest.now}건으로 ${delta >= 0 ? `${delta}건 늘었습니다` : `${Math.abs(delta)}건 줄었습니다`}.`;
  document.getElementById("topicEvidence").innerHTML = top.map(row => {
    const name = row.topic === "other" ? "기타" : TOPIC_LABELS[row.topic] || row.topic;
    return `<p><strong>${esc(name)}</strong> · 전주 ${row.prev}건 → 이번 주 ${row.now}건</p>`;
  }).join("");
}

// 주간 판세 — 고정 코너 5개. 매주 같은 자리에서 같은 질문에 답하는 편집 형식이
// 서비스의 목소리를 만든다. 근거 칩은 문장별 evidence 로만 붙인다(전역 key_events
// 를 모든 문장에 붙이면 같은 칩이 반복돼 의미가 사라진다).
function evidenceChips(evidence) {
  const rows = (evidence || []).filter(item => item && item.issue_id && item.title);
  if (!rows.length) return "";
  return `<div class="weekly-evidence">` + rows.map(item =>
    `<button type="button" class="hero-evidence-chip" data-issue-id="${esc(item.issue_id)}">${esc(item.title)}</button>`
  ).join("") + `</div>`;
}

function weeklySection(title, note, body) {
  if (!body) return "";
  return `<section class="weekly-block"><h3>${esc(title)}</h3>`
    + (note ? `<p class="data-note">${esc(note)}</p>` : "") + body + `</section>`;
}

// 흐름 탭의 첫 블록 — 설명문보다 방향과 크기가 먼저 온다.
//
// theme_moves 의 해설을 각 행에 접어 붙이려다 말았다. 테마는 LLM 자유 서술이고
// 주제는 고정 분류라 라벨 공간이 다르다(실측 2026-08-08: 4건 중 SMR·핵융합
// 2건만 일치). 붙이면 맞는 두 줄만 접히고 그 문장은 바로 아래 '조용하지만
// 놓치면 안 되는 것'에도 그대로 있어 새 중복이 된다. 해설은 그 코너가 맡는다.
// 흐름 탭 07 — 해외 원전 AI 의 한 달. 사건(이슈) 단위로 세고, 막대는 글자 표(▮)가
// 아니라 길이 하나만 쓴다 — 단일 계열이라 색은 하나다.
function renderTrendAi() {
  const section = document.getElementById("trendAi");
  if (!section) return;
  const today = aiBriefingDay();
  const cut = new Date(`${today || "1970-01-01"}T00:00:00Z`);
  cut.setUTCDate(cut.getUTCDate() - 29);
  const key = cut.toISOString().slice(0, 10);
  const recent = aiIssues().filter(issue => String(issue.last_seen || "") >= key);
  section.hidden = !today || recent.length === 0;
  if (section.hidden) return;
  const count = field => {
    const map = new Map();
    recent.forEach(issue => { const k = issue[field]; if (k) map.set(k, (map.get(k) || 0) + 1); });
    return [...map].sort((a, b) => b[1] - a[1]);
  };
  const block = (title, rows) => {
    const max = Math.max(...rows.map(([, n]) => n), 1);
    return `<div class="trend-ai-block"><h3>${esc(title)}</h3><ul>${rows.map(([k, n]) => `<li>
      <span class="trend-ai-label">${esc(aiLabel(k))}</span>
      <span class="trend-ai-track"><span class="trend-ai-bar" style="width:${Math.max(4, Math.round(n / max * 88))}%" aria-hidden="true"></span><span class="trend-ai-n">${n}</span></span></li>`).join("")}</ul></div>`;
  };
  const deployed = recent.filter(issue => ["deployed", "contract", "regulatory"].includes(issue.maturity)).length;
  document.getElementById("trendAiMeta").textContent =
    `사건 ${recent.length}개 · 실적용·계약·규제 ${deployed}개 · ${dateLabel(key)}–${dateLabel(today)}`;
  document.getElementById("trendAiBody").innerHTML =
    block("적용 영역", count("application_area")) + block("성숙도", count("maturity"));
}

function renderTrendTopicFlow() {
  const section = document.getElementById("trendTopicFlow");
  if (!section) return;
  const rows = topicFlowRows();
  section.hidden = rows.length === 0;
  if (section.hidden) return;
  // 제목이 기간을 말한다. 온전한 주가 3개뿐인데 '4주'라고 써 두면 표가 못 채운
  // 한 주를 독자가 채워 읽는다.
  document.getElementById("trendTopicFlowTitle").textContent =
    `최근 ${rows[0].span}주 동안 어디로 움직였나`;
  document.getElementById("trendTopicFlowRows").innerHTML = rows.map(topicFlowRow).join("");
}

// 주간 고정 코너 — 1440·DeBriefed 의 '그릇을 안 바꾼다'. 순서·이름을 주마다
// 바꾸지 않는 것이 가치의 원천이므로 코너는 항상 이 순서다. 다만 **빈 코너는
// 그리지 않는다** — 빌드가 채울 수 없는 코너의 키를 아예 안 보낸다(Axios 비판:
// 칸을 강제하면 모르는 것도 채운다). 해석 문장 0, LLM 0 — 전부 기존 필드 재배치.
function renderThisWeek() {
  const box = document.getElementById("thisWeekBody");
  if (!box) return "";
  const week = state.trend?.this_week;
  if (!week) { box.innerHTML = ""; return ""; }

  const issueButton = (id, text) =>
    `<button type="button" class="issue-title-button" data-issue-id="${esc(id)}">${esc(text)}</button>`;

  const top = (week.top || []).map(row => {
    // 이어지는 이슈인지, 며칠에 걸쳐 몇 매체가 다뤘는지 — 사실만 붙인다.
    const meta = [
      row.is_continuing ? "이어지는 이슈" : "이번 주 처음",
      `${row.week_article_count || 0}건`,
      row.publisher_count ? `매체 ${row.publisher_count}곳` : "",
    ].filter(Boolean).join(" · ");
    return `<div class="weekly-item"><h4>${issueButton(row.issue_id, row.title)}</h4>`
      + (row.summary ? `<p>${esc(row.summary)}</p>` : "")
      + `<p class="data-note">${esc(meta)}</p></div>`;
  }).join("");

  const countries = (week.countries || []).map(row =>
    `<li><span class="tw-country">${esc(COUNTRY_LABELS[row.country] || row.country)}</span>`
    + issueButton(row.issue_id, row.title) + `</li>`).join("");

  const pubs = (week.publications || []).map(row =>
    `<li><span class="tw-country">${esc(row.org_kr || "")}</span>`
    + `<a href="${esc(row.url)}" target="_blank" rel="noopener">`
    + `${esc(row.title_kr || row.title || "")}</a></li>`).join("");

  // 예정은 '언제'가 먼저다. 날짜가 월 단위까지만 확실한 건 그렇게 말한다 —
  // 추정한 정밀도를 화면이 올려 말하면 그게 곧 틀린 예고가 된다.
  const upcoming = (week.upcoming || []).map(row =>
    // '기한'은 날짜의 성질이므로 날짜 칸에 붙인다. 행 끝으로 보내면 넓은 화면에서
    // 제목과 멀어져 무엇의 기한인지 읽히지 않는다.
    `<li><span class="tw-date">${esc(dateLabel(row.date))}`
    + `${row.precision === "month" ? " 중" : ""}`
    + `${row.type === "deadline" ? " 기한" : ""}</span>`
    + `<span>${esc(row.title)}</span></li>`).join("");

  // 이 블록의 기간은 주간 판세 리포트의 기간과 다를 수 있다(리포트는 금요일에
  // 굳고 코너는 매 빌드 갱신된다). 머리말 하나로 둘을 덮으면 8/8–8/14 라고
  // 써 놓고 8/17 항목을 보여주게 된다 — 코너는 자기 기간을 자기가 말한다.
  const span = `${dateLabel(week.week_start)}–${dateLabel(week.week_end)}`;
  box.innerHTML = [
    weeklySection("이번 주", `${span} · 가장 많이 쌓인 사건`, top),
    weeklySection("국가별 단신", "나라당 한 건", countries ? `<ul class="tw-list">${countries}</ul>` : ""),
    weeklySection("이번 주 발간물", "", pubs ? `<ul class="tw-list">${pubs}</ul>` : ""),
    weeklySection("예정", "원문에 날짜가 명시된 것만", upcoming ? `<ul class="tw-list">${upcoming}</ul>` : ""),
    // 코너 순서가 그대로 사내 주간보고 목차다 — 옮겨 붙이는 손을 뺀다.
    // 복사 전에 내용을 읽게 한다 — 이슈 미리보기와 같은 계약(draftPreviewBlock).
    `<details class="report-preview"><summary>${esc(STRINGS.previewHeading)}</summary>` +
      `<pre class="report-preview-text">${esc(weeklyReportOutline())}</pre></details>`,
    `<p class="tw-actions"><button type="button" class="secondary-button" data-copy-weekly>주간보고 골격 복사</button></p>`,
  ].join("");
  return box.innerHTML;
}

function renderWeeklyReport() {
  const panel = document.getElementById("weeklyReport");
  const report = state.trend?.weekly_report;
  // 리포트가 없으면 통째로 숨긴다 — 빈 탭이 되면 안 되므로 아래 정량 트렌드가
  // 그대로 남는다. 원래 가드는 `!report && !questions.length` 였는데,
  // weekly_reports.json 이 3개월째 생성된 적이 없어(weekly.yml 미가동) 실제로는
  // open_questions 한 코너만 '주간 판세' 제목을 달고 떠 있었다.
  // 고정 코너는 금요일 리포트가 없어도 선다 — 그게 '그릇을 안 바꾼다'의 뜻이다.
  // 리포트만 있고 코너가 없거나 그 반대여도 탭이 비지 않는다.
  const thisWeek = renderThisWeek();
  const week = state.trend?.this_week;
  if (!report && !thisWeek) { panel.hidden = true; return; }
  panel.hidden = false;

  document.getElementById("weeklyReportMeta").textContent = report
    ? `${dateLabel(report.week_start)}–${dateLabel(report.week_end)} · 이슈 ${report.source_issue_count ?? 0}건`
    : (week ? `${dateLabel(week.week_start)}–${dateLabel(week.week_end)}` : "");
  if (!report) { document.getElementById("weeklyReportBody").innerHTML = ""; return; }

  const themes = (report?.theme_moves || []).filter(row => row && row.theme);
  const arrow = { "강화": "▲", "약화": "▼", "유지": "―" };
  // 방향 색은 주제 변화 표(.topic-direction)와 같은 어휘를 쓴다.
  const DIRECTION_TONE = { "강화": "up", "약화": "down", "유지": "flat" };

  // '이번 주 판을 바꾼 것'(weekly_intro + policy_shifts)과 '다음 주 하나만
  // 본다면'(watchpoints)은 뺐다. 오늘 화면의 '이번 주 결론'·'다음 확인'·'이번 주
  // 해설'이 같은 문장을 이미 낸다 — 실측 2026-08-08: 흐름 첫 화면 산문 여섯
  // 문단 중 일곱 문장이 오늘 탭과 글자 그대로 동일. 탭을 옮겼는데 같은 글이
  // 다시 나오면 그건 깊이가 아니라 반복이다.
  document.getElementById("weeklyReportBody").innerHTML = [
    // 테마명을 라벨 열로 뗀다. 화살표·테마·설명이 한 문장으로 이어져 있으면
    // 훑는 눈이 걸릴 데가 없다 — 카드의 세 칸과 같은 원칙이다.
    // 라벨을 '투자 테마 강약'에서 중화했다(2026-08-11 사용자 결정). 한수원
    // 임직원용 서비스가 투자 시그널을 주는 모양새는 기획 단계부터 걸려 있던
    // 우려다. 담는 내용(theme_moves)은 그대로 — 실제로 뜨는 이름은 SMR·계속운전·
    // 전력수요처럼 주제어이지 종목이 아니다. 바꾼 것은 프레이밍뿐이다.
    weeklySection("조용하지만 놓치면 안 되는 것", "주제별 강약",
      themes.map(row =>
        `<div class="weekly-item theme-move">`
        + `<p class="theme-name ${DIRECTION_TONE[row.direction] || "flat"}">`
        + `${esc(arrow[row.direction] || "―")} ${esc(row.theme)}</p>`
        + `<div class="theme-body">${row.why ? `<p>${esc(row.why)}</p>` : ""}`
        + evidenceChips(row.evidence) + `</div></div>`).join("")),
    weeklySection("한수원에 직접 닿는 변화", "",
      report?.khnp_direct ? `<p>${esc(report.khnp_direct)}</p>` : ""),
    // '아직 결론 나지 않은 것'(open_questions)도 뺐다. 같은 문장이 선두 카드의
    // '다음 확인' 칸과 상세 모달에 이미 나온다 — 세 번째 노출이다. 게다가 채움률
    // 6/168 이라 코너 자체가 대개 비어 있었다.
  ].join("");
}

// 지난 브리핑 — 흐름 탭의 시간 축. briefings.json 은 이미 클라이언트에 있다
// (빌드 변경 0). 빈 날의 사유는 데이터가 말할 때만 쓴다 — 추정 금지.
function renderBriefingTimeline() {
  const list = document.getElementById("briefingTimelineList");
  if (!list) return;
  list.innerHTML = state.briefings.map(briefing => {
    const issueCount = Number(briefing.issue_count || 0);
    const changed = Number(briefing.changed_issue_count || 0);
    let counts;
    if (issueCount) {
      counts = `이슈 ${issueCount}${changed ? ` · 변화 ${changed}` : ""}`;
    } else if (briefing.pipeline_status && briefing.pipeline_status !== "ok") {
      counts = "지연·확인 중";
    } else if (Number(briefing.below_floor_count || 0) > 0) {
      counts = `기준 미달 ${briefing.below_floor_count}건`;
    } else {
      counts = "생성된 브리핑이 없습니다";
    }
    return `<li class="${issueCount ? "" : "bt-quiet"}">
      <button type="button" data-go-date="${esc(briefing.date)}">
        <span class="bt-date">${esc(dateLabel(briefing.date))}</span>
        <span class="bt-headline">${esc(briefing.headline || "")}</span>
        <span class="bt-counts">${esc(counts)}</span>
      </button>
    </li>`;
  }).join("");
}

// 구역 번호는 화면에 실제로 선 구역을 센다. 조건부 구역이 늘면서 01 이 숨은 날
// 흐름 탭이 02 부터 시작했다 — 번호가 있는데 앞이 비면 뭔가 빠졌다고 읽힌다.
// HTML 의 숫자는 편집 순서를 적어 두는 용도로 남기고, 표시값만 여기서 고친다.
function renumberSections(viewId) {
  const view = document.getElementById(viewId);
  if (!view) return;
  let index = 0;
  for (const marker of view.querySelectorAll(".sec-no")) {
    const host = marker.closest("section");
    if (host && host.hidden) continue;
    marker.textContent = String(++index).padStart(2, "0");
  }
}

// ── 앞으로 30일 달력 ──────────────────────────────────────────────────────
//
// 흐름 탭은 뒤를 보는 화면이다. 그 끝에 앞을 보는 칸 하나를 둔다.
//
// 무엇이 칸에 서는가
// ------------------
// 기사 제목이 아니라 **그 날짜가 적힌 문장에서 뽑은 일정 이름**이다. 날짜는
// 절에서, 이름은 제목에서 따로 가져와 붙이면 "9월 1일 · 8월 25일 행사"가 된다.
// 짝을 맺는 일은 파이썬이 하고(event_calendar.py) 화면은 그 결과를 그린다.
//
// 왜 세 단으로 읽히는가
// ---------------------
// 칸은 좁고 근거는 길다. 이름만 놓으면 못 믿고, 문장을 다 놓으면 못 읽는다.
//   상시   이름          — 훑는 눈이 "무엇이 있나"에 답한다
//   마우스 근거 문장 원문 — "정말 그 날짜인가"에 답한다
//   클릭   출처·다른 보도 — "누가 그렇게 썼나"에 답한다
// 터치에는 hover 가 없으므로 탭은 곧바로 셋째 단으로 간다.
//
// 왜 빈 칸이 많은가
// -----------------
// 재료가 원래 드물다. 채우려고 정밀도를 낮추면 그것이 오류가 된다 — '9월 중'을
// 9월 1일로 적는 순간 한 칸에 다섯 건이 몰리고 그중 어느 것도 그날 일정이 아니다.
// 빈 칸은 고장이 아니라 사실이다. 달까지만 나온 일정은 격자 밖 목록으로 간다.
const CAL_WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];
// 한 칸에 세우는 칩. 넘치면 "+N" 으로 접는다. 파이썬은 창 안의 일정을 전부
// 실어 보내고(event_calendar.build), 몇 개까지 보일지는 칸 크기를 아는 여기서
// 정한다 — 상한을 양쪽에 두면 한쪽만 바뀌는 날 페이로드가 조용히 잘린다.
const CAL_MAX_CHIPS = 3;
const CAL_KIND_LABELS = { point: "예정", deadline: "마감", range: "기간" };

function calendarData() {
  return state.trend?.event_calendar || null;
}

// 요일은 UTC 자정 위에서 센다 — shiftDate 와 같은 이유다(그 함수 머리말).
function calWeekday(date) {
  return new Date(`${date}T00:00:00Z`).getUTCDay();
}

function calendarEventById(id) {
  return (calendarData()?.events || []).find(row => row.id === id) || null;
}

// 일정을 칸에 앉힌다.
//
// 기간은 **양끝에 선다** — 시작하는 날과 끝나는 날. 지나가는 칸을 물들이면
// 긴 입법예고 하나가 격자 대부분을 배경색으로 만든다. 반대로 끝만 찍으면
// 그날 시작하는 행사로 읽히고, 시작만 찍으면 마감일이 격자에서 사라진다.
// 그래서 둘 다 세우고, 각 칩이 자기가 어느 끝인지를 말한다.
//
// 이미 시작한 기간의 앞끝은 **창의 첫날**로 당긴다 — 시작일이 화면 밖이라고
// 빼면 진행 중인 일정이 통째로 사라진다.
function calendarLayout(calendar) {
  const byDay = new Map();
  const put = (day, event, role) => {
    if (day < calendar.start || day > calendar.end) return;
    if (!byDay.has(day)) byDay.set(day, []);
    byDay.get(day).push({ event, role });
  };
  for (const event of calendar.events || []) {
    const anchor = event.date < calendar.start ? calendar.start : event.date;
    put(anchor, event, event.kind === "range"
      ? (event.date < calendar.start ? "running" : "start") : "point");
    if (event.kind === "range" && event.end_date > anchor) put(event.end_date, event, "end");
  }
  return { byDay };
}

// 기간 칩이 자기가 어느 끝인지 말하는 말. 날짜 칸이 이미 '언제'를 말하므로
// 여기서는 '이 날짜가 그 일정의 무엇인가'만 짧게 얹는다.
const CAL_ROLE_TAILS = { start: "시작", running: "진행 중", end: "종료" };

function calendarChip(entry) {
  const event = entry.event ? entry.event : entry;
  const role = entry.role || "point";
  const kind = CAL_KIND_LABELS[event.kind] || "예정";
  const tail = CAL_ROLE_TAILS[role]
    ? `<span class="cal-until">${esc(CAL_ROLE_TAILS[role])}</span>` : "";
  // 화면에는 점과 이름만 남기고 종류·기간은 읽어 주는 쪽에만 붙인다 — 칸이
  // 좁아 글자를 늘릴 수 없지만, 소리로 듣는 사람에게 '9월 1일 예정'은 필요하다.
  return `<li><button type="button" class="cal-chip is-${esc(event.kind)}" data-cal-event="${esc(event.id)}">`
    + `<i class="cal-dot is-${esc(event.kind)}" aria-hidden="true"></i>`
    + `<span class="cal-chip-label">${esc(event.label)}</span>${tail}`
    + `<span class="sr-only"> · ${esc(kind)} · ${esc(calendarWhen(event))}</span>`
    + `</button></li>`;
}

// 같은 일정의 다른 표현. 칩이 폭에 져서 점만 남는 자리(좁은 화면)에서 이름을
// 대신 세운다. 칩과 달리 말줄임이 없다 — 이 줄이 이름의 마지막 자리다.
function calendarUpcomingRow(event) {
  const kind = CAL_KIND_LABELS[event.kind] || "예정";
  return `<li><button type="button" class="cal-up-row" data-cal-event="${esc(event.id)}">`
    + `<span class="cal-up-when">${esc(calendarWhen(event))}</span>`
    + `<span class="cal-up-kind"><i class="cal-dot is-${esc(event.kind)}" aria-hidden="true"></i>`
    + `${esc(kind)}</span>`
    + `<span class="cal-up-label">${esc(event.label)}</span>`
    + `</button></li>`;
}

// 목록도 격자처럼 재료가 늘면 길어진다. 전부 펴면 이 구역이 화면의 절반을
// 넘어가 아래 지난 브리핑까지 밀어낸다. timelineList() 와 같은 접기
// (앞 N건 + <details>)를 쓴다 — 이 파일에 이미 있는 '더 보기' 어법.
const CAL_UPCOMING_HEAD = 8;

function calendarUpcomingList(events) {
  const head = events.slice(0, CAL_UPCOMING_HEAD);
  const rest = events.slice(CAL_UPCOMING_HEAD);
  return `${head.map(calendarUpcomingRow).join("")}`
    + (rest.length
      ? `<li><details class="cal-up-more"><summary>${rest.length}건 더 보기</summary>`
        + `<ul>${rest.map(calendarUpcomingRow).join("")}</ul></details></li>`
      : "");
}

function calendarCell(day, calendar, entries) {
  const [, month, date] = day.split("-");
  const weekday = calWeekday(day);
  const shown = entries.slice(0, CAL_MAX_CHIPS);
  const folded = entries.length - shown.length;
  const classes = ["cal-cell"];
  if (day === calendar.start) classes.push("is-today");
  if (weekday === 0) classes.push("is-sun");
  if (weekday === 6) classes.push("is-sat");
  if (!entries.length) classes.push("is-quiet");
  // 창이 달을 넘으므로 1일과 첫날에는 달을 함께 적는다. 매 칸에 '9/'를 붙이면
  // 숫자가 두 배가 되고, 아예 안 붙이면 31 다음의 1 이 어느 달인지 사라진다.
  const stamp = (date === "01" || day === calendar.start)
    ? `${Number(month)}/${Number(date)}` : String(Number(date));
  // 일정이 있는 칸은 칸 전체가 그날 목록을 연다. 좁은 화면에서 칩이 점으로
  // 줄어 손가락보다 작아지기 때문인데, 넓은 화면에서도 칩 옆 빈자리를 눌러
  // 같은 곳으로 가는 것이 어긋나지 않는다 — 칩 클릭이 언제나 먼저 걸린다.
  const open = entries.length ? ` data-cal-day="${esc(day)}"` : "";
  return `<div class="${classes.join(" ")}"${open}>`
    + `<span class="cal-daynum">${esc(stamp)}`
    + `${day === calendar.start ? '<i class="cal-today">오늘</i>' : ""}</span>`
    + (entries.length
      ? `<ul class="cal-chips">${shown.map(calendarChip).join("")}`
        + (folded > 0
          ? `<li><button type="button" class="cal-more" data-cal-day="${esc(day)}">+${folded}</button></li>`
          : "")
        + `</ul>`
      : "")
    + `</div>`;
}

function calendarMonthLabel(month) {
  const [, part] = String(month || "").split("-");
  return `${Number(part)}월 중`;
}

function renderEventCalendar() {
  const section = document.getElementById("eventCalendar");
  if (!section) return;
  const calendar = calendarData();
  // 한 건도 없으면 통째로 내린다. 빈 격자 31칸은 '앞으로 아무 일도 없다'가
  // 아니라 고장으로 읽힌다 — 이 화면은 원문에 날짜가 적힌 것만 세우므로
  // 비는 날이 정상이지만, **전부** 비는 것은 재료가 끊긴 날의 모습이다.
  const hasRows = !!calendar
    && ((calendar.events || []).length || (calendar.month_notes || []).length);
  section.hidden = !calendar || !calendar.start || !calendar.end || !hasRows;
  if (section.hidden) return;

  const { byDay } = calendarLayout(calendar);
  const total = (calendar.events || []).length;
  document.getElementById("eventCalendarMeta").textContent =
    `${dateLabel(calendar.start)}–${dateLabel(calendar.end)} · 일정 ${total}건`;

  const head = CAL_WEEKDAYS.map((name, index) =>
    `<div class="cal-head${index === 0 ? " is-sun" : index === 6 ? " is-sat" : ""}">${name}</div>`).join("");
  const cells = [];
  for (let blank = 0; blank < calWeekday(calendar.start); blank += 1) {
    cells.push('<div class="cal-cell is-blank" aria-hidden="true"></div>');
  }
  let count = 0;
  for (let day = calendar.start; day <= calendar.end && count < 400; day = shiftDate(day, 1)) {
    cells.push(calendarCell(day, calendar, byDay.get(day) || []));
    count += 1;
  }
  while ((cells.length % 7) !== 0) {
    cells.push('<div class="cal-cell is-blank" aria-hidden="true"></div>');
  }
  document.getElementById("eventCalendarGrid").innerHTML = head + cells.join("");

  // 좁은 화면 전용 이름 목록. 격자와 같은 자료를 날짜순으로 편다 — 칩이 점으로
  // 줄어도 '무엇'이 화면에 남게 하는 자리다. 넓은 화면에서는 칩이 이미 이름을
  // 달고 있으므로 CSS 가 통째로 내린다(.cal-upcoming 기본값 display:none).
  // byDay 가 아니라 events 를 쓴다 — 기간이 양끝으로 두 번 서는 것은 격자의
  // 사정이고, 목록에서 같은 일정이 두 줄이면 건수가 거짓말을 한다.
  const dated = (calendar.events || []).slice()
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const upcoming = document.getElementById("eventCalendarUpcoming");
  upcoming.hidden = dated.length === 0;
  if (!upcoming.hidden) {
    document.getElementById("eventCalendarUpcomingList").innerHTML =
      calendarUpcomingList(dated);
  }

  const notes = calendar.month_notes || [];
  const strip = document.getElementById("eventCalendarMonths");
  strip.hidden = notes.length === 0;
  if (!strip.hidden) {
    document.getElementById("eventCalendarMonthList").innerHTML = notes.map(note =>
      `<li><span class="cal-month-when">${esc(calendarMonthLabel(note.month))}</span>`
      + `<span class="cal-month-label">${esc(note.label)}</span>`
      + (safeUrl(note.url)
        ? `<a href="${esc(safeUrl(note.url))}" target="_blank" rel="noopener">${esc(note.publisher || "출처")}</a>`
        : "")
      + `</li>`).join("");
  }
  hideCalendarPopover();
}

// ── 마우스를 올렸을 때: 근거 문장 ────────────────────────────────────────
//
// 팝오버는 하나만 만들어 옮겨 쓴다. 칩마다 만들면 칸 수만큼 노드가 늘고,
// 격자를 다시 그릴 때 떠 있던 조각이 남는다.
function calendarPopover() {
  let node = document.getElementById("calPopover");
  if (!node) {
    node = document.createElement("div");
    node.id = "calPopover";
    node.className = "cal-popover";
    node.setAttribute("role", "tooltip");
    node.hidden = true;
    document.getElementById("eventCalendar").appendChild(node);
  }
  return node;
}

function calendarWhen(event) {
  return event.kind === "range"
    ? `${dateLabel(event.date)} ~ ${dateLabel(event.end_date)}`
    : dateLabel(event.date);
}

function showCalendarPopover(button) {
  const event = calendarEventById(button.dataset.calEvent);
  if (!event) return;
  const node = calendarPopover();
  // 같은 칩이면 그대로 둔다 — 칩 안에서 마우스가 움직일 때마다 다시 그리면
  // 자리를 다시 재느라 팝오버가 떤다.
  if (!node.hidden && node.dataset.for === button.dataset.calEvent) return;
  node.dataset.for = button.dataset.calEvent;
  // 공식 일정은 주최·장소가 근거 문장보다 먼저 궁금하다 — 있으면 그것을 얹는다.
  const where = [event.time, event.host, event.place].filter(Boolean).join(" · ");
  node.innerHTML = `<p class="cal-pop-when">${esc(calendarWhen(event))}`
    + `<span>${esc(CAL_KIND_LABELS[event.kind] || "예정")}</span>`
    + `${event.origin === "official" ? '<b class="cal-official">공식</b>' : ""}</p>`
    + `<p class="cal-pop-label">${esc(event.label)}</p>`
    + `${where ? `<p class="cal-pop-where">${esc(where)}</p>` : ""}`
    + `<p class="cal-pop-clause">${esc(event.clause)}</p>`
    + `<p class="cal-pop-source">${esc(event.publisher || "")}`
    + `${event.source_count > 1 ? ` · 근거 ${event.source_count}건` : ""}`
    + ` · 눌러서 출처 보기</p>`;
  node.hidden = false;
  const section = document.getElementById("eventCalendar");
  const base = section.getBoundingClientRect();
  const chip = button.getBoundingClientRect();
  const left = Math.min(Math.max(chip.left - base.left, 0),
                        Math.max(base.width - node.offsetWidth, 0));
  node.style.left = `${left}px`;
  // 아래에 자리가 없으면 칩 위로 올린다 — 마지막 주 칸에서 잘리지 않게.
  const below = chip.bottom - base.top + 6;
  const above = chip.top - base.top - node.offsetHeight - 6;
  const overflows = chip.bottom + node.offsetHeight + 12 > window.innerHeight;
  node.style.top = `${overflows && above > 0 ? above : below}px`;
}

function hideCalendarPopover() {
  const node = document.getElementById("calPopover");
  if (node) node.hidden = true;
}

// ── 눌렀을 때: 출처까지 ──────────────────────────────────────────────────
//
// 이슈 다이얼로그를 쓰지 않는다. 일정을 말하는 기사는 대개 브리핑에 선정되지
// 않은 공지·예고 기사라 열 이슈가 없다. 그래서 이 창은 스스로 근거를 갖고,
// 이슈가 있을 때만 그리로 건넨다.
// 공식 일정만 갖는 칸. 기사에서 캐낸 일정에는 주최·장소가 거의 없고, 기관
// 공지에는 거의 언제나 있다 — 있는 것만 줄로 세운다(빈 칸을 '-'로 채우면
// 없는 정보가 있는 것처럼 보인다).
function calendarFacts(event) {
  const rows = [["시간", event.time], ["주최", event.host], ["장소", event.place]]
    .filter(([, value]) => value);
  if (!rows.length) return "";
  return `<dl class="cal-detail-facts">${rows.map(([name, value]) =>
    `<dt>${esc(name)}</dt><dd>${esc(value)}</dd>`).join("")}</dl>`;
}

function calendarEventBlock(event) {
  const sources = (event.sources || []).filter(row => safeUrl(row.url));
  const official = event.origin === "official";
  // 근거의 성질을 문장으로 밝힌다. 두 경로는 검증 방법이 달라서, 같은 문구로
  // 뭉뚱그리면 독자가 '기사에서 읽은 날짜'와 '기관이 공지한 날짜'를 못 가른다.
  const note = official
    ? "기관이 공지한 일정입니다. 관심 분야·중요도를 확인해 실었습니다."
    : "기사에 적힌 문장 그대로입니다. 날짜는 이 문장에서 다시 확인했습니다.";
  return `<article class="cal-detail">
    <p class="cal-detail-when">${esc(calendarWhen(event))}<span>${esc(CAL_KIND_LABELS[event.kind] || "예정")}</span>${
      official ? '<b class="cal-official">공식</b>' : ""}</p>
    <h3>${esc(event.label)}</h3>
    ${calendarFacts(event)}
    <p class="cal-detail-clause">${esc(event.clause)}</p>
    <p class="cal-detail-note">${esc(note)}</p>
    ${sources.length ? `<ul class="cal-detail-sources">${sources.map(row =>
      `<li><a href="${esc(safeUrl(row.url))}" target="_blank" rel="noopener">${esc(row.title)}</a>`
      + `<small>${esc(row.publisher || "")}`
      + `${row.source_kind === "official" ? " · 공식 공지" : ""}</small></li>`).join("")}</ul>` : ""}
    ${event.first_seen ? `<p class="cal-detail-seen">최초 확인 ${esc(dateLabel(event.first_seen))}</p>` : ""}
    ${event.issue_id ? `<p class="cal-detail-issue"><button type="button" data-cal-issue="${esc(event.issue_id)}">이 사건의 이슈 상세 보기</button></p>` : ""}
  </article>`;
}

function openCalendarDialog(events, heading) {
  if (!events.length) return;
  const dialog = document.getElementById("calendarDialog");
  document.getElementById("calendarDialogContent").innerHTML =
    `<h2 id="calendarDialogTitle" class="cal-dialog-title">${esc(heading)}</h2>`
    + events.map(calendarEventBlock).join("");
  hideCalendarPopover();
  if (!dialog.open) dialog.showModal();
}

function handleCalendarAction(event) {
  const issue = event.target.closest("[data-cal-issue]");
  if (issue) {
    document.getElementById("calendarDialog").close();
    openIssueDialog(issue.dataset.calIssue);
    return;
  }
  const chip = event.target.closest("[data-cal-event]");
  if (chip) {
    const row = calendarEventById(chip.dataset.calEvent);
    if (row) openCalendarDialog([row], calendarWhen(row));
    return;
  }
  const more = event.target.closest("[data-cal-day]");
  if (more) {
    const calendar = calendarData();
    if (!calendar) return;
    const entries = calendarLayout(calendar).byDay.get(more.dataset.calDay) || [];
    // 같은 기간의 양끝이 한 칸에 설 일은 없지만(끝이 앞끝과 다를 때만 세운다)
    // 목록을 만들 때 한 번 더 접는다 — 같은 일정이 두 줄로 서면 창이 거짓말한다.
    const rows = [];
    for (const entry of entries) {
      if (!rows.some(row => row.id === entry.event.id)) rows.push(entry.event);
    }
    openCalendarDialog(rows, `${dateLabel(more.dataset.calDay)} 일정 ${rows.length}건`);
  }
}

// ── 워드 클라우드 ────────────────────────────────────────────────────────
//
// 기간 토글을 따르는 그림 한 장. 재료는 키워드 표와 **같은** 집계다 — 두 곳이
// 각자 세면 같은 화면에서 다른 수가 나온다.
//
// 크기는 언급 수, 색은 변화. 두 축을 같이 얹는 이유는 표가 이미 순위를 주기
// 때문이다: 순위를 그림으로 한 번 더 그리면 자리만 먹고 새로 아는 것이 없다.
//
// 자리잡기
// --------
// 처음에는 flex-wrap 으로 흘려 놓았다. 그러면 낱말이 줄글처럼 서서 큰 것과 작은
// 것이 같은 줄에 끼고, 오른쪽 끝이 들쭉날쭉해 '구름'이 아니라 태그 목록으로
// 읽힌다. 그래서 실제로 **싼다**: 큰 낱말부터 가운데에 놓고 아르키메데스 나선을
// 따라 밖으로 감으면서 겹치지 않는 첫 자리에 세운다.
//
// 무작위는 쓰지 않는다. 같은 데이터면 같은 그림이 나와야 새로고침 전후를 비교할
// 수 있다 — 흔한 구름들이 매번 달라 보이는 이유가 난수이고, 그건 볼거리이지
// 읽을거리가 아니다.
const WORD_CLOUD_MAX = 40;
// 셋 미만은 구름이 아니라 낱말이다. 표가 이미 그 말을 하고 있다.
const WORD_CLOUD_MIN_WORDS = 3;
const WORD_CLOUD_GAP = 9;             // 낱말 사이 최소 간격(px)
// 나선을 눕히는 비율의 한계. 실제 값은 판 모양에서 뽑는다(wordCloudAspect) —
// 고정값으로 감으면 넓은 판에서 가운데만 차고 양옆이 빈다(실측 1240px 판에서
// 낱말이 가운데 730px 안에만 섰다). 반대로 좁은 판에서는 세워야 낱말이 덜 빠진다.
const WORD_CLOUD_ASPECT_MIN = 1.1;
const WORD_CLOUD_ASPECT_MAX = 4;
const WORD_CLOUD_ASPECT_UNIT = 320;
const WORD_CLOUD_STEP_ANGLE = 0.2;
const WORD_CLOUD_STEP_RADIUS = 0.8;
const WORD_CLOUD_MAX_RADIUS = 1200;
// 판이 세로로 무한정 자라지 않게 잡는 선. 넘으면 작은 낱말부터 뺀다.
const WORD_CLOUD_MAX_HEIGHT = 420;
const WORD_CLOUD_MIN_HEIGHT = 150;
// 색에 얹는 기호 — 키워드 표의 상태 배지(KEYWORD_STATUS)와 같은 어휘를 쓴다.
// flat 은 기호를 붙이지 않는다: 여기 없다는 것 자체가 '비교해도 그대로'라는 말.
const WORD_CLOUD_ICON = { new: "●", up: "▲", down: "▼" };

// 이 판이 지금 무엇을 그리고 있는지. 크기를 바꾸면 글자 크기와 낱말 수가 함께
// 달라져야 하므로, 다시 그릴 재료를 들고 있는다.
let wordCloudState = { rows: [], prevLabel: "", nowLabel: "" };

// '신규'에 강조색을 붙이는 문턱. 2건짜리 새 말은 새로 생긴 잡음이지 신호가
// 아니고, 그런 것까지 칠하면 40개 중 14개가 강조색이 된다(실측 최근 7일).
// 그러면 강조가 배경이 되어 정작 크게 새로 올라온 말이 묻힌다.
const WORD_CLOUD_NEW_SHARE = 0.12;
const WORD_CLOUD_NEW_MIN = 3;

function wordCloudNewFloor(rows) {
  const top = Math.max(...rows.map(row => row.now));
  return Math.max(WORD_CLOUD_NEW_MIN, Math.ceil(top * WORD_CLOUD_NEW_SHARE));
}

function wordCloudTone(row, newFloor = WORD_CLOUD_NEW_MIN) {
  if (row.isNew && row.now >= newFloor) return "new";
  if ((row.delta || 0) > 0) return "up";
  if ((row.delta || 0) < 0) return "down";
  return "flat";
}

// 구름은 표보다 넓게 본다. 빌드가 tag_cloud(40개)를 따로 내주지만, 그 키가 없는
// 옛 trend.json 에서는 표와 같은 재료로 내려앉는다 — 12개짜리 성긴 구름이라도
// 빈 화면보다는 낫고, 다음 빌드에서 저절로 넓어진다.
function wordCloudRows() {
  const cloud = periodData()?.tag_cloud;
  if (!Array.isArray(cloud) || !cloud.length) return keywordRows();
  return cloud.map(row => ({
    tag: row.tag, now: row.count || 0, prev: row.previous_count,
    delta: row.delta, isNew: Boolean(row.new),
  }));
}

// 글자 크기와 낱말 수는 판 너비가 정한다. 고정값으로 두면 좁은 화면에서 40개가
// 열 줄로 무너지고, 넓은 화면에서는 가운데에 작게 뭉친다.
function wordCloudFit(width) {
  const max = Math.max(20, Math.min(44, Math.round(width / 13)));
  return {
    max,
    min: Math.max(11, Math.round(max * 0.34)),
    limit: width < 480 ? 20 : width < 760 ? 28 : WORD_CLOUD_MAX,
  };
}

// 제곱근으로 민다. 선형이면 1위가 나머지를 눌러 화면이 낱말 하나가 된다.
function wordCloudSizer(rows, fit) {
  const counts = rows.map(row => row.now);
  const top = Math.sqrt(Math.max(...counts));
  const floor = Math.sqrt(Math.min(...counts));
  const span = top - floor;
  return count => (span <= 0
    ? (fit.min + fit.max) / 2
    : fit.min + ((Math.sqrt(count) - floor) / span) * (fit.max - fit.min));
}

function wordCloudAspect(width) {
  return Math.max(WORD_CLOUD_ASPECT_MIN,
    Math.min(WORD_CLOUD_ASPECT_MAX, width / WORD_CLOUD_ASPECT_UNIT));
}

// 겹치지 않는 첫 자리를 나선에서 찾는다. 못 찾으면 null — 그 낱말은 빠진다.
function wordCloudSpot(item, placed, aspect) {
  const hits = rect => placed.some(other =>
    rect.x < other.x + other.w && rect.x + rect.w > other.x
    && rect.y < other.y + other.h && rect.y + rect.h > other.y);
  let angle = 0;
  let radius = 0;
  while (radius < WORD_CLOUD_MAX_RADIUS) {
    const rect = {
      x: Math.cos(angle) * radius * aspect - item.w / 2,
      y: Math.sin(angle) * radius - item.h / 2,
      w: item.w, h: item.h,
    };
    if (!hits(rect)) return rect;
    angle += WORD_CLOUD_STEP_ANGLE;
    radius += WORD_CLOUD_STEP_RADIUS;
  }
  return null;
}

// 재기와 놓기를 각각 한 번씩만 한다. 번갈아 하면 낱말마다 리플로가 난다.
function packWordCloud(box) {
  const nodes = [...box.querySelectorAll(".word-cloud-item")];
  if (!nodes.length) return false;
  const width = box.clientWidth;
  if (!width) return false;

  const items = nodes.map(node => ({
    node,
    w: node.offsetWidth + WORD_CLOUD_GAP,
    h: node.offsetHeight + WORD_CLOUD_GAP,
  }));

  const aspect = wordCloudAspect(width);
  const placed = [];
  const laid = [];
  for (const item of items) {
    const spot = wordCloudSpot(item, placed, aspect);
    if (!spot) { item.node.hidden = true; continue; }
    placed.push(spot);
    laid.push({ node: item.node, spot });
  }
  if (!laid.length) return false;

  // 판 밖으로 나가거나 너무 높아진 낱말은 뺀다. 큰 것부터 놓았으므로 뒤에서부터
  // 지우면 언제나 덜 중요한 쪽이 빠진다.
  const half = width / 2;
  let kept = laid.filter(({ spot }) => spot.x >= -half && spot.x + spot.w <= half);
  while (kept.length > WORD_CLOUD_MIN_WORDS) {
    const top = Math.min(...kept.map(({ spot }) => spot.y));
    const bottom = Math.max(...kept.map(({ spot }) => spot.y + spot.h));
    if (bottom - top <= WORD_CLOUD_MAX_HEIGHT) break;
    kept.pop();
  }
  const visible = new Set(kept.map(({ node }) => node));
  for (const { node } of laid) node.hidden = !visible.has(node);
  if (!kept.length) return false;

  const top = Math.min(...kept.map(({ spot }) => spot.y));
  const bottom = Math.max(...kept.map(({ spot }) => spot.y + spot.h));
  const height = Math.max(WORD_CLOUD_MIN_HEIGHT, Math.ceil(bottom - top));
  for (const { node, spot } of kept) {
    node.style.left = `${(half + spot.x + WORD_CLOUD_GAP / 2).toFixed(1)}px`;
    node.style.top = `${(spot.y - top + WORD_CLOUD_GAP / 2).toFixed(1)}px`;
  }
  box.style.height = `${height}px`;
  box.classList.add("is-packed");
  return true;
}

// 재료는 그대로 두고 판만 다시 그린다. 창 크기가 바뀌거나, 숨어 있던 흐름 탭이
// 처음 화면에 설 때(그때까지 clientWidth 는 0 이다) 다시 불린다.
function paintWordCloud() {
  const box = document.getElementById("wordCloud");
  const section = document.getElementById("trendWordCloud");
  if (!box || !section || section.hidden) return;
  const width = box.clientWidth;
  if (!width) return;

  const fit = wordCloudFit(width);
  const rows = wordCloudState.rows.slice(0, fit.limit);
  if (rows.length < WORD_CLOUD_MIN_WORDS) return;
  const sizeOf = wordCloudSizer(rows, fit);
  const newFloor = wordCloudNewFloor(rows);
  const prevLabel = wordCloudState.prevLabel;

  box.classList.remove("is-packed");
  box.style.height = "";
  box.innerHTML = rows.map(row => {
    const change = row.prev == null ? ""
      : row.isNew ? ` · ${prevLabel}에는 없던 말`
        : ` · ${prevLabel} ${row.prev}건`;
    const tone = wordCloudTone(row, newFloor);
    // 색만으로는 위·아래·보합이 잘 구분되지 않는다는 지적 — 색은 그대로 두고
    // (신규 강조색은 화면당 3회 이하로 쓴다는 규칙이 있다) 낱말 자체에 작은
    // 기호를 붙여 색 없이도 구분되게 한다. 보합에는 붙이지 않는다.
    const badge = WORD_CLOUD_ICON[tone]
      ? `<span class="word-cloud-badge" aria-hidden="true">${WORD_CLOUD_ICON[tone]}</span>` : "";
    // 이름은 그림이 아니라 말로 준다 — 크기와 색이 말하는 것을 그대로 적는다.
    return `<button type="button" class="word-cloud-item ${tone}"
      data-keyword="${esc(row.tag)}" style="font-size:${sizeOf(row.now).toFixed(1)}px"
      title="${esc(row.tag)} · ${row.now}건${esc(change)}"
      aria-label="${esc(row.tag)} ${row.now}건${esc(change)} — 근거 보기"
      ><span class="word-cloud-word">${badge}${esc(row.tag)}</span><span class="word-cloud-count">${row.now}</span></button>`;
  }).join("");
  packWordCloud(box);
}

function renderWordCloud() {
  const section = document.getElementById("trendWordCloud");
  if (!section) return;
  const rows = wordCloudRows().filter(row => row.now > 0)
    .sort((a, b) => b.now - a.now || a.tag.localeCompare(b.tag))
    .slice(0, WORD_CLOUD_MAX);
  section.hidden = !state.meta?.trend_ready || rows.length < WORD_CLOUD_MIN_WORDS;
  if (section.hidden) return;

  wordCloudState = {
    rows,
    prevLabel: previousPeriodLabel(),
    nowLabel: periodLabel(),
  };

  // '비교 가능한가'는 낱말 하나하나의 사정이 아니라 이 기간 전체의 사실이다.
  // 키워드 표(comparisonModeFor)와 같은 소스(pdata.previous_period_complete)
  // 하나를 공유한다 — 어느 한쪽만 바뀌면 같은 기간을 두고 표는 "비교됨",
  // 구름은 "비교 안 됨"으로 갈라질 수 있었다.
  const comparable = comparisonModeFor(periodData());
  document.getElementById("wordCloudMeta").textContent = comparable
    ? `${periodLabel()} · 크기는 언급 수, 색은 ${previousPeriodLabel()} 대비 변화`
    : `${periodLabel()} · 크기는 언급 수`;
  // 범례는 색이 무슨 말인지 아는 사람에게만 그림이 되지 않게 한다. 비교 구간이
  // 없는 기간에는 색이 아무 말도 하지 않으므로 범례도 내린다.
  const legend = document.getElementById("wordCloudLegend");
  if (legend) legend.hidden = !comparable;

  // 해석 문장. 그림만 두면 "그래서 무엇을 봐야 하나"가 안 남는다.
  // 비교 불가 기간에는 신규·증가·감소 배지가 전부 사라지는데, 그 이유를
  // 말하지 않으면 '방금까지 있던 상태가 없어졌다'로 읽힌다.
  // 키워드 표가 이미 같은 사유를 말하는 문장과 같은 어법을 쓴다.
  const biggest = rows[0];
  const newFloor = wordCloudNewFloor(rows);
  const fresh = rows.filter(row => row.isNew && row.now >= newFloor)
    .slice(0, 3).map(row => row.tag);
  document.getElementById("wordCloudInterpretation").textContent = !comparable
    ? `${previousPeriodLabel()} 전체가 archive에 아직 축적되지 않아 ${periodLabel()}은 언급 수만 표시합니다. `
      + `데이터가 쌓이면 신규·증가·감소 표시가 자동으로 나타납니다.`
    : fresh.length
      ? `${periodLabel()}에는 '${biggest.tag}' 언급이 ${biggest.now}건으로 가장 많았고, `
        + `새로 올라온 말은 ${fresh.join(" · ")}입니다.`
      : `${periodLabel()}에는 '${biggest.tag}' 언급이 ${biggest.now}건으로 가장 많았습니다.`;

  paintWordCloud();
}

function renderTrend() {
  renderTrendTopicFlow();
  renderTrendAi();
  renderWeeklyReport();
  renderInsights();
  renderTrendReadiness();
  renderPeriodTimeline();
  // 지난 브리핑은 트렌드 집계 준비 여부와 무관하다 — 이른 return 앞에서 그린다.
  renderBriefingTimeline();
  // 워드 클라우드는 번호가 붙은 구역이라 renumberSections 앞에서 hidden 이 정해져야
  // 한다. 그러지 않으면 숨은 구역이 번호를 한 칸 먹는다.
  renderWordCloud();
  // 달력도 번호가 붙은 구역이다. 재료가 없으면 스스로 내려가고, 그때 '지난
  // 브리핑'이 앞 번호로 당겨진다 — 빈 번호가 남지 않게 하는 것이 renumberSections.
  renderEventCalendar();
  // 번호가 붙은 구역은 전부 위에서 결정됐다 — 아래 정량 블록에는 sec-no 가 없으므로
  // trend_ready 조기 return 앞에서 매긴다.
  renumberSections("view-trend");
  if (!state.meta?.trend_ready) return;
  renderKeywordTable();
  renderCountryMap();
  const countryRows = periodData()?.countries || state.trend.countries_30d || [];
  bars(document.getElementById("countryBars"), countryRows, row => COUNTRY_LABELS[row.country] || row.country);
  const topCountry = countryRows[0];
  document.getElementById("countryInterpretation").textContent = topCountry
    ? `${periodLabel()}에는 ${COUNTRY_LABELS[topCountry.country] || topCountry.country} 관련 선정 사건이 ${topCountry.count}건으로 가장 많았습니다.`
    : "국가별로 비교할 이슈가 아직 충분하지 않습니다.";
  renderSlopeGraph();
}

function clearBriefingFilters() {
  state.region = "전체";
  state.topic = "전체";
  // 홈 필터 바는 목차형 개편에서 걷혔다 — 요소가 없으면 건너뛴다.
  const topicSel = document.getElementById("topicSel");
  if (topicSel) topicSel.value = "전체";
  const regionTabs = document.getElementById("regionTabs");
  if (regionTabs) setPressed(regionTabs, regionTabs.querySelector('[data-region="전체"]'));
  renderBriefing();
  syncUrl();
}

function clearArchiveFilters() {
  state.archiveQuery = "";
  state.archiveEntity = "";
  state.archiveRegion = "전체";
  state.archiveTopic = "전체";
  state.archiveDomain = "";
  state.archiveField = "all";
  state.archivePeriod = "all";
  state.archiveVerification = "전체";
  document.getElementById("globalSearch").value = "";
  document.getElementById("archiveRegion").value = "전체";
  document.getElementById("archiveTopic").value = "전체";
  document.getElementById("archiveVerification").value = "전체";
  setPressed(document.getElementById("archivePeriod"), document.querySelector('#archivePeriod [data-period="all"]'));
  renderArchiveSearch(true);
  syncUrl();
}

// 허브·엔티티 헤더의 클릭은 필터 조작이지 이슈 액션이 아니다 — handleIssueAction
// 위임 목록에 넣지 않고 따로 받는다. 규칙: 허브에서 무엇을 고르면 **그 필터
// 하나만 선 깨끗한 결과**에서 시작한다(교집합은 그 뒤 사용자가 쌓는 것).
function handleHubAction(event) {
  // 팔로우 토글은 필터 조작이 아니다 — 리셋 없이 처리하고 끝낸다.
  const followToggle = event.target.closest("[data-follow-toggle]");
  if (followToggle) { toggleFollow(followToggle.dataset.followToggle); return; }
  const entityChip = event.target.closest("[data-hub-ent]");
  // 주제 칩은 허브에서 뺐지만 엔티티 헤더의 '자주 함께 등장한 주제'가 계속 쓴다.
  const topicChip = event.target.closest("[data-hub-topic]");
  const clearEntity = event.target.closest("[data-clear-entity]");
  if (!entityChip && !topicChip && !clearEntity) return;
  state.archiveQuery = "";
  state.archiveEntity = "";
  state.archiveRegion = "전체";
  state.archiveTopic = "전체";
  state.archiveDomain = "";
  state.archiveField = "all";
  state.archivePeriod = "all";
  state.archiveVerification = "전체";
  document.getElementById("globalSearch").value = "";
  document.getElementById("archiveRegion").value = "전체";
  document.getElementById("archiveTopic").value = "전체";
  document.getElementById("archiveVerification").value = "전체";
  setPressed(document.getElementById("archivePeriod"), document.querySelector('#archivePeriod [data-period="all"]'));
  if (entityChip) state.archiveEntity = entityChip.dataset.hubEnt;
  if (topicChip) {
    state.archiveTopic = topicChip.dataset.hubTopic;
    document.getElementById("archiveTopic").value = state.archiveTopic;
  }
  renderArchiveSearch(true);
  syncUrl("push");
  scrollToPageTop();
}

/* ── 장기 스토리 (Beta) ───────────────────────────────────────────────────
   기존 "탐색" 화면(archiveScope === "stories")은 그대로 둔다. 그쪽 목록의
   항목은 이슈이고 여기 항목은 그 이슈들을 여러 주에 걸쳐 하나로 묶은 상위
   객체라, 같은 목록에 섞으면 단위가 다른 두 가지가 한 줄씩 번갈아 선다.

   빌드가 `data/threads.json` 을 만들고, 그 파일이 스스로 "지금 보여도 되는가"를
   들고 온다. 화면은 그 판정을 믿되 **한 번 더 잰다** — 배포가 멈춰 낡은 파일이
   CDN 에 남는 경우는 빌드 시점 판정이 못 잡기 때문이다. */

// 빌드가 계약을 바꾸면 이 화면은 뜨지 않는다. 모르는 모양을 그리려 애쓰는 것보다
// 안 그리는 쪽이 안전하다 — 계약을 올릴 때 이 상수도 같이 올린다.
//
// v2 (2026-09-20): 행마다 `source_event_id`·`evidence_hashes`·`date_kind` 가
// 늘었다. **더하기만 했다** — 이 화면이 읽는 `event_id`·`title`·`date`·
// `relation_label` 은 의미까지 그대로라, 여기서 그리는 것은 달라지지 않는다.
// 늘어난 칸을 쓰는 것은 카드 쪽이다(사건마다 자기 근거만 인용하게 하려고).
// (2026-09-24) 흐름 행에 `stages`(사건 안의 단계: 날짜·제목·해시)가 더해졌다. 역시
// 더하기만 했다 — 옛 칸은 뜻 그대로고, 화면은 stages 가 있으면 단계별로 펼친다.
const THREAD_CONTRACT = "thread-web-v2";

function longTermVisible(payload, nowMs = Date.now()) {
  if (!payload || typeof payload !== "object") return false;
  if (String(payload.version || "") !== THREAD_CONTRACT) return false;
  if (payload.visible !== true) return false;
  if (!Array.isArray(payload.threads) || payload.threads.length === 0) return false;
  // 빌드가 적어 둔 유효기한. 정기 빌드가 멈춘 채 배포본만 남아 있으면 여기서
  // 걸린다 — 서버 판정은 그 파일이 만들어지던 순간의 사실일 뿐이다.
  const hideAfter = Date.parse(String(payload.hide_after || ""));
  if (Number.isFinite(hideAfter) && nowMs > hideAfter) return false;
  return true;
}

function longTermReady() {
  return longTermVisible(state.threads);
}

function longTermThreads() {
  return (state.threads?.threads || []);
}

// 흡수된 스토리의 옛 주소로 들어온 링크를 살아 있는 쪽으로 넘긴다.
function resolveThreadId(threadId) {
  const redirects = state.threads?.redirects || {};
  const seen = new Set();
  let current = String(threadId || "");
  while (current && redirects[current] && !seen.has(current)) {
    seen.add(current);
    current = redirects[current];
  }
  return current;
}

function longTermSorted() {
  const rows = longTermThreads().slice();
  const byRecent = (a, b) => String(b.last_seen).localeCompare(String(a.last_seen))
    || (b.event_count - a.event_count);
  if (state.longTermSort === "span") {
    rows.sort((a, b) => (b.lifespan_days || 0) - (a.lifespan_days || 0) || byRecent(a, b));
  } else if (state.longTermSort === "events") {
    rows.sort((a, b) => (b.event_count - a.event_count) || byRecent(a, b));
  } else {
    rows.sort(byRecent);
  }
  return rows;
}

// 기간은 아래 흐름 행이 보이는 날짜와 **같은 축**에서 잰다. 행이 보도일로 서는데
// 머리만 브리핑 첫 등장일이면 첫 행이 8월 7일인데 기간은 8월 8일부터라고 적힌다.
// 흐름이 없는 옛 계약에서만 스토리의 브리핑 기간으로 물러난다.
function threadPeriodText(thread) {
  const dates = threadFlowRows(thread.flow || []).map(row => row.date).filter(Boolean).sort();
  const first = dates[0] || thread.first_seen;
  const last = dates[dates.length - 1] || thread.last_seen;
  const span = dates.length
    ? Math.round((Date.parse(`${last}T00:00:00Z`) - Date.parse(`${first}T00:00:00Z`)) / 86400000)
    : thread.lifespan_days;
  const days = Number.isFinite(span) ? `${span}일` : "기간 미상";
  return `${dateLabel(first)} – ${dateLabel(last)} · ${days}`;
}

function threadChips(thread) {
  // 호기가 가장 좁은 신호다. 먼저 세우고 엔티티는 뒤에 둔다.
  const chips = [
    ...(thread.unit_labels || []).map(label => ({ label, kind: "unit" })),
    ...(thread.entity_labels || []).map(label => ({ label, kind: "entity" })),
  ].slice(0, 6);
  if (!chips.length) return "";
  return `<div class="longterm-chips">${chips.map(chip =>
    `<span class="topic-chip${chip.kind === "unit" ? " chip-unit" : ""}">${esc(chip.label)}</span>`).join("")}</div>`;
}

// 일정은 호기로 맞은 것과 발전소로 맞은 것의 무게가 다르다. 호기는 한 대상만
// 가리키지만 발전소는 "월성 어딘가"라서, 월성 1호기 이야기에 월성 2·3·4호기의
// 일정이 붙을 수 있다. 지우지 않고 **약한 쪽이라고 적는다** — 데이터는 맞고
// 확신의 크기만 다르다.
function threadMilestone(thread) {
  const milestone = thread.next_milestone;
  if (!milestone || !milestone.date) return "";
  const weak = milestone.matched_by !== "unit";
  const label = String(milestone.label || milestone.title || "").trim();
  return `<p class="longterm-milestone${weak ? " is-weak" : ""}">
    <strong>${weak ? "같은 발전소 일정" : "다음 관전점"}</strong>
    <span>${esc(dateLabel(milestone.date))}</span>
    <span>${esc(label)}</span></p>`;
}

// 사건을 열 수 있는가. 스토리는 사건을 **기록**으로 들고 있지만 카탈로그는
// 흡수·정리로 그 id 를 놓을 수 있다(2026-09-19 실측: 링크 263개 중 25개가 그렇다.
// 그중 4개는 원장 별칭표로 되살아난다). 누르면 아무 일도 안 일어나는 버튼은
// 고장으로 읽히므로, 열 수 있을 때만 버튼으로 낸다. 나머지는 스토리가 적어 둔
// 제목·날짜를 글자로 남긴다 — 기록을 지우지는 않는다.
function threadEventOpenable(event) {
  return Boolean(currentIssueById(event.event_id));
}

// 흐름 — **시간순**으로 "어떻게 여기까지 왔나". 카드 제목이 이미 최신 사건의
// 이름을 걸고 있어서(thread_web 이 members[-1] 을 쓴다) "지금 어디까지 왔나"는
// 머리에서 답이 끝난다. 그래서 본문은 처음부터 읽는 쪽으로 둔다 — 착수 → 보류
// → 결정이 위에서 아래로 읽혀야 흐름이다.
//
// 이음매의 말은 `thread_judge` 가 그 쌍을 보고 고른 관계뿐이다. 판정이 없는
// 자리는 화살표만 남는다. '관련' 같은 말로 채우면 화면이 없는 근거를 주장한다.
function threadFlow(thread) {
  const steps = thread.flow || [];
  if (!steps.length) return threadTimeline(thread);
  // 이슈 상세와 같은 펼침을 쓴다(threadFlowRows) — 한 사실을 두 모양으로 그리지 않는다.
  return `<ol class="timeline longterm-timeline longterm-flow">${threadFlowRows(steps).map(row => `<li>
    <div class="timeline-date"><span>${esc(dateLabel(row.date))}</span></div>
    <div class="timeline-copy">
      ${threadEventOpenable(row.step)
        ? `<button type="button" class="longterm-event" data-thread-event="${esc(row.step.event_id)}">${esc(row.title)}</button>`
        : `<span class="longterm-event is-closed" title="이 사건은 현재 이슈 목록에 없습니다">${esc(row.title)}</span>`}
      ${row.isLast ? "" : `<p class="longterm-relation"><span aria-hidden="true">↓</span>${
        row.relationLabel ? ` ${esc(row.relationLabel)}` : ""}</p>`}
    </div>
  </li>`).join("")}</ol>`;
}

function threadTimeline(thread) {
  const events = thread.events || [];
  if (!events.length) return "";
  return `<ol class="timeline longterm-timeline">${events.map(event => `<li>
    <div class="timeline-date"><span>${esc(dateLabel(event.date))}</span></div>
    <div class="timeline-copy">
      ${threadEventOpenable(event)
        ? `<button type="button" class="longterm-event" data-thread-event="${esc(event.event_id)}">${esc(event.title)}</button>`
        : `<span class="longterm-event is-closed" title="이 사건은 현재 이슈 목록에 없습니다">${esc(event.title)}</span>`}
      ${event.briefing_count > 1 ? `<small>브리핑 ${event.briefing_count}회</small>` : ""}
    </div>
  </li>`).join("")}</ol>`;
}

// 범위 밖 호기를 적는다. 자동 군집을 정직하게 보이는 자리다 — 같은 발전소의
// 다른 호기는 어떤 기사를 경유해도 이 이야기가 아니라는 거부권이 실제로 서 있다.
function threadScope(thread) {
  const excluded = thread.excluded_unit_labels || [];
  if (!excluded.length) return "";
  return `<p class="longterm-scope">범위 밖 <span>${excluded.map(esc).join(" · ")}</span></p>`;
}

function threadCard(thread) {
  return `<article class="longterm-card" id="${esc(thread.thread_id)}">
    <div class="longterm-card-head">
      <p class="longterm-period">${esc(threadPeriodText(thread))}</p>
      <span class="longterm-count">사건 ${(thread.events || []).length}건</span>
    </div>
    <h2><button type="button" class="longterm-title" data-thread="${esc(thread.thread_id)}">${esc(thread.title)}</button></h2>
    ${threadChips(thread)}
    ${threadFlow(thread)}
    ${threadMilestone(thread)}
    ${threadScope(thread)}
  </article>`;
}

function renderLongTerm() {
  const list = document.getElementById("longTermList");
  const more = document.getElementById("longTermMore");
  const meta = document.getElementById("longTermMeta");
  const note = document.getElementById("longTermNote");
  const backAll = document.getElementById("longTermAll");
  if (!list) return;
  if (!longTermReady()) {
    list.innerHTML = "";
    if (more) more.hidden = true;
    return;
  }
  const stats = state.threads.stats || {};
  const focused = state.threadId
    ? longTermThreads().find(thread => thread.thread_id === state.threadId)
    : null;
  if (backAll) backAll.hidden = !focused;
  if (meta) {
    meta.textContent = focused
      ? `${stats.threads || 0}개 스토리 중 1개`
      : `${stats.threads || 0}개 스토리 · 사건 ${stats.events || 0}건 · `
        + `기간 중앙 ${stats.median_lifespan_days || 0}일 · 30일 넘게 이어진 것 ${stats.over_30_days || 0}개`;
  }
  if (note) {
    note.textContent = "여러 주에 걸친 보도를 하나의 이야기로 이어 붙인 목록입니다. "
      + "사람이 엮은 연재가 아니라 사건 기록에서 자동으로 묶은 것이라, 붙지 않아야 할 것이 "
      + "섞이거나 한 이야기가 둘로 갈릴 수 있습니다. 기존 ‘탐색’ 화면은 그대로 있습니다.";
  }
  const rows = focused ? [focused] : longTermSorted();
  const shown = focused ? rows : rows.slice(0, state.longTermLimit);
  list.innerHTML = shown.length
    ? shown.map(threadCard).join("")
    : `<p class="empty">표시할 장기 스토리가 없습니다.</p>`;
  if (more) {
    more.hidden = focused || rows.length <= shown.length;
    more.textContent = `더 보기 (${Math.max(0, rows.length - shown.length)}개 남음)`;
  }
}

// 탭은 데이터가 살아 있을 때만 크롬에 걸린다. 빈 화면으로 가는 탭을 남기면
// 사용자는 그것을 고장으로 읽는다.
function syncLongTermChrome() {
  const ready = longTermReady();
  document.querySelectorAll('[data-view="longterm"]').forEach(button => {
    button.hidden = !ready;
  });
  if (!longTermReady() && state.view === "longterm") switchView("news");
}

// v3 가 아직 제 화면을 갖지 않은 뷰. 여기서는 v3 가 비키고 구 골격이 선다 —
// 링크를 깨뜨리지 않으려고 남겨 둔 통로이지 v3 의 화면이 아니다.
function v3LegacyView() {
  return state.view === "longterm";
}

function openThread(threadId, updateUrl = true) {
  const resolved = resolveThreadId(threadId);
  if (!longTermThreads().some(thread => thread.thread_id === resolved)) {
    showToast("이 장기 스토리를 찾을 수 없습니다.");
    return;
  }
  state.threadId = resolved;
  if (state.view !== "longterm") switchView("longterm", false);
  renderLongTerm();
  if (updateUrl) syncUrl();
  scrollToPageTop();
}

// ── 해외 AI ──────────────────────────────────────────────────────────────
//
// 「오늘 → 그 밖의 이슈」와 같은 목차 행으로 한 회차씩 보인다. 회차는 기사가
// 메인에 수집된 날이고, 기사가 없는 날은 회차가 없다 — 이전/다음은 회차가 있는
// 날만 오간다. 회차 안의 순서는 빌드가 매긴 점수(ai_lane_web.score)다. 상세는
// 기존 이슈 대화상자를 그대로 쓴다(ai- 접두 id 로 AI 카탈로그를 찾는다).
function aiIssues() { return state.ai?.issues || []; }
function aiRounds() { return state.ai?.rounds || []; }
function aiReady() { return aiIssues().length > 0 && aiRounds().length > 0; }
function isAiIssueId(issueId) { return String(issueId || "").startsWith("ai-"); }
// 마지막 아침 브리핑 뒤에 들어온 기사 — 다음 브리핑 회차로 들어갈 것들(ai_lane_web.is_pending).
// 회차·검색·흐름 집계에는 넣지 않고, 탭 아래 '다음 브리핑에 실릴 기사'로만 보인다.
function aiPending() { return state.ai?.pending?.issues || []; }
// 회차의 기준일. 아침 브리핑과 같은 축이다 — 달력의 '오늘'이 아니다(2026-10-15 정정).
function aiBriefingDay() { return state.ai?.latest_briefing || state.ai?.today || ""; }
function aiIssueById(issueId) {
  return aiIssues().find(issue => issue.issue_id === issueId)
    || aiPending().find(issue => issue.issue_id === issueId) || null;
}
function aiLabel(key) { return state.ai?.labels?.[key] || TOPIC_LABELS[key] || key || ""; }
function archivePool() {
  if (state.archiveScope === "ai") return aiIssues();
  if (state.archiveScope === "deliberation") return dlIssues();
  if (state.archiveScope === "safety") return sfIssues();
  return state.issues;
}

function syncAiChrome() {
  const ready = aiReady();
  document.querySelectorAll('[data-view="ai"]').forEach(button => { button.hidden = !ready; });
  if (!ready && state.view === "ai") switchView("news");
}

function aiDialogFacts(issue) {
  const facts = [
    ["범위", aiLabel(issue.tech_scope)],
    ["성숙도", aiLabel(issue.maturity)],
    ["기술", aiLabel(issue.ai_tech)],
    ["주체", (issue.actor_names || []).slice(0, 3).join(", ")],
  ].filter(([, value]) => value);
  const vendor = issue.vendor_claim
    ? '<span class="topic-chip ai-flag" title="AI 제공사·제작사의 발표입니다. 운영사 실적용과 구분해 읽으세요.">벤더 발표</span>' : "";
  return `<div class="topic-row ai-facts" aria-label="해외 AI·DX 분류">${facts.map(([key, value]) => (
    `<span class="topic-chip"><b>${esc(key)}</b> ${esc(value)}</span>`)).join("")}${vendor}</div>`;
}

function aiTocRow(issue, index, day) {
  const countries = (issue.countries || []).filter(code => code !== "GLOBAL")
    .slice(0, 2).map(code => COUNTRY_LABELS[code] || state.ai?.country_labels?.[code] || code).join(" · ")
    || ((issue.countries || []).includes("GLOBAL") ? "글로벌" : "해외");
  const score = issue.round_scores?.[day];
  const extra = [
    issue.vendor_claim ? '<span class="ai-flag">벤더 발표</span>' : "",
    (issue.article_count || 0) > 1 ? `<span class="ai-count">근거 ${issue.article_count}건</span>` : "",
  ].join("");
  return `<div class="toc-row ai-toc-row"${score ? ` title="중요도 ${esc(score.score)} = ${esc(score.breakdown)}"` : ""}>
  <span class="toc-num" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
  <span class="toc-body">
    <span class="toc-meta-line"><span class="toc-region">${esc(countries)}</span><span class="toc-chips"><span class="chip">${esc(aiLabel(issue.application_area))}</span>${issue.tech_scope === "digital" ? '<span class="chip chip-digital">DX</span>' : ""}</span><span class="ai-maturity m-${esc(issue.maturity || "")}">${esc(aiLabel(issue.maturity))}</span>${extra}</span>
    <span class="toc-title"><button type="button" class="toc-link" data-issue-id="${esc(issue.issue_id)}">${esc(issue.title)}</button></span>
  </span>
  <span class="toc-arrow" aria-hidden="true">→</span>
</div>`;
}

function aiFilterChips(kind, values, selected) {
  const label = kind === "area" ? "적용 영역" : kind === "scope" ? "기술 범위" : "성숙도";
  return `<div class="ai-filter-row" role="group" aria-label="${label}"><span class="ai-filter-label">${label}</span>${
    ["전체", ...values].map(value => `<button type="button" class="ai-pill${value === selected ? " is-on" : ""}" aria-pressed="${value === selected}" data-ai-${kind}="${esc(value)}">${esc(value === "전체" ? "전체" : aiLabel(value))}</button>`).join("")}</div>`;
}

function aiWeekWindow(rounds) {
  // 오늘(KST 날짜 문자열)로 끝나는 7일. 그 안에 회차가 하나도 없으면 가장 최근 회차로 끝나는
  // 7일 — 빈 목록을 보여 주느니 "가장 최근 한 주"를 보여 준다. 날짜 문자열끼리만 계산한다
  // (KST 자정을 Date 로 만들어 toISOString 하면 UTC 로 하루 밀린다).
  const endOf = anchor => {
    const cut = new Date(`${anchor}T00:00:00Z`);
    cut.setUTCDate(cut.getUTCDate() - 6);
    return [cut.toISOString().slice(0, 10), anchor];
  };
  const today = aiBriefingDay() || rounds[0].date;
  let [from, to] = endOf(today);
  if (!rounds.some(round => round.date >= from && round.date <= to)) [from, to] = endOf(rounds[0].date);
  return { from, to, rounds: rounds.filter(round => round.date >= from && round.date <= to) };
}

function aiFilterIssue(issue) {
  return (state.aiArea === "전체" || issue.application_area === state.aiArea)
    && (state.aiMaturity === "전체" || issue.maturity === state.aiMaturity)
    && (state.aiScope === "전체" || (issue.tech_scope || "ai") === state.aiScope);
}

function renderAi() {
  const rounds = aiRounds();
  const section = document.getElementById("view-ai");
  if (!section || !rounds.length) return;
  if (!rounds.some(round => round.date === state.aiDate)) state.aiDate = rounds[0].date;
  const index = rounds.findIndex(round => round.date === state.aiDate);
  const round = rounds[index];
  // 최신 회차가 마지막 아침 브리핑 회차인가. 아니면 그 브리핑에는 해외 AI·DX 기사가 없었다.
  const latestIsToday = rounds[0].date === aiBriefingDay();
  // 보기 범위가 정해지지 않았으면: 오늘 회차가 있으면 하루치, 없으면 최근 7일(4단계 결정).
  if (!state.aiSpan) state.aiSpan = latestIsToday ? "day" : "week";
  const week = aiWeekWindow(rounds);
  const weekMode = state.aiSpan === "week";
  document.querySelectorAll("#aiSpan [data-ai-span]").forEach(button => {
    const on = button.dataset.aiSpan === state.aiSpan;
    button.classList.toggle("active", on);
    button.setAttribute("aria-pressed", String(on));
  });
  const select = document.getElementById("aiDateSel");
  select.innerHTML = rounds.map(row => (
    `<option value="${esc(row.date)}">${esc(dateWeekdayLabel(row.date))} · ${row.issue_ids.length}건</option>`)).join("");
  select.value = state.aiDate;
  document.getElementById("aiPrevDay").disabled = index >= rounds.length - 1;
  document.getElementById("aiNextDay").disabled = index <= 0;
  // 필터 칩의 선택지는 지금 보이는 묶음(하루치 또는 7일치)에서 뽑는다.
  const groups = weekMode
    ? week.rounds.map(row => ({ date: row.date, issues: row.issue_ids.map(aiIssueById).filter(Boolean) }))
    : [{ date: round.date, issues: round.issue_ids.map(aiIssueById).filter(Boolean) }];
  const issues = groups.flatMap(group => group.issues);
  const areas = [...new Set(issues.map(issue => issue.application_area).filter(Boolean))];
  const maturities = [...new Set(issues.map(issue => issue.maturity).filter(Boolean))];
  const scopes = [...new Set(issues.map(issue => issue.tech_scope || "ai"))];
  if (state.aiArea !== "전체" && !areas.includes(state.aiArea)) state.aiArea = "전체";
  if (state.aiMaturity !== "전체" && !maturities.includes(state.aiMaturity)) state.aiMaturity = "전체";
  if (state.aiScope !== "전체" && !scopes.includes(state.aiScope)) state.aiScope = "전체";
  const weekCount = week.rounds.reduce((sum, row) => sum + row.issue_ids.length, 0);
  const scopeNote = state.ai.stats?.by_scope?.digital
    ? `해외 원전이 AI 를 쓴 사례와, 현장에 실제 적용된 DX(로봇·드론·VR·디지털 트윈·계측제어) 사례를 따로 모읍니다.`
    : `해외 원전이 AI·DX(디지털 전환) 기술을 쓴 사례만 따로 모읍니다.`;
  document.getElementById("aiLede").textContent =
    `${weekMode ? `최근 7일 ${weekCount}건` : `이 회차 ${issues.length}건 · 최근 7일 ${weekCount}건`} · 누적 사건 ${aiIssues().length}개(기사 ${state.ai.stats?.articles ?? 0}건) — ${scopeNote}`;
  const stale = document.getElementById("aiStale");
  stale.hidden = latestIsToday || (!weekMode && index !== 0);
  stale.textContent = stale.hidden ? "" : (weekMode
    ? `${dateLabel(aiBriefingDay())} 브리핑 회차에는 해외 AI·DX 기사가 없습니다. ${dateLabel(week.from)}–${dateLabel(week.to)} 기사를 날짜별로 보여 줍니다.`
    : `${dateLabel(aiBriefingDay())} 브리핑 회차에는 해외 AI·DX 기사가 없습니다. 가장 최근 회차를 보여 줍니다.`);
  const chipRows = [];
  if (scopes.length > 1) chipRows.push(aiFilterChips("scope", ["ai", "digital"].filter(v => scopes.includes(v)), state.aiScope));
  if (issues.length > 1) chipRows.push(aiFilterChips("area", areas, state.aiArea), aiFilterChips("maturity", maturities, state.aiMaturity));
  document.getElementById("aiFilters").innerHTML = chipRows.join("");
  document.getElementById("aiPanelTitle").textContent = weekMode ? "최근 7일의 기사 · 날짜별, 중요도순" : "이 회차의 기사 · 중요도순";
  let shownCount = 0;
  const html = groups.map(group => {
    const shown = group.issues.filter(aiFilterIssue);
    if (!shown.length) return "";
    const head = weekMode
      ? `<div class="ai-day-head"><span>${esc(dateWeekdayLabel(group.date))}</span><span class="ai-day-n">${shown.length}건</span></div>` : "";
    const rows = shown.map(issue => aiTocRow(issue, shownCount++, group.date)).join("");
    return head + rows;
  }).join("");
  document.getElementById("aiTocList").innerHTML = html || '<p class="empty">조건에 맞는 기사가 없습니다.</p>';
  document.getElementById("aiPanelFoot").textContent = weekMode
    ? `${dateLabel(week.from)}–${dateLabel(week.to)} · ${shownCount}건`
    : `${dateWeekdayLabel(round.date)} 회차 · ${shownCount}건`;
  renderAiPending();
}

function renderAiPending() {
  const panel = document.getElementById("aiPending");
  if (!panel) return;
  const pending = aiPending();
  panel.hidden = pending.length === 0;
  if (panel.hidden) return;
  const day = state.ai.pending?.date || "";
  document.getElementById("aiPendingTitle").textContent =
    `다음 브리핑${day ? `(${dateLabel(day)})` : ""}에 실릴 기사 · ${pending.length}건`;
  document.getElementById("aiPendingList").innerHTML =
    pending.map((issue, i) => aiTocRow(issue, i, day)).join("");
}

function stepAiRound(delta) {
  const rounds = aiRounds();
  const index = rounds.findIndex(round => round.date === state.aiDate);
  const next = rounds[index + delta];
  if (!next) return;
  state.aiDate = next.date;
  state.aiSpan = "day";
  renderAi();
  syncUrl();
}

// ── 신규원전 공론화 ─────────────────────────────────────────────────────────
// 「해외 AI·DX」와 같은 골격(회차 이동·하루/최근 7일·필터·목차 행·기존 상세)을 쓰되 셋이 다르다.
//  ① 마지막 아침 브리핑 뒤 들어온 기사를 목록 **위**에 「오늘 들어온 기사」로 둔다 — 이 탭의 요청이
//     "3시간마다 계속 띄우기"다. 다음 브리핑이 나가면 그 날짜 회차로 옮겨 간다(deliberation_web).
//  ② 「사건 / 기사 전체」 — 사건 행(매체 N곳)과, 그 회차에 실린 기사 하나하나(매체·시각순).
//  ③ 필터는 국면·주체·입장이다. 「검토」는 범위 경계라 판정기가 확신하지 못한 기사다(재현율 우선).
// AI 탭 코드는 건드리지 않는다 — 세 번째 레인이 오면 그때 둘을 묶는다.
function dlIssues() { return state.dl?.issues || []; }
function dlRounds() { return state.dl?.rounds || []; }
function dlPending() { return state.dl?.pending?.issues || []; }
function dlReady() { return dlIssues().length > 0 && dlRounds().length > 0; }
function isDlIssueId(issueId) { return String(issueId || "").startsWith("dl-"); }
function isLaneIssueId(issueId) { return isAiIssueId(issueId) || isDlIssueId(issueId) || isSfIssueId(issueId); }
function dlIssueById(issueId) {
  return dlIssues().find(issue => issue.issue_id === issueId)
    || dlPending().find(issue => issue.issue_id === issueId) || null;
}
function dlLabel(key) { return state.dl?.labels?.[key] || TOPIC_LABELS[key] || key || ""; }
function dlBriefingDay() { return state.dl?.latest_briefing || state.dl?.today || ""; }

function syncDlChrome() {
  const ready = dlReady();
  document.querySelectorAll('[data-view="deliberation"]').forEach(button => { button.hidden = !ready; });
  if (!ready && state.view === "deliberation") switchView("news");
}

function dlClock(iso) {
  const parsed = new Date(iso || "");
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });
}

function dlFlags(row) {
  return [
    row.editorial || row.article_type === "editorial" ? '<span class="ai-flag">사설·칼럼</span>' : "",
    row.review || row.confidence === "low"
      ? '<span class="ai-flag dl-review" title="공론화 범위에 드는지 판정기가 확신하지 못한 기사입니다. 놓치지 않으려고 싣습니다.">검토</span>' : "",
  ].join("");
}

function dlDialogFacts(issue) {
  const stances = Object.entries(issue.stance_counts || {})
    .filter(([key]) => key !== "neutral").map(([key, n]) => `${dlLabel(key)} ${n}`).join(" · ");
  const facts = [
    ["국면", dlLabel(issue.stage)],
    ["주체", (issue.actor_names || []).slice(0, 3).join(", ") || dlLabel(issue.actor_type)],
    ["입장", stances],
    ["보도", `매체 ${issue.story_outlet_count || 0}곳 · 기사 ${issue.article_count || 0}건`],
  ].filter(([, value]) => value);
  return `<div class="topic-row ai-facts" aria-label="공론화 분류">${facts.map(([key, value]) => (
    `<span class="topic-chip"><b>${esc(key)}</b> ${esc(value)}</span>`)).join("")}${dlFlags(issue)}</div>`;
}

function dlTocRow(issue, index, day, span = null) {
  const score = issue.round_scores?.[day];
  // 최근 7일 보기에서는 사건이 한 번만 서고, 수는 7일 합이다(span).
  const articles = span?.articles ?? score?.articles ?? issue.article_count ?? 0;
  const outlets = span?.outlets ?? score?.outlets ?? issue.story_outlet_count ?? 0;
  const stance = issue.stance && issue.stance !== "neutral" ? `<span class="dl-stance s-${esc(issue.stance)}">${esc(dlLabel(issue.stance))}</span>` : "";
  const count = articles > 1 ? `<span class="ai-count">기사 ${articles}건 · 매체 ${outlets}곳</span>` : "";
  return `<div class="toc-row ai-toc-row dl-toc-row"${score ? ` title="중요도 ${esc(score.score)} = ${esc(score.breakdown)}"` : ""}>
  <span class="toc-num" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
  <span class="toc-body">
    <span class="toc-meta-line"><span class="toc-region">${esc(dlLabel(issue.stage))}</span><span class="toc-chips"><span class="chip">${esc(dlLabel(issue.actor_type))}</span></span>${stance}${dlFlags(issue)}${count}</span>
    <span class="toc-title"><button type="button" class="toc-link" data-issue-id="${esc(issue.issue_id)}">${esc(issue.title)}</button></span>
  </span>
  <span class="toc-arrow" aria-hidden="true">→</span>
</div>`;
}

// 기사 전체 — 기사 한 건이 한 줄. 제목은 원문으로 가고, 꼬리의 「사건」이 상세를 연다.
function dlArticleRow(article, issue, index) {
  const when = article.pub ? `${dateLabel(String(article.article_date || ""))} ${dlClock(article.pub)}`.trim() : dateLabel(article.article_date);
  const href = safeUrl(article.url);
  const title = href
    ? `<a class="toc-link" href="${esc(href)}" target="_blank" rel="noopener">${esc(article.title_kr || article.title)}</a>`
    : `<span class="toc-link">${esc(article.title_kr || article.title)}</span>`;
  const kind = ["editorial", "analysis", "interview"].includes(article.article_type)
    ? `<span class="chip">${esc(dlLabel(article.article_type))}</span>` : "";
  return `<div class="toc-row ai-toc-row dl-article-row">
  <span class="toc-num" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
  <span class="toc-body">
    <span class="toc-meta-line"><span class="toc-region">${esc(article.publisher || article.domain || "")}</span><span class="toc-chips">${kind}</span><span class="ai-count">${esc(when)}</span>${article.confidence === "low" ? dlFlags({ confidence: "low" }) : ""}</span>
    <span class="toc-title">${title}</span>
  </span>
  <button type="button" class="dl-event-link" data-issue-id="${esc(issue.issue_id)}" title="${esc(issue.title)}">사건</button>
</div>`;
}

function dlArticlesOf(issues, day) {
  const rows = [];
  issues.forEach(issue => (issue.related_articles || []).forEach(article => {
    if (!day || article.round === day) rows.push({ article, issue });
  }));
  const at = row => String(row.article.pub || row.article.collected_at || row.article.article_date || "");
  return rows.sort((a, b) => at(b).localeCompare(at(a)));
}

function dlFilterIssue(issue) {
  return (state.dlStage === "전체" || issue.stage === state.dlStage)
    && (state.dlActor === "전체" || (issue.actor_types || [issue.actor_type]).includes(state.dlActor))
    && (state.dlStance === "전체" || Boolean(issue.stance_counts?.[state.dlStance]));
}

function dlFilterChips(kind, values, selected) {
  const label = { stage: "국면", actor: "주체", stance: "입장" }[kind];
  return `<div class="ai-filter-row" role="group" aria-label="${label}"><span class="ai-filter-label">${label}</span>${
    ["전체", ...values].map(value => `<button type="button" class="ai-pill${value === selected ? " is-on" : ""}" aria-pressed="${value === selected}" data-dl-${kind}="${esc(value)}">${esc(value === "전체" ? "전체" : dlLabel(value))}</button>`).join("")}</div>`;
}

function dlWeekWindow(rounds) {
  const endOf = anchor => {
    const cut = new Date(`${anchor}T00:00:00Z`);
    cut.setUTCDate(cut.getUTCDate() - 6);
    return [cut.toISOString().slice(0, 10), anchor];
  };
  let [from, to] = endOf(dlBriefingDay() || rounds[0].date);
  if (!rounds.some(round => round.date >= from && round.date <= to)) [from, to] = endOf(rounds[0].date);
  return { from, to, rounds: rounds.filter(round => round.date >= from && round.date <= to) };
}

// 7일 창 안에서 한 사건의 기사·매체 수. 같은 사건이 여러 회차에 걸쳐 들어오므로(「1차 회의」는
// 9·10·13·14일 회차에 다 있다) 날짜마다 다시 세우지 않고 가장 최근 날짜에 한 번, 수는 합으로.
function dlSpanCounts(issue, days) {
  const rows = (issue.related_articles || []).filter(article => days.has(article.round));
  return { articles: rows.length, outlets: new Set(rows.map(article => article.publisher).filter(Boolean)).size };
}

function dlList(groups, weekMode) {
  // groups: [{date, issues}] — 사건 모드는 회차 안 중요도순, 기사 모드는 회차 안 시각 역순.
  let shown = 0;
  const placed = new Set();
  const days = new Set(groups.map(group => group.round));
  const html = groups.map(group => {
    let issues = group.issues.filter(dlFilterIssue);
    if (weekMode && state.dlMode !== "articles") {
      issues = issues.filter(issue => !placed.has(issue.issue_id));
      issues.forEach(issue => placed.add(issue.issue_id));
    }
    if (!issues.length) return "";
    const body = state.dlMode === "articles"
      ? dlArticlesOf(issues, group.round).map(row => dlArticleRow(row.article, row.issue, shown++)).join("")
      : issues.map(issue => dlTocRow(issue, shown++, group.round, weekMode ? dlSpanCounts(issue, days) : null)).join("");
    const count = state.dlMode === "articles" ? `${dlArticlesOf(issues, group.round).length}건` : `${issues.length}개 사건`;
    const head = weekMode ? `<div class="ai-day-head"><span>${esc(dateWeekdayLabel(group.date))}</span><span class="ai-day-n">${count}</span></div>` : "";
    return head + body;
  }).join("");
  return { html, shown };
}

function renderDl() {
  const rounds = dlRounds();
  const section = document.getElementById("view-deliberation");
  if (!section || !rounds.length) return;
  if (!rounds.some(round => round.date === state.dlDate)) state.dlDate = rounds[0].date;
  const index = rounds.findIndex(round => round.date === state.dlDate);
  const round = rounds[index];
  const latestIsToday = rounds[0].date === dlBriefingDay();
  if (!state.dlSpan) state.dlSpan = latestIsToday ? "day" : "week";
  const week = dlWeekWindow(rounds);
  const weekMode = state.dlSpan === "week";
  [["#dlSpan [data-dl-span]", "dlSpan", state.dlSpan], ["#dlMode [data-dl-mode]", "dlMode", state.dlMode]].forEach(([selector, key, value]) => {
    document.querySelectorAll(selector).forEach(button => {
      const on = button.dataset[key] === value;
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    });
  });
  const select = document.getElementById("dlDateSel");
  select.innerHTML = rounds.map(row => (
    `<option value="${esc(row.date)}">${esc(dateWeekdayLabel(row.date))} · 기사 ${row.article_count}건</option>`)).join("");
  select.value = state.dlDate;
  document.getElementById("dlPrevDay").disabled = index >= rounds.length - 1;
  document.getElementById("dlNextDay").disabled = index <= 0;
  const groups = (weekMode ? week.rounds : [round]).map(row => (
    { date: row.date, round: row.date, issues: row.issue_ids.map(dlIssueById).filter(Boolean) }));
  const issues = groups.flatMap(group => group.issues);
  const pick = (values, selected) => (selected === "전체" || values.includes(selected) ? selected : "전체");
  const stages = [...new Set(issues.map(issue => issue.stage).filter(Boolean))];
  const actors = [...new Set(issues.flatMap(issue => issue.actor_types || [issue.actor_type]).filter(Boolean))];
  const stances = [...new Set(issues.flatMap(issue => Object.keys(issue.stance_counts || {})))].filter(key => key !== "neutral");
  state.dlStage = pick(stages, state.dlStage);
  state.dlActor = pick(actors, state.dlActor);
  state.dlStance = pick(stances, state.dlStance);
  const scope = weekMode ? week.rounds : [round];
  const articles = scope.reduce((sum, row) => sum + (row.article_count || 0), 0);
  const stats = state.dl.stats || {};
  document.getElementById("dlLede").textContent =
    `${weekMode ? "최근 7일" : "이 회차"} 사건 ${issues.length}개 · 기사 ${articles}건 — 누적 기사 ${stats.articles ?? 0}건(매체 ${stats.outlets ?? 0}곳, 사설·칼럼 ${stats.editorials ?? 0}건). 12차 전력수급기본계획을 위한 원전 공론화 기사를 3시간마다 모읍니다.`;
  const current = state.dl.current_stage || {};
  const stageLine = document.getElementById("dlStage");
  stageLine.hidden = !current.stage;
  stageLine.innerHTML = current.stage
    ? `<b>지금 국면</b> ${esc(current.label)} · <button type="button" class="classification-link" data-issue-id="${esc(current.issue_id)}" data-force-dialog="1">${esc(current.title)}</button> <span class="ai-count">${esc(dateLabel(current.date))}</span>` : "";
  const stale = document.getElementById("dlStale");
  stale.hidden = latestIsToday || (!weekMode && index !== 0);
  stale.textContent = stale.hidden ? "" : `${dateLabel(dlBriefingDay())} 브리핑 회차에는 새 공론화 기사가 없습니다. ${weekMode ? `${dateLabel(week.from)}–${dateLabel(week.to)} 기사를 날짜별로 보여 줍니다.` : "가장 최근 회차를 보여 줍니다."}`;
  const chipRows = [];
  if (stages.length > 1) chipRows.push(dlFilterChips("stage", stages, state.dlStage));
  if (actors.length > 1) chipRows.push(dlFilterChips("actor", actors, state.dlActor));
  if (stances.length) chipRows.push(dlFilterChips("stance", stances, state.dlStance));
  document.getElementById("dlFilters").innerHTML = chipRows.join("");
  const unit = state.dlMode === "articles" ? "기사 · 최신순" : "사건 · 중요도순";
  document.getElementById("dlPanelTitle").textContent = weekMode ? `최근 7일의 ${unit} · 날짜별` : `이 회차의 ${unit}`;
  const { html, shown } = dlList(groups, weekMode);
  document.getElementById("dlTocList").innerHTML = html || '<p class="empty">조건에 맞는 기사가 없습니다.</p>';
  const suffix = state.dlMode === "articles" ? `기사 ${shown}건` : `사건 ${shown}개`;
  document.getElementById("dlPanelFoot").textContent = weekMode
    ? `${dateLabel(week.from)}–${dateLabel(week.to)} · ${suffix}`
    : `${dateWeekdayLabel(round.date)} 회차 · ${suffix}`;
  renderDlPending();
}

function renderDlPending() {
  const panel = document.getElementById("dlPending");
  if (!panel) return;
  const pending = state.dl?.pending || {};
  const issues = pending.issues || [];
  panel.hidden = issues.length === 0;
  if (panel.hidden) return;
  document.getElementById("dlPendingTitle").textContent =
    `오늘 들어온 기사 · ${pending.article_count || 0}건 · 매체 ${pending.outlet_count || 0}곳`;
  const updated = dlClock(state.dl.generated_at);
  document.getElementById("dlPendingNote").textContent =
    `마지막 아침 브리핑 뒤에 모인 기사입니다. 3시간마다 갱신${updated ? `(마지막 ${updated})` : ""}되고, ${pending.date ? `${dateLabel(pending.date)} ` : "다음 "}브리핑 회차로 넘어갑니다.`;
  document.getElementById("dlPendingList").innerHTML = state.dlMode === "articles"
    ? dlArticlesOf(issues, "").map((row, i) => dlArticleRow(row.article, row.issue, i)).join("")
    : issues.map((issue, i) => dlTocRow(issue, i, pending.date)).join("");
}

function stepDlRound(delta) {
  const rounds = dlRounds();
  const index = rounds.findIndex(round => round.date === state.dlDate);
  const next = rounds[index + delta];
  if (!next) return;
  state.dlDate = next.date;
  state.dlSpan = "day";
  renderDl();
  syncUrl();
}

// ── 안전(산업·원자력안전) ──────────────────────────────────────────────────
// 「안전」 메뉴의 첫 탭. 둘째 탭이 신규원전 공론화다(각 화면 위 .safety-tabs).
//  ① 구역 순서는 고정이다: 원전·한수원 → 발전·에너지 → 타 산업 → 제도·트렌드. 구역끼리 점수로 섞지 않는다.
//     기사가 없는 구역은 숨기고, 타 산업·제도는 5건까지 보인 뒤 「더 보기」로 연다.
//  ② 분야(산업안전/원자력안전)는 글자 표시와 필터 둘 다로 가른다. 「둘 다」 사건은 표시가 둘이고 어느 필터에도 나온다.
//  ③ 고른 필터에 그날 소식이 없으면 빈 화면 대신 가장 최근 소식을 보인다.
//  ④ 상세는 「무슨 일이 있었나」 → 여러 기사 종합 → 진행 경과가 먼저고, 사고 정보 표는 그 아래에 아는 값만 싣는다.
//     설명은 safety_digest.py 가 기사 본문을 읽고 쓴다. 본문을 못 읽은 사건은 지어내지 않고 그렇다고 적는다.
const SF_FIELDS = ["all", "industrial", "nuclear"];
const SF_ZONES = ["nuclear", "power", "industry", "policy"];
const SF_FOLDED = ["industry", "policy"];
const SF_LIMIT = 5;
function sfIssues() { return state.sf?.issues || []; }
function sfRounds() { return state.sf?.rounds || []; }
function sfPending() { return state.sf?.pending?.issues || []; }
function sfReady() { return sfIssues().length > 0 && sfRounds().length > 0; }
function isSfIssueId(issueId) { return String(issueId || "").startsWith("sf-"); }
function sfIssueById(issueId) {
  return sfIssues().find(issue => issue.issue_id === issueId)
    || sfPending().find(issue => issue.issue_id === issueId) || null;
}
function sfLabel(key) { return state.sf?.labels?.[key] || key || ""; }
function sfBriefingDay() { return state.sf?.latest_briefing || state.sf?.today || ""; }
function sfFieldMatch(issue, field) { return field === "all" || issue.field === field || issue.field === "both"; }

function syncSfChrome() {
  const ready = sfReady();
  // 메뉴 「안전」은 안의 두 탭 중 하나라도 자료가 있으면 선다. 안쪽 탭 단추는 제 자료가 있을 때만.
  document.querySelectorAll('[data-view="safety"]').forEach(button => {
    button.hidden = button.closest("#mainTabs, #mobileTabs") ? !(ready || dlReady()) : !ready;
  });
  document.querySelectorAll(".safety-tabs").forEach(tabs => { tabs.hidden = !(ready && dlReady()); });
  // 산업·원자력안전 자료가 없으면(V3 로 옮겼거나 못 받았거나) 메뉴 안에는 공론화 하나뿐이다 — 이름도 그렇게 부른다.
  if (!ready && dlReady()) {
    document.querySelectorAll('#mainTabs [data-view="safety"]').forEach(button => { button.textContent = "신규원전 공론화"; });
    document.querySelectorAll('#mobileTabs [data-view="safety"] span').forEach(label => { label.textContent = "공론화"; });
  }
  document.querySelectorAll('#archiveScope [data-scope="safety"]').forEach(button => { button.hidden = !ready; });
  if (!ready && state.view === "safety") switchView("safety");
}

function sfMarks(issue) {
  const fields = issue.field === "both" ? ["industrial", "nuclear"] : [issue.field];
  return fields.map(field => `<span class="sf-mark sf-${esc(field)}">${esc(sfLabel(`field_${field}`))}</span>`).join("");
}

// 제목·요약에 없는 장소, 회사, 작업, 사고 유형으로도 찾히게 한다.
function sfSearchText(issue) {
  const type = ["none", "other"].includes(issue.accident_type || "none") ? "" : sfLabel(issue.accident_type);
  return [issue.place, issue.country, issue.operator, issue.contractor, issue.work_type, type,
    ...(issue.field === "both" ? ["industrial", "nuclear"] : [issue.field]).map(field => sfLabel(`field_${field}`)),
  ].filter(Boolean).join(" ");
}

function sfToll(issue) {
  return [issue.deaths ? `사망 ${issue.deaths}` : "", issue.injuries ? `부상 ${issue.injuries}` : ""].filter(Boolean).join(" · ");
}

function sfDayLabel(date) {
  const month = /^(\d{4})-(\d{2})$/.exec(date || "");
  return month ? `${Number(month[2])}월` : dateLabel(date);
}

function sfBy(names) {
  const rows = names || [];
  return rows.length ? ` <small>${esc(rows.slice(0, 3).join("·"))}${rows.length > 3 ? ` 외 ${rows.length - 3}곳` : ""}</small>` : "";
}

function sfDialogStory(issue) {
  const digest = issue.digest || {};
  const ready = digest.status === "ok";
  const story = ready ? digest.story.map(line => `<p>${esc(line)}</p>`).join("")
    : issue.summary ? `<p>${esc(issue.summary)}</p>` : "";
  const note = ready
    ? digest.edited ? "편집자가 고친 설명입니다."
      : `기사 ${digest.read}건의 본문을 읽고 AI가 정리했습니다. 중요한 내용은 아래 원문에서 확인하세요.`
    : digest.status === "no_body" ? "기사 본문을 확인하지 못했습니다. 아래 원문에서 내용을 확인하세요."
      : `${issue.summary ? "위 내용은 한 줄 요약입니다. " : ""}기사 본문 정리는 대기 중이며, 차례로 채웁니다.`;
  const group = (title, rows) => (rows.length ? `<h4>${title}</h4><ul>${rows.join("")}</ul>` : "");
  const roundup = ready ? group("더 알려진 내용", digest.extra.map(row => `<li>${esc(row.text)}${sfBy(row.by)}</li>`))
    + group("매체마다 다른 내용", digest.differs.map(row => (
      `<li>${esc(row.what)}: ${row.values.map(value => `${esc(value.text)}${sfBy(value.by)}`).join(" / ")}</li>`)))
    + group("아직 확인되지 않은 것", digest.unknown.map(text => `<li>${esc(text)}</li>`)) : "";
  const linked = (issue.timeline || []).map(step => {
    const href = safeUrl(step.url);
    return `<li><b>${esc(dateLabel(step.date))}</b> ${esc(sfLabel(step.phase))} · ${href
      ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(step.title)}</a>` : esc(step.title)}</li>`;
  });
  const steps = ready && digest.progress.length
    ? digest.progress.map(step => `<li><b>${esc(sfDayLabel(step.date))}</b> ${esc(step.text)}</li>`) : linked;
  return `<section class="sf-story" aria-labelledby="sfStoryTitle">
      <h3 id="sfStoryTitle">무슨 일이 있었나</h3>
      ${story}<p class="sf-story-note">${esc(note)}</p>
    </section>
    ${roundup ? `<section class="sf-roundup" aria-labelledby="sfRoundupTitle"><h3 id="sfRoundupTitle">${digest.read > 1 ? "여러 기사 종합" : "더 볼 점"}</h3>${roundup}</section>` : ""}
    ${steps.length ? `<section class="sf-roundup" aria-labelledby="sfStepsTitle"><h3 id="sfStepsTitle">진행 경과</h3><ol class="sf-steps">${steps.join("")}</ol></section>` : ""}`;
}

function sfDialogFacts(issue) {
  const accident = issue.zone !== "policy";
  const type = ["", "none", "other"].includes(issue.accident_type || "") ? "" : sfLabel(issue.accident_type);
  const cause = issue.cause ? `${issue.cause} (${sfLabel(issue.cause_status)})`
    : accident && issue.cause_status === "investigating" ? sfLabel("investigating") : "";
  const companies = [issue.operator, issue.contractor ? `협력업체 ${issue.contractor}` : ""].filter(Boolean).join(" · ");
  const place = [issue.event_date ? dateLabel(issue.event_date) : "", issue.country && issue.country !== "한국" ? issue.country : "", issue.place].filter(Boolean).join(" · ");
  const facts = [["일시·장소", place], ["작업 종류", issue.work_type], ["사고 유형", type], ["피해", sfToll(issue)],
    ["원청·협력업체", companies], ["원인", cause]].filter(([, value]) => value);
  const before = change => (change.field === "cause" ? change.before : `${change.field === "deaths" ? "사망" : "부상"} ${change.before}명`);
  const corrections = (issue.corrections || []).map(change => (
    `<li><strong>수정됨</strong> 이전 값 ${esc(before(change))} <small>${esc(dateLabel(change.date))}</small></li>`)).join("");
  if (!facts.length && !corrections && !issue.check_point) return "";
  return `<section class="sf-facts" aria-label="사고 정보">
      ${facts.length ? "<h3>사고 정보</h3>" : ""}
      ${facts.length ? `<dl>${facts.map(([key, value]) => `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>` : ""}
      ${corrections ? `<ul class="sf-corrections">${corrections}</ul>` : ""}
      ${issue.check_point ? `<p class="sf-check"><strong>점검할 점 <span class="ai-badge">AI</span></strong>${esc(issue.check_point)}</p>` : ""}
    </section>`;
}

function sfTocRow(issue, index, day = "") {
  const counts = (day && issue.round_counts?.[day]) || { articles: issue.article_count || 0, outlets: issue.story_outlet_count || 0 };
  const type = issue.accident_type && issue.accident_type !== "none" ? `<span class="chip">${esc(sfLabel(issue.accident_type))}</span>` : "";
  const toll = sfToll(issue);
  const where = issue.region === "해외" ? (issue.country || "해외") : "국내";
  return `<div class="toc-row ai-toc-row sf-toc-row">
  <span class="toc-num" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
  <span class="toc-body">
    <span class="toc-meta-line">${sfMarks(issue)}<span class="toc-region">${esc(where)}</span><span class="toc-chips">${type}</span>${
      toll ? `<span class="sf-toll">${esc(toll)}</span>` : ""}${
      issue.official ? '<span class="ai-flag">공식 자료</span>' : ""}${
      (issue.corrections || []).length ? '<span class="ai-flag">수정됨</span>' : ""}${
      issue.follow_up ? '<span class="ai-flag">후속</span>' : ""}${
      issue.review ? '<span class="ai-flag dl-review" title="안전 기사 범위에 드는지 판정기가 확신하지 못한 기사입니다.">검토</span>' : ""}<span class="ai-count">${
      state.sfSpan === "week" && !issue.pending ? `${esc(dateLabel(issue.last_seen))} · ` : ""}매체 ${counts.outlets}곳</span></span>
    <span class="toc-title"><button type="button" class="toc-link" data-issue-id="${esc(issue.issue_id)}">${esc(issue.title)}</button></span>
    ${issue.summary ? `<span class="sf-lede">${esc(issue.summary)}</span>` : ""}
  </span>
  <span class="toc-arrow" aria-hidden="true">→</span>
</div>`;
}

function sfFilterIssue(issue) {
  return sfFieldMatch(issue, state.sfField)
    && (state.sfRegion === "전체" || issue.region === state.sfRegion)
    && (state.sfType === "전체" || issue.accident_type === state.sfType);
}

// 구역 안 순서: 사망 → 부상 → 매체 수 → 최신 (safety_web.order_key 와 같은 규칙). 7일 보기는 회차를 합치므로 여기서 다시 세운다.
function sfOrder(left, right) {
  return (right.deaths || 0) - (left.deaths || 0) || (right.injuries || 0) - (left.injuries || 0)
    || (right.story_outlet_count || 0) - (left.story_outlet_count || 0) || String(right.last_seen).localeCompare(String(left.last_seen));
}

function sfFilterChips(kind, label, rows, selected) {
  return `<div class="ai-filter-row" role="group" aria-label="${label}"><span class="ai-filter-label">${label}</span>${
    rows.map(([value, text]) => `<button type="button" class="ai-pill${value === selected ? " is-on" : ""}" aria-pressed="${value === selected}" data-sf-${kind}="${esc(value)}">${esc(text)}</button>`).join("")}</div>`;
}
const sfFieldRows = () => [["all", "전체"], ["industrial", sfLabel("field_industrial")], ["nuclear", sfLabel("field_nuclear")]];

function sfZones(issues, day) {
  let shown = 0;
  return SF_ZONES.map(zone => {
    const rows = issues.filter(issue => issue.zone === zone);
    if (!rows.length) return "";
    const folded = SF_FOLDED.includes(zone) && !state.sfOpen.has(zone) && rows.length > SF_LIMIT;
    const visible = folded ? rows.slice(0, SF_LIMIT) : rows;
    return `<div class="ai-day-head sf-zone-head"><h3>${esc(sfLabel(zone))}</h3><span class="ai-day-n">${rows.length}건</span></div>${
      visible.map(issue => sfTocRow(issue, shown++, day)).join("")}${
      folded ? `<button type="button" class="brief-more sf-more" data-sf-more="${zone}">${esc(sfLabel(zone))} ${rows.length - visible.length}건 더 보기</button>` : ""}`;
  }).join("");
}

function renderSf() {
  const rounds = sfRounds();
  if (!document.getElementById("view-safety") || !rounds.length) return;
  if (!rounds.some(round => round.date === state.sfDate)) state.sfDate = rounds[0].date;
  const index = rounds.findIndex(round => round.date === state.sfDate);
  const latestIsToday = rounds[0].date === sfBriefingDay();
  if (!state.sfSpan) state.sfSpan = latestIsToday ? "day" : "week";
  const weekMode = state.sfSpan === "week";
  document.querySelectorAll("#sfSpan [data-sf-span]").forEach(button => {
    const on = button.dataset.sfSpan === state.sfSpan;
    button.classList.toggle("active", on);
    button.setAttribute("aria-pressed", String(on));
  });
  const select = document.getElementById("sfDateSel");
  select.innerHTML = rounds.map(row => (
    `<option value="${esc(row.date)}">${esc(dateWeekdayLabel(row.date))} · 사건 ${row.issue_ids.length}건</option>`)).join("");
  select.value = state.sfDate;
  document.getElementById("sfPrevDay").disabled = index >= rounds.length - 1;
  document.getElementById("sfNextDay").disabled = index <= 0;
  const weekEnd = rounds[index].date;
  const cut = new Date(`${weekEnd}T00:00:00Z`);
  cut.setUTCDate(cut.getUTCDate() - 6);
  const weekStart = cut.toISOString().slice(0, 10);
  const scope = weekMode ? rounds.filter(round => round.date >= weekStart && round.date <= weekEnd) : [rounds[index]];
  const issuesOf = list => [...new Set(list.flatMap(round => round.issue_ids))].map(sfIssueById).filter(Boolean);
  const issues = issuesOf(scope);
  const types = [...new Set(sfIssues().map(issue => issue.accident_type))].filter(key => key && key !== "none")
    .sort((a, b) => sfLabel(a).localeCompare(sfLabel(b), "ko"));
  if (state.sfType !== "전체" && !types.includes(state.sfType)) state.sfType = "전체";
  let rows = issues.filter(sfFilterIssue);
  let day = weekMode ? "" : rounds[index].date;
  // 고른 필터에 소식이 없는 날 — 빈 화면 대신 그 전의 가장 최근 회차를 보인다.
  const back = rows.length ? null : rounds.slice(index).find(round => issuesOf([round]).some(sfFilterIssue));
  if (back) { rows = issuesOf([back]).filter(sfFilterIssue); day = back.date; }
  if (weekMode) rows = [...rows].sort(sfOrder);
  const span = weekMode ? `${dateLabel(weekStart)}–${dateLabel(weekEnd)}` : `${dateWeekdayLabel(rounds[index].date)} 회차`;
  document.getElementById("sfLede").textContent =
    `${weekMode ? "최근 7일" : "이 회차"} 사건 ${issues.length}건. 국내외 원전 사고와 산업재해, 안전 제도 소식을 3시간마다 모읍니다.`;
  const stale = document.getElementById("sfStale");
  stale.hidden = !back && (latestIsToday || index !== 0);
  stale.textContent = back
    ? `${span}에는 고른 조건의 소식이 없습니다. 가장 최근 소식(${dateLabel(back.date)})을 보여 줍니다.`
    : stale.hidden ? "" : `${dateLabel(sfBriefingDay())} 브리핑 회차에는 새 안전 소식이 없습니다.`;
  document.getElementById("sfFilters").innerHTML = sfFilterChips("field", "분야", sfFieldRows(), state.sfField)
    + sfFilterChips("region", "지역", [["전체", "전체"], ["국내", "국내"], ["해외", "해외"]], state.sfRegion)
    + `<div class="ai-filter-row"><label class="ai-filter-label" for="sfType">사고 유형</label><select id="sfType">${
      [["전체", "전체"], ...types.map(key => [key, sfLabel(key)])].map(([value, text]) => (
        `<option value="${esc(value)}"${value === state.sfType ? " selected" : ""}>${esc(text)}</option>`)).join("")}</select></div>`;
  document.getElementById("sfPanelTitle").textContent = back ? `가장 최근 소식 · ${dateLabel(back.date)}` : weekMode ? "최근 7일의 안전 소식" : "이 회차의 안전 소식";
  document.getElementById("sfTocList").innerHTML = sfZones(rows, day) || '<p class="empty">조건에 맞는 소식이 없습니다.</p>';
  document.getElementById("sfPanelFoot").textContent = `${back ? dateLabel(back.date) : span} · 사건 ${rows.length}건`;
  renderSfPending();
}

function renderSfPending() {
  const panel = document.getElementById("sfPending");
  const issues = sfPending().filter(sfFilterIssue);
  panel.hidden = issues.length === 0;
  if (panel.hidden) return;
  const updated = dlClock(state.sf.generated_at);
  const folded = !state.sfOpen.has("pending") && issues.length > SF_LIMIT;
  document.getElementById("sfPendingTitle").textContent = `오늘 들어온 기사 · 사건 ${issues.length}건`;
  document.getElementById("sfPendingNote").textContent =
    `마지막 아침 브리핑 뒤에 모인 소식입니다. 3시간마다 갱신${updated ? `(마지막 ${updated})` : ""}됩니다.`;
  document.getElementById("sfPendingList").innerHTML = (folded ? issues.slice(0, SF_LIMIT) : issues).map((issue, i) => sfTocRow(issue, i)).join("")
    + (folded ? `<button type="button" class="brief-more sf-more" data-sf-more="pending">${issues.length - SF_LIMIT}건 더 보기</button>` : "");
}

function stepSfRound(delta) {
  const rounds = sfRounds();
  const next = rounds[rounds.findIndex(round => round.date === state.sfDate) + delta];
  if (!next) return;
  state.sfDate = next.date;
  state.sfSpan = "day";
  renderSf();
  syncUrl();
}

// 탐색의 「산업·원자력안전」 범위에서만 서는 분야 필터.
function renderArchiveField() {
  const box = document.getElementById("archiveField");
  box.hidden = state.archiveScope !== "safety";
  box.innerHTML = box.hidden ? "" : sfFilterChips("field", "분야", sfFieldRows(), state.archiveField);
}

function switchView(view, updateUrl = true) {
  if (!VIEW_IDS.includes(view)) return;
  if (SAFETY_EDITION && view !== "search") view = "safety";   // 안전 전용 판에는 화면이 둘뿐이다
  // 딥링크·뒤로가기로도 닫힌 화면에 들어갈 수 없다. 게이트는 크롬 한 군데가
  // 아니라 진입 경로 전부에 서 있어야 안전장치다.
  if (view === "longterm" && !longTermReady()) view = "news";
  if (view === "ai" && !aiReady()) view = "news";
  // 「안전」 메뉴 안의 두 탭 — 한쪽에 자료가 없으면 다른 쪽으로 연다.
  if (view === "safety" && !sfReady()) view = dlReady() ? "deliberation" : "news";
  if (view === "deliberation" && !dlReady()) view = "news";
  if (view !== state.view && state.issueId) closeIssueDialog(false);
  state.view = view;
  VIEW_IDS.forEach(id => {
    const section = document.getElementById(`view-${id}`);
    const entering = id === view && section.hidden;
    section.hidden = id !== view;
    // 진입 모션 — 토큰(--mo-2) 경유라 reduced-motion 전역 오버라이드가 함께 끈다.
    if (entering && !prefersReducedMotion()) {
      section.classList.remove("view-in");
      void section.offsetWidth;
      section.classList.add("view-in");
    }
  });
  const savedPanel = document.getElementById("search-saved");
  if (savedPanel) savedPanel.hidden = view !== "search";
  document.querySelectorAll("[data-view]").forEach(button => {
    // 공론화는 「안전」 메뉴 안의 탭이다 — 상단·하단 메뉴에서는 「안전」이 켜진다.
    const inMenu = Boolean(button.closest("#mainTabs, #mobileTabs"));
    const active = button.dataset.view === (inMenu && view === "deliberation" ? "safety" : view);
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  // 1단계(축약본)에는 이 화면들이 쓸 데이터가 아직 없다(news·trend·pubs·threads·
  // entities·전체 카탈로그). 빈 화면을 그리지 말고 넘긴다 — 2단계가 도착하면
  // finishBoot 가 같은 렌더를 부른다.
  if (!state.partial) {
    if (view === "search") { renderArchiveSearch(); renderSaved(); }
    if (view === "trend") renderTrend();
    if (view === "longterm") renderLongTerm();
    if (view === "report") { renderReportCandidates(); renderPubs(); }
    if (view === "ai") renderAi();
    if (view === "deliberation") renderDl();
    if (view === "safety") renderSf();
  }
  if (updateUrl) syncUrl();
  scrollToPageTop();
}

/* 필터 서랍 — 좁은 화면에서는 바텀시트, 넓은 화면에서는 기존 드롭다운·사이드바.
   <details> 는 ESC·바깥 탭·포커스 복귀를 스스로 해 주지 않는다. 바텀시트 모양을
   하고 있으면 사용자는 그 셋을 기대하므로 여기서 직접 붙인다. */
const narrowScreen = matchMedia("(max-width: 767px)");
/* 근거 패널이 실제로 보이는 폭(style.css 의 .briefing-sidebar 미디어쿼리와 같은
   값). 이 경계를 넘나들면 선두 카드가 해석을 들고 있어야 하는지가 바뀌므로 —
   패널이 사라졌는데 카드가 사실만 들고 있으면 해석이 화면에서 통째로 증발한다 —
   경계에서 한 번 다시 그린다. */
const railScreen = matchMedia("(min-width: 1200px)");

function filterDrawers() {
  return [document.getElementById("briefingFilters"), document.getElementById("archiveFilterDrawer")].filter(Boolean);
}

function syncSheetLock() {
  const locked = narrowScreen.matches && filterDrawers().some(drawer => drawer.open);
  document.documentElement.classList.toggle("sheet-open", locked);
}

function closeFilterDrawer(drawer, returnFocus = true) {
  if (!drawer || !drawer.open) return;
  drawer.open = false;
  syncSheetLock();
  if (returnFocus) drawer.querySelector("summary")?.focus();
}

// 넓은 화면의 아카이브 필터는 접히지 않는 사이드바다. summary 를 숨기는 것만으로는
// 내용이 사라지므로 open 을 켜 둔다.
function syncArchiveDrawer() {
  const drawer = document.getElementById("archiveFilterDrawer");
  if (!drawer) return;
  if (!narrowScreen.matches) drawer.open = true;
  else if (drawer.dataset.userOpened !== "1") drawer.open = false;
  syncSheetLock();
}

function initFilterDrawers() {
  filterDrawers().forEach(drawer => {
    drawer.addEventListener("toggle", () => {
      if (drawer.id === "archiveFilterDrawer") drawer.dataset.userOpened = drawer.open && narrowScreen.matches ? "1" : "";
      syncSheetLock();
    });
  });
  // 스크림은 details 의 ::before 라 클릭 target 이 details 자신으로 잡힌다.
  document.addEventListener("click", event => {
    filterDrawers().forEach(drawer => {
      if (!drawer.open) return;
      if (drawer.id === "archiveFilterDrawer" && !narrowScreen.matches) return;
      if (event.target === drawer || !drawer.contains(event.target)) closeFilterDrawer(drawer, false);
    });
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const open = filterDrawers().find(drawer => drawer.open && (drawer.id !== "archiveFilterDrawer" || narrowScreen.matches));
    if (!open) return;
    event.preventDefault();
    closeFilterDrawer(open);
  });
  narrowScreen.addEventListener("change", syncArchiveDrawer);
  narrowScreen.addEventListener("change", placeTodayAgenda);
  // 경계를 넘나들면 자리도 따라와야 한다 — 안 하면 리사이즈한 사람만 어긋난 채 본다.
  railScreen.addEventListener("change", () => { if (appReady) renderBriefing(); });
  syncArchiveDrawer();
}

/* ── 통합 검색: 입력 즉시 그룹 결과 ─────────────────────────────────
   전부 초기 로드된 JSON 위에서 도는 클라이언트 검색이다 — 다이얼로그를 다시
   열어도 네트워크 요청 0. 점수는 상수로 박아 재량을 없앤다. 결과 그룹 순서는
   이슈 → 대상 → 주제 → 국가 → 발간물. */
const SEARCH_SCORE = {
  issueTitleExact: 100, issueTitleStart: 70, issueTitleHas: 50, issueTagHas: 35, issueSummaryHas: 15,
  entityNameExact: 100, entityEnExact: 90, entityAliasExact: 85, entityPrefix: 60, entityHas: 30,
  pubTitleHas: 60, pubOrgHas: 40, pubGistHas: 20, pubBriefHas: 10,
};
// 검색어·대상 텍스트 공통 정규화 — 소문자화 + 하이픈·중점·슬래시·점 제거.
// 'X-energy'와 'xenergy', '1 호기'와 '1호기'가 같은 것으로 읽히게 한다.
function searchNormalize(value) {
  return String(value || "").toLowerCase().replace(/[\s\-–—·./]+/g, "");
}
// 도메인 동의어 — 어느 쪽으로 검색해도 짝을 함께 찾는다. 엔티티 동의어는
// 레지스트리 aliases 가 담당하므로 여기는 주제어만 둔다.
const SEARCH_SYNONYMS = [["smr", "소형모듈원자로"], ["사용후핵연료", "방사성폐기물"]];
function searchVariants(query) {
  const norm = searchNormalize(query);
  const variants = new Set([norm]);
  // '고리 1호기'처럼 호기까지 쓴 질의 — 데이터에 그 호기가 아직 없어도
  // 발전소 이름으로는 찾아져야 한다. 원형('고리1호기')이 먼저 매칭되므로
  // 호기 데이터가 생기면 자연히 그쪽이 이긴다.
  const unit = norm.match(/^(.+?)\d+호기$/);
  if (unit && unit[1].length >= 2) variants.add(unit[1]);
  SEARCH_SYNONYMS.forEach(pair => {
    pair.forEach((word, index) => {
      if (norm.includes(word)) variants.add(norm.replace(word, pair[1 - index]));
    });
  });
  return [...variants].filter(Boolean);
}
function searchHit(text, variants) {
  const norm = searchNormalize(text);
  return variants.some(variant => norm.includes(variant));
}

function searchIssuesQuick(variants, limit) {
  const scored = [];
  // 해외 AI 이슈도 같은 검색창에서 찾힌다(탐색 탭의 '해외 AI' 범위와 같은 데이터).
  (SAFETY_EDITION ? sfIssues() : [...state.issues, ...aiIssues()]).forEach(issue => {
    const title = searchNormalize(issue.title);
    let score = 0;
    if (variants.some(v => title === v)) score = SEARCH_SCORE.issueTitleExact;
    else if (variants.some(v => title.startsWith(v))) score = SEARCH_SCORE.issueTitleStart;
    else if (variants.some(v => title.includes(v))) score = SEARCH_SCORE.issueTitleHas;
    else if ((issue.tags || []).some(tag => searchHit(tag, variants))) score = SEARCH_SCORE.issueTagHas;
    else if (searchHit(issue.summary, variants) || searchHit(issue.implication, variants)
      || (SAFETY_EDITION && searchHit(sfSearchText(issue), variants))) score = SEARCH_SCORE.issueSummaryHas;
    if (score) scored.push({ score, issue });
  });
  scored.sort((a, b) => b.score - a.score || String(b.issue.last_seen).localeCompare(String(a.issue.last_seen)));
  return scored.slice(0, limit);
}

function searchEntitiesQuick(variants, limit) {
  const scored = [];
  (state.entities?.entities || []).forEach(entity => {
    const kr = searchNormalize(entity.name_kr);
    const en = searchNormalize(entity.name_en);
    const aliases = (entity.aliases || []).map(searchNormalize);
    let score = 0;
    if (variants.some(v => kr === v)) score = SEARCH_SCORE.entityNameExact;
    else if (en && variants.some(v => en === v)) score = SEARCH_SCORE.entityEnExact;
    else if (variants.some(v => aliases.includes(v))) score = SEARCH_SCORE.entityAliasExact;
    else if (variants.some(v => kr.startsWith(v) || aliases.some(alias => alias.startsWith(v)))) score = SEARCH_SCORE.entityPrefix;
    else if (variants.some(v => kr.includes(v) || en.includes(v))) score = SEARCH_SCORE.entityHas;
    if (!score) return;
    // 0건 대상: 정확 명칭 일치는 상단 그대로(찾은 게 맞으니), 포함 일치는
    // 이슈 보정 없이 하위로 — '관련 이슈 없음'을 함께 말한다.
    const bonus = Math.min(entity.issue_count || 0, 10);
    scored.push({ score: score + bonus, entity });
  });
  scored.sort((a, b) => b.score - a.score || (b.entity.issue_count || 0) - (a.entity.issue_count || 0));
  return scored.slice(0, limit);
}

function searchPubsQuick(variants, limit) {
  const scored = [];
  (state.pubs?.items || []).forEach(item => {
    if (!item || typeof item !== "object" || !item.url) return;
    let score = 0;
    let brief = "";
    if (searchHit(item.title_kr, variants) || searchHit(item.title, variants)) score = SEARCH_SCORE.pubTitleHas;
    else if (searchHit(item.org_kr, variants) || searchHit(item.org, variants)) score = SEARCH_SCORE.pubOrgHas;
    else if (searchHit(item.gist, variants)) score = SEARCH_SCORE.pubGistHas;
    else {
      // toc.briefs 는 데이터셋에서 가장 밀도 높은 문장들 — 단, 스니펫은 일치한
      // 한 문장만 보여준다(다 펼치면 검색 결과가 목차 사본이 된다).
      brief = (item.toc?.briefs || []).find(line => searchHit(line, variants)) || "";
      if (brief) score = SEARCH_SCORE.pubBriefHas;
    }
    if (score) scored.push({ score, item, brief });
  });
  scored.sort((a, b) => b.score - a.score || String(b.item.date || "").localeCompare(String(a.item.date || "")));
  return scored.slice(0, limit);
}

function searchLabelChips(variants, labels, limit) {
  return Object.entries(labels)
    .filter(([, label]) => searchHit(label, variants))
    .slice(0, limit);
}

function loadRecentSearches() {
  try {
    const raw = JSON.parse(localStorage.getItem("nuclens-recent-searches") || "[]");
    return Array.isArray(raw) ? raw.filter(item => typeof item === "string").slice(0, 8) : [];
  } catch { return []; }
}
function saveRecentSearch(query) {
  const value = normalizedSearch(query);
  if (value.length < 2) return;   // 1글자·공백은 저장하지 않는다
  const rest = loadRecentSearches().filter(item => item !== value);
  try { localStorage.setItem("nuclens-recent-searches", JSON.stringify([value, ...rest].slice(0, 8))); }
  catch { /* 저장 실패는 검색을 막지 않는다 */ }
}
function removeRecentSearch(query) {
  try {
    localStorage.setItem("nuclens-recent-searches",
      JSON.stringify(loadRecentSearches().filter(item => item !== query)));
  } catch { /* 동일 */ }
}

let searchActiveIndex = -1;
function searchOptionRow(id, body, dataset) {
  const attrs = Object.entries(dataset).map(([key, value]) => `data-${key}="${esc(value)}"`).join(" ");
  return `<div class="search-option" role="option" id="${id}" aria-selected="false" ${attrs}>${body}</div>`;
}

function renderSearchResults() {
  const box = document.getElementById("globalSearchResults");
  const input = document.getElementById("globalSearch");
  if (!box || !input) return;
  searchActiveIndex = -1;
  input.setAttribute("aria-activedescendant", "");
  const query = normalizedSearch(input.value);
  if (!query) {
    const recent = loadRecentSearches();
    const groups = [];
    if (recent.length) {
      groups.push(`<div class="search-group"><h3>최근 검색<button type="button" class="search-clear-recent" data-recent-clear>전체 삭제</button></h3>`
        + recent.map((item, index) => searchOptionRow(`sr-${index}`,
          `<span>${esc(item)}</span><button type="button" class="search-remove" data-recent-remove="${esc(item)}" aria-label="‘${esc(item)}’ 삭제">×</button>`,
          { "search-query": item })).join("")
        + "</div>");
    }
    // 검색어를 아직 안 친 화면이 빈 상자면 안 된다 — 탐색 허브와 같은 대상
    // 목록을 시작점으로 깐다(데이터도 경로도 재사용, data-search-entity 는
    // applySearchResult 가 이미 처리한다). 결과가 아니라 시작점이므로 최근
    // 검색 아래에 선다.
    const starters = (state.entities?.entities || [])
      .filter(entity => entity.issue_count > 0)
      .slice(0, 6);
    if (starters.length) {
      groups.push(`<div class="search-group"><h3>지금 많이 등장하는 대상</h3>`
        + starters.map(entity => searchOptionRow(`sr-e${entity.id}`,
          `<span><small>${esc(ENTITY_TYPE_LABELS[entity.type] || "")}</small> ${esc(entity.name_kr)}</span><small>이슈 ${entity.issue_count}건</small>`,
          { "search-entity": entity.id })).join("")
        + "</div>");
    }
    box.innerHTML = groups.join("");
    input.setAttribute("aria-expanded", String(groups.length > 0));
    return;
  }
  const variants = searchVariants(query);
  const perGroup = narrowScreen.matches ? 3 : 5;
  let optionIndex = 0;
  const groups = [];
  const issues = searchIssuesQuick(variants, perGroup);
  if (issues.length) {
    groups.push(`<div class="search-group"><h3>${SAFETY_EDITION ? "사건" : "이슈"}</h3>${issues.map(({ issue }) => searchOptionRow(
      `sr-${optionIndex++}`,
      `<span>${esc(issue.title)}</span><small>${esc(dateLabel(issue.last_seen))} · ${esc(issue.region || "")}</small>`,
      { "search-issue": issue.issue_id })).join("")}</div>`);
  }
  const entities = searchEntitiesQuick(variants, narrowScreen.matches ? 3 : 4);
  if (entities.length) {
    groups.push(`<div class="search-group"><h3>대상</h3>${entities.map(({ entity }) => searchOptionRow(
      `sr-${optionIndex++}`,
      `<span><small>${esc(ENTITY_TYPE_LABELS[entity.type] || "")}</small> ${esc(entity.name_kr)}</span>`
      + `<small>${entity.issue_count ? `이슈 ${entity.issue_count}건` : "관련 이슈 없음"}</small>`,
      { "search-entity": entity.id })).join("")}</div>`);
  }
  // 주제·국가 칩은 브리핑 카탈로그의 분류다. 안전 사건에는 그 값이 없어 누르면 0건이 된다.
  const topics = SAFETY_EDITION ? [] : searchLabelChips(variants, TOPIC_LABELS, narrowScreen.matches ? 3 : 4);
  if (topics.length) {
    groups.push(`<div class="search-group"><h3>주제</h3>${topics.map(([key, label]) => searchOptionRow(
      `sr-${optionIndex++}`, `<span>${esc(label)}</span>`, { "search-topic": key })).join("")}</div>`);
  }
  const countries = SAFETY_EDITION ? [] : searchLabelChips(variants, COUNTRY_LABELS, narrowScreen.matches ? 3 : 4);
  if (countries.length) {
    groups.push(`<div class="search-group"><h3>국가</h3>${countries.map(([, label]) => searchOptionRow(
      `sr-${optionIndex++}`, `<span>${esc(label)}</span>`, { "search-country": label })).join("")}</div>`);
  }
  const pubs = searchPubsQuick(variants, narrowScreen.matches ? 3 : 4);
  if (pubs.length) {
    groups.push(`<div class="search-group"><h3>발간물</h3>${pubs.map(({ item, brief }) => searchOptionRow(
      `sr-${optionIndex++}`,
      `<span>${esc(item.title_kr || item.title)}</span>`
      + `<small>${esc(item.org_kr || item.org || "")}${item.date ? ` · ${esc(dateLabel(item.date))}` : ""}</small>`
      + (brief ? `<em class="search-brief">${esc(brief)}</em>` : ""),
      { "search-pub": item.url })).join("")}</div>`);
  }
  box.innerHTML = groups.length ? groups.join("") : `<div class="search-empty">
    <p>조건에 맞는 결과가 없습니다 — ${SAFETY_EDITION ? "사고 유형이나 발전소 이름으로" : "주제나 국가명으로"} 시작해 보세요.</p>
    <div class="hub-chips">${(SAFETY_EDITION ? ["추락", "질식", "월성"] : ["SMR", "계속운전", "미국"]).map(word =>
    `<button type="button" class="hub-chip" data-search-starter="${esc(word)}">${esc(word)}</button>`).join("")}</div>
  </div>`;
  input.setAttribute("aria-expanded", String(groups.length > 0));
}

function searchOptions() {
  return [...document.querySelectorAll("#globalSearchResults [role=\"option\"]")];
}
function moveSearchActive(delta) {
  const options = searchOptions();
  if (!options.length) return;
  searchActiveIndex = (searchActiveIndex + delta + options.length) % options.length;
  options.forEach((option, index) => {
    option.classList.toggle("active", index === searchActiveIndex);
    option.setAttribute("aria-selected", String(index === searchActiveIndex));
  });
  const active = options[searchActiveIndex];
  document.getElementById("globalSearch").setAttribute("aria-activedescendant", active.id);
  active.scrollIntoView({ block: "nearest" });
}

// 결과 선택 — 종류마다 목적지가 다르다. 공통 규칙: 필터는 깨끗한 상태에서
// 그 하나만 세운다(허브와 같은 계약).
function applySearchResult(option) {
  const dialog = document.getElementById("globalSearchDialog");
  const data = option.dataset;
  if (data.recentClear !== undefined) return;   // 별도 처리
  if (data.searchQuery) {
    document.getElementById("globalSearch").value = data.searchQuery;
    renderSearchResults();
    return;
  }
  if (data.searchStarter) {
    document.getElementById("globalSearch").value = data.searchStarter;
    renderSearchResults();
    return;
  }
  saveRecentSearch(document.getElementById("globalSearch").value);
  if (data.searchIssue) {
    dialog.close();
    openIssueDialog(data.searchIssue);
    return;
  }
  if (data.searchPub) {
    const url = safeUrl(data.searchPub);
    if (url) window.open(url, "_blank", "noopener");
    return;
  }
  const reset = () => {
    state.archiveQuery = "";
    state.archiveEntity = "";
    state.archiveRegion = "전체";
    state.archiveTopic = "전체";
  state.archiveDomain = "";
    state.archivePeriod = "all";
    state.archiveVerification = "전체";
  };
  if (data.searchEntity) { reset(); state.archiveEntity = data.searchEntity; }
  else if (data.searchTopic) { reset(); state.archiveTopic = data.searchTopic; }
  else if (data.searchCountry) { reset(); state.archiveQuery = normalizedSearch(data.searchCountry); }
  else return;
  dialog.close();
  document.getElementById("globalSearch").value = "";
  switchView("search");
  renderArchiveSearch(true);
  syncUrl("push");
}

function openGlobalSearch() {
  const dialog = document.getElementById("globalSearchDialog");
  const input = document.getElementById("globalSearch");
  input.value = state.archiveQuery;
  if (!dialog.open) dialog.showModal();
  renderSearchResults();
  requestAnimationFrame(() => { input.focus(); input.select(); });
}

function applyTheme(theme, persist = false) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#0d1613" : "#12251e";
  const button = document.getElementById("themeToggle");
  button.setAttribute("aria-label", theme === "dark" ? "라이트 모드 켜기" : "다크 모드 켜기");
  if (persist) localStorage.setItem("nuclens-theme", theme);
}

function initializeTheme() {
  const saved = localStorage.getItem("nuclens-theme");
  applyTheme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
}

function stepBriefing(direction) {
  const dates = briefingDates();
  const nextIndex = dates.indexOf(state.briefingDate) + direction;
  if (nextIndex < 0 || nextIndex >= dates.length) return;
  state.briefingDate = dates[nextIndex];
  renderDateSelect();
  renderBriefing();
  renderSystemStatus();
  syncUrl();
}

function handleIssueAction(event) {
  const agenda = event.target.closest("[data-agenda-issue]");
  if (agenda) {
    const target = document.getElementById(`issue-card-${agenda.dataset.agendaIssue}`);
    if (target) {
      target.scrollIntoView({ block: "start", behavior: prefersReducedMotion() ? "auto" : "smooth" });
      target.classList.add("agenda-target");
      window.setTimeout(() => target.classList.remove("agenda-target"), 1200);
    } else {
      openIssueDialog(agenda.dataset.agendaIssue);
    }
    return true;
  }
  const agendaToggle = event.target.closest("[data-agenda-toggle]");
  if (agendaToggle) {
    const id = agendaToggle.dataset.agendaToggle;
    state.agendaId = state.agendaId === id ? "" : id;
    renderAgendaBlock();
    syncUrl();
    return true;
  }
  const openAgenda = event.target.closest("[data-open-agenda]");
  if (openAgenda) { openAgendaInReport(openAgenda.dataset.openAgenda); return true; }
  const openPrecedent = event.target.closest("[data-open-precedent]");
  if (openPrecedent) {
    const item = document.getElementById(`prec-${openPrecedent.dataset.openPrecedent}`);
    if (item) {
      item.open = true;
      item.scrollIntoView({ block: "start", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    }
    return true;
  }
  const agendaPack = event.target.closest("[data-copy-agenda]");
  if (agendaPack) { copyAgendaPack(agendaPack, agendaPack.dataset.copyAgenda); return true; }
  const copy = event.target.closest("[data-copy-issue]");
  if (copy) { copyIssueReport(copy, copy.dataset.copyIssue); return true; }
  const pack = event.target.closest("[data-pack-issue]");
  if (pack) { copyIssuePack(pack, pack.dataset.packIssue); return true; }
  const savedPack = event.target.closest("[data-pack-saved]");
  if (savedPack) { copySavedPack(savedPack); return true; }
  const weeklyOutline = event.target.closest("[data-copy-weekly]");
  if (weeklyOutline) { copyWeeklyOutline(weeklyOutline); return true; }
  // 먼저 볼 3건의 2단계 펼침. 안쪽 액션(data-issue-id 등)은 위에서 이미 걸러졌다.
  const pick = event.target.closest(".pick-open");
  if (pick) {
    const open = pick.getAttribute("aria-expanded") === "true";
    pick.setAttribute("aria-expanded", String(!open));
    const panel = document.getElementById(pick.getAttribute("aria-controls"));
    if (panel) panel.hidden = open;
    pick.closest(".pick-card")?.classList.toggle("is-open", !open);
    return true;
  }
  const save = event.target.closest("[data-save-issue]");
  if (save) { toggleSaved(save.dataset.saveIssue); return true; }
  const share = event.target.closest("[data-share-issue]");
  if (share) { shareIssue(share.dataset.shareIssue); return true; }
  const detail = event.target.closest("[data-issue-id]");
  if (detail) {
    // 데스크톱 오늘 브리핑에서는 모달 대신 우측 근거 패널을 갈아끼운다.
    // 모바일·딥링크·아카이브는 그대로 다이얼로그 — /issue/<id>/ 정적 페이지
    // 113개가 부팅 시 openIssueDialog 를 부르므로 그 경로는 살아 있어야 한다.
    // 패널 안의 '전체 상세'(data-force-dialog)는 언제나 다이얼로그를 연다.
    if (!detail.dataset.forceDialog && state.view === "news" && railIsActive()) {
      recordRecentIssue(detail.dataset.issueId);
      state.railIssueId = detail.dataset.issueId;
      renderEvidenceRail();
      document.getElementById("evidenceRail")?.scrollIntoView({ block: "nearest", behavior: prefersReducedMotion() ? "auto" : "smooth" });
      return true;
    }
    openIssueDialog(detail.dataset.issueId);
    return true;
  }
  // 행 전체 클릭 — hover 가 행을 켜는데 제목만 눌리던 어긋남을 접는다.
  // 버튼·링크는 위에서 이미 걸렀고, 텍스트를 긁는 중(드래그 선택)이면 열지
  // 않는다. 동작은 제목 클릭과 완전히 같아야 하므로 새 경로를 만들지 않고
  // 제목 버튼에 위임한다.
  const row = event.target.closest("[data-issue-card]");
  if (row && !event.target.closest("a, button") && window.getSelection().isCollapsed) {
    const title = row.querySelector(".issue-title-button");
    if (title) { title.click(); return true; }
  }
  return false;
}

// 패널은 사이드바가 실제로 보이는 폭에서만 쓴다. style.css 의
// `.briefing-sidebar { display: none }` 가 좁은 화면에서 사이드바를 숨기므로,
// 폭을 숫자로 다시 적지 않고 렌더 결과를 직접 본다 — 값이 두 곳에 있으면 갈라진다.
function railIsActive() {
  const sidebar = document.querySelector(".briefing-sidebar");
  return !!sidebar && getComputedStyle(sidebar).display !== "none";
}

function bind() {
  // 해시 이동만으로는 SPA의 URL 동기화 뒤 포커스가 링크에 남는 브라우저가 있다.
  // 반복 헤더를 실제로 건너뛰도록 본문을 명시적으로 포커스한다.
  document.querySelector(".skip-link")?.addEventListener("click", event => {
    const main = document.getElementById("main");
    if (!main) return;
    event.preventDefault();
    main.focus({ preventScroll: true });
    main.scrollIntoView({ behavior: "auto", block: "start" });
  });
  const viewHandler = event => {
    const button = event.target.closest("button[data-view]");
    if (button) switchView(button.dataset.view);
  };
  document.getElementById("mainTabs").addEventListener("click", viewHandler);
  document.getElementById("mobileTabs").addEventListener("click", viewHandler);
  document.querySelectorAll(".safety-tabs").forEach(tabs => tabs.addEventListener("click", viewHandler));
  document.body.addEventListener("click", event => {
    const go = event.target.closest("[data-go-view]");
    if (go) switchView(go.dataset.goView);
    const saved = event.target.closest("[data-go-saved]");
    if (saved) {
      switchView("search");
      document.getElementById("search-saved")?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth" });
    }
    // 톰스톤의 '제목으로 다시 찾기' — 저장 당시 제목을 검색어로 탐색에 넘긴다.
    const requery = event.target.closest("[data-requery]");
    if (requery) {
      state.archiveQuery = normalizedSearch(requery.dataset.requery);
      state.archiveEntity = "";
      switchView("search");
      renderArchiveSearch(true);
      syncUrl("push");
    }
    const pubsOrg = event.target.closest("[data-pubs-org]");
    if (pubsOrg) { state.pubsOrg = pubsOrg.dataset.pubsOrg; renderPubs(); }
    const keyword = event.target.closest("[data-keyword]");
    if (keyword) {
      state.archiveQuery = normalizedSearch(keyword.dataset.keyword);
      document.getElementById("globalSearch").value = state.archiveQuery;
      switchView("search");
    }
    if (event.target.closest("[data-clear-briefing]")) clearBriefingFilters();
    const scope = event.target.closest("[data-archive-scope]");
    if (scope) setArchiveScope(scope.dataset.archiveScope);
    if (event.target.closest("[data-clear-archive]")) clearArchiveFilters();
  });
  // 홈 목차(#tocList)는 이 위임을 타지 않는다 — 행이 통째로 <a href> 라 브라우저가
  // 상세 페이지로 보낸다. 반면 '먼저 볼 3건'(#pickList)은 <button> 이라 위임이
  // 필요하다(펼침·전체 내용 보기·저장). 나머지는 다이얼로그를 여는 화면들이다.
  ["pickList", "aiTocList", "aiPendingList", "dlTocList", "dlPendingList", "dlStage",
   "sfTocList", "sfPendingList",
   "archiveIssueList", "savedIssueList", "reportCandidateList", "issueDialog", "thisWeekBody",
   "weeklyReportBody", "insightList",
   "recentIssueList"].forEach(id => {
    document.getElementById(id).addEventListener("click", handleIssueAction);
  });
  document.getElementById("clearRecentIssues")?.addEventListener("click", () => {
    try { localStorage.removeItem("nuclens-recent-issues"); } catch { /* 무해 */ }
    renderRecentIssues();
  });
  // '놓친 브리핑부터 보기' — 지난 브리핑 행(data-go-date)과 같은 경로.
  document.getElementById("returnNote")?.addEventListener("click", event => {
    const jump = event.target.closest("[data-return-date]");
    if (!jump || !briefingDates().includes(jump.dataset.returnDate)) return;
    state.briefingDate = jump.dataset.returnDate;
    renderDateSelect();
    renderBriefing();
    renderSystemStatus();
    syncUrl();
    document.getElementById("leadIssue")?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth" });
  });
  // 발견 허브·엔티티 헤더는 필터 조작 전용 — 이슈 액션 위임과 분리해 받는다.
  ["exploreHub", "entityHeader"].forEach(id => {
    document.getElementById(id).addEventListener("click", handleHubAction);
  });
  // 팔로우 패널 — 대상 열기(그 시점에 확인 처리)·해제. 저장 화면 진입만으로는
  // 목차('그 밖의 이슈')와 변화 행의 제목은 진짜 <a href="/issue/…/"> 다 —
  // 새 탭·주소 복사·크롤러가 쓰는 주소라 버튼으로 바꾸지 않는다. 다만 평범한
  // 좌클릭까지 **통째 페이지 이동**으로 보내면, 그 정적 페이지도 index.html
  // 사본이라 앱이 처음부터 다시 부팅한다. 그러면 닫고 나올 때 issueHistoryOwned
  // 가 false 라 history.back() 없이 replaceState("/") 만 하고, 사용자는 갓
  // 부팅한 홈에 떨어진다 — '나머지 N건 펼치기'로 펼쳐 둔 목차가 도로 접히고
  // 스크롤도 최상단이다(사용자 보고 2026-09-18).
  //
  // 같은 문서 안에서 다이얼로그를 열고 pushState 로만 주소를 바꾸면, 닫기가
  // history.back() 을 타서 눌렀던 그 자리로 그대로 돌아온다. 수식 클릭
  // (ctrl/cmd/shift/alt·가운데 버튼)과 모르는 이슈 주소는 손대지 않고 서버로
  // 보낸다 — 새 탭으로 여는 길과 딥링크는 그대로 살아 있어야 한다.
  document.body.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href^="/issue/"]');
    if (!link || link.target === "_blank") return;
    const issueId = issueIdFromPath(new URL(link.href, location.origin).pathname);
    if (!issueId || !currentIssueById(issueId)) return;
    event.preventDefault();
    openIssueDialog(issueId);
  });
  // 확인 처리하지 않는다(주석 계약은 index.html 의 followPanel 에).
  // 목차의 분류 칩 — 누르면 탐색 탭에서 같은 주제가 모인 목록으로 간다.
  // handleHubAction 이 아카이브 필터를 초기화하고 주제를 걸므로 그대로 태우고,
  // 홈에서 눌렀으니 화면만 옮겨 준다.
  document.getElementById("tocList").addEventListener("click", event => {
    const domainChip = event.target.closest("[data-hub-domain]");
    if (domainChip) {
      // 제자리 필터(토글). 지난 기사까지 보려면 꼬리의 '지난 기사까지' 링크.
      const domain = domainChip.dataset.hubDomain;
      homeDomainFilter = homeDomainFilter === domain ? "" : domain;
      renderBriefing();
      return;
    }
    if (!event.target.closest("[data-hub-topic]")) return;
    handleHubAction(event);
    switchView("search");
  });
  document.getElementById("followPanel").addEventListener("click", event => {
    const unfollow = event.target.closest("[data-unfollow]");
    if (unfollow) { toggleFollow(unfollow.dataset.unfollow); return; }
    const open = event.target.closest("[data-follow-open]");
    if (!open) return;
    markEntitySeen(open.dataset.followOpen);
    state.archiveQuery = "";
    state.archiveEntity = open.dataset.followOpen;
    state.archiveRegion = "전체";
    state.archiveTopic = "전체";
  state.archiveDomain = "";
    state.archivePeriod = "all";
    state.archiveVerification = "전체";
    switchView("search");
    renderArchiveSearch(true);
    syncUrl("push");
  });
  // 지난 브리핑 행 — 그 날짜의 오늘 화면으로 점프(dateSel 변경과 같은 경로).
  document.getElementById("briefingTimelineList").addEventListener("click", event => {
    const row = event.target.closest("[data-go-date]");
    if (!row || !briefingDates().includes(row.dataset.goDate)) return;
    state.briefingDate = row.dataset.goDate;
    renderDateSelect();
    renderBriefing();
    renderSystemStatus();
    switchView("news");
  });

  const briefAudio = document.getElementById("audioEl");
  document.getElementById("audioToggle").addEventListener("click", () => {
    if (briefAudio.paused) briefAudio.play().catch(() => {});
    else briefAudio.pause();
  });
  document.getElementById("audioRates").addEventListener("click", event => {
    const button = event.target.closest("[data-rate]");
    if (!button) return;
    const rate = Number(button.dataset.rate);
    if (!AUDIO_RATES.includes(rate)) return;
    localStorage.setItem("nuclens-audio-rate", String(rate));
    briefAudio.playbackRate = rate;
    syncAudioRateButtons();
  });
  document.getElementById("audioModes").addEventListener("click", event => {
    const button = event.target.closest("[data-audio-mode]");
    if (!button || button.hidden) return;
    state.audioMode = button.dataset.audioMode;
    localStorage.setItem("nuclens-audio-mode", state.audioMode);
    renderAudioBrief(currentBriefing());
  });
  // playbackRate 는 src 교체 때 1.0 으로 돌아온다 — 재생 시작마다 다시 얹는다.
  briefAudio.addEventListener("play", () => {
    briefAudio.playbackRate = audioRate();
    updateAudioToggle(true);
    // 좁은 화면에서 접혀 있던 배속 세그먼트를 이때 펼친다 — 듣기 시작한
    // 사용자에게만 의미 있는 조절이라 그 전에는 첫 화면 공간을 안 쓴다.
    document.getElementById("audioBrief").classList.add("started");
  });
  briefAudio.addEventListener("pause", () => updateAudioToggle(false));
  briefAudio.addEventListener("ended", () => updateAudioToggle(false));
  const audioSeek = document.getElementById("audioSeek");
  // preload="none" 은 데이터 요금을 아끼는 선택인데, 그 대가로 재생 전에는
  // duration 이 없어 currentTime 대입이 조용히 무시된다. 바에는 메타 추정치
  // max 가 이미 있어 핸들은 움직이므로, 첫 드래그가 사라지는 모양이 된다.
  // 첫 상호작용에서만 메타데이터를 당겨 온다.
  const ensureAudioMetadata = () => {
    if (briefAudio.readyState === 0 && briefAudio.dataset.src) {
      briefAudio.preload = "metadata";
      briefAudio.load();
    }
  };
  const audioMetaReady = () =>
    Number.isFinite(briefAudio.duration) && briefAudio.duration > 0;
  const replayPendingSeek = () => {
    if (audioPendingSeek !== null && audioMetaReady()) {
      briefAudio.currentTime = audioPendingSeek;
      audioPendingSeek = null;
    }
  };
  // 브라우저가 실측한 길이가 메타 추정치보다 정확하다 — 로드되면 갈아끼운다.
  briefAudio.addEventListener("loadedmetadata", () => {
    if (audioMetaReady()) audioSeek.max = String(Math.ceil(briefAudio.duration));
    replayPendingSeek();
  });
  briefAudio.addEventListener("durationchange", replayPendingSeek);
  briefAudio.addEventListener("canplay", replayPendingSeek);
  // input = 드래그 중(잡음), change = 손을 뗀 순간(확정). 매 프레임 시크하면
  // 디코더가 따라오느라 더듬거린다 — 확정에서만 실제로 옮긴다.
  audioSeek.addEventListener("input", () => {
    audioSeekHeld = true;
    ensureAudioMetadata();
  });
  audioSeek.addEventListener("change", () => {
    audioSeekHeld = false;
    const target = Number(audioSeek.value);
    if (audioMetaReady()) {
      briefAudio.currentTime = target;
    } else {
      audioPendingSeek = target;
      ensureAudioMetadata();
    }
  });
  briefAudio.addEventListener("timeupdate", () => {
    const total = Number.isFinite(briefAudio.duration) && briefAudio.duration > 0
      ? briefAudio.duration : activeAudioVariant()?.duration_sec;
    // 드래그 중에는 손 위치를 덮어쓰지 않는다
    if (!audioSeekHeld) {
      audioSeek.value = String(Math.floor(briefAudio.currentTime));
    }
    document.getElementById("audioTime").textContent =
      `${fmtClock(briefAudio.currentTime)} / ${fmtClock(total)}${audioPartialSuffix()}`;
  });
  // 캐시 유실 등으로 한 variant의 mp3가 404여도 다른 브리핑까지 숨기지 않는다.
  // 날짜+모드 단위로 실패를 기억하고 즉시 다른 variant로 fallback한다.
  briefAudio.addEventListener("error", () => {
    const briefing = currentBriefing();
    if (briefing) state.audioFailures.add(audioFailureKey(briefing, state.audioMode));
    renderAudioBrief(briefing);
  });

  document.getElementById("closeArchiveFilters").addEventListener("click", () => closeFilterDrawer(document.getElementById("archiveFilterDrawer")));
  initFilterDrawers();
  document.getElementById("dateSel").addEventListener("change", event => {
    state.briefingDate = event.target.value;
    renderDateSelect();
    renderBriefing();
    renderSystemStatus();
    syncUrl();
  });
  document.getElementById("prevDay").addEventListener("click", () => stepBriefing(1));
  // 해외 AI 회차 이동·필터. 회차 목록은 최신순이라 '이전'이 +1 이다(stepBriefing 과 같은 방향).
  document.getElementById("aiPrevDay").addEventListener("click", () => stepAiRound(1));
  document.getElementById("aiNextDay").addEventListener("click", () => stepAiRound(-1));
  document.getElementById("aiDateSel").addEventListener("change", event => {
    state.aiDate = event.target.value;
    state.aiSpan = "day";
    renderAi();
    syncUrl();
  });
  document.getElementById("aiSpan").addEventListener("click", event => {
    const button = event.target.closest("[data-ai-span]");
    if (!button || button.dataset.aiSpan === state.aiSpan) return;
    state.aiSpan = button.dataset.aiSpan;
    renderAi();
    syncUrl();
  });
  document.getElementById("aiFilters").addEventListener("click", event => {
    const area = event.target.closest("[data-ai-area]");
    const maturity = event.target.closest("[data-ai-maturity]");
    const scope = event.target.closest("[data-ai-scope]");
    if (area) state.aiArea = area.dataset.aiArea;
    else if (maturity) state.aiMaturity = maturity.dataset.aiMaturity;
    else if (scope) state.aiScope = scope.dataset.aiScope;
    else return;
    renderAi();
  });
  document.getElementById("aiToSearch").addEventListener("click", () => {
    state.archiveScope = "ai";
    renderTopicSelects();
    switchView("search");
  });
  // 신규원전 공론화 — 회차 이동·보기 범위·목록 단위·필터. 방향은 AI 탭과 같다.
  document.getElementById("dlPrevDay").addEventListener("click", () => stepDlRound(1));
  document.getElementById("dlNextDay").addEventListener("click", () => stepDlRound(-1));
  document.getElementById("dlDateSel").addEventListener("change", event => {
    state.dlDate = event.target.value;
    state.dlSpan = "day";
    renderDl();
    syncUrl();
  });
  document.getElementById("dlSpan").addEventListener("click", event => {
    const button = event.target.closest("[data-dl-span]");
    if (!button || button.dataset.dlSpan === state.dlSpan) return;
    state.dlSpan = button.dataset.dlSpan;
    renderDl();
    syncUrl();
  });
  document.getElementById("dlMode").addEventListener("click", event => {
    const button = event.target.closest("[data-dl-mode]");
    if (!button || button.dataset.dlMode === state.dlMode) return;
    state.dlMode = button.dataset.dlMode;
    renderDl();
    syncUrl();
  });
  document.getElementById("dlFilters").addEventListener("click", event => {
    const stage = event.target.closest("[data-dl-stage]");
    const actor = event.target.closest("[data-dl-actor]");
    const stance = event.target.closest("[data-dl-stance]");
    if (stage) state.dlStage = stage.dataset.dlStage;
    else if (actor) state.dlActor = actor.dataset.dlActor;
    else if (stance) state.dlStance = stance.dataset.dlStance;
    else return;
    renderDl();
  });
  document.getElementById("dlToSearch").addEventListener("click", () => {
    state.archiveScope = "deliberation";
    renderTopicSelects();
    switchView("search");
  });
  // 산업·원자력안전 — 회차 이동·보기 범위·필터·「더 보기」.
  document.getElementById("sfPrevDay").addEventListener("click", () => stepSfRound(1));
  document.getElementById("sfNextDay").addEventListener("click", () => stepSfRound(-1));
  document.getElementById("sfDateSel").addEventListener("change", event => {
    state.sfDate = event.target.value;
    state.sfSpan = "day";
    renderSf();
    syncUrl();
  });
  document.getElementById("sfSpan").addEventListener("click", event => {
    const button = event.target.closest("[data-sf-span]");
    if (!button || button.dataset.sfSpan === state.sfSpan) return;
    state.sfSpan = button.dataset.sfSpan;
    renderSf();
    syncUrl();
  });
  document.getElementById("sfFilters").addEventListener("click", event => {
    const button = event.target.closest("[data-sf-field], [data-sf-region]");
    if (!button) return;
    if (button.dataset.sfField) state.sfField = button.dataset.sfField;
    else state.sfRegion = button.dataset.sfRegion;
    renderSf();
    syncUrl();
  });
  document.getElementById("sfFilters").addEventListener("change", event => {
    if (event.target.id !== "sfType") return;
    state.sfType = event.target.value;
    renderSf();
    document.getElementById("sfType").focus();
    syncUrl();
  });
  ["sfTocList", "sfPendingList"].forEach(id => document.getElementById(id).addEventListener("click", event => {
    const more = event.target.closest("[data-sf-more]");
    if (!more) return;
    state.sfOpen.add(more.dataset.sfMore);
    renderSf();
  }));
  document.getElementById("sfToSearch").addEventListener("click", () => {
    state.archiveScope = "safety";
    state.archiveField = state.sfField;
    renderTopicSelects();
    switchView("search");
  });
  document.getElementById("archiveField").addEventListener("click", event => {
    const button = event.target.closest("[data-sf-field]");
    if (!button) return;
    state.archiveField = button.dataset.sfField;
    renderArchiveSearch(true);
    syncUrl();
  });
  document.getElementById("nextDay").addEventListener("click", () => stepBriefing(-1));

  document.getElementById("archiveRegion").addEventListener("change", event => { state.archiveRegion = event.target.value; renderArchiveSearch(true); syncUrl(); });
  document.getElementById("archiveTopic").addEventListener("change", event => { state.archiveTopic = event.target.value; renderArchiveSearch(true); syncUrl(); });
  document.getElementById("archiveVerification").addEventListener("change", event => { state.archiveVerification = event.target.value; renderArchiveSearch(true); syncUrl(); });
  document.getElementById("archiveSort").addEventListener("change", event => { state.archiveSort = event.target.value; renderArchiveSearch(); });
  document.getElementById("archivePeriod").addEventListener("click", event => {
    const button = event.target.closest("[data-period]");
    if (!button) return;
    state.archivePeriod = button.dataset.period;
    setPressed(event.currentTarget, button);
    renderArchiveSearch(true);
    syncUrl();
  });
  document.getElementById("archiveScope").addEventListener("click", event => {
    const button = event.target.closest("[data-scope]");
    if (!button) return;
    setArchiveScope(button.dataset.scope);
  });
  document.getElementById("archiveClear").addEventListener("click", clearArchiveFilters);
  document.getElementById("archiveMore").addEventListener("click", () => { state.archiveLimit += 20; renderArchiveSearch(); });

  // 장기 스토리(Beta). 요소가 hidden 이어도 리스너는 붙여 둔다 — 데이터가
  // 늦게 살아나 크롬이 열릴 때 다시 붙이는 경로를 만들지 않기 위해서다.
  document.getElementById("longTermSort")?.addEventListener("click", event => {
    const button = event.target.closest("[data-sort]");
    if (!button || button.dataset.sort === state.longTermSort) return;
    state.longTermSort = button.dataset.sort;
    state.longTermLimit = 20;
    setPressed(event.currentTarget, button);
    renderLongTerm();
  });
  document.getElementById("longTermMore")?.addEventListener("click", () => {
    state.longTermLimit += 20;
    renderLongTerm();
  });
  document.getElementById("longTermAll")?.addEventListener("click", () => {
    state.threadId = "";
    renderLongTerm();
    syncUrl();
    scrollToPageTop();
  });
  document.getElementById("longTermList")?.addEventListener("click", event => {
    // 하위 사건은 기존 이슈 상세로 보낸다. 카탈로그 창(60일) 밖으로 나간
    // 사건이면 openIssueDialog 가 보관본 경로로 알아서 떨어진다 — 장기
    // 스토리는 정의상 옛 사건을 들고 있으므로 이 갈래가 정상 경로다.
    const eventButton = event.target.closest("[data-thread-event]");
    if (eventButton) { openIssueDialog(eventButton.dataset.threadEvent); return; }
    const titleButton = event.target.closest("[data-thread]");
    if (titleButton) openThread(titleButton.dataset.thread);
  });


  // 워드 클라우드는 실제 글자 폭을 재서 싸므로 판이 화면에 서 있어야 한다.
  // 숨은 탭에서는 clientWidth 가 0 이라 첫 렌더가 아무것도 못 재고, 창 크기가
  // 바뀌면 글자 크기·낱말 수까지 다시 정해야 한다. 둘 다 여기서 받는다.
  const cloudBox = document.getElementById("wordCloud");
  if (cloudBox && typeof ResizeObserver === "function") {
    let repackTimer = 0;
    let lastCloudWidth = 0;
    new ResizeObserver(() => {
      const width = cloudBox.clientWidth;
      // 자기 자신이 높이를 바꾸는 것까지 되받으면 무한히 다시 싼다 — 너비가
      // 실제로 달라졌을 때만 움직인다.
      if (!width || width === lastCloudWidth) return;
      lastCloudWidth = width;
      clearTimeout(repackTimer);
      repackTimer = setTimeout(paintWordCloud, 120);
    }).observe(cloudBox);
  }

  document.getElementById("periodTabs").addEventListener("click", event => {
    const button = event.target.closest("[data-period]");
    if (!button) return;
    state.period = button.dataset.period;
    setPressed(event.currentTarget, button);
    renderTrend();
  });
  document.getElementById("keywordSort").addEventListener("click", event => {
    const button = event.target.closest("[data-sort]");
    if (!button) return;
    state.keywordSort = button.dataset.sort;
    setPressed(event.currentTarget, button);
    renderKeywordTable();
  });

  document.getElementById("globalSearchOpen").addEventListener("click", openGlobalSearch);
  document.getElementById("archiveSearchOpen").addEventListener("click", openGlobalSearch);
  document.getElementById("globalSearchClose").addEventListener("click", () => document.getElementById("globalSearchDialog").close());
  document.getElementById("globalSearchForm").addEventListener("submit", event => {
    event.preventDefault();
    // 화살표로 고른 결과가 있으면 Enter 는 그 결과를 연다. 없으면 기존 경로 —
    // 검색어를 들고 탐색 화면으로 간다(이 경로의 동작·문구는 잠금).
    const active = searchOptions()[searchActiveIndex];
    if (active) { applySearchResult(active); return; }
    saveRecentSearch(document.getElementById("globalSearch").value);
    state.archiveQuery = normalizedSearch(document.getElementById("globalSearch").value);
    document.getElementById("globalSearchDialog").close();
    switchView("search");
    renderArchiveSearch(true);
  });
  let searchDebounce = 0;
  document.getElementById("globalSearch").addEventListener("input", event => {
    const query = normalizedSearch(event.target.value);
    document.getElementById("globalSearchHint").textContent = query ? `“${query}” 검색` : "검색어를 입력하세요.";
    window.clearTimeout(searchDebounce);
    searchDebounce = window.setTimeout(renderSearchResults, 120);
  });
  document.getElementById("globalSearch").addEventListener("keydown", event => {
    if (event.key === "ArrowDown") { event.preventDefault(); moveSearchActive(1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); moveSearchActive(-1); }
  });
  document.getElementById("globalSearchResults").addEventListener("click", event => {
    const removeButton = event.target.closest("[data-recent-remove]");
    if (removeButton) {
      removeRecentSearch(removeButton.dataset.recentRemove);
      renderSearchResults();
      return;
    }
    if (event.target.closest("[data-recent-clear]")) {
      try { localStorage.removeItem("nuclens-recent-searches"); } catch { /* 무해 */ }
      renderSearchResults();
      return;
    }
    const starter = event.target.closest("[data-search-starter]");
    if (starter) { applySearchResult(starter); return; }
    const option = event.target.closest('[role="option"]');
    if (option) applySearchResult(option);
  });
  document.addEventListener("keydown", event => {
    const tag = event.target.tagName;
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag) || event.target.isContentEditable;
    if ((event.key === "/" && !typing) || ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k")) {
      event.preventDefault();
      openGlobalSearch();
    }
  });

  document.getElementById("themeToggle").addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
    if (state.view === "trend") renderSlopeGraph();
  });
  document.getElementById("headerStatus").addEventListener("click", () => document.getElementById("statusDialog").showModal());
  document.getElementById("statusDialogClose").addEventListener("click", () => document.getElementById("statusDialog").close());
  // 달력 — 세 단(이름·문장·출처)이 각각 어디에 걸리는지가 여기 다 있다.
  const calendarSection = document.getElementById("eventCalendar");
  if (calendarSection) {
    calendarSection.addEventListener("click", handleCalendarAction);
    // hover 는 마우스에만. 터치로 들어온 것까지 받으면 탭 한 번에 팝오버와
    // 다이얼로그가 같이 뜨고, 팝오버가 손가락 밑에 남는다.
    //
    // pointerenter 가 아니라 pointerover 를 듣는다 — enter 는 버블하지 않아
    // 칩 안의 점과 이름을 오갈 때마다 나가고 들어온 것으로 잡히고, 팝오버가
    // 깜빡인다. over 는 버블하므로 한 자리에서 받고, 같은 칩이면 다시 그리지
    // 않는 것으로 그 깜빡임을 막는다.
    calendarSection.addEventListener("pointerover", event => {
      if (event.pointerType !== "mouse") return;
      const chip = event.target.closest?.("[data-cal-event]");
      if (chip) showCalendarPopover(chip);
      else hideCalendarPopover();
    });
    calendarSection.addEventListener("pointerleave", hideCalendarPopover);
    // 키보드로 훑는 사람도 근거 문장을 본다 — 포커스가 hover 를 대신한다.
    calendarSection.addEventListener("focusin", event => {
      const chip = event.target.closest("[data-cal-event]");
      if (chip) showCalendarPopover(chip);
    });
    calendarSection.addEventListener("focusout", hideCalendarPopover);
    // 스크롤하면 칩은 움직이고 팝오버는 제자리에 남는다 — 그 순간 어느 칩의
    // 근거인지가 사라지므로 띄워 두지 않는다.
    window.addEventListener("scroll", hideCalendarPopover, { passive: true });
    window.addEventListener("resize", hideCalendarPopover);
  }
  document.getElementById("calendarDialog")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) event.currentTarget.close();
    else handleCalendarAction(event);
  });
  document.getElementById("calendarDialogClose")?.addEventListener(
    "click", () => document.getElementById("calendarDialog").close());
  document.getElementById("issueDialogClose").addEventListener("click", () => closeIssueDialog());
  document.getElementById("issueDialog").addEventListener("cancel", event => { event.preventDefault(); closeIssueDialog(); });
  document.getElementById("issueDialog").addEventListener("click", event => { if (event.target === event.currentTarget) closeIssueDialog(); });
  document.getElementById("issueDialog").addEventListener("close", () => { state.issueId = ""; syncUrl(); });
}

// 화면이 여러 곳에서 서로 다른 말을 하면 사용자는 무엇을 믿을지 정해야 한다.
// 실패했을 때 히어로만 "오늘의 핵심을 정리하고 있습니다"로 남아 있으면, 아래
// 오류 카드와 정면으로 모순된다 — 미완성인지 고장인지 알 수 없는 상태가 된다.
// 여기서 히어로·푸터·헤더·상태띠를 한 문장으로 맞춘다.
function renderFailureCopy(lead, headline) {
  const kicker = document.getElementById("briefingKicker");
  const title = document.getElementById("briefingTitle");
  const header = document.getElementById("headerStatus");
  const footer = document.getElementById("footerStatus");
  if (kicker) kicker.textContent = lead;
  if (title) title.textContent = headline;
  if (header) {
    header.className = "header-status error";
    header.innerHTML = `<i aria-hidden="true"></i><span>${esc(lead)}</span>`;
    header.setAttribute("aria-label", `데이터 상태 ${lead}`);
  }
  // "서비스 상태 확인 중" 은 index.html 의 초기값이다. 실패해도 그대로 남아
  // 있으면 영원히 확인만 하는 것처럼 읽힌다.
  if (footer) footer.textContent = `서비스 상태 ${lead}`;
  // 데이터가 없으면 눌러서 갈 곳도 없다. 남겨두면 죽은 컨트롤이 된다 —
  // renderEmptyBriefing 이 이슈 0건에 하는 처리와 같은 계약.
  for (const id of ["audioBrief", "headlineEvidence", "changedIssues", "showChangedIssues"]) {
    document.getElementById(id)?.setAttribute("hidden", "");
  }
  // 날짜 선택기는 목록이 비어 있어 빈 상자로 남는다. 이전·다음도 갈 데가 없다.
  for (const id of ["dateSel", "prevDay", "nextDay"]) {
    document.getElementById(id)?.setAttribute("disabled", "");
  }
}

function renderLoadError(error) {
  const strip = document.getElementById("systemStatus");
  const willRetry = initRetryCount <= 5;
  const delay = [5000, 20000, 40000, 60000, 90000][Math.max(0, initRetryCount - 1)] || 90000;
  const lead = willRetry ? "연결 실패" : "연결 실패 — 자동 재시도 중단";
  strip.className = "status-strip error";
  strip.innerHTML = `<div class="wrap status-strip-inner"><span class="status-lead"><span class="status-dot" aria-hidden="true"></span><strong>${esc(lead)}</strong></span><span class="status-item">${
    willRetry ? `${Math.round(delay / 1000)}초 뒤 다시 시도합니다` : "'다시 시도'를 눌러 주세요"
  }</span></div>`;
  renderFailureCopy(lead, SAFETY_EDITION ? "안전 소식을 불러오지 못했습니다" : "브리핑을 불러오지 못했습니다");
  // 오류 화면은 목차 자리(#tocList)에 그린다 — 여기서 안 걷으면
  // 실패했는데 스켈레톤만 계속 도는 화면이 된다.
  document.body.classList.remove("booting");
  // 재시도가 끝났는데도 "잠시 후 다시 시도해 주세요"라고 하면 거짓말이 된다 —
  // 그 시점부터는 아무도 다시 시도하지 않는다.
  const guidance = willRetry
    ? `${Math.round(delay / 1000)}초 뒤 자동으로 다시 시도합니다.`
    : "자동 재시도를 5회 모두 실패했습니다. 아래 버튼으로 다시 시도해 주세요.";
  const failed = document.getElementById(SAFETY_EDITION ? "sfTocList" : "tocList");
  if (SAFETY_EDITION) document.getElementById("sfLede").textContent = "";
  failed.innerHTML = `<div class="error-state"><strong>데이터를 불러오지 못했습니다</strong><p>${guidance}</p><small>${esc(error.message)}</small><div><button type="button" id="retryInit">다시 시도</button><a href="mailto:policy174@naver.com">문의</a></div></div>`;
  document.getElementById("retryInit")?.addEventListener("click", () => { initRetryCount = 0; init(); });
  if (willRetry) initRetryTimer = window.setTimeout(init, delay);
}

// ── 부팅 ────────────────────────────────────────────────────────────────
//
// 두 단계다. 1단계는 today.json 한 벌(gzip 87 KB)로 첫 화면을 그리고, 2단계는
// 나머지를 받아 채운다. 종전에는 아래 아홉 개를 **전부 받은 뒤에야** 첫 렌더를
// 했고 그 합이 gzip 6.01 MB 였다(2026-09-19 라이브 실측 — news 샤드 3.34 MB +
// briefings 1.30 MB + issues 1.30 MB + 나머지 67 KB).
//
// 1단계로 갈 수 있는 것은 **'그냥 홈'뿐이다.** 딥링크·다른 탭·다른 날짜·검색은
// 축약본으로 답할 수 없으므로 종전대로 전체를 받고 시작한다.
let fullDataRequest = null;
let audioRequest = null;

// 두 단계가 같은 파일을 두 번 받지 않게 한 번만 띄운다.
function loadAudio() {
  if (!audioRequest) audioRequest = loadRootJSON("audio/audio.json", true).catch(() => null);
  return audioRequest;
}

function loadFullData() {
  if (!fullDataRequest) {
    fullDataRequest = Promise.all([
      loadNewsPayload(), loadJSON("briefings.json"), loadJSON("issues.json"),
      loadJSON("trend.json"), loadJSON("meta.json"), loadJSON("insights.json"),
      // 발간물은 부가 데이터 — 없어도 사이트 전체가 죽으면 안 된다 (8/1 빈 화면 사고 계약)
      loadJSON("publications.json").catch(() => null),
      // 오디오는 세대 폴더가 아니라 data/ 루트에 산다(daily-brief 가 하루 1회 생성).
      // 없거나 깨져도 플레이어만 숨는다 — 같은 비치명 계약.
      loadAudio(),
      // 엔티티 사전도 부가 데이터 — 없으면 허브의 대상 그룹만 비고 나머지는 산다.
      loadJSON("entities.json").catch(() => null),
      // 장기 스토리도 부가 데이터. 없거나 낡았으면 화면과 탭이 함께 닫힌다
      // (longTermVisible 이 스스로 판정한다) — 나머지 화면은 그대로 산다.
      loadJSON("threads.json").catch(() => null),
      // 해외 AI 탭도 부가 데이터 — 없으면 탭이 숨고 나머지는 산다.
      loadJSON("ai_issues.json").catch(() => null),
      // 신규원전 공론화 탭도 부가 데이터 — 없으면 탭이 숨고 나머지는 산다.
      loadJSON("deliberation_issues.json").catch(() => null),
      // 산업·원자력안전 탭도 부가 데이터 — 없으면 「안전」 메뉴가 공론화 탭으로 열린다.
      // V3 로 옮긴 뒤(SAFETY_SITE)에는 받지 않는다.
      SAFETY_SITE ? null : loadJSON("safety_issues.json").catch(() => null),
    ]);
  }
  return fullDataRequest;
}

function applyFullData(rows) {
  [state.news, state.briefings, state.issues, state.trend, state.meta,
   state.insights, state.pubs, state.audio, state.entities, state.threads, state.ai, state.dl, state.sf] = rows;
  state.briefingDates = state.briefings.map(briefing => briefing.date);
  state.partial = false;
}

function applyFirstScreen(today, audio) {
  state.meta = today.meta;
  state.audio = audio;
  // today.json 은 회차 정보와 이슈를 따로 담는다(briefing 에 issues 키가 없다).
  // 화면은 briefing.issues 를 읽으므로 여기서 다시 붙인다 — 순서는 briefings.json
  // 의 최신 회차와 글자 그대로 같다(2026-09-19 대조: 18건 id 순서 일치).
  state.briefings = [{ ...today.briefing, issues: today.issues }];
  state.issues = today.issues;
  state.briefingDates = today.dates;
  state.partial = true;
}

// 주소만 보고 아는 것. today.json 을 받기 **전에** 판정해야 딥링크가 축약본
// 값까지 물지 않는다.
function firstScreenPossible() {
  if (ISSUE_ROUTE.test(location.pathname)) return false;
  const params = new URLSearchParams(location.search);
  for (const key of ["view", "issue", "q", "aq", "ent", "agenda", "th", "aid",
                     "region", "topic", "ar", "at", "ad", "ap", "av"]) {
    if (params.get(key)) return false;
  }
  return true;
}

// 날짜는 today.json 을 받아야 비길 수 있다 — 축약본에는 최신 회차뿐이라
// 다른 날짜를 물고 온 주소는 전체 데이터로 가야 한다.
function firstScreenMatchesDate(today) {
  const wanted = briefDateFromLocation()
    || new URLSearchParams(location.search).get("date") || "";
  return !wanted || wanted === today.date;
}

function assertDataContract() {
  if (Number(state.meta?.data_contract_version) !== DATA_CONTRACT_VERSION) {
    throw new Error(
      `data contract mismatch: UI=${DATA_CONTRACT_VERSION}, data=${state.meta?.data_contract_version ?? "missing"}`
    );
  }
}

// 안전 전용 판의 자료. 브리핑 묶음은 받지 않는다 — meta.json 과 안전 자료 두 개면 화면이 선다.
// 여기서는 안전 자료가 본문이라, 없거나 모양이 다르면 숨기지 않고 실패로 알린다.
const SAFETY_SCHEMA = "nuclens-safety-v1";

async function loadSafetyEdition() {
  [state.meta, state.sf] = await Promise.all([loadJSON("meta.json"), loadJSON("safety_issues.json")]);
  if (state.sf?.schema !== SAFETY_SCHEMA) throw new Error(`안전 자료 형식이 다름: ${state.sf?.schema || "없음"}`);
  if (!sfReady()) throw new Error("안전 자료가 비어 있음");
}

// 옮기기 전에 나간 안전 화면 주소를 V3 로 넘긴다.
function movedToSafetySite() {
  if (!SAFETY_SITE) return false;
  const params = new URLSearchParams(location.search);
  if (params.get("view") !== "safety" && params.get("as") !== "safety" && !isSfIssueId(params.get("issue"))) return false;
  location.replace(`${SAFETY_SITE}/${location.search}`);
  return true;
}

// 두 경로가 공유하는 준비. 화면을 그리기 전에 한 번만 돈다.
function startBoot() {
  window.clearTimeout(initRetryTimer);
  initRetryCount = 0;
  loadSaved();
  loadFollows();
  const savedAudioMode = localStorage.getItem("nuclens-audio-mode");
  state.audioMode = ["fast", "expert"].includes(savedAudioMode) ? savedAudioMode : "fast";
  state.briefingDate = SAFETY_EDITION ? "" : state.meta.latest_briefing_date || state.briefings[0]?.date || "";
  restoreUrlState();
}

// 탐색 화면의 입력 칸을 주소에서 읽은 상태에 맞춘다.
function syncArchiveControls() {
  renderTopicSelects();
  document.getElementById("archiveRegion").value = state.archiveRegion;
  document.getElementById("archiveTopic").value = state.archiveTopic;
  document.getElementById("archiveVerification").value = state.archiveVerification;
  document.getElementById("globalSearch").value = state.archiveQuery;
  setPressed(document.getElementById("archivePeriod"), document.querySelector(`#archivePeriod [data-period="${state.archivePeriod}"]`));
  setPressed(document.getElementById("archiveScope"), document.querySelector(`#archiveScope [data-scope="${state.archiveScope}"]`));
}

function finishSafetyBoot() {
  document.body.classList.remove("booting");
  syncArchiveControls();
  const issues = sfIssues();
  const oldest = issues.reduce((date, issue) => (!date || issue.first_seen < date ? issue.first_seen : date), "");
  document.getElementById("archiveCatalogMeta").textContent =
    `사건 ${issues.length}건 · 기사 ${issues.reduce((sum, issue) => sum + (issue.article_count || 0), 0)}건 · ${dateLabel(oldest)}–${dateLabel(state.sf.latest_round)}`;
  syncSfChrome();
  renderSystemStatus();
  renderArchiveSearch();
  renderSaved();
  switchView(state.view, false);
  if (state.issueId) openIssueDialog(state.issueId, false);
  syncUrl();
  appReady = true;
  initLoading = false;
  if (!generationTimer) generationTimer = window.setInterval(checkForNewGeneration, 60000);
}

// 2단계가 도착한 뒤. 1단계가 이미 그린 화면은 **다시 그리지 않는다** — 다시
// 그리면 그 사이 사용자가 펼쳐 둔 목차가 접히고 스크롤이 튄다.
function finishBoot(painted) {
  // 재시도로 살아났을 때 실패 화면이 잠가둔 것을 되돌린다. 안 풀면 데이터가
  // 정상인데도 날짜 이동이 죽은 채로 남는다.
  for (const id of ["dateSel", "prevDay", "nextDay"]) {
    document.getElementById(id)?.removeAttribute("disabled");
  }
  syncArchiveControls();
  const firstIssueDate = state.issues.reduce((oldest, issue) => !oldest || issue.first_seen < oldest ? issue.first_seen : oldest, "");
  // 이슈 수와 원문 수는 다른 단위다. 한 숫자로 뭉치면 규모를 오해한다.
  const catalogArticles = state.issues.reduce((sum, issue) => sum + (issue.article_count || 0), 0);
  document.getElementById("archiveCatalogMeta").textContent =
    `${state.issues.length}개 이슈 · ${catalogArticles}개 원문 · ${dateLabel(firstIssueDate)}–${dateLabel(state.meta.latest_briefing_date)}`;
  renderDateSelect();
  if (painted) {
    // 1단계가 미뤄 둔 것만 채운다: 변화 칸 · 한 주의 원자력 · 수집 원문 서랍.
    const briefing = currentBriefing();
    if (briefing) { renderContinuing(briefing); renderTodayAgenda(briefing); }
    renderNewsFeed();
  } else {
    renderBriefing();
  }
  renderArchiveSearch();
  renderTrend();
  renderSaved();
  syncLongTermChrome();
  syncAiChrome();
  syncDlChrome();
  syncSfChrome();
  renderLongTerm();
  renderSystemStatus();
  renderReturnNote();
  if (painted) {
    // switchView 를 다시 부르면 scrollToPageTop 이 사용자가 내려 둔 화면을 맨
    // 위로 되돌린다. 이미 그 화면에 있으므로 못 그린 것만 그린다.
    if (state.view === "report") { renderReportCandidates(); renderPubs(); }
  } else {
    switchView(state.view, false);
  }
  if (state.issueId && state.view !== "trend") openIssueDialog(state.issueId, false);
  syncUrl();
  appReady = true;
  initLoading = false;
  if (!generationTimer) generationTimer = window.setInterval(checkForNewGeneration, 60000);
}

async function init() {
  if (movedToSafetySite()) return;
  if (!eventsBound) {
    bind();
    eventsBound = true;
    window.addEventListener("online", () => { state.offline = false; if (!appReady) init(); else renderSystemStatus(); });
    window.addEventListener("offline", () => { state.offline = true; renderSystemStatus(); });
    window.addEventListener("popstate", () => { if (appReady) restoreIssueFromHistory(); });
  }
  if (appReady || initLoading) return;
  initLoading = true;
  let painted = false;
  try {
    await initializeDataBase();
    if (SAFETY_EDITION) {
      await loadSafetyEdition();
      startBoot();
      finishSafetyBoot();
      return;
    }
    // today.json 이 없거나 깨진 세대에서도 사이트는 서야 한다 — 실패하면 조용히
    // 종전 경로로 떨어진다(빈 화면 사고 계약과 같은 어법).
    const [today, audio] = firstScreenPossible()
      ? await Promise.all([loadJSON("today.json").catch(() => null), loadAudio()])
      : [null, null];
    if (today && today.briefing && today.issues && firstScreenMatchesDate(today)) {
      applyFirstScreen(today, audio);
      assertDataContract();
      loadFullData();          // 2단계를 곧바로 띄운다 — 첫 페인트를 기다리지 않는다
      startBoot();
      renderDateSelect();
      renderBriefing();        // 여기서 body.booting 이 걷히고 첫 화면이 선다
      renderSystemStatus();
      switchView(state.view, false);
      painted = true;
    }
    applyFullData(await loadFullData());
    assertDataContract();
    if (!painted) startBoot();
  } catch (error) {
    initLoading = false;
    initRetryCount += 1;
    window.clearTimeout(initRetryTimer);
    renderLoadError(error);
    return;
  }
  finishBoot(painted);
}

initializeTheme();
init();
// 첫 화면과 경쟁시키지 않는다 — 알림 버튼 하나 때문에 브리핑이 늦게 서면 안 된다.
// 실패해도 아무 일도 일어나지 않아야 하므로 여기서 사슬을 끊는다.
if (!SAFETY_EDITION) initPush().catch(() => {});
