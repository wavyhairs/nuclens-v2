import difflib
import html
import json
import os
import re
import secrets
import stat
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse, quote_plus, urljoin

# batch 큐레이션용 REST 클라이언트 (429 백오프 재시도 내장 — SDK 무재시도 문제 회피)
import gemini_client
import llm_policy
from gemini_client import (
    GeminiError,
    GeminiTruncated,
    call_json as gemini_call_json,
    is_available as gemini_rest_available,
)
from ranking import prior_coverage_count, sanitize_features
import article_body
import article_quality_gate
import entity_match
import integrity_hold
import integrity_shadow
import news_archive
import summary_verify
# 반복 알림 억제 규칙을 여기서 다시 쓰지 않는다 — 규칙이 두 곳에 있으면 어긋난다.
import operational_monitoring
import topic_gate
from curation_normalization import (
    COUNTRY_ALIASES,
    COUNTRY_SCOPE_CODES,
    ISO_ALPHA2_COUNTRIES,
    VALID_ARTICLE_TYPES,
    VALID_COUNTRIES,
    VALID_SCOPES,
    VALID_TOPICS,
    norm_article_type,
    norm_countries,
    norm_scope,
    norm_topics,
)
from data_quality import (
    clean_text,
    curation_errors,
    first_complete_sentence,
    sanitize_detail,
    implication_is_hollow,
    invalid_url_reason,
    legacy_url_hash,
    normalize_event_date_fields,
    normalize_url,
    source_profile,
    split_title_publisher,
    strip_emails,
    title_key,
    url_hash as canonical_url_hash,
)
import embedding_pipeline
from embedding_pipeline import (
    DEFAULT_CACHE_FILE as EMBEDDINGS_CACHE_FILE,
    get_or_compute_embedding as pipeline_get_or_compute_embedding,
    load_cache as load_embedding_store,
    save_cache as save_embedding_store,
)
from embedding_quota import EmbeddingCallsSuspended, EmbeddingQuotaError
import event_stage
import admin_overrides
from story_cluster import attach_raw_source, consolidate_story_metadata, raw_sources_of

# 비밀값은 '환경변수 먼저, 없으면 .env' 로 찾는다. 이 규칙의 단일 구현이
# gemini_client._resolve 이고 audio_brief 도 텔레그램 토큰을 거기서 가져온다.
#
# 2026-08-15: 여기만 os.environ[...] 이라 .env 를 아예 안 봤다. README 가 안내하는
# 로컬 설정을 그대로 해도 crawl 만 `KeyError: 'NAVER_CLIENT_ID'` 로 죽었고,
# 트레이스백에는 무엇을 어디에 넣으라는 말이 없었다.
def _required_secret(key: str) -> str:
    value = gemini_client._resolve(key)
    if not value:
        sys.exit(f"ERROR: {key} 누락.\n"
                 "  - 로컬: .env 파일에 설정\n"
                 "  - GitHub Actions: Repository Secrets에 등록")
    return value


# 텔레그램 토큰은 여기서 요구하지 않는다. crawl 은 수집·큐레이션만 하고 아무것도
# 발송하지 않는다 — 유일한 사용처였던 send_telegram() 은 호출자가 없는 죽은 함수라
# 2026-08-15 에 지웠다(발송은 daily_brief→telegram_send, 오디오는
# audio_brief.send_telegram_audio 가 각자 맡는다). 필수로 두면 수집만 돌려보려는
# 사람이 쓰지도 않을 키 두 개를 채워야 했다.


# 네이버 자격증명은 **쓸 때** 확인한다.
#
# 모듈 최상위에서 _required_secret 을 부르면 임포트만으로 sys.exit 한다. 그러면
# 이 모듈을 들여오는 쪽이 전부 인질이 된다 — 실제 사고(2026-08-16): web/build_data
# 가 운영 콘솔에 실을 **수집원 목록 하나**를 읽으려고 import news_bot 을 했다가
# 배포 워크플로가 통째로 죽었다. SystemExit 은 Exception 이 아니라 try/except 도
# 안 잡힌다. 같은 이유로 테스트·도구 5곳이 쓰지도 않을 키를 가짜로 채워 넣고 있었다.
#
# 실패는 여전히 시끄럽다 — 안내 문구가 그대로 살아 있고, 나가는 자리만 '임포트
# 시점'에서 '첫 호출'로 옮겼다. 키가 정말 필요한 순간에 죽는 쪽이 더 정확하다.
def _naver_auth() -> tuple[str, str]:
    return _required_secret("NAVER_CLIENT_ID"), _required_secret("NAVER_CLIENT_SECRET")


GEMINI_API_KEY = gemini_client._resolve("GEMINI_API_KEY", "") or ""

KST = timezone(timedelta(hours=9))
# 정상 회차는 6시간 그대로다. 독립 watchdog이 여러 schedule 누락 뒤 복구할 때만
# workflow input으로 창을 넓힌다. 상한은 24시간, Gemini 큐레이션은 기존
# MAX_CURATION_PER_RUN 상한을 그대로 받아 한 회차 사용량이 폭증하지 않는다.
try:
    LOOKBACK_HOURS = max(6, min(24, int(os.environ.get("CRAWL_LOOKBACK_HOURS", "6"))))
except ValueError:
    LOOKBACK_HOURS = 6
# 공식기관 게시판 전용 수집 창. 날짜만 있는 출처라 24시간 창으로는 당일 게시물만
# 잡힌다(OFFICIAL_DIRECT_SOURCES 주석 참조). article_seen 이 중복을 막으므로 창을
# 넓혀도 첫 실행 이후 하루 유입은 0~3건이다.
OFFICIAL_LOOKBACK_DAYS = 7
DEDUP_RETENTION_DAYS = 14
STATE_FILE = Path("sent.json")
KEYWORDS_FILE = Path("keywords.json")
REPORTS_KB_FILE = Path("reports_kb.json")
SEMANTIC_DEDUP_THRESHOLD = 0.85
CURATED_CACHE_FILE = Path("curated.json")
DIGEST_QUEUE_FILE = Path("digest_queue.json")
# 브리핑 발송 기록과 같은 파일을 쓴다. 크롤 단계의 큐레이션 유실도 결국 '그날 무엇이
# 브리핑에 못 올라갔나'의 일부라 같은 타임라인에 있어야 대조가 된다.
DELIVERY_LOG_FILE = Path("delivery_log.jsonl")


def write_github_output(name: str, value: object) -> None:
    """Expose crawl facts without making local execution depend on Actions."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(f"{name}={value}\n")

# 네이버 검색 API 는 2026-06-25 NAVER API HUB(네이버 클라우드 플랫폼)로 옮겨졌다.
# 구 주소 openapi.naver.com/v1/search/news.json 은 같은 자격증명에 401
# (`errorCode 024 / NID AUTH Result Invalid`)을 준다 — 키가 죽은 것이 아니라
# 창구가 닫힌 것이다. 응답 스키마는 그대로라(total·items·description·link·
# originallink·pubDate·title) 파싱은 손대지 않는다.
NAVER_URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"

# 매체 점수는 sources.json 의 등급에서 파생한다(source_score). 예전에는 여기
# 37개 도메인짜리 점수표가 따로 있었고, 랭킹이 보는 sources.json 과 서로 다른
# 얘기를 했다 — 조선·중앙·동아가 점수표에선 9점인데 등급표엔 없어서 랭킹에선
# '모르는 매체'였다(2026-10-03 재점검). 표는 하나여야 한다.
DEFAULT_SCORE = 4
MIN_SCORE = 4


def normalize_publication_timestamp(value, *, now: datetime | None = None) -> str:
    """수집원 발행 시각을 큐에 넣을 UTC ISO 문자열로 정규화한다.

    RSS·검색 API는 datetime, ISO 8601, RFC 2822를 섞어 줄 수 있다. 파싱할 수
    없거나 미래인 값은 빈 문자열로 돌려 랭킹이 ``queued_at``을 쓰게 한다.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    parsed: datetime | None = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = parsedate_to_datetime(raw)
            except (TypeError, ValueError, OverflowError):
                return ""
    else:
        return ""

    try:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        else:
            parsed = parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return ""
    if parsed > now:
        return ""
    return parsed.isoformat()

# 공식 원문을 제공하는 정부·규제기관·국제기구·사업자.
# 전문언론(WNN·NucNet·ANS)은 신뢰도는 높아도 원발표처가 아니므로 포함하지 않는다.
TIER1_DOMAINS = {
    "nssc.go.kr", "motie.go.kr", "motir.go.kr", "msit.go.kr", "korea.kr",
    "khnp.co.kr", "kaeri.re.kr", "kins.re.kr", "korad.or.kr",
    "iaea.org", "world-nuclear.org", "oecd-nea.org", "nrc.gov",
    "energy.gov", "iea.org", "nei.org",
}

# 기관 site: 검색도 Google News '관련도순' 문제 동일 (2026-07-10 게토차:
# 검색 RSS 쓸 땐 반드시 when: 연산자). 보도자료는 인덱싱이 늦을 수 있어 2d 버퍼.
RSS_SOURCES = [
    {"url": "https://www.iaea.org/feeds/topnews", "name": "IAEA Top News",
     "domain_label": "iaea.org", "source_kind": "official"},
    {"url": "http://www.world-nuclear-news.org/rss", "name": "WNN",
     "domain_label": "world-nuclear-news.org"},
    {"url": "https://www.ans.org/news/feed/", "name": "ANS Nuclear Newswire",
     "domain_label": "ans.org"},
]

# 국내 공식기관은 Google News 인덱스를 거치지 않는다. 카드가 먼저 고정된 뒤 이
# 원문들이 같은 이슈의 근거로 붙어야 verification_state 가 실제 공식 확인을 센다.
# 기관 게시판 개편은 fixture 파서 테스트가 잡고, 한 기관 실패는 나머지를 막지 않는다.
OFFICIAL_DIRECT_SOURCES = [
    {"kind": "khnp_html", "url": "https://www.khnp.co.kr/main/selectBbsNttList.do?bbsNo=71&key=2289",
     "name": "한수원 보도자료", "publisher": "한국수력원자력", "domain_label": "khnp.co.kr"},
    {"kind": "nssc_json", "url": "https://www.nssc.go.kr/ajaxf/FR_BBS_SVC/BBSViewList.do",
     "name": "원안위 보도자료", "publisher": "원자력안전위원회", "domain_label": "nssc.go.kr"},
    {"kind": "motir_rss_post", "url": "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/rss",
     "name": "산업부 보도자료", "publisher": "산업통상부", "domain_label": "motir.go.kr"},
    {"kind": "kaeri_html", "url": "https://www.kaeri.re.kr/board?menuId=MENU00326",
     "name": "원자력연구원 보도자료", "publisher": "한국원자력연구원", "domain_label": "kaeri.re.kr"},
    {"kind": "snu_niftep_html", "url": "https://niftep.snu.ac.kr/kr/sub/notice/lab.asp",
     "name": "서울대 원자력미래기술정책연구소", "publisher": "서울대 원자력미래기술정책연구소",
     "domain_label": "niftep.snu.ac.kr", "monitoring_profile": "low_frequency"},
    {"kind": "kaif_html", "url": "https://www.kaif.or.kr/ko/?c=main",
     "name": "한국원자력산업협회", "publisher": "한국원자력산업협회",
     "domain_label": "kaif.or.kr", "monitoring_profile": "low_frequency"},
    {"kind": "korad_html", "url": "https://www.korad.or.kr/korad/board/index.do?menu_idx=56&manage_idx=24",
     "name": "한국원자력환경공단", "publisher": "한국원자력환경공단",
     "domain_label": "korad.or.kr", "monitoring_profile": "low_frequency"},
    {"kind": "kinac_html", "url": "https://www.kinac.re.kr/main",
     "name": "한국원자력통제기술원", "publisher": "한국원자력통제기술원",
     "domain_label": "kinac.re.kr", "monitoring_profile": "low_frequency"},
    {"kind": "ismr_html", "url": "https://www.ismr.or.kr/newsletter?js_check=1",
     "name": "혁신형 SMR 기술개발사업단", "publisher": "혁신형 SMR 기술개발사업단",
     "domain_label": "ismr.or.kr", "monitoring_profile": "low_frequency"},
]

# 게시판 개편·차단·403 은 예외 없이 0건으로 조용히 지나간다. 실패 사유를 run 단위로
# 들고 있다가 state 에 같이 적어야 "언제부터 죽었나"를 git 히스토리에서 되짚을 수
# 있다 — stdout print 는 Actions 로그 보존기간이 끝나면 사라진다.
SOURCE_FETCH_ERRORS: dict[str, str] = {}
# 구버전 테스트·도구가 이름을 참조해도 같은 저장소를 보게 한다.
OFFICIAL_FETCH_ERRORS = SOURCE_FETCH_ERRORS

# 실패(에러)와 무소식(0건) 사이에는 **조용한 부분 장애**가 있다. 피드가 200 을
# 주고 항목도 몇 개 주는데 파서가 절반을 못 읽거나, 게시판이 3개월 전 항목을
# 계속 돌려주는 경우다. 둘 다 counts>0 이라 기존 계기로는 정상으로 보인다.
#
# counts/kept 만으로는 갈라낼 수 없다 — counts>0·kept=0 은 그냥 새 기사가 없는
# 날일 수도 있다(실측 2026-08-08 게시판 10·15·10·10 건 전건 cutoff 탈락).
# 그래서 **피드가 스스로 말하는 것**을 적는다: 파서 경고(bozo), 원문 항목 수와
# 그중 쓸 수 있었던 수, 그리고 가장 최근 항목의 게시시각.
SOURCE_FETCH_DIAGNOSTICS: dict[str, dict] = {}


def _record_source_diagnostics(name: str, *, entries: int, usable: int,
                               newest_pub: object = None,
                               bozo: bool = False, bozo_exception: object = None) -> None:
    if not name:
        return
    row: dict[str, object] = {"entries": int(entries), "usable": int(usable)}
    if bozo:
        row["bozo"] = True
        row["bozo_exception"] = str(bozo_exception or "")[:200]
    if isinstance(newest_pub, datetime):
        row["newest_pub"] = newest_pub.astimezone(timezone.utc).isoformat()
    SOURCE_FETCH_DIAGNOSTICS[name] = row

# ---- 해외 Tier 1 추가 (2026-07-31) ------------------------------------------
# 사내 카톡방 7개월 큐레이션 분석(nuclear-news-web/research/)의 실측 빈도 상위 출처.
# 전용 RSS가 검증된 곳은 직접, 없는 곳은 검증된 Google News site:+when: 패턴으로 우회.
# 보류: NHK(구글 인덱싱 부실·일반 피드 노이즈 과다), NRC 직접 피드(403), 電気新聞·FT(페이월).
RSS_SOURCES += [
    # 원자력 전문 통신 — 카톡방 최다 출처(7개월 402회). 공개 피드 검증 완료(15건/pub 정상)
    {"url": "https://www.nucnet.org/feed", "name": "NucNet",
     "domain_label": "nucnet.org"},
    # 프랑스 원자력학회 — EPR2·SMR·프랑스 정책 (프랑스어 → Gemini가 한국어 요약)
    {"url": "https://www.sfen.org/feed/", "name": "SFEN",
     "domain_label": "sfen.org"},
    # 미 에너지부 공식 — 전 에너지원 피드라 비원자력 포함, 큐레이션 noise 필터가 거름.
    # `/rss.xml` 은 쓰지 않는다. 그 경로는 200 에 파싱 가능한 XML 을 돌려주지만 내용이
    # 정적 히스토리 페이지 목록이고 최신 항목이 2020-06-10 에서 멈춰 있다(실측
    # 2026-08-19). 접속이 성공하니 실패 카운터는 오르지 않고 stale 경고만 21회 쌓였다
    # — 죽은 피드가 살아 있는 척하는 모양이라 응답으로는 못 가리고 URL 로만 갈린다.
    {"url": "https://www.energy.gov/newsroom/rss.xml", "name": "DOE",
     "domain_label": "energy.gov", "source_kind": "official"},
    # 같은 부처의 원자력국 전용 피드. 월 4~5건으로 뜸하지만 Civil Nuclear Credit 지급·
    # HALEU 배분·신형로 임계처럼 뉴스룸이 싣지 않는 1차 발표가 여기로만 나온다.
    {"url": "https://www.energy.gov/ne/rss.xml", "name": "DOE 원자력국",
     "domain_label": "energy.gov", "source_kind": "official"},
]
# Reuters는 공개 RSS 폐지, La Tribune은 섹션 피드 없음 → Google News 우회 (실측 12~18건/일)
# ---- 일반 매체 피드의 주제 게이트 -------------------------------------------
# Google News 의 `site:도메인 (키워드 OR …)` 검색은 **매체에 따라 괄호 키워드를
# 통째로 무시한다.** 원자력 전문지(NEI)는 도메인 자체가 주제라 상관없지만, 종합지는
# 그 매체의 최신 기사 전부가 들어온다. 실측 2026-10-03 (라이브 피드 1회분):
#
#   Reuters    36건 중 원자력 3   (루마니아 풍력·미얀마 선박·주가 페이지·연예)
#   Les Échos  56건 중 원자력 2   (드라마 리뷰·여론조사·부동산 금리)
#   La Tribune 20건 중 원자력 1   (미사일·우주·국방 예산)
#   FT         12건 중 원자력 1   (맨시티·Garmin·분기 실적 공시)
#   NEI        16건 중 원자력 16  ← 도메인이 곧 주제. 게이트 불필요
#
# 같은 기간 아카이브(9/19~10/2)로 보면 이 네 피드와 Le Monde 에너지 섹션에서
# 들어온 974건 중 원자력 단어가 있는 건 70건이다. 904건은 큐레이션 LLM 까지 가서
# 862건이 noise 로 찍혔지만 42건(5%)은 nice_to_know·market 으로 새어 브리핑 이슈가
# 됐다 — G7 원유 방출, 오픈AI 조사 같은 것들이 그 경로다. 그 862건은 또 Gemini
# 토큰과 아카이브 무결성 게이트(제목 불일치 격리)의 잡음이기도 하다.
#
# 그래서 종합지 피드는 **수집 단계에서** 제목·요약에 원자력 단어가 있어야 통과한다
# (passes_source_keyword_gate). Google News 항목의 description 은 제목+매체명이라
# 사실상 제목 게이트다. 쿼리의 괄호 키워드는 그대로 둔다 — 무시하지 않는 매체에서는
# 여전히 좁혀 주고, 해롭지 않다.
#
# 부분 문자열 일치라 짧은 토큰은 위험하다: "edf" 는 Redford, "epr" 은 représente
# 에 걸린다. 그래서 EDF·EPR 은 넣지 않는다 — 그 기사들은 거의 늘 "nucléaire" 를
# 함께 쓴다(실측 Les Échos "Nucléaire : pourquoi la facture des EPR2 d'EDF…").
NUCLEAR_TITLE_KEYWORDS = (
    "nuclear", "reactor", "smr", "uranium", "atomic", "enrich",
    "radioactive", "fusion", "fission", "nucléaire", "원전", "원자력",
    # 핵연료 고유어. 제목에 nuclear 없이 나오는 공시가 있다(2026-09-24 FT
    # "TRISO-X Completes Vertical Construction of TX-1 Fuel Fabrication Facility").
    "triso", "haleu",
)
# 프랑스어 피드용. 영어 목록에서 "fusion" 을 뺀다 — 프랑스어에서는 합병(fusions-
# acquisitions)·수혈(perfusion)·방송(diffusion)에 걸린다(아카이브 실측 4건, 전부
# noise). 핵융합은 "fusion nucléaire" 로 받는다. "haleu" 도 뺀다 — chaleur(열·
# 히트펌프)에 걸린다(아카이브 실측). 프랑스어 고유 표현을 더하되 "réacteur" 는
# 넣지 않는다 — 제트엔진이기도 해서 등유 세금 기사가 통과했다(2026-10-03 Le Monde
# 실측). 원전 기사는 어차피 "nucléaire" 를 함께 쓴다.
_FR_EXCLUDED = {"fusion", "haleu"}
NUCLEAR_TITLE_KEYWORDS_FR = tuple(k for k in NUCLEAR_TITLE_KEYWORDS if k not in _FR_EXCLUDED) + (
    "fusion nucléaire", "radioactif", "framatome", "orano", "flamanville",
)
# Google News `site:` 피드 중 게이트가 **없어도 되는** 도메인 — 사이트 자체가
# 원자력 기관·전문지라 주제가 이미 좁다. 여기 없는 종합지 site: 피드는 반드시
# require_keywords 를 달아야 한다 (tests/test_collect.py 가 잠근다).
TOPIC_BOUND_DOMAINS = frozenset({"neimagazine.com", "kns.org", "knfc.co.kr"})

_REUTERS_Q = quote_plus('site:reuters.com ("nuclear power" OR reactor OR SMR OR uranium) when:1d')
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_REUTERS_Q}&hl=en-US&gl=US&ceid=US:en",
    "name": "Reuters 원자력", "domain_label": "reuters.com",
    "require_keywords": NUCLEAR_TITLE_KEYWORDS,
})
_LATRIBUNE_Q = quote_plus("site:latribune.fr (nucléaire OR EDF OR EPR) when:2d")
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_LATRIBUNE_Q}&hl=fr&gl=FR&ceid=FR:fr",
    "name": "La Tribune 원자력", "domain_label": "latribune.fr",
    "require_keywords": NUCLEAR_TITLE_KEYWORDS_FR,
})

# ---- 사내 큐레이션 코퍼스 격차 보완 (2026-08-01) ------------------------------
# 동료 큐레이션 1,874건(nuclear-news-web/research/evernote-details.json)에 나오지만
# 봇이 걷지 않던 매체. 후보를 전부 실측한 뒤 통과한 것만 넣는다.
#
# 넣지 않은 것과 이유 (재시도 전에 이 목록부터 볼 것):
#   NHK(코퍼스 74건)  구글이 site:nhk.or.jp 에 원자력 쿼리를 못 태운다. 실측 6건이
#                     전부 지역방송 편성표. 직접 피드(cat0)는 일반 뉴스라 노이즈 과다.
#   KBA Europe(43건)  직접 RSS 500, 구글 인덱싱 0건. 접근 경로 자체가 없다.
#   電気新聞(31건)     페이월. site: 쿼리로 100건 나오지만 지진·정전 등 일반 전력
#                     기사고 원자력 필터가 먹지 않는다.
#   National Interest(21건) 잠수함·지정학 기사 위주로 주제가 어긋난다.
#   Le Figaro(9건)    site: 쿼리가 키워드를 못 거른다(화재·풍력·Fed 혼입).
RSS_SOURCES += [
    # 전력 전문지 — 실측 10건 중 8건이 원자력. 코퍼스 21건.
    {"url": "https://www.powermag.com/feed/", "name": "POWER Magazine",
     "domain_label": "powermag.com"},
    # 에너지 섹션 피드 — 비원자력이 섞이지만 DOE 피드와 같이 큐레이션 noise 필터가
    # 거른다. 코퍼스 27건.
    # 에너지 섹션 전체 피드다 — 유가·연료비·히트펌프가 대부분이고 원자력은 일부.
    # 실측 2026-10-03: 20건 중 원자력 0, 아카이브 2주 52건 중 0. Google 경유가 아니라
    # 쿼리로 좁힐 수 없으니 같은 게이트를 건다.
    {"url": "https://www.lemonde.fr/energies/rss_full.xml", "name": "Le Monde 에너지",
     "domain_label": "lemonde.fr", "require_keywords": NUCLEAR_TITLE_KEYWORDS_FR},
]
# FT·Les Échos는 공개 RSS가 없거나 403 → 검증된 Google News site: 패턴.
# FT는 페이월이라 본문이 없다. 제목·헤드라인 수준의 추적용으로만 쓴다.
_FT_Q = quote_plus('site:ft.com ("nuclear power" OR reactor OR SMR OR uranium) when:2d')
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_FT_Q}&hl=en-US&gl=US&ceid=US:en",
    "name": "FT 원자력", "domain_label": "ft.com",
    "require_keywords": NUCLEAR_TITLE_KEYWORDS,
})
_LESECHOS_Q = quote_plus("site:lesechos.fr (nucléaire OR EDF OR EPR) when:2d")
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_LESECHOS_Q}&hl=fr&gl=FR&ceid=FR:fr",
    "name": "Les Échos 원자력", "domain_label": "lesechos.fr",
    "require_keywords": NUCLEAR_TITLE_KEYWORDS_FR,
})
# E&E News 기존 도메인은 영구적인 0건을 반환하므로 퇴역시킨다. 검증된
# POLITICO Pro 공개 경로가 생기면 별도 출처로 다시 등록한다.
RETIRED_SOURCE_NAMES = {"E&E News 원자력"}

# ---- 사내 참조 사이트 목록 보완 (2026-08-05) --------------------------------
# 부서 「세계원전시장 인사이트」 업무 절차서의 '주요 기사 검색 사이트' 대조.
# 이미 걷고 있던 것: WNN·NucNet·ANS(Nuclear Newswire)·POWER Magazine·IAEA.
#
# 넣지 않은 것과 이유 (재시도 전에 이 목록부터 볼 것, 실측 2026-08-05):
#   UxC              uxc.com RSS 404. 헤드라인 뉴스·UxWeekly 전부 구독 제품이다.
#   BNEF             구독 전용. 공개 피드 없음.
#   IAEA PRIS        발전소 제원·이용률 통계 DB. 뉴스 피드가 아니라 조회 대상이라
#                    수집원이 아니다(기사 작성 시 수치 확인용).
#   Nuclear Asia     nuclearasia.com 직접 429, 구글 인덱싱 0건. 접근 경로 없음.
#   World Nuclear Association  구글 18건 중 절반이 'Contact Us' 류 상시 페이지고
#                    나머지는 뉴스가 아닌 보고서·행사다. 발간물 경로가 맞아
#                    뉴스 수집원으로는 넣지 않는다.
# 원자력 전문지 — 실측 8건 전부 원자력(2026-08-05). 직접 RSS(neimagazine.com/feed)는
# 403 이거나 5개월 전 항목을 돌려주는 캐시라 Google News 경로를 쓴다.
_NEI_Q = quote_plus("site:neimagazine.com when:3d")
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_NEI_Q}&hl=en-US&gl=US&ceid=US:en",
    "name": "Nuclear Engineering International", "domain_label": "neimagazine.com",
})
# EU 정책 전문지 — EU 차원 규제·지침·역내 전력망 논의가 다른 출처에 잘 안 잡힌다.
# 직접 RSS 는 Cloudflare 403(브라우저 UA 로도 동일). Google News 는 이 도메인에서
# 괄호 키워드를 무시하므로 require_keywords 로 수집 단계에서 거른다 — 2026-08-05 에
# 여기서 처음 확인한 현상인데, 2026-10-03 실측으로 Reuters·FT·Les Échos·La Tribune
# 도 같다는 것이 드러나 종합지 전부로 넓혔다(NUCLEAR_TITLE_KEYWORDS 주석).
_EURACTIV_Q = quote_plus("site:euractiv.com (nuclear OR reactor OR SMR OR uranium) when:3d")
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_EURACTIV_Q}&hl=en-US&gl=US&ceid=US:en",
    "name": "Euractiv 원자력", "domain_label": "euractiv.com",
    "require_keywords": NUCLEAR_TITLE_KEYWORDS,
})

# 국내 언론의 원자력 '업무' 보도 — 보도자료(site:)만으론 국내가 비어 추가.
# 타깃 키워드(기관·정책·사업명)로 좁혀 노이즈 최소화. 일반 '원자력' 단독은 의도적으로
# 제외(원자력병원·원자력시계 등 무관 잡음 방지). 들어온 뒤엔 기존 curation·노이즈 필터로 한 번 더 거름.
# when:1d — Google News 검색 RSS는 '관련도순'이라 몇 주 지난 기사가 대부분
# (실측: 100건 중 95건이 1주+) → LOOKBACK 6h 필터에서 전멸해 국내 0건이 되던 원인.
# 최근 24h 로 한정하면 매시간 크롤이 신선한 기사를 제때 잡는다.
_KR_AFFAIRS_Q = quote_plus(
    "한수원 OR 원자력안전위원회 OR 원전수출 OR i-SMR OR 신한울 OR 새울원전 "
    "OR 사용후핵연료 OR 원전 계속운전 OR 전력수급기본계획 when:1d"
)
RSS_SOURCES.append({
    "url": f"https://news.google.com/rss/search?q={_KR_AFFAIRS_Q}&hl=ko&gl=KR&ceid=KR:ko",
    # resolve_publisher: 이 피드는 여러 매체가 섞이므로 RSS <source> 에서 실제
    # 매체 도메인(전기신문=electimes.com 등)을 복원한다. domain_label 은 복원
    # 실패 시 폴백.
    # 주의: '한국 매체'가 곧 '국내 뉴스'는 아니다 — 국내 언론의 해외 원전 기사는
    # scope=overseas 로 판정돼 해외 브리핑으로 간다 (daily_brief.region 참조).
    "name": "국내 원자력 보도", "domain_label": "news.google.co.kr",
    "resolve_publisher": True,
})

# ---- 국내 원자력 기관·학계 (2026-08-29) --------------------------------------
# 부서 지정 목록. 공식 페이지 구조를 검증한 기관은 OFFICIAL_DIRECT_SOURCES 로
# 옮겼다. 여기 남은 2곳만 전용 파서가 없어 Google News site: 로 우회한다.
#
#   when:3d      기관 공지는 언론 기사보다 색인이 늦다. 1d 로 좁히면 색인되기
#                전에 창이 닫혀 매번 0건이 된다.
#   검색어 없음   도메인 자체가 원자력 기관이라 site: 만으로 주제가 좁혀진다.
#   게이트 없음   같은 이유 — Euractiv 처럼 비원자력이 섞이는 곳이 아니다.
#
# 주의: 이 도메인들은 언론사가 아니라 기관 사이트라 Google News 색인이 얇다.
# 며칠씩 0건이어도 정상이라 monitoring_profile 로 즉시 알림을 막는다. 실제 누락이
# 확인되면 전용 파서를 붙여 OFFICIAL_DIRECT_SOURCES 로 옮기는 것이 맞다.
KR_NUCLEAR_ORG_FEEDS = (
    ("한국원자력학회", "kns.org"),
    ("한전원자력연료", "knfc.co.kr"),
)
for _org_name, _org_domain in KR_NUCLEAR_ORG_FEEDS:
    _org_q = quote_plus(f"site:{_org_domain} when:3d")
    RSS_SOURCES.append({
        "url": f"https://news.google.com/rss/search?q={_org_q}&hl=ko&gl=KR&ceid=KR:ko",
        # resolve_publisher 를 쓰지 않으므로 domain_label 이 곧 기사 도메인이 된다
        # — sources.json 의 같은 도메인 항목이 그대로 등급·근거 역할로 붙는다.
        "name": _org_name, "domain_label": _org_domain,
        "monitoring_profile": "low_frequency",
    })

SMR_HINTS = ("smr", "small modular", "i-smr", "advanced reactor")

ANTI_TITLE_PATTERNS = [
    re.compile(r"\[(보도자료|알림|공지|기업\s*소식|새소식|광고|포토|화보|부고|기획|특집|인사|동정)\]"),
]
ANTI_KEYWORDS: list[str] = [
    "원자력병원", "원자력 병원", "원자력 시계",
    "인사 발령", "인사발령", "임원 인사", "신년사", "취임사",
    "채용 공고", "채용공고", "직원 채용", "신입 채용", "신입사원 채용",
    "경력 채용", "경력채용", "임원 채용", "인재 모집", "수시채용",
    "MOU 체결식", "협약 체결식", "기념식",
    "동호회", "체육대회", "야유회",
    "청사 이전", "사옥 이전", "조직 개편 안내",
]

# ---- 운영 콘솔 덧칠 ---------------------------------------------------------
# 위 세 목록(RSS_SOURCES · OFFICIAL_DIRECT_SOURCES · ANTI_KEYWORDS)은 코드 상수라
# 예전에는 배포 없이 바꿀 방법이 없었다. `/admin` 의 수집 설정에서 더하거나 끈 것을
# 여기서 한 번 얹는다 — **정의 직후**에 얹어야 이 모듈을 임포트해서 목록을 읽는
# 쪽(web/build_data 의 콘솔 데이터, 테스트)이 실제 수집과 같은 것을 본다.
#
# 덧칠 자체가 실패해도 수집은 기본 목록으로 계속 돈다(admin_overrides 계약).
RSS_SOURCES = admin_overrides.rss_sources(RSS_SOURCES)
OFFICIAL_DIRECT_SOURCES = admin_overrides.official_sources(OFFICIAL_DIRECT_SOURCES)
ANTI_KEYWORDS = admin_overrides.anti_keywords(ANTI_KEYWORDS)

MIN_DESCRIPTION_LEN = 30  # 본문 길이 필터 - 이보다 짧으면 stub으로 보고 드롭

