"""안전 탭 화면 자료(safety_web)와 수집 중단 신호."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import operational_monitoring as monitor
import safety_pipeline as pipeline
import safety_web as web

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc)
NONE = {"exclude": set(), "edit": {}, "join": [], "split": []}


def row(digest, key="", day="2026-12-20", **extra):
    base = {"hash": digest, "title": f"제목 {digest}", "title_kr": f"제목 {digest}", "publisher": f"매체{digest}",
            "url": f"https://x.test/{digest}", "pub": f"{day}T01:00:00+00:00", "collected_at": f"{day}T01:00:00+00:00",
            "zone": "industry", "field": "industrial", "region": "domestic", "country": "한국", "accident_type": "fall",
            "work_type": "", "place": "", "operator": "", "contractor": "", "deaths": None, "injuries": None, "cause": "",
            "cause_status": "unknown", "phase": "occurrence", "event_date": "", "event_key": key or f"사건 {digest}",
            "article_type": "report", "confidence": "high", "check_point": "", "summary": "", "judge": "test"}
    return {**base, **extra}


def build(rows, **fixes):
    return web.build_payload(rows, now=NOW, fixes={**NONE, **fixes})


class GroupingTests(unittest.TestCase):
    def test_same_name_joins_within_180_days_only(self):
        self.assertEqual(1, len(web.group_rows([row("a", "아산 추락", "2026-06-01"), row("b", "아산 추락", "2026-11-20")])))
        self.assertEqual(2, len(web.group_rows([row("a", "아산 추락", "2026-05-01"), row("b", "아산 추락", "2026-12-20")])))

    def test_longer_spelling_of_the_same_name_joins(self):
        a, b = row("a", "가시와자키 원전 작업자 사망", "2026-11-25"), row("b", "가시와자키 가리와 원전 작업자 사망", "2026-12-23")
        self.assertEqual(1, len(web.group_rows([a, b])))
        self.assertEqual(2, len(web.group_rows([row("a", "아산 추락", "2026-12-20"), row("b", "아산 신축 공장 추락", "2026-12-20")])))

    def test_policy_names_are_broad_so_the_window_is_short(self):
        rows = [row("a", "중대재해처벌법 개정", "2026-11-01", zone="policy"), row("b", "중대재해처벌법 개정", "2026-12-01", zone="policy")]
        self.assertEqual(2, len(web.group_rows(rows)))

    def test_date_place_and_company_must_all_match(self):
        facts = {"event_date": "2026-12-19", "place": "창원", "operator": "두산"}
        self.assertEqual(1, len(web.group_rows([row("a", **facts), row("b", **facts)])))
        self.assertEqual(2, len(web.group_rows([row("a", **facts), row("b", **{**facts, "operator": ""})])))

    def test_similar_titles_are_not_a_reason_to_join(self):
        rows = [row("a", title_kr="60대 작업자 추락해 숨져"), row("b", title_kr="50대 작업자 추락해 숨져")]
        self.assertEqual(2, len(web.group_rows(rows)))


class CorrectionTests(unittest.TestCase):
    ROWS = [row("a", "가"), row("b", "가", "2026-12-21"), row("c", "다")]

    def test_exclude_takes_the_whole_event_and_its_later_articles(self):
        payload = build(self.ROWS, exclude={"a"})
        self.assertEqual(["다"], [i["event_key"] for i in payload["issues"]])

    def test_edit_changes_field_and_zone_for_the_event(self):
        issue = next(i for i in build(self.ROWS, edit={"b": {"field": "nuclear", "zone": "nuclear"}})["issues"] if i["event_key"] == "가")
        self.assertEqual(("nuclear", "nuclear", True), (issue["field"], issue["zone"], issue["edited"]))
        ignored = next(i for i in build(self.ROWS, edit={"b": {"zone": "엉뚱"}})["issues"] if i["event_key"] == "가")
        self.assertEqual("industry", ignored["zone"])

    def test_join_split_and_undo(self):
        self.assertEqual(1, len(build(self.ROWS, join=[("a", "c")])["issues"]))
        self.assertEqual(3, len(build(self.ROWS, split=[{"b"}])["issues"]))
        self.assertEqual(2, len(build(self.ROWS)["issues"]))


class IssueTests(unittest.TestCase):
    def test_changed_toll_keeps_the_previous_value(self):
        rows = [row("a", "폭발", "2026-12-18", deaths=1), row("b", "폭발", "2026-12-20", deaths=3), row("c", "폭발", "2026-12-20", deaths=3)]
        issue = build(rows)["issues"][0]
        self.assertEqual(3, issue["deaths"])
        self.assertEqual([("deaths", 1, 3)], [(c["field"], c["before"], c["after"]) for c in issue["corrections"]])

    def test_one_outlet_alone_does_not_make_a_correction(self):
        rows = [row("a", "폭발", "2026-12-18", deaths=1), row("b", "폭발", "2026-12-20", deaths=7)]
        issue = build(rows)["issues"][0]
        self.assertEqual((1, []), (issue["deaths"], issue["corrections"]))

    def test_zone_order_is_fixed_and_deaths_come_first_inside(self):
        rows = [row("a", zone="industry", deaths=20), row("b", zone="nuclear"), row("c", zone="industry", deaths=1), row("d", zone="policy")]
        payload = build(rows)
        ids = {i["issue_id"]: i["event_key"][-1] for i in payload["issues"]}
        self.assertEqual(["b", "a", "c", "d"], [ids[i] for i in payload["rounds"][0]["issue_ids"]])

    def test_korean_headline_wins_over_a_louder_foreign_one(self):
        rows = [row("a", "염소", title_kr="Chlorine leak", judge="inherited"), row("b", "염소", title_kr="염소가스 누출로 10명 병원 이송")]
        self.assertEqual("염소가스 누출로 10명 병원 이송", build(rows)["issues"][0]["title"])

    def test_headline_with_a_stale_toll_gives_way(self):
        rows = [row("a", "폭발", title_kr="공장 폭발로 11명 사망", deaths=20), row("b", "폭발", "2026-12-21", title_kr="공장 폭발 사망자 20명으로", judge="inherited")]
        self.assertEqual("공장 폭발 사망자 20명으로", build(rows)["issues"][0]["title"])

    def test_evidence_list_is_trimmed_but_counts_are_not(self):
        rows = [row(f"h{i:02d}", "큰 사건") for i in range(30)]
        issue = build(rows)["issues"][0]
        self.assertEqual((30, 1 + web.EVIDENCE_LIMIT), (issue["article_count"], len(issue["related_articles"])))

    def test_admin_payload_carries_what_the_console_edits(self):
        console = web.admin_payload(build(CorrectionTests.ROWS))
        self.assertEqual({"a", "b", "c"}, {a["hash"] for i in console["issues"] for a in i["articles"]})


class LaneSignalTests(unittest.TestCase):
    def state(self, **run):
        return {"runs": [{"at": (NOW - timedelta(minutes=10)).isoformat(), "judged": 5, "failed": 0, **run}],
                "feeds_seen": {"NRC": NOW.isoformat()}}

    def signals(self, state):
        return monitor.safety_lane_signals(state, now=NOW, observation_id="crawl:1")

    def test_a_healthy_run_is_silent(self):
        self.assertEqual([], self.signals(self.state()))
        self.assertEqual([], self.signals(self.state(judged=0)), "새 기사가 없는 회차는 고장이 아니다")

    def test_missing_or_stuck_runs_alert_after_two(self):
        for state in ({}, None, self.state(at=(NOW - timedelta(hours=4)).isoformat()), self.state(judged=0, failed=20)):
            signal, = self.signals(state)
            self.assertEqual(("safety:lane-stopped", 2, monitor.DELIVERY_IMMEDIATE),
                             (signal.key, signal.min_occurrences, signal.normalized().delivery))
            self.assertTrue(signal.impact and signal.action)

    def test_a_silent_feed_goes_to_the_daily_digest(self):
        state = self.state()
        state["feeds_seen"]["ONR"] = (NOW - timedelta(days=3, hours=1)).isoformat()
        signal, = self.signals(state)
        self.assertEqual(("safety:feeds-silent", monitor.DELIVERY_DIGEST), (signal.key, signal.normalized().delivery))
        self.assertIn("ONR", signal.detail)


class HoldTests(unittest.TestCase):
    def test_judging_waits_only_inside_the_window(self):
        window = "2026-12-24T03:30+09:00/2026-12-24T07:30+09:00"
        at = lambda text: datetime.fromisoformat(text)  # noqa: E731
        self.assertTrue(pipeline.held(at("2026-12-24T06:37:00+09:00"), window))
        self.assertFalse(pipeline.held(at("2026-12-24T00:37:00+09:00"), window))
        self.assertFalse(pipeline.held(at("2026-12-24T07:30:00+09:00"), window))
        for empty in ("", "on", "2026-12-24"):
            self.assertFalse(pipeline.held(at("2026-12-24T06:37:00+09:00"), empty))


class WiringTests(unittest.TestCase):
    def test_build_and_console_ship_the_payload(self):
        src = (ROOT / "web/build_data.py").read_text(encoding="utf-8")
        self.assertIn('("safety_issues.json", safety_payload)', src)
        self.assertIn('("safety.json", safety_web.admin_payload(safety_payload))', src)

    def test_safety_menu_holds_both_tabs(self):
        app = (ROOT / "web/public/app.js").read_text(encoding="utf-8")
        html = (ROOT / "web/public/index.html").read_text(encoding="utf-8")
        self.assertIn('loadJSON("safety_issues.json").catch(() => null)', app)
        self.assertIn('if (view === "safety" && !sfReady()) view = dlReady() ? "deliberation" : "news";', app)
        self.assertIn('data-view="safety" aria-pressed="false" hidden>안전</button>', html)
        self.assertEqual(2, html.count('class="safety-tabs segmented"'))
        self.assertIn('data-scope="safety"', html)

    def test_archive_rows_use_known_zones(self):
        for path in (ROOT / "safety_archive").glob("*.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                self.assertIn(json.loads(line)["zone"], web.lane.ZONES)


if __name__ == "__main__":
    unittest.main()
