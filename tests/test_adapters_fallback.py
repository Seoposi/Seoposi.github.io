"""어댑터 안전 폴백 — 키 미설정/네트워크 오류/HTTP 500 에서도 예외 없이 빈 리스트."""

from __future__ import annotations

import pytest

from truedeal_pipeline.adapters import (
    CoupangPartnersAdapter,
    GlobalFeedsAdapter,
    KcaPriceAdapter,
    NaverShoppingAdapter,
)
from truedeal_pipeline.config import DEFAULT_KEYWORDS
from truedeal_pipeline.http_client import FakeHttp, FakeResponse

ADAPTER_CLASSES = [KcaPriceAdapter, NaverShoppingAdapter, CoupangPartnersAdapter, GlobalFeedsAdapter]

ALL_KEY_ENV = (
    "DATA_GO_KR_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "COUPANG_ACCESS_KEY", "COUPANG_SECRET_KEY",
    "EBAY_APP_ID", "EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_CERT_ID", "ALIEXPRESS_APP_KEY",
    "ALIEXPRESS_APP_SECRET", "GLOBAL_RSS_URLS", "KCA_GOOD_IDS",
)


@pytest.mark.parametrize("adapter_cls", ADAPTER_CLASSES)
def test_missing_env_returns_empty_without_raising(adapter_cls, caplog):
    """키가 하나도 없으면 경고 로그만 남기고 빈 리스트를 반환한다 (crash 없음)."""
    adapter = adapter_cls(env={}, http=FakeHttp())
    with caplog.at_level("WARNING"):
        result = adapter.collect()
    assert result == []
    assert adapter.status["status"] == "skipped"
    assert adapter.status["reason"].startswith("missing env")
    assert any("skipped" in rec.getMessage() for rec in caplog.records)


@pytest.mark.parametrize("adapter_cls", ADAPTER_CLASSES)
def test_blank_env_values_are_treated_as_missing(adapter_cls, caplog):
    env = {k: "   " for k in ALL_KEY_ENV}
    adapter = adapter_cls(env=env, http=FakeHttp())
    with caplog.at_level("WARNING"):
        assert adapter.collect() == []
    assert adapter.status["status"] == "skipped"


@pytest.mark.parametrize("adapter_cls", ADAPTER_CLASSES)
def test_network_exception_is_swallowed(adapter_cls, cred, caplog):
    """설정은 됐지만 요청이 예외를 던져도 빈 리스트 + error 상태로 안전하게 끝난다."""

    class ExplodingHttp:
        def get(self, *a, **k):
            raise ConnectionError("network down")

        def post(self, *a, **k):
            raise ConnectionError("network down")

    env = {
        "DATA_GO_KR_API_KEY": cred(),
        "NAVER_CLIENT_ID": cred(),
        "NAVER_CLIENT_SECRET": cred(),
        "COUPANG_ACCESS_KEY": cred(),
        "COUPANG_SECRET_KEY": cred(),
        "EBAY_APP_ID": cred(),
        "EBAY_CLIENT_SECRET": cred(),
        "ALIEXPRESS_APP_KEY": cred(),
        "ALIEXPRESS_APP_SECRET": cred(),
        "GLOBAL_RSS_URLS": "https://feeds.example.invalid/rss.xml",
    }
    adapter = adapter_cls(env=env, http=ExplodingHttp(), keywords=["유산균"])
    with caplog.at_level("WARNING"):
        result = adapter.collect()
    assert result == []
    assert adapter.status["status"] == "error"
    assert "ConnectionError" in adapter.status["reason"]


