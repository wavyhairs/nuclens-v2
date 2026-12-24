"""안전 전용 사이트(V3) 만들기 — tools/build_v3_site.py 와 배포 워크플로의 약속."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools import build_v3_site as v3

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web/public/index.html").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github/workflows/deploy-v3.yml").read_text(encoding="utf-8")


class IndexTests(unittest.TestCase):
    def test_index_is_stamped_and_reads_v2_data(self):
        page = v3.render_index(INDEX, site_url="https://safety.example/", data_origin="https://data.example/")
        self.assertIn('data-edition="safety"', page)
        self.assertIn('<meta name="nuclens-data-origin" content="https://data.example">', page)
        self.assertIn('<link rel="canonical" href="https://safety.example/">', page)
        self.assertNotIn("nuclens-safety-site", page)
        self.assertNotIn("nuclens-v2.pages.dev", page)
        self.assertNotIn("이슈 트래커", page)

    def test_menu_has_only_safety_and_search(self):
        page = v3.render_index(INDEX)
        for marker in ('id="mainTabs"', 'id="mobileTabs"'):
            nav = page.split(marker, 1)[1].split("</nav>", 1)[0]
            self.assertEqual(["safety", "search"], [part.split('"', 1)[0] for part in nav.split('data-view="')[1:]])

    def test_changed_v2_markup_stops_the_build(self):
        with self.assertRaises(RuntimeError):
            v3.render_index(INDEX.replace('id="sfLede"', 'id="sfLead"'))


class BuildTests(unittest.TestCase):
    def test_folder_holds_screen_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = v3.build(Path(tmp) / "site")
            v3.build(out)   # 다시 만들어도 된다
            names = {path.name for path in out.iterdir()}
            self.assertLessEqual({"index.html", "app.js", "style.css", "404.html", "fonts", "manifest.webmanifest"}, names)
            self.assertFalse({"data", "admin", "cards", "sw.js", "issue", "brief"} & names)
            self.assertEqual(v3.NAME, json.loads((out / "manifest.webmanifest").read_text(encoding="utf-8"))["short_name"])

    def test_does_not_delete_a_folder_it_did_not_make(self):
        with tempfile.TemporaryDirectory() as tmp:
            keep = Path(tmp) / "keep.txt"
            keep.write_text("x", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                v3.build(Path(tmp))
            self.assertTrue(keep.exists())


class SwitchTests(unittest.TestCase):
    def test_v2_keeps_safety_until_the_address_is_filled(self):
        self.assertRegex(INDEX, r'<meta name="nuclens-safety-site" content="(https://[^"/]+)?">')

    def test_deploy_runs_away_from_the_admin_functions(self):
        # wrangler 는 실행한 폴더의 functions/ 를 함께 올린다. 저장소 뿌리에서 올리면 운영 콘솔이 V3 에도 생긴다.
        self.assertIn("working-directory: web/_v3", WORKFLOW)
        self.assertIn("node web/tests/v3_dom.mjs", WORKFLOW)
        self.assertNotIn("schedule:", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
