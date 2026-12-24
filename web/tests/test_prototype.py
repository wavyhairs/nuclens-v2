import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from html import escape as html_escape
from itertools import combinations
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA_ROOT = ROOT / "public" / "data"
try:
    _manifest = json.loads((DATA_ROOT / "manifest.json").read_text(encoding="utf-8"))
    DATA_DIR = DATA_ROOT / _manifest["base_path"]
except (OSError, KeyError, json.JSONDecodeError):
    DATA_DIR = DATA_ROOT

import build_data  # noqa: E402
import dedup  # noqa: E402
import embedding_pipeline  # noqa: E402
import event_calendar  # noqa: E402
import issue_candidate_stats  # noqa: E402
import issue_continuity  # noqa: E402
import issue_review  # noqa: E402
import story_fingerprint  # noqa: E402
for _key in ("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
    os.environ.setdefault(_key, "test")
import news_bot  # noqa: E402

# 데이터 지표 게이트(추적률 등)를 건너뛴다. 배포 워크플로 전용이다.
#
# 왜 필요한가: 추적률은 "오늘 뉴스가 어떻게 묶였나"의 결과지 화면 코드의 성질이
# 아니다. 이걸 배포 경로에서 게이트로 쓰면 뉴스가 한산한 날에는 CSS 오타 수정도
# 배포가 막힌다(실측 2026-08-03: 0.125 로 deploy-web.yml 이 통째로 실패).
#
# 값을 낮춰 통과시키지 않는 이유: 0.20 은 한때 실제로 달성했던 수치이고
# (메모리 28.57%), 지금 0.125 인 건 Phase 0-B 병합 판정기가 미완이라는 신호다.
# 골대를 옮기면 그 신호가 사라진다. 게이트는 그대로 두고 **어디서 켜는지**만 나눈다.
#
#   crawl.yml · 로컬       → 켠다 (데이터 품질을 보는 자리)
#   deploy-web.yml         → 끈다 (화면 코드를 배포하는 자리)
SKIP_DATA_GATES = os.environ.get("NUCLENS_SKIP_DATA_GATES") == "1"


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(foreground: str, background: str) -> float:
    lighter, darker = sorted(
        (_luminance(foreground), _luminance(background)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def _theme_tokens(css: str) -> dict[str, dict[str, str]]:
    """``:root`` 와 다크 블록의 색 토큰을 테마별로 갈라 읽는다.

    ``test_muted_text_meets_wcag_aa_on_paper`` 처럼 파일 전체를 ``dict()`` 로
    말면 나중 값이 앞을 덮어써 라이트 팔레트가 사라진다. 어두운 표면 위 대비는
    두 테마에서 서로 다른 배경을 쓰므로 양쪽 값이 다 필요하다.
    """
    blocks = {}
    for name, selector in (("light", ":root {"), ("dark", ':root[data-theme="dark"] {')):
        start = css.index(selector) + len(selector)
        body = css[start:css.index("}", start)]
        blocks[name] = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", body))
    # 다크는 라이트를 부분 덮어쓴다 — 짝이 없는 토큰은 라이트 값을 그대로 물려받는다.
    return {"light": blocks["light"], "dark": {**blocks["light"], **blocks["dark"]}}


# 아래 클래스들은 v2 고유 화면 계약을 잠그고 있었다. 화면 층을 v1 으로
# 통일하면서 그 화면이 없어져 함께 내린다(2026-09-17):
#   ChangeLineTests
#   RenderSmokeContractTests
#   OpenQuestionRenderTests
#   InterpretationSplitTests
#   EmptyBriefingStateTests
#   ChangeLogWiringTests
#   IssueDetailGridTests
#   TodayAgendaPlacementTests
#   AudioSeekTests
#   PeriodSelectorStickyTests


class BrandAccessibilityTests(unittest.TestCase):
    def test_pretendard_variable_is_self_hosted(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        # 배포되는 것은 부분집합이다(2026-08-10) — 원본은 재생성용으로만 남는다.
        # 자체 호스팅·라이선스 동봉이라는 이 테스트의 목적은 그대로다.
        font = (
            ROOT
            / "public"
            / "fonts"
            / "pretendard"
            / "v1.3.9"
            / "PretendardVariable.subset.woff2"
        )
        license_file = font.with_name("OFL.txt")

        self.assertIn('@font-face', css)
        self.assertIn('font-family: "Pretendard Variable";', css)
        self.assertIn('font-weight: 45 920;', css)
        self.assertIn('font-display: swap;', css)
        self.assertIn(
            'url("fonts/pretendard/v1.3.9/PretendardVariable.subset.woff2")',
            css,
        )
        self.assertEqual(font.read_bytes()[:4], b"wOF2")
        self.assertIn(
            "SIL OPEN FONT LICENSE Version 1.1",
            license_file.read_text(encoding="utf-8"),
        )

    def test_muted_text_meets_wcag_aa_on_paper(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        tokens = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css))

        def luminance(hex_color: str) -> float:
            channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [
                value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                for value in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        lighter, darker = sorted(
            (luminance(tokens["c-text-muted"]), luminance(tokens["c-bg"])),
            reverse=True,
        )
        contrast = (lighter + 0.05) / (darker + 0.05)
        self.assertGreaterEqual(contrast, 4.5)

    def test_verification_badges_meet_wcag_aa_on_rail_head(self):
        """근거 패널 머리말은 두 테마 모두 --c-primary(딥 포레스트)다.

        배지 색은 밝은 배경을 전제로 정해져 있어 그대로 넘어오면 네 상태가
        모두 AA 에 못 미쳤다(공식 확인 2.76:1, 확인 중 2.69:1). 위 종이 대비
        검사는 --c-text-muted / --c-bg 한 쌍만 보므로 이 조합은 걸리지 않는다.
        네 상태 × 두 테마 여덟 조합을 전부 센다.
        """
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        themes = _theme_tokens(css)

        for status in build_data.VERIFICATION_LABELS:
            rule = re.search(
                rf"\.rail-badges\s+\.verification-badge\.v-{status}\b[^{{}}]*\{{([^}}]*)\}}",
                css,
            )
            self.assertIsNotNone(rule, f"rail 전용 오버라이드 없음: .v-{status}")
            color = re.search(r"color:\s*(?:var\(--([\w-]+)\)|(#[0-9a-fA-F]{6}))", rule.group(1))
            self.assertIsNotNone(color, f"rail .v-{status} 규칙에 color 선언 없음")

            for theme, tokens in themes.items():
                token, literal = color.groups()
                foreground = literal or tokens.get(token)
                self.assertIsNotNone(foreground, f"{theme}: 미정의 토큰 --{token}")
                ratio = _contrast(foreground, tokens["c-primary"])
                self.assertGreaterEqual(
                    ratio, 4.5,
                    f"{theme} rail .v-{status}: {foreground} on {tokens['c-primary']}"
                    f" = {ratio:.2f}:1",
                )

    def test_verification_states_stay_distinct_without_color(self):
        """색을 걷어내도 4단계가 남아야 한다(WCAG 1.4.1).

        rail 에서는 네 상태가 색 두 가지로 묶이므로(확인 계열 / 미확인 계열)
        구분을 지는 것은 기호와 문구다. 배지 마크업이 둘을 함께 싣는지 본다.
        """
        app = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        views = dict(
            re.findall(r"(\w+):\s*\{\s*mark:\s*\"([^\"]+)\"", app)
        )

        for status, label in build_data.VERIFICATION_LABELS.items():
            self.assertTrue(views.get(status), f"VERIFICATION_VIEW.{status} 에 mark 없음")
            self.assertIn(f'label: "{label}"', app)

        # 기호는 겹칠 수 있다(공식·복수 출처 모두 ✓). 그때 구분을 지는 건 문구다.
        self.assertEqual(
            len(set(build_data.VERIFICATION_LABELS.values())),
            len(build_data.VERIFICATION_LABELS),
        )
        self.assertRegex(
            app, r'class="verification-badge v-\$\{esc\(state\.status\)\}"[^`]*'
                 r'\$\{view\.mark\}\s\$\{esc\(view\.label\)\}',
        )

    def test_rendered_text_has_12_5px_minimum(self):
        """12.5px 하한. 예외는 두지 않는다.

        ``font-size:`` 만 보면 ``font: 11px var(--ff-base)`` 축약형이 통째로
        빠져나간다 — 통합 시안이 정체성을 9~11px 모노 오버라인에 걸어둔 탓에
        이 구멍으로 40건 중 17건이 검사를 우회할 수 있었다. 오버라인은 크기가
        아니라 굵기·자간·색으로 구분한다.

        타입 토큰(--t-*) 도입 후에는 리터럴만 봐서는 안 된다 — 크기가
        ``var(--t-*)`` 로 우회하면 리터럴 검사가 공허해진다. 토큰 정의값의
        px 와 clamp() 최소값까지 같은 하한으로 검사한다.
        """
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        app = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        css_sizes = [
            float(value)
            for value in re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px", css)
        ]
        # font 축약형의 크기 자리 — `font: [style] [weight] <size>[/line-height] <family>`
        shorthand_sizes = [
            float(value)
            for value in re.findall(r"\bfont:\s*[^;}]*?(\d+(?:\.\d+)?)px", css)
        ]
        inline_svg_sizes = [
            float(value)
            for value in re.findall(r'font-size="(\d+(?:\.\d+)?)"', app)
        ]
        # 타입 토큰 정의값 — 고정 px 와 clamp 최소값(첫 인자) 둘 다.
        token_px_sizes = [
            float(value)
            for value in re.findall(r"--t-[\w-]+:\s*(\d+(?:\.\d+)?)px\s*;", css)
        ]
        token_clamp_min_sizes = [
            float(value)
            for value in re.findall(
                r"--t-[\w-]+:\s*clamp\(\s*(\d+(?:\.\d+)?)px", css
            )
        ]
        self.assertTrue(token_px_sizes, "--t-* px 토큰 정의가 없다")
        self.assertTrue(token_clamp_min_sizes, "--t-* clamp 토큰 정의가 없다")
        too_small = [
            size
            for size in css_sizes + shorthand_sizes + inline_svg_sizes
            + token_px_sizes + token_clamp_min_sizes
            if size < 12.5
        ]
        self.assertEqual(too_small, [], f"12.5px 미만 글자 크기: {too_small}")
        self.assertIn("--t-min: 12.5px", css)
        self.assertRegex(css, r"small\s*{\s*font-size:\s*inherit;\s*}")

    def test_issue_cards_do_not_use_dashed_verification_border(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn(".issue-card.state-unverified { border-left-style: dashed; }", css)
        for status in build_data.VERIFICATION_LABELS:
            self.assertIn(f".verification-badge.v-{status}", css)

    def test_p1_design_tokens_replace_legacy_palette(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        for token in (
            "c-primary", "c-secondary", "c-accent", "c-bg", "c-surface",
            "c-surface-sunken", "c-border", "c-text", "c-text-secondary",
            "c-text-muted", "c-positive", "c-warning", "c-critical",
            "c-verified", "c-unverified", "c-focus",
        ):
            self.assertRegex(css, rf"--{token}:\s*#[0-9a-f]{{6}}")
        for legacy in (
            "ink", "ink-soft", "muted", "paper", "panel", "line",
            "line-strong", "navy", "blue", "blue-soft", "sand", "orange",
            "green", "shadow",
        ):
            self.assertNotRegex(css, rf"--{legacy}\s*:")

    def test_focus_ring_covers_all_interactive_controls(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        selector = ":where(a, button, input, select, textarea, summary, [tabindex]):focus-visible"
        self.assertIn(selector, css)
        self.assertIn("outline: 2px solid var(--c-focus);", css)
        self.assertIn("box-shadow: var(--fo-ring);", css)

    def test_n_lettermark_is_restored_without_lens_geometry(self):
        favicon = (ROOT / "public" / "favicon.svg").read_text(encoding="utf-8")
        logo_mark = (ROOT / "public" / "logo-mark.svg").read_text(encoding="utf-8")
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.assertIn('class="brand-mark" aria-hidden="true">N</span>', html)
        self.assertIn('aria-label="Nuclens"', favicon)
        self.assertIn("<path", favicon)
        self.assertNotIn('id="favicon-lens"', favicon)
        self.assertNotIn("<clipPath", favicon)
        self.assertIn('aria-label="Nuclens N"', logo_mark)
        self.assertIn("<path", logo_mark)
        self.assertNotIn("<clipPath", logo_mark)
        self.assertNotIn("nuclens-lens", logo_mark)

    def test_link_preview_image_exists_and_matches_the_deployed_mark(self):
        """공유 카드 이미지는 화면과 같은 심벌이어야 한다.

        브랜드 개편안의 Overlap Lens 는 7bc99b2 에서 N 마크로 되돌렸다.
        og:image 만 렌즈로 두면 공유 카드와 사이트가 다른 브랜드가 된다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        image = ROOT / "public" / "og-image.png"
        self.assertTrue(image.exists(), "og-image.png 가 없다")
        self.assertGreater(image.stat().st_size, 1000)
        self.assertTrue(image.read_bytes().startswith(b"\x89PNG"), "PNG 헤더가 아니다")
        self.assertIn('property="og:image"', html)
        self.assertIn('name="twitter:card" content="summary_large_image"', html)
        self.assertIn('property="og:image:width" content="1200"', html)
        # 손으로 만든 바이너리가 아니라 재현 가능한 산출물이어야 한다
        self.assertTrue((ROOT / "tools" / "make_og_image.py").exists())
        generator = (ROOT / "tools" / "make_og_image.py").read_text(encoding="utf-8")
        self.assertNotIn("LENS_R", generator, "og 이미지가 되돌린 렌즈 심벌을 쓰고 있다")


class SelectionReasonTests(unittest.TestCase):
    def test_breakdown_becomes_two_human_reasons(self):
        delivery = {
            "score": 22.5,
            "breakdown": {
                "importance": 10,
                "event:policy_decision": 6,
                "korea_relevance": 3.6,
                "policy_materiality": 3,
            },
        }
        self.assertEqual(
            build_data.selection_reasons(delivery),
            ["정책 결정", "국내 관련성 높음"],
        )

    def test_time_decay_is_never_exposed(self):
        reasons = build_data.selection_reasons({"score": 5, "breakdown": {"time_decay": -1}})
        self.assertEqual(reasons, ["브리핑 우선순위"])

    def test_restored_briefing_keeps_the_reasons_v1_actually_showed(self):
        """복원 회차는 breakdown 이 없다 — 지어내는 대신 원본 문구를 싣는다.

        v1(nuclens.pages.dev)이 배포한 published data 에는 점수 내역이 없다.
        breakdown 을 역산해 채우면 '왜 뽑혔는지'를 숫자로 설명하는 자리에 만들어
        낸 숫자가 들어가고, 그러면 그 설명 전체가 못 믿을 것이 된다. 대신 그날
        실제로 화면에 나갔던 selection_reasons 를 레코드에 실어 그대로 쓴다.
        """
        restored = {"score": 26.7, "selection_reasons": ["정책 결정", "정책 영향 큼"],
                    "restored_from": "https://nuclens.pages.dev"}
        self.assertEqual(build_data.selection_reasons(restored),
                         ["정책 결정", "정책 영향 큼"])
        # 최대 2개는 그대로. 빈 문자열은 버린다.
        noisy = {"score": 1, "selection_reasons": ["가", "", "나", "다"]}
        self.assertEqual(build_data.selection_reasons(noisy), ["가", "나"])
        # breakdown 이 있는 정상 회차는 예전 계산을 그대로 탄다.
        normal = {"score": 22.5, "breakdown": {"event:policy_decision": 6, "korea_relevance": 3.6}}
        self.assertEqual(build_data.selection_reasons(normal), ["정책 결정", "국내 관련성 높음"])

    def test_official_and_specialist_labels_are_distinct(self):
        delivery = {"score": 5, "breakdown": {"source_tier1": 4}}
        self.assertEqual(
            build_data.selection_reasons(delivery, {"evidence_role": "primary"}),
            ["공식 원문"],
        )
        self.assertEqual(
            build_data.selection_reasons(
                delivery, {"evidence_role": "independent", "source_type": "specialist_media"}
            ),
            ["전문 매체"],
        )


class OfficialDirectSourceTests(unittest.TestCase):
    def test_khnp_board_fixture_uses_the_official_detail_url(self):
        page = '''<li class="p-media"><a href="./selectBbsNttView.do?key=2289&amp;bbsNo=71&amp;nttNo=7">
          <em class="p-media__heading-text title"><span>보도</span> 한수원 공식 발표</em>
          <p class="txt">발표 본문</p><time>2026-08-07</time></a></li>'''
        rows = news_bot.parse_khnp_board(page)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "한수원 공식 발표")
        self.assertIn("khnp.co.kr/main/selectBbsNttView.do", rows[0]["link"])
        self.assertEqual(rows[0]["publisher_domain"], "khnp.co.kr")

    def test_kaeri_board_fixture_uses_the_official_detail_url(self):
        page = '''<li class="item"><a href="/board/view?linkId=9&amp;menuId=MENU00326">
          <strong>원자력연 공식 발표</strong><span class="desc">발표 본문</span></a>
          <dl><dd>2026.08.06</dd></dl></li>'''
        rows = news_bot.parse_kaeri_board(page)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "원자력연 공식 발표")
        self.assertIn("kaeri.re.kr/board/view", rows[0]["link"])

    def test_nssc_json_fixture_is_primary_and_has_a_stable_view_url(self):
        rows = news_bot.parse_nssc_rows([{
            "BBS_SEQ": 47015, "SUBJECT": "원안위원장, 원전 현장 점검",
            "CONTENTS": "<p>점검 내용</p>", "WRITE_DATE": "2026.08.06",
        }])
        self.assertEqual(len(rows), 1)
        self.assertIn("BBS_SEQ=47015", rows[0]["link"])
        self.assertEqual(rows[0]["publisher"], "원자력안전위원회")
        self.assertTrue(news_bot.is_tier1_source({
            "domain": rows[0]["publisher_domain"], "publisher": rows[0]["publisher"]
        }))

    def test_domestic_official_sources_bypass_google_news(self):
        self.assertTrue(all("news.google." not in source["url"] for source in news_bot.OFFICIAL_DIRECT_SOURCES))
        self.assertTrue(
            {
                "khnp.co.kr",
                "nssc.go.kr",
                "motir.go.kr",
                "kaeri.re.kr",
                "niftep.snu.ac.kr",
                "kaif.or.kr",
                "korad.or.kr",
                "kinac.re.kr",
                "ismr.or.kr",
            }.issubset({source["domain_label"] for source in news_bot.OFFICIAL_DIRECT_SOURCES}),
        )

    def test_google_link_replacement_requires_title_publisher_and_domain(self):
        google = {
            "link": "https://news.google.com/rss/articles/x", "title": "원전 계획 발표",
            "publisher": "원자력안전위원회", "domain": "nssc.go.kr",
        }
        direct = {
            "link": "https://www.nssc.go.kr/ko/cms/FR_BBS_CON/BoardView.do?BBS_SEQ=1",
            "title": "원전 계획 발표", "publisher": "원자력안전위원회", "domain": "nssc.go.kr",
        }
        self.assertTrue(news_bot.canonical_replacement_allowed(google, direct))
        for field, value in (("title", "다른 발표"), ("publisher", "다른 기관"), ("domain", "example.com")):
            changed = {**direct, field: value}
            self.assertFalse(news_bot.canonical_replacement_allowed(google, changed), field)

    def test_zero_yield_official_sources_are_recorded_in_state_and_warned(self):
        """게시판이 죽으면 예외 없이 0건이 된다. state 기록과 경고가 유일한 신호다."""
        state = {"sent": {}}
        buffer = io.StringIO()
        with mock.patch.object(news_bot, "RSS_SOURCES", []), \
             mock.patch.object(news_bot, "fetch_official_direct", return_value=[]), \
             contextlib.redirect_stdout(buffer):
            news_bot.collect_rss_articles(state)

        yields = state["source_yield"]
        self.assertEqual(
            set(yields["counts"]),
            {source["name"] for source in news_bot.OFFICIAL_DIRECT_SOURCES},
        )
        self.assertEqual(set(yields["counts"].values()), {0})
        self.assertEqual(yields["kept"], {})
        self.assertTrue(yields["at"])
        self.assertIn("::warning title=공식기관 직접 수집 0건", buffer.getvalue())
        for source in news_bot.OFFICIAL_DIRECT_SOURCES:
            self.assertIn(source["name"], buffer.getvalue())

    def test_official_boards_use_a_wider_cutoff_than_rss(self):
        """게시판은 날짜만 준다. RSS 와 같은 24시간 창을 쓰면 당일 게시물만 잡힌다."""
        self.assertGreater(news_bot.OFFICIAL_LOOKBACK_DAYS * 24, news_bot.LOOKBACK_HOURS * 4)

        three_days_ago = datetime.now(timezone.utc) - timedelta(days=3)
        board_item = {
            "title": "원안위, 원전 정기검사 결과 공개",
            "description": "검사 결과 본문",
            "link": "https://www.nssc.go.kr/ko/cms/FR_BBS_CON/BoardView.do?BBS_SEQ=1",
            "pub": three_days_ago,
            "publisher": "원자력안전위원회",
            "publisher_domain": "nssc.go.kr",
        }
        state = {"sent": {}}
        with mock.patch.object(news_bot, "RSS_SOURCES", []), \
             mock.patch.object(news_bot, "fetch_official_direct", return_value=[board_item]), \
             contextlib.redirect_stdout(io.StringIO()):
            articles = news_bot.collect_rss_articles(state)

        self.assertTrue(articles, "3일 전 공식 보도자료가 cutoff 에서 떨어졌다")
        self.assertEqual(articles[0]["link"], board_item["link"])
        self.assertEqual(set(state["source_yield"]["kept"].values()), {1})


class DataQualityGateTests(unittest.TestCase):
    @staticmethod
    def _record(hash_value="h1", url="https://example.com/a", title="원전 계획 발표"):
        return {
            "hash": hash_value,
            "url": url,
            "title": title,
            "publisher": "테스트 매체",
            "source_tier": 3,
            "importance": "nice_to_know",
            "summary": "정부가 신규 원전 계획을 발표했다.",
            "implication": "",
            "why_important": "",
        }

    def test_duplicate_url_fails_build_gate(self):
        with self.assertRaisesRegex(ValueError, "duplicate_url"):
            build_data.validate_archive_records([
                self._record(), self._record("h2", title="다른 제목")
            ])

    def test_incomplete_summary_fails_build_gate(self):
        record = self._record()
        record["summary"] = "정부가 신규 원전 계획을 발표"
        with self.assertRaisesRegex(ValueError, "summary:incomplete"):
            build_data.validate_archive_records([record])


class TodayAgendaContractTests(unittest.TestCase):
    def test_today_agenda_is_a_decision_screen_not_a_title_index(self):
        """오늘 3분은 결론과 다음 확인만 담는다.

        제목 목차였을 때 두 가지가 깨졌다. ① 같은 제목이 목차와 카드에 두 번
        나갔다. ② 목차는 필터·정렬 이전의 briefing.issues 를 슬라이스하는데 카드는
        그 뒤에 걸러지고 다시 정렬돼서, 필터가 걸리면 목차 03 과 카드 03 이 서로
        다른 이슈였고 앵커가 DOM 에 없는 카드를 가리키기도 했다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        agenda = script.split("function renderTodayAgenda(", 1)[1].split("\nfunction ", 1)[0]
        self.assertNotIn("issue-card-${esc(issue.issue_id)}", agenda, "목차 앵커가 돌아왔다")
        self.assertNotIn("issue.title", agenda, "카드 제목을 다시 나열한다")
        self.assertIn("policy_shifts", agenda)
        self.assertIn("watchpoints", agenda)
        # 카드에 이미 있는 문장은 걸러서 낸다.
        self.assertIn("dropTextsAlreadyOnCards", agenda)
        for element_id in ("agendaConclusions", "agendaConclusionList",
                           "agendaNarrative", "agendaNarrativeBody",
                           "agendaSoWhat", "agendaSoWhatList",
                           "agendaWatch", "agendaWatchList"):
            self.assertIn(f'id="{element_id}"', html)

    def test_standard_card_title_is_two_lines_on_desktop(self):
        """제목이 유일한 '무슨 일'이 된 뒤로 한 줄 말줄임은 사건을 지운다."""
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".issue-card:not(.front) .issue-title-button", style)
        rule = style.split(".issue-card:not(.front) .issue-title-button", 1)[1].split("}", 1)[0]
        self.assertIn("-webkit-line-clamp: 2", rule)
        self.assertNotIn("white-space: nowrap", rule)


class DailyHeadlineTests(unittest.TestCase):
    def test_headline_never_exceeds_the_hero_limit(self):
        row = {
            "status": "ongoing",
            "latest_change": (
                "미국 에너지부가 후보지 5곳을 선정했다 → 미국 에너지부가 원자력 라이프사이클 혁신"
                " 캠퍼스 유치를 위한 잠재적 후보지로 유타, 테네시, 오클라호마, 루이지애나,"
                " 아이다호 5개 주를 선정했으며 후속 절차를 예고했습니다"
            ),
            "title": "미국 에너지부, 혁신 캠퍼스 후보지 5개 주 선정",
            "summary": "",
        }
        headline = build_data.daily_headline([row])
        self.assertLessEqual(len(headline), build_data.HEADLINE_LIMIT)
        self.assertNotIn("→", headline)

    def test_headline_follows_the_ranking_not_the_first_tracked_issue(self):
        """추적 이슈가 있다고 순위를 건너뛰면 안 된다.

        실측(2026-08-02 라이브): 옛 코드가 '화살표 있는 첫 이슈'를 집는 바람에
        하위권 헝가리 갈수기 뉴스가 1위였던 한국 우라늄 농축 이슈를 밀어냈다.
        """
        rows = [
            {"status": "new", "latest_change": "", "previous_article_count": 0,
             "title": "사우디에 이어 한국도 미국에 우라늄 농축권한 요청", "summary": ""},
            {"status": "ongoing", "previous_article_count": 2,
             "latest_change": "가동 우려 → 헝가리 총리가 원전 가동을 중단할 것이라고 발표했습니다.",
             "title": "헝가리 총리, 팍스 원전 가동 중단 발표", "summary": ""},
        ]
        lead = build_data.daily_lead(rows)
        self.assertIn("우라늄", lead["headline"])
        self.assertEqual(lead["kind"], "issue")

    def test_headline_uses_the_title_not_the_generated_change_sentence(self):
        """제목은 개조식인데 변화 문장은 기사체다 — h1 에는 제목을 쓴다."""
        rows = [{
            "status": "ongoing", "previous_article_count": 3,
            "latest_change": "심사 착수 → 원안위가 신한울 3호기 건설 허가를 의결했습니다.",
            "title": "원안위, 신한울 3호기 건설 허가 의결", "summary": "",
        }]
        lead = build_data.daily_lead(rows)
        self.assertEqual(lead["headline"], "원안위, 신한울 3호기 건설 허가 의결")
        self.assertEqual(lead["kind"], "change")  # 이어지는 이슈라 '달라졌는가'
        self.assertNotIn("의결했습니다", lead["headline"])

    def test_headline_skips_an_issue_the_previous_day_already_led_with(self):
        """이틀 연속 같은 사건을 '무엇이 달라졌는가'로 내걸면 거짓말이 된다."""
        rows = [
            {"status": "ongoing", "previous_article_count": 2,
             "title": "헝가리 총리, 팍스 원전 일요일 가동 중단 발표", "summary": ""},
            {"status": "new", "previous_article_count": 0,
             "title": "한수원, 영덕군과 신규 원전 건설 협력 합의", "summary": ""},
        ]
        yesterday = "헝가리 총리, 다뉴브강 수위 저하로 팍스 원전 가동 중단 경고"
        self.assertIn("영덕", build_data.daily_lead(rows, yesterday)["headline"])
        # 전날 정보가 없으면 순위를 그대로 따른다
        self.assertIn("헝가리", build_data.daily_lead(rows)["headline"])

    def test_all_issues_repeating_still_produces_a_headline(self):
        rows = [{"status": "ongoing", "previous_article_count": 1,
                 "title": "헝가리 총리, 팍스 원전 가동 중단 발표", "summary": ""}]
        lead = build_data.daily_lead(rows, "헝가리 총리, 팍스 원전 가동 중단 경고")
        self.assertIn("헝가리", lead["headline"])  # 억지로 비우지 않는다

    def test_headline_without_a_change_is_not_labelled_as_one(self):
        rows = [{"status": "new", "latest_change": "", "title": "한수원, 체코 본계약 서명", "summary": ""}]
        lead = build_data.daily_lead(rows)
        self.assertEqual(lead["kind"], "issue")
        self.assertEqual(lead["headline"], "한수원, 체코 본계약 서명")

    def test_empty_briefing_has_a_stable_headline(self):
        self.assertEqual(
            build_data.daily_headline([]), "오늘 새로 연결된 원자력 이슈가 없습니다"
        )


class VerificationStateTests(unittest.TestCase):
    """P3 검증 모델 — 재인용은 독립 출처로 세지 않는다."""

    @staticmethod
    def _article(hash_value, publisher, evidence_role="independent", source_type="general_media"):
        return {
            "hash": hash_value,
            "publisher": publisher,
            "domain": "news.google.co.kr",
            "evidence_role": evidence_role,
            "source_type": source_type,
        }

    def test_official_document_wins(self):
        state = build_data.verification_state([
            self._article("h1", "IAEA", evidence_role="primary", source_type="official"),
            self._article("h2", "로이터"),
        ], checked_at="2026-08-01T09:00:00+09:00")
        self.assertEqual(state["status"], "official")
        self.assertEqual(state["label"], "공식 원문 포함")
        self.assertEqual(state["official_source_count"], 1)
        self.assertEqual(state["checked_at"], "2026-08-01T09:00:00+09:00")
        self.assertEqual(state["checks"][0]["kind"], "official")
        self.assertTrue(state["checks"][0]["passed"])

    def test_two_independent_publishers_are_corroborated(self):
        state = build_data.verification_state([
            self._article("h1", "로이터"), self._article("h2", "연합뉴스"),
        ])
        self.assertEqual(state["status"], "corroborated")
        self.assertEqual(state["independent_source_count"], 2)
        self.assertEqual(state["checks"][1]["kind"], "multi")
        self.assertTrue(state["checks"][1]["passed"])

    def test_verification_labels_describe_evidence_without_claiming_agreement(self):
        """한 이슈의 타임라인은 관련 사건도 품으므로 출처 수를 '주장 일치'라 부르지 않는다."""
        self.assertEqual(build_data.VERIFICATION_LABELS["official"], "공식 원문 포함")
        self.assertEqual(build_data.VERIFICATION_LABELS["corroborated"], "독립 출처 2곳+")
        state = build_data.verification_state([
            self._article("h1", "로이터"), self._article("h2", "연합뉴스"),
        ])
        self.assertEqual(build_data.verification_state([
            self._article("official", "원안위", evidence_role="primary", source_type="official"),
        ])["checks"][0]["label"], "공식 원문 포함")
        self.assertEqual(state["checks"][1]["label"], "독립 출처 2곳 이상 연결")

    def test_same_publisher_twice_is_still_one_source(self):
        state = build_data.verification_state([
            self._article("h1", "로이터"), self._article("h2", " 로이터 "),
        ])
        self.assertEqual(state["status"], "partial")
        self.assertEqual(state["independent_source_count"], 1)

    def test_distributed_claims_only_stay_unverified(self):
        state = build_data.verification_state([
            self._article("h1", "PR뉴스와이어", evidence_role="distributed_claim", source_type="press_release"),
            self._article("h2", "글로브뉴스와이어", evidence_role="distributed_claim", source_type="press_release"),
        ])
        self.assertEqual(state["status"], "unverified")
        self.assertEqual(state["independent_source_count"], 0)
        self.assertEqual(state["source_count"], 2)

    def test_no_evidence_does_not_invent_a_status(self):
        state = build_data.verification_state([])
        self.assertEqual(state["status"], "unverified")
        self.assertEqual(state["source_count"], 0)


class RegionClassificationTests(unittest.TestCase):
    def test_google_korea_domain_does_not_turn_us_story_domestic(self):
        record = {
            "title_kr": "미국 원전의 80년 장기운전 및 민간 금융 동향",
            "summary": "미국 원전 정책을 분석한다.",
            "domain": "news.google.co.kr",
            "section": "international",
        }
        countries, _ = build_data.infer_countries(record)
        self.assertIn("US", countries)
        self.assertEqual(build_data.region_of(record, countries), "해외")

    def test_korean_project_with_foreign_counterpart_stays_domestic(self):
        record = {
            "title_kr": "한국 SMR 선박, 미국선급협회 기본승인 획득",
            "domain": "world-nuclear-news.org",
            "section": "smr",
        }
        countries, _ = build_data.infer_countries(record)
        self.assertIn("KR", countries)
        self.assertEqual(build_data.region_of(record, countries), "국내")

    def test_legacy_eu_bucket_is_refined_to_actual_country(self):
        record = {
            "title_kr": "독일, 국가 핵융합 허브와 연구개발 지원 계획 발표",
            "summary": "독일 정부가 핵융합 연구개발 지원 계획을 발표했다.",
            "countries": ["EU_ETC"],
            "section": "international",
        }
        countries, source = build_data.infer_countries(record)
        self.assertEqual(countries, ["DE"])
        self.assertEqual(source, "legacy-refined-v2")

    def test_serbia_is_a_country_not_eu(self):
        record = {
            "title_kr": "세르비아 정부, 신규 원자력 프로그램 검토",
            "section": "international",
        }
        countries, _ = build_data.infer_countries(record)
        self.assertEqual(countries, ["RS"])

    def test_us_agency_token_uses_word_boundary(self):
        countries, _ = build_data.infer_countries({
            "title_kr": "NRC, 오이스터크릭 인허가 종료계획 승인",
            "section": "international",
        })
        self.assertEqual(countries, ["US"])

    def test_eu_and_geographic_europe_are_distinct(self):
        eu, _ = build_data.infer_countries({
            "title_kr": "EU 집행위원회, 원자력 공동투자 기준 발표",
            "countries": ["EU"],
        })
        europe, source = build_data.infer_countries({
            "title_kr": "유럽 강 수위 저하로 전력 생산 차질",
            "countries": ["EU"],
        })
        self.assertEqual(eu, ["EU"])
        self.assertEqual(europe, ["EUROPE"])
        self.assertEqual(source, "eu-refined-v2")

    def test_country_trend_counts_distinct_issues_not_articles(self):
        issues = [
            {"members": [
                {"article_date": "2026-07-20", "countries": ["DE"]},
                {"article_date": "2026-07-21", "countries": ["DE"]},
            ]},
            {"members": [
                {"article_date": "2026-07-22", "countries": ["DE", "FR"]},
            ]},
            {"members": [
                {"article_date": "2026-06-01", "countries": ["FR"]},
            ]},
        ]
        counts = build_data.count_country_issues(issues, "2026-07-01")
        self.assertEqual(counts, {"DE": 2, "FR": 1})


class IssueSimilarityTests(unittest.TestCase):
    def test_paraphrased_12th_plan_articles_are_one_issue(self):
        # 생성 데이터의 특정 해시에 결합하지 않고, 같은 사건의 두 표현을 고정
        # 회귀 표본으로 둔다. 품질 마이그레이션으로 중복 기사가 삭제돼도 유효하다.
        left = {
            "title_kr": "12차 전기본, 원전 반영 여부 두고 정부 부처 간 정책 혼선",
            "summary": "12차 전력수급기본계획의 원전 반영 여부를 두고 정부 내 입장이 엇갈렸습니다.",
            "tags": ["#12차전기본", "#원전정책", "#정부정책"],
            "countries": ["KR"],
        }
        right = {
            "title_kr": "12차 전력수급기본계획, 원전 반영 여부 두고 정부 부처 간 혼선",
            "summary": "12차 전력수급기본계획 수립 과정에서 원전 반영을 두고 부처 간 이견이 보도됐습니다.",
            "tags": ["#12차전기본", "#에너지정책", "#정부이견"],
            "countries": ["KR"],
        }
        matched, _, diagnostics = build_data.issue_similarity(left, right)
        self.assertTrue(matched)
        self.assertEqual(diagnostics["tag_shared"], 1)

    def test_prepare_insights_drops_evidence_missing_from_public_news(self):
        insights = {
            "items": [{
                "keyword": "원전 정책",
                "direction": "원전 정책 논의가 이어졌습니다.",
                "evidence": [{"hash": "kept"}, {"hash": "removed"}],
            }],
        }
        news = [{
            "hash": "kept", "region": "국내", "countries": ["KR"],
            "topics": ["정책"], "publisher": "산업통상자원부", "domain": "motie.go.kr",
        }]
        prepared = build_data.prepare_insights(insights, news)
        self.assertEqual([row["hash"] for row in prepared["items"][0]["evidence"]], ["kept"])
        self.assertEqual(prepared["items"][0]["region_scope"], "국내")

    def test_prepare_insights_skips_abstained_flow_without_direction_or_evidence(self):
        # trend_insights.py 는 근거가 빈약하면 direction="" 으로 기권한다(정상).
        # 그 행은 공개 insights.items 에 실리면 안 된다 — takeaway="" 가 남는다.
        news = [{
            "hash": "kept", "region": "국내", "countries": ["KR"],
            "topics": ["정책"], "publisher": "산업통상자원부", "domain": "motie.go.kr",
        }]
        insights = {
            "generated_at": "2026-09-21T04:14:53+09:00",
            "window": "7d",
            "items": [
                {
                    "keyword": "에너지안보", "count_now": 82, "count_prev": 53,
                    "direction": "", "evidence": [],
                },
                {
                    "keyword": "SMR", "count_now": 209, "count_prev": 199,
                    "direction": "  정부가 SMR 상용화 목표를 제시했습니다.  ",
                    "evidence": [{"hash": "kept"}],
                },
            ],
        }
        prepared = build_data.prepare_insights(insights, news)
        self.assertEqual([item["keyword"] for item in prepared["items"]], ["SMR"])
        kept = prepared["items"][0]
        self.assertEqual(kept["direction"], "정부가 SMR 상용화 목표를 제시했습니다.")
        self.assertEqual(kept["takeaway"], "정부가 SMR 상용화 목표를 제시했습니다.")
        self.assertEqual(kept["count_now"], 209)
        self.assertTrue(all(item["takeaway"].endswith((".", "!", "?")) for item in prepared["items"]))
        # 봇 원본은 건드리지 않는다 — 키워드와 집계는 그대로 남아야 한다.
        self.assertEqual(insights["items"][0]["keyword"], "에너지안보")
        self.assertEqual(insights["items"][0]["count_now"], 82)
        self.assertEqual(prepared["generated_at"], insights["generated_at"])

    def test_prepare_insights_skips_direction_whose_evidence_all_left_public_news(self):
        # 해석은 있지만 근거 기사가 전부 공개 뉴스에서 빠진 경우도 근거 없는 흐름이다.
        insights = {
            "items": [
                {"keyword": "원전수출", "direction": "수출 논의가 이어졌습니다.",
                 "evidence": [{"hash": "removed"}]},
                {"keyword": "전력망", "direction": "", "evidence": [{"hash": "kept"}]},
            ],
        }
        news = [{"hash": "kept", "region": "해외", "countries": ["US"],
                 "topics": [], "publisher": "", "domain": ""}]
        prepared = build_data.prepare_insights(insights, news)
        self.assertEqual(prepared["items"], [])
        self.assertEqual(prepared["featured_items"], [])

    def test_unrelated_safety_events_stay_separate(self):
        left = {
            "title_kr": "다뉴브강 저수위로 헝가리 원전 가동 중단",
            "summary": "강 수위 저하로 냉각수 확보에 차질이 발생했다.",
            "tags": ["#원전안전", "#기후변화"],
        }
        right = {
            "title_kr": "미국 핵연구시설 글러브박스 화재 발생",
            "summary": "플루토늄 취급 시설에서 화재가 발생했다.",
            "tags": ["#원전안전", "#화재"],
        }
        matched, _, _ = build_data.issue_similarity(left, right)
        self.assertFalse(matched)

    def test_same_regulator_does_not_mean_same_issue(self):
        left = {
            "title_kr": "원자력안전위원회, 입법 및 행정예고 진행",
            "summary": "원안위가 입법예고 사항을 공지했다.",
            "tags": ["#원안위", "#입법예고"],
        }
        right = {
            "title_kr": "한울 4호기, 원자력안전위원회 정기검사 중 임계 허용",
            "summary": "원안위가 한울 4호기의 임계를 허용했다.",
            "tags": ["#원안위", "#한울4호기"],
        }
        matched, _, _ = build_data.issue_similarity(left, right)
        self.assertFalse(matched)

    def test_cached_embeddings_connect_supported_followup(self):
        left = {
            "hash": "left",
            "title_kr": "월성 계속운전 지원 체계 검토 착수",
            "summary": "지역 지원 제도를 검토한다.",
            "tags": ["#계속운전"],
            "topics": ["restart_lto"],
            "countries": ["KR"],
        }
        right = {
            "hash": "right",
            "title_kr": "지역 상생 재원 논의 본격화",
            "summary": "장기운전과 연계한 재원을 논의한다.",
            "tags": ["#계속운전"],
            "topics": ["restart_lto"],
            "countries": ["KR"],
        }
        embeddings = {"left": [1.0, 0.0], "right": [0.99, 0.01]}
        matched, _, diagnostics = build_data.issue_similarity(left, right, embeddings)
        self.assertTrue(matched)
        self.assertEqual(diagnostics["method"], "embedding")

    def test_country_conflict_blocks_embedding_merge(self):
        left = {
            "hash": "left",
            "title_kr": "한국 신규 원전 정책 발표",
            "tags": ["#원전정책"],
            "topics": ["policy_general"],
            "countries": ["KR"],
        }
        right = {
            "hash": "right",
            "title_kr": "미국 신규 원전 지원책 공개",
            "tags": ["#원전정책"],
            "topics": ["policy_general"],
            "countries": ["US"],
        }
        embeddings = {"left": [1.0, 0.0], "right": [1.0, 0.0]}
        matched, _, diagnostics = build_data.issue_similarity(left, right, embeddings)
        self.assertFalse(matched)
        self.assertIn("country_conflict", diagnostics["blocked_by"])

    def test_facility_conflict_blocks_embedding_merge(self):
        left = {
            "hash": "left",
            "title_kr": "월성 2호기 정기검사 진행",
            "tags": ["#정기검사"],
            "topics": ["regulation"],
            "countries": ["KR"],
        }
        right = {
            "hash": "right",
            "title_kr": "한울 4호기 정기검사 진행",
            "tags": ["#정기검사"],
            "topics": ["regulation"],
            "countries": ["KR"],
        }
        embeddings = {"left": [1.0, 0.0], "right": [1.0, 0.0]}
        matched, _, diagnostics = build_data.issue_similarity(left, right, embeddings)
        self.assertFalse(matched)
        self.assertIn("facility_conflict", diagnostics["blocked_by"])

    def test_recent_member_bridge_keeps_evolving_issue_together(self):
        articles = [
            {
                "hash": "a", "briefing_date": "2026-07-01", "article_date": "2026-07-01",
                "title_kr": "월성2호기 계속운전 지역지원 체계 검토",
                "tags": ["#월성2호기", "#지역지원"], "countries": ["KR"],
            },
            {
                "hash": "b", "briefing_date": "2026-07-02", "article_date": "2026-07-02",
                "title_kr": "월성2호기 지역지원 제도와 주민수용성 논의",
                "tags": ["#월성2호기", "#지역지원", "#주민수용성"], "countries": ["KR"],
            },
            {
                "hash": "c", "briefing_date": "2026-07-03", "article_date": "2026-07-03",
                "title_kr": "월성2호기 주민수용성 확보 위한 상생기금 협의",
                "tags": ["#월성2호기", "#주민수용성"], "countries": ["KR"],
            },
        ]
        matched_ac, _, _ = build_data.issue_similarity(articles[0], articles[2])
        self.assertFalse(matched_ac)
        issues = build_data.cluster_selected_articles(articles)
        self.assertEqual(len(issues), 1)
        self.assertEqual([member["hash"] for member in issues[0]["members"]], ["a", "b", "c"])

    def _nrc_rulemaking_articles(self):
        """일반 제목 1건 + 서로 다른 규정 2건. 라이브 사고의 최소 재현."""
        return [
            {
                "hash": "a", "briefing_date": "2026-08-01", "article_date": "2026-08-01",
                "title_kr": "미국 원자력규제위원회, 공청회서 신규 규정 제안 내용 공개",
                "tags": ["#NRC", "#규정제안"], "countries": ["US"],
            },
            {
                "hash": "b", "briefing_date": "2026-08-02", "article_date": "2026-08-02",
                "title_kr": "미국 NRC, 환경영향평가 규정 개정 제안 규칙 공청회 개최",
                "tags": ["#NRC", "#환경영향평가"], "countries": ["US"],
            },
            {
                "hash": "c", "briefing_date": "2026-08-03", "article_date": "2026-08-03",
                "title_kr": "미국 NRC, 방사성 물질 운송 규정 현대화 제안 및 의견 수렴",
                "tags": ["#NRC", "#방사성물질운송"], "countries": ["US"],
            },
        ]

    def test_rejected_pair_vetoes_the_whole_cluster_not_just_one_reference(self):
        """쌍 판정은 전이적이지 않다 — A=B, A=C 를 승인해도 B≠C 면 갈라야 한다.

        2026-08-03 라이브(issue-6b93ed7e22e9bb4b)에서 서로 다른 NRC 규정 제정
        2건이 일반적 제목을 경유해 한 이슈로 합쳐졌다. LLM 은 그 둘을 "서로 다른
        규정 제안"으로 이미 기각한 상태였는데도, 멤버 하나만 맞으면 합류시키는
        탐욕적 매칭이 기각을 우회했다.
        """
        articles = self._nrc_rulemaking_articles()
        pair = build_data._pair_id
        overrides = {
            "approved": set(), "rejected": set(),
            "llm_approved": {pair("a", "b"), pair("a", "c")},
            "llm_rejected": {pair("b", "c")},
        }
        issues = build_data.cluster_selected_articles(articles, None, None, overrides, [])
        members = {issue["issue_id"]: [m["hash"] for m in issue["members"]] for issue in issues}
        same_cluster = [hashes for hashes in members.values() if "b" in hashes and "c" in hashes]
        self.assertEqual(
            same_cluster, [],
            f"'다른 사건'으로 기각된 b·c 가 한 묶음에 있다: {members}")

    def _danube_drought_articles(self):
        """2026-08-15 라이브 issue-5190f5f0f0d050de 의 최소 재현.

        RO ──[HU,RO]── HU ──[FR,HU]── FR. 인접 쌍은 전부 국가가 겹쳐
        _country_conflict 를 통과하는데 양 끝은 서로 소다.
        """
        return [
            {
                "hash": "ro", "briefing_date": "2026-08-01", "article_date": "2026-08-01",
                "title_kr": "다뉴브강 수위 저하로 원전 전력 생산 차질 비상사태 선포",
                "tags": ["#다뉴브강", "#가뭄"], "countries": ["RO"],
            },
            {
                "hash": "huro", "briefing_date": "2026-08-02", "article_date": "2026-08-02",
                "title_kr": "다뉴브강 수위 저하로 원전 전력 생산 차질 우려 확산",
                "tags": ["#다뉴브강", "#가뭄"], "countries": ["HU", "RO"],
            },
            {
                "hash": "frhu", "briefing_date": "2026-08-03", "article_date": "2026-08-03",
                "title_kr": "다뉴브강 수위 저하로 원전 전력 생산 차질 장기화 전망",
                "tags": ["#다뉴브강", "#가뭄"], "countries": ["FR", "HU"],
            },
            {
                "hash": "fr", "briefing_date": "2026-08-04", "article_date": "2026-08-04",
                "title_kr": "다뉴브강 수위 저하로 원전 전력 생산 차질 지속 관측",
                "tags": ["#다뉴브강", "#가뭄"], "countries": ["FR"],
            },
        ]

    def test_country_conflict_vetoes_the_whole_cluster_not_just_recent_members(self):
        """국가 충돌도 전이적이지 않다 — 다국가 기사가 징검다리가 된다.

        2026-08-15 라이브(issue-5190f5f0f0d050de): 『다뉴브강 역대 최저 수위,
        헝가리·루마니아 원전에 기후 위험 노출』 19건 안에 『프랑스 원전 13기,
        가뭄과 해파리로 발전 용량 감소』가 들어가 있었다. 매칭이 최근 멤버
        3건만 보는데 그 3건과는 국가가 겹쳐서 아무도 못 막았다.
        """
        issues = build_data.cluster_selected_articles(
            self._danube_drought_articles(), None, None, None, [])
        members = {issue["issue_id"]: [m["hash"] for m in issue["members"]] for issue in issues}
        together = [hashes for hashes in members.values() if "ro" in hashes and "fr" in hashes]
        self.assertEqual(
            together, [],
            f"국가가 서로 소인 ro·fr 이 연결 기사 없이 한 묶음에 있다: {members}")

    def test_a_real_cross_border_event_still_merges_through_its_bridge(self):
        """과교정 방지 — 국경을 넘는 하나의 사건은 계속 묶여야 한다.

        두코바니처럼 한국·체코를 함께 명시한 보도가 있으면 그것이 연결 근거다.
        브리지 없는 chaining 만 막고 이건 통과시킨다.
        """
        articles = [
            {
                "hash": "kr", "briefing_date": "2026-08-01", "article_date": "2026-08-01",
                "title_kr": "두코바니 신규 원전 건설 계약 발효 절차 본격 착수",
                "tags": ["#두코바니", "#수출"], "countries": ["KR"],
            },
            {
                "hash": "krcz", "briefing_date": "2026-08-02", "article_date": "2026-08-02",
                "title_kr": "두코바니 신규 원전 건설 계약 발효 절차 한국 체코 합의",
                "tags": ["#두코바니", "#수출"], "countries": ["KR", "CZ"],
            },
            {
                "hash": "cz", "briefing_date": "2026-08-03", "article_date": "2026-08-03",
                "title_kr": "두코바니 신규 원전 건설 계약 발효 절차 현지 승인 완료",
                "tags": ["#두코바니", "#수출"], "countries": ["CZ"],
            },
        ]
        issues = build_data.cluster_selected_articles(articles, None, None, None, [])
        self.assertEqual(len(issues), 1, f"브리지가 있는 국경 사건이 갈렸다: {issues}")

    def test_veto_does_not_fire_without_a_rejection(self):
        """거부권이 없을 땐 기존 병합 동작이 그대로여야 한다(과교정 방지)."""
        articles = self._nrc_rulemaking_articles()
        pair = build_data._pair_id
        overrides = {
            "approved": set(), "rejected": set(),
            "llm_approved": {pair("a", "b"), pair("a", "c")},
            "llm_rejected": set(),
        }
        issues = build_data.cluster_selected_articles(articles, None, None, overrides, [])
        self.assertEqual(len(issues), 1, "기각이 없는데 묶음이 갈렸다")

    def _two_events_in_one_issue(self):
        """계속운전 심사 4건 + 원전 수출 업무협약 2건이 한 이슈로 붙은 상태.

        2026-08-16 라이브에서 관리자가 발견한 모양이다. 임베딩을 같게 주어
        확실히 붙여 둔다 — 여기서 보려는 것은 '왜 붙었나'가 아니라 '어떻게
        갈라야 갈라지나'이므로, 붙는 경로는 고정해 두는 편이 낫다.
        """
        def article(hash_, date, title, tags):
            return {"hash": hash_, "briefing_date": date, "article_date": date,
                    "title_kr": title, "tags": tags, "countries": ["KR"]}

        return [
            article("k1", "2026-08-01", "원안위, 고리 3·4호기 계속운전 하반기 심의 예정",
                    ["#원안위", "#계속운전"]),
            article("k2", "2026-08-02", "원안위, 고리 3·4호기 계속운전 연내 결론 목표",
                    ["#원안위", "#계속운전"]),
            article("k3", "2026-08-03", "원안위, 고리 3·4호기 계속운전 올해 하반기 심사 착수",
                    ["#원안위", "#계속운전"]),
            article("k4", "2026-08-04", "고리 3·4호기 계속운전 심사 진행 상황 점검",
                    ["#원안위", "#계속운전"]),
            article("m1", "2026-08-05", "산업부·원안위, 원전 수출 규제체계 업무협약 체결",
                    ["#원안위", "#원전수출"]),
            article("m2", "2026-08-06", "산업부·원안위, 한국형 원전 해외진출 업무협약 체결",
                    ["#원안위", "#원전수출"]),
        ]

    def _clusters_of(self, articles, rejected):
        embeddings = {item["hash"]: [1.0, 0.0] for item in articles}
        issues = build_data.cluster_selected_articles(
            articles, embeddings, None,
            {"approved": set(), "rejected": set(rejected)}, [])
        return sorted(sorted(member["hash"] for member in issue["members"]) for issue in issues)

    def test_detaching_one_article_does_not_split_two_event_groups(self):
        """관리자 콘솔이 쌍 하나만 저장하면 안 되는 이유 — 실측 재현.

        2026-08-16: 콘솔의 [떼어내기]는 상대 기사를 **코드가** 골라(대표 기사)
        쌍 하나를 저장했다. 그 조작으로는 사건군이 갈라지지 않는다. 합류가
        멤버 하나만 맞으면 되는 탐욕적 구조라, 막히지 않은 다른 멤버를 통해
        같은 이슈로 도로 들어오기 때문이다.

        결과는 '안 갈라짐'보다 나쁘다 — 수출 기사 하나만 혼자 떨어지고 다른
        하나는 계속운전 묶음에 그대로 남는다. 화면에는 '분리됨'이라 적힌 채로.
        """
        articles = self._two_events_in_one_issue()
        pair = build_data._pair_id
        self.assertEqual(
            self._clusters_of(articles, set()),
            [["k1", "k2", "k3", "k4", "m1", "m2"]],
            "재현 전제가 깨졌다 — 여섯 건이 한 이슈로 붙어 있어야 한다")
        self.assertEqual(
            self._clusters_of(articles, {pair("k1", "m1")}),
            [["k1", "k2", "k3", "k4", "m2"], ["m1"]],
            "쌍 하나로 사건군이 갈라졌다 — 그렇다면 이 테스트의 전제가 바뀐 것")

    def test_a_group_split_line_separates_both_event_groups(self):
        """선을 가로지르는 쌍을 전부 막으면, 그리고 그때에만 두 사건군이 갈린다.

        콘솔의 '두 사건으로 나누기'가 저장하는 것이 이 쌍 집합이다
        (`admin_overrides.group_splits` 가 항목 하나를 이 집합으로 펼친다).
        """
        articles = self._two_events_in_one_issue()
        pair = build_data._pair_id
        line = {pair(left, right)
                for left in ("k1", "k2", "k3", "k4") for right in ("m1", "m2")}
        self.assertEqual(
            self._clusters_of(articles, line),
            [["k1", "k2", "k3", "k4"], ["m1", "m2"]],
            "선을 다 막았는데도 사건군이 안 갈렸다")

    def test_the_console_split_reaches_the_matcher_as_rejected_pairs(self):
        """콘솔 항목 → 쌍 집합 → build_data. 중간이 끊기면 화면만 바뀐다."""
        sys.path.insert(0, str(ROOT.parent))
        import admin_overrides  # noqa: PLC0415

        path = Path(tempfile.mkdtemp()) / "admin_overrides.json"
        path.write_text(json.dumps({"version": 1, "entries": [{
            "id": "g-1", "kind": "issue_group_split", "issue_id": "issue-k1",
            "left_hashes": ["k1", "k2", "k3", "k4"], "right_hashes": ["m1", "m2"],
            "note": "한쪽은 계속운전 심사, 다른 쪽은 수출 업무협약",
        }]}, ensure_ascii=False), encoding="utf-8")
        rejected = {build_data._pair_id(row["left_hash"], row["right_hash"])
                    for row in admin_overrides.issue_pair_overrides(path)["rejected"]}
        self.assertEqual(len(rejected), 8, "선을 가로지르는 쌍 8개가 다 나오지 않았다")
        self.assertEqual(
            self._clusters_of(self._two_events_in_one_issue(), rejected),
            [["k1", "k2", "k3", "k4"], ["m1", "m2"]])

    def test_unselected_article_attaches_as_evidence_without_creating_a_card_issue(self):
        cards = [
            {
                "hash": "card-a", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "한수원 체코 원전 본계약 후속 절차 착수",
                "summary": "한수원이 체코 원전 본계약 후속 절차에 착수했다.",
                "tags": ["#체코원전"], "topics": ["newbuild"], "countries": ["KR", "CZ"],
            },
            {
                "hash": "card-b", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "미국 NRC 신규 규제 지침 공개",
                "summary": "미국 NRC가 신규 규제 지침을 공개했다.",
                "tags": ["#NRC"], "topics": ["regulation"], "countries": ["US"],
            },
        ]
        evidence = {
            "hash": "evidence-a", "article_date": "2026-08-07",
            "title_kr": "체코 원전 본계약 후속 일정 발표",
            "summary": "체코 원전 본계약의 후속 일정이 발표됐다.",
            "tags": ["#체코원전"], "topics": ["newbuild"], "countries": ["KR", "CZ"],
            "importance": "standard",
        }
        embeddings = {
            "card-a": [1.0, 0.0], "card-b": [0.0, 1.0], "evidence-a": [0.99, 0.01],
        }
        issues = build_data.cluster_selected_articles(cards, embeddings)
        p0_snapshot = build_data.card_cluster_snapshot(issues)
        before = [[m["hash"] for m in issue["members"]] for issue in issues]
        attached = build_data.attach_evidence_articles(cards + [evidence], issues, embeddings)
        self.assertEqual(attached, 1)
        self.assertEqual([[m["hash"] for m in issue["members"]] for issue in issues], before)
        guard = build_data.assert_card_clusters_unchanged(p0_snapshot, issues)
        self.assertTrue(guard["passed"])
        self.assertEqual(guard["card_count"], 2)
        self.assertEqual(len(issues), 2)
        target = next(issue for issue in issues if issue["issue_id"] == "issue-card-a")
        self.assertEqual([m["hash"] for m in target["evidence_members"]], ["evidence-a"])

    def test_same_run_guard_fails_if_card_membership_changes(self):
        cards = [
            {
                "hash": "card-a", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "원전 A 건설 승인", "tags": ["#원전A"],
                "topics": ["newbuild"], "countries": ["KR"],
            },
            {
                "hash": "card-b", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "원전 B 운영 허가", "tags": ["#원전B"],
                "topics": ["regulation"], "countries": ["US"],
            },
        ]
        issues = build_data.cluster_selected_articles(cards)
        p0_snapshot = build_data.card_cluster_snapshot(issues)
        issues[0]["members"].append(issues[1]["members"][0])
        with self.assertRaisesRegex(ValueError, "p1_card_cluster_regression"):
            build_data.assert_card_clusters_unchanged(p0_snapshot, issues)

    def test_evidence_article_cannot_bridge_two_card_clusters(self):
        cards = [
            {
                "hash": "left", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "원전 금융 지원 제도 A", "tags": ["#금융A"],
                "topics": ["finance"], "countries": ["US"],
            },
            {
                "hash": "right", "briefing_date": "2026-08-08", "article_date": "2026-08-08",
                "title_kr": "원전 금융 지원 제도 B", "tags": ["#금융B"],
                "topics": ["finance"], "countries": ["FR"],
            },
        ]
        bridge = {
            "hash": "bridge", "article_date": "2026-08-07",
            "title_kr": "원전 금융 지원 제도 후속", "tags": ["#금융A", "#금융B"],
            "topics": ["finance"], "countries": ["US"], "importance": "standard",
        }
        pair = build_data._pair_id
        overrides = {
            "approved": {pair("left", "bridge"), pair("right", "bridge")},
            "rejected": set(), "llm_approved": set(), "llm_rejected": set(),
        }
        issues = build_data.cluster_selected_articles(cards)
        build_data.attach_evidence_articles(cards + [bridge], issues, None, None, overrides)
        self.assertEqual(len(issues), 2)
        self.assertEqual(sorted(len(issue["members"]) for issue in issues), [1, 1])
        self.assertEqual(sum(len(issue.get("evidence_members") or []) for issue in issues), 1)

    def _aged_cards(self):
        """창 안의 카드와 그보다 훨씬 오래된 카드. 서로 묶이지 않는 두 사건이다."""
        return [
            {
                "hash": "old-card", "briefing_date": "2026-07-05", "article_date": "2026-07-05",
                "title_kr": "한수원 체코 두코바니 본계약 후속 절차 착수",
                "summary": "한수원이 두코바니 본계약 후속 절차에 착수했다.",
                "tags": ["#두코바니"], "topics": ["export"], "countries": ["KR", "CZ"],
            },
            {
                "hash": "new-card", "briefing_date": "2026-08-30", "article_date": "2026-08-30",
                "title_kr": "미국 NRC 신규 규제 지침 공개",
                "summary": "미국 NRC가 신규 규제 지침을 공개했다.",
                "tags": ["#NRC"], "topics": ["regulation"], "countries": ["US"],
            },
        ]

    def test_evidence_pool_follows_every_card_window_not_only_the_newest(self):
        """21일이 지난 이슈도 제 창 안에서는 근거를 받는다.

        풀 컷오프가 `최신 카드 - ISSUE_WINDOW_DAYS` 하나였을 때, 카탈로그는 60일치인데
        후보는 최근 21일치뿐이라 옛 이슈는 **빌드마다 제 근거를 잃었다.** 실측
        2026-09-12 라이브 두 빌드 대조에서 56개 이슈의 근거 215건이 사라졌고, 그중
        185건(86%)이 옛 컷오프 이전 날짜였다 — 전부 같은 빌드의 news.json 에 그대로
        있던 기사다. 판정(이슈별 ±ISSUE_WINDOW_DAYS)이 아니라 후보 목록이 문제였다.
        """
        cards = self._aged_cards()
        evidence = {
            "hash": "old-evidence", "article_date": "2026-07-06",
            "title_kr": "체코 두코바니 본계약 후속 일정 발표",
            "summary": "두코바니 본계약의 후속 일정이 발표됐다.",
            "tags": ["#두코바니"], "topics": ["export"], "countries": ["KR", "CZ"],
            "importance": "nice_to_know",
        }
        embeddings = {
            "old-card": [1.0, 0.0], "new-card": [0.0, 1.0], "old-evidence": [0.99, 0.01],
        }
        issues = build_data.cluster_selected_articles(cards, embeddings)
        attached = build_data.attach_evidence_articles(
            cards + [evidence], issues, embeddings)
        self.assertEqual(attached, 1, "옛 카드의 창 안에 있는 근거 기사가 후보에서 빠졌다")
        old_issue = next(issue for issue in issues if issue["issue_id"] == "issue-old-card")
        self.assertEqual([m["hash"] for m in old_issue.get("evidence_members") or []],
                         ["old-evidence"])
        new_issue = next(issue for issue in issues if issue["issue_id"] == "issue-new-card")
        self.assertEqual(new_issue.get("evidence_members") or [], [],
                         "55일 떨어진 이슈에까지 붙었다 — 이슈별 창 검사가 풀렸다")

    def test_evidence_outside_every_card_window_is_never_a_candidate(self):
        """풀은 카드 전체 창의 합집합까지다. 그 밖은 채점도 하지 않는다.

        가장 이른 카드보다 ISSUE_WINDOW_DAYS 이상 앞선 기사는 어느 이슈의 창에도
        들지 않는다. 이슈별 검사가 어차피 막지만, 그런 기사를 후보로 세우는 것은
        비교 비용만 늘린다 — 근거 풀은 매 빌드 수천 건을 훑는 자리다.
        """
        cards = self._aged_cards()
        stale = {
            "hash": "stale-evidence", "article_date": "2026-05-01",
            "title_kr": "한수원 체코 두코바니 본계약 후속 절차 착수",
            "summary": "한수원이 두코바니 본계약 후속 절차에 착수했다.",
            "tags": ["#두코바니"], "topics": ["export"], "countries": ["KR", "CZ"],
            "importance": "nice_to_know",
        }
        embeddings = {
            "old-card": [1.0, 0.0], "new-card": [0.0, 1.0], "stale-evidence": [1.0, 0.0],
        }
        telemetry = issue_candidate_stats.SearchTelemetry("evidence")
        issues = build_data.cluster_selected_articles(cards, embeddings)
        attached = build_data.attach_evidence_articles(
            cards + [stale], issues, embeddings, telemetry=telemetry)
        self.assertEqual(attached, 0)
        self.assertEqual(telemetry.summary()["articles_that_compared"], 0,
                         "창 밖 기사를 후보로 세워 비교까지 했다")


class IssueCatalogIdValidationTests(unittest.TestCase):
    """issue_id 충돌을 배포 전에 잡는 마지막 방어선.

    실사고(2026-08-31): 프랑스 볼탈리아의 브라질 데이터센터 승인 건과 전혀 무관한
    미국 데이터센터 지연 기사가 (당시 issue_continuity.annotate 의 결함으로)
    같은 story_id 를 물려받았다. `cluster_selected_articles` 는 국가 충돌 때문에
    둘을 별도 클러스터로 유지했지만, `issue_id` 는 그 story_id 를 그대로 쓰므로
    두 클러스터가 같은 issue_id 를 갖게 됐다 — `build_issue_pages()` 가
    `web/public/issue/story-69f963bc223b6b84` 를 두 번 mkdir() 하다 죽었다.

    근본 원인은 issue_continuity 쪽에서 막는다(StoryIdInheritanceTests 참조).
    여기서는 그 방어가 뚫렸을 때도 조용히 잘못된 페이지를 만들지 않는지 본다.
    """

    def test_duplicate_issue_id_across_distinct_clusters_raises_a_clear_error(self):
        catalog = [
            {"issue_id": "story-dup", "title": "이슈 A",
             "representative_article": {"hash": "a1"}},
            {"issue_id": "story-dup", "title": "이슈 B",
             "representative_article": {"hash": "b1"}},
        ]
        with self.assertRaises(ValueError) as ctx:
            build_data.validate_issue_catalog_ids(catalog)
        message = str(ctx.exception)
        self.assertIn("story-dup", message)
        self.assertIn("이슈 A", message)
        self.assertIn("이슈 B", message)

    def test_unique_issue_ids_pass_without_error(self):
        catalog = [
            {"issue_id": "story-a", "title": "이슈 A",
             "representative_article": {"hash": "a1"}},
            {"issue_id": "story-b", "title": "이슈 B",
             "representative_article": {"hash": "b1"}},
        ]
        build_data.validate_issue_catalog_ids(catalog)  # 예외 없이 통과해야 한다

    def test_conflicting_events_sharing_a_poisoned_story_id_are_caught_before_paging(self):
        """실사고 최소 재현 — 오염된 story_id 가 두 클러스터에 남아 있어도
        `build_issue_pages()` 를 부르기 전에 명확한 오류로 막힌다.

        (오염 자체를 막는 것은 issue_continuity 쪽 수정의 몫이다. 이 테스트는
        '그래도 뚫리면 어떻게 되는가'를 재현하는 자리라 story_id 를 여기서
        직접 오염시킨다.)
        """
        poisoned_story_id = "story-69f963bc223b6b84"
        voltalia = {
            "hash": "voltalia", "briefing_date": "2026-08-28", "article_date": "2026-08-28",
            "title_kr": "프랑스 볼탈리아, 브라질 350억 달러 규모 데이터센터 프로젝트 승인",
            "tags": ["#데이터센터", "#전력수요", "#브라질"], "countries": ["FR", "BR"],
            "story_id": poisoned_story_id, "story_id_source": "generated",
        }
        us_delay = {
            "hash": "us-delay", "briefing_date": "2026-08-31", "article_date": "2026-08-31",
            "title_kr": "미국 AI 데이터센터 프로젝트, 주민 반발로 1300억 달러 지연·취소",
            "tags": ["#데이터센터", "#전력수요", "#미국"], "countries": ["US"],
            "story_id": poisoned_story_id, "story_id_source": "history",
        }

        matched, _, diag = build_data.issue_similarity(us_delay, voltalia)
        self.assertFalse(matched, "국가가 다른 두 사건은 story_id 가 같아도 합쳐지면 안 된다")
        self.assertIn("country_conflict", diag["blocked_by"])

        issues = build_data.cluster_selected_articles([voltalia, us_delay])
        self.assertEqual(len(issues), 2, "국가 충돌로 별도 클러스터여야 한다")
        self.assertEqual(
            [issue["issue_id"] for issue in issues],
            [poisoned_story_id, poisoned_story_id],
            "오염된 story_id 를 그대로 쓰면 두 클러스터가 같은 issue_id 를 갖는다"
            " — 이 상태로 build_issue_pages() 까지 가면 mkdir() 충돌이 난다")

        catalog = [
            {"issue_id": issue["issue_id"],
             "title": issue["representative"]["title_kr"],
             "representative_article": {"hash": issue["representative"]["hash"]}}
            for issue in issues
        ]
        with self.assertRaises(ValueError) as ctx:
            build_data.validate_issue_catalog_ids(catalog)
        self.assertIn(poisoned_story_id, str(ctx.exception))


class CandidateTelemetryTests(unittest.TestCase):
    """후보 계측이 **판정을 바꾸지 않는가**.

    계측을 병합 루프 안에 넣는 순간 위험이 하나 생긴다: 세는 코드가 조용히
    판정을 건드리는 것. 그러면 진단을 켠 회차와 끈 회차의 이슈 묶음이 달라지고,
    "진단만 넣었다"는 말이 거짓이 된다. 그래서 같은 입력을 두 번 돌려 산출물이
    **바이트 단위로 같은지** 본다 — 이 클래스의 첫 테스트가 그 잠금장치다.
    """

    def _cards(self):
        return [
            {"hash": "c1", "briefing_date": "2026-08-01", "article_date": "2026-08-01",
             "title_kr": "한빛 3호기 계속운전 심사 착수", "summary": "원안위가 심사를 시작했다",
             "tags": ["#한빛", "#계속운전"], "topics": ["safety"], "countries": ["KR"]},
            {"hash": "c2", "briefing_date": "2026-08-02", "article_date": "2026-08-02",
             "title_kr": "한빛 3호기 계속운전 심사 본격 진행", "summary": "심사가 이어진다",
             "tags": ["#한빛", "#계속운전"], "topics": ["safety"], "countries": ["KR"]},
            {"hash": "c3", "briefing_date": "2026-08-03", "article_date": "2026-08-03",
             "title_kr": "체코 두코바니 신규 원전 계약 발효", "summary": "계약이 발효됐다",
             "tags": ["#두코바니", "#수출"], "topics": ["export"], "countries": ["CZ"]},
        ]

    def _evidence(self):
        return [
            {"hash": "e1", "article_date": "2026-08-04", "importance": "nice_to_know",
             "title_kr": "한빛 3호기 계속운전 심사 일정 공개", "summary": "일정이 나왔다",
             "tags": ["#한빛", "#계속운전"], "topics": ["safety"], "countries": ["KR"]},
            {"hash": "e2", "article_date": "2026-08-05", "importance": "nice_to_know",
             "title_kr": "두코바니 현지 인허가 절차 진행", "summary": "절차가 진행된다",
             "tags": ["#두코바니", "#수출"], "topics": ["export"], "countries": ["CZ"]},
        ]

    def _run(self, telemetry_on):
        news = self._cards() + self._evidence()
        rows = []
        card = issue_candidate_stats.SearchTelemetry("card") if telemetry_on else None
        evidence = issue_candidate_stats.SearchTelemetry("evidence") if telemetry_on else None
        issues = build_data.cluster_selected_articles(
            news, None, None, None, rows, None, telemetry=card)
        snapshot = build_data.card_cluster_snapshot(issues)
        attached = build_data.attach_evidence_articles(
            news, issues, None, None, None, rows, None, telemetry=evidence)
        build_data.assert_card_clusters_unchanged(snapshot, issues)
        signature = json.dumps(
            {
                "issues": [
                    {"id": issue["issue_id"],
                     "members": [member["hash"] for member in issue["members"]],
                     "evidence": [member["hash"]
                                  for member in issue.get("evidence_members") or []],
                     "matches": issue.get("match_diagnostics")}
                    for issue in issues
                ],
                "attached": attached,
                "candidates": rows,
            },
            ensure_ascii=False, sort_keys=True, default=str)
        return signature, issues, rows, [card, evidence]

    def test_telemetry_does_not_change_a_single_byte_of_the_output(self):
        plain, _, _, _ = self._run(False)
        instrumented, _, rows, _ = self._run(True)
        self.assertTrue(rows or True)
        self.assertEqual(plain, instrumented,
                         "계측을 켜자 이슈 묶음이나 후보 목록이 달라졌다 — "
                         "진단 PR 이 판정을 건드렸다는 뜻이다")

    def test_every_scored_pair_is_counted_exactly_once(self):
        """센 것과 실제로 돈 것이 어긋나면 이 진단 전체를 믿을 수 없다."""
        _, _, _, (card, evidence) = self._run(True)
        for telemetry in (card, evidence):
            summary = telemetry.summary()
            self.assertEqual(summary["pairs_scored"],
                             sum(summary["pair_outcomes"].values()), summary["path"])
            self.assertEqual(
                summary["issue_visits"],
                summary["clusters_compared"] + sum(summary["skipped"].values()),
                f"{summary['path']}: 방문 = 비교 + 건너뜀 이어야 한다")

    def test_the_landing_cluster_is_always_in_the_preselect_table(self):
        """붙은 묶음이 예선 표에 없으면 순위 통계가 통째로 거짓이다."""
        _, _, _, telemetries = self._run(True)
        for telemetry in telemetries:
            self.assertEqual(telemetry.summary()["preselect_rank"]["not_in_table"], 0)

    def test_evidence_precise_search_is_bounded_but_story_identity_is_mandatory(self):
        issues = []
        for index in range(1200):
            member = {
                "hash": f"card-{index}", "article_date": "2026-08-20",
                "briefing_date": "2026-08-20", "title_kr": f"일반 원전 소식 {index}",
                "tags": [], "topics": [], "countries": [],
                "story_id": f"story-{index}",
                "story_id_trust": "canonical", "story_identity_version": 2,
            }
            issues.append({
                "issue_id": f"story-{index}", "first_seen": "2026-08-20",
                "last_seen": "2026-08-20", "representative": member,
                "members": [member], "match_diagnostics": [],
            })
        evidence = {
            "hash": "weak-wording", "article_date": "2026-08-21",
            "title_kr": "표현상 전혀 다른 후속 보도", "importance": "standard",
            "tags": [], "topics": [], "countries": [], "story_id": "story-1199",
            "story_id_trust": "canonical", "story_identity_version": 2,
        }
        telemetry = issue_candidate_stats.SearchTelemetry("evidence")
        attached = build_data.attach_evidence_articles(
            [evidence], issues, telemetry=telemetry)
        summary = telemetry.summary()

        self.assertEqual(attached, 1)
        self.assertEqual(issues[1199]["evidence_members"][0]["hash"], "weak-wording")
        self.assertEqual(summary["index_corpus_total"], 1200)
        self.assertLessEqual(summary["prefilter_scanned"], build_data.EVIDENCE_RETRIEVAL_POOL + 1)
        self.assertLessEqual(summary["issue_visits"], build_data.EVIDENCE_PRESELECT_TOP_N + 1)
        self.assertGreaterEqual(summary["mandatory_shortlisted"], 1)

    def test_stable_story_id_links_weakly_worded_cards_and_legacy_urls_stay_compatible(self):
        cards = [
            {"hash": "old", "briefing_date": "2026-08-10", "article_date": "2026-08-10",
             "title_kr": "현대건설과 테라파워 협력 계약", "story_id": "story-canonical",
             "story_id_source": "history", "story_id_trust": "canonical",
             "story_identity_version": 2, "tags": [], "topics": [], "countries": []},
            {"hash": "new", "briefing_date": "2026-08-17", "article_date": "2026-08-17",
             "title_kr": "차세대 원자로 사업의 후속 소식", "story_id": "story-canonical",
             "story_id_source": "history", "story_id_trust": "canonical",
             "story_identity_version": 2, "tags": [], "topics": [], "countries": []},
        ]
        issues = build_data.cluster_selected_articles(cards)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["issue_id"], "story-canonical")
        self.assertEqual(issues[0]["match_diagnostics"][0]["method"], "story_id")

        legacy = dict(cards[0], hash="legacy", story_id="story-legacy",
                      story_id_source="legacy_hash")
        legacy_issue = build_data.cluster_selected_articles([legacy])[0]
        self.assertEqual(legacy_issue["issue_id"], "issue-legacy")

    def test_fixed_canary_rescues_and_alerts_when_index_recall_regresses(self):
        issues = []
        for index in range(build_data.EVIDENCE_RETRIEVAL_MAX_POSTINGS + 20):
            member = {
                "hash": f"same-{index}", "article_date": "2026-08-20",
                "briefing_date": "2026-08-20", "title_kr": "완전히 동일한 원전 제목",
                "tags": [], "topics": [], "countries": [],
            }
            issues.append({
                "issue_id": f"issue-{index}", "last_seen": "2026-08-20",
                "representative": member, "members": [member], "match_diagnostics": [],
            })
        evidence = {
            "hash": "canary-evidence", "article_date": "2026-08-21",
            "title_kr": "완전히 동일한 원전 제목", "importance": "standard",
            "tags": [], "topics": [], "countries": [],
        }
        telemetry = issue_candidate_stats.SearchTelemetry("evidence")
        attached = build_data.attach_evidence_articles([evidence], issues, telemetry=telemetry)
        summary = telemetry.summary()
        guards = issue_candidate_stats.guardrails({"search_space": [summary]})

        self.assertEqual(attached, 1)
        self.assertGreater(summary["retrieval_canary"]["auto_missed"], 0)
        self.assertIn("issue-candidate:index-auto-recall", {row["id"] for row in guards})

    def test_the_lexical_shadow_score_matches_the_matcher(self):
        """예선 점수는 issue_similarity 의 어휘 점수와 같은 식이어야 한다.

        같은 식이 두 곳에 있으므로 한쪽만 고치면 예선 순위가 조용히 다른 것을
        재게 된다 — 그러면 컷을 그 수치로 정한 다음 PR 이 틀린 값을 쓴다.
        """
        left, right = self._cards()[0], self._cards()[1]
        matched, score, diag = build_data.issue_similarity(left, right)
        self.assertTrue(matched, "픽스처가 병합되지 않으면 이 대조가 의미 없다")
        # matched 경로는 score 를 지문·임베딩으로 끌어올릴 수 있으므로 식으로 비교한다.
        expected = round(
            0.55 * diag["title_ratio"] + 0.25 * diag["token_ratio"] + 0.20 * diag["tag_ratio"], 6)
        self.assertEqual(round(build_data._lexical_score(diag), 6), expected)
        # 안 붙은 쌍에서는 issue_similarity 의 score 와 같아야 한다. 다만 진단값이
        # 이미 소수 넷째 자리에서 반올림돼 있어 최대 1e-4 만큼 어긋날 수 있다 —
        # 순위를 매기는 데는 무해하지만 '완전히 같다'고 적으면 거짓이 된다.
        _, other_score, other = build_data.issue_similarity(self._cards()[0], self._cards()[2])
        self.assertAlmostEqual(build_data._lexical_score(other), other_score, delta=2e-4)

    def test_context_gate_keeps_its_original_triggers(self):
        """`has_review_context` 는 is_review_candidate 안에 있던 식을 이름만 붙여
        꺼낸 것이다. 값이 바뀌면 후보 수가 바뀐다 — 트리거를 하나씩 잠근다."""
        self.assertFalse(build_data.has_review_context({}))
        for field in ({"tag_shared": 1}, {"topic_shared": 1}, {"title_ratio": 0.28},
                      {"token_ratio": 0.16}, {"story_fingerprint_similarity": 0.55}):
            self.assertTrue(build_data.has_review_context(field), field)
        for field in ({"title_ratio": 0.279}, {"token_ratio": 0.159},
                      {"story_fingerprint_similarity": 0.549}):
            self.assertFalse(build_data.has_review_context(field), field)

    def test_pair_outcome_separates_the_four_ways_a_pair_can_fail(self):
        """'후보가 아니다'가 네 가지 사실을 덮고 있었다. 그 넷을 가르는 것이
        임계값을 올릴지 비교를 줄일지를 정하는 재료다."""
        self.assertEqual(
            build_data._pair_outcome(True, {"method": "tags"}, False), "matched:tags")
        self.assertEqual(
            build_data._pair_outcome(False, {"blocked_by": ["country_conflict"]}, False),
            "blocked")
        self.assertEqual(build_data._pair_outcome(False, {"tag_shared": 1}, True), "candidate")
        self.assertEqual(build_data._pair_outcome(False, {}, False), "no_context")
        self.assertEqual(
            build_data._pair_outcome(False, {"tag_shared": 1}, False), "below_threshold")

    def test_the_artifact_ready_block_keeps_its_field_names(self):
        """이 블록은 사람이 grep 하는 자리다. 이름이나 순서가 바뀌면 조용히
        안 잡히고, 그러면 아티팩트가 또 한 번 '없는 줄도 모르는' 상태가 된다."""
        shipped = {
            "review_candidate_total": 32416,
            "review_candidates": [{}] * 5000,
            "review_candidates_truncated": True,
        }
        diagnostics = {"bands": {"review_band_count": 845, "evidence_share": 0.701},
                       "guards": []}
        block = build_data.artifact_ready_block(
            shipped, build_data.AUDIT_FULL_DIR / build_data.AUDIT_FULL_NAME, diagnostics)
        lines = block.splitlines()
        self.assertEqual(lines[0], "[issue_audit] artifact-ready")
        self.assertEqual([line.split("=")[0] for line in lines[1:]],
                         ["full_candidates", "shipped_candidates", "full_size", "truncated",
                          "full_path", "band_0.84_0.92", "evidence_share", "guards"])
        self.assertIn("full_candidates=32416", lines)
        self.assertIn("shipped_candidates=5000", lines)
        self.assertIn("truncated=true", lines)
        self.assertIn("band_0.84_0.92=845", lines)
        # 워크플로의 `path:` 와 **문자 그대로** 대조할 수 있어야 한다.
        self.assertIn("full_path=web/_audit/issue_audit.full.json", lines)

    def test_the_full_path_matches_what_the_workflows_upload(self):
        """블록이 적는 경로와 워크플로가 올리는 경로가 어긋나면 업로드는
        빈손으로 끝나고 `if-no-files-found: ignore` 가 그것을 삼킨다."""
        block = build_data.artifact_ready_block(
            {"review_candidate_total": 0, "review_candidates": []},
            build_data.AUDIT_FULL_DIR / build_data.AUDIT_FULL_NAME, {})
        declared = [line[len("full_path="):] for line in block.splitlines()
                    if line.startswith("full_path=")][0]
        workflows = Path(build_data.ROOT_DIR) / ".github" / "workflows"
        uploaders = 0
        for name in ("daily-brief.yml", "crawl.yml", "deploy-web.yml"):
            lines = (workflows / name).read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if "name: issue-audit-full" not in line:
                    continue
                uploaders += 1
                block = "\n".join(lines[index:index + 5])
                self.assertIn(f"path: {declared}", block, name)
        self.assertEqual(uploaders, 3, "전수 audit 을 올리는 워크플로가 셋이어야 한다")

    def test_the_failure_uploader_is_the_last_step_of_its_job(self):
        """`failure()` 는 **그 시점까지의** 잡 상태를 본다. 업로드가 스모크보다
        앞에 있으면, 배포는 됐는데 화면이 죽은 회차 — 이 스텝을 만든 바로 그
        경우 — 에서 이미 스킵된 뒤다. #42 에서 실제로 그렇게 들어갔다.
        """
        workflows = Path(build_data.ROOT_DIR) / ".github" / "workflows"
        for name in ("crawl.yml", "deploy-web.yml"):
            steps = re.findall(r"^      - name: (.+)$",
                               (workflows / name).read_text(encoding="utf-8"), re.M)
            self.assertEqual(steps[-1], "Upload full issue audit (on failure)",
                             f"{name}: 실패 시 업로드가 잡의 마지막 스텝이 아니다 — "
                             f"뒤 스텝이 깨진 회차에서는 안 걸린다")


class DeployablePayloadTests(unittest.TestCase):
    """배포 산출물이 Cloudflare Pages 의 한계 안에 있는가.

    Pages 는 **파일 하나가 25 MiB** 를 넘으면 배포 전체를 거부한다. 부분 실패가
    아니라 전부 실패다 — 화면도 데이터도 옛것으로 굳고, 라이브만 보면 아무 일도
    없었던 것처럼 보인다. 2026-08-21 06:48 UTC 크롤이 여기 걸려 그날 오후까지
    라이브가 멈춰 있었고, 원인(`issue_audit.json` 27 MiB)은 워크플로 로그를
    열어야만 보였다.

    검사 범위를 `data/*.json` 이 아니라 **`web/public` 전체**로 두는 이유:
    wrangler 는 그 디렉터리를 통째로 올린다. `admin/data` 도 그 안이라
    엣지에서 가려질 뿐 업로드는 된다(라이브에서 /admin/data/merges.json 이
    404 가 아니라 401 인 것이 그 증거). 오디오 mp3 와 폰트도 같은 배에 탄다.
    """

    # Cloudflare Pages 의 실제 한계.
    PAGES_FILE_LIMIT = 25 * 1024 * 1024
    PAGES_FILE_COUNT_LIMIT = 20000
    # 상한에 닿기 전에 말해 주는 선. 80% 를 넘긴 파일은 다음 분기에 넘긴다고 본다.
    WARN_RATIO = 0.8

    @classmethod
    def _deployed_files(cls):
        root = DATA_DIR.parent if DATA_DIR.name == "data" else DATA_DIR
        return [path for path in root.rglob("*") if path.is_file()]

    def test_no_deployed_file_exceeds_the_pages_limit(self):
        """`data/*.json` 만 보면 mp3·폰트·admin 데이터가 사각지대로 남는다."""
        files = self._deployed_files()
        self.assertTrue(files, "배포 대상이 비어 있다 — 빌드가 안 돌았나")
        oversized = sorted(
            ((path.stat().st_size, path) for path in files
             if path.stat().st_size > self.PAGES_FILE_LIMIT),
            reverse=True,
        )
        self.assertEqual(oversized, [], (
            "Cloudflare Pages 파일 상한 25 MiB 초과 — 배포가 통째로 거부된다: "
            + ", ".join(f"{path.name} {size / 1024 / 1024:.1f} MiB"
                        for size, path in oversized)))

    def test_deployed_files_are_not_approaching_the_limit(self):
        """상한에 부딪힌 뒤에 아는 것과 다가가는 중에 아는 것은 다르다.

        2026-08-21 이 전자였다. 실패 메시지는 wrangler 로그 안에만 있었고,
        `issue_audit.json` 이 몇 주에 걸쳐 자라는 동안 아무도 몰랐다.
        """
        warn_at = int(self.PAGES_FILE_LIMIT * self.WARN_RATIO)
        approaching = sorted(
            ((path.stat().st_size, path) for path in self._deployed_files()
             if path.stat().st_size > warn_at),
            reverse=True,
        )
        self.assertEqual(approaching, [], (
            f"Cloudflare 상한 25 MiB 의 {self.WARN_RATIO:.0%} 를 넘겼다 — "
            "지금 줄이지 않으면 곧 배포가 막힌다: "
            + ", ".join(f"{path.name} {size / 1024 / 1024:.1f} MiB"
                        for size, path in approaching)))

    def test_deployed_file_count_is_within_the_pages_limit(self):
        """이슈 상세는 이슈 하나당 파일 하나다 — 파일 수도 자라는 축이다."""
        count = len(self._deployed_files())
        self.assertLess(count, self.PAGES_FILE_COUNT_LIMIT,
                        f"배포 파일 {count}개 — Pages 한 배포 상한 20,000개")

    def test_the_full_audit_dump_is_outside_the_deploy_root(self):
        """전수 덤프가 배포 경로 안으로 들어오면 상한 문제가 그대로 돌아온다.

        `admin/data` 로 옮기는 것도 답이 아니다 — 그것도 `web/public` 안이라
        wrangler 가 올린다. 경로를 문자열로 비교하지 않고 **포함 관계**로 잠근다.
        """
        deploy_root = (DATA_DIR.parent if DATA_DIR.name == "data" else DATA_DIR).resolve()
        full_dir = build_data.AUDIT_FULL_DIR.resolve()
        self.assertNotIn(deploy_root, [full_dir, *full_dir.parents],
                         f"전수 audit({full_dir}) 이 배포 경로({deploy_root}) 안에 있다")

    def test_audit_review_candidates_are_capped(self):
        """상한이 실제로 걸려 있는가. 목록은 점수 내림차순이라 앞이 상위다."""
        audit = json.loads((DATA_DIR / "issue_audit.json").read_text(encoding="utf-8"))
        rows = audit.get("review_candidates") or []
        self.assertLessEqual(len(rows), build_data.AUDIT_REVIEW_CANDIDATE_LIMIT)
        # 자른 뒤에도 '몇 건이었나'는 남아야 한다 — 개수가 조용히 줄면 다음 사람이
        # 후보가 마른 줄 알고 엉뚱한 곳을 판다.
        total = audit.get("review_candidate_total")
        self.assertIsNotNone(total, "review_candidate_total 이 없다")
        self.assertGreaterEqual(total, len(rows))
        # 잘렸다면 나머지가 어디 있는지도 배포본이 말해야 한다. 안 그러면
        # '잘랐다'와 '버렸다'를 배포본만 보고 구분할 수 없다.
        if audit.get("review_candidates_truncated"):
            self.assertEqual(audit.get("review_candidates_full_artifact"),
                             build_data.AUDIT_FULL_NAME)

    def test_the_full_dump_keeps_every_candidate(self):
        """상한은 배포본에만 건다 — 전수 파일에는 하나도 빠지면 안 된다."""
        full_path = build_data.AUDIT_FULL_DIR / build_data.AUDIT_FULL_NAME
        if not full_path.exists():
            self.skipTest("전수 덤프가 없다 — build_data 를 돌리지 않은 환경")
        full = json.loads(full_path.read_text(encoding="utf-8"))
        shipped = json.loads((DATA_DIR / "issue_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(len(full.get("review_candidates") or []),
                         shipped["review_candidate_total"])
        self.assertGreaterEqual(len(full.get("review_candidates") or []),
                                len(shipped.get("review_candidates") or []))
        # 배포본은 전수의 **앞부분**이어야 한다(점수 내림차순 상위).
        head = [row["candidate_id"] for row in (full["review_candidates"] or [])
                ][:len(shipped.get("review_candidates") or [])]
        self.assertEqual([row["candidate_id"] for row in shipped["review_candidates"]], head)

    def test_the_console_window_survives_the_cap(self):
        """콘솔이 보는 '경계선' 창은 상한과 무관하게 그대로여야 한다.

        merges.json 은 회차마다 상위 몇 쌍씩, 합쳐서 최대
        `CONSOLE_BORDERLINE_TOTAL` 쌍만 싣는다. 상한(5,000)이 그보다 훨씬 크므로
        자르기가 콘솔 화면을 바꿔서는 안 된다 — 바뀌면 상한이 너무 낮은 것이다.
        """
        self.assertGreater(build_data.AUDIT_REVIEW_CANDIDATE_LIMIT,
                           build_data.CONSOLE_BORDERLINE_TOTAL * 10)
        audit = json.loads((DATA_DIR / "issue_audit.json").read_text(encoding="utf-8"))
        full = {**audit, "review_candidates": list(audit.get("review_candidates") or [])}
        capped = build_data.shipped_issue_audit(full)
        now = datetime.now(timezone(timedelta(hours=9)))
        news = build_data.load_news_payload(DATA_DIR)
        issues = json.loads((DATA_DIR / "issues.json").read_text(encoding="utf-8"))
        self.assertEqual(
            build_data.build_admin_merges(news, issues, capped, now)["issue"]["borderline"],
            build_data.build_admin_merges(news, issues, full, now)["issue"]["borderline"])

    def test_trimming_does_not_touch_the_original(self):
        """전수는 meta·콘솔 totals 가 세야 한다 — 원본을 깎으면 그 숫자가 거짓말한다."""
        original = {"review_candidates": [{"candidate_score": 1.0}] * 6000, "clusters": []}
        shipped = build_data.shipped_issue_audit(original)
        self.assertEqual(len(original["review_candidates"]), 6000)
        self.assertEqual(len(shipped["review_candidates"]),
                         build_data.AUDIT_REVIEW_CANDIDATE_LIMIT)
        self.assertEqual(shipped["review_candidate_total"], 6000)


class StoryFingerprintMatchTests(unittest.TestCase):
    """지문(story fingerprint)만으로 이슈를 잇는 경로의 계약.

    이 경로는 제목도 태그도 아무 말을 못 했을 때 마지막으로 오는 **가장 약한
    근거**다. 지문은 `dedup.ARTICLE_STORY_PROMPT` 가 story 묶음마다 받아 오는
    자유형 LLM 필드이고, 그것도 '그날 같은 사건인가'를 물어서 받은 것이지
    '2주 전 그 사건의 후속인가'를 물어 받은 것이 아니다.

    2026-08-19 라이브 빌드 실측 — 지문만으로 붙은 11쌍 중 **10쌍이 오병합**:

        『12차 전기본 재정비』 ↔ 『산업부 장관 대미투자 방미』   (제목 0.16, 공통 태그 0)
        『원전 세액공제』 ↔ 『NIETC 지정 중단』 ↔ 『청정에너지 자금』 ↔ 『ORNL 핵융합』
        『산업용 전기요금 차등제』 ↔ 『ESS·무탄소 인프라 전략』

    겹친 것은 예외 없이 나라·기관·`event_family` 셋뿐이었다. 그 셋이 왜 근거가
    못 되는지는 같은 데이터가 말한다 — `event_family` 는 값이 15종뿐이고
    `policy_decision` 하나가 45%, `countries` 는 `south korea` 48%·`usa` 45%.

    그런데도 유사도는 **1.0** 이었다. 유사도를 '양쪽 다 값이 있는 축'에 대해서만
    평균 내는데, `web/build_data` 쪽 별칭표만 프롬프트가 쓰는 복수형 `drivers` 를
    빠뜨려(`("cause", "driver")`) 유일하게 어긋나 있던 원인 축을 한 번도 읽지
    못했기 때문이다. 구체적인 축이 **없을수록 점수가 높아지는** 상태였다.

    그래서 계약은 셋이다.
      ① 축 표는 `story_fingerprint` 한 곳에만 있다(두 매칭기가 같은 것을 본다).
      ② 범위 축(나라·event_family)은 병합을 **끌고 갈 수 없다**. 신원 축
         (행위자·대상·행위·원인) 둘 이상이 겹쳐야 한다.
      ③ 신원 축이 어긋나면 붙지 않는다 — 어긋남은 희석이 아니라 반대 증거다.
    """

    @staticmethod
    def _fingerprint(actors=(), assets=(), drivers=(),
                     event="policy_decision", countries=("South Korea",)):
        return {"countries": list(countries), "actors": list(actors),
                "assets": list(assets), "event_family": event,
                "drivers": list(drivers)}

    def _article(self, article_hash, day, title, tags, fingerprint, countries=("KR",)):
        return {"hash": article_hash, "briefing_date": day, "article_date": day,
                "title_kr": title, "tags": list(tags), "countries": list(countries),
                "story_fingerprint": fingerprint}

    # ---- ① 축 표가 하나인가 -----------------------------------------------------

    def test_both_matchers_read_the_same_axis_table(self):
        """표를 둘로 두면 또 어긋난다 — 실제로 어긋났던 자리다."""
        left = {"story_fingerprint": self._fingerprint(["X"], ["Y"], ["alpha"])}
        right = {"story_fingerprint": self._fingerprint(["X"], ["Y"], ["beta"])}
        web_similarity, web_diagnostics = build_data.story_fingerprint_similarity(left, right)
        brief_similarity, brief_compared, brief_shared = \
            issue_continuity.fingerprint_similarity(left, right)
        self.assertAlmostEqual(web_similarity, brief_similarity, places=2)
        self.assertEqual(web_diagnostics["compared"], brief_compared)
        self.assertEqual(web_diagnostics["shared"], brief_shared)

    def test_the_prompt_field_name_is_the_first_alias(self):
        """별칭만 적고 본명을 빠뜨린 것이 원래 사고다. 본명이 맨 앞이어야 한다."""
        for axis, (keys, _weight) in story_fingerprint.AXES.items():
            self.assertTrue(keys, f"{axis} 축에 키가 없다")
        self.assertEqual(story_fingerprint.AXES["cause"][0][0], "drivers")

    @staticmethod
    def _prompt_fingerprint_contract():
        """`ARTICLE_STORY_PROMPT` 의 예시 JSON 이 약속하는 지문 칸 이름."""
        prompt = dedup.ARTICLE_STORY_PROMPT
        start = prompt.index('"fingerprint": {')
        depth, end = 0, None
        for index in range(prompt.index("{", start), len(prompt)):
            if prompt[index] == "{":
                depth += 1
            elif prompt[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        assert end is not None, "프롬프트에서 fingerprint 블록을 못 찾았다"
        return set(re.findall(r'"(\w+)"\s*:', prompt[start:end]))

    def test_every_axis_has_a_producer_in_the_prompt(self):
        """축 표에 이름만 있고 **내놓는 쪽이 없는 축**을 막는다.

        위 별칭 테스트는 순서만 봤지 그 이름을 누가 만드는지는 안 봤다. 그래서
        `action` 축(`action`·`decision`·`stage`)이 2026-08-21 부터 한 달간
        표에 남아 있었다 — 프롬프트 계약에 그런 칸이 없으므로 발송 이력
        전 기간의 지문 495건에서 **0건**, 지문 쌍 122,265 건에서 비교 0회.

        빈 축은 조용히 기운다: `compared` 에서 빠지므로 `IDENTITY_AXES` 가
        명목 4개·실질 3개가 되고, "신원축 둘 이상"이 사실상 "actors 와 assets
        를 둘 다"로 좁아져 있었다.
        """
        contract = self._prompt_fingerprint_contract()
        for axis, (keys, _weight) in story_fingerprint.AXES.items():
            self.assertIn(
                keys[0], contract,
                f"{axis} 축의 본명 {keys[0]!r} 을 프롬프트가 내놓지 않는다. "
                f"축을 넣기 전에 ARTICLE_STORY_PROMPT 의 계약부터 고칠 것 "
                f"(현재 계약: {sorted(contract)})")

    def test_identity_axes_are_all_real_axes(self):
        """신원 축 목록이 `AXES` 에 없는 이름을 들고 있으면 조용히 무시된다."""
        for axis in story_fingerprint.IDENTITY_AXES + story_fingerprint.SCOPE_AXES:
            self.assertIn(axis, story_fingerprint.AXES, f"{axis} 는 축 표에 없다")

    def test_drivers_is_actually_compared(self):
        """복수형을 못 읽으면 이 축이 통째로 분모에서 빠져 유사도가 1.0 이 된다."""
        left = {"story_fingerprint": self._fingerprint(["X"], [], ["alpha"])}
        right = {"story_fingerprint": self._fingerprint(["X"], [], ["beta"])}
        similarity, diagnostics = build_data.story_fingerprint_similarity(left, right)
        self.assertIn("cause", diagnostics["contested"])
        self.assertLess(similarity, 1.0)

    # ---- ② 범위 축은 병합을 끌고 갈 수 없다 --------------------------------------

    def test_country_and_event_family_alone_do_not_merge(self):
        """나라 + 기관 + policy_decision. 실측 오병합 10건이 전부 이 모양이었다."""
        left = self._article(
            "l", "2026-08-01", "정부, 전력망 확충 종합대책 이달 중 발표", ["#전력망"],
            self._fingerprint(["Ministry of Energy"], [], []))
        right = self._article(
            "r", "2026-08-02", "산업부, 반도체 클러스터 용수 공급 방안 검토", ["#반도체"],
            self._fingerprint(["Ministry of Energy"], [], []))
        matched, _score, diagnostics = build_data.issue_similarity(left, right)
        self.assertEqual(diagnostics["story_fingerprint_similarity"], 1.0,
                         "재현 전제가 깨졌다 — 겹치는 축만 비교되어 유사도가 1.0 이어야 한다")
        self.assertFalse(
            matched,
            f"기관 하나만 겹쳤는데 붙었다: shared={diagnostics['story_fingerprint_shared']}")

    def test_contested_identity_axis_blocks_the_merge(self):
        """원인이 정면으로 다르면 나머지가 다 같아도 다른 사건이다."""
        left = self._article(
            "l", "2026-08-01", "정부, 전력망 확충 종합대책 이달 중 발표", ["#전력망"],
            self._fingerprint(["Ministry of Energy"], ["Power grid"], ["aging grid"]))
        right = self._article(
            "r", "2026-08-02", "산업부, 반도체 클러스터 용수 공급 방안 검토", ["#반도체"],
            self._fingerprint(["Ministry of Energy"], ["Power grid"], ["semiconductor demand"]))
        matched, _score, diagnostics = build_data.issue_similarity(left, right)
        self.assertEqual(diagnostics["story_fingerprint_contested"], ["cause"])
        self.assertFalse(matched, "어긋난 축이 있는데 붙었다")

    # ---- 과교정 방지 -------------------------------------------------------------

    def test_the_same_project_follow_up_still_merges(self):
        """엄격해진 대가로 진짜 후속까지 끊기면 안 된다.

        실측 11쌍 가운데 하나뿐이던 정상 병합(『대미 전략투자 1호 막판 조율』↔
        『대미투자 방미』)의 모양이다 — 제목이 안 닮았고 원인 축을 공유했다.
        """
        left = self._article(
            "l", "2026-08-01", "정부, 해외 전략투자 1호 사업 최종 조율 착수", ["#해외투자"],
            self._fingerprint(["Ministry of Energy"], ["Strategic Fund"], ["investment"]))
        right = self._article(
            "r", "2026-08-03", "장관, 전략투자 협상 위해 이번 주 출국", ["#통상협상"],
            self._fingerprint(["Ministry of Energy"], ["Strategic Fund"],
                              ["investment", "tariff"]))
        matched, _score, diagnostics = build_data.issue_similarity(left, right)
        self.assertLess(diagnostics["title_ratio"], build_data.TITLE_MATCH_RATIO,
                        "재현 전제가 깨졌다 — 제목으로는 안 붙는 쌍이어야 한다")
        self.assertTrue(matched, "같은 사업의 후속이 끊겼다")
        self.assertEqual(diagnostics["method"], "story_fingerprint")

    # ---- ③ 약한 근거는 연쇄하지 못한다 -------------------------------------------

    def _bridge_articles(self):
        """A-B 는 대상을, B-C 는 원인을 공유하지만 A 와 C 는 둘 다 어긋난다.

        가운데 B 가 양쪽 값을 함께 들고 있어 다리가 된다. 국가 충돌
        (`_cluster_country_conflict`)·기각 쌍과 같은 모양의 전이 구멍이다.
        """
        return [
            self._article(
                "A", "2026-08-01", "정부, 노후 송전선 교체 사업 예산 배정 확정", ["#송전"],
                self._fingerprint(["Ministry of Energy"], ["Transmission line"],
                                  ["aging grid"])),
            self._article(
                "B", "2026-08-02", "에너지부, 송전 설비와 저장장치 통합 운영 계획 공개", ["#ESS"],
                self._fingerprint(["Ministry of Energy"], ["Transmission line", "Storage"],
                                  ["aging grid", "output control"])),
            self._article(
                "C", "2026-08-03", "정부, 재생에너지 출력제어 완화 위한 저장장치 보급 확대",
                ["#재생에너지"],
                self._fingerprint(["Ministry of Energy"], ["Storage"], ["output control"])),
        ]

    def test_weak_evidence_does_not_chain_through_a_bridge(self):
        """A-B 와 B-C 가 각각 붙어도, A 와 C 가 다르면 셋을 한 이슈로 만들지 않는다."""
        articles = self._bridge_articles()
        by_hash = {article["hash"]: article for article in articles}
        for left, right in (("A", "B"), ("B", "C")):
            matched, _score, _diag = build_data.issue_similarity(by_hash[left], by_hash[right])
            self.assertTrue(matched, f"재현 전제가 깨졌다 — {left}-{right} 는 붙어야 한다")
        matched_ac, _score, diagnostics = build_data.issue_similarity(by_hash["A"], by_hash["C"])
        self.assertFalse(matched_ac)
        self.assertTrue(diagnostics["story_fingerprint_contested"],
                        "재현 전제가 깨졌다 — A 와 C 는 어긋난 축이 있어야 한다")

        issues = build_data.cluster_selected_articles(articles)
        together = [
            [member["hash"] for member in issue["members"]]
            for issue in issues
            if {"A", "C"} <= {member["hash"] for member in issue["members"]}
        ]
        self.assertEqual(together, [], f"A 와 C 가 B 를 경유해 한 이슈가 됐다: {issues}")

    def test_a_strong_match_still_chains(self):
        """과교정 방지 — 제목·태그로 붙는 A→B→C 후속 연쇄는 그대로 살아 있어야 한다.

        지문 모순을 **모든 경로**에 거부권으로 걸어 보고 되돌렸다(2026-08-19 실측):
        테라파워 국내 협력 12건이 5개로, 체르나보다 저수위 묶음이 2개로 갈렸다.
        하나의 긴 사건 안에서 원인·대상 축은 원래 움직인다.
        """
        articles = [
            self._article(
                "a", "2026-07-01", "월성2호기 계속운전 지역지원 체계 검토",
                ["#월성2호기", "#지역지원"],
                self._fingerprint(["KHNP"], ["Wolsong 2"], ["license renewal"])),
            self._article(
                "b", "2026-07-02", "월성2호기 지역지원 제도와 주민수용성 논의",
                ["#월성2호기", "#지역지원", "#주민수용성"],
                self._fingerprint(["KHNP"], ["Wolsong 2"], ["public acceptance"])),
            self._article(
                "c", "2026-07-03", "월성2호기 주민수용성 확보 위한 상생기금 협의",
                ["#월성2호기", "#주민수용성"],
                self._fingerprint(["KHNP"], ["Wolsong 2"], ["community fund"])),
        ]
        issues = build_data.cluster_selected_articles(articles)
        self.assertEqual(len(issues), 1, f"지문 표현 차이로 정상 후속이 갈렸다: {issues}")
        self.assertEqual([member["hash"] for member in issues[0]["members"]], ["a", "b", "c"])

    def test_manual_approval_beats_the_chain_gate(self):
        """운영 콘솔의 [잇기]는 자동 게이트보다 위다 — 그러라고 만든 파일이다."""
        articles = self._bridge_articles()
        pair = build_data._pair_id
        overrides = {
            "approved": {pair("A", "C"), pair("B", "C")},
            "rejected": set(), "llm_approved": set(), "llm_rejected": set(),
        }
        issues = build_data.cluster_selected_articles(articles, None, None, overrides, [])
        self.assertEqual(len(issues), 1, f"사람이 이으라고 눌렀는데 갈렸다: {issues}")

    def test_a_member_without_a_fingerprint_is_not_a_contradiction(self):
        """지문이 없는 멤버가 섞여 있다고 해서 합류가 막히면 안 된다(없음 ≠ 모순)."""
        article = self._article(
            "x", "2026-08-03", "정부, 저장장치 보급 확대 방안 발표", ["#ESS"],
            self._fingerprint(["Ministry of Energy"], ["Storage"], ["output control"]))
        members = [{"hash": "y", "title_kr": "다른 기사", "tags": [], "countries": ["KR"]}]
        self.assertFalse(build_data._cluster_fingerprint_conflict(article, members))


class GeneratedDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data_dir = DATA_DIR
        cls.news = build_data.load_news_payload(data_dir)
        cls.briefings = build_data.load_briefings_payload(data_dir)
        cls.meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))
        cls.issue_audit = json.loads((data_dir / "issue_audit.json").read_text(encoding="utf-8"))
        cls.insights = json.loads((data_dir / "insights.json").read_text(encoding="utf-8"))
        cls.issue_catalog = json.loads((data_dir / "issues.json").read_text(encoding="utf-8"))
        cls.publications = json.loads((data_dir / "publications.json").read_text(encoding="utf-8"))

    def test_card_slots_never_repeat_the_same_sentence(self):
        """제목 · 달라진 것 · 왜 중요해요 · 다음 확인은 서로 다른 말을 해야 한다.

        의미 중복은 문자열로 못 잡는다(어순·어미만 바꾸면 유사도가 0.32까지
        떨어진다). 여기서 막는 것은 **정확히 같은 문장**뿐이다 — 스펙의
        '먼저 정확히 동일한 문장을 차단하고, 의미 중복은 수동 검토' 그대로다.
        """
        for briefing in self.briefings:
            for issue in briefing.get("issues") or []:
                slots = {
                    "title": issue.get("title"),
                    "change_display": issue.get("change_display"),
                    "card_why": issue.get("card_why"),
                    "open_question": issue.get("open_question"),
                }
                seen: dict[str, str] = {}
                for name, text in slots.items():
                    text = str(text or "").strip()
                    if len(text) < 20:
                        continue
                    self.assertNotIn(
                        text, seen,
                        f"{briefing['date']} {issue.get('issue_id')}: "
                        f"{seen.get(text)} 와 {name} 이 같은 문장이다",
                    )
                    seen[text] = name

    def test_card_why_is_a_single_build_owned_field(self):
        """화면이 or 폴백을 쌓으면 역할 분리 계약이 두 곳으로 흩어진다."""
        rows = [row for briefing in self.briefings for row in (briefing.get("issues") or [])]
        rows += self.issue_catalog
        self.assertTrue(rows)
        for row in rows:
            self.assertIn("card_why", row, f"{row.get('issue_id')} 에 card_why 가 없다")
            self.assertIn("change_display", row)

    def test_every_delivered_article_is_represented_once_in_its_briefing(self):
        """편집자가 내린 이슈는 빼고 센다.

        `selection_overrides.json` 의 `hide_from_today` 는 문서화된 편집 도구다
        ("GitHub 웹에서 직접 편집하면 다음 빌드부터 반영된다"). 그런데 이 검사가
        발송분과 화면분을 1:1 로 못 박고 있어서 **그 도구를 쓰면 빌드가 깨졌다** —
        2026-08-11 에 실제로 그랬다(날조 카드 하나를 내리자 16 != 17). 배포 경로에
        데이터 조건이 사는 것을 라운드 5 에서 두 번 걷어냈는데 여기 하나가 더 있었다.
        """
        # demote_only 는 순위만 내리고 기사를 남긴다 — 빌드처럼 숨김만 뺀다.
        hidden = {key for key, action in build_data.load_selection_overrides()["demote"].items()
                  if action == build_data.HIDE_ACTION}
        for briefing in self.briefings:
            delivered = [article for article in self.news
                         if article.get("briefing_date") == briefing["date"]]
            expected = sum(1 for article in delivered
                           if (article.get("hash", "")[:8], briefing["date"]) not in hidden)
            current = sum(issue["current_article_count"] for issue in briefing["issues"])
            self.assertEqual(briefing["article_count"], expected)
            self.assertEqual(current, expected)

    def test_global_issue_catalog_contains_each_delivered_article_once(self):
        delivered_hashes = [article["hash"] for article in self.news if article.get("briefing_date")]
        catalog_hashes = [
            article["hash"]
            for issue in self.issue_catalog
            for article in issue["related_articles"]
            if article.get("member_role") == "card"
        ]
        evidence_hashes = [
            article["hash"]
            for issue in self.issue_catalog
            for article in issue["related_articles"]
            if article.get("member_role") == "evidence"
        ]
        self.assertEqual(len(self.issue_catalog), self.meta["issue_catalog_total"])
        self.assertEqual(len({issue["issue_id"] for issue in self.issue_catalog}), len(self.issue_catalog))
        self.assertCountEqual(catalog_hashes, delivered_hashes)
        self.assertEqual(len(catalog_hashes), len(set(catalog_hashes)))
        self.assertTrue(evidence_hashes)
        self.assertFalse(set(evidence_hashes) & set(delivered_hashes))
        self.assertEqual(len(evidence_hashes), len(set(evidence_hashes)))

    def test_no_issue_detail_comes_from_an_evidence_article(self):
        """실제 빌드에서도 '관련 기사 내용'이 근거 기사 본문이면 안 된다.

        단위 테스트는 호출부 하나를 잠그고, 이 검사는 결과물을 잠근다 — 2026-08-22
        라이브 사고(『제12차 전력수급기본계획』 상세에 『산업용 전기요금 지역별
        차등제』 본문)는 데이터에서만 보이는 조합이었다.
        """
        emits_hash = any("detail_source_hash" in issue for issue in self.issue_catalog)
        for issue in self.issue_catalog:
            detail = str(issue.get("detail") or "").strip()
            source = str(issue.get("detail_source") or "").strip()
            if not detail:
                self.assertEqual(source, "", f"{issue['issue_id']}: 본문 없이 출처만 있다")
                continue
            cards = [a for a in issue["related_articles"]
                     if a.get("member_role") != "evidence"]
            evidence = [a for a in issue["related_articles"]
                        if a.get("member_role") == "evidence"]
            self.assertIn(
                detail, [str(a.get("detail") or "").strip() for a in cards],
                f"{issue['issue_id']}: 요지가 카드 멤버의 것이 아니다 (출처 {source!r})",
            )
            # 출처는 **해시로** 되묻는다. 제목으로 비교하면 같은 제목을 받은 다른
            # 기사가 근거 쪽에 있을 때 멀쩡한 빌드를 막는다 — 2026-09-15 배포가
            # 그렇게 멈췄고, 그때 카드와 근거의 해시는 하나도 겹치지 않았다.
            source_hash = str(issue.get("detail_source_hash") or "").strip()
            # 빌드가 이 필드를 내보내기 시작한 뒤로는 **짝이 반드시 있어야** 한다.
            # 그러지 않으면 필드가 사라진 날 이 검사가 조용히 아무 일도 안 하게 된다
            # (옛 산출물로 돌릴 때만 통째로 건너뛴다).
            if source and emits_hash:
                self.assertTrue(source_hash,
                                f"{issue['issue_id']}: 출처는 있는데 신원이 없다 — {source!r}")
            if source and source_hash:
                self.assertNotIn(
                    source_hash, [str(a.get("hash") or "") for a in evidence],
                    f"{issue['issue_id']}: 요지 출처가 근거 기사다 — {source!r}",
                )
                self.assertIn(
                    source_hash, [str(a.get("hash") or "") for a in cards],
                    f"{issue['issue_id']}: 요지 출처가 이 이슈의 카드가 아니다 — {source!r}",
                )

    def test_p1_keeps_the_p0_latest_briefing_and_weekly_order(self):
        baseline = json.loads((ROOT / "tests" / "p0_baseline_2026-08-08.json").read_text(encoding="utf-8"))
        # 날짜별 파일은 사람이 검토한 P0 감사 기록이다. 자동 회귀 가드는 매 빌드에서
        # P1 직전·직후 스냅샷을 직접 비교하므로 수집 데이터가 갱신되어도 같은 입력
        # 세대의 카드 순서·소속·대표 제목 변경을 놓치지 않는다.
        for key in ("date", "issue_ids", "cards", "weekly_mover_ids"):
            self.assertIn(key, baseline)
        guard = self.meta["p1_regression"]
        self.assertTrue(guard["passed"])
        self.assertEqual(guard["definition_version"], "same-run-card-cluster-v1")
        self.assertEqual(guard["card_count"], self.meta["issue_catalog_total"])
        self.assertRegex(guard["signature"], r"^[0-9a-f]{16}$")

    def test_every_issue_card_carries_a_verification_state(self):
        for rows in [issue for briefing in self.briefings for issue in briefing["issues"]], self.issue_catalog:
            for issue in rows:
                state = issue["verification"]
                self.assertIn(state["status"], build_data.VERIFICATION_LABELS)
                self.assertEqual(state["label"], build_data.VERIFICATION_LABELS[state["status"]])
                self.assertTrue(state["checked_at"])
                self.assertLessEqual(
                    state["official_source_count"] + state["independent_source_count"],
                    state["source_count"],
                )
                if state["status"] == "corroborated":
                    self.assertGreaterEqual(state["independent_source_count"], 2)
                if state["status"] == "unverified":
                    self.assertEqual(state["official_source_count"], 0)
                    self.assertEqual(state["independent_source_count"], 0)

    def test_headlines_and_change_lines_stay_within_limits(self):
        for briefing in self.briefings:
            self.assertLessEqual(len(briefing["headline"]), build_data.HEADLINE_LIMIT)
            self.assertNotIn("→", briefing["headline"])
            for issue in briefing["issues"]:
                self.assertLessEqual(len(issue["latest_change"]), build_data.CHANGE_LINE_LIMIT + 1)

    def test_latest_briefing_keeps_previous_day_articles(self):
        latest = self.briefings[0]
        # 0건인 날은 물어볼 기사가 없다. 여기서 그냥 assert 하면 '조용한 날'과
        # '전날 기사를 잃어버린 날'이 같은 실패로 보이고, 그날 배포가 막힌다
        # (2026-08-16 deploy-web 실패). 0건이 정상 상태라는 건 선정 하한과
        # render_smoke 가 이미 세운 계약이다.
        if not latest["issues"]:
            self.skipTest(f"{latest['date']} 는 선정 0건 — 이 검사의 대상이 아니다")
        articles = [
            article
            for issue in latest["issues"]
            for article in issue["related_articles"]
            if article.get("briefing_date") == latest["date"]
        ]
        self.assertTrue(any(article["article_date"] < latest["date"] for article in articles))

    def test_selection_reasons_are_short(self):
        for briefing in self.briefings:
            for issue in briefing["issues"]:
                self.assertLessEqual(len(issue["selection_reasons"]), 2)

    def test_local_taxonomy_enables_prototype_trend(self):
        self.assertEqual(self.meta["taxonomy_version"], "topic-v1-country-scope-v2")
        self.assertGreaterEqual(self.meta["topic_coverage"], 0.9)
        self.assertGreaterEqual(self.meta["country_coverage"], 0.9)
        self.assertTrue(self.meta["trend_ready"])

    def test_topic_coverage_measures_curated_articles_only(self):
        """분류율은 큐레이션을 받은 기사에 대해서만 잰다.

        2026-08-06: 429(RPM)로 한 배치가 통째로 미큐레이션 상태로 들어와 표시
        393건 중 무분류 41건이 됐고 topic_coverage 0.8957 로 배포가 막혔다.
        그런데 41건 중 37건은 큐레이션을 아예 못 받은 fallback 껍데기였고 진짜
        분류 실패는 4건이었다. 분모에 섞으면 큐레이션 장애가 분류기 버그로 읽힌다.
        """
        curated = [item for item in self.news if item.get("curated")]
        self.assertTrue(curated, "큐레이션된 기사가 하나도 없다")
        expected = sum(1 for item in curated if item["topics"]) / len(curated)
        self.assertAlmostEqual(self.meta["topic_coverage"], round(expected, 4), places=4)

    def test_uncurated_articles_are_counted_not_hidden(self):
        """미큐레이션은 분모에서 빼되 **센다**. 안 세면 조용히 사라진다."""
        self.assertIn("uncurated_count", self.meta)
        actual = sum(1 for item in self.news if not item.get("curated"))
        self.assertEqual(self.meta["uncurated_count"], actual)

    def test_issue_rows_expose_topics_for_filtering(self):
        classified = [
            issue
            for briefing in self.briefings
            for issue in briefing["issues"]
            if issue.get("topics")
        ]
        self.assertGreater(len(classified), 0)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_compact_flow_and_search_controls_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="globalSearchOpen"', html)
        self.assertIn('id="globalSearchDialog"', html)
        self.assertIn('id="topicSel"', html)
        # 흐름 카드의 제목은 이슈(사건) 제목이고, 클릭하면 상세로 간다.
        # 키워드 단위 해석 문장을 쓰면 한 사건이 키워드 수만큼 반복된다.
        self.assertIn('data-issue-id="${esc(item.issue_id)}"', script)
        self.assertIn("weekly_movers", script)
        self.assertIn('class="flow-keyword"', script)
        self.assertIn('class="event-block"', script)
        self.assertIn('event.key === "/"', script)

    def test_flow_takeaways_are_complete_sentences(self):
        takeaways = [item.get("takeaway", "") for item in self.insights.get("items", [])]
        self.assertTrue(takeaways)
        self.assertTrue(all(text.endswith((".", "!", "?")) for text in takeaways))
        self.assertTrue(all(not text.endswith("…") for text in takeaways))

    def test_featured_flows_cover_domestic_and_overseas_without_blind_top_three(self):
        featured = self.insights.get("featured_items", [])
        self.assertEqual(self.insights["selection_method"], "signal-region-evidence-diversity-v2-deduped")
        self.assertEqual(len(featured), 3)
        regions = {region for item in featured for region in item.get("evidence_regions", [])}
        self.assertIn("국내", regions)
        self.assertIn("해외", regions)
        self.assertTrue(all(item.get("region_scope") for item in featured))
        self.assertTrue(all(
            all(evidence.get("region") in {"국내", "해외"} for evidence in item.get("evidence", []))
            for item in featured
        ))

    def test_explanatory_copy_is_removed(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        combined = html + script
        self.assertNotIn("뉴스를 기사보다 이슈 단위로 읽습니다", combined)
        self.assertNotIn("발행일이 아니라 이 브리핑에서 다룬 사안을 기준으로 묶었습니다", combined)

    def test_search_scope_and_balanced_region_stats_are_explicit(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn("기관, 호기, 주제로 검색", html)
        # 수집 규모·신선도 지표는 상태 스트립 한 곳에서만 말한다
        # (히어로의 '데이터 상태' 정의 목록은 같은 값을 되풀이해 제거했다).
        self.assertIn("마지막 수집", script)
        self.assertIn("1차 출처", script)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_p1_copy_overlines_and_card_hierarchy(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        combined = html + script

        for phrase in (
            "프로토타입", "DAILY ISSUE BRIEF", "ISSUE TRACKER", "ISSUE ARCHIVE",
            "WEEKLY SIGNALS", "TOP 3", "ISSUE TIMELINE", "필터 초기화",
        ):
            self.assertNotIn(phrase, combined)
        overlines = {
            label.strip()
            for label in re.findall(r'<p class="eyebrow(?: dark)?">([A-Z ]+)', html)
        }
        self.assertEqual(overlines, {"TODAY", "THIS WEEK"})
        self.assertIn("원자력 정책·산업 이슈 트래커", html)
        # 4주 주제 변화는 흐름 탭이 주인이다 — 오늘 화면에 같은 표를 두면 같은
        # 숫자가 두 탭에 뜬다. 오늘은 '무슨 일', 흐름은 '어느 방향'.
        self.assertNotIn('id="homeTopicFlow"', html)
        self.assertIn('id="trendTopicFlowRows"', html)
        self.assertIn("Nuclens는 제목·요약·출처 링크만 제공합니다.", html)
        self.assertIn("분석 기간 ${dateLabel(start)}–${dateLabel(end)}", script)
        self.assertIn("중복 제거 적용 · 원본 ${articleCount}건 → 연결 이슈 ${issueCount}개", script)

        issue_card = script.split("function issueCard", 1)[1].split("function renderBriefingSidebar", 1)[0]
        self.assertIn("verificationBadge(issue)", issue_card)
        # 근거 줄은 '타임라인 N' 버튼과 같은 숫자를 반복해 제거했다. 출처 구성은
        # 상세에만 남는다.
        self.assertNotIn("issueEvidenceText(issue)", issue_card)
        # '변화' 줄(= 직전 브리핑 문장)도 뺐다. 사용자 지적(2026-08-05):
        # "직전 브리핑 내용이 왜 들어가, 그럴거면 그 전꺼를 보겠지 당연히."
        # 카드가 답할 것은 '이 뉴스가 무슨 뜻인가'다 — 그 자리는 issue_insight 가
        # 이슈 타임라인으로 채운다. 지난 문장은 상세의 사건 타임라인에 그대로 있다.
        self.assertNotIn('class="issue-change"', issue_card)
        self.assertNotIn('class="issue-meaning"', issue_card)
        self.assertNotIn('class="topic-row"', issue_card)
        self.assertNotIn('class="reason-row"', issue_card)
        for tone in ("importance-high", "importance-updated", "importance-standard"):
            self.assertIn(f".issue-card.{tone}", style)

    def test_issue_detail_dialog_and_url_state_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="issueDialog"', html)
        self.assertIn('id="issueDialogContent"', html)
        self.assertIn("function openIssueDialog", script)
        self.assertIn("const ISSUE_ROUTE", script)
        self.assertIn("function issuePath", script)
        self.assertIn('return `/issue/${encodeURIComponent(issueId)}`;', script)
        # 쿼리 주소는 **별도 레인 이슈(해외 AI·신규원전 공론화)에만** 쓴다 — 그쪽엔
        # /issue/<id>/ 정적 페이지가 없어 경로를 쓰면 새로고침이 404 다. 메인 이슈는 여전히
        # 경로 주소다. 쿼리를 다는 자리는 여전히 한 곳이고, 그 판정이 두 레인을 다 덮는다.
        self.assertEqual(script.count('params.set("issue", state.issueId)'), 1)
        self.assertIn('if (state.issueId && isLaneIssueId(state.issueId)) params.set("issue", state.issueId);', script)
        self.assertIn('function isLaneIssueId(issueId) { return isAiIssueId(issueId) || isDlIssueId(issueId) || isSfIssueId(issueId); }', script)
        self.assertIn('state.issueId && state.view !== "trend" && !isLaneIssueId(state.issueId)', script)
        self.assertIn('class="issue-detail-button"', script)
        self.assertIn('id="issueDialogTitle" tabindex="-1"', script)
        self.assertIn('class="dialog-meaning"', script)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_latest_issue_detail_uses_one_canonical_record_across_entry_paths(self):
        """검색·오늘·탐색에서 같은 issue_id를 열면 최신 누적 근거가 같아야 한다."""
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        resolver = script.split("function currentIssueById", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("const catalogIssue", resolver)
        self.assertIn("latest_briefing_date", resolver)
        self.assertIn("return catalogIssue || briefingIssue", resolver)
        display = script.split("function briefingIssuesForDisplay", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("state.issues.find", display)
        render = script.split("function renderBriefing()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("briefingIssuesForDisplay(briefing).filter", render)

    def test_skip_link_moves_keyboard_focus_to_main(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('<main id="main" class="wrap page-shell" tabindex="-1">', html)
        binding = script.split("function bind()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('document.querySelector(".skip-link")', binding)
        self.assertIn('main.focus({ preventScroll: true })', binding)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_audio_brief_player_is_wired(self):
        """오디오 브리핑 — 마크업·배속·비치명 로드·날짜 대조가 맞물려 있는지.

        음원은 1.0x 원본 하나뿐이고 배속은 playbackRate 가 맡는다(2026-08-04
        박제: 출근길 청취). audio/audio.json 이 없으면 플레이어만 숨어야 한다
        — publications 와 같은 비치명 계약.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        for element_id in ("audioBrief", "audioToggle", "audioRates", "audioTime", "audioEl"):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn('loadRootJSON("audio/audio.json", true)', script)
        self.assertIn("const AUDIO_RATES = [1, 1.25, 1.5, 2]", script)
        self.assertIn("nuclens-audio-rate", script)
        self.assertIn("playbackRate", script)
        # 배속은 순환 버튼이 아니라 선택지 전부 펼친 세그먼트(사용자 피드백 8/5)
        for rate in ("1", "1.25", "1.5", "2"):
            self.assertIn(f'data-rate="{rate}"', html)
        self.assertIn("syncAudioRateButtons", script)
        # 날짜가 다른 브리핑에서는 숨는다 — renderBriefing 모든 경로에서 판정.
        # audio v2 에서 판정 자리가 renderAudioBrief 본문에서 audioVariantsFor 로
        # 내려갔다. variant 를 고르는 유일한 입구라 여기서 막으면 fast·expert 양쪽과
        # 실패 fallback 경로까지 한 번에 덮인다.
        self.assertIn("renderAudioBrief(briefing)", script)
        self.assertIn("meta.date !== briefing.date) return {}", script)
        self.assertIn("const variants = audioVariantsFor(briefing)", script)
        # 모바일이 본 무대 — hero-actions 처럼 숨기지 말고 44px 터치 타깃
        self.assertIn(".hero-audio button { min-height: 44px; }", style)
        self.assertNotIn(".hero-audio { display: none", style)

    def test_change_text_speaks_only_confirmed_transitions(self):
        """카드·상세·복사의 단일 접점(issueChangeText)은 확인된 전이(change_log)만 읽는다.

        2026-09-24 결정: 즉석 요약 비교(latest_change·change_display)는 무엇이 달라졌는지
        확인한 적이 없는 문장이라, 보고서의 (변화) 칸으로 옮겨지면 사고다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        body = script[script.index("function issueChangeText("):]
        body = body[:body.index("\n}\n")]
        self.assertIn("confirmedChange(issue)", body)
        self.assertNotIn("latest_change", body)
        self.assertNotIn("change_display", body)
        weekly = script[script.index("function weeklyChangedIssues("):]
        weekly = weekly[:weekly.index("\n}\n")]
        self.assertNotIn("latest_change", weekly)

    def test_p3_issue_pages_have_unique_open_graph_metadata(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        root_html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        issues = json.loads((DATA_DIR / "issues.json").read_text(encoding="utf-8"))
        issue_root = ROOT / "public" / "issue"
        pages = list(issue_root.glob("*/index.html"))
        # 페이지 수는 더 이상 카탈로그 수와 같지 않다(2026-09-12). 원장이 기억하는
        # 보관 이슈와 이동한 옛 id 도 여기에 선다 — 그것이 원장의 목적이다.
        # 잠글 것은 '같은 수'가 아니라 **카탈로그의 모든 이슈가 자기 페이지를
        # 갖는가**이고, 그건 아래 루프가 이슈별로 확인한다.
        self.assertGreaterEqual(len(pages), len(issues))
        self.assertIn('href="/style.css"', root_html)
        self.assertIn('src="/app.js"', root_html)
        self.assertIn('dataBase: "/data"', script)
        # DATA_ORIGIN 은 V2 에서 빈 값이다(안전 전용 V3 만 V2 주소를 쓴다).
        self.assertIn('fetch(`${DATA_ORIGIN}/data/${name}`', script)
        self.assertIn("new URL(issuePath(issueId), location.origin)", script)
        for issue in issues:
            page = issue_root / issue["issue_id"] / "index.html"
            self.assertTrue(page.exists(), issue["issue_id"])
            page_html = page.read_text(encoding="utf-8")
            issue_url = f'https://nuclens-v2.pages.dev/issue/{issue["issue_id"]}'
            self.assertIn(f'<link rel="canonical" href="{issue_url}">', page_html)
            self.assertIn(f'<meta property="og:url" content="{issue_url}">', page_html)
            self.assertIn('<meta property="og:type" content="article">', page_html)
            self.assertIn(f'<title>{html_escape(issue["title"])} | Nuclens</title>', page_html)
            self.assertIn('type="application/ld+json"', page_html)

    def test_p4_brief_pages_have_unique_open_graph_metadata_and_boot_date(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        briefings = build_data.load_briefings_payload(DATA_DIR)
        brief_root = ROOT / "public" / "brief"
        pages = list(brief_root.glob("*/index.html"))
        self.assertEqual(len(pages), len(briefings))
        self.assertIn("const BRIEF_ROUTE", script)
        self.assertIn("briefDateFromLocation() || params.get(\"date\")", script)
        for briefing in briefings:
            day = briefing["date"]
            page = brief_root / day / "index.html"
            self.assertTrue(page.exists(), day)
            page_html = page.read_text(encoding="utf-8")
            brief_url = f"https://nuclens-v2.pages.dev/brief/{day}"
            self.assertIn(f'<link rel="canonical" href="{brief_url}">', page_html)
            self.assertIn(f'<meta property="og:url" content="{brief_url}">', page_html)
            self.assertIn('<meta property="og:type" content="article">', page_html)
            self.assertIn('"@type":"Report"', page_html)
            self.assertIn('content="noindex,nofollow"', page_html)

    def test_global_issue_search_view_and_url_filters_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        for element_id in (
            "view-search", "globalSearch", "archiveRegion", "archiveTopic",
            "archiveVerification", "archiveIssueList", "archiveMore",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn('data-view="search"', html)
        self.assertIn("function renderArchiveSearch", script)
        self.assertIn('params.set("q", state.archiveQuery)', script)
        self.assertIn('loadJSON("issues.json")', script)

    def test_manifest_loading_and_operation_status_ui_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="systemStatus"', html)
        self.assertIn("async function initializeDataBase", script)
        self.assertIn('loadRootJSON("manifest.json", true)', script)
        manifest = json.loads((DATA_ROOT / "manifest.json").read_text(encoding="utf-8"))
        status = json.loads((DATA_ROOT / "status.json").read_text(encoding="utf-8"))
        meta = json.loads((DATA_ROOT / "meta.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["generation_id"])
        self.assertEqual(manifest["generation_id"], status["generation_id"])
        self.assertEqual(manifest["generation_id"], meta["generation_id"])

    def test_initial_data_connection_recovers_without_manual_reload(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn("initRetryCount <= 5", script)
        self.assertIn("window.setTimeout(init, delay)", script)
        self.assertIn('id="retryInit"', script)
        self.assertIn('window.addEventListener("online"', script)
        self.assertIn("if (appReady || initLoading) return", script)
        self.assertIn("function renderSystemStatus", script)
        self.assertIn("window.setInterval(checkForNewGeneration, 60000)", script)

    def test_ongoing_issues_expose_tracking_metadata(self):
        briefings = build_data.load_briefings_payload(DATA_DIR)
        ongoing = [issue for briefing in briefings for issue in briefing["issues"] if issue["status"] == "ongoing"]
        self.assertTrue(ongoing)
        self.assertTrue(all(issue["tracked_briefings"] >= 2 for issue in ongoing))
        self.assertTrue(all(issue["previous_article_count"] >= 1 for issue in ongoing))
        # 변화 문장은 요약을 되풀이할 때 비워진다. 남아 있으면 완결문이어야 한다.
        self.assertTrue(any(issue["latest_change"] for issue in ongoing))
        self.assertTrue(
            all(issue["latest_change"].endswith((".", "!", "?")) for issue in ongoing if issue["latest_change"])
        )

    def test_issue_detail_timeline_contains_every_linked_article(self):
        for briefing in self.briefings:
            for issue in briefing["issues"]:
                self.assertEqual(len(issue["related_articles"]), issue["article_count"])

    def test_issue_matching_audit_is_generated(self):
        self.assertEqual(self.meta["issue_matching_version"], "hybrid-review-v4")
        self.assertIn("embedding_cache_entries", self.meta)
        self.assertGreater(self.meta["embedding_selected_count"], 0)
        self.assertGreaterEqual(self.meta["embedding_selected_coverage"], 0.95)
        self.assertIn("remote_embedding_selected_count", self.meta)
        self.assertEqual(self.issue_audit["matching_version"], "hybrid-review-v4")
        self.assertTrue(self.issue_audit["review_candidates"])
        self.assertTrue(all(row["review_state"] == "pending" for row in self.issue_audit["review_candidates"]))
        self.assertTrue(self.issue_audit["clusters"])
        self.assertTrue(all(cluster["matches"] for cluster in self.issue_audit["clusters"]))

    @unittest.skipIf(SKIP_DATA_GATES, "배포 경로에서는 데이터 지표를 게이트로 쓰지 않는다")
    def test_tracking_rate_meets_target(self):
        """이슈 추적률 게이트. **배포가 아니라 데이터 품질을 보는 자리다.**

        원격 Gemini 임베딩이 있는 빌드에만 적용한다 — 로컬 폴백 벡터는 병합이
        보수적이라 구조적으로 낮게 나온다(환경 차이지 코드 결함이 아니다).

        **최신 브리핑 하나가 아니라 최근 7회차 누적으로 잰다.** 2026-08-03 에
        하루치로 재던 이 게이트가 0.125 로 죽었는데, 같은 날 17일 전부를 재보니
        8일이 0.000 이고 ≥0.20 은 10일(59%)에서 실패했다. 분모가 이슈 8개라
        1건 차이로 0.125 씩 튄다 — 그 값은 병합기가 아니라 **그날 뉴스가 한산했나**
        를 말한다. 누적 7일 0.193 / 14일 0.120 이 병합기의 실제 성질이다.

        임계값 0.20 은 그대로다. 내려 통과시키지 말 것 — 그러면 신호가 사라진다.
        올려야 할 것은 지표지 기준선이 아니다.
        """
        if not self.meta.get("remote_embedding_selected_count", 0):
            self.skipTest("로컬 폴백 벡터 빌드 — 추적률 기준 적용 대상이 아니다")
        if self.meta.get("tracking_window_briefings", 0) < build_data.TRACKING_WINDOW_BRIEFINGS:
            self.skipTest("브리핑 회차가 창보다 적다 — 누적 분모가 안 만들어진다")
        self.assertGreaterEqual(self.meta["tracking_window_rate"], 0.20)

    def test_tracking_window_is_wide_enough_to_be_a_signal(self):
        """게이트가 다시 하루치로 좁아지지 않게 잠근다.

        분모가 작으면 이 지표는 병합기가 아니라 그날 뉴스량을 재게 된다.
        """
        self.assertGreaterEqual(build_data.TRACKING_WINDOW_BRIEFINGS, 7)
        if self.meta.get("tracking_window_briefings", 0) < build_data.TRACKING_WINDOW_BRIEFINGS:
            self.skipTest("브리핑 회차가 창보다 적다")
        self.assertGreaterEqual(self.meta["tracking_window_issue_count"], 30)
        self.assertEqual(
            self.meta["tracking_window_rate"],
            round(
                self.meta["tracking_window_tracked_issue_count"]
                / self.meta["tracking_window_issue_count"], 4
            ),
        )

    def test_atlas_readiness_is_measured_not_asserted(self):
        """이슈 지도 착수 조건을 계기판으로 싣는다.

        **값을 게이트로 걸지 않는다.** 오늘(2026-08-03) 추적률을 배포 게이트로 썼다가
        뉴스가 한산한 날 CSS 오타 수정까지 막힌 일이 있었다. 여기서 검사하는 것은
        '배관이 붙어 있는가'지 '수치가 목표에 닿았는가'가 아니다 — 후자는
        meta.atlas_readiness 를 사람이 읽고 판단한다.
        """
        atlas = self.meta["atlas_readiness"]
        self.assertEqual(atlas["definition_version"], "card-evidence-v2")
        self.assertEqual(atlas["metric_basis"]["state_sort_briefing_count"], "card_members")
        self.assertEqual(atlas["metric_basis"]["related_articles_verification"], "card_plus_evidence_members")
        self.assertIn("multi_card_article_rate", atlas)
        self.assertIn("multi_evidence_article_rate", atlas)
        self.assertEqual(atlas["issue_total"], self.meta["issue_catalog_total"])
        self.assertEqual(
            set(atlas["node_counts"]),
            {name for name, _ in build_data.ATLAS_NODES},
        )
        self.assertEqual(set(atlas["node_rates"]), set(atlas["node_counts"]))
        for name, count in atlas["node_counts"].items():
            self.assertLessEqual(count, atlas["issue_total"], name)
        self.assertLessEqual(atlas["full_path_issues"], atlas["three_plus_issues"])
        # ready 는 blocking_nodes 의 반대말이어야 한다 — 둘이 어긋나면 계기판이 거짓말
        self.assertEqual(atlas["ready"], not atlas["blocking_nodes"])

    def test_atlas_blocking_nodes_match_the_documented_thresholds(self):
        """문턱을 조용히 낮춰서 '착수 가능'을 만들지 못하게 잠근다.

        PHASE_PLAN §S4 가 착수 판단을 open_question·related_articles 두 값으로
        못박았다. 여기 숫자를 고치려면 그 문서도 같이 고쳐야 한다.
        """
        self.assertGreaterEqual(build_data.ATLAS_MIN_OPEN_QUESTION, 1)
        self.assertGreaterEqual(build_data.ATLAS_MIN_RELATED_RATE, 0.20)
        atlas = self.meta["atlas_readiness"]
        expected = []
        if atlas["node_counts"]["open_question"] < build_data.ATLAS_MIN_OPEN_QUESTION:
            expected.append("open_question")
        if atlas["node_rates"]["related_articles"] < build_data.ATLAS_MIN_RELATED_RATE:
            expected.append("related_articles")
        self.assertEqual(atlas["blocking_nodes"], expected)

    def test_candidate_diagnostics_ride_along_with_the_shipped_audit(self):
        """잘린 목록만 보는 사람도 **전수 기준 분포**는 볼 수 있어야 한다.

        배포본은 점수 상위 5,000건만 싣고 그 절단선이 코사인 0.8153 이라
        (2026-08-21 실측), 목록만 보면 후보의 84.6% 가 안 보인다. 진단은 자르기
        전에 세므로 여기 실린 합계는 `review_candidate_total` 과 같아야 한다.
        """
        diagnostics = self.issue_audit.get("candidate_diagnostics")
        self.assertIsInstance(diagnostics, dict, "candidate_diagnostics 가 없다")
        self.assertEqual(diagnostics["definition_version"], "candidate-telemetry-v1")
        bands = diagnostics["bands"]
        total = self.issue_audit["review_candidate_total"]
        self.assertEqual(bands["total"], total, "진단이 자른 뒤의 수를 세고 있다")
        self.assertEqual(sum(row["count"] for row in bands["by_band"]), total)
        self.assertEqual(sum(bands["by_origin"].values()), total)
        # 검수 밴드는 issue_review 가 실제로 집어 드는 구간과 같아야 한다.
        self.assertEqual(bands["review_band"],
                         [issue_review.REVIEW_BAND_LOW, issue_review.REVIEW_BAND_HIGH])
        self.assertLessEqual(bands["review_band_count"], total)

    def test_search_space_counters_add_up(self):
        """방문 = 비교 + 건너뜀. 어긋나면 어느 게이트가 얼마나 걷는지를 말하는
        표 전체가 거짓이 된다."""
        for space in self.issue_audit["candidate_diagnostics"]["search_space"]:
            self.assertEqual(
                space["issue_visits"],
                space["clusters_compared"] + sum(space["skipped"].values()),
                space["path"])
            self.assertEqual(space["pairs_scored"], sum(space["pair_outcomes"].values()),
                             space["path"])
            self.assertEqual(space["preselect_rank"]["not_in_table"], 0,
                             f"{space['path']}: 붙은 묶음이 예선 표에 없다 — 계측이 어긋났다")

    def test_the_diagnostics_block_stays_small_enough_to_ship(self):
        """이 블록은 배포본에 실린다. `review_candidates` 와 달리 O(1) 이어야
        하고, 아니면 #41 에서 겪은 25 MiB 벽이 다른 이름으로 돌아온다."""
        encoded = json.dumps(self.issue_audit["candidate_diagnostics"],
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.assertLess(len(encoded), 64 * 1024,
                        f"candidate_diagnostics 가 {len(encoded)} B — 목록이 섞여 들어갔는지 볼 것")

    def test_manual_merge_overrides_are_auditable(self):
        approved = set(self.issue_audit["overrides"]["approved"])
        rejected = set(self.issue_audit["overrides"]["rejected"])
        pending = {row["candidate_id"] for row in self.issue_audit["review_candidates"]}
        self.assertTrue(approved)
        self.assertTrue(rejected)
        self.assertTrue(approved.isdisjoint(rejected | pending))
        methods = {
            match["method"]
            for cluster in self.issue_audit["clusters"]
            for match in cluster["matches"]
        }
        # 승인 쌍이 뉴스 창(60일) 안에 있을 때만 병합 흔적을 요구한다. 승인은
        # 07-20~08-04 기사뿐이라 2026-10-02 에 마지막 쌍이 창 밖으로 나가면서
        # 이 검사가 배포를 막았다 — 날짜가 지났을 뿐 계약이 깨진 게 아니다.
        news_hashes = {article["hash"] for article in self.news}
        live_pairs = [pair for pair in approved
                      if all(part in news_hashes for part in pair.split("--"))]
        if live_pairs:
            self.assertIn("manual_approved", methods, f"창 안의 승인 쌍 {live_pairs[:3]}")
        else:
            self.assertNotIn("manual_approved", methods)

    def test_generated_issue_clusters_have_no_country_or_facility_conflicts(self):
        by_hash = {article["hash"]: article for article in self.news}
        # build_data 가 병합 시점에 쓰는 것과 **같은 집합**이어야 한다. 따로
        # 적어 두면 둘이 조용히 어긋나 게이트와 병합이 다른 규칙을 쓰게 된다.
        non_country_scopes = set(build_data.NON_COUNTRY_SCOPES)
        for cluster in self.issue_audit["clusters"]:
            members = [by_hash[member["hash"]] for member in cluster["members"]]
            for left, right in combinations(members, 2):
                left_countries = set(left.get("countries") or []) - non_country_scopes
                right_countries = set(right.get("countries") or []) - non_country_scopes
                if left_countries and right_countries and left_countries.isdisjoint(right_countries):
                    # 국경을 넘는 하나의 사건은 양국을 함께 명시한 중간 기사로 연결될
                    # 수 있다. 과거 EU_ETC 묶음 없이도 그 연결 근거가 있어야 한다.
                    has_cross_border_bridge = any(
                        left_countries & (set(member.get("countries") or []) - non_country_scopes)
                        and right_countries & (set(member.get("countries") or []) - non_country_scopes)
                        for member in members
                    )
                    # 실패했을 때 '어느 묶음이 왜'를 말해야 한다. 예전엔 메시지가
                    # 없어서 CI 가 `False is not true` 한 줄만 남겼고, 러너의
                    # issue_audit.json 은 배포가 막히면 어디에도 안 남아 조사할
                    # 재료가 통째로 사라졌다(2026-08-16).
                    self.assertTrue(has_cross_border_bridge, (
                        f"국경 충돌: issue={cluster.get('issue_id')} "
                        f"『{left.get('title_kr')}』{sorted(left_countries)} ↔ "
                        f"『{right.get('title_kr')}』{sorted(right_countries)} — "
                        f"양국을 함께 명시한 연결 기사가 묶음에 없다 "
                        f"(members={[sorted(set(m.get('countries') or []) - non_country_scopes) for m in members]})"
                    ))
                self.assertFalse(build_data._facility_conflict(left, right), (
                    f"설비 충돌: issue={cluster.get('issue_id')} "
                    f"『{left.get('title_kr')}』 ↔ 『{right.get('title_kr')}』"
                ))

    def test_region_matches_confident_country_tags(self):
        self.assertEqual(self.meta["region_classification_version"], "country-first-v1")
        self.assertEqual(self.meta["region_country_mismatch_count"], 0)
        for article in self.news:
            # 국가 태그로 판정된 기사에만 이 규칙이 적용된다. infer_region 은
            # 명시적 scope 를 국가보다 먼저 보므로(scope → countries → section →
            # domain), scope 로 판정된 기사를 여기서 검사하면 **더 정확한 판단을
            # 오류로 센다**. 실측: "엔터지, 홀텍 SMR-300 배치 검토 위해 현대건설과
            # 협력"(countries=[KR, US], scope=overseas) — 미국 배치 기사에
            # 현대건설이 참여하는 것이라 해외가 맞다.
            if article.get("region_source") != "countries":
                continue
            countries = set(article.get("countries") or []) - {"OTHER"}
            if not countries:
                continue
            expected = "국내" if "KR" in countries else "해외"
            self.assertEqual(article["region"], expected, article["title_kr"])

    def test_brand_remains_private_with_open_graph_metadata(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.assertIn("NUCLENS", html)
        self.assertIn('content="noindex,nofollow"', html)
        self.assertIn('name="color-scheme" content="light dark"', html)
        self.assertIn('name="description"', html)
        self.assertIn('<link rel="canonical" href="https://nuclens-v2.pages.dev/">', html)
        for property_name in ("og:type", "og:site_name", "og:title", "og:description", "og:url"):
            self.assertIn(f'property="{property_name}"', html)
        for name in ("favicon.svg", "robots.txt"):
            self.assertTrue((ROOT / "public" / name).exists(), name)
        self.assertTrue((ROOT / "public" / "logo-mark.svg").exists())
        self.assertFalse((ROOT / "public" / "sitemap.xml").exists())
        self.assertIn("Disallow: /", (ROOT / "public" / "robots.txt").read_text(encoding="utf-8"))

    def test_stage_two_navigation_and_ai_disclosure(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn('data/${name}?t=', script)
        self.assertIn("window.scrollTo(0, 0)", script)
        self.assertIn('if (state.archiveQuery) params.set("q", state.archiveQuery)', script)
        self.assertIn('syncUrl("push")', script)
        self.assertIn('window.addEventListener("popstate"', script)
        # AI 생성 문장에는 반드시 표시가 붙는다. 개수를 1로 고정하면 렌더 지점이
        # 늘어나는 것 자체를 막을 뿐이라(다이얼로그 + 근거 패널), 지점마다 배지가
        # 붙어 있는지를 본다.
        self.assertGreaterEqual(script.count('class="ai-badge"'), 1)
        # 라벨이 '산업 영향'→'시사점'으로 바뀌고 '왜 중요한가'가 갈라져 나왔다
        # (2026-08-04). 이름표가 부서 업무에 가까워질수록 이 배지가 더 중요하다 —
        # 라벨만 바꾸고 배지를 놓치면 AI 해석이 공식 견해로 읽힌다.
        for marked in ('왜 중요한가 <span class="ai-badge">AI</span>',
                       '시사점 <span class="ai-badge">AI</span>',
                       '${esc(model.why.label)} <span class="ai-badge">AI</span>',
                       '${esc(model.impact.label)} <span class="ai-badge">AI</span>'):
            self.assertIn(marked, script)
        self.assertIn(".ai-badge", style)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_rss_and_report_copy_are_generated(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        rss_path = ROOT / "public" / "rss.xml"
        self.assertIn('type="application/rss+xml"', html)
        self.assertTrue(rss_path.exists())
        channel = ET.parse(rss_path).getroot().find("channel")
        self.assertIsNotNone(channel)
        self.assertTrue(channel.findall("item"))
        self.assertIn("function issueReportText", script)
        self.assertIn("• 변화:", script)
        self.assertIn('data-copy-issue="${esc(issue.issue_id)}"', script)

    def test_p2_daily_briefing_fields_are_generated(self):
        for briefing in self.briefings:
            self.assertTrue(briefing["headline"])
            self.assertIn("primary_source_count", briefing)
            self.assertIn("tracked_issue_count", briefing)
            self.assertEqual(len(briefing["highlight_issues"]), min(3, briefing["issue_count"]))
            # 카드에 보이는 문장과 같으면 변화 블록을 비운다. 기준선이 summary 에서
            # 제목·card_why 로 바뀌었다(2026-08-08) — summary 는 이제 카드에 없으므로
            # 그걸 기준으로 지우면 카드의 유일한 사실 문장을 지우게 된다.
            for issue in briefing["issues"]:
                display = str(issue.get("change_display") or "").strip().rstrip(".!?")
                if not display:
                    continue
                self.assertNotEqual(display, str(issue["title"]).strip().rstrip(".!?"))
                self.assertNotEqual(display, str(issue.get("card_why") or "").strip().rstrip(".!?"))

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_p4_home_splits_changed_issues_from_the_rest(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        for element_id in ("changedIssues", "changedList", "changedCount", "briefingKicker"):
            self.assertIn(f'id="{element_id}"', html)
        # 히어로가 아래 카드 목록을 그대로 반복하던 블록은 제거했다.
        self.assertNotIn('id="briefingHighlights"', html)
        self.assertNotIn('id="sideStats"', html)
        self.assertIn("function changedIssues", script)

    def test_hero_does_not_repeat_the_status_strip(self):
        """히어로 '데이터 상태'는 상태 스트립과 같은 숫자 넷을 되풀이했다.

        실측(1440×900): 히어로 329px 중 213px를 중복 표시가 차지해 첫 화면에
        이슈 카드가 1장만 들어왔다. 스트립이 마지막 수집·수집 기사·연결 이슈·
        1차 출처를 이미 한 줄로 말한다 — 중복 표시는 정보가 아니다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn('id="briefingStatus"', html)
        self.assertNotIn("hero-status", html)
        self.assertNotIn("renderBriefingStatus", script)
        self.assertNotIn(".hero-status", style)
        # 같은 숫자를 말하는 곳은 한 곳으로 남는다
        self.assertIn("마지막 수집", script)
        self.assertIn("오늘 기사", script)
        # 정상인 날의 스트립은 걷는다. 상태값은 거의 매일 ok 인데 화면 최상단
        # 54px(390px 기준 2줄)를 늘 켜 두면 사용자가 처음 보는 것이 파이프라인
        # 계측값이 된다 — 이 저장소가 검증 배지에 세운 규칙과 같다.
        self.assertIn(".status-strip.ok { display: none; }", style)
        # 걷힌 자리를 메우도록 헤더 상태 버튼은 이름을 따로 갖는다(좁은 화면에서
        # 라벨 span 이 접혀 접근 가능한 이름이 사라지던 것).
        self.assertIn('aria-label="데이터 상태"', html)
        # 정상일 때의 문구에서 뺀 둘 — 0 건인 날이 대부분이라 결함처럼 읽혔고,
        # 갱신 일정은 읽는 사람이 할 일이 없다. 상태 다이얼로그에는 남는다.
        self.assertNotIn("1차 출처 ${", script)
        self.assertNotIn("다음 갱신 2시간 이내`", script)

    def test_p4_briefings_declare_what_the_headline_is(self):
        for briefing in self.briefings:
            self.assertIn(briefing["headline_kind"],
                          {"change", "issue", "empty", "synthesis"})
            self.assertIn("changed_issue_count", briefing)
            # headline 은 아카이브 목록과 RSS 가 쓰므로 계속 채운다. 히어로만 안 쓴다.
            self.assertTrue(briefing["headline"])
            # '무엇이 달라졌는가'는 헤드라인 이슈가 실제로 **이어지는** 이슈일 때만
            # 내건다. 예전에는 화살표(latest_change) 유무로 판정했는데, 화살표는
            # 요약 되풀이면 지워지므로 이어지는 이슈인데도 0이 될 수 있다.
            if briefing["headline_kind"] == "change":
                self.assertGreater(briefing["tracked_issue_count"], 0)

    def test_p5_detail_order_related_issues_and_mobile_actions(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        for heading in ("한 줄 결론", "이번에 달라진 점", "왜 중요한가", "시사점",
                        "주요 사건 타임라인", "이 사건의 근거", "추가 근거 원문",
                        "관련 이슈"):
            self.assertIn(heading, script)
        # 문자열이 있다는 것만으로는 부족하다 — 「주요 사건 타임라인」은 한때
        # 같은 이슈의 기사 목록에 붙은 이름이었고, 그 사실은 이 검사를 통과했다.
        # 지금 그 제목이 걸린 자리는 **다른 사건**을 세우는 구역이어야 한다.
        self.assertIn("function threadDialogSection", script)
        self.assertRegex(script, r'issueHistoryTitle">주요 사건 타임라인')
        self.assertRegex(script, r'issueBasisTitle">이 사건의 근거')
        self.assertIn("${threadDialogSection(issue)}", script)
        self.assertIn("function relatedIssues", script)
        # 제목이 상세 진입점이므로 좁은 화면에서 타임라인 버튼을 숨겨도 길이 남는다.
        self.assertIn("issue-title-button", script)
        self.assertRegex(style, r"\.issue-actions \.issue-detail-button[^{]*\{\s*display: none;")
        # JS 스크롤은 CSS의 모션 감소 설정을 자동으로 따르지 않는다.
        self.assertIn('matchMedia("(prefers-reduced-motion: reduce)")', script)

    def test_detail_timeline_separates_selected_events_from_extra_evidence(self):
        """선정된 사건과 그 뒤에 붙은 근거 원문은 한 목록에 섞이지 않는다.

        V1 은 선정된 핵심 기사만 보여줬다. V2 가 미선정 관련 보도까지 근거로
        붙이면서 목록이 길어졌고(실측 2026-08-16 '테라파워 나트륨 SMR 공급망':
        선정 2건 + 근거 16건이 18행), 정작 브리핑에 나간 것이 그 사이에 묻혔다.
        정보는 버리지 않고 구역만 나눈다 — 근거 쪽은 접힌 채로 시작한다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn('member_role === "evidence"', script)
        self.assertIn("function timelineList", script)
        self.assertIn("function byTimelineOrder", script)
        # 두 구역 모두 최근 몇 건만 먼저 세우고 나머지는 접는다.
        self.assertRegex(script, r"const TIMELINE_HEAD = [345];\n")
        self.assertIn('<details class="timeline-more">', script)
        self.assertIn('<details class="dialog-evidence">', script)
        for selector in (".dialog-evidence > summary", ".timeline-more > summary"):
            self.assertIn(selector, style, selector)
        # 손잡이는 한 벌만 그린다 — 같은 동작이 두 모양이면 다른 것으로 읽힌다.
        self.assertIn(".dialog-evidence > summary::before", style)
        self.assertIn(".timeline-more > summary::before", style)
        # 건수가 든 곁말은 좁은 화면에서 반쯤 잘리면 거짓이 된다.
        self.assertIn(".dialog-section-head { flex-wrap: wrap;", style)
        # '최근 N건'이 최근이 아니게 되면 잘라내는 순간 거짓말이 된다 —
        # 1차 출처 우선은 같은 날짜 안에서만 적용한다.
        order = script[script.index("function byTimelineOrder"):]
        order = order[:order.index("\n}")]
        self.assertLess(order.index("article_date"), order.index("isOfficial"))
        # 데이터가 실제로 두 종류를 싣고 있고, 화면이 쓰는 두 수가 원본과 맞는가.
        catalog = json.loads((DATA_DIR / "issues.json").read_text(encoding="utf-8"))
        evidence_total = 0
        for issue in catalog:
            articles = issue["related_articles"]
            card = [a for a in articles if a.get("member_role") != "evidence"]
            evidence = [a for a in articles if a.get("member_role") == "evidence"]
            evidence_total += len(evidence)
            self.assertEqual(len(card) + len(evidence), len(articles), issue["issue_id"])
            self.assertEqual(len(card), issue["card_article_count"], issue["issue_id"])
            self.assertEqual(len(evidence), issue["evidence_article_count"], issue["issue_id"])
        self.assertTrue(evidence_total, "근거 원문이 하나도 없다")

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_card_body_is_three_labelled_slots_not_a_paragraph(self):
        """카드는 문단 하나가 아니라 라벨 붙은 세 칸이다.

        전신 계약은 '두 번째 줄은 무엇이 아니라 왜'(implication 한 줄, summary
        폴백)였다. 그 줄 하나로는 훑는 사람이 '무엇이 달라졌나 / 왜 중요한가 /
        다음에 뭘 보나' 세 질문에 답할 수 없어서, 2026-08-08 개편에서 칸을 갈랐다.
        summary 는 카드에서 완전히 내려갔다 — 제목을 어순만 바꿔 다시 쓴 문장이
        대부분(8/3 실측 8건 중 5건)이라는 판단은 그대로 유효하고, 이제 그 문장은
        상세에만 있다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        card = script.split("function issueCard(", 1)[1].split("\nfunction ", 1)[0]
        # 변화 칸의 라벨은 change_kind 에 따라 갈린다(직전 상태면 '직전까지') —
        # 기본값이 '달라진 것' 이라는 것까지가 계약이다.
        self.assertIn('cardRow(issueChangeLabel(issue, "달라진 것")', card,
                      "카드에 '달라진 것' 칸이 없다")
        for label in ("왜 중요해요", "다음 확인"):
            self.assertIn(f'cardRow("{label}"', card, f"카드에 '{label}' 칸이 없다")
        # 역할 분리는 build_data.finalize_card_fields 가 확정한다. 화면에서 or 로
        # 다시 고르면 계약이 두 곳으로 흩어진다 — 스테일 데이터 대비 ?? 하나만 둔다.
        self.assertIn("issue.card_why ??", card)
        self.assertNotIn("issue.summary", card, "장문 summary 가 카드로 돌아왔다")
        self.assertIn(".issue-line {", style)
        self.assertIn(".issue-line-label {", style)
        # 검색 하이라이트 판정도 화면에 실제로 뜨는 문장을 기준으로 한다
        self.assertIn("${changeText} ${whyText} ${nextText}", card)
        # AI 가 쓴 문장에는 고지가 따라붙는다. 배지 규칙('예외만 표시')과 달리
        # 이건 신호가 아니라 고지라서 전 카드에 붙는다.
        self.assertIn('<span class="ai-badge">AI</span>', card)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_hero_h1_is_the_fixed_weekly_product_promise(self):
        """h1 은 일별 기사 제목이나 daily_lead 가 아니라 고정 제품 문구다."""
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        render = script.split("function renderBriefing(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('id="briefingTitle">이번 주 원자력, 무엇이 달라졌나</h1>', html)
        self.assertIn('textContent = "이번 주 원자력, 무엇이 달라졌나"', render)
        self.assertNotIn('getElementById("briefingTitle").innerHTML', render)
        render_code = "\n".join(re.sub(r"//.*$", "", line) for line in render.splitlines())
        self.assertNotIn("daily_lead", render_code)

    def test_hero_does_not_repeat_what_the_lead_card_already_says(self):
        """'왜'는 한 화면에 한 번만 선다.

        이 브랜치의 원본(8551f68, 8/3)은 히어로를 줄인 자리에 implication 한 줄
        (hero-lead-meta)을 넣었다. 그 뒤 선두 카드가 들어와(PR #3) 같은 문장을
        '시사점' 블록으로 바로 아래에 세운다 — 모바일 첫 화면에서 같은 문장을 두
        번 읽히게 되고, 그건 이 작업이 고치려던 바로 그 증상이다. 히어로는 킥커와
        제목까지만 맡는다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn("heroLeadMeta", html)
        self.assertNotIn(".hero-lead-why", style)
        code = "\n".join(re.sub(r"//.*$", "", line) for line in script.splitlines())
        self.assertNotIn("hero-lead-meta", code)
        # 히어로 축소(3ff0907)를 되돌리는 크기 재지정이 없어야 한다
        self.assertNotIn("clamp(23px, 6vw, 30px)", style)

    def test_list_actions_drop_share_and_keep_source(self):
        """카드 8장마다 같은 액션 줄이 반복되면 훑는 눈에 내용보다 먼저 걸린다.

        상세를 열어 보지도 않은 이슈를 공유하는 행동은 드물다(공유는 상세 모달에
        그대로 있다). 원문은 남긴다 — 이 서비스의 마지막 행동이라 목록에서 끊으면
        흐름이 끊긴다.
        """
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".issue-actions [data-share-issue] { display: none; }", style)
        self.assertIn(".issue-actions { display: grid; grid-template-columns: repeat(2, 1fr)", style)

    def test_p5_single_source_is_stated_not_judged(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        # 단일 출처는 전체의 대다수라 경고로 표시하면 신호가 죽는다.
        self.assertEqual(build_data.VERIFICATION_LABELS["partial"], "단일 출처")
        self.assertNotIn("일부 확인", script + html)
        self.assertIn("const BADGE_STATUSES", script)
        for briefing in self.briefings:
            for issue in briefing["issues"]:
                self.assertNotEqual(issue["verification"]["label"], "일부 확인")

    def test_selection_reasons_are_not_shown_yet(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        # 이유 문구가 사건 유형의 되풀이라 정보가 되지 않는다. 랭킹을 다시 설계할
        # 때까지 데이터로만 보관하고 화면에는 내보내지 않는다.
        self.assertNotIn('class="issue-why"', script)
        self.assertNotIn("이 이슈가 위에 있는 이유", script)
        for briefing in self.briefings:
            # 이슈가 없는 날은 any([]) 가 False 라 '보관을 그만뒀다'와 구분이 안 된다.
            if not briefing["issues"]:
                continue
            self.assertTrue(any(issue["selection_reasons"] for issue in briefing["issues"]))

    def test_weekly_charts_do_not_force_horizontal_scroll(self):
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        # 좁은 화면에서 표·그래프를 옆으로 밀지 않는다.
        self.assertIn("#topicChart svg { width: 100%; min-width: 0;", style)
        self.assertIn(".keyword-table { overflow-x: visible; }", style)
        self.assertIn('class="slope-legend"', script)
        # 주제명을 선 옆에 붙이면 가장 긴 라벨이 최소 폭을 정해버린다.
        self.assertNotIn("${esc(label)} ${row.now}", script)

    def test_domestic_issues_are_not_pushed_to_the_bottom(self):
        """봇이 국내·해외를 따로 뽑으므로 웹도 두 갈래를 유지해야 한다.

        raw 점수 하나로 합쳐 정렬하면 출처 등급 보너스가 없는 국내 이슈가
        통째로 하위권으로 밀린다(실측 8/1 브리핑에서 국내 3건이 6·8·9위).
        """
        for briefing in self.briefings:
            regions = [issue["region"] for issue in briefing["issues"]]
            if "국내" not in regions or len(regions) < 3:
                continue
            first_domestic = regions.index("국내")
            self.assertLessEqual(
                first_domestic, 2,
                f"{briefing['date']}: 국내 첫 이슈가 {first_domestic + 1}번째",
            )

    def test_interleave_keeps_each_region_in_its_own_order(self):
        rows = [
            {"region": "해외", "importance": "must_read", "sort_score": 9.0, "last_seen": "2026-08-01"},
            {"region": "해외", "importance": "nice_to_know", "sort_score": 8.0, "last_seen": "2026-08-01"},
            {"region": "국내", "importance": "nice_to_know", "sort_score": 3.0, "last_seen": "2026-08-01"},
            {"region": "국내", "importance": "nice_to_know", "sort_score": 1.0, "last_seen": "2026-08-01"},
        ]
        build_data.order_issue_rows(rows)
        self.assertEqual([r["region"] for r in rows], ["해외", "국내", "해외", "국내"])
        # 지역 안에서의 상대 순서는 그대로다
        self.assertEqual(rows[1]["region"], "국내")
        self.assertNotIn("sort_score", rows[0])

    def test_stored_daily_lead_no_longer_becomes_the_hero_sentence(self):
        """히어로 문장은 더 이상 LLM 종합 문장(daily_leads.json)에서 오지 않는다.

        실측(8/4·8/5): 모델은 하루 이슈에 공통점이 없어도 반드시 한 문장을 써야
        해서 관계없는 두 건을 '가운데'로 이어 붙였다. 지금 히어로는 아무 말도
        하지 않는다 — headline 은 아카이브 목록과 RSS 를 위해 계속 채운다.
        """
        issues_day = [{
            "issue_id": "i1", "status": "new", "latest_change": "",
            "title": "원안위, 고리 2호기 계속운전 심사 재개",
            "summary": "", "importance": "must_read", "region": "국내",
            "verification": {"status": "partial"}, "previous_article_count": 0,
        }]
        news = [{"briefing_date": "2026-08-01", "region": "국내"}]
        clusters = [{
            "issue_id": "i1", "first_seen": "2026-08-01",
            "members": [{
                "hash": "h1", "briefing_date": "2026-08-01", "article_date": "2026-08-01",
                "title_kr": "원안위, 고리 2호기 계속운전 심사 재개",
                "summary": "원안위가 심사를 재개했다.", "region": "국내",
            }],
        }]
        leads = {"2026-08-01": {"lead": "원안위가 고리 2호기 계속운전 심사를 재개했습니다."}}
        built = build_data.build_briefings(news, clusters, "", leads)
        self.assertNotEqual(built[0]["headline_kind"], "synthesis")
        # headline 자체는 계속 채운다 — 아카이브 목록(bt-headline)이 쓴다.
        self.assertIn("계속운전", built[0]["headline"])
        del issues_day

    def test_weekly_flows_sharing_evidence_are_folded_together(self):
        """흐름 해석은 키워드마다 하나씩 나오므로 한 사건이 여러 번 재포장된다.

        실측(2026-08-03 라이브): '기후변화'와 '원전운영'이 근거 7건 중 4건을
        공유했다 — 둘 다 헝가리 가뭄으로 인한 원전 가동 중단 이야기였다.
        나머지 쌍은 1건(7~17%)이라 임계 0.4가 둘을 깨끗이 가른다.
        """
        def insight(keyword, hashes):
            return {"keyword": keyword, "direction": f"{keyword} 흐름",
                    "evidence": [{"hash": h} for h in hashes]}

        items = [
            insight("기후변화", ["a", "b", "c", "d", "e", "f", "g"]),
            insight("원전운영", ["a", "b", "c", "d", "x", "y", "z"]),   # 4/7 공유
            insight("전력시장", ["a", "p", "q", "r", "s", "t", "u"]),   # 1/7 공유
        ]
        kept = build_data.dedupe_insights(items)
        keywords = [row["keyword"] for row in kept]
        self.assertNotIn("원전운영", keywords, "같은 사건은 접혀야 한다")
        self.assertIn("전력시장", keywords, "1건 공유는 다른 흐름이다")
        folded = next(row for row in kept if row["keyword"] == "기후변화")
        self.assertEqual(folded["merged_keywords"], ["원전운영"],
                         "접힌 키워드는 표기해 정보를 버리지 않는다")

    def test_dedupe_keeps_the_flow_with_more_evidence(self):
        thin = {"keyword": "얇은", "evidence": [{"hash": "a"}, {"hash": "b"}]}
        thick = {"keyword": "두꺼운",
                 "evidence": [{"hash": h} for h in ("a", "b", "c", "d", "e")]}
        kept = build_data.dedupe_insights([thin, thick])
        self.assertEqual([row["keyword"] for row in kept], ["두꺼운"])

    def test_dedupe_leaves_unrelated_flows_alone(self):
        items = [{"keyword": "가", "evidence": [{"hash": "a"}]},
                 {"keyword": "나", "evidence": [{"hash": "b"}]},
                 {"keyword": "다", "evidence": []}]
        self.assertEqual(len(build_data.dedupe_insights(items)), 3)

    def test_vacuous_synthesis_is_rejected_in_favour_of_a_concrete_title(self):
        """아무 사실도 담지 못한 종합 문장은 구체적인 제목보다 못하다.

        실측(2026-08-03 라이브): 그날 이슈에 공통 주제가 없자 모델이 '비워
        두라'는 지시를 어기고 "국내외에서 원자력 및 에너지 정책과 현실에 대한
        다양한 논의와 상황 변화가 있었습니다"를 내놨다 — 이슈 제목과 공유하는
        의미 토큰이 0개다(같은 날 구체적 문장이라면 6~7개).
        """
        issue_rows = [
            {"issue_id": "i1", "previous_article_count": 0,
             "title": "중국 정부, 신규 원전 8기 건설 승인", "summary": ""},
            {"issue_id": "i2", "previous_article_count": 0,
             "title": "헝가리 원전, 가뭄으로 가동 중단", "summary": ""},
        ]
        vacuous = "국내외에서 원자력 및 에너지 정책과 현실에 대한 다양한 논의와 상황 변화가 있었습니다"
        concrete = "중국이 신규 원전 8기를 승인한 가운데 헝가리는 가뭄으로 가동을 중단했습니다"
        self.assertFalse(build_data.synthesis_is_substantive(vacuous, issue_rows))
        self.assertTrue(build_data.synthesis_is_substantive(concrete, issue_rows))
        self.assertFalse(build_data.synthesis_is_substantive("", issue_rows))

        news = [{"briefing_date": "2026-08-03", "region": "해외"}]
        clusters = [{
            "issue_id": "i1", "first_seen": "2026-08-03",
            "members": [{"hash": "h1", "briefing_date": "2026-08-03",
                         "article_date": "2026-08-03", "region": "해외",
                         "title_kr": "중국 정부, 신규 원전 8기 건설 승인",
                         "summary": "중국이 신규 원전 8기를 승인했다."}],
        }]
        built = build_data.build_briefings(
            news, clusters, "", {"2026-08-03": {"lead": vacuous}})
        self.assertNotEqual(built[0]["headline_kind"], "synthesis")
        self.assertIn("중국", built[0]["headline"])

    def test_overlength_synthesis_is_clamped_at_build_time(self):
        """생성 단계가 90자를 지키지만, 계약 위반 데이터가 와도 h1이 문단으로
        번지면 안 된다 (7/30 h1 171자 실사고의 마지막 방어선)."""
        long_lead = ("국내에서는 고리 2호기 계속운전 심사가 재개되었으며, 해외에서는 "
                     "프랑스 EDF 신규 건설과 미국 SMR 인허가 진전이 함께 진행되어 "
                     "정책 환경 전반이 크게 움직인 하루였습니다")
        clamped = build_data._fit_synthesis(long_lead)
        self.assertLessEqual(len(clamped), build_data.SYNTHESIS_LIMIT + 1)
        self.assertTrue(clamped)
        # 90자 이내 문장은 그대로 통과한다
        self.assertEqual(build_data._fit_synthesis("짧은 문장."), "짧은 문장.")
        self.assertEqual(build_data._fit_synthesis(None), "")

    def test_headline_evidence_maps_hashes_to_issue_cards(self):
        issue_rows = [
            {"issue_id": "i1", "title": "이슈 하나",
             "related_articles": [{"hash": "h1"}, {"hash": "h2"}]},
            {"issue_id": "i2", "title": "이슈 둘",
             "related_articles": [{"hash": "h3"}]},
        ]
        chips = build_data._evidence_chips(
            [{"hash": "h2"}, {"hash": "h1"}, {"hash": "h3"}, {"hash": "없는해시"}],
            issue_rows,
        )
        # 같은 이슈(h2·h1→i1)는 한 번만, 미매칭 hash 는 조용히 제외
        self.assertEqual([chip["issue_id"] for chip in chips], ["i1", "i2"])
        self.assertEqual(chips[0]["title"], "이슈 하나")

    def test_briefings_always_carry_headline_evidence_field(self):
        for briefing in self.briefings:
            self.assertIn("headline_evidence", briefing)
            self.assertIsInstance(briefing["headline_evidence"], list)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_hero_evidence_chips_are_not_rendered(self):
        """근거 칩은 히어로가 문장을 낼 때 그 출처를 보이려던 것이다.

        낼 문장이 없으니 칩도 없다. 컨테이너는 index.html 이 참조하므로 남긴다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="headlineEvidence"', html)
        render = script.split("function renderBriefing(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("evidenceBox.hidden = true;", render)
        self.assertNotIn("hero-evidence-chip", render)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_weekly_hero_is_visible_and_keeps_the_audio_brief(self):
        """주간 고정 HERO를 보이되 daily_lead 문장과 오디오는 건드리지 않는다."""
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn('aria-labelledby="briefingTitle"', html)
        self.assertIn('hero.classList.add("lead-issue", "weekly-hero")', script)
        self.assertIn('hero.classList.remove("no-lead")', script)
        self.assertIn(".briefing-hero.weekly-hero", css)
        # no-lead / lead-issue 어느 쪽도 오디오를 걷어내면 안 된다.
        self.assertNotIn(".briefing-hero.no-lead .hero-audio", css)
        self.assertNotIn(".briefing-hero.lead-issue .hero-audio", css)
        self.assertIn("audioBrief", script)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_empty_state_does_not_contradict_the_changed_section(self):
        """필터 결과가 위 구역에만 있을 때 아래에서 '없습니다'라고 하면 안 된다.

        실측: topic=fusion 이면 '지금 달라진 이슈'에 독일 핵융합 카드가 남는데
        '오늘 확인된 이슈'는 빈 상태를 띄워 한 화면이 스스로를 부정했다.

        가드에 조건이 더 붙을 수 있으므로(선두 카드로 옮겨간 경우 등) 줄바꿈까지
        문자열로 고정하지 않는다 — 지켜야 할 것은 서식이 아니라 '빈 상태보다
        먼저 다른 구역을 확인한다'는 순서다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        render = script.split("function renderBriefing(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("section-note", render)
        empty_index = render.index("조건에 맞는 이슈가 없습니다")
        guard = re.search(r"visibleChanged\.length[^\n]*\n\s*\?", render)
        self.assertIsNotNone(guard, "빈 상태 앞에 visibleChanged 를 확인하는 가드가 없다")
        self.assertLess(guard.start(), empty_index)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_lead_card_is_wired_and_not_duplicated_below(self):
        """선두 이슈는 자기 자리에 서고, 아래 두 목록에서는 빠져야 한다.

        같은 이슈가 한 화면에 두 번 서면 '8개 이슈' 개수 표시가 실제 카드 수와
        어긋난다. 그리고 새 컨테이너를 만들면 handleIssueAction 위임 목록에
        id 를 넣어야 카드 안의 버튼(타임라인·저장·공유)이 산다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="leadIssue"', html)
        self.assertIn('id="leadCard"', html)
        self.assertIn("function leadCard(", script)
        delegation = script.split("handleIssueAction);", 1)[0]
        self.assertIn('"leadCard"', delegation)
        render = script.split("function renderBriefing(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("issue.issue_id !== leadId", render)
        # 선두는 편집 판단이라 정렬 토글보다 먼저 정해진다 — '최신순'으로 바꿨다고
        # 가장 먼저 볼 이슈가 달라지면 그건 판단이 아니라 정렬 결과다.
        self.assertLess(render.index("const lead = issues[0]"),
                        render.index('state.issueSort === "latest"'))

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_lead_card_skips_blocks_that_have_no_data(self):
        """빈 블록은 세우지 않는다.

        latest_change 는 실측 6%, open_question 은 0% 다. '변화 없음' 같은 줄을
        매일 세우면 그 자리가 신호가 아니라 배경이 된다 — 카드에서 선정 이유·
        단일 출처 배지를 뺀 것과 같은 원칙이다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        lead = script.split("function leadCard(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn(".filter(Boolean)", lead)
        for field in ("model.why ?", "model.impact ?", "model.change ?", "model.openQuestion ?"):
            self.assertIn(field, lead)
        self.assertIn('label: issueChangeLabel(issue, "달라진 것")', lead)
        # summary('무슨 일')는 평소에 안 세운다 — 변화 문장이 그 요약으로 만들어지므로
        # 두 블록이 구조적으로 같은 말이었다(2026-08-08 실측: 선두 카드와 근거 패널이
        # 20자 넘게 동일).
        #
        # 다만 **바닥은 있어야 한다.** 그 규칙은 '변화 문장이 있다'는 전제 위에 있었고,
        # 전제가 깨지는 날이 실제로 왔다: 2026-08-11 빌드에서 8/10 브리핑의
        # latest_change 가 12건 중 0건이라 데스크톱 선두 카드가 제목만 남고 아래가
        # 통째로 비었다(82자 summary 를 쥔 채로). 중복 금지는 겹칠 것이 있을 때만
        # 성립한다 — summary 는 세울 블록이 하나도 없을 때만 등장해야 한다.
        summary_lines = [line for line in lead.splitlines() if 'label: "무슨 일"' in line]
        self.assertEqual(len(summary_lines), 1, "summary 블록은 폴백 한 자리에만 있어야 한다")
        self.assertIn("!shown.length", summary_lines[0],
                      "summary 는 세울 블록이 0개일 때만 세운다")
        # 주석에서는 이 표현을 설명해도 되지만 화면에 나가는 문자열이면 안 된다.
        code = "\n".join(re.sub(r"//.*$", "", line) for line in script.splitlines())
        self.assertNotIn("어제와 달라진", code)

    def test_lead_card_type_stays_above_the_minimum(self):
        """12.5px 미만 금지는 선두 카드에도 그대로 적용된다.

        토큰 도입 후 .lead-* 의 크기가 var(--t-*) 로 적힐 수 있다 —
        :root 정의를 해석해 실제 px 로 풀어서 검사한다(clamp 는 최소값).
        """
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        tokens = dict(re.findall(r"(--t-[\w-]+):\s*([^;]+);", style))

        def resolve(rule_body):
            sizes = [float(s) for s in re.findall(r"font-size:\s*([\d.]+)px", rule_body)]
            for name in re.findall(r"font-size:\s*var\((--t-[\w-]+)\)", rule_body):
                value = tokens.get(name, "")
                match = re.search(r"clamp\(\s*([\d.]+)px", value) or re.search(
                    r"([\d.]+)px", value
                )
                self.assertIsNotNone(match, f"{name} 토큰을 px 로 풀 수 없다")
                sizes.append(float(match.group(1)))
            return sizes

        lead_rules = re.findall(r"\.lead-[^{]*\{[^}]*\}", style)
        self.assertTrue(lead_rules, ".lead-* 규칙이 없다")
        sizes = [size for rule in lead_rules for size in resolve(rule)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 12.5)

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_p2_structure_status_search_and_responsive_controls_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        for element_id in (
            "systemStatus", "headerStatus", "globalSearchDialog", "briefingFilters",
            "issueSort", "issueViewToggle", "mobileTabs", "themeToggle", "search-saved",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("function renderSystemStatus", script)
        self.assertIn("function switchView", script)
        self.assertIn("nuclens-saved-issues", script)
        self.assertIn(':root[data-theme="dark"]', style)
        self.assertIn("@media (min-width: 1200px)", style)
        self.assertIn("@media (max-width: 767px)", style)
        self.assertIn(".mobile-tabs", style)

    def test_publications_view_is_always_generated(self):
        """발간물 파일은 0건이어도 항상 존재해야 한다.

        app.js 가 없는 JSON 을 만나면 전 화면이 죽는다(8/1 빈 화면 사고). 그래서
        수집 결과와 무관하게 build 가 빈 구조라도 반드시 써야 한다.
        """
        self.assertIsInstance(self.publications, dict)
        self.assertIsInstance(self.publications["items"], list)
        for item in self.publications["items"]:
            self.assertTrue(item["title"])
            self.assertTrue(item["url"].startswith("http"))
            self.assertIn("org_kr", item)
            self.assertIsInstance(item["is_new"], bool)

    def test_publications_loader_survives_missing_and_broken_files(self):
        original = build_data.BOT_DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                build_data.BOT_DIR = Path(tmp)
                self.assertEqual(build_data.load_publications()["items"], [])
                (Path(tmp) / "publications.json").write_text("{깨진 JSON", encoding="utf-8")
                self.assertEqual(build_data.load_publications()["items"], [])
                (Path(tmp) / "publications.json").write_text(
                    json.dumps({"items": [
                        {"title": "정상 보고서", "url": "https://iaea.org/p/1", "date": "2099-01-01",
                         "org": "IAEA", "org_kr": "국제원자력기구", "kind": "publication"},
                        {"title": "", "url": "https://iaea.org/p/2"},
                        {"title": "URL 없음", "url": ""},
                    ]}, ensure_ascii=False), encoding="utf-8")
                view = build_data.load_publications()
                self.assertEqual([item["title"] for item in view["items"]], ["정상 보고서"])
                self.assertTrue(view["items"][0]["is_new"])
        finally:
            build_data.BOT_DIR = original

    def test_publications_drop_events_and_nonpower_but_llm_verdict_wins(self):
        """발간물 탭은 '보고서로 쓸 만한가'를 판단하는 자리다.

        실측(2026-08-03): 29건 중 11건이 행사·교육 소식이거나 FAO 공동 프로그램
        (농업·식품·수자원) 뉴스레터였다. 제목 규칙으로 거르되, 규칙은 낱말만 보므로
        LLM 판정이 있는 항목에서는 규칙을 태우지 않는다 — 'Workshop on Regulatory
        Harmonisation' 같은 진짜 정책 문서를 규칙이 되돌려 지우면 안 된다.
        """
        drop = build_data.publication_drop_reason
        self.assertEqual(drop({"title": "Inaugural NextGen Nuclear Leaders Summer School held"}), "event")
        self.assertEqual(drop({"title": "TCOFF-2 project members meet in Tokyo to review progress"}), "event")
        self.assertEqual(drop({"title": "Insect Pest Control Newsletter No. 106"}), "nonpower")
        self.assertEqual(drop({"title": "Cooperative Approaches to the Back End of the Nuclear Fuel Cycle"}), "")

        # LLM 이 관련 있다고 판정하면 제목에 workshop 이 있어도 남는다
        self.assertEqual(drop({"title": "Workshop on Regulatory Harmonisation", "off_topic": False}), "")
        # 반대로 제목 규칙에 안 걸려도 LLM 이 걸러내면 제외된다
        self.assertEqual(
            drop({"title": "Nuclear Knowledge Fair 2026", "off_topic": True,
                  "off_topic_reason": "행사 소식"}),
            "행사 소식")

    def test_publication_gist_is_hidden_when_it_only_echoes_the_title(self):
        """같은 말을 두 줄 쓰면 목록만 길어진다 — 실측 15건 중 10건이 제목 재진술."""
        echo = build_data.gist_adds_nothing
        self.assertTrue(echo("원자력 안전 핵심 실험 데이터세트 보존",
                             "원자력 안전을 위한 핵심 실험 데이터세트 보존"))
        self.assertTrue(echo("임계 안전성 과제 및 발전 논의", "임계 안전성 과제 및 발전 논의"))
        # 문서 성격·범위를 더하면 남긴다
        self.assertFalse(echo("SMR 배치를 앞당기기 위한 규제·공급망 과제 정리",
                              "SMR(소형모듈원자로) 가속화"))
        # 한쪽이 비면 판정하지 않는다 (없는 것을 지웠다고 세지 않게)
        self.assertFalse(echo("", "제목"))
        self.assertFalse(echo("요약", ""))

    def test_publication_org_labels_carry_the_english_acronym(self):
        """약자만 아는 사람과 한글 명칭만 아는 사람이 갈린다 — 둘 다 적는다."""
        aliases = build_data.PUBLICATION_ORG_ALIASES
        self.assertEqual(aliases["에경연"], "에너지경제연구원(KEEI)")
        self.assertEqual(aliases["에너지경제연구원"], "에너지경제연구원(KEEI)")
        for org_kr in ("OECD 원자력기구", "국제원자력기구", "국제에너지기구", "미국 에너지정보청"):
            self.assertRegex(aliases[org_kr], r"\([A-Z\-]+\)$")
        # 이미 수집된 항목도 빌드 시점에 교정된다
        for item in self.publications["items"]:
            self.assertNotEqual(item["org_kr"], "에경연")

    @unittest.skip("obsolete pre-#123 UI contract")
    def test_publications_tab_is_wired_and_failure_tolerant(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('data-view="report"', html)
        self.assertIn('id="view-report"', html)
        self.assertIn('"report"', script)
        self.assertIn("function renderPubs", script)
        # 발간물 로드 실패가 사이트 전체를 죽이면 안 된다
        self.assertIn('loadJSON("publications.json").catch(', script)
        # 렌더러는 데이터를 신뢰하지 않는다 — 배열에 null 이 섞이면 item.org_kr
        # 에서 TypeError 가 나고 탭이 멈춘다(2026-08-02 셀프 검증에서 실측).
        render = script.split("function renderPubs(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('typeof item === "object"', render)
        self.assertIn("item.title && item.url", render)
        # 모바일에서도 도달 가능해야 한다 — 데스크톱 전용이면 폰에서는 기능이
        # 아예 없는 것과 같다(실측 360px에서 5열 72px, 라벨 잘림 0).
        mobile_nav = html.split('id="mobileTabs"', 1)[1].split("</nav>", 1)[0]
        self.assertIn('data-view="report"', mobile_nav)
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        # 예전엔 탭 수와 `repeat(N, 1fr)` 을 함께 고치라고 검사했다. 장기
        # 스토리(Beta) 탭이 들어오면서 그 계약이 성립하지 않는다 — 그 탭은
        # 데이터가 살아 있을 때만 걸려서 **개수가 런타임에 4와 5를 오간다.**
        # 열 수를 박으면 다섯 번째가 둘째 줄로 떨어져 하단 탭이 두 층이 된다.
        # 그래서 이제 검사하는 것은 "개수를 박지 않았는가"다.
        tabs = style.split("@media (max-width: 767px)", 1)[1]
        tabs = tabs[tabs.index(".mobile-tabs {"):]
        tabs = tabs[:tabs.index("}")]
        self.assertIn("grid-auto-flow: column", tabs)
        self.assertIn("grid-auto-columns: 1fr", tabs)
        self.assertNotRegex(tabs, r"grid-template-columns:\s*repeat\(")

    def test_keei_candidates_narrow_but_never_decide(self):
        """점수는 후보만 좁힌다 — 판정은 LLM 몫이다.

        실측(2026-08-02): 코사인·IDF 점수 상위권을 벤더명만 같은 오매칭이
        차지했다. 점수로 자동 연결하면 틀린 연결이 카드에 박힌다.
        """
        issue_rows = [
            {"issue_id": "i1", "title": "한수원, 영덕군과 신규 원전 건설 협력 합의", "summary": ""},
            {"issue_id": "i2", "title": "미국 NRC, 환경영향평가 규정 개정 공청회", "summary": ""},
        ]
        publications = {"items": [{
            "url": "https://keei.re.kr/x", "title": "인사이트(2026.06.26.)",
            "date": "2026-06-26", "org_kr": "에너지경제연구원",
            "toc": {"issue_title": "전 세계 원전 현황",
                    "briefs": ["한수원, 신규 대형원전 부지로 경북 영덕군 선정",
                               "완전히 무관한 항목"]},
        }]}
        candidates = build_data.keei_candidates(issue_rows, build_data.keei_entries(publications))
        pairs = {(row["issue_id"], row["keei_item"]) for row in candidates}
        # 조사가 붙어 갈라진 '영덕군과'/'영덕군'을 접두 일치로 흡수해야 후보가 된다
        self.assertIn(("i1", "한수원, 신규 대형원전 부지로 경북 영덕군 선정"), pairs)
        self.assertTrue(all(row["pair_id"] for row in candidates))
        self.assertLessEqual(len(candidates), build_data.KEEI_CANDIDATE_CAP)

    def test_keei_shared_absorbs_korean_particles(self):
        shared = build_data._keei_shared({"영덕군과", "신규"}, {"영덕군", "신규", "선정"})
        self.assertEqual(shared, {"영덕군", "신규"})
        # 짧은 토큰까지 접두로 묶으면 아무 낱말이나 붙는다
        self.assertEqual(build_data._keei_shared({"가"}, {"가스"}), set())

    def test_keei_refs_attach_only_what_the_llm_approved(self):
        issue_rows = [{"issue_id": "i1",
                       "title": "한수원, 영덕군과 신규 원전 건설 협력 합의", "summary": ""}]
        publications = {"items": [{
            "url": "https://keei.re.kr/x", "title": "인사이트(2026.06.26.)",
            "date": "2026-06-26", "org_kr": "에너지경제연구원",
            "toc": {"issue_title": "",
                    "briefs": ["한수원, 신규 대형원전 부지로 경북 영덕군 선정"]},
        }]}
        original = build_data.keei_match.match_pairs
        try:
            # 판정이 없으면(키 없음·실패) 아무 것도 붙이지 않는다
            build_data.keei_match.match_pairs = lambda c, **kw: ({}, {"status": "no_api_key"})
            build_data.attach_keei_refs(issue_rows, publications)
            self.assertNotIn("keei_refs", issue_rows[0])

            # 승인된 것만 붙는다
            build_data.keei_match.match_pairs = lambda c, **kw: (
                {row["pair_id"]: True for row in c}, {"status": "ok"})
            stats = build_data.attach_keei_refs(issue_rows, publications)
            self.assertEqual(stats["attached"], 1)
            ref = issue_rows[0]["keei_refs"][0]
            self.assertEqual(ref["url"], "https://keei.re.kr/x")
            self.assertEqual(ref["item"], "한수원, 신규 대형원전 부지로 경북 영덕군 선정")
        finally:
            build_data.keei_match.match_pairs = original

    def test_material_pack_copy_gathers_report_source_material(self):
        """'보고서용 복사'는 카드 한 장 요약, '자료 팩 복사'는 초안 원재료다.

        동향분석 보고서를 쓰려면 타임라인·출처·수치가 필요한데 기존 복사는
        6줄 요약뿐이라 결국 화면을 다시 뒤져야 했다.
        """
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function issueMaterialPack", script)
        self.assertIn("data-pack-issue", script)
        self.assertIn("function copyIssuePack", script)
        pack = script.split("function issueMaterialPack(", 1)[1].split("\nasync function", 1)[0]
        for section in ("사건 타임라인", "수치·일정", "검증 상태", "관련 발간물"):
            self.assertIn(section, pack, f"자료 팩에 '{section}' 이 없다")
        # AI 해석은 근거가 아니라 해석이므로 원재료에 섞지 않는다
        self.assertNotIn("implication", pack)

    def test_keei_refs_render_in_card_and_detail(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function keeiRefLine", script)
        self.assertIn("function keeiDialogSection", script)
        self.assertIn("keei_refs", script)
        # 목차 제목과 링크만 — 본문을 싣지 않는다(저작권)
        self.assertIn("목차와 원문 링크만 제공합니다", script)

    def test_p2_keyword_table_slope_graph_and_chart_evidence_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        for element_id in (
            "keywordSort", "keywordTable", "keywordInterpretation", "keywordEvidence",
            "countryInterpretation", "topicChart", "topicInterpretation", "topicEvidence",
        ):
            self.assertIn(f'id="{element_id}"', html)
        for legacy_id in ("topTags", "risingTags", "newTags", "topicLegend"):
            self.assertNotIn(f'id="{legacy_id}"', html)
        self.assertIn("function renderKeywordTable", script)
        self.assertIn("function renderSlopeGraph", script)
        self.assertIn('class="slope-series"', script)

    def test_screen_copy_uses_no_internal_story_jargon(self):
        """'story' 는 파이프라인 내부 용어다 — 화면에는 '선정 사건'으로 나간다.

        같은 날 여러 매체가 쓴 같은 사건을 하나로 접은 단위를 코드는 story 라
        부르지만, 읽는 사람에게 story 는 '기사'인지 '연재'인지 알 수 없는 말이다.
        필드 이름(story_count 등)은 그대로 두고 **눈에 보이는 문구만** 바꾼다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        # index.html 은 주석·태그를 걷어낸 본문 전체를 본다.
        visible = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
        visible = re.sub(r"<(script|style)\b.*?</\1>", " ", visible, flags=re.S | re.I)
        visible = re.sub(r"<[^>]+>", " ", visible)
        self.assertNotIn("story", visible.lower(), "화면 문구에 내부 용어가 남았다")
        self.assertIn("중복 보도를 합친 선정 사건 기준", html)
        # app.js 는 식별자에도 story 가 들어가므로 알려진 문구만 못 박는다.
        for jargon in ("브리핑 story", "briefing story", "story-level", "story-v2",
                       "동일 story", "복수매체 story", "선정 story", "story ${"):
            self.assertNotIn(jargon, script, jargon)
        for phrase in ("동일 사건 중복 보도 제거", "선정 사건 ", "동일 사건 보도 "):
            self.assertIn(phrase, script, phrase)

    def test_keyword_comparison_follows_the_period_toggle(self):
        """7일/30일/분기/반기/1년 토글은 키워드 비교의 **비교 상대**까지 바꾼다.

        build_data.py 는 기간마다 자기 직전 구간을 집계해 tag_comparison 에 싣는다.
        화면이 비교를 붙일지는 기간이 아니라 previous_period_complete 로 정해야
        한다 — 7일에 묶어 두면 archive 가 길어져도 30일은 영영 비교가 안 붙는다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        # 비교 가능 여부는 comparisonModeFor() 하나로 정한다 — 기간으로 잠그면
        # 안 되고(previous_period_complete 기준), 키워드 표와 워드 클라우드가
        # 각자 다시 판정하면 같은 기간에서 둘이 다른 말을 할 수 있다
        # (2026-08-30: 구름은 rows.some(row => row.prev != null) 로 따로
        # 판정하다가 기간을 바꾸면 신규/증가/감소 배지가 조용히 사라졌다).
        self.assertIn(
            "function comparisonModeFor(pdata, weekMode = isWeekPeriod()) {",
            script, "비교 여부를 기간으로 잠그면 안 된다")
        self.assertIn("Boolean(pdata.previous_period_complete)", script)
        table = script[script.index("function renderKeywordTable"):]
        table = table[:table.index("\nfunction ")]
        self.assertIn("comparisonModeFor(pdata, weekMode)", table)
        cloud = script[script.index("function renderWordCloud("):]
        cloud = cloud[:cloud.index("\nfunction ")]
        self.assertIn("comparisonModeFor(periodData())", cloud,
                       "워드 클라우드도 표와 같은 소스로 비교 가능 여부를 정해야 한다")
        self.assertIn("function previousPeriodLabel", script)
        self.assertIn("function previousPeriodRange", script)
        # 표 머리줄·해석문·모바일 라벨 어디에도 '이번 주/전주'가 박혀 있으면 안 된다.
        for hardcoded in ("이번 주", "전주"):
            self.assertNotIn(hardcoded, table, hardcoded)
        self.assertIn('id="keywordMeta"', html)
        self.assertIn("--kw-now-label", script)
        self.assertIn('content: var(--kw-now-label', style)
        self.assertIn('content: var(--kw-prev-label', style)
        # 비교 구간이 없는 기간에서는 빈 칸이 라벨만 남기지 않아야 한다.
        self.assertIn(".keyword-row > span:empty { display: none; }", style)
        # 기간마다 previous 창이 실제로 계산돼 나오는가(계약 확인).
        periods = json.loads((DATA_DIR / "trend.json").read_text(encoding="utf-8"))["periods"]
        for days in ("7", "30", "90", "180", "365"):
            self.assertIn("previous_period_complete", periods[days], days)
            self.assertIn("requested_start", periods[days], days)
            self.assertEqual(len(periods[days]["tag_comparison"]) <= 12, True, days)

    def test_keyword_status_badge_carries_icon_and_text_not_just_colour(self):
        """신규·증가·감소 구분이 색 하나뿐이면 옅다는 지적 — 기호·글자를 함께 낸다.

        예전 버그: delta<0(감소)도 delta<3 조건에 걸려 '이어짐'(변화 없음과
        같은 문구)으로 묶였다. 옆 칸엔 "−5"가 빨갛게 찍혀 있는데 상태 칸은
        '변화 없다'고 말하는 모순이었다. 실제 판정 로직은
        web/tests/trend_period_state.mjs(keywordStatusTone)가 실행해서 본다.
        """
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn("function keywordStatusTone(row)", script)
        table = script[script.index("function renderKeywordTable"):]
        table = table[:table.index("\nfunction ")]
        self.assertIn("keywordStatusTone(row)", table)
        self.assertIn('class="kw-status ${tone}"', table)
        self.assertNotIn('(row.delta || 0) >= 3 ? "늘어남" : "이어짐"', script,
                         "감소가 '이어짐'으로 묶이던 옛 버그가 돌아왔다")
        for tone in (".kw-status.new", ".kw-status.up", ".kw-status.down", ".kw-status.flat"):
            self.assertIn(tone, style, tone)
        # --r-*: 0 으로 라운드를 잠근 화면이라 새 배지도 둥근 필이 아니라 각진 칩.
        self.assertIn("border-radius: var(--r-1)", style[style.index(".kw-status {"):][:120])
        self.assertIn('id="keywordSort"', html)

    def test_p2_archive_tracking_sort_filters_and_highlight_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        for element_id in ("archivePeriod", "archiveVerification", "archiveSort"):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn('class="tracking-period"', script)
        self.assertIn("function markMatch", script)
        self.assertIn("<mark>", script)

    def test_p2_loading_empty_and_error_states_exist(self):
        html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn("skeleton-card", html)
        self.assertIn('class="empty-state"', script)
        self.assertIn('class="error-state"', script)
        self.assertIn("다시 시도", script)
        self.assertIn("@keyframes skeleton-pulse", style)

    def test_ci_persists_embeddings_and_fails_on_web_smoke_errors(self):
        repo_root = ROOT.parent
        crawl = (repo_root / ".github" / "workflows" / "crawl.yml").read_text(encoding="utf-8")
        daily = (repo_root / ".github" / "workflows" / "daily-brief.yml").read_text(encoding="utf-8")
        self.assertIn("actions/cache/restore@v4", crawl)
        self.assertIn("actions/cache/save@v4", crawl)
        self.assertIn("Restore embeddings cache", daily)
        self.assertIn("gemini-embedding-2", crawl)
        # 백필 창은 **워크플로에 적지 않는다.** 예전에는 `--window-days 21` 을 여기서
        # 확인했는데, 그 숫자는 `build_data.ISSUE_WINDOW_DAYS` 와 같아야만 뜻이 있다.
        # 두 곳에 각각 적혀 있으면 창을 옮길 때 이 줄이 조용히 뒤처지고, 그러면 창
        # 안에 있는데 벡터가 없는 기사가 생긴다 — 그 기사는 `in_review_band` 에서
        # `embedding_similarity=None` 으로 탈락해 회색지대에 들어가지도 못한다.
        # 그래서 지금 잠그는 것은 숫자가 아니라 **결합**이다.
        for workflow in (crawl, daily):
            self.assertIn("python embedding_pipeline.py", workflow)
            self.assertNotIn("--window-days", workflow)
        self.assertEqual(embedding_pipeline.ISSUE_WINDOW_DAYS, build_data.ISSUE_WINDOW_DAYS)
        self.assertGreater(embedding_pipeline.EMBEDDING_RETENTION_DAYS,
                           build_data.ISSUE_WINDOW_DAYS)
        self.assertIn("--require-nonzero", daily)
        self.assertNotIn("- name: Smoke test live site\n        continue-on-error: true", crawl)
        self.assertNotIn("- name: Render smoke (라이브 화면 검증)\n        if: always() && steps.claim.conclusion == 'success'\n        continue-on-error: true", daily)


class SelectionStatsTests(unittest.TestCase):
    """통계 레코드는 hash 가 없어 append 로 쌓인다 — 읽는 쪽이 하나를 고른다."""

    @staticmethod
    def _row(day, status, stamp, below=0):
        return {"record_type": "selection_stats", "date": day,
                "pipeline_status": status, "generated_at": stamp,
                "domestic": {"candidate_count": 3, "selected_count": 1,
                             "below_floor_count": below},
                "overseas": {"candidate_count": 5, "selected_count": 2,
                             "below_floor_count": 0}}

    def test_latest_generated_at_wins(self):
        rows = [self._row("2026-08-03", "ok", "2026-08-03T07:00:00+09:00"),
                self._row("2026-08-03", "ok", "2026-08-03T07:40:00+09:00", below=4)]
        picked = build_data.pick_selection_stats(rows)["2026-08-03"]
        self.assertEqual(picked["domestic"]["below_floor_count"], 4)

    def test_failed_rerun_does_not_override_ok(self):
        """실패한 재실행이 정상 기록을 덮으면 사이트가 멀쩡한 날을 장애로 표시한다."""
        rows = [self._row("2026-08-03", "ok", "2026-08-03T07:00:00+09:00"),
                self._row("2026-08-03", "error", "2026-08-03T09:00:00+09:00")]
        self.assertEqual(
            build_data.pick_selection_stats(rows)["2026-08-03"]["pipeline_status"], "ok")

    def test_ok_after_error_is_taken(self):
        rows = [self._row("2026-08-03", "error", "2026-08-03T07:00:00+09:00"),
                self._row("2026-08-03", "ok", "2026-08-03T09:00:00+09:00")]
        self.assertEqual(
            build_data.pick_selection_stats(rows)["2026-08-03"]["pipeline_status"], "ok")

    def test_article_rows_ignored(self):
        rows = [{"date": "2026-08-03", "hash": "abc", "score": 12.0}]
        self.assertEqual(build_data.pick_selection_stats(rows), {})


class NewsWindowTests(unittest.TestCase):
    """경계 날짜의 회차가 반쪽이 되면 얼린 순서·기사 수가 어긋난다(deploy-web #169, #181)."""

    CUTOFF = "2026-08-09"

    def test_older_article_in_a_window_briefing_stays(self):
        # 08-09 회차에 실린 08-04 원안위 기사 — 회차와 함께 남는다
        item = {"article_date": "2026-08-04", "briefing_date": "2026-08-09"}
        self.assertTrue(build_data.in_news_window(item, self.CUTOFF))

    def test_briefing_leaves_the_window_whole(self):
        item = {"article_date": "2026-08-04", "briefing_date": "2026-08-08"}
        self.assertFalse(build_data.in_news_window(item, self.CUTOFF))

    def test_unsent_articles_are_cut_by_article_date(self):
        self.assertTrue(build_data.in_news_window({"article_date": "2026-08-09"}, self.CUTOFF))
        self.assertFalse(build_data.in_news_window(
            {"article_date": "2026-08-08", "briefing_date": None}, self.CUTOFF))


class EmptyBriefingRowTests(unittest.TestCase):
    """하한에 전부 걸린 날은 브리핑 행 자체가 안 생긴다 — 그러면 화면이 사유를 못 말한다.

    브리핑 날짜는 '발송된 기사'에서 나오므로(dates = news_items 의 briefing_date),
    선정이 0건이면 briefings 에 행이 없다. 통계만 있는 날을 빈 행으로 채운다.
    """

    def _news(self, day):
        return [{
            "hash": f"h{day}", "briefing_date": day, "article_date": day,
            "region": "해외", "title_kr": "제목", "summary": "요약",
            "topics": [], "canonical_tags": [], "source_type": "media",
            "evidence_role": "original", "url": "https://example.com/a",
            "publisher": "Example", "domain": "example.com",
        }]

    def _stats(self, day, below, candidates):
        half = {"candidate_count": candidates // 2, "selected_count": 0,
                "below_floor_count": below // 2}
        return {"date": day, "pipeline_status": "ok",
                "generated_at": f"{day}T07:30:00+09:00",
                "domestic": dict(half), "overseas": dict(half)}

    def test_all_cut_day_still_gets_a_row(self):
        stats = {"2026-08-01": self._stats("2026-08-01", 0, 2),
                 "2026-08-02": self._stats("2026-08-02", 6, 6)}
        rows = build_data.build_briefings(self._news("2026-08-01"), [], "", {}, stats)
        by_date = {row["date"]: row for row in rows}
        self.assertIn("2026-08-02", by_date)
        cut = by_date["2026-08-02"]
        self.assertEqual(cut["issue_count"], 0)
        self.assertEqual(cut["below_floor_count"], 6)
        self.assertEqual(cut["issues"], [])
        self.assertEqual(rows[0]["date"], "2026-08-02")  # briefings[0] 이 최신

    def test_all_cut_day_says_so_in_its_headline(self):
        """0건인 날의 headline 은 비면 안 된다 — 히어로가 아니라 목록·RSS 가 쓴다.

        같은 '0건' 상태를 daily_lead 는 EMPTY_HEADLINE 으로, empty_briefing_row 는
        빈 문자열로 적고 있었다. 빈 값은 아카이브 목록의 그날 행을 통째로 빈칸으로
        만들고, RSS 는 or 폴백에 걸려 "이번 주 원자력, 무엇이 달라졌나"라는 사실과
        다른 제목을 내보낸다. 2026-08-16 deploy-web 이 여기서 4건 실패했다.

        두 경로가 같은 문장을 쓰는지까지 묶는다 — 한쪽만 고치면 다시 갈라진다.
        """
        stats = {"2026-08-01": self._stats("2026-08-01", 0, 2),
                 "2026-08-02": self._stats("2026-08-02", 6, 6)}
        rows = build_data.build_briefings(self._news("2026-08-01"), [], "", {}, stats)
        cut = {row["date"]: row for row in rows}["2026-08-02"]
        self.assertEqual(cut["headline_kind"], "empty")
        self.assertTrue(cut["headline"])
        self.assertEqual(cut["headline"], build_data.daily_lead([])["headline"])
        self.assertLessEqual(len(cut["headline"]), build_data.HEADLINE_LIMIT)

    def test_does_not_backfill_before_the_data_window(self):
        stats = {"2026-05-01": self._stats("2026-05-01", 4, 4),
                 "2026-08-01": self._stats("2026-08-01", 0, 2)}
        rows = build_data.build_briefings(self._news("2026-08-01"), [], "", {}, stats)
        self.assertNotIn("2026-05-01", {row["date"] for row in rows})

    def test_selection_view_is_none_without_stats(self):
        """0 으로 채우면 '후보가 없었다'는 거짓 진술이 된다."""
        view = build_data.selection_view(None)
        self.assertIsNone(view["candidate_count"])
        self.assertIsNone(view["below_floor_count"])
        self.assertIsNone(view["pipeline_status"])

    def test_selection_view_sums_regions(self):
        view = build_data.selection_view(self._stats("2026-08-02", 6, 10))
        self.assertEqual(view["candidate_count"], 10)
        self.assertEqual(view["below_floor_count"], 6)
        self.assertEqual(view["pipeline_status"], "ok")


class SelectionOverrideTests(unittest.TestCase):
    """알고리즘 결과에 사람이 얹는 최종 판단. 적용 단위는 기사가 아니라 이슈다."""

    def _write(self, payload) -> Path:
        tmp = Path(tempfile.mkdtemp()) / "selection_overrides.json"
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return tmp

    def _load(self, payload):
        return build_data.load_selection_overrides(self._write(payload))

    def test_missing_date_is_ignored(self):
        """날짜가 없으면 한 번 승격한 이슈가 몇 달 뒤에도 맨 위에 남는다."""
        over = self._load({"promote": [{"hash8": "abcd1234"}]})
        self.assertEqual(over["promote"], {})

    def test_malformed_date_is_ignored(self):
        over = self._load({"promote": [{"hash8": "abcd1234", "date": "2026-8-3"}]})
        self.assertEqual(over["promote"], {})

    def test_demote_beats_promote_on_same_hash(self):
        over = self._load({
            "promote": [{"hash8": "abcd1234", "date": "2026-08-03"}],
            "demote": [{"hash8": "abcd1234", "date": "2026-08-03"}],
        })
        self.assertEqual(over["promote"], {})
        self.assertIn(("abcd1234", "2026-08-03"), over["demote"])

    def test_default_demote_action_is_hide(self):
        over = self._load({"demote": [{"hash8": "abcd1234", "date": "2026-08-03"}]})
        self.assertEqual(over["demote"][("abcd1234", "2026-08-03")], "hide_from_today")

    def test_unknown_action_falls_back_to_hide(self):
        over = self._load({"demote": [{"hash8": "abcd1234", "date": "2026-08-03",
                                       "action": "explode"}]})
        self.assertEqual(over["demote"][("abcd1234", "2026-08-03")], "hide_from_today")

    def test_promotion_injects_briefing_date(self):
        """미발송 기사는 briefing_date 가 없어 배열에 아예 없다 — 정렬로는 못 올린다."""
        over = self._load({"promote": [{"hash8": "abcd1234", "date": "2026-08-03"}]})
        visible = [{"hash": "abcd1234ffff", "briefing_date": None}]
        self.assertEqual(build_data.apply_promotions(visible, over), 1)
        self.assertEqual(visible[0]["briefing_date"], "2026-08-03")
        self.assertTrue(visible[0]["promoted_by_editor"])

    def test_promotion_of_unknown_hash_is_reported_not_fatal(self):
        over = self._load({"promote": [{"hash8": "nosuch01", "date": "2026-08-03"}]})
        visible = [{"hash": "abcd1234ffff", "briefing_date": None}]
        self.assertEqual(build_data.apply_promotions(visible, over), 0)
        self.assertEqual(visible[0]["briefing_date"], None)
        build_data.report_unmatched_overrides(over)  # 죽지 않는다

    def test_hide_takes_only_the_listed_article(self):
        """클러스터째 숨기면 나중에 합쳐진 정상 기사까지 사라진다(2026-10-25 9/24 실측)."""
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": "2026-08-03",
                                       "action": "hide_from_today"}]})
        members = [{"hash": "aaaa1111zzzz"}, {"hash": "bbbb2222zzzz"}]
        kept, hidden = build_data.split_hidden_members(members, "2026-08-03", over)
        self.assertEqual([m["hash"] for m in kept], ["bbbb2222zzzz"])
        self.assertEqual([m["hash"] for m in hidden], ["aaaa1111zzzz"])
        self.assertIn(("aaaa1111", "2026-08-03"), over["matched"])

    def test_hide_is_scoped_to_the_date(self):
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": "2026-08-03"}]})
        kept, hidden = build_data.split_hidden_members(
            [{"hash": "aaaa1111zzzz"}], "2026-08-02", over)
        self.assertEqual((len(kept), len(hidden)), (1, 0))

    def test_demote_only_is_not_hidden(self):
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": "2026-08-03",
                                       "action": "demote_only"}]})
        kept, hidden = build_data.split_hidden_members(
            [{"hash": "aaaa1111zzzz"}], "2026-08-03", over)
        self.assertEqual((len(kept), len(hidden)), (1, 0))

    def test_verdict_is_scoped_to_the_date(self):
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": "2026-08-03"}]})
        members = [{"hash": "aaaa1111zzzz"}]
        self.assertEqual(build_data.override_verdict(members, "2026-08-02", over), "")

    def test_demote_only_keeps_the_issue(self):
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": "2026-08-03",
                                       "action": "demote_only"}]})
        self.assertEqual(
            build_data.override_verdict([{"hash": "aaaa1111zz"}], "2026-08-03", over),
            "demote")

    def test_cluster_with_both_verdicts_demotes(self):
        over = self._load({
            "promote": [{"hash8": "aaaa1111", "date": "2026-08-03"}],
            "demote": [{"hash8": "bbbb2222", "date": "2026-08-03",
                        "action": "demote_only"}],
        })
        members = [{"hash": "aaaa1111zz"}, {"hash": "bbbb2222zz"}]
        self.assertEqual(build_data.override_verdict(members, "2026-08-03", over),
                         "demote")

    def test_pin_does_not_cross_regions(self):
        """해외 이슈를 올려도 국내 자리를 먹으면 안 된다."""
        rows = [
            {"region": "국내", "importance": "nice_to_know", "sort_score": 20.0,
             "last_seen": "2026-08-03", "editor_pin": 0, "title": "국내1"},
            {"region": "해외", "importance": "nice_to_know", "sort_score": 1.0,
             "last_seen": "2026-08-03", "editor_pin": 1, "title": "승격 해외"},
            {"region": "해외", "importance": "must_read", "sort_score": 30.0,
             "last_seen": "2026-08-03", "editor_pin": 0, "title": "해외 강자"},
        ]
        build_data.order_issue_rows(rows)
        overseas = [row["title"] for row in rows if row["region"] == "해외"]
        self.assertEqual(overseas[0], "승격 해외")   # 자기 지역 안에서는 최상단
        self.assertEqual(rows[0]["region"], "국내")  # 지역 맞물림은 그대로

    def test_scheduled_event_does_not_take_the_lead(self):
        """아직 안 열린 회의를 '가장 먼저 볼 이슈'로 세우지 않는다.

        사용자 지적(2026-08-10): must_read 가 0건인 날 selection_score 만 남는데
        그 점수가 '국내 정책 결정'에 크게 가중돼(korea_relevance 3) 회의 예고
        기사가 1번 자리를 가져갔다. 점수가 더 높아도 예고는 뒤로 민다.
        """
        rows = [
            {"region": "국내", "importance": "nice_to_know", "sort_score": 22.7,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "회의 예고",
             "representative_article": {"event_date_type": "scheduled"}},
            {"region": "해외", "importance": "nice_to_know", "sort_score": 16.7,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "실제로 벌어진 일",
             "representative_article": {"event_date_type": "occurrence"}},
        ]
        build_data.order_issue_rows(rows)
        self.assertEqual(rows[0]["title"], "실제로 벌어진 일")

    def test_scheduled_demotion_never_beats_importance(self):
        """등급이 먼저다 — must_read 예고가 nice_to_know 사건에 밀리면 안 된다."""
        rows = [
            {"region": "국내", "importance": "must_read", "sort_score": 1.0,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "중대 예고",
             "representative_article": {"event_date_type": "scheduled"}},
            {"region": "국내", "importance": "nice_to_know", "sort_score": 99.0,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "잡담",
             "representative_article": {"event_date_type": "occurrence"}},
        ]
        build_data.order_issue_rows(rows)
        self.assertEqual(rows[0]["title"], "중대 예고")

    def test_missing_event_type_is_not_treated_as_scheduled(self):
        """event_date_type 은 실측 선두 24건 중 22건이 unknown 이다. 모르는 것을
        예고로 몰면 규칙이 사실상 전체 순서를 뒤집는다."""
        rows = [
            {"region": "국내", "importance": "nice_to_know", "sort_score": 20.0,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "판정 없음"},
            {"region": "해외", "importance": "nice_to_know", "sort_score": 10.0,
             "last_seen": "2026-08-10", "editor_pin": 0, "title": "발생",
             "representative_article": {"event_date_type": "occurrence"}},
        ]
        build_data.order_issue_rows(rows)
        self.assertEqual(rows[0]["title"], "판정 없음")

    def test_pin_is_stripped_from_output(self):
        rows = [{"region": "국내", "importance": "must_read", "sort_score": 1.0,
                 "last_seen": "2026-08-03", "editor_pin": 1}]
        build_data.order_issue_rows(rows)
        self.assertNotIn("editor_pin", rows[0])
        self.assertNotIn("sort_score", rows[0])

    def test_repo_template_parses_into_the_expected_shape(self):
        """**비어 있어야 한다고 못 박지 않는다.** 이 파일은 쓰라고 있는 자리다.

        예전 이름은 `..._is_valid_and_empty` 였고 항목이 하나라도 들어오면 실패했다.
        즉 문서가 권하는 대로 편집자가 한 건 내리는 순간 CI 가 빨개지고 배포가
        막혔다(2026-08-11 실측). 검증할 값어치가 있는 것은 '비었나'가 아니라
        '읽히는 모양인가'다.
        """
        over = build_data.load_selection_overrides()
        for bucket in ("promote", "demote"):
            self.assertIsInstance(over[bucket], dict)
            for key, action in over[bucket].items():
                self.assertIsInstance(key, tuple)
                self.assertEqual(len(key), 2)
                hash8, day = key
                self.assertRegex(hash8, r"^[0-9a-f]{8}$")
                self.assertRegex(day, r"^\d{4}-\d{2}-\d{2}$")
                self.assertTrue(str(action))

    # ---- build_briefings 통합 — 클러스터 누수 회귀 방지 --------------------

    @staticmethod
    def _member(article_hash, day, title):
        return {
            "hash": article_hash, "briefing_date": day, "article_date": day,
            "region": "해외", "title_kr": title, "title": title, "summary": "요약",
            "implication": "", "why_important": "", "importance": "nice_to_know",
            "topics": [], "canonical_tags": [], "tags": [],
            "source_type": "media", "evidence_role": "original",
            "url": "https://example.com/a", "publisher": "Example",
            "domain": "example.com", "selection_score": 10.0,
        }

    def _two_member_issue(self, day):
        members = [self._member("aaaa1111zzzz", day, "묶인 기사 하나"),
                   self._member("bbbb2222zzzz", day, "묶인 기사 둘")]
        return members, [{"issue_id": "issue-x", "first_seen": day, "members": members}]

    def test_hiding_one_member_keeps_the_card_on_the_other(self):
        """나중에 같은 묶음에 합쳐진 정상 기사까지 숨기면 안 된다 — 카드는 남은 기사로 선다.

        2026-10-25 빌드에서 9/24 c437e5bb 를 내린 묶음에 70ef22d4 가 붙어 같이 빠졌다.
        """
        day = "2026-08-03"
        members, issues = self._two_member_issue(day)
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": day,
                                       "action": "hide_from_today"}]})
        rows = build_data.build_briefings(members, issues, "", {}, None, over)
        self.assertEqual(rows[0]["issue_count"], 1)
        issue = rows[0]["issues"][0]
        self.assertEqual(issue["current_article_count"], 1)
        self.assertEqual(issue["representative_article"]["hash"], "bbbb2222zzzz")
        self.assertNotIn("aaaa1111zzzz",
                         [article["hash"] for article in issue["related_articles"]])

    def test_hiding_every_member_removes_the_card(self):
        """그날 같은 사건 기사가 여럿이면 전부 적어야 카드가 사라진다."""
        day = "2026-08-03"
        members, issues = self._two_member_issue(day)
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": day},
                                      {"hash8": "bbbb2222", "date": day}]})
        rows = build_data.build_briefings(members, issues, "", {}, None, over)
        self.assertEqual(rows[0]["issue_count"], 0)
        self.assertEqual(rows[0]["issues"], [])
        self.assertEqual(rows[0]["article_count"], 0)

    def test_hidden_articles_drop_from_counts(self):
        """숨긴 기사만 '오늘 수집 기사 N건'에서 빠진다 — 남은 카드 기사는 그대로 센다."""
        day = "2026-08-03"
        members, issues = self._two_member_issue(day)
        over = self._load({"demote": [{"hash8": "aaaa1111", "date": day}]})
        rows = build_data.build_briefings(members, issues, "", {}, None, over)
        self.assertEqual(rows[0]["article_count"], 1)

    def test_without_override_the_issue_survives(self):
        day = "2026-08-03"
        members, issues = self._two_member_issue(day)
        rows = build_data.build_briefings(members, issues, "", {}, None, None)
        self.assertEqual(rows[0]["issue_count"], 1)
        self.assertEqual(rows[0]["article_count"], 2)


class OpenQuestionTests(unittest.TestCase):
    """이슈에 붙일 '아직 확정되지 않은 것'은 대표 기사가 아니라 이슈에서 고른다."""

    @staticmethod
    def _member(hash_, question, **kw):
        row = {"hash": hash_, "open_question": question, "briefing_date": "2026-08-03",
               "article_date": "2026-08-03", "source_type": "media",
               "evidence_role": "original"}
        row.update(kw)
        return row

    def test_none_when_no_member_has_one(self):
        members = [self._member("a", ""), self._member("b", None)]
        self.assertEqual(build_data.pick_open_question(members), "")

    def test_official_source_wins_over_representative(self):
        """미확정 내용은 대표 기사엔 없고 공식 기사에만 있는 경우가 흔하다."""
        members = [
            self._member("a", "언론이 쓴 미확정 문장"),
            self._member("b", "규제기관이 밝힌 미확정 문장", source_type="official"),
        ]
        self.assertEqual(build_data.pick_open_question(members),
                         "규제기관이 밝힌 미확정 문장")

    def test_tier1_wins_when_no_official(self):
        members = [
            self._member("a", "일반 매체 문장"),
            self._member("b", "전문지 문장", source_tier=1),
        ]
        self.assertEqual(build_data.pick_open_question(members), "전문지 문장")

    def test_falls_back_to_latest_filled(self):
        members = [
            self._member("a", "오래된 문장", article_date="2026-08-01"),
            self._member("b", "최신 문장", article_date="2026-08-03"),
        ]
        self.assertEqual(build_data.pick_open_question(members), "최신 문장")

    def test_whitespace_only_is_not_a_value(self):
        self.assertEqual(build_data.pick_open_question([self._member("a", "   ")]), "")

    def test_records_without_the_field_load_fine(self):
        """기존 아카이브 400여 건은 전부 이 필드가 없다."""
        self.assertEqual(build_data.pick_open_question([{"hash": "a"}]), "")


class ReportPickTests(unittest.TestCase):
    """보고서 추천의 주제·이유·각도를 빌드와 보고서 탭까지 보존한다."""

    def test_topic_comes_from_the_articles_not_the_screen(self):
        picked = build_data.pick_report_topic([
            {"article_date": "2026-08-01", "report_pick": ""},
            {"article_date": "2026-08-03", "report_pick": "중국 신규 원전 8기 승인의 정책 함의"},
        ])
        self.assertEqual(picked, "중국 신규 원전 8기 승인의 정책 함의")

    def test_no_pick_is_an_empty_string_not_a_placeholder(self):
        self.assertEqual(build_data.pick_report_topic([{"article_date": "2026-08-03"}]), "")

    def test_report_metadata_comes_from_the_same_latest_article(self):
        picked = build_data.pick_report_metadata([
            {"article_date": "2026-08-01", "report_pick": "옛 후보", "report_pick_why": "옛 이유"},
            {"article_date": "2026-08-03", "report_pick": "새 후보", "report_pick_why": "새 이유",
             "report_pick_angles": ["정책", "산업", ""]},
        ])
        self.assertEqual(picked, ("새 후보", "새 이유", ["정책", "산업"]))

    def test_badge_stays_compact_while_report_view_shows_angles(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function reportPickBadge", script)
        self.assertIn("보고서 검토 추천", script)
        badge = script.split("function reportPickBadge(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("esc(topic)", badge, "추천 주제는 title 속성으로도 이스케이프해야 한다")
        self.assertNotIn("report_pick_angles", badge)
        report = script.split("function renderReportCandidates(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("report_pick_why", report)
        self.assertIn("report_pick_angles", report)
        self.assertIn("보고서 자료팩 복사", report)

    def test_badge_is_legible_on_the_dark_evidence_rail(self):
        """근거 패널 머리는 딥 포레스트 배경이다 — 밝은 배경용 색을 그대로 쓰면 묻힌다."""
        style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".report-pick-badge", style)
        self.assertIn(".rail-badges .report-pick-badge", style)


class WeeklyReportTests(unittest.TestCase):
    """주간 판세 — 문장마다 근거를 붙인다. 전역 목록만으로는 같은 칩이 반복된다."""

    ROWS = [
        {"issue_id": "issue-1", "title": "체코 두코바니 본계약", "last_seen": "2026-08-01",
         "related_articles": [{"hash": "aaaaaaaa1111"}]},
        {"issue_id": "issue-2", "title": "미국 NRC 규정 개정", "last_seen": "2026-07-30",
         "related_articles": [{"hash": "bbbbbbbb2222"}]},
        {"issue_id": "issue-3", "title": "지난달 이슈", "last_seen": "2026-07-01",
         "related_articles": [{"hash": "cccccccc3333"}]},
    ]

    def _store(self, tmp: Path, **overrides):
        report = {"week_id": "2026-W31", "week_start": "2026-07-27",
                  "week_end": "2026-08-02", "source_issue_count": 99,
                  "weekly_intro": "흐름",
                  "policy_shifts": [{"what": "변화", "so_what": "함의",
                                     "evidence_hashes": ["aaaaaaaa", "deadbeef"]}],
                  "theme_moves": [], "khnp_direct": "", "watchpoints": ["다음 주"],
                  "key_events": []}
        report.update(overrides)
        (tmp / "weekly_reports.json").write_text(
            json.dumps({"schema_version": 1, "reports": {"2026-W31": report}},
                       ensure_ascii=False), encoding="utf-8")

    def _load(self, tmp: Path, rows=None):
        original = build_data.BOT_DIR
        build_data.BOT_DIR = tmp
        try:
            return build_data.load_weekly_report(self.ROWS if rows is None else rows)
        finally:
            build_data.BOT_DIR = original

    def test_missing_file_returns_none(self):
        """리포트 없는 주(목요일 이전)에는 기존 정량 트렌드만 그린다."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(self._load(Path(tmp)))

    def test_short_hash_resolves_to_issue_chip(self):
        """봇은 hash 앞 8자리만 남긴다 — 전체 hash 색인으로는 하나도 안 걸린다."""
        with tempfile.TemporaryDirectory() as tmp:
            self._store(Path(tmp))
            report = self._load(Path(tmp))
            chips = report["policy_shifts"][0]["evidence"]
            self.assertEqual([c["issue_id"] for c in chips], ["issue-1"])
            self.assertNotIn("evidence_hashes", report["policy_shifts"][0])

    def test_unknown_hash_only_empties_the_chip(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._store(Path(tmp), policy_shifts=[
                {"what": "변화", "evidence_hashes": ["deadbeef"]}])
            report = self._load(Path(tmp))
            self.assertEqual(report["policy_shifts"][0]["evidence"], [])
            self.assertEqual(report["policy_shifts"][0]["what"], "변화")

    def test_delivery_claim_metadata_is_not_exported_publicly(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._store(Path(tmp), _automation={
                "message_html": "private durable claim",
                "telegram": {"status": "sent", "chat_id": "must-not-leak"},
            })
            report = self._load(Path(tmp))
            self.assertNotIn("_automation", report)
            self.assertNotIn("must-not-leak", json.dumps(report, ensure_ascii=False))

    def test_issue_count_recomputed_from_real_merges(self):
        """봇은 제목 정규화로 어림잡을 수밖에 없지만 웹에는 실제 병합 결과가 있다."""
        with tempfile.TemporaryDirectory() as tmp:
            self._store(Path(tmp))
            report = self._load(Path(tmp))
            self.assertEqual(report["source_issue_count"], 2)  # 지난달 이슈는 제외

    def test_every_week_is_exported_not_just_the_latest(self):
        """🔴 최신 한 주만 내보내면 화면이 어느 날짜를 열든 같은 주를 말한다.

        실측(2026-08-16): 저장된 2주치(W32 8/1~8/7 · W33 8/8~8/14) 중 W33 하나만
        사이트로 나가서, 7월 브리핑에도 8/8~14 결론이 붙고 이번 주 브리핑에는
        지난주 결론이 '오늘 분석'처럼 붙었다.

        키가 week_id 가 아니라 week_start 인 이유: week_id 는 ISO 주차(월~일)인데
        리포트 구간은 토~금이라 둘이 어긋난다. 화면은 날짜로 구간을 계산해 맞춘다.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            reports = {
                "2026-W32": {"week_id": "2026-W32", "week_start": "2026-08-01",
                             "week_end": "2026-08-07", "policy_shifts": [{"what": "W32 결론"}],
                             "watchpoints": ["W32 확인"], "theme_moves": [], "key_events": []},
                "2026-W33": {"week_id": "2026-W33", "week_start": "2026-08-08",
                             "week_end": "2026-08-14", "policy_shifts": [{"what": "W33 결론"}],
                             "watchpoints": ["W33 확인"], "theme_moves": [], "key_events": []},
            }
            (path / "weekly_reports.json").write_text(
                json.dumps({"schema_version": 1, "reports": reports}, ensure_ascii=False),
                encoding="utf-8")
            original = build_data.BOT_DIR
            build_data.BOT_DIR = path
            try:
                exported = build_data.load_weekly_reports(self.ROWS)
                latest = build_data.load_weekly_report(self.ROWS)
            finally:
                build_data.BOT_DIR = original

            self.assertEqual({"2026-08-01", "2026-08-08"}, set(exported))
            self.assertEqual("W32 결론", exported["2026-08-01"]["policy_shifts"][0]["what"])
            self.assertEqual("W33 결론", exported["2026-08-08"]["policy_shifts"][0]["what"])
            # 트렌드 탭의 독립 패널은 최신 하나를 계속 쓴다 — 선택 날짜와 무관하다.
            self.assertEqual("W33 결론", latest["policy_shifts"][0]["what"])

    def test_exported_weeks_do_not_share_mutated_rows(self):
        """한 주를 가공하면서 다른 주의 원본을 건드리면 안 된다."""
        with tempfile.TemporaryDirectory() as tmp:
            self._store(Path(tmp))
            original = build_data.BOT_DIR
            build_data.BOT_DIR = Path(tmp)
            try:
                exported = build_data.load_weekly_reports(self.ROWS)
                raw = json.loads((Path(tmp) / "weekly_reports.json").read_text(encoding="utf-8"))
            finally:
                build_data.BOT_DIR = original
            self.assertIn("evidence", exported["2026-07-27"]["policy_shifts"][0])
            # 원본 파일의 evidence_hashes 는 그대로다.
            self.assertIn("evidence_hashes",
                          raw["reports"]["2026-W31"]["policy_shifts"][0])

    def test_upcoming_rows_are_kept_out_of_the_public_payload(self):
        """예정 코너가 꺼져 있는 동안에는 화면 데이터에 실리지 않는다.

        저장본(weekly_reports.json)에는 계속 남는다 — 일정 추출은 그대로 돌고,
        Event Calendar 를 설계할 때 지난 주차로 대조할 재료가 그것뿐이다.
        여기서 막는 것은 **브라우저까지 나가는 것**이다: 안 그리기로 한 코너를
        페이로드에 실어 두면 언젠가 누가 그걸 그린다.

        키는 남긴다(빈 목록). 스키마를 흔들면 flag 와 무관한 코드가 같이 깨진다.
        """
        upcoming = [{"key": "aaaaaaaa1111", "title": "한수원 주민 설명회",
                     "date": "2026-09-01", "precision": "day"}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self._store(path, upcoming=upcoming)
            report = self._load(path)
            raw = json.loads((path / "weekly_reports.json").read_text(encoding="utf-8"))
        self.assertEqual(report["upcoming"], [])
        # 저장본은 그대로다 — 화면에서 껐다고 재료까지 지우지 않는다.
        self.assertEqual(raw["reports"]["2026-W31"]["upcoming"], upcoming)

    def test_the_other_corners_are_not_touched_by_the_upcoming_flag(self):
        """예정만 끈다 — 핵심사건·국가별 단신은 이슈 링크까지 그대로 붙는다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self._store(
                path,
                top_stories=[{"key": "aaaaaaaa1111", "title": "체코 두코바니 본계약"}],
                country_briefs=[{"key": "bbbbbbbb2222", "country": "US",
                                 "country_kr": "미국", "title": "미국 NRC 규정 개정"}],
                upcoming=[{"key": "cccccccc3333", "title": "지난달 이슈",
                           "date": "2026-09-01", "precision": "day"}])
            report = self._load(path)
        self.assertEqual(report["top_stories"][0]["issue_id"], "issue-1")
        self.assertEqual(report["country_briefs"][0]["issue_id"], "issue-2")
        self.assertEqual(report["upcoming"], [])

    def test_corrupt_file_does_not_break_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "weekly_reports.json").write_text("{ 깨진", encoding="utf-8")
            self.assertIsNone(self._load(Path(tmp)))


class TopicWeekAggregationTests(unittest.TestCase):
    """주제별 주간 추이는 이슈를 센다. 기사×주제 쌍이 아니다.

    실측 2026-08-08: 쌍 기준 주별 합계 22 / 59 / 86 / 580 — 그 주 실제 이슈는
    73건인데 한 주제가 185건으로 떴다. 아카이브가 최근 2주만 밀도 있어서 화살표가
    보도량이 아니라 수집량을 말하고 있었다. 이슈 기준으로는 80 / 85 / 102.
    """

    FULL_WEEK = ["2026-07-20", "2026-07-21", "2026-07-22", "2026-07-23",
                 "2026-07-24", "2026-07-25", "2026-07-26"]

    @staticmethod
    def _issue(topics, first, last):
        return {"topics": topics, "first_seen": first, "last_seen": last}

    def test_one_issue_counts_once_per_week_no_matter_how_many_articles(self):
        rows = [self._issue(["smr"], "2026-07-20", "2026-07-24")]
        weeks, series = build_data.build_topic_weeks(rows, self.FULL_WEEK)
        self.assertEqual(weeks, ["2026-W30"])
        self.assertEqual(series["smr"], [1])

    def test_multi_topic_issue_lands_in_each_topic(self):
        rows = [self._issue(["smr", "newbuild"], "2026-07-20", "2026-07-20")]
        _, series = build_data.build_topic_weeks(rows, self.FULL_WEEK)
        self.assertEqual(series["smr"], [1])
        self.assertEqual(series["newbuild"], [1])

    def test_partial_weeks_are_dropped(self):
        """브리핑 2일짜리 주는 화살표가 보도량이 아니라 달력을 말한다."""
        dates = ["2026-07-18", "2026-07-19"] + self.FULL_WEEK
        rows = [self._issue(["smr"], "2026-07-18", "2026-07-24")]
        weeks, series = build_data.build_topic_weeks(rows, dates)
        self.assertEqual(weeks, ["2026-W30"], "W29 는 브리핑 2일뿐인데 남았다")
        self.assertEqual(series["smr"], [1])

    def test_issue_spanning_two_full_weeks_counts_in_both(self):
        dates = self.FULL_WEEK + ["2026-07-27", "2026-07-28", "2026-07-29",
                                  "2026-07-30", "2026-07-31", "2026-08-01"]
        rows = [self._issue(["smr"], "2026-07-24", "2026-07-28")]
        weeks, series = build_data.build_topic_weeks(rows, dates)
        self.assertEqual(weeks, ["2026-W30", "2026-W31"])
        self.assertEqual(series["smr"], [1, 1])

    def test_fallback_buckets_are_excluded(self):
        """잔여 버킷의 증감은 분류기 정확도지 보도량이 아니다.

        `policy_general`·`research` 는 다른 주제가 하나도 안 붙었을 때만 달린다.
        실측 2026-08-08 라이브: '원자력 정책 ▼ 16% → 1%' — 정책 보도가 사라진 게
        아니라 구체 주제로 더 잘 붙은 것이었다.
        """
        rows = [self._issue(["policy_general"], "2026-07-20", "2026-07-20"),
                self._issue(["research"], "2026-07-20", "2026-07-20"),
                self._issue(["smr"], "2026-07-20", "2026-07-20")]
        _, series = build_data.build_topic_weeks(rows, self.FULL_WEEK)
        self.assertEqual(list(series), ["smr"])
        # 폴백인 이유가 코드에 남아 있어야 한다 — 규칙이 바뀌면 제외 목록도 바뀐다.
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        for topic in build_data.TOPIC_TREND_EXCLUDED:
            self.assertIn(f'not topics:\n        topics.append("{topic}")', source,
                          f"{topic} 은 더 이상 폴백이 아니다 — 제외 목록에서 빼라")

    def test_untagged_issues_are_skipped_not_counted_as_zero_topic(self):
        rows = [self._issue([], "2026-07-20", "2026-07-20"),
                self._issue(["smr"], "2026-07-20", "2026-07-20")]
        _, series = build_data.build_topic_weeks(rows, self.FULL_WEEK)
        self.assertEqual(list(series), ["smr"])

    @unittest.skipIf(SKIP_DATA_GATES, "배포 경로에서는 데이터 지표를 게이트로 쓰지 않는다")
    def test_live_data_weeks_are_within_the_front_end_gate(self):
        """실데이터에서 주별 합계가 2배 안에 들어와야 화면이 방향을 말한다.

        **이건 데이터 품질을 보는 자리이지 배포를 막는 자리가 아니다**
        (2026-08-11 발견). deploy-web.yml 은 `build_data.py` 로 데이터를 구운 **뒤에**
        테스트를 돌리고 그 다음에 배포하므로, 이 검사가 배포 경로에서 살아 있으면
        **뉴스가 한 주에 몰린 것만으로 CSS 오타 수정도 배포가 막힌다.** 실제로
        그 상태였다 — 주별 합계 [56, 50, 101], 비 2.02.

        `test_tracking_rate_meets_target` 이 2026-08-03 에 같은 이유로 이미 꺼졌는데
        (워크플로 주석이 그 사고를 적어 두고 있다) 이 검사만 표식이 빠져 있었다.
        같은 종류는 같은 취급을 받아야 한다.

        화면은 이 왜곡에 이미 견딘다 — 주별 **비중**으로 정규화하고 `8pp 이상·표본
        8건 이상`일 때만 방향을 말한다. 그래서 이 값이 넘어도 거짓 방향이 뜨지는
        않는다. 로컬·수동 실행에서는 계속 켜져 있어 눈에 띈다.
        """
        catalog = json.loads((ROOT / "public" / "data" / "issues.json").read_text(encoding="utf-8"))
        briefings = build_data.load_briefings_payload(ROOT / "public" / "data")
        weeks, series = build_data.build_topic_weeks(
            catalog, [row["date"] for row in briefings])
        if len(weeks) < 2:
            self.skipTest("온전한 주가 2개 미만")
        totals = [sum(values[i] for values in series.values()) for i in range(len(weeks))]
        self.assertLessEqual(max(totals) / min(totals), 2,
                             f"주별 합계 {totals} — 모수가 기울어 방향을 말할 수 없다")
        # 이슈 단위이므로 한 주의 합계가 카탈로그 전체 이슈 수를 넘을 수 없다
        # (한 이슈가 주제 여럿에 가더라도 주제 상위 6개만 남기므로).
        self.assertLess(max(totals), len(catalog))


class OpenQuestionRollupTests(unittest.TestCase):
    """trend.json 의 `open_questions` — 이슈 단위로 한 번씩, 최신순, 최대 5개.

    화면에서는 내렸다(주간 판세 코너 제거, 2026-08-08). 같은 문장이 카드의
    '다음 확인' 칸에 이미 있다. 데이터는 계속 굽는다 — 채움률이 올라오면
    쓸 데가 생긴다.
    """

    @staticmethod
    def _row(issue_id, question, last_seen="2026-08-01", importance="nice_to_know"):
        return {"issue_id": issue_id, "title": f"제목 {issue_id}",
                "open_question": question, "last_seen": last_seen,
                "importance": importance}

    def test_deduped_by_text(self):
        rows = [self._row("a", "같은 문장"), self._row("b", "같은 문장"),
                self._row("c", "다른 문장")]
        out = build_data.collect_open_questions(rows)
        self.assertEqual([row["text"] for row in out], ["같은 문장", "다른 문장"])

    def test_capped(self):
        rows = [self._row(str(i), f"문장 {i}") for i in range(9)]
        self.assertEqual(len(build_data.collect_open_questions(rows)), 5)

    def test_latest_first(self):
        rows = [self._row("old", "옛 문장", "2026-07-01"),
                self._row("new", "새 문장", "2026-08-03")]
        self.assertEqual(build_data.collect_open_questions(rows)[0]["text"], "새 문장")

    def test_empty_when_no_questions(self):
        self.assertEqual(build_data.collect_open_questions([self._row("a", "")]), [])

    def test_each_item_carries_its_evidence(self):
        out = build_data.collect_open_questions([self._row("a", "문장")])
        self.assertEqual(out[0]["evidence"][0]["issue_id"], "a")


class WeeklyRenderTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_weekly_report_only_owns_the_two_week_corners(self):
        """주간 판세는 오늘 화면이 담당하는 문장을 다시 내지 않는다.

        고정 코너는 다섯이었다. '이번 주 판을 바꾼 것'(weekly_intro +
        policy_shifts)과 '다음 주 하나만 본다면'(watchpoints)은 오늘 화면의
        '이번 주 결론'·'이번 주 해설'·'다음 확인'과 같은 재료다 — 실측
        2026-08-08: 흐름 첫 화면 산문 여섯 문단 중 일곱 문장이 오늘 탭과 글자
        그대로 동일했다. 탭을 옮겼는데 같은 글이 다시 나오면 깊이가 아니라 반복이다.
        '아직 결론 나지 않은 것'(open_questions)도 같은 이유로 뺐다 — 같은 문장이
        선두 카드의 '다음 확인' 칸과 상세 모달에 이미 나오고, 채움률은 6/168 이다.
        남는 것은 테마 강약과 한수원 직접 영향 둘뿐이다.
        """
        weekly = self.script.split("function renderWeeklyReport(", 1)[1].split("\nfunction ", 1)[0]
        # 왜 뺐는지는 주석에 남아 있어야 한다. 검사 대상은 실행되는 코드뿐이다.
        code = "\n".join(re.sub(r"//.*$", "", line) for line in weekly.splitlines())
        for title in ("조용하지만 놓치면 안 되는 것", "한수원에 직접 닿는 변화"):
            self.assertIn(f'weeklySection("{title}"', code)
        self.assertEqual(code.count("weeklySection("), 2,
                         "주간 판세 고정 코너는 둘이다")
        for title in ("이번 주 판을 바꾼 것", "다음 주 하나만 본다면",
                      "아직 결론 나지 않은 것"):
            self.assertNotIn(f'weeklySection("{title}"', code,
                             f"'{title}' 이 오늘 화면과 겹친 채로 돌아왔다")
        for field in ("weekly_intro", "policy_shifts", "watchpoints", "open_questions"):
            self.assertNotIn(field, code, f"{field} 은 오늘 화면 소유다")

    def test_flow_tab_opens_with_indicators_not_prose(self):
        """설명문을 읽기 전에 방향과 크기를 알아볼 수 있어야 한다.

        흐름 탭의 첫 구역은 2026-09-19 부터 워드 클라우드다. 산문 금지 계약은
        그 앞에도 그대로 선다 — 탭을 열고 처음 만나는 것이 그림·지표여야 하고,
        되돌아보는 구역들(주제 흐름 → 주간 판세)의 상대 순서도 그대로다.
        """
        self.assertIn('id="trendTopicFlow"', self.html)
        self.assertLess(self.html.index('id="trendWordCloud"'),
                        self.html.index('id="trendTopicFlow"'))
        self.assertLess(self.html.index('id="trendTopicFlow"'),
                        self.html.index('id="weeklyReport"'))
        trend_fn = self.script.split("function renderTrend()", 1)[1].split("\nfunction ", 1)[0]
        self.assertLess(trend_fn.index("renderTrendTopicFlow"), trend_fn.index("renderWeeklyReport"))
        # 오늘 화면과 흐름 탭이 같은 계산을 쓴다 — 임계값이 갈라지면 같은 표가
        # 서로 다른 판단을 낸다.
        self.assertIn("function topicFlowRows()", self.script)
        # 방향 판단에는 표본이 따라붙는다 — 표본 없이 화살표만 보면 잡음을 추세로 읽는다.
        self.assertIn("topic-sample", self.script)
        self.assertIn("topic-delta", self.script)

    def test_topic_direction_is_gated_on_comparable_week_samples(self):
        """모수가 주마다 다르면 ▲▼ 는 보도량이 아니라 수집량 변화를 말한다.

        실측 2026-08-08: topic_series 주별 합계 22 / 59 / 86 / 580. 원인은
        빌드에서 고쳤지만(build_topic_weeks) 게이트는 남긴다 — 수집이 다시
        기울면 화면이 먼저 입을 다무는 쪽이 낫다.
        """
        self.assertIn("function topicWeeksComparable(", self.script)
        flow = self.script.split("function topicFlowRows()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("if (!topicWeeksComparable(totals)) return [];", flow)
        # 같은 재료를 쓰는 슬로프 그래프도 같은 게이트를 지난다.
        slope = self.script.split("function renderSlopeGraph()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("topicWeeksComparable(weekTotals)", slope)

    def test_topic_span_follows_the_weeks_the_build_shipped(self):
        """제목·pp 폭이 '4주'로 굳어 있으면 3주치를 4주라고 읽게 된다.

        빌드가 부분 주를 버리므로(브리핑 6일 미만) 온전한 주는 3개일 수도 4개일
        수도 있다. 화면은 받은 만큼만 말한다.
        """
        self.assertIn("function topicFlowSpan()", self.script)
        flow = self.script.split("function topicFlowRows()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("const span = topicFlowSpan();", flow)
        self.assertNotIn("values.length >= 4", flow, "폭이 4주로 굳어 있다")
        render = self.script.split("function renderTrendTopicFlow()", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("trendTopicFlowTitle", render, "제목이 실제 주 수를 말해야 한다")

    def test_topic_unit_on_screen_matches_the_build(self):
        """화면 문구와 집계 단위가 갈라지면 이슈 총수보다 큰 '건수'가 다시 뜬다."""
        self.assertIn('"topic_series_unit": "issue"', (ROOT / "build_data.py").read_text(encoding="utf-8"))
        note = self.html.split('id="topicChart"', 1)[0][-400:]
        self.assertIn("이슈 수", note)
        row = self.script.split("function topicFlowRow(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("표본 이슈 ${row.sample}건", row)
        self.assertNotIn("기사·주제", row)

    def test_arrow_and_numbers_describe_the_same_span(self):
        """▼ 옆에 오르는 두 수가 붙으면 안 된다.

        실측 2026-08-08: 화살표는 3주 변화(-10pp)인데 옆 문구는 '지난주 18% →
        이번 주 19%' 였다. 한 줄에 서로 다른 두 비교가 있으면 독자가 어느 쪽을
        믿어야 할지 모른다.
        """
        row = self.script.split("function topicFlowRow(", 1)[1].split("\nfunction ", 1)[0]
        code = "\n".join(line for line in row.splitlines() if "<!--" not in line and "-->" not in line)
        self.assertIn("row.shares[0]", code, "비교 시작점이 span 시작이 아니다")
        self.assertNotIn("row.shares.at(-2)", code, "지난주 기준 비교가 돌아왔다")

    def test_panel_hidden_without_the_weekly_report(self):
        """'주간 판세'는 주간 리포트가 실제로 있을 때만 뜬다.

        원래 가드는 `!report && !questions.length` 였다. 그런데
        weekly_reports.json 이 3개월째 생성된 적이 없어(weekly.yml 미가동)
        실제로는 5칸 중 '아직 결론 나지 않은 것' 한 칸만 '주간 판세' 제목을
        달고 떠 있었다 — 제목이 약속한 것의 1/5. 그 한 칸의 문장도 근거 이슈
        제목의 서술문 전환에 가깝고(실측 유사도 0.32·0.48), 같은
        open_question 이 선두 카드와 상세 모달에 이미 나온다.

        2026-08-17: 고정 코너(this_week)가 생기면서 가드가 한 칸 넓어졌다. 판세
        리포트가 없어도 코너가 있으면 패널이 선다 — 그게 '그릇을 안 바꾼다'의
        뜻이다. 위 사고가 재발하지 않는 근거는 가드가 아니라 **빌드**다:
        `build_this_week` 는 채울 코너가 하나도 없으면 `{}` 를 돌려준다
        (ThisWeekCornerTests.test_no_corners_means_no_block_at_all).
        빈 코너를 세는 옛 가드(`questions.length`)로는 돌아가지 않는다.
        """
        self.assertIn("if (!report && !thisWeek) { panel.hidden = true; return; }", self.script)
        self.assertNotIn("if (!report && !questions.length)", self.script)
        self.assertIn('id="weeklyReport"', self.html)
        self.assertIn('id="thisWeekBody"', self.html)

    def test_this_week_corners_keep_their_fixed_order(self):
        """코너 순서를 주마다 바꾸지 않는 것이 이 구조의 가치다(1440·DeBriefed)."""
        body = self.script.split("function renderThisWeek()")[1].split("function ")[0]
        order = [body.index(name) for name in
                 ('weeklySection("이번 주"', 'weeklySection("국가별 단신"',
                  'weeklySection("이번 주 발간물"', 'weeklySection("예정"')]
        self.assertEqual(order, sorted(order))

    def test_renders_before_existing_trend_charts(self):
        """기존 키워드·slope 는 아래로 — 리포트가 먼저 온다."""
        self.assertLess(self.html.index('id="weeklyReport"'),
                        self.html.index('id="keywordTable"'))
        trend_fn = self.script.split("function renderTrend()")[1]
        self.assertLess(trend_fn.index("renderWeeklyReport()"),
                        trend_fn.index("renderKeywordTable()"))

    def test_chips_are_clickable(self):
        """칩이 상세로 연결되려면 컨테이너가 위임 목록에 있어야 한다.

        목록 끝을 통째로 문자열 비교하면 컨테이너를 하나 추가할 때마다 깨진다.
        필요한 것은 '이 id 들이 위임돼 있는가'이므로 개별로 확인한다.
        """
        block = self.script.split("].forEach(id => {")[0].rsplit("[", 1)[-1]
        # 홈 목차(#tocList)는 위임을 타지 않는다 — 행이 링크라 브라우저가 상세로 보낸다.
        for container in ("weeklyReportBody", "insightList", "archiveIssueList"):
            self.assertIn(f'"{container}"', block, f"{container} 가 위임 목록에 없다")

    def test_chip_is_readable_on_light_panel(self):
        """히어로 칩은 어두운 배경 전용(흰 글자)이라 그대로 쓰면 안 보인다."""
        self.assertIn(".weekly-evidence .hero-evidence-chip", self.style)

    def test_chip_meets_mobile_tap_target(self):
        block = self.style.split(".weekly-evidence .hero-evidence-chip")[1].split("}")[0]
        self.assertIn("min-height: 44px", block)


class SystemStatusTests(unittest.TestCase):
    """수집기 heartbeat 와 브리핑 heartbeat 는 별개 신호다.

    '최신 기사 날짜'만으로 판정하면, 선정 하한 때문에 정상적으로 조용한 날을
    장애로 오판한다. 콘텐츠가 없는 것과 프로세스가 안 돈 것은 다르다.
    """

    NOW = build_data.datetime(2026, 8, 3, 22, 0, tzinfo=build_data.timezone.utc)

    def _records(self, hours_ago):
        stamp = (self.NOW - build_data.timedelta(hours=hours_ago)).isoformat()
        return [{"archived_at": stamp}]

    def _stats(self, hours_ago, status="ok"):
        stamp = (self.NOW - build_data.timedelta(hours=hours_ago)).isoformat()
        return {"2026-08-03": {"date": "2026-08-03", "pipeline_status": status,
                               "generated_at": stamp}}

    def test_healthy(self):
        out = build_data.system_status(self._records(1), self._stats(2), self.NOW)
        self.assertEqual(out["state"], "ok")
        self.assertTrue(out["watcher_running"])
        self.assertEqual(out["message"], "")

    def test_quiet_day_is_not_an_outage(self):
        """며칠째 새 기사가 없어도 브리핑이 돌았으면 정상이다."""
        out = build_data.system_status([], self._stats(2), self.NOW)
        self.assertEqual(out["state"], "ok")
        self.assertTrue(out["watcher_running"])

    def test_collector_stalled(self):
        out = build_data.system_status(self._records(12), self._stats(2), self.NOW)
        self.assertEqual(out["state"], "error")
        self.assertFalse(out["watcher_running"])

    def test_briefing_stalled_while_collector_alive(self):
        """수집은 도는데 브리핑만 멈춘 조합 — 가장 놓치기 쉬운 장애."""
        out = build_data.system_status(self._records(1), self._stats(50), self.NOW)
        self.assertEqual(out["state"], "ok")
        self.assertFalse(out["watcher_running"])
        self.assertIn("브리핑", out["message"])

    def test_pipeline_error_surfaces(self):
        out = build_data.system_status(self._records(1), self._stats(2, "error"),
                                       self.NOW)
        self.assertEqual(out["state"], "error")

    def test_last_success_is_last_ok_briefing_not_build_time(self):
        stats = {
            "2026-08-02": {"pipeline_status": "ok",
                           "generated_at": "2026-08-02T07:30:00+09:00"},
            "2026-08-03": {"pipeline_status": "error",
                           "generated_at": "2026-08-03T07:30:00+09:00"},
        }
        out = build_data.system_status(self._records(1), stats, self.NOW)
        self.assertEqual(out["last_success_at"], "2026-08-02T07:30:00+09:00")

    def test_no_stats_yet_does_not_claim_outage(self):
        """기능 도입 직후 — 통계가 아직 없다고 장애라고 하면 안 된다."""
        out = build_data.system_status(self._records(1), {}, self.NOW)
        self.assertEqual(out["state"], "ok")
        self.assertTrue(out["watcher_running"])


class ExploreHubTests(unittest.TestCase):
    """탐색 발견 허브 + ent 딥링크 엔티티 페이지의 배선 계약."""

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_hub_and_entity_header_exist_and_are_wired(self):
        for element_id in ("exploreHub", "entityHeader", "hubEntities"):
            self.assertIn(f'id="{element_id}"', self.html)
        self.assertIn("function renderExploreHub", self.script)
        self.assertIn("function renderEntityHeader", self.script)
        self.assertIn("function handleHubAction", self.script)
        # 허브는 이슈 액션 위임(allowlist)이 아니라 전용 리스너를 쓴다.
        self.assertIn('["exploreHub", "entityHeader"].forEach', self.script)
        self.assertNotIn('"exploreHub", "entityHeader", "issueList"', self.script)

    def test_entities_json_is_loaded_with_catch(self):
        # 새 JSON fetch 는 반드시 .catch() — 8/1 빈 화면 사고 계약.
        self.assertIn('loadJSON("entities.json").catch(() => null)', self.script)

    def test_ent_param_round_trips(self):
        self.assertIn('params.set("ent", state.archiveEntity)', self.script)
        self.assertIn('params.get("ent")', self.script)
        # 잠금 라인은 바이트 그대로 남는다.
        self.assertIn('if (state.archiveQuery) params.set("q", state.archiveQuery);', self.script)

    def test_entity_filter_is_first_and_clears_with_the_rest(self):
        script = self.script
        matches = script.index("function archiveIssueMatches")
        self.assertIn("state.archiveEntity && !(issue.entity_ids || []).includes(state.archiveEntity)",
                      script[matches:].split("\n}", 1)[0])
        clear = script.index("function clearArchiveFilters")
        self.assertIn('state.archiveEntity = "";', script[clear:clear + 400])

    def test_zero_count_entities_stay_out_of_the_hub(self):
        self.assertIn("entity.issue_count > 0", self.script)

    def test_hub_offers_only_what_nothing_else_offers(self):
        """허브에 남는 그룹은 '대상' 하나다.

        주제 칩은 바로 아래 주제 필터 셀렉트와, 국가·출처 칩은 통합 검색과
        같은 일을 했다. 칩을 한 번 누르면 필터가 걸려 허브가 통째로 숨으므로,
        중복 경로를 한 번 보여주려고 첫 화면을 쓴 셈이었다(8/3 '자주 찾는
        주제' 제거와 같은 판단). 원전·기업·기관만 검색 말고 둘러볼 경로가 없다.
        """
        for element_id in ("hubTopics", "hubCountries", "hubSources"):
            self.assertNotIn(element_id, self.html)
            self.assertNotIn(element_id, self.script)
        # 허브가 만드는 칩은 대상 하나뿐 — 죽은 분기(data-hub-q)도 남기지 않는다.
        hub = self.script[self.script.index("function renderExploreHub"):]
        hub = hub[:hub.index("function renderEntityHeader")]
        self.assertIn("data-hub-ent", hub)
        self.assertNotIn("data-hub-topic", hub)
        self.assertNotIn("data-hub-q", self.script)
        # 엔티티 헤더의 '자주 함께 등장한 주제'는 계속 주제 칩을 쓴다.
        self.assertIn("data-hub-topic", self.script)

    def test_recent_capture_wording_not_last_confirmed(self):
        # '마지막 확인'은 사용자 확인 시각으로 오독된다 — 보도 포착일은 '최근 포착'.
        self.assertIn("최근 포착", self.script)
        render = self.script[self.script.index("function renderEntityHeader"):]
        render = render[:render.index("function renderArchiveSearch")]
        self.assertNotIn("마지막 확인", render)

    def test_together_topics_need_three_issues(self):
        self.assertIn("connected.length >= 3", self.script)

    def test_new_copy_is_centralized(self):
        self.assertIn("const STRINGS = {", self.script)
        self.assertIn("ENTITY_TYPE_LABELS", self.script)

    def test_hub_chips_meet_touch_target(self):
        chip = self.style[self.style.index(".hub-chip {"):]
        chip = chip[:chip.index("}")]
        self.assertIn("min-height: 44px", chip)

    def test_tab_labels_renamed(self):
        self.assertIn(">탐색</button>", self.html)
        self.assertIn(">오늘</button>", self.html)
        self.assertNotIn(">이슈 아카이브<", self.html)


class SearchDialogTests(unittest.TestCase):
    """통합 검색의 즉시 결과·키보드·최근 검색 계약."""

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_results_listbox_is_wired(self):
        self.assertIn('id="globalSearchResults"', self.html)
        self.assertIn('role="listbox"', self.html)
        self.assertIn('aria-controls="globalSearchResults"', self.html)
        self.assertIn("function renderSearchResults", self.script)
        self.assertIn('"ArrowDown"', self.script)
        self.assertIn("aria-activedescendant", self.script)

    def test_scores_are_constants_not_judgement(self):
        self.assertIn("const SEARCH_SCORE = {", self.script)
        self.assertIn("issueTitleExact: 100", self.script)
        self.assertIn("entityAliasExact: 85", self.script)

    def test_submit_path_is_untouched_when_nothing_selected(self):
        # 무선택 Enter 는 기존 경로 그대로 — 이 넷은 한 덩어리로 남아야 한다.
        self.assertIn('state.archiveQuery = normalizedSearch(document.getElementById("globalSearch").value);', self.script)
        self.assertIn('placeholder="기관, 호기, 주제로 검색"', self.html)

    def test_recent_searches_are_editable_and_bounded(self):
        self.assertIn("nuclens-recent-searches", self.script)
        self.assertIn("data-recent-remove", self.script)
        self.assertIn("data-recent-clear", self.script)
        # 1글자·공백 미저장, MRU 8
        self.assertIn("value.length < 2", self.script)
        self.assertIn(".slice(0, 8)", self.script)

    def test_pub_search_reads_toc_briefs_with_single_snippet(self):
        self.assertIn("item.toc?.briefs", self.script)
        self.assertIn(".find(line => searchHit(line, variants))", self.script)

    def test_unit_suffix_query_falls_back_to_plant_name(self):
        self.assertIn("호기$", self.script)

    def test_reopen_makes_no_fetch(self):
        # 검색 렌더 경로에는 fetch 가 없어야 한다 — 재오픈 네트워크 0 계약.
        search_block = self.script[self.script.index("const SEARCH_SCORE"):self.script.index("function openGlobalSearch")]
        self.assertNotIn("fetch(", search_block)
        self.assertNotIn("loadJSON", search_block)


class BriefingTimelineTests(unittest.TestCase):
    """흐름 탭 '지난 브리핑' 목록의 배선 계약."""

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_timeline_exists_after_trend_charts(self):
        self.assertIn('id="briefingTimeline"', self.html)
        self.assertIn('id="briefingTimelineList"', self.html)
        # DOM 순서: weeklyReport → keywordTable → briefingTimeline (잠금 순서 뒤 append)
        self.assertLess(self.html.index('id="weeklyReport"'), self.html.index('id="keywordTable"'))
        self.assertLess(self.html.index('id="keywordTable"'), self.html.index('id="briefingTimeline"'))

    def test_renders_regardless_of_trend_ready(self):
        body = self.script[self.script.index("function renderTrend()"):]
        body = body[:body.index("\n}")]
        # 이른 return(trend_ready) 앞에서 그린다 — 조용한 날에도 시간 축은 남는다.
        self.assertLess(body.index("renderBriefingTimeline()"), body.index("trend_ready"))
        # 잠금 호출 순서는 그대로.
        self.assertLess(body.index("renderWeeklyReport()"), body.index("renderKeywordTable()"))

    def test_rows_jump_to_that_days_briefing(self):
        self.assertIn('data-go-date="${esc(briefing.date)}"', self.script)
        self.assertIn('briefingTimelineList").addEventListener', self.script)

    def test_empty_rows_state_only_what_data_says(self):
        block = self.script[self.script.index("function renderBriefingTimeline"):]
        block = block[:block.index("function renderTrend")]
        self.assertIn("생성된 브리핑이 없습니다", block)
        self.assertIn("below_floor_count", block)
        self.assertIn("pipeline_status", block)

    def test_tab_renamed_to_flow(self):
        self.assertIn(">흐름</button>", self.html)
        self.assertNotIn("주간 흐름", self.html)


class PubShelfTests(unittest.TestCase):
    """발간물 표지 서가의 계약 — CSS-only, 스파인은 장식(의미 없음)."""

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")

    def test_cover_object_keeps_smoke_class(self):
        # render_smoke 가 #pubsList .pub-item 을 센다 — 클래스는 남는다.
        self.assertIn('class="pub-item pub-cover', self.script)

    def test_cover_height_follows_content(self):
        """표지 높이를 비율로 못 박지 않는다.

        1 / 1.35 고정은 제목 한 줄짜리와 다섯 줄짜리를 같은 상자에 넣어, 짧은
        쪽 표지의 21~57%(실측 67~182px)를 설명 없는 빈칸으로 남겼다. 서가의
        책은 저마다 두께가 다르다 — 높이는 내용이 정한다.
        되돌리려면 그 빈칸을 무엇으로 채울지부터 정할 것.
        """
        self.assertNotIn("aspect-ratio", self.style.split(".pub-cover .cover-face")[1][:400])
        # 바닥으로 밀던 auto 여백도 함께 사라져야 의미가 있다(밀 바닥이 없다).
        foot = self.style.split(".cover-foot {")[1][:260]
        self.assertNotIn("margin: auto", foot)

    def test_spine_colors_reuse_locked_palette_only(self):
        spines = re.findall(r"--spine:\s*([^;]+);", self.style)
        self.assertTrue(spines)
        for value in spines:
            self.assertRegex(value.strip(), r"^var\(--c-", f"스파인에 팔레트 밖 색: {value}")
        self.assertIn("const PUB_ORG_CLASS", self.script)
        for org in ("IAEA", "OECD-NEA", "KEEI", "EIA", "IEA"):
            self.assertIn(f'"{org}"', self.script)

    def test_cover_hover_answers_in_both_themes(self):
        """표지 hover 는 두 테마 모두에서 눈에 보이게 응답한다.

        원래는 ':root[data-theme="dark"] a.cover-face:hover { transform: none;'
        를 문자열로 잠갔다. 전제는 "다크는 --sh-* 가 none 이라 들려도 안 보이니
        보더를 밝혀 대신한다"였는데, 하드 오프셋 전환으로 그 전제가 거짓이 됐다 —
        --sh-* 가 --c-edge 를 따라가고 다크는 그것을 밝은 값으로 뒤집는다.
        지키려던 것은 폴백 규칙 자체가 아니라 '다크에서 hover 가 죽지 않는다'다.
        """
        hover = re.search(r"a\.cover-face:hover \{([^}]*)\}", self.style).group(1)
        self.assertIn("box-shadow: var(--sh-", hover)
        self.assertIn("transform:", hover)
        # 다크가 --sh-* 를 none 으로 되돌리면 들림이 통째로 사라진다.
        # 주석에도 토큰 이름이 나오므로 선언만 본다.
        dark = self.style.split(':root[data-theme="dark"] {', 1)[1].split("}", 1)[0]
        dark = re.sub(r"/\*.*?\*/", "", dark, flags=re.S)
        self.assertNotRegex(dark, r"--sh-\d:", "다크가 그림자 토큰을 다시 덮어쓰면 hover 가 죽는다")
        self.assertIn("--c-edge:", dark)

    def test_reduced_motion_kills_the_lift(self):
        reduced = self.style[self.style.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn("a.cover-face:hover { transform: none;", reduced)

    def test_mobile_is_single_column_shelf_list(self):
        mobile = self.style[self.style.index("@media (max-width: 767px)"):]
        self.assertIn(".pubs-list { grid-template-columns: 1fr;", mobile)
        # 비율을 풀어 주던 모바일 예외는 이제 필요 없다 — 기본이 그렇다.
        self.assertNotIn("aspect-ratio", mobile)

    def test_new_marker_is_dot_plus_text(self):
        # 점만 있는 신규 표시는 의미를 설명하지 않는다 — 텍스트 병기 + 접근명.
        self.assertIn('aria-label="최근 14일 이내 발간"', self.script)
        self.assertIn("최근 발간", self.script)

    def test_intro_names_keei_in_full(self):
        self.assertIn("에너지경제연구원 — 제목과 원문 링크만 제공합니다.", self.html)


class SavedFollowTests(unittest.TestCase):
    """저장 탭 접근성·톰스톤·엔티티 팔로우의 계약."""

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_desktop_tab_reaches_saved_view(self):
        # 768~1199px 는 하단 탭도 사이드바도 없어 저장 뷰가 도달 불가였다.
        self.assertIn('id="headerSaved"', self.html)
        self.assertIn('data-go-saved', self.html)
        self.assertIn('id="search-saved"', self.html)
        # 저장은 탐색 안으로 합쳐졌다. 하단 탭은 마크업에 5칸 — 신문스크랩을
        # 내려 4칸이 됐다가(2026-09-18), 장기 스토리가 들어와 다시 5칸이다
        # (2026-09-19). 다섯 번째는 `hidden` 으로 서 있고 데이터 게이트가
        # 열릴 때만 걸린다. **그리는 칸 수는 4 또는 5로 런타임에 오간다** —
        # CSS 가 열 수를 박지 않는 이유가 그것이다(아래 전용 검사).
        # 해외 AI 가 들어와 마크업 6칸이다(2026-10-14). 신규원전 공론화가 들어와 7칸이다
        # (2026-10-15). 장기 스토리·해외 AI·공론화 셋 다 hidden 으로 서 있다가 각자의
        # 데이터 게이트가 열 때만 걸린다.
        mobile_nav = self.html.split('id="mobileTabs"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(mobile_nav.count("<button"), 7)

    def test_saved_meta_snapshot_and_tombstone(self):
        self.assertIn("nuclens-saved-meta", self.script)
        self.assertIn("function savedTombstone", self.script)
        self.assertIn("재구성되어 현재 목록에 없습니다", self.script)
        self.assertIn("data-requery", self.script)

    def test_follow_is_entity_only_with_per_entity_seen(self):
        self.assertIn("nuclens-follows", self.script)
        self.assertIn("nuclens-follow-seen", self.script)
        self.assertIn("function toggleFollow", self.script)
        self.assertIn("function entityNewIssueCount", self.script)
        # 배지 셈: 이슈 포착일(last_seen) > 사용자 확인일 — 사전순 날짜 비교.
        self.assertIn("issue.last_seen > seen", self.script)

    def test_saved_view_entry_does_not_mark_all_seen(self):
        # 저장 화면 진입만으로 전체 확인 처리 금지 — renderSaved/renderFollowPanel
        # 경로에 markEntitySeen 이 없어야 한다.
        for name in ("function renderSaved", "function renderFollowPanel"):
            body = self.script[self.script.index(name):]
            body = body[:body.index("\nfunction ")]
            self.assertNotIn("markEntitySeen", body, f"{name} 가 확인 처리를 한다")

    def test_entity_page_view_marks_seen_only_on_search_view(self):
        body = self.script[self.script.index("function renderEntityHeader"):]
        body = body[:body.index("function renderArchiveSearch")]
        self.assertIn('state.view === "search"', body)
        self.assertIn("markEntitySeen", body)

    def test_follow_toggle_does_not_reset_filters(self):
        body = self.script[self.script.index("function handleHubAction"):]
        head = body[:body.index("state.archiveQuery")]
        self.assertIn("data-follow-toggle", head)
        self.assertIn("return;", head)


class MotionTests(unittest.TestCase):
    """모션은 토큰 경유 + reduced-motion 일괄 무력화 계약."""

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_js_motion_goes_through_the_helper(self):
        self.assertIn("function prefersReducedMotion", self.script)
        # 원시 smooth 리터럴 소멸 — 모든 JS 스크롤이 헬퍼의 삼항을 거친다.
        self.assertNotIn('behavior: "smooth"', self.script)
        self.assertIn('matchMedia("(prefers-reduced-motion: reduce)")', self.script)

    def test_view_and_dialog_motion_use_tokens(self):
        self.assertIn(".view-in { animation: view-in var(--mo-2)", self.style)
        self.assertIn("dialog[open] { animation: dialog-in var(--mo-2)", self.style)
        self.assertIn("@keyframes view-in", self.style)

    def test_local_storage_reads_are_hardened(self):
        # JSON 을 읽는 모든 지점이 try/catch 아래에 있어야 한다 — 깨진 저장값이
        # 앱을 죽이면 안 된다. (theme 은 문자열 그대로라 파싱이 없다.)
        for key in ("nuclens-saved-issues", "nuclens-saved-meta",
                    "nuclens-follows", "nuclens-follow-seen", "nuclens-recent-searches",
                    "nuclens-recent-issues", "nuclens-last-visit"):
            index = self.script.index(f'localStorage.getItem("{key}"')
            self.assertIn("try {", self.script[max(0, index - 240):index],
                          f"{key} 읽기가 try 밖에 있다")


class TokenSystemTests(unittest.TestCase):
    """디자인 토큰 4계(간격·타입·모션·z)의 존재와, 토큰 도입이 기존 잠금을
    건드리지 않았음을 함께 검사한다."""

    @classmethod
    def setUpClass(cls):
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_token_scales_exist(self):
        for token in (
            "--sp-1:", "--sp-4:", "--sp-6:", "--sp-8:", "--sp-14:", "--sp-20:",
            "--t-min:", "--t-caption:", "--t-body:", "--t-card:",
            "--t-title:", "--t-lead:", "--t-hero:",
            "--mo-1:", "--mo-2:", "--mo-3:", "--mo-ease:", "--mo-ease-out:",
            "--z-pop:", "--z-topbar:", "--z-tabs:", "--z-scrim:",
            "--z-sheet:", "--z-toast:", "--z-skip:",
        ):
            self.assertIn(token, self.style, f"{token} 토큰이 없다")

    def test_spacing_scale_is_4px_multiples(self):
        for name, value in re.findall(r"--sp-(\d+):\s*(\d+)px", self.style):
            self.assertEqual(
                int(value), int(name) * 4,
                f"--sp-{name} 는 {int(name) * 4}px 여야 한다 (현재 {value}px)",
            )

    def test_hero_token_keeps_the_shrunken_decision(self):
        """--t-hero 는 3ff0907(히어로 축소)의 실측 결정을 박제한 값이다.
        58px 디스플레이 크기로 되돌리려면 이 테스트와 그 커밋 메시지를 먼저 읽을 것."""
        match = re.search(r"--t-hero:\s*clamp\(\s*[\d.]+px,\s*[^,]+,\s*([\d.]+)px\s*\)", self.style)
        self.assertIsNotNone(match, "--t-hero clamp 정의가 없다")
        self.assertLessEqual(float(match.group(1)), 30)

    def test_locked_foundations_survive_tokenization(self):
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.style)
        self.assertIn("@media (min-width: 1200px)", self.style)
        self.assertIn("@media (max-width: 767px)", self.style)
        self.assertIn("--r-1: 8px", self.style)
        self.assertIn("outline: 2px solid var(--c-focus);", self.style)
        self.assertIn("box-shadow: var(--fo-ring);", self.style)


class HardEdgeSystemTests(unittest.TestCase):
    """네오브루탈리즘 전환 — 눈에 보이는 것의 전부가 이 값들이다.

    문자열이 아니라 관계를 잠근다. 이 파일의 디자인 테스트가 두 번 깨진 이유는
    (`"padding: var(--sp-5)"` 같은) 리터럴을 붙잡아서였다 — 토큰 이름이 한 번
    바뀌면 지키려던 것과 무관하게 빨개진다. 여기서는 대비·blur·존재만 본다.
    """

    @classmethod
    def setUpClass(cls):
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_border_and_shadow_tokens_exist_in_both_themes(self):
        for token in ("--bd-1:", "--bd-2:", "--bd-3:", "--c-edge:", "--c-signal-ink:"):
            self.assertIn(token, self.style, f"{token} 토큰이 없다")
        # 다크가 --c-edge 를 뒤집지 않으면 하드 그림자가 어두운 종이에 묻혀 사라진다.
        dark = self.style.split(':root[data-theme="dark"] {', 1)[1].split("}", 1)[0]
        self.assertIn("--c-edge:", dark, "다크 블록에 --c-edge 재정의가 없다")

    def test_shadows_are_soft_low_alpha_washes(self):
        """B안 '정책 소프트'(2026-09) — 그림자는 x 오프셋 0 · blur > 0 · 저알파.

        하드 오프셋(2px 2px 0)은 스티커 감성의 몸통이라 폐기했다. 알파가
        짙어지거나 x 오프셋이 돌아오면 소프트 계약이 깨진 것이다. 정의는
        루트와 모바일 강등 블록 두 벌 — finditer 로 전부 검사한다.
        """
        for step in (1, 2, 3):
            matches = list(re.finditer(rf"--sh-{step}:\s*([^;]+);", self.style))
            self.assertTrue(matches, f"--sh-{step} 정의가 없다")
            for match in matches:
                value = match.group(1).strip()
                parsed = re.match(
                    r"^0 (\d+)px (\d+)px rgba\(\d+, \d+, \d+, (\.\d+)\)$", value
                )
                self.assertIsNotNone(
                    parsed, f"--sh-{step} 가 소프트 계약(0 ypx blurpx rgba 저알파)을 벗어났다: {value}"
                )
                self.assertGreater(int(parsed.group(2)), 0, f"--sh-{step} blur 가 0 이다")
                self.assertLessEqual(
                    float(parsed.group(3)), 0.15, f"--sh-{step} 알파가 짙다: {value}"
                )
        # 다크의 `--sh-*: none` 세 줄이 돌아오면 다크에서 상자 위계가 통째로 죽는다.
        self.assertNotIn("--sh-1: none", self.style)

    def test_edge_ink_clears_aa_in_both_themes(self):
        for theme, tokens in _theme_tokens(self.style).items():
            self.assertGreaterEqual(
                _contrast(tokens["c-edge"], tokens["c-bg"]), 7.0,
                f"{theme}: --c-edge 가 종이에서 떨어지지 않는다",
            )

    def test_signal_is_never_a_bare_boundary(self):
        """라임은 종이 위 1.20:1 이다 — 테두리·아웃라인으로 쓰면 경계가 안 보인다.

        블록으로만 쓰고 잉크 글자나 잉크 테두리를 반드시 동반한다(WCAG 1.4.11).
        느낌상 맞고 다크 스크린샷에서는 멀쩡해 보이기 때문에 사람 눈으로는 못 막는다.
        """
        for prop in (
            "border", "border-top", "border-right", "border-bottom",
            "border-left", "border-color", "outline",
        ):
            self.assertNotRegex(
                self.style, rf"[^-]{prop}:[^;]*var\(--c-signal\)",
                f"{prop} 에 --c-signal 을 썼다 — 라임은 경계선이 될 수 없다",
            )

    def test_ink_on_signal_clears_aa(self):
        tokens = _theme_tokens(self.style)["light"]
        self.assertGreaterEqual(
            _contrast(tokens["c-signal-ink"], tokens["c-signal"]), 4.5,
            "라임 슬래브 위 글자가 AA 에 못 미친다",
        )

    def test_ink_on_signal_is_pinned_not_inherited_from_the_theme(self):
        """라임 위에 글자를 얹는 규칙은 --c-signal-ink 를 써야 한다.

        --c-signal 은 두 테마에서 같은 #cce969 인데 --c-primary 는 테마마다
        갈라진다(#12251e / #1a3329). 라임 칩의 글자색으로 --c-primary 를 쓰면
        라이트에서는 우연히 --c-signal-ink 와 같은 값이라 통과하고, 다크에서만
        조용히 달라진다. 배경이 고정이면 글자도 고정이라야 한다 —
        --c-verified-on-primary 를 만든 것과 같은 이유다.

        글자가 없는 라임(탭 밑줄, 상태 LED, 모바일 활성 바)은 채움이지 슬래브가
        아니라 color 를 안 쓴다 — 여기서 걸러낸다. 경계선으로서의 라임은
        test_signal_is_never_a_bare_boundary 가 따로 막는다.
        """
        pattern = re.compile(r"([^{}]+)\{([^}]*background:\s*var\(--c-signal\)[^}]*)\}")
        blocks = pattern.findall(self.style)
        self.assertTrue(blocks, "라임 슬래브가 하나도 없다 — 라임이 구조색이 아니다")
        texted = [(sel, body) for sel, body in blocks if re.search(r"[^-]color:", body)]
        self.assertTrue(texted, "글자를 얹은 라임 블록이 하나도 없다")
        for selector, body in texted:
            self.assertRegex(
                body, r"[^-]color:\s*var\(--c-signal-ink\)",
                f"{selector.strip().splitlines()[-1].strip()} 의 라임 위 글자색이 고정되지 않았다",
            )

    def test_no_selector_list_dangles_into_an_at_rule(self):
        """쉼표로 끝난 선택자 목록은 바로 뒤의 @media 를 통째로 삼킨다.

        실제 사건(C1 작업 중): 쉼표 목록의 **마지막** 항목이던
        `:root[data-theme="dark"] .filter-tab.active { box-shadow: none; }` 를
        규칙째 지우면서 앞 줄의 쉼표가 남았다. 파서는 다음 토큰인
        `@media (min-width: 1200px)` 를 선택자의 일부로 먹었고, 그 블록이
        CSSOM 에서 사라져 사이드바가 1440px 에서 숨었다. railIsActive() 가
        사이드바 computed display 를 읽으므로 선두 카드가 해석 블록을 다시
        펼쳤고 첫 행이 82px 아래로 밀렸다.

        브레이스도 주석도 균형이 맞아 눈으로도 린트로도 안 걸린다.
        """
        stripped = re.sub(r"/\*.*?\*/", "", self.style, flags=re.S)
        self.assertNotRegex(
            stripped, r",\s*@",
            "선택자 목록이 쉼표로 끝난 채 at-rule 을 만난다 — 그 블록이 통째로 죽는다",
        )
        self.assertNotRegex(
            stripped, r",\s*}",
            "선택자 목록이 쉼표로 끝난 채 블록이 닫힌다",
        )

    def test_no_color_hex_hides_inside_a_media_query_root(self):
        """미디어쿼리 :root 안에 --c-* hex 를 두면 대비 테스트가 조용히 뒤집힌다.

        test_muted_text_meets_wcag_aa_on_paper 는
        `dict(re.findall(r"--([\\w-]+):\\s*(#[0-9a-fA-F]{6})", css))` 를 **파일
        전체**에 돌린다 — 나중 값이 앞을 덮어쓰므로, 모바일 블록에 색 hex 를 하나
        두면 그 테스트가 재는 배경이 바뀌어 버린다. 실패하지도 않고, 다른 쌍을
        재기 시작할 뿐이다.

        모바일에서 토큰을 강등하는 것 자체는 옳다(--bd-3 3 → 2px, 그림자 축소).
        단위 없는/px 토큰만 두면 정규식이 못 보므로 안전하다.
        """
        for match in re.finditer(r"@media[^{]*\{", self.style):
            start = match.end()
            depth, index = 1, start
            while depth and index < len(self.style):
                if self.style[index] == "{":
                    depth += 1
                elif self.style[index] == "}":
                    depth -= 1
                index += 1
            body = self.style[start:index]
            for root in re.finditer(r":root\s*\{([^}]*)\}", body):
                self.assertNotRegex(
                    root.group(1), r"--[\w-]+:\s*#[0-9a-fA-F]{6}",
                    "미디어쿼리 :root 에 색 hex 가 있다 — 대비 테스트가 이걸 마지막 값으로 읽는다",
                )

    def test_mobile_block_is_the_only_one_and_comes_first(self):
        """모바일 규칙은 블록 하나에 모은다 — 테스트 셋이 위치로 잘라 읽는다.

        test_chrome_is_ink_not_page_tinted · test_mobile_topbar_keeps_the_site_descriptor ·
        test_mobile_is_single_column_shelf_list 는 전부
        ``style.index("@media (max-width: 767px)")`` 또는 ``split(..., 1)[1]`` 로
        **처음 나오는 위치**부터를 모바일 규칙 전체로 본다. 그 앞에 두 번째
        모바일 블록을 만들거나, 심지어 그 문자열을 주석에 적기만 해도 세 테스트가
        엉뚱한 구간을 검사하고 한꺼번에 실패한다 — 실제로 흐름 탭 작업에서 이렇게
        4건이 동시에 깨졌고, 원인이 '그 함정을 경고하려고 쓴 주석'이었다.

        가로모드 변형(``and (orientation: landscape)``)은 조건이 더 붙어 뒤에
        오므로 여는 괄호 직전 문자열로 구분한다.
        """
        opener = "@media (max-width: 767px) {"
        self.assertEqual(
            self.style.count(opener), 1,
            "모바일 블록이 하나가 아니다 — 규칙은 기존 블록 안에 넣어야 한다",
        )
        # 주석에 문자열만 적어도 앞자리를 뺏는다. 처음 나온 자리가 곧 블록이어야 한다.
        self.assertEqual(
            self.style.index("@media (max-width: 767px)"), self.style.index(opener),
            "여는 블록보다 앞에 같은 문자열이 있다(주석 포함) — 슬라이스가 어긋난다",
        )

    def test_radius_escapes_are_closed(self):
        """--r-* 를 0 으로 잠가놓고 리터럴 라운드가 여섯 군데 살아 있었다.

        4px ×3(세그먼티드 버튼·kbd·스켈레톤), 2px ×1(차트 범례), 16px ×2(모바일
        바텀시트). 파일 주석은 "이 사이트에서 둥근 것은 상태 점(LED)뿐"이라고
        적어놨지만 사실이 아니었다 — 토큰만 잠그면 리터럴로 새는 걸 못 막는다.

        허용: var(--r-*) · 0 · 50%(LED·아바타 같은 진짜 원) · inherit.
        """
        allowed = re.compile(r"^(0|50%|inherit|(var\(--r-\d\)|0)( (var\(--r-\d\)|0)){0,3})$")
        for value in re.findall(r"border-radius:\s*([^;]+);", self.style):
            value = value.strip()
            self.assertRegex(
                value, allowed,
                f"토큰 밖 라운드: border-radius: {value}",
            )

    def test_the_page_has_exactly_one_box(self):
        """상자는 선두 카드 하나뿐이다.

        상자가 하나면 위계지만 둘이 되는 순간 배경이 된다. 목록 행·배지가
        그림자를 얻으면 스캔 목록이 스티커 시트가 되고, 그게 이 방향이 실패하는
        가장 흔한 방식이다. 소프트 전환 후에도 계약은 같다 — 카드는 헤어라인
        패널이고, 그림자는 선두 카드(.lead-card) 하나만 갖는다.
        """
        for selector in (".issue-card", ".verification-badge", ".report-pick-badge"):
            match = re.search(rf"^\{selector} \{{([^}}]*)\}}", self.style, re.M)
            self.assertIsNotNone(match, f"{selector} 규칙을 못 찾았다")
            self.assertNotIn(
                "box-shadow", match.group(1),
                f"{selector} 에 그림자가 붙었다 — 반복 요소는 형제를 덮는다",
            )


class FacilityEntitySignalTests(unittest.TestCase):
    """설비·프로젝트 엔티티 공유는 LLM 검수 우선순위 신호다(병합 판정은 아니다).

    재현 사건(2026-08-05 라이브): 팍스 원전 가뭄 클러스터와 그 후속 보도가 코사인
    0.8716 로 검수 밴드[0.84, 0.92] 안에 있었는데, 그날 검수 20쌍이 전부 429 로
    죽어 판정이 없었고 후속이 신규 이슈로 갈라졌다. 사용자 지적 "팔로잉이 안 된다".

    실측 근거(판정 완료 185쌍): 설비·프로젝트 공유 3건 전부 같은 사건·오탐 0.
    기관·기업까지 넣으면 40건 중 3건이라 판별력이 사라진다.
    """

    @classmethod
    def setUpClass(cls):
        registry = build_data.load_entity_registry()
        cls.aliases = build_data.facility_alias_entries(registry)

    def _article(self, article_hash, title, countries):
        return {"hash": article_hash, "title_kr": title, "summary": "",
                "topics": [], "tags": [], "countries": countries}

    def test_registry_narrows_to_plants_and_projects(self):
        registry = build_data.load_entity_registry()
        narrowed = [e for e in registry if e["type"] in build_data.FOLLOW_UP_ENTITY_TYPES]
        self.assertTrue(narrowed)
        self.assertLess(len(narrowed), len(registry), "기관·기업이 걸러지지 않았다")

    def test_paks_follow_up_pair_shares_a_facility(self):
        left = self._article("h1", "헝가리, 가뭄으로 팍스 원전 가동 중단 위기 직면", ["HU"])
        right = self._article("h2", "헝가리 총리, 팍스 원전 마지막 터빈 '안전하게 가동 중' 발표", ["HU"])
        entities = build_data.facility_entities_by_hash([left, right], self.aliases)
        _matched, _score, diagnostics = build_data.issue_similarity(
            left, right, None, None, entities)
        self.assertEqual(diagnostics["shared_facility_entities"], ["paks"])

    def test_shared_regulator_is_not_a_facility_signal(self):
        """NRC 를 신호로 쓰면 미국 규제 기사가 전부 한 이슈로 묶인다(실측 오탐 40건)."""
        left = self._article("h3", "미국 NRC, 방사성 물질 운송 규정 현대화 제안 및 의견 수렴", ["US"])
        right = self._article("h4", "미국 NRC, 환경영향평가 규정 개정 제안 규칙 공청회 개최", ["US"])
        entities = build_data.facility_entities_by_hash([left, right], self.aliases)
        _matched, _score, diagnostics = build_data.issue_similarity(
            left, right, None, None, entities)
        self.assertEqual(diagnostics["shared_facility_entities"], [])

    def test_facility_share_alone_does_not_merge(self):
        """표본 3건짜리 신호로 병합하면 같은 발전소의 다른 사건이 합쳐진다."""
        left = self._article("h5", "팍스 원전 2호기 계획예방정비 착수", ["HU"])
        right = self._article("h6", "팍스 원전 신규 부지 환경영향평가 공청회", ["HU"])
        entities = build_data.facility_entities_by_hash([left, right], self.aliases)
        matched, _score, diagnostics = build_data.issue_similarity(
            left, right, None, None, entities)
        self.assertEqual(diagnostics["shared_facility_entities"], ["paks"])
        self.assertFalse(matched, "설비 공유만으로 병합되면 안 된다")

    def test_signal_is_optional(self):
        """facility_entities 를 안 주는 기존 호출부가 깨지면 안 된다."""
        left = self._article("h7", "팍스 원전 가동 중단", ["HU"])
        right = self._article("h8", "팍스 원전 재가동", ["HU"])
        _matched, _score, diagnostics = build_data.issue_similarity(left, right)
        self.assertEqual(diagnostics["shared_facility_entities"], [])


class PublicationRelevanceTests(unittest.TestCase):
    """발간물을 정책·시장 / 기술문서로 갈라 기술문서만 접는다.

    실측 2026-08-05 라이브: off_topic 게이트(행사·농업)를 통과한 19건 중 12건이
    전산유체역학 코드 검증·붕괴열 시뮬레이션·흑연 조사 크리프·계측제어 요구공학
    같은 **연구·설계 실무자용** 문서였고, 그것이 서가 앞줄을 차지해 정책 자료가
    묻혔다. 원자력 문서가 맞으니 지울 수는 없다 — 접는다.
    """

    def test_llm_verdict_wins_over_the_title_rule(self):
        """규칙이 LLM 판정을 뒤집으면 안 된다(off_topic 과 같은 계약)."""
        item = {"title": "Decay heat simulation benchmark", "relevance": "policy"}
        self.assertEqual(build_data.publication_relevance(item), "policy")

    def test_title_rule_is_the_fallback_when_no_verdict(self):
        """v2 캐시가 남아 있는 동안 화면이 먼저 정리되게 하는 폴백."""
        item = {"title_kr": "원자로 안전 문제에 대한 전산유체역학(CFD) 코드 검증"}
        self.assertEqual(build_data.publication_relevance(item), "technical")

    def test_unknown_verdict_falls_back_rather_than_crashing(self):
        item = {"title": "SMR deployment", "relevance": "완전히 모르는 값"}
        self.assertEqual(build_data.publication_relevance(item), "policy")

    def test_ambiguous_items_are_not_folded(self):
        """잘못 접는 쪽이 해롭다 — 판단이 안 서면 앞줄에 남긴다."""
        item = {"title": "Nuclear Law Institute opens applications"}
        self.assertEqual(build_data.publication_relevance(item), "policy")

    def test_policy_titles_are_not_folded_by_the_rule(self):
        for title in ("소형모듈원자로(SMR) 가속화",
                      "중국의 원자력 발전 용량, 2016년 이후 거의 두 배 증가",
                      "[격주간] 세계 원전시장 인사이트(2026.07.24.)"):
            self.assertEqual(build_data.publication_relevance({"title_kr": title}),
                             "policy", title)

    def test_generated_publications_carry_relevance(self):
        data = json.loads((DATA_DIR / "publications.json").read_text(encoding="utf-8"))
        self.assertIn("relevance_counts", data)
        for item in data["items"]:
            self.assertIn(item.get("relevance"), build_data.PUBLICATION_RELEVANCE_VALUES)


class PublicationFoldRenderTests(unittest.TestCase):
    """접힘 UI 계약 — 렌더러·CSS 양쪽."""

    @classmethod
    def setUpClass(cls):
        cls.app = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_renderer_folds_only_technical(self):
        self.assertIn('item.relevance === "technical"', self.app)
        self.assertIn("pub-technical-shelf", self.app)

    def test_fold_spans_the_shelf_grid(self):
        """서가 그리드의 자식이라 열을 넘기지 않으면 한 칸에 찌그러진다."""
        self.assertIn(".pub-technical { grid-column: 1 / -1", self.style)

    def test_summary_draws_its_own_marker(self):
        """display:flex 가 기본 펼침 마커를 지운다 — 실측으로 잡은 회귀."""
        self.assertIn(".pub-technical > summary::before", self.style)
        self.assertIn(".pub-technical[open] > summary::before", self.style)

    def test_summary_meets_the_mobile_touch_target(self):
        self.assertIn("min-height: 44px", self.style.split(".pub-technical > summary")[1][:400])


class FirstScreenContentFirstTests(unittest.TestCase):
    """첫 화면은 도구(플레이어)가 아니라 콘텐츠(선두 이슈)로 시작한다 (2026-08-06).

    실측: 날짜 바로 아래에 오디오 플레이어 두 줄이 첫 콘텐츠로 섰고, 선두
    이슈의 제목은 화면 어디에도 없었다(h1 이 sr 전용 날짜가 되면서 leadCard 의
    제목 억제 전제가 죽은 코드로 남은 탓). 읽을 것이 먼저, 들을지는 그다음 선택.
    """

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_lead_card_always_carries_its_title(self):
        """선두 카드의 h3 는 조건 없이 선다.

        예전 억제 조건(sameAsHeadline)은 히어로 h1 이 이슈 제목을 싣던 시절의
        것이다. h1 이 날짜 라벨이 된 지금 이 h3 가 제목이 서는 유일한 자리다 —
        조건이 돌아오면 headline_kind="issue" 인 날(대부분) 제목이 또 사라진다.
        """
        lead = self.script.split("function leadCard(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('issue-title-button', lead)
        self.assertNotIn("sameAsHeadline", self.script)
        title_line = next(line for line in lead.splitlines() if "issue-title-button" in line)
        self.assertNotIn("? ", title_line.split("<h3>")[0], "제목 렌더에 조건이 다시 붙었다")

    def test_home_reads_in_one_decided_order(self):
        """홈의 읽는 순서는 마크업 순서 하나로 정한다 (2026-09-19).

        카드뉴스 → 오디오 브리프 → 먼저 볼 3건 → 그 밖의 이슈.
        훑고 · 듣고 · 핵심을 읽고 · 나머지를 탐색한다.

        오디오가 3건 앞으로 올라온 이유: 카드뉴스와 오디오는 둘 다 '읽지 않고
        오늘을 아는' 경로다. 그 둘을 읽는 구역 뒤에 두면 이미 읽은 사람에게만
        보인다. 훑기·듣기를 먼저 세우고, 읽기는 그 아래에 둔다.

        더 앞선 계약(오디오는 목차 뒤)은 플레이어가 날짜 바로 아래 첫 콘텐츠로
        섰던 시절의 것이다. 지금은 오디오 위에 카드뉴스가 먼저 서고 크기 예산도
        기사 카드 1장으로 묶여 있어 '읽을 것이 밀린다'는 조건이 성립하지 않는다.

        런타임 재배치는 금지다. placeCardStrip() 이 넓은 화면에서는 띠를 3건
        위로, 좁은 화면에서는 목차 뒤로 옮겨서 폰 사용자만 카드뉴스를 '그 밖의
        이슈' 아래에서 만났다. 폭에 따라 읽는 순서가 갈리면 같은 화면을 두
        벌로 설명해야 한다.
        """
        order = ['id="cardStrip"', 'id="audioBrief"', 'id="pickList"', 'id="tocList"']
        seen = [self.html.index(marker) for marker in order]
        self.assertEqual(seen, sorted(seen),
                         "홈 순서: 카드뉴스 → 오디오 → 먼저 볼 3건 → 그 밖의 이슈")
        self.assertNotIn("function placeCardStrip", self.script)
        self.assertNotIn("placeCardStrip()", self.script)
        self.assertNotIn('"change", placeCardStrip', self.script)

    def test_audio_block_stays_within_one_article_card(self):
        """오디오 두 카드는 기사 카드 1장 정도로 보인다 — 예산은 CSS 가 든다.

        실측(1280px, 2026-09-18): pick-card 156px · 오디오 구역 173px.
        이 균형을 지키는 값 셋만 잠근다 — 데스크톱 2열, 카드 최소 높이,
        설명 한 줄. 셋 중 하나만 풀려도 오디오가 핵심 기사보다 커진다.
        """
        block = self.style.split(".audio-mode-row {", 1)[1].split("}", 1)[0]
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", block)
        button = self.style.split(".audio-mode-row button {", 1)[1].split("}", 1)[0]
        self.assertIn("min-height: 56px", button)
        desc = self.style.split(".audio-description {", 1)[1].split("}", 1)[0]
        self.assertIn("-webkit-line-clamp: 1", desc)
        # 폰은 1열 — 두 카드를 나란히 두면 제목이 끊긴다.
        mobile = self.style.split("@media (max-width: 767px)", 1)[1]
        self.assertIn(".audio-mode-row { grid-template-columns: 1fr", mobile)

    def test_audio_cards_borrow_the_article_card_surface(self):
        """오디오 카드의 면·테두리·모서리는 먼저 볼 3건과 같은 토큰을 쓴다.

        회색 면(--c-surface-sunken)·4px 모서리로 따로 놀던 것을 맞췄다. 그림자는
        얹지 않는다 — 팔레트 규칙 3(지면에 박힌 카드는 프레임만).
        """
        pick = self.style.split(".pick-card {", 1)[1].split("}", 1)[0]
        audio = self.style.split(".audio-mode-row button {", 1)[1].split("}", 1)[0]
        for token in ("background: var(--c-surface)",
                      "border: var(--bd-1) solid var(--c-border)",
                      "border-radius: var(--r-3)"):
            self.assertIn(token, pick)
            self.assertIn(token, audio)
        self.assertNotIn("box-shadow", audio)

    def test_issue_links_open_in_page_instead_of_reloading_the_app(self):
        """목차 행을 눌러도 문서는 그대로다 — 펼친 목차와 스크롤이 살아남는다.

        `.toc-link` 는 진짜 <a href="/issue/…/"> 라 평범한 좌클릭이 통째 페이지
        이동이었다. 그 정적 페이지도 index.html 사본이라 앱이 처음부터 부팅하고,
        닫기는 history.back() 없이 replaceState("/") 만 해서 사용자는 갓 부팅한
        홈에 떨어졌다 — '나머지 N건 펼치기'가 도로 접히고 스크롤은 최상단.

        실측(2026-09-18, 1280px·390px): 고친 뒤 15행이 닫은 뒤에도 15행이고
        링크의 화면 위치가 2595px 로 같다.

        앵커 자체는 남긴다 — 새 탭·주소 복사·크롤러가 쓰는 주소다. 수식 클릭과
        모르는 이슈 id 는 가로채지 않는다.
        """
        selector = 'a[href^="/issue/"]'
        self.assertIn(selector, self.script)
        self.assertIn("function issueIdFromPath(", self.script)
        at = self.script.index(selector)
        handler = self.script[at - 500:at + 500]
        self.assertIn("openIssueDialog(issueId)", handler)
        # 앱이 모르는 이슈 주소는 가로채지 않고 서버로 보낸다.
        self.assertIn("currentIssueById(issueId)", handler)
        # 새 탭으로 여는 길은 살아 있어야 한다 — 수식 클릭·가운데 버튼은 통과.
        for modifier in ("event.button !== 0", "event.metaKey", "event.ctrlKey",
                         "event.shiftKey", "event.altKey"):
            self.assertIn(modifier, handler)
        # 목차 행은 여전히 진짜 링크다(공유·크롤러).
        self.assertIn('<a class="toc-link" href="/issue/', self.script)

    def test_audio_rates_stay_folded_until_playback_on_mobile(self):
        """좁은 화면의 배속 세그먼트는 재생 시작 후에만 펼쳐진다.

        재생 전 두 줄 ~130px 는 첫 화면의 첫 콘텐츠가 플레이어라는 뜻이다.
        세그먼트 마크업 자체는 그대로다(8/5 피드백: 순환 버튼 금지) — 접는 건
        노출 시점뿐. 날짜를 옮기면 새 음원이므로 접힌 상태로 되돌린다.
        """
        self.assertIn(".hero-audio:not(.started) .hero-audio-rates { display: none; }",
                      self.style)
        self.assertIn('classList.add("started")', self.script)
        self.assertIn('classList.remove("started")', self.script)

    def test_mobile_topbar_keeps_the_site_descriptor(self):
        """모바일 상단바에도 '무슨 사이트인가' 한 줄이 선다.

        처음 링크를 받아 여는 화면이 모바일인데 정체성 문장이 데스크톱에만
        있었다. 태블릿(≤1100px)은 탭과 폭을 다투니 접힌 채 둔다.
        """
        mobile = self.style.split("@media (max-width: 767px)", 1)[1]
        brand_small = mobile.split(".brand-copy small {", 1)[1].split("}", 1)[0]
        self.assertIn("display: block", brand_small)


class TwoPhaseBootTests(unittest.TestCase):
    """첫 화면은 today.json 한 벌로 먼저 선다 (2026-09-19).

    종전에는 아홉 개 payload 를 **전부 받은 뒤에야** 첫 렌더를 했다. 실측
    (라이브 데이터로 measure_ui.mjs): 첫 렌더 차단 바이트 45,776 KB →
    1,174 KB. 압축 전 값이고, gzip 기준으로는 6.01 MB → 87 KB 다.

    이 검사가 지키는 것은 속도 자체가 아니라 **축약본으로 말하면 안 되는 것을
    말하지 않는가**이다. today.json 에는 최신 회차와 그 이슈만 있으므로,
    전체 카탈로그를 훑어야 맞는 수(변화·수집 원문)와 다른 날짜·다른 탭은
    2단계가 도착할 때까지 미뤄야 한다. 적은 수를 먼저 보였다가 조용히 늘리면
    그 사이에 본 사람에게는 그냥 거짓말이다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def slice_fn(self, name):
        """최상위 함수 하나만 잘라낸다. 다음 함수가 async 일 수도, 파일 끝일 수도 있다."""
        start = self.script.index(f"function {name}(")
        nxt = re.compile(r"^(?:async )?function ", re.M).search(self.script, start + 1)
        return self.script[start:nxt.start() if nxt else len(self.script)]

    def test_the_first_paint_waits_only_for_today_json(self):
        """1단계가 받는 것은 today.json 과 오디오뿐이다.

        loadFullData() 를 await 하고 나서 그리면 이 개편은 통째로 무의미해진다.
        """
        init = self.slice_fn("init")
        paint = init.index("renderBriefing()")
        started = init.index("loadFullData()")
        self.assertLess(started, paint, "2단계는 첫 페인트 전에 **띄우기만** 한다")
        self.assertNotIn("await loadFullData()", init[:paint],
                         "첫 페인트가 전체 데이터를 기다리고 있다")
        self.assertIn('loadJSON("today.json")', init)

    def test_only_a_plain_home_takes_the_short_path(self):
        """딥링크·다른 탭·검색·다른 날짜는 축약본으로 답할 수 없다."""
        gate = self.slice_fn("firstScreenPossible")
        self.assertIn("ISSUE_ROUTE.test(location.pathname)", gate)
        for key in ("view", "issue", "q", "ent", "agenda", "ar", "at", "ad", "ap", "av"):
            self.assertIn(f'"{key}"', gate, f"{key} 파라미터를 거르지 않는다")
        # 날짜는 today.json 을 받아야 비길 수 있으므로 판정이 둘로 갈린다.
        self.assertIn("briefDateFromLocation()", self.slice_fn("firstScreenMatchesDate"))

    def test_the_change_column_never_shows_a_partial_count(self):
        """'변화 N건'은 전체 카탈로그를 훑어야 맞는 수다 — 1단계에서는 안 그린다."""
        self.assertIn("state.partial ? [] : weeklyChangedIssues(briefing)", self.script)
        # 2단계가 이 칸만 다시 그린다. 목록까지 다시 그리면 펼쳐 둔 목차가 접힌다.
        finish = self.slice_fn("finishBoot")
        self.assertIn("renderContinuing(briefing)", finish)
        self.assertNotIn("renderBriefing();\n    renderArchiveSearch", finish)

    def test_the_collected_feed_waits_for_the_news_payload(self):
        """state.news 가 빈 채로 그리면 접힌 서랍 제목이 '원문 0건'이 된다."""
        self.assertIn("if (!state.partial) renderNewsFeed();", self.script)

    def test_other_tabs_do_not_render_on_partial_data(self):
        """흐름·탐색·보고서는 1단계에 없는 payload 를 읽는다 — 빈 화면을 그리지 않는다."""
        switch = self.slice_fn("switchView")
        self.assertIn("if (!state.partial) {", switch)
        for call in ("renderArchiveSearch()", "renderTrend()", "renderPubs()"):
            self.assertIn(call, switch.split("if (!state.partial) {", 1)[1])

    def test_the_date_picker_is_locked_until_the_full_set_lands(self):
        """축약본에는 최신 회차만 있다. 다른 날짜를 고를 수 있게 두면 빈 화면이 뜬다."""
        picker = self.slice_fn("renderDateSelect")
        self.assertIn("const locked = state.partial;", picker)
        self.assertIn("select.disabled = locked", picker)
        self.assertIn("locked ||", picker)

    def test_the_issue_number_is_counted_from_the_date_list(self):
        """state.briefings 로 세면 1단계에서 60호가 '제1호'로 나온다."""
        self.assertNotIn("state.briefings.length - state.briefings.indexOf(briefing)", self.script)
        self.assertIn("allDates.length - allDates.indexOf(briefing.date)", self.script)
        dates = self.slice_fn("briefingDates")
        self.assertIn("state.briefingDates.length", dates)

    def test_the_article_count_means_this_round_not_the_lifetime(self):
        """'원문 N건'은 그 회차에 나간 기사 수다.

        같은 이름(article_count)이 회차 스냅샷에서는 그날치, 카탈로그에서는
        누적을 나른다(실측 2026-09-19: 34 vs 187). 1단계는 카탈로그 행을 쓰므로
        그대로 두면 화면이 다섯 배 넘는 수를 말한다. card_article_count 가 그
        회차분이고 두 값은 최신 회차에서 정확히 같다(18건 대조 불일치 0).
        """
        self.assertIn("issue.card_article_count ?? issue.article_count ?? 0", self.script)

    def test_a_missing_today_payload_falls_back_instead_of_dying(self):
        """today.json 이 없거나 깨진 세대에서도 사이트는 서야 한다."""
        init = self.slice_fn("init")
        self.assertIn('loadJSON("today.json").catch(() => null)', init)
        self.assertIn("today.briefing && today.issues", init)


class DomainChipStaysBlankTests(unittest.TestCase):
    """분류 칩은 값이 없으면 **빈칸**이다. 근사하지 않는다.

    2026-09-11 에 topics 로 칩을 근사한 적이 있고, 그 근사가 '에너지안보·통상'
    같은 틀린 칩을 맞는 척 세웠다(지니 09-15). 되돌린 결론이 "빈칸이 틀린 칩보다
    낫다"였다.

    그 결론이 지금 시험대에 있다 — v2 의 빌더는 khnp_domain 을 만들지 않아서
    (라이브 issues.json 587건 중 보유 0건, 2026-09-19 실측) 칩이 **늘** 빈다.
    빈 자리를 본 다음 사람이 "topics 라도 쓰자"로 돌아가는 것이 이 코드의 가장
    그럴듯한 고장 방식이라, 그 길을 여기서 막는다.

    되살리는 길은 근사가 아니라 **12개 현안 대분류 어휘를 정하고 이슈마다 값을
    매기는 것**이다. 그건 제품 결정이라 코드가 혼자 고를 수 없다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.chip = cls.script.split("function tocChips(", 1)[1].split("\n}", 1)[0]

    def test_the_chip_reads_only_the_domain_field(self):
        self.assertIn("issue.khnp_domain", self.chip)
        self.assertNotIn("topics", self.chip, "칩이 topics 로 근사하고 있다 — 되돌린 길이다")
        self.assertNotIn("TOPIC_LABELS", self.chip)

    def test_an_issue_without_a_domain_renders_nothing(self):
        """`if (!domain) return "";` 한 줄이 이 계약의 전부다."""
        self.assertRegex(self.chip, r'if \(!domain\) return "";')
        # :empty 로 접히는 CSS 가 그 빈칸을 자리까지 걷는다.
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".toc-chips:empty { display: none; }", css)

    def test_the_comment_says_the_field_is_absent_today(self):
        """'가끔 빈다'와 '늘 빈다'는 다른 말이다 — 다음 사람이 다시 재지 않게."""
        self.assertIn("587건 중 보유 0건", self.script)

    def test_the_filter_that_the_chip_feeds_is_still_wired(self):
        """칩·홈 필터·탐색 필터는 한 기능이다. 칩이 살아나면 셋이 같이 산다.

        빈칸이라고 아래 둘을 걷어내면, 값을 내기 시작한 날 화면 절반만 살아난다.
        """
        self.assertIn("data-hub-domain", self.script)
        self.assertIn("homeDomainFilter", self.script)
        self.assertIn("state.archiveDomain", self.script)


class SavedIssueAliasTests(unittest.TestCase):
    """저장한 이슈가 옮겨 가도 사용자는 그것을 잃지 않는다 (2026-09-19 복구).

    `issue_id` 는 예전에 클러스터 재계산마다 옮겨 다녔다(실측 2026-09-12: 11일에
    16.8%). 원장이 그 이동을 `issue_aliases.json` 에 적어 매일 굽는데(라이브 212건),
    2026-09-17 화면 층 교체 때 **읽는 코드가 구현과 함께 내려갔다.**

    그 사이 증상: 저장해 둔 이슈가 옮겨 가면 앱 안에서는 묘비로만 남았다.
    정적 `/issue/<id>/` 는 빌드가 만든 리다이렉트 페이지가 살리지만
    localStorage 에 키로 박힌 값과 `?issue=` 딥링크는 그것으로 구해지지 않는다.

    실측(라이브 별칭표로 브라우저 재현, 옛 id `issue-02e1bb4b…`):
        before  묘비 1 · 카드 0 · 저장값은 옛 주소 그대로
        after   묘비 0 · 카드 1 · 저장값이 현재 주소로 옮겨짐

    순수 함수 쪽 규칙(사슬·고리·덮어쓰기 순서)은 web/tests/saved_alias_migration.mjs
    16건이 잠근다. 여기서는 **그 함수가 실제로 불리는가**만 본다 — 되살릴 때 가장
    빠지기 쉬운 것이 배선이다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_the_pure_functions_are_back(self):
        self.assertIn("const ALIAS_CHAIN_LIMIT = 8;", self.script)
        self.assertIn("function resolveAlias(", self.script)
        self.assertIn("function migrateSavedIds(", self.script)

    def test_the_saved_list_tries_the_ledger_before_erecting_a_tombstone(self):
        saved = self.script.split("function renderSaved(", 1)[1].split("\n}", 1)[0]
        self.assertIn("restoreSavedFromAliases()", saved)
        # 되살아나면 목록을 다시 그린다. 안 그리면 복구는 됐는데 화면은 묘비다.
        self.assertIn("if (restored) renderSaved()", saved)
        # 묘비는 그 뒤에 남은 것만 세운다.
        self.assertIn("const tombstones = missing.map(", saved)

    def test_the_dialog_resolves_an_old_address_too(self):
        """`?issue=<옛 id>` 는 종전에 조용히 아무 일도 안 일어났다."""
        opener = self.script.split("function openIssueDialog(", 1)[1].split("\n}", 1)[0]
        self.assertIn("reopenViaAlias(issueId, updateUrl)", opener)
        via = self.script.split("function reopenViaAlias(", 1)[1].split("\n}", 1)[0]
        # 사슬 끝이 지금 카탈로그에 있을 때만 연다 — 없으면 빈 다이얼로그가 뜬다.
        self.assertIn("!currentIssueById(target)", via)
        self.assertIn("openIssueDialog(target, updateUrl)", via)

    def test_the_alias_table_is_fetched_lazily_and_once(self):
        """원장은 계속 자란다. 첫 화면에서 통째로 받는 파일에 넣지 않는다."""
        self.assertIn('loadRootJSON("issue_aliases.json", true)', self.script)
        saved = self.script.split("function renderSaved(", 1)[1].split("\n}", 1)[0]
        self.assertIn("missing.length && !issueAliases", saved)
        loader = self.script.split("async function loadIssueAliases(", 1)[1].split("\n}", 1)[0]
        self.assertIn("if (issueAliases) return issueAliases;", loader)

    def test_the_contract_check_actually_runs(self):
        """안 도는 검사는 없는 검사인데 초록불은 있는 검사처럼 보인다."""
        self.assertTrue((ROOT / "tests" / "saved_alias_migration.mjs").is_file())
        deploy = (ROOT.parent / ".github" / "workflows" / "deploy-web.yml").read_text(encoding="utf-8")
        self.assertIn("node web/tests/saved_alias_migration.mjs", deploy)


class ChangeLogHistoryTests(unittest.TestCase):
    """변화 이력 여러 건을 상세에서 다시 보인다 (2026-09-19 복구).

    한 줄(`change_display` · `change_kind` · '직전까지')은 v1 도 읽고 있었다.
    **여러 건을 목록으로 세우는 코드만** 2026-09-17 화면 층 교체 때 내려갔고,
    그 CSS 도 함께 빠지면서 web/tests/test_change_log_arrow.py 가 그때부터
    빨간불이었다(이 커밋이 그것을 고친다).

    라이브 커버리지는 낮다 — 이슈 587건 중 change_log 보유 16건(2.7%),
    그중 2건 이상은 4건(2026-09-19 실측). 게이트가 '같은 이슈 안에서 확인된
    것만' 싣기 때문이고, 낮은 것이 정상이다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        cls.section = cls.script.split("function changeLogSection(", 1)[1].split("\n}", 1)[0]

    def test_the_section_is_wired_into_the_dialog(self):
        """되살릴 때 가장 빠지기 쉬운 것이 배선이다."""
        self.assertIn("${changeLogSection(issue)}", self.script)
        self.assertIn('class="dialog-changelog"', self.script)

    def test_an_empty_history_renders_nothing(self):
        """0건짜리 칸은 세지 않는다 — '후속 0건'은 정보가 아니라 빈 자리의 이름이다."""
        self.assertIn("if (!entries.length) return \"\";", self.section)
        # 0 인 쪽은 꼬리 문구에서도 빠진다.
        self.assertIn('moves ? `단계 이동 ${moves}건` : ""', self.section)

    def test_only_the_two_judged_kinds_are_labelled(self):
        """material/minor 만 싣는다. 모르는 kind 가 라벨 없이 새어 나가면 안 된다."""
        self.assertIn('const CHANGE_LOG_LABELS = { material: "단계 이동", minor: "후속 보도" };',
                      self.script)
        picker = self.script.split("function changeLog(issue) {", 1)[1].split("\n}", 1)[0]
        self.assertIn("filter(entry => CHANGE_LOG_LABELS[entry.kind])", picker)

    def test_the_span_is_written_in_article_days(self):
        """판정은 회차 사이에서 내려지지만 **기사일로** 적는다.

        바로 아래 타임라인이 기사일로 서 있어서다 — 회차를 적으면 두 블록이 같은
        사건을 하루 어긋나게 말하고(실측 그라블린: 회차 8/28 · 기사일 8/27),
        읽는 사람은 가리키는 줄을 못 찾는다.
        """
        span = self.script.split("function changeLogSpan(entry) {", 1)[1].split("\n}", 1)[0]
        self.assertIn("entry.prior_article_date || entry.prior_date", span)
        self.assertIn("entry.article_date || entry.date", span)

    def test_the_stage_vocabulary_never_reaches_the_screen(self):
        """빌드가 함께 싣는 reason(stage_flip·scale_advance…)은 쓰지 않는다.

        그건 event_stage 의 어휘 라벨이라 사건 설명이 아니다 — 실측에서
        「예타 면제」 기사에 '정지·가동중단'이 붙어 있었다. 여기서 말할 수 있는
        것은 "그 회차에 단계가 움직였다"까지다.
        """
        self.assertNotIn("entry.reason", self.section)
        self.assertNotIn("entry.similarity", self.section)

    def test_both_ends_of_the_pair_are_printed(self):
        """짝의 두 끝이 곧 정보다 — 오늘 상태 하나만 놓고 '달라졌다'고 하지 않는다."""
        self.assertIn("change-log-before", self.section)
        self.assertIn("entry.prior_title", self.section)
        self.assertIn("change-log-after", self.section)

    def test_the_arrow_is_a_pseudo_element_not_body_text(self):
        """본문에 넣으면 복사·읽기 순서에 기호가 섞인다."""
        self.assertIn('.change-log-after::before', self.css)
        self.assertIn('content: "→";', self.css)
        self.assertNotIn("→", self.section)


class MainNavOrderTests(unittest.TestCase):
    """탭 차례는 화면 다섯 개가 서로에게 갖는 관계다 (2026-09-19).

    오늘 → 흐름 → 탐색 → 장기 스토리 → 보고서.
    앞 셋은 시간 축(오늘 · 이번 주 · 지난 전부)이고, 뒤 둘은 그 위에 얹는
    가공물이다. 장기 스토리가 보고서 앞에 서는 이유는 그것이 원장에서 자동으로
    이어 붙인 **재료**이고 보고서는 사람이 들고 나가는 **결과**이기 때문이다.
    차례를 잃으면 "보고서 옆에 또 다른 보고서"로 읽힌다.

    상단(.main-tabs)과 하단(#mobileTabs)은 같은 차례여야 한다. 폭에 따라
    차례가 갈리면 같은 사이트를 두 벌로 설명해야 한다 — 홈의 읽는 순서를
    마크업 하나로 못 박은 것과 같은 이유다.
    """

    # 해외 AI(2026-10-14)는 오늘 바로 뒤다 — 같은 '하루치 목차' 화면이고, 데이터가
    # 없으면 hidden 으로 빠져 나머지 차례는 그대로다.
    # 신규원전 공론화(2026-10-15)는 「오늘」 바로 뒤 — 국내·시한부 주제라 해외 동향보다 앞에 둔다
    # (docs/2026-10-15-new-build-deliberation-tab-direction.md §7-2).
    # 2026-12-23: 그 자리가 「안전」 메뉴가 됐고, 공론화는 그 안의 둘째 탭이다(docs/2026-12-23-safety-tab-plan.md).
    ORDER = ["news", "safety", "ai", "trend", "search", "longterm", "report"]

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def _views(self, block):
        return re.findall(r'data-view="([a-z]+)"', block)

    def test_the_top_tabs_run_in_the_decided_order(self):
        top = self.html.split('id="mainTabs"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(self._views(top), self.ORDER)

    def test_the_phone_tabs_run_in_the_same_order(self):
        bottom = self.html.split('id="mobileTabs"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(self._views(bottom), self.ORDER)

    def test_the_view_list_is_written_in_that_order_too(self):
        """VIEW_IDS 의 순서는 동작에 쓰이지 않는다 — 그래서 더 잘 어긋난다.

        `includes` 와 `forEach(hidden)` 뿐이라 틀려도 아무것도 안 깨지고,
        그 상태로 남으면 다음 사람이 어느 쪽을 사실로 읽어야 할지 모른다.
        """
        listed = self.script.split("const VIEW_IDS = ", 1)[1].split("]", 1)[0]
        views = re.findall(r'"([a-z]+)"', listed)
        self.assertEqual(views[views.index("safety") + 1], "deliberation")
        self.assertEqual([view for view in views if view != "deliberation"], self.ORDER)


class ViewSectionsAreNotDuplicatedTests(unittest.TestCase):
    """화면 구역은 한 벌씩만 있어야 한다 (2026-09-19).

    `id="view-trend"` 와 `id="search-saved"` 가 각각 두 벌로 실려 있었다.
    `getElementById` 는 첫째만 잡으므로 둘째 벌은 화면에 서지도 않고 렌더러가
    건드리지도 않는 죽은 마크업이었는데, 두 벌의 내용이 **서로 달랐다** —
    둘째 벌에는 `thisWeekBody` 도 '집계 방법' 문단도 없었다. 즉 "화면에서
    사라진 것 같다"를 조사할 때 파일에서 먼저 눈에 띄는 쪽이 거짓말을 한다.

    구역 순서를 고칠 때도 같은 함정이다 — 한 벌만 고치면 파일 안에 옛 차례와
    새 차례가 공존한다. 중복 자체를 계약으로 막는다.
    """

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")

    def test_every_element_id_appears_once(self):
        ids = re.findall(r'\sid="([A-Za-z0-9_-]+)"', self.html)
        dupes = sorted(name for name, count in Counter(ids).items() if count > 1)
        self.assertEqual(dupes, [], f"id 가 두 번 이상 쓰였다: {dupes}")


class LongTermStoryScreenTests(unittest.TestCase):
    """장기 스토리(Beta) 화면을 되살린다 (2026-09-19).

    `threads.json` 은 그동안에도 매일 구워졌고 판정에 LLM 까지 태웠다(회차당
    asked 7 · candidates 3472 · events 388). 그런데 2026-09-17 화면 층 교체 때
    `VIEW_IDS` 에서 longterm 이 빠지면서 탭도 `?view=longterm&th=` 딥링크도
    오늘 화면으로 떨어졌다 — **매일 값을 치르면서 아무도 못 보는 상태**였다.

    내린 이유는 "이슈의 흐름은 v3 의 3단 시트가 맡는다"였는데, 그 시트도
    ui-v3.js 와 함께 사라졌다. 대체재가 없어진 셈이라 되살린다.

    데이터 정합성은 backlog 기록(2026-09-13: 101건 중 97건 불일치)보다 크게
    나아졌다. 2026-09-19 라이브 실측: 사건 링크 263개 중 카탈로그에 없는 것
    25개(9.5%), 스토리 89건 중 19건(21.3%). 그중 **유령 중복은 1개**뿐이고
    나머지 24개는 그냥 정리된 사건이다 — PR #107·#110 이 한 일이다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_the_view_is_reachable_again(self):
        self.assertIn('"search", "longterm", "report"]', self.script)
        self.assertIn('id="view-longterm"', self.html)
        self.assertIn('data-view="longterm"', self.html)
        self.assertIn('if (view === "longterm") renderLongTerm();', self.script)

    def test_the_phone_can_reach_it_at_all(self):
        """상단 탭에만 두면 폰에서는 **기능이 없는 것과 같다**.

        `.main-tabs` 는 좁은 화면에서 `display: none` 이라, 되살린 탭이 상단에만
        있으면 폰 사용자는 화면의 존재 자체를 모른다 — 2026-09-19 사용자 보고가
        정확히 그것이었다. 게이트는 선택자 하나가 상·하단을 함께 잡는다.
        """
        self.assertIn(".main-tabs { display: none; }",
                      self.css.split("@media (max-width: 767px)", 1)[1][:4000])
        mobile_nav = self.html.split('id="mobileTabs"', 1)[1].split("</nav>", 1)[0]
        self.assertIn('data-view="longterm"', mobile_nav)
        # 기본은 닫힘 — 데이터가 죽은 날 빈 화면으로 가는 칸을 남기지 않는다.
        row = [line for line in mobile_nav.splitlines() if 'data-view="longterm"' in line][0]
        self.assertIn("hidden", row)
        chrome = self.script.split("function syncLongTermChrome(", 1)[1].split("\n}", 1)[0]
        self.assertIn("""document.querySelectorAll('[data-view="longterm"]')""", chrome)

    def test_the_bottom_bar_does_not_hardcode_its_column_count(self):
        """칸 수가 런타임에 4와 5를 오간다 — 상수로 박으면 한쪽이 깨진다.

        `repeat(4, 1fr)` 이면 다섯 번째가 둘째 줄로 떨어져 하단 탭이 두 층이
        되고, `repeat(5, 1fr)` 이면 게이트가 닫힌 날 빈 칸이 하나 남는다.

        그리고 `.mobile-tabs button` 이 `display: grid` 라 UA 의
        `[hidden] { display: none }` 을 특정도로 이긴다 — 명시하지 않으면
        `hidden` 이 아무 일도 하지 않는다(이 저장소에서 실제로 겪은 함정).
        """
        tabs = self.css.split("@media (max-width: 767px)", 1)[1]
        tabs = tabs[tabs.index(".mobile-tabs {"):]
        block = tabs[:tabs.index("}")]
        self.assertIn("grid-auto-flow: column", block)
        self.assertIn("grid-auto-columns: 1fr", block)
        self.assertNotRegex(block, r"grid-template-columns:\s*repeat\(")
        self.assertIn(".mobile-tabs button[hidden] { display: none; }", self.css)
        # 라벨을 줄여서 맞추면 안 된다 — 최소 12.5px 계약이 따로 있다.
        # 360px 에서 칸당 72px, '장기 스토리' 실측 57px 로 들어간다.
        self.assertIn(".mobile-tabs button span { white-space: nowrap; }", self.css)

    def test_the_payload_is_optional(self):
        """threads.json 이 없거나 깨져도 나머지 화면은 산다."""
        self.assertIn('loadJSON("threads.json").catch(() => null)', self.script)

    def test_every_entrance_passes_the_same_gate(self):
        """탭·딥링크·뒤로가기 어느 쪽으로도 닫힌 화면에 못 들어간다.

        게이트가 크롬 한 군데에만 있으면 안전장치가 아니다.
        """
        self.assertIn('if (view === "longterm" && !longTermReady()) view = "news";', self.script)
        self.assertIn('if (state.view === "longterm" && !longTermReady())', self.script)
        chrome = self.script.split("function syncLongTermChrome(", 1)[1].split("\n}", 1)[0]
        self.assertIn("const ready = longTermReady();", chrome)
        # v3 잔재가 남으면 탭이 영영 안 뜬다 — ui-v3.js 는 이 저장소에 없다.
        self.assertNotIn('state.ui !== "v3"', self.script)

    def test_an_event_the_catalog_dropped_is_text_not_a_button(self):
        """누르면 아무 일도 안 일어나는 버튼은 고장으로 읽힌다.

        스토리는 사건을 **기록**으로 들고 있지만 카탈로그는 흡수·정리로 그 id 를
        놓을 수 있다(실측 263개 중 25개). 기록은 남기되 열 수 있을 때만 버튼이다.
        브라우저 실측: 버튼 238 + 글자 25 = 263.
        """
        helper = self.script.split("function threadEventOpenable(", 1)[1].split("\n}", 1)[0]
        self.assertIn("currentIssueById(event.event_id)", helper)
        timeline = self.script.split("function threadTimeline(", 1)[1].split("\n}", 1)[0]
        self.assertIn("threadEventOpenable(event)", timeline)
        self.assertIn('class="longterm-event is-closed"', timeline)
        # 흐리게만 둔다 — 사건이 취소된 게 아니라 여는 길이 없을 뿐이다.
        self.assertIn(".longterm-event.is-closed", self.css)
        self.assertNotIn("line-through", self.css.split(".longterm-event.is-closed", 1)[1][:400])

    def test_the_count_matches_what_is_listed(self):
        """저장된 event_count 는 카탈로그가 놓은 것까지 세어 목록보다 클 수 있다.

        실측: 89건 중 19건이 어긋난다. 머리에 8건이라 적고 8줄을 세우는 것이
        맞지, 8건이라 적고 6줄을 세우면 화면이 제 목록을 부정한다.
        """
        card = self.script.split("function threadCard(", 1)[1].split("\n}", 1)[0]
        self.assertIn("(thread.events || []).length}건", card)
        self.assertNotIn("thread.event_count", card)

    def test_the_gate_check_actually_runs(self):
        """회귀가 나면 조용하다 — 탭이 떠 있고 몇 주 된 이야기가 '최신'인 척 선다."""
        self.assertTrue((ROOT / "tests" / "long_term_gate.mjs").is_file())
        deploy = (ROOT.parent / ".github" / "workflows" / "deploy-web.yml").read_text(encoding="utf-8")
        self.assertIn("node web/tests/long_term_gate.mjs", deploy)

    def test_the_screen_says_what_it_is(self):
        """사람이 엮은 연재가 아니라 자동 군집이라는 것을 화면이 먼저 말한다."""
        self.assertIn('id="longTermNote"', self.html)
        self.assertIn("자동으로 묶은 것이라", self.script)
        self.assertIn("beta-badge", self.html)


class RevisitPathTests(unittest.TestCase):
    """재방문 가치 — 최근 본 이슈 · '지난 확인 이후' 요약 · 행 전체 클릭.

    셋 다 클라이언트 전용(localStorage)이라 빌드 산출물 없이 소스만 검사한다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_recent_issue_trail_is_wired(self):
        # 기록: 다이얼로그·근거 패널 두 열람 경로 모두에서 남는다.
        dialog = self.script.split("function openIssueDialog(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("recordRecentIssue(", dialog)
        action = self.script.split("function handleIssueAction(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("recordRecentIssue(", action)
        # 표시: 저장 탭에서 그리고, 클릭 위임 목록에 컨테이너가 올라 있어야
        # 산다(위임 목록 누락은 이 저장소의 단골 사고 경로다).
        self.assertIn('"recentIssueList"', self.script)
        self.assertIn('id="recentPanel"', self.html)
        # 발자취는 저장이 아니다 — 사라진 id 는 톰스톤 없이 떨어진다.
        render = self.script.split("function renderRecentIssues(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn(".filter(Boolean)", render)
        # 새 키는 README 표에 문서화한다(기존 키들과 같은 계약).
        self.assertIn("nuclens-recent-issues", self.readme)
        self.assertIn("nuclens-last-visit", self.readme)

    def test_return_note_shows_once_per_visit(self):
        render = self.script.split("function renderReturnNote(", 1)[1].split("\nfunction ", 1)[0]
        # 판정보다 먼저 기준점을 오늘로 옮긴다 — 그래야 한 방문에 한 번만 뜬다.
        self.assertLess(render.index('setItem("nuclens-last-visit"'), render.index("box.hidden"))
        # 셀 것이 하나도 없으면 조용히 사라진다. 빈 배너는 공지가 아니라 소음이다.
        self.assertIn("box.hidden = true", render)
        # 이동 버튼은 실제 놓친 브리핑이 있을 때만 선다(죽은 컨트롤 금지).
        self.assertIn("missed.length > 1", render)

    def test_issue_row_click_defers_to_title_button(self):
        # 행 전체 클릭은 제목 버튼에 위임한다 — 경로가 갈라지면 rail/다이얼로그
        # 분기가 두 곳에 복제된다.
        action = self.script.split("function handleIssueAction(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('closest("[data-issue-card]")', action)
        self.assertIn('closest("a, button")', action)
        self.assertIn("isCollapsed", action, "드래그 선택을 클릭으로 오인하면 안 된다")
        # 커서는 실제로 클릭되는 행에만 준다.
        self.assertIn(".issue-card[data-issue-card] { cursor: pointer; }", self.style)

    def test_keyword_table_drops_zero_rows(self):
        # 실측: '한수원 0 0 0 신규 근거 0건' — 언급 0·전주 0 행이 신규 배지와
        # 근거 버튼까지 달고 표에 섰다. 0·0 행은 정보가 아니다.
        rows = self.script.split("function keywordRows(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("row.now > 0 || row.prev > 0", rows)

    def test_trend_intro_wraps_overline_and_title(self):
        # .trend-intro 는 flex space-between — 래퍼 없이 두 형제를 두면
        # 오버라인과 h1 이 화면 양끝으로 갈라진다(1440px 실측 사고).
        intro = self.html.split('class="trend-intro"', 1)[1].split("</h1>", 1)[0]
        self.assertIn("<div>", intro)


class FirstScreenDensityTests(unittest.TestCase):
    """첫 화면에 목록이 보여야 한다.

    실측(1440×900): 선두 카드가 564px 이라 이슈 행이 **0개** 보였다. 원인은
    카드가 해석 5블록을 통째로 들고 있었기 때문이고, 그렇게 된 이유는 근거
    패널이 (중복을 피하려고) 다른 이슈를 보여주고 있었기 때문이다.
    패널이 선두 이슈를 맡으면 카드는 사실만 남기면 된다 → 290px, 2행 노출.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_rail_defaults_to_the_lead_issue(self):
        sidebar = self.script.split("function renderBriefingSidebar(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("state.railIssueId = leadId", sidebar)
        # 예전 규칙(선두를 피해 그다음 이슈를 잡는다)이 돌아오면 안 된다.
        self.assertNotIn("issue.issue_id !== leadId", sidebar)

    def test_lead_card_drops_interpretation_only_where_the_rail_shows_it(self):
        lead = self.script.split("function leadCard(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('group: "fact"', lead)
        self.assertIn('group: "read"', lead)
        # 접는 조건은 폭이 아니라 '패널이 실제로 보이는가' 다 — 값이 두 곳에
        # 있으면 갈라진다(railIsActive 는 렌더 결과를 직접 본다).
        self.assertIn("railIsActive()", lead)
        self.assertIn('block.group === "fact"', lead)

    def test_narrow_widths_keep_every_block(self):
        """패널이 없는 폭에서 해석이 사라지면 2026-08-03 모바일 감사의 재발이다.

        조건이 railIsActive() 하나이므로 패널이 없으면 자동으로 전부 선다.
        경계를 넘을 때 다시 그리지 않으면 리사이즈한 사용자만 해석을 잃는다.
        """
        self.assertIn('matchMedia("(min-width: 1200px)")', self.script)
        self.assertIn("railScreen.addEventListener", self.script)
        # CSS 쪽 경계값과 같은 숫자를 쓰는지 — 어긋나면 해석이 증발하는 구간이 생긴다.
        self.assertIn("@media (min-width: 1200px)", self.style)


class VisualSystemTests(unittest.TestCase):
    """2026-08-06 시각 개편 — 잉크 크롬 · 대비 사다리 · 구역 번호 · 목록 밀도.

    이 저장소는 리디자인이 "체감 안 됨"으로 두 번 되돌아왔다(8/3 `243f84e`,
    8/5 `3c6d828`). 원인은 매번 같았다: 기능은 늘었는데 화면의 뼈대(팔레트·
    크롬·밀도)가 그대로였다. 그래서 여기서는 **눈에 보이는 값**을 잠근다.
    """

    @classmethod
    def setUpClass(cls):
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")

    def _rule(self, selector):
        """선택자 하나의 선언 블록을 문자열로 꺼낸다(첫 번째 정의 기준)."""
        index = self.style.index(selector + " {")
        return self.style[index:self.style.index("}", index)]

    def test_chrome_is_ink_not_page_tinted(self):
        """상단바·하단 탭은 지면이 아니라 크롬이다 — 배경과 같은 톤에 blur 만
        얹으면 스크롤할 때 도구와 내용의 경계가 사라진다."""
        topbar = self._rule(".topbar")
        self.assertIn("background: var(--c-primary)", topbar)
        self.assertNotIn("backdrop-filter", topbar)
        mobile = self.style.split("@media (max-width: 767px)", 1)[1]
        tabs = mobile[mobile.index(".mobile-tabs {"):]
        self.assertIn("background: var(--c-primary)", tabs[:tabs.index("}")])

    def test_mobile_footer_content_clears_fixed_tabs(self):
        mobile = self.style.split("@media (max-width: 767px)", 1)[1]
        footer = mobile[mobile.index(".foot {"):mobile.index("}", mobile.index(".foot {"))]
        self.assertIn("padding-bottom: calc(68px + env(safe-area-inset-bottom))", footer)
        self.assertIn("margin-bottom: calc(-68px - env(safe-area-inset-bottom))", footer)

    def test_focus_ring_survives_on_ink_chrome(self):
        """포커스 링 안쪽 고리는 배경색으로 링을 띄운다. 잉크 크롬 위에서
        밝은 --c-bg 가 그대로 오면 흰 테가 둘러쳐진다."""
        self.assertIn(".topbar :focus-visible", self.style)
        self.assertIn(".mobile-tabs :focus-visible", self.style)
        index = self.style.index(".mobile-tabs :focus-visible")
        self.assertIn("var(--c-primary)", self.style[index:index + 160])

    def test_paper_and_surface_are_separated(self):
        """종이(--c-bg)와 표면(--c-surface)이 붙어 있으면 패널·입력·표지가
        배경에서 떨어지지 않는다. 예전 값은 명도차가 4% 안이었다."""
        def token(name):
            return re.search(rf"--{name}:\s*(#[0-9a-f]{{3,6}})", self.style).group(1)
        gap = _luminance("#ffffff" if token("c-surface") == "#fff" else token("c-surface")) \
            - _luminance(token("c-bg"))
        self.assertGreater(gap, 0.08, "표면이 종이에서 충분히 떨어지지 않는다")

    def test_sections_are_numbered_not_repeated_overlines(self):
        """같은 오버라인 세 벌 대신 모노 번호로 구역을 가른다.

        오버라인 어휘 자체는 TODAY·THIS WEEK 두 종으로 잠겨 있고(별도 테스트),
        여기서는 '한 화면에서 되풀이하지 않는다'를 지킨다.
        """
        # 오늘 탭에는 오버라인이 없다 — 패널이 01번 행으로 바로 시작한다.
        self.assertEqual(self.html.count('class="brief-kicker"'), 0)
        self.assertGreaterEqual(self.html.count('class="sec-no"'), 5)
        self.assertIn("font-family: var(--ff-mono)", self._rule(".sec-no"))
        # 구역 머리는 잉크 괘선으로 시작한다 — 번호만 붙이면 목록의 일부로 읽힌다.
        #
        # 폭은 --bd-* 로 풀어서 재고, 색은 잉크 계열이면 통과시킨다. 예전에는
        # "border-top: 2px solid var(--c-primary)" 를 문자열로 붙잡았는데,
        # 그러면 토큰 이름 한 번 바뀔 때마다 지키려던 것과 무관하게 빨개진다.
        # 지키려는 것은 '구역이 잉크 괘선으로 열린다', 그것뿐이다.
        widths = dict(re.findall(r"--bd-(\d):\s*(\d+)px", self.style))
        rule = self._rule(".section-heading:not(.compact)")
        match = re.search(
            r"border-top:\s*(?:var\(--bd-(\d)\)|(\d+)px)\s+solid\s+var\(--c-([\w-]+)\)",
            rule,
        )
        self.assertIsNotNone(match, f"구역 머리에 잉크 괘선이 없다: {rule}")
        width = int(widths[match.group(1)]) if match.group(1) else int(match.group(2))
        self.assertGreaterEqual(width, 1, "구역 괘선이 사라지면 목록과 안 갈린다 — 소프트 전환 후 구분은 굵기가 아니라 색(잉크 vs 회색)이다")
        self.assertIn(match.group(3), {"primary", "primary-strong", "edge"})

    def test_issue_rows_are_dense_and_react_as_one(self):
        """행 높이를 정하던 두 값(세로 액션 스택·32px 패딩)을 되돌리지 않는다.

        예전에는 `"padding: var(--sp-5)"` 를 문자열로 붙잡았다. 그러면 토큰
        이름이 한 번 바뀔 때마다 지키려던 것과 무관하게 빨개진다. 지키려는 건
        숫자 20 이 아니라 **행 높이 예산**이다 — 1440×900 에서 목록 영역이 받는
        높이가 약 285px 이라, 표준 행(제목 한 줄 + 요약 한 줄 + 사유 칩)이 130px 을 넘으면
        두 번째 행이 폴드 아래로 내려간다. 그래서 계산으로 잠근다.
        """
        tokens = {
            name: int(value)
            for name, value in re.findall(r"--sp-(\d+):\s*(\d+)px", self.style)
        }
        tokens.update({
            f"bd{name}": int(value)
            for name, value in re.findall(r"--bd-(\d):\s*(\d+)px", self.style)
        })

        def px(raw):
            raw = raw.strip()
            token = re.fullmatch(r"var\(--sp-(\d+)\)", raw)
            if token:
                return tokens[token.group(1)]
            token = re.fullmatch(r"var\(--bd-(\d)\)", raw)
            if token:
                return tokens[f"bd{token.group(1)}"]
            return int(re.fullmatch(r"(\d+)px", raw).group(1))

        card = self._rule(".issue-card")
        pad = px(re.search(r"padding:\s*([^\s;]+)", card).group(1))
        border = px(re.search(r"border:\s*([^\s;]+)\s+solid", card).group(1))
        title_size = px(re.search(r"--t-card:\s*([\d.]+px)", self.style).group(1))
        h3 = self._rule(".issue-card h3")
        gap = px(re.search(r"margin:\s*0 0 (\d+px)", h3).group(1))
        title_lh = float(re.search(r"line-height:\s*([\d.]+)", h3).group(1))
        # 카드 본문은 라벨 붙은 세 칸(.issue-line)이다. 예전엔 요약 한 줄이라
        # .issue-summary 를 읽었는데, 그 규칙은 이제 카드에 안 쓰인다.
        line_rule = re.search(r"^\.issue-line \{([^}]*)\}", self.style, re.M).group(1)
        body_lh = float(re.search(r"line-height:\s*([\d.]+)", line_rule).group(1))
        line_gap = px(re.search(r"margin:\s*0 0 (\d+px)", line_rule).group(1))
        body_size = px(re.search(r"--t-body:\s*([\d.]+px)", self.style).group(1))
        topic_chip = self._rule(".topic-chip")
        reason_chip = self._rule(".issue-reason-chip.topic-chip")
        min_size = float(re.search(r"--t-min:\s*([\d.]+)px", self.style).group(1))
        chip_lh = float(re.search(r"line-height:\s*([\d.]+)", reason_chip).group(1))
        chip_pad = float(re.search(r"padding:\s*([\d.]+)px", topic_chip).group(1))
        chip_border = px(re.search(r"border:\s*([^\s;]+)\s+solid", topic_chip).group(1))
        chip_height = min_size * chip_lh + chip_pad * 2 + chip_border * 2
        self.assertLessEqual(chip_height, 26, "사유 칩이 26px 밀도 계약을 넘는다")
        self.assertIn("margin: 0", reason_chip)
        self.assertNotIn("topic-row", self._rule(".issue-reason-row"))

        # 130px 계약은 카드가 요약 한 줄이던 시절의 것이다. 2026-08-08 개편으로
        # 카드는 제목 2줄 + 라벨 붙은 세 칸 + 사유 칩이 됐고, 그 구조에서 130px 은
        # 산술적으로 불가능하다. 계약을 완화한 게 아니라 새 구조로 다시 계산했다 —
        # 상한을 지우면 다음 사람이 네 번째 칸을 얹는다.
        title_lines, body_lines = 2, 3
        height = (pad * 2 + border * 2 + title_size * title_lh * title_lines + gap
                  + (body_size * body_lh + line_gap) * body_lines + chip_height)
        self.assertLessEqual(
            height, 220,
            f"세 칸이 다 찬 카드가 {height:.0f}px — 220px 을 넘으면 폴드에 두 장이 안 들어온다",
        )
        # 라벨 열이 접히면 역할 구분이 사라진다.
        self.assertIn("white-space: nowrap", self._rule(".issue-line-label"))
        # 칸당 최대 세 줄. 한 줄 계약은 "문장이 한 줄짜리로 들어온다"는 전제 위에
        # 있었는데 2026-08-16 실측에서 그 전제가 깨져 있었다 — 변화 문장 중앙값
        # 139자 · 요약 73자인데 카드 한 줄은 약 32자라 100% 가 잘렸고, 화살표
        # 문장은 잘린 자리에 **바뀌기 전 상태**만 남아 '달라진 것' 라벨과 어긋났다.
        # 세 줄로 올린 뒤 실측: 잘린 줄 0/14(한 줄일 때 14/14, 두 줄일 때 8/14).
        # 네 줄 이상은 금지 — 카드가 문단이 되면 목록이 아니라 읽을거리가 된다.
        clamp = re.search(r"-webkit-line-clamp:\s*(\d+)", self._rule(".issue-line-text"))
        self.assertIsNotNone(clamp, "카드 본문에 줄 수 상한이 없다")
        self.assertLessEqual(int(clamp.group(1)), 3, "카드 한 칸이 네 줄 이상이 됐다")

        actions = self._rule(".issue-list .issue-card .issue-actions")
        self.assertIn("flex-direction: row", actions, "액션이 다시 세로로 쌓인다")
        # hover 는 세 값이 함께 움직인다 — 하나만 변하면 '켜졌나' 싶다.
        hover = self._rule(".issue-card:hover")
        self.assertRegex(hover, r"border-color:\s*var\(--c-(primary|edge)\)")
        self.assertIn("background:", hover)
        self.assertIn(".issue-card:hover .issue-index", self.style)

    def test_tab_underline_animates_without_layout_shift(self):
        """활성 표시는 나타났다 사라지는 요소가 아니라 열고 닫는 선이다."""
        base = self._rule(".main-tab::after")
        self.assertIn("transform: scaleX(0)", base)
        self.assertIn("transition: transform var(--mo-2)", base)
        self.assertIn(".main-tab.active::after { transform: scaleX(1); }", self.style)



class ArticleDetailSurfacesTests(unittest.TestCase):
    """원문 요지(detail)가 수집에서 화면까지 살아서 도착하는가.

    사용자 요구(2026-08-07): "실제 기사들이 영문으로 되어있는 경우가 많아서 실제를
    들어가서 보기 어려운 경우가 많거든." 그래서 원문에 안 들어가도 되는 분량을
    만들었는데, **화면까지 배선되지 않으면 데이터에만 있고 아무도 못 본다** —
    이 저장소에서 selection_reasons 가 실제로 그랬다(생성만 되고 한 번도 노출 안 됨).
    """

    def test_pick_detail_prefers_the_representative_then_the_newest(self):
        # 요지는 제 기사 제목과 겹쳐야 통과한다(usable_detail) — 픽스처도
        # 실제 기사처럼 어휘를 공유하게 둔다.
        old = {"article_date": "2026-08-01", "title_kr": "옛 기사 팍스 원전 점검",
               "hash": "h-old",
               "detail": "옛 기사 팍스 원전 점검이 시작됐다는 요지다."}
        new = {"article_date": "2026-08-06", "title_kr": "새 기사 팍스 원전 재가동",
               "hash": "h-new",
               "detail": "새 기사 팍스 원전 재가동이 확정됐다는 요지다."}
        representative = {"title_kr": "대표 팍스 원전 기사",
                          "detail": "대표 팍스 원전 기사의 요지다."}

        detail, source, source_hash = build_data.pick_detail([old, new], representative)
        self.assertEqual(detail, "대표 팍스 원전 기사의 요지다.")
        # 대표 기사면 출처를 적지 않는다 — 그 제목이 바로 위 h2 다.
        self.assertEqual(source, "")
        self.assertEqual(source_hash, "")

        # 대표에 요지가 없으면 **가장 최신** 기사에서 가져온다. 오래된 멤버를
        # 쓰면 제목은 새 사건인데 내용은 옛 상태인 조합이 나온다.
        detail, source, source_hash = build_data.pick_detail(
            [old, new], {"title_kr": "대표 팍스 원전 기사"})
        self.assertEqual(detail, "새 기사 팍스 원전 재가동이 확정됐다는 요지다.")
        self.assertEqual(source, "새 기사 팍스 원전 재가동")
        # 제목만으로는 기사를 되찾을 수 없다 — 해시가 함께 나와야 한다.
        self.assertEqual(source_hash, "h-new")

    def test_source_identity_survives_a_shared_title(self):
        """서로 다른 기사가 같은 한국어 제목을 받는 일이 실제로 있다.

        실측(카탈로그 530건): 카드와 근거가 제목을 공유하는 이슈 7건, 그런데 해시가
        겹치는 이슈는 0건 — 정말 다른 기사다. 제목으로 출처를 되물으면 엉뚱한 기사를
        가리키고, 그 위에 세운 검사는 멀쩡한 빌드를 막는다(2026-09-15 배포가 그랬다).
        """
        same_title = "한수원-웨스팅하우스, 미국 내 원전 8기 건설 협력 잠정 합의"
        card = {"article_date": "2026-09-08", "title_kr": same_title, "hash": "h-card",
                "detail": f"{same_title} 관련 잠정 합의 내용이 공개됐다."}
        detail, source, source_hash = build_data.pick_detail(
            [card], {"title_kr": same_title})
        self.assertEqual(source, same_title)
        self.assertEqual(source_hash, "h-card",
                         "같은 제목을 쓰는 근거 기사와 구분할 길이 해시뿐이다")

    def test_missing_detail_is_not_an_error(self):
        # 2026-08-07 이전 아카이브에는 detail 이 없다. 빈 값이 정상이다.
        self.assertEqual(build_data.pick_detail([{"article_date": "2026-08-01"}], {}),
                         ("", "", ""))

    def test_article_view_carries_detail_into_the_timeline(self):
        view = build_data._article_view({
            "hash": "h1", "article_date": "2026-08-06", "title_kr": "팍스 원전 재가동",
            "detail": "팍스 원전 재가동이 확정됐다는 본문에서 뽑은 요지다.",
        })
        self.assertEqual(view["detail"],
                         "팍스 원전 재가동이 확정됐다는 본문에서 뽑은 요지다.")

    def test_a_detail_about_a_different_article_is_dropped(self):
        """2026-08-10 라이브: '한수원, 신규 대형 원전 및 SMR 부지 후보지 선정'
        이슈의 '기사 내용'이 해외건설 수주 이야기였다. 수집 판정을 고쳐도
        아카이브에 남은 기록은 안 고쳐지므로 화면으로 나가는 자리에서 막는다.
        """
        wrong = {
            "hash": "h2", "article_date": "2026-08-10",
            "title_kr": "한수원, 신규 대형 원전 및 SMR 부지 후보지 선정",
            "detail": ("국내 건설사들이 올해 해외건설 수주 500억 달러 목표 달성을 위해 "
                       "대형 프로젝트 확보에 나서고 있으며, 상반기 수주액이 크게 감소했다."),
        }
        self.assertEqual(build_data.usable_detail(wrong), "")
        self.assertEqual(build_data._article_view(wrong)["detail"], "")
        # 이슈 상세에도 실리지 않는다.
        self.assertEqual(build_data.pick_detail([wrong], wrong), ("", "", ""))

    def test_known_hallucinated_archive_title_is_corrected_at_the_source(self):
        """폴리뉴스 원문에 없던 영덕·기장 후보지 단정을 아카이브에 남기지 않는다."""
        records = [json.loads(line) for line in (ROOT.parent / "archive" / "2026-08.jsonl")
                   .read_text(encoding="utf-8").splitlines() if line.strip()]
        record = next(row for row in records if row["hash"] == "9b85b2a6e2593847")
        self.assertIn("K건설", record["title_kr"])
        self.assertIn("원전", record["summary"])
        self.assertIn("전력 인프라", record["summary"])
        for invented in ("영덕", "기장", "후보지 선정"):
            self.assertNotIn(invented, record["title_kr"] + record["summary"])
        self.assertEqual(record["importance"], "nice_to_know")

    def test_the_dialog_actually_renders_it(self):
        app = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn("dialog-detail", app)
        self.assertIn("기사 내용", app)
        self.assertIn(".dialog-detail", css)
        # 타임라인 각 기사도 자기 요지를 펼칠 수 있어야 한다.
        self.assertIn("timeline-detail", app)
        self.assertIn(".timeline-detail", css)

    def test_the_detail_body_sits_in_the_content_column(self):
        """요지 본문은 출처 곁말과 같은 오른쪽 열에 선다.

        `.dialog-detail` 은 `128px | 1fr` 2열이고 곁말(<small>)만 grid-column:2
        로 못 박혀 있었다. 그러면 자동배치 커서가 1행 끝으로 밀려 뒤따르는 <p>
        가 다음 행 **첫 칸(128px 라벨 열)** 으로 떨어진다 — 출처 한 줄이 넓게
        눕고 정작 기사 요지는 좁은 칸에서 한 줄에 대여섯 글자로 흘렀다
        (2026-09-18 사용자 보고, detail_source 가 있는 이슈에서만 재현).

        실측(1100px): 고치기 전 본문 left=292 width=128 → 고친 뒤 left=440
        width=503 으로 곁말과 같은 열.
        """
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        body = css.split(".dialog-detail > p {", 1)[1].split("}", 1)[0]
        self.assertIn("grid-column: 2", body)
        # 1열로 접히는 폭에서는 둘 다 1열로 되돌린다 — 안 그러면 암시적 2열이 생긴다.
        mobile = css.split("@media (max-width: 720px)", 1)[1]
        reset = mobile.split(".dialog-detail > p,", 1)[1].split("}", 1)[0]
        self.assertIn("grid-column: 1", reset)


class IssueDetailIsCardScopedTests(unittest.TestCase):
    """이슈 대표 설명('관련 기사 내용')은 **카드 멤버**에서만 온다.

    2026-08-22 라이브: 『제12차 전력수급기본계획, 원전 비중 확대 시험대』 상세의
    '관련 기사 내용'이 근거 기사 『산업용 전기요금 지역별 차등제, 남부권 통합안
    실효성 논란』의 본문이었다. 대표 기사에 요지가 없자 `pick_detail` 이
    `card_timeline + evidence_timeline` 전체에서 가장 최신 요지를 골랐고, 그날
    요지를 가진 유일한 최신 멤버가 그 근거 기사였다.

    근거 기사는 브리핑에 **선정되지 않은** 보도다. 화면에서도 '추가 근거 원문'
    이라는 접힌 칸에만 산다. 그 본문이 이슈 결론 자리로 올라오면 제목과 본문이
    서로 다른 사건을 말하게 된다 — 요지가 아예 없는 것보다 나쁘다.
    """

    @staticmethod
    def member(hash_, article_date, briefing_date, title, detail=""):
        return {
            "hash": hash_, "article_date": article_date, "briefing_date": briefing_date,
            "title_kr": title, "title": title, "summary": f"{title} 요약",
            "detail": detail, "topics": [], "canonical_tags": [],
            "importance": "nice_to_know", "selection_score": 1.0,
            "url": f"https://example.com/{hash_}", "domain": "example.com",
        }

    def catalog_row(self, members, evidence_members):
        rows = build_data.build_issue_catalog(
            [{"issue_id": "issue-x", "members": members,
              "evidence_members": evidence_members}],
            "2026-08-21", "2026-08-21T00:00:00+09:00",
        )
        return rows[0]

    # 요지는 제 기사 제목과 겹쳐야 통과한다(usable_detail) — 픽스처도 실제
    # 기사처럼 제목의 어휘를 본문에 담는다.
    TARIFF = ("산업용 전기요금 지역별 차등제, 남부권 통합안 실효성 논란",
              "산업용 전기요금 지역별 차등제의 남부권 통합안을 두고 실효성 논란이 인다.")
    PLAN = ("정부, 제12차 전력수급기본계획 재정비",
            "정부는 제12차 전력수급기본계획 재정비를 위한 토론회를 20일 연다.")

    def test_evidence_detail_never_becomes_the_issue_detail(self):
        """근거만 요지를 가진 이슈는 요지 블록을 통째로 비운다."""
        row = self.catalog_row(
            [self.member("c1", "2026-08-20", "2026-08-21",
                         "제12차 전력수급기본계획, 원전 비중 확대 시험대")],
            [self.member("e1", "2026-08-17", None, *self.TARIFF)],
        )
        self.assertEqual(row["detail"], "")
        self.assertEqual(row["detail_source"], "")
        # 근거 자체는 그대로 남는다 — 관련기사 목록과 검증의 재료다.
        self.assertEqual(row["evidence_article_count"], 1)
        self.assertIn("e1", [a["hash"] for a in row["related_articles"]])

    def test_evidence_is_never_the_previous_state_of_latest_change(self):
        """근거 기사는 '이전 상태 → 현재' 의 앞쪽이 되지 못한다 — 브리핑 경로와 같은 기준.

        2026-09-24 라이브: 카탈로그 화살표 256 중 149 가 브리핑에 한 번도 안 실린
        근거 기사를 직전 상태로 쓰고 있었다.
        """
        row = self.catalog_row(
            [self.member("c1", "2026-08-20", "2026-08-21",
                         "제12차 전력수급기본계획, 원전 비중 확대 시험대")],
            [self.member("e1", "2026-08-17", None, *self.TARIFF)],
        )
        self.assertEqual(row["latest_change"], "")
        # 카드 멤버가 이전에 있으면 그쪽으로는 여전히 만든다.
        row = self.catalog_row(
            [self.member("c1", "2026-08-20", "2026-08-21",
                         "제12차 전력수급기본계획, 원전 비중 확대 시험대"),
             self.member("c2", "2026-08-17", "2026-08-18", *self.PLAN)],
            [self.member("e1", "2026-08-19", None, *self.TARIFF)],
        )
        self.assertIn("→", row["latest_change"])
        self.assertNotIn("차등제", row["latest_change"])

    def test_another_card_member_is_the_fallback(self):
        """대표에 요지가 없으면 같은 이슈의 **카드** 요지로 물러난다."""
        row = self.catalog_row(
            [self.member("c1", "2026-08-20", "2026-08-21",
                         "제12차 전력수급기본계획, 원전 비중 확대 시험대"),
             self.member("c2", "2026-08-17", "2026-08-18", *self.PLAN)],
            [self.member("e1", "2026-08-19", None, *self.TARIFF)],
        )
        self.assertEqual(row["detail"], self.PLAN[1])
        self.assertEqual(row["detail_source"], self.PLAN[0])

    def test_the_representative_detail_still_wins_without_a_source_line(self):
        """대표 기사면 그 제목이 바로 위 h2 다 — 출처를 두 번 쓰지 않는다."""
        title = "제12차 전력수급기본계획, 원전 비중 확대 시험대"
        detail = "제12차 전력수급기본계획에서 원전 비중 확대가 시험대에 올랐다."
        row = self.catalog_row(
            [self.member("c1", "2026-08-20", "2026-08-21", title, detail),
             self.member("c2", "2026-08-17", "2026-08-18", *self.PLAN)],
            [self.member("e1", "2026-08-19", None, *self.TARIFF)],
        )
        self.assertEqual(row["detail"], detail)
        self.assertEqual(row["detail_source"], "")

    def test_the_call_site_stays_card_scoped(self):
        """`all_timeline` 으로 되돌아가면 같은 사고가 그대로 재발한다."""
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        self.assertIn("pick_detail(card_timeline, representative)", source)
        self.assertNotIn("pick_detail(all_timeline", source)


class CollectionTimestampTests(unittest.TestCase):
    """'마지막 수집'은 수집기가 마지막으로 돈 시각이어야 한다.

    2026-08-11 21:49 KST 에 화면이 `마지막 수집 07:05` 였다. 실제 수집은 20:35 였고
    데이터도 최신이었다 — 화면이 `last_success_at` 을 쓰고 있었는데 그 필드는
    build_data 가 **"마지막 정상 브리핑"**(하루 1회)으로 정의한 값이다. 수집은
    매시간이라 오후 내내 아침 시각이 떠 있고, 보는 사람은 14시간 밀린 줄 안다.

    `status.json` 은 `collector_stamp` 를 이미 싣고 있었는데 화면이 안 썼다.
    """

    def setUp(self):
        self.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_the_collection_line_reads_the_collector_stamp(self):
        self.assertIn("state.systemStatus?.collector_stamp", self.script)
        # 수집 문구가 브리핑 시각을 쓰면 안 된다.
        for line in self.script.splitlines():
            if "마지막 수집" in line and "//" not in line.split("마지막 수집")[0]:
                self.assertNotIn("briefedAt", line, f"수집 문구가 브리핑 시각을 쓴다: {line.strip()[:70]}")

    def test_the_briefing_lines_still_read_the_briefing_time(self):
        # 반대쪽도 어긋나면 안 된다 — 오류 문구는 '마지막 정상 브리핑'이다.
        self.assertIn("마지막 정상 브리핑", self.script)
        self.assertNotIn("마지막 정상 수집", self.script)

    def test_the_status_dialog_shows_both(self):
        """둘은 다른 값이고 다른 주기다. 하나만 보이면 나머지가 어긋나도 모른다."""
        self.assertIn("<dt>마지막 수집</dt>", self.script)
        self.assertIn("<dt>마지막 정상 브리핑</dt>", self.script)

    def test_the_build_emits_the_collector_stamp(self):
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        self.assertIn('"collector_stamp"', source)


class StaleBriefingWordingTests(unittest.TestCase):
    """브리핑이 밀린 것을 '수집 지연'이라 쓰면 멀쩡한 수집기를 의심하게 된다.

    2026-08-16: `collector_stamp` 는 1시간 전이고 `state` 도 ok 인데 배너는
    `수집 지연 · 자동 수집이 중지돼 있습니다` 였다. 실제 사태는 브리핑이 36시간
    넘게 안 나온 것이었고(BRIEFING_STALE_HOURS), build_data 는 '브리핑이 2일째
    갱신되지 않았습니다'라는 정확한 문장을 status.json 에 이미 싣고 있었다.
    watcher_running 분기만 그 message 를 버리고 문구를 하드코딩하고 있었다.

    수집이 진짜 멈춘 날은 build_data 가 state=error 로 올리고 app.js 의 앞
    분기가 받는다 — 그래서 이 분기의 문구는 브리핑을 가리켜야 맞다.
    """

    def setUp(self):
        self.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.branch = (self.script.split("!state.systemStatus.watcher_running")[1]
                       .split("} else")[0])

    def test_the_watcher_branch_uses_the_message_the_build_ships(self):
        self.assertIn("state.systemStatus.message", self.branch)

    def test_the_lead_names_the_briefing_not_the_collector(self):
        self.assertIn('lead = "업데이트 지연"', self.branch)

    def test_no_branch_blames_collection_for_a_stale_briefing(self):
        self.assertNotIn("자동 수집이 중지돼 있습니다", self.script)

    def test_a_stalled_collector_still_reaches_the_error_branch_first(self):
        """이 분기가 브리핑 전용이라는 전제의 근거 — 수집 정지는 error 로 간다."""
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        block = source.split("def system_status(")[1].split("\ndef ")[0]
        collector = block.split("COLLECTOR_STALE_HOURS")[1].split("elif")[0]
        self.assertIn('"error"', collector)
        self.assertLess(self.script.index('state.systemStatus?.state === "error"'),
                        self.script.index("!state.systemStatus.watcher_running"))


class SavedIssuesPackTests(unittest.TestCase):
    """브리핑은 이슈 하나로 끝나지 않는다.

    시나리오 D(정책 브리핑)를 실제로 해보니 계속운전 하나를 좇는데 관련 이슈가
    3건이었고, `자료 팩 복사` 는 하나씩만 나와서 세 번 복사해 손으로 붙여야 했다.
    붙이는 동안 순서·중복·출처가 흐트러진다.
    """

    STUBS = """
const state = {
  issues: [
    {issue_id: 'a', title: '첫째 이슈', last_seen: '2026-08-09'},
    {issue_id: 'b', title: '둘째 이슈', last_seen: '2026-08-11'},
    {issue_id: 'c', title: '저장 안 함', last_seen: '2026-08-10'},
  ],
  savedIds: new Set(['a', 'b']),
  meta: {latest_briefing_date: '2026-08-11'},
};
const location = {origin: 'https://nuclens-v2.pages.dev'};
const dateLabel = v => v;
const issueMaterialPack = issue => '# ' + issue.title;
const isLaneIssueId = id => id.startsWith('sf-');
const laneIssues = [{issue_id: 'sf-1', title: '안전 사건', last_seen: '2026-08-12'}];
const catalogIssueById = id => laneIssues.find(issue => issue.issue_id === id);
"""

    def _pack(self, extra: str = "") -> str:
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        fn = re.search(r"^function savedIssuesPack\(\) \{.*?^\}", script, re.S | re.M)
        self.assertTrue(fn, "savedIssuesPack 을 못 찾았다")
        live = re.search(r"^function savedLiveIssues\(\) \{.*?^\}", script, re.S | re.M)
        self.assertTrue(live, "savedLiveIssues 를 못 찾았다")
        body = (self.STUBS + live.group(0) + "\n" + fn.group(0) + extra
                + "\nprocess.stdout.write(savedIssuesPack());")
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(body)
            path = handle.name
        try:
            out = subprocess.run(["node", path], capture_output=True, text=True,
                                 encoding="utf-8")
        finally:
            os.unlink(path)
        if out.returncode != 0:
            raise AssertionError(out.stderr)
        return out.stdout

    def test_it_gathers_only_the_saved_issues_newest_first(self):
        pack = self._pack()
        self.assertTrue(pack.startswith("# 저장한 이슈 2건"))
        self.assertNotIn("저장 안 함", pack)
        self.assertLess(pack.index("둘째"), pack.index("첫째"))

    def test_it_opens_with_a_table_of_contents(self):
        # 브리핑을 쓰는 사람이 팩의 모양을 먼저 본다 — 몇 건이고 무엇인지.
        pack = self._pack()
        self.assertIn("## 목차", pack)
        self.assertIn("01. 둘째 이슈", pack)
        self.assertIn("02. 첫째 이슈", pack)

    def test_each_issue_keeps_its_own_pack_format(self):
        """조립만 한다 — 여기서 형식을 새로 지으면 단건 팩과 두 벌이 되고 갈라진다."""
        pack = self._pack()
        self.assertEqual(pack.split("\n---\n").__len__(), 2)

    def test_lane_issues_are_gathered_too(self):
        # 해외 AI·공론화·안전 기사는 state.issues 에 없다. 저장해 두고도 팩에서 빠졌다(2026-12-24).
        pack = self._pack("\nstate.savedIds.add('sf-1');")
        self.assertTrue(pack.startswith("# 저장한 이슈 3건"))
        self.assertIn("01. 안전 사건", pack)

    def test_nothing_saved_means_nothing_copied(self):
        pack = self._pack("\nstate.savedIds = new Set();")
        self.assertEqual(pack, "")

    def test_the_button_is_wired_and_hidden_when_empty(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        markup = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.assertIn("data-pack-saved", markup)
        self.assertIn('closest("[data-pack-saved]")', script)
        # 묘비만 남은 목록에서 누르면 빈 문서가 복사된다.
        self.assertIn("packButton.hidden = issues.length === 0", script)


class ExplicitCurationStatusTests(unittest.TestCase):
    """텔레그램에서 막힌 기사가 사이트·RSS 로 되살아나면 막은 의미가 없다.

    사이트 빌드는 아카이브 레코드를 제목만으로 다시 판정한다. 발송 시점에는
    있었던 근거(원문 발췌, 최종 카드 검증)가 아카이브에는 남지 않으므로 그때
    격리된 기사를 여기서 다시 격리해 낼 수 없는 경우가 있다. 그래서 이미 적힌
    상태를 먼저 존중한다.
    """

    RECORD = {
        "hash": "h1", "title": "KHNP wins Czech Dukovany contract",
        "title_kr": "한국수력원자력, 체코 두코바니 원전 건설 계약 수주",
        "summary": "한국수력원자력이 체코 두코바니 원전 건설 계약을 수주했다.",
        "url": "https://example.com/a", "domain": "example.com",
        "pub": "2026-08-14T00:00:00+00:00",
    }

    def gate(self, **extra):
        return build_data.apply_archive_integrity_gate([{**self.RECORD, **extra}])

    def test_quarantined_record_never_reaches_the_site_or_rss(self):
        visible, stats = self.gate(curation_status="quarantined")
        self.assertEqual(visible, [])
        self.assertEqual(stats["status_blocked"], 1)
        self.assertEqual(stats["status_blocked_samples"][0]["codes"],
                         ["status:quarantined"])

    def test_fallback_stays_visible_but_its_analysis_does_not(self):
        """사실은 원문이 받쳐 주지만, 검토받지 않은 해석은 받쳐 주는 것이 없다."""
        visible, stats = self.gate(
            curation_status="fallback", implication="한수원 수혜가 기대된다.",
            why_important="국내 최초 사례다.")
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["implication"], "")
        self.assertEqual(visible[0]["why_important"], "")
        self.assertEqual(visible[0]["title_kr"], self.RECORD["title_kr"])
        self.assertEqual(stats["fallback_trimmed"], 1)

    def test_reviewed_record_keeps_its_analysis(self):
        visible, stats = self.gate(curation_status="reviewed",
                                   implication="한수원 수혜가 기대된다.")
        self.assertEqual(visible[0]["implication"], "한수원 수혜가 기대된다.")
        self.assertEqual(stats["fallback_trimmed"], 0)

    def test_archived_saeul_mixed_title_is_repaired_without_losing_facts(self):
        visible, stats = self.gate(
            hash="4da5b7ab6c225c78",
            title="새울 3호기 자동정지…사업기간도 10개월 연장",
            title_kr="상업운전 앞둠 새울 3호기 시운전 중 자동정지 및 사업기간 연장",
            summary="새울 3호기가 자동정지했으며 새울 3·4호기 사업기간도 연장됐다.")
        # Integrity inspection records the repair, but identity inputs stay intact.
        self.assertIn("사업기간", visible[0]["title_kr"])
        display = build_data.apply_display_headline_repairs(visible)
        self.assertEqual(
            display[0]["title_kr"],
            "상업운전 앞둠 새울 3호기 시운전 중 자동정지")
        self.assertIn("사업기간", display[0]["summary"])
        self.assertEqual(stats["headline_repaired"], 1)
        self.assertEqual(stats["headline_repair_samples"][0]["hash"],
                         "4da5b7ab6c225c78")

    def test_legacy_record_without_a_status_is_not_hidden(self):
        """없는 상태를 추론해 숨기면 정상 기사가 대량으로 사라진다."""
        visible, stats = self.gate()
        self.assertEqual(len(visible), 1)
        self.assertEqual(stats["status_blocked"], 0)

    def test_status_check_does_not_replace_the_integrity_gate(self):
        visible, stats = self.gate(
            curation_status="reviewed",
            title="Cameco starts construction at a new Canadian uranium mine",
            title_kr="스페인 알마라즈 원전 수명 연장 결정",
            summary="스페인 정부가 알마라즈 원전의 가동 시한을 연장했다.")
        self.assertEqual(visible, [])
        self.assertEqual(stats["quarantined"], 1)

    def test_real_archive_visibility_is_unchanged_by_the_status_gate(self):
        """실데이터에서 이 게이트가 정상 기사를 추가로 숨기지 않아야 한다."""
        records = build_data.load_archive()
        visible, stats = build_data.apply_archive_integrity_gate(records)
        self.assertEqual(len(visible), len(records) - stats["quarantined"]
                         - stats["status_blocked"])
        self.assertLessEqual(stats["status_blocked"] + stats["quarantined"],
                             max(5, len(records) // 100))


class SourceBackfillTests(unittest.TestCase):
    """자료 팩(정책 브리핑의 산출물)이 인용하는 줄이 인용답지 않았다.

        - 8월 4일 · 원안위, 계속운전 원전의 … (v.daum.net)
          https://news.google.com/rss/articles/CBMiT0FVX3lxTE5hekxXbS1ZNC1o…

    포털 호스트명이 매체명 자리에 있고 링크는 리다이렉트다. `site_name`·
    `resolved_url` 은 2026-08-11 수집분부터 붙으므로 그 전 기록은 영영 빈다 —
    실측 표시 기사 1,136건 중 777건이 해당하고 **그중 645건이 최근 7일분**이라
    "오래된 것만"이 아니었다.
    """

    def setUp(self):
        build_data._SOURCE_BACKFILL = None
        self.addCleanup(setattr, build_data, "_SOURCE_BACKFILL", None)

    def test_a_backfilled_name_replaces_a_hostname(self):
        build_data._SOURCE_BACKFILL = {"h1": {"site_name": "노컷뉴스"}}
        row = build_data._normalize_archive_record({
            "hash": "h1", "publisher": "v.daum.net", "domain": "daum.net",
            "url": "https://news.google.com/rss/articles/X", "title": "제목"})
        self.assertEqual(row["publisher"], "노컷뉴스")

    def test_a_backfilled_url_becomes_the_citable_address(self):
        build_data._SOURCE_BACKFILL = {
            "h1": {"resolved_url": "https://www.yna.co.kr/view/AKR1"}}
        row = build_data._normalize_archive_record({
            "hash": "h1", "publisher": "연합뉴스", "domain": "yna.co.kr",
            "url": "https://news.google.com/rss/articles/X", "title": "제목"})
        self.assertEqual(build_data.source_url(row),
                         "https://www.yna.co.kr/view/AKR1")
        # dedup 키는 그대로다 — 바꾸면 같은 기사가 새 기사로 다시 들어온다.
        self.assertIn("news.google.com", row["url"])

    def test_the_record_wins_over_the_backfill(self):
        # 백필은 빈자리만 메운다. 나중에 수집된 값이 있으면 그쪽이 최신이다.
        build_data._SOURCE_BACKFILL = {"h1": {"site_name": "옛이름"}}
        row = build_data._normalize_archive_record({
            "hash": "h1", "site_name": "새이름", "publisher": "edaily.co.kr",
            "domain": "edaily.co.kr", "url": "https://a/b", "title": "제목"})
        self.assertEqual(row["publisher"], "새이름")

    def test_a_real_publisher_name_is_never_overwritten(self):
        build_data._SOURCE_BACKFILL = {"h1": {"site_name": "노컷뉴스"}}
        row = build_data._normalize_archive_record({
            "hash": "h1", "publisher": "전기신문", "domain": "electimes.com",
            "url": "https://a/b", "title": "제목"})
        self.assertEqual(row["publisher"], "전기신문")

    def test_a_missing_file_is_not_an_error(self):
        self.assertIsInstance(build_data.source_backfill(), dict)


class SearchMatchingTests(unittest.TestCase):
    """검색에서 0건은 "그런 이슈가 없다"로 읽힌다 — 리서치 도구에서 가장 나쁜 실패다.

    2026-08-11 실측: `계속운전` 11건인데 `원안위 계속운전` **0건**이었다. 제목이
    `원안위, 계속운전 원전의…` 라 쉼표 하나에 막힌 것이다. 이어 붙인 텍스트 한
    덩어리에 대한 substring 이라 낱말 사이에 무엇이든 끼면 통째로 빗나갔다.
    """

    @staticmethod
    def _run(expr: str) -> str:
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        picked = []
        for name in ("searchNormalize", "queryTokens", "matchesQuery"):
            block = re.search(rf"^function {name}\(.*?^}}", script, re.S | re.M)
            assert block, f"{name} 를 못 찾았다"
            picked.append(block.group(0))
        source = "\n".join(picked) + f"\nprocess.stdout.write(String({expr}));"
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(source)
            path = handle.name
        try:
            out = subprocess.run(["node", path], capture_output=True, text=True,
                                 encoding="utf-8")
        finally:
            os.unlink(path)
        if out.returncode != 0:
            raise AssertionError(out.stderr)
        return out.stdout.strip()

    TITLE = "원안위, 계속운전 원전의 신규 원전 수준 안전성 확인 발표"

    def test_two_words_separated_by_punctuation_still_match(self):
        self.assertEqual(
            self._run(f"matchesQuery({self.TITLE!r}, '원안위 계속운전')"), "true")

    def test_a_single_word_behaves_as_before(self):
        self.assertEqual(self._run(f"matchesQuery({self.TITLE!r}, '계속운전')"), "true")

    def test_it_is_still_an_AND_not_an_OR(self):
        # 낱말 하나만 맞는 이슈까지 끌어오면 검색이 잡음이 된다.
        self.assertEqual(
            self._run(f"matchesQuery({self.TITLE!r}, '고리 계속운전')"), "false")

    def test_unit_punctuation_does_not_block_the_match(self):
        self.assertEqual(
            self._run("matchesQuery('고리 3·4호기 계속운전 허가', '고리 34호기')"), "true")

    def test_an_empty_query_matches_everything(self):
        self.assertEqual(self._run(f"matchesQuery({self.TITLE!r}, '')"), "true")

    def test_the_results_page_no_longer_uses_a_single_substring(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        # 두 자리(카드 하이라이트 판정·이슈 필터)가 모두 헬퍼를 거쳐야 한 곳만
        # 고쳐도 결과 페이지와 안내 문구가 갈라지지 않는다.
        self.assertNotIn(".includes(state.archiveQuery)", script)
        self.assertGreaterEqual(script.count("matchesQuery("), 3)


class CountryRepairTests(unittest.TestCase):
    """큐레이션이 나라를 틀리게 붙이는 일은 드물지만 한 건이 세 군데를 망가뜨린다.

    2026-08-11 실사고: IAEA 주최 국제 논의 기사(dt.co.kr)에 `KR` 이 붙었다. 요약에
    한국 행위자가 없는데도. 그 태그 하나가 ①지역을 국내로 바꾸고 ②국가 지도의
    한국 칸을 부풀리고 ③같은 사건을 다룬 미국 기사와 한 이슈로 묶일 때 국경
    충돌로 잡혀 **배포 게이트를 막았다.**

    드문 오판은 규칙을 풀어서 고치지 않는다 — 판정을 고친다.
    """

    def test_a_repair_wins_over_the_curated_tags(self):
        build_data._COUNTRY_REPAIRS = {"h1": ["GLOBAL"]}
        try:
            countries, source = build_data.infer_countries(
                {"hash": "h1", "countries": ["KR"], "title_kr": "IAEA 국제 논의"})
            self.assertEqual(countries, ["GLOBAL"])
            self.assertEqual(source, "manual-repair")
        finally:
            build_data._COUNTRY_REPAIRS = None

    def test_a_repair_also_wins_over_a_stale_scope(self):
        """`scope` 는 큐레이션이 명시할 때만 채워지는 신뢰 낮은 필드인데(실측 157건
        중 148건 None) infer_region 맨 앞에 있어서, 고쳐 놓은 나라가 옛 scope 하나에
        다시 덮이고 있었다.
        """
        record = {"hash": "h1", "scope": "kr"}
        self.assertEqual(build_data.region_of(record, ["GLOBAL"]), "국내")
        self.assertEqual(
            build_data.region_of(record, ["GLOBAL"], "manual-repair"), "해외")

    def test_records_without_a_repair_are_untouched(self):
        build_data._COUNTRY_REPAIRS = {"other": ["GLOBAL"]}
        try:
            countries, source = build_data.infer_countries(
                {"hash": "h1", "countries": ["KR"], "title_kr": "한수원 영덕 부지"})
            self.assertEqual(countries, ["KR"])
            self.assertNotEqual(source, "manual-repair")
        finally:
            build_data._COUNTRY_REPAIRS = None

    def test_the_repair_file_parses_and_the_live_entry_is_applied(self):
        repairs = build_data.country_repairs()
        self.assertIn("b55e201374267ece", repairs)
        article = next((row for row in self.__class__._news()
                        if row["hash"] == "b55e201374267ece"), None)
        if article is None:
            self.skipTest("생성 데이터 없음")
        self.assertEqual(article["countries"], ["GLOBAL"])
        self.assertEqual(article["region"], "해외")

    @staticmethod
    def _news():
        data_dir = ROOT / "public" / "data"
        if not (data_dir / "news-manifest.json").exists() and not (data_dir / "news.json").exists():
            return []
        return build_data.load_news_payload(data_dir)


class WeeklyThemeLabelTests(unittest.TestCase):
    """한수원 임직원용 서비스가 투자 시그널을 주는 모양새는 기획 단계부터 걸려 있던
    우려다. 담는 내용(theme_moves)은 그대로 두고 프레이밍만 중화한다
    (2026-08-11 사용자 결정). 실제로 뜨는 이름은 SMR·계속운전·전력수요처럼
    주제어이지 종목이 아니다.
    """

    def test_the_web_label_is_neutral(self):
        script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('"주제별 강약"', script)
        code = "\n".join(re.sub(r"//.*$", "", line) for line in script.splitlines())
        self.assertNotIn("투자 테마", code)


class CountryLabelTests(unittest.TestCase):
    """나라를 말하는 표가 셋이고, 어긋나면 내부 코드가 그대로 화면이 된다.

    2026-08-11 라이브: 지도 타일 툴팁이 `MX 0건`·`AT 0건` 이었다. 나머지 37개는
    `브라질 0건` 처럼 한국어인데 둘만 코드였다 — COUNTRY_GRID·COUNTRY_REGION 에는
    넣고 COUNTRY_LABELS 에 안 넣어서다. 화면 코드가 `COUNTRY_LABELS[c] || c` 로
    물러나므로 **조용히** 코드가 나간다. 나라를 하나 더할 때마다 재발할 자리라
    값이 아니라 계약을 잠근다.
    """

    @staticmethod
    def _keys(script: str, name: str) -> set:
        block = re.search(name + r"\s*=\s*\{(.*?)\n\};", script, re.S)
        assert block, f"{name} 를 못 찾았다"
        return set(re.findall(r"([A-Z_]{2,})\s*:", block.group(1)))

    def setUp(self):
        self.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def test_every_mapped_country_has_a_korean_name(self):
        labels = self._keys(self.script, "COUNTRY_LABELS")
        for name in ("COUNTRY_GRID", "COUNTRY_REGION"):
            missing = self._keys(self.script, name) - labels
            self.assertEqual(missing, set(),
                             f"{name} 에만 있고 이름이 없는 코드: {sorted(missing)}")

    def test_the_grid_and_the_continent_buckets_cover_the_same_countries(self):
        grid = self._keys(self.script, "COUNTRY_GRID")
        region = self._keys(self.script, "COUNTRY_REGION")
        self.assertEqual(grid, region,
                         "지도에 서는 나라와 대륙 합계에 세는 나라가 다르면 "
                         "타일 합과 막대 합이 어긋난다")

    def test_the_label_only_entries_are_the_documented_non_geographic_ones(self):
        # EU·유럽·글로벌·미분류는 좌표가 없어 격자에 없다 — 주석이 그렇게 적어 뒀다.
        extra = self._keys(self.script, "COUNTRY_LABELS") - self._keys(self.script, "COUNTRY_GRID")
        self.assertEqual(extra, {"EU", "EUROPE", "GLOBAL", "UNSPECIFIED"})


class PublicationTitleTests(unittest.TestCase):
    """발간물 목록은 "이 문서를 열어 볼 값어치가 있나"를 고르는 자리다.

    라이브 실측(2026-08-10) 20건 중 17건의 제목이 기관명으로 시작했고, 바로 위
    줄에 같은 기관 바이라인이 또 있었다. 모든 행이 같은 10~22자로 시작하니
    정작 다른 부분이 오른쪽으로 밀린다.
    """

    def test_the_org_byline_is_not_repeated_at_the_head_of_the_title(self):
        self.assertEqual(
            build_data.strip_org_prefix(
                "국제원자력기구(IAEA) 원자력 시설의 기후 관련 외부 사건에서 얻은 교훈",
                "IAEA", "국제원자력기구(IAEA)"),
            "원자력 시설의 기후 관련 외부 사건에서 얻은 교훈")

    def test_a_different_spelling_of_the_same_org_is_still_caught(self):
        """제목은 '경제협력개발기구 원자력기구(OECD-NEA)', 바이라인은
        'OECD 원자력기구(NEA)' 였다 — 두 기관처럼 읽힌다. 한국어 표기는 번역마다
        흔들리므로 판정은 괄호 안 약자로 한다.
        """
        self.assertEqual(
            build_data.strip_org_prefix(
                "경제협력개발기구 원자력기구(OECD-NEA) 소형모듈원전(SMR) 가속화",
                "OECD-NEA", "OECD 원자력기구(NEA)"),
            "소형모듈원전(SMR) 가속화")

    def test_it_does_not_eat_a_title_that_merely_opens_with_a_parenthesis(self):
        # 기관 약자가 아닌 괄호는 제목의 일부다.
        self.assertEqual(
            build_data.strip_org_prefix("소형모듈원자로(SMR) 배치 가속화",
                                        "IAEA", "국제원자력기구(IAEA)"),
            "소형모듈원자로(SMR) 배치 가속화")

    def test_a_title_that_is_only_the_org_name_survives(self):
        # 자르고 나면 아무것도 안 남는 경우 — 빈 제목보다 중복이 낫다.
        self.assertEqual(
            build_data.strip_org_prefix("국제원자력기구(IAEA)",
                                        "IAEA", "국제원자력기구(IAEA)"),
            "국제원자력기구(IAEA)")

    def test_the_prompt_keeps_the_org_out_of_the_title_slot(self):
        """근본 원인은 입력 형식이었다 — `(OECD-NEA) Accelerating SMRs` 처럼
        괄호가 제목 바로 앞에 붙어 모델이 그것까지 제목으로 읽었다.
        """
        source = (ROOT.parent / "pubs_translate.py").read_text(encoding="utf-8")
        self.assertIn("발행기관=", source)
        self.assertIn("발행기관을 제목 앞에 붙이지 않는다", source)


class WebFontWeightTests(unittest.TestCase):
    """폰트 한 벌이 첫 로드 전송량의 77% 였다(2026-08-10 실측 2,057,688 바이트).

    woff2 는 이미 압축돼 있어 엣지 gzip/br 이 더 줄여 주지 않는다 — 파일을 줄이는
    수밖에 없다. 지면이 24일 동안 쓴 서로 다른 한글 음절은 896자이고 전부
    KS X 1001 안에 있어서, 2,350자만 남겨도 2.6배 여유다.
    """

    FONT_DIR = ROOT / "public" / "fonts" / "pretendard" / "v1.3.9"
    SUBSET = FONT_DIR / "PretendardVariable.subset.woff2"

    def test_the_stylesheet_loads_the_subset_not_the_full_font(self):
        css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
        self.assertIn("PretendardVariable.subset.woff2", css)
        # 원본은 재생성용으로만 저장소에 남는다. @font-face 가 그걸 가리키면
        # 감축이 조용히 되돌아간다.
        self.assertNotIn('url("fonts/pretendard/v1.3.9/PretendardVariable.woff2")', css)

    def test_the_preload_points_at_the_same_file_as_font_face(self):
        """실사고(2026-08-10): @font-face 만 바꾸고 index.html 의 preload 를 두니
        브라우저가 **원본 2MB 를 그대로 받고** 쓰지도 않았다(콘솔 경고로 발각).
        preload 와 @font-face 가 어긋나면 감축이 통째로 무효다.
        """
        head = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.assertIn("PretendardVariable.subset.woff2", head)
        self.assertNotIn('href="/fonts/pretendard/v1.3.9/PretendardVariable.woff2"', head)

    def test_the_subset_is_committed_and_stays_small(self):
        self.assertTrue(self.SUBSET.exists(),
                        "web/tools/subset_font.py 로 생성해 커밋할 것")
        size = self.SUBSET.stat().st_size
        # 여유를 크게 둔 상한 — 원본(2.0MB)으로 되돌아가는 것만 잡으면 된다.
        self.assertLess(size, 1_100_000, f"부분집합이 {size:,} 바이트로 불었다")

    def test_the_subset_still_covers_ks_x_1001(self):
        try:
            from fontTools.ttLib import TTFont
        except ImportError:                      # CI 는 fontTools 를 안 넣는다
            self.skipTest("fontTools 없음 — 계약 검사만 수행")
        sys.path.insert(0, str(ROOT / "tools"))
        import subset_font

        cmap = set(TTFont(self.SUBSET).getBestCmap())
        missing = subset_font.ksx1001_syllables() - cmap
        self.assertEqual(missing, set(), "KS X 1001 음절이 빠졌다")
        # 지면 크롬(한글 라벨)도 전부 있어야 한다.
        chrome = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        chrome += (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        lost = {c for c in chrome if 0xAC00 <= ord(c) <= 0xD7A3 and ord(c) not in cmap}
        self.assertEqual(lost, set(), f"화면 문구가 빠졌다: {sorted(lost)[:20]}")
        # 운영 콘솔도 같은 폰트를 쓴다 — 한글이 빠지면 진단 화면만 두부가 된다.
        console = (ROOT / "public" / "admin" / "index.html").read_text(encoding="utf-8")
        console += (ROOT / "public" / "admin" / "admin.js").read_text(encoding="utf-8")
        lost_console = {c for c in console if 0xAC00 <= ord(c) <= 0xD7A3 and ord(c) not in cmap}
        self.assertEqual(lost_console, set(), f"콘솔 문구가 빠졌다: {sorted(lost_console)[:20]}")


def _template_interpolations(script: str) -> list[tuple[str, str]]:
    """자바스크립트에서 `${...}` 를 (표현식, 그것이 든 템플릿 리터럴 전체) 로 낸다.

    작은 상태 기계가 필요한 이유: 백틱은 주석·따옴표 문자열 안에도 나타난다.
    단순히 세면 `"\\`"` 하나가 이후 파일 전체의 판정을 뒤집고, 그러면 XSS 검사가
    조용히 아무것도 안 보게 된다 — 초록불인 채로.

    정규식 리터럴도 반드시 건너뛴다. `esc()` 안의 `/[&<>"']/g` 에 든 따옴표를
    문자열 시작으로 읽으면 그 뒤 수백 줄이 통째로 '문자열 안'이 되어 검사 대상이
    24개로 줄어든다 — 실제로 그렇게 됐고, 아래 sanity 검사가 그걸 잡았다.

    프레임 하나가 템플릿 리터럴 하나 또는 그 안의 `${}` 표현식 하나다. 중첩
    템플릿(`` `<a>${x ? `<b>${y}</b>` : ""}</a>` ``)도 이 규칙으로 그대로 풀린다.
    """
    out: list[tuple[str, str]] = []
    frames: list[list] = []      # ["tpl", 시작] | ["expr", 중괄호깊이, 시작, 템플릿시작]
    quote = ""                   # ' 또는 " 안
    comment = ""                 # // 또는 /*
    previous = ""                # 직전 유의미 문자 — / 가 정규식인지 나눗셈인지 가른다
    index, size = 0, len(script)

    def in_template() -> bool:
        return bool(frames) and frames[-1][0] == "tpl"

    while index < size:
        char = script[index]
        pair = script[index:index + 2]
        if comment:
            if comment == "//" and char == "\n":
                comment = ""
            elif comment == "/*" and pair == "*/":
                comment, index = "", index + 1
            index += 1
            continue
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        # 템플릿 리터럴 **본문**에서는 따옴표도 주석도 정규식도 그냥 글자다.
        if not in_template():
            if pair in ("//", "/*"):
                comment, index = pair, index + 2
                continue
            if char in "'\"":
                quote, index = char, index + 1
                continue
            # 값이 올 자리의 `/` 는 정규식이다. 값 뒤(식별자·닫는 괄호·숫자)에
            # 오는 `/` 는 나눗셈이라 건너뛰면 안 된다.
            if char == "/" and (previous == "" or previous in "(,=:[!&|?{};+*%<>~^"):
                index += 1
                in_class = False
                while index < size:
                    current = script[index]
                    if current == "\\":
                        index += 2
                        continue
                    if current == "[":
                        in_class = True
                    elif current == "]":
                        in_class = False
                    elif current == "/" and not in_class:
                        break
                    index += 1
                index += 1
                previous = "/"
                continue
        if char == "\\":
            index += 2
            continue
        if not char.isspace():
            previous = char
        if char == "`":
            # 열림·닫힘 둘 다 여기로 온다. 본문은 아래에서 시작 위치로 되찾는다.
            if in_template():
                frames.pop()
            else:
                frames.append(["tpl", index])
            index += 1
            continue
        if pair == "${" and in_template():
            frames.append(["expr", 0, index + 2, frames[-1][1]])
            index += 2
            continue
        if frames and frames[-1][0] == "expr":
            if char == "{":
                frames[-1][1] += 1
            elif char == "}":
                if frames[-1][1] == 0:
                    _, _, start, tpl_start = frames.pop()
                    out.append((script[start:index], tpl_start))
                else:
                    frames[-1][1] -= 1
        index += 1

    # 템플릿 본문은 끝나야 알 수 있으므로 시작 위치만 들고 있다가 여기서 채운다.
    bodies: dict[int, str] = {}
    for _, tpl_start in out:
        if tpl_start not in bodies:
            bodies[tpl_start] = _template_body(script, tpl_start)
    return [(expr, bodies[tpl_start]) for expr, tpl_start in out]


def _template_body(script: str, start: int) -> str:
    """`start` 의 백틱에서 시작하는 템플릿 리터럴의 본문을 되돌려 준다."""
    depth, index = 0, start + 1
    while index < len(script):
        char = script[index]
        if char == "\\":
            index += 2
            continue
        if script[index:index + 2] == "${":
            depth += 1
            index += 2
            continue
        if char == "}" and depth:
            depth -= 1
        elif char == "`" and not depth:
            return script[start:index + 1]
        index += 1
    return script[start:]


class AdminConsoleTests(unittest.TestCase):
    """운영 콘솔(/admin) — 오병합을 사람이 되짚는 자리.

    이 서비스에서 더 위험한 실패는 누락이 아니라 오병합이다. 놓친 기사는 다음
    회차에 다시 들어오지만, 서로 다른 사건이 한 카드로 붙으면 그 카드가 근거
    목록과 검증 배지까지 달고 사실처럼 굳는다. 그 판단을 볼 화면이 없으면
    아무도 못 잡는다.
    """

    ADMIN = ROOT / "public" / "admin"

    @classmethod
    def setUpClass(cls):
        cls.html = (cls.ADMIN / "index.html").read_text(encoding="utf-8")
        cls.script = (cls.ADMIN / "admin.js").read_text(encoding="utf-8")
        cls.style = (cls.ADMIN / "admin.css").read_text(encoding="utf-8")
        now = datetime.now(timezone(timedelta(hours=9)))
        news = build_data.load_news_payload(DATA_DIR)
        issues = json.loads((DATA_DIR / "issues.json").read_text(encoding="utf-8"))
        audit = json.loads((DATA_DIR / "issue_audit.json").read_text(encoding="utf-8"))
        cls.merges = build_data.build_admin_merges(news, issues, audit, now)
        cls.config = build_data.build_admin_config(now)

    def test_merge_rules_cover_every_method_the_matcher_can_emit(self):
        """규칙표에 없는 method 가 나오면 화면이 영문 식별자를 그대로 뱉는다.

        `none` 은 규칙이 아니라 '아무 규칙도 안 걸렸다'는 뜻이라 제외한다 —
        그 쌍은 애초에 병합되지 않는다.
        """
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        emitted = set(re.findall(r'method = True, "(\w+)"', source))
        emitted |= set(re.findall(r'"method": "(\w+)"', source))
        emitted |= {"blocked"}
        emitted.discard("none")
        known = {rule["id"] for rule in build_data.MERGE_RULES}
        self.assertEqual(emitted - known, set(), "규칙표에 빠진 method")

    def test_merge_rule_thresholds_are_the_ones_the_matcher_uses(self):
        """화면이 옛 숫자를 말하면 진단이 아니라 오해가 된다 — 상수 하나를 공유한다."""
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        # 문턱이 매칭부에 리터럴로 되돌아오면 규칙표와 갈라진다.
        matcher = source[source.index("    if not blocked_by:"):source.index("    elif blocked_by:")]
        self.assertNotRegex(matcher, r">= 0\.\d+", "매칭부에 숫자가 다시 박혔다")
        detail = next(r["detail"] for r in build_data.MERGE_RULES if r["id"] == "title")
        self.assertIn(str(build_data.TITLE_MATCH_RATIO), detail)
        embedding = next(r["detail"] for r in build_data.MERGE_RULES if r["id"] == "embedding")
        self.assertIn(str(build_data.ISSUE_EMBEDDING_THRESHOLD), embedding)

    def test_story_merges_carry_the_reason_and_the_folded_titles(self):
        """점수만 있으면 '왜'를 못 읽고, 결국 아무도 검토하지 않는다.

        접힌 형제 제목이 진짜 증거다 — 제목들이 서로 다른 사건으로 읽히면
        그게 오병합이고, 사람은 그걸 한눈에 안다. 지표는 못 한다.
        """
        story = self.merges["story"]
        for key in ("contract_version", "totals", "by_date", "merges"):
            self.assertIn(key, story)
        for key in ("merge", "duplicate", "collected", "single", "folded_articles",
                    "collect_folded_articles", "stage_vetoes", "display_promotions"):
            self.assertIn(key, story["totals"])
        for row in story["merges"]:
            # `collected` 는 수집 단계에서 접힌 story 다. 예전에는 이 계층이 아예
            # 없었다 — 그때 접힌 기사는 story 가 만들어지기 전에 삭제됐으므로.
            self.assertIn(row["relation"], ("merge", "duplicate", "collected"))
            self.assertGreaterEqual(row["article_count"], 1)
            for key in ("reason", "fingerprint", "related_titles", "sources", "title",
                        "raw_sources", "raw_source_count", "display_candidates"):
                self.assertIn(key, row)
        # 날짜 집계가 빈 문자열 한 칸으로 뭉치면 안 된다(발송 전 수집분 폴백).
        self.assertNotIn("", [row["date"] for row in story["by_date"]])
        self.assertIn("판단 근거", self.script)

    def test_issue_clusters_are_sorted_weakest_link_first(self):
        """관리자는 위에서부터 훑는다 — 그러면 위가 가장 의심스러워야 한다."""
        clusters = self.merges["issue"]["clusters"]
        scores = [c["weakest_score"] for c in clusters if c["weakest_score"] is not None]
        self.assertEqual(scores, sorted(scores), "약한 연결이 먼저 와야 한다")
        for cluster in clusters:
            self.assertGreaterEqual(cluster["member_count"], 2, cluster["issue_id"])
            for match in cluster["matches"]:
                self.assertIn("method", match)
                self.assertIn("blocked_by", match)
        self.assertIn("rules", self.merges["issue"])
        self.assertIn("borderline", self.merges["issue"])

    # ── 진단 회차 ─────────────────────────────────────────────────────────
    #
    # 콘솔은 이제 "전부"가 아니라 회차 하나를 연다. 그 화면에서 지켜야 하는 것은
    # 둘이다 — **숫자가 거짓말하지 않을 것**(실린 수가 아니라 전수를 적을 것),
    # 그리고 **회차가 이슈를 자르지 않을 것**(회차는 진입 필터일 뿐이다).

    @staticmethod
    def _in_band(fraction):
        """LLM 검수 밴드 안의 값 하나(0=바닥, 1=천장).

        숫자를 박지 않는 이유: 밴드가 움직이면 이 픽스처만 조용히 밴드 밖으로
        나가고, 그러면 테스트가 통과하면서 아무것도 안 지킨다.
        """
        low, high = issue_review.REVIEW_BAND_LOW, issue_review.REVIEW_BAND_HIGH
        return low + (high - low) * fraction

    @staticmethod
    def _candidate(day, similarity, role="card", index=0):
        """경계선 후보 한 줄. 회차 귀속만 보는 자리라 나머지는 최소로 채운다.

        점수는 **원격 임베딩 유사도**로 넣는다 — 콘솔은 그 값으로 이 쌍이 병합
        문턱 근처인지를 가른다(`_near_merge_threshold`).
        """
        return {
            "candidate_id": f"{day}-{role}-{index}",
            "left_hash": f"L{day}{role}{index}", "right_hash": f"R{day}{role}{index}",
            "left_title": "왼쪽 기사", "right_title": "오른쪽 기사",
            "left_date": day, "right_date": day,
            "candidate_score": similarity, "candidate_method": "embedding",
            "review_state": "", "member_role": role,
            "diagnostics": {"embedding_similarity": similarity, "blocked_by": []},
        }

    def test_every_shipped_judgment_stands_on_a_round_the_screen_can_open(self):
        """열 수 없는 회차에 실린 판단은 어느 화면에도 안 선다 — 조용한 누락이다."""
        rounds = self.merges["rounds"]
        dates = {row["date"] for row in rounds["dates"]}
        # 오늘 자리는 아무 일이 없어도 남는다 — 없으면 화면이 어제를 오늘처럼 연다.
        self.assertIn(rounds["build_round"], dates)
        self.assertIn(rounds["latest"], dates)
        order = [row["date"] for row in rounds["dates"]]
        self.assertEqual(order, sorted(order, reverse=True), "화면의 이전·다음이 최신순에 기댄다")
        shipped = (
            [("story", row) for row in self.merges["story"]["merges"]]
            + [("stage_veto", row) for row in self.merges["story"]["stage_vetoes"]]
            + [("promotion", row) for row in self.merges["story"]["display_promotions"]]
            + [("issue", row) for row in self.merges["issue"]["clusters"]]
            + [("borderline", row) for row in self.merges["issue"]["borderline"]]
        )
        for layer, row in shipped:
            self.assertTrue(row.get("diagnosis_rounds"), f"{layer}: 회차 없는 항목")
            for day in row["diagnosis_rounds"]:
                self.assertIn(day, dates, f"{layer}: 색인에 없는 회차 {day}")
            # 회차를 고르려고 붙인 정렬 키가 배포본까지 따라 나가면 안 된다.
            self.assertEqual([key for key in row if key.startswith("_")], [], layer)
        # 기본으로 여는 회차에는 볼 것이 있어야 한다. 빌드가 그날 브리핑보다 먼저
        # 돌면 빌드 회차에는 미발송 근거만 있다 — 그때 빈 화면을 열면 안 된다.
        if any(row["story"] or row["stage"] or row["issue"] for row in rounds["dates"]):
            latest = next(row for row in rounds["dates"] if row["date"] == rounds["latest"])
            self.assertTrue(latest["story"] or latest["stage"] or latest["issue"],
                            f"기본 회차가 비었다: {latest}")

    def test_the_round_index_counts_what_happened_not_what_was_shipped(self):
        """상한이 화면에서 사라지면 운영자는 못 본 것을 못 본 줄도 모른다."""
        rounds = self.merges["rounds"]
        per_round = rounds["borderline_per_round"]
        shipped: Counter = Counter()
        paths: Counter = Counter()
        for row in self.merges["issue"]["borderline"]:
            shipped[row["diagnosis_rounds"][0]] += 1
            paths[(row["diagnosis_rounds"][0], row["member_role"])] += 1
        # 경로(발송 기사·미발송 근거)마다 창이 따로다 — 한 줄로 세우면 근거가
        # 창을 통째로 가져간다. 그래도 창은 경로마다 상한을 넘지 않는다.
        for key, count in paths.items():
            self.assertLessEqual(count, per_round, key)
        budget_left = build_data.CONSOLE_BORDERLINE_TOTAL
        for row in rounds["dates"]:
            self.assertEqual(shipped.get(row["date"], 0), row["borderline_shown"], row["date"])
            self.assertLessEqual(row["borderline_shown"], row["borderline"], row["date"])
            # 경계선은 채점된 쌍의 부분집합이다. 뒤집히면 둘 중 하나가 다른 모수를
            # 세고 있다는 뜻이고, 화면은 그걸 구분하지 못한다.
            self.assertLessEqual(row["borderline"], row["scored"], row["date"])
            # 상한에 안 걸렸으면 하나도 자르지 않는다 — 자르면 '전부 표시'가 거짓이다.
            #
            # **다만 상한이 둘이다.** 회차당 `CONSOLE_BORDERLINE_PER_ROUND` 말고
            # 전체 `CONSOLE_BORDERLINE_TOTAL` 이 따로 있고, 최신 회차부터 채우므로
            # 예산이 바닥나면 옛 회차는 회차 상한에 한참 못 미쳐도 0건이 된다.
            # 경계에 걸친 회차는 남은 예산만큼만 실린다 — 그래서 조건이
            # "예산이 남았나"가 아니라 "이 회차를 다 담을 만큼 남았나"다.
            # 이 검사는 그 두 번째 상한을 빠뜨리고 있었다 — 9/1 자 낡은 payload
            # 에서는 회차 수가 적어 예산이 남았고 그래서 통과했다. 새로 구운
            # payload 에서 18개 회차가 걸린다. 코드가 아니라 검사가 모자랐다.
            if row["borderline"] <= per_round and budget_left >= row["borderline"]:
                self.assertEqual(row["borderline_shown"], row["borderline"], row["date"])
            budget_left -= row["borderline_shown"]
        # story 는 자르지 않는다. 두 집계가 갈라지면 요약과 목록이 다른 말을 한다.
        by_date = {row["date"]: row["count"] for row in self.merges["story"]["by_date"]}
        for row in rounds["dates"]:
            self.assertEqual(row["story"], by_date.get(row["date"], 0), row["date"])
        # totals 는 회차와 무관한 전수다 — 실린 목록보다 작아질 수 없다.
        totals = self.merges["story"]["totals"]
        self.assertGreaterEqual(totals["stage_vetoes"], len(self.merges["story"]["stage_vetoes"]))
        self.assertGreaterEqual(totals["display_promotions"],
                                len(self.merges["story"]["display_promotions"]))

    def test_a_round_filters_the_screen_but_never_cuts_an_issue(self):
        """며칠에 걸친 이슈를 날짜 조각으로 쪼개면 그 이슈가 무엇인지 못 읽는다.

        회차는 "어느 카드를 화면에 세울까"에만 쓴다. 카드를 열면 전체 멤버와
        전체 연결 근거가 예전 그대로 있어야 한다.
        """
        audit = json.loads((DATA_DIR / "issue_audit.json").read_text(encoding="utf-8"))
        source = {row["issue_id"]: row for row in (audit.get("clusters") or [])}
        for cluster in self.merges["issue"]["clusters"]:
            origin = source[cluster["issue_id"]]
            self.assertEqual(len(cluster["members"]), len(origin.get("members") or []),
                             cluster["issue_id"])
            self.assertEqual(cluster["member_count"], len(origin.get("members") or []))
            self.assertEqual(len(cluster["matches"]), len(origin.get("matches") or []))
            # 회차는 합류한 기사의 발송일에서 온다. 하나도 못 찾으면 마지막
            # 등장일로 물러난다 — 조용히 사라지느니 한 회차에 서는 편이 낫다.
            known = {str(member.get("briefing_date") or "")
                     for member in (origin.get("members") or [])}
            known.add(origin.get("last_seen", ""))
            self.assertLessEqual(set(cluster["diagnosis_rounds"]), known, cluster["issue_id"])

    def test_only_pairs_near_the_merge_threshold_reach_the_screen(self):
        """'문턱 바로 아래'라고 적어 놓고 0.75 짜리까지 세면 숫자가 뜻을 잃는다.

        `review_candidates` 는 병합 문턱(0.92)이 아니라 **기록 문턱**(0.70) 위를
        전부 담는다. 2026-08-22 라이브 실측: 채점 34,263쌍 중 밴드 안은 922쌍
        (2.7%). 화면이 전부를 세는 바람에 8월 22일 회차가 **29,305건**으로 보였고,
        운영자가 그 숫자를 보고 물었다 — 그게 이 테스트가 생긴 이유다.
        """
        now = datetime(2026, 8, 22, 7, 0, tzinfo=timezone(timedelta(hours=9)))
        near = [self._candidate("2026-08-20", self._in_band(0.5), index=i) for i in range(3)]
        far = [self._candidate("2026-08-20", issue_review.REVIEW_BAND_LOW - 0.09, index=100 + i)
               for i in range(40)]
        # 이미 붙은 구간(문턱 위). 경계선이 아니라 '병합'이다.
        merged = [self._candidate("2026-08-20", issue_review.REVIEW_BAND_HIGH + 0.03, index=200)]
        # 원격 임베딩이 없는 쌍. 문턱 근처인지 알 수 없으니 세우지 않는다.
        blind = [{**self._candidate("2026-08-20", self._in_band(0.5), index=300),
                  "diagnostics": {}}]
        merges = build_data.build_admin_merges(
            [], [], {"clusters": [], "review_candidates": near + far + merged + blind}, now)
        index = {row["date"]: row for row in merges["rounds"]["dates"]}
        self.assertEqual(index["2026-08-20"]["borderline"], 3)
        self.assertEqual(len(merges["issue"]["borderline"]), 3)
        # 나머지도 **숨기지 않는다** — 배경 규모를 지우면 경계선 3쌍이 그 회차에
        # 벌어진 일의 전부인 것처럼 읽힌다.
        self.assertEqual(index["2026-08-20"]["scored"], 45)

    def test_a_blocked_pair_still_shows_up_on_the_borderline(self):
        """차단이야말로 이 화면에서 볼 것이다 — '차단이 과했나'를 여기서 고른다.

        `issue_review.in_review_band` 는 차단된 쌍을 뺀다(LLM 에게 물을지를 정하는
        자리라서). 콘솔이 그 판정을 그대로 물려받으면 표의 <차단> 열이 영원히
        비고, 과한 거부권을 아무도 못 잡는다.
        """
        now = datetime(2026, 8, 22, 7, 0, tzinfo=timezone(timedelta(hours=9)))
        similarity = self._in_band(0.5)
        blocked = {**self._candidate("2026-08-19", similarity),
                   "diagnostics": {"embedding_similarity": similarity,
                                   "blocked_by": ["country_conflict"]}}
        self.assertFalse(issue_review.in_review_band(blocked["diagnostics"]),
                         "픽스처가 차단을 안 걸었다 — 이 테스트가 아무것도 안 지킨다")
        merges = build_data.build_admin_merges(
            [], [], {"clusters": [], "review_candidates": [blocked]}, now)
        self.assertEqual(len(merges["issue"]["borderline"]), 1, "차단된 쌍이 화면에서 사라졌다")
        self.assertEqual(merges["issue"]["borderline"][0]["diagnostics"]["blocked_by"],
                         ["country_conflict"])

    def test_a_busy_round_never_swallows_another_rounds_window(self):
        """전역 상위 N건으로 자르면 최신 회차가 창을 독점한다.

        실측 2026-08-21: 8월 18일 회차의 후보는 30쌍인데 전역 상위 40건 안에는
        1쌍뿐이었다. 그 화면의 '8월 18일 경계선 1건'은 숫자가 거짓말을 하는 것이다 —
        운영자는 나머지 29쌍을 못 본 줄도 모른다.
        """
        now = datetime(2026, 8, 22, 7, 0, tzinfo=timezone(timedelta(hours=9)))
        per_round = build_data.CONSOLE_BORDERLINE_PER_ROUND
        loud = [self._candidate("2026-08-21", self._in_band(0.9) - i / 10_000, index=i)
                for i in range(200)]
        quiet = [self._candidate("2026-08-18", self._in_band(0.2) - i / 10_000, index=i)
                 for i in range(30)]
        merges = build_data.build_admin_merges(
            [], [], {"clusters": [], "review_candidates": loud + quiet}, now)
        shipped = Counter(row["diagnosis_rounds"][0] for row in merges["issue"]["borderline"])
        self.assertEqual(shipped["2026-08-18"], per_round, "조용한 회차가 창 밖으로 밀렸다")
        self.assertEqual(shipped["2026-08-21"], per_round)
        index = {row["date"]: row for row in merges["rounds"]["dates"]}
        self.assertEqual(index["2026-08-18"]["borderline"], 30, "건수는 전수를 적는다")
        self.assertEqual(index["2026-08-18"]["borderline_shown"], per_round)

    def test_unsent_evidence_stands_on_the_build_round_not_the_report_date(self):
        """미발송 근거가 붙을 뻔한 판단에는 발송 회차가 없다 — 이번 빌드가 내렸다.

        보도일에 실으면 "8월 12일 진단이 이걸 놓쳤다"는 없는 사실이 생긴다.
        그날의 진단은 이 쌍을 본 적조차 없다.
        """
        now = datetime(2026, 8, 22, 7, 0, tzinfo=timezone(timedelta(hours=9)))
        merges = build_data.build_admin_merges(
            [], [], {"clusters": [],
                     "review_candidates": [
                         self._candidate("2026-08-12", self._in_band(0.5), role="evidence")]},
            now)
        pair = merges["issue"]["borderline"][0]
        self.assertEqual(merges["rounds"]["build_round"], "2026-08-22")
        self.assertEqual(pair["diagnosis_rounds"], ["2026-08-22"])
        # 화면이 '미발송 근거' 배지를 달 수 있어야 한다 — 그 배지가 없으면 오늘
        # 회차에 몰려 있는 이유를 아무도 설명할 수 없다.
        self.assertEqual(pair["member_role"], "evidence")
        index = {row["date"]: row for row in merges["rounds"]["dates"]}
        self.assertNotIn("2026-08-12", index)

    def test_the_evidence_path_cannot_crowd_out_the_sent_articles(self):
        """두 경로를 한 창에 세우면 근거가 통째로 가져간다.

        실측 2026-08-22 빌드 회차: 근거 2,053쌍 대 발송 기사 0쌍. 두 경로가 같은
        회차에 서는 날(빌드가 그날 브리핑 뒤에 돌면 그렇다) 발송 기사 쪽이
        화면에서 사라지면, 오늘 실제로 붙을 뻔한 카드를 아무도 못 본다.
        """
        now = datetime(2026, 8, 22, 7, 0, tzinfo=timezone(timedelta(hours=9)))
        per_round = build_data.CONSOLE_BORDERLINE_PER_ROUND
        evidence = [self._candidate("2026-08-22", self._in_band(0.8) - i / 10_000,
                                    role="evidence", index=i) for i in range(50)]
        card = [self._candidate("2026-08-22", self._in_band(0.1) - i / 10_000, index=i)
                for i in range(5)]
        merges = build_data.build_admin_merges(
            [], [], {"clusters": [], "review_candidates": evidence + card}, now)
        roles = Counter(row["member_role"] for row in merges["issue"]["borderline"])
        self.assertEqual(roles["card"], 5, "발송 기사 경로가 근거에 밀려 사라졌다")
        self.assertEqual(roles["evidence"], per_round)
        index = {row["date"]: row for row in merges["rounds"]["dates"]}
        self.assertEqual(index["2026-08-22"]["borderline"], 55)
        self.assertEqual(index["2026-08-22"]["borderline_shown"], per_round + 5)

    def test_config_reads_the_real_files_not_hand_written_numbers(self):
        """설정이 바뀌어도 화면이 옛날을 말하면 이 화면을 볼 이유가 없다.

        기준은 **기본 파일 + 콘솔 덧칠**이다. 기본 파일만 세면 이 검사가 콘솔의
        설계와 반대말을 한다 — 콘솔은 keywords.json 을 덮어쓰지 않고 항목만
        쌓으므로(admin_overrides), 누가 콘솔에서 키워드를 하나라도 더하는 순간
        두 수가 갈라진다. 실측 2026-08-29: 콘솔이 더한 4건(석탄 퇴출·탈석탄·
        이집트 원전·토론회)이 봇 커밋으로 admin_overrides.json 에 들어오자
        105 vs 101 로 배포가 막혔다. 화면이 옛날을 말하는지 보려던 검사가
        화면이 **오늘을 말한다는 이유로** 막은 것이다.
        """
        import admin_overrides  # noqa: PLC0415
        raw = json.loads((ROOT.parent / "keywords.json").read_text(encoding="utf-8"))
        expected = sum(len(group.get("keywords") or [])
                       for group in admin_overrides.keywords_config(raw).values()
                       if isinstance(group, dict))
        self.assertEqual(self.config["keywords"]["totals"]["keywords"], expected)
        # 덧칠이 실제로 얹혔는지도 본다 — 위 식이 기본 파일과 같은 값을 내는
        # 날에도 이 검사가 '덧칠을 본다'고 주장하지 않도록.
        base = sum(len(group.get("keywords") or [])
                   for group in raw.values() if isinstance(group, dict))
        self.assertGreaterEqual(expected, base)
        self.assertEqual(len(self.config["feeds"]["rss"]), len(news_bot.RSS_SOURCES))
        self.assertEqual(len(self.config["feeds"]["official"]),
                         len(news_bot.OFFICIAL_DIRECT_SOURCES))
        self.assertEqual(self.config["anti_keywords"], list(news_bot.ANTI_KEYWORDS))
        self.assertFalse(self.config["feeds"]["error"], self.config["feeds"]["error"])
        # 직접 피드와 Google News 우회는 신뢰도가 다르다 — 같은 것으로 보이면 안 된다.
        self.assertEqual({row["via"] for row in self.config["feeds"]["rss"]},
                         {"direct", "google_news"})
        # 같은 기관이 약칭 유무로 두 번 서면 기관 수가 두 배로 보인다.
        bases = [org.split("(")[0].strip() for org in self.config["publications"]["orgs"]]
        self.assertEqual(len(bases), len(set(bases)), self.config["publications"]["orgs"])

    def test_console_edits_never_overwrite_the_repository_config(self):
        """콘솔이 쓰기를 얻었다(2026-08-16). 얻지 **않은** 것이 무엇인지 잠근다.

        예전 규칙은 '읽기 전용'이었다. 이유는 화면과 저장소가 갈라지는 것이었지,
        관리자가 설정을 못 고쳐야 한다는 것이 아니었다. 그래서 규칙을 바꾸는 대신
        갈라짐을 구조로 막았다 — 콘솔은 기본 파일을 **덮어쓰지 않고** "무엇을
        더하고 무엇을 뺐다"라는 항목만 쌓는다(admin_overrides.py). 덧칠은 손편집과
        교환법칙이 성립하므로 둘이 서로를 조용히 지우지 않는다.

        이 테스트가 지키는 것은 그 경계다. 콘솔이 keywords.json 이나 sources.json
        을 직접 쓰기 시작하면 예전 문제가 그대로 돌아온다.
        """
        # ① 쓰기는 오직 한 창구로만 나간다. 저장소 파일 이름이 쓰기 경로에 등장하면
        #    그때부터 '화면이 파일의 주인'이 되고, 손편집이 조용히 사라진다.
        self.assertIn("/admin/api/overrides", self.script)
        # 덧칠 모듈은 읽기만 한다. 여기서 파일을 쓰기 시작하면 기본 설정의 주인이
        # 둘이 되고, 그때부터 '누가 마지막에 썼나'가 설정을 정한다.
        overlay = (ROOT.parent / "admin_overrides.py").read_text(encoding="utf-8")
        for writer in ("write_text(", "open(", "json.dump("):
            self.assertNotIn(writer, overlay, f"덧칠 모듈이 쓰기를 한다: {writer}")
        # 화면이 부르는 쓰기 주소는 하나뿐이어야 한다. 두 번째 창구가 생기면
        # 검증도 두 벌이 되고, 새로 생긴 쪽이 화이트리스트를 안 거친다.
        posts = re.findall(r'method:\s*"(\w+)"', self.script)
        self.assertEqual(set(posts), {"POST"}, f"예상 밖의 메서드: {posts}")
        fetches = {re.split(r"[?$]", url)[0]
                   for url in re.findall(r'fetch\(\s*[`"\']([^`"\']+)', self.script)}
        # 읽기는 /admin/data/ 와 /admin/api/push(구독 수), 쓰기는
        # /admin/api/overrides. 셋 다 엣지 자물쇠 안쪽이고, 그 밖의 주소가 생기면
        # 인증이 닿지 않는 경로가 열린 것이다.
        self.assertEqual(fetches,
                         {"/admin/data/", "/admin/api/overrides", "/admin/api/push"},
                         f"콘솔이 예상 밖의 경로를 부른다: {fetches}")
        # 특히 /push/list 는 아니다. 그 창구는 PUSH_ADMIN_TOKEN 으로 열리고, 그
        # 토큰은 구독자 전원에게 알림을 보낼 수 있는 열쇠다 — 숫자 하나를 띄우자고
        # 화면으로 내리면, 콘솔 비밀번호 하나가 발송 권한으로 번진다.
        self.assertFalse([url for url in fetches if url.startswith("/push/")],
                         "콘솔이 발송 창구를 직접 부른다")

        # ② 쓰기 창구는 엣지 자물쇠 **안쪽**에 있어야 한다. functions/admin/ 밖에
        #    두면 미들웨어가 닿지 않아 인증 없이 판정을 심을 수 있다.
        api = ROOT.parent / "functions" / "admin" / "api" / "overrides.js"
        self.assertTrue(api.exists(), "쓰기 창구가 없다")
        api_source = api.read_text(encoding="utf-8")
        # 화면을 믿지 않는다 — 종류 화이트리스트와 교차 출처 확인이 서버에 있어야 한다.
        self.assertIn("KINDS", api_source)
        self.assertIn("Origin", api_source)
        middleware = (ROOT.parent / "functions" / "admin" / "_middleware.js").read_text(encoding="utf-8")
        self.assertIn("/admin/api/", middleware,
                      "쓰기 경로가 미들웨어의 데이터 경로 판정에 없다 — 인증 실패 시 HTML 이 돌아간다")

        # ③ 파이썬 쪽 종류 목록과 자바스크립트 쪽 화이트리스트가 갈라지면, 콘솔은
        #    저장에 성공했다고 말하는데 파이프라인은 그 항목을 조용히 무시한다.
        import admin_overrides  # noqa: PLC0415

        for kind in admin_overrides.KINDS:
            self.assertIn(f'"{kind}"', api_source, f"쓰기 창구가 모르는 판정 종류: {kind}")

        # ④ 편집 폼이 생겼다. 로그아웃만은 여전히 POST 여야 한다(프리페치·크롤러가
        #    GET 링크를 눌러 세션을 끊는 것을 막는 규칙은 그대로다).
        logout = [form for form in re.findall(r"<form[^>]*>", self.html, re.IGNORECASE)
                  if "/admin/logout" in form]
        self.assertEqual(len(logout), 1, "로그아웃 폼이 하나가 아니다")
        self.assertIn('method="POST"', logout[0], "쿠키를 지우는 요청은 GET 이면 안 된다")

        # ⑤ 즉시 반영되지 않는다는 사실을 화면이 말해야 한다. 침묵하면 관리자는
        #    같은 판정을 몇 번씩 다시 누르고 목록이 중복으로 찬다.
        self.assertIn("다음 수집", self.html)

    def test_a_split_never_picks_its_own_counterpart(self):
        """2026-08-16 — 화면이 끝까지 안 보여 준 상대와 갈라 놓은 사고.

        [떼어내기] 버튼은 "이 기사를 이 이슈에서 뺀다"로 읽혔지만, 실제로는
        **코드가 고른 상대**(대표 기사)와의 쌍 하나를 저장했다. 그래서 사유에는
        '해외수출'이라 적힌 판정이 계속운전 기사 둘을 갈라 놓는 기록으로 남았다.
        게다가 쌍 하나로는 사건군이 갈라지지도 않는다(`assign_issues` 의 탐욕적
        합류 — `test_detaching_one_article_does_not_split_two_event_groups`).

        그래서 잠그는 것은 두 가지다. ① 상대를 코드가 고르지 않는다.
        ② 저장 전에 어떤 쌍이 못 박히는지 화면이 말한다.
        """
        # ① 상대를 코드가 고르던 경로. 이 버튼은 눌린 즉시 저장했다.
        self.assertNotIn('data-act="issue-split"', self.script,
                         "상대를 코드가 고르는 분리 버튼이 살아 있다")
        # ② 나누기는 확인 화면을 거친다. 열기와 저장이 서로 다른 동작이어야 한다.
        self.assertIn('data-act="group-split-open"', self.script)
        self.assertIn('data-act="group-split-save"', self.script)
        # ③ 저장 직전에 쌍 목록을 그린다 — 이 문구가 사라지면 확인 화면이 빈다.
        self.assertIn("'다른 사건'으로 못 박습니다", self.script)
        self.assertIn("function groupSplitPreview(", self.script)
        # ④ 한쪽이 비면 저장할 수 없다. '모두 같은 사건'을 저장하면 아무것도 하지
        #    않는 판정이 목록에만 쌓이고, 관리자는 갈라 놓았다고 믿는다.
        self.assertIn("save.disabled = !right.length", self.script)
        # ⑤ 저장되는 것은 화면이 세운 두 사건군 그대로다(양쪽 hash 목록).
        self.assertIn("left_hashes: left.map(member => member.hash)", self.script)
        self.assertIn("right_hashes: right.map(member => member.hash)", self.script)
        # ⑥ 파이프라인이 그 항목을 선으로 펼친다. 여기가 끊기면 화면만 바뀐다.
        overlay = (ROOT.parent / "admin_overrides.py").read_text(encoding="utf-8")
        self.assertIn("def group_splits(", overlay)
        self.assertIn("issue_group_split", (ROOT / "build_data.py").read_text(encoding="utf-8"))

    def test_every_screen_says_how_to_use_it_and_the_link_lands(self):
        """도움말은 있어도 닿지 않으면 없는 것과 같다.

        콘솔은 칸마다 하는 일이 다르고 되돌리는 방법도 다르다(분리는 소급 안 되고,
        키워드는 다음 수집부터, 판별축은 새 기사에도 적용된다). 그걸 화면마다
        늘어놓으면 진단 목록이 설명서에 밀려 내려가므로 도움말 탭으로 뺐다 —
        대신 칸마다 [쓰는 법] 이 해당 항목으로 곧장 데려가야 한다.

        여기서 잠그는 것은 그 연결이다. 링크의 topic 오타 하나면 아무 데도 가지
        않고, 그 실패는 조용하다(패널만 열리고 관리자는 열두 항목을 다시 훑는다).
        """
        # ① 탭과 패널이 짝이 맞아야 한다. showPanel 이 없는 id 를 만지면 예외가
        #    나고 그 아래가 통째로 안 그려진다 — 증상은 흰 화면 하나다.
        tabs = re.findall(r'data-panel="(\w+)"', self.html)
        panels = re.findall(r'id="panel-(\w+)"', self.html)
        listed = re.search(r"const PANELS = \[([^\]]+)\]", self.script)
        self.assertEqual(sorted(tabs), sorted(panels), "탭과 패널이 어긋난다")
        self.assertEqual(sorted(tabs), sorted(re.findall(r'"(\w+)"', listed.group(1))),
                         "화면의 탭과 admin.js 의 PANELS 가 다르다")
        self.assertIn("help", tabs, "도움말 탭이 없다")

        # ② 진단·설정·판정의 **모든 칸**에 [쓰는 법] 이 있어야 한다. 하나만 빠져도
        #    관리자는 그 칸에서 "여기는 설명이 없나"를 묻게 된다.
        before_help = self.html.split('<section id="panel-help"')[0]
        self.assertEqual(
            before_help.count('data-act="help-open"'),
            before_help.count('class="admin-section"'),
            "설명이 붙지 않은 칸이 있다")

        # ③ 링크가 가리키는 항목이 실제로 있어야 한다.
        topics = re.findall(r'data-topic="([\w-]+)"', self.html)
        anchors = re.findall(r'<a href="#(help-[\w-]+)"', self.html)
        self.assertTrue(topics and anchors)
        for target in topics + anchors:
            self.assertIn(f'id="{target}"', self.html, f"도움말 항목이 없는 링크: {target}")
        self.assertIn("scrollIntoView", self.script, "도움말을 열고 그 항목으로 안 데려간다")
        # 항목 주소를 그대로 공유할 수 있어야 한다 — 받은 사람이 병합 진단 화면에서
        # 아무 일도 안 일어나는 것을 보면 그 링크는 없는 것과 같다.
        self.assertIn('"#help-"', self.script)

        # ④ 도움말은 **정적**이어야 한다. admin.js 가 그리게 하면 데이터를 못 읽은
        #    날(빌드 전·KV 미연결)에 도움말까지 같이 사라진다 — 하필 그때가
        #    "왜 비어 있지"를 읽어야 할 때다.
        self.assertNotIn("admin-help-card", self.script)
        self.assertIn('id="help-issue"', self.html)
        for word in ("소급", "다음 수집", "내 판정"):
            self.assertIn(word, self.html, f"공통 규칙에서 '{word}' 가 빠졌다")

    def test_the_console_is_kept_out_of_the_reader_bundle(self):
        """독자 앱의 **코드**와는 계속 분리한다.

        합치면 독자가 받는 번들에 아무도 안 보는 진단 코드가 얹히고, 콘솔을 고칠
        때마다 독자 화면 회귀를 걱정하게 된다.

        독자 화면에서 콘솔로 **가는 링크**도 두지 않는다. 2026-08-16 에 톱니바퀴로
        달았다가 2026-10-27 보안 점검('관리자 페이지 노출')으로 뗐다 — 모든 독자에게
        로그인 창 위치를 알리는 안내판이었다. 운영자는 즐겨찾기로 연다. 링크를
        뗀다고 문이 닫히는 것은 아니라서 자물쇠는 여전히 엣지에 있다(아래 테스트).
        """
        reader_html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        reader_js = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('href="/admin', reader_html, "독자 화면에 콘솔 입구가 다시 생겼다")
        self.assertNotIn('id="adminEntry"', reader_html)
        # 독자 번들은 콘솔 데이터를 몰라야 한다. 진단 JSON 은 /admin/data 아래에
        # 있고 그 경로는 인증 없이는 401 이라, 여기서 부르면 조용히 실패한다.
        self.assertNotIn("/admin/data", reader_js)
        self.assertNotIn("admin_merges", reader_js)

        self.assertIn('content="noindex,nofollow"', self.html)
        self.assertIn("Disallow: /", (ROOT / "public" / "robots.txt").read_text(encoding="utf-8"))
        # 진단 화면이 옛 판단을 보여 주면 볼 이유가 없다.
        self.assertIn("/admin/*", (ROOT / "public" / "_headers").read_text(encoding="utf-8"))

    def test_the_console_is_locked_at_the_edge_not_in_the_browser(self):
        """화면만 가리는 것은 가린 게 아니다.

        /admin 은 정적 파일이라 화면 스크립트로 비밀번호를 물으면 URL 하나로
        그대로 읽힌다. 그래서 자물쇠는 Pages Function 이고, 콘솔 데이터도 공개
        경로(/data)가 아니라 그 자물쇠가 닿는 /admin/data 아래에 둔다.
        """
        middleware = ROOT.parent / "functions" / "admin" / "_middleware.js"
        self.assertTrue(middleware.exists(), "엣지 자물쇠가 없다 — /admin 이 공개된다")
        source = middleware.read_text(encoding="utf-8")
        # KV 가 안 붙어 있을 때 통과시키면 '설정을 깜빡한 것'이 곧 '공개'가 된다.
        self.assertIn('return setupPage("kv");', source)
        self.assertIn("ADMIN_KV", source)
        self.assertIn("HttpOnly", source)
        # 첫 비밀번호도 배포 환경에서 받는다. 코드에 기본값을 두면 저장소를 공개로
        # 돌리는 순간 그것은 '추측할 값'이 아니라 '읽으면 되는 값'이 된다.
        self.assertNotIn('BOOTSTRAP_PASSWORD = "0000"', source)
        self.assertIn("ADMIN_BOOTSTRAP_PASSWORD", source)
        # 그 값이 없으면 기본값으로 되돌아가는 대신 잠근다 — KV 가 없을 때와 같은 원칙.
        self.assertIn('return setupPage("bootstrap");', source)
        # 부트스트랩으로 들어와도 바꾸기 전에는 진단 화면도 데이터 JSON 도 열리면
        # 안 된다 — 그 경로가 있으면 임시값이 방치된다.
        self.assertIn('jsonError("password_change_required", 403)', source)

        # 빌드가 콘솔 데이터를 공개 경로에 쓰면 자물쇠가 무의미해진다.
        build_source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        self.assertIn("ADMIN_OUT_DIR", build_source)
        self.assertNotIn('"admin_merges.json"', build_source)
        self.assertIn("/admin/data/", self.script)

        # 자물쇠와 쓰기 검증이 저장소에 있어도 **배포되지 않으면** 없는 것과 같다.
        # functions/ 는 web/ 밖이라 화면 배포의 경로 필터에 따로 넣어야 한다 —
        # 빠지면 엣지 코드만 고친 커밋이 다음 크롤까지 안 올라가고, 그 사이 콘솔은
        # 새 화면인데 엣지는 옛 검증이다(화면은 저장했다는데 엣지가 되돌린다).
        deploy = (ROOT.parent / ".github" / "workflows" / "deploy-web.yml").read_text(encoding="utf-8")
        self.assertIn('- "functions/**"', deploy,
                      "화면 배포가 Pages Function 변경을 안 집는다")
        self.assertIn("wrangler@4 pages deploy web/public", deploy)

    def test_the_console_keeps_its_tabs_on_narrow_screens(self):
        """독자 앱은 좁은 화면에서 상단 탭을 접고 하단 고정 탭으로 옮긴다.

        콘솔에는 그 하단 바가 없다 — 접기만 물려받으면 '수집 설정'으로 갈 길이
        통째로 사라진다(실측 390px: 탭이 아예 안 보였다).
        """
        self.assertIn(".main-tabs { display: none; }",
                      (ROOT / "public" / "style.css").read_text(encoding="utf-8"))
        self.assertIn(".admin-topbar-inner .main-tabs { display: flex;", self.style)
        for panel in ("merges", "config"):
            self.assertIn(f'data-panel="{panel}"', self.html)
            self.assertIn(f'id="panel-{panel}"', self.html)

    def test_the_console_escapes_everything_it_renders(self):
        """제목·판단 근거는 LLM 과 매체가 쓴 문자열이다 — 그대로 innerHTML 에 붙는다.

        데이터 객체의 필드를 꺼내 쓰는 `${...}` 는 전부 esc() 나 이미 이스케이프해
        돌려주는 도우미를 거쳐야 한다. 지역 변수(계산된 개수·URL 조각)는 이 규칙
        밖이라 데이터 접근만 골라 본다.

        **HTML 을 만드는 템플릿만 본다.** 콘솔이 쓰기를 얻으면서 confirm·toast 같은
        평문 메시지에도 같은 필드가 들어가는데(`'${data.label}' 수집을 중지합니다`),
        그건 innerHTML 이 아니라 위험이 없다. 구분하지 않으면 규칙이 시끄러워지고,
        시끄러운 규칙은 결국 필드 이름을 바꿔 피하게 만든다 — 그러면 진짜 XSS 를
        놓친다. 그래서 `<` 가 든 템플릿 안의 보간만 센다.
        """
        self.assertIn("function esc(", self.script)
        # 이미 이스케이프한 HTML 을 돌려주는 도우미들. 이 목록에 새 이름을 더할
        # 때는 그 함수가 **자기 안에서** esc() 를 부르는지 반드시 확인할 것.
        safe = (
            "esc(", "ratio(", "chips(", "stat(",
            "editableChips(", "addForm(", "tierForm(", "splitForm(",
            "storySplitBlock(", "feedAddCard(", "pendingBadge(", "option(",
        )
        # 자유 문자열 필드만 본다. 건수·비율은 빌드가 만든 숫자라 위험이 없고,
        # 그것까지 걸면 규칙이 시끄러워져 아무도 안 고치게 된다. 여기 이름들은
        # LLM(제목·판단 근거)과 매체(발행처·도메인)가 쓴 값이다.
        data = re.compile(
            r"\.(?:title|reason|publisher|name|domain|identity|stage|issue_id"
            r"|left_title|right_title|label|detail|negative_terms|event_family"
            r"|kind|source_type|evidence_role|url|tag)\b"
        )
        leaked = []
        for expression, template in _template_interpolations(self.script):
            if "<" not in template:
                continue  # HTML 이 아니다 — confirm·toast 같은 평문 메시지
            if data.search(expression) and not any(helper in expression for helper in safe):
                leaked.append(expression.strip()[:70])
        self.assertEqual(leaked, [], f"이스케이프 없이 붙는 값: {leaked}")
        # 위 규칙은 '<' 가 든 템플릿이 실제로 있을 때만 의미가 있다. 콘솔이
        # 통째로 리팩터링돼 검사 대상이 0 이 되면 초록불이 거짓이 된다.
        scanned = sum(1 for _, template in _template_interpolations(self.script) if "<" in template)
        self.assertGreater(scanned, 100, f"HTML 보간을 {scanned}개밖에 못 찾았다 — 스캐너가 깨졌다")


class AudioRangeFunctionTests(unittest.TestCase):
    """오디오에 Range 를 붙여 주는 엣지 창구.

    Cloudflare Pages 의 정적 자산은 Range 를 무시하고 200 에 전체 본문을 준다
    (실측 2026-08-19: 8.85MB mp3 에 bytes=100000-100999 를 요청해도 8,846,253
    바이트가 왔다). 그러면 아직 받지 않은 지점으로 재생 위치를 옮길 수 없다.
    """

    @classmethod
    def setUpClass(cls):
        cls.path = ROOT.parent / "functions" / "data" / "audio" / "_middleware.js"
        cls.source = cls.path.read_text(encoding="utf-8")

    def test_it_lives_on_the_audio_path_only(self):
        self.assertTrue(self.path.exists())
        # /admin 자물쇠와 겹치지 않는다 — 서로 다른 경로의 서로 다른 창구다.
        self.assertNotIn("admin", self.source)

    def test_it_advertises_and_serves_ranges(self):
        self.assertIn('headers.set("Accept-Ranges", "bytes")', self.source)
        self.assertIn("206", self.source)
        self.assertIn("Content-Range", self.source)
        # 만족할 수 없는 구간은 416 이다 — 200 으로 눙치면 브라우저가 오해한다.
        self.assertIn("416", self.source)

    def test_it_only_touches_audio(self):
        """같은 폴더의 audio.json·script-*.txt 는 그대로 지나가야 한다."""
        self.assertIn('startsWith("audio/")', self.source)

    def test_head_is_not_buffered(self):
        """본문 없는 응답을 버퍼링하면 Content-Length 를 0 으로 덮어쓴다."""
        self.assertIn('request.method === "HEAD"', self.source)

    def test_a_size_ceiling_guards_worker_memory(self):
        self.assertIn("MAX_BUFFER_BYTES", self.source)

    def test_stale_content_encoding_is_dropped(self):
        """arrayBuffer() 가 이미 압축을 풀었으므로 원래 인코딩 표시는 거짓이 된다."""
        self.assertIn('headers.delete("Content-Encoding")', self.source)


class WordCloudTests(unittest.TestCase):
    """흐름 탭의 워드 클라우드 — 기간 토글을 따르는 그림 한 장."""

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def region(self):
        """워드 클라우드가 사는 구역 전체 — 여러 함수로 나뉘어 있다."""
        block = self.script[self.script.index("// \u2500\u2500 \uc6cc\ub4dc \ud074\ub77c\uc6b0\ub4dc"):]
        return block[:block.index("function renderTrend() {")]

    def func(self, name):
        block = self.script[self.script.index(f"function {name}("):]
        return block[:block.index("\nfunction ")]

    def test_opens_the_flow_tab_above_the_period_toggle(self):
        """흐름 탭의 첫 구역(2026-09-19). 정량 카드와 지난 브리핑보다 앞이다.

        기간 토글은 `#trendData` 안에 남아 구름보다 **아래**에 선다. 토글만
        밖으로 빼서 위로 올리면 집계가 준비되지 않은 날 다스릴 대상 없이
        토글만 남으므로, 대신 `#wordCloudMeta` 가 기간을 글자로 말한다.
        """
        self.assertIn('id="trendWordCloud"', self.html)
        self.assertLess(self.html.index('id="trendWordCloud"'), self.html.index('id="trendData"'))
        self.assertLess(self.html.index('id="trendWordCloud"'), self.html.index('id="briefingTimeline"'))
        self.assertIn("wordCloudMeta", self.script,
                      "토글이 아래로 내려간 만큼 기간은 글자로 남아야 한다")

    def test_it_is_a_numbered_section(self):
        section = self.html[self.html.index('id="trendWordCloud"'):]
        self.assertIn("sec-no", section[:section.index("</section>")])

    def test_follows_the_period_toggle_by_sharing_the_table_data(self):
        """제 손으로 집계하면 같은 화면에서 표와 다른 수가 나온다."""
        source = self.func("wordCloudRows")
        self.assertIn("tag_cloud", source)
        self.assertIn("keywordRows()", source)
        self.assertIn("periodData()", source)
        trend = self.script[self.script.index("function renderTrend()"):]
        trend = trend[:trend.index("\n}")]
        self.assertIn("renderWordCloud()", trend)

    def test_hidden_state_is_decided_before_sections_are_renumbered(self):
        """숨은 구역이 번호를 한 칸 먹으면 흐름 탭이 02 부터 시작한다."""
        trend = self.script[self.script.index("function renderTrend()"):]
        trend = trend[:trend.index("\n}")]
        self.assertLess(trend.index("renderWordCloud()"), trend.index('renumberSections("view-trend")'))

    def test_hides_itself_when_there_is_not_enough_to_show(self):
        body = self.func("renderWordCloud")
        self.assertIn("trend_ready", body)
        self.assertIn("WORD_CLOUD_MIN_WORDS", body)

    def test_words_open_the_archive_search(self):
        self.assertIn("data-keyword=", self.func("paintWordCloud"))

    def test_size_is_compressed_so_one_word_cannot_own_the_panel(self):
        self.assertIn("Math.sqrt", self.func("wordCloudSizer"))

    def test_layout_has_no_randomness(self):
        """새로고침마다 자리가 바뀌면 '어제와 뭐가 달라졌나'를 못 읽는다."""
        self.assertNotIn("Math.random", self.region())

    def test_ties_break_deterministically(self):
        """언급 수가 같은 낱말이 매 렌더 자리를 바꾸면 같은 데이터가 다른 그림이 된다."""
        self.assertIn("localeCompare", self.func("renderWordCloud"))

    def test_words_are_actually_packed_not_just_wrapped(self):
        """흘려 놓으면 큰 낱말과 작은 낱말이 한 줄에 끼어 태그 목록으로 읽힌다."""
        spot = self.func("wordCloudSpot")
        self.assertIn("Math.cos", spot)
        self.assertIn("Math.sin", spot)
        pack = self.func("packWordCloud")
        # 겹침 검사가 있어야 '쌌다'고 할 수 있다.
        self.assertIn("offsetWidth", pack)
        self.assertIn("is-packed", pack)

    def test_flow_layout_survives_as_the_fallback(self):
        """숨은 탭에서는 폭을 잴 수 없다 — 그때도 읽히는 상태가 남아야 한다."""
        self.assertIn(".word-cloud {", self.style)
        self.assertIn("flex-wrap: wrap", self.style[self.style.index(".word-cloud {"):][:400])
        self.assertIn(".word-cloud.is-packed", self.style)

    def test_relayouts_when_the_panel_finally_has_a_width(self):
        """숨은 탭의 clientWidth 는 0 이라 첫 렌더가 아무것도 못 잰다."""
        self.assertIn("ResizeObserver", self.script)
        observer = self.script[self.script.index("new ResizeObserver("):]
        observer = observer[:observer.index(".observe(")]
        self.assertIn("paintWordCloud", observer)
        # 자기 높이 변화를 되받아 무한 루프가 되면 안 된다.
        self.assertIn("lastCloudWidth", observer)

    def test_word_count_and_type_size_follow_the_panel_width(self):
        fit = self.func("wordCloudFit")
        self.assertIn("limit", fit)
        self.assertIn("480", fit)

    def test_change_is_carried_by_colour_with_a_legend(self):
        self.assertIn("function wordCloudTone", self.script)
        for tone in (".word-cloud-item.new", ".word-cloud-item.up", ".word-cloud-item.down"):
            self.assertIn(tone, self.style)
        self.assertIn('id="wordCloudLegend"', self.html)
        # 비교할 직전 구간이 없으면 색이 아무 말도 안 하므로 범례도 내린다.
        self.assertIn("wordCloudLegend", self.func("renderWordCloud"))

    def test_colour_is_not_the_only_signal(self):
        """색 차이가 옅어 구분이 어렵다는 지적 — 낱말에 기호를 더 붙인다.

        '신규' 강조색은 화면당 3회 이하로 아낀다는 기존 원칙(위 주석)은 그대로
        두고, 색 대신/함께 기호로 구분하게 한다.
        """
        self.assertIn("WORD_CLOUD_ICON", self.script)
        paint = self.func("paintWordCloud")
        self.assertIn("word-cloud-badge", paint)
        self.assertIn(".word-cloud-badge", self.style)
        # 범례도 같은 기호를 쓴다 — 구름과 범례가 다른 기호를 쓰면 범례가 거짓말이 된다.
        legend = self.html[self.html.index('id="wordCloudLegend"'):]
        legend = legend[:legend.index("</ul>")]
        for icon in ("●", "▲", "▼"):
            self.assertIn(icon, legend, icon)

    def test_disappearing_badges_are_explained_not_silent(self):
        """기간을 바꾸면 신규·증가·감소 표시가 사라지는 원인 — 직전 구간이
        archive 에 아직 온전히 쌓이지 않은 기간(예: 분기·반기·1년)에서는
        비교 자체가 불가능하다. 배지를 억지로 채우는 대신 그 사실을 문장으로
        말해, '방금까지 있던 상태가 없어졌다'로 읽히지 않게 한다.
        """
        body = self.func("renderWordCloud")
        code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("//"))
        self.assertIn("comparisonModeFor(periodData())", code)
        self.assertNotIn("rows.some(row => row.prev != null)", code,
                         "낱말별 존재 여부로 다시 판정하면 표와 어긋날 수 있다")
        self.assertIn("archive에 아직 축적되지 않아", code,
                      "비교 불가 사유를 설명하는 문장이 없다 — 배지가 조용히 사라진다")

    def test_each_word_says_its_numbers_to_a_screen_reader(self):
        """크기와 색이 말하는 것을 글자로도 준다 — 그림만으로는 안 들린다."""
        self.assertIn("aria-label=", self.func("paintWordCloud"))

    def test_the_accent_colour_stays_rare(self):
        """2건짜리 새 말까지 칠하면 40개 중 14개가 강조색이 된다(실측 최근 7일).

        그러면 강조가 배경이 되어 크게 새로 올라온 말이 오히려 묻힌다.
        """
        self.assertIn("WORD_CLOUD_NEW_SHARE", self.region())
        tone = self.func("wordCloudTone")
        self.assertIn("newFloor", tone)
        # 해석 문장도 같은 문턱을 써야 그림과 글이 같은 말을 한다.
        self.assertIn("newFloor", self.func("renderWordCloud"))

    def test_the_spiral_follows_the_panel_shape(self):
        """고정 비율로 감으면 1240px 판에서 가운데 730px 만 차고 양옆이 빈다."""
        aspect = self.func("wordCloudAspect")
        self.assertIn("WORD_CLOUD_ASPECT_MIN", aspect)
        self.assertIn("WORD_CLOUD_ASPECT_MAX", aspect)
        self.assertIn("width", aspect)

    def test_hover_isolates_one_word(self):
        self.assertIn(".word-cloud:hover .word-cloud-item", self.style)
        self.assertIn(".word-cloud-item:focus-visible", self.style)


class AdminPendingChipTests(unittest.TestCase):
    """콘솔에서 더한 검색어는 **키워드 칸에** 나타나야 한다.

    예전에는 config 스냅샷만 그렸다. 그 스냅샷은 다음 수집이 돌 때까지 갱신되지
    않으므로, 방금 추가한 키워드가 '내 판정'에만 뜨고 정작 키워드 칸에는 없었다 —
    관리자는 추가가 실패한 줄 알고 같은 말을 다시 넣었다(사용자 지적).
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "admin" / "admin.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "admin" / "admin.css").read_text(encoding="utf-8")

    def chip_states(self):
        block = self.script[self.script.index("function chipStates("):]
        return block[:block.index("\nfunction ")]

    def test_pending_additions_are_merged_into_the_chip_list(self):
        body = self.chip_states()
        self.assertIn("entriesOf(addKind)", body)
        self.assertIn('"pending"', body)

    def test_pending_removals_are_shown_as_still_present(self):
        self.assertIn('"removing"', self.chip_states())
        self.assertIn("entriesOf(removeKind)", self.chip_states())

    def test_each_state_has_its_own_colour(self):
        for rule in (".admin-chip.added", ".admin-chip.pending", ".admin-chip.removing"):
            self.assertIn(rule, self.style)

    def test_a_pending_removal_undoes_instead_of_stacking(self):
        """같은 × 를 두면 삭제 판정이 두 벌 쌓인다."""
        self.assertIn('"chip-restore"', self.script)
        handler = self.script[self.script.index('if (act === "chip-restore")'):]
        handler = handler[:handler.index("\n  }")]
        self.assertIn('op: "delete"', handler)

    def test_counts_follow_what_is_on_screen(self):
        self.assertIn("function chipCount(", self.script)
        keywords = self.script[self.script.index("function renderKeywords()"):]
        keywords = keywords[:keywords.index("renderLearnedTerms()")]
        self.assertNotIn("group.keywords.length", keywords)


class CalendarMaterialTests(unittest.TestCase):
    """달력이 보는 재료는 **화면 목록보다 넓다.**

    행사 예고 기사는 뉴스로서는 값이 낮다 — 회사가 전시회에 참가한다는 소식,
    게시판 공지를 옮긴 안내문. 큐레이션이 그것을 noise 로 찍는 것은 옳다.
    그런데 달력에는 그것이 최고의 재료다: 큰 뉴스가 된 행사는 이미 열린
    행사이고, 아직 안 열린 행사는 대개 작게만 보도된다.

    실측 2026-09-12: 이 필터가 60일 창의 12,964건 중 6,869건(53%)을 달력에서
    숨기고 있었고 그 안에 '2026 기후산업국제박람회'(9/16~18 부산 벡스코)가
    있었다 — 날짜·장소가 본문에 정확히 적혀 있는데 달력이 그 문장을 본 적이
    없었다. 6,869건을 더 태웠을 때 늘어난 일정은 3건뿐이다(달력이 제 게이트를
    따로 갖고 있다).
    """

    NOTICE = {
        "hash": "n1",
        "title_kr": "한화큐셀, 2026 기후산업국제박람회 참가",
        "title": "한화큐셀, '2026 기후산업국제박람회' 참가",
        "summary": "한화큐셀이 9월 16일부터 18일까지 부산 벡스코에서 열리는 "
                   "'2026 기후산업국제박람회'에 참가해 에너지 솔루션을 선보인다.",
        "detail": "",
        "importance": "noise",
        "url": "https://example.com/expo",
        "publisher": "테스트",
        "pub": "2026-09-09",
    }

    def test_the_calendar_view_keeps_the_sentence_that_holds_the_date(self):
        view = build_data.calendar_view(self.NOTICE, "2026-09-09")
        self.assertIn("9월 16일부터 18일까지", view["summary"])
        self.assertEqual(view["article_date"], "2026-09-09")
        self.assertEqual(view["url"], "https://example.com/expo")

    def test_an_event_notice_the_news_screen_hides_still_reaches_the_grid(self):
        view = build_data.calendar_view(self.NOTICE, "2026-09-09")
        payload = event_calendar.build([view], date(2026, 9, 12))
        self.assertEqual([(row["date"], row["end_date"]) for row in payload["events"]],
                         [("2026-09-16", "2026-09-18")])

    def test_the_build_actually_feeds_those_records_to_the_calendar(self):
        """배선이 살아 있는가 — 넓힌 목록을 실제로 넘기는지 소스에서 확인한다.

        이 검사가 없으면 `calendar_view` 만 남고 호출이 사라져도 위 두 검사가
        통과한다(실제로 이 구멍 때문에 박람회가 화면에서 빠져 있었다).
        """
        source = (ROOT / "build_data.py").read_text(encoding="utf-8")
        self.assertIn("calendar_only.append(calendar_view(", source)
        self.assertIn("calendar_items = news_items + [row for row in calendar_only",
                      source)
        self.assertIn("event_calendar.build(calendar_items", source)


class EventCalendarSectionTests(unittest.TestCase):
    """흐름 탭의 '앞으로 무엇이 있나' — 뒤를 본 화면 끝에 붙는 앞날 한 칸.

    날짜와 이름을 맺는 일은 event_calendar.py 가 하고 그 검사는
    tests/test_event_calendar.py 에 있다. 여기서 보는 것은 **화면 계약**이다 —
    구역이 어디에 서는가, 페이로드가 실리는가, 근거가 칩과 함께 가는가.
    격자 산술은 파이썬이 못 보므로 web/tests/event_calendar.mjs 가 맡는다.
    """

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.style = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_it_sits_after_the_word_cloud_and_before_the_look_back(self):
        """'무엇이 컸나' 바로 다음이 '무엇이 오나'다 (2026-09-19).

        지금과 앞을 먼저 말하고, 되돌아보는 구역(주제 흐름·주간 판세·이번 주
        움직인 이슈·정량 카드·지난 브리핑)은 전부 그 뒤에 선다.
        """
        self.assertLess(self.html.index('id="trendWordCloud"'),
                        self.html.index('id="eventCalendar"'))
        for later in ('id="trendTopicFlow"', 'id="weeklyReport"',
                      'id="trendData"', 'id="briefingTimeline"'):
            self.assertLess(self.html.index('id="eventCalendar"'),
                            self.html.index(later), f"{later} 가 달력 앞으로 올라왔다")

    def test_it_is_a_numbered_section(self):
        section = self.html[self.html.index('id="eventCalendar"'):]
        self.assertIn("sec-no", section[:section.index("</section>")])

    def test_the_build_ships_the_payload(self):
        """빌드가 달력을 실어야 화면이 그린다 — 키 이름이 계약이다.

        재료 목록의 이름은 `news_items` 가 아니라 `calendar_items` 다. 달력이
        보는 재료가 화면 목록보다 넓기 때문이다 — 뉴스 중요도로 화면에서 빠진
        행사 예고 기사까지 태운다(`CalendarMaterialTests`).
        """
        source = (ROOT.parent / "web" / "build_data.py").read_text(encoding="utf-8")
        self.assertIn('"event_calendar": calendar,', source)
        self.assertIn("event_calendar.build(calendar_items, now.date(),", source)

    def test_the_build_also_ships_the_official_schedule(self):
        """두 번째 재료가 실제로 넘어가는가.

        `event_sources.py` 가 걷어 커밋한 공식 일정이 빌드에서 달력으로 넘어가지
        않으면, 수집은 매일 도는데 화면에는 한 건도 안 선다 — 그 고장은 '요즘
        일정이 없나 보다'로 읽혀 아주 오래 안 걸린다.
        """
        source = (ROOT.parent / "web" / "build_data.py").read_text(encoding="utf-8")
        self.assertIn('_read_json(BOT_DIR / "event_schedule.json", {})', source)
        self.assertIn("official=official_rows", source)

    def test_a_missing_schedule_file_is_not_an_error(self):
        """새 수집원이 죽어도 기존 달력은 기사만으로 그대로 선다."""
        source = (ROOT.parent / "web" / "build_data.py").read_text(encoding="utf-8")
        block = source[source.index('official_store = _read_json'):]
        self.assertIn('event_schedule.json", {}) or {}', block[:400])

    def test_a_broken_calendar_does_not_take_the_site_down(self):
        """이 구역은 화면 한 칸이지 파이프라인이 아니다.

        여기서 예외가 올라가면 그날의 브리핑·이슈·흐름이 통째로 배포되지 않는다.
        재료가 없을 때 화면이 스스로 내려가도록 이미 만들어 뒀으므로, 빌드는
        빈 달력을 싣고 경고만 남기면 된다.
        """
        source = (ROOT.parent / "web" / "build_data.py").read_text(encoding="utf-8")
        block = source[source.index("    try:\n        calendar = event_calendar.build("):]
        block = block[:block.index("\n    trend = {")]
        self.assertIn("except Exception", block)
        self.assertIn("::warning::", block)
        self.assertIn('"events": []', block)

    def test_month_precision_never_reaches_the_grid(self):
        """'9월 중'을 9월 1일 칸에 넣던 것이 지난 코너를 끄게 만든 오류다.

        파이썬이 그 줄을 month_notes 로 갈라 보내고, 화면은 격자가 아니라
        따로 선 목록에 세운다. 두 자리가 같은 배열을 읽으면 그 분리가 무의미
        해지므로 여기서 못박는다.
        """
        block = self.script[self.script.index("function renderEventCalendar("):]
        block = block[:block.index("\nfunction ")]
        self.assertIn("calendar.month_notes", block)
        self.assertIn("eventCalendarMonthList", block)
        # 칸을 짓는 두 함수는 events 만 읽는다. 한쪽이라도 month_notes 를 보면
        # 그 줄이 날짜 칸으로 돌아올 길이 생긴다. (renderEventCalendar 자체는
        # 구역을 내릴지 정할 때 두 배열을 다 세므로 여기서 빼고 본다 —
        # 일정이 하나도 없고 '이 달 중'만 있는 날에도 구역은 서야 한다.)
        for name in ("calendarLayout", "calendarCell", "calendarChip"):
            source = self.script[self.script.index(f"function {name}("):]
            self.assertNotIn("month_notes", source[:source.index("\nfunction ")],
                             f"{name} 이 월 정밀도 줄을 본다")

    def test_the_chip_carries_its_evidence(self):
        """근거 문장이 칩과 같이 다닌다 — 이름만 남으면 믿을 근거가 없다."""
        for name in ("showCalendarPopover", "calendarEventBlock"):
            block = self.script[self.script.index(f"function {name}("):]
            block = block[:block.index("\nfunction ")]
            self.assertIn("event.clause", block, f"{name} 이 근거 문장을 안 싣는다")

    def test_reading_it_aloud_still_says_when(self):
        """칸이 좁아 날짜를 못 적는다 — 소리로 듣는 사람에게는 적어야 한다."""
        block = self.script[self.script.index("function calendarChip("):]
        block = block[:block.index("\nfunction ")]
        self.assertIn("sr-only", block)
        self.assertIn("calendarWhen(event)", block)

    def test_the_dialog_stands_on_its_own(self):
        """일정 기사는 대개 이슈로 안 묶인다(실측 27건 중 4건). 이슈 다이얼로그에
        기대면 나머지 23건은 눌러도 열리는 것이 없다."""
        self.assertIn('id="calendarDialog"', self.html)
        block = self.script[self.script.index("function calendarEventBlock("):]
        block = block[:block.index("\nfunction ")]
        self.assertIn("cal-detail-sources", block)
        # 이슈로 건너가는 문은 있을 때만 선다.
        self.assertIn("event.issue_id ?", block)

    def test_touch_does_not_get_a_hover_layer(self):
        """터치에는 hover 가 없다 — 받아 두면 탭 한 번에 둘이 같이 뜬다."""
        bind = self.script[self.script.index('const calendarSection = document.getElementById("eventCalendar")'):]
        bind = bind[:bind.index('document.getElementById("issueDialogClose")')]
        self.assertIn('event.pointerType !== "mouse"', bind)
        self.assertIn("focusin", bind, "키보드로 훑는 사람도 근거를 봐야 한다")

    def test_the_calendar_text_meets_the_type_floor(self):
        """이 구역이 --t-min 아래로 내려가면 브랜드 검사가 잡지만, 그 검사는
        렌더된 값만 본다. 여기서는 선언 자체를 본다 — 새 규칙을 만들지 않고
        토큰을 쓰는지가 요점이다."""
        block = self.style[self.style.index("/* ── 앞으로 30일 달력"):]
        block = block[:block.index(".briefing-timeline {")]
        self.assertNotRegex(block, r"font-size:\s*(?:[0-9]|1[0-2])(?:\.\d+)?px")


class ArchiveScopeTests(unittest.TestCase):
    """탐색의 '목록 범위' 두 칸을 되살린다 (2026-09-19).

    2026-09-17 화면 층 교체(df3e4ae)가 `#archiveScope` 를 통째로 걷으면서 탐색은
    **첫 화면에 카탈로그 전체**를 깔게 됐다. 그 목록의 성질이 문제다 — 라이브
    실측(2026-09-19): 587건 중 추적 자격을 넘은 것은 237건(40.4%)이고, 나머지는
    상세를 열어도 타임라인도 변화도 설 자리가 없는 한 회차·한 기사짜리다.

    범위는 필터가 아니라 **목록의 단위**다. 그래서 필터 서랍 밖에 서고,
    '필터 해제'에 딸려 들어가지 않으며, 랜딩 판정(발견 허브)에도 안 낀다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "public" / "style.css").read_text(encoding="utf-8")

    def test_the_two_choices_stand_above_the_results(self):
        results = self.html.split('class="archive-results"', 1)[1].split('id="archiveIssueList"', 1)[0]
        self.assertIn('id="archiveScope"', results)
        self.assertIn('data-scope="stories"', results)
        self.assertIn('data-scope="all"', results)
        # 필터 서랍 안이 아니다 — 범위가 필터로 읽히면 '필터 해제'가 목록의
        # 단위까지 되돌리는 것으로 오해된다.
        drawer = self.html.split('id="archiveFilterDrawer"', 1)[1].split("</details>", 1)[0]
        self.assertNotIn('id="archiveScope"', drawer)
        self.assertIn(".archive-scope {", self.css)

    def test_the_default_is_the_tracked_list(self):
        # 안전 전용 판(V3)만 기본 범위가 다르다.
        self.assertIn('const HOME_SCOPE = SAFETY_EDITION ? "safety" : "stories";', self.script)
        self.assertIn('archiveScope: HOME_SCOPE,', self.script)
        # 해외 AI(2026-10-14)가 세 번째, 신규원전 공론화(2026-10-15)가 네 번째 범위다.
        # 모르는 값은 여전히 '추적 중인 이슈'로 떨어진다.
        self.assertIn('state.archiveScope = ["all", "ai", "deliberation", "safety"].includes(params.get("as")) ? params.get("as") : HOME_SCOPE;', self.script)
        self.assertIn('if (state.archiveScope !== HOME_SCOPE) params.set("as", state.archiveScope);', self.script)

    def test_scope_is_the_first_gate_not_another_filter(self):
        """범위를 필터 뒤에 두면 '자격 없는 이슈에 필터를 건' 교집합이 된다."""
        matches = self.script.split("function archiveIssueMatches(", 1)[1].split("\n}", 1)[0]
        first = matches.index('state.archiveScope === "stories"')
        self.assertLess(first, matches.index("state.archiveEntity"))
        # 두 조건의 OR — 회차(우리가 며칠 다뤘나)와 날짜(사건이 며칠 움직였나).
        eligible = self.script.split("function storyEligible(", 1)[1].split("\n}", 1)[0]
        self.assertIn("issue.briefing_count", eligible)
        self.assertIn("article.article_date", eligible)
        self.assertIn("STORY_MIN_BRIEFINGS", eligible)
        self.assertIn("STORY_MIN_DATES", eligible)

    def test_clearing_filters_does_not_reset_the_scope(self):
        clear = self.script.split("function clearArchiveFilters(", 1)[1].split("\n}", 1)[0]
        self.assertNotIn("archiveScope", clear)
        landing = self.script.split("const isLanding =", 1)[1].split(";", 1)[0]
        self.assertNotIn("archiveScope", landing)

    def test_an_empty_tracked_list_offers_the_scope_not_just_the_filters(self):
        """필터를 다 풀어도 자격을 못 넘은 이슈는 계속 안 보인다 — '필터 해제'만
        주면 막다른 길이다."""
        render = self.script.split("function renderArchiveSearch(", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn('const emptyState = state.archiveScope === "stories"', render)
        self.assertIn('data-archive-scope="all"', render)
        # 그 버튼은 목록 밖(위임)에서 받는다.
        self.assertIn('event.target.closest("[data-archive-scope]")', self.script)

    def test_switching_scope_lands_on_the_explore_view(self):
        """빈 목록의 '모든 이슈 보기'는 다른 화면에서도 눌릴 수 있다."""
        setter = self.script.split("function setArchiveScope(", 1)[1].split("\n}", 1)[0]
        self.assertIn('if (state.view !== "search") switchView("search");', setter)
        self.assertIn("renderArchiveSearch(true)", setter)
        self.assertIn("syncUrl()", setter)


class MorningPushTests(unittest.TestCase):
    """아침 알림을 되살린다 (2026-09-19).

    2026-09-18 `ab9e706` 이 이 버튼을 내린 이유는 "v2 에 functions/push/* 가
    없다 — 버튼은 보이는데 눌러도 되는 게 없었다"였다. 그 판단은 옳았다. 그래서
    이번에는 **창구부터 짓고** 버튼을 되살린다.

    이 검사가 지키는 한 가지: 버튼은 **켤 수 있을 때만 뜬다.** 브라우저가
    못 하거나, 서버에 공개키가 없거나, 서비스워커가 안 붙으면 아무것도 안 보인다.
    그 조건이 하나라도 새면 우리는 같은 자리로 돌아온다.
    """

    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.worker = (ROOT / "public" / "sw.js").read_text(encoding="utf-8")
        # 주석을 걷은 원문. 이 클래스의 계약은 대부분 "무엇을 하지 않는가"라,
        # 걷어 낸 이유를 적어 둔 주석이 그대로 오탐이 된다
        # (tests/test_cards_workflow.py 가 같은 함정에서 같은 결론에 닿았다).
        cls.worker_code = "\n".join(
            line for line in cls.worker.splitlines() if not line.lstrip().startswith("//"))
        cls.init = cls.script.split("async function initPush(", 1)[1].split("\n}", 1)[0]

    def test_the_toggle_is_back_where_it_was(self):
        tools = self.html.split('class="today-tools"', 1)[1].split("</div>", 1)[0]
        self.assertIn('id="pushToggle"', tools)
        self.assertIn("hidden", tools.split('id="pushToggle"', 1)[1].split(">", 1)[0])
        self.assertIn('id="pushHint"', self.html)
        # 켜짐/끄기 두 상태를 한 버튼이 말한다.
        self.assertIn("🔔 아침 알림 켜짐 · 끄기", self.script)
        self.assertIn("🔔 아침 알림 받기", self.script)

    def test_the_public_key_comes_from_the_server(self):
        """상수로 박으면 키가 없는 배포에서도 버튼이 뜬다 — 그게 지난번 실패다."""
        self.assertNotIn("const PUSH_PUBLIC_KEY", self.script)
        self.assertIn('fetch("/push/key")', self.script)
        # 키를 못 받으면 **버튼을 세우기 전에** 돌아간다.
        before = self.init.index("const publicKey = await pushPublicKey();")
        self.assertLess(before, self.init.index("button.hidden = false;"),
                        "공개키를 확인하기 전에 버튼이 선다")
        self.assertIn("if (!publicKey) return;", self.init)

    def test_an_unsupported_browser_sees_nothing_but_the_ios_hint(self):
        self.assertIn("if (!pushSupported()) {", self.init)
        self.assertIn("홈 화면에 추가", self.init)
        # 안내만 띄우고 버튼은 세우지 않는다.
        head = self.init.split("const publicKey", 1)[0]
        self.assertNotIn("button.hidden = false", head)

    def test_the_screen_never_claims_an_on_state_the_server_did_not_take(self):
        """서버가 안 받았는데 '켜짐'이라 말하면 알림은 영영 안 온다."""
        self.assertIn("await created.unsubscribe()", self.init)
        self.assertIn("throw new Error(`subscribe ${response.status}`)", self.init)
        # 끌 때는 서버부터. 브라우저만 끊으면 죽은 구독이 서버에 남는다.
        off = self.init.split("if (on) {", 1)[1].split("} else {", 1)[0]
        self.assertLess(off.index('"/push/subscribe"'), off.index("unsubscribe()"))

    def test_a_revoked_permission_reads_as_off_not_on(self):
        """사이트 설정에서 권한만 철회한 브라우저는 구독 객체를 그대로 들고 있다.
        그것만 보면 화면이 '켜짐'이라 말하는데 알림은 안 온다."""
        self.assertIn('Notification.permission === "granted"', self.init)
        self.assertIn("let on = false;", self.init)
        # 다시 켤 때 옛 구독을 먼저 물린다 — 안 물리면 죽은 endpoint 가 되살아난다.
        on_path = self.init.split("} else {", 1)[1]
        self.assertLess(on_path.index("subscription.unsubscribe()"),
                        on_path.index("Notification.requestPermission()"))

    def test_the_toggle_never_blocks_the_briefing(self):
        """알림 버튼 하나 때문에 첫 화면이 늦으면 안 된다."""
        self.assertIn("initPush().catch(() => {});", self.script)
        init_call = self.script.index("\ninit();")
        self.assertLess(init_call, self.script.index("initPush().catch"))

    def test_the_worker_shows_what_it_was_sent(self):
        """제목·본문은 **푸시 본문에 실려 온다**(tools/push_notify.py + pywebpush).

        예전엔 빈 알림을 받고 서비스워커가 `/data/push.json` 을 다시 읽었다.
        그 왕복이 실패하면 — 폰이 지하철에 있거나 배포가 늦으면 — 알림은 매번
        일반 문구로만 떴고, 발송 로그에는 '보냄'으로 남았다. 조용한 퇴화다.
        """
        self.assertIn("event.data.json()", self.worker_code)
        self.assertNotIn("/data/push.json", self.worker_code,
                         "알림을 받고 다시 조회하면 그 왕복이 새 실패 지점이다")
        self.assertNotIn("fetch(", self.worker_code, "서비스워커는 아무것도 받아 오지 않는다")
        # 실린 값이 그대로 뜬다.
        for field in ("data.title", "data.body", "data.tag", "data.url"):
            self.assertIn(field, self.worker_code)
        # 본문이 깨져 와도 알림은 뜬다.
        self.assertIn("Nuclens 오늘 브리핑", self.worker_code)
        self.assertIn("오늘의 원전 현안이 올라왔습니다.", self.worker_code)

    def test_the_worker_does_not_cache_the_site(self):
        """이 사이트는 매시 데이터가 바뀐다. 캐시를 붙이면 옛 화면을 보는
        사고로 돌아간다(2026-09-15 style.css)."""
        self.assertNotIn("caches", self.worker_code)

    def test_a_tapped_notification_lands_on_the_open_tab(self):
        """열려 있는 Nuclens 창이 있으면 새 창을 또 열지 않는다."""
        click = self.worker_code.split('addEventListener("notificationclick"', 1)[1]
        self.assertIn("event.notification.close();", click)
        self.assertIn("clients.matchAll(", click)
        self.assertLess(click.index("focus()"), click.index("openWindow"))
        self.assertIn('"navigate" in w', click)


if __name__ == "__main__":
    unittest.main()
