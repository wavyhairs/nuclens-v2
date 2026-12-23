"""산업·원자력안전 레인 — 범위 판정(프리필터 + LLM) 한 곳.

설계: docs/2026-12-23-safety-tab-plan.md

기사마다 두 축을 **따로** 정한다.
  · 구역(zone)  어디서 났나 — nuclear 원전·한수원 / power 발전·에너지 / industry 타 산업 / policy 제도·트렌드
  · 분야(field) 무슨 안전인가 — industrial 산업안전 / nuclear 원자력안전 / both 둘 다
원전에서 난 추락사는 zone=nuclear, field=industrial 이다. 장소가 아니라 사고 내용이 분야를 정한다.

확신이 없을 때의 규칙이 구역마다 다르다: 원전은 「검토」로 싣고(놓치지 않는 것이 먼저), 나머지는 뺀다
(넘치지 않는 것이 먼저). 이 규칙은 프롬프트가 아니라 normalize_judgment 가 결정적으로 적용한다.

가드레일
  · 기사에 없는 사실은 비워 둔다. 화면이 「확인 안 됨」으로 보인다.
  · 피해자 이름은 저장 전에 가린다(mask_names) — 저장소가 공개다.
  · 이 모듈은 네트워크를 모른다. LLM 호출은 judge(call=) 로 주입할 수 있다.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Iterable

from deliberation_lane import strip_html

PROMPT_VERSION = "safety-v2"
POLICY_TASK = "safety_judge"

ZONES = ("nuclear", "power", "industry", "policy")
FIELDS = ("industrial", "nuclear", "both")
REGIONS = ("domestic", "overseas")
ACCIDENT_TYPES = ("fall", "caught", "crushed", "suffocation", "electrocution", "fire_explosion", "collapse",
                  "struck", "chemical", "vehicle", "radiation", "thermal", "diving", "plant_trip", "leak",
                  "violation", "other", "none")
CAUSE_STATUS = ("investigating", "reported", "confirmed", "unknown")
PHASES = ("occurrence", "investigation", "enforcement", "trial", "prevention", "none")
ARTICLE_TYPES = ("report", "analysis", "editorial", "interview", "press_release", "official")
CONFIDENCE = ("high", "low")
EXCLUDE_REASONS = ("none", "drill_event", "promotion", "traffic_daily", "minor_overseas", "minor_industry",
                   "old_accident", "war", "licensing_only", "medical_weapon", "business", "roundup",
                   "not_safety", "uncertain")

LABELS_KR = {
    "nuclear": "원전·한수원", "power": "발전·에너지", "industry": "타 산업", "policy": "제도·트렌드",
    "field_industrial": "산업안전", "field_nuclear": "원자력안전", "field_both": "산업안전·원자력안전",
    "domestic": "국내", "overseas": "해외",
    "fall": "추락", "caught": "끼임", "crushed": "깔림·매몰", "suffocation": "질식·산소결핍",
    "electrocution": "감전", "fire_explosion": "화재·폭발", "collapse": "붕괴·전도", "struck": "낙하·맞음",
    "chemical": "화학물질", "vehicle": "지게차·차량", "radiation": "방사선 피폭", "thermal": "온열·한랭",
    "diving": "잠수", "plant_trip": "정지·출력감소", "leak": "누설·누출", "violation": "규정 위반",
    "other": "기타", "none": "해당 없음",
    "investigating": "조사 중", "reported": "보도상 추정", "confirmed": "확정", "unknown": "확인 안 됨",
    "occurrence": "발생", "investigation": "조사", "enforcement": "감독·처분", "trial": "기소·판결",
    "prevention": "재발방지",
    "report": "보도", "analysis": "해설", "editorial": "사설·칼럼", "interview": "인터뷰",
    "press_release": "보도자료", "official": "공식 자료", "high": "확신", "low": "검토",
}

# ── 1. 프리필터 ──────────────────────────────────────────────────────────────
# LLM 호출을 아끼는 거름망이다. 「안전 사건 낱말 ∧ 현장·원전 낱말」 또는 「제도 낱말」이면 통과한다.
_HOMONYM = re.compile(r"기원전|원전\s*\(\s*原典\s*\)|原典|안전자산|안전벨트를? 매"
    # 정보·기술 유출은 누출 사고가 아니다(첫 회차에 한수원 개인정보 유출 8건이 원자력안전으로 들어왔다).
    r"|(?:개인\s?정보|정보|자료|기술|기밀|영업비밀|데이터)(?:[가-힣\s\d만천여명건]{0,14})유출")
_NUCLEAR = re.compile(
    r"원전|원자력|원자로|한수원|한빛|한울|신한울|월성|새울|고리\s?\d|신고리|양수발전|수력발전소|원안위|방사선|방사능|피폭"
    r"|nuclear|reactor|\bNRC\b|\bONR\b|\bIAEA\b|\bCNSC\b|radioactiv|radiation|Sellafield|Hinkley"
    r"|原発|原子力|原子炉|被ばく|nucléaire|\bASNR?\b|\bEPR\b|Almaraz|Ringhals|Heysham|Flamanville|Zapori|Kashiwazaki|Rooppur|柏崎刈羽|女川|浜岡|美浜"
    r"|泊|東海第二|福島第", re.I)
# 원전 기사에만 쓰는 넓은 사건 낱말 — 작은 사고도 놓치지 않으려는 것.
_NUCLEAR_EVENT = re.compile(
    r"출력|정비 (?:착수|마치)|안전성|안전관리|산업안전|원안위|선량|승인|지진|경보|이상\s?(?:없|징후)"
    r"|restart|regulator|inspection|notice|loses|knock|blackout|safety|alert|flaw|delay|retenti|alerte|coupure|bombardement"
    r"|再開|再稼働|審査|改ざん|規制委|防止策", re.I)
_SITE = re.compile(
    r"작업자|근로자|노동자|하청|협력업체|현장|공장|산단|공사|제철|조선소|발전소|발전본부|변전소|송전|태양광|풍력|ESS|정유"
    r"|화학|창고|물류|광산|탄광|크레인|지게차|비계|밀폐공간|맨홀|선박|건설|업체|사업장|작업\s?중|잠수|용접|배관"
    r"|worker|plant|factory|refinery|\bmine|warehouse|construction|site|contractor|mill\b|silo|作業員|工場|現場"
    r"|ouvrier|salarié|usine|chantier", re.I)
_EVENT = re.compile(
    r"사망|숨[져졌진지]|숨지|사상|참사|참변|의식불명|사고|부상|중상|심정지|추락|떨어져|끼[임여이]|깔[려림]|매몰|감전|질식|중독|화상|폭발|화재|\b불\b|붕괴|전도"
    r"|피폭|누설|누출|유출|정지|고장|과징금|과태료|적발|위반|작업중지|조사|재가동|임계|사건|산재|압수수색|송치|기소|선고|징역|집행유예"
    r"|killed|dead|\bdies?\b|died|deaths?\b|injur|explosi|gas leak|toxic|trapped|blast|collapse|fire\b|leak|spill|scram|\btrip|shut\s?down|shutdown"
    r"|violation|enforcement|fined|contaminat|incident|accident|outage|offline"
    r"|死亡|死傷|事故|停止|火災|漏|トラブル|違反|incendie|fuite|arrêt|blessé|accident|incident|contamin", re.I)
_POLICY = re.compile(
    r"중대재해|산업안전보건|산업재해|산재\s?(사망|예방|보험)|안전보건공단|위험성\s?평가|작업중지권|위험의 외주화|특별감독|안전보건 공시"
    r"|건설안전특별법|노동안전|안전보건|중처법|산재|안전관리 (?:평가|수준|실태|강화)|재해원인조사|타워크레인 설치|아리셀|안전책임자|붕괴사고에|스마트\s?안전|\bOSHA\b|Health and Safety Executive|workplace safety", re.I)
_LISTING = re.compile(
    r"^\s*\[?(인사|부고|포토|사진|오늘의?|주요\s?일정|모집|채용)\]?[\s\]]|사건·사고\]|주요\s?일정|^\[?신문\s?브리핑|주요 신문 사설|\[인사\]|\[부고\]")
_PROMO = re.compile(
    r"업무협약|\bMOU\b|표창|수상|우수기관|캠페인|봉사|기부|성금|후원|나눔|주가|관련주|특징주|\bETF\b|공모전|장학|수료식|인증 획득"
    r"|교육 실시|결의대회|선포식|stock|shares|market size|dividend", re.I)
_HARM = re.compile(r"사망|숨[져졌진지]|부상|추락|끼[임여]|깔려|감전|질식|폭발|붕괴|피폭|누출|killed|dead|died|injur|explosion", re.I)


def article_text(article: dict) -> str:
    parts = [article.get("title_kr"), article.get("title"), article.get("summary"),
             article.get("detail"), article.get("description")]
    return _HOMONYM.sub(" ", " ".join(strip_html(p) for p in parts if p))


def is_listing_title(title: object) -> bool:
    return bool(_LISTING.search(strip_html(title)))


def prefilter(article: dict) -> dict:
    title = _HOMONYM.sub(" ", strip_html(article.get("title")))
    title_kr = _HOMONYM.sub(" ", strip_html(article.get("title_kr")))
    head = f"{title} {title_kr}"
    text = article_text(article)
    if is_listing_title(title) or (_PROMO.search(head) and not _HARM.search(head)):
        return {"passed": False, "nuclear": False, "rank": 9}
    nuclear = bool(_NUCLEAR.search(text))
    # 사건 낱말은 **제목**에 있어야 한다 — 본문 한 줄까지 보면 회사 소개·일정 기사가 쏟아진다.
    event = bool(_EVENT.search(head)) or (nuclear and bool(_NUCLEAR_EVENT.search(head)))
    policy = bool(_POLICY.search(head))
    passed = policy or (event and (nuclear or bool(_SITE.search(text))))
    harm = bool(_HARM.search(head))
    # 회차 상한에 걸릴 때의 판정 순서: 원전 → 인명·사고 → 제도.
    rank = 0 if nuclear and event else 1 if harm else 2 if event else 3
    return {"passed": passed, "nuclear": nuclear, "rank": rank}


# ── 2. 개인 이름 가리기 ──────────────────────────────────────────────────────
_SURNAME = "김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류나진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국"
_NAME = rf"[{_SURNAME}][가-힣]{{2}}"
_AFTER_GO = re.compile(rf"(?<![가-힣])(고\s|故\s?)([{_SURNAME}])[가-힣]{{2}}(?=\s|님|씨|군|양|의|을|를|이|은|는|,|’|'|\"|”|$)")
_BEFORE_SSI = re.compile(rf"(?<![가-힣])([{_SURNAME}])[가-힣]{{2}}(\s?씨)(?![가-힣]{{2}})")
_AGE_NAME = re.compile(rf"(?<![가-힣])([{_SURNAME}])[가-힣]{{2}}(\s?\(\d{{2}}(?:세)?[,)·])")


def mask_names(text: object) -> str:
    """「고 홍길동」·「홍길동 씨」·「홍길동(45)」 → 성만 남긴다. 직함 붙은 공인(대표·장관)은 두지 않는다."""
    out = str(text or "")
    out = _AFTER_GO.sub(r"\1\2○○", out)
    out = _BEFORE_SSI.sub(r"\1○○\2", out)
    return _AGE_NAME.sub(r"\1○○\2", out)


# ── 3. 판정 ──────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """당신은 한국 원전 운영사 산업안전 담당자를 위한 안전 기사 분류기입니다. 기사마다 범위 여부와 분류를 JSON 으로 냅니다.

