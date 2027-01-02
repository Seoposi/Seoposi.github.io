#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seoposi r7 최종 완결 마스터 — stickers.html Snack Paper v1 확장 계약 검증 (배포 트리 자기완결 정적 테스트).

검증 축
  ① stickers.html · assets/stickers-snack-paper.css 고정값 · 공통 셸 자산 단일 정본 불변
  ② HTML 구조(공통 셸 링크 2 · 60px sticky GNB · 공통 푸터 · 인라인 <style> 0 · 외부 의존 0)
  ③ 원문 보존(#main · 다이얼로그·토스트·sticky CTA · JSON-LD 3블록 · 메타 원문)
  ④ 라이트 단일(seoposi_theme · data-theme · themeToggle · localStorage 0) + 톡방 시뮬레이터 room-theme 콘텐츠 보존
  ⑤ 페이지 CSS(--sp-* 토큰 · 그라디언트 0 · 외부 url 0 · 색 허용목록 · animation 0)
  ⑥ 레이어 격리 — stickers-snack-paper.css 는 stickers.html 한 페이지만 참조 · core6/viral2 레이어와 교차 로드 0

실제 390×844 렌더 실측(문서 높이 4,855px · 콘솔/페이지 오류 0 · 외부 실제 요청 0 · localStorage 0건)은
`verification/verify_r7_13pages.py` 가 맡는다.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STICKERS_HTML = ("ebedfeba9e5c07ad", "07b722601981e2a0")
STICKERS_HTML_SIZE = 85870
STICKERS_CSS = ("ee08378c2e902f3c", "f8c4285f16ccb382")
STICKERS_CSS_SIZE = 24876
STICKERS_MAIN_BLOCK = ("86491fc27ab661d0", "c57e32a9fc472f42")
STICKERS_MAIN_BLOCK_SIZE = 62117
STICKERS_TAIL_BLOCK = ("d092c659af82ba32", "218caedae280ccee")

SHELL = {
    "assets/snack-paper.css": (("8c1645edc5867581", "a9a3e9b453fe5277"), 46814),
    "assets/snack-paper-logo.svg": (("dc1077a697412028", "952809e0e5687d16"), 676),
    "assets/fonts/SeoposiPaperSansVariable.woff2": (("a3a63dea1243d7b3", "d4533f04db5656f6"), 455112),
}
ALLOWED_HEX = {
    "#fff", "#ffffff", "#EDEFF2", "#EEF1F5", "#C9DDFF",
    "#7494C0", "#1B1B1E", "#1b1b1f", "#1F1F23", "#F1F1F4", "#1b2a44", "#ffe08a", "#3d2c00",
    "#4a4330", "#ffe9ad", "#E6E9F2", "#E8ECF5", "#2C2C31", "#C6E66A", "#3E5E22", "#F4FFE6",
    "#0e2038", "#C9CEDD",
}
NEUTRALIZED_CLASSES = {
    "c-hub", "c-brain", "c-saju", "c-burnout", "jp", "tw", "en", "cmp-a", "cmp-b",
    "msg-in", "msg-sticker", "series-2",
}
REQUIRED_IDS = [
    "top", "main", "hero-title", "room-sim", "sim-title", "simPicker", "simPhone", "simChat",
    "simSticker", "simSizeTag", "simNow", "simContrast", "simCompare", "simCmp120", "simCmp96",
    "series", "series-title", "series-s1", "s1-title", "series-s2", "s2-title", "stores",
    "stores-title", "xlinks-title", "geo-title", "geo-details", "stickerDialog", "dlgClose",
    "dlgArt", "dlgSeries", "dlgTitle", "dlgCaption", "dlgId", "toast", "stickyCta",
]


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


def scripts_of(html: str) -> list[str]:
    out = []
    for m in re.finditer(r"<script\b[^>]*>", html):
        close = html.find("</script>", m.end())
        out.append(html[m.start():close + len("</script>")])
    return out


def block(html: str, start: str, end: str) -> str:
    a = html.index(start)
    b = html.index(end, a) + len(end)
    return html[a:b]


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


# ── ① 산출물 · 단일 정본 ────────────────────────────────────────────────────
def test_stickers_html_and_page_css_pinned():
    p = ROOT / "stickers.html"
    assert p.is_file() and p.stat().st_size == STICKERS_HTML_SIZE
    assert md5(p) == digest(STICKERS_HTML)
    c = ROOT / "assets" / "stickers-snack-paper.css"
    assert c.is_file() and c.stat().st_size == STICKERS_CSS_SIZE
    assert md5(c) == digest(STICKERS_CSS)


def test_shell_assets_single_canonical_unchanged():
    for rel, (pair, size) in SHELL.items():
        assert md5(ROOT / rel) == digest(pair), rel
        assert (ROOT / rel).stat().st_size == size, rel
    fonts = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.woff2"))
    assert fonts == ["assets/fonts/SeoposiPaperSansVariable.woff2"]
    assert not (ROOT / "assets" / "seoposi.css").exists()


def test_assets_css_inventory_is_five_layers():
    names = sorted(p.name for p in (ROOT / "assets").glob("*.css"))
    assert names == [
        "brain-traps-dark-v2.css", "brain-traps-snack-paper.css",
        "snack-paper-core6.css", "snack-paper.css",
        "stickers-snack-paper.css", "viral2-office-escape.css", "viral2-saju.css",
    ]


def test_stickers_layer_referenced_by_exactly_one_page():
    refs = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                  if "stickers-snack-paper.css" in p.read_text(encoding="utf-8"))
    assert refs == ["stickers.html"], refs