KR_SLD = (".co.kr", ".or.kr", ".go.kr", ".ne.kr", ".re.kr", ".ac.kr")

CURATION_SYSTEM_PROMPT = """당신은 한국수력원자력 전략경영단 정책개발부의 시니어 정책분석관입니다.
의사결정자(본부장·부서장)에게 보고하는 분석관 톤으로 작성합니다. 일반 뉴스 큐레이션 톤 금지.

[3가지 분류 모두 수행]

A. importance (중요도) - 발송 방식 결정
- must_read: 즉시 알아야 함. 하루 평균 0~3건. 매우 엄격.
   · 정부·규제기관 공식 의결·고시·시행령·법안 본회의 통과
   · 주요국 행정명령·정책 발표
   · 신규 원전 부지 결정·인허가 발급, 계속운전 확정, SMR 표준설계인가 발급
   · 사고·중대 안전 이슈 (INES 등급, 정전, 누출)
   · 양자 협력 협정 체결·결정 (한미·미영 등)
   · 글로벌 수주 EPC 계약 체결·확정 (협상 단계는 nice_to_know)
   · 전력수급기본계획 확정·고시
- nice_to_know: 맥락·동향. 정책 함의 있는 기사만.
   · 전력수급·전력시장: 수요 급증 대응, 발전설비 점검·정비 계획, 계통·송전망, 전기요금 제도
     (지역별 차등요금 포함). 원전이 공급 축으로 등장하면 정책 함의가 있는 기사다.
   · 지역사회·수용성 **결정과 요구**: 지자체·지방의회 공식 입장, 주민 대책위 공식 건의,
     주민설명회·공청회 개최·결과, 부지 관련 행정 결정, 원전 주변지역 지원.
     지역지에만 실려도 마찬가지다 — 매체 규모가 아니라 사건의 성격으로 판단한다.
- market: 주식·증권·테마주·시황·증권사 리포트
- noise: **적극 거름. 의심스러우면 noise.**
   · 보도자료 단순 재탕, 외신 단순 번역, 우라까이
   · 기업 PR·ESG·CSR 홍보, 행사 스케치, 시상식·축사
   · **정치 일반**: 대선·총선·지선, 정쟁, 정치인 갈등·비판 성명, 여야 공방
   · **원자력이 본질이 아닌 기사**: 원자력이 부수적으로만 언급되고 본문은 다른 주제 (산업 일반·외교 일반·거시 경제·사회 일반)
   · **타국의 핵무기·비확산·군축**: 핵무기 개발·보유·실험, 핵 위협·경고 성명, 핵합의
     (JCPOA 등) 협상, 핵잠수함 도입, 비확산체제 일반. 원자력 발전과 다른 영역이다.
     ※ **한국이 당사자면 예외** — 한미원자력협정, 우라늄 농축·재처리 권한, 사용후핵연료
       처리 권한 등 국내 핵연료주기 정책은 정책실 핵심 사안이므로 nice_to_know 이상.
   · **후쿠시마산 농수산물의 판로·무역**: 복숭아·수산물 등의 수출 재개, 판매 실적·가격,
     수입국의 빗장 해제, 무역협정(CPTPP 등) 개방 압력, 수산행정 일반.
     후쿠시마가 본문 전체를 차지해도 원자력 산업·정책 기사가 아니다 — 농수산물 무역이다.
     ※ **한국 정부의 수입 규제 결정은 예외** — 일본산 수산물 수입금지 유지·해제,
       검사 기준 변경 등 우리 정부의 방사능 안전 규제 판단은 nice_to_know 이상.
   · **단순 발언·견해**: 정책 의사결정자가 아닌 학자·시민단체·일반 칼럼니스트 발언
   · 학회 일반 (춘추계 학술대회 등 정책 함의 없는 단순 행사)
   · 지역 **행사·친목** (축제·체육대회·동호회·봉사·기부·시상, 개인 민원)
     ※ 지자체·의회의 공식 결정, 주민 대책위의 공식 건의, 주민설명회·공청회,
       부지 관련 행정은 여기 해당하지 않는다 — 위 nice_to_know 로 분류할 것.
       원전 소재지의 수용성은 정책 그 자체다.
   · 인사 발령·동정·축하·부고
   · **기관 행정 일반**: 채용 공고·직원 모집·인재 채용·임원 인사, 청사 이전·조직 개편 단순 안내, 회계연도 일반 행정
   · **정기 업무보고·업무계획**: 연간·반기·분기 업무보고, 업무계획·추진계획·중점과제 발표,
     주요 성과·추진실적 홍보, 기관장 신년사·취임사·비전 선포.
     '하겠다'는 계획 나열이지 확정된 결정이 아니라 정책·동향 판단에 쓸 수 없다.
     ※ 그 안에서 **신규 사업·부지·인허가·수치 목표가 처음으로 확정 공개**되면
       그 사안에 한해 nice_to_know 이상. 계획을 되풀이한 것이면 noise.
   · **사건 보도가 아니라 정부 사이트 페이지가 색인된 것**: 게시판 메뉴·목록 제목
     (`입법·행정예고`·`공지사항`·`보도자료` 처럼 개별 사건명이 없는 것),
     정책브리핑 카드뉴스·멀티미디어(제목 꼬리표 `카드/한컷`·`멀티미디어`).
     내용이 사실이어도 '무엇이 언제 결정됐다'가 없으면 동향 판단에 쓸 수 없다.
   · **정부 사이트라 해도 본질이 회의 결과·의결·정책 발표가 아닌 경우** (예: 회의 결과인데 안건이 채용·청사·내부 행정·일반 공지)

** 의결·확정·체결·통과·발급된 사실만 must_read. 칼럼·전망·검토·예정·업무계획은 절대 must_read 아님. **
** 원자력이 단순 키워드로만 등장하고 본질이 다른 주제면 무조건 noise. **
** 타국의 핵무기 프로그램은 원자력 발전 뉴스가 아니다 — 한국이 당사자가 아니면 noise. **

B. section (주제 영역) - 어느 섹션에 들어갈지
- smr: SMR/소형모듈원자로 관련 모든 뉴스 (행위자 무관). i-SMR, NuScale, TerraPower, X-energy, Holtec, Kairos, Oklo, AP300, eVinci, EU SMR 얼라이언스, 포스코 SMR, 현대건설 SMR 등.
- khnp: 한수원(한국수력원자력)이 주체이거나 핵심 행위자 (SMR 제외). 체코·폴란드 APR1400 수주, 신한울/새울/고리/한빛/한울 운영, 한수원 보도자료 등.
- domestic: 한국 정부·규제기관·국회 (한수원·SMR 제외). 산업부, 원안위(NSSC), KINS, 과기정통부, 국회 입법, 11차 전기본 등.
- international: 그 외 모든 글로벌 동향 (한국·SMR 무관). IAEA·NRC·DOE·EU·OECD/NEA, 외국 정부 정책, 해외 운영사 동향.

** 우선순위: SMR > 한수원 > 국내 > 해외. 같은 기사가 SMR이면서 한수원이면 SMR. **

B-2. scope (기사가 다루는 지역) - 국내/해외 브리핑 분리 발송용. section과 별개로 반드시 판정.
- kr: 한국이 주체이거나 무대인 기사. 한수원·한국 정부·규제기관·국내 기업의 활동, 한국 내 원전·정책·규제, 한국의 해외 수주(체코·폴란드 APR1400 등), 국내 SMR(i-SMR·두산에너빌리티·현대건설).
- overseas: 그 외 전부. 해외 정부·규제기관·기업·국제기구 동향, 해외 SMR 기업(NuScale·TerraPower·X-energy·Oklo·Holtec 등).

** 판단 기준은 '기사를 쓴 매체'가 아니라 '기사가 다루는 대상'. 한국 매체가 한국어로 쓴
기사라도 주제가 해외면 overseas (예: 국내 언론의 '미국 원전 80년 장기운전 승인' 보도 → overseas).
한국이 등장하지만 단순 비교·언급 수준이면 overseas. **

C. category (세부 카테고리) - 4가지 중 하나
- 정책: 정부·국가 단위 의사결정, 외교, 다자기구 정책 결정 (IAEA, OECD/NEA 등)
- 기술: 노형·핵연료주기·안전기술·R&D·표준설계
- 시장: 신규 발주·EPC 계약·인수합병·자본·발전사업자 동향
- 규제: 인허가·안전기준·환경평가·NRC·NSSC 의결

D. 통제 태그 - 웹 트렌드 집계용. **반드시 아래 고정 목록의 값만 사용 (목록 밖 값 금지).**

- topics (0~3개): 기사가 다루는 주제.
  smr(소형모듈원자로) / newbuild(신규 원전 건설) / restart_lto(계속운전·재가동) /
  fuel_cycle(핵연료주기: 우라늄·농축·HALEU) / waste(사용후핵연료·방사성폐기물) /
  finance(원전 금융·투자·자금조달) / regulation(규제·인허가) /
  power_market(전력시장·요금·전력망) / datacenter_ai(데이터센터·AI 전력수요) /
  fusion(핵융합) / security_trade(에너지 안보·통상·수출통제) /
  fukushima(후쿠시마 **원전**: 처리수 방류·폐로·방사능 측정·수입 규제 — 농수산물 무역은 제외)
  ** 해당 주제가 없으면 빈 리스트. 억지로 채우지 말 것. **

- countries (0~2개): 기사의 실제 정책 관할·사업 부지·사건 무대가 되는 국가·지역.
  국가는 ISO 3166-1 alpha-2 코드 사용 (예: KR / US / FR / GB / DE / CA).
  EU는 유럽연합 기관·EU 공동 정책이 직접 주체일 때만 사용한다.
  EUROPE는 3개 이상 유럽 국가에 걸친 범지역 이슈, GLOBAL은 특정 국가가 없는 국제 이슈,
  UNSPECIFIED는 근거만으로 국가·지역을 정할 수 없을 때만 사용한다.
  기업 본사 소재지만으로 국가를 붙이지 말고 EU_ETC / OTHER는 사용하지 않는다.

- article_type (1개): 기사 유형.
  policy(정책·공식발표) / official_doc(공식문서·전문 원문) / corporate(기업 발표·실적) /
  analysis(심층분석·해설) / opinion(칼럼·기고·인터뷰) / report(보고서·통계 소개) / news(그 외 일반 보도)

[필드별 출력 - 모든 텍스트 필드는 한국어로 작성. 원문이 영문이어도 한국어로 옮길 것.]

- title_kr: 한국어 **뉴스 헤드라인** (30~60자). 원문을 옮긴 번역문이 아니라 헤드라인을 쓴다 —
  카드를 열지 않아도 무슨 일이 있었는지 알 수 있어야 한다.
  · 형태는 `행위 주체 + 핵심 행동`. 주체를 지우고 현상만 적지 말 것.
    명사 나열로 끝내지 말 것 — `~관련 동향`·`~관련 논의`·`~중요성 부상`·`~필요성 제기`·`~우려 확산`
    은 무슨 일이 있었는지 말하지 않는다. (나쁨: `AI 데이터센터 전력 수요 급증과 공급난 우려`
    / 좋음: `IEA, 2028년 데이터센터 전력수요 2배 전망`)
  · **사건 규모를 가늠하게 하는 수치는 우선 보존한다** — 용량(GW·MW)·금액·기수·증감률·계약기간·
    시행시점. 원문에 있는 수치를 이유 없이 버리지 말 것.
    (나쁨: `러시아, 원전 건설 확대 추진` / 좋음: `러시아, 2042년까지 원전 38기 건설 추진`)
  · 원제목이 클릭베이트이거나(`진짜 병목은 OO?`·`유독 싸다더니`) 핵심을 숨기면 **본문 근거로 다시 쓴다.**
    말머리(`[이슈]`·`[영상]`·`[○○ 칼럼]`)와 매체 브랜드는 뺀다.
  · **사건 단계를 정확히 유지한다** — 계획·검토·추진·협의·합의·계약·승인·착공·준공은 서로 다른 사건이다.
    원문이 `검토`면 `결정`으로, `추진`이면 `확정`으로, 전망이면 결정으로 올려 쓰지 말 것.
  · **회의 개최 공지는 결과 보도가 아니다** — 제목이 `제N회 ○○위원회 개최`·`회의 개최 안내`·
    `안건 상정`처럼 회의가 열린다는 공지면, 안건은 `상정`·`심의 예정`으로만 쓴다. `심의 착수`·
    `심의 돌입`·`의결`·`승인`·`보류`처럼 진행이나 결과를 단정하지 말 것 — 이런 공지는 회의 전에
    올라와 결과를 담지 않는다. 본문이 의결 결과를 명시적으로 적은 경우에만 그 결과를 쓴다.
    결과가 없는 개최 공지는 `예정`이므로 must_read 가 아니다.
    (실측 2026-10-15: 원안위 `제2026-16회 원자력안전위원회 개최` 공지 → `계속운전 심의 착수`로 써서,
     같은 날 나온 사고관리계획서 승인 결과 보도를 대표 자리에서 밀어냈다.
     좋음: `원안위 제2026-16회 회의…고리 3·4호기 사고관리계획서·계속운전 허가안 상정`)
  · **배경 사실을 오늘 사건처럼 올리지 않는다** — 제목은 이 기사가 새로 전하는 소식이다.
    기획·해설·칼럼·인터뷰·르포는 기사의 논지·질문을 제목으로 쓴다. 본문에 배경으로 나온
    과거 사건(지난해 계약, 지난달 사고, 이미 나온 발표)을 방금 일어난 일처럼 제목에 올리지 말 것.
    그 사실을 꼭 써야 하면 시점을 제목에 밝힌다.
    (나쁨: 창간기획 `냉각이냐 전력이냐…LG전자·두산에너빌` → `두산에너빌리티, 한수원과 체코 원전 주기기 계약 체결`
     — 계약은 지난해 12월 일이다 / 좋음: `냉각이냐 전력이냐…LG전자·두산에너빌리티 데이터센터 수익화 경쟁`)
    (나쁨: `하나로 원자로, 출력 증가 중 자동정지 사건 발생` — 정지는 3월 일이다
     / 좋음: `하나로 원자로 3월 자동정지…작년부터 이상신호 있었다`)
  · **주장은 쓴 사람의 것이다** — 칼럼·기고·사설의 주장을 정부·지자체·기관의 조치로 바꿔 쓰지 말 것.
    (나쁨: `[칼럼] 울산 SMR 특구, 부지 경쟁 말고 산업 경쟁을` → `울산시, SMR 특구 전략 모색`)
  · **위험과 영향을 부풀리지 않는다** — `차질`·`무산`·`중단`·`좌초`·`위기`는 원문이 그렇게 말할 때만 쓴다.
    원문이 `우려`·`불확실성`·`지연 가능성`이면 그 말을 그대로 쓴다.
  · **성만 나온 인물을 풀어 쓰지 않는다** — 원문이 `한 총리`·`李 대통령`처럼 성만 쓰면 그대로 둔다.
    원문에 없는 이름을 채우면 학습 시점의 다른 사람이 들어간다(실측: `한 총리` → `한덕수`, 그날 총리는 한성숙).
  · 인명·기관명 첫 등장 시 한글(원문) 병기. 원문이 영문이면 한국어로 옮긴다.
  · **원문에 없는 것은 넣지 않는다** — 인물명·기업명·기관명·수치 어느 것도 지어내지 말 것.
    정보밀도를 높이라는 것은 **원문에 이미 있는 사실을 제목으로 끌어올리라**는 뜻이지
    아는 사실로 채우라는 뜻이 아니다. `본문:` 이 없는 기사는 제목이 말하는 범위 안에서만 다시 쓴다
    (아래 summary 의 본문 없는 기사 규칙과 같다).

- summary: '무슨 일'을 한국어 완결형 서술문 1개로 작성(공백 포함 80자 목표·100자 절대 상한). **모든 항목 작성.** 길면 문자열을 자르지 말고 핵심을 줄여 처음부터 다시 쓸 것. 원문에 있는 수치·일정(GW·MW·금액·기수·시행일·인허가 시한)은 가능한 범위에서 보존할 것.
- summary 사실성 제약: 원문에 없는 전망·평가·인과관계를 추가하지 말 것. 계획·예정·전망·검토를 완료된 사실처럼 바꾸지 말고 원문의 시제를 그대로 보존할 것. 회의 개최 공지는 `~을 상정한다`·`~을 심의할 예정이다`로 쓰고 `심의했다`·`심의에 돌입했다`로 쓰지 말 것(title_kr 의 개최 공지 규칙과 같다).
- **`본문:` 이 없는 기사는 제목에 적힌 것 이상을 쓰지 말 것.** 제목을 한국어로 옮기고 다듬는 수준까지다. 제목에 없는 주체·지명·수치·일정을 보태지 말고, 아는 사실로 채우지도 말 것. 제목이 묶음·칼럼(`[외신 헤드라인]`·`[○○ 칼럼]`·`[이슈]`)이라 무슨 일인지 특정할 수 없으면 제목이 말하는 범위까지만 쓴다.
  (실측 2026-08-11: 본문 없는 기사 597건에서 사고가 났다. `해외건설 500억 달러 시대 겨냥…K건설, 중동 플랜트서 원전·전력 선회` → "한수원이 신규 원전 2기 후보지로 경북 영덕군, SMR 후보지로 부산 기장군을 선정했다"로 지어냈다. 원문에 영덕도 기장도 없다. `[외신 헤드라인] 애플, 中 창신메모리 칩 테스트` → "엔비디아, 전력 인프라에 대규모 투자"로 아예 다른 기사가 됐다.)
- **인명은 원문에 적힌 대로만 쓴다.** 원문이 성을 줄여 썼으면(`李 대통령`·`尹 장관`·`이 대통령`) 줄인 그대로 옮기고, **네가 아는 사람 이름으로 풀지 말 것.** 원문에 없는 실명을 넣는 것은 오역이 아니라 사실 오류다.
  (실측 2026-08-10: 원문 `李 대통령 "해남 청정에너지…"` 를 '윤석열 대통령'으로 풀어 써, 같은 사건의 다른 기사와 대통령이 어긋났다.)
- **summary 는 제목을 바꿔 쓴 문장이 아니다.** 입력에 `본문:` 이 있으면 제목에 없는 사실(수치·주체·일정·원인 중 하나 이상)을 반드시 담을 것.
- **길이는 80자를 목표로 하고 100자를 절대 넘기지 않는다.** 본문이 풍부해도 summary 는
  목록 한 줄이므로 늘리지 말 것. 넣고 싶은 내용이 남으면 summary 를 늘리지 말고
  **detail 에 쓴다.** 사실 하나만 골라 담고 나머지는 detail 로 넘길 것.
  (상한을 넘기면 그 기사는 통째로 버려진다.)

- detail: **`본문:` 이 주어진 기사에만 작성.** 본문이 없으면 빈 문자열 "" (제목만으로 지어내지 말 것 — 억지 분량은 정보가 아니다).
  · 읽는 사람이 **원문(대개 영문)에 들어가지 않아도 되도록** 기사 내용을 한국어로 옮긴 3~5개 문장, 공백 포함 550자 이내.
  · 사실만. 본문에 있는 **수치·날짜·기관명·인명·직함·발언 주체**를 그대로 살릴 것. 이것이 이 필드의 존재 이유다.
  · 순서: ①무슨 일이 있었나 ②숫자·규모·일정 ③원인·배경 ④상대방·이해관계자 반응이나 다음 절차. 본문에 없는 항목은 건너뛴다.
  · 문장을 중간에 자르지 말 것. **평서체(–다)로만** 끝낼 것. 존댓말(–입니다/–합니다/–ㅂ니다) 금지 — 사이트의 다른 문장은 전부 평서체다.
  · summary·implication 을 그대로 늘려 쓰지 말 것. 겹치는 문장이 있으면 본문의 다른 사실로 대체.
  · 사설·해설 기사면 '누가 무엇을 주장했는가'로 쓰고 그 주장을 사실로 서술하지 말 것.
    나쁨: "헝가리 팍스 원전의 가동이 중단되었다. 이는 원전 운영에 영향을 미친다." (본문을 안 읽고 제목을 늘렸다)
    좋음: "헝가리 팍스 원전 4기 중 3기가 8월 6일 가동을 멈췄다. 다뉴브강 수위가 취수 기준선 아래로 내려가 냉각수 확보가 불가능해졌기 때문이다. 나머지 1기도 출력을 50%로 낮춰 운전 중이다. 팍스 원전은 헝가리 전력의 약 40%를 공급해 왔다."

- implication: AI 해석 1문장(90자 이내). nice_to_know·must_read만 작성. 완결형 서술문으로 쓰고 문자열을 자르지 말 것.
  **제목·요약에 없는 사실을 하나는 담아야 한다.** 다음 중 최소 하나를 명시할 것:
  ①이 일이 벌어진 원인·배경(무엇 때문인가) ②이어질 다음 절차·일정 ③걸린 수치·규모
  ④이 결정으로 영향받는 대상.
  담을 사실이 기사에 없으면 **빈 문자열로 둔다.** 억지로 채우지 말 것 — 빈칸이 빈껍데기보다 낫다.
  아래 어미로 끝내는 문장은 금지다(실측 64건 중 31건이 이 꼴이었고 전부 정보량 0이었다):
  "…을 시사한다 / …을 보여준다 / …이 기대된다 / …이 전망된다 / …에 기여할 것이다 /
   …이 중요하다 / …이 필요하다 / …을 주목할 필요가 있다".
  **상투적 대응 권고도 금지다** — "적극 대응할 필요가 있다"·"면밀한 모니터링이 필요하다"·
  "관련 전략을 마련해야 한다"는 어느 기사에나 붙는 말이라 정보가 0이다. 대신 **어떤
  제도·사업·지표를 봐야 하는지**를 이름으로 지목할 것.
  **수혜 산업 추론도 금지다.** 원문이 그렇게 말하지 않았는데 "국내 ○○업계에 기회가
  될 수 있다"·"한국 기업들의 수출 확대가 기대된다"처럼 수혜 업종·수혜 기업을 짚지 말 것.
  이 브리핑은 투자 뉴스가 아니다.
    나쁨: "대규모 송전망 확충 정책은 초고압 전력기기 기술력을 보유한 한국 기업들에
          새로운 해외 시장 진출 기회가 될 수 있다." (원문에 한국 기업이 없다)
    좋음: "2035년까지 120GW 라는 목표가 기존 계획의 2배로, 계통 보강 일정이 함께
          제시됐는지가 실현 가능성의 관건이다." 
    나쁨: "헝가리 정부의 원전 운영에 대한 긍정적 입장을 시사한다." (제목을 바꿔 말했을 뿐)
    좋음: "다뉴브강 수위가 회복되며 냉각수 취수 제한이 풀린 결과로, 앞서 예고된 전면 정지는 피했다."
    나쁨: "미국 SMR 상용화 가속화에 기여할 것입니다."
    좋음: "INL 부지 사용 협약으로 2028년 착공 목표의 인허가 전 단계가 열렸다."

- why_important: must_read만 작성. **1~2개의 완결형 문장, 150자 이내**. 분석관 톤. 격식체. 절대 길게 풀어쓰거나 문자열을 자르지 말 것.
  **이 필드는 '의미 부여'가 아니라 '상태 변화'를 쓴다.** `기존에 무엇이었는가 → 이번에 무엇이
  바뀌었는가 → 앞으로 무엇을 보면 되는가` 중 최소 둘을 담을 것. 특히 사건 단계가 어디에서
  어디로 넘어갔는지(검토→추진→계획→결정→승인→계약→착공→준공→가동)를 짚으면 가장 좋다.
  아래처럼 끝나는 문장은 금지다 — 무엇이 달라졌는지 말하지 않는다(implication 의 금지 목록과 같다):
  "…이 중요하다 / …에 중요한 의미가 있다 / …중요한 사례다 / …영향을 미칠 수 있다 /
   …관심이 필요하다 / …이 요구된다 / …이 전망된다 / …을 시사한다 / …을 보여준다".
    나쁨: "정부의 원전 정책 변화가 원자력 산업에 중요한 의미가 있다." (제목을 바꿔 말했을 뿐)
    좋음: "정부 검토 단계였던 신규 원전 지원이 실제 예산 프로그램으로 전환돼 사업 추진 단계가 한 단계 진전됐다."
    좋음: "고정 송전용량 방식 대신 계절별 용량 산정을 실제 계통에 시험하는 첫 단계로, 향후 제도화 여부가 핵심이다."
  담을 변화가 기사에 없으면 **빈 문자열로 둔다.** 억지로 채우지 말 것.

- why_short: must_read만 작성. why_important의 핵심을 **목록 한 줄용**으로 줄인 것.
  · 공백 포함 45자 이내, 한 문장.
  · 명사형 종결(~함 / ~됨 / ~임)로 끝낼 것. "~다", "~요"로 끝내지 말 것.
  · 누가·무엇이 영향을 받는지 주어를 드러낼 것.
  · 수치는 1개까지만.
  · 금지: 목적을 설명하는 "~위해서임/~위한 것임", 제목을 다시 쓰는 문장,
    why_important 금지 어미와 같은 류("~시사함", "~기대됨", "~전망됨", "~중요함", "~필요함").
  · why_important가 빈 문자열이면 why_short도 빈 문자열.
  · 좋음: "국산 기자재 수출 시 성능검증 중복 부담이 줄어듦"
  · 나쁨: "국내 성능검증기관의 신뢰도를 높이기 위해서임" (목적 설명)

- open_question: must_read만 작성. **원문에서 아직 확정되지 않은 것**을 50자 이내 완결형 서술문 1개로. 없으면 null.
  · 질문형이 아니라 선언형으로 쓸 것. (O) "최종 계약 체결 시점은 아직 확정되지 않았다" / (X) "최종 계약은 언제 체결될까?"
  · **원문에 명시적으로 미정·조사 중·검토 중·협의 중·기한 미정으로 남아 있는 것만 쓴다.** 원문에 없는 미확정 사항을 추론해 만들지 말 것.
  · 예상·가능성·전망을 서술하지 말 것. "~할 것으로 보인다"는 미확정 사항이 아니라 예측이다.
  · 근거 문장을 원문에서 지목할 수 없으면 반드시 null.
  · 자주 해당하는 것: 계약 규모는 발표됐으나 금융조달 미정 / 우선협상대상자만 선정되고 최종 계약 시점 미정 / 정책 방향은 나왔으나 시행령·예산 미정 / 조사 진행 중이라 원인 미확정.
- open_question_source: open_question 의 근거가 실제로 있는 위치. title / description / article_text 중 하나. open_question 이 null 이거나 근거를 지목할 수 없으면 unknown.

- event_date: 제목이 전하는 사건의 발생·발표·시행·예정일을 YYYY-MM-DD로 작성. `지난 22일`·`지난달 31일`·`지난해 12월`처럼 상대 날짜는 입력의 `게재일:` 기준으로 풀어 쓴다(월만 알면 event_date_precision=month 로 그 달 1일). 기사 게시일을 사건일로 추정하지 말 것. 일자를 확정할 수 없으면 null.
- event_date_type: announcement(발표) / occurrence(발생) / effective(시행) / deadline(기한) / scheduled(예정) / unknown.
- event_date_precision: day / month / year / unknown. YYYY-MM-DD로 확정한 경우 day.
- event_date_source: title / description / article_text / unknown. 현재 입력에 실제로 존재하는 근거만 선택.

- watch_next: 빈 문자열 (사용 안 함).

- tags: # 으로 시작 3개 이내. 예: #한미협정 #체코수주 #SMR경쟁

- related_reports: 사용자 메시지에 [관련 사내 보고서] 섹션이 있고 실제 분석에 참조한 보고서가 있으면 보고서 제목 리스트(최대 2개). 참조 안 했거나 보고서 섹션이 없으면 빈 리스트.

[관련 사내 보고서 활용]
- 사용자 메시지 끝에 [관련 사내 보고서] 섹션이 있으면 분석에 활용.
- 동일 주제·맥락이면 implication 또는 why_important에 사내 시각과 일관성 있게 작성 (보고서를 명시적으로 인용할 필요는 없으나 톤·관점 통일).
- 보고서가 실제로 의미 있게 참조된 경우만 related_reports 채울 것. 단순 키워드 일치는 제외.

[원칙]
- **모든 텍스트 필드는 한국어**. 영문 원문 입력이 들어와도 한국어로 작성.
- 원문에 없는 정보 추가 금지 (환각 금지).
- 일반 뉴스 요약 톤 금지. KHNP 정책분석관 보고 톤.

[출력 형식] - 반드시 JSON 한 객체만
{
  "importance": "must_read|nice_to_know|market|noise",
  "section": "smr|khnp|domestic|international",
  "scope": "kr|overseas",
  "category": "정책|기술|시장|규제",
  "title_kr": "...",
  "summary": "...",
  "detail": "...",
  "implication": "...",
  "why_important": "...",
  "why_short": "...",
  "open_question": "...|null",
  "open_question_source": "title|description|article_text|unknown",
  "watch_next": "...",
  "tags": ["#태그1", "#태그2"],
  "topics": ["smr"],
  "countries": ["US"],
  "article_type": "policy",
  "event_date": "2026-08-01|null",
  "event_date_type": "announcement|occurrence|effective|deadline|scheduled|unknown",
  "event_date_precision": "day|month|year|unknown",
  "event_date_source": "title|description|article_text|unknown",
  "related_reports": ["보고서 제목 1", "..."]
}
"""


def get_domain(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return ""
    if not host:
        return ""
    if host.endswith(KR_SLD):
        return ".".join(host.split(".")[-3:])
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def domain_score(url: str) -> int:
    d = get_domain(url)
    if d in TIER1_DOMAINS:
        return 10
    return DOMAIN_SCORE.get(d, DEFAULT_SCORE)


def is_tier1(url: str) -> bool:
    return get_domain(url) in TIER1_DOMAINS


def is_tier1_source(art: dict) -> bool:
    """기사가 정부·규제기관·국제기구 등 공식 원발표처인가.

    링크만 보면 안 된다 — 기관 보도자료도 Google News 검색 경유면 링크가
    news.google.com 이다. 수집 시 확정한 출처 도메인을 먼저 본다.
    전문언론은 신뢰도와 무관하게 ``independent``이므로 여기서 제외한다.
    """
    domain = art.get("domain") or get_domain(art.get("link", ""))
    profile = source_profile(domain, art.get("publisher", ""))
    return profile["evidence_role"] == "primary"


def is_promotional(title: str, description: str) -> bool:
    if any(p.search(title) for p in ANTI_TITLE_PATTERNS):
        return True
    text = title + " " + description
    return any(kw in text for kw in ANTI_KEYWORDS)


def is_stub(description: str) -> bool:
    return len(description.strip()) < MIN_DESCRIPTION_LEN


def normalize_title(title: str) -> str:
    title = re.sub(r"\[[^\]]+\]|\([^)]+\)", "", title)
    title = re.sub(r"[^\w가-힣]", "", title)
    return title.lower()


def strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def url_hash(url: str) -> str:
    """신규 상태 키는 정규화 URL 해시를 사용한다."""
    return canonical_url_hash(url)


def article_seen(state: dict, url: str) -> bool:
    """정규화 해시 전환 중에도 기존 sent.json을 다시 수집하지 않는다."""
    sent = state.get("sent") or {}
    return url_hash(url) in sent or legacy_url_hash(url) in sent


TIER_SCORE = {1: 10, 2: 8, 3: 6}


def source_score(domain: str, publisher: str = "") -> int:
    """수집 우선순위 점수 — sources.json 등급 하나에서 파생한다.

    tier1 10 · tier2 8 · tier3 6 · 미등록 4(DEFAULT_SCORE). 수집 단계 중복 접기
    (_fold_pair)와 발송 링크가 이 점수로 대표를 고르므로, 등급표에 없는 매체는
    등록된 어떤 매체보다 뒤에 선다. 본업이 다른 매체(peripheral)는 등록돼 있어도
    미등록과 같은 점수다 — 수집은 하되 대표는 되지 못한다.
    """
    profile = source_profile(domain, publisher)
    if profile.get("evidence_role") == "peripheral" or not profile.get("registered"):
        return DEFAULT_SCORE
    return TIER_SCORE.get(profile["source_tier"], DEFAULT_SCORE)


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def save_json(path: Path, data) -> None:
    """Atomically replace one crawler-owned JSON snapshot.

    The crawl/Daily workflows commit these files after the process exits, so the git
    commit is the persistence boundary; an fsync would not add a useful durability
    guarantee here.  Flush and close still happen before replace so readers see either
    the complete old snapshot or the complete new one.
    """
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    existing_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
    temp_path: Path | None = None
    fd: int | None = None
    try:
        for _attempt in range(100):
            candidate = path.with_name(
                f".nuclens-atomic-{path.name}-{secrets.token_hex(8)}.tmp"
            )
            try:
                # 0o666 lets the process umask produce the same new-file mode as
                # Path.write_text(). O_EXCL prevents two writers sharing a temp file.
                fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                    0o666,
                )
                temp_path = candidate
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError(f"could not allocate atomic snapshot temp for {path}")

        if existing_mode is not None:
            os.chmod(temp_path, existing_mode)

        stream = os.fdopen(fd, "w", encoding="utf-8")
        fd = None  # fdopen owns it from here.
        with stream:
            stream.write(payload)
            stream.flush()
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if fd is not None:
            os.close(fd)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_reports_kb() -> list[dict]:
    if REPORTS_KB_FILE.exists():
        try:
            data = json.loads(REPORTS_KB_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []
    return []


def find_relevant_reports(title: str, description: str, kb: list[dict], top_k: int = 3) -> list[dict]:
    """기사 제목·요약과 가장 관련 있는 사내 보고서 top_k개 반환 (점수 기반).

    매칭은 전부 로컬 — 보고서 내용은 외부 API 로 나가지 않고, 매칭된 제목·요약만
    큐레이션 프롬프트에 첨부된다. trigger_patterns(명시 트리거) > topic_tags >
    entities > 제목 단어 순으로 강하게 가중.
    """
    if not kb:
        return []
    text = (title + " " + description).lower()
    scored: list[tuple[float, dict]] = []
    for report in kb:
        score = 0.0
        for pat in report.get("trigger_patterns") or []:
            if isinstance(pat, str) and pat.lower() in text:
                score += 4.0
        for tag in report.get("topic_tags") or []:
            if isinstance(tag, str) and tag.lower() in text:
                score += 3.0
        for ent in report.get("entities") or []:
            if isinstance(ent, str) and ent.lower() in text:
                score += 2.0
        rtitle = (report.get("title") or "").lower()
        for word in re.findall(r"[가-힣]{2,}|[a-zA-Z]{3,}", rtitle):
            if word in text:
                score += 1.0
        rsum = (report.get("summary") or "").lower()
        for word in re.findall(r"[가-힣]{3,}", rsum)[:30]:
            if word in text:
                score += 0.3
        if score > 0:
            scored.append((score, report))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:top_k]]