[구역 zone — 어디서 났나]
  nuclear   원자력발전소·원자력시설·연구로의 운영·정비·건설·해체, 한수원 수력·양수. 국내외 모두 **작은 사고도 포함**:
            산업재해, 피폭, 고장정지·출력감소, 화재, 누설, 규제기관의 위반 적발·처분·조사, 정비 뒤 재가동·임계 승인
  power     화력발전, 송변전, 태양광·풍력·ESS, 가스·정유.
            국내: 인명피해나 설비사고와 그 조사·대책. 해외: 발전소는 사망 1명 이상, 그 밖은 사망 3명 이상 또는 사상자 10명 이상
  industry  건설·제철·조선·화학·제조·물류·폐기물·광업 등 다른 산업의 **작업 중** 중대 사고
            국내: 사망·중태, 2명 이상 부상, 대형 화재·폭발·붕괴와 그 수사. 해외: 사망 3명 이상 또는 사상자 10명 이상
  policy    산업안전·원자력안전의 법령·감독·판결·통계·기술. 특정 사고의 판결·과태료·감독 결과도 여기에 둔다.
            국내: 원전 운영사에 영향을 줄 만한 것. 해외: 주요국의 제도 변화

[분야 field — 무슨 안전인가. 장소가 아니라 내용으로 정한다]
  industrial 작업자가 일하다 다치거나 숨진 사고, 그 예방·제도 (원전에서 난 추락·끼임도 industrial)
  nuclear    원자로·방사선·방사성물질·원자력 규제
  both       작업자 방사선 피폭처럼 양쪽에 걸친 것