def test_stickers_layer_not_loaded_by_other_layers_pages():
    for p in ROOT.rglob("*.html"):
        rel = p.relative_to(ROOT).as_posix()
        if rel == "stickers.html":
            continue
        assert "stickers-snack-paper.css" not in p.read_text(encoding="utf-8"), rel


# ── ② HTML 구조 ─────────────────────────────────────────────────────────────
def test_html_links_shell_and_page_css_only():
    html = read("stickers.html")
    links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)
    assert links == ["assets/snack-paper.css", "assets/stickers-snack-paper.css"]
    assert "<style" not in html and "</style>" not in html
    assert 'charset="utf-8"' in html and 'name="viewport"' in html
    for bad in ("fonts.googleapis", "cdn.", "unpkg", "jsdelivr", "http://"):
        assert bad not in html.replace("http://www.w3.org/2000/svg", ""), bad
    assert "http://" not in html


def test_html_light_only_meta():
    html = read("stickers.html")
    assert html.startswith('<!DOCTYPE html>\n<html lang="ko">\n')
    assert "data-theme" not in html
    assert 'name="color-scheme"' not in html
    assert html.count('<meta name="theme-color"') == 1
    assert '<meta name="theme-color" content="#F7F8FA">' in html
    assert "prefers-color-scheme" not in html


def test_head_meta_preserved_verbatim():
    html = read("stickers.html")
    assert html.count('<link rel="canonical"') == 1
    assert 'href="https://seoposi.github.io/stickers.html"' in html
    assert 'content="https://seoposi.github.io/og-stickers.png"' in html
    assert "스티커 쇼케이스 — 백수 트레이닝 클럽 · 90년대 흑백 개그만화 4인 동아리 | 한입 테스트" in html
    for needle in ('<meta name="description"', '<meta name="keywords"', '<meta name="robots" content="index, follow">',
                   '<meta property="og:type" content="website">', '<meta name="twitter:card" content="summary_large_image">',
                   '<link rel="alternate" hreflang="ko" href="https://seoposi.github.io/stickers.html">'):
        assert needle in html, needle


def test_jsonld_preserved_and_valid():
    new_ld = [s for s in scripts_of(read("stickers.html")) if 'type="application/ld+json"' in s]
    assert len(new_ld) == 3
    docs = [json.loads(re.sub(r"^<script[^>]*>|</script>$", "", s)) for s in new_ld]
    assert [d["@type"] for d in docs] == ["CollectionPage", "FAQPage", "BreadcrumbList"]
    assert [i["item"]["name"] for i in docs[0]["mainEntity"]["itemListElement"]] == ["백수 트레이닝 클럽", "90년대 흑백 개그만화 4인 동아리"]
    assert len(docs[1]["mainEntity"]) == 5
    assert docs[2]["itemListElement"][1]["item"] == "https://seoposi.github.io/stickers.html"


def test_gnb_shell_markup():
    html = read("stickers.html")
    assert html.count('<header class="sp-gnb">') == 1
    gnb = block(html, '<header class="sp-gnb">', "</header>")
    assert 'class="sp-brand-logo" src="assets/snack-paper-logo.svg"' in gnb
    assert 'class="sp-brand-name">한입 테스트<' in gnb and 'class="sp-brand-sub">SNACK TEST CLUB<' in gnb
    assert 'href="truedeal-board.html"' in gnb and "찐특가 레이더" in gnb and ">찐특가<" in gnb
    assert 'href="truedeal-calc.html"' in gnb and "단가 계산기" in gnb and ">계산기<" in gnb
    assert 'class="sp-gnb-link sp-hide-m" href="index.html">홈<' in gnb
    assert 'class="sp-gnb-lang" href="en/" hreflang="en" aria-label="English">EN<' in gnb
    assert 'class="sp-gnb-nav"' in gnb
    assert "themeToggle" not in html and "theme-toggle" not in html and "header-pill" not in html
    assert "hub-header" not in html