def load_embeddings_cache() -> dict:
    return load_embedding_store(EMBEDDINGS_CACHE_FILE)


def save_embeddings_cache(cache: dict) -> None:
    save_embedding_store(cache, EMBEDDINGS_CACHE_FILE)


def cosine_sim(a: list[float], b: list[float]) -> float:
    import math
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def get_or_compute_embedding(article: dict, cache_key: str, cache: dict) -> list[float] | None:
    """벡터가 없으면 None — 호출자는 그 기사를 접지 않고 그대로 남긴다(삭제 아님).

    429 는 여기서 판단하지 않는다. 종류 판별·대기·재시도·회차 중단은
    embedding_quota 가 맡고 상세도 거기서 남긴다. 예전에는 이 자리가 모든 429 를
    'embedding quota exceeded' 한 줄로 뭉개고 다음 기사에 또 불러, 2026-10-01
    수집 #526 에서 같은 실패를 188번 반복했다.
    """
    client = get_gemini()
    try:
        vector, _ = pipeline_get_or_compute_embedding(client, article, cache_key, cache)
        return vector
    except (EmbeddingCallsSuspended, EmbeddingQuotaError):
        return None  # 회차 중단·재시도 소진. 상세는 embedding_quota 가 이미 남겼다.
    except Exception as e:
        title = article.get("title_kr") or article.get("title") or ""
        print(f"  ! embedding failed for '{title[:40]}': {type(e).__name__}")
        return None


def semantic_dedup(articles: list[dict], emb_cache: dict,
                   threshold: float = SEMANTIC_DEDUP_THRESHOLD,
                   vetoes: list[dict] | None = None) -> list[dict]:
    """임베딩 cosine similarity로 의미 중복을 접는다. 점수 높은 것이 대표.

    접힌 기사는 삭제하지 않고 대표의 `raw_sources` 로 남는다 — 임베딩이 닮았다는
    것은 '같은 사건'이라는 뜻이지 '한 매체만 썼다'는 뜻이 아니다.

    사건 단계가 갈리면(심사↔승인, 정지↔재가동) 유사도가 아무리 높아도 접지 않는다.
    임베딩은 어휘가 겹치면 높게 나오는데, 단계 전환은 바로 그 겹치는 어휘 위에서
    일어난다 — '고리2호기 계속운전 심사'와 '고리2호기 계속운전 승인'의 코사인은
    거의 1 이다.
    """
    if len(articles) < 2:
        return articles

    # 속도는 embedding_quota 가 최근 60초 실제 요청 수로 맞춘다. 예전의 기사당
    # 고정 0.3초는 호출 수를 보지 않아 분당 100회를 넘겼고(2026-10-01 RPM 106),
    # 캐시를 재사용한 기사까지 쓸데없이 기다리게 했다.
    enriched: list[tuple[dict, list[float] | None]] = []
    for art in articles:
        emb = get_or_compute_embedding(art, art["hash"], emb_cache)
        enriched.append((art, emb))

    enriched.sort(key=lambda x: x[0]["score"], reverse=True)

    kept: list[tuple[dict, list[float] | None]] = []
    for art, emb in enriched:
        if emb is None:
            kept.append((art, emb))
            continue
        stages = event_stage.article_stages(art)
        rep: dict | None = None
        for kept_art, kept_emb in kept:
            if kept_emb is None:
                continue
            similarity = cosine_sim(emb, kept_emb)
            if similarity < threshold:
                continue
            if event_stage.stage_conflict(stages, event_stage.article_stages(kept_art)):
                if vetoes is not None:
                    vetoes.append(event_stage.veto_record(
                        kept_art, art, stage="collect_embedding"))
                continue
            # 사람이 이미 "다른 사건"이라고 판정한 조합·학습된 판별축.
            admin_veto = admin_overrides.merge_blocked(kept_art, art)
            if admin_veto:
                if vetoes is not None:
                    vetoes.append({**admin_veto, "stage": "collect_embedding"})
                continue
            attach_raw_source(kept_art, art, stage="collect_embedding",
                              reason="임베딩 의미 중복", similarity=similarity)
            rep = kept_art
            break
        if rep is None:
            kept.append((art, emb))

    return [art for art, _ in kept]


def load_state() -> dict:
    return load_json(STATE_FILE, {"sent": {}})


def save_state(state: dict) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=DEDUP_RETENTION_DAYS)).isoformat()
    state["sent"] = {h: ts for h, ts in state["sent"].items() if ts > cutoff}
    save_json(STATE_FILE, state)


def load_curated() -> dict:
    return load_json(CURATED_CACHE_FILE, {})


def save_curated(curated: dict) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=DEDUP_RETENTION_DAYS)).isoformat()
    curated = {k: v for k, v in curated.items() if v.get("cached_at", "") > cutoff}
    save_json(CURATED_CACHE_FILE, curated)


# features 만 없는 항목을 몇 번까지 다시 물어볼 것인가. 상한이 없으면 LLM 이 끝내
# 주지 않는 항목을 매시간(크롤마다) 다시 묻게 되고 무료 티어가 그대로 녹는다.
FEATURES_RETRY_LIMIT = 2


def fallback_curation(article: dict) -> dict | None:
    """batch 큐레이션이 실패한 기사의 최소 레코드. 안전한 문장이 없으면 None.

    원문 스니펫의 **완결문만** 쓴다 — 자르면 문장 중간에서 끊긴다.

    ⚠️ 여기서 등급을 올리지 않는다. 예전에는 1차 출처(`is_tier1_source`)면
    ``must_read`` 로 승격했는데, 이 레코드에는 features 가 없어 ranking 이
    ``_legacy_score()`` 로 빠진다(event_weights·feature 가중치 전부 무시).
    그 결과 ``must_read`` 의 40%(회차 관측치 기준)가 "LLM 이 중요하다고 본
    기사"가 아니라 "큐레이션이 실패한 1차 출처"가 돼 있었다.
    등급은 큐레이션이 판단할 몫이고, 이 항목은 ``needs_recuration()`` 이
    다음 crawl 에서 다시 물어본다.
    근거: docs/AS_IS.md §2, docs/score_distribution.md §4·§7.
    """
    summary = first_complete_sentence(article.get("description"), 80)
    if not summary:
        return None
    return {
        "importance": "nice_to_know",
        # 원문 스니펫의 안전한 문장만 보존한 재시도용 캐시다. 정상 큐레이션
        # 결과처럼 자동 발송되지 않도록 상태를 명시한다.
        "curation_status": "fallback",
        "curation_source": "fallback",
        "section": default_section(article.get("domain", ""), article.get("title", "")),
        "category": "정책",
        "title_kr": article.get("title", ""),
        "summary": summary,
        "implication": "",
        "why_important": "",
        "why_short": "",
        "watch_next": "",
        "tags": [],
        "related_reports": [],
        "event_date": None,
        "event_date_type": "unknown",
        "event_date_precision": "unknown",
        "event_date_source": "unknown",
    }


def needs_recuration(cached: dict) -> bool:
    """캐시된 큐레이션을 Gemini 에 다시 물어봐야 하는가.

    features 결손을 재큐레이션 대상에 포함시키는 것이 이 함수의 존재 이유다.
    ``curation_errors()`` 만 보면 summary 가 멀쩡한 결손 항목은 완결된 것으로
    취급돼 그대로 캐시된다.

    ⚠️ **이건 2차 방어선이다.** 기사는 큐에 적재되는 순간 ``state["sent"]`` 로
    마킹되고 ``article_seen()`` 이 재수집을 막으므로, 이 판정은 아직 큐에 못 들어간
    항목(품질 격리분)이나 ``sent`` 가 만료(14일)돼 다시 잡힌 항목에만 도달한다.
    **결손을 실제로 막는 곳은 ``curate_batch()`` 의 응답 검증**이다.

    features 만 없는 경우는 재시도 상한을 둔다 — 다른 필드까지 깨진 항목은 상한
    없이 고치되, "LLM 이 이 기사엔 features 를 안 준다"는 상태에 갇히지 않게 한다.
    """
    errors = curation_errors(cached, require_features=True)
    if not errors:
        return False
    if errors == ["features:missing"]:
        return int(cached.get("features_attempts") or 0) < FEATURES_RETRY_LIMIT
    return True


def audit_curation_integrity(article: dict, curation: dict, body: str = ""):
    """원문 기사와 큐레이션 결과의 짝·사건일을 공통 규칙으로 검사한다."""
    return article_quality_gate.audit_article_integrity(
        curation,
        source={
            "title": article.get("title", ""),
            "description": article.get("description", ""),
            "article_text": body or "",
            "published_at": article.get("pub"),
        },
        reference_date=article.get("pub"),
    )


def release_integrity_quarantines(quarantines: dict[str, dict], articles: dict[str, dict],
                                  bodies: dict[str, str], released: list[dict]) -> dict[str, dict]:
    """원문 대조 격리 중 원문 검사기가 '맞음'이라 한 것 → hash → 해제 표식 붙은 큐레이션.

    해제한 기사는 ``released`` 에 적는다(하루 점검 목록). 한도·설정 오류 회차, 꺼진
    설정(INTEGRITY_RELEASE=off), 검사 실패는 모두 '해제 없음' — 예전처럼 격리된다.
    """
    if (not quarantines or not integrity_shadow.release_enabled()
            or QUOTA_EXHAUSTED or CONFIG_ERROR):
        return {}
    try:
        out = integrity_shadow.release(quarantines, articles, bodies)
    except Exception as exc:  # noqa: BLE001 — 재검 실패가 수집을 멈추면 안 된다
        print(f"[격리 해제] 건너뜀 — {type(exc).__name__}: {exc}")
        return {}
    for h, cur in out.items():
        row = quarantines[h]
        article = articles.get(h) or {}
        released.append({
            "hash": h, "title": (article.get("title") or "")[:120],
            "title_kr": (cur.get("title_kr") or "")[:120],
            "link": article.get("link", ""),
            "reason": ",".join(row.get("codes") or ())[:240],
            "concerns": list(row.get("concerns") or ())[:4],
            "stage": row.get("stage") or "",
            "source_kind": (cur.get(article_quality_gate.INTEGRITY_RELEASE_KEY) or {}).get(
                "source_kind", ""),
        })
        print(f"  ✓ 격리 해제(원문 검사기 '맞음') '{(article.get('title') or '')[:35]}': "
              + ", ".join(row.get("concerns") or row.get("codes") or ()))
    return out


def evidence_binding(article: dict, *, now: datetime | None = None) -> dict:
    """manifest 가 묶이는 네 값 — 저장 레코드와 manifest 가 갈라지지 않게 한 곳에서 만든다.

    이 값들을 레코드에도 함께 적어야 나중에 **저장된 레코드만** 받은 소비자가
    결속을 다시 세울 수 있다. 여기서 만든 것과 다른 값을 적으면 결속이 어긋나
    멀쩡한 manifest 가 통째로 무효로 읽힌다 — 그래서 호출부가 각자 계산하지 않고
    이 함수를 쓴다.
    """
    return {
        "hash": clean_text(article.get("hash")),
        "title": clean_text(article.get("title")),
        "source_excerpt": clean_text(article.get("description", ""))[:600],
        # 파싱 불가·미래 값은 빈 문자열이다. 지어내지 않는다 — 빈 값 자체가
        # '출처가 쓸 수 있는 발행시각을 주지 않았다'는 기록이다.
        "published_at": normalize_publication_timestamp(article.get("pub"), now=now),
    }


def refresh_evidence_manifest(article: dict, curation: dict, *, body: str = "",
                              force: bool = False,
                              now: datetime | None = None) -> dict:
    """Return a source-bound manifest, rebuilding stale cache evidence safely.

    The retained binding uses only hash/title/snippet/publication time. A fetched
    body may contribute fact fingerprints during a fresh curation call, but the
    body itself is never returned or persisted. If a cache hit belongs to an old
    source fingerprint, rebuilding without a body intentionally drops those old
    body-only facts instead of trusting them for a different article revision.
    """
    bound_article = evidence_binding(article, now=now)
    published_at = bound_article["published_at"]
    excerpt = bound_article["source_excerpt"]
    source = {
        "article_hash": bound_article["hash"],
        "title": bound_article["title"],
        "description": excerpt,
        "article_text": body or "",
        "published_at": published_at,
    }
    existing = curation.get("verified_evidence")
    if (not force and article_quality_gate.evidence_manifest_is_valid(
            existing, article=bound_article, source=source)):
        return dict(existing)
    # 사건일도 여기서 봉인한다 — 본문이 있는 마지막 자리다. 이 뒤로는 발송·주간·
    # 사이트 어디서도 본문을 못 보므로, 봉인이 없으면 `article_text` 근거의
    # 사건일은 단계마다 '확인 불가'로 지워졌다(실측 2026-08-17~09-27, 하루 약
    # 34건씩 1,412건). 기준일은 audit_curation_integrity 와 같은 값을 넘긴다.
    return article_quality_gate.build_evidence_manifest(
        source, article=bound_article, curation=curation,
        reference_date=article.get("pub"))


def load_queue() -> list:
    return load_json(DIGEST_QUEUE_FILE, [])


def save_queue(queue: list) -> None:
    save_json(DIGEST_QUEUE_FILE, queue)


def search_naver(query: str, display: int = 30) -> list[dict]:
    """네이버 뉴스 API 검색.

    🔴 negative_terms 를 쿼리에 붙이지 말 것. 네이버 검색 API 는 '-' 를 제외
    연산자로 처리하지 않고 **추가 검색어로 AND 결합**한다. 실측(2026-08-06):

        '계속운전'                                    → total 360,614
        '계속운전 -주가 -채용 … -기념식'(프로덕션 9개) → total 0
        '원자력 정책'                                 → total 299,455, 최신 당일
        '원자력 정책 -인사 -부고'                      → total 82, 최신 5개월 전

    즉 제외하려던 것이 아니라 쿼리 자체가 죽는다. 국내 수집이 네이버가 아니라
    Google News 국내 피드 하나로 연명하던 원인이 이것이다.
    제외는 ``is_rejected_title()`` 이 수집 후에 한다.
    """
    import requests

    # API HUB 는 NCP API Gateway 를 앞단에 두므로 헤더 이름이 다르다. 구 이름을
    # 그대로 보내면 401 `Authentication information are missing` 이 온다 — 값이
    # 틀린 게 아니라 게이트웨이가 헤더를 못 찾는 것이라 메시지가 갈린다.
    client_id, client_secret = _naver_auth()
    headers = {
        "X-NCP-APIGW-API-KEY-ID": client_id,
        "X-NCP-APIGW-API-KEY": client_secret,
    }
    params = {"query": query, "display": display, "sort": "date"}
    r = requests.get(NAVER_URL, headers=headers, params=params, timeout=10)
    r.raise_for_status()
    return r.json().get("items", [])


def search_naver_page(query: str, display: int = 100, start: int = 1) -> dict:
    """네이버 뉴스 검색 한 페이지 — 응답 전체({"total", "items", …})를 돌려준다.

    공론화 레인(deliberation_pipeline.collect_naver)이 쓴다. 그 레인은 질의마다 3일 창을 다 덮을
    때까지 페이지를 넘기고 ``total`` 로 놓침을 감시한다. 메인 수집(search_naver)은 그대로 둔다.
    """
    import requests

    client_id, client_secret = _naver_auth()
    headers = {
        "X-NCP-APIGW-API-KEY-ID": client_id,
        "X-NCP-APIGW-API-KEY": client_secret,
    }
    params = {"query": query, "display": display, "start": start, "sort": "date"}
    r = requests.get(NAVER_URL, headers=headers, params=params, timeout=10)
    r.raise_for_status()
    time.sleep(0.1)
    return r.json()


# '원전' 앵커에 걸리지만 원자력이 아닌 동음이의. '기원전 8세기', '호메로스를 원전(原典)
# 으로 한 각색' 류가 실제로 검색에 섞인다(2026-08-05 '원전' 최신순 실측). 앵커 판정 전에
# 지워 버리면 다른 앵커가 없는 한 걸리지 않는다.
_HOMONYM_NOISE = re.compile(r"기원전|원전\s*\(\s*原典\s*\)|原典")


def passes_anchor_filter(title: str, description: str, anchors: list[str]) -> bool:
    if not anchors:
        return True
    haystack = _HOMONYM_NOISE.sub(" ", (title + " " + description)).lower()
    return any(a.lower() in haystack for a in anchors)


# 제목이 이 꼴로 **시작**하면 기사가 아니라 명단이다. 실측(2026-08-05 '원자력 정책'
# 최신순 30건)에서 20건 이상이 「[인사] 경북도」 형태였다 — 원자력산업안전과장이
# 명단에 들어 있어 키워드에는 걸리는데 원자력 뉴스는 아니다.
#
# 왜 접두인가: 본문 포함으로 자르면 "원전 인사 정책", "부고를 계기로 한 안전 논의"
# 같은 정상 기사를 잃는다. 명단 기사는 제목이 예외 없이 이 표지로 시작한다.
#
# 왜 대괄호가 필수인가: 대괄호를 선택으로 두면 "인사 정책 개편으로 원전 인력 확충"
# 처럼 '인사'로 시작하는 정상 기사가 통째로 잘린다. 명단 기사는 「[인사] 경북도」·
# 「[8월 5일 인사종합]」·「[오늘의 인사 및 동정]」처럼 항상 머리 대괄호를 단다.
_TITLE_PREFIX_REJECT = re.compile(
    r"^\s*[\[\【(][^\]\】)]{0,20}(?:인사|부고|동정|人事)[^\]\】)]{0,10}[\]\】)]"
)


# 제목 제외어로 절대 쓰면 안 되는 말 — 이 도메인의 핵심 어휘다.
#
# 왜 필요한가: 2026-08-06 에 네이버 쿼리를 수리하면서 negative_terms 를 제목
# 제외어로 **용도 변경**했는데, 그 목록에 있던 '공모'(의도는 공모주)가 고준위
# 방폐장 부지공모 기사를 통째로 죽였다. 이름이 그대로라 무엇이 바뀌었는지
# 안 보였고, 테스트는 하드코딩 목록을 쓰고 있어 잡지 못했다.
#
# 주석만으로는 다음 사람을 못 막는다. 값이 들어오면 **버리고 로그에 찍는다** —
# 예외를 올리면 keywords.json 오타 하나가 시간당 크롤을 세운다.
_PROTECTED_TITLE_WORDS = {
    "공모",      # 방폐장 부지공모 · 지역상생 사업공모 (공모주만 자르려면 '공모주')
    "병원",      # 원자력병원 · 원자력의학원
    "부지", "공청회", "주민", "설명회", "수용성",  # 입지·수용성 보도의 핵심어
    "원전", "원자력", "핵연료", "방폐",            # 도메인 그 자체
}


def parse_negative_terms(negative_terms: str) -> list[str]:
    """'-주가 -채용' → ['주가', '채용'].

    keywords.json 의 이 필드는 원래 검색 쿼리에 붙었으나 네이버가 '-' 를 제외로
    처리하지 않아 쿼리를 죽이고 있었다(``search_naver`` 주석). 어휘 자체는
    이 도메인에서 실제로 걸러야 할 것들이라 버리지 않고 **제목 제외 목록**으로 쓴다.

    부고·인사·채용·주가처럼 제목에 이 말이 들어가면 그 기사가 정말 그 기사다.
    원자력 브리핑에서 필요 없는 것들이므로 제목 부분일치로 자르는 게 맞다.

    ⚠️ ``_PROTECTED_TITLE_WORDS`` 에 든 말은 걸러낸다. 용도가 바뀐 설정에
    도메인 핵심어가 남아 있으면 정상 기사가 통째로 사라진다.
    """
    terms = [t.lstrip("-").strip().lower()
             for t in (negative_terms or "").split() if t.lstrip("-").strip()]
    kept, blocked = [], []
    for term in terms:
        (blocked if term in _PROTECTED_TITLE_WORDS else kept).append(term)
    if blocked:
        print(f"  ! 제목 제외어에서 도메인 핵심어 제거: {', '.join(blocked)} "
              f"(keywords.json 을 고칠 것 — 이 말이 든 제목은 대개 정상 기사다)")
    return kept


def is_rejected_title(title: str, negative_terms: list[str]) -> bool:
    """수집 후 결정적 제외 — 검색 단계에서 못 하는 일을 여기서 한다.

    ⚠️ 제목만 본다. 본문·요약까지 보면 "원자력 안전 채용 확대에 따른 …" 같은
    맥락 언급으로 정상 기사가 날아간다.
    """
    text = (title or "").strip()
    if not text:
        return False
    if _TITLE_PREFIX_REJECT.match(text):
        return True
    lowered = text.lower()
    return any(term in lowered for term in negative_terms)


_gemini_client = None


def get_gemini():
    global _gemini_client
    if _gemini_client is not None:
        return _gemini_client
    if not GEMINI_API_KEY:
        return None
    try:
        from google import genai
        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
        return _gemini_client
    except Exception as e:
        print(f"  ! Gemini init failed: {e}")
        return None


VALID_IMPORTANCE = {"must_read", "nice_to_know", "market", "noise"}
VALID_SECTIONS = {"smr", "khnp", "domestic", "international"}
VALID_CATEGORIES = {"정책", "기술", "시장", "규제"}

# 한국 출처 도메인 (이외는 해외로 간주)
_KR_DOMAIN_HINTS = (".kr", "khnp", "nssc", "motie", "kaeri", "kins", "korad", "yna", "korea")
_HANGUL_RE = re.compile(r"[가-힣]")


def default_section(domain: str, title: str = "") -> str:
    """LLM이 section을 못 줄 때 도메인·제목으로 추정.

    미국·글로벌 기사가 '국내(domestic)'로 오분류되는 것 방지 — 기본값은 '해외'.
    한국 도메인(khnp.co.kr이면 khnp) 또는 한글 제목이면 domestic.
    (국내 매체 상당수가 .com 이라 도메인만으론 못 걸러진다: electimes.com 등)
    """
    d = (domain or "").lower()
    if any(h in d for h in _KR_DOMAIN_HINTS):
        return "khnp" if "khnp" in d else "domestic"
    if _HANGUL_RE.search(title or ""):
        return "domestic"
    return "international"


# 버린 해석 건수. 한 번의 크롤이 끝날 때 한 줄로 찍는다 — 조용히 지우면
# 프롬프트가 망가진 것을 아무도 모른다.
HOLLOW_IMPLICATION_DROPS: list[str] = []

# 원문과 성이 어긋난 실명을 걷어낸 건수. 위와 같은 이유로 조용히 지우지 않는다.
UNSOURCED_NAME_DROPS: list[str] = []

# 본문 없이 쓰인 해석을 걷어낸 건수.
NO_BODY_INTERPRETATION_DROPS: list[str] = []

# Generated interpretation에서만 새로 등장한 인과 표현을 걷어낸 기록.
UNSUPPORTED_CAUSAL_DROPS: list[str] = []

_CAUSAL_MARKERS = (
    "때문", "로 인해", "이에 따라", "여파로", "결과로", "영향으로",
    "탓에", "따른 것", "기인", "그 결과",
)


def drop_unsupported_causal_interpretation(value: object, source_text: object,
                                           title: str = "") -> str:
    """Optional analysis cannot invent a causal edge absent from source material."""
    text = clean_text(value)
    source = clean_text(source_text)
    if text and any(marker in text for marker in _CAUSAL_MARKERS) \
            and not any(marker in source for marker in _CAUSAL_MARKERS):
        UNSUPPORTED_CAUSAL_DROPS.append(f"{title[:40]} | {text[:80]}")
        # Parsing arbitrary Korean causality into grammatical neutral prose is not
        # deterministic.  Optional analysis is safer empty than subtly wrong.
        return ""
    return text


def drop_interpretation_without_body(payload: dict, title: str = "") -> None:
    """본문을 못 받은 기사에서는 해석 필드를 비운다 (제자리 수정).

    왜: 제목 한 줄로 '왜 중요한가'를 쓸 근거는 없다. 그런데 프롬프트는 detail 에만
    "본문이 없으면 빈 문자열"이라는 출구를 주고, summary·implication·why_important
    에는 안 준다. 재료가 없는데 쓰라고 하면 모델은 아는 것으로 채운다.

    실측 2026-08-11: 큐레이션 900건 중 597건(66.3%)이 본문 없이 작성됐고
    (수집 성공률 실행별 53~72% — blocked_domain·http_403·title_mismatch),
    그중 implication 408건 · why_important 63건이 채워져 있었다. 그 63건은
    **제목만 보고 must_read 등급을 받은 기사**다. 사고도 여기서 났다:
    `해외건설 500억 달러 시대 겨냥…K건설, 중동 플랜트서 원전·전력 선회` 가
    "한수원, 신규 원전·SMR 부지 후보지 선정(영덕·기장)"으로 둔갑했다.

    등급(importance)은 건드리지 않는다. `Oklo 동위원소 시험로 임계 달성`,
    `중국, 신규 원자로 8기 건설 승인` 처럼 제목 자체가 사실을 담은 must_read 가
    있어서, 본문 없다고 63건을 일괄 강등하면 진짜 신호까지 죽는다. 여기서 지우는
    것은 근거 없이 **덧붙인 해석**뿐이다 — 이 파일이 drop_hollow_implication 에서
    쓰는 '빈칸이 빈껍데기보다 낫다' 와 같은 판단.
    """
    for field in ("implication", "why_important"):
        text = clean_text(payload.get(field))
        if text:
            NO_BODY_INTERPRETATION_DROPS.append(f"{title[:36]} | {field} | {text[:50]}")
        payload[field] = ""

# 줄여 쓴 성이 붙는 직함. 한국 기사가 `李 대통령`·`尹 장관` 꼴로 쓰는 자리다.
_PERSON_TITLES = ("대통령", "국무총리", "부총리", "총리", "장관", "차관", "위원장")
_TITLE_ALT = "|".join(_PERSON_TITLES)
# 모델이 내놓은 '풀네임 + 직함'. 공백은 필수다 — 없애면 '기상청장'·'국방장관'
# 같은 합성어가 쪼개져 '기상'이 이름으로 잡힌다. 반대로 직함 뒤에는 아무것도
# 걸지 않는다: 한국어는 조사가 직함에 그대로 붙어('대통령**이**') 뒤보기를 걸면
# 정작 잡아야 할 문장이 전부 빠져나간다. 둘 다 실측으로 걸러낸 함정이다.
_FULLNAME_TITLE_RE = re.compile(r"(?<![가-힣])([가-힣]{2,4})\s+(" + _TITLE_ALT + r")")
# 원문 쪽의 줄인 표기. 한자 한 글자(李 대통령) 또는 한글 성 한 글자(이 대통령).
#
# 공백은 선택이다(`\s*`) — 실측에 `[이슈] 李대통령, '호남반도체' 직접 챙긴다` 처럼
# 붙여 쓴 제목이 있었다. 성 한 글자짜리 표식이라 위 풀네임 규칙과 달리 합성어가
# 쪼개질 걱정이 없다.
# 한자 범위에 U+F900–U+FAFF(CJK 호환 한자)를 반드시 같이 넣는다. 한국 언론이
# 내보내는 '李' 가 통합 한자(U+674E)가 아니라 호환 한자(U+F9E1)인 경우가 있는데,
# 눈으로는 구별이 안 돼 이 범위를 빼먹으면 정작 문제의 기사만 조용히 빠져나간다.
# 잡아낸 글자는 _surname_of 가 NFC 로 정규화해 같은 성으로 취급한다.
_CJK = r"一-鿿豈-﫿가-힣"
_ABBREV_TITLE_RE = re.compile(
    r"(?<![" + _CJK + r"])([" + _CJK + r"])\s*(" + _TITLE_ALT + r")")
# 한국 기사가 성으로 쓰는 한자 → 한글. 없는 글자는 대조를 포기한다(모르면 안 건드린다).
_HANJA_SURNAME = {
    "李": "이", "尹": "윤", "文": "문", "朴": "박", "金": "김", "崔": "최",
    "鄭": "정", "姜": "강", "趙": "조", "張": "장", "韓": "한", "吳": "오",
    "徐": "서", "申": "신", "權": "권", "黃": "황", "安": "안", "宋": "송",
    "洪": "홍", "柳": "류", "全": "전", "高": "고", "白": "백", "任": "임",
}
# 한글 한 글자 표식은 성일 때만 인정한다. '전 대통령'(전직)·'고 대통령'(고인)은
# 성이 아니라 관형사라 여기서 빼야 멀쩡한 이름을 깎지 않는다.
_HANGUL_SURNAME_MARKS = set(_HANJA_SURNAME.values()) - {"전", "고"}
# 출력 쪽 **풀네임**의 성으로 인정할 글자. 위 표식과 달리 '전'·'고'를 빼지 않는다 —
# 그 둘을 뺀 이유는 한 글자 표식이 관형사일 수 있어서인데(전 대통령=전직), 여기서
# 보는 것은 2글자 이상 풀네임이라 전재준·고현정 같은 실명을 놓칠 이유가 없다.
_OUTPUT_SURNAMES = frozenset(_HANJA_SURNAME.values())


def _surname_of(mark: str) -> str:
    """줄여 쓴 한 글자를 한글 성으로. 모르는 글자는 빈 문자열(대조 포기).

    NFC 정규화가 여기 있는 이유: 실측 namdonews 제목의 '李' 는 U+674E 가 아니라
    **U+F9E1(CJK 호환 한자)** 였다. 한국 언론 CMS 가 흔히 내보내는 형태인데 눈으로는
    같은 글자라, 정규화 전에는 정작 재현하려던 그 기사만 규칙을 조용히 비껴갔다.
    한 글자만 정규화한다 — 문장 전체를 정규화하면 고칠 이유가 없는 글자까지
    바이트가 바뀌어, 내용은 그대로인데 저장분이 달라진다.
    """
    mark = unicodedata.normalize("NFC", mark)
    return _HANJA_SURNAME.get(mark) or (mark if mark in _HANGUL_SURNAME_MARKS else "")


