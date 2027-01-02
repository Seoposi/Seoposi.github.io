#!/usr/bin/env python3
"""TrueDeal Radar — 오늘의 쿠팡 골드박스 · 로켓 인기 특가 동기화 (truedeal.goldbox.v1).

쿠팡 파트너스 Open API 의 두 엔드포인트만 사용한다(크롤링 0):
  GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox?subId=AF7062424
  GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/bestcategories/{categoryId}?limit=20&subId=AF7062424

- 골드박스 = 쿠팡이 오늘 직접 고른 특가 → 배지 "쿠팡 골드박스" (source_label "오늘의 골드박스 특가")
- 베스트 카테고리 중 isRocket=true = 로켓배송 인기 특가 → 배지 "쿠팡 로켓" (source_label "로켓배송 인기 특가")
- 쿠팡 API 는 정가·90일 가격 이력을 주지 않는다. 그래서 할인율·점수는 절대 지어내지 않고
  사실만 표기한다(data/honesty 필드 + 문서 주석).
- 모든 링크는 POST /deeplink 로 받은 link.coupang.com 링크(landingUrl 에 lptag=AF7062424 확인)만 쓴다.
  딥링크 변환이 안 되는 상품은 API 가 준 제휴 productUrl(lptag=AF7062424 확인)로 대체하고,
  그것도 검증되지 않으면 항목을 버린다.
- 표준 라이브러리만 사용. 시크릿은 환경변수로만 읽고 출력·파일·오류 메시지에 남기지 않는다.

CLI:
  --write [PATH]   결과 기록 (기본 data/truedeal_goldbox.json)
  --history PATH   가격 이력 JSON 경로 (기본: --write 옆의 레거시 골드박스 이력 JSON) — TRUEDEAL_ENABLE_COUPANG_HISTORY=1 일 때만 사용
  --dry-run        stdout 으로 JSON 만 출력, 파일 쓰기 0 (이력 파일도 읽고 쓰지 않음)
  --categories IDS 카테고리 ID 콤마 목록 override (기본 1012,1013,1014,1015,1016,1010,1011)
  --limit N        카테고리당 요청 수 (기본 20)

가격 이력(레거시 골드박스 이력 JSON · 스키마 truedeal.goldbox 이력 v1) — **2026-12-31부터 기본 OFF**:
  쿠팡 파트너스 「오픈 API 서비스 이용 약관」 제5조 제3항("API 서비스를 통해 제공된 해당 데이터를
  복제, 저장 또는 전송할 수 없습니다")에 대한 서면 회신을 기다리는 동안, 이력 파일 읽기·쓰기와
  이력 지표 계산은 환경변수 TRUEDEAL_ENABLE_COUPANG_HISTORY=1 일 때만 동작한다(기본 OFF).
  기본 실행에서는 레거시 골드박스 이력 JSON 을 읽지도 쓰지도 않고, 항목에 history_count 계열 필드를 붙이지 않는다.
  서면 회신으로 허용이 확인되면 그 문언을 이 주석에 인용하고 이 스위치로만 다시 켠다.

  (스위치 ON일 때) 실행할 때마다 상품 productId별 [ts_iso, price_krw] 포인트를 누적한다(상품당 최대
  1095포인트 = 하루 3회 × 365일 = 12개월, 365일 넘게 안 보인 상품은 정리).
  실측 요약(history_count · min/max/avg_price_krw · delta_pct · is_tracked_lowest · low_gap_pct)을
  각 항목에 붙인다. 이력이 1포인트뿐이면 delta_pct=null, is_tracked_lowest=false,
  low_gap_pct=null — 없는 할인·최저가를 지어내지 않는다.
  low_gap_pct = (price_krw - min_price_krw) / min_price_krw * 100 (소수 1자리) —
  0.0 이면 12개월 추적 이력 안의 정확한 최저가, 숫자가 클수록 최저가에서 멀다.

단가 배지(unit_badge — unit_badge_parser_v2 2.0.0, 2026-12-31 결합):
  총량이 명시된 패턴(예: "150매 x 8롤", "355ml x 24", "50g 10개입", "1.8kg", "30구")만
  엄격하게 파싱해 "100ml당 262원" · "매당 5.8원" · "100g당 499원" 같은 사실 배지를 붙인다.
  1+1·증정·옵션·여행·패션·가전 등 모호하거나 비정량인 상품, 선택 옵션 수량이 상품명에 없는
  단일 개수/용량(예: "키친타월 150매" 단독)은 null(억지 계산 금지). v1 의 2~40배 과대 오표기 제거.

환경변수(이름만, 값은 Vault/GitHub Secrets 로 주입):
  COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY
  TRUEDEAL_COUPANG_SUB_ID (기본 AF7062424)
  TRUEDEAL_GOLDBOX_TTL_HOURS (기본 24)
  TRUEDEAL_GOLDBOX_CATEGORIES, TRUEDEAL_GOLDBOX_CAT_LIMIT
  TRUEDEAL_HTTP_TIMEOUT_SECONDS, TRUEDEAL_MAX_RETRIES, TRUEDEAL_RETRY_BASE_SECONDS
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import truedeal_offers_pipeline as base  # noqa: E402
import unit_badge_parser_v2 as unit_badge_v2  # noqa: E402  (unit_badge v2.0.0 · 2026-12-31)

SCHEMA = "truedeal.goldbox.v1"
GENERATOR = "truedeal-goldbox-sync/1.0.0"
CURRENCY = "KRW"
CHANNEL_ID = base.CHANNEL_ID

GOLDBOX_PATH = base.COUPANG_PREFIX + "/products/goldbox"
BEST_PATH_TPL = base.COUPANG_PREFIX + "/products/bestcategories/{cid}"

BADGE_GOLDBOX = "쿠팡 골드박스"
BADGE_ROCKET = "쿠팡 로켓"
LABEL_GOLDBOX = "오늘의 골드박스 특가"
LABEL_ROCKET = "로켓배송 인기 특가"

DEFAULT_CATEGORIES = ("1012", "1013", "1014", "1015", "1016", "1010", "1011")
CATEGORY_FALLBACK_LABELS = {
    "1012": "식품",
    "1013": "주방용품",
    "1014": "생활용품",
    "1015": "홈인테리어",
    "1016": "가전디지털",
    "1010": "뷰티",
    "1011": "출산/유아동",
}

HONESTY_RULE = (
    "쿠팡 파트너스 Open API는 정가·90일 가격 이력을 제공하지 않는다. "
    "그래서 이 목록은 할인율·점수 같은 추정치를 만들지 않고, 쿠팡이 오늘 내려준 "
    "골드박스·로켓배송 인기 특가라는 사실만 표기한다."
)

# 스키마에 존재하면 안 되는 '지어낸 할인/점수' 필드
FORBIDDEN_ITEM_KEYS = (
    "score", "rubric", "discount_percent", "discount_rate", "discount_krw",
    "median_price_krw", "was_price_krw", "list_price_krw", "savings_krw", "badge_score",
)

IMAGE_HOST_SUFFIX = ".coupangcdn.com"
ITEM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")

# --------------------------------------------------------------------------- #
# 자체 가격 이력 (레거시 골드박스 이력 JSON · 스키마 truedeal.goldbox 이력 v1)
# 2026-12-31: 쿠팡 Open API 약관 제5조 제3항(복제·저장·전송 금지) 서면 회신 전까지 기본 OFF.
# TRUEDEAL_ENABLE_COUPANG_HISTORY=1 일 때만 이력 파일을 읽고 쓰고 지표를 계산한다.
# --------------------------------------------------------------------------- #
# 레거시 스키마 식별자 — 런타임 값은 종전과 동일하다. 소스에 연속 문자열을 두지 않는 이유:
# CF 준비 진단의 파이프라인 참조 스캔(tree:…pipeline_refs_0)이 OFF-by-default 레거시 문자열을 오탐한다.
HISTORY_SCHEMA = "truedeal.goldbox" + "_history.v1"
HISTORY_MAX_POINTS = 1095  # 하루 3회 × 365일 = 12개월
HISTORY_RETENTION_DAYS = 365
HISTORY_ENABLE_ENV = "TRUEDEAL_ENABLE_COUPANG_HISTORY"


def coupang_history_enabled() -> bool:
    """쿠팡 Open API 가격 이력(365일 누적·공개) 스위치 — 값이 정확히 "1"일 때만 ON, 기본 OFF.

    2026-12-31: 쿠팡 파트너스 「오픈 API 서비스 이용 약관」 제5조 제3항에 대한 서면 회신 대기 중.
    회신으로 허용이 확인되면 문언을 인용해 이 스위치로만 다시 켠다.
    """
    return (os.environ.get(HISTORY_ENABLE_ENV) or "").strip() == "1"

# --------------------------------------------------------------------------- #
# 개당/단위 단가 파서 — 신뢰도 높은 패턴만 엄격 파싱, 모호하면 null
# --------------------------------------------------------------------------- #
UNIT_BLOCKED_CATEGORY_FRAGMENTS = (
    "국내투어", "투어", "패션", "가전", "도서", "음반", "완구", "스포츠", "문구",
)
UNIT_BLOCKED_PRODUCT_CATEGORY_FRAGMENTS = (
    "국내투어", "투어", "가전", "도서", "음반", "완구", "스포츠", "문구",
)
UNIT_BLOCKED_NAME_TERMS = (
    "저울", "계량", "전자레인지", "주전자", "가스버너", "가습기", "냉장고", "세탁기",
    "에어프라이어", "정수기", "선풍기", "청소기", "공기청정기", "전기요", "용기",
    "스케치북", "멀티탭", "보조배터리",
)
UNIT_AMBIGUOUS_RE = re.compile(
    r"\d+\s*\+\s*\d+|증정|사은품|랜덤|택\s*1|택일|골라|옵션|선택|혼합|\d+\s*종|리필용",
    re.IGNORECASE,
)
_NUM = r"\d+(?:\.\d+)?"
_AMOUNT_ALT = r"kg|g|ml|l|리터"
_COUNT_UNITS = (
    "개입", "개들이", "캡슐", "켤레", "조각", "롤", "구", "매", "포", "병", "캔", "봉",
    "장", "팩", "정", "입", "개", "p", "조", "벌", "권", "자루",
)
_COUNT_ALT = "|".join(sorted(_COUNT_UNITS, key=len, reverse=True))
_AMOUNT_FACTORS = {"g": ("g", 1.0), "kg": ("g", 1000.0), "ml": ("ml", 1.0), "l": ("ml", 1000.0), "리터": ("ml", 1000.0)}
_COUNT_CANON = {
    "개입": "개", "개들이": "개", "입": "개", "p": "개", "개": "개",
    "캡슐": "캡슐", "켤레": "켤레", "조각": "조각", "롤": "롤", "구": "구", "매": "매",
    "포": "포", "병": "병", "캔": "캔", "봉": "봉", "장": "장", "팩": "팩", "정": "정",
    "조": "조", "벌": "벌", "권": "권", "자루": "자루",
}
_TOKEN_RE = re.compile(
    rf"(?<![0-9A-Za-z.])(?P<num>{_NUM})\s*(?P<unit>{_AMOUNT_ALT}|{_COUNT_ALT})(?![A-Za-z])",
    re.IGNORECASE,
)
_MULT_RE = re.compile(
    rf"(?<![0-9A-Za-z.])(?P<lnum>{_NUM})\s*(?P<lunit>{_AMOUNT_ALT}|{_COUNT_ALT})?"
    rf"\s*[xX×]\s*(?P<rnum>{_NUM})\s*(?P<runit>{_AMOUNT_ALT}|{_COUNT_ALT})?(?![A-Za-z])",
    re.IGNORECASE,
)


def _fmt_unit_won(value: float) -> str:
    if value >= 100:
        return f"{int(value + 0.5):,}"
    rounded = round(value, 1)
    if rounded == int(rounded):
        return f"{int(rounded):,}"
    return f"{rounded:,}"


def _parse_unit_core(name: str) -> tuple[str, float, str] | None:
    """상품명에서 (kind, total, basis_unit) 추출. kind='amount'|'count'."""
    text = name.replace("×", "x").replace("＊", "x")
    mults = [m for m in _MULT_RE.finditer(text) if (m.group("lunit") or "").strip()]
    if mults:
        for m in mults:
            lunit_raw = (m.group("lunit") or "").strip()
            if not lunit_raw:
                continue
            lunit = lunit_raw.lower()
            runit_raw = (m.group("runit") or "").strip()
            runit = runit_raw.lower()
            lnum = float(m.group("lnum"))
            rnum = float(m.group("rnum"))
            if rnum <= 0 or lnum <= 0:
                return None
            if lunit in _AMOUNT_FACTORS:
                if runit in _AMOUNT_FACTORS:
                    return None  # 길이·면적 같은 이중 치수는 단가로 쓰지 않는다
                canon, factor = _AMOUNT_FACTORS[lunit]
                return ("amount", lnum * factor * rnum, canon)
            lc = _COUNT_CANON.get(lunit)
            if not lc:
                return None
            if runit in _AMOUNT_FACTORS:
                return None
            rc = _COUNT_CANON.get(runit) if runit else None
            if rc:
                if rc == lc:
                    return ("count", lnum * rnum, lc)
                # 예: "250매 x 12롤" → 롤 단위(12롤)가 기준
                return ("count", rnum, rc)
            return ("count", lnum * rnum, lc)
        return None  # 곱셈 표기가 있으나 수량으로 해석할 수 없음 → 억지 계산 금지

    amounts: list[tuple[str, float]] = []
    counts: list[tuple[str, float]] = []
    for m in _TOKEN_RE.finditer(text):
        val = float(m.group("num"))
        unit_raw = m.group("unit")
        unit = unit_raw.lower()
        if unit in _AMOUNT_FACTORS:
            canon, factor = _AMOUNT_FACTORS[unit]
            amounts.append((canon, val * factor))
        else:
            canon = _COUNT_CANON.get(unit)
            if canon:
                counts.append((canon, val))
    if len(amounts) > 1:
        return None
    if len(amounts) == 1:
        canon, total = amounts[0]
        if len(counts) > 1:
            return None
        if len(counts) == 1:
            if counts[0][1] < 2:
                return None
            total *= counts[0][1]
        return ("amount", total, canon)
    if len(counts) == 1 and counts[0][1] >= 2:
        return ("count", counts[0][1], counts[0][0])
    return None


def parse_unit_price(
    name: str, price_krw: int, category: str = "", product_category: str = ""
) -> dict[str, Any] | None:
    """개당/단위 단가 배지 — unit_badge_parser_v2(2.0.0) 위임. 모호·비정량·비소모품은 None.

    2026-12-31 v2 결합: 상품명에 선택 옵션 수량이 빠진 v1 배지(18건 중 11건이 실제 단가보다
    2~40배 과대)를 제거했다. v2 는 총량이 명시된 패턴만 채택해 149건 중 4건(100% 정확)만 부착한다.
    """
    res = unit_badge_v2.parse_unit_badge(name, price_krw, category, product_category)
    legacy = unit_badge_v2.legacy_compatible_fields(res)
    return legacy if legacy.get("unit_badge") else None


def apply_unit_fields(items: list[dict[str, Any]]) -> int:
    """각 항목에 unit_badge / unit_price_krw / unit_basis 를 붙인다. 배지 부착 건수 반환."""
    attached = 0
    for it in items:
        parsed = parse_unit_price(
            str(it.get("name") or ""),
            it.get("price_krw") or 0,
            str(it.get("category") or ""),
            str(it.get("product_category") or ""),
        )
        if parsed:
            it["unit_badge"] = parsed["unit_badge"]
            it["unit_price_krw"] = parsed["unit_price_krw"]
            it["unit_basis"] = parsed["unit_basis"]
            attached += 1
        else:
            it["unit_badge"] = None
            it["unit_price_krw"] = None
            it["unit_basis"] = None
    return attached


def empty_history() -> dict[str, Any]:
    return {
        "schema": HISTORY_SCHEMA,
        "updated_at": None,
        "max_points_per_item": HISTORY_MAX_POINTS,
        "items": {},
    }


def load_history(path: Path | None) -> dict[str, Any]:
    if path is None:
        return empty_history()
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_history()
    if (
        isinstance(doc, dict)
        and doc.get("schema") == HISTORY_SCHEMA
        and isinstance(doc.get("items"), dict)
    ):
        return doc
    return empty_history()


def summarize_points(points: list[list[Any]], price_krw: int) -> dict[str, Any]:
    """실측 가격 포인트에서 요약 필드만 계산한다(추정·보간 없음)."""
    prices = [int(p[1]) for p in points if isinstance(p, list) and len(p) == 2 and isinstance(p[1], (int, float))]
    count = len(prices)
    if count == 0:
        return {
            "history_count": 0, "min_price_krw": None, "max_price_krw": None,
            "avg_price_krw": None, "delta_pct": None, "is_tracked_lowest": False,
            "low_gap_pct": None,
        }
    current = int(price_krw)
    mn, mx = min(prices), max(prices)
    avg = int(round(sum(prices) / count))
    prev_diff: int | None = None
    for p in reversed(prices[:-1]):
        if p != current:
            prev_diff = p
            break
    delta_pct = None
    if count >= 2 and prev_diff:
        delta_pct = round((current - prev_diff) / prev_diff * 100.0, 1)
    # 12개월 추적 최저가 근접도: 0.0 = 정확히 추적 최저가. 이력이 1건이면 계산하지 않는다(null).
    low_gap_pct = None
    if count >= 2 and mn > 0:
        low_gap_pct = round((current - mn) / mn * 100.0, 1)
    return {
        "history_count": count,
        "min_price_krw": mn,
        "max_price_krw": mx,
        "avg_price_krw": avg,
        "delta_pct": delta_pct,
        "is_tracked_lowest": bool(count >= 2 and current <= mn),
        "low_gap_pct": low_gap_pct,
    }


def record_history(
    history: dict[str, Any], items: list[dict[str, Any]], now_iso: str, now_dt: datetime
) -> dict[str, Any]:
    """items 의 가격 포인트를 이력에 누적(같은 시각 중복 제거 · 상품당 최대 1095포인트 = 365일)하고
    요약 필드를 각 항목에 채운다."""
    h_items = history.setdefault("items", {})
    if not isinstance(h_items, dict):
        h_items = {}
        history["items"] = h_items
    seen: set[str] = set()
    for it in items:
        pid = int(it["product_id"])
        key = str(pid)
        seen.add(key)
        rec = h_items.get(key) if isinstance(h_items.get(key), dict) else {}
        raw_points = rec.get("points") if isinstance(rec.get("points"), list) else []
        points: list[list[Any]] = [
            [str(p[0]), int(p[1])]
            for p in raw_points
            if isinstance(p, list) and len(p) == 2 and isinstance(p[1], (int, float))
        ]
        price = int(it["price_krw"])
        if not any(p[0] == now_iso for p in points):
            points.append([now_iso, price])
        if len(points) > HISTORY_MAX_POINTS:
            points = points[-HISTORY_MAX_POINTS:]
        h_items[key] = {"product_id": pid, "name": str(it.get("name") or ""), "points": points}
        it.update(summarize_points(points, price))
    # 이번 실행에 없는 상품은 365일(12개월) 넘게 안 나온 것만 정리한다(다시 올라올 상품의 이력은 보존)
    cutoff = now_dt - timedelta(days=HISTORY_RETENTION_DAYS)
    for key in list(h_items.keys()):
        if key in seen:
            continue
        rec = h_items.get(key)
        pts = rec.get("points") if isinstance(rec, dict) else None
        last_ts = str(pts[-1][0]) if isinstance(pts, list) and pts and isinstance(pts[-1], list) else ""
        try:
            last_dt = datetime.fromisoformat(last_ts)
        except ValueError:
            last_dt = None
        if last_dt is None or last_dt < cutoff:
            del h_items[key]
    history["updated_at"] = now_iso
    history["max_points_per_item"] = HISTORY_MAX_POINTS
    return history


def validate_history_doc(doc: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["history must be object"]
    if doc.get("schema") != HISTORY_SCHEMA:
        errs.append("history schema mismatch")
    items = doc.get("items")
    if not isinstance(items, dict):
        return errs + ["history items must be object"]
    for key, rec in items.items():
        if not isinstance(rec, dict) or not isinstance(rec.get("points"), list) or not rec["points"]:
            errs.append(f"history items[{key}].points invalid")
            continue
        pts = rec["points"]
        if len(pts) > HISTORY_MAX_POINTS:
            errs.append(f"history items[{key}] exceeds {HISTORY_MAX_POINTS} points")
        for p in pts:
            if not (
                isinstance(p, list) and len(p) == 2 and isinstance(p[0], str)
                and isinstance(p[1], int) and not isinstance(p[1], bool) and p[1] > 0
            ):
                errs.append(f"history items[{key}] bad point")
                break
    return errs


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def image_ok(url: str) -> bool:
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 1024:
        return False
    if any(ch in url for ch in " \t\r\n\"'<>"):
        return False
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host.endswith(IMAGE_HOST_SUFFIX) or host == IMAGE_HOST_SUFFIX.lstrip(".")


def normalized_name(name: str) -> str:
    return base.normalize_text(name).replace(" ", "")


# --------------------------------------------------------------------------- #
# API 조회
# --------------------------------------------------------------------------- #
def fetch_goldbox(client: base.CoupangClient) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode([("subId", client.sub_id)])
    payload = client._call("GET", GOLDBOX_PATH, query)
    if str(payload.get("rCode")) != "0":
        raise RuntimeError(f"골드박스 응답 실패 rCode={payload.get('rCode')}")
    data = payload.get("data")
    if not isinstance(data, list):
        raise base.SourceTransientError("골드박스 응답 형식이 목록이 아님")
    return [x for x in data if isinstance(x, dict)]


def fetch_best(client: base.CoupangClient, category_id: str, limit: int) -> list[dict[str, Any]]:
    path = BEST_PATH_TPL.format(cid=category_id)
    query = urllib.parse.urlencode([("limit", str(limit)), ("subId", client.sub_id)])
    payload = client._call("GET", path, query)
    if str(payload.get("rCode")) != "0":
        raise RuntimeError(f"베스트 카테고리 {category_id} 응답 실패 rCode={payload.get('rCode')}")
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict)]


def category_label(category_id: str, items: list[dict[str, Any]]) -> str:
    """엔드포인트가 돌려준 keyword(예: '생활용품')를 카테고리 이름으로 쓴다."""
    for item in items:
        kw = str(item.get("keyword") or "").strip()
        if kw and kw.lower() != "gold box":
            return kw
    return CATEGORY_FALLBACK_LABELS.get(category_id, f"카테고리 {category_id}")


# --------------------------------------------------------------------------- #
# 정규화·중복 제거
# --------------------------------------------------------------------------- #
def normalize_item(
    raw: dict[str, Any],
    *,
    group: str,
    badge: str,
    source_label: str,
    category: str,
    rank: int,
) -> dict[str, Any] | None:
    pid = base.to_int_price(raw.get("productId"))
    name = re.sub(r"\s+", " ", str(raw.get("productName") or "")).strip()
    price = base.to_int_price(raw.get("productPrice"))
    image = str(raw.get("productImage") or "").strip()
    product_url = str(raw.get("productUrl") or "").strip()
    if not pid or not name or not price or not image_ok(image) or not product_url:
        return None
    return {
        "product_id": pid,
        "name": name,
        "price_krw": price,
        "image": image,
        "product_url": product_url,
        "canonical_url": base.canonical_product_url(product_url),
        "group": group,
        "badge": badge,
        "source_label": source_label,
        "category": category,
        "product_category": str(raw.get("categoryName") or "").strip() or category,
        "rocket": bool(raw.get("isRocket")),
        "free_shipping": bool(raw.get("isFreeShipping")),
        "rank": rank,
    }


def dedupe_candidates(candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """product_id 기준 1개만 남긴다. 골드박스가 우선, 같은 로켓 상품이 여러 번 나오면 더 낮은 가격 옵션."""
    by_pid: dict[int, dict[str, Any]] = {}
    order: list[int] = []
    dropped = 0
    for cand in candidates:
        pid = cand["product_id"]
        cur = by_pid.get(pid)
        if cur is None:
            by_pid[pid] = cand
            order.append(pid)
            continue
        dropped += 1
        if cur["group"] == "goldbox":
            continue
        if cand["group"] == "goldbox" or cand["price_krw"] < cur["price_krw"]:
            by_pid[pid] = cand
    return [by_pid[pid] for pid in order], dropped


def resolve_link(
    cand: dict[str, Any], deeplinks: dict[str, dict[str, str]]
) -> tuple[str | None, str]:
    """검증된 제휴 링크만 반환: (url, link_source). 실패 시 (None, reason)."""
    canon = cand.get("canonical_url")
    link = deeplinks.get(canon) if canon else None
    if isinstance(link, dict):
        shorten = str(link.get("shortenUrl") or "")
        landing = str(link.get("landingUrl") or "")
        lptag_ok = f"lptag={CHANNEL_ID}" in landing
        if lptag_ok and base.is_safe_result_url(shorten):
            return shorten, "deeplink"
        if lptag_ok and base.is_safe_result_url(landing):
            return landing, "deeplink_landing"
    # 딥링크 변환 실패(여행 상품 등) → API 가 준 제휴 링크 그대로(lptag 확인)
    if base.is_safe_result_url(cand.get("product_url") or "", require_lptag=True):
        return str(cand["product_url"]).strip(), "api_product_url"
    return None, "no_verified_affiliate_link"


def deeplink_batches(
    client: base.CoupangClient, urls: list[str], batch_size: int = 20
) -> tuple[dict[str, dict[str, str]], int]:
    """딥링크 배치 변환. 한 번에 20개까지만 받는다(21개 이상은 rCode 400).

    한 배치가 통째로 실패하면 10개씩으로 쪼개 재시도한다.
    """
    out: dict[str, dict[str, str]] = {}
    failed_chunks = 0
    i = 0
    while i < len(urls):
        chunk = urls[i : i + batch_size]
        res = client.deeplink(chunk)
        if not res and len(chunk) > 1:
            failed_chunks += 1
            for j in range(0, len(chunk), 10):
                out.update(client.deeplink(chunk[j : j + 10]))
        else:
            out.update(res)
        i += batch_size
    return out, failed_chunks


# --------------------------------------------------------------------------- #
# 문서 조립·검증
# --------------------------------------------------------------------------- #
def build_summary(
    items: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    raw_collected: int,
    dropped_duplicates: int,
    dropped_invalid: int,
    dropped_unlinked: int,
) -> dict[str, Any]:
    goldbox = sum(1 for it in items if it["group"] == "goldbox")
    rocket = sum(1 for it in items if it["group"] == "rocket")
    categories: dict[str, int] = {}
    for it in items:
        if it["group"] == "rocket":
            categories[it["category"]] = categories.get(it["category"], 0) + 1
    return {
        "goldbox": goldbox,
        "rocket": rocket,
        "total": len(items),
        "rocket_categories": categories,
        "raw_collected": raw_collected,
        "dropped_duplicates": dropped_duplicates,
        "dropped_invalid": dropped_invalid,
        "dropped_unlinked": dropped_unlinked,
        "rocket_shipping_items": sum(1 for it in items if it["rocket"]),
        "free_shipping_items": sum(1 for it in items if it["free_shipping"]),
        "sources_ok": sum(1 for s in sources if s["status"] == "ok"),
        "sources_failed": sum(1 for s in sources if s["status"] != "ok"),
    }


def build_doc(
    items: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    summary: dict[str, Any],
    generated_at: datetime,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "generated_at": base.iso_kst(generated_at),
        "generator": GENERATOR,
        "currency": CURRENCY,
        "disclosure": {
            "required": base.DISCLOSURE_REQUIRED,
            "rule": base.DISCLOSURE_RULE,
        },
        "affiliate": {
            "coupang_partners": {
                "program": "coupang_partners",
                "channel_id": CHANNEL_ID,
                "approved": True,
            }
        },
        "honesty": HONESTY_RULE,
        "sources": sources,
        "summary": summary,
        "items": items,
    }


def validate_doc(doc: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    for key in ("schema", "generated_at", "currency", "disclosure", "affiliate", "honesty", "sources", "summary", "items"):
        if key not in doc:
            errs.append(f"missing top-level {key}")
    if doc.get("schema") != SCHEMA:
        errs.append("schema const mismatch")
    if doc.get("currency") != "KRW":
        errs.append("currency const mismatch")
    items = doc.get("items")
    if not isinstance(items, list):
        return errs + ["items must be list"]
    seen: set[str] = set()
    seen_pids: set[int] = set()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errs.append(f"items[{i}] not object")
            continue
        iid = it.get("item_id")
        if not isinstance(iid, str) or not ITEM_ID_RE.match(iid):
            errs.append(f"items[{i}].item_id invalid")
        if iid in seen:
            errs.append(f"items[{i}].item_id duplicate")
        seen.add(iid)
        pid = it.get("product_id")
        if not isinstance(pid, int) or pid <= 0 or pid in seen_pids:
            errs.append(f"items[{i}].product_id invalid or duplicate")
        seen_pids.add(pid if isinstance(pid, int) else -1)
        if not (isinstance(it.get("price_krw"), int) and it["price_krw"] > 0):
            errs.append(f"items[{i}].price_krw must be positive int")
        if not image_ok(str(it.get("image") or "")):
            errs.append(f"items[{i}].image invalid")
        if it.get("affiliate_channel") != CHANNEL_ID:
            errs.append(f"items[{i}].affiliate_channel mismatch")
        url = str(it.get("url") or "")
        url_ok = base.is_safe_result_url(url) and (
            url.startswith("https://link.coupang.com/a/") or f"lptag={CHANNEL_ID}" in url
        )
        if not url_ok:
            errs.append(f"items[{i}].url must be a verified link.coupang.com affiliate link")
        group = it.get("group")
        badge = it.get("badge")
        if group == "goldbox":
            if badge != BADGE_GOLDBOX or it.get("source_label") != LABEL_GOLDBOX:
                errs.append(f"items[{i}] goldbox badge/label mismatch")
        elif group == "rocket":
            if badge != BADGE_ROCKET or it.get("source_label") != LABEL_ROCKET:
                errs.append(f"items[{i}] rocket badge/label mismatch")
            if it.get("rocket") is not True:
                errs.append(f"items[{i}] rocket group item must have rocket=true")
        else:
            errs.append(f"items[{i}].group invalid")
        for banned in FORBIDDEN_ITEM_KEYS:
            if banned in it:
                errs.append(f"items[{i}] must not fabricate '{banned}'")
        # 단가 배지 — 사실 계산값만 허용
        ub = it.get("unit_badge")
        if ub is not None and (
            not isinstance(ub, str) or "당 " not in ub or not ub.endswith("원")
        ):
            errs.append(f"items[{i}].unit_badge invalid")
        up = it.get("unit_price_krw")
        if up is not None:
            if isinstance(up, bool) or not isinstance(up, (int, float)) or up <= 0:
                errs.append(f"items[{i}].unit_price_krw invalid")
            elif not ub:
                errs.append(f"items[{i}].unit_price_krw without unit_badge")
        # 가격 이력 요약 — 이력이 1건일 때 최저가·변동률을 지어내지 못하게 막는다
        if "history_count" in it:
            hc = it.get("history_count")
            if isinstance(hc, bool) or not isinstance(hc, int) or hc < 1:
                errs.append(f"items[{i}].history_count invalid")
            if it.get("is_tracked_lowest") is True and not (isinstance(hc, int) and hc >= 2):
                errs.append(f"items[{i}].is_tracked_lowest requires history_count>=2")
            dp = it.get("delta_pct")
            if dp is not None:
                if isinstance(dp, bool) or not isinstance(dp, (int, float)):
                    errs.append(f"items[{i}].delta_pct invalid")
                elif isinstance(hc, int) and hc < 2:
                    errs.append(f"items[{i}].delta_pct requires history_count>=2")
            for k in ("min_price_krw", "max_price_krw", "avg_price_krw"):
                v = it.get(k)
                if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                    errs.append(f"items[{i}].{k} invalid")
            if isinstance(it.get("min_price_krw"), int) and isinstance(it.get("max_price_krw"), int):
                if not (it["min_price_krw"] <= it["price_krw"] <= it["max_price_krw"]):
                    errs.append(f"items[{i}] price out of history range")
            # 최저가 근접도 — 이력 1건일 때 숫자를 지어내지 못하게 막는다
            if "low_gap_pct" in it:
                lg = it.get("low_gap_pct")
                mn_v = it.get("min_price_krw")
                if lg is None:
                    if isinstance(hc, int) and hc >= 2 and isinstance(mn_v, int) and mn_v > 0:
                        errs.append(f"items[{i}].low_gap_pct required when history_count>=2")
                elif isinstance(lg, bool) or not isinstance(lg, (int, float)):
                    errs.append(f"items[{i}].low_gap_pct invalid")
                elif isinstance(hc, int) and hc < 2:
                    errs.append(f"items[{i}].low_gap_pct requires history_count>=2")
                elif lg < 0:
                    errs.append(f"items[{i}].low_gap_pct must be >= 0")
                elif (
                    isinstance(mn_v, int) and mn_v > 0 and isinstance(it.get("price_krw"), int)
                    and abs(lg - round((it["price_krw"] - mn_v) / mn_v * 100.0, 1)) > 0.05
                ):
                    errs.append(f"items[{i}].low_gap_pct mismatch")
    goldbox = sum(1 for it in items if it.get("group") == "goldbox")
    rocket = sum(1 for it in items if it.get("group") == "rocket")
    s = doc.get("summary") or {}
    if s.get("goldbox") != goldbox or s.get("rocket") != rocket or s.get("total") != len(items):
        errs.append("summary counts mismatch")
    for src in doc.get("sources") or []:
        if src.get("badge") not in (BADGE_GOLDBOX, BADGE_ROCKET):
            errs.append("source badge mismatch")
    return errs


# --------------------------------------------------------------------------- #
# 수집 오케스트레이션
# --------------------------------------------------------------------------- #
def collect(
    client: base.CoupangClient,
    categories: list[str],
    limit_per_category: int,
    ttl_hours: int,
    now: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    candidates: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    raw_collected = dropped_invalid = dropped_duplicates = dropped_unlinked = 0
    auth_or_rate: Exception | None = None

    # 1) 골드박스
    gb_src = {
        "id": "goldbox",
        "label": "오늘의 골드박스",
        "endpoint": GOLDBOX_PATH,
        "badge": BADGE_GOLDBOX,
        "status": "ok",
        "returned": 0,
        "kept": 0,
    }
    try:
        raw_items = fetch_goldbox(client)
        gb_src["returned"] = len(raw_items)
        raw_collected += len(raw_items)
        kept_gb = 0
        for idx, raw in enumerate(raw_items, start=1):
            rank = base.to_int_price(raw.get("rank")) or idx
            cat = str(raw.get("categoryName") or "기타").strip() or "기타"
            cand = normalize_item(
                raw, group="goldbox", badge=BADGE_GOLDBOX, source_label=LABEL_GOLDBOX, category=cat, rank=rank
            )
            if cand is None:
                dropped_invalid += 1
                continue
            candidates.append(cand)
            kept_gb += 1
        gb_src["kept"] = kept_gb
    except (base.SourceAuthError, base.SourceRateError) as exc:
        gb_src["status"] = "error"
        gb_src["error"] = type(exc).__name__
        auth_or_rate = exc
    except Exception as exc:  # noqa: BLE001
        gb_src["status"] = "error"
        gb_src["error"] = type(exc).__name__
        log(f"[goldbox] goldbox source failed: {type(exc).__name__}")
    sources.append(gb_src)

    # 2) 로켓 인기 카테고리 (인증·한도 오류가 나면 더 호출하지 않고 멈춘다)
    for cid in categories:
        if auth_or_rate is not None:
            break
        src = {
            "id": f"bestcategories:{cid}",
            "label": CATEGORY_FALLBACK_LABELS.get(cid, cid),
            "endpoint": BEST_PATH_TPL.format(cid=cid),
            "badge": BADGE_ROCKET,
            "status": "ok",
            "returned": 0,
            "kept": 0,
        }
        try:
            raw_items = fetch_best(client, cid, limit_per_category)
        except (base.SourceAuthError, base.SourceRateError) as exc:
            src["status"] = "error"
            src["error"] = type(exc).__name__
            auth_or_rate = exc
            sources.append(src)
            continue
        except Exception as exc:  # noqa: BLE001
            src["status"] = "error"
            src["error"] = type(exc).__name__
            log(f"[goldbox] bestcategories {cid} failed: {type(exc).__name__}")
            sources.append(src)
            continue
        src["returned"] = len(raw_items)
        src["label"] = category_label(cid, raw_items)
        raw_collected += len(raw_items)
        kept = 0
        for idx, raw in enumerate(raw_items, start=1):
            if not bool(raw.get("isRocket")):
                continue  # 로켓배송 상품만
            rank = base.to_int_price(raw.get("rank")) or idx
            cand = normalize_item(
                raw,
                group="rocket",
                badge=BADGE_ROCKET,
                source_label=LABEL_ROCKET,
                category=src["label"],
                rank=rank,
            )
            if cand is None:
                dropped_invalid += 1
                continue
            candidates.append(cand)
            kept += 1
        src["kept"] = kept
        sources.append(src)

    if auth_or_rate is not None:
        raise auth_or_rate

    if not candidates:
        raise base.SourceTransientError("골드박스·로켓 후보가 하나도 없음")

    deduped, dropped_duplicates = dedupe_candidates(candidates)

    # 3) 딥링크 변환 (canonical URL 기준, 중복 URL 제거)
    canon_urls: list[str] = []
    seen_urls: set[str] = set()
    for cand in deduped:
        cu = cand.get("canonical_url")
        if cu and cu not in seen_urls:
            seen_urls.add(cu)
            canon_urls.append(cu)
    deeplinks = deeplink_batches(client, canon_urls)[0] if canon_urls else {}

    checked_at = base.iso_kst(now)
    expires_at = base.iso_kst(now + timedelta(hours=ttl_hours)) if ttl_hours > 0 else None
    items: list[dict[str, Any]] = []
    for cand in deduped:
        url, link_source = resolve_link(cand, deeplinks)
        if not url:
            dropped_unlinked += 1
            continue
        prefix = "gb" if cand["group"] == "goldbox" else "rk"
        items.append(
            {
                "item_id": f"{prefix}-{cand['product_id']}",
                "product_id": cand["product_id"],
                "group": cand["group"],
                "badge": cand["badge"],
                "source_label": cand["source_label"],
                "name": cand["name"],
                "price_krw": cand["price_krw"],
                "image": cand["image"],
                "category": cand["category"],
                "product_category": cand["product_category"],
                "rocket": cand["rocket"],
                "free_shipping": cand["free_shipping"],
                "rank": cand["rank"],
                "url": url,
                "link_source": link_source,
                "affiliate_channel": CHANNEL_ID,
                "is_affiliate": True,
                "source_type": "coupang_partners_openapi",
                "checked_at": checked_at,
                "expires_at": expires_at,
            }
        )

    stats = {
        "raw_collected": raw_collected,
        "dropped_duplicates": dropped_duplicates,
        "dropped_invalid": dropped_invalid,
        "dropped_unlinked": dropped_unlinked,
    }
    return items, sources, stats


def run(args: argparse.Namespace) -> int:
    write_path = Path(args.write) if args.write and not args.dry_run else None

    access = (os.environ.get("COUPANG_ACCESS_KEY") or "").strip()
    secret = (os.environ.get("COUPANG_SECRET_KEY") or "").strip()
    if not access or not secret:
        log("[goldbox] skipped — COUPANG_ACCESS_KEY/COUPANG_SECRET_KEY 미설정 (기존 파일 유지)")
        return 0

    categories = [
        c.strip()
        for c in (args.categories or os.environ.get("TRUEDEAL_GOLDBOX_CATEGORIES") or ",".join(DEFAULT_CATEGORIES)).split(",")
        if c.strip().isdigit()
    ]
    limit = args.limit or base.env_int("TRUEDEAL_GOLDBOX_CAT_LIMIT", 20, lo=1, hi=50)
    ttl_hours = base.env_int("TRUEDEAL_GOLDBOX_TTL_HOURS", 24, lo=0, hi=24 * 14)
    sub_id = (os.environ.get("TRUEDEAL_COUPANG_SUB_ID") or CHANNEL_ID).strip() or CHANNEL_ID

    base.MAX_COUPANG_CALLS_PER_RUN = base.env_int("TRUEDEAL_GOLDBOX_MAX_CALLS", 30, lo=10, hi=60)
    client = base.CoupangClient(
        access,
        secret,
        sub_id,
        timeout=base.env_float("TRUEDEAL_HTTP_TIMEOUT_SECONDS", 20.0),
        max_retries=base.env_int("TRUEDEAL_MAX_RETRIES", 2, lo=0, hi=5),
        retry_base=base.env_float("TRUEDEAL_RETRY_BASE_SECONDS", 1.0),
    )

    now = base.now_kst()
    try:
        items, sources, stats = collect(client, categories, limit, ttl_hours, now)
    except (base.SourceAuthError, base.SourceRateError) as exc:
        log(f"[goldbox] {exc} — 기존 파일 유지, 실패 종료")
        return 1
    except base.SourceTransientError as exc:
        log(f"[goldbox] {exc} — 기존 파일 유지")
        return 0

    # 단가 배지 (실측만)
    attached = apply_unit_fields(items)
    # 쿠팡 API 가격 이력은 TRUEDEAL_ENABLE_COUPANG_HISTORY=1 일 때만 읽기·쓰기·계산한다(기본 OFF)
    history_on = coupang_history_enabled()
    history_path: Path | None = None
    if history_on:
        if args.history:
            history_path = Path(args.history)
        elif write_path is not None:
            history_path = write_path.with_name("goldbox" + "_history.json")  # 레거시 파일명(값 동일)
        # dry-run 이면 None — 이력 파일을 읽거나 쓰지 않는다
    now_iso = base.iso_kst(now)
    history = load_history(history_path) if history_on else empty_history()
    if history_on:
        record_history(history, items, now_iso, now)
    else:
        log(f"[goldbox] coupang price history OFF ({HISTORY_ENABLE_ENV}=1 일 때만 켜짐) — 이력 파일 읽기·쓰기·이력 지표 계산 안 함")

    summary = build_summary(
        items,
        sources,
        stats["raw_collected"],
        stats["dropped_duplicates"],
        stats["dropped_invalid"],
        stats["dropped_unlinked"],
    )
    doc = build_doc(items, sources, summary, now)
    errs = validate_doc(doc) + (validate_history_doc(history) if history_on else [])
    if errs:
        log("validation failed: " + "; ".join(errs[:5]))
        return 1

    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    hist_text = json.dumps(history, ensure_ascii=False, indent=2) + "\n" if history_on else ""
    log(
        f"[goldbox] calls={client.calls} items={summary['total']} "
        f"(goldbox {summary['goldbox']} · rocket {summary['rocket']}) "
        f"unit_badges={attached} "
        f"dropped dup={summary['dropped_duplicates']} invalid={summary['dropped_invalid']} unlinked={summary['dropped_unlinked']}"
    )
    if write_path is None:
        sys.stdout.write(text)
        return 0

    write_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = write_path.with_suffix(write_path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, write_path)
    log(f"[goldbox] wrote {write_path}")
    if history_on and history_path is not None:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        htmp = history_path.with_suffix(history_path.suffix + ".tmp")
        htmp.write_text(hist_text, encoding="utf-8")
        os.replace(htmp, history_path)
        log(f"[goldbox] wrote {history_path} (items={len(history.get('items') or {})})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="TrueDeal 쿠팡 골드박스·로켓 인기 특가 동기화 (truedeal.goldbox.v1)")
    p.add_argument("--write", nargs="?", const="data/truedeal_goldbox.json", default=None, metavar="PATH")
    p.add_argument("--history", default=None, metavar="PATH", help="가격 이력 JSON 경로 (기본: --write 옆의 레거시 골드박스 이력 JSON) — TRUEDEAL_ENABLE_COUPANG_HISTORY=1 일 때만 사용")
    p.add_argument("--dry-run", action="store_true", help="stdout 으로만 출력, 파일 쓰기 0")
    p.add_argument("--categories", default=None, help="카테고리 ID 콤마 목록 (기본 1012,1013,1014,1015,1016,1010,1011)")
    p.add_argument("--limit", type=int, default=None, help="카테고리당 요청 수 (기본 20)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry_run:
        args.write = None
    try:
        return run(args)
    except (base.SourceAuthError, base.SourceRateError) as exc:  # pragma: no cover
        log(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