def test_footer_shell_and_original_texts():
    html = read("stickers.html")
    assert html.count('<footer class="sp-footer">') == 1
    foot = block(html, '<footer class="sp-footer">', "</footer>")
    assert 'src="assets/snack-paper-logo.svg"' in foot
    assert 'class="sp-footer-links"' in foot and 'class="sp-footer-copy"' in foot
    assert "© 2027 Snack Test Club" in foot
    for href in ("index.html", "truedeal-board.html", "truedeal-calc.html", "#series", "#stores",
                 "brain-traps-quiz.html", "#geo-details", "about.html", "privacy.html", "terms.html",
                 "contact.html", "#top"):
        assert f'href="{href}"' in foot, href
    assert 'href="mailto:seoposi.help@gmail.com"' in foot
    for txt in ("스낵처럼 가볍게, 1분 한입 · 스티커 쇼케이스 · 업데이트 2026-12-29",
                "이 페이지는 오리지널 스티커 시리즈 「백수 트레이닝 클럽」과 「90년대 흑백 개그만화 4인 동아리」를 소개하는 쇼케이스이며, LINE Store 구매 링크는 언어별로 준비 중입니다.",
                "스티커 미리보기는 페이지용 인라인 SVG로 제작되었고, 실제 스티커의 크기·여백·대사는 출시 시 달라질 수 있습니다."):
        assert txt in foot, txt
    assert "site-footer" not in html
    assert 'class="footer-links"' not in html


# ── ③ 원문 보존 ─────────────────────────────────────────────────────────────
def test_main_block_byte_identical_pin():
    blk = block(read("stickers.html"), '<main id="main">', "</main>")
    assert len(blk.encode("utf-8")) == STICKERS_MAIN_BLOCK_SIZE
    assert hashlib.md5(blk.encode("utf-8")).hexdigest() == digest(STICKERS_MAIN_BLOCK)


def test_dialog_toast_sticky_byte_identical_pin():
    h = read("stickers.html")
    a = h.index('<dialog class="sticker-dialog" id="stickerDialog"')
    b = h.index("<!-- 공통 이벤트 계측", a)
    assert hashlib.md5(h[a:b].encode("utf-8")).hexdigest() == digest(STICKERS_TAIL_BLOCK)
    assert '<div class="toast" id="toast"' in h
    assert '<nav class="sticky-cta" id="stickyCta"' in h


def test_scripts_five_blocks_ga4_kept():
    s = scripts_of(read("stickers.html"))
    assert len(s) == 5
    ld = [x for x in s if 'type="application/ld+json"' in x]
    plain = [x for x in s if 'type="application/ld+json"' not in x]
    assert len(ld) == 3 and len(plain) == 2
    ga = plain[0]
    assert "G-0XLJ4YXY4J" in ga and "googletagmanager.com/gtag/js" in ga and "anonymize_ip: true" in ga
    assert "/* 테마 초기화" not in ga
    app = plain[1]
    for keep in ("sticker_series_view", "sticker_store_click", "sticker_preview_open", "sticker_preview_close",
                 "sticker_crosslink_click", "sticker_room_preview", "sticker_room_theme_toggle",
                 "sticker_room_size_toggle", "sticker_sticky_cta_click", "SIM_ROOM", "selectSimSticker",
                 "cloneSticker", "IntersectionObserver"):
        assert keep in app, keep
    assert "sticker_theme_toggle" not in app
    assert "/* ---- 테마 토글 ---- */" not in app


def test_theme_remnants_zero():
    html = read("stickers.html")
    for bad in ("seoposi_theme", "data-theme", "themeToggle", "sticker_theme_toggle", "localStorage",
                "prefers-color-scheme", "color-scheme", "theme-toggle"):
        assert bad not in html, bad
    for m in re.finditer("dark", html):
        ctx = html[max(0, m.start() - 70):m.start() + 40]
        assert "room" in ctx or "다크" in ctx or "톡방" in ctx, ctx