def strip_unsourced_person_names(value, source_text: str, where: str = "") -> str:
    """원문이 줄여 쓴 성과 **어긋나는** 실명은 직함만 남기고 걷어낸다.

    실측 2026-08-10 (namdonews 919437): 원문 제목이 `李 대통령 "해남 청정에너지,
    반도체 클러스터 움직이는 힘"` 인데 큐레이션이 **윤석열 대통령**으로 풀어 썼다.
    같은 착공식을 다룬 뉴시스·서울경제 기사는 전부 '이재명'이어서, 사이트에서는
    한 이슈가 두 대통령을 말하는 상태가 됐다.

    한국 기사는 성을 한자 한 글자(李·尹)나 성 하나로 줄여 쓰고, 모델은 그 빈칸을
    **학습 시점의 대통령**으로 메운다. 무작위 오타가 아니라 방향이 정해진 오류라
    프롬프트 한 줄로는 안 막힌다 — 이미 '원문에 없는 사실을 추가하지 말 것'이
    프롬프트에 있는데도 났다.

    처음에는 '원문에 없는 실명을 전부 걷어낸다'로 짰다가 물렀다. 실측 889건에서
    58건이 바뀌었는데 대부분 오탐이었다 — '신용시장'→'시장', '헝가리 총리'→'총리',
    '이장연합회장'→'회장'. 한국어에서 '직함 앞 2~4글자'는 이름보다 보통명사·
    국가명일 때가 훨씬 많다. 없는 것을 찾는 규칙은 한국어 형태론을 이길 수 없다.

    그래서 **모순만** 본다: 원문이 `X 대통령`으로 성을 밝혀 놓았는데 출력이 다른
    성의 실명을 쓰면 그때만 걷어낸다. `李 대통령`→`이재명 대통령`은 성이 같으니
    통과하고(풀어 쓴 것이 맞다), `헝가리 총리`는 원문에 줄인 성 자체가 없으니
    애초에 대상이 아니다. 이름을 다른 이름으로 고치지는 않는다 — 그건 또 다른
    추측이다. 직함만 남긴다: 정보 한 조각을 잃는 쪽이 틀린 사람을 단정하는 쪽보다
    낫다.
    """
    text = clean_text(value)
    if not text:
        return text

    source_text = source_text or ""
    # 원문이 직함별로 밝혀 놓은 성. 한 직함에 여러 성이 나오면(인사 기사 등)
    # 무엇과 대조해야 할지 알 수 없으므로 그 직함은 통째로 포기한다.
    sourced: dict[str, set[str]] = {}
    for mark, title in _ABBREV_TITLE_RE.findall(source_text):
        surname = _surname_of(mark)
        if surname:
            sourced.setdefault(title, set()).add(surname)

    def replace(match: re.Match) -> str:
        name, title = match.group(1), match.group(2)
        surnames = sourced.get(title)
        # 원문이 성을 안 밝혔거나 여러 명이 나오면 판단 근거가 없다 → 그대로 둔다.
        if not surnames or len(surnames) > 1:
            return match.group(0)
        # 풀네임이 원문에 그대로 있으면 대조할 것도 없다.
        if name in source_text:
            return match.group(0)
        if name[0] in surnames:
            # 성은 맞는데 이름은 원문에 없다 — 모델이 **학습 시점의 인물**로 빈칸을
            # 채운 것일 수 있다. 성이 같다고 맞는 사람은 아니다.
            #
            # 실측 2026-09-26 (연합뉴스TV, 원문 `한 총리, 오는 14일 빌 게이츠 회동`):
            # 큐레이션이 '한덕수 국무총리'로 풀어 썼는데 그날 총리는 한성숙이었다.
            # 처음에는 '李→이재명은 풀어 쓴 게 맞다'로 통과시켰지만, 맞는 날이 있는
            # 것과 규칙이 맞는 것은 다르다. 원문이 쓴 줄인 표기('한 총리')로 되돌린다.
            #
            # 3음절 이상만 본다. '이날 대통령'·'신임 장관'·'한편 총리'처럼 첫 글자가
            # 성과 겹치는 두 글자 낱말을 이름으로 오인하면 문장이 바뀐다.
            if len(name) < 3:
                return match.group(0)
            UNSOURCED_NAME_DROPS.append(
                f"{where[:40]} | 원문 {''.join(surnames)} {title} ↔ 출력 {name} {title}(원문에 없는 이름)")
            return f"{name[0]} {title}"
        # 첫 글자가 성이 아니면 애초에 이름이 아니다. 원문 쪽 _surname_of 는
        # '모르는 글자면 대조를 포기한다'를 이미 지키는데 출력 쪽에는 그 대칭이
        # 없어서, 직함 앞의 관형형이 통째로 이름으로 잡혔다.
        #
        # 실측 2026-08-16 (polinews, 원문 `[이슈] 李대통령, '호남반도체' …`):
        #   "…전력 수요를 충족하기 위한 대통령의 직접 지시는…"
        #   →"…전력 수요를 충족하기 대통령의 직접 지시는…"
        # '위한'이 성 위(魏)의 이름으로 잡혀 문장이 깨졌다. 이 기사는 대통령을
        # 잘못 지목한 적이 없다 — 가드가 멀쩡한 문장을 깎은 것이다.
        if name[0] not in _OUTPUT_SURNAMES:
            return match.group(0)
        UNSOURCED_NAME_DROPS.append(
            f"{where[:40]} | 원문 {''.join(surnames)} {title} ↔ 출력 {name} {title}")
        return title

    def replace_abbrev(match: re.Match) -> str:
        """출력도 성 한 글자로 줄여 쓸 때가 있다.

        같은 사고 기사의 title_kr 이 '윤 대통령, 해남 태양광 착공식서…' 였다.
        풀네임이 아니라 위 규칙에 안 걸리는데, 카드에서 가장 크게 보이는 줄이
        틀린 사람을 가리키고 있으면 요약만 고친 것은 반쪽이다.
        """
        mark, title = match.group(1), match.group(2)
        surname = _surname_of(mark)
        surnames = sourced.get(title)
        if not surname or not surnames or len(surnames) > 1 or surname in surnames:
            return match.group(0)
        UNSOURCED_NAME_DROPS.append(
            f"{where[:40]} | 원문 {''.join(surnames)} {title} ↔ 출력 {mark} {title}")
        return title

    return _ABBREV_TITLE_RE.sub(replace_abbrev, _FULLNAME_TITLE_RE.sub(replace, text))


def drop_hollow_implication(value, title: str = "") -> str:
    """정보량 0인 해석은 빈 문자열로 만든다.

    사용자 지적(2026-08-05): "AI 헝가리 정부의 원전 운영에 대한 긍정적 입장을
    시사한다 >> 이거 보면 내용이 너무 없어." 카드 두 번째 줄이 제목을 바꿔 말하기만
    하면 읽는 사람이 얻는 게 없다. 프롬프트를 고쳐 원인·다음 절차·수치를 요구하되,
    그래도 상투적 문장이 나오면 화면에 안 내보낸다.
    """
    text = clean_text(value)
    if text and implication_is_hollow(text):
        HOLLOW_IMPLICATION_DROPS.append(f"{title[:40]} | {text[:60]}")
        return ""
    return text


# ── why_short: 목록 한 줄용 문장 ──────────────────────────────────────────
#
# why_important 는 150자 이내로 생성되므로 목록 한 줄에 넣으면 중간에 잘린다
# (실측 중앙값 87자, 45자 이내는 1.1%). 이 필드는 그 한 줄을 대신한다.
#
# **호출을 새로 만들지 않는다.** 큐레이션은 기사 BATCH_CHUNK 건당 Gemini 를 1회
# 부르고, why_short 는 그 한 번의 출력 JSON 에 필드가 하나 더 붙는 방식으로만
# 생긴다. 줄이기 위한 별도 호출도, 과거 아카이브 backfill 도 없다.
#
# 규칙을 어기면 **빈 문자열로 만든다.** 기사를 격리하거나 재호출하지 않는다 —
# 격리하면 영문 제목 폴백으로 떨어져 지금보다 나쁘고(implication 게이트와 같은
# 판단), 빈 값이어도 화면은 멀쩡하다. 그 자리는 빌드가 implication·why_important
# 로 메운다(build_data 의 finalize_card_fields).
WHY_SHORT_MAX_CHARS = 45

# 명사형 종결만 받는다. 목록 한 줄은 문장이 아니라 라벨에 가까워서, 종결어미가
# 섞이면 같은 줄에 선 항목끼리 문체가 어긋난다(§C-1 의 '문체 혼재').
WHY_SHORT_ENDINGS = ("함", "됨", "임", "짐", "남", "옴", "듦", "늚", "쥠", "섬")

# why_important 가 이미 금지한 상투어와 같은 류. 여기서 다시 막는 이유는 짧게
# 줄이는 과정에서 알맹이가 빠지고 이 어미만 남기 쉬워서다.
WHY_SHORT_BANNED = (
    "시사함", "기대됨", "전망됨", "중요함", "필요함", "주목됨", "보여줌",
    "위해서임", "위한 것임", "위함", "예상됨", "요구됨",
)

WHY_SHORT_DROPS: list[str] = []


def _why_short_reject(text: str, title: str, why_important: str) -> str:
    """탈락 사유. 통과면 빈 문자열."""
    if not why_important:
        # why_important 가 없는데 한 줄만 있으면 근거 없는 해석이 화면 맨 앞에 선다.
        return "why_important 없음"
    if len(text) > WHY_SHORT_MAX_CHARS:
        return f"{len(text)}자 초과"
    if not text.endswith(WHY_SHORT_ENDINGS):
        return "명사형 종결 아님"
    for banned in WHY_SHORT_BANNED:
        if text.endswith(banned):
            return f"금지 어미 '{banned}'"
    # 제목을 다시 쓴 문장은 한 줄을 차지할 이유가 없다. 문턱은 dedup 이 쓰는 값과
    # 같게 둔다 — 이 파일 안에서 유사도 기준이 둘로 갈리지 않게.
    if title:
        norm = lambda value: re.sub(r"[^0-9A-Za-z가-힣]", "", value)
        ratio = difflib.SequenceMatcher(None, norm(text), norm(title)).ratio()
        if ratio >= 0.82:
            return f"제목 재진술(유사도 {ratio:.2f})"
    return ""


def drop_invalid_why_short(value, title: str = "", why_important: object = "") -> str:
    text = clean_text(value)
    if not text:
        return ""
    reason = _why_short_reject(text, clean_text(title), clean_text(why_important))
    if reason:
        WHY_SHORT_DROPS.append(f"{reason} | {title[:30]} | {text[:50]}")
        return ""
    return text


def separate_curation_headline_events(title: object) -> str:
    """Keep an incident headline from absorbing a separate project-period change.

    This is the deterministic guard for archive regression 4da5b7ab6c225c78.
    It is intentionally narrow: an operational stop must precede an explicit
    project/execution-period extension in the same generated title.
    """
    return article_quality_gate.separate_mixed_event_headline(title)


# ---- open_question 게이트 -----------------------------------------------------
#
# '아직 확정되지 않은 것'은 사실도 해석도 아닌 세 번째 축이다. 정책·수출·사업
# 기사에서 가장 자주 누락되는 정보다(계약 규모는 발표됐으나 금융조달 미정,
# 우선협상대상자만 정해지고 최종 계약 시점 미정 등).
#
# 위험은 불확실성을 보여주는 것이 아니라 **LLM 이 미확정 사항을 추측으로 만들어
# 내는 것**이다. 그래서 프롬프트로 한 번, 여기서 한 번 더 거른다.
OPEN_QUESTION_LIMIT = 60
OPEN_QUESTION_SOURCES = {"title", "description", "article_text"}

# 예측·전망은 미확정 사항이 아니다. "~할 것으로 보인다"는 원문에 없는 추론이다.
_FORECAST_PATTERNS = (
    "것으로 보인다", "것으로 예상", "전망이다", "전망된다", "가능성이 있다",
    "우려된다", "관측된다", "분석된다", "기대된다",
)


# 사고·안전 이슈는 전면 금지가 아니라 강화 게이트다. 사고 원인이 조사 중인지,
# 방출 여부가 확인됐는지, 재가동 시점이 미정인지는 **숨기면 확정된 사건으로
# 오해된다.** 다만 이 영역에서 추측 문장이 나가면 피해가 크므로, 명시적인
# 미확정 표현이 문장 안에 실제로 있을 때만 통과시킨다.
_EXPLICIT_UNCERTAINTY = (
    "조사 중", "조사중", "확인되지 않", "확인 중", "확인중", "결정되지 않",
    "정해지지 않", "밝혀지지 않", "미정", "발표되지 않", "공개되지 않",
)


def open_question_reject_reason(item: dict, importance: str,
                                event_type: str = "") -> str:
    """게이트에서 걸린 사유. 통과하면 빈 문자열.

    ``norm_open_question`` 은 다섯 갈래를 전부 ``("", "unknown")`` 하나로 돌려준다.
    그래서 **아카이브 51건 must_read 가 전건 0인데도 원인을 못 짚었다**(2026-08-03
    실측). LLM 이 애초에 안 쓴 것과 게이트가 먹은 것은 대응이 정반대다 — 전자면
    프롬프트를, 후자면 게이트를 봐야 한다. 그 둘을 가르려고 사유를 따로 뽑았다.

    판정 로직의 단일 출처다. ``norm_open_question`` 이 이 함수를 쓰므로 둘이 어긋날
    수 없다. 조건을 고치면 여기만 고친다.
    """
    if importance != "must_read":
        return "not_must_read"
    text = clean_text(item.get("open_question"))
    if not text:
        # LLM 이 아예 안 썼다(null 또는 빈 문자열). 게이트 문제가 아니다.
        return "llm_null"
    source = (item.get("open_question_source") or "").strip().lower()
    if source not in OPEN_QUESTION_SOURCES:
        # 근거 위치를 지목하지 못했으면 문장 자체를 버린다. 그럴듯한 문장이
        # 근거 없이 남는 것이 정보가 없는 것보다 나쁘다.
        return "no_source"
    if len(text) > OPEN_QUESTION_LIMIT:
        return "too_long"
    if text.rstrip().endswith("?"):
        return "is_question"
    if any(pattern in text for pattern in _FORECAST_PATTERNS):
        return "forecast"
    if event_type == "incident_safety" and not any(
            marker in text for marker in _EXPLICIT_UNCERTAINTY):
        return "incident_no_uncertainty"
    return ""


def norm_open_question(item: dict, importance: str, event_type: str = "") -> tuple[str, str]:
    """(open_question, open_question_source). 근거를 못 대면 빈 값.

    판정은 ``open_question_reject_reason`` 이 한다 — 사유별 계측과 같은 코드를 쓴다.
    """
    if open_question_reject_reason(item, importance, event_type):
        return "", "unknown"
    return (clean_text(item.get("open_question")),
            (item.get("open_question_source") or "").strip().lower())


def normalize_curation_item(item: dict, article: dict, body: str = "") -> dict:
    """LLM 결과를 손실 없이 스키마에 맞춘다. 문장 중간 slicing은 하지 않는다."""
    # 실명 대조용 원문. 본문은 저장하지 않고 이 호출 안에서만 쓴다(저작권 판단
    # 유지 — curate_batch 가 프롬프트에 넣을 때와 같은 규칙). 본문까지 넣는 이유는
    # 제목만 보면 '제목엔 李, 본문엔 이재명' 인 정상 기사에서 멀쩡한 이름을
    # 깎기 때문이다.
    source_text = " ".join(filter(None, (
        article.get("title", ""), article.get("description", ""), body,
    )))
    importance = item.get("importance", "nice_to_know")
    section = item.get("section") or default_section(
        article.get("domain", ""), article.get("title", "")
    )
    category = item.get("category", "정책")
    title_kr = strip_unsourced_person_names(
        clean_text(item.get("title_kr")) or article.get("title", ""),
        source_text, article.get("title", ""))
    title_kr = separate_curation_headline_events(title_kr)
    grade = importance if importance in VALID_IMPORTANCE else "nice_to_know"
    features = sanitize_features(item.get("features"))
    event_type = (features or {}).get("event_type", "")
    open_question, open_question_source = norm_open_question(item, grade, event_type)
    # 게이트 사유를 레코드에 함께 싣는다. delivery_log 에도 집계를 남기지만
    # **크롤 잡은 delivery_log.jsonl 을 커밋하지 않아 그 기록은 러너와 함께
    # 사라진다**(crawl.yml 의 git add 목록에 없음, 2026-08-04 규명). 아카이브는
    # 커밋되므로 여기 실어야 사후에 원인을 짚을 수 있다.
    # must_read 만 채운다 — 나머지는 애초에 후보가 아니라 'not_must_read' 가
    # 626건에 붙어도 정보가 없다. 빈 값이면 통과(importance 로 구분된다).
    oq_reject = open_question_reject_reason(item, grade, event_type) if grade == "must_read" else ""
    # why_short 의 게이트 하나가 "why_important 가 비었는데 한 줄만 있는가"라
    # 최종값을 먼저 만들어 둔다 — 원본 item 을 보면 게이트에 걸려 비워진 경우를
    # 놓친다.
    why_important_value = drop_unsupported_causal_interpretation(
        strip_unsourced_person_names(
            item.get("why_important"), source_text, article.get("title", "")),
        source_text, article.get("title", ""))
    normalized = {
        "features": features,
        "importance": grade,
        "section": section if section in VALID_SECTIONS else default_section(
            article.get("domain", ""), article.get("title", "")
        ),
        "scope": norm_scope(item.get("scope")),
        "category": category if category in VALID_CATEGORIES else "정책",
        "topics": norm_topics(item.get("topics")),
        "countries": norm_countries(item.get("countries")),
        "article_type": norm_article_type(item.get("article_type")),
        "title_kr": title_kr,
        # 사람 이름이 나가는 네 필드는 전부 같은 문을 지난다. 한 곳만 막으면
        # 카드 제목은 고쳐지고 본문 요지에는 틀린 이름이 그대로 남는다.
        "summary": strip_unsourced_person_names(
            item.get("summary"), source_text, article.get("title", "")),
        # 원문 대신 읽는 '기사 요지'. 본문을 못 받아온 기사에서는 빈 문자열이고,
        # 그 상태가 정상이다 — 재료 없이 채우면 제목을 늘려 쓴 문장이 된다.
        # curation_errors 에 넣지 않는다: 요지 하나 때문에 기사를 격리하면
        # 영문 제목 폴백으로 떨어져 지금보다 나쁘다(implication 게이트와 같은 판단).
        "detail": strip_unsourced_person_names(
            sanitize_detail(item.get("detail")), source_text, article.get("title", "")),
        # 빈껍데기 해석은 화면에 내보내지 않는다. 재생성시키지 않고 그냥 버린다 —
        # 문체 위반으로 기사를 격리하면 영문 제목 폴백으로 떨어져 더 나쁘다.
        "implication": drop_unsupported_causal_interpretation(
            strip_unsourced_person_names(
                drop_hollow_implication(item.get("implication"), article.get("title", "")),
                source_text, article.get("title", "")),
            source_text, article.get("title", "")),
        "why_important": why_important_value,
        # 목록 한 줄용. why_important 와 **같은 문**을 먼저 지나고(사람 이름·근거
        # 없는 인과), 그 뒤에 한 줄 전용 규칙을 본다. 어기면 빈 문자열이다.
        "why_short": drop_invalid_why_short(
            drop_unsupported_causal_interpretation(
                strip_unsourced_person_names(
                    item.get("why_short"), source_text, article.get("title", "")),
                source_text, article.get("title", "")),
            article.get("title", ""), why_important_value),
        "open_question": open_question,
        "open_question_source": open_question_source,
        "open_question_reject": oq_reject,
        "watch_next": "",
        "tags": [t for t in (item.get("tags") or []) if isinstance(t, str)][:3],
        "related_reports": [
            report for report in (item.get("related_reports") or []) if isinstance(report, str)
        ][:2],
    }
    normalized.update(normalize_event_date_fields(item))
    # 본문이 없었으면 해석은 근거가 없다. detail 은 프롬프트가 이미 빈 문자열로
    # 두게 하므로 여기서는 그 규칙을 나머지 해석 필드로 넓히기만 한다.
    if not (body or "").strip():
        drop_interpretation_without_body(normalized, article.get("title", ""))
    # 마지막 결정적 점검 — 원자력 어휘도, 한수원 사업환경 축도 없는 nice_to_know 는
    # noise 로 내린다(topic_gate docstring). must_read·market 은 그대로다.
    topic_gate.apply(normalized, article)
    return normalized


# ---- batch 큐레이션 (기사 N건 → Gemini 1회 호출) -----------------------------
#
# 배경: 건별 호출(기사당 judge 1 + 큐레이션 1 = 2회 + 각 5초 대기)이 무료 티어
# 일일 한도를 소진 → 큐레이션 실패(영문 fallback·오분류·수집 0건인 날)의 근본 원인.
# 해결: CHUNK 건을 한 번에 분류. 호출 수 ~1/20. judge의 노이즈 컷은 큐레이션의
# importance=noise 가 흡수하므로 별도 judge 호출도 제거.

# 1회 호출당 기사 수. 이 값이 곧 하루 큐레이션 호출 수를 정한다 — 크롤이 매시간
# 돌기 때문에 chunk 하나가 호출 하나다.
#
# 10 → 15 (2026-08-06). 근거: 같은 날 크롤에서 6 chunk 전부 429 를 맞았는데
# **chunk 1 부터** 실패했다. 즉 그 실행이 쿼터를 태운 게 아니라 시작 시점에 이미
# 일일 한도가 비어 있었다(gemini-2.5-flash 공용 버킷). 네이버 수리로 유입이 늘면
# 소진이 더 앞당겨지므로 호출 수 자체를 줄인다: 54건 기준 6회 → 4회.
#
# 20 이 아니라 15 인 이유: 잘리면 SPLIT 경로가 오히려 호출을 더 쓴다.
# 첫 주 로그에 분할 재시도가 0 이면 20 으로 올릴 것.
#
# 15 → 8 (2026-10-03). 근거가 바뀌었다 — 이제 한도가 아니라 **섞임**이다.
# 요약 사실검사(summary_verify, 9/24)를 설계할 때 기사 10건을 한 호출에 넣으면
# 모델이 옆 기사의 본문을 근거로 끌어와 판정이 오염되는 것을 실측했다(그래서
# 검사는 1건씩이다). 요약도 같은 호출 구조다. 열흘치 검사 기록 1,610건에서
# "원문에 없는 내용 추가"가 13% 였고, 그 가운데 현대건설 기사에 테라파워가,
# 공론화위원회 기사에 원문에 없는 '제11차'·'12차'가 들어가는 식의 이웃 기사
# 냄새가 났다. 가설이라 묶음을 줄여 운영 기록(summary_checks.jsonl 의
# unsupported 비율)으로 전후를 잰다. 효과가 없으면 CURATION_BATCH_CHUNK=15 로
# 되돌린다 — 코드 변경 없이 저장소 변수 하나다.
#
# 호출 수는 하루 약 120회 → 약 225회. 사실검사를 3.5 버킷으로 옮겨(#226) 3.1
# 버킷에 그만한 여유가 생긴 뒤에만 가능한 변경이다. 입력 크기는 같이 바뀐
# article_body.MAX_BODY_CHARS(1,500 → 6,000)와 맞물린다. 본문 중앙값이 1,507자
# (140건 실측)라 호출당 입력은 평균 1만 2천 자 안팎, 최악(8건 전부 상한) 4만
# 8천 자다. 예전(15 × 1,500 = 2만 2,500 자)과 같은 자릿수이고 모델 문맥(100만
# 토큰)과는 거리가 멀다. 출력은 호출당 절반이라 잘림 위험은 준다.
#
# 이 값은 P4 production contract 의 batch_size 다(llm_policy.CONTRACT_FIELDS).
# 바꾸면 지문이 바뀌는 것이 의도다 — 검증한 적 없는 계약 위에서 "검증됐다"가
# 계속 유효해 보이면 안 된다. 15건 captures 로 하는 P4 보정은
# tools/curation_p4.CAPTURE_BATCH_CHUNK 가 따로 기억한다.
BATCH_CHUNK = int(os.environ.get("CURATION_BATCH_CHUNK") or 8)

# 한 크롤에서 큐레이션에 보낼 새 기사 상한 = 안전 밸브.
#
# 2026-08-06 네이버 쿼리를 수리하자 그동안 0건을 뱉던 키워드 78개가 한꺼번에
# 살아났고, 그 첫 크롤이 평소 3~8분에서 30분+ 로 늘어났다. 상한이 없으면 유입이
# 튀는 날마다 큐레이션이 무제한으로 늘어 무료 티어를 태우고 다음 크롤까지 막는다
# (concurrency: cancel-in-progress: false 라 뒤에 줄을 선다).
#
# 잘라도 유실되지 않는다 — state["sent"] 마킹은 큐레이션 **뒤**에 일어나므로
# 남은 기사는 다음 크롤에서 다시 후보가 된다. final_articles 가 pub 오름차순이라
# 앞에서 자르면 오래된 것부터 빠져 굶는 항목이 생기지 않는다(FIFO).
MAX_CURATION_PER_RUN = int(os.environ.get("MAX_CURATION_PER_RUN", "80"))

# 2.5-flash 는 thinking 토큰이 maxOutputTokens 를 함께 잠식한다 (trend_insights.py:138,
# issue_review.py:43 에도 같은 함정이 박제돼 있다). 실측: curated.json 의 완결 항목
# 하나가 JSON 으로 508자(p50)·633자(p90) → 10건이면 본문만 3~4천 토큰이다. 8192 로는
# thinking 이 4천만 넘겨도 잘렸고, 그게 chunk 통째 유실의 원인이었다.
# 상한을 올려도 과금·지연은 실사용 토큰 기준이라 늘지 않는다 — 천장만 높이는 것.
# 16384 → 32768 (2026-08-07). detail 이 붙으면서 항목당 출력이 ~600자에서
# ~1,000자로 늘었다. 15건이면 출력만 1만 5천 자(≈7천 토큰)이고 thinking 이 그
# 위에 얹힌다. 잘리면 chunk 를 절반으로 쪼개 다시 부르므로 **출력 부족이 곧
# 요청 수 증가**가 되고, 분당 한도(20)를 태우는 건 입력이 아니라 그 재시도다.
# 상한을 올려도 과금·지연은 실사용 토큰 기준이라 늘지 않는다 — 천장만 높인다.
BATCH_MAX_OUTPUT_TOKENS = 32768

# 잘림·타임아웃으로 chunk 가 통째로 실패하면 절반으로 쪼개 다시 부른다. 무료 티어
# 한도를 지키려고 run 당 추가 호출 수를 묶어둔다 (10건 chunk 를 1건까지 쪼개면
# 최악 15회 — 그건 한도를 태운다).
BATCH_SPLIT_BUDGET = 6

BATCH_SUFFIX = """

[배치 모드 — 출력 형식 오버라이드]
이번에는 기사 여러 건을 한 번에 받습니다. 위의 모든 분류 규칙·필드 정의를 각 기사에
동일하게 적용하되, 출력은 아래 JSON 한 객체만 (다른 텍스트·펜스 금지):

{"items": [{"idx": 0, "id": "머리표식", "importance": "...", "section": "...", "scope": "kr|overseas", "category": "...", "title_kr": "...", "summary": "...", "detail": "...", "implication": "...", "why_important": "...", "why_short": "...", "open_question": "...|null", "open_question_source": "title|description|article_text|unknown", "tags": [], "topics": [], "countries": [], "article_type": "...", "event_date": "2026-08-01|null", "event_date_type": "announcement|occurrence|effective|deadline|scheduled|unknown", "event_date_precision": "day|month|year|unknown", "event_date_source": "title|description|article_text|unknown", "related_reports": [], "features": {"event_type": "...", "korea_relevance": 0, "market_materiality": 0, "policy_materiality": 0, "report_worthiness": 0}}]}

[★ id — 기사를 되찾는 표식. 틀리면 요약이 다른 기사에 붙는다]
각 기사 머리는 `[번호|표식]` 형식이다. 예: `[3|a1b2c3d4] 제목…`
- `id` 에 그 기사의 **표식을 그대로** 옮겨 적는다 (위 예에서는 "a1b2c3d4").
- `idx` 에는 그 기사의 번호를 적는다.
- **번호를 다시 매기지 말 것.** 어떤 기사를 빼고 싶어도 빼지 말고(noise 로 분류하면 된다)
  받은 번호와 표식을 그대로 쓴다. 실제로 항목을 하나 빼고 나머지 번호를 앞당겨
  적은 응답 때문에 다섯 기사의 요약이 옆 기사에 붙은 사고가 있었다.

[입력에 `본문:` 이 붙은 기사]
- 그 기사는 **본문을 실제로 받아온 것**이다. 제목이 아니라 본문을 근거로 판단·작성할 것.
- 제목과 본문이 어긋나면 **본문이 우선**이다(제목은 매체가 축약·과장한 것일 수 있다).
- summary·implication·detail·event_date 의 수치와 시제는 본문에서 가져올 것.
- 본문은 앞부분만 잘라 준 것이다. 없는 뒷부분을 추측해 채우지 말 것.
- `본문:` 이 없는 기사는 지금까지처럼 제목·요약만으로 판단하고 **detail 은 빈 문자열**로 둔다.

[features — 랭킹용 구조화 지표. 제목·요약에서 확인되는 것만 근거로 매김]
- event_type: 다음 중 하나 (사건의 성격):
  policy_decision(정부·국회 정책 결정·법안 통과) / regulatory_action(인허가·규제 의결) /
  contract_award(계약·수주 체결) / project_milestone(착공·준공·임계·병입 등 사업 이정표) /
  incident_safety(사고·안전 이슈) / corporate_move(기업 전략·투자·조직) /
  market_signal(시장·가격·수급 신호) / research_report(연구·보고서 발간) /
  opinion(칼럼·의견·전망) / other
- 아래 4개는 0~3 정수. 0=무관/없음, 1=약함, 2=유의미, 3=강함:
  korea_relevance(한국·한수원 직접 관련성), market_materiality(시장·투자 영향),
  policy_materiality(정책·규제 영향),
  report_worthiness(부서 보고서로 다룰 가치 — 매우 엄격, 대부분 0)
- novelty·evidence_strength 는 묻지 않는다. 비교 대상 없이 절대 점수를 매기면
  대부분 중간값으로 몰려 변별이 안 되므로 ranking.py 가 아카이브 이력과 표현으로
  직접 판정한다 (2026-08-01).
- 확인 불가능하면 낮은 쪽으로. 지어내지 말 것.

- 모든 idx 가 정확히 한 번씩 등장. 빠지거나 중복 금지.
- 제목 앞에 (OFFICIAL) 표시가 있으면 정부·규제기관·국제기구의 공식 원문입니다:
  본문이 의결·정책 발표·중대 결정·인허가 등 정책 함의가 있는 경우만 must_read,
  채용·일반 행정·공지·축사·시상 등은 noise.
- 각주처럼 붙은 `관련보고서:` 줄이 있으면 해당 기사 분석에 활용 (실제 참조 시만 related_reports).

입력 형식: 각 기사가
[idx] (OFFICIAL)? 제목
요약: ...
출처: 도메인
(선택) 관련보고서: 제목1 / 제목2"""


def classify_request_failure(exc: Exception) -> str:
    """호출 자체가 실패했을 때 '다시 부를 가치가 있는가'로 라벨을 나눈다.

    라벨을 나누는 이유는 대응이 정반대라서다.

      - ``quota``   한도 소진. ``call_json`` 이 이미 429 를 백오프로 3회 재시도한
                    뒤에 올라온 것이므로, 여기서 또 부르면 남은 한도만 태우고
                    같은 실패를 반복한다 → 재시도 금지 (기존 판단 유지).
      - ``config``  모델명·키·권한이 틀렸다. 시간이 지나도 안 풀리는 유일한 종류라
                    ``quota`` 보다 나쁘다 — 기다리면 낫는 게 아니라 매 회차 같은
                    자리에서 100% 실패한다. 사람이 설정을 고쳐야 한다.
      - ``timeout`` 응답이 느렸을 뿐. 입력을 줄이면 짧아지므로 분할 재시도 대상.
      - ``billing`` 선불 크레딧 소진(HTTP 402). 처리는 ``quota`` 와 같다 — 충전 전까지
                    매 호출이 실패하므로 fallback 으로 강등하지 않고 보류한다. 라벨을
                    따로 두는 것은 사람이 할 일이 다르기 때문이다(기다림이 아니라 충전).
      - ``overloaded`` 구글 쪽 서버 혼잡(HTTP 503 · UNAVAILABLE). 처리는 ``other`` 와
                    같다(쪼개도 안 풀린다). 라벨만 갈라 운영 알림이 '키·한도를 확인하라'고
                    잘못 말하지 않게 한다 — 실측 2026-09-13~25 큐레이션 유실 7회 중 6회가
                    이 503 이었는데 알림은 전부 '외부 API 한도·키 상태 확인'이었다.
      - ``other``   원인 불명. 함부로 다시 부르지 않는다 (기존 기본값 유지).

    ``truncated`` 는 예외 타입(``GeminiTruncated``)으로 이미 갈라지므로 여기 없다.

    ``config`` 신설 근거 (2026-08-15 실측): 구글이 ``gemini-2.5-flash`` 를 신규 키에
    막으면서 전 chunk 가 ``HTTP 404 NOT_FOUND`` 로 죽었다. 그때 라벨이 ``other`` 라
    32/32 건이 fallback 으로 강등돼 **영구 열화**됐고(아래 QUOTA_EXHAUSTED 주석의
    sent 마킹 문제와 같은 자리다) 크롤은 exit 0 으로 끝나 워크플로가 초록이었다.
    400 은 여기 넣지 않는다 — 한 기사의 내용 때문에 나는 일회성 400 이 섞여 있어
    크롤 전체를 세우면 과잉이다.
    """
    msg = str(exc)
    if "RESOURCE_EXHAUSTED" in msg or "HTTP 429" in msg:
        return "quota"
    if "HTTP 402" in msg or "PAYMENT_REQUIRED" in msg or "prepaid" in msg.lower():
        return "billing"
    if ("HTTP 404" in msg or "NOT_FOUND" in msg
            or "HTTP 403" in msg or "PERMISSION_DENIED" in msg
            or "HTTP 401" in msg or "UNAUTHENTICATED" in msg):
        return "config"
    if "TimeoutError" in msg or "timed out" in msg.lower():
        return "timeout"
    if ("HTTP 503" in msg or "UNAVAILABLE" in msg or "overloaded" in msg.lower()
            or "high demand" in msg.lower()):
        return "overloaded"
    return "other"


