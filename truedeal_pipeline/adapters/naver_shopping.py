"""② 네이버 쇼핑 검색 API 어댑터 (공식 OpenAPI — 무료, 일일 호출 한도).

- 인증: `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` 헤더(X-Naver-Client-Id / X-Naver-Client-Secret).
- 미설정 시 경고 로그 + 빈 결과(안전 폴백).
- 응답 items[]: title(<b> 태그 포함), link, lprice(최저가), hprice(정가), mallName, productId, category1~4.
"""

from __future__ import annotations

import hashlib
import html
import re
from typing import Any

from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok

_TAG_RE = re.compile(r"<[^>]+>")

_OFFICIAL_MARKERS = ("공식", "브랜드스토어", "플래그십", "official", "flagship")


def strip_tags(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text or "")).strip()


def is_official_seller(mall_name: str) -> bool:
    low = (mall_name or "").lower()
    return any(marker in low for marker in _OFFICIAL_MARKERS)


class NaverShoppingAdapter(BaseAdapter):
    name = "naver"
    ENDPOINT = "https://openapi.naver.com/v1/search/shop.json"

    def required_env(self) -> tuple[str, ...]:
        return ("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET")

    def _collect(self) -> list[DealItem]:
        headers = {
            "X-Naver-Client-Id": self.env["NAVER_CLIENT_ID"].strip(),
            "X-Naver-Client-Secret": self.env["NAVER_CLIENT_SECRET"].strip(),
        }
        endpoint = self.env.get("NAVER_SHOP_ENDPOINT") or self.ENDPOINT
        display = self._env_int("NAVER_DISPLAY", 20, lo=1, hi=100)
        sort = self.env.get("NAVER_SORT") or "sim"
        max_kw = self._env_int("NAVER_MAX_KEYWORDS", 4, lo=1, hi=20)

        items: list[DealItem] = []
        errors: list[str] = []
        for keyword in self.keywords[:max_kw]:
            try:
                resp = self.http.get(
                    endpoint,
                    params={"query": keyword, "display": display, "start": 1, "sort": sort},
                    headers=headers,
                    timeout=self.timeout,
                )
                require_ok(resp, f"Naver shopping ({keyword})")
                payload = resp.json() or {}
                items.extend(self.parse_items(payload, keyword=keyword))
            except Exception as exc:  # noqa: BLE001 — 키워드 하나 실패는 나머지를 막지 않는다
                errors.append(f"{keyword}: {type(exc).__name__}: {exc}")
                self.logger.warning("[naver] keyword=%r failed — %s", keyword, exc)
        if errors and not items:
            raise RuntimeError("; ".join(errors))
        return items

    def parse_items(self, payload: dict[str, Any], keyword: str = "") -> list[DealItem]:
        out: list[DealItem] = []
        for raw in payload.get("items") or []:
            if not isinstance(raw, dict):
                continue
            title = strip_tags(str(raw.get("title") or ""))
            price = to_float(raw.get("lprice"))
            if not title or price is None or price <= 0:
                continue
            hprice = to_float(raw.get("hprice"))
            list_price = hprice if (hprice is not None and hprice > price) else None
            mall = str(raw.get("mallName") or "")
            link = str(raw.get("link") or "")
            product_id = str(raw.get("productId") or "").strip()
            if not product_id:
                product_id = "naver-" + hashlib.sha1(link.encode("utf-8")).hexdigest()[:16]
            cat_text = " ".join(
                str(raw.get(k) or "") for k in ("category1", "category2", "category3", "category4")
            )
            out.append(
                DealItem(
                    source="naver",
                    source_item_id=product_id,
                    title=title,
                    url=link,
                    price_krw=price,
                    shipping_fee_krw=0.0,
                    list_price_krw=list_price,
                    currency="KRW",
                    category=classify_category(f"{title} {cat_text}"),
                    seller=mall,
                    seller_official=is_official_seller(mall),
                    seller_rating=None,
                    review_count=None,
                    demand_signal=None,
                    conditions={},
                    observed_at=self.observed_at(),
                )
            )
        return out
