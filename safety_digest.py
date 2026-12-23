"""산업·원자력안전 탭의 설명 글 — 사건마다 기사 본문을 읽고 「무슨 일이 있었나」와 여러 기사 종합을 쓴다.

판정(safety_lane)은 기사 한 건을 분류하고, 여기는 **사건**을 설명한다. 결과는 safety_digests/YYYY-MM.jsonl 에
줄로만 덧붙인다(크롤과 수동 채우기가 겹쳐도 merge=union 이 둘 다 남긴다). 같은 사건은 가장 새 줄이 이긴다.
기사 본문은 저장하지 않는다.

틀린 문장 막기 — 시험(2026-12-24, 사건 10개)에서 실제로 나온 오류를 하나씩 막는다
  · 숫자·날짜가 출처 본문에 없으면 그 문장을 뺀다.
  · 「이틀 전」 같은 상대 날짜는 출처에 똑같이 있을 때만 둔다(수출 예정일의 앞뒤를 뒤집은 적이 있다).
  · 서로 다른 점은 같은 항목의 값이 둘 이상일 때만. 사상자 수가 날짜를 따라 늘어난 것은 불일치가 아니다.
  · 설명과 같은 말을 되풀이하는 추가 내용은 뺀다.
자동 대조가 못 잡는 오류가 남으므로 문장마다 출처 매체를 붙이고, 운영 콘솔에서 고치거나 숨길 수 있다.

Gemini 는 판정과 같은 하루 상한을 나눠 쓰고, 판정 몫(RESERVE)을 남긴다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

import safety_lane as lane

BASE = Path(__file__).parent
DIGEST_DIR = Path(os.environ.get("SAFETY_DIGEST_DIR") or (BASE / "safety_digests"))
KST = timezone(timedelta(hours=9))
VERSION = 2          # 올리면 옛 판으로 쓴 설명을 다시 쓴다
EVENTS_PER_CALL = 5
ARTICLES_PER_CALL = 18  # 큰 사건은 두세 건, 기사 한두 건짜리는 다섯 건까지 한 번에 묻는다
TITLES_PER_CALL = 40
READ_LIMIT = 8       # 사건 하나에 읽는 기사 수
BODY_CHARS = 1800
MAX_AGE_DAYS = 45    # 마지막 보도가 이보다 오래된 사건은 새로 쓰지 않는다
REFRESH_AFTER = timedelta(hours=20)
MAX_ATTEMPTS = 3
PER_RUN = int(os.environ.get("SAFETY_DIGEST_PER_RUN") or 8)
RESERVE = 30         # 하루 상한 가운데 판정이 쓸 몫으로 남기는 요청 수

DIGEST_PROMPT = """너는 산업안전·원자력안전 담당자에게 사건을 설명하는 편집자다. 사건마다 여러 매체의 기사 본문을 읽고, 기사를 열어 보지 않아도 무슨 일이 있었는지 알 수 있게 한국어로 정리한다.

[규칙]
- 주어진 본문에 있는 내용만 쓴다. 추측·일반 상식·교훈·평가를 더하지 않는다.
- 문장을 베끼지 말고 새로 쓴다. 쉬운 말로 쓴다. 모든 문장을 「~했다」「~이다」로 끝내고 「~습니다」를 쓰지 않는다. 한 문장에 한 가지 내용.
- 숫자·날짜·회사 이름은 본문 그대로. 사망자 수처럼 늘어난 값은 가장 늦은 보도를 쓴다.
- 본문이 「추정된다」「보고 있다」「가능성」이라고 한 것은 그 말을 살려 쓴다. 확정된 일처럼 쓰지 않는다.
- 「이틀 전」「사흘 뒤」 같은 상대 날짜 대신 날짜를 쓴다. 무엇이 먼저이고 나중인지 본문에서 다시 확인한다.
- 사람 이름은 쓰지 않는다. 대표·장관도 직함만 쓴다.
- 회사·기관의 홍보 문구, 기부·포상, 주가, 인사 소식은 쓰지 않는다.
- 기사가 다른 사건을 함께 다루면 이 사건 부분만 쓴다. 다른 사건 블록의 내용을 섞지 않는다.

[사건마다 쓰는 것]
lede: 목록 제목 아래에 붙일 설명 1~2문장(120자 이내). 제목을 되풀이하지 말고 무엇을 하다가 어떻게 됐는지.
story: 무슨 일이 있었나. 문장 배열 3~5개. 언제·어디서·무슨 작업 중에·어떻게 났고, 피해와 그 뒤의 조치까지.
  제도·감독·판결 사건이면 무엇이 어떻게 바뀌었거나 결정됐고 누구에게 적용되는지. 원전 정지면 무엇이 멈췄고 지금 상태는 어떤지.
extra: story 에 없는 중요한 내용. [{"text":"","src":[기사 번호]}] 최대 5개. 원인 조사 상황, 작업 방식, 안전조치 여부, 비슷한 사고 이력, 처분이 먼저다. story 와 같은 말이면 쓰지 않는다. 기사가 1건이면 빈 배열.
differs: 같은 항목을 기사끼리 다르게 적은 것. [{"what":"추락 높이","values":[{"text":"5m","src":[1]},{"text":"4.7m","src":[2]}]}] 같은 것을 잰 값이 어긋날 때만. 「19장」과 「1장당 70kg」처럼 다른 것을 말한 값은 넣지 않는다. 대부분은 빈 배열이다.
progress: 새로 일어난 일. [{"date":"YYYY-MM-DD","text":"","src":[번호]}] 오래된 것부터 최대 6개. 보도일이 아니라 그 일이 일어난 날. 날을 모르면 "YYYY-MM".
unknown: 기사들이 아직 확인되지 않았다고 밝힌 것. 짧은 명사구 최대 3개. 없으면 빈 배열.
articles: 외국어 기사만. [{"n":기사 번호,"title_kr":"한국어 제목 25~60자","line":"그 기사가 전한 내용 한 문장(90자 이내)"}]

