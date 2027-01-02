"""전체 파이프라인 e2e 드라이런 — 4종 어댑터(모킹) → 이력 누적 → 채점 → 노출 게이트(75점)+ 필터 → JSON 저장."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from truedeal_pipeline.cli import main as cli_main
from truedeal_pipeline.history import HistoryFormatError, HistoryStore, PricePoint
from truedeal_pipeline.http_client import FakeHttp, FakeResponse
from truedeal_pipeline.models import DealItem
from truedeal_pipeline.pipeline import DEALS_SCHEMA, DISCLAIMER_KO, run_pipeline

NOW = datetime(2026, 12, 25, 3, 30, tzinfo=timezone.utc)   # KST 2026-12-25 12:30
TODAY = date(2026, 12, 25)
SEED_END = date(2026, 12, 24)

KCA_XML = """<response><header><resultCode>00</resultCode></header><body><items>
<item><goodId>G100</goodId><goodName>프로바이오틱스 60캡슐</goodName><storeName>가상마트</storeName>
<salePrice>27,900</salePrice><saleYn>Y</saleYn><normalPrice>45,000</normalPrice></item>
</items></body></response>"""

NAVER_PAYLOAD = {
    "items": [
        {"title": "<b>프로바이오틱스</b> 60캡슐", "link": "https://search.shopping.naver.com/catalog/100001",
         "lprice": "27900", "hprice": "45000", "mallName": "브랜드 공식스토어", "productId": "100001", "category1": "식품"},
        {"title": "세탁세제 리필 2.1L", "link": "https://search.shopping.naver.com/catalog/100002",
         "lprice": "12900", "hprice": "", "mallName": "가상마트", "productId": "100002", "category1": "생활/건강"},
    ]
}

COUPANG_PAYLOAD = {
    "rCode": "0",
    "data": {"productData": [
        {"productId": 7654321, "productName": "비타민D3 90정", "productPrice": 12900,
         "productUrl": "https://www.coupang.com/vp/products/7654321", "rank": 1, "isRocket": True, "isFreeShipping": True},
        {"productId": 7654322, "productName": "루테인 60정", "productPrice": 23900,
         "productUrl": "https://www.coupang.com/vp/products/7654322", "rank": 5, "isFreeShipping": True},
    ]},
}

EBAY_PAYLOAD = {"itemSummaries": [{
    "itemId": "v1|123|0", "title": "Vitamin D3 5000IU 180 Softgels",
    "price": {"value": "19.99", "currency": "USD"}, "itemWebUrl": "https://www.ebay.com/itm/123",
    "shippingOptions": [{"shippingCost": {"value": "3.50", "currency": "USD"}}],
    "seller": {"username": "vitastore", "feedbackPercentage": "99.0"},
}]}

ALI_PAYLOAD = {"aliexpress_affiliate_product_query_response": {"result": {"products": {"product": [{
    "product_id": "1005001234567890", "product_title": "Collagen Peptides Powder 500g",
    "target_sale_price": "18.90", "target_original_price": "35.00",
    "target_sale_price_currency": "USD", "target_original_price_currency": "USD",
    "product_detail_url": "https://www.aliexpress.com/item/1005001234567890.html",
    "shop_url": "https://www.aliexpress.com/store/123", "evaluate_rate": "97.5%", "lastest_volume": 1500,
}]}}}}

RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Official Deals</title>
<item><title>오메가3 180캡슐</title><link>https://feeds.example.com/p/1</link><guid>feed-1</guid>
<description>오늘의 특가 ₩24,900</description></item>
</channel></rss>"""

RSS_URL = "https://feeds.example.com/deals.xml"

PASSING_IDS = {
    "coupang:7654321",
    "naver:100001",
    "ebay:v1|123|0",
    "aliexpress:1005001234567890",
    "rss:feed-1",
}
NON_PASSING_IDS = {"coupang:7654322", "naver:100002", "kca:G100:가상마트"}


def _fake_http() -> FakeHttp:
    return FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", FakeResponse(200, text=KCA_XML)),
        ("GET", "https://openapi.naver.com/v1/search/shop.json", FakeResponse(200, json_data=NAVER_PAYLOAD)),
        ("GET", "https://api-gateway.coupang.com/v2/providers/affiliate_open_api/apis/openapi/products/search",
         FakeResponse(200, json_data=COUPANG_PAYLOAD)),
        ("POST", "https://api.ebay.com/identity/v1/oauth2/token", FakeResponse(200, json_data={"access_token": "oauth-token"})),
        ("GET", "https://api.ebay.com/buy/browse/v1/item_summary/search", FakeResponse(200, json_data=EBAY_PAYLOAD)),
        ("POST", "https://api.taobao.com/router/rest", FakeResponse(200, json_data=ALI_PAYLOAD)),
        ("GET", RSS_URL, FakeResponse(200, text=RSS_XML)),
    ])


