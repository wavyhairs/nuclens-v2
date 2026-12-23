"""공식 자료 3곳 — 미국 NRC 사건통보, IAEA NEWS, 영국 ONR 소식(사용자 확정 2026-12-23).

뉴스보다 늦거나 뉴스에 안 나오는 원전 사건을 잡는다. 여기서는 **읽어서 레인 입력 모양으로 바꾸기만** 하고,
범위 판정은 safety_lane 이 한다. 네트워크는 ``get(url) -> str`` 로 주입받는다(테스트).

실측(2026-12-23): NRC 는 User-Agent 가 ``Mozilla/5.0`` 이면 403 이고 일반 프로그램 이름이면 200 이다.
NRC 의 RSS ``feed=event`` 는 비어 있어 날짜별 페이지를 읽는다. 4주 27건 중 22건이 병원·산업용 방사성물질이라
원자로·핵연료시설과 **작업자 피폭·부상**만 남긴다.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from typing import Callable

USER_AGENT = "python-requests/2.32"
NRC_DAY = ("https://www.nrc.gov/documents-reports/document-collections/events-reports-associated-with/"
           "event-notification-reports/{year}/{day}en")
IAEA_URL = "https://www-news.iaea.org/"
ONR_URL = "https://www.onr.org.uk/news/all-news/"

_TAG = re.compile(r"<[^>]+>")
_WORKER = re.compile(r"overexpos|injur|hospitali[sz]|fatal|electrocut|skin contamination|unplanned (?:release|contamination)"
                     r"|exceed[^.]{0,60}dose|dose[^.]{0,60}exceed", re.I)
_NEGATED = re.compile(r"no (?:personnel|worker|employee|member)[^.]{0,40}(?:injur|overexpos|contaminat)", re.I)


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment or "")).split())


def default_get(url: str) -> str:
    import requests  # noqa: PLC0415
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
    response.raise_for_status()
    response.encoding = response.encoding or "utf-8"
    return response.text


def _item(hasher, *, feed: str, title: str, text: str, url: str, publisher: str, domain: str, pub: datetime,
          now_iso: str) -> dict:
    return {"hash": hasher(url), "origin": "official", "feed": feed, "title": title, "description": text[:1500],
            "body_excerpt": text[:1500], "url": url, "domain": domain, "publisher": publisher,
            "pub": pub.astimezone(timezone.utc).isoformat(), "collected_at": now_iso}


def parse_nrc(page: str, url: str, day: datetime, hasher: Callable[[str], str], now_iso: str) -> list[dict]:
    out = []
    for block in re.split(r'(?=<div class="grid border" id="en\d+")', page or "")[1:]:
        number = re.match(r'<div class="grid border" id="en(\d+)"', block)
        head, _, body = block.partition("<b>Event Text</b>")
        kind = _plain(head[head.find('<div class="th">'):head.find("Event Number")])
        text = _plain(body)
        facility = re.search(r"<b>(?:Facility|Licensee):</b>\s*(.*?)<br", head, re.S)
        name = _plain(facility[1]) if facility else ""
        org = re.search(r"<b>Rep Org:</b>\s*(.*?)<br", head, re.S)
        name = name or (_plain(org[1]) if org else "")
        plant = bool(re.search(r"power reactor|fuel cycle|non-power reactor", kind, re.I))
        worker = bool(_WORKER.search(_NEGATED.sub(" ", text)))
        # 병원·대학의 방사성의약품 투여 오류는 「의료 방사선 제외」 결정에 따라 뺀다.
        medical = bool(re.search(r"patient|medical event|hospital|medical center|cancer|clinic", f"{name} {text}", re.I))
        if not number or not text or not (plant or (worker and not medical)):
            continue
        subject = re.match(r"([A-Z][A-Z0-9 ,/()&'\-]{8,120}?)(?=\s(?:The following|At \d|On [A-Z]|\"|$))", text)
        title = f"{name}: {(subject[1] if subject else text[:110]).strip()}"
        out.append(_item(hasher, feed="NRC 사건통보", title=title, text=f"{kind}. {name}. {text}",
                         url=f"{url}#en{number[1]}", publisher="U.S. NRC", domain="nrc.gov", pub=day, now_iso=now_iso))
    return out


def parse_iaea(page: str, hasher: Callable[[str], str], now_iso: str) -> list[dict]:
    out = []
    pattern = re.compile(
        r"<span class=\"float-right-margin[^>]*>\s*(.*?)</span>\s*<h4[^>]*>\s*<a href='([^']+)'>(.*?)</a>\s*</h4>\s*<p>(.*?)</p>",
        re.S)
    for where, href, title, text in pattern.findall(page or ""):
        meta = _plain(where)
        stamp = re.search(r"(\d{1,2} [A-Z][a-z]{2} \d{4})", meta)
        if not stamp:
            continue
        day = datetime.strptime(stamp[1], "%d %b %Y").replace(tzinfo=timezone.utc)
        country = meta.split(",")[0]
        out.append(_item(hasher, feed="IAEA NEWS", title=f"{country}: {_plain(title)} ({meta.split(',')[-1].strip()})",
                         text=f"{meta}. {_plain(text)}", url=IAEA_URL + html.unescape(href).lstrip("/"),
                         publisher="IAEA NEWS", domain="iaea.org", pub=day, now_iso=now_iso))
    return out


_ONR_LINK = re.compile(r'<a[^>]+href="((?:https://www\.onr\.org\.uk)?/news/all-news/(\d{4})/(\d{2})/[^"#?]+)"[^>]*>(.*?)</a>', re.S)
_ONR_DATE = re.compile(r"(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|November|December) (\d{4})")


def parse_onr_list(page: str) -> list[tuple[str, str, datetime]]:
    """[(제목, 주소, 그 달 1일)]. 목록에는 날짜가 없고 주소에 연·월만 있다."""
    out, seen = [], set()
    for href, year, month, inner in _ONR_LINK.findall(page or ""):
        title = _plain(inner)
        url = href if href.startswith("http") else "https://www.onr.org.uk" + href
        if url in seen or len(title) < 12:
            continue
        seen.add(url)
        out.append((title[:200], url, datetime(int(year), int(month), 1, tzinfo=timezone.utc)))
    return out


def parse_onr_article(page: str, month: datetime) -> tuple[datetime | None, str]:
    """상세 페이지 → (게재일, 본문 앞부분). 주소의 연·월과 맞는 날짜만 믿는다."""
    main = page[page.find("<main"):] if "<main" in (page or "") else page or ""
    paragraphs = [_plain(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", main, re.S)]
    text = " ".join(p for p in paragraphs if len(p) > 40)
    for groups in _ONR_DATE.findall(_plain(main)):
        stamp = datetime.strptime(" ".join(groups), "%d %B %Y").replace(tzinfo=timezone.utc)
        if (stamp.year, stamp.month) == (month.year, month.month):
            return stamp, text
    return None, text


def collect(hasher: Callable[[str], str], *, now: datetime, days: int = 4,
            get: Callable[[str], str] = default_get,
            skip: Callable[[str], bool] = lambda digest: False) -> tuple[list[dict], dict[str, dict]]:
    """세 곳을 읽어 (레인 입력, 수집처별 통계). 한 곳의 실패는 그 곳의 ``failed`` 에만 적힌다."""
    now_iso = now.isoformat()
    cutoff = now - timedelta(days=days)
    out: list[dict] = []
    counts: dict[str, dict] = {}

    def stat(name: str) -> dict:
        return counts.setdefault(name, {"fetched": 0, "fresh": 0, "failed": 0, "candidates": 0, "judged": 0,
                                        "included": 0})

    nrc, ok, missing = stat("NRC 사건통보"), 0, 0
    for back in range(days + 1):
        day = (now - timedelta(days=back)).replace(hour=12, minute=0, second=0, microsecond=0)
        url = NRC_DAY.format(year=day.year, day=day.strftime("%Y%m%d"))
        try:
            page = get(url)
        except Exception as exc:  # noqa: BLE001 — 주말·휴일에는 그날 페이지가 없다(404)
            missing += 1
            if "404" not in str(exc):
                print(f"  ! [안전] NRC {day:%m-%d} 실패: {type(exc).__name__}")
            continue
        ok += 1
        nrc["fetched"] += page.count('<div class="grid border" id="en')
        items = parse_nrc(page, url, day, hasher, now_iso)
        nrc["fresh"] += len(items)
        out.extend(items)
    nrc["failed"] = int(ok == 0 and missing > 0)

    # IAEA NEWS 의 날짜는 **사고일**이고 올라오는 것은 몇 주 뒤다. 게재일로 거르면 하나도 안 들어온다 —
    # 90일 안의 사건이면 받고, 이미 판정한 것은 상태가 거른다.
    iaea = stat("IAEA NEWS")
    try:
        items = parse_iaea(get(IAEA_URL), hasher, now_iso)
        iaea["fetched"] = len(items)
        iaea["failed"] = int(not items)  # 목록이 비는 날은 없다 — 0건이면 화면 구조가 바뀐 것이다
        fresh = [i for i in items if datetime.fromisoformat(i["pub"]) >= now - timedelta(days=90)]
        iaea["fresh"] = len(fresh)
        out.extend(fresh)
    except Exception as exc:  # noqa: BLE001
        print(f"  ! [안전] IAEA NEWS 실패: {type(exc).__name__}")
        iaea["failed"] = 1

    onr = stat("ONR 소식")
    try:
        listed = parse_onr_list(get(ONR_URL))
        onr["fetched"] = len(listed)
        onr["failed"] = int(not listed)
        for title, url, month in listed:
            if month < (cutoff - timedelta(days=31)) or skip(hasher(url)):
                continue
            stamp, text = parse_onr_article(get(url), month)
            stamp = stamp or month
            if stamp < now - timedelta(days=max(days, 14)):
                continue
            onr["fresh"] += 1
            out.append(_item(hasher, feed="ONR 소식", title=title, text=text or title, url=url, publisher="ONR",
                             domain="onr.org.uk", pub=stamp, now_iso=now_iso))
    except Exception as exc:  # noqa: BLE001
        print(f"  ! [안전] ONR 소식 실패: {type(exc).__name__}")
        onr["failed"] = 1

    # 같은 NRC 사건이 다음 날 페이지에 또 실린다 — 사건 번호로 한 번만(가장 최근 것).
    seen: set[str] = set()
    unique = []
    for item in out:
        key = item["url"].split("#")[-1] if "#en" in item["url"] else item["url"]
        if key not in seen:
            seen.add(key)
            if key.startswith("en"):
                item["hash"] = hasher(f"https://www.nrc.gov/event-notification/{key}")
            unique.append(item)
    return unique, counts
