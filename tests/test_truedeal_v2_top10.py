# -*- coding: utf-8 -*-
"""TrueDeal Radar v2.0 — 찐특가 TOP 10 + 수동 링크 검증·랭킹 CLI 계약 테스트.

검증 범위 (0 API · 0 HTTP · 네트워크 소켓 미사용)
  A. data/truedeal_top10.json — 스키마 · 소비자 공개 필드만 · 가격 null/양수 · 지어내기 0 · 재현성 ·
     최종진 님 2027-01-02 확정 실데이터 8종 — 02:32 KST 6종 + 14:05 KST G마켓 검증 2종(할인율 순)
  B. scripts/verify_and_rank_top10.py — --dry-run / --inbox / --out / --max · goldbox_history 가드
  C. 검증 규칙 — URL 화이트리스트 · 중복 · 적립 제외 6종 · 필수 필드/양수 · 기준선 출처 · 내부 필드 제거 · 할인율 랭킹
  D. truedeal-board.html v2.0 — 섹션 순서(TOP 10 → 쿠팡 → G마켓 → 커뮤니티) · TOP 10 마크업/스크립트 ·
     r8-FINALIZED Snack Paper v1 계약(대가성 문구·#FFE066·폰트·G마켓 실링크·커뮤니티 OFF) 보존
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CLI_PATH = ROOT / "scripts" / "verify_and_rank_top10.py"
_spec = importlib.util.spec_from_file_location("verify_and_rank_top10", CLI_PATH)
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)  # noqa: E402

TOP10_JSON = ROOT / "data" / "truedeal_top10.json"
INBOX_JSON = ROOT / "data" / "manual_deal_inbox.json"
BOARD = ROOT / "truedeal-board.html"

PUBLIC_ITEM_KEYS = {
    "rank", "deal_id", "title", "mall", "mall_label", "url", "category",
    "final_price", "price_label", "sale_price", "coupon_price", "coupon_applied", "unit_note",
    "gmarket_price", "coupang_price", "baseline_price", "baseline_source",
    "source_badge", "confirmed_axes", "axis_total",
    "discount_pct", "savings_vs_baseline_pct", "savings_vs_other_mall_pct",
    "top10_score", "rank_reason", "note", "checked_at",
}
PRICE_KEYS = ("final_price", "sale_price", "coupon_price", "gmarket_price", "coupang_price", "baseline_price")
INTERNAL_TOKENS = [
    "internal_management", "expected_commission", "effective_rate", "conversion_rate",
    "commission_note", "unit_badge_basis", "gmv_krw", "avg_order_krw",
    "tier", "clicks", "orders", "direct", "traffic",
]
EXCLUDED_6 = ["상품권", "여행", "티켓", "중고", "주류", "성인용"]
PHRASE_SNACK_PAPER = (
    "쿠팡 파트너스 및 G마켓 큐레이터 활동의 일환으로, "
    "이에 따른 일정액의 수수료를 제공받습니다."
)
REAL_GMARKET_LINKS = [
    "https://link.gmarket.co.kr/gate/curator/hktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/gktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/3ktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/CltzMSMg",
]
# 9913c61 라이브 반영: TOP5 순위 [01,04,05,02,03] + 오메가3 실링크(phszMSMg) 포함 5종
OMEGA_GMARKET_LINK = "https://link.gmarket.co.kr/gate/curator/phszMSMg"
BOARD_GMARKET_LINKS = [
    "https://link.gmarket.co.kr/gate/curator/hktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/3ktzMSMg",
    "https://link.gmarket.co.kr/gate/curator/CltzMSMg",
    "https://link.gmarket.co.kr/gate/curator/gktzMSMg",
    OMEGA_GMARKET_LINK,
]
TOP10_URL_RE = re.compile(
    r"^https://link\.(?:coupang\.com/a/[A-Za-z0-9]{4,32}|gmarket\.co\.kr/gate/curator/[A-Za-z0-9_-]{4,64})$"
)
NOW = "2027-01-02T14:07:54+09:00"


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _top10() -> dict:
    return json.loads(TOP10_JSON.read_text(encoding="utf-8"))


def _inbox() -> dict:
    return json.loads(INBOX_JSON.read_text(encoding="utf-8"))


def _entry(url="https://link.coupang.com/a/jWCKDg65i9", title="테스트 상품", sale_price=10000, **kw):
    e = {"deal_id": kw.pop("deal_id", "t-1"), "mall": kw.pop("mall", "coupang"), "url": url,
         "title": title, "category": kw.pop("category", "생활용품"), "sale_price": sale_price}
    e.update(kw)
    return e


def _run(tmp_path: Path, entries, extra=None, now=NOW):
    """inbox 를 tmp 에 쓰고 CLI 를 in-process 실행 → (exit_code, out_path, report_path)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    inbox = tmp_path / "inbox.json"
    inbox.write_text(json.dumps({"schema": cli.INBOX_SCHEMA, "entries": entries}, ensure_ascii=False),
                     encoding="utf-8")
    out = tmp_path / "out.json"
    report = tmp_path / "report.json"
    argv = ["--inbox", str(inbox), "--out", str(out), "--report", str(report), "--now", now]
    if extra:
        argv = extra + argv
    code = cli.main(argv)
    return code, out, report


def _report(tmp_path: Path, entries, extra=None):
    code, out, report = _run(tmp_path, entries, extra)
    assert code == 0
    return json.loads(report.read_text(encoding="utf-8")), (json.loads(out.read_text(encoding="utf-8")) if out.exists() else None)


