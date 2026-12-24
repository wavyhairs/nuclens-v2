"""안전 전용 사이트(Nuclens V3)의 업로드 폴더를 만든다.

V3 는 이 저장소의 화면 코드를 그대로 쓰는 **다른 판**이다. 자료는 싣지 않는다 — 화면이 V2 주소의
/data 를 읽으므로 V2 가 갱신되면 V3 도 최신이 되고, V3 는 화면 코드가 바뀔 때만 다시 올리면 된다.

하는 일은 둘이다.
  1. web/public 의 화면 파일을 복사한다. 자료·카드뉴스·운영 콘솔·푸시 서비스워커는 뺀다.
  2. index.html 에 data-edition="safety" 와 자료 주소를 찍고, 메뉴와 문구를 안전용으로 바꾼다.
     바꿀 자리가 정확히 한 번 나오지 않으면 멈춘다 — V2 화면을 고치다 어긋난 V3 가 조용히 나가지 않게.

    python tools/build_v3_site.py --out web/_v3
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"
DATA_ORIGIN = "https://nuclens-v2.pages.dev"
SITE_URL = "https://nuclens-v3.pages.dev"

FILES = ("app.js", "style.css", "404.html", "_headers", "robots.txt", "favicon.svg", "logo-mark.svg",
         "apple-touch-icon.png", "icon-192.png", "icon-512.png", "og-image.png")
DIRS = ("fonts",)

NAME = "Nuclens 안전"
TITLE = "Nuclens 안전 · 산업·원자력안전 소식"
TAGLINE = "국내외 원전 사고와 산업재해, 안전 제도 소식을 3시간마다 모읍니다."

MAIN_TABS = """<nav class="main-tabs" id="mainTabs" aria-label="주요 화면">
      <button class="main-tab active" data-view="safety" aria-pressed="true">안전 소식</button>
      <button class="main-tab" data-view="search" aria-pressed="false">탐색</button>
    </nav>"""
MOBILE_TABS = """<nav id="mobileTabs" class="mobile-tabs" aria-label="모바일 주요 화면">
  <button class="active" type="button" data-view="safety" aria-pressed="true"><span>안전 소식</span></button>
  <button type="button" data-view="search" aria-pressed="false"><span>탐색</span></button>
