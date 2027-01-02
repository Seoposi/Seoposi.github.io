"""③ 쿠팡 파트너스 오픈 API 어댑터 — HMAC-SHA256 서명(CEA) 구조 포함.

- 인증: `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY` (미설정 시 경고 로그 + 빈 결과).
- 서명(공식 문서): message = signed-date + method + path + query
  signature = hex(HMAC_SHA256(secret_key, message))
  Authorization: `CEA algorithm=HmacSHA256,access-key={access},signed-date={yyMMdd'T'HHmmss'Z'},signature={sig}`
- 검색 API: GET /v2/providers/affiliate_open_api/apis/openapi/products/search?keyword=...&limit=10
  (시간당 10회 호출 제한 → 키워드 수를 `COUPANG_MAX_KEYWORDS` 로 제한한다.)
"""

from __future__ import annotations

import hashlib
import hmac
import urllib.parse
from datetime import datetime, timezone
from typing import Any

from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok

COUPANG_API_HOST = "https://api-gateway.coupang.com"
COUPANG_SEARCH_PATH = "/v2/providers/affiliate_open_api/apis/openapi/products/search"


def coupon_datetime_utc(dt: datetime | None = None) -> str:
    """쿠팡 서명용 UTC 시각 문자열: yyMMdd'T'HHmmss'Z'."""
    dt = (dt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return dt.strftime("%y%m%dT%H%M%SZ")


def build_coupang_query(keyword: str, limit: int) -> str:
    """서명 대상과 실제 요청에 똑같이 쓰이는 raw query string."""
    return f"keyword={urllib.parse.quote(keyword)}&limit={int(limit)}"


def build_coupang_authorization(
    method: str,
    path: str,
    query: str,
    access_key: str,
    secret_key: str,
    signed_date: str,
) -> str:
    """쿠팡 파트너스 Authorization 헤더 값(CEA HMAC-SHA256)을 만든다."""
    message = f"{signed_date}{method.upper()}{path}{query}"
    signature = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256,access-key={access_key},"
        f"signed-date={signed_date},signature={signature}"
    )


def split_path_query(uri: str) -> tuple[str, str]:
    """'/path?a=1&b=2' → ('/path', 'a=1&b=2')."""
    parts = uri.split("?", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


class CoupangPartnersAdapter(BaseAdapter):
    name = "coupang"

    def required_env(self) -> tuple[str, ...]:
        return ("COUPANG_ACCESS_KEY", "COUPANG_SECRET_KEY")

    def _collect(self) -> list[DealItem]:
        access_key = self.env["COUPANG_ACCESS_KEY"].strip()
        secret_key = self.env["COUPANG_SECRET_KEY"].strip()
        host = (self.env.get("COUPANG_API_HOST") or COUPANG_API_HOST).rstrip("/")
        limit = self._env_int("COUPANG_LIMIT", 10, lo=1, hi=10)
        max_kw = self._env_int("COUPANG_MAX_KEYWORDS", 3, lo=1, hi=10)

        items: list[DealItem] = []
        errors: list[str] = []
        for keyword in self.keywords[:max_kw]:
            try:
                query = build_coupang_query(keyword, limit)
                auth = build_coupang_authorization(
                    "GET", COUPANG_SEARCH_PATH, query, access_key, secret_key,
                    coupon_datetime_utc(self.now),
                )
                resp = self.http.get(
                    f"{host}{COUPANG_SEARCH_PATH}?{query}",
                    headers={"Authorization": auth, "Content-Type": "application/json;charset=UTF-8"},
                    timeout=self.timeout,
                )
                require_ok(resp, f"Coupang partners ({keyword})")
                payload = resp.json() or {}
                if str(payload.get("rCode", "0")) not in ("0", "200"):
                    raise RuntimeError(f"rCode={payload.get('rCode')} rMessage={payload.get('rMessage')}")
                items.extend(self.parse_products(payload))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{keyword}: {type(exc).__name__}: {exc}")
                self.logger.warning("[coupang] keyword=%r failed — %s", keyword, exc)
        if errors and not items:
            raise RuntimeError("; ".join(errors))
        return items

    def parse_products(self, payload: dict[str, Any]) -> list[DealItem]:
        data = payload.get("data") or {}
        product_data = data.get("productData") or []
        out: list[DealItem] = []
        for raw in product_data:
            if not isinstance(raw, dict):
                continue
            pid = raw.get("productId")
            name = str(raw.get("productName") or "").strip()
            price = to_float(raw.get("productPrice"))
            if pid is None or not name or price is None or price <= 0:
                continue
            rank = raw.get("rank")
            demand_signal = None
            if isinstance(rank, (int, float)) and rank >= 1:
                # 검색 상위 노출일수록 수요 신호가 높다고 본다: 1위 1.0 … 10위 0.1
                demand_signal = round(max(0.1, min(1.0, (11.0 - float(rank)) / 10.0)), 3)
            out.append(
                DealItem(
                    source="coupang",
                    source_item_id=str(pid),
                    title=name,
                    url=str(raw.get("productUrl") or ""),
                    price_krw=price,
                    # 파트너스 검색 API 는 통합 배송비를 주지 않는다. 무료배송 여부만 조건에 기록.
                    shipping_fee_krw=0.0,
                    list_price_krw=None,
                    currency="KRW",
                    category=classify_category(name),
                    seller="쿠팡",
                    seller_official=False,
                    seller_rating=None,
                    review_count=None,
                    demand_signal=demand_signal,
                    conditions={} if raw.get("isFreeShipping") else {"shipping_not_free": True},
                    observed_at=self.observed_at(),
                )
            )
        return out
