"""안전 탭 사건 설명(safety_digest) — 근거 대조, 갱신 시점, 화면 자료."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import admin_overrides
import safety_digest as digest
import safety_web as web
from tests.test_safety_web import NONE, ROOT, row

NOW = datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc)


def read(body, date="2026-12-22", publisher="가", title="제목"):
    return {"hash": body[:4], "publisher": publisher, "date": date, "title": title, "body": body}


def normal(item, *articles):
    return digest.normalize(item, list(articles), today="2026-12-24")


class GroundingTests(unittest.TestCase):
    def ok(self, sentence, source, dates=()):
        return digest.grounded(sentence, digest.number_set(source, dates), source)

    def test_number_forms_that_mean_the_same_pass(self):
        for sentence, source in [
            ("과태료 5억 8,100만 원을 부과했다.", "과태료 5억8100만원"), ("1,770명이 다쳤다.", "injured more than 1,770 people"),
            ("유리 무게는 1.3톤이었다.", "ガラス１９枚、約１・３トン"), ("작업자 2명이 숨졌다.", "작업자 두 명이 숨졌다"),
            ("출력이 1.7%로 줄었다.", "출력이 1. 7%까지 줄었다"), ("30대 작업자가 숨졌다.", "38歳の男性"),
            ("12월 12일에 폭발했다.", "Early Saturday, December 12, explosions"), ("3명이 숨졌다.", "Three workers died"),
            ("오전 11시 30분에 났다.", "２２日午前１１時半ごろ"), ("6,000만 유로를 지원했다.", "60 million euros")]:
            self.assertTrue(self.ok(sentence, source), sentence)

    def test_numbers_absent_from_the_source_fail(self):
        self.assertFalse(self.ok("작업자 4명이 숨졌다.", "작업자 3명이 숨졌다"))
        self.assertFalse(self.ok("50대 작업자가 숨졌다.", "38세 작업자"))

    def test_report_date_supplies_the_month(self):
        self.assertTrue(self.ok("12월 22일 정지했다.", "22일 정지했다", ["2026-12-22"]))

    def test_dates_told_in_other_words_count(self):
        for sentence, source, day in [
            ("2025년 12월 11일에 붕괴했다.", "지난해 12월 11일 붕괴했다", "2026-12-12"), ("11월 26일 논의했다.", "전날 소위에서 논의했다", "2026-11-27"),
            ("12월 7일 저녁 멈췄다.", "stopped on Monday evening", "2026-12-08"), ("작업자 15명이 노출됐다.", "Fifteen workers were exposed", "2026-12-08"),
            ("경유 2,500리터가 샜다.", "2 500 litres de gazole", "2026-12-08"), ("오후 2시 52분께 불이 났다.", "14시 52분 화재", "2026-12-08"),
            ("10월 29일 전북 정읍에서 피폭됐다.", "10 월 29 일 정읍", "2026-12-17")]:
            self.assertTrue(self.ok(sentence, source, [day]), sentence)
        self.assertFalse(self.ok("12월 9일에 멈췄다.", "stopped on Monday evening", ["2026-12-08"]))

    def test_joined_events_keep_the_fuller_description(self):
        """두 사건이 합쳐지면 나중에 쓴 한 건짜리가 아니라 기사를 더 많이 본 설명을 쓴다."""
        full = {"kind": "digest", "status": "ok", "at": "2026-12-23T16:25:13+00:00", "seen": ["a"], "read": [{"hash": "a"}, {"hash": "b"}, {"hash": "c"}]}
        thin = {"kind": "digest", "status": "ok", "at": "2026-12-23T16:34:54+00:00", "seen": ["d"], "read": [{"hash": "d"}]}
        again = {**full, "at": "2026-12-23T17:00:00+00:00"}
        self.assertIs(digest.Store([full, thin]).find("abcd"), full)
        self.assertIs(digest.Store([full, thin, again]).find("abcd"), again)
        self.assertIs(digest.Store([full, thin]).find("d"), thin)
        # 합친 뒤 새로 쓴 설명은 본문을 적게 읽었어도 이긴다(직접 판정한 기사를 모두 보았다).
        fresh = {**thin, "at": "2026-12-24T12:00:00+00:00", "seen": ["a", "d"]}
        self.assertIs(digest.Store([full, thin, fresh]).find("abcd"), fresh)

    def test_month_and_day_are_checked_together(self):
        """12월 기사의 「지난달 20일」을 「10월 20일」로 쓴 오류 — 10과 20은 따로따로는 출처에 있었다."""
        article = read("지난달 20일 추락했다. 10월 준공 예정이었다. 22일 압수수색했다", "2026-12-22")
        out = normal({"story": ["10월 20일 추락했다.", "11월 20일 추락했다.", "12월 22일 압수수색했다."],
                      "progress": [{"date": "2026-10-20", "text": "추락했다."}, {"date": "2026-11-20", "text": "추락했다."}]}, article)
        self.assertEqual((out["story"], [p["date"] for p in out["progress"]]), (["11월 20일 추락했다.", "12월 22일 압수수색했다."], ["2026-11-20"]))
        for source, day, pair in [("December 12 blast", "2026-12-13", (12, 12)), ("le 9 octobre 2026", "2026-11-30", (10, 9)),
                                  ("２２日午前", "2026-11-25", (11, 22)), ("on Saturday", "2026-12-14", (12, 12)), ("2026. 11. 4. 전부개정", "2026-12-03", (11, 4)),
                                  ("on the 26th of last month", "2026-12-02", (11, 26)), ("30일 사고", "2026-12-02", (11, 30))]:
            self.assertIn(pair, digest.date_pairs(source, day), source)

    def test_relative_days_need_the_same_words_in_the_source(self):
        """시험에서 나온 오류 — 수출 예정일이 폭발 이틀 뒤인데 「이틀 전」이라고 썼다."""
        source = "the explosion occurred two days before 16 metric tons of explosives were scheduled for export"
        self.assertFalse(self.ok("사고 이틀 전 폭발물 16톤의 수출이 계획돼 있었다.", source))
        self.assertTrue(self.ok("회사는 나흘 뒤인 18일 보고했다.", "사고 발생 나흘 뒤인 18일 보고했다"))


class NormalizeTests(unittest.TestCase):
    def test_only_supported_sentences_survive(self):
        out = normal({"story": ["22일 펌프가 멈췄다.", "출력이 9%로 줄었다."], "lede": "펌프가 멈췄다."}, read("22일 펌프가 멈췄다"))
        self.assertEqual((out["story"], out["dropped"]), (["22일 펌프가 멈췄다."], ["출력이 9%로 줄었다."]))
        self.assertIsNone(normal({"story": ["출력이 9%로 줄었다."]}, read("22일 펌프가 멈췄다")))

    def test_single_article_has_no_roundup(self):
        out = normal({"story": ["펌프가 멈췄다."], "extra": [{"text": "정비를 마친 뒤였다.", "src": [1]}]}, read("펌프가 멈췄다"))
        self.assertEqual(out["extra"], [])

    def test_extra_must_be_new_and_match_its_own_source(self):
        a, b = read("지게차가 선반을 쳐 무너졌다"), read("부상자는 3명이다", publisher="나")
        out = normal({"story": ["지게차가 선반을 쳐 선반이 무너졌다."], "extra": [
            {"text": "지게차가 선반을 쳐 무너졌다.", "src": [1]}, {"text": "부상자는 3명이다.", "src": [1]},
            {"text": "부상자는 3명이다.", "src": [2]}, {"text": "출처가 없는 말이다.", "src": []}]}, a, b)
        self.assertEqual(out["extra"], [{"text": "부상자는 3명이다.", "src": [2]}])

    def test_growing_tolls_are_not_disagreements(self):
        toll = {"what": "사망자 수", "values": [{"text": "11명", "src": [1]}, {"text": "20명", "src": [2]}]}
        body = {"story": ["공장이 폭발했다."], "differs": [toll]}
        self.assertEqual(normal(body, read("11명 사망", "2026-12-12"), read("20명 사망", "2026-12-22"))["differs"], [])
        self.assertEqual(len(normal(body, read("11명 사망"), read("20명 사망"))["differs"]), 1)
        height = {"what": "추락 높이", "values": [{"text": "5m", "src": [1]}, {"text": "5m", "src": [2]}]}
        self.assertEqual(normal({**body, "differs": [height]}, read("5m 추락"), read("5m 아래로"))["differs"], [])

    def test_values_of_different_things_are_not_disagreements(self):
        glass = {"what": "유리 무게", "values": [{"text": "19장, 약 1.3톤", "src": [1]}, {"text": "1장당 약 70kg", "src": [2]}]}
        self.assertEqual(normal({"story": ["유리가 넘어졌다."], "differs": [glass]}, read("19장 1.3톤"), read("1장당 70kg"))["differs"], [])

    def test_style_is_unified(self):
        self.assertEqual(digest.plain_style("멈췄습니다. 있습니다. 없습니다. 사례입니다. 조사를 받습니다."), "멈췄다. 있다. 없다. 사례이다. 조사를 받습니다.")

    def test_progress_dates_must_be_real_past_and_supported(self):
        entries = [{"date": d, "text": "작업을 멈췄다.", "src": [1]} for d in ("2026-07-XX", "2026-12-20", "2026-11-03", "2027-01-20", "2026-11")]
        out = normal({"story": ["작업을 멈췄다."], "progress": entries}, read("11월 3일 작업을 멈췄다"))
        self.assertEqual([p["date"] for p in out["progress"]], ["2026-11", "2026-11-03"])

    def test_names_are_removed(self):
        self.assertEqual(digest.clean("회사는 조민수 사장을 선임했다."), "회사는 사장을 선임했다.")
        self.assertEqual(digest.clean("노동부는 이해욱 DL그룹 회장 논란을 조사했다."), "노동부는 DL그룹 회장 논란을 조사했다.")
        self.assertEqual(digest.clean("이번에 현대건설 대표가 사과했다."), "이번에 현대건설 대표가 사과했다.")
        self.assertEqual(digest.clean("하청사 대표와 조선소 소장이 사과했다."), "하청사 대표와 조선소 소장이 사과했다.")

    def test_foreign_articles_get_korean_lines(self):
        out = normal({"story": ["펌프가 멈췄다."], "articles": [{"n": 1, "title_kr": "펌프 정지", "line": "펌프가 멈췄다."},
                                                          {"n": 2, "title_kr": "국내 기사", "line": "펌프가 멈췄다."}]},
                     read("pump stopped", title="Pump leak"), read("펌프가 멈췄다", title="펌프 정지"))
        self.assertEqual([a["n"] for a in out["articles"]], [1])


class RunTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.rows = [row("a", "펌프 정지", "2026-12-20"), row("b", "펌프 정지", "2026-12-21", title="Pump stops", title_kr="Pump stops")]
        self.calls = 0

    def fetch(self, targets, max_fetch=0):
        return {t["hash"]: "20일 펌프가 멈췄다" for t in targets if t["hash"] not in getattr(self, "blocked", ())}, {}

    def call(self, system, user):
        self.calls += 1
        if system == digest.TITLE_PROMPT:
            return {"items": [{"idx": i, "title_kr": "펌프 정지"} for i in range(user.count("[") )]}
        return {"items": [{"idx": i, "story": ["20일 펌프가 멈췄다."], "lede": "펌프가 멈췄다."} for i in range(user.count("=== 사건"))]}

    def go(self, now=NOW, **extra):
        return digest.run(max_requests=5, body_fetcher=self.fetch, call=self.call, now=now, directory=self.dir, rows=self.rows, **extra)

    def test_writes_once_and_translates_titles(self):
        stats = self.go()
        self.assertEqual((stats["written"], stats["titles"], stats["requests"]), (1, 1, 2))
        self.assertEqual(self.go(now=NOW + timedelta(hours=3))["requests"], 0)
        payload = web.build_payload(self.rows, now=NOW, fixes=NONE, digests=digest.load(self.dir))
        issue = payload["issues"][0]
        self.assertEqual((issue["summary"], issue["digest"]["story"]), ("펌프가 멈췄다.", ["20일 펌프가 멈췄다."]))
        foreign = next(a for a in issue["related_articles"] if a["hash"] == "b")
        self.assertEqual((foreign["title_kr"], foreign["original_title"], foreign["untranslated"]), ("펌프 정지", "Pump stops", False))
        self.assertNotIn("20일 펌프가 멈췄다\"", (self.dir / "2026-12.jsonl").read_text(encoding="utf-8"))  # 본문은 남기지 않는다

    def test_follow_up_waits_a_day_unless_the_toll_changes(self):
        self.go()
        self.rows.append(row("c", "펌프 정지", "2026-12-22"))
        self.assertEqual(self.go(now=NOW + timedelta(hours=3))["written"], 0)
        self.rows.append(row("d", "펌프 정지", "2026-12-22", deaths=1))
        self.assertEqual(self.go(now=NOW + timedelta(hours=3))["written"], 1)

    def test_unreadable_event_is_marked_and_retried_later(self):
        self.blocked = {"a", "b"}
        self.assertEqual(self.go()["no_body"], 1)
        payload = web.build_payload(self.rows, now=NOW, fixes=NONE, digests=digest.load(self.dir))
        self.assertEqual(payload["issues"][0]["digest"], {"status": "no_body"})
        self.assertEqual(self.go(now=NOW + timedelta(hours=3))["todo"], 0)
        self.assertEqual(self.go(now=NOW + timedelta(hours=21))["todo"], 1)

    def test_spare_articles_are_tried_when_the_first_picks_fail(self):
        self.rows = [row(f"n{i:02}", "펌프 정지", "2026-12-20") for i in range(12)]
        self.blocked = {r["hash"] for r in digest.pick_articles(self.rows)}
        self.assertEqual((self.go()["written"], len(digest.load(self.dir).find(r["hash"] for r in self.rows)["read"])), (1, 4))

    def test_budget_stops_everything(self):
        self.assertEqual((self.go(spend=lambda: False)["requests"], self.calls), (0, 0))

    def test_long_waiting_events_get_a_turn_every_run(self):
        """최근 사건이 계속 들어와도 오래 밀린 사건이 회차마다 처리된다(2026-12-24 11월 사건들이 뒤에 묶여 있었다)."""
        days = [(datetime(2026, 12, 22) - timedelta(days=n)).date().isoformat() for n in range(12)]
        groups = [[row(f"e{n:02}", f"사건 {n}", day)] for n, day in enumerate(days)]
        order = [g[0]["hash"] for g in digest.plan(groups, digest.Store([]), NOW)]
        self.assertEqual(order, ["e00", "e11", "e01", "e02", "e03", "e10", "e04", "e05", "e06", "e09", "e07", "e08"])
        # 이미 설명이 있고 다시 쓸 차례인 사건은 오래 기다린 몫을 차지하지 않는다.
        old = {"kind": "digest", "status": "ok", "v": digest.VERSION - 1, "at": "2026-12-12T00:00:00+00:00", "seen": ["e11"], "read": [{"hash": "e11"}]}
        self.assertEqual([g[0]["hash"] for g in digest.plan(groups, digest.Store([old]), NOW)][:3], ["e00", "e10", "e01"])
        self.assertEqual(len(digest.plan(groups, digest.Store([old]), NOW)), 12)

    def test_one_request_always_reaches_the_long_waiting_slot(self):
        self.assertLessEqual(digest.READ_LIMIT * 2, digest.ARTICLES_PER_CALL)
        big = [[row(f"{n}-{i}", f"사건 {n}", "2026-12-20", publisher=f"매체{i}") for i in range(12)] for n in range(3)]
        self.assertGreaterEqual(digest.take_chunk(big), 2)

    def test_split_event_drops_the_mixed_digest(self):
        self.go()
        store = digest.load(self.dir)
        self.assertIsNotNone(store.find(["a", "b", "z"]))
        self.assertIsNone(store.find(["a"]))

    def test_admin_can_edit_or_hide(self):
        self.go()
        store = digest.load(self.dir)
        build = lambda text: web.build_payload(self.rows, now=NOW, fixes={**NONE, "text": {"a": text}}, digests=store)["issues"][0]  # noqa: E731
        self.assertIsNone(build({"hide": True})["digest"])
        fixed = build({"story": "고친 글"})["digest"]
        self.assertEqual((fixed["story"], fixed["edited"], fixed["progress"]), (["고친 글"], True, []))


class WiringTests(unittest.TestCase):
    def test_crawl_commits_digests_with_union_merge(self):
        self.assertIn("git add safety_digests/", (ROOT / ".github/workflows/crawl.yml").read_text(encoding="utf-8"))
        self.assertIn("safety_digests/*.jsonl merge=union", (ROOT / ".gitattributes").read_text(encoding="utf-8"))

    def test_console_kind_is_accepted_on_both_sides(self):
        self.assertIn('"safety_text"', (ROOT / "functions/admin/api/overrides.js").read_text(encoding="utf-8"))
        path = Path(tempfile.mkdtemp()) / "o.json"
        path.write_text(json.dumps({"entries": [{"id": "1", "kind": "safety_text", "hashes": ["h"], "hide": True},
                                                {"id": "2", "kind": "safety_text", "hashes": ["k"], "story": "글"}]}), encoding="utf-8")
        self.assertEqual(admin_overrides.safety_corrections(path)["text"], {"h": {"hide": True}, "k": {"story": "글"}})

    def test_limits_leave_the_briefing_its_share(self):
        """레인을 뺀 하루 사용량은 많은 날 211회(2026-12-21), 무료 한도는 모델당 500회다."""
        import safety_pipeline as pipe
        self.assertLessEqual(pipe.DAILY_REQUESTS + 211, 500 * 0.7)
        self.assertGreaterEqual(digest.RESERVE, 25)  # 하루 새 기사 약 190건을 판정할 몫
        self.assertIn("SAFETY_LANE: 'off'", (ROOT / ".github/workflows/daily-brief.yml").read_text(encoding="utf-8"))

    def test_waiting_note_does_not_promise_the_next_run(self):
        text = (ROOT / "web/public/app.js").read_bytes().decode("utf-8")
        self.assertIn("기사 본문 정리는 대기 중이며, 차례로 채웁니다.", text)
        self.assertNotIn("다음 수집 때 순서대로 채웁니다", text)

    def test_inner_tabs_have_a_click_handler(self):
        """「안전」 안의 공론화 탭이 눌리지 않던 고장(2026-12-24)."""
        text = (ROOT / "web/public/app.js").read_bytes().decode("utf-8")
        self.assertIn('querySelectorAll(".safety-tabs").forEach(tabs => tabs.addEventListener("click", viewHandler))', text)


if __name__ == "__main__":
    unittest.main()
