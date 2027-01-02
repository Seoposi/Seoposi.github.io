"""모킹 응답 파싱 — 4종 어댑터가 각 공식 API/RSS 응답을 표준 DealItem 으로 정규화하는지."""

from __future__ import annotations

import base64
import hashlib
import urllib.parse
from datetime import datetime, timezone

import pytest

from truedeal_pipeline.adapters import (
    CoupangPartnersAdapter,
    GlobalFeedsAdapter,
    KcaPriceAdapter,
    NaverShoppingAdapter,
)
from truedeal_pipeline.adapters.coupang_partners import build_coupang_query
from truedeal_pipeline.http_client import FakeHttp, FakeResponse

# ---------------------------------------------------------------------------
# ① KCA 참가격 (XML)
# ---------------------------------------------------------------------------
KCA_INFO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<response>
  <header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header>
  <body>
    <items>
      <item><goodId>G100</goodId><goodName>프로바이오틱스 60캡슐</goodName></item>
      <item><goodId>G200</goodId><goodName>세탁세제 리필 2.1L</goodName></item>
    </items>
  </body>
</response>"""

KCA_PRICE_XML = {
    "G100": """<response><header><resultCode>00</resultCode></header><body><items>
      <item><goodId>G100</goodId><goodName>프로바이오틱스 60캡슐</goodName><storeName>가상마트</storeName>
            <salePrice>27,900</salePrice><saleYn>Y</saleYn><normalPrice>45,000</normalPrice></item>
      <item><goodId>G100</goodId><goodName>프로바이오틱스 60캡슐</goodName><storeName>가상백화점</storeName>
            <salePrice>31,000</salePrice><saleYn>N</saleYn><normalPrice>45,000</normalPrice></item>
    </items></body></response>""",
    "G200": """<response><header><resultCode>00</resultCode></header><body><items>
      <item><goodId>G200</goodId><goodName>세탁세제 리필 2.1L</goodName><storeName>가상마트</storeName>
            <salePrice>12,900</salePrice><saleYn>N</saleYn></item>
    </items></body></response>""",
}


def _kca_http():
    def price_route(url, params=None, headers=None, data=None):
        gid = (params or {}).get("goodId", "")
        return FakeResponse(200, text=KCA_PRICE_XML.get(gid, "<response><body><items/></body></response>"))

    return FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductInfoSvc.do", FakeResponse(200, text=KCA_INFO_XML)),
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", price_route),
    ])


def _days_between(later: str, earlier: str) -> int:
    """YYYYMMDD 두 조사일의 실제 일수 차이.

    `int("20270101") - int("20261225") == 8876` 처럼 YYYYMMDD 정수 뺄셈은 월·연도 경계에서 깨진다.
    날짜로 파싱해 뺀다 — 연말·신년·윤년에도 정확히 7을 돌려준다.
    """
    fmt = "%Y%m%d"
    return (datetime.strptime(later, fmt).date() - datetime.strptime(earlier, fmt).date()).days


def test_kca_parses_price_records_for_given_good_ids(cred):
    key = cred()
    http = _kca_http()
    adapter = KcaPriceAdapter(
        env={"DATA_GO_KR_API_KEY": key, "KCA_GOOD_IDS": "G100,G200", "KCA_BACKFILL_SURVEYS": "0", "TRUEDEAL_KEYWORDS": "유산균"}, http=http
    )
    items = adapter.collect()

    assert adapter.status == {"status": "ok", "reason": "", "items": 3}
    by_id = {it.id: it for it in items}
    assert set(by_id) == {"kca:G100:가상마트", "kca:G100:가상백화점", "kca:G200:가상마트"}

    first = by_id["kca:G100:가상마트"]
    assert first.source == "kca"
    assert first.price_krw == 27900
    assert first.list_price_krw == 45000           # saleYn=Y + normalPrice>salePrice
    assert first.category == "C1"
    assert first.seller == "가상마트"
    assert first.shipping_fee_krw == 0
    assert first.url == "https://www.price.go.kr"

    second = by_id["kca:G100:가상백화점"]
    assert second.list_price_krw is None           # saleYn=N 이면 정가 미반영

    third = by_id["kca:G200:가상마트"]
    assert third.category == "C3"                  # 세탁세제 → 대용량 생활소모품
    assert third.price_krw == 12900

    # 인증키는 쿼리 파라미터로만 전달된다 (헤더/URL 하드코딩 없음)
    assert all("serviceKey" in (c["params"] or {}) for c in http.calls)
    assert all(c["params"]["serviceKey"] == key for c in http.calls)


def test_kca_uses_good_ids_env_and_skips_product_list(cred):
    http = _kca_http()
    adapter = KcaPriceAdapter(env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G200", "KCA_BACKFILL_SURVEYS": "0"}, http=http)
    items = adapter.collect()
    assert [it.id for it in items] == ["kca:G200:가상마트"]
    assert not any("getProductInfoSvc.do" in c["url"] for c in http.calls)


def test_kca_real_gw_shape_uses_goodInspectDay_and_store_list(cred):
    """실제 GW 응답(entpId·goodPrice·goodDcYn)과 조사일 탐색·판매점명 매핑을 확인한다."""
    price_url = "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc"
    probe_days: list[str] = []

    def price_route(url, params=None, headers=None, data=None):
        assert url == price_url                      # .do 확장자 없음
        gid = (params or {}).get("goodId")
        day = (params or {}).get("goodInspectDay", "")
        if gid != "G100":
            return FakeResponse(200, text="<response><body><items/></body></response>")
        probe_days.append(day)
        if len(probe_days) == 1:
            return FakeResponse(200, text="<response><body><items/></body></response>")  # 최신 금요일은 미공개
        return FakeResponse(200, text=(
            "<response><body><items>"
            "<item><goodId>G100</goodId><entpId>10</entpId><goodInspectDay>20261218</goodInspectDay>"
            "<goodPrice>1,290</goodPrice><goodDcYn>Y</goodDcYn><plusoneYn>N</plusoneYn></item>"
            "<item><goodId>G100</goodId><entpId>14</entpId><goodInspectDay>20261218</goodInspectDay>"
            "<goodPrice>1,190</goodPrice><goodDcYn>N</goodDcYn></item>"
            "</items></body></response>"
        ))

    store_xml = (
        "<response><body><items>"
        "<item><entpId>10</entpId><entpName>이마트부천점</entpName></item>"
        "<item><entpId>14</entpId><entpName>롯데슈퍼중동점</entpName></item>"
        "</items></body></response>"
    )
    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductInfoSvc.do", FakeResponse(200, text=KCA_INFO_XML)),
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getStoreInfoSvc.do", FakeResponse(200, text=store_xml)),
        ("GET", price_url, price_route),
    ])
    adapter = KcaPriceAdapter(env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G100", "KCA_BACKFILL_SURVEYS": "0"}, http=http)
    items = adapter.collect()

    assert len(probe_days) == 2                     # 최신 금요일 → 한 주 전 금요일로 후퇴
    # main(762304db) 2027-01-01 09:29 핫픽스와 동일한 수리 — YYYYMMDD 문자열은 연도 경계(2026→2027)에서
    # 정수 뺄셈이 깨지므로 실제 날짜 차이로 검증한다. (v18.2 는 _days_between 헬퍼 + 경계 4종 파라미터 테스트로 확장)
    assert _days_between(probe_days[0], probe_days[1]) == 7
    by_id = {it.id: it for it in items}
    assert set(by_id) == {"kca:G100:10", "kca:G100:14"}   # 첫 상품(G100) 가격 레코드만 있음
    assert by_id["kca:G100:10"].seller == "이마트부천점"
    assert by_id["kca:G100:14"].seller == "롯데슈퍼중동점"
    assert by_id["kca:G100:10"].price_krw == 1290
    assert by_id["kca:G100:10"].list_price_krw is None     # GW 응답에는 정가가 없다
    price_calls = [c for c in http.calls if c["url"].endswith("getProductPriceInfoSvc")]
    assert all(c["params"].get("goodInspectDay") for c in price_calls)


@pytest.mark.parametrize(
    "now_utc, expected_probe, expected_prev",
    [
        pytest.param(datetime(2026, 12, 31, 14, 59, 59, tzinfo=timezone.utc), "20261225", "20261218", id="2026-12-31-end-of-year"),
        pytest.param(datetime(2026, 12, 31, 15, 0, 1, tzinfo=timezone.utc), "20270101", "20261225", id="2027-01-01-new-year-midnight"),
        pytest.param(datetime(2027, 2, 28, 14, 30, 0, tzinfo=timezone.utc), "20270226", "20270219", id="2027-02-28-end-of-february"),
        pytest.param(datetime(2028, 2, 29, 3, 0, 0, tzinfo=timezone.utc), "20280225", "20280218", id="2028-02-29-leap-day"),
    ],
)
def test_kca_probe_days_step_back_exactly_7_real_days_at_calendar_boundaries(
    cred, now_utc, expected_probe, expected_prev
):
    """연말·신년 자정·2월 말·윤년 2월 29일에도 조사일 탐색은 실제 7일 전 금요일로 후퇴한다."""
    price_url = "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc"
    probe_days: list[str] = []

    def price_route(url, params=None, headers=None, data=None):
        day = (params or {}).get("goodInspectDay", "")
        probe_days.append(day)
        if len(probe_days) == 1:
            return FakeResponse(200, text="<response><body><items/></body></response>")  # 최신 금요일은 미공개
        return FakeResponse(200, text=(
            "<response><body><items>"
            "<item><goodId>G100</goodId><goodName>프로바이오틱스 60캡슐</goodName><entpId>10</entpId>"
            f"<goodInspectDay>{day}</goodInspectDay><goodPrice>1,290</goodPrice><goodDcYn>N</goodDcYn></item>"
            "</items></body></response>"
        ))

    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductInfoSvc.do", FakeResponse(200, text=KCA_INFO_XML)),
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getStoreInfoSvc.do", FakeResponse(200, text="<response><body><items/></body></response>")),
        ("GET", price_url, price_route),
    ])
    adapter = KcaPriceAdapter(
        env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G100", "KCA_BACKFILL_SURVEYS": "0"},
        http=http, now=now_utc,
    )
    items = adapter.collect()

    assert probe_days == [expected_probe, expected_prev]
    assert _days_between(probe_days[0], probe_days[1]) == 7            # 실제 일수로 정확히 7일
    assert datetime.strptime(probe_days[0], "%Y%m%d").weekday() == 4   # 최신 조사일은 금요일
    assert datetime.strptime(probe_days[1], "%Y%m%d").weekday() == 4   # 한 주 전도 금요일
    assert len(items) == 1
    assert items[0].id == "kca:G100:10"
    prev_iso = datetime.strptime(probe_days[1], "%Y%m%d").date().isoformat()
    assert items[0].observed_at == f"{prev_iso}T12:00:00+09:00"      # 관측일 = 후퇴한 조사일 정오(KST)


def test_days_between_counts_real_days_across_year_month_and_leap_day_boundaries():
    """YYYYMMDD 정수 뺄셈이 깨지는 경계 쌍을 실제 날짜 뺄셈은 정확히 7일로 센다."""
    # 연도 경계 — 구 방식(int 뺄셈)은 8876 이 되어 2027-01-01 자정 이후 실패했다
    assert int("20270101") - int("20261225") == 8876
    assert _days_between("20270101", "20261225") == 7
    # 월 경계 — 구 방식은 79
    assert int("20270305") - int("20270226") == 79
    assert _days_between("20270305", "20270226") == 7
    # 윤년 2월 29일(2028-02-29 화)을 낀 금요일 조사일 주 · 평년 2월 말
    assert int("20280303") - int("20280225") == 78
    assert _days_between("20280303", "20280225") == 7
    assert _days_between("20280225", "20280218") == 7
    assert _days_between("20270226", "20270219") == 7
    # 경계 날짜 4종 자체가 모두 유효한 날짜다 (2028-02-29 윤년 포함)
    for stamp in ("20261231", "20270101", "20270228", "20280229"):
        assert datetime.strptime(stamp, "%Y%m%d").strftime("%Y%m%d") == stamp


def test_kca_default_good_ids_and_max_items_are_high_conversion_defaults(cred):
    """KCA_GOOD_IDS 미설정 시 고전환 생필품 6종 12개 goodId를 쓰고, 상한은 200이다."""
    from truedeal_pipeline.adapters.kca_price import DEFAULT_GOOD_IDS, DEFAULT_MAX_ITEMS

    assert list(DEFAULT_GOOD_IDS) == [
        "1308", "1309", "1311", "1660", "1276", "1274", "1286", "1563", "1317", "1557", "1297", "1298",
    ]
    assert DEFAULT_MAX_ITEMS == 200

    now = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)   # KST 2026-12-27 12:00
    info_items = "".join(f"<item><goodId>{g}</goodId><goodName>상품{g}</goodName></item>" for g in DEFAULT_GOOD_IDS)
    info_xml = f"<response><body><items>{info_items}</items></body></response>"

    def price_route(url, params=None, headers=None, data=None):
        day = (params or {}).get("goodInspectDay")
        gid = (params or {}).get("goodId")
        if day != "20261218":
            return FakeResponse(200, text="<response><body><items/></body></response>")
        return FakeResponse(200, text=(
            "<response><body><items>"
            f"<item><goodId>{gid}</goodId><entpId>10</entpId><goodInspectDay>20261218</goodInspectDay>"
            "<goodPrice>5,000</goodPrice><goodDcYn>N</goodDcYn></item>"
            "</items></body></response>"
        ))

    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductInfoSvc.do", FakeResponse(200, text=info_xml)),
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getStoreInfoSvc.do", FakeResponse(200, text="<response><body><items/></body></response>")),
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", price_route),
    ])
    adapter = KcaPriceAdapter(env={"DATA_GO_KR_API_KEY": cred(), "KCA_BACKFILL_SURVEYS": "0"}, http=http, now=now)
    items = adapter.collect()

    assert len(items) == len(DEFAULT_GOOD_IDS)
    assert {it.source_item_id.split(":")[0] for it in items} == set(DEFAULT_GOOD_IDS)
    assert all(it.title.startswith("상품") for it in items)     # 상품명은 상품 목록에서 보충
    assert all(it.observed_at == "2026-12-18T12:00:00+09:00" for it in items)
    assert adapter.history_observations == []
    assert sum(1 for c in http.calls if "getProductInfoSvc.do" in c["url"]) == 1


def test_kca_backfill_surveys_returns_earlier_survey_days_as_history_observations(cred):
    now = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)   # KST 2026-12-27 12:00 → 최신 조사일 20261218
    published = {"20261218", "20261204", "20261120"}

    def price_route(url, params=None, headers=None, data=None):
        day = (params or {}).get("goodInspectDay")
        if day not in published:
            return FakeResponse(200, text="<response><body><items/></body></response>")
        return FakeResponse(200, text=(
            "<response><body><items>"
            "<item><goodId>G100</goodId><goodName>미쟝센 샴푸</goodName><entpId>10</entpId>"
            f"<goodInspectDay>{day}</goodInspectDay><goodPrice>8,900</goodPrice><goodDcYn>N</goodDcYn></item>"
            "</items></body></response>"
        ))

    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", price_route),
    ])
    adapter = KcaPriceAdapter(
        env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G100", "KCA_BACKFILL_SURVEYS": "2"},
        http=http, now=now,
    )
    items = adapter.collect()

    assert len(items) == 1
    assert items[0].observed_at == "2026-12-18T12:00:00+09:00"          # 현재 스냅샷 = 최신 조사일
    assert [o.observed_at for o in adapter.history_observations] == [
        "2026-12-04T12:00:00+09:00", "2026-11-20T12:00:00+09:00",
    ]
    assert all(o.id == "kca:G100:10" for o in adapter.history_observations)


def test_kca_auto_backfill_skips_dates_already_in_history(cred):
    """기본(auto) 백필은 보관 창 안 과거 조사일을 받되, 이력에 최신 조사일 상품이 이미 다 있는 날짜는 조회하지 않는다."""
    now = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)   # KST 2026-12-27 12:00 → 최신 조사일 20261218
    published = {"20261218", "20261204", "20261120"}
    requested_days: list[str] = []

    def price_route(url, params=None, headers=None, data=None):
        day = (params or {}).get("goodInspectDay")
        requested_days.append(day)
        if day not in published:
            return FakeResponse(200, text="<response><body><items/></body></response>")
        return FakeResponse(200, text=(
            "<response><body><items>"
            "<item><goodId>G100</goodId><goodName>미쟝센 샴푸</goodName><entpId>10</entpId>"
            f"<goodInspectDay>{day}</goodInspectDay><goodPrice>8,900</goodPrice><goodDcYn>N</goodDcYn></item>"
            "</items></body></response>"
        ))

    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", price_route),
    ])
    adapter = KcaPriceAdapter(env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G100"}, http=http, now=now)
    adapter.history_index = {
        "2026-12-04": {"kca:G100:10"},        # 최신 조사일 우주가 이미 다 들어 있음 → 건너뜀
        "2026-11-20": {"kca:G999:1"},         # 다른 상품만 있어 커버리지 부족 → 다시 받음
    }
    items = adapter.collect()

    assert len(items) == 1
    assert "20261204" not in requested_days                                   # 이미 다 받아 둔 날짜는 건너뜀
    assert "20261120" in requested_days                                       # 커버리지가 모자란 날은 다시 받음
    assert [o.observed_at for o in adapter.history_observations] == ["2026-11-20T12:00:00+09:00"]


def test_kca_backfill_filters_to_latest_day_universe(cred):
    """과거 조사일은 최신 조사일에서 고른 상품·판매점 집합(우주) 밖의 레코드를 쌓지 않는다."""
    now = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)

    def price_route(url, params=None, headers=None, data=None):
        day = (params or {}).get("goodInspectDay")
        stores = {"20261218": [10, 20], "20261204": [10, 20, 30]}.get(day)
        if not stores:
            return FakeResponse(200, text="<response><body><items/></body></response>")
        items = "".join(
            f"<item><goodId>G100</goodId><goodName>미쟝센 샴푸</goodName><entpId>{s}</entpId>"
            f"<goodInspectDay>{day}</goodInspectDay><goodPrice>1,000</goodPrice></item>"
            for s in stores
        )
        return FakeResponse(200, text=f"<response><body><items>{items}</items></body></response>")

    http = FakeHttp(routes=[
        ("GET", "https://apis.data.go.kr/B551919/ProductPriceInfoService/getProductPriceInfoSvc", price_route),
    ])
    adapter = KcaPriceAdapter(
        env={"DATA_GO_KR_API_KEY": cred(), "KCA_GOOD_IDS": "G100", "KCA_BACKFILL_SURVEYS": "1"},
        http=http, now=now,
    )
    items = adapter.collect()

    assert {it.id for it in items} == {"kca:G100:10", "kca:G100:20"}
    assert {o.id for o in adapter.history_observations} == {"kca:G100:10", "kca:G100:20"}   # 30 은 최신 조사일 우주 밖


# ---------------------------------------------------------------------------
# ② 네이버 쇼핑 검색 API (JSON)
# ---------------------------------------------------------------------------
NAVER_PAYLOAD = {
    "total": 3,
    "items": [
        {
            "title": "<b>프로바이오틱스</b> 60캡슐 유산균",
            "link": "https://search.shopping.naver.com/catalog/100001",
            "lprice": "27900",
            "hprice": "45000",
            "mallName": "브랜드 공식스토어",
            "productId": "100001",
            "category1": "식품",
            "category3": "건강기능식품",
        },
        {
            "title": "세탁세제 리필 2.1L",
            "link": "https://search.shopping.naver.com/catalog/100002",
            "lprice": "12900",
            "hprice": "",
            "mallName": "가상마트",
            "productId": "100002",
            "category1": "생활/건강",
        },
        {"title": "가격 없음", "link": "https://x", "lprice": "0", "hprice": "", "mallName": "x", "productId": "100003"},
    ],
}


def test_naver_parses_items_and_strips_tags(cred):
    cid, csec = cred(), cred()
    http = FakeHttp(routes=[("GET", "https://openapi.naver.com/v1/search/shop.json", FakeResponse(200, json_data=NAVER_PAYLOAD))])
    adapter = NaverShoppingAdapter(
        env={"NAVER_CLIENT_ID": cid, "NAVER_CLIENT_SECRET": csec, "TRUEDEAL_KEYWORDS": "유산균,세탁세제"},
        http=http,
    )
    items = adapter.collect()
    assert len(items) == 2

    a = items[0]
    assert a.id == "naver:100001"
    assert a.title == "프로바이오틱스 60캡슐 유산균"      # <b> 제거 + HTML 엔티티 복원
    assert a.price_krw == 27900
    assert a.list_price_krw == 45000
    assert a.seller == "브랜드 공식스토어"
    assert a.seller_official is True
    assert a.category == "C1"

    b = items[1]
    assert b.list_price_krw is None
    assert b.seller_official is False
    assert b.category == "C3"

    # 키워드 2개 → 요청 2회, 헤더 인증
    assert len(http.calls) == 2
    for call in http.calls:
        assert call["headers"]["X-Naver-Client-Id"] == cid
        assert call["headers"]["X-Naver-Client-Secret"] == csec
    assert [c["params"]["query"] for c in http.calls] == ["유산균", "세탁세제"]


def test_naver_falls_back_to_hash_id_when_product_id_missing(cred):
    payload = {"items": [{"title": "비타민D3", "link": "https://example.com/x", "lprice": "9900", "mallName": "m"}]}
    adapter = NaverShoppingAdapter(env={"NAVER_CLIENT_ID": cred(), "NAVER_CLIENT_SECRET": cred()}, http=FakeHttp())
    items = adapter.parse_items(payload)
    assert len(items) == 1
    assert items[0].source_item_id.startswith("naver-")
    assert items[0].category == "C1"


# ---------------------------------------------------------------------------
# ③ 쿠팡 파트너스 (JSON, HMAC 서명)
# ---------------------------------------------------------------------------
COUPANG_PAYLOAD = {
    "rCode": "0",
    "rMessage": "OK",
    "data": {
        "productData": [
            {
                "productId": 7654321,
                "productName": "비타민D3 90정",
                "productPrice": 12900,
                "productImage": "https://img.example/1.jpg",
                "productUrl": "https://www.coupang.com/vp/products/7654321",
                "keyword": "유산균",
                "rank": 1,
                "isRocket": True,
                "isFreeShipping": True,
            },
            {
                "productId": 7654322,
                "productName": "루테인 60정",
                "productPrice": 23900,
                "productUrl": "https://www.coupang.com/vp/products/7654322",
                "keyword": "유산균",
                "rank": 5,
                "isRocket": False,
                "isFreeShipping": False,
            },
            {"productId": 7654323, "productName": "", "productPrice": 1000},
        ]
    },
}


def test_coupang_parses_products_and_signs_request_consistently(cred):
    access, secret = cred(), cred()
    http = FakeHttp(routes=[
        ("GET", "https://api-gateway.coupang.com/v2/providers/affiliate_open_api/apis/openapi/products/search",
         FakeResponse(200, json_data=COUPANG_PAYLOAD)),
    ])
    adapter = CoupangPartnersAdapter(
        env={"COUPANG_ACCESS_KEY": access, "COUPANG_SECRET_KEY": secret, "TRUEDEAL_KEYWORDS": "유산균"},
        http=http,
    )
    items = adapter.collect()
    assert [it.id for it in items] == ["coupang:7654321", "coupang:7654322"]

    a = items[0]
    assert a.price_krw == 12900
    assert a.url == "https://www.coupang.com/vp/products/7654321"
    assert a.category == "C1"
    assert a.demand_signal == 1.0            # rank 1 → 1.0
    assert a.conditions == {}                # 무료배송
    b = items[1]
    assert b.demand_signal == 0.6            # rank 5 → (11-5)/10
    assert b.conditions == {"shipping_not_free": True}
    assert b.category == "C1"

    # 서명은 실제로 보낸 URL 의 path+query 와 정확히 일치해야 한다
    call = http.calls[0]
    path_and_query = call["url"].split("api-gateway.coupang.com", 1)[1]
    path, query = path_and_query.split("?", 1)
    auth = call["headers"]["Authorization"]
    assert auth.startswith("CEA algorithm=HmacSHA256,access-key=" + access)
    signed_date = dict(part.split("=", 1) for part in auth.split("algorithm=HmacSHA256,", 1)[1].split(","))["signed-date"]
    assert len(signed_date) == 14 and signed_date.endswith("Z")   # yyMMdd'T'HHmmss'Z'
    msg = f"{signed_date}GET{path}{query}".encode()
    import hmac as _hmac
    expected = _hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
    assert auth.endswith("signature=" + expected)
    assert query == build_coupang_query("유산균", 10)
    assert call["params"] is None and "keyword=" in query


def test_coupang_rcode_error_is_reported_as_error_status(cred):
    http = FakeHttp(routes=[(
        "GET", "https://api-gateway.coupang.com/v2/providers/affiliate_open_api/apis/openapi/products/search",
        FakeResponse(200, json_data={"rCode": "ERROR", "rMessage": "too many requests"}),
    )])
    adapter = CoupangPartnersAdapter(
        env={"COUPANG_ACCESS_KEY": cred(), "COUPANG_SECRET_KEY": cred(), "TRUEDEAL_KEYWORDS": "유산균"}, http=http
    )
    assert adapter.collect() == []
    assert adapter.status["status"] == "error"


# ---------------------------------------------------------------------------
# ④ 해외 — eBay · AliExpress · 공식 RSS
# ---------------------------------------------------------------------------
EBAY_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
ALI_URL = "https://api.taobao.com/router/rest"
RSS_URL = "https://feeds.example.com/deals.xml"


def test_ebay_oauth_then_search_and_usd_conversion(cred):
    client_id, client_secret = cred(), cred()
    ebay_payload = {
        "itemSummaries": [
            {
                "itemId": "v1|123|0",
                "title": "Vitamin D3 5000IU 180 Softgels",
                "price": {"value": "19.99", "currency": "USD"},
                "itemWebUrl": "https://www.ebay.com/itm/123",
                "shippingOptions": [{"shippingCost": {"value": "3.50", "currency": "USD"}}],
                "seller": {"username": "vitastore", "feedbackPercentage": "99.0"},
            },
            {
                "itemId": "v1|124|0",
                "title": "Overpriced thing",
                "price": {"value": "10.00", "currency": "GBP"},   # USD 외 통화는 지원하지 않음 → 제외
            },
        ]
    }
    http = FakeHttp(routes=[
        ("POST", EBAY_TOKEN_URL, FakeResponse(200, json_data={"access_token": "oauth-token", "expires_in": 7200})),
        ("GET", EBAY_SEARCH_URL, FakeResponse(200, json_data=ebay_payload)),
    ])
    adapter = GlobalFeedsAdapter(
        env={"EBAY_APP_ID": client_id, "EBAY_CLIENT_SECRET": client_secret, "TRUEDEAL_USD_KRW": "1400", "TRUEDEAL_KEYWORDS": "vitamin"},
        http=http,
    )
    items = adapter.collect()
    assert len(items) == 1
    it = items[0]
    assert it.source == "ebay"
    assert it.id == "ebay:v1|123|0"
    assert it.price_krw == round(19.99 * 1400, 2)
    assert it.shipping_fee_krw == round(3.50 * 1400, 2)
    assert it.seller == "vitastore"
    assert it.seller_rating == 4.95
    assert it.category == "C1"

    # OAuth: Basic 헤더에 client_id:client_secret, grant_type=client_credentials
    token_call = http.calls[0]
    expected_basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    assert token_call["headers"]["Authorization"] == f"Basic {expected_basic}"
    assert token_call["data"]["grant_type"] == "client_credentials"
    search_call = http.calls[1]
    assert search_call["headers"]["Authorization"] == "Bearer oauth-token"
    assert search_call["headers"]["X-EBAY-C-MARKETPLACE-ID"] == "EBAY_US"
    assert search_call["params"]["q"] == "vitamin"


def test_aliexpress_signs_md5_and_parses_orders_signal(cred):
    app_key, app_secret = cred(), cred()
    ali_payload = {
        "aliexpress_affiliate_product_query_response": {
            "result": {
                "products": {
                    "product": [
                        {
                            "product_id": "1005001234567890",
                            "product_title": "Collagen Peptides Powder 500g",
                            "target_sale_price": "18.90",
                            "target_original_price": "35.00",
                            "target_sale_price_currency": "USD",
                            "target_original_price_currency": "USD",
                            "product_detail_url": "https://www.aliexpress.com/item/1005001234567890.html",
                            "shop_url": "https://www.aliexpress.com/store/123",
                            "evaluate_rate": "97.5%",
                            "lastest_volume": 1500,
                        }
                    ]
                }
            }
        }
    }
    http = FakeHttp(routes=[("POST", ALI_URL, FakeResponse(200, json_data=ali_payload))])
    adapter = GlobalFeedsAdapter(
        env={"ALIEXPRESS_APP_KEY": app_key, "ALIEXPRESS_APP_SECRET": app_secret, "TRUEDEAL_USD_KRW": "1400", "TRUEDEAL_KEYWORDS": "collagen"},
        http=http,
    )
    items = adapter.collect()
    assert len(items) == 1
    it = items[0]
    assert it.source == "aliexpress"
    assert it.price_krw == round(18.90 * 1400, 2)
    assert it.list_price_krw == round(35.00 * 1400, 2)
    assert it.seller_rating == 4.88          # 97.5% → 4.875 → 4.88
    assert abs(it.demand_signal - 0.794) < 0.01  # log10(1501)/4

    posted = urllib.parse.parse_qs(http.calls[0]["data"])
    params = {k: v[0] for k, v in posted.items()}
    assert params["method"] == "aliexpress.affiliate.product.query"
    assert params["app_key"] == app_key
    assert params["sign_method"] == "md5"
    # TOP MD5 서명 재계산: md5(secret + key1value1... + secret).upper()
    sign_given = params.pop("sign")
    joined = "".join(f"{k}{params[k]}" for k in sorted(params))
    expected = hashlib.md5(f"{app_secret}{joined}{app_secret}".encode("utf-8")).hexdigest().upper()
    assert sign_given == expected


RSS_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0">
  <channel>
    <title>Official Deals Feed</title>
    <item>
      <title>오메가3 180캡슐</title>
      <link>https://feeds.example.com/p/1</link>
      <guid>feed-1</guid>
      <description>오늘의 특가 ₩24,900 (정가 39,000원)</description>
    </item>
    <item>
      <title>가격 없는 글</title>
      <link>https://feeds.example.com/p/2</link>
      <guid>feed-2</guid>
      <description>가격 미표기</description>
    </item>
    <item>
      <title>선크림 50ml 1+1</title>
      <link>https://feeds.example.com/p/3</link>
      <guid>feed-3</guid>
      <g:price currency="KRW">19,800</g:price>
      <g:listPrice currency="KRW">33,000</g:listPrice>
    </item>
    <item>
      <title>Vitamin C supplement 100 tablets</title>
      <link>https://feeds.example.com/p/4</link>
      <guid>feed-4</guid>
      <price currency="USD">12.50</price>
      <listPrice>$20.00</listPrice>
    </item>
  </channel>
</rss>"""

