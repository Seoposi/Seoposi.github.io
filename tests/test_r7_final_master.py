#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seoposi r7 최종 완결 마스터 — 13페이지 Snack Paper v1 통합 계약 검증 (배포 트리 자기완결 정적 테스트).

검증 축
  ① 13페이지 실재 · CSS 링크 순서(공통 셸 → 페이지 레이어) · 레이어 교차 로드 0
  ② 라이트 단일 — 13페이지 data-theme/themeToggle/themeBtn 0 · `seoposi_theme` 언급/스크립트 0 (r8: privacy.html 문구 정리)
  ③ 단일 정본 — assets/snack-paper.css 1장 · @font-face 는 셸 1곳뿐 · Seoposi Paper Sans woff2 1개(r8)
  ④ 페이지 레이어 격리 — core6 6페이지 · viral2 2페이지 · stickers 1페이지 · 셸 단독 3페이지(홈·계산기·404) + 보드 인라인 1
  ⑤ 트리 위생 — goldbox_history 0 · llms.txt 정리본 고정 · 로더 가드 고정 · sitemap 48 URL 실재
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# (파일, 기대 CSS 링크 목록) — 13페이지
PAGES = [
    ("index.html", ["assets/snack-paper.css"]),
    ("truedeal-board.html", []),
    ("truedeal-calc.html", ["assets/snack-paper.css"]),
    ("target-prices.html", ["assets/snack-paper.css", "assets/snack-paper-core6.css"]),
    ("404.html", ["/assets/snack-paper.css"]),
    ("about.html", ["assets/snack-paper.css", "assets/snack-paper-core6.css"]),
    ("privacy.html", ["assets/snack-paper.css", "assets/snack-paper-core6.css"]),
    ("terms.html", ["assets/snack-paper.css", "assets/snack-paper-core6.css"]),
    ("contact.html", ["assets/snack-paper.css", "assets/snack-paper-core6.css"]),
    ("saju-2027.html", ["assets/snack-paper.css", "assets/viral2-saju.css"]),
    ("office-escape-2027.html", ["assets/snack-paper.css", "assets/viral2-office-escape.css"]),
    ("en/truedeal-board.html", ["../assets/snack-paper.css", "../assets/snack-paper-core6.css"]),
    ("stickers.html", ["assets/snack-paper.css", "assets/stickers-snack-paper.css"]),
]
SP_GNB_PAGES = [p for p, _ in PAGES if p not in ("index.html", "truedeal-board.html", "truedeal-calc.html")]

LLMS_CLEANED_MD5 = ("3d462c2b4a7b9a12", "5d2875dffeb1f5ef")  # 2027-01-02: KO 보드 v2.0·68문항·50종·갱신일 동기화
LOADER_FIXED_MD5 = ("40f2f7172172d1d0", "771caca3d093fe67")
STICKERS_HTML_MD5 = ("ebedfeba9e5c07ad", "07b722601981e2a0")
STICKERS_CSS_MD5 = ("ee08378c2e902f3c", "f8c4285f16ccb382")
SHELL_CSS_MD5 = ("8c1645edc5867581", "a9a3e9b453fe5277")
FONT_MD5 = ("a3a63dea1243d7b3", "d4533f04db5656f6")
FONT_NAME = "SeoposiPaperSansVariable.woff2"
LOGO_MD5 = ("dc1077a697412028", "952809e0e5687d16")


def digest(pair: tuple[str, str]) -> str:
    return pair[0] + pair[1]


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── ① 13페이지 · CSS 링크 ──────────────────────────────────────────────────
def test_thirteen_pages_exist():
    assert len(PAGES) == 13
    for name, _ in PAGES:
        p = ROOT / name
        assert p.is_file() and p.stat().st_size > 1000, name


@pytest.mark.parametrize("name,links", PAGES)
def test_page_css_links_in_order(name, links):
    h = read(name)
    got = re.findall(r'<link rel="stylesheet" href="([^"]+)"', h)
    assert got == links, (name, got)


def test_layer_reference_sets_are_exact():
    def refs(css_name: str) -> list[str]:
        return sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                      if css_name in p.read_text(encoding="utf-8"))
    assert refs("snack-paper-core6.css") == sorted(
        ["target-prices.html", "about.html", "privacy.html", "terms.html", "contact.html", "en/truedeal-board.html"])
    assert refs("stickers-snack-paper.css") == ["stickers.html"]
    assert refs("viral2-saju.css") == ["saju-2027.html"]
    assert refs("viral2-office-escape.css") == ["office-escape-2027.html"]


def test_no_page_combines_two_page_layers():
    for name, links in PAGES:
        layer_like = [x for x in links if any(k in x for k in ("core6", "viral2", "stickers"))]
        assert len(layer_like) <= 1, (name, links)


# ── ② 라이트 단일 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", [p for p, _ in PAGES])
def test_no_dark_theme_toggle_anywhere(name):
    h = read(name)
    assert "data-theme" not in h
    assert "themeToggle" not in h
    assert "themeBtn" not in h
    assert 'name="theme-color"' in h
    assert "seoposi_theme" not in h


CORE6_AND_STICKERS = ["target-prices.html", "about.html", "privacy.html", "terms.html", "contact.html",
                      "en/truedeal-board.html", "stickers.html"]