# ══════════════════════════════════════════════════════════════════════════════
#  A. data/truedeal_top10.json — 소비자 출력 계약
# ══════════════════════════════════════════════════════════════════════════════
def test_top10_doc_schema_and_counts():
    d = _top10()
    assert d["schema"] == "truedeal.top10.v1" and d["version"] == "2.0"
    assert d["currency"] == "KRW" and d["max_items"] == 10
    assert d["count"] == len(d["items"]) == 8            # 확정 실데이터 8종 (상한 10 이하)
    assert [i["rank"] for i in d["items"]] == list(range(1, 9))
    assert d["summary"]["count"] == 8
    assert d["price_policy"]["unconfirmed"] is None       # 미확인은 null
    assert d["price_policy"]["baseline_sources"] == ["참가격 365일", "공개 기준선", "수동 확인가"]
    assert d["ranking_policy"]["score_max"] == 100
    assert d["ranking_policy"]["primary"].startswith("discount_pct")


def test_steering_confirmed_eight_deals_in_discount_order():
    """최종진 님 2027-01-02 확정 실데이터 8종 — 기존 6종 + G마켓 검증 2종, 할인율 순 그대로."""
    d = _top10()
    got = [(i["rank"], i["title"], i["mall"], i["final_price"], i["price_label"],
            i["gmarket_price"], i["coupang_price"], i["discount_pct"], i["url"]) for i in d["items"]]
    assert got == [
        (1, "오뚜기 토마토 케챂 (300g×2개)", "coupang", 2480, "실판매가", 6860, 2480, 63.8,
         "https://link.coupang.com/a/jXNJlFjveS"),
        (2, "알참참 HACCP 난각번호1번 유정란 60구", "gmarket", 21480, "쿠폰가", 21480, 30860, 30.4,
         "https://link.gmarket.co.kr/gate/curator/3ktzMSMg"),
        (3, "QCY 에일리 버즈 프로 (HT10 · 블루)", "coupang", 15250, "실판매가", 21130, 15250, 27.8,
         "https://link.coupang.com/a/jXNJlBmKD6"),
        (4, "크라운 밤양갱 4p + 팥양갱 4p (400g×10세트 · 총 80개)", "coupang", 21150, "실판매가", 29150, 21150, 27.4,
         "https://link.coupang.com/a/jXNJlHVWSG"),
        (5, "도드람한돈 1등급 등심꽃살 1kg (외 17종 택1)", "gmarket", 11700, "쿠폰가", 11700, 15900, 26.4,
         "https://link.gmarket.co.kr/gate/curator/CltzMSMg"),
        (6, "로지텍 MX Master 3S 무선 블루투스 에디션 마우스 (블랙 그래파이트 · 해외직구)", "gmarket", 68800, "쿠폰가", 68800, 88740, 22.5,
         "https://link.gmarket.co.kr/gate/curator/dfwzMSMg"),
        (7, "대건명가 돼지국밥 630g 5팩 + 사은품(양념장·소금)", "gmarket", 19580, "쿠폰가", 19580, 23350, 16.1,
         "https://link.gmarket.co.kr/gate/curator/efwzMSMg"),
        (8, "시그니앙75 오션 70매 20팩 캡형 아기물티슈", "gmarket", 16900, "쿠폰가", 16900, 19000, 11.1,
         "https://link.gmarket.co.kr/gate/curator/gktzMSMg"),
    ]
    pcts = [i["discount_pct"] for i in d["items"]]
    assert pcts == sorted(pcts, reverse=True)              # 할인율 내림차순
    # 기준선(이전 최저)은 케챂 2,510원 · 밤양갱 29,130원 2종만 확인, 나머지는 null(지어내기 0)
    base = [(i["baseline_price"], i["baseline_source"]) for i in d["items"]]
    assert base == [(2510, "수동 확인가"), (None, None), (None, None), (29130, "수동 확인가"), (None, None), (None, None), (None, None), (None, None)]
    # 주석·단가 메모 보존
    assert "역대 최저 2,510원 돌파" in d["items"][0]["note"] and d["items"][0]["unit_note"] == "100g당 413원"
    assert d["items"][1]["unit_note"] == "약 358원/구"
    assert "마트 5%+월첫세일 7% 쿠폰" in d["items"][1]["note"]
    assert d["items"][3]["unit_note"] == "세트당 2,115원"
    assert "배송비 2,500원" in d["items"][4]["note"] and d["items"][4]["unit_note"] == "100g당 약 1,170원"
    assert d["items"][7]["unit_note"] == "약 12.1원/매"
    # 2027-01-02 14:05 KST G마켓 실측 2종 — 쿠폰가·참고 표기 보존
    assert d["items"][5]["unit_note"] is None
    assert "해외직구(관세/부가세 별도 가능)" in d["items"][5]["note"]
    assert "카드 추가할인 시 63,990원" in d["items"][5]["note"] and d["items"][5]["checked_at"] == "2027-01-02T14:05:00+09:00"
    assert d["items"][6]["unit_note"] == "1팩(630g)당 3,916원"
    assert "즉시출고 999+ 옵션" in d["items"][6]["note"] and "사은품(양념장·소금)" in d["items"][6]["note"]
    assert d["items"][5]["top10_score"] == 33.8 and d["items"][6]["top10_score"] == 24.2
    # 요약 통계
    s = d["summary"]
    assert s["axes_confirmed"] == {"gmarket_price": 8, "coupang_price": 8, "baseline_price": 2}
    assert s["coupon_applied"] == 5 and s["all_axes_confirmed"] == 2
    assert s["unconfirmed_axes_left_null"] == 6 and s["discount_pct_confirmed"] == 8


