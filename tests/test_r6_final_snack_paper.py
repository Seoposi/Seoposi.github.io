#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seoposi r6 최종 마스터 — 12페이지 Snack Paper v1 통일 계약 검증 (배포 트리 자기완결 정적 테스트).

검증 축
  ① core6 6페이지 + 페이지 레이어가 core6 산출물과 바이트 동일 · 단일 정본 셸 자산 불변
  ② 6페이지 CSS 링크 순서(공통 셸 → core6 레이어) · 레이어는 정확히 6페이지만 참조
  ③ 레이어 규율 — `:root`·`@font-face`·새 토큰 0 · `#FFE066` 는 주석에만 · 그라디언트 0 · 외부 url 0
  ④ 다크 토글 제거(라이트 단일) · 인라인 `style=""` 0 · 인라인 `<style>` ko 0 / en 위젯 1
  ⑤ 원문 보존 — target-prices 스크립트 5블록/TARGET_DATA 20종 · 법적 5페이지 r8-FINALIZED 치환 완료(Seoposi 18 · 14개월 3 · 미치환 0) ·
     EN 한글 0자 · TRUEDEAL-RADAR 블록 · JSON-LD 2블록
  ⑥ r5 자산 불변(바이럴 2종 페이지·CSS) · 바이럴 페이지는 core6 레이어 미참조
  ⑦ 트리 위생 — sitemap 48 URL 전수 실재 · 폰트 단일 정본 · CSS 목록 4장 · goldbox_history 0
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CORE6 = {
    "target-prices.html": ("a5c93e190e046c8e", "69cd27eee35dca16"),
    # r8-FINALIZED: {{OPERATOR_NAME}} → Seoposi 치환 반영 (about 4 · terms 5 · contact 3곳) · 2027-01-02 terms 130행 조사 보정(을→를) 1줄 반영
    "about.html": ("cda586a5c3a2553e", "7d7fab31f5e76a1b"),
    "terms.html": ("b583a5154a24ae70", "54970837651a3660"),
    "contact.html": ("9331a81def464587", "f2090bf9dbef6137"),
    "assets/snack-paper-core6.css": ("a44bd162c3a0d5b2", "03e161589b54037d"),
}
# 선택 diff(privacy_theme_text_cleanup · en_board_legacy_claims_cleanup) 채택 후 2페이지 고정값
# r8: 13페이지 preload 1줄 + privacy.html seoposi_theme 문구 정리 반영
# r8-FINALIZED: privacy.html {{OPERATOR_NAME}} 5 → Seoposi · {{GA4_RETENTION}} 3 → 14개월 치환 반영
CORE6_ACCEPTED = {
    "privacy.html": ("f1a40447a910077b", "b82456cb3e46c5cc"),
    "en/truedeal-board.html": ("9f2aac11e24a5dbc", "708fe946b8b4765f"),
}
# r8-FINALIZED: 법적 5페이지 최종 치환본 MD5 핀 (Seoposi · 14개월 반영 후) · 2027-01-02 terms 조사 보정 반영
LEGAL_FINALIZED_MD5 = {
    "about.html": ("cda586a5c3a2553e", "7d7fab31f5e76a1b"),
    "privacy.html": ("f1a40447a910077b", "b82456cb3e46c5cc"),
    "terms.html": ("b583a5154a24ae70", "54970837651a3660"),
    "contact.html": ("9331a81def464587", "f2090bf9dbef6137"),
    "404.html": ("e1224f6fdace2c93", "f5adf4ae9bbd300e"),
}
LOADER_ACCEPTED = ("40f2f7172172d1d0", "771caca3d093fe67")

SHELL = {
    "assets/snack-paper.css": ("8c1645edc5867581", "a9a3e9b453fe5277"),
    "assets/fonts/SeoposiPaperSansVariable.woff2": ("a3a63dea1243d7b3", "d4533f04db5656f6"),
    "assets/snack-paper-logo.svg": ("dc1077a697412028", "952809e0e5687d16"),
    "assets/calc_data.js": ("774aaeee72fca2a0", "f9f6b52f76e91e96"),
}
# r8: 바이럴 2페이지는 preload 1줄 + CARD_FONT 스택 치환으로 md5 갱신 (CSS·테스트는 불변)
R5_UNCHANGED = {
    "saju-2027.html": ("f6f6c31be88631c4", "dd6d5ed5439d35d6"),
    "office-escape-2027.html": ("f0158a44a82f90d6", "b6141c514526f27d"),
    "assets/viral2-saju.css": ("24c85e3d3d0725ac", "fec7ae5ca79f3652"),
    "assets/viral2-office-escape.css": ("4f49f1f45479625f", "5d36db10d4813f37"),
    # r10: 9913c61 라이브 unified 테스트 계약 보존 + 에펨코리아 영구 제외(4곳 대기) + 2027-01-02 공개 JSON 정화 반영 핀
    "tests/test_unified_gmarket_and_community.py": ("9830213052ce3f7d", "761f53c2439f2280"),
}
LEGAL = ["about.html", "privacy.html", "terms.html", "contact.html"]
SIX = ["target-prices.html", "about.html", "privacy.html", "terms.html", "contact.html", "en/truedeal-board.html"]
HANGUL_RE = re.compile(r"[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]")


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