</nav>"""


def _once(page: str, old: str, new: str) -> str:
    found = page.count(old)
    if found != 1:
        raise RuntimeError(f"index.html 에서 한 번 나와야 할 자리가 {found}번 나옵니다: {old[:80]}")
    return page.replace(old, new)


def _block(page: str, pattern: str, new: str) -> str:
    page, found = re.subn(pattern, lambda _: new, page, flags=re.S)
    if found != 1:
        raise RuntimeError(f"index.html 에서 한 번 나와야 할 구역이 {found}번 나옵니다: {pattern}")
    return page


def render_index(page: str, *, site_url: str = SITE_URL, data_origin: str = DATA_ORIGIN) -> str:
    site_url, data_origin = site_url.rstrip("/"), data_origin.rstrip("/")
    page = _once(page, '<html lang="ko">', '<html lang="ko" data-edition="safety">')
    page = _block(page, r'<meta name="nuclens-safety-site" content="[^"]*">',
                  f'<meta name="nuclens-data-origin" content="{data_origin}">')
    page = _once(page, "Nuclens는 원자력 정책·산업 뉴스를 이슈 단위로 연결하고 중요한 변화를 근거와 함께 추적합니다.", TAGLINE)
    page = page.replace("Nuclens · 원자력 정책·산업 이슈 트래커", TITLE)
    page = page.replace('content="원자력 이슈를 연결하고, 변화를 추적합니다."', f'content="{TAGLINE}"')
    page = page.replace("https://nuclens-v2.pages.dev/", f"{site_url}/")
    page = page.replace('content="Nuclens">', f'content="{NAME}">')
    page = _block(page, r'  <link rel="alternate" type="application/rss\+xml"[^>]*>\n', "")
    page = _once(page, 'aria-label="Nuclens 플러스 오늘 브리핑"', 'aria-label="Nuclens 안전 첫 화면"')
    page = _once(page, "<small>원자력 정책·산업 이슈 트래커</small>", "<small>산업·원자력안전 소식</small>")
    page = _once(page, "<span>브리핑을 불러오고 있습니다</span>", "<span>안전 소식을 불러오고 있습니다</span>")
    page = _block(page, r'<nav class="main-tabs" id="mainTabs".*?</nav>', MAIN_TABS)
    page = _block(page, r'<nav id="mobileTabs".*?</nav>', MOBILE_TABS)
    # 자료가 오기 전에도 안전 화면이 서 있게 한다.
    page = _once(page, '<section id="view-news" aria-labelledby="todayTitle">',
                 '<section id="view-news" hidden aria-labelledby="todayTitle">')
    page = _once(page, '<section id="view-safety" hidden aria-labelledby="sfTitle">',
                 '<section id="view-safety" aria-labelledby="sfTitle">')
    page = _once(page, '<p class="today-lede" id="sfLede"></p>',
                 '<p class="today-lede" id="sfLede">안전 소식을 불러오고 있습니다.</p>')
    page = _once(page, 'placeholder="기관, 호기, 주제로 검색"', 'placeholder="발전소, 회사, 사고 유형으로 검색"')
    page = _once(page, '<h2 id="globalSearchTitle">통합 검색</h2>', '<h2 id="globalSearchTitle">안전 소식 검색</h2>')
    page = _once(page, "<span>통합 검색</span><kbd>/</kbd>", "<span>안전 소식 검색</span><kbd>/</kbd>")
    page = _once(page, '<h1 id="savedTitle">저장·팔로우</h1>', '<h1 id="savedTitle">저장한 소식</h1>')
    page = _once(page, "<h2>최근 본 이슈</h2>", "<h2>최근 본 사건</h2>")
    page = _once(page, "<h2>저장한 이슈</h2>", "<h2>저장한 사건</h2>")
    page = _once(page, "<p>원자력 이슈를 연결하고, 변화를 추적합니다.</p>", f"<p>{TAGLINE}</p>")
    page = _once(page, "<p>중복 제거 후 연결된 이슈를 기준으로 표시합니다.</p>",
                 "<p>같은 사고를 다룬 기사는 사건 하나로 묶어 표시합니다.</p>")
    return page


def render_manifest(text: str) -> str:
    manifest = json.loads(text)
    manifest.update(name=TITLE, short_name=NAME, description=TAGLINE)
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def build(out: Path, *, public: Path = PUBLIC, site_url: str = SITE_URL, data_origin: str = DATA_ORIGIN) -> Path:
    index = render_index((public / "index.html").read_text(encoding="utf-8"), site_url=site_url, data_origin=data_origin)
    if out.exists():
        if not (out / ".nuclens-v3").exists():
            raise RuntimeError(f"{out} 는 이 도구가 만든 폴더가 아니라서 지우지 않습니다")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / ".nuclens-v3").write_text("", encoding="utf-8")
    for name in FILES:
        shutil.copy2(public / name, out / name)
    for name in DIRS:
        shutil.copytree(public / name, out / name)
    (out / "index.html").write_text(index, encoding="utf-8")
    (out / "manifest.webmanifest").write_text(
        render_manifest((public / "manifest.webmanifest").read_text(encoding="utf-8")), encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "web" / "_v3")
    parser.add_argument("--site-url", default=SITE_URL)
    parser.add_argument("--data-origin", default=DATA_ORIGIN)
    args = parser.parse_args()
    out = build(args.out, site_url=args.site_url, data_origin=args.data_origin)
    files = [path for path in out.rglob("*") if path.is_file()]
    print(f"V3 화면 {len(files)}개 파일 · {sum(path.stat().st_size for path in files) / 1048576:.1f} MiB → {out}")


if __name__ == "__main__":
    main()