def test_top10_items_are_public_only_no_internal_tokens():
    raw = TOP10_JSON.read_text(encoding="utf-8")
    low = raw.lower()
    for tok in INTERNAL_TOKENS:
        assert not re.search(r"\b" + re.escape(tok.lower()) + r"\b", low), tok
    assert "12345" not in raw and "8.9" not in raw        # inbox 에 넣은 샘플 내부 값이 새지 않음
    for it in _top10()["items"]:
        assert set(it.keys()) == PUBLIC_ITEM_KEYS           # 초과 키 0
        assert it["mall"] in ("coupang", "gmarket")
        assert it["mall_label"] == {"coupang": "쿠팡", "gmarket": "G마켓"}[it["mall"]]


def test_top10_prices_are_null_or_positive_int_and_coupon_first():
    for it in _top10()["items"]:
        for k in PRICE_KEYS:
            v = it[k]
            assert v is None or (isinstance(v, int) and not isinstance(v, bool) and v > 0), (it["deal_id"], k, v)
        if it["coupon_price"] is not None:
            assert it["coupon_price"] < it["sale_price"] and it["final_price"] == it["coupon_price"]
            assert it["price_label"] == "쿠폰가"
        elif it["coupon_applied"]:
            assert it["final_price"] == it["sale_price"] and it["price_label"] == "쿠폰가"
        else:
            assert it["final_price"] == it["sale_price"] and it["price_label"] == "실판매가"
        # 기준선이 null 이면 출처도 null (지어낸 출처 0)
        if it["baseline_price"] is None:
            assert it["baseline_source"] is None
        else:
            assert it["baseline_source"] in ("참가격 365일", "공개 기준선", "수동 확인가")
        # 확인 축 수 = 실제 non-null 축 수
        n = sum(1 for k in ("gmarket_price", "coupang_price", "baseline_price") if it[k] is not None)
        assert it["confirmed_axes"] == n and it["axis_total"] == 3
        # 할인율 = 가장 큰 절감률, 점수 = min(100, 할인율×1.5)
        pcts = [p for p in (it["savings_vs_baseline_pct"], it["savings_vs_other_mall_pct"]) if p is not None]
        assert it["discount_pct"] == (max(pcts) if pcts else None)
        assert it["top10_score"] == round(min(100.0, max(0.0, it["discount_pct"]) * 1.5), 1)


def test_top10_urls_are_whitelisted_and_never_example_tokens():
    for it in _top10()["items"]:
        assert TOP10_URL_RE.match(it["url"]), it["url"]
        assert not re.search(r"example|placeholder|sample|dummy", it["url"], re.I)
        assert "goldbox_history" not in it["url"].lower()


def test_top10_no_value_fabricated_from_inbox():
    """출력의 모든 가격은 inbox 원본과 한 치도 다르지 않아야 한다(미확인은 그대로 null)."""
    src = {e["deal_id"]: e for e in _inbox()["entries"] if isinstance(e, dict) and e.get("deal_id")}
    for it in _top10()["items"]:
        e = src[it["deal_id"]]
        assert it["title"] == e["title"] and it["url"] == e["url"]
        assert it["sale_price"] == e["sale_price"]
        assert it["coupon_price"] == e.get("coupon_price")
        assert it["coupon_applied"] == bool(e.get("coupon_applied"))
        assert it["note"] == e.get("note") and it["unit_note"] == e.get("unit_note")
        for k in ("gmarket_price", "coupang_price", "baseline_price"):
            assert it[k] == e.get(k), (it["deal_id"], k)       # null → null (지어내기 0)
        assert it["baseline_source"] == e.get("baseline_source")


def test_top10_is_deterministic_regeneration(tmp_path):
    out = tmp_path / "regen.json"
    code = cli.main(["--inbox", str(INBOX_JSON), "--out", str(out), "--now", NOW])
    assert code == 0
    assert out.read_bytes() == TOP10_JSON.read_bytes()


def test_sample_inbox_has_only_whitelisted_real_links_and_rejection_samples():
    doc = _inbox()
    assert doc["schema"] == "truedeal.manual_deal_inbox.v1"
    entries = doc["entries"]
    assert len(entries) == 16                             # 확정 8 + 거부 샘플 8
    raw = INBOX_JSON.read_text(encoding="utf-8")
    for tok in ("internal_management", "expected_commission", "effective_rate", "commission_note", "dev_note"):
        assert tok not in raw, tok                        # 2027-01-02 공개 인박스 정화
    for e in entries:
        assert "internal_management" not in e and "dev_note" not in e
        assert "goldbox_history" not in e or e["deal_id"] == "sample-goldbox-history"
        if e.get("deal_id", "").startswith("td-"):
            assert TOP10_URL_RE.match(e["url"]) and e["sale_price"] > 0


# ══════════════════════════════════════════════════════════════════════════════
#  B. CLI 옵션 · goldbox_history 가드
# ══════════════════════════════════════════════════════════════════════════════
def test_cli_dry_run_writes_nothing(tmp_path, capsys):
    out = tmp_path / "out.json"
    report = tmp_path / "report.json"
    code = cli.main(["--inbox", str(INBOX_JSON), "--out", str(out), "--report", str(report),
                     "--dry-run", "--now", NOW])
    assert code == 0
    assert not out.exists() and not report.exists()
    assert "dry-run" in capsys.readouterr().out


def test_cli_out_report_and_reject_reasons(tmp_path):
    code, out, report = _run(tmp_path, _inbox()["entries"])
    assert code == 0 and out.is_file() and report.is_file()
    rep = json.loads(report.read_text(encoding="utf-8"))
    assert rep["counts"] == {"entries": 16, "accepted": 8, "rejected": 8, "ranked": 8, "dropped_beyond_max": 0}
    reasons = rep["reject_reason_counts"]
    for key in ("duplicate_url", "excluded_category", "forbidden_goldbox_history",
                "invalid_sale_price", "missing_sale_price", "missing_title",
                "url_example_token_rejected", "url_not_whitelisted"):
        assert reasons.get(key, 0) >= 1, key
    assert rep["stripped_internal_fields"] == []      # 2027-01-02 공개 인박스 정화 — 제거할 내부 필드 0
    # 보고서에도 내부 값은 없다
    assert "12345" not in report.read_text(encoding="utf-8")
    assert "internal_management" not in report.read_text(encoding="utf-8")