[제외 — in_scope=false 와 exclude_reason]
  drill_event 훈련·점검·행사·교육 / promotion 캠페인·협약·표창·홍보·제품 소개 / traffic_daily 일반 교통사고·생활 사고·주택 화재
  minor_overseas 해외 기준에 못 미친 사고 / minor_industry 국내 기준에 못 미친 사고
  old_accident 몇 년 전 사고를 새 소식 없이 다시 다룬 글(회고·백과사전·추모일 해설)
  war 전쟁·공습·테러(원전의 전원 상실·피격처럼 원전 안전에 직접 영향이면 nuclear 로 포함)
  licensing_only 계속운전·건설 인허가의 일정·전망·찬반, 해체 일정 / medical_weapon 병원·의료 방사선, 핵무기
  business 주가·수주·실적·경영·인사 / roundup 여러 사건을 나열한 기사
  not_safety 안전과 무관. 개인정보·기술 유출과 해킹(원전 제어 설비에 영향이 없으면), 새 원자로의 최초 임계 같은 개발 성과, 암살·범죄, 규제기관의 기금·조직 운영
  uncertain 판단할 근거가 부족함
  군사 핵시설은 작업자 사망사고면 industry 로 포함한다.
  지게차·화물차는 작업 중 사고만 포함한다.

