"""산업·원자력안전 레인 — 판정(safety_lane)·수집(safety_pipeline)·공식 자료(safety_official)."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import admin_overrides  # noqa: E402
import safety_lane as lane  # noqa: E402
import safety_official as official  # noqa: E402
import safety_pipeline as pipe  # noqa: E402
from tools import safety_eval  # noqa: E402

NOW = datetime(2026, 12, 24, 3, 0, tzinfo=timezone.utc)


def good(idx, **over):
    return {"idx": idx, "in_scope": True, "exclude_reason": "none", "zone": "industry", "field": "industrial",
            "region": "domestic", "country": "한국", "accident_type": "fall", "deaths": 1, "event_key": f"사건{idx}",
            "confidence": "high", "summary": "요약", **over}


class PrefilterTests(unittest.TestCase):
    def passed(self, title):
        return lane.prefilter({"title": title})["passed"]

    def test_accidents_and_policy_pass(self):
        for title in ("여수산단서 20대 작업자 컨베이어벨트에 끼여 심정지", "월성4호기 감속재펌프 정지로 출력 감소",
                      "중대재해처벌법 개정안 발의", "東京電力、柏崎刈羽原発の工事を再開 死亡事故で中断",
                      "1,049MW Almaraz Unit 1 Trips at Full Power"):
            self.assertTrue(self.passed(title), title)

    def test_promotion_and_listings_do_not(self):
        for title in ("한수원, 이웃돕기 성금 1억 기탁", "[인사] 한국수력원자력", "안전보건공단 표창 수상",
                      "기원전 8세기 유물 화재로 소실", "코스피 상승 마감"):
            self.assertFalse(self.passed(title), title)

    def test_promotion_word_does_not_hide_a_death(self):
        self.assertTrue(self.passed("우수기관 선정된 공장서 작업자 추락 사망"))

    def test_nuclear_events_are_judged_first(self):
        ranks = [lane.prefilter({"title": t})["rank"] for t in
                 ("한빛 1호기 원자로 정지", "공장서 작업자 추락 사망", "중대재해처벌법 개정 논의")]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(ranks[0], 0)

    def test_gold_positives_reach_the_judge(self):
        rows = [r for r in safety_eval.load_gold() if r["in_scope"] is True]
        self.assertGreater(len(rows), 90)
        self.assertEqual([r["title"] for r in rows if not self.passed(r["title"])], [])


class PrivacyTests(unittest.TestCase):
    def test_victim_names_are_masked(self):
        self.assertEqual(lane.mask_names("보안 체계 고도화 추진"), "보안 체계 고도화 추진")
        self.assertEqual(lane.mask_names("고 김용균 8주기 추모제"), "고 김○○ 8주기 추모제")
        self.assertEqual(lane.mask_names("노동자 홍길동 씨가 숨졌다"), "노동자 홍○○ 씨가 숨졌다")
        self.assertEqual(lane.mask_names("작업자 이철수(63) 숨져"), "작업자 이○○(63) 숨져")

    def test_other_words_survive(self):
        for text in ("광고 김치 시장", "박지원 체제 안전", "신고 이후 조치", "사고 전기설비 폭발", "노동자 김모씨 숨져"):
            self.assertEqual(lane.mask_names(text), text)


class JudgmentTests(unittest.TestCase):
    def test_uncertain_nuclear_is_kept_for_review_but_others_are_dropped(self):
        nuclear = lane.normalize_judgment({"in_scope": False, "exclude_reason": "uncertain", "zone": "nuclear"})
        self.assertTrue(nuclear["in_scope"])
        self.assertEqual(nuclear["confidence"], "low")
        self.assertFalse(lane.normalize_judgment(good(0, confidence="low"))["in_scope"])
        self.assertTrue(lane.normalize_judgment(good(0, zone="nuclear", confidence="low"))["in_scope"])

    def test_clear_exclusion_of_a_nuclear_drill_stands(self):
        verdict = lane.normalize_judgment({"in_scope": False, "exclude_reason": "drill_event", "zone": "nuclear"})
        self.assertFalse(verdict["in_scope"])

    def test_missing_facts_stay_empty(self):
        verdict = lane.normalize_judgment(good(0, deaths="미상", injuries=None, operator="알 수 없음", cause="확인 안 됨",
                                               event_date="작년"))
        self.assertEqual((verdict["deaths"], verdict["injuries"], verdict["operator"], verdict["cause"],
                          verdict["event_date"]), (None, None, "", "", ""))

    def test_failed_batch_is_not_an_exclusion(self):
        def boom(system, user):
            raise RuntimeError("quota")
        self.assertEqual(lane.judge([{"title": "a"}], call=boom), [None])

    def test_request_budget_stops_further_calls(self):
        calls = []

        def call(system, user):
            calls.append(1)
            return {"items": [good(i) for i in range(2)]}
        left = [1]

        def spend():
            left[0] -= 1
            return left[0] >= 0
        out = lane.judge([{"title": str(i)} for i in range(4)], call=call, batch_size=2, on_call=spend)
        self.assertEqual(len(calls), 1)
        self.assertEqual([v is None for v in out], [False, False, True, True])


class TwinTests(unittest.TestCase):
    def twin(self, a, b):
        return pipe.is_twin(pipe.twin_signature(a), pipe.twin_signature(b))

    def test_same_wire_story(self):
        self.assertTrue(self.twin("창원 선박부품 제조공장서 50대 용접 작업자 추락해 숨져",
                                  "창원 선박부품 제조공장서 50대 용접작업자 추락해 숨져"))

    def test_other_place_or_number_is_another_event(self):
        self.assertFalse(self.twin("광명 아파트 신축 현장서 하청 근로자 추락 사망", "광주 아파트 신축 현장서 하청 근로자 추락 사망"))
        self.assertFalse(self.twin("화성 공장서 불 작업자 1명 사망 확인돼", "화성 공장서 불 작업자 2명 사망 확인돼"))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.kw = dict(state_file=self.dir / "s.json", archive_dir=self.dir / "a", now=NOW,
                       official=lambda hasher, now, skip: ([], {}))

    def main_record(self, digest, title):
        return {"hash": digest, "title": title, "url": f"https://x.test/{digest}", "domain": "x.test",
                "publisher": digest, "pub": NOW.isoformat(), "archived_at": NOW.isoformat()}

    def judge(self, system, user):
        self.calls = getattr(self, "calls", 0) + 1
        count = sum(1 for line in user.splitlines() if line.startswith("[") and line[1].isdigit())
        return {"items": [good(i) for i in range(count)]}

    def archive(self):
        return pipe.shared.load_archive(self.dir / "a")

    def test_twins_inherit_without_a_call(self):
        rows = [self.main_record("a", "창원 선박부품 제조공장서 50대 용접 작업자 추락해 숨져"),
                self.main_record("b", "창원 선박부품 제조공장서 50대 용접작업자 추락해 숨져")]
        stats = pipe.run(rows, judge_call=self.judge, **self.kw)
        self.assertEqual((stats["judged"], stats["inherited"], self.calls), (1, 1, 1))
        self.assertEqual({r["judge"] for r in self.archive()}, {"gemini", "inherited"})

    def test_second_run_does_not_ask_again(self):
        rows = [self.main_record("a", "여수산단서 작업자 끼임 사망")]
        pipe.run(rows, judge_call=self.judge, **self.kw)
        pipe.run(rows, judge_call=self.judge, **self.kw)
        self.assertEqual((self.calls, len(self.archive())), (1, 1))

    def test_daily_budget_defers_instead_of_dropping(self):
        state = pipe.load_state(self.dir / "s.json")
        state["requests"][pipe.quota_day(NOW)] = pipe.DAILY_REQUESTS
        pipe.save_state(state, self.dir / "s.json", now=NOW)
        stats = pipe.run([self.main_record("a", "여수산단서 작업자 끼임 사망")], judge_call=self.judge, **self.kw)
        self.assertEqual((getattr(self, "calls", 0), stats["deferred"]), (0, 1))
        later = {**self.kw, "now": NOW + timedelta(hours=24)}
        stats = pipe.run([], judge_call=self.judge, **later)
        self.assertEqual((stats["included"], stats["deferred"]), (1, 0))

    def test_quota_day_turns_at_17_kst(self):
        self.assertNotEqual(pipe.quota_day(datetime(2026, 12, 24, 7, 59, tzinfo=timezone.utc)),
                            pipe.quota_day(datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)))

    def test_requested_article_enters_even_when_judged_out(self):
        def out(system, user):
            return {"items": [{"idx": 0, "in_scope": False, "exclude_reason": "not_safety", "zone": "industry"}]}
        pipe.run([], judge_call=out, hasher=lambda u: u, requested=[{"url": "https://x.test/miss"}],
                 page_reader=lambda url: {"title": "놓친 기사 제목", "text": "본문"}, **self.kw)
        self.assertEqual([r["title"] for r in self.archive()], ["놓친 기사 제목"])

    def test_one_source_failing_does_not_stop_the_lane(self):
        def broken(*args, **kwargs):
            raise OSError("down")
        kw = {**self.kw, "official": broken}
        stats = pipe.run([self.main_record("a", "여수산단서 작업자 끼임 사망")], judge_call=self.judge, hasher=str,
                         naver=broken, **kw)
        self.assertEqual(stats["included"], 1)


NRC = '''<div class="grid border" id="en1"><div class="th">Power Reactor</div><div class="th">Event Number: 1</div>
<b>Facility:</b> Waterford<br></div><b>Event Text</b><div>MANUAL REACTOR TRIP The following information was provided</div>
<div class="grid border" id="en2"><div class="th">Agreement State</div><div class="th">Event Number: 2</div>
<b>Licensee:</b> Cancer Center<br></div><b>Event Text</b><div>PATIENT OVEREXPOSURE The following</div>
<div class="grid border" id="en3"><div class="th">Agreement State</div><div class="th">Event Number: 3</div>
<b>Licensee:</b> Acme Radiography<br></div><b>Event Text</b><div>WORKER OVEREXPOSURE The following</div>
<div class="grid border" id="en4"><div class="th">Agreement State</div><div class="th">Event Number: 4</div>
<b>Licensee:</b> Hotel<br></div><b>Event Text</b><div>LOST EXIT SIGN The following</div>'''


class OfficialTests(unittest.TestCase):
    def test_nrc_keeps_plants_and_worker_exposure_only(self):
        items = official.parse_nrc(NRC, "https://nrc.test/d", NOW, str, NOW.isoformat())
        self.assertEqual([i["title"].split(":")[0] for i in items], ["Waterford", "Acme Radiography"])

    def test_onr_month_comes_from_the_address(self):
        page = '<a href="/news/all-news/2026/12/notice-served">ONR serves improvement notice on site</a>'
        self.assertEqual(official.parse_onr_list(page)[0][2].month, 12)
        stamp, _ = official.parse_onr_article("<main><p>18 December 2026</p></main>", datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(stamp.day, 18)

    def test_unreadable_pages_are_marked_failed(self):
        _, counts = official.collect(str, now=NOW, get=lambda url: "<html></html>")
        self.assertEqual((counts["IAEA NEWS"]["failed"], counts["ONR 소식"]["failed"]), (1, 1))


class LeakTests(unittest.TestCase):
    def test_data_leaks_are_not_leaks(self):
        """첫 회차에 한수원 개인정보 유출 기사 8건이 원자력안전으로 들어왔다(2026-12-24)."""
        for title in ("한수원 해킹… 직원 1만7000명 정보 유출", "산업기술 유출 징벌적 손해배상 10배"):
            self.assertFalse(lane.prefilter({"title": title})["passed"], title)
        for title in ("월성원전 냉각수 유출", "공장 화학물질 유출로 작업자 부상"):
            self.assertTrue(lane.prefilter({"title": title})["passed"], title)


class WiringTests(unittest.TestCase):
    def test_brief_run_never_calls_the_lane(self):
        text = (ROOT / ".github/workflows/daily-brief.yml").read_text(encoding="utf-8")
        self.assertIn("SAFETY_LANE: 'off'\n        run: python news_bot.py", text)

    def test_crawl_commits_the_lane_files(self):
        text = (ROOT / ".github/workflows/crawl.yml").read_text(encoding="utf-8")
        self.assertIn("git add safety_archive/", text)
        self.assertIn("git add safety_state.json", text)

    def test_overrides(self):
        path = Path(tempfile.mkdtemp()) / "o.json"
        path.write_text(json.dumps({"entries": [
            {"id": "1", "kind": "safety_add", "url": "javascript:x"}, {"id": "2", "kind": "safety_add", "url": "https://a.b/c"},
            {"id": "3", "kind": "safety_exclude", "hashes": ["h"], "enabled": False},
            {"id": "4", "kind": "safety_edit", "hashes": ["k"], "field": "both"}]}), encoding="utf-8")
        self.assertEqual([a["url"] for a in admin_overrides.safety_adds(path)], ["https://a.b/c"])
        fixes = admin_overrides.safety_corrections(path)
        self.assertEqual((fixes["exclude"], fixes["edit"]), (set(), {"k": {"field": "both"}}))


if __name__ == "__main__":
    unittest.main()