def test_cli_max_option_limits_and_clamps(tmp_path):
    rep3, doc3 = _report(tmp_path / "a", _inbox()["entries"], ["--max", "3"])
    assert doc3["count"] == 3 and len(doc3["items"]) == 3
    assert [i["rank"] for i in doc3["items"]] == [1, 2, 3]
    assert rep3["counts"]["dropped_beyond_max"] == 5

    rep99, doc99 = _report(tmp_path / "b", _inbox()["entries"], ["--max", "99"])
    assert doc99["count"] == 8 and doc99["max_items"] == 10      # 상한 10 · 후보 8종 전부
    assert rep99["counts"]["ranked"] == 8


def test_cli_max_zero_is_rejected(tmp_path):
    code = cli.main(["--inbox", str(INBOX_JSON), "--out", str(tmp_path / "o.json"), "--max", "0"])
    assert code == 2 and not (tmp_path / "o.json").exists()


def test_cli_refuses_goldbox_history_output_path(tmp_path, capsys):
    out = tmp_path / "goldbox_history.json"
    code = cli.main(["--inbox", str(INBOX_JSON), "--out", str(out)])
    assert code == 3 and not out.exists()
    assert "goldbox_history" in capsys.readouterr().err
    # 변형 이름(--report 쪽)도 같은 가드
    code2 = cli.main(["--inbox", str(INBOX_JSON), "--out", str(tmp_path / "ok.json"),
                      "--report", str(tmp_path / "data_goldbox_history_v2.json")])
    assert code2 == 3