[포함 기사에 채우는 값 — 기사에 적힌 것만. 없으면 빈 문자열이나 null. 추측 금지]
  region domestic|overseas, country 나라 이름(한국어)
  accident_type fall 추락|caught 끼임|crushed 깔림·매몰|suffocation 질식·가스중독|electrocution 감전|fire_explosion 화재·폭발|
    collapse 붕괴·전도|struck 떨어진 물건에 맞음|chemical 화학물질 누출|vehicle 지게차·차량|radiation 방사선 피폭·오염|
    thermal 온열·한랭질환|diving 잠수|plant_trip 원자로 정지·출력감소|leak 누설·누출|violation 규정 위반·처분|other|none(제도 기사)
  work_type 하던 작업(20자 이내), place 시·군·구나 시설 이름, operator 원청·운영사, contractor 협력업체·하청
  deaths, injuries 이 사건의 누적 사망·부상자 수(정수 또는 null)
  cause 원인 한 구절(40자 이내), cause_status investigating 조사 중|reported 보도상 추정|confirmed 조사·판결로 확정|unknown
  phase occurrence 발생|investigation 조사·수사|enforcement 감독·과태료·작업중지|trial 기소·판결|prevention 재발방지·개선|none
  event_date 사고가 난 날 YYYY-MM-DD(기사에 없으면 빈 문자열)
  event_key 사건 이름 25자 이내, `장소 + 사업장 + 사고`(예: "평택 위험물 창고 붕괴"). 다른 매체 기사와 같은 이름이 되게 쓴다.
            아래 [최근 사건]에 같은 사건이 있으면 그 이름을 **그대로** 쓴다. 장소나 회사가 다르면 같은 사건이 아니다.
  article_type report|analysis|editorial|interview|press_release|official
  confidence high|low
  title_kr 외국어 기사만: 한국어 제목 25~60자. 국내 기사는 빈 문자열
  summary 무슨 일이 있었는지 한 문장(90자 이내)
  check_point 같은 작업을 하는 현장의 일반적인 점검 사항 한 문장(60자 이내). 특정 회사의 책임을 평가하지 않는다. 제도 기사는 빈 문자열
  사람 이름은 어떤 칸에도 쓰지 않는다.

