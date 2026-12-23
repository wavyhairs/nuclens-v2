"""산업·원자력안전 레인 → 웹 산출물(safety_issues.json).

회차는 다른 레인과 같다(ai_lane_web.round_date) — 기사가 수집된 뒤 처음 나가는 아침 브리핑의 날짜.
마지막 브리핑 뒤 기사는 ``pending`` 으로 따로 싣는다.

같은 사건 묶기 (결정적 비교만. 제목이 비슷하다는 이유로는 잇지 않는다)
  1. 사건 이름(event_key)이 같다. 사고는 180일, 제도 기사는 14일 안 — 제도 기사의 이름은 「중대재해처벌법 개정」
     처럼 넓어서 오래 이으면 남의 기사를 삼킨다.
  1-1. 사고 이름의 낱말이 상대 이름에 모두 들어 있다(네 낱말 이상, 60일 안). 「가시와자키 원전 작업자 사망」과
     「가시와자키 가리와 원전 작업자 사망」이 갈라졌던 것(2026-12-24).
  2. 사고 날짜 + 장소 + 사업장이 모두 있고 모두 같다.
  3. 제목이 같다(7일 안).
  4. 관리자가 합쳤다 / 떼어 냈다(admin_overrides.safety_corrections) — 위 셋보다 우선한다.

회차 안 순서는 구역(원전 → 발전 → 타 산업 → 제도) → 사망 → 부상 → 매체 수 → 최신. AI 위험 점수는 없다.
"""
from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import admin_overrides
import ai_lane_web as rounds_of
import safety_digest
import safety_lane as lane
from data_quality import title_key
from deliberation_web import _publisher, load_rows

BASE = Path(__file__).parent
ARCHIVE_DIR = Path(os.environ.get("SAFETY_ARCHIVE_DIR") or (BASE / "safety_archive"))
KST = timezone(timedelta(hours=9))
SCHEMA = "nuclens-safety-v1"
EVENT_WINDOW_DAYS = 180
POLICY_WINDOW_DAYS = 14
TITLE_WINDOW_DAYS = 7
NAME_WINDOW_DAYS = 60
NAME_MIN_WORDS = 4
QUIET_AFTER_DAYS = 60
EVIDENCE_LIMIT = 8  # 화면에 싣는 추가 근거 기사 수. 총수는 evidence_article_count 가 말한다.
ZONE_ORDER = {zone: index for index, zone in enumerate(lane.ZONES)}
CAUSE_RANK = {"unknown": 0, "investigating": 1, "reported": 2, "confirmed": 3}
PHASE_RANK = {"none": 0, "occurrence": 1, "investigation": 2, "enforcement": 3, "trial": 4, "prevention": 5}

# 화면에 한자·가나로 남는 매체 이름의 한글 표기. 없는 매체는 원문 그대로 둔다.
OUTLETS_KR = {
    "Yahoo!ニュース": "야후재팬 뉴스", "新潟日報": "니가타일보", "日本経済新聞": "니혼게이자이신문", "NHKニュース": "NHK",
    "日テレNEWS NNN": "닛테레 뉴스", "山陽新聞": "산요신문", "にいがた経済新聞": "니가타경제신문", "新潟ニュース NST": "니가타 뉴스 NST",
    "毎日新聞": "마이니치신문", "FTV 福島テレビ": "후쿠시마TV", "産経ニュース": "산케이뉴스", "河北新報オンライン": "가호쿠신보",
    "読売新聞": "요미우리신문", "読売新聞オンライン": "요미우리신문", "朝日新聞": "아사히신문", "佐賀新聞": "사가신문", "47NEWS": "47뉴스(일본)",
    "共同通信": "교도통신", "時事通信": "지지통신", "時事ドットコム": "지지통신", "福井新聞": "후쿠이신문", "福島民報": "후쿠시마민보",
    "福島民友新聞": "후쿠시마민유신문", "東京新聞": "도쿄신문", "中日新聞": "주니치신문", "静岡新聞": "시즈오카신문", "联合早报": "연합조보(싱가포르)",
}


def outlet(name: object) -> str:
    return OUTLETS_KR.get(str(name or "").strip(), str(name or "").strip())


round_date = rounds_of.round_date
is_pending = rounds_of.is_pending