ATOM_FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Deals</title>
  <entry>
    <title>치약 120g 6개입</title>
    <id>atom-1</id>
    <link href="https://feeds.example.com/a/1"/>
    <summary>오늘만 4,900원</summary>
  </entry>
</feed>"""


def test_rss_feed_parsing_with_and_without_price_fields(cred):
    http = FakeHttp(routes=[
        ("GET", RSS_URL, FakeResponse(200, text=RSS_FEED)),
        ("GET", "https://feeds.example.com/atom.xml", FakeResponse(200, text=ATOM_FEED)),
    ])
    adapter = GlobalFeedsAdapter(
        env={"GLOBAL_RSS_URLS": f"{RSS_URL}, https://feeds.example.com/atom.xml", "TRUEDEAL_USD_KRW": "1400"},
        http=http,
    )
    items = adapter.collect()
    by_id = {it.id: it for it in items}
    assert set(by_id) == {"rss:feed-1", "rss:feed-3", "rss:feed-4", "rss:atom-1"}  # 가격 없는 feed-2 제외

    assert by_id["rss:feed-1"].price_krw == 24900
    assert by_id["rss:feed-1"].currency == "KRW"
    assert by_id["rss:feed-1"].seller == "feeds.example.com"
    assert by_id["rss:feed-1"].category == "C1"

    assert by_id["rss:feed-3"].price_krw == 19800
    assert by_id["rss:feed-3"].list_price_krw == 33000
    assert by_id["rss:feed-3"].category == "C2"      # 선크림 → 데일리 스킨케어

    assert by_id["rss:feed-4"].price_krw == round(12.5 * 1400, 2)
    assert by_id["rss:feed-4"].list_price_krw == round(20.0 * 1400, 2)
    assert by_id["rss:feed-4"].currency == "USD"

    atom = by_id["rss:atom-1"]
    assert atom.price_krw == 4900
    assert atom.url == "https://feeds.example.com/a/1"   # Atom <link href>
    assert atom.category == "C2"                          # 치약


def test_rss_failure_on_one_feed_does_not_block_the_other(cred):
    http = FakeHttp(routes=[
        ("GET", "https://feeds.example.com/bad.xml", FakeResponse(500, text="err")),
        ("GET", RSS_URL, FakeResponse(200, text=RSS_FEED)),
    ])
    adapter = GlobalFeedsAdapter(
        env={"GLOBAL_RSS_URLS": "https://feeds.example.com/bad.xml," + RSS_URL},
        http=http,
    )
    items = adapter.collect()
    assert len(items) == 3
    assert adapter.status["status"] == "ok"