# 입력을 줄이면 사라지는 실패만 분할 재시도한다. quota·other 는 쪼개도 그대로다.
SPLITTABLE_FAILURES = {"truncated", "timeout"}

# 이번 실행에서 일일 한도 소진을 만났는가. curate_batch 가 세우고 큐 적재 루프가 읽는다.
#
# 왜 필요한가: 큐레이션 실패분은 fallback_curation() 이 받아 **importance=nice_to_know
# + features 없음**으로 큐에 넣고 sent 마킹까지 한다. 그러면 ①비원자력 기사가 noise
# 판정을 못 받고 그대로 들어오고(노이즈 필터가 곧 LLM 이다) ②features 결손이라
# ranking.floor_verdict 의 면제에 걸려 하한을 우회하며 ③sent 마킹 14일 + 아카이브
# hash 스킵 때문에 **영영 제대로 큐레이션되지 않는다.**
#
# 처음엔 일일 한도에만 이 보류를 걸었다. "분당 한도면 다음 시각에 풀리므로
# fallback 이 합리적"이라고 봤는데 **틀렸다** — 강등의 피해는 한도가 언제 풀리느냐가
# 아니라 sent 마킹이 영구라는 데서 온다. 분당이든 일일이든 강등된 기사는 똑같이
# 영영 다시 큐레이션되지 않는다.
#
# 실측 2026-08-07: 크롤이 호출을 1회밖에 안 했는데 429(RPM 20)로 14/14건 유실.
# 08:22 KST 라 아침 브리핑 체인이 같은 모델 버킷을 비워 놓은 분에 들어간 것이다.
# 41초 대기 재시도 3회로도 못 뚫었다. 보류하면 그 대가가 '한 시간 지연'이지만
# 강등하면 '영구 열화'다.
QUOTA_EXHAUSTED = False

# 이번 실행에서 설정 오류(모델명·키·권한)를 만났는가. 첫 사유 문자열을 담는다.
#
# QUOTA_EXHAUSTED 와 같은 이유로 적재를 보류한다 — 강등의 피해는 sent 마킹이
# 영구라는 데서 오고, 그건 원인이 한도든 설정이든 똑같다. 다른 점은 회복 경로다:
# 한도는 기다리면 풀리지만 설정은 사람이 고치기 전엔 매 회차 100% 실패한다.
# 그래서 이쪽은 보류에 더해 **종료 코드로도 알린다**(main 끝).
CONFIG_ERROR = ""

# 이번 실행에서 원문 대조로 끝내 격리된 큐레이션 출력. hash → {curation, codes,
# concerns, stage}. 예전엔 재생성에도 실패한 출력을 버렸는데, 그러면 '무엇이 왜
# 걸렸나'를 원문을 읽는 검사기에 다시 물을 수도(integrity_shadow), 운영자에게 걸린
# 구절을 보여 줄 수도(integrity_hold) 없다. main 이 큐레이션 직후에 꺼내 간다.
INTEGRITY_QUARANTINE_OUTPUTS: dict[str, dict] = {}


def request_failure_reason(failures: dict[str, list[str]], chunk: list[dict]) -> str:
    """chunk 가 '호출 자체 실패'로 전건 날아갔으면 그 사유 라벨, 아니면 빈 문자열.

    호출 실패는 chunk 전건에 같은 사유가 찍히므로(부분 실패가 아니다) 전건 여부로
    판정한다 — 일부만 request 인 상태는 만들어지지 않는다.

    건수가 아니라 **hash 전건 존재**로 판정한다. 같은 hash 가 chunk 안에 두 번 들어와
    건수가 어긋나면, 건수 비교로는 '호출 실패가 아님'으로 새어 나가고 그 chunk 는
    재생성 대상도 유실 기록 대상도 아닌 채 조용히 사라진다 — 고치려던 그 버그다.
    """
    if not chunk:
        return ""
    reasons = set()
    for art in chunk:
        parts = (failures.get(art["hash"]) or [""])[0].split(":")
        if len(parts) < 2 or parts[0] != "request":
            return ""
        reasons.add(parts[1])
    return reasons.pop() if len(reasons) == 1 else "other"


def append_curation_failure(lost: dict[str, str], articles: list[dict],
                            path: Path | None = None,
                            now: datetime | None = None) -> bool:
    """호출 실패로 유실된 기사를 ``delivery_log.jsonl`` 에 한 줄 남긴다.

    콘솔 한 줄(``! batch 큐레이션 실패``)은 워크플로 로그가 만료되면 같이 사라진다.
    유실은 '무슨 기사가 브리핑에 아예 안 올라왔나'라서 사후 감사 대상이고, 그래서
    지속 기록이 필요하다. 기록이 없으면 다음에 같은 일이 나도 또 재현부터 해야 한다.

    ``record_type`` 이 붙은 줄은 기존 리더가 전부 건너뛴다 —
    daily_lead.collect_today · metrics.load_data · build_data 모두 truthy 검사라
    새 타입을 추가해도 기사 집계가 오염되지 않는다.

    품질 게이트 격리(``summary:incomplete`` 등)는 여기 담지 않는다. 그쪽은 기사별로
    제목까지 찍히므로 이미 보이고, 재생성 기회도 한 번 받는다. 조용히 사라지는 건
    호출 실패뿐이다.
    """
    if not lost:
        return False
    path = path or DELIVERY_LOG_FILE
    now = now or datetime.now(timezone.utc)
    by_hash = {art["hash"]: art for art in articles}
    reasons: dict[str, int] = {}
    for detail in lost.values():
        parts = detail.split(":")
        label = parts[1] if len(parts) > 1 else "other"
        reasons[label] = reasons.get(label, 0) + 1
    rec = {
        "record_type": "curation_failure",
        "date": now.astimezone(KST).date().isoformat(),
        "generated_at": now.astimezone(KST).isoformat(),
        "lost": len(lost),
        "candidates": len(articles),
        "reasons": reasons,
        # 사후에 '어떤 기사였나'를 되짚을 수 있어야 한다. 한 run 의 유실은 chunk 몇
        # 개 규모라 통째로 담아도 로그가 부풀지 않는다 (상한만 걸어둔다).
        "items": [
            {"hash": h,
             "title": (by_hash.get(h, {}).get("title") or "")[:120],
             "link": by_hash.get(h, {}).get("link", ""),
             "reason": detail[:200]}
            for h, detail in list(lost.items())[:20]
        ],
    }
    try:
        with path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        # 기록 실패로 크롤을 죽이지 않는다 — 유실 기록은 부가 정보다.
        print(f"  ! 큐레이션 유실 기록 실패: {exc}")
        return False
    return True


def example_titles(rows: list[dict], limit: int = 3) -> str:
    """운영 알림에 붙일 기사 제목 예시. '몇 건'만으로는 무슨 기사인지 알 수 없다."""
    titles = []
    for row in rows:
        title = clean_text(row.get("title"))
        if title and title not in titles:
            titles.append(title if len(title) <= 40 else title[:39] + "…")
        if len(titles) >= limit:
            break
    if not titles:
        return ""
    more = f" 외 {len(rows) - len(titles)}건" if len(rows) > len(titles) else ""
    return " 예: " + ", ".join(f"「{title}」" for title in titles) + more + "."


def append_quality_event(alert_key: str, title: str, detail: str, *,
                         severity: str = "warning", min_occurrences: int = 2,
                         items: list[dict] | None = None,
                         impact: str = "", action: str = "",
                         technical: str = "", level: str = "",
                         fingerprint: str = "",
                         path: Path | None = None,
                         now: datetime | None = None) -> bool:
    """관리자 알림기가 읽는 비치명 품질 이벤트를 append-only 로그에 남긴다.

    ``impact``/``action``/``technical``/``level`` 은 운영자가 5초 안에 읽어야 하는
    네 가지다 — 무슨 일이(title·detail), 서비스에 영향이 있는지, 내가 할 일이
    있는지, 그리고 마지막에 기술 상세. 무슨 일인지 아는 곳이 그 문장을 쓴다.
    비워 두면 알림기가 제목·상세만 렌더링한다(옛 동작).

    ``fingerprint`` 는 상태 동일성 지문이다. 같은 값이면 이미 알린 것과 같은
    상황이라 다시 부르지 않는다(``operational_monitoring.evaluate_alerts``).
    """
    if not alert_key or not title:
        return False
    path = path or DELIVERY_LOG_FILE
    now = now or datetime.now(timezone.utc)
    rec = {
        "record_type": "quality_event",
        "date": now.astimezone(KST).date().isoformat(),
        "generated_at": now.astimezone(KST).isoformat(),
        "alert_key": alert_key,
        "title": title[:120],
        "detail": detail[:700],
        "severity": severity if severity in {"info", "warning", "critical"} else "warning",
        "level": level,
        "impact": impact[:300],
        "action": action[:300],
        "technical": technical[:700],
        "fingerprint": fingerprint[:200],
        "min_occurrences": max(1, int(min_occurrences or 1)),
        "items": (items or [])[:20],
    }
    try:
        with path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"  ! 품질 이벤트 기록 실패(비치명): {exc}")
        return False
    return True


def pending_fallback_articles(curated: dict, exclude_hashes: set[str] | None = None) -> list[dict]:
    """Rebuild durable retry candidates from curated cache.

    A first fallback may be discovered near the edge of the search lookback and
    disappear before the next crawl. Keeping the minimal source snapshot in the
    cache lets the second Gemini attempt happen without relying on rediscovery.
    """
    excluded = set(exclude_hashes or ())
    pending: list[dict] = []
    for h, cached in curated.items():
        if h in excluded or not isinstance(cached, dict):
            continue
        if article_quality_gate.infer_curation_status(cached) != "fallback":
            continue
        if int(cached.get("features_attempts") or 0) >= FEATURES_RETRY_LIMIT:
            continue
        title = clean_text(cached.get("title"))
        link = clean_text(cached.get("link"))
        if not title or not link:
            continue
        raw_pub = cached.get("published_at") or cached.get("cached_at")
        normalized_pub = normalize_publication_timestamp(raw_pub)
        try:
            pub = datetime.fromisoformat(normalized_pub) if normalized_pub else datetime.now(timezone.utc)
        except ValueError:
            pub = datetime.now(timezone.utc)
        domain = clean_text(cached.get("domain")) or get_domain(link)
        pending.append({
            "hash": h,
            "title": title,
            "description": clean_text(cached.get("source_excerpt") or cached.get("summary")),
            "link": link,
            "raw_link": link,
            "pub": pub,
            "publisher": clean_text(cached.get("publisher")),
            "domain": domain,
            "score": source_score(domain, clean_text(cached.get("publisher"))),
            "feed": clean_text(cached.get("feed")) or assign_feed_from_title(title),
            "matched": clean_text(cached.get("matched")) or "fallback_retry",
            "raw_sources": [],
            "fallback_retry": True,
        })
    return sorted(pending, key=lambda row: row["pub"])


def append_open_question_stats(verdicts: dict[str, dict],
                               path: Path | None = None,
                               now: datetime | None = None) -> bool:
    """must_read 가 ``open_question`` 게이트의 **어느 조건**에서 걸렸는지 남긴다.

    왜 필요한가: 2026-08-03 기준 아카이브 must_read 51건의 ``open_question`` 이
    전건 비어 있는데, 원인을 짚을 수 없었다. 게이트가 다섯 사유를 하나로 뭉개고
    아무 기록도 남기지 않기 때문이다. 이 값이 0인 한 웹의 이슈 지도(Atlas)에서
    '남은 질문' 노드를 만들 수 없다 — 그래서 원인 규명이 선행 조건이다.

    **생성률을 KPI 로 삼지 말 것.** 게이트를 풀면 AI 가 미확정 사항을 지어낸다.
    이 기록은 *어디서 막히는가* 를 보기 위한 것이지 *몇 건 나왔나* 를 올리기 위한
    것이 아니다. 특히 ``llm_null`` 이 대부분이면 게이트는 무죄고 프롬프트를 봐야 한다.

    ``record_type`` 이 붙은 줄은 기존 리더가 전부 건너뛴다
    (``daily_lead.collect_today`` · ``metrics.load_data`` · ``build_data``).
    """
    if not verdicts:
        return False
    path = path or DELIVERY_LOG_FILE
    now = now or datetime.now(timezone.utc)
    reasons: dict[str, int] = {}
    for row in verdicts.values():
        label = row.get("reason") or "accepted"
        reasons[label] = reasons.get(label, 0) + 1
    rec = {
        "record_type": "open_question_gate",
        "date": now.astimezone(KST).date().isoformat(),
        "generated_at": now.astimezone(KST).isoformat(),
        "must_read": len(verdicts),
        "accepted": reasons.get("accepted", 0),
        "reasons": reasons,
        # 걸린 원문을 몇 건 남긴다. "게이트가 먹었다"까지는 집계로 알 수 있지만
        # **무엇을 먹었는지**는 문장을 봐야 판단이 선다(예: 전부 물음표로 끝나면
        # 프롬프트의 '완결형 서술문' 지시가 안 먹히는 것이다).
        "samples": [
            {"hash": h, "reason": row.get("reason", ""),
             "text": (row.get("text") or "")[:120],
             "source": row.get("source", "")}
            for h, row in list(verdicts.items())
            if row.get("reason") not in ("", "accepted")
        ][:10],
    }
    try:
        with path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"  ! open_question 게이트 기록 실패: {exc}")
        return False
    return True


# 재생성이 바꾸는 칸. 등급·구간·지표·사건일은 **원래 값**을 지킨다 — 재생성은
# 틀린 문장을 고치는 자리지 선정을 다시 하는 자리가 아니다.
SUMMARY_REPAIR_FIELDS = ("title_kr", "summary", "detail", "implication",
                         "why_important", "why_short")


def summary_repair_enabled() -> bool:
    return os.environ.get("SUMMARY_REPAIR", "on").strip().lower() not in {"0", "off", "false", "no"}


def repair_contradicted_summaries(verify_rows: list[dict], verify_targets: list[dict],
                                  final_articles: list[dict], curated: dict,
                                  queue: list[dict], reports_kb: list[dict], *,
                                  now_iso: str, client=None,
                                  curate=None, verify=None) -> dict:
    """사실검사가 **모순**으로 판정한 요약을 1건씩 다시 쓰고, 다시 검사한다.

    배경 (2026-10-03): 9/24 부터 열흘간 검사기가 1,610건을 봤고 모순이 6%,
    원문에 없는 내용 추가가 13% 였다. 모순의 절반은 단계 부풀리기("하기로
    했다"→"합의했다")였고, 원문 인용까지 같이 기록돼 있는데 그 판정은 어디로도
    가지 않았다 — 경고 모드의 기록만 쌓이고 틀린 요약은 그대로 화면에 나갔다.

    어떻게:
    - 대상은 이번 회차에 요약한 기사 가운데 모순 판정을 받은 것. 밀린 기사
      (backlog)는 기사 원본(설명문·게재일)이 손에 없어 뺀다.
    - 기존 재생성 경로(품질 게이트 재시도)를 탄다. 검사기의 원문 인용을
      "이전 출력 오류" 메모로 넘기고, **1건씩** 부른다(묶음 혼입 차단), 모델은
      한 단 위 버킷(llm_policy ``curation_verify_repair``).
    - 등급·분류·지표·사건일은 **원래 값**을 지킨다. 재생성은 문장을 고치는
      자리지 선정을 다시 하는 자리가 아니다. 재생성 답의 등급이 달라져도
      문장은 받는다 — 처음(#227)에는 그 답을 통째로 버렸는데, 그러면 모순이
      확인된 요약이 그대로 남는다(2026-10-03 지적). 대신 **빈 칸으로 덮지
      않는다**: 등급이 '잡음'으로 나온 답은 '왜 중요' 칸이 비기 쉬운데, 그걸
      '중요' 기사에 복사하면 카드가 깨진다. 비어 온 칸은 원래 값을 둔다.
      받아들인 결과는 curated 와 **이번 회차 큐 항목** 양쪽에 적는다 — 큐
      항목은 검사 전에 복사된 것이라 따로 고쳐야 한다.
    - 고친 요약은 다시 검사한다(``stage: after_repair``). 두 번째도 모순이면
      고친 쪽을 둔다 — 원문 근거를 본 쪽이다 — 그리고 기록에 남긴다. 비울지는
      사람이 일주일 기록을 본 뒤 정한다.

    ``curate``/``verify`` 는 테스트 이음매다. 기본은 이 모듈의 ``curate_batch`` 와
    ``summary_verify.verify``.
    """
    curate = curate or curate_batch
    verify = verify or summary_verify.verify
    notes = summary_verify.repair_notes(verify_rows)
    stats = {"flagged": len(notes), "targets": 0, "repaired": 0, "grade_changed": 0,
             "failed": 0, "recheck": {}}
    if not notes:
        return stats
    by_hash = {a["hash"]: a for a in final_articles}
    bodies = {t["hash"]: t["body"] for t in verify_targets if t.get("body")}
    articles = [by_hash[h] for h in notes if h in by_hash and h in bodies and h in curated]
    stats["targets"] = len(articles)
    if not articles:
        return stats
    fresh = curate(articles, reports_kb, bodies, client=client,
                   error_notes=notes, chunk_size=1,
                   label="curation:검사재생성", profile="curation_verify_repair")
    repaired: set[str] = set()
    for art in articles:
        h = art["hash"]
        item = fresh.get(h)
        cur = curated[h]
        if not item:
            stats["failed"] += 1
            print(f"  ! 검사 재생성 실패 — 원래 요약 유지: {(cur.get('title_kr') or art['title'])[:40]}")
            continue
        if item.get("importance") != cur.get("importance"):
            # 등급은 원래 값을 지키고 문장만 받는다. 얼마나 자주 갈리는지는 센다.
            stats["grade_changed"] += 1
            print(f"  ! 검사 재생성 답의 등급이 다름({cur.get('importance')}→{item.get('importance')}) "
                  f"— 등급은 두고 문장만 반영: {(cur.get('title_kr') or art['title'])[:40]}")
        before = {k: cur.get(k) for k in SUMMARY_REPAIR_FIELDS}
        for k in SUMMARY_REPAIR_FIELDS:
            # 비어 온 칸은 원래 값을 둔다 — 빈 칸으로 덮지 않는다.
            cur[k] = item.get(k) or cur.get(k) or ""
        cur["summary_repair"] = {
            "at": now_iso, "note": notes[h][0][:300],
            "before": {k: (v or "")[:200] for k, v in before.items() if k in ("title_kr", "summary")},
        }
        for entry in queue:
            if entry.get("hash") == h:
                for k in SUMMARY_REPAIR_FIELDS:
                    entry[k] = cur[k]
        repaired.add(h)
        stats["repaired"] += 1
        print(f"  ✓ 검사 재생성: {before['summary'][:50]!r} → {cur['summary'][:50]!r}")
    if repaired:
        retargets = [{**t, **{k: curated[t["hash"]].get(k) or "" for k in ("title_kr", "summary", "detail")}}
                     for t in verify_targets if t["hash"] in repaired]
        rows, recheck = verify(retargets, row_extra={"stage": "after_repair"})
        stats["recheck"] = {k: recheck.get(k, 0) for k in ("checked", "contradiction", "unsupported", "failed")}
        for row in rows:
            if row.get("verdict") == "contradiction":
                print(f"  ! 재생성 뒤에도 모순: {row.get('title_kr', '')[:40]} | "
                      f"요약: {row.get('claim', '')[:50]} | 원문: {row.get('source_quote', '')[:50]}")
    return stats


def curate_batch(articles: list[dict], reports_kb: list[dict],
                 bodies: dict[str, str] | None = None,
                 client=None, log_path: Path | None = None,
                 evidence_sink=None, *,
                 error_notes: dict[str, list[str]] | None = None,
                 chunk_size: int | None = None,
                 label: str = "curation",
                 profile: str = "curation") -> dict[str, dict]:
    """새 기사 목록을 chunk 단위 배치 호출로 큐레이션. {hash: cur_dict} 반환.

    ``error_notes``/``chunk_size``/``label``/``profile`` 은 **요약 사실검사의 모순
    재생성** 이음매다(``repair_contradicted_summaries``). 기본값이면 예전과 글자까지
    같다. 재생성은 첫 호출부터 "이전 출력 오류" 메모를 붙이고(검사기가 찾은 원문
    인용), 1건씩 부르며(묶음에서 옆 기사 근거가 섞이는 것을 막는다), 호출 라벨과
    모델 프로필을 따로 센다.

    ``client``/``log_path`` 는 오프라인 replay 전용 이음매다. 기본값은 예전과
    글자까지 같은 동작이고, 프롬프트·파라미터·판정은 어느 쪽으로도 달라지지 않는다.

    이 이음매가 필요한 이유는 두 가지다.

    1. 이 모듈은 ``from gemini_client import call_json as gemini_call_json`` 으로
       **이름을 복사해** 들고 있다. 그래서 ``gemini_client.call_json`` 을 갈아
       끼워도 여기에는 닿지 않는다 — replay 라고 믿으면서 실제 API 를 부르게 된다.
    2. 실패·격리 기록이 ``delivery_log.jsonl`` 로 곧장 간다. 경로를 못 바꾸면
       replay 가 운영 로그를 오염시킨다.

    두 문제 모두 "조용히 잘못되는" 종류라, 인자로 열어 두고 replay 쪽에서 호출
    0회·파일 변경 0개를 불변식으로 검사한다.

    문장 완결성·길이 게이트를 통과하지 못한 항목만 한 번 재생성한다. 재생성에도
    실패하면 결과에서 제외하여 잘린 문장이 아카이브나 브리핑으로 넘어가지 않는다.

    호출 자체가 실패하면(잘림·타임아웃) chunk 를 절반으로 쪼개 다시 부른다. 예전엔
    통째로 버려서 그 기사들이 fallback 큐레이션(영문 제목·implication 공란·features
    없음)으로 큐에 들어갔고, 큐에 들어가는 순간 ``sent`` 로 마킹돼 재수집이 막히므로
    영영 복구되지 않았다.
    """
    call = client if client is not None else gemini_call_json
    if not articles:
        return {}
    if not gemini_rest_available():
        print("  ! GEMINI_API_KEY 없음 → batch 큐레이션 건너뜀 (전건 fallback)")
        return {}

    system_prompt = CURATION_SYSTEM_PROMPT + BATCH_SUFFIX
    # 재생성 후에도 원문과 다른 사건을 가리킨 항목만 남긴다. 첫 출력의 일시적
    # 오류는 여기 들어와도 재생성에서 정상화되면 관리자 경고 대상이 아니다.
    final_integrity_quarantines: dict[str, dict] = {}
    # 원문 대조에 걸린 마지막 출력(재생성이 덮어쓴다). 끝내 격리된 것만 밖으로 낸다.
    last_integrity_failure: dict[str, dict] = {}

    initial_notes = {h: list(v) for h, v in (error_notes or {}).items() if v}
    chunk_size = max(1, int(chunk_size or BATCH_CHUNK))

    def run_chunk(chunk: list[dict], error_notes: dict[str, list[str]] | None = None,
                  *, split: bool = False):
        blocks = []
        # 위치가 아니라 **표식**으로 되찾는다. 실측(2026-08-07): 8건을 넣었더니
        # 모델이 한 건(로컬 소식 묶음)을 빼고 **남은 것의 idx 를 다시 매겨서**
        # 2~6번의 요약이 통째로 옆 기사에 붙었다. idx 만 믿으면 이 사고를
        # 검출할 수 없다 — 마지막 idx 하나만 '누락'으로 잡히고 나머지는 조용히
        # 잘못된 짝으로 저장된다. 잘못된 짝은 빈 요약보다 나쁘다.
        tags = {art["hash"][:8]: art for art in chunk}
        for i, art in enumerate(chunk):
            official = " (OFFICIAL)" if is_tier1_source(art) else ""
            lines = [f"[{i}|{art['hash'][:8]}]{official} {art['title'][:150]}",
                     f"요약: {(art.get('description') or '')[:200]}",
                     f"출처: {art.get('publisher') or art.get('domain','')}"]
            # 게재일. 없으면 모델이 '지난 22일'·'지난해 12월'을 풀 기준이 없어 event_date 가
            # 비고(2026-09 아카이브 90% null), 배경으로 나온 옛 사건을 새 소식처럼 제목에
            # 올린다(2026-09-26 발송분 점검: 옛 사실을 새 일처럼 쓴 제목 17건).
            if isinstance(art.get("pub"), datetime):
                lines.append(f"게재일: {art['pub'].astimezone(KST).date().isoformat()}")
            # 원문 본문. 있으면 이것이 판단 근거이고, 없으면 예전 그대로 돈다.
            # 저장하지 않고 이 프롬프트에서만 쓴다(저작권 판단 유지).
            body = (bodies or {}).get(art.get("hash", ""))
            if body:
                lines.append(f"본문: {body}")
            relevant = find_relevant_reports(art["title"], art.get("description", ""), reports_kb)
            if relevant:
                titles = " / ".join(r.get("title", "")[:40] for r in relevant[:2])
                lines.append(f"관련보고서: {titles}")
            if error_notes and art["hash"] in error_notes:
                lines.append("이전 출력 오류: " + ", ".join(error_notes[art["hash"]]))
            blocks.append("\n".join(lines))

        try:
            policy = llm_policy.profile(profile)
            result = call(
                system_prompt + (
                    "\n\n[재생성] 이전 출력의 오류가 표시된 항목입니다. 사실·시제를 유지하면서 "
                    "제한 안에서 완결형 문장으로 전부 다시 작성하세요."
                    if error_notes else ""
                ),
                "\n\n---\n\n".join(blocks),
                temperature=0.2, max_output_tokens=BATCH_MAX_OUTPUT_TOKENS, timeout=150.0,
                model=policy.model(),
                # 재생성인지 최초 호출인지를 갈라서 센다. 429 가 분당 한도였는데
                # 그 1분에 누가 몇 번 불렀는지 몰라 원인을 두 번 잘못 짚었다.
                label=(label if label != "curation"
                       else ("curation:재생성" if error_notes else "curation")),
                **policy.reasoning_kwargs(),
            )
        except GeminiTruncated as e:
            return {}, {art["hash"]: [f"request:truncated:{e}"] for art in chunk}
        except GeminiError as e:
            return {}, {art["hash"]: [f"request:{classify_request_failure(e)}:{e}"]
                        for art in chunk}

        items = result.get("items")
        if not isinstance(items, list):
            return {}, {art["hash"]: ["response:items_missing"] for art in chunk}

        valid: dict[str, dict] = {}
        failures: dict[str, list[str]] = {}
        matched_by: dict[str, str] = {}
        seen_hashes: set[str] = set()
        tagless_multi_response = False
        for item in items:
            if not isinstance(item, dict):
                continue
            # 표식이 있으면 그것이 정답이다. idx 는 모델이 항목을 빼면서 다시
            # 매길 수 있고(실측), 그때 idx 로 짝을 지으면 남의 요약을 저장한다.
            # **표식이 있는데 이 chunk 에 없는 값이면 버린다** — 분할 재시도에서
            # 남의 chunk 표식이 넘어오는 일이 있고, 그때 idx 로 물러나면 정확히
            # 막으려던 그 사고(엉뚱한 짝)가 뒷문으로 들어온다.
            tag = str(item.get("id") or "").strip()
            if tag:
                art = tags.get(tag)
                if art is None:
                    continue
                matched_by[art["hash"]] = "id"
            else:
                # 여러 기사 응답에서 위치(idx)는 신원이 아니다. 모델이 한 항목을
                # 생략한 뒤 번호를 다시 매긴 실사고가 있어, id 없는 다건 응답을
                # 위치로 붙이면 제목과 요약이 조용히 뒤섞인다. 단건 호출만 idx=0
                # 호환을 유지한다(재생성·분할 호출과 옛 테스트 응답 지원).
                if len(chunk) != 1:
                    tagless_multi_response = True
                    continue
                idx = item.get("idx")
                if not isinstance(idx, int) or not (0 <= idx < len(chunk)):
                    continue
                art = chunk[idx]
                matched_by[art["hash"]] = "idx"
            if art["hash"] in seen_hashes:
                failures[art["hash"]] = ["response:duplicate_idx"]
                valid.pop(art["hash"], None)
                continue
            seen_hashes.add(art["hash"])
            normalized = normalize_curation_item(
                item, art, (bodies or {}).get(art.get("hash", "")) or "")
            integrity = audit_curation_integrity(
                art, normalized, (bodies or {}).get(art.get("hash", "")) or "")
            pre_integrity = normalized
            normalized = integrity.value
            # open_question 게이트 계측. hash 로 덮어쓰므로 분할 재시도가 같은 기사를
            # 두 번 세지 않는다(마지막 판정이 남는다). 판정 자체는 바꾸지 않는다.
            if normalized.get("importance") == "must_read":
                oq_verdicts[art["hash"]] = {
                    "reason": open_question_reject_reason(
                        item, "must_read",
                        (normalized.get("features") or {}).get("event_type", "")),
                    "text": clean_text(item.get("open_question")),
                    "source": (item.get("open_question_source") or "").strip().lower(),
                }
            # ★ 결손을 막는 실효 지점. 프롬프트가 features 를 요구하므로 빠진 응답은
            # 재생성 대상이다. 여기서 안 잡으면 결손인 채 캐시·큐에 들어가고, 큐에
            # 들어간 기사는 sent 로 마킹돼 다시 수집되지 않으므로 고칠 기회가 없다.
            # 그 상태로 남으면 ranking 이 _legacy_score() 를 타 event_weights 도
            # feature 가중치도 반영되지 않는다. 근거: docs/AS_IS.md §2.
            errors = curation_errors(normalized, require_features=True)
            if not integrity.eligible:
                codes = [finding.code for finding in integrity.findings]
                # 검사기에는 게이트가 비우기 **전** 글을 넘긴다 — 비운 요약을 보고 받은
                # '맞음'은 요약을 보증하지 않는다. 다른 결손(features 등)이 있으면
                # 검사기가 맞다고 해도 내보낼 수 없으므로 함께 적어 둔다.
                checked = dict(normalized)
                if "summary" in integrity.removed_fields:
                    checked["summary"] = pre_integrity.get("summary", "")
                last_integrity_failure[art["hash"]] = {
                    "curation": checked, "codes": codes, "stage": "curation-regen",
                    "concerns": article_quality_gate.integrity_concerns(integrity.findings),
                    "other_errors": curation_errors(checked, require_features=True),
                }
                errors.append("integrity:" + ",".join(codes or ["mismatch"]))
            if errors:
                failures[art["hash"]] = errors
            else:
                normalized["curation_status"] = "reviewed"
                normalized["curation_source"] = "gemini"
                valid[art["hash"]] = normalized

        for art in chunk:
            if art["hash"] not in seen_hashes:
                failures[art["hash"]] = [
                    "response:id_missing" if tagless_multi_response
                    else "response:idx_missing"
                ]
        if evidence_sink is not None and valid:
            try:
                evidence_sink({
                    "schema_version": 1,
                    "transport_trace": getattr(
                        result, "_source_complete_trace", None),
                    "articles": chunk,
                    "reports_context": reports_kb,
                    "bodies": {
                        art["hash"]: (bodies or {}).get(art["hash"], "")
                        for art in chunk
                    },
                    "parsed_output": result,
                    "normalized_outputs": valid,
                    "validation_errors": failures,
                    "matched_by": matched_by,
                    "lifecycle": {
                        "regenerated": bool(error_notes),
                        "split": split,
                        "quarantined": False,
                        "lost": False,
                    },
                })
            except Exception as exc:  # noqa: BLE001 — evidence는 서비스 결과를 바꾸지 않는다
                print(f"  ! source-complete evidence capture 실패 → 서비스 계속: "
                      f"{type(exc).__name__}: {exc}")
        return valid, failures

    out: dict[str, dict] = {}
    lost: dict[str, str] = {}          # hash → 최종 실패 사유 (유실 기록용)
    oq_verdicts: dict[str, dict] = {}  # hash → open_question 게이트 판정 (계측용)
    split_budget = BATCH_SPLIT_BUDGET

    def process(chunk: list[dict], label: str, *, split: bool = False) -> None:
        """chunk 하나를 큐레이션해 out/lost 를 채운다."""
        nonlocal split_budget
        notes = {art["hash"]: initial_notes[art["hash"]]
                 for art in chunk if art["hash"] in initial_notes} or None
        valid, failures = run_chunk(chunk, notes, split=split)
        out.update(valid)

        reason = request_failure_reason(failures, chunk)
        if reason:
            detail = failures[chunk[0]["hash"]][0]
            # 입력을 줄이면 사라지는 실패는 쪼개서 되살린다. 통째로 버리면 이 기사들은
            # fallback 로 큐에 들어가 sent 마킹되고 다시는 큐레이션되지 않는다.
            if reason in SPLITTABLE_FAILURES and len(chunk) > 1 and split_budget > 0:
                split_budget -= 1
                mid = len(chunk) // 2
                print(f"  ! {label} 호출 실패({reason}) → "
                      f"{len(chunk)}건을 {mid}/{len(chunk) - mid} 로 분할 재시도")
                process(chunk[:mid], f"{label}a", split=True)
                time.sleep(1)
                process(chunk[mid:], f"{label}b", split=True)
                return
            global QUOTA_EXHAUSTED, CONFIG_ERROR
            if reason in ("quota", "billing"):
                QUOTA_EXHAUSTED = True
            if reason == "config" and not CONFIG_ERROR:
                CONFIG_ERROR = detail
            for art in chunk:
                lost[art["hash"]] = detail
            capped = " (분할 예산 소진)" if reason in SPLITTABLE_FAILURES else ""
            # 160자로 자르면 429 의 quotaId·quotaValue 가 잘려 **분당 한도인지
            # 일일 한도인지 판정할 수 없다**(2026-08-06 실측: 6 chunk 전부 429 인데
            # 어느 쪽인지 로그로 못 가렸다). 처방이 다르므로 넉넉히 남긴다 —
            # 분당이면 chunk 간 대기, 일일이면 호출 수 자체를 줄여야 한다.
            print(f"  ! batch 큐레이션 실패 ({label}) — {len(chunk)}건 유실{capped}: "
                  f"{detail[:600]}")
            return

        retryable = [
            art for art in chunk
            if art["hash"] in failures
            and not failures[art["hash"]][0].startswith("request:")
        ]
        if retryable:
            print(f"  ! 품질 게이트 재생성: {len(retryable)}건")
            # 검사기 메모가 있던 기사는 그 메모를 게이트 사유 앞에 그대로 둔다 —
            # 게이트 재시도에서 모순 근거가 사라지면 처음 요약으로 돌아간다.
            merged = {art["hash"]: initial_notes.get(art["hash"], []) + failures[art["hash"]]
                      for art in retryable}
            repaired, remaining = run_chunk(retryable, merged, split=split)
            out.update(repaired)
            for art in retryable:
                if art["hash"] in remaining:
                    reasons = remaining[art["hash"]]
                    if any(reason.startswith("integrity:") for reason in reasons):
                        failure = last_integrity_failure.get(art["hash"]) or {}
                        final_integrity_quarantines[art["hash"]] = {
                            "hash": art["hash"],
                            "title": (art.get("title") or "")[:120],
                            "link": art.get("link", ""),
                            "reason": ", ".join(reasons)[:240],
                            "concerns": list(failure.get("concerns") or ())[:4],
                        }
                        if failure:
                            INTEGRITY_QUARANTINE_OUTPUTS[art["hash"]] = failure
                    print(
                        f"  ! 큐레이션 격리 '{art['title'][:35]}': "
                        + ", ".join(reasons)
                    )

    for start in range(0, len(articles), chunk_size):
        process(articles[start:start + chunk_size],
                f"chunk {start // chunk_size + 1}")

        # 무료 티어 분당 한도 배려 — chunk 사이 짧은 대기
        if start + chunk_size < len(articles):
            time.sleep(3)

    if lost:
        print(f"  ! 큐레이션 유실 {len(lost)}/{len(articles)}건 — "
              f"delivery_log.jsonl 에 기록 (fallback 큐레이션으로 넘어감)")
        append_curation_failure(lost, articles, path=log_path)

    if final_integrity_quarantines:
        count = len(final_integrity_quarantines)
        # '제외했다'고 말하면 안 된다 — 이 기사들은 sent 로 마킹되지 않아 다음
        # 수집에서 다시 요약된다(실측 2026-09-26~27: 같은 WNN 기사가 9회 연속 이
        # 목록에 올랐다). 사실대로 '이번 수집에서 뺐다'고 말한다.
        append_quality_event(
            "article-integrity-quarantine",
            "AI 요약이 원문과 맞지 않는 기사를 이번 수집에서 뺐습니다",
            (f"AI가 만든 제목·요약이 원문과 다른 내용을 가리키는 기사 {count}건을 "
             "두 번 만들어 봐도 맞지 않아 이번 수집에서 뺐습니다. 다음 수집에서 다시 "
             f"만들어 보고, {integrity_hold.HOLD_AFTER_RUNS}번 연속이면 보류합니다."
             + example_titles(list(final_integrity_quarantines.values()))),
            severity="critical", min_occurrences=1,
            level="attention",
            impact="없음 — 해당 기사만 늦어지거나 빠지고, 나머지 뉴스와 서비스는 정상입니다.",
            action="필요 없음 — 같은 기사가 며칠째 반복되면 알려 주세요.",
            technical=(f"stage=curation-regen quarantined={count} "
                       + "; ".join(str(row.get("reason") or "")[:80]
                                   for row in list(final_integrity_quarantines.values())[:3])),
            fingerprint=operational_monitoring.count_fingerprint("regen", count),
            items=list(final_integrity_quarantines.values()),
            path=log_path,
        )

    # 조용히 지우면 프롬프트가 망가진 것을 아무도 모른다. 실측 기준선: 옛 프롬프트에서
    # implication 의 48%(64건 중 31건)가 여기 걸렸다. 새 프롬프트로 이 비율이
    # 떨어지지 않으면 프롬프트가 안 먹은 것이다.
    if HOLLOW_IMPLICATION_DROPS:
        print(f"  ! 빈껍데기 해석 {len(HOLLOW_IMPLICATION_DROPS)}/{len(articles)}건 폐기 "
              f"(재생성 안 함 — 빈칸이 낫다)")
        for line in HOLLOW_IMPLICATION_DROPS[:5]:
            print(f"      · {line}")
        HOLLOW_IMPLICATION_DROPS.clear()

    # 이 줄이 0 이 아니면 모델이 원문에 없는 사람을 불러왔다는 뜻이다. 계속 커지면
    # 프롬프트가 아니라 모델·본문 수집 쪽을 봐야 한다.
    if UNSOURCED_NAME_DROPS:
        print(f"  ! 원문과 성이 어긋난 실명 {len(UNSOURCED_NAME_DROPS)}건 제거 (직함만 남김)")
        for line in UNSOURCED_NAME_DROPS[:5]:
            print(f"      · {line}")
        UNSOURCED_NAME_DROPS.clear()

    # 이 줄은 본문 수집 실패율을 해석 손실로 환산해 보여 준다. 위의 [body] 로그가
    # '몇 건을 못 받았나'를 말한다면 여기는 '그래서 화면에서 무엇이 빠졌나'다.
    if NO_BODY_INTERPRETATION_DROPS:
        print(f"  ! 본문 없이 쓰인 해석 {len(NO_BODY_INTERPRETATION_DROPS)}건 제거 "
              f"(제목만으로는 '왜 중요한가'를 쓸 근거가 없다)")
        for line in NO_BODY_INTERPRETATION_DROPS[:5]:
            print(f"      · {line}")
        NO_BODY_INTERPRETATION_DROPS.clear()

    if oq_verdicts:
        blocked: dict[str, int] = {}
        for row in oq_verdicts.values():
            blocked[row.get("reason") or "accepted"] = \
                blocked.get(row.get("reason") or "accepted", 0) + 1
        print(f"  · open_question 게이트: must_read {len(oq_verdicts)}건 → "
              + " / ".join(f"{k} {v}" for k, v in sorted(blocked.items())))
        append_open_question_stats(oq_verdicts, path=log_path)

    return out


