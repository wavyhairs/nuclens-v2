"""산업·원자력안전 레인 — 수집 회차마다 판정해서 별도 DB(safety_archive/)에 쌓는다.

news_bot.main() 이 공론화 레인 뒤에 부른다. 메인 상태·큐는 읽기만 하고, 여기서 고른 기사는 메인 큐에
들어가지 않는다 — 아침 브리핑이 바뀌면 안 된다. 어떤 예외도 크롤을 멈추지 않는다(호출부가 감싼다).

Gemini 무료 한도
----------------
이 레인은 메인 큐레이션과 같은 모델(하루 500회)을 쓴다. 아침 브리핑이 먼저이므로 레인은 **한도일(태평양 자정
시작)마다 요청 수 상한**(DAILY_REQUESTS)을 두고, 넘친 기사는 이월한다. 실측 2026-12-20~22: 레인을 뺀 이 모델의
하루 사용량은 104·211·154회다. 상한 120 을 다 써도 가장 바쁜 날 약 330회로 한도의 3분의 2다. 평소 쓰는 양은 하루
약 30회(새 후보 190건 판정 20~25회 + 사건 설명)이고, 나머지는 사고로 기사가 몰리거나 밀린 날의 몫이다.

판정을 아끼는 두 가지
  · 프리필터(제목에 사건 낱말이 있어야 통과)
  · 같은 통신 기사를 옮긴 매체들 — 제목이 거의 같고 첫 낱말(장소)·숫자가 같으면 앞서 판정한 기사를 상속한다.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

import ai_lane_pipeline as shared
import deliberation_pipeline as naver_side
import safety_lane as lane
import safety_official
from data_quality import normalize_url, source_profile, title_key

BASE = Path(__file__).parent
ARCHIVE_DIR = Path(os.environ.get("SAFETY_ARCHIVE_DIR") or (BASE / "safety_archive"))
STATE_FILE = Path(os.environ.get("SAFETY_STATE_FILE") or (BASE / "safety_state.json"))
RECORD_VERSION = 1

MAX_JUDGE_PER_RUN = int(os.environ.get("SAFETY_MAX_JUDGE") or 100)
DAILY_REQUESTS = int(os.environ.get("SAFETY_DAILY_REQUESTS") or 120)
MAX_ATTEMPTS = 3
WINDOW = timedelta(days=2)
BACKLOG_TTL = timedelta(days=3)
TWIN_WINDOW = timedelta(days=4)
# 태평양 표준시 고정. 서머타임 기간에는 실제 초기화(16시)보다 한 시간 늦게(17시) 새 날로 넘어간다 —
# 늦게 넘어가는 쪽은 덜 쓰는 쪽이라 안전하고, 시간대 자료(tzdata)가 없는 환경에서도 돈다.
QUOTA_ZONE = timezone(timedelta(hours=-8))

NAVER_QUERIES: tuple[str, ...] = (
    # ① 원전·한수원
    "원전 작업자", "원전 사고", "원전 정지", "원자로 정지", "원안위 조사", "원안위 과징금", "원안위 재가동",
    "한수원 안전사고", "한수원 산업재해", "방사선 피폭", "방사선투과검사", "원전 화재", "원전 누설",
    "원전 계획예방정비 사고", "원전 해체 작업자", "양수발전소 사고",
    # ② 발전·에너지
    "발전소 작업자 사망", "화력발전소 사고", "태양광 작업자 추락", "변전소 감전", "송전탑 작업자", "ESS 화재 작업자",
    # ③ 타 산업
    "작업자 숨져", "근로자 숨져", "노동자 숨져", "작업자 사망", "작업자 끼임", "작업자 추락", "작업자 질식",
    "작업자 감전", "공장 폭발 부상", "밀폐공간 질식", "황화수소 작업자", "질소 질식", "크레인 사고 작업자",
    "지게차 사고 사망", "잠수 작업 사망", "온열질환 작업자", "공사장 붕괴 작업자",
    # ④ 제도·트렌드
    "중대재해처벌법", "중대재해 압수수색", "중대재해 송치", "중대재해 선고", "산업안전보건법", "산업안전 특별감독",
    "위험성평가 개정", "작업중지권", "산재 사망 통계",
)

_KO, _EN, _JA, _FR = ("ko", "KR", "KR:ko"), ("en-US", "US", "US:en"), ("ja", "JP", "JP:ja"), ("fr", "FR", "FR:fr")
_GNEWS: tuple[tuple[str, tuple[str, str, str], str], ...] = (
    ("원전 작업자", _KO, "(원전 OR 원자력발전소 OR 한수원) (작업자 OR 근로자 OR 협력업체) (사망 OR 부상 OR 추락 OR 끼임 OR 피폭 OR 감전)"),
    ("원전 정지", _KO, "(원전 OR 원자로 OR 한빛 OR 한울 OR 고리 OR 월성 OR 새울) (정지 OR 화재 OR 누설 OR 누출 OR 고장)"),
    ("원안위", _KO, "원안위 (사건 OR 조사 OR 과징금 OR 과태료 OR 재가동 OR 임계)"),
    ("발전소", _KO, "(화력발전소 OR 발전소 OR 서부발전 OR 남동발전 OR 동서발전 OR 중부발전 OR 남부발전) (사망 OR 사고 OR 화재 OR 붕괴)"),
    ("작업자 사망", _KO, "(작업자 OR 근로자 OR 노동자) (숨져 OR 사망 OR 심정지)"),
    ("질식·폭발", _KO, "(밀폐공간 OR 질식 OR 황화수소 OR 질소 OR 폭발) 작업자"),
    ("제도", _KO, "(중대재해처벌법 OR 산업안전보건법) (개정 OR 판결 OR 선고 OR 과징금 OR 감독)"),
    ("nuclear worker", _EN, "nuclear plant worker (injured OR killed OR died OR contaminated OR electrocuted)"),
    ("nuclear event", _EN, "nuclear (reactor OR plant) (shutdown OR scram OR trip OR leak OR fire OR incident)"),
    ("nuclear regulator", _EN, "(NRC OR ONR OR CNSC OR IAEA) nuclear (violation OR enforcement OR penalty OR incident)"),
    ("power plant", _EN, "power plant (explosion OR collapse OR fire) workers (killed OR injured)"),
    ("industrial", _EN, "(factory OR refinery OR chemical plant OR mine) (explosion OR collapse OR leak) workers killed"),
    ("regulation", _EN, "(OSHA OR HSE) (fine OR rule OR citation) workplace safety"),
    ("原発", _JA, "原発 (作業員 OR 事故 OR 停止 OR 火災 OR 被ばく)"),
    ("nucléaire", _FR, "centrale nucléaire (incident OR accident OR arrêt OR blessé OR ASNR)"),
)
GNEWS_SOURCES: list[dict] = [
    {"name": f"안전·Google {name}", "lang": locale[0][:2], "url": shared._gnews(f"{query} when:2d", *locale)}
    for name, locale, query in _GNEWS]


# ── 상태 ─────────────────────────────────────────────────────────────────────
def load_state(path: Path = STATE_FILE) -> dict:
    state = shared.load_state(path)
    state.setdefault("backlog", {})
    state.setdefault("requests", {})
    state.setdefault("feeds_seen", {})
    return state


def save_state(state: dict, path: Path = STATE_FILE, *, now: datetime) -> None:
    cutoff = (now - BACKLOG_TTL).isoformat()
    state["backlog"] = {h: item for h, item in state["backlog"].items()
                        if h not in state["judged"] and str(item.get("queued_at") or "") >= cutoff}
    state["requests"] = dict(sorted(state["requests"].items())[-7:])
    shared.save_state(state, path, now=now)


def held(now: datetime, windows: str | None = None) -> bool:
    """SAFETY_JUDGE_HOLD="시작/끝"(ISO 시각) 동안은 모으기만 하고 판정은 뒤로 미룬다.

    무료 한도를 아침 브리핑에 남겨야 하는 날 쓴다. 끝 시각이 지나면 저절로 풀리므로 지우지 않아도 된다.
    """
    text = os.environ.get("SAFETY_JUDGE_HOLD", "") if windows is None else windows
    try:
        start, end = (datetime.fromisoformat(part.strip()) for part in text.split("/"))
        return start <= now < end
    except (ValueError, TypeError):
        return False


def quota_day(now: datetime) -> str:
    """Gemini 무료 한도일 — 태평양 자정에 바뀐다(한국시간 겨울 17시, 여름 16시)."""
    return now.astimezone(QUOTA_ZONE).date().isoformat()


_ITEM_KEYS = ("hash", "origin", "feed", "lang", "title", "title_kr", "summary", "detail", "description", "url", "link",
              "resolved_url", "domain", "publisher", "pub", "collected_at", "body_excerpt", "forced")


def _queued(item: dict, now_iso: str) -> dict:
    slim = {key: item[key] for key in _ITEM_KEYS if item.get(key) not in (None, "", [])}
    slim.pop("body_excerpt", None) if item.get("origin") != "official" else None
    return {**slim, "queued_at": item.get("queued_at") or now_iso}


# ── 같은 통신 기사(쌍둥이) ───────────────────────────────────────────────────
def _tokens(title: object) -> list[str]:
    return re.findall(r"[가-힣]+|[A-Za-z]+|\d+", re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", lane.strip_html(title)))


def twin_signature(title: object) -> tuple[str, frozenset, frozenset]:
    words = _tokens(title)
    joined = "".join(words)
    grams = frozenset(joined[i:i + 2] for i in range(len(joined) - 1))
    return (words[0] if words else "", frozenset(w for w in words if w.isdigit()), grams)


def is_twin(a: tuple, b: tuple) -> bool:
    """제목이 거의 같은가. 첫 낱말(대개 장소)과 숫자가 다르면 아무리 비슷해도 남이다 —
    「광명 아파트 현장서 사망」과 「광주 아파트 현장서 사망」은 다른 사건이다."""
    if not a[2] or not b[2] or a[0] != b[0] or a[1] != b[1] or min(len(a[2]), len(b[2])) < 10:
        return False
    return len(a[2] & b[2]) / len(a[2] | b[2]) >= 0.75


# ── 판정 결과 → 레코드 ───────────────────────────────────────────────────────
CLASS_FIELDS = ("zone", "field", "region", "country", "accident_type", "work_type", "place", "operator", "contractor",
                "deaths", "injuries", "cause", "cause_status", "phase", "event_date", "event_key", "article_type",
                "confidence", "check_point")


def make_record(article: dict, verdict: dict, *, judged_at: str, model: str = "", judge: str = "gemini") -> dict:
    name = naver_side._publisher_name(article)
    profile = source_profile(article.get("domain") or "", name)
    title = lane.mask_names(article.get("title") or "")
    domestic_title = bool(re.search(r"[가-힣]", title))
    official = article.get("origin") == "official"
    record = {
        "v": RECORD_VERSION, "lane": "safety", "origin": article.get("origin", ""), "hash": article.get("hash", ""),
        "archived_at": judged_at, "collected_at": article.get("collected_at") or judged_at,
        "pub": article.get("pub", ""), "url": article.get("url") or article.get("link", ""),
        "resolved_url": article.get("resolved_url", ""),
        "domain": profile.get("domain") or article.get("domain", ""),
        "publisher": article.get("publisher") if official else (profile.get("publisher") or name),
        "source_type": "official" if official else profile.get("source_type", ""),
        "evidence_role": "primary" if official else profile.get("evidence_role", ""),
        "source_tier": 1 if official else profile.get("source_tier", 3),
        "title": title,
        # 국내 기사는 원제목을 쓴다 — 판정기가 다시 쓴 제목은 사실이 바뀐 적이 있다(공론화 레인 실측).
        "title_kr": title if domestic_title else (verdict.get("title_kr") or lane.mask_names(article.get("title_kr")) or title),
        "summary": verdict.get("summary") or lane.mask_names(article.get("summary")),
        "feed": article.get("feed", ""), "judge": judge, "judge_model": model, "prompt_version": lane.PROMPT_VERSION,
    }
    for key in CLASS_FIELDS:
        record[key] = verdict.get(key, None if key in ("deaths", "injuries") else "")
    record["event_key"] = record["event_key"] or record["title_kr"][:40]
    return record


def inherit(article: dict, rep: dict, *, judged_at: str) -> dict:
    verdict = {key: rep.get(key) for key in CLASS_FIELDS}
    verdict["title_kr"] = rep.get("title_kr", "")
    verdict["summary"] = rep.get("summary", "")
    return make_record(article, verdict, judged_at=judged_at, judge="inherited")


def key_finder(archive: list[dict], *, now: datetime) -> Callable[[list[dict]], list[str]]:
    """배치마다 보여 줄 [최근 사건] 이름. 제목과 낱말이 겹치는 180일 안의 사건이 먼저, 최근 5일 사건이 다음.

    수사·판결 기사는 사고 몇 달 뒤에 나온다. 전부 실으면 프롬프트가 부풀고, 최근 것만 실으면 이어지지 않는다.
    """
    recent_cut = (now - timedelta(days=5)).isoformat()
    old_cut = (now - timedelta(days=180)).isoformat()
    names: dict[str, dict] = {}
    for row in sorted(archive, key=lambda r: str(r.get("collected_at") or "")):
        key = row.get("event_key")
        if not key or str(row.get("collected_at") or "") < old_cut:
            continue
        info = names.setdefault(key, {"at": "", "words": set()})
        info["at"] = str(row.get("collected_at") or "")
        info["words"].update(w for w in _tokens(f"{key} {row.get('place', '')} {row.get('operator', '')}") if len(w) > 1)

    def find(chunk: list[dict]) -> list[str]:
        text = " ".join(lane.article_text(a) for a in chunk)
        scored = [(sum(1 for w in info["words"] if w in text), info["at"], key) for key, info in names.items()]
        near = [key for hits, _, key in sorted(scored, reverse=True) if hits >= 2][:20]
        fresh = [key for _, at, key in sorted(scored, key=lambda s: s[1], reverse=True) if at >= recent_cut][:20]
        return list(dict.fromkeys(near + fresh))
    return find


def _identity(item: dict) -> tuple[str, str, tuple[str, str]]:
    pub = str(item.get("publisher") or item.get("domain") or "").strip().lower()
    return (str(item.get("hash") or ""), normalize_url(item.get("url") or item.get("link") or ""),
            (title_key(item.get("title")), pub))


# ── 관리자가 넣은 놓친 기사 ──────────────────────────────────────────────────
def requested_articles(entries: Iterable[dict], hasher: Callable[[str], str], fetch_title: Callable[[str], dict] | None,
                       done: Callable[[str], bool], now_iso: str) -> list[dict]:
    out = []
    for entry in entries:
        url = normalize_url(entry.get("url") or "")
        if not url or done(hasher(url)):
            continue
        try:
            page = (fetch_title(url) if fetch_title else {}) or {}
        except Exception as exc:  # noqa: BLE001
            print(f"  ! [안전] 추가 요청 기사 읽기 실패: {type(exc).__name__}")
            page = {}
        title = page.get("title") or entry.get("title") or ""
        if not title:
            continue
        domain = url.split("/")[2].removeprefix("www.") if url.count("/") >= 2 else ""
        out.append({"hash": hasher(url), "origin": "requested", "feed": "관리자 추가", "title": title,
                    "description": page.get("text", "")[:1500], "body_excerpt": page.get("text", "")[:1500], "url": url,
                    "link": url, "domain": domain, "publisher": page.get("publisher") or domain,
                    "pub": page.get("pub") or now_iso, "collected_at": now_iso, "forced": True})
    return out


def read_page(url: str) -> dict:
    """추가 요청 기사의 제목·본문. 못 읽으면 빈 사전(관리자가 적은 제목으로 대신한다)."""
    import requests  # noqa: PLC0415

    import article_body  # noqa: PLC0415
    response = requests.get(url, headers={"User-Agent": article_body.UA}, timeout=15)
    response.raise_for_status()
    if "charset" not in response.headers.get("Content-Type", "").lower():
        response.encoding = response.apparent_encoding
    title = article_body.extract_page_title(response.text)
    return {"title": title, "text": article_body.extract_text(response.text, limit=1500, title=title)}


def force_in(verdict: dict | None, article: dict) -> dict | None:
    """사람이 넣으라고 한 기사는 판정기가 빼도 싣는다(분류는 관리자 화면에서 고친다)."""
    if verdict is None or verdict.get("in_scope") or not article.get("forced"):
        return verdict
    return lane.normalize_judgment({"in_scope": True, "exclude_reason": "none", "zone": "industry", "confidence": "high",
                                    "cause_status": "unknown", "event_key": article.get("title", "")[:40]})


# ── 한 회차 ──────────────────────────────────────────────────────────────────
def run(main_records: list[dict], *, collected: list[dict] | None = None, naver: Callable[..., dict] | None = None,
        fetch: Callable[[str, str], list[dict]] | None = None, hasher: Callable[[str], str] | None = None,
        body_fetcher: Callable[[list[dict]], tuple[dict, dict]] | None = None, official: Callable | None = None,
        requested: Iterable[dict] = (), page_reader: Callable[[str], dict] | None = None,
        judge_call: Callable | None = None, model: str = "", now: datetime | None = None,
        state_file: Path = STATE_FILE, archive_dir: Path = ARCHIVE_DIR) -> dict:
    now = now or datetime.now(timezone.utc)
    now_iso = now.isoformat()
    state = load_state(state_file)
    archive = shared.load_archive(archive_dir)
    feeds: dict[str, dict] = {}
    pool: list[dict] = []

    if hasher is not None:
        in_archive = {r["hash"] for r in archive}
        pool += requested_articles(requested, hasher, page_reader, lambda h: h in in_archive, now_iso)
        try:
            items, counts = (official or safety_official.collect)(hasher, now=now, skip=lambda h: h in state["judged"])
            pool += items
            feeds.update(counts)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! [안전] 공식 자료 수집 실패: {type(exc).__name__}")
    pool += [shared.from_main_record(r) for r in main_records or []]
    pool += [naver_side.from_collected(a, now_iso=now_iso) for a in collected or []]
    if naver is not None and hasher is not None:
        items, counts = naver_side.collect_naver(naver, hasher, now=now, queries=NAVER_QUERIES, window=WINDOW)
        pool += items
        feeds.update(counts)
    if fetch is not None and hasher is not None:
        items, counts = shared.collect_feeds(fetch, hasher, now=now, sources=GNEWS_SOURCES)
        for item in items:
            item["collected_at"] = now_iso
        pool += items
        feeds.update(counts)
    pool += [dict(item) for item in state["backlog"].values()]

    ids = [_identity(r) for r in archive]
    seen_hash, seen_url, seen_title = {i[0] for i in ids}, {i[1] for i in ids if i[1]}, {i[2] for i in ids if i[2][0]}
    stats = {"pool": len(pool), "seen": 0, "duplicate": 0, "prefilter_out": 0, "judged": 0, "included": 0, "excluded": 0,
             "inherited": 0, "failed": 0, "backlog_in": len(state["backlog"])}
    candidates = []
    for article in pool:
        digest, url, tkey = _identity(article)
        if not digest or (digest in state["judged"] and not article.get("forced")):
            stats["seen"] += 1
            continue
        if digest in seen_hash or (url and url in seen_url) or (tkey[0] and tkey in seen_title):
            stats["duplicate"] += 1
            continue
        seen_hash.add(digest)
        seen_url.add(url)
        seen_title.add(tkey)
        check = lane.prefilter(article)
        if article.get("origin") in ("official", "requested"):
            check = {"passed": True, "rank": -1}
        if not check["passed"]:
            stats["prefilter_out"] += 1
            continue
        article["_rank"] = check["rank"]
        article["_sig"] = twin_signature(article.get("title"))
        feeds.setdefault(article.get("feed") or "메인 수집분", shared._feed_stat())["candidates"] += 1
        candidates.append(article)
    # 원전 → 인명 사고 → 제도. 같은 순위 안에서는 오래 기다린 것부터.
    candidates.sort(key=lambda a: (a["_rank"], str(a.get("queued_at") or "9"), str(a.get("pub") or "")))

    # 쌍둥이: 이미 판정한 기사(최근 4일)나 이번 배치의 대표와 제목이 거의 같으면 판정을 물려받는다.
    twin_cut = (now - TWIN_WINDOW).isoformat()
    known = [(twin_signature(r.get("title")), r) for r in archive
             if str(r.get("collected_at") or "") >= twin_cut and r.get("judge") != "inherited"]
    reps: list[dict] = []
    followers: list[tuple[dict, dict]] = []
    records: list[dict] = []
    for article in candidates:
        hit = next((r for sig, r in known if is_twin(sig, article["_sig"])), None) if not article.get("forced") else None
        if hit is not None:
            records.append(inherit(article, hit, judged_at=now_iso))
            state["judged"][article["hash"]] = {"at": now_iso, "in": True, "reason": "inherited"}
            stats["inherited"] += 1
            continue
        lead = next((r for r in reps if is_twin(r["_sig"], article["_sig"])), None) if not article.get("forced") else None
        if lead is not None:
            followers.append((article, lead))
        else:
            reps.append(article)

    day = quota_day(now)
    used = int(state["requests"].get(day, 0))
    room = 0 if held(now) else max(0, DAILY_REQUESTS - used)
    batch = reps[:min(MAX_JUDGE_PER_RUN, room * lane.BATCH_SIZE)]
    backlog = {a["hash"]: _queued(a, now_iso) for a in reps[len(batch):]}

    need_body = [a for a in batch if a.get("origin") == "dedicated" and not a.get("body_excerpt")]
    if need_body and body_fetcher is not None:
        for article in need_body:
            article.setdefault("link", article.get("url", ""))
        try:
            bodies, _ = body_fetcher(need_body)
            stats["body"] = [len(need_body), len(bodies)]
            for article in need_body:
                if bodies.get(article["hash"]):
                    article["body_excerpt"] = bodies[article["hash"]][:1500]
                if article.get("resolved_url"):
                    article["url"] = article["resolved_url"]
        except Exception as exc:  # noqa: BLE001 — 본문 없이도 제목으로 판정한다
            print(f"  ! [안전] 본문 수집 실패: {type(exc).__name__}")

    def spend() -> bool:
        if int(state["requests"].get(day, 0)) >= DAILY_REQUESTS:
            return False
        state["requests"][day] = int(state["requests"].get(day, 0)) + 1
        return True

    verdicts = lane.judge(batch, keys_for=key_finder(archive, now=now), call=judge_call, on_call=spend) if batch else []
    outcome: dict[str, dict | None] = {}
    for article, raw in zip(batch, verdicts):
        digest = article["hash"]
        verdict = force_in(raw, article)
        feed = feeds.setdefault(article.get("feed") or "메인 수집분", shared._feed_stat())
        if verdict is None:
            stats["failed"] += 1
            state["attempts"][digest] = int(state["attempts"].get(digest, 0)) + 1
            if state["attempts"][digest] >= MAX_ATTEMPTS:
                state["judged"][digest] = {"at": now_iso, "in": False, "reason": "judge_failed"}
            else:
                backlog[digest] = _queued(article, now_iso)
            continue
        stats["judged"] += 1
        feed["judged"] += 1
        state["judged"][digest] = {"at": now_iso, "in": verdict["in_scope"], "reason": verdict["exclude_reason"]}
        outcome[digest] = None
        if verdict["in_scope"]:
            stats["included"] += 1
            feed["included"] += 1
            outcome[digest] = make_record(article, verdict, judged_at=now_iso, model=model)
            records.append(outcome[digest])
        else:
            stats["excluded"] += 1
    for article, lead in followers:
        if lead["hash"] not in outcome:
            backlog[article["hash"]] = _queued(article, now_iso)
            continue
        rep = outcome[lead["hash"]]
        state["judged"][article["hash"]] = {"at": now_iso, "in": bool(rep), "reason": "inherited"}
        if rep:
            records.append(inherit(article, rep, judged_at=now_iso))
            stats["inherited"] += 1

    state["backlog"] = backlog
    stats["deferred"] = len(backlog)
    stats["requests_today"] = int(state["requests"].get(day, 0))
    shared.append_records(records, archive_dir)
    for name, row in feeds.items():
        if row.get("fetched"):
            state["feeds_seen"][name] = now_iso
        else:
            state["feeds_seen"].setdefault(name, now_iso)
    state["feeds_seen"] = {name: at for name, at in state["feeds_seen"].items() if name in feeds}
    stats["at"] = now_iso
    compact = {name: {k: v for k, v in row.items() if (k == "covered" and v is False) or (k != "covered" and v)}
               for name, row in feeds.items()}
    state["runs"].append({**stats, "sources": len(feeds), "sources_failed": sum(1 for r in feeds.values() if r.get("failed")),
                          "feeds": {name: row for name, row in compact.items() if row.get("failed") or row.get("included")}})
    save_state(state, state_file, now=now)
    stats["feeds"] = feeds
    return stats


def format_stats(stats: dict) -> str:
    feeds = stats.get("feeds") or {}
    lines = [f"[안전 레인] 풀 {stats['pool']} · 기판정 {stats['seen']} · 중복 {stats['duplicate']} · 거름 {stats['prefilter_out']}"
             f" · 판정 {stats['judged']} → 포함 {stats['included']} / 제외 {stats['excluded']} · 상속 {stats['inherited']}"
             f" · 실패 {stats['failed']} · 이월 {stats['deferred']} · 오늘 Gemini 요청 {stats['requests_today']}/{DAILY_REQUESTS}"
             f" · 본문 {stats.get('body', [0, 0])}"]
    for name, v in feeds.items():
        if v.get("failed") or v.get("candidates") or v.get("covered") is False:
            mark = " ✗실패" if v.get("failed") else " ✗창 미달" if v.get("covered") is False else ""
            lines.append(f"  [안전 피드] {name}: 받음 {v.get('fetched', 0)} · 창 안 {v.get('fresh', 0)} · 후보 {v.get('candidates', 0)}"
                         f" · 판정 {v.get('judged', 0)} · 포함 {v.get('included', 0)}{mark}")
    return "\n".join(lines)