@pytest.mark.parametrize("adapter_cls", ADAPTER_CLASSES)
def test_http_500_becomes_error_status_not_exception(adapter_cls, cred):
    env = {
        "DATA_GO_KR_API_KEY": cred(),
        "NAVER_CLIENT_ID": cred(),
        "NAVER_CLIENT_SECRET": cred(),
        "COUPANG_ACCESS_KEY": cred(),
        "COUPANG_SECRET_KEY": cred(),
        "EBAY_APP_ID": cred(),
        "EBAY_CLIENT_SECRET": cred(),
        "ALIEXPRESS_APP_KEY": cred(),
        "ALIEXPRESS_APP_SECRET": cred(),
        "GLOBAL_RSS_URLS": "https://feeds.example.invalid/rss.xml",
    }
    http = FakeHttp(routes=[
        ("GET", "https://", FakeResponse(500, text="boom")),
        ("POST", "https://", FakeResponse(500, text="boom")),
    ])
    adapter = adapter_cls(env=env, http=http, keywords=["유산균"])
    assert adapter.collect() == []
    assert adapter.status["status"] == "error"


def test_global_adapter_reads_only_what_is_configured(cred):
    """eBay 키만 있으면 RSS/AliExpress 없이도 '설정됨'이지만, 아무것도 없으면 skip."""
    empty = GlobalFeedsAdapter(env={}, http=FakeHttp())
    assert empty.is_configured() is False
    assert empty.missing_env() or "GLOBAL_RSS_URLS" in empty.skip_reason()

    only_rss = GlobalFeedsAdapter(env={"GLOBAL_RSS_URLS": "https://feeds.example.invalid/a.xml"}, http=FakeHttp())
    assert only_rss.is_configured() is True

    only_ebay = GlobalFeedsAdapter(env={"EBAY_APP_ID": cred(), "EBAY_CLIENT_SECRET": cred()}, http=FakeHttp())
    assert only_ebay.is_configured() is True


def test_invalid_and_duplicate_items_are_dropped(cred):
    """파서가 가격 0/제목 없음/중복 항목을 내놓아도 collect 는 유효한 것만 남긴다."""
    from truedeal_pipeline.adapters.base import BaseAdapter
    from truedeal_pipeline.models import DealItem

    class DummyAdapter(BaseAdapter):
        name = "dummy"

        def _collect(self):
            return [
                DealItem(source="dummy", source_item_id="no-title", title="", url="", price_krw=1000),
                DealItem(source="dummy", source_item_id="zero-price", title="유산균", url="", price_krw=0),
                DealItem(source="dummy", source_item_id="ok", title="유산균", url="https://x", price_krw=9900),
                DealItem(source="dummy", source_item_id="ok", title="유산균 중복", url="https://x", price_krw=9800),
            ]

    adapter = DummyAdapter(env={}, http=FakeHttp())
    items = adapter.collect()
    assert len(items) == 1
    assert items[0].price_krw == 9900          # 먼저 나온 항목이 유지된다
    assert adapter.status == {"status": "ok", "reason": "dropped 3 invalid/duplicate item(s)", "items": 1}


def test_kca_skips_records_without_name_or_price(cred):
    """KCA 응답에 상품명이 없거나 가격이 0인 레코드는 DealItem 으로 만들지 않는다."""
    adapter = KcaPriceAdapter(env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G1"}, http=FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc.do", FakeResponse(200, text=(
            "<response><body><items>"
            "<item><goodId>G1</goodId><goodName></goodName><storeName>s</storeName><salePrice>1000</salePrice></item>"
            "<item><goodId>G1</goodId><goodName>유산균</goodName><storeName>s</storeName><salePrice>0</salePrice></item>"
            "<item><goodId>G1</goodId><goodName>유산균</goodName><storeName>s</storeName><salePrice>9,900</salePrice></item>"
            "</items></body></response>"
        ))),
    ]))
    items = adapter.collect()
    assert len(items) == 1
    assert items[0].price_krw == 9900
    assert adapter.status == {"status": "ok", "reason": "", "items": 1}


def test_default_keywords_are_used_when_env_absent():
    adapter = NaverShoppingAdapter(env={}, http=FakeHttp())
    assert adapter.keywords == list(DEFAULT_KEYWORDS)