@pytest.mark.parametrize("name", CORE6_AND_STICKERS)
def test_snack_paper_pages_use_light_theme_color(name):
    assert 'name="theme-color" content="#F7F8FA"' in read(name)


def test_no_page_mentions_theme_key_as_text():
    # r8: privacy.html 문구 정리까지 끝나 13페이지 어디에도 seoposi_theme 언급 0
    hits = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                  if "seoposi_theme" in p.read_text(encoding="utf-8"))
    assert hits == [], hits


def test_no_script_writes_theme_storage():
    for p in ROOT.rglob("*"):
        if p.suffix not in (".html", ".js") or not p.is_file():
            continue
        t = p.read_text(encoding="utf-8", errors="ignore")
        assert 'localStorage.setItem("seoposi_theme"' not in t, p
        assert "localStorage.setItem('seoposi_theme'" not in t, p
        assert 'getItem("seoposi_theme")' not in t, p
        assert "getItem('seoposi_theme')" not in t, p


# ── ③ 단일 정본 ─────────────────────────────────────────────────────────────
def test_single_shell_canonical_and_font():
    assert md5(ROOT / "assets/snack-paper.css") == digest(SHELL_CSS_MD5)
    assert md5(ROOT / "assets/fonts" / FONT_NAME) == digest(FONT_MD5)
    assert md5(ROOT / "assets/snack-paper-logo.svg") == digest(LOGO_MD5)
    assert sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.woff2")) == ["assets/fonts/" + FONT_NAME]
    assert not (ROOT / "assets/fonts/PretendardVariable.woff2").exists()
    css_files = sorted((ROOT / "assets").glob("*.css"))
    ff = {p.name: p.read_text(encoding="utf-8").count("@font-face{") for p in css_files}
    assert ff == {"brain-traps-dark-v2.css": 0, "brain-traps-snack-paper.css": 1, "snack-paper-core6.css": 0, "snack-paper.css": 1, "stickers-snack-paper.css": 0,
                  "viral2-office-escape.css": 0, "viral2-saju.css": 0}, ff
    for p in css_files:
        # r9: brain-traps-dark-v2.css 는 --dk-* 다크 토큰을 :root 에 선언한다(공통 셸 토큰은 덮지 않음)
        if p.name not in ("snack-paper.css", "brain-traps-dark-v2.css"):
            assert ":root" not in re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S), p.name


def test_snack_paper_shell_single_font_face_local():
    css = read("assets/snack-paper.css")
    assert css.count("@font-face{") == 1
    assert "font-family:'Seoposi Paper Sans'" in css
    assert "url('./fonts/SeoposiPaperSansVariable.woff2')" in css
    assert "Pretendard" not in css
    assert "http://" not in css and "https://" not in css


# ── ④ GNB · 푸터 ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", SP_GNB_PAGES)
def test_sp_gnb_and_sp_footer_on_layer_pages(name):
    h = read(name)
    assert 'class="sp-gnb"' in h and 'class="sp-footer"' in h, name
    assert 'assets/snack-paper-logo.svg' in h or '../assets/snack-paper-logo.svg' in h or '/assets/snack-paper-logo.svg' in h


def test_classic_pages_keep_gnb_and_footer():
    for name in ("index.html", "truedeal-board.html", "truedeal-calc.html"):
        h = read(name)
        assert 'class="gnb"' in h and "<footer" in h, name


# ── ⑤ 트리 위생 ─────────────────────────────────────────────────────────────
def test_goldbox_history_absent():
    assert not list(ROOT.rglob("*goldbox_history*"))
    for rel in ("truedeal_pipeline/pipeline.py", "truedeal_pipeline/config.py",
                ".github/workflows/update-deals.yml", "scripts/truedeal_goldbox_sync.py"):
        assert "goldbox_history" not in read(rel), rel


def test_llms_and_loader_pinned_clean():
    assert md5(ROOT / "llms.txt") == digest(LLMS_CLEANED_MD5)
    assert md5(ROOT / "truedeal-radar-loader.js") == digest(LOADER_FIXED_MD5)
    js = read("truedeal-radar-loader.js")
    assert "%%" not in js
    assert "S.medianVs.indexOf('%')" in js
    t = read("llms.txt").lower()
    for pat in ("90-day", "90 day", "90일", "75 or higher", "75 or above", "75점 이상", "75+", "80 or higher"):
        assert pat not in t, pat


def test_stickers_files_pinned_and_single_layer():
    assert md5(ROOT / "stickers.html") == digest(STICKERS_HTML_MD5)
    assert md5(ROOT / "assets/stickers-snack-paper.css") == digest(STICKERS_CSS_MD5)
    assert (ROOT / "stickers.html").stat().st_size == 85870
    assert (ROOT / "assets/stickers-snack-paper.css").stat().st_size == 24876


def test_sitemap_48_urls_all_exist():
    locs = re.findall(r"<loc>(.*?)</loc>", read("sitemap.xml"))
    assert len(locs) == 48 and len(set(locs)) == 48
    missing = []
    for loc in locs:
        path = loc.split("https://seoposi.github.io/", 1)[1] if "seoposi.github.io/" in loc else loc
        if not path:
            path = "index.html"
        if not (ROOT / path).exists():
            missing.append(loc)
    assert not missing, missing[:5]


def test_robots_and_404_and_headers_present():
    for rel in ("robots.txt", "404.html", "_headers", "llms.txt", "sitemap.xml"):
        assert (ROOT / rel).is_file(), rel