def test_cli_missing_or_broken_inbox_returns_2(tmp_path):
    assert cli.main(["--inbox", str(tmp_path / "nope.json"), "--out", str(tmp_path / "o.json")]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema": "other.schema", "entries": []}), encoding="utf-8")
    assert cli.main(["--inbox", str(bad), "--out", str(tmp_path / "o.json")]) == 2


def test_goldbox_history_never_created_in_tree():
    assert not list(ROOT.rglob("*goldbox_history*"))
    src = CLI_PATH.read_text(encoding="utf-8")
    assert "FORBIDDEN_OUTPUT_BASENAMES" in src and "guard_output_path" in src
    assert cli.FORBIDDEN_OUTPUT_BASENAMES == frozenset({"goldbox_history.json"})
    assert cli.GOLDBOX_HISTORY_POLICY == "disabled_per_toa"


def test_cli_uses_no_network_modules():
    src = CLI_PATH.read_text(encoding="utf-8")
    for mod in ("import requests", "urllib.request", "import socket", "http.client", "import urllib"):
        assert mod not in src, mod


# ══════════════════════════════════════════════════════════════════════════════
#  C. 검증 규칙
# ══════════════════════════════════════════════════════════════════════════════
def test_validate_url_whitelist_accepts_both_malls():
    ok_c, tok_c, r_c = cli.classify_url("https://link.coupang.com/a/jWCKDg65i9")
    ok_g, tok_g, r_g = cli.classify_url("https://link.gmarket.co.kr/gate/curator/hktzMSMg")
    assert (ok_c, tok_c, r_c) == ("coupang", "jWCKDg65i9", [])
    assert (ok_g, tok_g, r_g) == ("gmarket", "hktzMSMg", [])


@pytest.mark.parametrize("url,expect", [
    ("http://link.coupang.com/a/jWCKDg65i9", "url_scheme_rejected"),
    ("javascript:alert(1)", "url_scheme_rejected"),
    ("data:text/html,<script>1</script>", "url_scheme_rejected"),
    ("vbscript:msgbox(1)", "url_scheme_rejected"),
    ("file:///etc/passwd", "url_scheme_rejected"),
    ("https://www.coupang.com/vp/products/123", "url_not_whitelisted"),
    ("https://link.coupang.com.evil.com/a/jWCKDg65i9", "url_not_whitelisted"),
    ("https://user:pw@link.coupang.com/a/jWCKDg65i9", "url_credentials_rejected"),
    ("https://link.coupang.com/a/jWCKDg65i9?x=1", "url_query_rejected"),
    ("https://link.coupang.com/a/jWCKDg65i9#frag", "url_fragment_rejected"),
    ("https://link.coupang.com/a/jWCKDg 65i9", "url_whitespace_or_control"),
    ("https://link.coupang.com/a/jWCKDg65i9%20", "url_not_whitelisted"),
    ("https://link.coupang.com/a/ab", "url_not_whitelisted"),
    ("https://link.coupang.com/a/EXAMPLE01", "url_example_token_rejected"),
    ("https://link.gmarket.co.kr/gate/curator/EXAMPLE_CMP_01", "url_example_token_rejected"),
    ("https://link.gmarket.co.kr/gate/curator/placeholder0001", "url_example_token_rejected"),
    ("https://link.gmarket.co.kr/gate/curator/abc?ref=1", "url_query_rejected"),
])
def test_validate_url_rejects_untrusted(url, expect):
    mall, tok, reasons = cli.classify_url(url)
    assert mall is None and tok is None
    assert any(r.startswith(expect) for r in reasons), reasons


def test_mall_url_mismatch_and_invalid_mall_rejected(tmp_path):
    rep, _ = _report(tmp_path, [
        _entry(url="https://link.gmarket.co.kr/gate/curator/hktzMSMg", mall="coupang", deal_id="t-mis"),
        _entry(mall="naver", deal_id="t-mall"),
    ])
    rs = [r["reasons"] for r in rep["rejected"]]
    assert any("mall_url_mismatch" in r for r in rs)
    assert any(any(x.startswith("invalid_mall") for x in r) for r in rs)


def test_duplicates_by_url_and_title_rejected(tmp_path):
    rep, doc = _report(tmp_path, [
        _entry(deal_id="a", url="https://link.coupang.com/a/jWCKDg65i9", title="깨끗한나라 키친타월"),
        _entry(deal_id="b", url="https://link.coupang.com/a/jWCKDg65i9", title="다른 이름"),
        _entry(deal_id="c", url="https://link.coupang.com/a/jWCKDkiJc4", title="깨끗한나라  키친타월!"),
        _entry(deal_id="e", url="https://link.coupang.com/a/jWCKDpWhzg", title="완전 새 상품"),
    ])
    assert doc["count"] == 2
    reasons = {r["deal_id"]: r["reasons"] for r in rep["rejected"]}
    assert any(x.startswith("duplicate_url") for x in reasons["b"])
    assert any(x.startswith("duplicate_title") for x in reasons["c"])
    assert "e" not in reasons


def test_duplicate_deal_id_rejected(tmp_path):
    rep, doc = _report(tmp_path, [
        _entry(deal_id="same", url="https://link.coupang.com/a/jWCKDg65i9", title="상품 하나"),
        _entry(deal_id="same", url="https://link.coupang.com/a/jWCKDkiJc4", title="상품 둘"),
    ])
    assert doc["count"] == 1
    assert any(x.startswith("duplicate_deal_id") for x in rep["rejected"][0]["reasons"])


@pytest.mark.parametrize("group,kw", [
    ("상품권", "신세계 상품권 10만원"), ("여행", "제주 항공권 왕복"), ("티켓", "뮤지컬 티켓 2매"),
    ("중고", "중고 아이폰 15"), ("주류", "위스키 700ml"), ("성인용", "성인용품 세트"),
])
def test_excluded_categories_6_blocked_by_title(tmp_path, group, kw):
    rep, doc = _report(tmp_path, [_entry(title=kw)])
    assert doc["count"] == 0
    assert rep["rejected"][0]["reasons"][0] == "excluded_category:" + group


@pytest.mark.parametrize("group,cat", [
    ("상품권", "상품권"), ("여행", "국내투어"), ("티켓", "공연티켓"), ("중고", "중고"),
    ("주류", "주류"), ("성인용", "성인용"),
])
def test_excluded_categories_6_blocked_by_category(tmp_path, group, cat):
    rep, doc = _report(tmp_path, [_entry(title="평범한 상품", category=cat)])
    assert doc["count"] == 0
    assert rep["rejected"][0]["reasons"][0] == "excluded_category:" + group


def test_required_fields_and_positive_price_validation(tmp_path):
    rep, doc = _report(tmp_path, [
        _entry(deal_id="no-title", title=""),
        _entry(deal_id="no-price", sale_price=None),
        _entry(deal_id="zero", sale_price=0),
        _entry(deal_id="neg", sale_price=-100),
        _entry(deal_id="str", sale_price="만원"),
        _entry(deal_id="cpn-hi", sale_price=10000, coupon_price=12000),
        _entry(deal_id="bad-axis", sale_price=10000, gmarket_price=-5),
        _entry(deal_id="tag-title", title="<script>alert(1)</script>"),
        _entry(deal_id="ok", sale_price=10000),
    ])
    assert doc["count"] == 1 and doc["items"][0]["deal_id"] == "ok"
    reasons = {r["deal_id"]: r["reasons"] for r in rep["rejected"]}
    assert "missing_title" in reasons["no-title"]
    assert "missing_sale_price" in reasons["no-price"]
    assert "invalid_sale_price" in reasons["zero"]
    assert "invalid_sale_price" in reasons["neg"]
    assert "invalid_sale_price" in reasons["str"]
    assert "coupon_not_lower_than_sale" in reasons["cpn-hi"]
    assert "invalid_gmarket_price" in reasons["bad-axis"]
    assert "invalid_title_char" in reasons["tag-title"]


def test_coupon_applied_flag_marks_price_label_without_coupon_price(tmp_path):
    _, doc = _report(tmp_path, [
        _entry(deal_id="cpa", url="https://link.gmarket.co.kr/gate/curator/hktzMSMg", mall="gmarket",
               title="쿠폰 적용가 표기 상품", sale_price=21480, coupon_applied=True, gmarket_price=21480),
        _entry(deal_id="noc", url="https://link.coupang.com/a/jWCKDg65i9", title="일반 판매가 상품", sale_price=5000),
    ])
    by = {i["deal_id"]: i for i in doc["items"]}
    assert by["cpa"]["price_label"] == "쿠폰가" and by["cpa"]["coupon_applied"] is True
    assert by["cpa"]["final_price"] == 21480 and by["cpa"]["coupon_price"] is None
    assert by["noc"]["price_label"] == "실판매가" and by["noc"]["coupon_applied"] is False
    # coupon_applied 는 bool 만 허용
    rep, _ = _report(tmp_path / "x", [_entry(deal_id="badbool", coupon_applied="yes")])
    assert "invalid_coupon_applied" in rep["rejected"][0]["reasons"]


def test_baseline_source_rules(tmp_path):
    rep, doc = _report(tmp_path, [
        _entry(deal_id="b1", baseline_price=15000),                                   # 출처 없음 → 거부
        _entry(deal_id="b2", baseline_price=None, baseline_source="참가격 365일"),     # 값 없이 출처 → 거부
        _entry(deal_id="b3", baseline_price=15000, baseline_source="내맘대로"),        # 허용 외 출처 → 거부
        _entry(deal_id="b4", url="https://link.coupang.com/a/jWCKDg65i9", title="기준선 참가격 상품",
               baseline_price=15000, baseline_source="참가격 365일"),
        _entry(deal_id="b5", url="https://link.coupang.com/a/jWCKDkiJc4", title="기준선 공개 상품",
               baseline_price=15000, baseline_source="공개 기준선"),
        _entry(deal_id="b6", url="https://link.coupang.com/a/jWCKDpWhzg", title="기준선 수동 상품",
               baseline_price=15000, baseline_source="수동 확인가"),
    ], ["--max", "10"])
    ok_ids = [i["deal_id"] for i in doc["items"]]
    assert set(ok_ids) == {"b4", "b5", "b6"}
    reasons = {r["deal_id"]: r["reasons"] for r in rep["rejected"]}
    assert "baseline_source_missing_or_invalid" in reasons["b1"]
    assert "baseline_source_without_price" in reasons["b2"]
    assert "baseline_source_missing_or_invalid" in reasons["b3"]


def test_goldbox_history_input_key_is_rejected(tmp_path):
    rep, doc = _report(tmp_path, [
        _entry(deal_id="hist", goldbox_history=[{"date": "2026-12-31", "price": 9000}]),
        _entry(deal_id="phist", price_history=[1, 2, 3]),
    ])
    assert doc["count"] == 0
    for r in rep["rejected"]:
        assert r["reasons"][0].startswith("forbidden_goldbox_history:")


def test_internal_fields_are_stripped_not_exported(tmp_path):
    rep, doc = _report(tmp_path, [_entry(
        deal_id="intl", title="내부 필드 상품",
        internal_management={"tier": "direct", "expected_commission": 98765, "effective_rate": 8.9,
                             "clicks": 300, "orders": 12, "gmv_krw": 500000},
        tier="direct", expected_commission=98765,
    )])
    assert doc["count"] == 1
    raw = json.dumps(doc, ensure_ascii=False)
    for tok in ("internal_management", "expected_commission", "effective_rate", "98765", "tier", "clicks"):
        assert tok not in raw, tok
    assert rep["stripped_internal_fields"] == [
        {"index": 0, "deal_id": "intl", "fields": ["expected_commission", "internal_management", "tier"]}
    ]


def test_discount_first_ranking_coupon_and_score(tmp_path):
    """할인율(비교 우위 절감률) 높은 쪽이 항상 위 — 쿠폰가·3축이 있어도 할인율이 낮으면 아래."""
    rep, doc = _report(tmp_path, [
        _entry(deal_id="low", url="https://link.coupang.com/a/jWCKDkiJc4", title="할인율 낮은 상품",
               sale_price=9000, coupang_price=9000, gmarket_price=10000, coupon_applied=True),
        _entry(deal_id="full", mall="gmarket", url="https://link.gmarket.co.kr/gate/curator/hktzMSMg",
               title="G마켓 3축 대표 상품", category="주방용품",
               sale_price=50000, coupon_price=45000,
               gmarket_price=45000, coupang_price=52000, baseline_price=60000,
               baseline_source="참가격 365일", source_badge="goldbox", source_rank=9),
    ])
    assert [i["deal_id"] for i in doc["items"]] == ["full", "low"]
    full = doc["items"][0]
    assert full["final_price"] == 45000 and full["price_label"] == "쿠폰가"
    assert full["sale_price"] == 50000 and full["coupon_price"] == 45000
    assert full["confirmed_axes"] == 3
    # (60000-45000)/60000 = 25.0% · (52000-45000)/52000 = 13.5% → discount 25.0 → score 37.5
    assert full["savings_vs_baseline_pct"] == 25.0
    assert full["savings_vs_other_mall_pct"] == 13.5
    assert full["discount_pct"] == 25.0 and full["top10_score"] == 37.5
    assert "쿠팡보다 13.5% 저렴" in full["rank_reason"]
    assert "기준선 대비 25.0% 저렴" in full["rank_reason"] and "쿠폰가 적용" in full["rank_reason"]
    low = doc["items"][1]
    assert low["discount_pct"] == 10.0 and low["top10_score"] == 15.0    # 3축 아님(2축) · 쿠폰가여도 할인율이 낮음
    assert low["confirmed_axes"] == 2


def test_other_mall_cheaper_is_reported_honestly(tmp_path):
    _, doc = _report(tmp_path, [_entry(
        deal_id="pricey", sale_price=20000, coupang_price=20000, gmarket_price=15000)])
    it = doc["items"][0]
    assert it["savings_vs_other_mall_pct"] == -33.3 and it["discount_pct"] == -33.3
    assert "G마켓이 33.3% 더 저렴" in it["rank_reason"]
    assert it["top10_score"] == 0.0        # 음수 할인율 → 점수 0 (거짓 가점 없음)


def test_tiebreak_confirmed_axes_then_source_rank_then_inbox_order(tmp_path):
    # 비교 기준가 없음(할인율 None) → 확인 축 수 → (같으면) source_rank → inbox 순서
    _, doc = _report(tmp_path, [
        _entry(deal_id="i1", url="https://link.coupang.com/a/jWCKDg65i9", title="상품1", source_rank=None),
        _entry(deal_id="i2", url="https://link.coupang.com/a/jWCKDkiJc4", title="상품2", source_rank=3),
        _entry(deal_id="i3", url="https://link.coupang.com/a/jWCKDpWhzg", title="상품3", source_rank=1),
        _entry(deal_id="i4", url="https://link.coupang.com/a/jWCKDxDSj6", title="상품4", source_rank=1),
        _entry(deal_id="i5", url="https://link.coupang.com/a/jWCKDChtlI", title="상품5", source_rank=9,
               gmarket_price=20000),     # 2축 확인 → 맨 위 (할인율 50%? gmarket 20000 vs sale 10000 → 50%)
    ])
    ids = [i["deal_id"] for i in doc["items"]]
    assert ids == ["i5", "i3", "i4", "i2", "i1"]


def test_text_line_inbox_format(tmp_path):
    txt = tmp_path / "lines.txt"
    txt.write_text("\n".join([
        "# 주석 줄",
        "",
        "mall=gmarket | url=https://link.gmarket.co.kr/gate/curator/hktzMSMg | title=지후떡뻥 세트 | category=식품 | sale_price=45,900 | coupon_applied=true | gmarket_price=45900 | coupang_price= | baseline_price=52000 | baseline_source=공개 기준선 | source_rank=2",
        "https://link.coupang.com/a/jWCKDg65i9",
        "mall=coupang | url=https://evil.example.com/x | title=나쁜 링크 | sale_price=1000",
    ]), encoding="utf-8")
    out = tmp_path / "out.json"
    rep = tmp_path / "rep.json"
    code = cli.main(["--inbox", str(txt), "--out", str(out), "--report", str(rep), "--now", NOW])
    assert code == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["count"] == 1
    it = doc["items"][0]
    assert it["deal_id"].startswith("tdm-") and it["mall"] == "gmarket"
    assert it["final_price"] == 45900 and it["sale_price"] == 45900 and it["price_label"] == "쿠폰가"
    assert it["coupang_price"] is None and it["baseline_price"] == 52000
    assert it["discount_pct"] == 11.7      # (52000-45900)/52000
    r = json.loads(rep.read_text(encoding="utf-8"))
    reasons = [x["reasons"] for x in r["rejected"]]
    assert any("missing_title" in rr and "missing_sale_price" in rr for rr in reasons)   # URL 한 줄만 → 필수 필드 거부
    assert any(any(y.startswith("url_not_whitelisted") for y in rr) for rr in reasons)


# ══════════════════════════════════════════════════════════════════════════════
#  D. truedeal-board.html v2.0 — 순서 · 마크업 · r8 계약 보존
# ══════════════════════════════════════════════════════════════════════════════
def test_board_section_order_top_to_bottom():
    h = _read("truedeal-board.html")
    order = [
        '<div class="adbar" role="note"',          # 최상단 대가성 배너
        '<header class="gnb"',
        '<h1 id="page-title">찐특가 레이더</h1>',   # head
        'id="td-top10"',                            # ① 찐특가 TOP 10
        'id="td-coupang"',                          # ② 쿠팡 골드박스·로켓
        'id="gmm-hot"',                             # ③ G마켓
        'id="truedeal-community"',                  # ④ 커뮤니티
        '<footer>',
    ]
    positions = [h.index(tok) for tok in order]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)
    # TOP 10 이 쿠팡 컨트롤(세그먼트·검색)보다 위에 있다
    assert h.index('id="td-top10"') < h.index('data-tdg-mode="all"')
    # G마켓이 쿠팡 목록 그리드 뒤에 있다
    assert h.index('data-tdg-grid') < h.index('id="gmm-hot"')


