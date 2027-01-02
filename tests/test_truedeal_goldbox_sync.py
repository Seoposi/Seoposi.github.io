"""TrueDeal 골드박스·로켓 특가 동기화(scripts/truedeal_goldbox_sync.py) 테스트.

실제 네트워크·실제 키는 쓰지 않는다. API 응답은 가짜 함수로 바꿔 끼우고,
키가 필요한 경로는 실행 시점에 무작위 문자열을 monkeypatch 로만 주입한다.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime

import pytest

from scripts import truedeal_goldbox_sync as gb


def _raw(pid, name, price, *, rocket=True, free=False, rank=1, cat="식품", keyword="식품"):
    return {
        "productId": pid,
        "productName": name,
        "productPrice": price,
        "productImage": f"https://image1.coupangcdn.com/image/retail/images/{pid}.jpg",
        "productUrl": (
            f"https://link.coupang.com/re/AFFSDP?lptag=AF7062424&subid=AF7062424"
            f"&pageKey={pid}&itemId=1000{pid}&vendorItemId=2000{pid}"
        ),
        "categoryName": cat,
        "keyword": keyword,
        "rank": rank,
        "isRocket": rocket,
        "isFreeShipping": free,
    }


def _canon(pid, item_suffix=""):
    return f"https://www.coupang.com/vp/products/{pid}?itemId=1000{pid}{item_suffix}&vendorItemId=2000{pid}{item_suffix}"


def test_normalize_item_rejects_bad_inputs():
    good = gb.normalize_item(
        _raw(1, "  코카콜라   제로 ", 22280.0),
        group="goldbox", badge=gb.BADGE_GOLDBOX, source_label=gb.LABEL_GOLDBOX, category="식품", rank=1,
    )
    assert good is not None
    assert good["name"] == "코카콜라 제로"
    assert good["price_krw"] == 22280
    assert good["canonical_url"] == _canon(1)

    assert gb.normalize_item(_raw(2, "가격없음", 0), group="rocket", badge=gb.BADGE_ROCKET, source_label=gb.LABEL_ROCKET, category="식품", rank=1) is None
    bad_img = _raw(3, "이미지없음", 1000)
    bad_img["productImage"] = "http://image1.coupangcdn.com/x.jpg"
    assert gb.normalize_item(bad_img, group="rocket", badge=gb.BADGE_ROCKET, source_label=gb.LABEL_ROCKET, category="식품", rank=1) is None
    bad_img["productImage"] = "https://example.com/x.jpg"
    assert gb.normalize_item(bad_img, group="rocket", badge=gb.BADGE_ROCKET, source_label=gb.LABEL_ROCKET, category="식품", rank=1) is None


def test_dedupe_prefers_goldbox_and_lower_rocket_price():
    def cand(pid, price, group):
        return {"product_id": pid, "price_krw": price, "group": group, "name": f"상품{pid}"}

    out, dropped = gb.dedupe_candidates(
        [
            cand(1, 5000, "goldbox"),
            cand(1, 4000, "rocket"),   # 골드박스 우선 유지
            cand(2, 6900, "rocket"),
            cand(2, 4900, "rocket"),   # 같은 로켓 상품이면 더 낮은 가격 옵션
        ]
    )
    assert dropped == 2
    assert [(c["product_id"], c["price_krw"], c["group"]) for c in out] == [(1, 5000, "goldbox"), (2, 4900, "rocket")]


def test_resolve_link_only_accepts_verified_affiliate_urls():
    cand = {
        "canonical_url": _canon(1),
        "product_url": _raw(1, "x", 1000)["productUrl"],
    }
    dl = {_canon(1): {"shortenUrl": "https://link.coupang.com/a/abc123", "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=1"}}
    assert gb.resolve_link(cand, dl) == ("https://link.coupang.com/a/abc123", "deeplink")

    # landingUrl 에 lptag 가 없으면 딥링크를 믿지 않는다 → API productUrl(lptag 확인)로 대체
    bad = {_canon(1): {"shortenUrl": "https://link.coupang.com/a/abc123", "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=OTHER"}}
    assert gb.resolve_link(cand, bad) == (cand["product_url"], "api_product_url")

    # API productUrl 에도 lptag 가 없으면 버린다
    cand2 = {"canonical_url": _canon(2), "product_url": "https://link.coupang.com/re/AFFSDP?pageKey=2"}
    assert gb.resolve_link(cand2, {}) == (None, "no_verified_affiliate_link")


FAKE_GOLDBOX = [
    _raw(101, "코카콜라 제로 무라벨", 22280.0, rocket=True, rank=1, cat="식품"),
    _raw(102, "♥ S20스테이 (콘도형)", 272300.0, rocket=False, rank=2, cat="국내투어"),
]


def test_dry_run_builds_honest_goldbox_doc(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    monkeypatch.setenv("TRUEDEAL_COUPANG_SUB_ID", "AF7062424")

    monkeypatch.setattr(gb, "fetch_goldbox", lambda client: FAKE_GOLDBOX)
    monkeypatch.setattr(
        gb,
        "fetch_best",
        lambda client, cid, limit: [
            _raw(201, "곰곰 신선한 왕란", 9990.0, rocket=True, rank=1, cat="로켓프레시", keyword="식품"),
            _raw(202, "로켓 아닌 상품", 5000.0, rocket=False, rank=2, cat="식품", keyword="식품"),
            _raw(101, "코카콜라 제로 무라벨", 21280.0, rocket=True, rank=3, cat="식품", keyword="식품"),  # 골드박스와 같은 상품
        ],
    )

    def fake_deeplink(self, urls):
        out = {}
        for u in urls:
            pid = u.split("/products/")[1].split("?")[0]
            if pid == "102":  # 여행 상품은 딥링크 변환 실패
                out[u] = {"originalUrl": u}
                continue
            out[u] = {
                "originalUrl": u,
                "shortenUrl": f"https://link.coupang.com/a/fake{pid}",
                "landingUrl": f"https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey={pid}",
            }
        return out

    monkeypatch.setattr(gb.base.CoupangClient, "deeplink", fake_deeplink)

    rc = gb.main(["--dry-run", "--categories", "1012", "--limit", "20"])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)

    assert doc["schema"] == "truedeal.goldbox.v1"
    assert doc["honesty"] == gb.HONESTY_RULE
    assert doc["disclosure"]["required"].startswith("이 게시물은 쿠팡 파트너스 활동의 일환으로")
    assert doc["summary"]["goldbox"] == 2
    assert doc["summary"]["rocket"] == 1                     # 로켓 아닌 상품 제외 + 골드박스 중복 제거
    assert doc["summary"]["total"] == 3
    assert doc["summary"]["dropped_duplicates"] == 1
    assert gb.validate_doc(doc) == []

    by_id = {it["product_id"]: it for it in doc["items"]}
    assert set(by_id) == {101, 102, 201}
    assert by_id[101]["badge"] == "쿠팡 골드박스" and by_id[101]["source_label"] == "오늘의 골드박스 특가"
    assert by_id[201]["badge"] == "쿠팡 로켓" and by_id[201]["source_label"] == "로켓배송 인기 특가"
    assert by_id[101]["url"] == "https://link.coupang.com/a/fake101"
    assert by_id[102]["url"].startswith("https://link.coupang.com/re/AFFSDP?lptag=AF7062424")  # 딥링크 실패 → API 제휴 링크
    assert by_id[102]["link_source"] == "api_product_url"
    for it in doc["items"]:
        for banned in gb.FORBIDDEN_ITEM_KEYS:
            assert banned not in it
    assert doc["sources"][0]["id"] == "goldbox" and doc["sources"][0]["status"] == "ok"
    assert doc["sources"][1]["endpoint"].endswith("/products/bestcategories/1012")

    # 시크릿 값이 산출물·로그 어디에도 없다
    access, secret = gb.os.environ["COUPANG_ACCESS_KEY"], gb.os.environ["COUPANG_SECRET_KEY"]
    assert access not in json.dumps(doc) and secret not in json.dumps(doc)


def test_missing_secrets_preserves_existing_file(tmp_path, monkeypatch):
    out = tmp_path / "truedeal_goldbox.json"
    out.write_text('{"schema":"truedeal.goldbox.v1","items":[]}', encoding="utf-8")
    before = out.read_bytes()
    monkeypatch.delenv("COUPANG_ACCESS_KEY", raising=False)
    monkeypatch.delenv("COUPANG_SECRET_KEY", raising=False)

    def _no_network(*a, **k):  # pragma: no cover
        raise AssertionError("API called without keys")

    monkeypatch.setattr(gb, "fetch_goldbox", _no_network)
    rc = gb.main(["--write", str(out)])
    assert rc == 0
    assert out.read_bytes() == before


def test_validate_doc_rejects_fabricated_discount_fields():
    item = {
        "item_id": "gb-101",
        "product_id": 101,
        "group": "goldbox",
        "badge": "쿠팡 골드박스",
        "source_label": "오늘의 골드박스 특가",
        "name": "코카콜라 제로",
        "price_krw": 22280,
        "image": "https://image1.coupangcdn.com/image/x.jpg",
        "url": "https://link.coupang.com/a/abc123",
        "rocket": True,
        "free_shipping": False,
        "affiliate_channel": "AF7062424",
        "discount_percent": 42,
    }
    doc = gb.build_doc(
        [item],
        [{"id": "goldbox", "badge": "쿠팡 골드박스", "status": "ok"}],
        {"goldbox": 1, "rocket": 0, "total": 1},
        gb.base.now_kst(),
    )
    errs = gb.validate_doc(doc)
    assert any("discount_percent" in e for e in errs)
    item.pop("discount_percent")
    assert gb.validate_doc(doc) == []


@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_and_rate_errors_keep_existing_file(tmp_path, monkeypatch, status):
    out = tmp_path / "truedeal_goldbox.json"
    out.write_text('{"keep":"me"}', encoding="utf-8")
    before = out.read_bytes()
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))

    def _raise(client):
        raise gb.base.SourceAuthError("auth") if status != 429 else gb.base.SourceRateError("rate")

    monkeypatch.setattr(gb, "fetch_goldbox", _raise)
    monkeypatch.setattr(gb, "fetch_best", lambda client, cid, limit: [])
    rc = gb.main(["--write", str(out), "--categories", "1012"])
    assert rc == 1
    assert out.read_bytes() == before


# --------------------------------------------------------------------------- #
# 개당/단위 단가 배지 파서
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "name,price,badge,basis",
    [
        # 2026-12-31 unit_badge_parser_v2 기대값 (총량 명시 패턴만 채택 · 4/149 = 100% 정확)
        ("코카콜라 제로 355ml x 24", 22280, "100ml당 262원", "100ml"),
        ("코멧 천연펄프 키친타월 250매 x 12롤", 13344, "매당 4.4원", "매"),
        ("오뚜기 컵밥 400g 6개", 12000, "100g당 500원", "100g"),
        ("삼다수 1.5L × 12개", 18000, "100ml당 100원", "100ml"),
        ("무항생제 신선 특란 1.8kg", 8990, "100g당 499원", "100g"),
        ("모나리자 스마트 다용도 키친타올 250매 x 12롤", 11730, "매당 3.9원", "매"),
        ("CJ 햇반 2kg", 10000, "100g당 500원", "100g"),
        ("탐사 소금 500g", 5000, "100g당 1,000원", "100g"),
        ("아바드 가제손수건 10개입", 3330, "개당 333원", "개"),
        ("하루온 붙이는 핫팩 50g 10개입", 7980, "100g당 1,596원", "100g"),
    ],
)
def test_parse_unit_price_bundles(name, price, badge, basis):
    out = gb.parse_unit_price(name, price)
    assert out is not None
    assert out["unit_badge"] == badge
    assert out["unit_basis"] == basis
    assert out["unit_price_krw"] > 0


@pytest.mark.parametrize(
    "name,price",
    [
        ("코카콜라 제로 500ml 1+1", 5000),                 # 1+1 모호
        ("사은품 증정 100ml x 2", 5000),                    # 증정
        ("물티슈 옵션 선택 100매", 5000),                    # 옵션 선택
        ("♥ S20스테이 (콘도형)", 272300),                   # 여행상품
        ("게스 여성용 기모 와이드 데님", 122600),            # 패션
        ("크린랩 뽑아쓰는 크린백 25cm x 35cm", 6120),       # 치수
        ("신일 박스테이프 폭 48mm x 길이 40m x 두께 0.57mm", 3450),
        ("코멧 53 μm 경포장용 박스 테이프 48 mm*40 m", 3410),
        ("코카콜라 제로 무라벨", 22280),                    # 수량 없음
        ("무항생제 신선 특란 1입", 1990),                   # 1입(단품)
        ("김정문알로에 큐어 인텐시브 2X 크림", 7920),       # 2X는 수량 아님
        ("에너지드링크 10000mAh 보조배터리", 18900),         # 전기 용량
        ("곰곰 특란 30구", 9990),                           # v2: 단일 개수(총 묶음 수 미확정)
        ("모나리자 키친타올 100매", 3000),                   # v2: 단일 개수(총 묶음 수 미확정)
        ("코멧 키친타월 150매", 6990),                       # v2: 단일 개수(옵션 수량 누락 · v1 오표기의 원인)
    ],
)
def test_parse_unit_price_rejects_ambiguous_or_non_quantitative(name, price):
    assert gb.parse_unit_price(name, price) is None


def test_parse_unit_price_blocks_specs_of_appliances_and_stationery():
    assert gb.parse_unit_price("홈플래닛 스테인레스 디지털 백라이팅 주방저울 1kg", 6590) is None
    assert gb.parse_unit_price("쿠쿠 전자레인지 다이얼식 20L", 52820, "주방용품", "가전디지털") is None
    assert gb.parse_unit_price("홈플래닛 초음파 가습기 4L", 23690, "가전디지털", "가전디지털") is None
    assert gb.parse_unit_price("탐사 무인쇄 종이용기 520ml", 5190) is None
    assert gb.parse_unit_price("탐사 캐릭터 스케치북 130g", 5950) is None
    # 가전·패션 카테고리는 수량이 적혀도 단가를 지어내지 않는다
    assert gb.parse_unit_price("무선청소기 500g", 50000, "가전디지털", "가전디지털") is None
    assert gb.parse_unit_price("패딩 500g", 50000, "패션의류", "패션의류") is None


def test_apply_unit_fields_sets_null_when_not_parseable():
    items = [
        {"name": "코멧 천연펄프 키친타월 150매 x 8롤", "price_krw": 6990, "category": "주방용품", "product_category": "생활용품"},
        {"name": "♥ S20스테이 (콘도형)", "price_krw": 272300, "category": "국내투어", "product_category": "국내투어"},
        {"name": "코멧 키친타월 150매", "price_krw": 6990, "category": "주방용품", "product_category": "생활용품"},
    ]
    assert gb.apply_unit_fields(items) == 1
    assert items[0]["unit_badge"] == "매당 5.8원"
    assert items[1]["unit_badge"] is None and items[1]["unit_price_krw"] is None and items[1]["unit_basis"] is None
    assert items[2]["unit_badge"] is None and items[2]["unit_price_krw"] is None and items[2]["unit_basis"] is None


# --------------------------------------------------------------------------- #
# 자체 가격 이력 누적
# --------------------------------------------------------------------------- #
def _iso(dt: datetime) -> str:
    return gb.base.iso_kst(dt)


def test_record_history_first_point_never_fabricates_metrics():
    now = datetime(2026, 12, 30, 19, 37, 22, tzinfo=gb.base.KST)
    history = gb.empty_history()
    items = [{"product_id": 101, "name": "코카콜라 제로 무라벨", "price_krw": 22280}]
    gb.record_history(history, items, _iso(now), now)
    it = items[0]
    assert it["history_count"] == 1
    assert it["min_price_krw"] == it["max_price_krw"] == it["avg_price_krw"] == 22280
    assert it["delta_pct"] is None
    assert it["is_tracked_lowest"] is False
    assert it["low_gap_pct"] is None                     # 이력 1건 — 최저가 근접도 지어내지 않음
    assert history["items"]["101"]["points"] == [[_iso(now), 22280]]
    assert gb.validate_history_doc(history) == []


def test_record_history_accumulates_lowest_and_delta_against_previous_different_price():
    t1 = datetime(2026, 12, 30, 19, 37, 22, tzinfo=gb.base.KST)
    t2 = datetime(2026, 12, 30, 21, 29, 0, tzinfo=gb.base.KST)
    t3 = datetime(2026, 12, 31, 9, 20, 0, tzinfo=gb.base.KST)
    t4 = datetime(2026, 12, 31, 15, 20, 0, tzinfo=gb.base.KST)
    history = gb.empty_history()

    def run(dt, price):
        items = [{"product_id": 101, "name": "코카콜라 제로 무라벨", "price_krw": price}]
        gb.record_history(history, items, _iso(dt), dt)
        return items[0]

    assert run(t1, 22280)["history_count"] == 1
    same = run(t2, 22280)                                  # 같은 가격 2회차 — 최저가·변동률 유지
    assert same["history_count"] == 2
    assert same["delta_pct"] is None
    assert same["is_tracked_lowest"] is True
    assert same["low_gap_pct"] == 0.0                      # 2회차부터 계산 — 현재가 = 추적 최저가
    assert same["min_price_krw"] == same["max_price_krw"] == same["avg_price_krw"] == 22280

    lower = run(t3, 19990)                                 # 10.3% 인하
    assert lower["history_count"] == 3
    assert lower["delta_pct"] == -10.3
    assert lower["min_price_krw"] == 19990 and lower["max_price_krw"] == 22280
    assert lower["avg_price_krw"] == 21517
    assert lower["is_tracked_lowest"] is True
    assert lower["low_gap_pct"] == 0.0                    # 신규 최저가

    higher = run(t4, 25000)                                # 직전 다른 가격(19990) 대비 +25.1%
    assert higher["history_count"] == 4
    assert higher["delta_pct"] == 25.1
    assert higher["is_tracked_lowest"] is False
    assert higher["low_gap_pct"] == 25.1                   # 최저가 19990 대비 +25.1%
    assert higher["min_price_krw"] == 19990 and higher["max_price_krw"] == 25000
    assert gb.validate_doc(gb.build_doc(
        [dict(_base_item(), **higher)],
        [{"id": "goldbox", "badge": gb.BADGE_GOLDBOX, "status": "ok"}],
        {"goldbox": 1, "rocket": 0, "total": 1},
        t4,
    )) == []


def test_record_history_dedupes_same_timestamp_and_caps_points():
    now = datetime(2026, 12, 30, 19, 37, 22, tzinfo=gb.base.KST)
    iso = _iso(now)
    history = gb.empty_history()
    pts = [[f"2026-01-01T00:{i:02d}:00+09:00", 1000 + i] for i in range(gb.HISTORY_MAX_POINTS)]
    history["items"]["101"] = {"product_id": 101, "name": "x", "points": pts}
    items = [{"product_id": 101, "name": "x", "price_krw": 999}]
    gb.record_history(history, items, iso, now)
    saved = history["items"]["101"]["points"]
    assert len(saved) == gb.HISTORY_MAX_POINTS                      # 1095 유지 (하루 3회 × 365일)
    assert gb.HISTORY_MAX_POINTS == 1095
    assert saved[-1] == [iso, 999] and saved[0] == pts[1]           # 가장 오래된 포인트 1개 정리
    # 같은 시각으로 다시 기록해도 중복 포인트가 생기지 않는다
    items2 = [{"product_id": 101, "name": "x", "price_krw": 999}]
    gb.record_history(history, items2, iso, now)
    assert history["items"]["101"]["points"].count([iso, 999]) == 1
    assert items2[0]["history_count"] == gb.HISTORY_MAX_POINTS


def test_history_constants_cover_12_months():
    assert gb.HISTORY_MAX_POINTS == 1095          # 하루 3회 × 365일
    assert gb.HISTORY_RETENTION_DAYS == 365       # 12개월
    assert gb.empty_history()["max_points_per_item"] == 1095


def test_record_history_keeps_unseen_items_for_365_days_only():
    now = datetime(2026, 12, 30, 21, 20, 0, tzinfo=gb.base.KST)
    history = gb.empty_history()
    history["items"]["201"] = {
        "product_id": 201, "name": "100일 전 상품",
        "points": [[_iso(now - gb.timedelta(days=100)), 5000]],
    }
    history["items"]["202"] = {
        "product_id": 202, "name": "366일 전 상품",
        "points": [[_iso(now - gb.timedelta(days=366)), 7000]],
    }
    items = [{"product_id": 101, "name": "오늘 상품", "price_krw": 22280}]
    gb.record_history(history, items, _iso(now), now)
    assert "201" in history["items"]              # 365일 이내 미등장 상품 이력은 보존
    assert "202" not in history["items"]           # 365일 지난 상품만 정리
    assert gb.validate_history_doc(history) == []


def test_coupang_history_switch_defaults_off_and_only_exactly_1_enables(monkeypatch):
    monkeypatch.delenv(gb.HISTORY_ENABLE_ENV, raising=False)
    assert gb.HISTORY_ENABLE_ENV == "TRUEDEAL_ENABLE_COUPANG_HISTORY"
    assert gb.coupang_history_enabled() is False              # 기본 OFF
    for value in ("0", "true", "TRUE", "yes", "", " 2 "):
        monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, value)
        assert gb.coupang_history_enabled() is False
    monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, " 1 ")
    assert gb.coupang_history_enabled() is True              # 명시적으로 1일 때만 ON


def test_main_default_off_does_not_touch_coupang_history(tmp_path, monkeypatch, capsys):
    """2026-12-31: 쿠팡 API 가격 이력은 기본 OFF — 이력 파일을 읽지도 쓰지도 않고,
    항목에 이력 지표(history_count 계열)를 붙이지 않는다."""
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    monkeypatch.setenv("TRUEDEAL_COUPANG_SUB_ID", "AF7062424")
    monkeypatch.delenv(gb.HISTORY_ENABLE_ENV, raising=False)

    monkeypatch.setattr(gb, "fetch_goldbox", lambda client: [
        _raw(101, "코멧 천연펄프 키친타월 150매 x 8롤", 6990.0, rocket=True, rank=1, cat="주방용품"),
    ])
    monkeypatch.setattr(gb, "fetch_best", lambda client, cid, limit: [])

    def fake_deeplink(self, urls):
        return {
            u: {
                "originalUrl": u,
                "shortenUrl": "https://link.coupang.com/a/fake101",
                "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=101",
            }
            for u in urls
        }

    monkeypatch.setattr(gb.base.CoupangClient, "deeplink", fake_deeplink)

    out = tmp_path / "truedeal_goldbox.json"
    hist = tmp_path / "goldbox_history.json"
    hist.write_text('{"schema":"truedeal.goldbox_history.v1","items":{"101":{"points":[["2026-12-30T19:37:22+09:00",6990]]}}}', encoding="utf-8")
    before = hist.read_bytes()

    t1 = datetime(2026, 12, 30, 19, 37, 22, tzinfo=gb.base.KST)
    monkeypatch.setattr(gb.base, "now_kst", lambda: t1)
    assert gb.main(["--write", str(out), "--categories", "1012"]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    it = doc["items"][0]
    assert it["unit_badge"] == "매당 5.8원"                # 단가 배지(v2)는 유지
    for key in ("history_count", "min_price_krw", "max_price_krw", "avg_price_krw",
                "delta_pct", "is_tracked_lowest", "low_gap_pct"):
        assert key not in it
    assert gb.validate_doc(doc) == []
    assert hist.read_bytes() == before                      # 기존 이력 파일은 건드리지 않는다

    # 이력 파일이 없는 상태에서도 새로 만들지 않는다
    hist.unlink()
    assert gb.main(["--write", str(out), "--categories", "1012"]) == 0
    assert not hist.exists()


def test_main_flag_other_than_1_does_not_write_history(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    monkeypatch.setenv("TRUEDEAL_COUPANG_SUB_ID", "AF7062424")
    monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, "true")
    monkeypatch.setattr(gb, "fetch_goldbox", lambda client: [
        _raw(101, "코멧 천연펄프 키친타월 150매 x 8롤", 6990.0, rocket=True, rank=1, cat="주방용품"),
    ])
    monkeypatch.setattr(gb, "fetch_best", lambda client, cid, limit: [])

    def fake_deeplink(self, urls):
        return {
            u: {
                "originalUrl": u,
                "shortenUrl": "https://link.coupang.com/a/fake101",
                "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=101",
            }
            for u in urls
        }

    monkeypatch.setattr(gb.base.CoupangClient, "deeplink", fake_deeplink)
    out = tmp_path / "truedeal_goldbox.json"
    hist = tmp_path / "goldbox_history.json"
    assert gb.main(["--write", str(out), "--categories", "1012"]) == 0
    assert not hist.exists()
    assert "history_count" not in json.loads(out.read_text(encoding="utf-8"))["items"][0]


def test_main_writes_history_next_to_output_and_second_run_counts_two(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    monkeypatch.setenv("TRUEDEAL_COUPANG_SUB_ID", "AF7062424")
    monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, "1")          # 스위치 ON일 때만 이력 누적

    monkeypatch.setattr(gb, "fetch_goldbox", lambda client: [
        _raw(101, "코멧 천연펄프 키친타월 150매 x 8롤", 6990.0, rocket=True, rank=1, cat="주방용품"),
    ])
    monkeypatch.setattr(gb, "fetch_best", lambda client, cid, limit: [])

    def fake_deeplink(self, urls):
        return {
            u: {
                "originalUrl": u,
                "shortenUrl": "https://link.coupang.com/a/fake101",
                "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=101",
            }
            for u in urls
        }

    monkeypatch.setattr(gb.base.CoupangClient, "deeplink", fake_deeplink)

    out = tmp_path / "truedeal_goldbox.json"
    hist = tmp_path / "goldbox_history.json"

    t1 = datetime(2026, 12, 30, 19, 37, 22, tzinfo=gb.base.KST)
    monkeypatch.setattr(gb.base, "now_kst", lambda: t1)
    assert gb.main(["--write", str(out), "--categories", "1012"]) == 0
    doc1 = json.loads(out.read_text(encoding="utf-8"))
    assert doc1["items"][0]["unit_badge"] == "매당 5.8원"
    assert doc1["items"][0]["history_count"] == 1
    assert doc1["items"][0]["is_tracked_lowest"] is False
    assert doc1["items"][0]["low_gap_pct"] is None
    h1 = json.loads(hist.read_text(encoding="utf-8"))
    assert h1["schema"] == gb.HISTORY_SCHEMA
    assert h1["items"]["101"]["points"] == [[_iso(t1), 6990]]

    t2 = datetime(2026, 12, 30, 21, 29, 0, tzinfo=gb.base.KST)
    monkeypatch.setattr(gb.base, "now_kst", lambda: t2)
    assert gb.main(["--write", str(out), "--categories", "1012"]) == 0
    doc2 = json.loads(out.read_text(encoding="utf-8"))
    assert doc2["items"][0]["history_count"] == 2
    assert doc2["items"][0]["delta_pct"] is None
    assert doc2["items"][0]["is_tracked_lowest"] is True
    assert doc2["items"][0]["low_gap_pct"] == 0.0
    h2 = json.loads(hist.read_text(encoding="utf-8"))
    assert len(h2["items"]["101"]["points"]) == 2
    assert gb.validate_doc(doc2) == [] and gb.validate_history_doc(h2) == []


def _base_item():
    return {
        "item_id": "gb-101",
        "product_id": 101,
        "group": "goldbox",
        "badge": gb.BADGE_GOLDBOX,
        "source_label": gb.LABEL_GOLDBOX,
        "name": "코카콜라 제로 무라벨",
        "price_krw": 22280,
        "image": "https://image1.coupangcdn.com/image/x.jpg",
        "url": "https://link.coupang.com/a/abc123",
        "rocket": True,
        "free_shipping": False,
        "affiliate_channel": gb.CHANNEL_ID,
        "unit_badge": None,
        "unit_price_krw": None,
        "unit_basis": None,
    }


def test_validate_doc_blocks_fabricated_history_metrics():
    bad = dict(_base_item(), history_count=1, min_price_krw=22280, max_price_krw=22280,
               avg_price_krw=22280, delta_pct=-5.0, is_tracked_lowest=True)
    doc = gb.build_doc(
        [bad],
        [{"id": "goldbox", "badge": gb.BADGE_GOLDBOX, "status": "ok"}],
        {"goldbox": 1, "rocket": 0, "total": 1},
        gb.base.now_kst(),
    )
    errs = gb.validate_doc(doc)
    assert any("is_tracked_lowest requires history_count>=2" in e for e in errs)
    assert any("delta_pct requires history_count>=2" in e for e in errs)
    ok = dict(_base_item(), history_count=1, min_price_krw=22280, max_price_krw=22280,
              avg_price_krw=22280, delta_pct=None, is_tracked_lowest=False, low_gap_pct=None)
    doc["items"] = [ok]
    assert gb.validate_doc(doc) == []

    # low_gap_pct: 이력 1건에 숫자를 지어내면 반려, 이력 2건차는 반드시 있어야 하고 실제 최저가와 맞아야 한다
    bad_gap1 = dict(_base_item(), history_count=1, min_price_krw=22280, max_price_krw=22280,
                    avg_price_krw=22280, delta_pct=None, is_tracked_lowest=False, low_gap_pct=0.0)
    doc["items"] = [bad_gap1]
    assert any("low_gap_pct requires history_count>=2" in e for e in gb.validate_doc(doc))

    missing_gap = dict(_base_item(), history_count=2, min_price_krw=19990, max_price_krw=22280,
                       avg_price_krw=21517, delta_pct=11.4, is_tracked_lowest=False, low_gap_pct=None)
    doc["items"] = [missing_gap]
    assert any("low_gap_pct required when history_count>=2" in e for e in gb.validate_doc(doc))

    wrong_gap = dict(missing_gap, low_gap_pct=5.0)       # 실제로는 (22280-19990)/19990 = +11.5%
    doc["items"] = [wrong_gap]
    assert any("low_gap_pct mismatch" in e for e in gb.validate_doc(doc))

    good_gap = dict(missing_gap, low_gap_pct=11.5)
    doc["items"] = [good_gap]
    assert gb.validate_doc(doc) == []

    lowest_gap = dict(_base_item(), price_krw=19990, history_count=2, min_price_krw=19990,
                      max_price_krw=22280, avg_price_krw=21135, delta_pct=-10.3,
                      is_tracked_lowest=True, low_gap_pct=0.0)
    doc["items"] = [lowest_gap]
    assert gb.validate_doc(doc) == []

    bad_unit = dict(_base_item(), unit_badge="개당", unit_price_krw=100)
    doc["items"] = [bad_unit]
    assert any("unit_badge invalid" in e for e in gb.validate_doc(doc))
    no_badge = dict(_base_item(), unit_badge=None, unit_price_krw=100)
    doc["items"] = [no_badge]
    assert any("without unit_badge" in e for e in gb.validate_doc(doc))
