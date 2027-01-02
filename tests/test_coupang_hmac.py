"""쿠팡 파트너스 HMAC-SHA256 서명 구조 단위 테스트 (순수 함수)."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone

from truedeal_pipeline.adapters.coupang_partners import (
    build_coupang_authorization,
    build_coupang_query,
    coupon_datetime_utc,
    split_path_query,
)


def test_datetime_format_is_utc_yyMMddTHHmmssZ():
    dt = datetime(2026, 12, 25, 3, 4, 5, tzinfo=timezone.utc)
    assert coupon_datetime_utc(dt) == "261225T030405Z"
    # 다른 타임존 입력도 UTC 로 변환
    kst = datetime(2026, 12, 25, 12, 4, 5, tzinfo=timezone(__import__("datetime").timedelta(hours=9)))
    assert coupon_datetime_utc(kst) == "261225T030405Z"


def test_query_is_url_encoded_and_signed_verbatim(cred):
    access, secret = cred(), cred()
    query = build_coupang_query("유산균", 10)
    assert query.startswith("keyword=") and query.endswith("&limit=10")
    assert "%" in query  # 한글 URL 인코딩

    dt = "261225T030405Z"
    auth = build_coupang_authorization("GET", "/v2/providers/affiliate_open_api/apis/openapi/products/search", query, access, secret, dt)

    assert auth.startswith("CEA algorithm=HmacSHA256,access-key=" + access + ",")
    assert f",signed-date={dt}," in auth

    message = f"{dt}GET/v2/providers/affiliate_open_api/apis/openapi/products/search{query}".encode()
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    assert auth == (
        f"CEA algorithm=HmacSHA256,access-key={access},signed-date={dt},signature={expected}"
    )


def test_signature_changes_with_query_method_secret_and_date(cred):
    access, secret = cred(), cred()
    path = "/v2/providers/affiliate_open_api/apis/openapi/products/search"
    q1 = build_coupang_query("유산균", 10)
    q2 = build_coupang_query("유산균", 5)
    dt = "261225T030405Z"
    base = build_coupang_authorization("GET", path, q1, access, secret, dt)
    sig = lambda a: a.rsplit("signature=", 1)[1]

    assert sig(base) != sig(build_coupang_authorization("GET", path, q2, access, secret, dt))
    assert sig(base) != sig(build_coupang_authorization("POST", path, q1, access, secret, dt))
    assert sig(base) != sig(build_coupang_authorization("GET", path, q1, access, cred(), dt))
    assert sig(base) != sig(build_coupang_authorization("GET", path, q1, access, secret, "261225T030406Z"))
    assert len(sig(base)) == 64 and all(c in "0123456789abcdef" for c in sig(base))


def test_split_path_query():
    assert split_path_query("/a/b?x=1&y=2") == ("/a/b", "x=1&y=2")
    assert split_path_query("/a/b") == ("/a/b", "")