# ── ① 산출물 · 단일 정본 ────────────────────────────────────────────────────
def test_core6_six_pages_and_layer_byte_identical_to_core6_source():
    for rel, pair in CORE6.items():
        p = ROOT / rel
        assert p.is_file(), rel
        assert md5(p) == digest(pair), rel
    assert (ROOT / "assets/snack-paper-core6.css").stat().st_size == 20720


def test_shell_assets_single_canonical_unchanged():
    for rel, pair in SHELL.items():
        assert md5(ROOT / rel) == digest(pair), rel
    assert (ROOT / "assets/fonts/SeoposiPaperSansVariable.woff2").stat().st_size == 455112
    fonts = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.woff2"))
    assert fonts == ["assets/fonts/SeoposiPaperSansVariable.woff2"]
    assert not (ROOT / "assets/fonts/PretendardVariable.woff2").exists()
    assert not (ROOT / "assets/seoposi.css").exists()


def test_assets_css_inventory_is_five_layers():
    # r7: stickers.html 전용 레이어(assets/stickers-snack-paper.css) 1장 추가 → 5장
    # r9: brain-traps 퀴즈 허브 다크 v2 레이어 2장 추가 → 7장
    names = sorted(p.name for p in (ROOT / "assets").glob("*.css"))
    assert names == ["brain-traps-dark-v2.css", "brain-traps-snack-paper.css", "snack-paper-core6.css", "snack-paper.css",
                     "stickers-snack-paper.css", "viral2-office-escape.css", "viral2-saju.css"]


def test_r5_viral_assets_and_test_untouched():
    for rel, pair in R5_UNCHANGED.items():
        assert md5(ROOT / rel) == digest(pair), rel


# ── ② CSS 링크 구조 ────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", SIX)
def test_six_pages_link_shell_then_core6_layer(name):
    h = read(name)
    prefix = "../" if name.startswith("en/") else ""
    want = [f'<link rel="stylesheet" href="{prefix}assets/snack-paper.css">',
            f'<link rel="stylesheet" href="{prefix}assets/snack-paper-core6.css">']
    links = re.findall(r'<link rel="stylesheet" href="[^"]+">', h)
    assert links == want, (name, links)
    assert links[0] in h and links[1] in h and h.index(links[0]) < h.index(links[1])


def test_core6_layer_referenced_by_exactly_six_pages():
    refs = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                  if "snack-paper-core6.css" in p.read_text(encoding="utf-8"))
    assert refs == sorted(SIX), refs


@pytest.mark.parametrize("viral", ["saju-2027.html", "office-escape-2027.html"])
def test_viral_pages_do_not_load_core6_layer(viral):
    h = read(viral)
    assert "snack-paper-core6.css" not in h
    assert 'href="assets/snack-paper.css"' in h
    assert re.findall(r'<link rel="stylesheet" href="([^"]+)"', h) == [
        "assets/snack-paper.css", "assets/viral2-office-escape.css" if viral.startswith("office") else "assets/viral2-saju.css"]


# ── ③ 레이어 규율 ──────────────────────────────────────────────────────────
def test_core6_layer_regulations():
    css = read("assets/snack-paper-core6.css")
    assert ":root" not in css
    assert "@font-face" not in css
    assert "gradient(" not in css
    assert "url(" not in css
    assert "http://" not in css and "https://" not in css
    # #FFE066 는 주석(규율 설명)에만 — 규칙 본문에 색 리터럴 0
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert "#FFE066" not in body and "#ffe066" not in body.lower()
    assert not re.search(r"(?m)^\s*--[a-z0-9-]+\s*:", body), "새 토큰 정의 금지"
    assert "var(--sp-" in css


