# -*- coding: utf-8 -*-
"""통합 배포 패치(2027-01-01) 회귀 테스트 — G마켓 큐레이터 멀티몰 + 커뮤니티 6곳 OFF + 대가성 배너.

검증 범위(배포 트리에 실제로 들어간 파일만 검사한다 · 외부 요청 0):
  1. 지정 대가성 문구(제공받습니다) 정확 일치 · #FFE066 배경 · #1F1B2E 글자
     (truedeal-board.html · office-escape-2027.html 최상단 배너)
  2. G마켓 큐레이터 링크 JSON: 공개 슬롯 5종 실링크(오메가3 phszMSMg 포함) · public 전용 스키마
     · 인기 순위(public.popularity_rank) 순 정렬 · 내부 관리·수익 필드 0건
  3. 소비자 화면·정적 HTML 에 내부 지표 미노출 (2027-01-02 공개 JSON 정화 반영)
  4. 커뮤니티 6곳 링크 카드 모듈: 전량 OFF(enabled_ids []) · 라이브 차단(0 HTTP)
  5. 법적 5페이지: {{CONTACT_EMAIL}} 0건 · 이메일 반영 · 미확정 치환자는 그대로 보존
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PHRASE = (
    "이 사이트의 일부 링크는 쿠팡 파트너스 및 G마켓 큐레이터 활동의 일환으로, "
    "이에 따른 일정액의 수수료를 제공받습니다."
)
# Snack Paper v1(P0-2·P0-1) 보드의 대가성 문구 — 같은 법정 문장에서 '이 사이트의 일부 링크는 ' 접두만 생략.
# (축약·변형 0 · 조건부 표현 0 · r4 에서 truedeal-board.html 이 Snack Paper v1 으로 재구성되며 계약 갱신)
PHRASE_SNACK_PAPER = (
    "쿠팡 파트너스 및 G마켓 큐레이터 활동의 일환으로, "
    "이에 따른 일정액의 수수료를 제공받습니다."
)
URL_PREFIX = "https://link.gmarket.co.kr/gate/curator/"
REAL_LINKS = [
    "https://link.gmarket.co.kr/gate/curator/hktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/gktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/3ktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/CltzMSMg",
]
OMEGA_LINK = "https://link.gmarket.co.kr/gate/curator/phszMSMg"
# 보드 정적 카드 순서(2027-01-02 TOP5: 1 지후 · 2 오메가3 · 3 알참참 · 4 도드람 · 5 시그니앙)
# (보드 정적 스냅샷은 기존 순서를 그대로 보존한다 — 공개 JSON 슬롯은 public 필드만 담는다)
BOARD_LINKS_ORDER = [
    "https://link.gmarket.co.kr/gate/curator/hktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/3ktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/CltzMSMg",
    "https://link.gmarket.co.kr/gate/curator/gktzMSMg",
    OMEGA_LINK,
]
EXCLUDED_CATEGORIES_6 = ["상품권", "여행", "티켓", "중고", "주류", "성인용"]
PUBLIC_KEYS = {
    "mall", "mall_label", "display_name", "popularity_rank", "enabled", "url",
    "link_status", "unit_badge", "popularity_badge",
}
# 2027-01-02 추가: 실판매가(쿠폰가)·쿠폰 조건·쿠팡 현재가 비교 배지 필드
PRICE_KEYS = {
    "price_label", "price_note", "compare_label", "compare_url", "compare_note",
}


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _links_doc() -> dict:
    return json.loads(_read("data/gmarket_curator_links.json"))


# ── 1. 대가성 배너 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("page", ["truedeal-board.html", "office-escape-2027.html"])
def test_designated_banner_phrase_exact(page):
    text = _read(page)
    assert "지급받습니다" not in text                      # 폐기된 초안 문구 0
    assert "받을 수 있습니다" not in text                   # 조건부 표현 0
    if page == "truedeal-board.html":
        # Snack Paper v1(P0-2): 최상단 .adbar 안에 '광고' 칩 + 지정 문장 정확 보존
        # 법정 문구는 상단 바 1회 + 푸터 1회 = 정확히 2회(반복 고지 0)
        assert PHRASE_SNACK_PAPER in text
        assert text.count(PHRASE_SNACK_PAPER) == 2
        m = re.search(r'<div class="adbar" role="note"[^>]*>(.*?)</div>\s*</div>', text, re.S)
        assert m is not None
        block = m.group(0)
        assert '<span class="tag">광고</span>' in block and PHRASE_SNACK_PAPER in block
        assert "제공받습니다" in block
        # 기존 쿠팡 파트너스·G마켓 큐레이터 고지는 삭제하지 않고 잔존한다
        assert "쿠팡 파트너스 제휴 링크(AF7062424)" in text and "G마켓 큐레이터" in text
    else:
        assert PHRASE in text
        # 기존 쿠팡 파트너스 고지는 삭제하지 않고 잔존한다
        assert "이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다." in text
        # r5: office-escape-2027.html 도 Snack Paper v1(바이럴 2종)으로 재구성 — 최상단 배너는
        #     .ad-disclosure-wrap(role=note) > .wrap > p.ad-disclosure 안에 '광고' 라벨 칩 + 지정 문장
        m = re.search(r'<div class="ad-disclosure-wrap" role="note" aria-label="광고 고지">.*?</div>\s*</div>', text, re.S)
        assert m is not None
        block = m.group(0)
        assert '<strong class="ad-disclosure-label">광고</strong>' in block and PHRASE in block
        assert "제공받습니다" in block
        # 배너는 문서 최상단(첫 헤더 GNB 보다 앞)
        assert text.index('<div class="ad-disclosure-wrap"') < text.index('<header class="sp-gnb">')


def test_banner_colors_are_yellow_bg_and_dark_ink():
    board = _read("truedeal-board.html")
    # Snack Paper v1(P0-2): #FFE066 는 '광고' 칩 전용 · 바탕 #FFF9DB · 짙은 잉크 글자
    assert "--ad:#FFE066" in board and "--ad-bg:#FFF9DB" in board and "--ad-line:#F0DE8E" in board
    assert re.search(r"\.adbar\{[^}]*background:var\(--ad-bg\)[^}]*border-bottom:1px solid var\(--ad-line\)", board)
    assert re.search(r"\.adbar \.tag\{[^}]*background:var\(--ad\)[^}]*color:#3D3400", board)
    assert re.search(r"\.adbar p\{[^}]*color:#5C5222", board)
    stripped = re.sub(r"/\*.*?\*/", "", re.sub(r"<!--.*?-->", "", board, flags=re.S), flags=re.S)
    assert stripped.count("#FFE066") == 1
    # r5: office-escape-2027.html 은 Snack Paper v1(바이럴 2종) — 인라인 CSS 0 · 스타일은 assets/viral2-office-escape.css
    office = _read("office-escape-2027.html")
    office_css = _read("assets/viral2-office-escape.css")
    assert "<style" not in office
    assert "--sp-ad:#FFE066" in _read("assets/snack-paper.css")          # 공통 셸 정본 토큰(광고 칩 전용)
    assert ".ad-disclosure-wrap{background:#FFE066" in office_css
    assert re.search(r"\.ad-disclosure\{[^}]*color:#3D3400", office_css)
    assert ".ad-disclosure-label{" in office_css and "color:#FFE066" in office_css
    assert "background:#FFE066" not in office          # 배너 배경은 페이지 CSS(.ad-disclosure-wrap) 한 곳뿐


# ── 2. G마켓 큐레이터 링크 데이터 ───────────────────────────────────────────
def test_curator_links_public_whitelist_and_real_links():
    doc = _links_doc()
    hot = [s for s in doc["slots"] if s.get("kind") == "gmarket_hot"]
    assert len(hot) == 5
    assert "internal_management" not in doc                 # 2027-01-02 공개 JSON 정화
    for s in doc["slots"]:
        assert set(s.keys()) == {"slot_id", "deal_id", "kind", "example_only", "public"}
        keys = set(s["public"].keys())
        assert PUBLIC_KEYS <= keys
        if s.get("kind") == "gmarket_hot":
            assert keys == PUBLIC_KEYS | PRICE_KEYS          # 5종 모두 실판매가·비교 필드 포함
        else:
            assert keys == PUBLIC_KEYS                     # 예시·focus 슬롯은 기존 공개 필드만
        if s["public"]["url"]:
            assert s["public"]["url"].startswith(URL_PREFIX)
    for s in doc["example_slots"]:
        assert set(s.keys()) == {"slot_id", "deal_id", "kind", "example_only", "public"}
    by_id = {s["slot_id"]: s["public"] for s in hot}
    assert [by_id[sid]["url"] for sid in ("gm-hot-01", "gm-hot-02", "gm-hot-04", "gm-hot-05")] == REAL_LINKS
    for sid in ("gm-hot-01", "gm-hot-02", "gm-hot-03", "gm-hot-04", "gm-hot-05"):
        assert by_id[sid]["enabled"] is True
        assert by_id[sid]["link_status"] == "issued_live"
    assert by_id["gm-hot-03"]["url"] == OMEGA_LINK
    omega = by_id["gm-hot-03"]
    assert "오메가3" in omega["display_name"]
    # 5종 실판매가(쿠폰가) label + 정가/쿠폰 메모가 모두 존재
    for s in hot:
        p = s["public"]
        assert p["price_label"].endswith("(쿠폰가)") and "원" in p["price_label"]
        assert "정가" in p["price_note"]
    # 쿠팡 비교: compare_url 은 link.coupang.com 만 허용 · 확인 불가 상품(지후떡뻥)은 "" 유지
    for sid, p in by_id.items():
        if p["compare_url"]:
            assert p["compare_url"].startswith("https://link.coupang.com/")
            assert p["compare_label"]
        if p["compare_label"]:
            assert p["compare_note"]
    assert by_id["gm-hot-01"]["compare_label"] == "" and by_id["gm-hot-01"]["compare_url"] == ""
    assert "19,000원" in by_id["gm-hot-02"]["compare_label"] and "2,100원 저렴" in by_id["gm-hot-02"]["compare_label"]
    assert "155,600원" in by_id["gm-hot-03"]["compare_label"] and "높음" in by_id["gm-hot-03"]["compare_label"]
    assert "30,860원" in by_id["gm-hot-04"]["compare_label"] and "9,380원 저렴" in by_id["gm-hot-04"]["compare_label"]
    assert "15,900원" in by_id["gm-hot-05"]["compare_label"] and "4,200원 저렴" in by_id["gm-hot-05"]["compare_label"]
    # 시그니앙75 쿠폰가 16,900원 → 1매당 12.1원 재계산
    assert by_id["gm-hot-02"]["price_label"] == "16,900원 (쿠폰가)"
    assert by_id["gm-hot-02"]["unit_badge"] == "약 12.1원/매"


def test_hot_slot_order_by_public_rank_mirrors_loader():
    doc = _links_doc()
    hot = [s for s in doc["slots"] if s.get("kind") == "gmarket_hot"]

    def displayable(s):
        return bool(s.get("public")) and s["public"].get("mall") == "gmarket"

    def key(s):
        rank = s["public"]["popularity_rank"] or 9999
        return (rank, s["slot_id"])

    ordered = sorted([s for s in hot if displayable(s)], key=key)
    assert [s["slot_id"] for s in ordered] == ["gm-hot-01", "gm-hot-03", "gm-hot-04", "gm-hot-05", "gm-hot-02"]
    # 2027-01-02 최신 TOP5 순위(구매 건수 기준): 1 지후 · 2 오메가3 · 3 알참참 · 4 도드람 · 5 시그니앙
    ranks = {s["slot_id"]: s["public"]["popularity_rank"] for s in hot}
    assert ranks == {"gm-hot-01": 1, "gm-hot-02": 5, "gm-hot-03": 2, "gm-hot-04": 3, "gm-hot-05": 4}
    # 로더 JS 도 같은 공개 정렬(인기 순위 오름차순 · 같으면 slot_id 순)을 구현하고 내부 관리 필드를 쓰지 않는다
    js = _read("gmarket_multimall_card.js")
    assert "compareHotSlots" in js
    assert "popularity_rank" in js
    assert "internal_management" not in js
    assert "expected_commission" not in js
    assert "tierOf" not in js
    # 소비자 뷰모델은 public 만 읽는다
    view = js[js.index("function toPublicView"):js.index("/* ── 4. 스타일 주입")]
    assert "internal_management" not in view
    assert "slot.public" in view or "slot && slot.public" in view

    # public 이 없거나 G마켓 슬롯이 아니면 표시하지 않는다
    assert not displayable({})
    assert not displayable({"public": {}})
    assert not displayable({"public": {"mall": "coupang"}})


def test_focus_slots_clean_and_public_json_has_no_internal_fields():
    doc = _links_doc()
    assert "internal_management" not in doc
    raw = _read("data/gmarket_curator_links.json")
    for tok in ("internal_management", "expected_commission", "effective_rate", "conversion_rate",
                "commission_note", "unit_badge_basis", "gmv_krw", "avg_order_krw",
                "excluded_categories", "tier_rule", "promotion_note"):
        assert tok not in raw, tok
    schema_raw = _read("data/gmarket_curator_links.schema.json")
    for tok in ("internal_management", "expected_commission", "effective_rate", "commission_note"):
        assert tok not in schema_raw, tok

    focus = [s for s in doc["slots"] if s.get("kind") == "focus"]
    assert len(focus) == 10
    for s in focus:
        assert s["public"]["url"] == "" and s["public"]["enabled"] is False
        name = s["public"]["display_name"]
        assert not any(cat in name for cat in EXCLUDED_CATEGORIES_6), name


# ── 3. 소비자 화면 내부 지표 미노출 ─────────────────────────────────────────
INTERNAL_TOKEN_RES = [
    r"\bdirect\b", r"\btraffic\b", r"수수료율", r"예상\s*수수료", r"기대\s*수수료",
    r"expected_commission", r"effective_rate", r"전환율", r"(?<![\d.])10\s*%", r"(?<![\d.])8\.9\s*%",
    r"(?<![\d.])8\.0\s*%", r"(?<![\d.])8\.2\s*%", r"(?<![\d.])6\.9\s*%", r"commission_note",
]


def test_board_html_and_js_expose_no_internal_gmarket_tokens():
    board = _read("truedeal-board.html")
    # 내부 관리 필드를 보드에 인라인으로 넣지 않는다 — P0-2 는 public 필드만 정적 스냅샷으로 내장
    assert "internal_management" not in board
    assert "data/gmarket_curator_links.json" not in board        # 런타임 fetch 0(정적 스냅샷)
    for pat in INTERNAL_TOKEN_RES:
        assert re.search(pat, board) is None, pat
    # G마켓 TOP 5 정적 스냅샷: 5장 · 순서 [01,04,05,02,03] · 실링크 5종(오메가3 포함)
    assert board.count('data-gmm-kind="gmarket_hot"') == 5
    slots = re.findall(r'<article class="deal gdeal gmm-card" data-gmm-slot="(gm-hot-\d+)"', board)
    assert slots == ["gm-hot-01", "gm-hot-04", "gm-hot-05", "gm-hot-02", "gm-hot-03"]
    links = re.findall(
        r'<a class="gmm-go" data-gmm-go="1" href="([^"]+)" target="_blank" rel="sponsored noopener noreferrer"',
        board,
    )
    assert links == BOARD_LINKS_ORDER
    assert board.count('data-gmm-go="1"') == 5
    omega = re.search(
        r'<article class="deal gdeal gmm-card" data-gmm-slot="gm-hot-03".*?</article>', board, re.S
    ).group(0)
    assert "오메가3" in omega
    assert f'href="{OMEGA_LINK}"' in omega
    assert "링크 준비 중" not in omega
    assert "data-gmm-pending" not in board
    # 2027-01-02: 카드 안 굵은 실판매가(price_label) + 쿠팡 비교 배지 + 쿠폰 조건 메모
    assert board.count('class="gprice num"') == 5
    assert 'class="gprice-note"' in board and board.count('class="gprice-note"') == 5
    assert '16,900원 <small>(쿠폰가)</small>' in board
    assert '약 12.1원/매' in board and '1봉 약 2,418원' in board and '1정 약 298원' in board
    assert board.count('class="gcompare ') == 4
    assert '쿠팡 19,000원 → G마켓 2,100원 저렴' in board
    assert '쿠팡 30,860원 → G마켓 9,380원 저렴' in board
    assert '쿠팡 15,900원 → G마켓 4,200원 저렴' in board
    assert '쿠팡 155,600원보다 5,400원 높음' in board
    assert board.count('href="https://link.coupang.com/a/') == 3
    # 커뮤니티 OFF 영역도 소비자 화면용 정적 마크업만 둔다(4곳 · 루리웹/에펨코리아 0 · 외부 링크 0)
    assert 'data-community-state="off"' in board
    assert 'data-community-enabled="[]"' in board
    assert "루리웹" not in board and "ruliweb" not in board.lower()
    assert "에펨코리아" not in board and "fmkorea" not in board.lower()
    assert "6곳" not in board

    js = _read("gmarket_multimall_card.js")
    # 로더는 공개 필드(public)만 읽는다 — 내부 관리·수익 지표 참조 0(2027-01-02 공개 JSON 정화 반영)
    assert "textContent = String(text)" in js
    assert "internal_management" not in js
    assert "expected_commission" not in js
    assert "commission_note" not in js
    assert "effective_rate" not in js
    assert "수수료" not in js
    view = js[js.index("function toPublicView"):js.index("/* ── 4. 스타일 주입")]
    # 2027-01-02: 로더도 price_label(굵은 실판매가) + compare_label(쿠팡 비교 배지)를 렌더한다
    assert "priceLabel" in view and "compareLabel" in view and "compareUrl" in view
    assert "isSafeCompareUrl" in js
    assert "gmm-price" in js and "gmm-compare" in js and "is-cheaper" in js and "is-higher" in js


# ── 4. 커뮤니티 6곳 링크 카드 모듈 (기본 전량 OFF · 0 HTTP) ─────────────────
def test_community_sources_all_off_by_default():
    cfg = json.loads(_read("config/community_sources.json"))
    ids = [s["id"] for s in cfg["sources"]]
    assert ids == ["ppomppu", "clien", "ruliweb", "coolenjoy", "quasarzone", "fmkorea"]
    assert all(s["enabled"] is False for s in cfg["sources"])
    by_id = {s["id"]: s for s in cfg["sources"]}
    # 루리웹(11:18 거절)·에펨코리아(20:32 거절) → 영구 제외
    for sid in ("ruliweb", "fmkorea"):
        assert by_id[sid]["approval_status"] == "rejected"
        assert by_id[sid]["permanently_excluded"] is True
        assert by_id[sid]["enabled"] is False
    # 나머지 4곳(뽐뿌·클리앙·쿨엔조이·퀘이사존): 기존과 동일 허락 대기
    for sid in ("ppomppu", "clien", "coolenjoy", "quasarzone"):
        assert by_id[sid]["approval_status"] == "pending"
        assert by_id[sid].get("permanently_excluded") is not True
    policy = cfg["policy"]
    assert policy["live_collection_default"] == "OFF"
    assert policy["price_history_storage"] is False
    assert policy["allowed_output_fields"] == ["title", "published_at", "source_url", "source_badge"]


def test_community_adapter_status_reports_enabled_empty_and_zero_http():
    import community_link_adapter as cla

    adapter = cla.CommunityLinkAdapter(ROOT / "config" / "community_sources.json", env={})
    status = adapter.status_report()
    assert status["enabled_ids"] == []
    assert status["enabled_count"] == 0
    assert status["http_calls_total"] == 0
    assert status["live_fetch_enabled_in_build"] is False
    assert cla.LIVE_FETCH_ENABLED_IN_BUILD is False
    assert cla.PRICE_HISTORY_ENABLED is False
    for sid in ("ppomppu", "clien", "ruliweb", "coolenjoy", "quasarzone", "fmkorea"):
        assert adapter.is_enabled(sid) is False
    # 허락 없이 켜지 않은 소스의 fetch 는 건너뛴다(0 HTTP)
    out = adapter.fetch("ppomppu")
    assert getattr(out, "http_calls", 0) == 0
    assert status["http_calls_total"] == 0


# ── 5. 법적 5페이지 · 이메일 · 미확정 치환자 ────────────────────────────────
LEGAL_PAGES = ["about.html", "privacy.html", "terms.html", "contact.html", "404.html"]


def test_legal_pages_email_filled_and_placeholders_preserved():
    total_operator = total_retention = 0
    for name in LEGAL_PAGES:
        text = _read(name)
        assert "{{CONTACT_EMAIL}}" not in text, name
        assert "seoposi.help@gmail.com" in text, name
        total_operator += text.count("{{OPERATOR_NAME}}")
        total_retention += text.count("{{GA4_RETENTION}}")
    assert total_operator == 0      # 치환 완료 — finalize_placeholders_r6.py
    assert total_retention == 0      # 치환 완료 — finalize_placeholders_r6.py


def test_no_goldbox_history_file_and_no_pipeline_reference_in_data():
    assert not (ROOT / "data" / "goldbox_history.json").exists()
    wf = _read(".github/workflows/update-deals.yml")
    assert "goldbox_history" not in wf
    assert "TRUEDEAL_ENABLE_COUPANG_HISTORY=1" not in wf