def apply_edits(groups: list[list[dict]], fixes: dict) -> list[list[dict]]:
    """관리자가 뺀 사건을 덜어 내고 분야·구역을 바꾼다. 값이 어휘 밖이면 무시한다.

    단위는 기사가 아니라 **사건**이다 — 사건의 기사 하나라도 지목됐으면 사건 전체에 건다. 기사에만 걸면
    내일 들어온 후속 기사가 뺀 사건을 되살린다. 기사 하나만 떼려면 「나누기」로 갈라 낸 뒤 뺀다.
    """
    out = []
    for group in groups:
        hashes = [row.get("hash") for row in group]
        if any(digest in fixes["exclude"] for digest in hashes):
            continue
        change: dict = {}
        for digest in hashes:
            change.update(fixes["edit"].get(digest) or {})
        change = {key: value for key, value in change.items()
                  if value in {"field": lane.FIELDS, "zone": lane.ZONES}.get(key, ())}
        out.append([dict(row, edited=True, **change) for row in group] if change else group)
    return out


def _fact_key(row: dict) -> tuple | None:
    parts = (row.get("event_date"), lane.event_key_norm(row.get("place")), lane.event_key_norm(row.get("operator")))
    return parts if all(parts) else None


def _name_words(row: dict) -> frozenset[str]:
    return frozenset(re.findall(r"[가-힣A-Za-z0-9]+", str(row.get("event_key") or ""))) if row.get("zone") != "policy" else frozenset()


def _same_name(words: frozenset[str], names: set[frozenset[str]]) -> bool:
    return any(min(len(words), len(name)) >= NAME_MIN_WORDS and (words <= name or name <= words) for name in names)


def group_rows(rows: list[dict], fixes: dict | None = None) -> list[list[dict]]:
    fixes = fixes or {"join": [], "split": []}
    split_of = {digest: index for index, hashes in enumerate(fixes["split"]) for digest in hashes}
    groups: list[dict] = []
    for row in sorted(rows, key=lambda r: (str(r.get("collected_at") or ""), str(r.get("pub") or ""), r.get("hash", ""))):
        day = datetime.fromisoformat(round_date(row))
        key, facts = lane.event_key_norm(row.get("event_key")), _fact_key(row)
        tkey = title_key(row.get("title_kr") or row.get("title"))
        window = POLICY_WINDOW_DAYS if row.get("zone") == "policy" else EVENT_WINDOW_DAYS
        side, words = split_of.get(row.get("hash")), _name_words(row)
        home = None
        for group in reversed(groups):
            if group["side"] != side:
                continue
            age = (day - group["first_day"]).days
            if (key and key in group["keys"] and age <= window) or (age <= NAME_WINDOW_DAYS and _same_name(words, group["names"])) or (facts and facts in group["facts"] and age <= EVENT_WINDOW_DAYS) \
                    or (tkey and tkey in group["titles"] and age <= TITLE_WINDOW_DAYS):
                home = group
                break
        if home is None:
            home = {"rows": [], "keys": set(), "facts": set(), "titles": set(), "names": set(), "first_day": day, "side": side}
            groups.append(home)
        home["rows"].append(row)
        home["keys"].add(key)
        home["titles"].add(tkey)
        home["names"].add(words)
        if facts:
            home["facts"].add(facts)
    for left, right in fixes["join"]:
        a = next((g for g in groups if any(r["hash"] == left for r in g["rows"])), None)
        b = next((g for g in groups if any(r["hash"] == right for r in g["rows"])), None)
        if a is not None and b is not None and a is not b:
            a["rows"].extend(b["rows"])
            groups.remove(b)
    return [group["rows"] for group in groups]


def _issue_id(first: dict) -> str:
    return "sf-" + hashlib.sha1(str(first.get("hash") or "").encode("utf-8")).hexdigest()[:12]