def test_board_top10_markup_and_loader_contract():
    h = _read("truedeal-board.html")
    assert 'id="td-top10"' in h and 'data-top10-url="data/truedeal_top10.json"' in h
    assert 'data-top10-grid' in h and 'data-top10-count' in h
    assert 'data-top10-loading' in h and 'data-top10-empty' in h
    assert 'data-top10-state="loading"' in h
    assert '<h2 id="td-top10-title">찐특가 TOP 10</h2>' in h
    # 3축 라벨
    for label in ("axisHtml('G마켓'", "axisHtml('쿠팡'", "axisHtml('기준선'"):
        assert label in h, label
    # null → 확인 중 (지어내기 0)
    assert "'확인 중'" in h and "fmtKrw" in h and "=== null ? '확인 중'" in h
    # 쿠폰가 우선 표기 · 단가 메모 · 주석
    assert "function isCoupon(it)" in h and "it.price_label === '쿠폰가'" in h
    assert 'class="t10-cpn"' in h and "t10-unit" in h and "t10-memo" in h
    # 로더는 truedeal.top10.v1 만 읽고, 화이트리스트 URL 만 렌더한다
    assert "var SCHEMA = 'truedeal.top10.v1';" in h
    assert "SAFE_URL_RE" in h and r"coupang\.com\/a\/" in h and r"gmarket\.co\.kr\/gate\/curator\/" in h
    assert 'rel="sponsored noopener noreferrer"' in h
    assert "items.slice(0, 10)" in h
    # 외부 스크립트/외부 fetch 없음
    top10_js = h[h.index('<script id="td-top10-script">'):h.index('<!-- P0-3 GA4')]
    assert 'src="http' not in top10_js and 'fetch("http' not in top10_js and "XMLHttpRequest" not in top10_js
    assert "fetch(url" in top10_js and "credentials: 'same-origin'" in top10_js
    # G마켓 비교 슬롯·섹션 번호 칩은 로더가 로드 시 붙인다 (r8 HTML 의 G마켓·커뮤니티 본문 무수정)
    assert "function enhanceGmarket()" in top10_js and "function addSecChips()" in top10_js
    assert "'#gmm-hot .gmm-card'" in top10_js and "'#gmm-hot .sechead', '03'" in top10_js
    assert "'#truedeal-community .tdc-head', '04'" in top10_js
    assert "<i>G마켓 판매가</i>" in top10_js and "<i>쿠팡 현재가</i>" in top10_js
    assert "gcmp" in top10_js and ".gcmp{" in h and ".secnum{" in h