def _env(cred) -> dict[str, str]:
    return {
        "DATA_GO_KR_API_KEY": cred(),
        "KCA_GOOD_IDS": "G100",
        "KCA_BACKFILL_SURVEYS": "0",
        "NAVER_CLIENT_ID": cred(),
        "NAVER_CLIENT_SECRET": cred(),
        "COUPANG_ACCESS_KEY": cred(),
        "COUPANG_SECRET_KEY": cred(),
        "EBAY_APP_ID": cred(),
        "EBAY_CLIENT_SECRET": cred(),
        "ALIEXPRESS_APP_KEY": cred(),
        "ALIEXPRESS_APP_SECRET": cred(),
        "GLOBAL_RSS_URLS": RSS_URL,
        "TRUEDEAL_KEYWORDS": "유산균",
        "TRUEDEAL_USD_KRW": "1400",
    }


def _seed_history(path, prices_by_id: dict[str, float], days: int = 89) -> None:
    """오늘(12-25)을 뺀 89일(9/27~12/24) 일별 포인트를 미리 쌓아 둔다."""
    store = HistoryStore(retention_days=90)
    for item_id, price in prices_by_id.items():
        for i in range(days):
            d = SEED_END - timedelta(days=days - 1 - i)
            store.extend([(item_id, PricePoint(date=d.isoformat(), price=price))])
    store.save(path, updated_at="2026-12-24T21:10:00+09:00")


@pytest.fixture
def seeded_dir(tmp_path):
    _seed_history(tmp_path / "history.json", {
        "coupang:7654321": 25000.0,     # 오늘 12,900 → 신저가
        "coupang:7654322": 24000.0,     # 오늘 23,900 → 약한 할인 (미통과)
        "naver:100001": 50000.0,        # 오늘 27,900 → 신저가
        "ebay:v1|123|0": 50000.0,       # 오늘 32,886 (배송비 포함) → 신저가
        "aliexpress:1005001234567890": 50000.0,  # 오늘 26,460 + 정직한 정가 표시
        "rss:feed-1": 40000.0,          # 오늘 24,900 → 신저가
    })
    return tmp_path


def test_full_pipeline_dry_run_e2e(seeded_dir, cred):
    out = seeded_dir
    result = run_pipeline(out, env=_env(cred), http=_fake_http(), now=NOW)

    # 1) 수집: KCA 1 + Naver 2 + Coupang 2 + eBay 1 + AliExpress 1 + RSS 1 = 8
    assert result.collected == 8
    assert result.unique_items == 8
    assert result.scored == 8
    assert result.passed == 5
    assert all(v["status"] == "ok" for v in result.adapter_status.values())
    assert set(result.adapter_status) == {"kca", "naver", "coupang", "global"}
    assert result.adapter_status["kca"]["items"] == 1

    # 2) deals.json — 노출 게이트(2026-12-27 80→75 완화) 이상만, 점수 내림차순
    deals_doc = json.loads((out / "deals.json").read_text(encoding="utf-8"))
    assert deals_doc["schema"] == DEALS_SCHEMA
    assert deals_doc["generated_at"] == "2026-12-25T12:30:00+09:00"
    assert deals_doc["min_score"] == 75
    assert deals_doc["history_window_days"] == 365
    assert deals_doc["rubric"]["pass_threshold"] == 75
    assert sum(deals_doc["rubric"]["weights"].values()) == 100
    assert deals_doc["summary"]["passed"] == 5
    assert deals_doc["disclaimer"]

    deals = deals_doc["deals"]
    ids = [d["id"] for d in deals]
    assert set(ids) == PASSING_IDS
    assert not (set(ids) & NON_PASSING_IDS)
    totals = [d["score"]["total"] for d in deals]
    assert all(t >= 75 for t in totals)
    assert totals == sorted(totals, reverse=True)
    for d in deals:
        assert d["score"]["badge"] == "verified"
        assert d["score"]["badge_label_ko"] == "우수 등급"
        assert d["score"]["badge_label_en"] == "Top grade"
        assert set(d["score"]["factors"]) == {"price_drop", "trend_stability", "trust", "demand_category", "honesty"}
        assert sum(d["score"]["factors"].values()) == pytest.approx(d["score"]["total"], abs=0.01)
        assert d["score"]["enough_history"] is True
        assert "HISTORY_SHORT" not in d["score"]["flags"]

    by_id = {d["id"]: d for d in deals}
    coupang = by_id["coupang:7654321"]
    assert coupang["price_krw"] == 12900
    assert coupang["score"]["details"]["median"] == 25000
    assert coupang["score"]["details"]["min"] == 12900
    assert coupang["score"]["details"]["history_points"] == 90
    assert coupang["url"].startswith("https://www.coupang.com/")
    # eBay 는 USD→KRW 환산 + 배송비 포함 실구매가
    ebay = by_id["ebay:v1|123|0"]
    assert ebay["price_krw"] == round(19.99 * 1400, 2)
    assert ebay["shipping_fee_krw"] == round(3.50 * 1400, 2)
    assert ebay["delivered_price_krw"] == round((19.99 + 3.50) * 1400, 2)
    # AliExpress 는 정직한 정가 표시 → honesty 만점 15
    ali = by_id["aliexpress:1005001234567890"]
    assert ali["score"]["factors"]["honesty"] == 15
    assert "LIST_PRICE_INFLATED" not in ali["score"]["flags"]

    # 3) history.json — 오늘 포인트가 누적되고 365일 롤링 유지(기존 90일 보관 파일도 무손실 승계)
    hist_doc = json.loads((out / "history.json").read_text(encoding="utf-8"))
    assert hist_doc["schema"] == "truedeal.history.v1"
    assert hist_doc["retention_days"] == 365
    assert len(hist_doc["items"]) == 8
    pts = hist_doc["items"]["coupang:7654321"]["points"]
    assert len(pts) == 90
    assert pts[-1] == {"date": "2026-12-25", "price": 12900, "shipping": 0}
    assert pts[0]["date"] == "2026-09-27"
    # 이력이 없던 KCA 항목도 오늘 관측치 1포인트가 생긴다
    assert hist_doc["items"]["kca:G100:가상마트"]["points"] == [{"date": "2026-12-25", "price": 27900, "shipping": 0}]