def test_shell_css_single_font_face_and_only_local_font():
    css = read("assets/snack-paper.css")
    assert css.count("@font-face{") == 1
    assert "font-family:'Seoposi Paper Sans'" in css
    assert "url('./fonts/SeoposiPaperSansVariable.woff2')" in css
    assert "Pretendard" not in css
    assert "http://" not in css and "https://" not in css


# ── ④ 라이트 단일 · 인라인 스타일 ─────────────────────────────────────────
@pytest.mark.parametrize("name", SIX)
def test_no_theme_toggle_and_no_inline_style_attr(name):
    h = read(name)
    assert 'style="' not in h
    assert "data-theme" not in h and "themeBtn" not in h
    assert 'name="theme-color" content="#F7F8FA"' in h
    assert 'class="sp-gnb"' in h and 'class="sp-footer"' in h


def test_inline_style_block_counts():
    for name in ["target-prices.html"] + LEGAL:
        assert read(name).count("<style") == 0, name
    en = read("en/truedeal-board.html")
    assert en.count("<style") == 1 and '<style id="tdr-style">' in en


# ── ⑤ 원문 보존 ───────────────────────────────────────────────────────────
def test_target_prices_contract_kept():
    h = read("target-prices.html")
    assert len(re.findall(r"<script\b", h)) == 5
    assert "const TARGET_DATA" in h
    assert '"item_count":20' in h
    assert len(re.findall(r'\{"id":"[a-z0-9_]+","category"', h)) == 20
    assert '"hot_deal_discount_pct":20' in h
    assert "td_tp_grade" in h and "td_calc_click" in h
    assert "data/target_prices.json" in h
    assert h.count("application/ld+json") == 1
    assert "생필품 적정 목표가 기준표</h1>" in h
    assert 'id="cards"' in h and 'id="chips"' in h


@pytest.mark.parametrize("name", LEGAL)
def test_legal_pages_placeholders_and_email(name):
    h = read(name)
    assert h.count("{{CONTACT_EMAIL}}") == 0
    assert "seoposi.help@gmail.com" in h
    assert "링크프레이스" not in h
    assert not re.findall(r"<form\b", h)
    assert h.count("<style") == 0
    assert 'class="c6-card sp-card"' in h
    want_ad = 1 if name in ("about.html", "terms.html") else 0
    assert h.count('class="sp-adbar-tag"') == want_ad, name


def test_legal_five_pages_finalized_md5_pinned():
    # r8-FINALIZED: 치환 완료 5페이지 최종 MD5 핀 (치환 전 r8 값과 모두 다름)
    for rel, pair in LEGAL_FINALIZED_MD5.items():
        p = ROOT / rel
        assert p.is_file(), rel
        assert md5(p) == digest(pair), rel


def test_legal_finalized_values_match_contract():
    # r8-FINALIZED: 확정 치환 완료 — {{OPERATOR_NAME}} 18곳 → Seoposi · {{GA4_RETENTION}} 3곳 → 14개월
    # (치환 전 계약: LEGAL 17 + 404 1 = 18 · GA4 3 · 트리 html 18/3 → 치환 후 전부 0)
    five = LEGAL + ["404.html"]
    op = sum(read(n).count("{{OPERATOR_NAME}}") for n in LEGAL)
    ret = sum(read(n).count("{{GA4_RETENTION}}") for n in LEGAL)
    assert (op, ret) == (0, 0)
    assert read("404.html").count("{{OPERATOR_NAME}}") == 0
    for n in five:
        h = read(n)
        assert "{{" not in h, n                                   # 미치환 토큰 0
        assert "{{CONTACT_EMAIL}}" not in h, n
        assert "Seoposi" in h, n                                  # 운영자명 실제 존재
    # 치환 값 실제 존재 — 페이지별 Seoposi 카운트(치환 전 18·14·17·14·1 + 치환 4·5·5·3·1)
    assert {n: read(n).count("Seoposi") for n in five} == {
        "about.html": 22, "privacy.html": 19, "terms.html": 22, "contact.html": 17, "404.html": 2}
    # GA4 보유기간 14개월 — privacy.html 3곳(타일 · 쿠키 표 · 본문)에만
    assert read("privacy.html").count("14개월") == 3
    assert [n for n in five if "14개월" in read(n)] == ["privacy.html"]
    tree_op = sum(p.read_text(encoding="utf-8").count("{{OPERATOR_NAME}}")
                  for p in ROOT.rglob("*.html"))
    assert tree_op == 0
    tree_ret = sum(p.read_text(encoding="utf-8").count("{{GA4_RETENTION}}")
                   for p in ROOT.rglob("*.html"))
    assert tree_ret == 0
    tree_braces = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                         if "{{" in p.read_text(encoding="utf-8"))
    assert tree_braces == []


