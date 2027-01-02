#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seoposi r8 최종 배포 마스터 — Seoposi Paper Sans 폰트 교체 + privacy.html 정리 + _headers v2.1 계약 검증.

검증 축
  ① 폰트 단일 정본 — assets/fonts/SeoposiPaperSansVariable.woff2 (455,112 B) 1개 · 구 PretendardVariable.woff2 부재
  ② OFL 1.1 동봉 — assets/fonts/OFL.txt (4,815 B · 업스트림 LICENSE 원문) · assets/fonts/NOTICE.md (2,251 B)
  ③ 13페이지 preload 1줄 — <link rel="preload" ... SeoposiPaperSansVariable.woff2 as="font" type="font/woff2" crossorigin>
     (루트 12페이지 절대경로 / en 만 ../ · 첫 stylesheet/<style> 보다 앞)
  ④ @font-face · 스택 — 셸 CSS 1곳 + truedeal-board 인라인 1곳 = 'Seoposi Paper Sans' · 구 폰트 참조 0 (13페이지 + 공유 CSS)
  ⑤ saju / office CARD_FONT — 'Seoposi Paper Sans' 가 스택 첫 항목 · Pretendard 0
  ⑥ privacy.html — seoposi_theme·화면 테마 0 · 레이더 캐시 (localStorage) 사실 문구 · r8-FINALIZED 치환 완료(Seoposi 19 · 14개월 3 · 미치환 0) · 이메일 6 보존
  ⑦ _headers = _headers.v2.1 (18,429 B · md5 70297a69…) · /assets/fonts/*.woff2 1년 immutable 블록 포함

실제 390×844 렌더 실측(Seoposi Paper Sans 로드 · 455,112 B 1회/페이지 · preload 재사용 · EN ▼ 폭 · 문서 높이)은
`verification/verify_r8_13pages.py` 가 맡는다.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FONT_NAME = "SeoposiPaperSansVariable.woff2"
FONT_REL = "assets/fonts/" + FONT_NAME
FONT_MD5 = "a3a63dea1243d7b3" "d4533f04db5656f6"
FONT_SIZE = 455112
OLD_FONT_REL = "assets/fonts/PretendardVariable.woff2"
OFL_MD5 = "4d60215b4bf6975b" "f281174a143a7083"
OFL_SIZE = 4815
NOTICE_MD5 = "acc5bec2a42a166e" "1b54d793fc0c05ad"
NOTICE_SIZE = 2251
HEADERS_V21_MD5 = "70297a694ebb27f6" "5ad5ee933a15d413"
HEADERS_V21_SIZE = 18429

PRELOAD_ROOT = ('<link rel="preload" href="/assets/fonts/SeoposiPaperSansVariable.woff2" '
                'as="font" type="font/woff2" crossorigin>')
PRELOAD_EN = ('<link rel="preload" href="../assets/fonts/SeoposiPaperSansVariable.woff2" '
              'as="font" type="font/woff2" crossorigin>')

PAGES = [
    "index.html", "truedeal-board.html", "truedeal-calc.html", "target-prices.html", "404.html",
    "about.html", "privacy.html", "terms.html", "contact.html", "saju-2027.html",
    "office-escape-2027.html", "en/truedeal-board.html", "stickers.html",
]


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── ① 폰트 단일 정본 ────────────────────────────────────────────────────────
def test_single_font_is_seoposi_paper_sans():
    fonts = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.woff2"))
    assert fonts == [FONT_REL], fonts
    p = ROOT / FONT_REL
    assert p.stat().st_size == FONT_SIZE
    assert md5(p) == FONT_MD5
    assert not (ROOT / OLD_FONT_REL).exists()
    assert not (ROOT / "assets" / FONT_NAME).exists()
    assert not (ROOT / "assets" / "PretendardVariable.woff2").exists()


# ── ② OFL 1.1 동봉 ─────────────────────────────────────────────────────────
def test_ofl_and_notice_bundled_next_to_font():
    ofl = ROOT / "assets/fonts/OFL.txt"
    notice = ROOT / "assets/fonts/NOTICE.md"
    assert ofl.is_file() and ofl.stat().st_size == OFL_SIZE and md5(ofl) == OFL_MD5
    assert notice.is_file() and notice.stat().st_size == NOTICE_SIZE and md5(notice) == NOTICE_MD5
    o = ofl.read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in o
    assert "with Reserved Font Name 'Pretendard'" in o
    assert "Copyright (c) 2021, Kil Hyung-jin" in o
    n = notice.read_text(encoding="utf-8")
    assert "Seoposi Paper Sans" in n and "SeoposiPaperSansVariable.woff2" in n
    assert "OFL.txt" in n and "SIL Open Font License 1.1" in n


# ── ③ 13페이지 preload ──────────────────────────────────────────────────────
@pytest.mark.parametrize("name", PAGES)
def test_every_13_page_has_exact_single_preload(name):
    h = read(name)
    want = PRELOAD_EN if name.startswith("en/") else PRELOAD_ROOT
    assert h.count('rel="preload"') == 1, name
    assert h.count(want) == 1, name
    pos = h.index(want)
    first_css = min(x for x in (h.find('<link rel="stylesheet"'), h.find("<style")) if x >= 0)
    assert pos < first_css, f"{name}: preload 가 첫 stylesheet/<style> 앞이 아니다"
    assert h.count("SeoposiPaperSansVariable.woff2") >= 1


# ── ④ @font-face · 스택 · 구 폰트 참조 0 ─────────────────────────────────────
def test_shell_css_font_face_and_stacks():
    css = read("assets/snack-paper.css")
    assert css.count("@font-face{") == 1
    assert "font-family:'Seoposi Paper Sans';" in css
    assert "src:url('./fonts/SeoposiPaperSansVariable.woff2') format('woff2-variations')," in css
    assert "url('./fonts/SeoposiPaperSansVariable.woff2') format('woff2');" in css
    assert "font-weight:45 920;" in css and "font-display:swap;" in css
    assert "--sp-font:'Seoposi Paper Sans',-apple-system,BlinkMacSystemFont," in css
    assert "font-family:'Seoposi Paper Sans',-apple-system,'Apple SD Gothic Neo','Noto Sans KR','Malgun Gothic',sans-serif;" in css
    assert "Pretendard" not in css and "pretendard" not in css.lower()


def test_truedeal_board_inline_font_face_and_stack():
    b = read("truedeal-board.html")
    assert ("@font-face{font-family:'Seoposi Paper Sans';font-style:normal;font-display:swap;"
            "font-weight:45 920;src:url('assets/fonts/SeoposiPaperSansVariable.woff2') format('woff2-variations');}") in b
    assert "body{font-family:'Seoposi Paper Sans',-apple-system," in b
    assert "Pretendard" not in b


def test_13_pages_have_zero_old_font_reference():
    for name in PAGES:
        h = read(name)
        assert "PretendardVariable" not in h, name
        assert "Pretendard Variable" not in h, name
        assert "Pretendard" not in h, name


def test_13_page_css_layers_have_zero_pretendard_word():
    for rel in ("assets/snack-paper.css", "assets/snack-paper-core6.css", "assets/stickers-snack-paper.css",
                "assets/viral2-saju.css", "assets/viral2-office-escape.css"):
        t = read(rel)
        assert "Pretendard" not in t and "pretendard" not in t.lower(), rel


def test_site_code_has_no_old_font_load_reference():
    # 테스트·라이선스 문서·_headers(v2.1 원문 주석)를 뺀 사이트 코드(html/css/js) 전수:
    # 구 폰트 파일 로드 경로 0 · @font-face 'Pretendard Variable' 0
    checked = 0
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in (".html", ".htm", ".css", ".js"):
            continue
        if "tests" in p.relative_to(ROOT).parts:
            continue
        t = p.read_text(encoding="utf-8", errors="ignore")
        checked += 1
        assert "PretendardVariable.woff2" not in t, p
        assert "PretendardVariable-seoposi" not in t, p
        # r9: brain-traps 페이지 레이어의 인라인 SVG 라벨 별칭(@font-face 'Pretendard') 1개만 허용
        if p.relative_to(ROOT).as_posix() != "assets/brain-traps-snack-paper.css":
            assert not re.search(r"@font-face\s*\{\s*font-family\s*:\s*['\"]Pretendard", t), p
    assert checked > 40
    # @font-face 선언은 셸 CSS 1 + truedeal-board 인라인 1 = 2곳뿐, 둘 다 'Seoposi Paper Sans'
    ff = []
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".html", ".htm", ".css") and "tests" not in p.relative_to(ROOT).parts:
            t = p.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r"@font-face\s*\{([^}]*)\}", t):
                ff.append((p.relative_to(ROOT).as_posix(), m.group(1)))
    assert sorted(x[0] for x in ff) == ["assets/brain-traps-snack-paper.css", "assets/snack-paper.css", "truedeal-board.html"]
    assert all("Seoposi Paper Sans" in x[1] for x in ff if x[0] != "assets/brain-traps-snack-paper.css")
    # brain-traps 페이지 레이어의 @font-face 는 SVG 라벨용 'Pretendard' 별칭 1개 — 로컬 Seoposi Paper Sans 파일만 가리킨다
    bt_ff = [x[1] for x in ff if x[0] == "assets/brain-traps-snack-paper.css"]
    assert len(bt_ff) == 1 and "font-family:'Pretendard'" in bt_ff[0] and "SeoposiPaperSansVariable.woff2" in bt_ff[0]


# ── ⑤ saju / office CARD_FONT ───────────────────────────────────────────────
@pytest.mark.parametrize("name", ["saju-2027.html", "office-escape-2027.html"])
def test_saju_office_card_font_is_seoposi_first(name):
    h = read(name)
    m = re.search(r"var CARD_FONT = '([^']+)';", h)
    assert m, name
    stack = m.group(1)
    assert stack.startswith('"Seoposi Paper Sans",'), (name, stack)
    assert "Pretendard" not in stack
    assert sum(line.count("var CARD_FONT =") for line in h.splitlines()) == 1


# ── ⑥ privacy.html 정리 ────────────────────────────────────────────────────
def test_privacy_theme_text_removed_and_fact_based():
    pv = read("privacy.html")
    assert "seoposi_theme" not in pv
    assert "화면 테마" not in pv
    assert "스티커 페이지" not in pv
    # r8-FINALIZED 치환 완료 — {{OPERATOR_NAME}} 5 → Seoposi · {{GA4_RETENTION}} 3 → 14개월 · 미치환 0 · 이메일 6 · 시행일 4
    assert (pv.count("{{OPERATOR_NAME}}"), pv.count("{{GA4_RETENTION}}"), pv.count("{{CONTACT_EMAIL}}")) == (0, 0, 0)
    assert "{{" not in pv
    assert pv.count("Seoposi") == 19 and pv.count("14개월") == 3
    assert '<span class="c6-v">14개월</span>' in pv
    assert "<strong>보유 및 이용 기간은 14개월</strong>입니다" in pv
    assert pv.count("seoposi.help@gmail.com") == 6
    assert pv.count("2026-12-31") == 4
    # 사실 기반 문구
    assert '<span class="c6-v">레이더 캐시 (localStorage)</span>' in pv
    assert "레이더 캐시 (localStorage)" in pv
    assert "<p>TrueDeal Radar 위젯이 오류 시 대신 보여 주기 위해 보관하는 마지막 성공 응답 캐시" in pv
    assert "<code>truedeal-radar:v1:…</code>" in pv
    # 구조 보존
    assert pv.count('class="c6-card sp-card"') == 8
    assert len(re.findall(r'class="c6-toc"', pv)) == 1
    dl = pv[pv.index('<dl class="c6-kv">'):pv.index("</dl>", pv.index('<dl class="c6-kv">'))]
    assert re.findall(r"<dt>(.*?)</dt>", dl) == ["_ga · _ga_*", "truedeal-radar:v1:…"]
    assert pv.count("<dt>") == 5  # 첫 표 2행 + 개인정보 보호책임/문의 이메일 표 3행


def test_no_html_or_llms_mentions_theme_storage_key():
    hits = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.html")
                  if "seoposi_theme" in p.read_text(encoding="utf-8"))
    assert hits == [], hits
    # r8: llms.txt 의 privacy 설명 1줄도 정리된 privacy.html 과 사실 일치
    lm = read("llms.txt")
    assert "seoposi_theme" not in lm and "화면 테마" not in lm
    assert "레이더 캐시 localStorage(truedeal-radar:v1:…)" in lm
    assert len(lm.splitlines()) == 134 and lm.count("](http") == 58


# ── ⑦ _headers = _headers.v2.1 ──────────────────────────────────────────────
def test_headers_is_v21_with_font_immutable_block():
    p = ROOT / "_headers"
    assert p.is_file() and p.stat().st_size == HEADERS_V21_SIZE and md5(p) == HEADERS_V21_MD5
    t = p.read_text(encoding="utf-8")
    assert "v2.1" in t
    # 블록 8) /assets/fonts/*.woff2 → ! Cache-Control + 1년 immutable
    m = re.search(r"(?m)^/assets/fonts/\*\.woff2\n((?:  [^\n]+\n)+)", t)
    assert m, "블록 8) /assets/fonts/*.woff2 규칙 없음"
    block = m.group(1)
    assert "! Cache-Control" in block
    assert "Cache-Control: public, max-age=31536000, immutable" in block
    assert "font-src 'self'" in t