def test_board_ga4_top10_click_event_preserved():
    h = _read("truedeal-board.html")
    assert 'var t10 = t.closest(".t10-card[data-top10-item-id]");' in h
    assert 'source: "top10"' in h
    assert h.count('track("td_deal_click"') >= 3          # top10 + goldbox/rocket + gmarket_hot
    assert 'source: deal.getAttribute("data-tdg-group")' in h
    assert 'source: "gmarket_hot"' in h
    assert 'page_id: PAGE_ID' in h


def test_board_snack_paper_r8_contracts_preserved():
    h = _read("truedeal-board.html")
    # 대가성 문구 — 상단 배너 + 푸터 정확히 2회 · '제공받습니다' 원문
    assert h.count(PHRASE_SNACK_PAPER) == 2
    assert "지급받습니다" not in h and "받을 수 있습니다" not in h
    m = re.search(r'<div class="adbar" role="note"[^>]*>(.*?)</div>\s*</div>', h, re.S)
    assert m and '<span class="tag">광고</span>' in m.group(0) and "제공받습니다" in m.group(0)
    # #FFE066 는 '광고' 칩 토큰 한 곳뿐(주석 제외)
    stripped = re.sub(r"/\*.*?\*/", "", re.sub(r"<!--.*?-->", "", h, flags=re.S), flags=re.S)
    assert stripped.count("#FFE066") == 1
    assert "--ad:#FFE066" in h and ".adbar .tag{" in h
    # 폰트 — Seoposi Paper Sans 인라인 1곳 · Pretendard 0
    assert ("@font-face{font-family:'Seoposi Paper Sans';font-style:normal;font-display:swap;"
            "font-weight:45 920;src:url('assets/fonts/SeoposiPaperSansVariable.woff2') format('woff2-variations');}") in h
    assert "Pretendard" not in h
    # 내부 지표 미노출
    assert "internal_management" not in h
    for pat in (r"\bdirect\b", r"\btraffic\b", r"수수료율", r"commission_note", r"expected_commission",
                r"effective_rate", r"전환율", r"(?<![\d.])10\s*%", r"8\.9\s*%"):
        assert re.search(pat, h) is None, pat
    assert "data/gmarket_curator_links.json" not in h
    assert "goldbox_history" not in h