def test_second_run_same_day_is_idempotent(seeded_dir, cred):
    out = seeded_dir
    first = run_pipeline(out, env=_env(cred), http=_fake_http(), now=NOW)
    deals1 = (out / "deals.json").read_text(encoding="utf-8")
    hist1 = json.loads((out / "history.json").read_text(encoding="utf-8"))

    second = run_pipeline(out, env=_env(cred), http=_fake_http(), now=NOW)
    hist2 = json.loads((out / "history.json").read_text(encoding="utf-8"))
    deals2 = (out / "deals.json").read_text(encoding="utf-8")

    assert first.passed == second.passed == 5
    assert hist2["items"]["coupang:7654321"]["points"] == hist1["items"]["coupang:7654321"]["points"]
    assert len(hist2["items"]["coupang:7654321"]["points"]) == 90   # 중복 포인트 없음
    assert deals2 == deals1


def test_dry_run_flag_writes_nothing(seeded_dir, cred):
    out = seeded_dir
    run_pipeline(out, env=_env(cred), http=_fake_http(), now=NOW)
    deals_before = (out / "deals.json").read_bytes()
    hist_before = (out / "history.json").read_bytes()

    later = NOW + timedelta(hours=6)
    res = run_pipeline(out, env=_env(cred), http=_fake_http(), now=later, dry_run=True)
    assert res.dry_run is True
    assert res.passed == 5
    assert (out / "deals.json").read_bytes() == deals_before
    assert (out / "history.json").read_bytes() == hist_before


def test_pipeline_without_any_keys_still_completes(tmp_path):
    """키가 하나도 없어도 예외 없이 빈 deals.json / history.json 골격을 만든다 (안전 폴백)."""
    res = run_pipeline(tmp_path, env={}, now=NOW)
    assert res.collected == 0 and res.passed == 0
    assert {v["status"] for v in res.adapter_status.values()} == {"skipped"}
    deals_doc = json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))
    hist_doc = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert deals_doc["deals"] == []
    assert hist_doc["items"] == {}
    assert deals_doc["adapters"]["naver"]["reason"].startswith("missing env: NAVER_CLIENT_ID")


def test_corrupt_history_aborts_without_overwriting(tmp_path):
    bad = tmp_path / "history.json"
    bad.write_text("{broken", encoding="utf-8")
    with pytest.raises(HistoryFormatError):
        run_pipeline(tmp_path, env={}, now=NOW)
    assert bad.read_text(encoding="utf-8") == "{broken"
    assert not (tmp_path / "deals.json").exists()


