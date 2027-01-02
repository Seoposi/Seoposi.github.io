"""TrueDeal 오퍼 파이프라인(scripts/truedeal_offers_pipeline.py) 단위·통합 테스트.

실제 네트워크·실제 키는 쓰지 않는다. 키가 필요한 경로는 실행 시점에 무작위 문자열을
monkeypatch 로 주입하거나, 쿠팡 클라이언트를 가짜로 바꿔 끼운다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets

import pytest

from scripts import truedeal_offers_pipeline as pl


def _deals_doc(deals):
    return {"schema": "truedeal.deals.v1", "deals": deals}


def _write_deals(tmp_path, deals):
    p = tmp_path / "deals.json"
    p.write_text(json.dumps(_deals_doc(deals), ensure_ascii=False), encoding="utf-8")
    return p


DEAL = {
    "id": "kca:1276:1787",
    "title": "테크 실내건조 액체세제(2.7L)",
    "price_krw": 9800,
}


def test_signature_matches_cea_spec():
    access, secret = "unit-" + secrets.token_hex(4), "unit-" + secrets.token_hex(8)
    query = "keyword=%ED%85%8C%ED%81%AC&limit=3&subId=AF7062424"
    sd = "261230T101500Z"
    auth = pl.coupang_authorization("GET", pl.COUPANG_SEARCH_PATH, query, access, secret, sd)
    expected = hmac.new(
        secret.encode(), f"{sd}GET{pl.COUPANG_SEARCH_PATH}{query}".encode(), hashlib.sha256
    ).hexdigest()
    assert auth == (
        f"CEA algorithm=HmacSHA256, access-key={access}, signed-date={sd}, signature={expected}"
    )
    assert len(expected) == 64


def test_keyword_from_deal_strips_spec_parentheses():
    assert pl.keyword_from_deal(DEAL) == "테크 실내건조 액체세제"
    assert pl.keyword_from_deal({"title": "코카콜라 제로 500ml(24개)"}) == "코카콜라 제로 500ml"


def test_match_product_prefers_full_token_match_by_rank():
    products = [
        {"productId": 1, "productName": "허글리 캡슐 세탁세제", "productPrice": 16300, "rank": 1},
        {"productId": 2, "productName": "테크 베이킹소다 실내건조 액체세제 리필", "productPrice": 5650, "rank": 7},
        {"productId": 3, "productName": "테크 실내건조 베이직 뉴 액체세제 일반용 단캡 본품", "productPrice": 15810.0, "rank": 6},
    ]
    product, score = pl.match_product(DEAL, products)
    assert score == 1.0
    assert product["productId"] == 3
    assert pl.match_product(DEAL, products[:1])[0] is None


def test_canonical_product_url_from_affiliate_link():
    product_url = (
        "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&subid=AF7062424"
        "&pageKey=8688214282&itemId=8404999007&vendorItemId=88396082566&token=31850C"
    )
    assert pl.canonical_product_url(product_url) == (
        "https://www.coupang.com/vp/products/8688214282?itemId=8404999007&vendorItemId=88396082566"
    )
    assert pl.canonical_product_url("https://example.com/x") is None


def test_result_url_validation():
    ok = "https://link.coupang.com/a/jTYYwwBmA8"
    assert pl.is_safe_result_url(ok)
    assert pl.is_safe_result_url("https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=1", require_lptag=True)
    assert not pl.is_safe_result_url("http://link.coupang.com/a/x")
    assert not pl.is_safe_result_url("https://example.com/a/x")
    assert not pl.is_safe_result_url("https://link.coupang.com/a/TBD123")
    assert not pl.is_safe_result_url("https://click.linkprice.com/x", require_lptag=True)


def test_parse_unit_price():
    assert pl.parse_unit_price("테크 실내건조 베이직 뉴 액체세제 일반용 단캡 본품", 15810) == (None, None)
    assert pl.parse_unit_price("허글리 초고농축 액상 세탁세제, 4개, 3L", 36400)[1] == "100ml"
    assert pl.parse_unit_price("테크 리필 1.5L", 6000) == (400.0, "100ml")
    assert pl.parse_unit_price("두루마리 화장지 30롤", 12000) == (400.0, "롤")


def test_pre_approval_dry_run_never_calls_api(tmp_path, monkeypatch, capsys):
    deals = _write_deals(tmp_path, [DEAL])
    monkeypatch.setenv("TRUEDEAL_COUPANG_APPROVED", "false")
    monkeypatch.delenv("COUPANG_ACCESS_KEY", raising=False)
    monkeypatch.delenv("COUPANG_SECRET_KEY", raising=False)

    def _no_network(*a, **k):  # pragma: no cover
        raise AssertionError("API called before approval")

    monkeypatch.setattr(pl, "_urlopen", _no_network)
    rc = pl.main(["--dry-run", "--deals", str(deals)])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["affiliate"]["coupang_partners"]["approved"] is False
    assert all(o["status"] == "pending_approval" and o["url"] is None for o in doc["offers"])
    assert doc["summary"]["by_status"]["live"] == 0
    assert pl.validate_doc(doc, {DEAL["id"]}) == []


def test_missing_secrets_preserves_existing_file(tmp_path, monkeypatch):
    deals = _write_deals(tmp_path, [DEAL])
    out = tmp_path / "truedeal_offers.json"
    live_offer = {
        "offer_id": "kca-1276-1787-coupang",
        "deal_id": DEAL["id"],
        "mall": "coupang",
        "price_krw": 15810,
        "shipping_krw": None,
        "unit_price_krw": None,
        "unit_label": None,
        "url": "https://link.coupang.com/a/keepMeLive",
        "is_affiliate": True,
        "affiliate_channel": "AF7062424",
        "source_type": "coupang_api",
        "checked_at": "2026-12-30T19:30:00+09:00",
        "expires_at": "2027-01-01T19:30:00+09:00",
        "status": "live",
        "note": "productId=8688214282",
    }
    doc = pl.build_doc([DEAL], [live_offer], pl.now_kst(), True, False)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    before = out.read_bytes()

    monkeypatch.delenv("COUPANG_ACCESS_KEY", raising=False)
    monkeypatch.delenv("COUPANG_SECRET_KEY", raising=False)
    monkeypatch.setenv("TRUEDEAL_COUPANG_APPROVED", "true")
    rc = pl.main(["--write", str(out), "--deals", str(deals)])
    assert rc == 0
    assert out.read_bytes() == before


def test_live_offer_end_to_end_with_fake_client(tmp_path, monkeypatch, capsys):
    deals = _write_deals(tmp_path, [DEAL])
    monkeypatch.setenv("TRUEDEAL_COUPANG_APPROVED", "true")
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    monkeypatch.setenv("TRUEDEAL_COUPANG_SUB_ID", "AF7062424")

    product = {
        "productId": 8688214282,
        "productName": "테크 실내건조 베이직 뉴 액체세제 일반용 단캡 본품",
        "productPrice": 15810,
        "isFreeShipping": False,
        "shippingFee": None,
        "rank": 6,
        "productUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=8688214282&itemId=8404999007&vendorItemId=88396082566",
    }
    monkeypatch.setattr(
        pl.CoupangClient,
        "search",
        lambda self, keyword, limit: {"productData": [product]},
    )
    monkeypatch.setattr(
        pl.CoupangClient,
        "deeplink",
        lambda self, urls: {
            urls[0]: {
                "shortenUrl": "https://link.coupang.com/a/fakeShort01",
                "landingUrl": "https://link.coupang.com/re/AFFSDP?lptag=AF7062424&pageKey=8688214282",
            }
        },
    )

    out = tmp_path / "truedeal_offers.json"
    rc = pl.main(["--write", str(out), "--deals", str(deals)])
    assert rc == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["affiliate"]["coupang_partners"]["approved"] is True
    assert doc["sample_fixture"]["is_sample"] is False
    assert doc["pipeline"]["secret_values_included"] is False
    assert doc["summary"]["by_status"]["live"] == 1
    offer = doc["offers"][0]
    assert offer["offer_id"] == "kca-1276-1787-coupang"
    assert offer["deal_id"] == DEAL["id"]
    assert offer["price_krw"] == 15810
    assert offer["shipping_krw"] is None
    assert offer["url"] == "https://link.coupang.com/a/fakeShort01"
    assert offer["affiliate_channel"] == "AF7062424"
    assert offer["source_type"] == "coupang_api"
    assert offer["status"] == "live"
    assert pl.validate_doc(doc, {DEAL["id"]}) == []
    # 시크릿 값이 산출물 어디에도 없다
    access, secret = pl.os.environ["COUPANG_ACCESS_KEY"], pl.os.environ["COUPANG_SECRET_KEY"]
    raw = out.read_text(encoding="utf-8") + capsys.readouterr().err
    assert access not in raw and secret not in raw


@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_and_rate_errors_are_not_retried_and_fail_job(tmp_path, monkeypatch, status):
    deals = _write_deals(tmp_path, [DEAL])
    monkeypatch.setenv("TRUEDEAL_COUPANG_APPROVED", "true")
    monkeypatch.setenv("COUPANG_ACCESS_KEY", "unit-" + secrets.token_hex(4))
    monkeypatch.setenv("COUPANG_SECRET_KEY", "unit-" + secrets.token_hex(8))
    calls = {"n": 0}

    def _raise(req, timeout=None):
        calls["n"] += 1
        raise pl.urllib.error.HTTPError("https://api-gateway.coupang.com", status, "err", {}, None)

    monkeypatch.setattr(pl.urllib.request, "urlopen", _raise)
    out = tmp_path / "truedeal_offers.json"
    live_offer = {
        "offer_id": "kca-1276-1787-coupang",
        "deal_id": DEAL["id"],
        "mall": "coupang",
        "price_krw": 15810,
        "shipping_krw": None,
        "unit_price_krw": None,
        "unit_label": None,
        "url": "https://link.coupang.com/a/keepMeLive",
        "is_affiliate": True,
        "affiliate_channel": "AF7062424",
        "source_type": "coupang_api",
        "checked_at": "2026-12-30T19:30:00+09:00",
        "expires_at": "2027-01-01T19:30:00+09:00",
        "status": "live",
        "note": "productId=8688214282",
    }
    out.write_text(
        json.dumps(pl.build_doc([DEAL], [live_offer], pl.now_kst(), True, False), ensure_ascii=False),
        encoding="utf-8",
    )
    before = out.read_bytes()
    rc = pl.main(["--write", str(out), "--deals", str(deals)])
    assert rc == 1
    assert calls["n"] == 1  # 재시도 없음
    assert out.read_bytes() == before  # 기존 live 파일 유지