def _article_view(row: dict, role: str) -> dict:
    day = round_date(row)
    title, shown = str(row.get("title") or ""), row.get("title_kr") or row.get("title", "")
    foreign = not safety_digest.korean(title)
    return {
        "hash": row.get("hash", ""), "title_kr": shown, "title": title,
        # 외국어 기사는 한글 제목이 제목이고 원제는 그 아래 작게 선다. 아직 못 옮긴 것은 「번역 전」으로 적는다.
        "original_title": title if foreign and shown != title else "", "untranslated": foreign and not safety_digest.korean(shown),
        "line": row.get("line", ""), "url": row.get("resolved_url") or row.get("url", ""), "publisher": outlet(_publisher(row)), "domain": row.get("domain", ""),
        "source_type": row.get("source_type", ""), "evidence_role": row.get("evidence_role", ""),
        "source_tier": row.get("source_tier", 3), "article_date": rounds_of.article_date(row), "round": day,
        "briefing_date": day if role == "card" else "", "member_role": role, "detail": "", "summary": row.get("summary", ""),
        "article_type": row.get("article_type", ""), "phase": row.get("phase", ""), "confidence": row.get("confidence", ""),
        "pub": row.get("pub", ""), "collected_at": row.get("collected_at", ""),
    }


def _mode(values: list[int]) -> int | None:
    """가장 많이 보도된 수. 동률이면 큰 수 — 사상자 수는 대개 늘어난다."""
    counted = Counter(v for v in values if v is not None)
    return max(counted, key=lambda v: (counted[v], v)) if counted else None


def count_history(rows: list[dict], key: str) -> tuple[int | None, list[dict]]:
    """날짜별 최빈값의 변화. (지금 값, [{field, before, after, date}]).

    한 매체의 오타 하나로 「수정됨」이 뜨지 않게, 바뀐 값은 두 매체 이상이 쓰거나 공식 자료일 때만 받는다.
    """
    by_day: dict[str, list[dict]] = {}
    for row in rows:
        if row.get("judge") != "inherited" and row.get(key) is not None:
            by_day.setdefault(rounds_of.article_date(row), []).append(row)
    current, changes = None, []
    for day in sorted(by_day):
        members = by_day[day]
        value = _mode([r.get(key) for r in members])
        if value is None or value == current:
            continue
        if current is None:
            current = value
            continue
        backers = [r for r in members if r.get(key) == value]
        if len({_publisher(r) for r in backers}) >= 2 or any(r.get("evidence_role") == "primary" for r in backers):
            changes.append({"field": key, "before": current, "after": value, "date": day})
            current = value
    return current, changes


def cause_history(rows: list[dict]) -> tuple[str, str, list[dict]]:
    """원인은 더 확실한 근거가 나왔을 때만 바꾼다(조사 중 → 보도상 추정 → 확정)."""
    status, text, changes = "unknown", "", []
    for row in rows:
        new = row.get("cause_status") or "unknown"
        cause = row.get("cause") or ""
        if CAUSE_RANK.get(new, 0) > CAUSE_RANK[status]:
            if status in ("reported", "confirmed") and text and cause and cause != text:
                changes.append({"field": "cause", "before": text, "after": cause, "date": rounds_of.article_date(row)})
            status, text = new, cause or text
    return status, text if status in ("reported", "confirmed") else "", changes


def _korean(row: dict) -> bool:
    return any("가" <= ch <= "힣" for ch in str(row.get("title_kr") or ""))


def _strength(row: dict) -> tuple:
    return (not _korean(row), row.get("judge") == "inherited", row.get("confidence") == "low", row.get("article_type") in ("editorial", "analysis"),
            *rounds_of._strength(row))


_TITLE_DEATHS = re.compile(r"(\d+)\s*명\s*(?:이\s*)?(?:사망|숨)|(?:사망자|사망)\s*(?:수\s*)?(\d+)\s*명")


def title_deaths(title: str) -> int | None:
    found = _TITLE_DEATHS.search(title or "")
    return int(found.group(1) or found.group(2)) if found else None


def _timeline(rows: list[dict]) -> list[dict]:
    """단계마다 처음 나온 기사 하나씩 — 발생 → 조사 → 처분 → 판결 → 재발방지."""
    first: dict[str, dict] = {}
    for row in rows:
        phase = row.get("phase") or "none"
        if phase != "none" and row.get("judge") != "inherited":
            first.setdefault(phase, row)
    steps = [{"phase": phase, "date": rounds_of.article_date(row), "title": row.get("title_kr") or row.get("title", ""),
              "url": row.get("resolved_url") or row.get("url", "")} for phase, row in first.items()]
    return sorted(steps, key=lambda s: (s["date"], PHASE_RANK.get(s["phase"], 0)))