def test_min_score_threshold_is_configurable(seeded_dir, cred):
    out = seeded_dir
    res = run_pipeline(out, env=_env(cred), http=_fake_http(), now=NOW, min_score=90)
    assert res.min_score == 90
    assert all(d["score"]["total"] >= 90 for d in res.deals)
    assert res.passed < 5
    deals_doc = json.loads((out / "deals.json").read_text(encoding="utf-8"))
    assert deals_doc["min_score"] == 90


def test_cli_main_runs_and_prints_summary(seeded_dir, cred, monkeypatch, capsys):
    env = _env(cred)
    env["TRUEDEAL_OUTPUT_DIR"] = str(seeded_dir)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    # CLI 는 실제 HTTP 클라이언트를 쓰므로 dry-run + 키 비우기로 안전하게 실행만 확인
    for k in ("DATA_GO_KR_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "COUPANG_ACCESS_KEY",
              "COUPANG_SECRET_KEY", "EBAY_APP_ID", "EBAY_CLIENT_SECRET", "ALIEXPRESS_APP_KEY",
              "ALIEXPRESS_APP_SECRET", "GLOBAL_RSS_URLS", "KCA_GOOD_IDS"):
        monkeypatch.delenv(k, raising=False)

    code = cli_main(["--output-dir", str(seeded_dir), "--dry-run"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["passed"] == 0
    assert set(out["adapters"]) == {"kca", "naver", "coupang", "global"}


def test_cli_main_returns_2_on_corrupt_history(tmp_path, capsys):
    (tmp_path / "history.json").write_text("[]", encoding="utf-8")
    code = cli_main(["--output-dir", str(tmp_path), "--dry-run"])
    assert code == 2


def test_pipeline_passes_existing_history_dates_to_adapters(tmp_path):
    """파이프라인은 소스별 이력 인덱스 {날짜: {이력 키}}를 어댑터.history_index 로 넘긴다(auto 백필 건넌뜀용)."""
    store = HistoryStore(retention_days=90)
    store.record(
        DealItem(source="kca", source_item_id="1", title="t", url="https://www.price.go.kr", price_krw=1000,
                 observed_at="2026-12-04T12:00:00+09:00"),
        "2026-12-04",
    )
    store.save(tmp_path / "history.json")

    class ProbeAdapter:
        name = "kca"
        history_index = None
        history_observations: list = []
        status = {"status": "ok", "reason": "", "items": 0}

        def collect(self):
            return []

    adapter = ProbeAdapter()
    run_pipeline(tmp_path, env={}, adapters=[adapter], now=datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc))
    assert adapter.history_index == {"2026-12-04": {"kca:1"}}


def test_backfilled_survey_history_merges_by_date_and_unlocks_80_score(tmp_path):
    """과거 조사일 관측치가 날짜별로 history.json에 병합되고, 포인트가 7개가 되면 80점+ 특가가 뜬다."""
    class BackfillAdapter:
        name = "kca"

        def __init__(self):
            self.status = {"status": "ok", "reason": "", "items": 1}
            self.history_observations = [
                DealItem(source="kca", source_item_id="1308:10", title="미쟝센 샴푸", url="https://www.price.go.kr",
                         price_krw=20000, category="C2", seller="가상마트",
                         observed_at=f"{d}T12:00:00+09:00")
                for d in ("2026-10-09", "2026-10-23", "2026-11-06", "2026-11-20", "2026-12-04")
            ]
            self.current = [
                DealItem(source="kca", source_item_id="1308:10", title="미쟝센 샴푸", url="https://www.price.go.kr",
                         price_krw=15000, category="C2", seller="가상마트",
                         observed_at="2026-12-18T12:00:00+09:00")
            ]

        def collect(self):
            return self.current

    res = run_pipeline(
        tmp_path, env={}, adapters=[BackfillAdapter()],
        now=datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc),
    )

    hist = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    pts = hist["items"]["kca:1308:10"]["points"]
    assert [p["date"] for p in pts] == [
        "2026-10-09", "2026-10-23", "2026-11-06", "2026-11-20", "2026-12-04", "2026-12-18",
    ]
    assert res.collected == 1

    deals = json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))["deals"]
    assert [d["id"] for d in deals] == ["kca:1308:10"]
    score = deals[0]["score"]
    assert score["total"] >= 80
    assert score["enough_history"] is True
    assert score["details"]["history_points"] == 7          # 과거 6포인트 + 오늘 관측치
    assert score["details"]["history_days"] == 80


def test_deals_disclaimer_names_korea_consumer_agency_chamgagyeok_source():
    """deals.json disclaimer 는 점수·배지의 가격 이력 출처를 한국소비자원 참가격으로 밝힌다."""
    assert "한국소비자원 참가격(price.go.kr) 공공데이터 이력" in DISCLAIMER_KO