def test_room_theme_content_preserved():
    html, css = read("stickers.html"), read("assets/stickers-snack-paper.css")
    assert html.count('data-room-theme="light"') == 1
    assert html.count('data-room-theme-btn="dark"') == 1
    assert html.count('data-cmp-room="light"') == 1
    assert "다크 톡방 #1B1B1E" in html
    assert '.phone[data-room-theme="dark"]' in css
    assert '.sim-compare[data-cmp-room="dark"]' in css


@pytest.mark.parametrize("rid", REQUIRED_IDS)
def test_required_ids_present(rid):
    html = read("stickers.html")
    assert f'id="{rid}"' in html, rid
    if rid == "stickyCta":
        assert 'id="themeToggle"' not in html


def test_showcase_data_counts_preserved():
    html = read("stickers.html")
    assert html.count('class="sticker"') == 12
    assert html.count('class="store-btn"') == 6
    assert html.count('class="store-card"') == 3
    assert html.count('class="xlink ') == 4
    assert html.count('class="series-card') == 2
    assert html.count('class="faq-item"') == 5
    assert html.count('class="fact"') == 6
    assert html.count('<svg viewBox="0 0 120 132"') == 12
    for sid in [f"s1-0{i}" for i in range(1, 7)] + [f"s2-0{i}" for i in range(1, 7)]:
        assert f'data-sticker="{sid}"' in html, sid
    for token in ("백수 트레이닝 클럽", "90년대 흑백 개그만화 4인 동아리", "24/40종 예정", "120px", "96px",
                  "LINE Store", "JP · TW · EN", 'data-store-token="LINE_STORE_JP_URL"',
                  'data-store-token="LINE_STORE_TW_URL"', 'data-store-token="LINE_STORE_EN_URL"'):
        assert token in html, token
    assert html.count('data-store-placeholder="true"') == 9
    assert html.count('data-cta-state="coming_soon"') == 3


@pytest.mark.parametrize("hook", ['data-sim-pick', 'data-room-theme-btn', 'data-sim-size-btn', 'data-store-lang',
                                  'data-crosslink', 'data-sticky-cta', 'aria-live="polite"', 'role="progressbar"',
                                  'aria-valuenow="24"', 'aria-pressed="true"'])
def test_interaction_hooks_present(hook):
    assert hook in read("stickers.html"), hook


# ── ④ 페이지 CSS ────────────────────────────────────────────────────────────
def test_page_css_tokens_and_discipline():
    css = strip_comments(read("assets/stickers-snack-paper.css"))
    assert css.count("{") == css.count("}") and css.count("{") > 100
    for token in ["var(--sp-blue)", "var(--sp-blue-600)", "var(--sp-blue-50)", "var(--sp-bg)", "var(--sp-white)",
                  "var(--sp-ink)", "var(--sp-ink-2)", "var(--sp-ink-3)", "var(--sp-line)", "var(--sp-line-2)",
                  "var(--sp-note-bg)", "var(--sp-note-ink)", "var(--sp-font)", "var(--sp-fs-display)",
                  "var(--sp-fs-h2)", "var(--sp-fs-body)", "var(--sp-r-md)", "var(--sp-r-lg)", "var(--sp-r-xl)",
                  "var(--sp-r-pill)", "var(--sp-sh-1)", "var(--sp-sh-2)"]:
        assert token in css, f"missing {token}"
    assert ":root" not in css, "토큰 재정의 금지"
    assert "@font-face" not in css.lower()
    assert "gradient(" not in css.lower()
    assert "url(" not in css.lower()
    assert "#FFE066".lower() not in css.lower()
    assert "data-theme" not in css
    assert "localstorage" not in css.lower()
    assert "prefers-color-scheme" not in css.lower()
    assert not re.search(r"(?<![a-z-])animation\s*:", css), "animation 금지"


def test_page_css_hex_allowlist():
    css = strip_comments(read("assets/stickers-snack-paper.css"))
    hexes = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", css))
    assert hexes <= ALLOWED_HEX, sorted(hexes - ALLOWED_HEX)
    assert {"#7494C0", "#1B1B1E"} <= hexes


def test_main_classes_covered_by_css():
    html = read("stickers.html")
    body = html[html.index("<body"):]
    classes = set()
    for m in re.finditer(r'class="([^"]+)"', body):
        classes.update(m.group(1).split())
    css_all = read("assets/stickers-snack-paper.css") + "\n" + read("assets/snack-paper.css")
    missing = [c for c in sorted(classes) if c not in NEUTRALIZED_CLASSES and f".{c}" not in css_all]
    assert missing == [], missing