def with_translations(rows: list[dict], store: safety_digest.Store) -> list[dict]:
    """설명 단계가 옮긴 제목·한 줄 내용·기사 주소를 얹는다. 아카이브는 고치지 않는다."""
    out = []
    for row in rows:
        extra = store.articles.get(row.get("hash", ""))
        if not extra:
            out.append(row)
            continue
        change = {"line": extra.get("line", "")}
        if extra.get("title_kr") and not _korean(row):
            change["title_kr"] = extra["title_kr"]
        if extra.get("url") and not row.get("resolved_url"):
            change["resolved_url"] = extra["url"]
        out.append({**row, **change})
    return out


def digest_view(record: dict | None, fix: dict | None = None) -> dict | None:
    """화면에 싣는 설명. 기사 번호는 매체 이름으로 바꾼다. 관리자가 숨기면 None, 고친 글은 그대로 쓴다."""
    fix = fix or {}
    if fix.get("hide"):
        return None
    if not record or record.get("status") != "ok":
        if fix.get("story"):
            return {"status": "ok", "story": [fix["story"]], "lede": fix.get("lede") or "", "edited": True, "read": 0, "outlets": [],
                    "extra": [], "differs": [], "progress": [], "unknown": []}
        return {"status": "no_body"} if record and record.get("status") == "no_body" else None
    year = re.compile(rf"{str(record['at'])[:4]}년 (?=\d+월)")  # 올해 날짜에는 연도를 적지 않는다
    style = lambda s: year.sub("", safety_digest.plain_style(safety_digest.clean(s, 2000)))  # noqa: E731
    names = [outlet(a["publisher"]) for a in record["read"]]
    said_by = lambda src: list(dict.fromkeys(names[n - 1] for n in src if 1 <= n <= len(names)))  # noqa: E731
    view = {
        "status": "ok", "at": record["at"], "read": len(names), "outlets": list(dict.fromkeys(names)),
        "lede": style(record["lede"]), "story": [style(s) for s in record["story"]], "unknown": record["unknown"],
        "extra": [{"text": style(e["text"]), "by": said_by(e["src"])} for e in record["extra"]],
        "differs": [{"what": d["what"], "values": [{"text": v["text"], "by": said_by(v["src"])} for v in d["values"]]} for d in record["differs"]],
        "progress": [{"date": p["date"], "text": style(p["text"])} for p in record["progress"]],
    }
    if fix.get("story") or fix.get("lede"):
        view.update(edited=True, lede=fix.get("lede") or view["lede"], story=[fix["story"]] if fix.get("story") else view["story"])
        if fix.get("story"):  # 사람이 고친 설명과 어긋날 수 있는 자동 정리는 함께 내린다
            view.update(extra=[], differs=[], progress=[], unknown=[])
    return view