[출력] JSON 하나. 다른 텍스트 금지. 모든 idx 가 한 번씩 나와야 한다.
{"items":[{"idx":0,"in_scope":true,"zone":"industry","field":"industrial","region":"domestic","country":"한국",
"accident_type":"collapse","work_type":"","place":"","operator":"","contractor":"","deaths":2,"injuries":null,"cause":"",
"cause_status":"investigating","phase":"occurrence","event_date":"","event_key":"","article_type":"report","confidence":"high",
"title_kr":"","summary":"","check_point":""}]}
제외 기사는 {"idx":1,"in_scope":false,"exclude_reason":"...","zone":"..."} 만 쓴다."""


def _clip(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def request_lines(article: dict, idx: int) -> str:
    title = strip_html(article.get("title"))
    lines = [f"[{idx}] {_clip(title, 240)}"]
    if article.get("title_kr") and article.get("title_kr") != title:
        lines.append(f"정리 제목: {_clip(article.get('title_kr'), 160)}")
    if article.get("summary"):
        lines.append(f"요약: {_clip(article.get('summary'), 300)}")
    excerpt = article.get("body_excerpt") or article.get("detail") or strip_html(article.get("description"))
    if excerpt and _clip(excerpt, 60) != _clip(title, 60):
        lines.append(f"본문 발췌: {_clip(excerpt, 800)}")
    day = str(article.get("pub") or "")[:10]
    lines.append(f"출처: {_clip(article.get('publisher') or article.get('domain'), 60)} · 보도일 {day}")
    return "\n".join(lines)


def build_request(articles: list[dict], known_keys: Iterable[str] = ()) -> tuple[str, str]:
    keys = [k for k in dict.fromkeys(str(k).strip() for k in known_keys) if k][:40]
    head = "[최근 사건]\n" + "\n".join(f"- {k}" for k in keys) + "\n\n" if keys else ""
    return SYSTEM_PROMPT, head + "\n\n".join(request_lines(a, i) for i, a in enumerate(articles))


def _enum(value: object, allowed: tuple[str, ...], default: str = "") -> str:
    text = str(value or "").strip()
    return text if text in allowed else default


def _count(value: object) -> int | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number < 100000 else None


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BLANK = {"없음", "미상", "알 수 없음", "확인 안 됨", "불명", "unknown", "null", "none", "n/a"}


def _fact(value: object, limit: int) -> str:
    text = mask_names(_clip(value, limit))
    return "" if text.lower() in _BLANK else text


def normalize_judgment(item: dict) -> dict:
    """모델 응답 한 건 → 통제 값만 남긴 판정. 확신이 없으면 원전은 「검토」로 싣고 나머지는 뺀다."""
    zone = _enum(item.get("zone"), ZONES)
    reason = _enum(item.get("exclude_reason"), EXCLUDE_REASONS)
    said_in = item.get("in_scope") in (True, "true")
    low = item.get("confidence") == "low"
    if not said_in and not (zone == "nuclear" and reason in ("", "none", "uncertain")):
        return {"in_scope": False, "exclude_reason": reason if reason not in ("", "none") else "uncertain"}
    if not zone or (zone != "nuclear" and (low or reason not in ("", "none"))):
        return {"in_scope": False, "exclude_reason": reason if reason not in ("", "none") else "uncertain"}
    conflicted = not said_in or reason not in ("", "none")
    event_date = str(item.get("event_date") or "").strip()
    accident = _enum(item.get("accident_type"), ACCIDENT_TYPES, "none" if zone == "policy" else "other")
    field = _enum(item.get("field"), FIELDS, "nuclear" if zone == "nuclear" else "industrial")
    cause = _fact(item.get("cause"), 60)
    return {
        "in_scope": True, "exclude_reason": "none", "zone": zone, "field": field,
        "region": _enum(item.get("region"), REGIONS, "domestic"),
        "country": _clip(item.get("country"), 20),
        "accident_type": accident,
        "work_type": _fact(item.get("work_type"), 30),
        "place": _fact(item.get("place"), 40),
        "operator": _fact(item.get("operator"), 40),
        "contractor": _fact(item.get("contractor"), 40),
        "deaths": _count(item.get("deaths")),
        "injuries": _count(item.get("injuries")),
        "cause": cause,
        "cause_status": _enum(item.get("cause_status"), CAUSE_STATUS, "unknown"),
        "phase": _enum(item.get("phase"), PHASES, "none" if zone == "policy" else "occurrence"),
        "event_date": event_date if _DATE.match(event_date) else "",
        "event_key": _fact(item.get("event_key"), 40),
        "article_type": _enum(item.get("article_type"), ARTICLE_TYPES, "report"),
        "confidence": "low" if low or conflicted else "high",
        "title_kr": _fact(item.get("title_kr"), 90),
        "summary": _fact(item.get("summary"), 180),
        "check_point": _fact(item.get("check_point"), 120),
    }


def parse_response(payload: object, count: int) -> list[dict | None]:
    """모델 응답 → 기사 순서대로의 판정. 약속한 모양은 {"items": [...]} 이지만 배열만 오거나
    번호가 "[3]" 꼴로 와도 읽는다. 번호가 없는 항목은 버린다 — 순서로 짐작하면 남의 판정이 붙는다."""
    out: list[dict | None] = [None] * count
    items = payload.get("items") if isinstance(payload, dict) else payload
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        digits = re.fullmatch(r"\[?(\d+)\]?", str(item.get("idx", "")).strip())
        if not digits:
            continue
        idx = int(digits.group(1))
        if 0 <= idx < count and out[idx] is None:
            out[idx] = normalize_judgment(item)
    return out


BATCH_SIZE = 10


def judge(articles: list[dict], *, keys_for: Callable[[list[dict]], list[str]] | None = None,
          call: Callable | None = None, batch_size: int = BATCH_SIZE,
          on_call: Callable[[], bool] | None = None) -> list[dict | None]:
    """판정. 실패한 배치는 None — 실패를 '제외'로 바꾸면 그 기사는 다시 묻지 않게 된다.

    ``on_call`` 은 배치마다 부르기 직전에 불린다. False 면(하루 한도 도달) 나머지는 None 으로 남긴다.
    """
    if call is None:
        import gemini_client  # noqa: PLC0415
        import llm_policy  # noqa: PLC0415
        profile = llm_policy.profile(POLICY_TASK)

        def call(system: str, user: str):  # type: ignore[misc]
            # retries=1: 무료 일일 한도는 재시도도 센다. 실패한 배치는 다음 회차가 다시 묻는다.
            return gemini_client.call_json(
                system, user, temperature=0.1, max_output_tokens=8192, retries=1,
                model=profile.model(), label=POLICY_TASK, **profile.reasoning_kwargs())

    fresh: list[str] = []
    results: list[dict | None] = []
    for start in range(0, len(articles), batch_size):
        chunk = articles[start:start + batch_size]
        if on_call is not None and not on_call():
            results.extend([None] * len(chunk))
            continue
        keys = fresh[:15] + (keys_for(chunk) if keys_for else [])
        system, user = build_request(chunk, keys)
        try:
            payload = call(system, user)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! safety judge chunk {start // batch_size + 1} failed: {type(exc).__name__}: {str(exc)[:120]}")
            results.extend([None] * len(chunk))
            continue
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        parsed = parse_response(payload, len(chunk))
        if not all(parsed):
            print(f"  ! safety judge chunk {start // batch_size + 1}: {sum(v is None for v in parsed)}/{len(chunk)}건을 못 읽음"
                  f" — {type(payload).__name__} {json.dumps(payload, ensure_ascii=False)[:300]}")
        for verdict in parsed:
            if verdict and verdict.get("event_key") and verdict["event_key"] not in fresh:
                fresh.insert(0, verdict["event_key"])
        results.extend(parsed)
    return results


def event_key_norm(key: object) -> str:
    return re.sub(r"[\s\W_]+", "", str(key or "")).lower()