def test_legal_card_counts_and_toc():
    exp = {"about.html": (7, 0), "privacy.html": (8, 6), "terms.html": (13, 12), "contact.html": (4, 0)}
    for name, (cards, toc) in exp.items():
        h = read(name)
        assert h.count('class="c6-card sp-card"') == cards, name
        assert len(re.findall(r'class="c6-toc"', h)) == (1 if toc else 0), name
    # 목차 앵커 전수 실재
    for name in ("privacy.html", "terms.html"):
        h = read(name)
        ids = set(re.findall(r'\sid="([^"]+)"', h))
        hrefs = re.findall(r'href="#([^"]+)"', h)
        missing = [x for x in hrefs if x not in ids]
        assert not missing, (name, missing)


def test_en_page_korean_free_and_keeps_widget_block():
    h = read("en/truedeal-board.html")
    assert not HANGUL_RE.search(h)
    assert '<html lang="en">' in h
    assert "<!-- TRUEDEAL-RADAR:START -->" in h and "<!-- TRUEDEAL-RADAR:END -->" in h
    assert h.count("application/ld+json") == 2
    assert "window.TRUEDEAL_RADAR_CONFIG" in h
    assert "td_deal_click" in h and "tdr_ctrl:refresh" in h
    assert 'href="../assets/snack-paper.css"' in h
    assert "AF7062424" in h


# ── ⑦ 트리 위생 ───────────────────────────────────────────────────────────
def test_sitemap_48_urls_all_exist():
    s = read("sitemap.xml")
    locs = re.findall(r"<loc>(.*?)</loc>", s)
    assert len(locs) == 48 and len(set(locs)) == 48
    missing = []
    for loc in locs:
        path = loc.split("https://seoposi.github.io/", 1)[1] if "seoposi.github.io/" in loc else loc
        if path in ("", None):
            path = "index.html"
        if not (ROOT / path).exists():
            missing.append(loc)
    assert not missing, missing[:5]


def test_no_goldbox_history_artifacts():
    assert not list(ROOT.rglob("*goldbox_history*"))
    for rel in ("truedeal_pipeline/pipeline.py", "truedeal_pipeline/config.py", ".github/workflows/update-deals.yml"):
        assert "goldbox_history" not in read(rel), rel


# ── ⑧ 선택 diff 4종 채택 계약 (test_r6_optional_accepted.diff) ──────────────
def test_optional_accepted_privacy_and_en_pages_pinned():
    for rel, pair in CORE6_ACCEPTED.items():
        p = ROOT / rel
        assert p.is_file(), rel
        assert md5(p) == digest(pair), rel


def test_optional_accepted_loader_en_90day_cleanup():
    js = read("truedeal-radar-loader.js")
    assert md5(ROOT / "truedeal-radar-loader.js") == digest(LOADER_ACCEPTED)
    assert "90-day" not in js and "90일" not in js and "75 or higher" not in js
    assert "kept for up to 365 days" in js and "current listing gate" in js
    assert "Median / low over the last {d} days" in js


def test_optional_accepted_en_and_privacy_text_cleanup():
    en = read("en/truedeal-board.html")
    assert "90-day" not in en and "75 or higher" not in en
    assert not HANGUL_RE.search(en)
    pv = read("privacy.html")
    # r8-FINALIZED: 치환 완료 — 미치환 토큰 0 · Seoposi 19(치환 전 14 + 5) · 14개월 3
    assert (pv.count("{{OPERATOR_NAME}}"), pv.count("{{GA4_RETENTION}}"), pv.count("{{CONTACT_EMAIL}}")) == (0, 0, 0)
    assert "{{" not in pv
    assert pv.count("Seoposi") == 19 and pv.count("14개월") == 3
    assert pv.count("seoposi.help@gmail.com") == 6
    assert "truedeal-radar:v1:…" in pv and "레이더 캐시 (localStorage)" in pv
    # r8: 스티커 라이트 단일화로 사실과 달라진 '화면 테마(seoposi_theme)' 서술 3곳 제거
    assert "seoposi_theme" not in pv and "화면 테마" not in pv
    assert "data-theme" not in pv and "themeBtn" not in pv


def test_optional_accepted_goldbox_legacy_strings_removed():
    gb = read("scripts/truedeal_goldbox_sync.py")
    assert "goldbox_history" not in gb
    assert 'HISTORY_SCHEMA = "truedeal.goldbox" + "_history.v1"' in gb