def build_issue(rows: list[dict], *, today: str, verify: Callable[[list[dict]], dict] | None = None,
                digest: dict | None = None) -> dict:
    rows = sorted(rows, key=lambda r: (str(r.get("pub") or ""), r.get("hash", "")))
    by_round: dict[str, list[dict]] = {}
    for row in rows:
        by_round.setdefault(round_date(row), []).append(row)
    reps = {day: min(members, key=_strength) for day, members in by_round.items()}
    rep_hashes = {rep["hash"] for rep in reps.values()}
    latest_day = max(by_round)
    # 사고는 처음 크게 보도된 날의 제목이 사건을 가장 잘 말한다. 진행 상황은 「진행」 단계가 보여 준다.
    peak_day = max(by_round, key=lambda day: (len(by_round[day]), day))
    headline = reps[peak_day]
    if not _korean(headline):  # 외국어 제목이 대표로 서지 않게 — 번역된 기사가 하나라도 있으면 그것을 쓴다
        headline = min(rows, key=_strength)
    own = [r for r in rows if r.get("judge") != "inherited"] or rows
    pick = lambda key: next((r.get(key) for r in reversed(own) if r.get(key)), "")  # noqa: E731
    common = lambda key: next(iter(Counter(r.get(key) for r in own if r.get(key)).most_common(1)), ("",))[0]  # noqa: E731
    edited = next((r for r in rows if r.get("edited")), None)
    deaths, death_changes = count_history(rows, "deaths")
    injuries, injury_changes = count_history(rows, "injuries")
    said = title_deaths(headline.get("title_kr", ""))
    if deaths and said is not None and said != deaths:
        # 대표 제목의 사망자 수가 낡았다 — 지금 수를 말하는 제목 가운데 가장 새것으로 바꾼다.
        fresh = [r for r in rows if _korean(r) and title_deaths(r.get("title_kr", "")) == deaths]
        headline = fresh[-1] if fresh else headline
    cause_status, cause, cause_changes = cause_history(own)
    related = [_article_view(row, "card" if row["hash"] in rep_hashes else "evidence") for row in rows]
    related.sort(key=lambda a: (a["article_date"], a["member_role"] == "card"), reverse=True)
    verification = verify(related) if verify else {}  # 근거 판정은 줄이기 전 전체 기사로 한다
    evidence_seen, listed = 0, []
    for article in related:
        evidence_seen += article["member_role"] == "evidence"
        if article["member_role"] == "card" or evidence_seen <= EVIDENCE_LIMIT:
            listed.append(article)
    phases = [r.get("phase") for r in own if r.get("phase") not in ("", None, "none")]
    zone = (edited or {}).get("zone") or common("zone") or headline.get("zone", "")
    field = (edited or {}).get("field") or common("field") or headline.get("field", "")
    days_quiet = (datetime.fromisoformat(today) - datetime.fromisoformat(latest_day)).days
    title = headline.get("title_kr") or headline.get("title", "")
    region = common("region") or "domestic"
    return {
        "issue_id": _issue_id(min(rows, key=lambda r: (str(r.get("collected_at") or ""), r.get("hash", "")))), "lane": "safety", "title": title, "headline_display": title,
        "event_key": headline.get("event_key", ""), "summary": (digest or {}).get("lede") or headline.get("summary") or pick("summary"),
        "digest": digest,
        "detail": "", "detail_source": "", "why_important": "", "implication": "", "open_question": "",
        "check_point": pick("check_point"),
        "topics": [], "tags": [v for v in (pick("operator"), pick("place")) if v],
        "regions": ["국내" if region == "domestic" else "해외"], "countries": [], "country": common("country"),
        "entity_ids": [], "importance": "nice_to_know",
        "first_seen": min(by_round), "last_seen": latest_day, "rounds": sorted(by_round, reverse=True),
        "tracked_briefings": len(by_round), "briefing_count": len(by_round),
        "status": "ongoing" if len(by_round) > 1 else "new",
        "lifecycle": "quiet" if days_quiet > QUIET_AFTER_DAYS else "active",
        "article_count": len(related), "card_article_count": sum(1 for a in related if a["member_role"] == "card"),
        "evidence_article_count": sum(1 for a in related if a["member_role"] == "evidence"),
        "story_article_count": len(related),
        "story_outlet_count": len({a["publisher"].lower() for a in related if a["publisher"]}),
        "related_articles": listed, "verification": verification,
        "zone": zone, "field": field, "region": "국내" if region == "domestic" else "해외", "accident_type": common("accident_type") or "none",
        "event_date": pick("event_date"), "place": pick("place"), "work_type": pick("work_type"),
        "operator": pick("operator"), "contractor": pick("contractor"), "deaths": deaths, "injuries": injuries,
        "cause": cause, "cause_status": cause_status,
        "phase": max(phases, key=lambda p: PHASE_RANK.get(p, 0), default="none"), "timeline": _timeline(rows),
        "corrections": sorted(death_changes + injury_changes + cause_changes, key=lambda c: c["date"]),
        "official": any(r.get("origin") == "official" for r in rows),
        "review": all(r.get("confidence") == "low" for r in rows), "edited": bool(edited),
        "round_counts": {day: {"articles": len(members), "outlets": len({_publisher(r).lower() for r in members if _publisher(r)})}
                         for day, members in by_round.items()},
    }


def order_key(issue: dict, day: str = "") -> tuple:
    outlets = (issue["round_counts"].get(day) or {}).get("outlets", issue["story_outlet_count"])
    newest = max((a["pub"] for a in issue["related_articles"] if a["pub"]), default="")
    return (ZONE_ORDER.get(issue["zone"], 9), -(issue["deaths"] or 0), -(issue["injuries"] or 0), -outlets,
            "".join(chr(0x10FFFF - ord(c)) for c in newest), issue["issue_id"])


