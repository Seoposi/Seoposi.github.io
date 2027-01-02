"""① 한국소비자원 참가격(생필품 가격 정보) 오픈API 어댑터.

- 공공데이터포털(data.go.kr) 「한국소비자원_생필품 가격 정보_GW」 — 무료, 공식 REST API(XML).
- 인증: `DATA_GO_KR_API_KEY` (일반 인증키). 미설정 시 경고 로그 + 빈 결과(안전 폴백).
- 흐름: (선택) 상품 목록 `getProductInfoSvc.do` → (선택) 판매점 목록 `getStoreInfoSvc.do`
  → 상품별 가격 `getProductPriceInfoSvc`(이 오퍼레이션만 `.do` 확장자가 없다).
  `KCA_GOOD_IDS`(쉼표 구분)가 비어 있으면 기본 고전환 생필품 6종(`DEFAULT_GOOD_IDS`)을 쓴다.
  가격 레코드에 상품명이 없으면 상품 목록에서 이름을 보충한다.
- 가격은 조사일(`goodInspectDay`, YYYYMMDD · 2주 간격 금요일) 단위로 공개된다.
  `KCA_INSPECT_DAY` 가 없으면 최근 금요일부터 거꾸로 최대 8주 짚어 자료가 있는 조사일을 고른다.
- `KCA_BACKFILL_SURVEYS`: 비우거나 `auto`(기본)면 365일 보관 창 안의 격주 과거 조사일 중 최신 조사일
  상품 집합이 `history.json` 에 아직 충분히(기본 50% 이상, `KCA_BACKFILL_COVERAGE_MIN`) 없는 날짜만 받아
  `history_observations` 에 담는다(관측일 = 각 조사일).
  숫자 N 이면 그 날짜가 이미 있어도 강제로 N회 받는다. `0` 이면 최신 조사일만 받는다. 파이프라인은
  `history_observations` 를 `data/history.json` 에 날짜별로 병합한다.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Callable

from ..config import KST
from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok
from .xml_utils import extract_records, first_value

_KCA_REFERENCE_URL = "https://www.price.go.kr"
_PRICE_OP = "getProductPriceInfoSvc"   # GW API 에서 유일하게 .do 가 없는 오퍼레이션
_PRICE_FIELDS = ("salePrice", "price", "goodPrice")

#: 고전환 생필품 6종 — 참가격 상품 ID(goodId)
#: 샴푸·세탁세제·화장지·치약·선크림·로션
DEFAULT_GOOD_IDS: tuple[str, ...] = (
    "1308", "1309", "1311", "1660",   # 샴푸
    "1276", "1274", "1286",           # 세탁세제
    "1563",                           # 화장지
    "1317",                           # 치약
    "1557",                           # 선크림
    "1297", "1298",                   # 로션
)
DEFAULT_MAX_GOODS = 20
DEFAULT_MAX_ITEMS = 200
_SURVEY_INTERVAL_DAYS = 14            # 참가격 조사 주기(2주 간격 금요일)


def _survey_observed_at(stamp: str) -> str:
    """YYYYMMDD 조사일 → 그날 정오(KST) ISO-8601. 이력 포인트 날짜(goodInspectDay)로 쓴다."""
    day = datetime.strptime(stamp, "%Y%m%d").date()
    return f"{day.isoformat()}T12:00:00+09:00"


class KcaPriceAdapter(BaseAdapter):
    name = "kca"
    DEFAULT_BASE_URL = "https://apis.data.go.kr/B551919/ProductPriceInfoService"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        #: 과거 조사일 백필 관측치(현재 스냅샷 제외). 파이프라인이 날짜별 이력 포인트로 기록한다.
        self.history_observations: list[DealItem] = []
        #: 이 소스로 이미 이력에 있는 {YYYY-MM-DD: {상품 이력 키}}. 파이프라인이 주면 auto 백필은
        #: 그 날짜에 최신 조사일 상품 집합이 충분히(기본 50%) 들어 있을 때만 건너뛴다.
        self.history_index: dict[str, set[str]] | None = None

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

    def _earlier_survey_days(
        self,
        base: str,
        key_param: str,
        key: str,
        gid: str,
        num_rows: int,
        latest_stamp: str,
        count: int | None = None,
        history_index: dict[str, set[str]] | None = None,
        universe: set[str] | None = None,
    ) -> list[tuple[str, list[dict[str, str]] | None]]:
        """최신 조사일에서 거꾸로 격주 과거 조사일을 찾는다 (보관 기간 안에서만).

        `count=None` 이면 보관 창의 모든 과거 조사일이 대상이고, `history_index`(날짜별 이력 키 집합)에
        최신 조사일 상품 집합(`universe`)이 이미 충분히 들어 있는 날짜는 조회 없이 `None`(건너뜀)으로 표시한다.
        숫자 `count` 를 주면 이미 있어도 그 횟수만큼 강제로 받는다.
        """
        window_days = self._env_int("KCA_BACKFILL_WINDOW_DAYS", 364, lo=14, hi=365)
        oldest = self.now.astimezone(KST).date() - timedelta(days=window_days)
        day = datetime.strptime(latest_stamp, "%Y%m%d").date() - timedelta(days=7)
        found: list[tuple[str, list[dict[str, str]] | None]] = []
        while (count is None or len(found) < count) and day >= oldest:
            stamp = day.strftime("%Y%m%d")
            iso = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
            if history_index:
                covered = history_index.get(iso)
                if covered is not None and self._coverage_enough(universe, covered):
                    found.append((stamp, None))                 # 이미 다 받아 둔 조사일 → 다시 받지 않는다
                    day -= timedelta(days=_SURVEY_INTERVAL_DAYS)
                    continue
            try:
                records = self._fetch_price_records(
                    base, self._price_params(key_param, key, gid, stamp, num_rows), f"KCA price info ({gid}, {stamp})"
                )
            except Exception:  # noqa: BLE001 — 과거일 일시 오류는 건너뛴다
                records = []
            if records:
                found.append((stamp, records))
                day -= timedelta(days=_SURVEY_INTERVAL_DAYS)   # 격주 조사 간격
            else:
                day -= timedelta(days=7)
        return found

    def _coverage_enough(self, universe: set[str] | None, covered: set[str]) -> bool:
        """그 조사일에 최신 조사일 상품 집합(우주)이 충분히(기본 50% 이상) 이미 이력에 있는가.

        점포가 그 조사일에 아예 조사되지 않은 상품이 있어(12-04는 일부 품목만 조사됨) 100%는 기대하지 않는다.
        """
        if not universe:
            return bool(covered)
        ratio = self._env_float("KCA_BACKFILL_COVERAGE_MIN", 0.5)
        need = max(1, int(math.ceil(len(universe) * ratio)))
        return len(universe & covered) >= need

    def _load_goods_names(
        self, base: str, key_param: str, key: str, wanted: set[str] | None = None
    ) -> dict[str, str]:
        """상품 목록(getProductInfoSvc.do) → {goodId: goodName} (응답 순서 유지).

        `wanted` 가 주어지면 그 ID 들을 다 찾거나 더 진행해도 새 ID 가 없을 때까지 페이지를 넘긴다.
        """
        names: dict[str, str] = {}
        page_size = self._env_int("KCA_GOODS_LIST_PAGE_SIZE", 1000, lo=1, hi=1000)
        max_pages = self._env_int("KCA_GOODS_LIST_MAX_PAGES", 10, lo=1, hi=50)
        for page in range(1, max_pages + 1):
            resp = self.http.get(
                f"{base}/getProductInfoSvc.do",
                params={key_param: key, "pageNo": page, "numOfRows": page_size, "returnType": "XML"},
                timeout=self.timeout,
            )
            require_ok(resp, "KCA product info")
            records = extract_records(resp.text, require_any_of=("goodId", "goodCd", "goodName", "goodNm"))
            if not records:
                break
            added = 0
            for rec in records:
                gid = first_value(rec, ("goodId", "goodCd", "goodCode"))
                if gid and gid not in names:
                    names[gid] = first_value(rec, ("goodName", "goodNm", "productName")) or ""
                    added += 1
            if wanted and wanted.issubset(names.keys()):
                break
            if added == 0:
                break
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

    @staticmethod
    def _interleave(records_by_good: list[list[dict[str, str]]], max_items: int) -> list[tuple[int, dict[str, str]]]:
        """상품별 레코드를 돌아가며 꺼내 상한까지 채운다 → 상한에 걸려도 모든 품목이 고루 들어간다."""
        out: list[tuple[int, dict[str, str]]] = []
        cursors = [0] * len(records_by_good)
        while len(out) < max_items:
            progressed = False
            for idx, queue in enumerate(records_by_good):
                if cursors[idx] < len(queue):
                    out.append((idx, queue[cursors[idx]]))
                    cursors[idx] += 1
                    progressed = True
                    if len(out) >= max_items:
                        break
            if not progressed:
                break
        return out

    @staticmethod
    def _record_store(rec: dict[str, str], store_names: dict[str, str]) -> tuple[str, str]:
        entp_id = first_value(rec, ("entpId", "storeId")) or ""
        store = (
            first_value(rec, ("storeName", "storeNm", "entpName", "store"))
            or store_names.get(entp_id, "")
            or entp_id
        )
        return entp_id, store

    def _record_key(self, gid: str, rec: dict[str, str], store_names: dict[str, str]) -> str:
        """조사일이 달라도 같은 상품·판매점을 가리키는 이력 키(item.id = `kca:gid:entpId`)."""
        entp_id, store = self._record_store(rec, store_names)
        return f"{self.name}:{gid}:{entp_id or store or 'unknown'}"

    def _build_day_items(
        self,
        good_ids: list[str],
        selection: list[tuple[int, dict[str, str]]],
        stamp: str,
        store_names: dict[str, str],
        name_lookup: Callable[[str, dict[str, str]], str],
    ) -> list[DealItem]:
        items: list[DealItem] = []
        observed_at = _survey_observed_at(stamp)
        for good_idx, rec in selection:
            gid = good_ids[good_idx]
            price = to_float(first_value(rec, _PRICE_FIELDS))
            if price is None or price <= 0:
                continue
            entp_id, store = self._record_store(rec, store_names)
            name = name_lookup(gid, rec)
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
                    observed_at=observed_at,
                )
            )
        return items

    # ---- 수집 --------------------------------------------------------------
    def _collect(self) -> list[DealItem]:
        key = self.env["DATA_GO_KR_API_KEY"].strip()
        base = (self.env.get("KCA_BASE_URL") or self.DEFAULT_BASE_URL).rstrip("/")
        key_param = self.env.get("KCA_SERVICE_KEY_PARAM") or "serviceKey"
        max_goods = self._env_int("KCA_MAX_GOODS", DEFAULT_MAX_GOODS, lo=1, hi=50)
        max_items = self._env_int("KCA_MAX_ITEMS", DEFAULT_MAX_ITEMS, lo=1, hi=200)
        num_rows = self._env_int("KCA_NUM_ROWS", 50, lo=1, hi=1000)
        backfill_raw = (self.env.get("KCA_BACKFILL_SURVEYS") or "").strip().lower()
        auto_backfill = backfill_raw in ("", "auto")
        backfill_count = 0 if auto_backfill else self._env_int("KCA_BACKFILL_SURVEYS", 0, lo=0, hi=24)

        raw_ids = (self.env.get("KCA_GOOD_IDS") or "").strip()
        good_ids = [g.strip() for g in raw_ids.split(",") if g.strip()] or list(DEFAULT_GOOD_IDS)
        good_ids = good_ids[:max_goods]
        if not good_ids:
            return []

        store_names = self._store_names(base, key_param, key)
        inspect_day, probe_records = self._resolve_inspect_day(base, key_param, key, good_ids[0], num_rows)

        name_state: dict[str, Any] = {"loaded": False, "names": {}}

        def name_lookup(gid: str, rec: dict[str, str]) -> str:
            name = first_value(rec, ("goodName", "goodNm", "productName"))
            if name:
                return name
            if not name_state["loaded"]:
                name_state["loaded"] = True
                try:
                    name_state["names"] = self._load_goods_names(base, key_param, key, wanted=set(good_ids))
                except Exception:  # noqa: BLE001 — 이름 보충 실패는 해당 레코드만 버린다
                    name_state["names"] = {}
            return name_state["names"].get(gid, "")

        self.history_observations = []

        def fetch_day_records(stamp: str, first_records: list[dict[str, str]]) -> list[list[dict[str, str]]]:
            records_by_good: list[list[dict[str, str]]] = []
            for idx, gid in enumerate(good_ids):
                if idx == 0:
                    records = first_records
                else:
                    records = self._fetch_price_records(
                        base,
                        self._price_params(key_param, key, gid, stamp, num_rows),
                        f"KCA price info ({gid}, {stamp})",
                    )
                records_by_good.append(records)
            return records_by_good

        # 1) 최신 조사일 레코드로 상한(max_items) 안의 상품·판매점 집합(우주)을 정한다
        latest_records = fetch_day_records(inspect_day, probe_records)
        latest_selection = self._interleave(latest_records, max_items)
        universe = {self._record_key(good_ids[gi], rec, store_names) for gi, rec in latest_selection}

        # 2) 과거 조사일 목록. auto 면 이미 이력에 우주까지 다 있는 날짜는 건너뛴다
        earlier: list[tuple[str, list[dict[str, str]] | None]] = []
        if auto_backfill:
            earlier = self._earlier_survey_days(
                base, key_param, key, good_ids[0], num_rows, inspect_day,
                count=None, history_index=self.history_index, universe=universe,
            )
        elif backfill_count > 0:
            earlier = self._earlier_survey_days(
                base, key_param, key, good_ids[0], num_rows, inspect_day, count=backfill_count
            )

        survey_days: list[tuple[str, list[list[dict[str, str]]]]] = [(inspect_day, latest_records)]
        for stamp, first_records in earlier:
            if first_records is None:
                continue                      # 이미 이력에 있는 조사일 → 건너뜀
            survey_days.append((stamp, fetch_day_records(stamp, first_records)))

        # 3) 최신 조사일은 그대로, 과거 조사일은 우주에 속한 레코드만 모아 같은 이력 키로 날짜별 포인트가 쌓이게 한다
        latest_items = self._build_day_items(good_ids, latest_selection, inspect_day, store_names, name_lookup)
        for stamp, records_by_good in survey_days[1:]:
            filtered = [
                [rec for rec in recs if self._record_key(gid, rec, store_names) in universe]
                for gid, recs in zip(good_ids, records_by_good)
            ]
            selection = self._interleave(filtered, max_items)
            self.history_observations.extend(
                self._build_day_items(good_ids, selection, stamp, store_names, name_lookup)
            )

        if len(survey_days) > 1 or self.history_observations:
            self.logger.info(
                "[kca] survey days=%s (latest=%s, collected days=%d, universe=%d, backfill observations=%d)",
                ",".join(stamp for stamp, _ in survey_days),
                inspect_day, len(survey_days), len(universe), len(self.history_observations),
            )
        return latest_items