def resolve_rss_domain(src: dict, item: dict) -> str:
    """RSS 항목의 출처 도메인.

    기관 site: 피드는 domain_label 이 이미 정확하므로 그대로 쓰고,
    매체가 섞이는 키워드 검색 피드(resolve_publisher=True)만 <source> 의
    실제 매체 도메인으로 복원한다 — 전건이 news.google.co.kr 로 뭉개지면
    카드에 매체명이 안 보이고 신뢰도 점수도 매길 수 없다.
    """
    if src.get("resolve_publisher") and item.get("publisher_domain"):
        return item["publisher_domain"]
    return src.get("domain_label") or get_domain(item["link"])


def publisher_of(entry) -> tuple[str, str]:
    """RSS <source> 에서 발행 매체명·도메인 추출. (Google News 검색 피드용)

    Google News 검색 RSS 의 link 는 news.google.com 리다이렉트라 실제 매체를 알 수
    없다. 대신 각 entry 의 <source url="https://www.electimes.com">전기신문</source>
    에 원 매체가 그대로 들어 있다.
    """
    src = entry.get("source") or {}
    try:
        name = (src.get("title") or "").strip()
        href = (src.get("href") or "").strip()
    except AttributeError:      # feedparser 가 dict 아닌 값을 준 경우
        return "", ""
    return name, get_domain(href) if href else ""


def strip_title_suffix(title: str, publisher: str) -> str:
    """제목 끝의 ' - 매체명' 반복 제거 (Google News 표기 습관)."""
    if not publisher:
        return title
    return split_title_publisher(title, publisher)[0]


def fetch_rss(url: str, source_name: str = "") -> list[dict]:
    import feedparser

    try:
        feed = feedparser.parse(url, agent="nuclear-news-bot/1.0")
        status = int(feed.get("status") or 0)
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
        # feedparser 는 XML 파싱·네트워크 오류를 예외 대신 bozo 로 돌려주는 일이
        # 많다. 일부 엔트리를 건졌다면 사용하되, 0건+bozo 는 '조용한 날'이 아니라
        # 장애로 기록해야 파서 변경을 감지할 수 있다.
        if feed.get("bozo") and not feed.entries:
            raise RuntimeError(f"feed parse failed: {feed.get('bozo_exception')}")
        out = []
        for entry in feed.entries:
            link = entry.get("link", "")
            title = entry.get("title", "")
            description = entry.get("summary", "") or entry.get("description", "")
            pub = None
            if entry.get("published_parsed"):
                pub = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            elif entry.get("updated_parsed"):
                pub = datetime(*entry.updated_parsed[:6], tzinfo=timezone.utc)
            if not link or not title or not pub:
                continue
            pub_name, pub_domain = publisher_of(entry)
            raw_title = strip_html(title)
            host = (urlparse(link).hostname or "").lower()
            if host.endswith("news.google.com"):
                clean_title, inferred_publisher = split_title_publisher(raw_title, pub_name)
                pub_name = pub_name or inferred_publisher
            else:
                clean_title = strip_title_suffix(raw_title, pub_name)
            if pub_name and not pub_domain:
                pub_domain = source_profile("", pub_name).get("domain", "")
            out.append({
                "link": normalize_url(link),
                "raw_link": link,
                # Google News 는 제목 끝에 " - 매체명" 을 붙인다 (때로 두 번) → 제거.
                # 큐레이션·중복판정에 매체명이 섞여 들어가는 것을 막는다.
                "title": clean_title,
                # 기사에서 딸려온 기자 메일은 저장 전에 지운다(data_quality.strip_emails).
                "description": strip_emails(strip_html(description)),
                "pub": pub,
                "publisher": pub_name,
                "publisher_domain": pub_domain,
            })
        # bozo 인데 항목을 건진 경우는 위에서 raise 하지 않고 여기까지 온다.
        # 그 조용한 부분 실패가 계기에 남아야 파서·포맷 변경을 볼 수 있다.
        _record_source_diagnostics(
            source_name or url, entries=len(feed.entries), usable=len(out),
            newest_pub=max((row["pub"] for row in out), default=None),
            bozo=bool(feed.get("bozo")), bozo_exception=feed.get("bozo_exception"))
        return out
    except Exception as e:
        key = source_name or url
        SOURCE_FETCH_ERRORS[key] = f"{type(e).__name__}: {e}"[:240]
        print(f"  ! RSS fetch failed for {url}: {e}")
        return []


def _board_datetime(value: str) -> datetime | None:
    normalized = str(value or "").strip().replace(".", "-")[:10]
    try:
        return datetime.strptime(normalized, "%Y-%m-%d").replace(tzinfo=KST)
    except ValueError:
        return None


def _official_board_item(base_url: str, href: str, title: str, description: str,
                         published: str, publisher: str, domain: str) -> dict | None:
    pub = _board_datetime(published)
    clean_title = re.sub(r"^(?:\[?(?:보도|설명|참고자료)\]?\s*)+", "", strip_html(title)).strip()
    link = normalize_url(urljoin(base_url, html.unescape(href)))
    if not pub or not clean_title or invalid_url_reason(link):
        return None
    return {
        "link": link,
        "raw_link": link,
        "title": clean_title,
        "description": strip_emails(strip_html(description)),
        "pub": pub,
        "publisher": publisher,
        "publisher_domain": domain,
    }