def test_board_gmarket_section_links_static_untouched_and_js_comparison_slot():
    """9913c61 라이브 G마켓 섹션(실판매가·쿠팡 비교 배지·오메가3 실링크)을 그대로 보존했는지 확인한다."""
    h = _read("truedeal-board.html")
    assert h.count('data-gmm-kind="gmarket_hot"') == 5
    slots = re.findall(r'<article class="deal gdeal gmm-card" data-gmm-slot="(gm-hot-\d+)"', h)
    assert slots == ["gm-hot-01", "gm-hot-04", "gm-hot-05", "gm-hot-02", "gm-hot-03"]
    links = re.findall(
        r'<a class="gmm-go" data-gmm-go="1" href="([^"]+)" target="_blank" rel="sponsored noopener noreferrer"', h)
    assert links == BOARD_GMARKET_LINKS
    assert h.count('data-gmm-go="1"') == 5
    omega = re.search(r'<article class="deal gdeal gmm-card" data-gmm-slot="gm-hot-03".*?</article>', h, re.S).group(0)
    assert "오메가3" in omega
    assert f'href="{OMEGA_GMARKET_LINK}"' in omega
    assert "링크 준비 중" not in omega and "data-gmm-pending" not in h
    # 9913c61 실판매가(쿠폰가) 5종 + 쿠팡 현재가 비교 배지 4종 + 쿠폰 조건 메모
    assert h.count('class="gprice num"') == 5
    assert h.count('class="gprice-note"') == 5
    assert h.count('class="gcompare ') == 4
    assert '16,900원 <small>(쿠폰가)</small>' in h
    assert '161,000원 <small>(쿠폰가)</small>' in h
    assert '쿠팡 155,600원보다 5,400원 높음' in h
    # 정적 .gcmp 비교 슬롯은 없다 — 로더 JS 는 .gprice/.gcompare 가 이미 있는 라이브 카드에 덧붙이지 않는다
    assert '<div class="gcmp"' not in h
    assert "card.querySelector('.gprice') || card.querySelector('.gcompare')" in h
    # 커뮤니티 OFF 영역 — 4곳 허락 대기 · 루리웹/에펨코리아 0
    assert 'data-community-state="off"' in h and 'data-community-enabled="[]"' in h
    assert "루리웹" not in h and "ruliweb" not in h.lower() and "6곳" not in h
    assert "에펨코리아" not in h and "fmkorea" not in h.lower() and "5곳" not in h


def test_board_coupang_section_heading_and_filters_intact():
    h = _read("truedeal-board.html")
    assert '<h2 id="td-coupang-title">쿠팡 골드박스 · 로켓배송</h2>' in h
    assert h.count('data-tdg-mode="all"') == 1 and h.count('data-tdg-mode="goldbox"') == 1
    assert 'data-tdg-mode="rocket"' in h and 'data-tdg-grid' in h and 'data-tdg-search' in h
    assert h.index('id="td-coupang"') < h.index('data-tdg-grid') < h.index('id="gmm-hot"')
    # 정적 섹션 번호 칩은 02(쿠팡) 하나 — 03·04 는 로더 JS 가 붙인다
    assert '<span class="secnum" aria-hidden="true">02</span>' in h
    assert '<span class="secnum" aria-hidden="true">03</span>' not in h
    assert '<span class="secnum" aria-hidden="true">04</span>' not in h


def test_board_head_meta_mentions_top10():
    h = _read("truedeal-board.html")
    assert "찐특가 TOP 10" in h[h.index("<title>"):h.index("</title>")]
    assert '"><h2 id="td-top10-title">' not in h
    assert "확인 중" in h[h.index('id="td-top10"'):h.index('id="td-coupang"')]
