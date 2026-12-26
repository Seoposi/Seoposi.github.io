"""① 한국소비자원 참가격(생필품 가격 정보) 오픈API 어댑터.

- 공공데이터포털(data.go.kr) 「한국소비자원_생필품 가격 정보」 — 무료, 공식 REST API(XML).
- 인증: `DATA_GO_KR_API_KEY` (일반 인증키). 미설정 시 경고 로그 + 빈 결과(안전 폴백).
- 흐름: (선택) 상품 목록 `getProductInfoSvc.do` → 상품별 가격 `getProductPriceInfoSvc.do`.
  `KCA_GOOD_IDS`(쉼표 구분)를 주면 상품 목록 호출을 건너뛴다.
"""

from __future__ import annotations

from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok
from .xml_utils import extract_records, first_value

_KCA_REFERENCE_URL = "https://www.price.go.kr"


class KcaPriceAdapter(BaseAdapter):
    name = "kca"
    DEFAULT_BASE_URL = "https://apis.data.go.kr/B551919/ProductPriceInfoService"

    def required_env(self) -> tuple[str, ...]:
        return ("DATA_GO_KR_API_KEY",)

    def _collect(self) -> list[DealItem]:
        key = self.env["DATA_GO_KR_API_KEY"].strip()
        base = (self.env.get("KCA_BASE_URL") or self.DEFAULT_BASE_URL).rstrip("/")
        key_param = self.env.get("KCA_SERVICE_KEY_PARAM") or "serviceKey"
        max_goods = self._env_int("KCA_MAX_GOODS", 5, lo=1, hi=50)
        max_items = self._env_int("KCA_MAX_ITEMS", 30, lo=1, hi=200)
        num_rows = self._env_int("KCA_NUM_ROWS", 50, lo=1, hi=1000)

        good_ids = [g.strip() for g in (self.env.get("KCA_GOOD_IDS") or "").split(",") if g.strip()]
        goods_names: dict[str, str] = {}

        if not good_ids:
            resp = self.http.get(
                f"{base}/getProductInfoSvc.do",
                params={key_param: key, "pageNo": 1, "numOfRows": 100, "returnType": "XML"},
                timeout=self.timeout,
            )
            require_ok(resp, "KCA product info")
            for rec in extract_records(resp.text, require_any_of=("goodId", "goodCd", "goodName", "goodNm")):
                gid = first_value(rec, ("goodId", "goodCd", "goodCode"))
                if not gid or gid in goods_names:
                    continue
                goods_names[gid] = first_value(rec, ("goodName", "goodNm", "productName")) or ""
                good_ids.append(gid)
                if len(good_ids) >= max_goods:
                    break

        items: list[DealItem] = []
        for gid in good_ids[:max_goods]:
            resp = self.http.get(
                f"{base}/getProductPriceInfoSvc.do",
                params={key_param: key, "pageNo": 1, "numOfRows": num_rows, "goodId": gid, "returnType": "XML"},
                timeout=self.timeout,
            )
            require_ok(resp, f"KCA price info ({gid})")
            for rec in extract_records(resp.text, require_any_of=("salePrice", "price", "goodPrice")):
                price = to_float(first_value(rec, ("salePrice", "price", "goodPrice")))
                if price is None or price <= 0:
                    continue
                store = first_value(rec, ("storeName", "storeNm", "store")) or ""
                name = first_value(rec, ("goodName", "goodNm", "productName")) or goods_names.get(gid, "")
                if not name:
                    continue  # 상품명이 비어 있으면 표준 스키마를 채울 수 없어 버린다
                sale_yn = (first_value(rec, ("saleYn", "saleFlag", "discountYn")) or "").upper()
                normal = to_float(first_value(rec, ("normalPrice", "originalPrice", "regularPrice")))
                list_price = normal if (sale_yn == "Y" and normal is not None and normal > price) else None
                items.append(
                    DealItem(
                        source="kca",
                        source_item_id=f"{gid}:{store or 'unknown'}",
                        title=name,
                        url=_KCA_REFERENCE_URL,
                        price_krw=price,
                        shipping_fee_krw=0.0,
                        list_price_krw=list_price,
                        currency="KRW",
                        category=classify_category(name),
                        seller=store,
                        seller_official=False,
                        seller_rating=None,
                        review_count=None,
                        demand_signal=None,
                        conditions={},
                        observed_at=self.observed_at(),
                    )
                )
                if len(items) >= max_items:
                    return items
        return items