def build_payload(rows: list[dict] | None = None, *, now: datetime | None = None,
                  verify: Callable[[list[dict]], dict] | None = None, fixes: dict | None = None,
                  digests: safety_digest.Store | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    store = safety_digest.load() if digests is None else digests
    fixes = admin_overrides.safety_corrections() if fixes is None else fixes
    rows = load_rows(ARCHIVE_DIR) if rows is None else rows
    today = now.astimezone(KST).date().isoformat()
    since = (now.astimezone(KST).date() - timedelta(days=EVENT_WINDOW_DAYS)).isoformat()
    rows = [r for r in rows if round_date(r) >= since]
    waiting = [r for r in rows if is_pending(r)]
    waiting_hashes = {r["hash"] for r in waiting}
    issues, pending = [], []
    # 확정 회차와 오늘 들어온 기사를 **함께** 묶는다. 어제 사건의 후속 기사가 오늘 목록에서 새 사건처럼 서지 않는다.
    for group in apply_edits(group_rows(rows, fixes), fixes):
        group = with_translations(group, store)
        fix: dict = {}
        for row in group:
            fix.update((fixes.get("text") or {}).get(row["hash"]) or {})
        digest = digest_view(store.find(r["hash"] for r in group), fix)
        settled = [r for r in group if r["hash"] not in waiting_hashes]
        fresh = [r for r in group if r["hash"] in waiting_hashes]
        if settled:
            issues.append(build_issue(settled, today=today, verify=verify, digest=digest))
        if fresh:
            issue = build_issue(group, today=today, verify=verify, digest=digest)
            issue.update(pending=True, new_articles=len(fresh), follow_up=bool(settled))
            pending.append(issue)
    by_day: dict[str, list[dict]] = {}
    for issue in issues:
        for day in issue["rounds"]:
            by_day.setdefault(day, []).append(issue)
    rounds = [{"date": day, "issue_ids": [i["issue_id"] for i in sorted(by_day[day], key=lambda i: order_key(i, day))],
               "article_count": sum(i["round_counts"][day]["articles"] for i in by_day[day])}
              for day in sorted(by_day, reverse=True)]
    issues.sort(key=lambda i: (i["last_seen"], i["issue_id"]), reverse=True)
    pending.sort(key=order_key)
    return {
        "schema": SCHEMA, "generated_at": now.isoformat(timespec="seconds"), "today": today,
        "latest_round": rounds[0]["date"] if rounds else "", "latest_briefing": rounds_of.latest_briefing_date(),
        "pending": {"date": round_date(waiting[0]) if waiting else "", "issues": pending, "article_count": len(waiting)},
        "rounds": rounds, "issues": issues, "labels": dict(lane.LABELS_KR),
        "stats": {"articles": len(rows), "issues": len(issues),
                  "by_zone": dict(Counter(i["zone"] for i in issues)), "by_field": dict(Counter(i["field"] for i in issues))},
    }


def admin_payload(payload: dict, days: int = 21) -> dict:
    """운영 콘솔 「안전 탭」이 읽는 목록. 최근 사건과 그 기사 제목만 — 교정에 필요한 것만 싣는다."""
    since = (datetime.fromisoformat(payload["today"]) - timedelta(days=days)).date().isoformat() if payload.get("today") else ""
    rows = {i["issue_id"]: i for i in payload["issues"] if i["last_seen"] >= since}
    rows.update({i["issue_id"]: i for i in payload.get("pending", {}).get("issues", [])})
    return {
        "generated_at": payload.get("generated_at", ""), "labels": payload.get("labels", {}),
        "issues": [{key: issue.get(key) for key in ("issue_id", "title", "zone", "field", "last_seen", "article_count", "edited", "review")}
                   | {"lede": (issue.get("digest") or {}).get("lede", ""), "story": " ".join((issue.get("digest") or {}).get("story") or [])}
                   | {"articles": [{"hash": a["hash"], "title": a["title_kr"], "publisher": a["publisher"], "date": a["article_date"]}
                                   for a in issue["related_articles"]]}
                   for issue in sorted(rows.values(), key=lambda i: (i["last_seen"], i["issue_id"]), reverse=True)],
        "entries": [e for e in admin_overrides.load()["entries"] if str(e.get("kind", "")).startswith("safety_")],
    }