[출력] JSON 하나만. 모든 사건을 빠짐없이.
{"items":[{"idx":0,"lede":"","story":[""],"extra":[],"differs":[],"progress":[],"unknown":[],"articles":[]}]}"""

TITLE_PROMPT = """산업안전·원자력안전 기사의 외국어 제목을 자연스러운 한국어 제목으로 옮긴다.
- 뜻을 더하거나 빼지 않는다. 숫자는 그대로 둔다. 60자 이내.
- 원전·회사 이름은 널리 쓰는 한글 표기로 쓴다(Ringhals 링할스, 柏崎刈羽 가시와자키카리와). 모르면 원문 표기를 둔다.
- 매체 이름, 「사진」, 「전국 뉴스」 같은 꼬리는 뺀다. 사람 이름은 쓰지 않는다.
[출력] JSON 하나만: {"items":[{"idx":0,"title_kr":""}]}"""


# ── 저장 ─────────────────────────────────────────────────────────────────────
class Store:
    """줄 단위 기록을 읽어 사건 설명과 기사 번역을 찾아 준다."""

    def __init__(self, records: Iterable[dict] = ()):
        self.by_hash: dict[str, list[dict]] = {}
        self.articles: dict[str, dict] = {}
        self.records: list[dict] = []
        for record in records:
            self.add(record)

    def add(self, record: dict) -> None:
        self.records.append(record)
        if record.get("kind") == "article":
            old = self.articles.get(record["hash"], {})
            self.articles[record["hash"]] = {**old, **{k: v for k, v in record.items() if v}}
        elif record.get("kind") == "digest":
            for digest in record.get("seen") or []:
                self.by_hash.setdefault(digest, []).append(record)

    def find(self, hashes: Iterable[str]) -> dict | None:
        """이 사건의 설명. 읽은 기사가 **모두** 이 사건 안에 있어야 한다 — 관리자가 사건을 나누면 옛 설명은 버린다.

        갈라져 있던 두 사건이 합쳐지면 설명도 둘이 된다. 새 설명이 옛 설명의 기사를 다 보았으면 새 것을,
        아니면 기사를 더 많이 본 쪽을 쓴다 — 나중에 쓴 한 건짜리가
        여섯 건짜리를 밀어내고 틀린 사고일을 보였다(2026-12-24 가시와자키).
        """
        own = set(hashes)
        found = {id(r): r for h in own for r in self.by_hash.get(h, ())}
        fits = [r for r in found.values() if {a["hash"] for a in r.get("read") or []} <= own]
        good = [r for r in fits if r.get("status") == "ok"]
        seen = lambda r: set(r.get("seen") or [])  # noqa: E731
        at = lambda r: str(r.get("at") or "")  # noqa: E731
        pool = good or fits
        live = [r for r in pool if not any(at(s) > at(r) and seen(r) <= seen(s) for s in pool)]
        return max(live, key=lambda r: (len(seen(r) | {a["hash"] for a in r.get("read") or []}), at(r)), default=None)


def load(directory: Path | None = None) -> Store:
    records = []
    for path in sorted((directory or DIGEST_DIR).glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                records.append(record)
    return Store(sorted(records, key=lambda r: str(r.get("at") or "")))


def append(records: list[dict], directory: Path | None = None, *, now: datetime) -> None:
    if not records:
        return
    folder = directory or DIGEST_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{now:%Y-%m}.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.writelines(json.dumps(record, ensure_ascii=False) + "\n" for record in records)


# ── 숫자 대조 ────────────────────────────────────────────────────────────────
_WORDS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
_KO_COUNT = re.compile(rf"(?<![가-힣])({'|'.join(_WORDS)})\s?(?=명|사람|건|곳|차례|번|개|대|달|시간|척|동)")
_EN = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 1)}
_MONTHS = {w: i for i, w in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_EN_COUNT = re.compile(rf"\b({'|'.join(_EN)})\b", re.I)
_EN_MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?=\s+\d|\s*\d{4}|,)|(?<=\d\s)(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)
_KANJI = {c: i for i, c in enumerate("一二三四五六七八九十", 1)}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_COMPOSITE = re.compile(r"(?:(\d+(?:\.\d+)?)\s*억\s*)?(?:(\d+(?:\.\d+)?)\s*만\s*)?(?:(\d+)\s*천\s*)?(\d+(?:\.\d+)?)?")
_RELATIVE = re.compile(r"(?:하루|이틀|사흘|나흘|닷새|엿새|이레|열흘|\d+\s*(?:일|주|개월|달|년|시간))\s*(?:전|앞서|뒤|후|만에)(?=인|에|의|까지|부터|[^가-힣]|$)")
_WEEKDAYS = {w: i for i, w in enumerate("monday tuesday wednesday thursday friday saturday sunday".split())}
_WEEKDAY = re.compile(rf"\b({'|'.join(_WEEKDAYS)})\b", re.I)


def _plain(text: object) -> str:
    out = unicodedata.normalize("NFKC", str(text or ""))
    out = re.sub(r"(?<=\d),(?=\d{3})", "", out)
    return re.sub(r"(?<=\d)[・·](?=\d)", ".", out)


def _trim(value: str) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else str(number)


def _composites(text: str) -> list[tuple[str, list[str]]]:
    """「5억 8100만」 → 값과 낱숫자. 단위가 없는 수는 그대로."""
    out = []
    for match in _COMPOSITE.finditer(text):
        if not match.group(0).strip():
            continue
        eok, man, thousand, rest = match.groups()
        parts = [p for p in match.groups() if p]
        total = float(eok or 0) * 10**8 + float(man or 0) * 10**4 + float(thousand or 0) * 1000 + float(rest or 0)
        out.append((_trim(str(round(total, 4))), [_trim(p) for p in parts]))
    return out


def _told_dates(text: str, day: str) -> set[str]:
    """「전날」「지난달」「작년」「Monday」가 가리키는 날의 월·일·연도."""
    try:
        at = datetime.fromisoformat(str(day)[:10]).date()
    except ValueError:
        return set()
    out = {at}
    if re.search(r"전날|어제|yesterday|昨日|前日|\bhier\b", text, re.I):
        out.add(at - timedelta(days=1))
    if re.search(r"지난달|지난 달|last month|先月", text, re.I):
        out.add(at.replace(day=1) - timedelta(days=1))
    for name in _WEEKDAY.findall(text):
        out.add(at - timedelta(days=(at.weekday() - _WEEKDAYS[name.lower()]) % 7))
    found = {str(part) for d in out for part in (d.year, d.month, d.day)}
    if re.search(r"지난해|작년|last year|昨年", text, re.I):
        found.add(str(at.year - 1))
    if re.search(r"내년|next year|来年", text, re.I):
        found.add(str(at.year + 1))
    return found


def number_set(text: object, dates: Iterable[str] = ()) -> set[str]:
    """출처에 나온 수의 모음. 「세 명」·three·三·December 도 수로 센다."""
    plain = _plain(text)
    plain += " " + re.sub(r"(\d)\. (?=\d)", r"\1.", plain) + " " + re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", plain)  # 「1. 7%」·「2 500 litres」
    found = {_trim(n) for n in _NUMBER.findall(plain)}
    for value, parts in _composites(plain):
        found.update([value, *parts])
    found |= {str(_WORDS[w]) for w in _KO_COUNT.findall(plain)}
    found |= {str(_EN[w.lower()]) for w in _EN_COUNT.findall(plain)}
    found |= {str(_MONTHS[(a or b).lower()]) for a, b in _EN_MONTH.findall(plain)}
    found |= {str(value) for char, value in _KANJI.items() if char in plain}
    if re.search(r"\d\s*(?:時|시\s?)半|\d\s*시\s?반|half past", plain):
        found.add("30")
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)[\s-]*(thousand|lakh|million|crore|billion)", plain, re.I):
        found.add(_trim(str(round(float(value) * {"thousand": 10**3, "lakh": 10**5, "million": 10**6, "crore": 10**7, "billion": 10**9}[unit.lower()], 4))))
    if re.search(r"\bhalf[ -](?:a |an )?(?:tonne|ton|hour|mile|metre|meter)", plain, re.I):
        found.add("0.5")
    for hour in re.findall(r"\b(\d{1,2})(?::\d{2}|\s*[시時])", plain):
        found.add(str(int(hour) % 12 or 12))
    for day in dates:  # 보도일 — 「22일」만 적힌 기사에서 달을 알 수 있는 근거다
        found |= _told_dates(plain, day)
    return found


_MONTH_NAMES = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
_FR_MONTHS = {"janvier": 1, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "août": 8, "septembre": 9,
              "octobre": 10, "novembre": 11, "décembre": 12}
_DAY_TOLD = re.compile(
    r"(?P<m>\d{1,2})\s*[월月]\s*(?P<d>\d{1,2})\s*[일日]|(?P<last>지난\s?달|先月)\s*(?P<ld>\d{1,2})\s*[일日]"
    rf"|\b(?P<en>{_MONTH_NAMES})[a-z]*\.?\s+(?P<ed>\d{{1,2}})\b|\b(?P<gd>\d{{1,2}})(?:st|nd|rd|th|er)?\s+(?:of\s+)?(?:(?P<fr>{'|'.join(_FR_MONTHS)})|(?P<ge>{_MONTH_NAMES}))"
    r"|(?P<iy>\d{4})\s*[-./]\s*(?P<im>\d{1,2})\s*[-./]\s*(?P<id>\d{1,2})|\b(?P<od>\d{1,2})(?:st|nd|rd|th) of last month|(?<![\d.])(?P<bare>\d{1,2})\s*[일日](?![간本])|(?P<month>\d{1,2})\s*[월月]", re.I)


def date_pairs(text: object, day: str) -> set[tuple[int, int]]:
    """출처가 말한 (월, 일). 「지난달 20일」은 앞 달, 「20일」만 있으면 보도한 달이나 바로 앞에 나온 달이다.

    월과 일을 따로 대조하면 「지난달 20일」(11월)을 「10월 20일」로 써도 통과한다(2026-12-24 실제로 나왔다).
    """
    plain = _plain(text)
    try:
        at = datetime.fromisoformat(str(day)[:10]).date()
    except ValueError:
        return set()
    before = (at.replace(day=1) - timedelta(days=1)).month
    pairs, month = {(at.month, at.day)}, 0
    if re.search(r"전날|어제|yesterday|昨日|前日|\bhier\b", plain, re.I):
        past = at - timedelta(days=1)
        pairs.add((past.month, past.day))
    for name in _WEEKDAY.findall(plain):
        past = at - timedelta(days=(at.weekday() - _WEEKDAYS[name.lower()]) % 7)
        pairs.add((past.month, past.day))
    for match in _DAY_TOLD.finditer(plain):
        got = {k: v for k, v in match.groupdict().items() if v}
        if "month" in got:
            month = int(got["month"])
        elif "bare" in got:
            number = int(got["bare"])
            pairs.update({(at.month if number <= at.day else before, number), (at.month, number)} | ({(month, number)} if month else set()))
        else:
            if "last" in got or "od" in got:
                month, number = before, int(got.get("ld") or got["od"])
            elif "m" in got:
                month, number = int(got["m"]), int(got["d"])
            elif "en" in got:
                month, number = _MONTHS[got["en"].lower()], int(got["ed"])
            elif "im" in got:
                month, number = int(got["im"]), int(got["id"])
            else:
                month, number = _FR_MONTHS[got["fr"].lower()] if "fr" in got else _MONTHS[got["ge"].lower()], int(got["gd"])
            pairs.add((month, number))
    return pairs


def said_dates(sentence: object) -> set[tuple[int, int]]:
    return {(int(m), int(d)) for m, d in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", _plain(sentence))}


def grounded(sentence: object, known: set[str], source: str = "", pairs: set[tuple[int, int]] | None = None) -> bool:
    text = _plain(sentence)
    if pairs is not None and not said_dates(text) <= pairs:
        return False
    for match in _RELATIVE.finditer(text):
        if re.sub(r"\s", "", match.group(0)) not in re.sub(r"\s", "", _plain(source)):
            return False
    for decade in re.findall(r"(\d+)0대", text):  # 「38세」를 「30대」로 쓰는 것은 괜찮다
        if not any(f"{decade}{unit}" in known for unit in range(10)):
            return False
    text = re.sub(r"\d+0대", " ", text)
    return all(value in known or all(part in known for part in parts) for value, parts in _composites(text))


def _grams(text: object) -> set[str]:
    joined = re.sub(r"[\W_]+", "", str(text or ""))
    return {joined[i:i + 2] for i in range(len(joined) - 1)}


def repeats(text: str, said: str, limit: float = 0.7) -> bool:
    grams = _grams(text)
    return bool(grams) and len(grams & _grams(said)) / len(grams) >= limit


# ── 이름 가리기 ──────────────────────────────────────────────────────────────
_TITLE_AFTER = re.compile(rf"(?<![가-힣])([{lane._SURNAME}][가-힣]{{2}})\s+(?=(?:고용노동부\s)?(?:부?사장|부?회장|대표|소장|본부장|장관|위원장|지사|시장|총리|대통령|의원|청장|지청장|교수|검사|판사))")
_NOT_NAME = ("소", "사", "회", "부", "청", "처", "팀", "국", "과", "력", "업", "설", "괄", "전", "관", "장", "직", "동", "임")


# 「이○○ DL그룹 회장」·「민○○ 전남광주통합특별시장」 — 이름과 직함 사이에 조직 이름이 낀 꼴.
_TITLE_FAR = re.compile(rf"(?<![가-힣])([{lane._SURNAME}][가-힣]{{2}})\s+(?=\S*(?:그룹|건설|중공업|전력|노동부)\s(?:부?회장|부?사장|대표|장관)|\S{{2,10}}(?:시장|도지사|구청장|군수))")
_PARTICLE = ("에", "은", "는", "이", "가", "을", "를", "의", "도", "로", "서", "한", "된", "인", "과", "와")


def clean(text: object, limit: int = 240) -> str:
    out = " ".join(lane.mask_names(text).split())
    out = _TITLE_FAR.sub(lambda m: m.group(0) if m.group(1).endswith(_NOT_NAME + _PARTICLE) else "", out)
    out = _TITLE_AFTER.sub(lambda m: m.group(0) if m.group(1).endswith(_NOT_NAME) else "", out)
    return out if len(out) <= limit else ""  # 잘린 문장을 싣느니 뺀다


def plain_style(text: str) -> str:
    """「했습니다」 → 「했다」. ㅆ 받침 뒤만 바꾼다 — 「받습니다」는 「받다」가 아니라 「받는다」라 건드리지 않는다."""
    out = re.sub(r"([가-힣])습니다", lambda m: m[1] + "다" if (ord(m[1]) - 0xAC00) % 28 == 20 or m[1] == "없" else m[0], text)
    return out.replace("입니다", "이다").replace("합니다", "한다").replace("됩니다", "된다")


def korean(text: object) -> bool:
    return bool(re.search(r"[가-힣]", str(text or "")))


# ── 모델 응답 → 실을 글 ──────────────────────────────────────────────────────
def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _sources(value: object, count: int) -> list[int]:
    numbers = {int(m) for part in (value if isinstance(value, list) else [value]) for m in re.findall(r"\d+", str(part))}
    return sorted(n for n in numbers if 1 <= n <= count)


def _sentences(value: object) -> list[str]:
    parts = value if isinstance(value, list) else [value]
    return [s for part in parts for s in re.split(r"(?<=[가-힣][.!?])\s+", str(part or "").strip()) if s]


def _shape(value: str) -> str:
    """수를 뺀 뼈대 — 「5m」와 「4.7m」는 같고 「19장」과 「70kg」는 다르다. 수가 없는 값끼리는 모두 같다고 본다."""
    if not re.search(r"\d", value):
        return ""
    return re.sub(r"[\d.,:\s~]|약|여|이상|가량|정도|쯤|께|경", "", _plain(value))


_COUNTED = re.compile(r"사망|부상|사상|희생|실종|인명")


def normalize(item: dict, read: list[dict], *, today: str) -> dict | None:
    """본문으로 뒷받침되는 문장만 남긴다. 남은 설명이 없으면 None(다음에 다시 쓴다).

    read: [{publisher, date(KST), title, body}] — 번호는 1부터.
    """
    texts = [f"{a['title']} {a['body']}" for a in read]
    numbers = [number_set(text, [a["date"]]) for text, a in zip(texts, read)]
    dates = [date_pairs(text, a["date"]) for text, a in zip(texts, read)]
    every, whole, dropped = set().union(*numbers), " ".join(texts), []

    def keep(text: object, src: list[int] | None = None, limit: int = 240) -> str:
        out = plain_style(clean(text, limit))
        if not out or not korean(out):
            return ""
        known = set().union(*(numbers[n - 1] for n in src)) if src else every
        told = set().union(*(dates[n - 1] for n in src or range(1, len(read) + 1)))
        if grounded(out, known, " ".join(texts[n - 1] for n in src) if src else whole, told):
            return out
        dropped.append(out)
        return ""

    story = [s for s in map(keep, _sentences(item.get("story"))) if s][:6]
    if not story:
        return None
    lede = " ".join(s for s in map(keep, _sentences(item.get("lede"))) if s) or story[0]
    said = " ".join([lede, *story])
    extra: list[dict] = []
    for entry in _list(item.get("extra")) if len(read) > 1 else []:
        src = _sources(entry.get("src"), len(read)) if isinstance(entry, dict) else []
        text = keep(entry.get("text"), src) if src else ""
        if text and not repeats(text, said) and not any(repeats(text, e["text"]) for e in extra):
            extra.append({"text": text, "src": src})
    differs = []
    for entry in _list(item.get("differs")) if len(read) > 1 else []:
        if not isinstance(entry, dict):
            continue
        what, values, used = clean(entry.get("what"), 40), [], set()
        for value in _list(entry.get("values")):
            src = [n for n in _sources(value.get("src"), len(read)) if n not in used] if isinstance(value, dict) else []
            text = keep(value.get("text"), src, 60) if src else ""
            if text or (src and grounded(value.get("text"), set().union(*(numbers[n - 1] for n in src))) and str(value.get("text")).strip()):
                values.append({"text": text or clean(value.get("text"), 60), "src": src})
                used.update(src)
        if not what or len({re.sub(r"\s", "", v["text"]) for v in values}) < 2:
            continue
        if len({_shape(v["text"]) for v in values}) > 1:
            continue  # 단위가 다르면 같은 것을 잰 값이 아니다
        days = [{read[n - 1]["date"] for n in v["src"]} for v in values]
        if _COUNTED.search(what) and not any(a & b for i, a in enumerate(days) for b in days[i + 1:]):
            continue  # 날짜가 다르면 늘어난 수이지 서로 다른 보도가 아니다
        differs.append({"what": what, "values": values})
    progress = []
    for entry in _list(item.get("progress")):
        if not isinstance(entry, dict):
            continue
        date = str(entry.get("date") or "").strip()
        hit = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", date)
        if not hit or not 1 <= int(hit[2]) <= 12 or (hit[3] and not 1 <= int(hit[3]) <= 31) or date > today:
            continue
        src = _sources(entry.get("src"), len(read))
        if (hit[3] and (int(hit[2]), int(hit[3])) not in set().union(*dates)) or str(int(hit[2])) not in every:
            dropped.append(f"{date} {entry.get('text')}")
            continue
        text = keep(entry.get("text"), src or None)
        if text:
            progress.append({"date": date, "text": text, "src": src})
    progress.sort(key=lambda e: e["date"])
    unknown = [u for u in (keep(u, None, 60) for u in _list(item.get("unknown"))) if u][:3]
    lines = []
    for entry in _list(item.get("articles")):
        src = _sources(entry.get("n"), len(read)) if isinstance(entry, dict) else []
        if len(src) == 1 and not korean(read[src[0] - 1]["title"]):
            title, line = keep(entry.get("title_kr"), src, 90), keep(entry.get("line"), src, 140)
            if title or line:
                lines.append({"n": src[0], "title_kr": title, "line": line})
    return {"lede": lede, "story": story, "extra": extra[:5], "differs": differs[:3], "progress": progress[:6],
            "unknown": unknown, "articles": lines, "dropped": dropped}


def _items(payload: object, count: int) -> dict[int, dict]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return {}
    items = payload.get("items", [payload] if count == 1 else []) if isinstance(payload, dict) else payload
    out: dict[int, dict] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        found = re.fullmatch(r"\[?(\d+)\]?", str(item.get("idx", 0 if count == 1 else "")).strip())
        if found and int(found[1]) < count:
            out.setdefault(int(found[1]), item)
    return out


# ── 무엇을 쓸까 ──────────────────────────────────────────────────────────────
def _own(rows: list[dict]) -> list[dict]:
    """직접 판정한 기사. 물려받은 기사는 같은 통신문이라 새 소식으로 치지 않는다."""
    return [r for r in rows if r.get("judge") != "inherited"] or rows


def _state_of(rows: list[dict]) -> list:
    """달라지면 곧바로 다시 쓸 만한 값: 사망·부상·단계."""
    tops = [max((r.get(key) or 0 for r in rows), default=0) for key in ("deaths", "injuries")]
    return [*tops, sorted({r.get("phase") or "" for r in _own(rows)})]


def needs(rows: list[dict], old: dict | None, now: datetime) -> bool:
    if old is None or (old.get("status") == "ok" and int(old.get("v") or 1) < VERSION):
        return True
    age = now - datetime.fromisoformat(old["at"])
    fresh = [r for r in _own(rows) if r["hash"] not in set(old.get("seen") or [])]
    if old.get("status") != "ok":
        return bool(fresh) or (int(old.get("attempts") or 1) < MAX_ATTEMPTS and age >= REFRESH_AFTER)
    return bool(fresh) and (age >= REFRESH_AFTER or _state_of(rows) != old.get("state"))


def pick_articles(rows: list[dict], limit: int = READ_LIMIT, skip: frozenset = frozenset()) -> list[dict]:
    """읽을 기사 — 매체를 겹치지 않게, 처음부터 마지막 보도까지 고르게. 공식 자료와 마지막 기사는 꼭 넣는다."""
    rows = [r for r in rows if r["hash"] not in skip]
    from deliberation_web import _publisher  # noqa: PLC0415
    ranked = sorted(rows, key=lambda r: (r.get("evidence_role") != "primary", r.get("judge") == "inherited",
                                         int(r.get("source_tier") or 3), str(r.get("pub") or "")))
    seen: set[str] = set()
    unique = [r for r in ranked if not (_publisher(r).lower() in seen or seen.add(_publisher(r).lower()))]
    unique.sort(key=lambda r: str(r.get("pub") or ""))
    if len(unique) <= limit:
        return unique
    must = [r for r in unique if r.get("evidence_role") == "primary"][:2] + unique[-1:]
    strong = ranked[:limit * 3]
    pool = [r for r in unique if r in strong and r not in must]
    room = limit - len(must)
    step = [pool[round(i * (len(pool) - 1) / max(1, room - 1))] for i in range(room)] if len(pool) > room else pool
    chosen = {id(r): r for r in must + step}
    return sorted(chosen.values(), key=lambda r: str(r.get("pub") or ""))


def plan(groups: list[list[dict]], store: Store, now: datetime) -> list[list[dict]]:
    """새로 쓸 사건. 최근 것부터, 같은 날이면 원전 → 발전 → 타 산업 → 제도, 사망자 많은 순.

    넷 가운데 하나는 **설명이 아직 없는 가장 오래된 사건**에 준다. 최근 것만 앞세우면 한번 밀린 사건은 새 사건에
    계속 밀리다가 MAX_AGE_DAYS 를 넘겨 영영 안 쓰인다. 둘째 자리부터 두는 까닭: 요청 하나는 적어도 두 사건을
    담으므로(READ_LIMIT×2 ≤ ARTICLES_PER_CALL) 요청을 한 번밖에 못 하는 회차에도 하나는 처리된다.
    """
    import safety_web as web  # noqa: PLC0415
    cut = (now - timedelta(days=MAX_AGE_DAYS)).astimezone(KST).date().isoformat()
    last = lambda g: max(web.rounds_of.article_date(r) for r in g)  # noqa: E731
    todo = [g for g in groups if last(g) >= cut and needs(g, store.find(r["hash"] for r in g), now)]
    todo.sort(key=lambda g: (web.ZONE_ORDER.get(g[-1].get("zone"), 9), -max((r.get("deaths") or 0 for r in g), default=0), -len(g)))
    todo.sort(key=last, reverse=True)
    waiting = [g for g in reversed(todo) if (store.find(r["hash"] for r in g) or {}).get("status") != "ok"]
    out: list[list[dict]] = []
    placed: set[int] = set()
    recent, oldest = iter(todo), iter(waiting)
    while len(out) < len(todo):
        source = oldest if len(out) % 4 == 1 else recent
        group = next((g for g in source if id(g) not in placed), None)
        if group is None:  # 오래 기다린 사건이 더 없으면 최근 순서를 잇는다
            group = next(g for g in recent if id(g) not in placed)
        placed.add(id(group))
        out.append(group)
    return out


def untranslated(rows: list[dict], store: Store, fixes: dict, now: datetime) -> list[dict]:
    """**화면에 나오는** 근거 가운데 한글 제목이 없는 기사. 두 번 실패한 것은 더 묻지 않는다."""
    import safety_web as web  # noqa: PLC0415
    payload = web.build_payload(rows, now=now, fixes=fixes, digests=store)
    shown = {a["hash"] for i in payload["issues"] + payload["pending"]["issues"] for a in i["related_articles"] if a["untranslated"]}
    left = [r for r in rows if r["hash"] in shown and int(store.articles.get(r["hash"], {}).get("tries") or 0) < 2]
    return sorted(left, key=lambda r: str(r.get("pub") or ""), reverse=True)


def take_chunk(todo: list[list[dict]]) -> int:
    """한 번에 물을 사건 수."""
    total = 0
    for count, rows in enumerate(todo[:EVENTS_PER_CALL]):
        total += len(pick_articles(rows))
        if count and total > ARTICLES_PER_CALL:
            return count
    return min(len(todo), EVENTS_PER_CALL)


# ── 한 번 돌리기 ─────────────────────────────────────────────────────────────
def _default_call(system: str, user: str):
    import gemini_client  # noqa: PLC0415
    import llm_policy  # noqa: PLC0415
    profile = llm_policy.profile(lane.POLICY_TASK)
    return gemini_client.call_json(system, user, temperature=0.1, max_output_tokens=12000, retries=1, timeout=120.0,
                                   model=profile.model(), label="safety_digest", **profile.reasoning_kwargs())


def write_events(chunk: list[list[dict]], store: Store, *, now: datetime, body_fetcher: Callable, call: Callable,
                 spend: Callable[[], bool], stats: dict) -> list[dict]:
    import safety_web as web  # noqa: PLC0415
    from deliberation_web import _publisher  # noqa: PLC0415
    picks = [pick_articles(rows) for rows in chunk]
    target = lambda r: {"hash": r["hash"], "title": r.get("title", ""), "link": r.get("resolved_url") or r.get("url", "")}  # noqa: E731
    targets = [target(r) for p in picks for r in p]
    bodies, first = body_fetcher(targets, max_fetch=len(targets))
    # 두 건도 못 읽은 사건은 같은 사건의 다른 매체 기사를 한 번 더 두드려 본다.
    spare = [pick_articles(rows, skip=frozenset(r["hash"] for r in pick)) if sum(r["hash"] in bodies for r in pick) < 2 else []
             for rows, pick in zip(chunk, picks)]
    more = [target(r) for p in spare for r in p]
    if more:
        found, second = body_fetcher(more, max_fetch=len(more))
        bodies = {**bodies, **found}
        targets += more
        picks = [sorted(p + s, key=lambda r: str(r.get("pub") or "")) for p, s in zip(picks, spare)]
    for part in (first, second if more else {}):
        for reason, count in ((part or {}).get("reasons") or {}).items():
            stats["reasons"][reason] = stats["reasons"].get(reason, 0) + count
    extra = {t["hash"]: t for t in targets}
    stats["bodies"][0] += len(targets)
    stats["bodies"][1] += len(bodies)
    stamp, out, blocks, asked = now.isoformat(timespec="seconds"), [], [], []
    for rows, pick in zip(chunk, picks):
        old = store.find(r["hash"] for r in rows)
        base = {"kind": "digest", "v": VERSION, "at": stamp, "issue_id": web._issue_id(min(rows, key=lambda r: (str(r.get("collected_at") or ""), r["hash"]))),
                "seen": sorted(r["hash"] for r in _own(rows)), "state": _state_of(rows)}
        read = []
        for row in pick:
            if not bodies.get(row["hash"]):
                continue
            name = _publisher(row)
            if name in ("", "출처 미확인"):
                name = extra[row["hash"]].get("site_name") or row.get("domain") or "출처 미확인"
            read.append({"hash": row["hash"], "publisher": name, "date": web.rounds_of.article_date(row),
                         "title": lane.strip_html(row.get("title")), "body": bodies[row["hash"]][:BODY_CHARS]})
        read = read[:READ_LIMIT]
        base["read"] = [{k: a[k] for k in ("hash", "publisher", "date")} for a in read]
        if not read:
            stats["no_body"] += 1
            out.append({**base, "status": "no_body", "attempts": int((old or {}).get("attempts") or 0) + 1})
            continue
        texts = "\n\n".join(f"({n}) {a['publisher']} · {a['date']} 보도\n제목: {a['title']}\n본문: {a['body']}" for n, a in enumerate(read, 1))
        blocks.append(f"=== 사건 {len(blocks)} · {rows[-1].get('event_key') or read[0]['title'][:40]} ===\n{texts}")
        asked.append((base, read, old))
    if not blocks or not spend():
        return out
    try:
        payload = call(DIGEST_PROMPT, "\n\n".join(blocks))
    except Exception as exc:  # noqa: BLE001
        print(f"  ! [안전 설명] 요청 실패: {type(exc).__name__}: {str(exc)[:160]}")
        stats["failed"] += len(asked)
        stats["errors"] += 1
        return out
    stats["errors"] = 0
    items = _items(payload, len(asked))
    today = now.astimezone(KST).date().isoformat()
    for index, (base, read, old) in enumerate(asked):
        result = normalize(items[index], read, today=today) if index in items else None
        if result is None:
            stats["failed"] += 1
            print(f"  ! [안전 설명] 못 씀: {base['issue_id']} {'응답 없음' if index not in items else '뒷받침되는 문장 없음'}")
            if not old:
                out.append({**base, "status": "failed", "attempts": 1})
            elif old.get("status") != "ok":
                out.append({**base, "status": "failed", "attempts": int(old.get("attempts") or 0) + 1})
            continue
        for line in result.pop("articles"):
            source = read[line["n"] - 1]
            out.append({"kind": "article", "at": stamp, "hash": source["hash"], "title_kr": line["title_kr"], "line": line["line"]})
        dropped = result.pop("dropped")
        stats["dropped"] += len(dropped)
        for text in dropped:
            print(f"  · [안전 설명] 근거가 맞지 않아 뺀 문장({base['issue_id']}): {text[:140]}")
        stats["written"] += 1
        out.append({**base, "status": "ok", **result})
    for target in targets:  # 구글 뉴스 중계 주소 대신 기사 주소를 남긴다
        if target.get("resolved_url"):
            out.append({"kind": "article", "at": stamp, "hash": target["hash"], "url": target["resolved_url"]})
    return out


def write_titles(rows: list[dict], *, now: datetime, call: Callable, spend: Callable[[], bool], stats: dict) -> list[dict]:
    rows = rows[:TITLES_PER_CALL]
    if not rows or not spend():
        return []
    stamp = now.isoformat(timespec="seconds")
    try:
        payload = call(TITLE_PROMPT, "\n".join(f"[{i}] {lane.strip_html(r.get('title'))}" for i, r in enumerate(rows)))
    except Exception as exc:  # noqa: BLE001
        print(f"  ! [안전 설명] 제목 번역 실패: {type(exc).__name__}: {str(exc)[:160]}")
        return []
    items, out = _items(payload, len(rows)), []
    for index, row in enumerate(rows):
        title = clean((items.get(index) or {}).get("title_kr"), 100)
        good = korean(title) and grounded(title, number_set(row.get("title"), [row.get("pub", "")]))
        stats["titles"] += good
        out.append({"kind": "article", "at": stamp, "hash": row["hash"], **({"title_kr": title} if good else {"tries": 1})})
    return out


def run(*, max_requests: int, spend: Callable[[], bool] = lambda: True, body_fetcher: Callable | None = None,
        call: Callable | None = None, now: datetime | None = None, directory: Path | None = None,
        rows: list[dict] | None = None, pause: float = 0.0) -> dict:
    import safety_web as web  # noqa: PLC0415
    from deliberation_web import load_rows  # noqa: PLC0415
    if body_fetcher is None:
        import article_body  # noqa: PLC0415
        body_fetcher = article_body.fetch_bodies
    now, call = now or datetime.now(timezone.utc), call or _default_call
    fixes = web.admin_overrides.safety_corrections()
    rows = load_rows(web.ARCHIVE_DIR) if rows is None else rows
    groups = web.apply_edits(web.group_rows(rows, fixes), fixes)
    store = load(directory)
    todo, titles = plan(groups, store, now), untranslated(rows, store, fixes, now)
    stats = {"todo": len(todo), "titles_todo": len(titles), "requests": 0, "written": 0, "no_body": 0, "failed": 0,
             "dropped": 0, "titles": 0, "errors": 0, "reasons": {}, "bodies": [0, 0]}

    def take() -> bool:
        if stats["requests"] >= max_requests or not spend():
            return False
        if stats["requests"] and pause:
            time.sleep(pause)
        stats["requests"] += 1
        return True

    def save(records: list[dict]) -> None:
        append(records, directory, now=now)
        for record in records:
            store.add(record)

    # 새 제목이 많이 밀렸거나 쓸 사건이 없을 때 제목을 먼저 옮긴다. 읽은 기사의 제목은 설명 요청이 함께 옮긴다.
    if titles and (len(titles) >= TITLES_PER_CALL or not todo):
        save(write_titles(titles, now=now, call=call, spend=take, stats=stats))
    while todo and stats["requests"] < max_requests:
        before = stats["requests"], stats["no_body"]
        size = take_chunk(todo)
        chunk, todo = todo[:size], todo[size:]
        save(write_events(chunk, store, now=now, body_fetcher=body_fetcher, call=call, spend=take, stats=stats))
        if (stats["requests"], stats["no_body"]) == before or stats["errors"] >= 2:
            break  # 하루 상한에 닿았거나 Gemini 가 연달아 거절했다
    while stats["requests"] < max_requests and stats["errors"] < 2:
        left = untranslated(rows, store, fixes, now)
        if not left:
            break
        records = write_titles(left, now=now, call=call, spend=take, stats=stats)
        if not records:
            break
        save(records)
    stats["left"] = len(todo)
    return stats


def format_stats(stats: dict) -> str:
    return (f"[안전 설명] 쓸 사건 {stats['todo']} → 씀 {stats['written']} · 본문 없음 {stats['no_body']} · 실패 {stats['failed']}"
            f" · 남음 {stats['left']} · 뺀 문장 {stats['dropped']} · 본문 {stats['bodies'][1]}/{stats['bodies'][0]}"
            f" · 옮긴 제목 {stats['titles']}(대기 {stats['titles_todo']}) · Gemini 요청 {stats['requests']} · 본문 결과 {stats['reasons']}")


def run_in_crawl(*, body_fetcher: Callable, now: datetime | None = None) -> dict | None:
    """크롤 끝에 몇 건씩. 판정과 같은 하루 상한을 나눠 쓰고, 판정 몫(RESERVE)은 남긴다."""
    import safety_pipeline as pipeline  # noqa: PLC0415
    now = now or datetime.now(timezone.utc)
    if pipeline.held(now):
        print("[안전 설명] 아침 브리핑 시간대라 쉼")
        return None
    state, day = pipeline.load_state(), pipeline.quota_day(now)

    def spend() -> bool:
        used = int(state["requests"].get(day, 0))
        if used >= pipeline.DAILY_REQUESTS - RESERVE:
            return False
        state["requests"][day] = used + 1
        return True

    try:
        return run(max_requests=PER_RUN, spend=spend, body_fetcher=body_fetcher, now=now)
    finally:
        pipeline.save_state(state, now=now)


def main() -> None:
    parser = argparse.ArgumentParser(description="안전 탭 사건 설명을 한꺼번에 채운다(수동).")
    parser.add_argument("--max-requests", type=int, default=10)
    parser.add_argument("--pause", type=float, default=6.0)
    args = parser.parse_args()
    print(format_stats(run(max_requests=args.max_requests, pause=args.pause)))


if __name__ == "__main__":
    main()