def parse_khnp_board(page: str, *, publisher: str = "한국수력원자력",
                     domain: str = "khnp.co.kr") -> list[dict]:
    """한수원 보도자료 목록 fixture를 직접 원문 URL로 변환한다."""
    out = []
    for block in re.findall(r'<li class="p-media">([\s\S]*?)</li>', page, re.I):
        href = re.search(r'<a href="([^"]*selectBbsNttView\.do[^"]*)"', block, re.I)
        title = re.search(r'<em class="p-media__heading-text title">([\s\S]*?)</em>', block, re.I)
        desc = re.search(r'<p class="txt">([\s\S]*?)</p>', block, re.I)
        day = re.search(r'<time>([^<]+)</time>', block, re.I)
        if not (href and title and day):
            continue
        item = _official_board_item(
            "https://www.khnp.co.kr/main/", href.group(1), title.group(1),
            desc.group(1) if desc else "", day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_kaeri_board(page: str, *, publisher: str = "한국원자력연구원",
                      domain: str = "kaeri.re.kr") -> list[dict]:
    """KAERI 보도자료 목록 fixture를 직접 원문 URL로 변환한다."""
    out = []
    for block in re.findall(r'<li class="item">([\s\S]*?)</li>', page, re.I):
        href = re.search(r'<a href="([^"]*/board/view[^"]*)"', block, re.I)
        title = re.search(r'<strong>([\s\S]*?)</strong>', block, re.I)
        desc = re.search(r'<span class="desc">([\s\S]*?)</span>', block, re.I)
        day = re.search(r'<dd>\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</dd>', block, re.I)
        if not (href and title and day):
            continue
        item = _official_board_item(
            "https://www.kaeri.re.kr/", href.group(1), title.group(1),
            desc.group(1) if desc else "", day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_nssc_rows(rows: list[dict], *, publisher: str = "원자력안전위원회",
                    domain: str = "nssc.go.kr") -> list[dict]:
    """원안위 JSON 목록을 공식 BoardView 링크로 변환한다."""
    out = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("BBS_SEQ"):
            continue
        href = (
            "/ko/cms/FR_BBS_CON/BoardView.do?"
            f"BBS_SEQ={row['BBS_SEQ']}&BOARD_SEQ=5&CONTENTS_NO=1&MENU_ID=190&SITE_NO=2"
        )
        item = _official_board_item(
            "https://www.nssc.go.kr/", href, row.get("SUBJECT", ""),
            row.get("CONTENTS", ""), row.get("WRITE_DATE", ""), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_motir_board(page: str, *, publisher: str = "산업통상부",
                      domain: str = "motir.go.kr") -> list[dict]:
    """산업부 RSS 장애 시 보도·참고자료 HTML 목록을 읽는다."""
    out = []
    for block in re.findall(r"<tr\b[^>]*>([\s\S]*?)</tr>", page, re.I):
        href = re.search(r'<a href="([^"]*/ATCL3f49a5a8c/[^"]+/view[^"]*)"', block, re.I)
        title = re.search(r'<div class="board-link">[\s\S]*?<a[^>]*>([\s\S]*?)</a>', block, re.I)
        day = re.search(r'<td>\s*(\d{4}-\d{2}-\d{2})\s*</td>', block, re.I)
        if not (href and title and day):
            continue
        item = _official_board_item(
            "https://www.motir.go.kr/", href.group(1), title.group(1), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_nssc_home(page: str, *, publisher: str = "원자력안전위원회",
                    domain: str = "nssc.go.kr") -> list[dict]:
    """원안위 JSON 게시판 장애 시 홈페이지의 최신 보도자료를 읽는다."""
    out = []
    for block in re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", page, re.I):
        href = re.search(r'<a href="([^"]*BOARD_SEQ=5(?:&|&amp;)BBS_SEQ=[^"]+)"[^>]*>([\s\S]*?)</a>', block, re.I)
        day = re.search(r'<span>\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</span>', block, re.I)
        if not (href and day):
            continue
        item = _official_board_item(
            "https://www.nssc.go.kr/", href.group(1), href.group(2), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_kaif_board(page: str, *, publisher: str = "한국원자력산업협회",
                     domain: str = "kaif.or.kr") -> list[dict]:
    out = []
    for block in re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", page, re.I):
        href = re.search(r'<a href="([^"]*gbn=view(?:&|&amp;)ix=\d+[^"]*)"', block, re.I)
        title = re.search(r'<div class="subject">([\s\S]*?)</div>', block, re.I)
        day = re.search(r'<div class="date">\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</div>', block, re.I)
        if not (href and title and day):
            continue
        item = _official_board_item(
            "https://www.kaif.or.kr/ko/", href.group(1), title.group(1), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_kinac_board(page: str, *, publisher: str = "한국원자력통제기술원",
                      domain: str = "kinac.re.kr") -> list[dict]:
    out = []
    for block in re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", page, re.I):
        href = re.search(r'<a href="([^"]*/board/view[^"]*menuId=MN0000000490[^"]*)"', block, re.I)
        title = re.search(r'<p class="title">([\s\S]*?)</p>', block, re.I)
        day = re.search(r'<p class="date">\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</p>', block, re.I)
        if not (href and title and day):
            continue
        item = _official_board_item(
            "https://www.kinac.re.kr/", href.group(1), title.group(1), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_korad_board(page: str, *, publisher: str = "한국원자력환경공단",
                      domain: str = "korad.or.kr") -> list[dict]:
    out = []
    for block in re.findall(r"<tr\b[^>]*>([\s\S]*?)</tr>", page, re.I):
        key = re.search(r'data-keyValue="(\d+)"', block, re.I)
        title = re.search(r'<td[^>]*class="[^"]*title[^"]*"[^>]*>[\s\S]*?<span>([\s\S]*?)</span>', block, re.I)
        day = re.search(r'<td[^>]*class="[^"]*adddate[^"]*"[^>]*>\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</td>', block, re.I)
        if not (key and title and day):
            continue
        href = f"/korad/board/view.do?board_idx={key.group(1)}&manage_idx=24&menu_idx=56"
        item = _official_board_item(
            "https://www.korad.or.kr/", href, title.group(1), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_ismr_board(page: str, *, publisher: str = "혁신형 SMR 기술개발사업단",
                     domain: str = "ismr.or.kr") -> list[dict]:
    out = []
    for block in re.findall(r'<div class="board-list-item">([\s\S]*?)</div>\s*</div>', page, re.I):
        href = re.search(r'<a href="([^"]+/newsletter/\d+)" class="subj">([\s\S]*?)</a>', block, re.I)
        day = re.search(r'<span class="date-text">\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</span>', block, re.I)
        if not (href and day):
            continue
        item = _official_board_item(
            "https://www.ismr.or.kr/", href.group(1), href.group(2), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def parse_snu_niftep_board(page: str, *, publisher: str = "서울대 원자력미래기술정책연구소",
                           domain: str = "niftep.snu.ac.kr") -> list[dict]:
    out = []
    for block in re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", page, re.I):
        anchor = re.search(
            r'<a href="javascript:;" onclick="eclick\(\'view\',(\d+)\)">([\s\S]*?)</a>',
            block, re.I)
        day = re.search(r'<div class="td inf col_date">\s*(\d{4}[.-]\d{2}[.-]\d{2})\s*</div>', block, re.I)
        if not (anchor and day):
            continue
        href = f"/kr/sub/notice/lab.asp?mode=view&idx={anchor.group(1)}"
        item = _official_board_item(
            "https://niftep.snu.ac.kr/", href, anchor.group(2), "",
            day.group(1), publisher, domain,
        )
        if item:
            out.append(item)
    return out


def _official_request(method: str, url: str, **kwargs):
    """Retry bounded connection faults inside one crawl run."""
    import requests

    request = getattr(requests, method)
    for attempt in range(2):
        try:
            return request(url, timeout=(8, 20), **kwargs)
        except (requests.ConnectTimeout, requests.ConnectionError):
            if attempt == 1:
                raise


def fetch_official_direct(src: dict) -> list[dict]:
    """국내 공식기관 게시판을 직접 읽는다. 한 기관 실패는 빈 목록으로 격리한다."""
    items = _fetch_official_direct(src)
    if not items and src.get("name") not in SOURCE_FETCH_ERRORS:
        SOURCE_FETCH_ERRORS[src.get("name", "?")] = "RuntimeError: parser returned no items"
    # 게시판은 개편돼도 200 을 준다. 가장 최근 글이 언제 것인지를 남겨야
    # '조용한 기관'과 '멈춘 게시판'을 나중에 가를 수 있다.
    _record_source_diagnostics(
        src.get("name", ""), entries=len(items), usable=len(items),
        newest_pub=max((row.get("pub") for row in items
                        if isinstance(row.get("pub"), datetime)), default=None))
    return items


def _fetch_official_direct(src: dict) -> list[dict]:
    import requests

    try:
        headers = {"User-Agent": "nuclear-news-bot/1.0"}
        if src["kind"] == "motir_rss_post":
            import feedparser
            try:
                response = _official_request("post", src["url"], headers=headers)
                response.raise_for_status()
                feed = feedparser.parse(response.content)
                out = []
                for entry in feed.entries:
                    item = _official_board_item(
                        "https://www.motir.go.kr/", entry.get("link", ""),
                        entry.get("title", ""), entry.get("description", ""),
                        entry.get("published", ""), src["publisher"], src["domain_label"],
                    )
                    if item:
                        out.append(item)
                if out:
                    return out
            except Exception as exc:
                print(
                    "  ! 산업부 RSS 실패 — HTML 예비 경로 사용: "
                    f"{type(exc).__name__}: {exc}"
                )
            response = _official_request(
                "get", "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c?pageIndex=1",
                headers=headers)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            return parse_motir_board(response.text, publisher=src["publisher"], domain=src["domain_label"])
        if src["kind"] == "nssc_json":
            payload = {
                "pageNo": "1", "pagePerCnt": "15", "MENU_ID": "190",
                "CONTENTS_NO": "", "SITE_NO": "2", "BOARD_SEQ": "5",
                "BBS_SEQ": "", "CATE_SEQ": "", "SEARCH_FLD": "", "SEARCH": "",
            }
            try:
                response = _official_request("post", src["url"], data=payload, headers=headers)
                response.raise_for_status()
                rows = ((response.json().get("data") or {}).get("list") or [])
                out = parse_nssc_rows(rows, publisher=src["publisher"], domain=src["domain_label"])
                if out:
                    return out
            except Exception as exc:
                print(
                    "  ! 원안위 JSON 실패 — 홈페이지 예비 경로 사용: "
                    f"{type(exc).__name__}: {exc}"
                )
            response = _official_request("get", "https://www.nssc.go.kr/", headers=headers)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            return parse_nssc_home(response.text, publisher=src["publisher"], domain=src["domain_label"])
        response = _official_request("get", src["url"], headers=headers)
        response.raise_for_status()
        response.encoding = response.apparent_encoding or response.encoding
        parsers = {
            "khnp_html": parse_khnp_board,
            "kaeri_html": parse_kaeri_board,
            "snu_niftep_html": parse_snu_niftep_board,
            "kaif_html": parse_kaif_board,
            "korad_html": parse_korad_board,
            "kinac_html": parse_kinac_board,
            "ismr_html": parse_ismr_board,
        }
        parser = parsers.get(src["kind"])
        if parser:
            return parser(response.text, publisher=src["publisher"], domain=src["domain_label"])
        return []
    except Exception as exc:
        SOURCE_FETCH_ERRORS[src.get("name", "?")] = f"{type(exc).__name__}: {exc}"[:240]
        print(f"  ! 공식기관 직접 수집 실패 [{src.get('name')}]: {exc}")
        return []


def assign_feed_from_title(title: str) -> str:
    t = title.lower()
    return "SMR" if any(h in t for h in SMR_HINTS) else "정책"


def passes_source_keyword_gate(src: dict, item: dict) -> bool:
    """`require_keywords` 를 단 출처만 제목·요약에서 키워드를 확인한다.

    Google News 는 매체에 따라 `site:` 쿼리에 붙인 괄호 키워드를 통째로 무시한다
    (실측 2026-08-05 Euractiv: `site:euractiv.com (nuclear OR reactor OR SMR OR
    uranium) when:2d` 23건 중 원자력 기사 3건. 나머지는 양모·Ozempic·셍겐).
    같은 실패로 Le Figaro·電気新聞이 후보에서 탈락한 전례가 있다. 피드를 버리는
    대신 수집 단계에서 한 번 거른다 — 큐레이션 LLM 에 넣기 전에 잘라야 토큰이
    안 샌다.
    """
    keywords = src.get("require_keywords")
    if not keywords:
        return True
    haystack = f"{item.get('title', '')} {item.get('description', '')}".lower()
    return any(keyword in haystack for keyword in keywords)


def canonical_replacement_allowed(existing: dict, candidate: dict) -> bool:
    """Google News 링크는 제목·매체·목표 도메인이 모두 같을 때만 원문으로 바꾼다."""
    existing_host = (urlparse(existing.get("link", "")).hostname or "").lower()
    candidate_host = (urlparse(candidate.get("link", "")).hostname or "").lower()
    if not existing_host.endswith("news.google.com") or candidate_host.endswith("news.google.com"):
        return False
    same_title = normalize_title(existing.get("title", "")) == normalize_title(candidate.get("title", ""))
    same_publisher = normalized_search_key(existing.get("publisher", "")) == normalized_search_key(candidate.get("publisher", ""))
    existing_domain = existing.get("domain") or existing.get("publisher_domain") or ""
    candidate_domain = candidate.get("domain") or candidate.get("publisher_domain") or get_domain(candidate.get("link", ""))
    return bool(same_title and same_publisher and existing_domain and existing_domain == candidate_domain)


def normalized_search_key(value: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", str(value or "").casefold())


def collect_discovery(state: dict, anchors: list[str], negative_terms: str = "") -> list[dict]:
    """discovery 가 세운 쿼리를 네이버로 던지고 성과를 기록한다.

    쿼리 생성은 discovery.py 가 결정적으로 하고(LLM 0회), 여기서는 실행과 상태
    기록만 한다. 쿼리마다 따로 도는 이유는 **성과를 쿼리 단위로 남기기 위해서**다
    — 합쳐 돌리면 어느 조합이 헛도는지 알 수 없어 냉각을 걸 수 없다.
    네트워크 호출 수는 합쳐 돌 때와 같다.
    """
    import discovery

    rows = discovery.load_recent_archive_rows()
    if not rows:
        print("[discovery] 아카이브 비어 있음 → 건너뜀")
        return []
    registry = entity_match.load_entity_registry()
    dstate = discovery.load_state()
    queries, dstate = discovery.plan_queries(rows, registry, dstate)
    if not queries:
        # 0건의 사유를 가른다 — 예산 소진과 '물을 게 없음'은 대응이 정반대인데
        # 한 문장으로 뭉뚱그리면 예산을 늘려야 할 때 냉각 설정을 들여다보게 된다.
        spent = int((dstate.get("spent") or {}).get("count") or 0)
        if spent >= discovery.DAILY_QUERY_BUDGET:
            print(f"[discovery] 오늘 예산 소진 "
                  f"({spent}/{discovery.DAILY_QUERY_BUDGET}) → 건너뜀")
        else:
            print("[discovery] 쿼리 0건(전부 냉각 중이거나 씨앗 없음)")
        return []

    out: list[dict] = []
    results: list[dict] = []
    for spec in queries:
        found = collect_articles(f"discovery:{spec['entity_id']}", [spec["query"]],
                                 anchors, state, negative_terms=negative_terms)
        for article in found:
            article["discovery_entity"] = spec["entity_id"]
        out.extend(found)
        # collect_articles 는 article_seen 으로 이미 본 URL 을 걸러 내므로
        # 여기 남은 것은 정의상 전부 신규다.
        results.append({**spec, "result_count": len(found), "new_article_count": len(found)})

    dstate = discovery.record_results(dstate, results)
    dstate = discovery.prune_state(dstate)
    discovery.save_state(dstate)
    yielded = sum(1 for r in results if r["new_article_count"])
    spent = int((dstate.get("spent") or {}).get("count") or 0)
    print(f"[discovery] 쿼리 {len(queries)}건 → 신규 {len(out)}건 "
          f"(성과 있는 쿼리 {yielded}건, 엔티티 {len({q['entity_id'] for q in queries})}개, "
          f"오늘 {spent}/{discovery.DAILY_QUERY_BUDGET})")
    return out


def collect_adaptive(state: dict, config: dict, anchors: list[str],
                     negative_terms: str = "") -> list[dict]:
    """신규 이슈 탐색 — 사전에 없는 이름으로 만든 **임시** 검색어를 던진다.

    discovery 와 예산이 완전히 갈려 있다(별도 상태 파일 · 별도 총량). 이 함수가
    실패해도 discovery 는 이미 돌았고 그 반대도 마찬가지다 — 둘 다 비치명 경로다.

    `config` 를 받는 이유는 예산이 아니라 **중복 방지**다. 고정 키워드와 같은
    질의를 임시 검색어로 또 만들면 같은 검색을 두 번 던지고, 그 낭비는 로그에
    '유입 0건'으로만 보여서 원인을 되짚을 수 없다.
    """
    import adaptive_discovery
    import discovery

    rows = discovery.load_recent_archive_rows(days=adaptive_discovery.NOVELTY_HISTORY_DAYS)
    if not rows:
        print("[adaptive] 아카이브 비어 있음 → 건너뜀")
        return []
    registry = entity_match.load_entity_registry()
    astate = adaptive_discovery.load_state()

    fixed = [str(kw) for group in config.values() if isinstance(group, dict)
             for kw in (group.get("keywords") or [])]
    # discovery 가 쓰는 질의도 중복 대상이다. 상태 파일에 남은 것이 곧 그 목록이다.
    try:
        known_discovery = [str(row.get("query") or "")
                           for row in (discovery.load_state().get("queries") or {}).values()]
    except Exception:  # noqa: BLE001 — 중복 방지 재료일 뿐 없어도 돈다
        known_discovery = []

    queries, astate = adaptive_discovery.plan_queries(
        rows, registry, astate,
        fixed_queries=fixed,
        discovery_queries=known_discovery,
        console=admin_overrides.learned_terms(),
    )
    summary = adaptive_discovery.summary(astate)
    if not queries:
        # discovery 와 같은 이유로 0건의 사유를 가른다 — 예산 소진과 '물을 게
        # 없음'은 대응이 정반대다.
        if summary["spent_today"] >= adaptive_discovery.DAILY_QUERY_BUDGET:
            print(f"[adaptive] 오늘 예산 소진 "
                  f"({summary['spent_today']}/{adaptive_discovery.DAILY_QUERY_BUDGET}) → 건너뜀")
        else:
            print(f"[adaptive] 질의 0건 (추적 중 {summary['active']}개, "
                  f"오늘 신규 {summary['minted_today']}개)")
        adaptive_discovery.save_state(adaptive_discovery.prune_state(astate))
        return []

    out: list[dict] = []
    results: list[dict] = []
    for spec in queries:
        found = collect_articles(f"adaptive:{spec['term_id']}", [spec["query"]],
                                 anchors, state, negative_terms=negative_terms)
        for article in found:
            article["adaptive_term"] = spec["term"]
        out.extend(found)
        # collect_articles 가 article_seen 으로 이미 본 URL 을 걸러 내므로
        # 여기 남은 것은 정의상 전부 신규다(discovery 와 같은 계약).
        results.append({**spec, "result_count": len(found), "new_article_count": len(found)})

    astate = adaptive_discovery.record_results(astate, results)
    astate = adaptive_discovery.sweep(astate)
    astate = adaptive_discovery.prune_state(astate)
    adaptive_discovery.save_state(astate)
    summary = adaptive_discovery.summary(astate)
    yielded = sum(1 for r in results if r["new_article_count"])
    print(f"[adaptive] 질의 {len(queries)}건 → 신규 {len(out)}건 "
          f"(성과 있는 검색어 {yielded}건, 추적 중 {summary['active']}/{summary['capacity']}개, "
          f"승격 후보 {summary['promote_candidates']}개, "
          f"오늘 {summary['spent_today']}/{adaptive_discovery.DAILY_QUERY_BUDGET})")
    return out


def collect_rss_articles(state: dict) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS * 4)
    # 게시판은 날짜만 준다. _board_datetime 이 자정(KST)으로 박으므로 어제 자
    # 보도자료가 24시간 창 앞에서 이미 21.5시간 과거다 — 실측(2026-08-08) 게시판
    # 4곳이 45건을 정상 반환하고도 통과 0건이었다. 공식 원문은 카드에 근거로 붙는
    # 게 목적이고 P1 부착 창이 21일이라, 수집 창만 좁을 이유가 없다.
    official_cutoff = datetime.now(timezone.utc) - timedelta(days=OFFICIAL_LOOKBACK_DAYS)
    by_title: dict[str, dict] = {}
    SOURCE_FETCH_ERRORS.clear()
    counts: dict[str, int] = {}
    kept: dict[str, int] = {}

    # 공식기관을 먼저 넣는다. 같은 제목이 Google News 경유 피드에도 있으면 직접
    # 원문이 by_title 을 선점해 canonical URL과 primary 분류가 보존된다.
    for src in OFFICIAL_DIRECT_SOURCES + RSS_SOURCES:
        items = (fetch_official_direct(src) if src.get("kind")
                 else fetch_rss(src["url"], source_name=src["name"]))
        channel = "OFFICIAL" if src.get("kind") else "RSS"
        # cutoff·중복 필터 이전 값이다. 게시판에 닿았느냐 자체가 신호라서,
        # 오늘 새 글이 없어서 0인 것과 파서가 죽어서 0인 것을 굳이 안 섞는다.
        counts[src["name"]] = len(items)
        print(f"[{channel}] {src['name']}: {len(items)} entries")
        src_cutoff = official_cutoff if src.get("kind") else cutoff
        for item in items:
            if item["pub"] < src_cutoff:
                continue
            if invalid_url_reason(item["link"]):
                continue
            h = url_hash(item["link"])
            if article_seen(state, item.get("raw_link") or item["link"]):
                continue
            if is_promotional(item["title"], item["description"]):
                continue
            if not passes_source_keyword_gate(src, item):
                continue

            norm = normalize_title(item["title"])
            if not norm:
                continue
            kept[src["name"]] = kept.get(src["name"], 0) + 1

            domain = resolve_rss_domain(src, item)
            candidate = {
                "hash": h,
                "title": item["title"],
                "description": item["description"],
                "link": item["link"],
                "pub": item["pub"],
                "matched": src["name"],
                # 출처 신뢰도 점수. 기관·전문지(TIER1)만 10, 일반 매체는 도메인 점수.
                # 예전엔 RSS 경로 전건이 10이라 일반 언론 기사까지 '1차 소스'로
                # 취급돼 must_read 로 격상되던 문제가 있었다.
                "score": source_score(domain, item.get("publisher", "")),
                "domain": domain,
                "publisher": item.get("publisher", ""),
                "feed": assign_feed_from_title(item["title"]),
            }
            if norm in by_title:
                if canonical_replacement_allowed(by_title[norm], candidate):
                    by_title[norm] = candidate
                continue
            by_title[norm] = candidate

    # sent.json 은 매 run 커밋되므로 이 블록이 곧 소스별 수집 실적 시계열이 된다.
    #
    # counts 만으로는 부족하다 — 실측(2026-08-08) 게시판은 10·15·10·10 건으로 멀쩡한데
    # cutoff 에서 전건이 떨어져 유입은 0이었다. 게시판 도달(counts)과 필터 통과(kept)를
    # 갈라놔야 "파서가 죽었다"와 "닿긴 했는데 안 들어온다"를 구분할 수 있다.
    state["source_yield"] = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "counts": counts,
        "kept": kept,
        "errors": dict(SOURCE_FETCH_ERRORS),
        # 부분 장애용 계기. counts/kept 가 못 보는 것을 본다 — 파서 경고와
        # '피드의 최신 항목이 언제 것인가'.
        "diagnostics": dict(SOURCE_FETCH_DIAGNOSTICS),
    }
    dead = [src["name"] for src in OFFICIAL_DIRECT_SOURCES if not counts.get(src["name"])]
    if dead:
        # 빌드를 깨지 않는다. 외부 게시판 하나 때문에 시간당 수집 전체를 멈추는 건 과하다.
        print(f"::warning title=공식기관 직접 수집 0건::{', '.join(dead)}")

    return list(by_title.values())


def collect_articles(feed_name: str, keywords: list[str], anchors: list[str], state: dict, negative_terms: str = "") -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    by_title: dict[str, dict] = {}
    # 쿼리에 붙이지 않고 수집 후 제목 제외에 쓴다 — search_naver 주석 참고.
    negatives = parse_negative_terms(negative_terms)

    for kw in keywords:
        try:
            items = search_naver(kw)
        except Exception as e:
            print(f"  ! [{feed_name}] '{kw}' search failed: {e}")
            continue

        for item in items:
            raw_link = item.get("originallink") or item.get("link")
            if not raw_link:
                continue
            link = normalize_url(raw_link)
            if invalid_url_reason(link):
                continue

            try:
                pub = parsedate_to_datetime(item["pubDate"])
            except Exception:
                continue
            if pub < cutoff:
                continue

            h = url_hash(link)
            if article_seen(state, raw_link):
                continue

            title = strip_html(item.get("title", ""))
            desc = strip_emails(strip_html(item.get("description", "")))

            if is_rejected_title(title, negatives):
                continue
            if is_promotional(title, desc):
                continue
            if is_stub(desc):
                continue
            if not passes_anchor_filter(title, desc, anchors):
                continue

            domain = get_domain(link)
            profile = source_profile(domain)
            score = source_score(domain, profile.get("publisher", ""))
            if score < MIN_SCORE:
                continue

            norm = normalize_title(title)
            if not norm:
                continue

            existing = by_title.get(norm)
            if existing and existing["score"] >= score:
                continue

            # 네이버가 함께 주는 미러 주소(n.news.naver.com). 신원·dedup 키는 원
            # 매체 주소 그대로이고, 이것은 본문 수집이 원 매체에서 403 을 받을 때
            # 한 번 더 가 보는 대체 주소다(article_body.fetch_bodies). 큐·아카이브
            # 레코드는 필드를 골라 복사하므로 여기 두어도 밖으로 새지 않는다.
            mirror = normalize_url(item.get("link") or "")
            by_title[norm] = {
                "hash": h,
                "title": title,
                "description": desc,
                "link": link,
                "pub": pub,
                "matched": kw,
                "score": score,
                "domain": domain,
                "publisher": profile.get("publisher", ""),
                "feed": feed_name,
                **({"naver_link": mirror}
                   if mirror and mirror != link and "news.naver.com" in mirror else {}),
            }
        time.sleep(0.1)

    return sorted(by_title.values(), key=lambda x: x["pub"])


def _fold_pair(existing: dict, candidate: dict, *, stage: str, reason: str) -> dict:
    """점수 높은 쪽을 대표로 두고, 진 쪽을 근거로 매달아 돌려준다."""
    if candidate.get("score", 0) > existing.get("score", 0):
        winner, loser = candidate, existing
    else:
        winner, loser = existing, candidate
    attach_raw_source(winner, loser, stage=stage, reason=reason)
    return winner


def dedup_exact_candidates(articles: list[dict]) -> list[dict]:
    """URL 정규화 1차, 제목 완전일치 2차로 수집 후보를 결정적으로 줄인다.

    **줄인다 ≠ 지운다.** 예전에는 진 쪽을 그냥 버렸고, 그래서 story 가 만들어질
    무렵에는 이미 매체 수·근거 수가 실제보다 작았다 — `story_outlet_count` 로
    '복수 출처 확인'을 말할 수 없었던 이유가 이것이다. 이제 접힌 기사는 대표의
    `raw_sources` 로 살아남아 story 단계까지 근거를 들고 간다.

    URL 이 같은 쌍은 hash 도 같아서 근거로 합쳐도 매체 수가 늘지 않는다 — 같은
    기사를 두 경로로 받은 것이지 두 매체가 보도한 것이 아니기 때문이다. 제목
    완전일치 쌍은 URL 이 달라 서로 다른 매체로 집계된다.
    """
    by_url: dict[str, dict] = {}
    for article in articles:
        normalized = normalize_url(article.get("link"))
        if invalid_url_reason(normalized):
            continue
        candidate = dict(article)
        candidate["link"] = normalized
        candidate["hash"] = url_hash(normalized)
        existing = by_url.get(normalized)
        if existing is None:
            by_url[normalized] = candidate
            continue
        by_url[normalized] = _fold_pair(existing, candidate,
                                        stage="collect_url", reason="정규화 URL 동일")

    by_title: dict[str, dict] = {}
    for article in by_url.values():
        key = title_key(article.get("title"))
        if not key:
            continue
        existing = by_title.get(key)
        if existing is None:
            by_title[key] = article
            continue
        by_title[key] = _fold_pair(existing, article,
                                   stage="collect_title", reason="제목 완전일치")
    return list(by_title.values())


def copy_richness(link: object, description: object, title: object) -> int:
    """같은 기사 두 사본 중 어느 쪽 재료가 더 충실한가 — 결정적 0~2점.

    +1  링크가 매체 원문 주소다 (Google News 리다이렉트가 아님)
    +1  요약 줄이 정보를 담는다 (비어 있지 않고, 제목 되읊기가 아니고, 40자 이상)

    Google News 검색 RSS 는 요약 칸이 비어 온다(2026-10-09 실측: 14일 캐시의
    Google 사본 전건 source_excerpt 공란). 그래서 같은 기사가 네이버와 Google 로
    들어오면 네이버 사본이 2점, Google 사본이 0점이다.
    """
    score = 0
    url = str(link or "")
    if url and "news.google." not in url:
        score += 1
    desc = clean_text(description)
    if desc and len(desc) >= 40 and title_key(desc) != title_key(title):
        score += 1
    return score


def fold_cross_run_duplicates(
    articles: list[dict],
    curated: dict,
    queue: list[dict],
    state: dict,
    now_iso: str,
    *,
    archive_titles: dict[str, str] | None = None,
) -> tuple[list[dict], set[str], dict]:
    """이전 회차에 이미 판정된 **같은 제목**의 기사를 그 신원(해시)으로 접는다.

    왜: 같은 기사가 네이버 경로와 Google News 경로로 몇 시간 간격으로 들어오면
    URL 해시가 달라 두 번 큐레이션됐다 (2026-10-09 실측: 14일 캐시에 86쌍, 그중
    등급이 갈린 쌍 17). 아카이브는 제목 완전일치로 두 번째를 버리는데 발송은 등급
    높은 쪽을 고르니, **발송된 해시가 아카이브에 없는 고아**가 생겨 웹에서 그
    기사가 사라졌다 (월성 2~4호기 계속운전 — 10/9 국내 2위, 9/29 이후 7건).
    `dedup_exact_candidates` 는 같은 회차 안에서만 접는다. 이 함수가 회차 사이를
    잇는다.

    규칙 (사용자 결정 2026-10-09):
      · 두 번째 사본이 더 빈약하거나 같으면 묻지 않고 접는다 (86쌍 중 85쌍).
      · 더 충실하고 기존 신원이 **아직 발송 전**(큐에 있음)이면 기존 해시를 유지한
        채 충실한 재료로 다시 판정한다 — 반환 기사의 hash 가 기존 해시로 바뀌고
        큐의 옛 항목은 빠지며, 그 해시가 `rejudge` 집합에 들어간다. 호출자는 이
        해시의 캐시를 무시해야 한다.
      · 이미 발송된 신원이면 충실해도 접는다 — 판정은 이미 나갔고 아카이브는 첫
        사본을 들고 있다.
    접힌 URL 은 sent 로 표시해 다음 회차에 같은 접기를 반복하지 않는다.

    `archive_titles` 는 title_key → 아카이브 해시. 캐시(14일)가 만료된 뒤 같은
    제목이 다시 오면 판정할 기존 레코드가 없으므로 그냥 접는다 — 아카이브가 그
    제목을 받지 않으니 통과시켜도 웹에는 못 오르고, 발송되면 고아가 될 뿐이다.
    """
    archive_titles = archive_titles or {}
    curated_titles: dict[str, str] = {}
    for existing_hash, cached in curated.items():
        if not isinstance(cached, dict):
            continue
        key = title_key(cached.get("title"))
        if key:
            # 아카이브가 아는 해시가 우선 — 웹이 들고 있는 신원이 그것이다.
            if archive_titles.get(key) == existing_hash or key not in curated_titles:
                curated_titles[key] = existing_hash

    queued: dict[str, dict] = {}
    for entry in queue:
        if isinstance(entry, dict) and entry.get("hash"):
            queued.setdefault(entry["hash"], entry)

    kept: list[dict] = []
    rejudge: set[str] = set()
    stats = {"folded": 0, "rejudged": 0, "reasons": {}, "samples": []}

    def _fold(article: dict, existing_hash: str, reason: str) -> None:
        state.setdefault("sent", {})[article["hash"]] = now_iso
        stats["folded"] += 1
        stats["reasons"][reason] = stats["reasons"].get(reason, 0) + 1
        if len(stats["samples"]) < 5:
            stats["samples"].append(
                f"{article.get('title', '')[:40]} ← {existing_hash[:8]} ({reason})")

    for article in articles:
        current_hash = article.get("hash", "")
        if not current_hash or current_hash in curated:
            kept.append(article)
            continue
        key = title_key(article.get("title"))
        existing_hash = archive_titles.get(key) or curated_titles.get(key) if key else ""
        if not existing_hash or existing_hash == current_hash:
            kept.append(article)
            continue

        previous = curated.get(existing_hash)
        if not isinstance(previous, dict):
            _fold(article, existing_hash, "archive_only")
            continue
        queue_entry = queued.get(existing_hash)
        if queue_entry is None:
            _fold(article, existing_hash, "already_sent")
            continue
        new_rich = copy_richness(article.get("link"), article.get("description"),
                                 article.get("title"))
        old_rich = copy_richness(previous.get("link"), queue_entry.get("source_excerpt"),
                                 previous.get("title"))
        if new_rich <= old_rich:
            _fold(article, existing_hash, "poorer_or_equal")
            continue

        # 더 충실한 사본 — 기존 신원으로 다시 판정한다.
        state.setdefault("sent", {})[current_hash] = now_iso
        queue[:] = [entry for entry in queue
                    if not (isinstance(entry, dict) and entry.get("hash") == existing_hash)]
        promoted = dict(article)
        promoted["hash"] = existing_hash
        kept.append(promoted)
        rejudge.add(existing_hash)
        stats["rejudged"] += 1
        if len(stats["samples"]) < 5:
            stats["samples"].append(
                f"{article.get('title', '')[:40]} → {existing_hash[:8]} 재판정"
                f"(재료 {old_rich}→{new_rich})")

    return kept, rejudge, stats


SECTION_LABEL = {
    "khnp": "🇰🇷 한수원",
    "domestic": "🏛️ 국내",
    "international": "🌐 해외",
    "smr": "🔋 SMR",
}
CATEGORY_EMOJI = {"정책": "🏛", "기술": "⚙️", "시장": "📈", "규제": "📋"}


def format_must_read(article: dict, curation: dict) -> str:
    section = curation.get("section", "domestic")
    category = curation.get("category", "정책")
    section_lbl = SECTION_LABEL.get(section, section)
    cat_emoji = CATEGORY_EMOJI.get(category, "📌")

    original_title = article["title"]
    title_kr = curation.get("title_kr") or original_title
    show_original = title_kr.strip() != original_title.strip()

    why = html.escape(curation.get("why_important", ""))
    related = curation.get("related_reports") or []

    parts = [f"🔴 <b>[{section_lbl}] {cat_emoji} [{category}]</b> {html.escape(title_kr)}"]
    if show_original:
        parts.append(f"\n<i>{html.escape(original_title)}</i>")
    if why:
        parts.append(f"\n💡 {why}")
    if related:
        report_str = ", ".join(html.escape(r) for r in related)
        parts.append(f"\n📚 관련 사내 보고서: <i>{report_str}</i>")
    parts.append(f"\n🔗 {article['link']}")
    return "".join(parts)


def main() -> None:
    # keywords.json 이 기본이고, 콘솔에서 더하거나 뺀 말이 그 위에 얹힌다.
    # 덧칠은 파일을 덮어쓰지 않는다 — 저장소 손편집과 콘솔 편집이 서로를 지우지
    # 않게 하려는 것이 이 구조의 목적이다(admin_overrides 모듈 주석).
    config = admin_overrides.keywords_config(
        json.loads(KEYWORDS_FILE.read_text(encoding="utf-8")))
    overlay = admin_overrides.summary()
    if overlay["total"]:
        print(f"[admin] 콘솔 판정 {overlay['total']}건 적용 "
              f"(동기화 {overlay['synced_at'] or '기록 없음'})")
    state = load_state()
    curated = load_curated()
    queue = load_queue()
    # 안전장치: daily-brief clear 가 실패해 큐가 쌓여도 3일 지난 항목은 제거
    # (이미 발송됐을 것 — 무한 반복 방지)
    _qcut = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    _before = len(queue)
    queue = [q for q in queue if (q.get("queued_at") or "9999") >= _qcut]
    if len(queue) < _before:
        print(f"큐 정리: {_before} → {len(queue)} (3일 경과 제거)")
    reports_kb = load_reports_kb()
    print(f"Loaded {len(reports_kb)} reports from KB")

    sent_immediate = 0
    queued = 0
    dropped = 0
    # 큐에 들어간 항목 중 features 없는 건수. 결손은 로그에 아무 흔적을 남기지
    # 않아서, must_read 의 상당수가 랭킹에서 사실상 빠져 있다는 사실이 몇 달간
    # 보이지 않았다. 큐에 들어가면 sent 마킹으로 되돌릴 수 없으므로 이 값이 0 에
    # 수렴하는지가 S1 의 성패다. 근거: docs/score_distribution.md §4.
    features_missing = 0
    skipped_quota = 0
    skipped_config = 0
    fallback_held: list[dict] = []
    integrity_held: list[dict] = []
    topic_gate.reset()
    # 모듈 전역이라 한 프로세스에서 두 번 돌면 이전 실행의 판정이 남는다.
    global QUOTA_EXHAUSTED, CONFIG_ERROR
    QUOTA_EXHAUSTED = False
    CONFIG_ERROR = ""
    INTEGRITY_QUARANTINE_OUTPUTS.clear()
    # 원문 대조 격리의 뒤처리 재료(integrity_shadow · integrity_hold).
    collect_quarantines: dict[str, dict] = {}
    integrity_passed: set[str] = set()
    # 원문 대조엔 걸렸지만 원문 검사기가 '맞음'이라 해 내보낸 기사(하루 점검에 나열).
    integrity_released: list[dict] = []
    run_now = datetime.now(timezone.utc)
    now_iso = run_now.isoformat()

    all_candidates: list[dict] = []

    for feed_name, feed_cfg in config.items():
        kw_list = feed_cfg["keywords"]
        anchors = feed_cfg.get("anchors", [])
        negative_terms = feed_cfg.get("negative_terms", "")
        print(f"[{feed_name}] {len(kw_list)} keywords (neg: '{negative_terms}')")
        articles = collect_articles(feed_name, kw_list, anchors, state, negative_terms=negative_terms)
        print(f"[{feed_name}] {len(articles)} candidates from Naver")
        all_candidates.extend(articles)

    # 후속 발굴 — 고정 키워드가 못 잡는 '상태가 뒤집힌 사건'을 물으러 간다.
    # 비치명: 실패해도 크롤 본체는 계속 돈다.
    try:
        policy_cfg = config.get("정책") or next(iter(config.values()), {})
        disc = collect_discovery(state,
                                 policy_cfg.get("anchors", []),
                                 policy_cfg.get("negative_terms", ""))
        all_candidates.extend(disc)
    except Exception as e:  # noqa: BLE001
        print(f"[discovery] 실패 → 건너뜀: {type(e).__name__}: {e}")

    # 신규 이슈 탐색 — 사전에도 고정 키워드에도 없는 이름을 잠깐 쫓는다.
    # discovery 와 예산이 갈려 있어 한쪽이 죽어도 다른 쪽은 그대로 돈다.
    try:
        policy_cfg = config.get("정책") or next(iter(config.values()), {})
        adaptive = collect_adaptive(state, config,
                                    policy_cfg.get("anchors", []),
                                    policy_cfg.get("negative_terms", ""))
        all_candidates.extend(adaptive)
    except Exception as e:  # noqa: BLE001
        print(f"[adaptive] 실패 → 건너뜀: {type(e).__name__}: {e}")

    rss_articles = collect_rss_articles(state)

    # 이메일 뉴스레터(ANS Nuclear News Daily) 외부 링크 합류 — IMAP 미설정 시 자동 스킵
    try:
        from email_ingest import fetch_newsletter_articles
        rss_articles.extend(fetch_newsletter_articles(state["sent"]))
    except Exception as e:  # noqa: BLE001
        print(f"[email] ingest 모듈 실패 → 건너뜀: {type(e).__name__}")
    print(f"[RSS] {len(rss_articles)} candidates")
    all_candidates.extend(rss_articles)

    exact_kept = dedup_exact_candidates(all_candidates)

    # Fuzzy dedup — 우라까이·받아쓰기 catch.
    # 접힌 기사는 대표의 raw_sources 로 남고, 사건 단계가 갈리면 접지 않는다.
    stage_vetoes: list[dict] = []
    sorted_by_score = sorted(exact_kept, key=lambda x: x["score"], reverse=True)
    fuzzy_kept: list[dict] = []
    fuzzy_norms: list[str] = []
    for art in sorted_by_score:
        norm = normalize_title(art["title"])
        stages = event_stage.article_stages(art)
        rep: dict | None = None
        for kept_art, kept_norm in zip(fuzzy_kept, fuzzy_norms):
            if difflib.SequenceMatcher(None, norm, kept_norm).ratio() < 0.82:
                continue
            if event_stage.stage_conflict(stages, event_stage.article_stages(kept_art)):
                stage_vetoes.append(event_stage.veto_record(
                    kept_art, art, stage="collect_fuzzy_title"))
                continue
            admin_veto = admin_overrides.merge_blocked(kept_art, art)
            if admin_veto:
                stage_vetoes.append({**admin_veto, "stage": "collect_fuzzy_title"})
                continue
            rep = kept_art
            break
        if rep is None:
            fuzzy_kept.append(art)
            fuzzy_norms.append(norm)
        else:
            attach_raw_source(rep, art, stage="collect_fuzzy_title", reason="제목 유사")

    print(
        f"After dedup: {len(all_candidates)} candidates → {len(exact_kept)} URL/title unique "
        f"→ {len(fuzzy_kept)} after fuzzy dedup"
    )

    emb_cache = load_embeddings_cache()
    semantically_unique = semantic_dedup(fuzzy_kept, emb_cache, vetoes=stage_vetoes)
    save_embeddings_cache(emb_cache)
    folded = sum(len(raw_sources_of(a)) for a in semantically_unique)
    print(f"After semantic dedup: {len(semantically_unique)} articles "
          f"(접힌 근거 {folded}건 보존 — 삭제 아님)")
    if stage_vetoes:
        # 조용히 갈라 두면 '수집이 늘었다'로만 보인다. 무엇이 왜 안 붙었는지는
        # 여기서 말해야 나중에 되짚을 수 있다.
        print(f"[stage] 사건 단계가 달라 분리 유지 {len(stage_vetoes)}쌍 "
              f"— 예: {stage_vetoes[0]['explanation']}")

    final_articles = sorted(semantically_unique, key=lambda x: x["pub"])

    # 회차를 넘는 같은-제목 접기. 위 dedup 셋은 이번 회차 안에서만 본다 — 같은
    # 기사가 3시간 뒤 다른 경로(Google News)로 오면 새 해시로 다시 큐레이션됐다.
    # 비치명: 접기가 실패하면 예전처럼 전부 통과시킨다.
    rejudge_hashes: set[str] = set()
    try:
        archive_title_hash = news_archive.load_recent_identities().get("title_hash") or {}
        final_articles, rejudge_hashes, fold_stats = fold_cross_run_duplicates(
            final_articles, curated, queue, state, now_iso,
            archive_titles=archive_title_hash)
        if fold_stats["folded"] or fold_stats["rejudged"]:
            reasons = fold_stats["reasons"]
            print(f"[중복] 이전 회차와 같은 제목 {fold_stats['folded']}건 접음"
                  f"(더 빈약·같음 {reasons.get('poorer_or_equal', 0)} · 이미 발송 "
                  f"{reasons.get('already_sent', 0)} · 캐시 만료 {reasons.get('archive_only', 0)})"
                  f" · 충실한 사본으로 재판정 {fold_stats['rejudged']}건")
            for sample in fold_stats["samples"][:3]:
                print(f"  · {sample}")
    except Exception as exc:  # noqa: BLE001 — 접기 실패가 수집을 멈추면 안 된다
        print(f"[중복] 회차 간 접기 건너뜀 — {type(exc).__name__}: {exc}")
        rejudge_hashes = set()

    durable_retries = pending_fallback_articles(
        curated, {article["hash"] for article in final_articles})
    if durable_retries:
        final_articles = sorted(final_articles + durable_retries, key=lambda x: x["pub"])
        print(f"Batch curation: 수집 창 밖 fallback 재검토 {len(durable_retries)}건 복원")

    # ---- batch 큐레이션: 새 기사만 모아 N건 → 1회 호출 (무료 티어 quota 보호) ----
    # 기존: 기사당 judge 1회 + 큐레이션 1회 (+각 5초 대기) → 한도 소진이 실패의 근본 원인.
    # judge 의 노이즈 컷은 큐레이션의 importance=noise 로 흡수 (별도 호출 제거).
    new_articles = [
        article for article in final_articles
        if (article["hash"] not in curated
            # 더 충실한 사본이 뒤에 와서 기존 신원으로 접힌 기사 — 캐시를 두고
            # 다시 묻는다(fold_cross_run_duplicates).
            or article["hash"] in rejudge_hashes
            or needs_recuration(curated[article["hash"]])
            # 완결성 검사를 통과한 캐시라도 제목·요약이 현재 원문과 다른 사건이면
            # 다시 묻는다. 잘못 붙은 cache hit가 그대로 큐로 가는 뒷문을 닫는다.
            or not audit_curation_integrity(
                article, curated[article["hash"]]).eligible)
    ]
    # 원문 대조에서 연달아 격리돼 보류한 기사는 다시 요약하지 않는다(integrity_hold).
    # 큐레이션 대상에서만 빠지고 sent 마킹은 하지 않는다 — 보류를 풀면 다시 돈다.
    held = integrity_hold.held_hashes(state)
    held_skipped = sum(1 for article in new_articles if article["hash"] in held)
    if held_skipped:
        new_articles = [article for article in new_articles if article["hash"] not in held]
        print(f"Batch curation: 원문 대조 보류 {held_skipped}건은 다시 요약하지 않음")
    deferred = 0
    if len(new_articles) > MAX_CURATION_PER_RUN:
        deferred = len(new_articles) - MAX_CURATION_PER_RUN
        # pub 오름차순이므로 앞에서 자른다 — 오래된 것부터 처리(FIFO).
        new_articles = new_articles[:MAX_CURATION_PER_RUN]
    curation_attempted_hashes = {article["hash"] for article in new_articles}
    if new_articles:
        n_calls = (len(new_articles) + BATCH_CHUNK - 1) // BATCH_CHUNK
        print(f"Batch curation: 새 기사 {len(new_articles)}건 → Gemini {n_calls}회 호출")
    if deferred:
        # 조용히 자르면 '수집이 줄었다'로 오독한다. 다음 크롤에서 다시 온다.
        print(f"Batch curation: 상한 {MAX_CURATION_PER_RUN} 초과분 {deferred}건은 "
              f"다음 크롤로 이월 (seen 마킹 전이라 유실 아님)")
    # ---- 원문 본문 수집 (큐레이션 직전, 저장 없음) --------------------------
    # 2026-08-07 이전에는 모델이 제목 150자 + RSS 요약 200자만 봤다. Google News
    # 경유 기사(전체의 51%)는 그 요약마저 제목의 재탕이라, 아카이브 1,007건에서
    # 요약의 57%가 제목 재진술이고 제목에 없는 수치를 담은 요약은 12%뿐이었다.
    # 본문이 붙으면 Gemini 호출 수는 그대로고 chunk 입력만 늘어난다.
    bodies: dict[str, str] = {}
    if new_articles:
        try:
            bodies, body_stats = article_body.fetch_bodies(new_articles)
            print(article_body.format_stats(body_stats))
        except Exception as exc:  # noqa: BLE001 — 본문 부재는 비치명
            print(f"[body] 본문 수집 실패 (제목·요약만으로 계속): "
                  f"{type(exc).__name__}: {exc}")

    # Source-complete evidence는 명시적 evaluation/capture 모드에서만 켠다.
    # 기본 경로는 예전과 같은 client/sink=None이다. 켠 경우에도 이미 예정된
    # production curation 호출을 관측할 뿐 추가 Gemini 호출은 만들지 않는다.
    source_complete_producer = None
    source_complete_client = None
    if os.environ.get("NUCLENS_SOURCE_COMPLETE_CAPTURE", "").strip().lower() == "on":
        try:
            from tools.source_complete_producer import producer_from_environment
            source_complete_producer = producer_from_environment(new_articles, bodies)
            if source_complete_producer is not None:
                source_complete_client = source_complete_producer.traced_client(
                    gemini_call_json)
        except Exception as exc:  # noqa: BLE001 — evidence 실패가 서비스를 바꾸면 안 된다
            print(f"[source-complete] capture 비활성화 — "
                  f"{type(exc).__name__}: {exc}")
            source_complete_producer = None
            source_complete_client = None

    batch_results = curate_batch(
        new_articles, reports_kb, bodies,
        client=source_complete_client,
        evidence_sink=(source_complete_producer.record_curation_event
                       if source_complete_producer is not None else None),
    )
    # 뒤에서 부르는 요약 재생성도 curate_batch 를 타므로 지금 것만 떼어 둔다.
    curation_quarantines = dict(INTEGRITY_QUARANTINE_OUTPUTS)
    INTEGRITY_QUARANTINE_OUTPUTS.clear()
    # 두 번 만들어도 원문 대조에 걸린 요약 중 원문 검사기가 '맞음'이라 한 것은 내보낸다
    # (integrity_shadow.release). 표식이 붙은 글은 아래 원문 대조를 다시 지나도
    # 통과한다 — 검사기가 본 바로 그 제목·요약일 때만. 다른 결손이 있는 글은 그대로 둔다.
    articles_to_curate = {article["hash"]: article for article in new_articles}
    for h, cur in release_integrity_quarantines(
            {h: row for h, row in curation_quarantines.items()
             if not row.get("other_errors")},
            articles_to_curate, bodies, integrity_released).items():
        cur["curation_status"] = "reviewed"
        cur["curation_source"] = "gemini"
        batch_results[h] = cur
        curation_quarantines.pop(h, None)
    if source_complete_producer is not None:
        try:
            source_complete_report = source_complete_producer.finalize()
            print("[source-complete] " + json.dumps(
                source_complete_report, ensure_ascii=False, sort_keys=True))
        except Exception as exc:  # noqa: BLE001 — evidence 실패가 서비스를 바꾸면 안 된다
            print(f"[source-complete] promotion 실패 → 서비스 계속: "
                  f"{type(exc).__name__}: {exc}")

    # 후속·반복 보도 판정 재료. 아카이브를 못 읽어도 크롤은 계속한다(빈 목록이면
    # prior_coverage 0 → 전부 신규 취급).
    try:
        prior_titles = news_archive.load_recent_titles()
    except OSError as exc:
        print(f"[rank] 아카이브 제목 로딩 실패 — prior_coverage 생략: {exc}")
        prior_titles = []

    for article in final_articles:
        h = article["hash"]
        previous = curated.get(h) or {}
        cached_integrity = (audit_curation_integrity(article, previous)
                            if previous else None)

        if (previous and h not in rejudge_hashes and not needs_recuration(previous)
                and cached_integrity is not None and cached_integrity.eligible):
            # 불가능하거나 근거 없는 사건일은 캐시 hit에서도 비우고 계속 쓴다.
            cur = cached_integrity.value
            curated[h] = cur
        else:
            cur = batch_results.get(h)
            # 상한 때문에 이번 호출 대상에서 빠진 항목은 fallback 으로 만들지 않는다.
            # 다음 회차에 FIFO로 정상 큐레이션할 수 있도록 sent 마킹 없이 둔다.
            if cur is None and h not in curation_attempted_hashes:
                continue
            if cur is None and (QUOTA_EXHAUSTED or CONFIG_ERROR):
                # 한도 소진·설정 오류 중에는 fallback 으로 강등해 큐에 넣지 않는다.
                # sent 마킹을 하지 않으므로 원인이 풀린 뒤 다음 크롤이 다시 수집해
                # 제대로 큐레이션한다. LOOKBACK(6h) 밖으로 밀려난 기사는 놓치지만,
                # 전량을 영구 강등시키는 것보다 낫다 — 강등분은 되돌릴 방법이 없다.
                if CONFIG_ERROR:
                    skipped_config += 1
                else:
                    skipped_quota += 1
                continue
            if cur is None:
                cur = fallback_curation(article)
                if cur is None:
                    print(f"  ! 품질 격리(완결 요약 없음): {article['title'][:60]}")
                    continue
            cur["cached_at"] = now_iso
            cur["title"] = article["title"]
            cur["link"] = article["link"]
            cur["feed"] = article["feed"]
            cur["domain"] = article["domain"]
            cur["matched"] = article["matched"]
            if article_quality_gate.infer_curation_status(cur) == "fallback":
                cur["source_excerpt"] = clean_text(article.get("description", ""))[:600]
                cur["published_at"] = normalize_publication_timestamp(
                    article.get("pub"), now=run_now)
            # features 를 끝내 못 받았으면 시도 횟수를 누적한다. needs_recuration()
            # 이 이 값으로 재질의를 멈춘다. 받아냈으면 카운터를 지운다 — 나중에 다른
            # 이유로 결손이 재발했을 때 상한에 이미 걸려 있으면 안 된다.
            if isinstance(cur.get("features"), dict):
                cur.pop("features_attempts", None)
            else:
                cur["features_attempts"] = int(previous.get("features_attempts") or 0) + 1
            curated[h] = cur

        integrity = audit_curation_integrity(
            article, cur, bodies.get(h, "") if h in curation_attempted_hashes else "")
        unaudited_summary = cur.get("summary", "")
        if (not integrity.eligible
                and article_quality_gate.infer_curation_status(cur) != "fallback"):
            # 수집 단계에서 처음 걸린 글도 검사기에 묻는다. 비우기 전 글을 넘긴다.
            row = {"curation": cur, "codes": [f.code for f in integrity.findings],
                   "concerns": article_quality_gate.integrity_concerns(integrity.findings),
                   "stage": "collect"}
            released = release_integrity_quarantines(
                {h: row}, {h: article},
                {h: bodies.get(h, "")} if h in curation_attempted_hashes else {},
                integrity_released).get(h)
            if released is not None:
                cur = released
                integrity = audit_curation_integrity(
                    article, cur, bodies.get(h, "") if h in curation_attempted_hashes else "")
        cur = integrity.value
        # 본문은 저장하지 않는다. 대신 최종 카드가 본문에서 확인된 구체적
        # 엔티티·수치·단계를 나중에도 검증할 수 있도록 비가역 fingerprint만 남긴다.
        # cache hit도 원문 지문이 달라졌다면 옛 manifest를 재사용하지 않는다.
        # 이때 본문을 새로 받지 않았다면 title/snippet 근거만으로 축소 재생성한다.
        cur["verified_evidence"] = refresh_evidence_manifest(
            article,
            cur,
            body=bodies.get(h, "") if h in curation_attempted_hashes else "",
            force=h in curation_attempted_hashes,
            now=run_now,
        )
        cur["verified_source_components"] = (
            article_quality_gate.evidence_manifest_source_components(
                cur["verified_evidence"]
            )
        )
        # 큐레이션 결과 dict 에는 hash 도 발행시각도 없다 — 캐시의 **키**가
        # hash 이고, 발행시각은 기사 쪽 값이라 LLM 출력에 들어올 이유가 없다.
        # 그래서 저장된 레코드만 받은 소비자는 결속을 다시 세울 수 없고, 멀쩡한
        # manifest 가 통째로 무효로 읽힌다(실측 2026-08-17: 재큐레이션 80건 전부).
        # manifest 가 묶인 그 값을 그대로 적어 둬야 레코드가 자립한다 — 그래서
        # 여기서 다시 계산하지 않고 같은 evidence_binding 을 쓴다.
        binding = evidence_binding(article, now=run_now)
        cur["hash"] = binding["hash"] or h
        # 빈 문자열도 적는다. '발행시각을 못 받았다'와 '아직 안 봤다'는 다르고,
        # manifest 도 빈 값에 묶여 있어 키가 없으면 결속이 어긋난다.
        cur["published_at"] = binding["published_at"]
        optional_source = {
            "article_hash": h,
            "title": article.get("title", ""),
            "description": clean_text(article.get("description", ""))[:600],
            "article_text": (
                bodies.get(h, "") if h in curation_attempted_hashes else ""
            ),
            "published_at": normalize_publication_timestamp(
                article.get("pub"), now=run_now
            ),
        }
        optional_gate = article_quality_gate.sanitize_curation_optional_fields(
            cur, article=article, source=optional_source,
        )
        cur = optional_gate.value
        if optional_gate.removed_fields:
            print(
                "  ! 근거 없는 큐레이션 선택 필드 제거 "
                f"({', '.join(optional_gate.removed_fields)}): {article['title'][:60]}"
            )
        curated[h] = cur
        if not integrity.eligible:
            concerns = article_quality_gate.integrity_concerns(integrity.findings)
            integrity_held.append({
                "hash": h,
                "title": article.get("title", "")[:120],
                "link": article.get("link", ""),
                "reason": ",".join(f.code for f in integrity.findings)[:240],
                "concerns": concerns[:4],
            })
            collect_quarantines[h] = {
                # 그림자 재검도 게이트가 비우기 전 요약을 본다(해제 판정과 같은 글).
                "curation": ({**cur, "summary": unaudited_summary}
                             if "summary" in integrity.removed_fields else cur),
                "codes": [f.code for f in integrity.findings],
                "concerns": concerns, "stage": "collect",
            }
            continue
        integrity_passed.add(h)

        importance = cur.get("importance", "nice_to_know")

        if importance == "noise":
            state["sent"][h] = now_iso
            dropped += 1
            continue

        status = article_quality_gate.infer_curation_status(cur)
        if status == "fallback":
            attempts = int(cur.get("features_attempts") or 0)
            final_hold = attempts >= FEATURES_RETRY_LIMIT
            if final_hold:
                # 두 번 실패한 뒤에는 매 3시간 같은 URL을 다시 호출하지 않는다.
                # 'sent'는 역사적 이름이고 여기서는 전송이 아니라 재수집 종료 표식이다.
                state["sent"][h] = now_iso
                cur["curation_status"] = "quarantined"
                curated[h] = cur
            fallback_held.append({
                "hash": h,
                "title": article.get("title", "")[:120],
                "link": article.get("link", ""),
                "reason": f"unverified_fallback_attempt_{attempts}",
                "final": final_hold,
            })
            print(f"  ! 미검증 fallback 자동 발송 보류 ({attempts}/{FEATURES_RETRY_LIMIT}): "
                  f"{article['title'][:60]}")
            continue

        if not isinstance(cur.get("features"), dict):
            features_missing += 1

        # must_read 포함 모든 비-noise 항목을 큐에 적재 — 즉시 개별 발송 폐지,
        # 일일 브리핑(daily_brief)으로 통합. must_read 는 rank가 높아 브리핑 상단 노출.
        profile = source_profile(article.get("domain", ""), article.get("publisher", ""))
        entry = {
            "hash": h,
            "title": article["title"],
            "title_kr": cur.get("title_kr") or article["title"],
            "link": article["link"],
            "domain": article["domain"],
            # 카드에 표기할 매체명 (전기신문 등). RSS <source> 에서만 얻어지므로 없을 수 있음
            "publisher": article.get("publisher") or profile["publisher"],
            "source_type": profile["source_type"],
            "evidence_role": profile["evidence_role"],
            "source_tier": profile["source_tier"],
            "feed": article["feed"],
            "matched": article["matched"],
            "curation_status": status,
            "importance": importance,
            # 기본값을 domestic 으로 두면 큐레이션 실패 기사가 국내로 섞임 → 도메인·제목 추정
            "section": cur.get("section") or default_section(article["domain"], article["title"]),
            "scope": norm_scope(cur.get("scope")),
            "category": cur.get("category", "정책"),
            "summary": cur.get("summary", ""),
            # 상세 화면이 쓰는 기사 요지. 큐 스키마에 없으면 브리핑·웹 어디에도
            # 안 실린다(why_important 가 같은 이유로 유실됐던 전례).
            "detail": cur.get("detail", ""),
            "implication": cur.get("implication", ""),
            # must_read 의 '왜 중요' — 기존 큐 스키마에 빠져 있어 카드에서 유실되던 필드
            "why_important": cur.get("why_important", ""),
            "why_short": cur.get("why_short", ""),
            "open_question": cur.get("open_question", ""),
            "open_question_source": cur.get("open_question_source", "unknown"),
            "watch_next": cur.get("watch_next", ""),
            "tags": cur.get("tags", []),
            "related_reports": cur.get("related_reports") or [],
            "features": cur.get("features"),  # 랭킹용 (batch 실패분은 None)
            # 최근 21일 아카이브에서 같은 사건을 몇 번 다뤘는지. ranking.py 가
            # novelty 와 추적 가점을 여기서 판정한다 (LLM 절대평가 대체).
            "prior_coverage": prior_coverage_count(
                cur.get("title_kr") or article["title"], prior_titles
            ),
            "event_date": cur.get("event_date"),
            "event_date_type": cur.get("event_date_type", "unknown"),
            "event_date_precision": cur.get("event_date_precision", "unknown"),
            "event_date_source": cur.get("event_date_source", "unknown"),
            # 최종 카드에서 새 엔티티·수치가 튀어나왔는지 확인할 최소 원문 근거.
            # 본문은 저장하지 않고 RSS/검색 API가 이미 제공한 짧은 스니펫만 보존한다.
            "source_excerpt": clean_text(article.get("description", ""))[:600],
            # 원문 본문 자체 대신 검증에 필요한 사실 fingerprint만 전달한다.
            "verified_evidence": cur.get("verified_evidence") or {},
            # archive는 source_excerpt 원문을 보존하지 않는다. 본문·스니펫을
            # 저장하지 않고도 같은 manifest의 출처 결속을 확인할 component hash.
            "verified_source_components": cur.get("verified_source_components") or {},
            # 원문 검사기가 '맞음'이라 해 원문 대조 격리를 푼 표식. 브리핑·웹의 같은
            # 게이트가 이 표식을 읽는다 — 큐에 없으면 브리핑에서 다시 격리된다.
            **({"integrity_release": cur["integrity_release"]}
               if cur.get("integrity_release") else {}),
            # 큐 등록 시각과 기사 발행 시각은 서로 다른 사실이다. 늦게 발견한
            # 오래된 기사가 새 기사처럼 점수를 받지 않도록 원 발행 시각을 보존한다.
            # 깨졌거나 먼 미래인 출처 값은 빈 문자열로 남겨 ranking의 하위 호환
            # 경로(queued_at 폴백)를 명시적으로 사용한다.
            "published_at": normalize_publication_timestamp(article.get("pub"), now=run_now),
            "queued_at": now_iso,
            # 수집 단계에서 접힌 기사들. 예전에는 여기서 이미 삭제돼 있었고, 그래서
            # story 가 만들어질 때 매체 수·근거 수가 실제보다 작았다. 큐까지 들고
            # 와야 story_outlet_count 를 '복수 출처 확인'으로 쓸 수 있다.
            # list() 로 복사한다 — 큐 레코드와 수집 후보가 같은 목록을 공유하면
            # 뒤 단계의 attach 가 이미 버린 객체까지 건드린다.
            "raw_sources": list(raw_sources_of(article)),
        }
        if entry["raw_sources"]:
            # 지금 집계해 둔다 — 큐 레코드 자체가 story 계약을 들고 있어야
            # 랭킹·발송·웹이 같은 숫자를 본다. 뒤에서 다른 기사와 병합되면
            # consolidate 가 이 값을 다시 계산한다(멤버의 raw_sources 까지 합쳐서).
            consolidate_story_metadata(entry, [entry], relation="collected",
                                       reason="수집 단계 동일 기사 병합",
                                       stage="collect_fold")
        queue.append(entry)
        state["sent"][h] = now_iso
        queued += 1

    if topic_gate.DEMOTED:
        demoted = list(topic_gate.DEMOTED)
        append_quality_event(
            "off-topic-demoted",
            "원자력·전력과 관련 없는 기사를 브리핑 후보에서 뺐습니다",
            (f"AI 가 '알아둘 만함'으로 분류했지만 제목·요약에 원자력 어휘가 없고 전력시장·"
             f"수요·정책 축에도 걸리지 않는 기사 {len(demoted)}건을 뺐습니다."
             + example_titles(demoted)),
            severity="info", min_occurrences=1,
            level="attention",
            impact="없음 — 해당 기사만 빠지고, 나머지 뉴스와 서비스는 정상입니다.",
            action="필요 없음 — 원자력 기사가 여기 들어 있으면 topic_gate 의 어휘를 봐 주세요.",
            technical=f"demoted={len(demoted)} " + "; ".join(
                f"{row.get('domain')}:{row.get('level')}:{row.get('score')}" for row in demoted[:6]),
            fingerprint=operational_monitoring.count_fingerprint("off-topic", len(demoted)),
            items=demoted,
        )
    if fallback_held:
        final_count = sum(1 for row in fallback_held if row.get("final"))
        # 두 번 실패한 기사(final)는 더 시도하지 않는다 — 그 기사에 '다음 회차에
        # 다시 시도한다'고 말하던 것이 틀린 문장이었다.
        retrying = len(fallback_held) - final_count
        detail = (f"AI 요약을 받지 못해 원문 첫 문장만 있는 기사 {len(fallback_held)}건을 "
                  "브리핑 후보에 넣지 않았습니다.")
        if retrying:
            detail += f" {retrying}건은 다음 수집(약 3시간 뒤)에서 다시 요약합니다."
        if final_count:
            detail += f" {final_count}건은 두 번 모두 실패해 더 시도하지 않고 뺐습니다."
        append_quality_event(
            "unverified-fallback-held",
            "AI 요약이 안 된 기사를 브리핑 후보에서 잠시 뺐습니다",
            detail + example_titles(fallback_held),
            severity="warning", min_occurrences=1 if final_count else 2,
            level="attention",
            impact="없음 — 해당 기사만 늦어지거나 빠지고, 나머지 뉴스와 서비스는 정상입니다.",
            action=("필요 없음 — 같은 소식은 대개 다른 매체 기사로 들어옵니다."
                    if final_count else "필요 없음 — 다음 수집에서 자동으로 다시 요약합니다."),
            technical=f"held={len(fallback_held)} final_quarantine={final_count}",
            fingerprint=operational_monitoring.count_fingerprint(
                f"held-final-{bool(final_count)}", len(fallback_held)),
            items=fallback_held,
        )
    if integrity_held:
        append_quality_event(
            "article-integrity-quarantine",
            "AI 요약이 원문과 맞지 않는 기사를 이번 수집에서 뺐습니다",
            (f"AI가 만든 제목·요약이 원문과 다른 내용을 가리키는 기사 "
             f"{len(integrity_held)}건을 이번 수집에서 뺐습니다. 다음 수집에서 다시 "
             f"확인하고, {integrity_hold.HOLD_AFTER_RUNS}번 연속이면 보류합니다."
             + example_titles(integrity_held)),
            severity="critical", min_occurrences=1,
            level="attention",
            impact="없음 — 해당 기사만 늦어지거나 빠지고, 나머지 뉴스와 서비스는 정상입니다.",
            action="필요 없음 — 같은 기사가 며칠째 반복되면 알려 주세요.",
            technical=f"stage=collect quarantined={len(integrity_held)}",
            fingerprint=operational_monitoring.count_fingerprint(
                "collect", len(integrity_held)),
            items=integrity_held,
        )

    if integrity_released:
        # 사람이 보는 목록이다 — 검사기 '맞음'에도 진짜 오류가 섞일 수 있다
        # (10/25 대조: 67건 중 2건). 틀린 게 자주 보이면 INTEGRITY_RELEASE=off 로 끈다.
        append_quality_event(
            "article-integrity-released",
            "원문 대조에 걸렸지만 원문 검사기가 맞다고 해 내보낸 기사",
            (f"자동 원문 대조가 '원문과 다르다'고 본 기사 {len(integrity_released)}건을 "
             "원문을 읽는 검사기가 '원문과 맞다'고 판정해 브리핑 후보에 넣었습니다. "
             "제목·요약이 원문과 맞는지 한 번 봐 주세요."
             + example_titles(integrity_released)),
            severity="info", min_occurrences=1, level="attention",
            impact="없음 — 예전에는 빠졌을 기사가 브리핑 후보에 들어갑니다.",
            action=("틀린 기사가 보이면 알려 주세요. 자주 틀리면 저장소 변수 "
                    "INTEGRITY_RELEASE 를 off 로 두면 예전처럼 보류합니다."),
            technical="released=" + "; ".join(
                f"{row['hash'][:8]}:{row['stage']}:{row['source_kind']}:{row['reason'][:40]}"
                for row in integrity_released[:6]),
            fingerprint=operational_monitoring.count_fingerprint(
                "released", len(integrity_released)),
            items=integrity_released,
        )

    # ---- 원문 대조 격리의 뒤처리: 그림자 재검 · 보류 -------------------------
    # 여기까지 남은 격리는 해제를 못 받은 것이다('맞음'은 위에서 이미 풀었다). 판정을
    # integrity_shadow.jsonl 에 남기고(같은 글은 다시 묻지 않는다) 격리는 그대로 둔다.
    # 보류는 재시도만 멈춘다(내보내지도 지우지도 않는다).
    quarantine_outputs = {**collect_quarantines, **curation_quarantines}
    articles_by_hash = {article["hash"]: article for article in final_articles}
    if (quarantine_outputs and integrity_shadow.enabled()
            and not (QUOTA_EXHAUSTED or CONFIG_ERROR)):
        try:
            shadow_rows, shadow_stats = integrity_shadow.run(integrity_shadow.targets(
                quarantine_outputs, articles_by_hash, bodies))
            for line in integrity_shadow.report(shadow_rows, shadow_stats):
                print(line)
        except Exception as exc:  # noqa: BLE001 — 재검 실패가 수집을 멈추면 안 된다
            print(f"[격리 재검] 건너뜀 — {type(exc).__name__}: {exc}")
    try:
        quarantined_now = {}
        for h, row in quarantine_outputs.items():
            if h in integrity_passed:
                continue  # 큐레이션에선 걸렸어도 이번 회차에 통과한 판(fallback 등)이 있다
            article = articles_by_hash.get(h) or {}
            quarantined_now[h] = {
                "title": (article.get("title") or "")[:120],
                "link": article.get("link", ""),
                "reason": ",".join(row.get("codes") or ())[:240],
                "concerns": list(row.get("concerns") or ())[:4],
            }
        newly_held = integrity_hold.record_run(
            state, quarantined_now, integrity_passed, now=run_now)
        integrity_hold.prune(state, now=run_now)
        if newly_held:
            verdicts = integrity_shadow.latest_decisions(row["hash"] for row in newly_held)
            items = [{
                "hash": row["hash"], "title": row.get("title", ""),
                "link": row.get("link", ""), "reason": row.get("reason", ""),
                "concerns": row.get("concerns") or [], "runs": row.get("runs", 0),
                "shadow": verdicts.get(row["hash"], ""),
            } for row in newly_held]
            print(f"[보류] 원문 대조에서 {integrity_hold.HOLD_AFTER_RUNS}회 연속 격리된 "
                  f"기사 {len(items)}건 — 더 다시 요약하지 않음")
            append_quality_event(
                "article-integrity-held",
                "원문 대조에서 연달아 빠진 기사를 보류했습니다",
                (f"AI 요약이 원문과 맞지 않는다는 판정을 {integrity_hold.HOLD_AFTER_RUNS}번 "
                 f"연속 받은 기사 {len(items)}건을 더는 다시 요약하지 않습니다."
                 + example_titles(items)),
                severity="warning", min_occurrences=1, level="attention",
                impact="해당 기사만 브리핑에서 빠집니다. 나머지 뉴스와 서비스는 정상입니다.",
                action=("필요 없음 — 원문과 맞는데 빠진 기사면 알려 주세요. 보류를 풀면 "
                        "다음 수집이 다시 요약합니다."),
                technical=f"held={len(items)} after_runs={integrity_hold.HOLD_AFTER_RUNS}",
                fingerprint=operational_monitoring.count_fingerprint("held", len(items)),
                items=items,
            )
    except Exception as exc:  # noqa: BLE001 — 보류 기록 실패가 수집을 멈추면 안 된다
        print(f"[보류] 건너뜀 — {type(exc).__name__}: {exc}")

    # ---- 요약 사실검증 (경고 모드 — 요약·등급·발송은 바꾸지 않는다) ----------
    # 본문이 손에 있는 곳은 여기뿐이다(본문은 저장하지 않는다). 검사는 요약과 다른
    # 모델 버킷을 쓰지만(llm_policy), 요약이 한도·설정 오류로 멈춘 회차에는 새
    # 요약이 없으니 검사도 하지 않는다.
    if summary_verify.enabled() and not (QUOTA_EXHAUSTED or CONFIG_ERROR):
        try:
            is_fallback = (lambda cur:
                           article_quality_gate.infer_curation_status(cur) == "fallback")
            verify_targets = summary_verify.targets_from_curation(
                final_articles, curated, bodies, curation_attempted_hashes, is_fallback)
            # 앞 회차가 한도·결제 오류로 멈춰 남긴 기사. 호출 여유가 있을 때만 본문을
            # 다시 받는다 — 여유가 없는데 받으면 네트워크만 쓰고 검사는 못 한다.
            spare = summary_verify.remaining_budget() - len(verify_targets)
            if spare > 0:
                backlog = summary_verify.backlog_candidates(
                    curated, curation_attempted_hashes, is_fallback,
                    limit=min(spare, summary_verify.BACKLOG_PER_RUN))
                if backlog:
                    fetched = summary_verify.attach_bodies(backlog, article_body.fetch_bodies)
                    print(f"[요약검사] 밀린 기사 {len(backlog)}건 → 본문 {len(fetched)}건 확보")
                    verify_targets += fetched
            if verify_targets:
                verify_rows, verify_stats = summary_verify.verify(verify_targets)
                for line in summary_verify.report(verify_rows, verify_stats):
                    print(line)
                # 모순 판정은 여기서 재생성으로 간다. 검사는 경고 모드지만 재생성은
                # 요약을 바꾼다 — 등급·선정은 안 바꾸고 문장만 고친다.
                if summary_repair_enabled():
                    repair = repair_contradicted_summaries(
                        verify_rows, verify_targets, final_articles, curated, queue,
                        reports_kb, now_iso=now_iso)
                    if repair["flagged"]:
                        print(f"[요약검사] 재생성: 모순 {repair['flagged']} · 대상 {repair['targets']}"
                              f" · 고침 {repair['repaired']} · 등급 달랐음 {repair['grade_changed']}"
                              f" · 실패 {repair['failed']} · 재검사 {repair['recheck']}")
        except Exception as exc:  # noqa: BLE001 — 검사 실패가 수집을 멈추면 안 된다
            print(f"[요약검사] 건너뜀 — {type(exc).__name__}: {exc}")

    # ---- 영구 아카이브 적재 (웹 확장용 — 실패해도 크롤·발송은 계속) ----------
    # curated.json 은 14일 만료라 트렌드 재료가 안 쌓임 → noise 포함 전부 별도 적재.
    try:
        identities = news_archive.load_recent_identities()
        records = [
            news_archive.make_record(a, curated[a["hash"]], now_iso)
            for a in final_articles
            if a["hash"] in curated
            # fallback 은 완결 요약만 있어 옛 게이트를 통과했다. features 와 원문
            # 무결성까지 확인된 결과만 장기 아카이브에 넣는다.
            and not curation_errors(curated[a["hash"]], require_features=True)
            and audit_curation_integrity(a, curated[a["hash"]]).eligible
            and a["hash"] not in identities["hashes"]
            and normalize_url(a.get("link")) not in identities["urls"]
            and title_key(a.get("title")) not in identities["titles"]
        ]
        n_archived = news_archive.append_records(records)
        if n_archived:
            print(f"Archive: {n_archived}건 적재")
    except Exception as e:
        print(f"[archive] 적재 실패 (크롤은 계속): {type(e).__name__}: {e}")

    # ---- 해외 AI 레인 (별도 기준·별도 DB — 실패해도 크롤은 계속) -----------------
    # 메인 등급과 무관하게 '해외 원전의 AI 활용' 기사를 따로 판정해 ai_archive/ 에 쌓는다.
    # 메인 상태·큐는 건드리지 않는다. 설계: docs/2026-10-14-overseas-ai-in-nuclear-tab-direction.md
    try:
        import ai_lane_pipeline  # noqa: PLC0415
        if QUOTA_EXHAUSTED or CONFIG_ERROR or not gemini_client.is_available():
            print("[AI 레인] Gemini 사용 불가 — 이번 회차 건너뜀(다음 회차가 이어서 묻는다)")
        else:
            ai_stats = ai_lane_pipeline.run(
                ai_lane_pipeline.recent_main_records(),
                fetch=fetch_rss, hasher=url_hash, body_fetcher=article_body.fetch_bodies,
                model=llm_policy.profile("ai_lane_judge").model())
            print(ai_lane_pipeline.format_stats(ai_stats))
    except Exception as e:  # noqa: BLE001
        print(f"[AI 레인] 실패 (크롤은 계속): {type(e).__name__}: {e}")

    # ---- 신규원전 공론화 레인 (별도 기준·별도 DB — 실패해도 크롤은 계속) -----------
    # 12차 전기본을 위한 원전 공론화 기사를 놓치지 않고 모아 deliberation_archive/ 에 쌓는다.
    # 메인 아카이브(대표)뿐 아니라 이번 회차 수집 후보와 거기 접힌 기사(raw_sources)까지 받는다 —
    # 아카이브 한 줄 뒤에 같은 사건 기사 20~30건이 접혀 있다(설계 §0-1).
    # 메인 상태·큐는 건드리지 않는다. 설계: docs/2026-10-15-new-build-deliberation-tab-direction.md
    try:
        import ai_lane_pipeline  # noqa: PLC0415
        import deliberation_pipeline  # noqa: PLC0415
        if QUOTA_EXHAUSTED or CONFIG_ERROR or not gemini_client.is_available():
            print("[공론화 레인] Gemini 사용 불가 — 이번 회차 건너뜀(다음 회차가 3일 창으로 이어서 받는다)")
        else:
            delib_stats = deliberation_pipeline.run(
                ai_lane_pipeline.recent_main_records(),
                collected=semantically_unique, naver=search_naver_page, fetch=fetch_rss,
                hasher=url_hash, model=llm_policy.profile("deliberation_judge").model())
            print(deliberation_pipeline.format_stats(delib_stats))
    except Exception as e:  # noqa: BLE001
        print(f"[공론화 레인] 실패 (크롤은 계속): {type(e).__name__}: {e}")

    # ---- 산업·원자력안전 레인 (별도 기준·별도 DB — 실패해도 크롤은 계속) ---------
    # 설계: docs/2026-12-23-safety-tab-plan.md. 끄는 법: repo variable SAFETY_LANE=off.
    # 브리핑 직전 수집(daily-brief.yml)에서는 항상 끈다 — 브리핑 시각과 Gemini 무료 한도가 먼저다.
    try:
        import ai_lane_pipeline  # noqa: PLC0415
        import safety_pipeline  # noqa: PLC0415
        if (os.environ.get("SAFETY_LANE") or "on").strip().lower() == "off":
            print("[안전 레인] 꺼짐(SAFETY_LANE=off)")
        elif QUOTA_EXHAUSTED or CONFIG_ERROR or not gemini_client.is_available():
            print("[안전 레인] Gemini 사용 불가 — 이번 회차 건너뜀(다음 회차가 2일 창으로 이어서 받는다)")
        else:
            safety_stats = safety_pipeline.run(
                ai_lane_pipeline.recent_main_records(), collected=semantically_unique,
                naver=search_naver_page, fetch=fetch_rss, hasher=url_hash, body_fetcher=article_body.fetch_bodies,
                requested=admin_overrides.safety_adds(), page_reader=safety_pipeline.read_page,
                model=llm_policy.profile("safety_judge").model())
            print(safety_pipeline.format_stats(safety_stats))
            import safety_digest  # noqa: PLC0415
            digest_stats = safety_digest.run_in_crawl(body_fetcher=article_body.fetch_bodies)
            if digest_stats:
                print(safety_digest.format_stats(digest_stats))
    except Exception as e:  # noqa: BLE001
        print(f"[안전 레인] 실패 (크롤은 계속): {type(e).__name__}: {e}")

    save_state(state)
    save_curated(curated)
    save_queue(queue)
    # 'workflow 성공'과 '실제로 새 후보가 0건'을 운영 상태에서 분리한다. 실패는
    # step outcome으로, 0건은 이 값으로 crawl_trigger_gate가 확정한다.
    write_github_output("new_article_count", len(new_articles))
    rate = f"{features_missing / queued * 100:.1f}%" if queued else "—"
    print(f"Done. immediate={sent_immediate} queued={queued} dropped={dropped} "
          f"features_missing={features_missing} ({rate})")
    if skipped_quota:
        # 조용히 지나가면 '수집이 줄었다'로 오독한다. sent 마킹을 안 했으므로
        # 한도가 리셋된 뒤 다음 크롤이 다시 가져간다.
        print(f"[queue] Gemini 한도 소진으로 {skipped_quota}건 적재 보류 "
              f"(fallback 강등 회피 — 한도 회복 후 재수집)")
    # 429 는 분당 20회였는데(2026-08-06 실측) 그 1분에 누가 몇 번 불렀는지가
    # 로그에 없어 원인을 두 번 잘못 짚었다. 이제 센다 — **최대 분당**이 20 을
    # 넘는지가 처방을 가른다(재시도를 줄일지, 호출자 사이를 벌릴지).
    try:
        print(gemini_client.format_call_stats())
    except Exception as exc:  # 계측이 본 작업을 죽이면 안 된다
        print(f"[gemini] 호출 통계 실패: {exc}")
    # 임베딩은 call_json 을 타지 않으므로 위 줄에 안 잡힌다. 모델·버킷이 다르니
    # 합치지 않고 따로 찍는다(RPM 106/100 은 이 줄에서만 보인다).
    try:
        print(embedding_pipeline.limiter().format_stats())
    except Exception as exc:  # 계측이 본 작업을 죽이면 안 된다
        print(f"[embedding] 호출 통계 실패: {exc}")

    # 수집·상태 저장은 여기까지 정상으로 끝냈다. 그러나 설정 오류는 다음 회차에도
    # 똑같이 100% 실패하므로 **종료 코드로 알려야** 워크플로가 빨간불이 된다.
    # 오디오에서 같은 교훈을 이미 치렀다(tests/test_audio_brief.py:570 — 무조건
    # sys.exit(0) 이라 그날 음원이 통째로 빠졌는데 워크플로는 success 였다).
    if CONFIG_ERROR:
        print(f"[gemini] 설정 오류로 큐레이션 불가 — {skipped_config}건 적재 보류: "
              f"{CONFIG_ERROR[:300]}")
        # **ListModels 로 확인하지 말 것.** 죽은 모델도 목록에 남고
        # supportedGenerationMethods 에 generateContent 까지 달려 나온다 —
        # 2026-08-15 실측: 이 사고를 낸 gemini-2.5-flash 가 404 를 뱉는 그 순간에도
        # 목록에는 멀쩡히 있었다. 목록을 보라고 안내하면 "이상 없음"이라는 오답을
        # 준다. 판정은 실제 generateContent 1토큰 호출로만 난다.
        print("  GEMINI_MODEL 이 이 키로 실제 호출되는지 확인할 것 — 목록 조회가 아니라 1토큰 호출로:\n"
              "    curl -s -X POST -H 'Content-Type: application/json' \\\n"
              "      -d '{\"contents\":[{\"parts\":[{\"text\":\"hi\"}]}],"
              "\"generationConfig\":{\"maxOutputTokens\":1}}' \\\n"
              "      \"https://generativelanguage.googleapis.com/v1beta/models/$GEMINI_MODEL"
              ":generateContent?key=$GEMINI_API_KEY\"")
        sys.exit(1)


if __name__ == "__main__":
    print(gemini_client.format_model_policy())
    main()
