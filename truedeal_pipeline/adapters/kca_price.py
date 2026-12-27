"""① 한국소비자원 참가격(생필품 가격 정보) 오픈API 어댑터.

- 공공데이터포털(data.go.kr) 「한국소비자원_생필품 가격 정보_GW」 — 무료, 공식 REST API(XML).
- 인증: `DATA_GO_KR_API_KEY` (일반 인증키). 미설정 시 경고 로그 + 빈 결과(안전 폴백).
- 흐름: (선택) 상품 목록 `getProductInfoSvc.do` → (선택) 판매점 목록 `getStoreInfoSvc.do`
  → 상품별 가격 `getProductPriceInfoSvc`(이 오퍼레이션만 `.do` 확장자가 없다).
  `KCA_GOOD_IDS`(쉼표 구분)를 주면 상품 목록 호출을 건너뛴다(가격 레코드에 상품명이 없을 때만 한 번 보충 조회).
- 가격은 조사일(`goodInspectDay`, YYYYMMDD · 2주 간격 금요일) 단위로 공개된다.
  `KCA_INSPECT_DAY` 가 없으면 최근 금요일부터 거꾸로 최대 8주 짚어 자료가 있는 조사일을 고른다.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..config import KST
from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok
from .xml_utils import extract_records, first_value

_KCA_REFERENCE_URL = "https://www.price.go.kr"
_PRICE_OP = "getProductPriceInfoSvc"   # GW API 에서 유일하게 .do 가 없는 오퍼레이션
_PRICE_FIELDS = ("salePrice", "price", "goodPrice")


class KcaPriceAdapter(BaseAdapter):
    name = "kca"
    DEFAULT_BASE_URL = "https://apis.data.go.kr/B551919/ProductPriceInfoService"

    def required_env(self) -> tuple[str, ...]:
        return ("DATA_GO_KR_API_KEY",)

    # ---- 헬퍼 --------------------------------------------------------------
    def _price_params(self, key_param: str, key: str, gid: str, inspect_day: str, num_rows: int) -> dict[str, Any]:
        return {
            key_param: key,
            "pageNo": 1,
            "numOfRows": num_rows,
            "goodId": gid,
            "goodInspectDay": inspect_day,
            "returnType": "XML",
        }

    def _fetch_price_records(self, base: str, params: dict[str, Any], label: str) -> list[dict[str, str]]:
        resp = self.http.get(f"{base}/{_PRICE_OP}", params=params, timeout=self.timeout)
        require_ok(resp, label)
        return extract_records(resp.text, require_any_of=_PRICE_FIELDS)

    def _latest_friday(self) -> date:
        d = self.now.astimezone(KST).date()
        return d - timedelta(days=(d.weekday() - 4) % 7)   # 월=0 … 금=4, 금요일이면 그날

    def _resolve_inspect_day(
        self, base: str, key_param: str, key: str, gid: str, num_rows: int
    ) -> tuple[str, list[dict[str, str]]]:
        """자료가 실제로 있는 조사일(YYYYMMDD)과 그 조사일의 첫 상품 레코드를 찾는다."""
        override = (self.env.get("KCA_INSPECT_DAY") or "").strip()
        if override:
            return override, self._fetch_price_records(
                base, self._price_params(key_param, key, gid, override, num_rows), f"KCA price info ({gid}, {override})"
            )
        lookback = self._env_int("KCA_INSPECT_LOOKBACK_WEEKS", 8, lo=1, hi=26)
        day = self._latest_friday()
        last_error: Exception | None = None
        for _ in range(lookback):
            stamp = day.strftime("%Y%m%d")
            try:
                records = self._fetch_price_records(
                    base, self._price_params(key_param, key, gid, stamp, num_rows), f"KCA price info ({gid}, {stamp})"
                )
            except Exception as exc:  # noqa: BLE001 — 조사일 미공개·일시 오류는 뒤 주차로 넘긴다
                last_error = exc
                records = []
            if records:
                return stamp, records
            day -= timedelta(days=7)
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"KCA price info: no published survey day in the last {lookback} Fridays")

    def _load_goods_names(self, base: str, key_param: str, key: str) -> dict[str, str]:
        """상품 목록(getProductInfoSvc.do) → {goodId: goodName} (응답 순서 유지)."""
        resp = self.http.get(
            f"{base}/getProductInfoSvc.do",
            params={key_param: key, "pageNo": 1, "numOfRows": 100, "returnType": "XML"},
            timeout=self.timeout,
        )
        require_ok(resp, "KCA product info")
        names: dict[str, str] = {}
        for rec in extract_records(resp.text, require_any_of=("goodId", "goodCd", "goodName", "goodNm")):
            gid = first_value(rec, ("goodId", "goodCd", "goodCode"))
            if gid and gid not in names:
                names[gid] = first_value(rec, ("goodName", "goodNm", "productName")) or ""
        return names

    def _store_names(self, base: str, key_param: str, key: str) -> dict[str, str]:
        """entpId → 판매점명. 실패해도 가격 수집은 계속한다."""
        try:
            resp = self.http.get(
                f"{base}/getStoreInfoSvc.do",
                params={key_param: key, "pageNo": 1, "numOfRows": 1000, "returnType": "XML"},
                timeout=self.timeout,
            )
            if getattr(resp, "status_code", 0) != 200:
                return {}
            names: dict[str, str] = {}
            for rec in extract_records(resp.text, require_any_of=("entpId", "storeId", "entpName")):
                sid = first_value(rec, ("entpId", "storeId"))
                if sid:
                    names[sid] = first_value(rec, ("entpName", "storeName", "storeNm")) or ""
            return names
        except Exception:  # noqa: BLE001
            return {}

    # ---- 수집 --------------------------------------------------------------
    def _collect(self) -> list[DealItem]:
        key = self.env["DATA_GO_KR_API_KEY"].strip()
        base = (self.env.get("KCA_BASE_URL") or self.DEFAULT_BASE_URL).rstrip("/")
        key_param = self.env.get("KCA_SERVICE_KEY_PARAM") or "serviceKey"
        max_goods = self._env_int("KCA_MAX_GOODS", 5, lo=1, hi=50)
        max_items = self._env_int("KCA_MAX_ITEMS", 30, lo=1, hi=200)
        num_rows = self._env_int("KCA_NUM_ROWS", 50, lo=1, hi=1000)

        good_ids = [g.strip() for g in (self.env.get("KCA_GOOD_IDS") or "").split(",") if g.strip()]
        goods_names: dict[str, str] = {}
        goods_list_loaded = False

        if not good_ids:
            goods_names = self._load_goods_names(base, key_param, key)
            goods_list_loaded = True
            good_ids = list(goods_names)[:max_goods]

        if not good_ids:
            return []

        store_names = self._store_names(base, key_param, key)
        inspect_day, probe_records = self._resolve_inspect_day(base, key_param, key, good_ids[0], num_rows)

        items: list[DealItem] = []
        for gid in good_ids[:max_goods]:
            if gid == good_ids[0]:
                records = probe_records
            else:
                records = self._fetch_price_records(
                    base,
                    self._price_params(key_param, key, gid, inspect_day, num_rows),
                    f"KCA price info ({gid}, {inspect_day})",
                )
            for rec in records:
                price = to_float(first_value(rec, _PRICE_FIELDS))
                if price is None or price <= 0:
                    continue
                entp_id = first_value(rec, ("entpId", "storeId")) or ""
                store = (
                    first_value(rec, ("storeName", "storeNm", "entpName", "store"))
                    or store_names.get(entp_id, "")
                    or entp_id
                )
                name = first_value(rec, ("goodName", "goodNm", "productName")) or goods_names.get(gid, "")
                if not name and not goods_list_loaded:
                    # KCA_GOOD_IDS 로 건너뛴 상품명을 가격 레코드가 안 줄 때만 목록을 한 번 받아 보충한다
                    goods_list_loaded = True
                    try:
                        goods_names.update(self._load_goods_names(base, key_param, key))
                    except Exception:  # noqa: BLE001
                        pass
                    name = goods_names.get(gid, "")
                if not name:
                    continue  # 상품명이 비어 있으면 표준 스키마를 채울 수 없어 버린다
                sale_yn = (first_value(rec, ("goodDcYn", "saleYn", "saleFlag", "discountYn")) or "").upper()
                normal = to_float(first_value(rec, ("normalPrice", "originalPrice", "regularPrice")))
                list_price = normal if (sale_yn == "Y" and normal is not None and normal > price) else None
                items.append(
                    DealItem(
                        source="kca",
                        source_item_id=f"{gid}:{entp_id or store or 'unknown'}",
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
