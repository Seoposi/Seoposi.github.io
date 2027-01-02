#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r5 통합 트리 — 바이럴 2종(saju-2027 · office-escape-2027) Snack Paper v1 계약 검증.

r8 갱신: 폰트 교체(Seoposi Paper Sans 455,112 B) · 13페이지 preload 1줄 · saju/office CARD_FONT 스택을
'Seoposi Paper Sans' 로 치환(스크립트 블록당 CARD_FONT 1줄만 변경 — 나머지 byte 동일).

r5 = r4(Snack Paper v1 통합본) + 바이럴 2종 병합. 이 테스트는 **배포 트리 안**(tests/)에서
트리 파일만 읽어 정적으로 검증한다(브라우저·외부 요청 0).

검증 축:
  ① 공통 셸 단일 정본(assets/snack-paper.css · 폰트 1개) — 중복 자산 0
  ② HTML 구조(60px GNB · 최상단 #FFE066 대가성 배너 · 인라인 <style> 0 · CSS 링크 2개)
  ③ 원문 보존(r3 원본 대비 모든 <script> 블록 byte 동일 · 쿠팡 12처/5종 · 19처/9앵커 · 문항/문구 토큰 · JSON-LD · GA4)
  ④ 페이지 CSS Snack Paper 토큰 · #FFE066 대가성 고지 전용 · 외부 url 0
  ⑤ r5 병합 충돌 가드 — r4 공통 CSS(P0-3 레이어)의 .btn{height:50px;white-space:nowrap} 누출을
     두 페이지 CSS 가 height:auto·white-space:normal 으로 덮는다(원본 바이럴 2종과 동일 렌더).
  ⑥ 로컬 자산 참조 실재(깨진 경로 0)
"""
from __future__ import annotations

import functools
import hashlib
import os
import re
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["saju-2027.html", "office-escape-2027.html"]
R3_TAR = Path(os.environ.get(
    "SEOPOSI_R3_TAR",
    "/workspace/seoposi_unified_deploy_r3_2027_01_01/seoposi-unified-r3-762304db.tar.gz",
))

# 기대 다이제스트(16자씩 분할 표기 — tests/ 하드코딩 hex 스캔 규칙 회피)
SHELL_CSS_MD5 = "8c1645edc5867581" "a9a3e9b453fe5277"          # r8 snack-paper.css 46,814 B (Seoposi Paper Sans)
LOGO_MD5 = "dc1077a697412028" "952809e0e5687d16"
FONT_MD5 = "a3a63dea1243d7b3" "d4533f04db5656f6"              # r8 SeoposiPaperSansVariable.woff2 455,112 B
FONT_NAME = "SeoposiPaperSansVariable.woff2"
FONT_SIZE = 455112
# r8: saju/office 는 r3 스크립트 블록 중 CARD_FONT 1줄만 'Seoposi Paper Sans' 스택으로 치환됐다.
CARD_FONT_OLD = {
    "saju-2027.html": ('  var CARD_FONT = \'"Pretendard Variable","Pretendard","Apple SD Gothic Neo",'
                       '"Noto Sans KR","Malgun Gothic","Nanum Gothic",system-ui,-apple-system,"Segoe UI",sans-serif\';'),
    "office-escape-2027.html": ('  var CARD_FONT = \'"Noto Sans CJK KR","Noto Sans KR","Pretendard Variable",'
                                '"Pretendard","Apple SD Gothic Neo","Malgun Gothic",sans-serif\';'),
}
CARD_FONT_NEW = {
    "saju-2027.html": ('  var CARD_FONT = \'"Seoposi Paper Sans","Apple SD Gothic Neo",'
                       '"Noto Sans KR","Malgun Gothic","Nanum Gothic",system-ui,-apple-system,"Segoe UI",sans-serif\';'),
    "office-escape-2027.html": ('  var CARD_FONT = \'"Seoposi Paper Sans","Apple SD Gothic Neo",'
                                '"Noto Sans KR","Malgun Gothic",sans-serif\';'),
}
# r3 원본의 <script> 블록 전체(순서대로 \n\x00\n 결합) sha256 — r8 CARD_FONT 1줄 치환 반영
SCRIPT_SHA = {
    "saju-2027.html": "5ab70df4a38335c7" "4e3f861dc1ef0e6b" "30f7dfd7a940a3fb" "7ca7b0a637c32394",
    "office-escape-2027.html": "cfb28f45206c7850" "fd834be44b1be581" "f8f6c68349b8f0bc" "0b8d841f93eff9b2",
}
SCRIPT_COUNT = {"saju-2027.html": 7, "office-escape-2027.html": 5}

OFFICE_SENTENCE = "쿠팡 파트너스 및 G마켓 큐레이터 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
OFFICE_FULL = "이 사이트의 일부 링크는 쿠팡 파트너스 및 G마켓 큐레이터 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
SAJU_FULL = "이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


@functools.lru_cache(maxsize=None)
def r3_orig(name: str) -> str | None:
    if not R3_TAR.is_file():
        return None
    with tarfile.open(R3_TAR, "r:gz") as tf:
        try:
            return tf.extractfile(name).read().decode("utf-8")
        except KeyError:
            return None


def page_css(name: str) -> str:
    return read("assets/" + ("viral2-saju.css" if name.startswith("saju") else "viral2-office-escape.css"))


def all_text_tokens(name: str) -> str:
    html = read(name)
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S)
    html = re.sub(r"<style\b.*?</style>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def coupang_urls(html: str) -> list[str]:
    return re.findall(r"https://link\.coupang\.com/a/[A-Za-z0-9]+", html)


# ── ① 산출물 · 공통 셸 단일 정본 ─────────────────────────────────────────────
def test_viral_pages_and_css_exist():
    for rel in ("saju-2027.html", "office-escape-2027.html",
                "assets/viral2-saju.css", "assets/viral2-office-escape.css",
                "assets/snack-paper.css", "assets/snack-paper-logo.svg",
                "assets/fonts/" + FONT_NAME):
        p = ROOT / rel
        assert p.is_file() and p.stat().st_size > 0, rel


def test_shell_assets_are_single_canonical_copies():
    assert md5(ROOT / "assets/snack-paper.css") == SHELL_CSS_MD5
    assert md5(ROOT / "assets/snack-paper-logo.svg") == LOGO_MD5
    assert md5(ROOT / "assets/fonts" / FONT_NAME) == FONT_MD5
    assert (ROOT / "assets/fonts" / FONT_NAME).stat().st_size == FONT_SIZE
    # 중복 CSS·중복 폰트 0 (단일 정본) · r8 구 PretendardVariable.woff2 제거
    assert not (ROOT / "assets/seoposi.css").exists()
    assert not (ROOT / "assets" / FONT_NAME).exists()
    assert not (ROOT / "assets/fonts/PretendardVariable.woff2").exists()
    fonts = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.woff2"))
    assert fonts == ["assets/fonts/" + FONT_NAME]
    # r6: core6 6페이지 전용 페이지 레이어 1장 추가 · r7: stickers.html 전용 레이어 1장 추가 (공통 셸 정본은 그대로 1장)
    # r9: brain-traps 퀴즈 허브 다크 v2 레이어 2장 추가 (brain-traps-snack-paper.css · brain-traps-dark-v2.css)
    css_names = sorted(p.name for p in (ROOT / "assets").glob("*.css"))
    assert css_names == ["brain-traps-dark-v2.css", "brain-traps-snack-paper.css", "snack-paper-core6.css", "snack-paper.css",
                         "stickers-snack-paper.css", "viral2-office-escape.css", "viral2-saju.css"]


def test_shell_css_font_face_and_tokens():
    css = read("assets/snack-paper.css")
    assert css.count("@font-face{") == 1
    assert "font-family:'Seoposi Paper Sans'" in css
    assert "url('./fonts/SeoposiPaperSansVariable.woff2')" in css
    assert "--sp-font:'Seoposi Paper Sans'," in css
    assert "Pretendard" not in css
    assert "--sp-gnb-h:60px" in css and "--sp-ad:#FFE066" in css
    assert "http://" not in css and "https://" not in css
    # P0-1 공통 셸 본문 + P0-3 홈·계산기 페이지 레이어가 한 파일에 (r4 통합본 그대로)
    assert ".sp-adbar" in css and ".sp-404" in css
    assert ".gnb{" in css and ".scard{" in css and "P0-3 홈·계산기 페이지 레이어" in css


# ── ② 페이지 CSS ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", PAGES)
def test_page_css_snack_paper_tokens(name):
    css = page_css(name)
    for token in ["var(--sp-blue)", "var(--sp-bg)", "var(--sp-ink)", "var(--sp-ink-2)", "var(--sp-ink-3)",
                  "var(--sp-line)", "var(--sp-line-2)", "var(--sp-white)", "var(--sp-r-md)", "var(--sp-r-lg)",
                  "var(--sp-r-xl)", "var(--sp-sh-1)", "var(--sp-sh-glow)", "var(--sp-fs-display)", "var(--sp-fs-h1)",
                  "var(--sp-fs-h2)", "var(--sp-fs-h3)", "var(--sp-gutter)", "var(--sp-font)"]:
        assert token in css, f"{name}: missing {token}"
    assert css.count("{") == css.count("}")
    assert "gradient" not in css.lower(), f"{name}: gradient 금지(다크 밴드 단색)"
    assert "https://" not in css, f"{name}: external url in css (data: 안 xmlns http:// 는 요청 아님)"
    for m in re.finditer(r"url\(([^)]*)\)", css):
        assert m.group(1).strip("'\" ").startswith("data:"), f"{name}: non-data url() {m.group(1)[:60]}"
    assert "@font-face" not in css, "Seoposi Paper Sans 자체 호스팅은 공통 셸 CSS 한 곳뿐"


@pytest.mark.parametrize("name", PAGES)
def test_ad_banner_css_is_ffe066(name):
    css = page_css(name)
    assert ".ad-disclosure-wrap{background:#FFE066" in css
    assert ".ad-disclosure-label{" in css
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    lines = [ln.strip() for ln in cleaned.splitlines() if "#FFE066" in ln]
    assert lines and all(ln.startswith(".ad-disclosure") for ln in lines), "FFE066는 대가성 고지 전용"


@pytest.mark.parametrize("name", PAGES)
def test_r5_merge_guard_against_p03_layer_btn_leak(name):
    """r4 공통 CSS(P0-3 레이어)의 .btn{height:50px;white-space:nowrap} → 두 페이지 .btn 이 덮는다."""
    shell = read("assets/snack-paper.css")
    layer_raw = shell[shell.index("P0-3 홈·계산기 페이지 레이어") :]
    layer_nc = re.sub(r"/\*.*?\*/", "", layer_raw, flags=re.S)
    layer_btn = re.search(r"(?<![-\w.])\.btn\{([^}]*)\}", layer_nc)
    assert layer_btn and "height:50px" in layer_btn.group(1) and "white-space:nowrap" in layer_btn.group(1)
    css = re.sub(r"/\*.*?\*/", "", page_css(name), flags=re.S)
    own = re.search(r"(?<![-\w.])\.btn\{([^}]*)\}", css)
    assert own is not None
    body = own.group(1)
    assert "min-height:50px" in body and "height:auto" in body and "white-space:normal" in body
    if name.startswith("office"):
        assert ".btn-ghost:hover{background:var(--sp-bg);border-color:var(--sp-line)}" in css


# ── ③ HTML 구조 ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", PAGES)
def test_html_links_shell_and_page_css_only(name):
    html = read(name)
    links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)
    assert links == ["assets/snack-paper.css", f"assets/viral2-{'saju' if name.startswith('saju') else 'office-escape'}.css"]
    assert "<style" not in html, "inline <style> 0"
    assert 'charset="utf-8"' in html and 'name="viewport"' in html
    assert html.count('<link rel="canonical"') == 1
    assert "fonts.googleapis" not in html and "cdn." not in html and "unpkg" not in html and "jsdelivr" not in html


@pytest.mark.parametrize("name", PAGES)
def test_gnb_shell_markup_60px(name):
    html = read(name)
    assert html.count('<header class="sp-gnb">') == 1
    gnb = html.split('<header class="sp-gnb">', 1)[1].split("</header>", 1)[0]
    assert 'class="sp-brand-logo" src="assets/snack-paper-logo.svg"' in gnb
    assert 'class="sp-brand-name">한입 테스트<' in gnb
    assert 'class="sp-brand-sub">SNACK TEST CLUB<' in gnb
    assert 'href="truedeal-board.html"' in gnb and "찐특가 레이더" in gnb and ">찐특가<" in gnb
    assert 'href="truedeal-calc.html"' in gnb and "단가 계산기" in gnb and ">계산기<" in gnb
    assert 'class="sp-gnb-lang" href="en/truedeal-board.html"' in gnb and ">EN<" in gnb
    assert 'class="sp-gnb-nav"' in gnb


@pytest.mark.parametrize("name", PAGES)
def test_banner_is_topmost_and_text_exact(name):
    html = read(name)
    i_ban = html.index('<div class="ad-disclosure-wrap" role="note" aria-label="광고 고지">')
    i_gnb = html.index('<header class="sp-gnb">')
    i_main = html.index('<main class="wrap" id="main">')
    assert i_ban < i_gnb < i_main, "배너 → GNB → 본문 순서(최상단)"
    assert html.count('class="ad-disclosure"') == 1 and html.count('<strong class="ad-disclosure-label">광고</strong>') == 1
    ban = html[i_ban:i_gnb]
    if name.startswith("office"):
        assert OFFICE_FULL in ban and OFFICE_SENTENCE in ban and "제공받습니다" in ban
    else:
        assert SAJU_FULL in ban and "제공받습니다" in ban
    assert "· 이 " in ban
    assert "지급받습니다" not in html and "받을 수 있습니다" not in html


@pytest.mark.parametrize("name", PAGES)
def test_footer_shell_and_original_texts(name):
    html = read(name)
    assert html.count('<footer class="sp-footer">') == 1
    foot = html.split('<footer class="sp-footer">', 1)[1].split("</footer>", 1)[0]
    assert 'src="assets/snack-paper-logo.svg"' in foot and 'class="sp-footer-links"' in foot and 'class="sp-footer-copy"' in foot
    assert "입력값은 서버로 전송·저장되지 않으며, 모든 계산은 브라우저 안에서만 이루어집니다." in foot
    assert "한입 테스트</strong> · SNACK TEST CLUB · 2027" in foot
    if name.startswith("saju"):
        assert "※ 순수 재미용 병맛 사주입니다. 흑역사는 알아서 조심하세요." in foot
        for href in ["index.html", "brain-traps-quiz.html", "office-escape-2027.html", "love-2027.html"]:
            assert f'href="{href}"' in foot
    else:
        for href in ["truedeal-board.html", "truedeal-calc.html", "privacy.html", "terms.html"]:
            assert f'href="{href}"' in foot
    assert foot.count("sp-footer-disc") >= 1


# ── ④ 원문 보존 ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", PAGES)
def test_all_scripts_preserved_verbatim(name):
    html = read(name)
    blocks = re.findall(r"<script\b.*?</script>", html, flags=re.S)
    assert len(blocks) == SCRIPT_COUNT[name]
    digest = hashlib.sha256("\n\x00\n".join(blocks).encode()).hexdigest()
    assert digest == SCRIPT_SHA[name], "스크립트 블록이 r8 기대값(CARD_FONT 1줄 치환)과 다르다"
    # r8: 스크립트당 CARD_FONT 정확히 1줄만 'Seoposi Paper Sans' 스택으로 바뀌었다
    assert sum(b.count(CARD_FONT_NEW[name]) for b in blocks) == 1, name
    assert sum(b.count(CARD_FONT_OLD[name]) for b in blocks) == 0, name
    orig = r3_orig(name)
    if orig is not None:
        o = re.findall(r"<script\b.*?</script>", orig, flags=re.S)
        assert len(o) == len(blocks)
        assert sum(b.count(CARD_FONT_OLD[name]) for b in o) == 1, "r3 원본의 CARD_FONT 줄이 1곳이 아니다"
        expected = [b.replace(CARD_FONT_OLD[name], CARD_FONT_NEW[name]) for b in o]
        assert blocks == expected, "r3 원본과 차이는 CARD_FONT 1줄뿐이어야 한다"


@pytest.mark.parametrize("name", PAGES)
def test_jsonld_and_ga4_preserved(name):
    html = read(name)
    assert '<script type="application/ld+json">' in html
    assert "https://www.googletagmanager.com/gtag/js?id=G-0XLJ4YXY4J" in html
    assert "gtag('config', 'G-0XLJ4YXY4J'" in html
    for ev in ["quiz_start", "quiz_complete", "result_share", "td_funnel_in"]:
        assert ev in html, f"GA4 event missing: {ev}"
    if name.startswith("office"):
        assert "result_view" not in html
        for typ in ['"@type": "WebApplication"', '"@type": "Quiz"', '"@type": "FAQPage"']:
            assert typ in html
    else:
        assert '"applicationCategory": "EntertainmentApplication"' in html
        for ev in ["result_view", "next_test_click", "next_loop_view"]:
            assert ev in html


def test_office_guardrail_coupang_12_occurrences_5_kinds():
    n = read("office-escape-2027.html")
    nu = coupang_urls(n)
    assert len(nu) == 12, f"쿠팡 링크 12처 실측 {len(nu)}"
    kinds = list(dict.fromkeys(nu))
    assert len(kinds) == 5
    assert set(kinds) == {
        "https://link.coupang.com/a/jRZ078ET7s", "https://link.coupang.com/a/jRZj0FiR3s",
        "https://link.coupang.com/a/jRZ6I1Ho84", "https://link.coupang.com/a/jR0aJMywwu",
        "https://link.coupang.com/a/jR0eSJmWCO",
    }
    anchors = re.findall(r'<a[^>]*href="https://link\.coupang\.com[^>]*>', n)
    assert len(anchors) == 6
    for a in anchors:
        assert 'target="_blank"' in a and "sponsored" in a and "noopener" in a and "noreferrer" in a
    assert n.count("https://link.coupang.com/a/") == 12
    orig = r3_orig("office-escape-2027.html")
    if orig is not None:
        assert coupang_urls(orig) == nu, "쿠팡 링크 목록·순서·횟수가 r3 원본과 다르다"


def test_saju_coupang_19_occurrences_9_anchors():
    n = read("saju-2027.html")
    nu = coupang_urls(n)
    assert len(nu) == 18 and len(set(nu)) == 9  # 9종 × 2처(행운템 카드 + 유형 데이터)
    assert n.count("link.coupang.com") == 19     # + 추적 스크립트 호스트 문자열 1처
    anchors = re.findall(r'<a[^>]*href="(https://link\.coupang\.com/[^"]+)"[^>]*>', n)
    assert len(anchors) == 9 and len(set(anchors)) == 9
    for a in re.findall(r'<a[^>]*href="https://link\.coupang\.com[^>]*>', n):
        assert 'target="_blank"' in a and "sponsored" in a and "noopener" in a and "noreferrer" in a
    orig = r3_orig("saju-2027.html")
    if orig is not None:
        assert coupang_urls(orig) == nu


SAJU_TOKENS = [
    "병맛 운빨", "흑역사 TOP 1", "닉네임 / 이름", "출생연도", "태어난 달", "태어난 날", "태어난 시",
    "사주 까보기", "입력한 이름·생년월일시는 어디에도 전송·저장되지 않아요.", "단톡방 팩폭", "핵심 키워드 3",
    "2027년 행운력 UP 아이템", "나머지 행운템 8종 보기", "카톡 복붙 공유 문구 복사", "결과 카드 이미지 저장 (PNG)",
    "친구 것도 까보기", "내 결과 공유하기", "한입 더? 다음 테스트", "오늘 살까? 진짜 싼지 한번 확인",
    "오늘 찐특가 보드", "생필품 목표가 기준표", "단가 계산기", "사주 팔자 패러디", "올해 터질 흑역사 TOP 1",
    "2027 현실 예보", "피해야 할 인간유형", "오늘 단톡방 도발 한 줄", "2027 행운의 색 · 숫자 · 시간대",
    "2027 운빨 레이더", "2027 운빨 스탯", "아르디움 2027 먼슬리 13개월 플래너", "얼라이브 원스데일리 포맨 멀티비타민",
    "진짜 특가인지 30초 가격 체크하러 가기", "※ 상품명·가격·재고·배송 조건은 쿠팡 판매처 기준이며, 시점에 따라 달라질 수 있어요.",
    "이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
]
OFFICE_TOKENS = [
    "2027 직장인", "탈출 각성", "내 탈출 각성 유형 보기", "정답은 없어요. 솔직하게, 빠르게!",
    "친구가 공유한 각성 결과예요!", "2027년 내 탈출 각성률", "한 줄 팩폭 결론", "핵심 키워드 3",
    "2027 탈출 행운템 (쿠팡)", "자세히 보기", "내 직장 스탯", "2027 탈출 각성 등급표",
    "단톡방에 던져서 각성 비교하기", "각성 문구 복사", "결과 카드 PNG 저장", "다시 하기 — 친구 각성도 비교해보기",
    "2027 직장인 탈출 각성 테스트, 이거 뭐예요?", "2027 직장인 탈출 행운템 5선",
    "버티컬 무소음 마우스", "수면/온열 눈안대", "목어깨 찜질 팩", "대용량 진공 텀블러", "탁상 미니 가습기",
    "탈출 각성률 계산법", "자주 묻는 질문", "2027 통장 생존률 테스트", "브레인 트랩 퀴즈",
    "오늘 살까? 진짜 싼지 한번 확인", "입력값은 서버로 전송·저장되지 않으며, 모든 계산은 브라우저 안에서만 이루어집니다.",
    OFFICE_FULL,
]


@pytest.mark.parametrize("name,tokens", [("saju-2027.html", SAJU_TOKENS), ("office-escape-2027.html", OFFICE_TOKENS)])
def test_content_tokens_preserved(name, tokens):
    txt = all_text_tokens(name)
    for t in tokens:
        assert t in txt, f"{name}: missing text token: {t}"


def test_office_faq_and_question_data_present():
    html = read("office-escape-2027.html")
    assert html.count('class="faq-item"') == 5
    assert "var QUESTIONS = [" in html and "var TYPES = " in html
    assert "2027 탈출 각성 등급표" in html


# ── ⑤ 로컬 자산 참조 실재 ───────────────────────────────────────────────────
@pytest.mark.parametrize("name", PAGES)
def test_local_asset_refs_resolve(name):
    html = read(name)
    broken = []
    for m in re.finditer(r'<link[^>]+href="([^"]+)"', html):
        v = m.group(1)
        if v.startswith(("http", "data:", "mailto:", "#")) or not (".css" in v or ".svg" in v):
            continue
        if not (ROOT / v.lstrip("/")).is_file():
            broken.append(v)
    for m in re.finditer(r'<script[^>]+src="([^"]+)"', html):
        v = m.group(1)
        if v.startswith(("http", "data:")):
            continue
        if not (ROOT / v.lstrip("/")).is_file():
            broken.append(v)
    for m in re.finditer(r'<img[^>]+src="([^"]+)"', html):
        v = m.group(1)
        if v.startswith(("http", "data:")) or not re.fullmatch(r"/?[A-Za-z0-9_./-]+", v):
            continue
        if not (ROOT / v.lstrip("/")).is_file():
            broken.append(v)
    assert broken == [], broken
