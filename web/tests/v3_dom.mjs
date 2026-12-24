// 안전 전용 사이트(V3) 실물 DOM 검사 — 만든 폴더를 진짜 브라우저로 띄워 본다.
//
// V3 는 V2 의 화면 코드를 그대로 쓴다. 그래서 V2 만 보고 고친 줄 하나가 V3 를 빈 화면으로 만들 수
// 있고, V2 검사는 그것을 모른다. 자료는 다른 주소(V2)에서 받으므로 서버도 둘을 띄운다.
// 함께 본다: V2 의 nuclens-safety-site 에 V3 주소를 적으면 옛 안전 주소가 V3 로 넘어가는가.
//
//     node web/tests/v3_dom.mjs        (빌드 산출물·네트워크 불필요)

import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const browser = [process.env.CHROME_PATH, process.env.CHROME_BIN, "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable", "/usr/bin/chromium-browser", "/usr/bin/chromium", "/opt/pw-browsers/chromium",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"].find(file => file && fs.existsSync(file));
if (!browser) {
  console.error("v3 dom: 크롬을 못 찾았다 — CHROME_PATH 로 알려 줄 것");   // 조용히 건너뛰지 않는다
  process.exit(1);
}

const now = new Date().toISOString();
const issue = (id, title, more = {}) => ({
  issue_id: id, lane: "safety", title, headline_display: title, summary: `${title} 요약`, topics: [], tags: [],
  regions: ["국내"], region: "국내", country: "한국", entity_ids: [], first_seen: "2026-12-23", last_seen: "2026-12-24",
  rounds: ["2026-12-24"], briefing_count: 1, article_count: 1, story_article_count: 1, story_outlet_count: 1,
  evidence_article_count: 0, zone: "nuclear", field: "nuclear", accident_type: "none", related_articles: [{
    hash: id, title_kr: title, url: "https://example.com/a", publisher: "예시일보", article_date: "2026-12-24",
    briefing_date: "2026-12-24", member_role: "card" }],
  verification: { status: "unverified", checks: [] }, digest: { status: "pending" }, corrections: [], timeline: [], ...more });
const data = {
  "manifest.json": { generation_id: "t", generated_at: now, base_path: "" },
  "status.json": { state: "ok", watcher_running: true, collector_stamp: now, last_success_at: now },
  "meta.json": { generated_at: now, latest_briefing_date: "2026-12-24", data_contract_version: 0 },
  "safety_issues.json": { schema: "nuclens-safety-v1", generated_at: now, today: "2026-12-24", latest_round: "2026-12-24",
    latest_briefing: "2026-12-24", pending: { issues: [] },
    rounds: [{ date: "2026-12-24", issue_ids: ["sf-aaa", "sf-bbb"] }],
    issues: [issue("sf-aaa", "월성 시험 사건"),
      issue("sf-bbb", "공장 시험 사건", { zone: "industry", field: "industrial", accident_type: "fall", place: "가상산단" })],
    labels: { nuclear: "원전·한수원", industry: "타 산업", field_nuclear: "원자력안전", field_industrial: "산업안전", fall: "추락" },
    stats: {} },
};

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css", ".svg": "image/svg+xml" };
async function serve(respond) {
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const [status, type, body] = respond(decodeURIComponent(url.pathname)) || [404, "text/plain", "not found"];
    // Pages 와 같은 조건 — 이 헤더가 없으면 V3 는 자료를 못 읽는다.
    response.writeHead(status, { "content-type": type, "access-control-allow-origin": "*" }).end(body);
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  return { server, origin: `http://127.0.0.1:${server.address().port}` };
}
const fromDir = dir => name => {
  const file = path.join(dir, name === "/" ? "index.html" : name);
  if (!path.resolve(file).startsWith(dir) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return null;
  return [200, TYPES[path.extname(file)] || "application/octet-stream", fs.readFileSync(file)];
};

const work = fs.mkdtempSync(path.join(os.tmpdir(), "v3-dom-"));
const publicDir = path.join(root, "web", "public");
const v3Dir = path.join(work, "site");
let safetySite = "";
const v2Requests = [];
const v2 = await serve(name => {
  v2Requests.push(name);
  const file = name.replace(/^\/data\//, "");
  if (name.startsWith("/data/") && data[file]) return [200, "application/json", JSON.stringify(data[file])];
  if (name === "/") {
    const page = fs.readFileSync(path.join(publicDir, "index.html"), "utf8");
    return [200, TYPES[".html"], page.replace(/(<meta name="nuclens-safety-site" content=")[^"]*/, `$1${safetySite}`)];
  }
  return fromDir(publicDir)(name);
});
const v3Requests = [];
const v3 = await serve(name => { v3Requests.push(name); return fromDir(v3Dir)(name); });

let count = 0;
async function dump(url) {
  const { stdout } = await run(browser, ["--headless=new", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
    `--user-data-dir=${path.join(work, `profile${count++}`)}`, "--no-first-run", "--no-default-browser-check",
    "--disable-extensions", "--disable-background-networking", "--disable-sync", "--no-proxy-server",
    "--virtual-time-budget=6000", "--dump-dom", url], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024, timeout: 60_000 });
  return stdout;
}
const between = (page, from, to) => page.split(from, 2)[1]?.split(to, 1)[0] || "";

try {
  await run(process.env.PYTHON || "python3", [path.join(root, "tools", "build_v3_site.py"), "--out", v3Dir,
    "--site-url", v3.origin, "--data-origin", v2.origin]);

  const home = await dump(`${v3.origin}/`);
  assert.ok(!/<body class="[^"]*booting/.test(home), "V3 가 부팅을 끝내지 못했다");
  const toc = between(home, 'id="sfTocList"', "</nav>");
  assert.ok(toc.includes("월성 시험 사건") && toc.includes("공장 시험 사건"), "안전 목차가 비었다");
  assert.match(home, /<section id="view-safety"(?![^>]*hidden)/, "첫 화면이 안전 화면이 아니다");
  assert.match(home, /<section id="view-news"[^>]*hidden/, "V3 에 「오늘」 화면이 보인다");
  assert.match(between(home, 'id="headerStatus"', "</button>"), /사건 2/, "상태 단추가 사건 수를 안 적었다");
  assert.ok(!v3Requests.some(name => name.startsWith("/data/")), "V3 가 자료를 자기 주소에서 찾았다");
  assert.ok(!v2Requests.includes("/data/issues.json"), "V3 가 브리핑 묶음까지 받았다");

  const found = await dump(`${v3.origin}/?view=search&q=${encodeURIComponent("가상산단")}`);
  const list = between(found, 'id="archiveIssueList"', 'id="archiveMore"');
  assert.ok(list.includes("공장 시험 사건") && !list.includes("월성 시험 사건"), "장소로 사건을 못 찾는다");

  const detail = await dump(`${v3.origin}/?issue=sf-aaa`);
  assert.match(detail, /id="issueDialogTitle"[^>]*>월성 시험 사건</, "공유한 주소로 상세가 안 열린다");

  safetySite = v3.origin;
  const moved = await dump(`${v2.origin}/?view=safety&issue=sf-bbb`);
  assert.match(moved, /<html[^>]*data-edition="safety"/, "V2 의 옛 안전 주소가 V3 로 안 넘어간다");
  assert.match(moved, /id="issueDialogTitle"[^>]*>공장 시험 사건</, "넘어가면서 보던 사건을 잃었다");
  console.log("v3 dom: 첫 화면·검색·상세 주소·V2 에서 넘어오기 통과");
} finally {
  v2.server.close();
  v3.server.close();
  fs.rmSync(work, { recursive: true, force: true });
}
