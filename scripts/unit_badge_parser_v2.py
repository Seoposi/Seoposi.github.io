#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrueDeal unit_badge parser v2.1.0 — 생필품 개당·용량당 단가 파서 (표준 라이브러리 전용).

v2.1 변경점
-----------
- `NON_LIQUID_CONTAINER_GUARD` 추가: 휴지통·쓰레기통·리필봉투·종량제·보관함·수납함·밀폐용기·물병·
  텀블러·보온병·냄비·프라이팬·밥솥·포트·가습기·제습기·청소기·캐리어·가방·배낭·텐트·아이스박스 등
  용기·가전·잡화의 규격 부피(L/리터/ml) 또는 중량(g/kg)이 액체 세제·음료 단가로 오인될 때
  `unit_badge=None` + `null_reason="non_liquid_container_volume"` 으로 차단한다.
  진짜 액체(세탁세제·주방세제·생수·우유·샴푸·섬유유연제 등)는 용어가 겹치지 않아 회귀 0.
  근거: 라이브 2113b37 `rk-8703221845`("매직캔 휴지통 27리터 … 리필 봉투")에 v2 가
  `SINGLE_AMOUNT_LARGE|27리터` → `100ml당 55.6원` 오표기를 붙인 실측 적발 건.
- 그 외 v2.0.0 동작·출력 스키마·패턴 코드는 변경 없음.

설계 원칙
---------
1. **오표기 0% 우선**: 상품명(name)만으로 "총 수량"이 명확히 확정되는 경우에만 `confidence="high"`
   배지를 붙인다. 조금이라도 다의적이면 `unit_badge=None` + `null_reason` 코드를 돌려준다.
2. 쿠팡 파트너스 Open API 의 `productName` 은 **선택 옵션의 수량(예: 8롤·40개·2묶음)을 포함하지
   않는다**. 그래서 이름에 홀로 적힌 수량(`150매`, `100p`, `100g`, `1.8kg` 등)은 "1롤/1포/1개당
   규격"일 뿐 총량이 아닐 수 있다. v2 는 이런 단일 토큰을 보수적으로 다룬다:
     - `150매`, `100p`, `210p` 처럼 개수 토큰 하나만 있으면 → `SINGLE_COUNT_PER_UNIT_ONLY` (null)
       단, `20개입`, `10p 세트` 처럼 개입/세트로 총량이 명시되면 허용.
     - `50g`, `100g` 처럼 500 미만 용량 토큰 하나만 있으면 → `SMALL_AMOUNT_PER_UNIT_ONLY` (null)
       단, 로켓프레시 신선식품(계란·정육·과일·채소 등 중량 판매)은 총량으로 허용.
     - 500 이상 용량 토큰 하나(`1.8kg`, `6kg`, `500ml` 등)는 총량으로 허용.
3. **총량이 명시된 패턴**은 모두 지원한다:
     - 곱셈: `2L x 6병`, `500ml*20`, `210g x 12개`, `30롤 x 2팩`, `150매 x 8롤`, `3 x 500ml`
     - 인접 수량: `70매 10팩`, `50g 10개입`, `210g 12개`
     - 동일 단위 합: `1.8L+1.8L`, `500ml+500ml`, `70매+70매`
     - 명시적 총개수: `20개입 세트`, `10p 세트`
4. **오표기 방지 가드(모두 null + reason)**: 범위(`~`), 선택 옵션(`택1`·`옵션`·`선택`·`랜덤`),
   사은품/증정, `2+1` 류 프로모션, `N종` 혼합, `1박스`/`1세트`/`기획`/`모음` 단독, 본품+리필 등
   구성품 혼합(용량 미기재), 서로 다른 단위 합/곱(`500ml+100g`, `500ml x 100g`), 길이 치수
   (`25cm x 35cm`), 비소모품(가전·패션·도서·완구·문구·투어, 저울·용기·전자제품 등),
   비현실적 극단 단가(키워드별 상한·전역 상한/하한).

출력 필드 (parse_unit_badge 반환 dict)
-------------------------------------
- unit_badge          : 표시 문자열(예: "100ml당 250원", "매당 5.8원") 또는 None
- unit_type           : "per_100g" | "per_100ml" | "per_count" | None
- unit_price_krw      : 단가(원). 100 이상은 정수 반올림, 100 미만은 소수 1자리. None 가능
- total_count         : 총 묶음·개수(멀티플라이어). 예: "2L x 6병"→6, "20개입"→20, "1.8kg"→1
- unit_qty            : 단가 계산의 분모가 된 **총 기준량**(unit_base 기준).
                        예: "2L x 6병"→12000(ml), "150매 x 8롤"→1200(매), "20개입"→20(개)
- unit_base           : "g" | "ml" | 개·매·롤·포·캡슐·정·티백·스틱·T·알·병·캔·봉·장·팩·구·켤레·조각
- confidence          : "high" | None  (배지가 붙으면 항상 "high")
- null_reason         : 아래 NULL_REASONS 중 하나, 배지가 붙으면 None
- matched_pattern     : "패턴코드|매칭 원문" (예: "AMOUNT_X_COUNT|210g x 12개"), null 이면 None

기존 v1(`truedeal_goldbox_sync.parse_unit_price`)과의 호환
----------------------------------------------------------
- `legacy_compatible_fields(result)` → v1 과 동일한 3필드 dict(`unit_badge`, `unit_price_krw`, `unit_basis`)
- `apply_unit_fields(items)` → items 에 위 3필드를 in-place 로 채우고 부착 건수 반환 (v1 과 동일 시그니처)

CLI
---
  python3 unit_badge_parser_v2.py --input truedeal_goldbox.json [--limit N]
  python3 unit_badge_parser_v2.py --selfcheck
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

PARSER_VERSION = "2.1.0"

# --------------------------------------------------------------------------- #
# 오표기 방지 설정
# --------------------------------------------------------------------------- #
BLOCKED_CATEGORY_FRAGMENTS = (
    "국내투어", "투어", "패션", "가전", "도서", "음반", "완구", "스포츠", "문구",
)
BLOCKED_PRODUCT_CATEGORY_FRAGMENTS = (
    "국내투어", "투어", "가전", "도서", "음반", "완구", "스포츠", "문구",
)
BLOCKED_NAME_TERMS = (
    # v1 계승
    "저울", "계량", "전자레인지", "주전자", "가스버너", "가습기", "냉장고", "세탁기",
    "에어프라이어", "정수기", "선풍기", "청소기", "공기청정기", "전기요", "용기",
    "스케치북", "멀티탭", "보조배터리",
    # v2 보강 — 비소모품·전자·생활장비
    "충전기", "케이블", "마우스", "이어폰", "에어팟", "헤드폰", "스피커", "삼각대",
    "셀카봉", "고데기", "프라이팬", "안마의자", "냄비", "가방", "운동화", "데님",
    "원피스", "패딩", "티셔츠", "노트북", "태블릿", "키보드", "모니터",
    "카메라", "우산", "스티커", "장난감", "인형",
)

# --------------------------------------------------------------------------- #
# v2.1 — 비소모품·용기 용량 가드 (NON_LIQUID_CONTAINER_GUARD)
#   용기/가전/잡화의 규격 부피(L·리터·ml)·중량(g·kg)이 액체·식품 단가의 총량으로
#   오인되는 것을 막는다. 적용 대상은 금액 기반(per_100ml / per_100g) 배지 결과만이며
#   개수 기반(per_count) 배지는 건드리지 않는다.
#   · 카테고리 차단(BLOCKED_CATEGORY)은 기존대로 먼저 반환한다.
#   · 가드 판정은 `BLOCKED_NAME_TERMS` 보다 먼저 하되, 단독 '용기'(종이용기 등)는 가드 목록에서
#     제외해 기존 `BLOCKED_TERM` 동작(기존 테스트)을 그대로 보존한다. '밀폐용기' 는 별도 가드.
#   · 진짜 액체·식품(세탁세제·주방세제·생수·우유·샴푸·섬유유연제·음료 등)의 상품명에는
#     아래 용어가 등장하지 않으므로 정상 배지가 차단되지 않는다.
# --------------------------------------------------------------------------- #
NON_LIQUID_CONTAINER_GUARD = (
    # 쓰레기·배변·종량제 봉투/통
    "휴지통", "쓰레기통", "쓰레기봉투", "쓰레기 봉투", "리필봉투", "리필 봉투",
    "기저귀봉투", "기저귀 봉투", "배변봉투", "배변 봉투", "위생봉투", "종량제", "봉투",
    # 보관·수납
    "보관함", "보관박스", "수납함", "수납박스", "정리함", "정리박스", "서랍장",
    "수납장", "옷장", "신발장", "선반", "행거",
    # 밀폐·주방 용기
    "밀폐용기", "물병", "물통", "텀블러", "보온병", "보냉병", "아이스박스", "쿨러박스",
    "워터저그", "양동이", "대야", "바구니", "수조", "어항", "화분",
    # 음용·조리 도구 ('컵'은 컵라면·컵밥 오인을 막기 위해 한정어만 둔다)
    "종이컵", "머그컵", "유리컵", "소주컵", "일회용컵",
    # 주방 가전·조리기구
    "밥솥", "전기밥솥", "전기포트", "커피포트", "티포트", "보온포트", "무선포트",
    "제습기", "건조기", "식기세척기", "식기건조기", "커피머신", "블렌더", "믹서기",
    "토스터", "토스트기", "전기그릴", "히터", "온풍기", "냉풍기", "제빙기", "스팀다리미",
    # 여행·레저 잡화
    "캐리어", "배낭", "백팩", "텐트", "타프", "침낭", "캠핑박스",
    # 기존 BLOCKED_NAME_TERMS 와 겹치는 용기·가전 — 금액 토큰이 있으면 가드 사유로 먼저 차단
    # (단독 '용기' 는 기존 BLOCKED_TERM 동작 보존을 위해 여기 두지 않는다)
    "냄비", "프라이팬", "가방", "가습기", "청소기",
)
# '포트' 는 단독어일 때만 잡는다: '2포트·듀얼포트·멀티포트·리포트·포트와인' 같은 표현 제외
_STANDALONE_PORT_GUARD_RE = re.compile(r"(?<![0-9A-Za-z가-힣])포트(?![0-9A-Za-z가-힣])")

# 상품명에 이 단어가 있으면 옵션·증정·혼합으로 보고 null
AMBIGUOUS_OPTION_RE = re.compile(
    r"택\s*1|택일|옵션|선택|골라|랜덤|혼합|모음|기획|증정|사은품|서비스|리필용",
    re.IGNORECASE,
)
RANGE_RE = re.compile(r"[~∼≈]")
VARIETY_RE = re.compile(r"\d+\s*종")
PLUS_RE = re.compile(r"[+＋]")
BARE_PROMO_RE = re.compile(r"(?<![\d.,])\d+\s*\+\s*\d+(?![\d.A-Za-z가-힣])")
BOX_SET_WORD_RE = re.compile(r"박스|세트|기획|모음")
# main(762304db) 2027-01-01 09:29 핫픽스 승계 — 휴지통·리필 봉투 상품명의 '27리터'는 봉투의 내용량이
# 아니라 통의 용량 표기다. 이런 상품명에서는 리터/L 부피 토큰을 수량으로 세지 않는다(액체 100ml당 단가 오표기 방지).
# v2.1 의 NON_LIQUID_CONTAINER_GUARD 가 금액 토큰을 먼저 차단하므로 이 정규식은 개수 기반 상품에서만
# 추가 안전망으로 동작하며, main 의 회귀 테스트(v2.CAPACITY_SPEC_NAME_RE / CAPACITY_LITER_RE 참조)와 호환된다.
CAPACITY_SPEC_NAME_RE = re.compile(r"휴지통|쓰레기통|리필\s*봉투|리필봉투")
CAPACITY_LITER_RE = re.compile(r"(?<![0-9A-Za-z.,])\d+(?:\.\d+)?\s*(?:리터|l)(?![A-Za-z])", re.IGNORECASE)
LENGTH_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:cm|mm|km|m|inch|인치)(?![A-Za-z])", re.IGNORECASE
)
FRESH_CONTEXT_FRAGMENTS = ("로켓프레시", "신선식품", "농산물", "수산")
FRESH_NAME_RE = re.compile(
    r"특란|계란|달걀|한우|등심|삼겹살|목살|앞다리|뒷다리|생고기|닭가슴살|연어|고등어|"
    r"오징어|새우|딸기|사과|포도|수박|복숭아|배추|상추|깻잎|고추|마늘|양파|감자|당근|"
    r"오이|애호박|버섯|콩나물|시금치|브로콜리|대패|곱창|삼겹|소고기|돼지고기"
)

# 단가 이상치 가드 — 원/기준단위
GLOBAL_CEILING = {"per_100g": 100_000.0, "per_100ml": 50_000.0, "per_count": 500_000.0}
GLOBAL_FLOOR = {"per_100g": 5.0, "per_100ml": 5.0, "per_count": 1.0}
# (상품명 키워드, 적용 unit_base, 상한)
KEYWORD_CEILING = (
    ("핫팩", "g", 3_000.0),       # 원/100g — 핫팩 100g당 3,000원 초과는 묶음 수량 누락 의심
    ("키친타월", "매", 300.0),     # 원/매
    ("키친타올", "매", 300.0),
    ("화장지", "매", 300.0),
    ("두루마리", "매", 300.0),
    ("물티슈", "매", 300.0),
    ("생수", "ml", 1_000.0),      # 원/100ml
    ("특란", "g", 3_000.0),       # 원/100g
    ("계란", "g", 3_000.0),
)

NULL_REASONS = (
    "EMPTY_NAME",
    "INVALID_PRICE",
    "BLOCKED_CATEGORY",
    "BLOCKED_TERM",
    "AMBIGUOUS_OPTION",
    "RANGE_EXPRESSION",
    "ASSORTED_VARIETY",
    "PLUS_PROMO_AMBIGUOUS",
    "MIXED_SET_NO_QTY",
    "MIXED_UNIT_SUM",
    "MULT_UNIT_MISMATCH",
    "AMBIGUOUS_MULTI_QUANTITY",
    "AMBIGUOUS_TOTAL_AND_COUNT",
    "DIMENSION_PAIR",
    "BOX_OR_SET_NO_UNIT",
    "NO_QUANTITY_IN_NAME",
    "SMALL_AMOUNT_PER_UNIT_ONLY",
    "SINGLE_COUNT_PER_UNIT_ONLY",
    "COUNT_BELOW_MIN",
    "AMOUNT_BELOW_MIN",
    "MULT_NO_UNIT",
    "OUTLIER_UNIT_PRICE",
    "non_liquid_container_volume",
)

# --------------------------------------------------------------------------- #
# 수량 토큰 정의
# --------------------------------------------------------------------------- #
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"

_AMOUNT_UNITS = ("kg", "g", "ml", "l", "리터")
_COUNT_RAW_UNITS = (
    "개들이", "개입", "티백", "캡슐", "스틱", "켤레", "조각",
    "롤", "매", "포", "병", "캔", "봉", "장", "팩", "정", "입", "알", "구", "개", "p", "t",
)
_ALL_UNITS = sorted(set(_AMOUNT_UNITS) | set(_COUNT_RAW_UNITS), key=len, reverse=True)
_UNIT_ALT = "|".join(re.escape(u) for u in _ALL_UNITS)

_TOKEN_RE = re.compile(
    rf"(?<![0-9A-Za-z.,])(?P<num>{_NUM})\s*(?P<unit>{_UNIT_ALT})(?![A-Za-z])",
    re.IGNORECASE,
)
_MULT_RE = re.compile(
    rf"(?<![0-9A-Za-z.,])(?P<lnum>{_NUM})\s*(?P<lunit>{_UNIT_ALT})?\s*[xX*]\s*"
    rf"(?P<rnum>{_NUM})(?:\s*(?P<runit>{_UNIT_ALT}))?(?![0-9A-Za-z])",
    re.IGNORECASE,
)

_AMOUNT_FACTORS = {
    "g": ("g", 1.0),
    "kg": ("g", 1000.0),
    "ml": ("ml", 1.0),
    "l": ("ml", 1000.0),
    "리터": ("ml", 1000.0),
}
_COUNT_CANON = {
    "개입": "개", "개들이": "개", "입": "개", "개": "개", "p": "개",
    "매": "매", "장": "장", "롤": "롤", "포": "포", "병": "병", "캔": "캔", "봉": "봉",
    "팩": "팩", "캡슐": "캡슐", "정": "정", "티백": "티백", "스틱": "스틱", "t": "T",
    "알": "알", "구": "구", "켤레": "켤레", "조각": "조각",
}
_CONTAINER_BASES = frozenset({"개", "팩", "봉", "병", "캔", "롤"})


def _normalize(name: str) -> str:
    """전각→반각(NFKC) + 곱셈 기호 통일."""
    text = unicodedata.normalize("NFKC", name)
    for ch in ("×", "✕", "✖", "＊"):
        text = text.replace(ch, "*")
    return text.replace("＋", "+")


def _classify(unit_low: str) -> tuple[str, str, float] | None:
    """(kind, base, factor) 반환. kind='amount'|'count'."""
    if unit_low in _AMOUNT_FACTORS:
        base, factor = _AMOUNT_FACTORS[unit_low]
        return ("amount", base, factor)
    canon = _COUNT_CANON.get(unit_low)
    if canon:
        return ("count", canon, 1.0)
    return None


def _tokenize(text: str) -> list[dict[str, Any]]:
    """텍스트에서 (숫자+단위) 토큰을 등장순으로 추출."""
    out: list[dict[str, Any]] = []
    for m in _TOKEN_RE.finditer(text):
        raw_unit = m.group("unit")
        low = raw_unit.lower()
        # '5G'(통신 세대) 처럼 대문자 G 는 중량이 아니다.
        if low == "g" and raw_unit == "G":
            continue
        nxt = text[m.end():m.end() + 2]
        # 흔한 오인식 방지: '2포트'(port), '2개월', '3정도' 등
        if low == "포" and nxt.startswith("트"):
            continue
        if low == "개" and nxt[:1] in ("월", "년", "일", "국"):
            continue
        if low == "정" and nxt[:1] in ("도", "품", "보"):
            continue
        if low == "장" and nxt[:1] in ("기", "점", "소"):
            continue
        cls = _classify(low)
        if cls is None:
            continue
        kind, base, factor = cls
        num = float(m.group("num").replace(",", ""))
        if num <= 0:
            continue
        out.append({
            "num": num,
            "raw_unit": raw_unit,
            "unit_low": low,
            "kind": kind,
            "base": base,
            "qty": num * factor if kind == "amount" else num,
            "start": m.start(),
            "end": m.end(),
            "snippet": m.group(0),
        })
    return out


def _fmt_won(value: float) -> str:
    if value >= 100:
        return f"{int(value + 0.5):,}"
    rounded = round(value, 1)
    if rounded == int(rounded):
        return f"{int(rounded):,}"
    return f"{rounded:,}"


def _null(reason: str, pattern: str | None = None) -> dict[str, Any]:
    return {
        "unit_badge": None,
        "unit_type": None,
        "unit_price_krw": None,
        "total_count": None,
        "unit_qty": None,
        "unit_base": None,
        "confidence": None,
        "null_reason": reason,
        "matched_pattern": pattern,
    }


def _unit_type_for(base: str) -> str:
    if base == "g":
        return "per_100g"
    if base == "ml":
        return "per_100ml"
    return "per_count"


def _is_fresh_context(name: str, category: str, product_category: str) -> bool:
    ctx = f"{category} {product_category}"
    if any(frag in ctx for frag in FRESH_CONTEXT_FRAGMENTS):
        return True
    return bool(FRESH_NAME_RE.search(name))


def _has_non_liquid_container_term(name: str) -> bool:
    """v2.1 가드: 용기·가전·잡화(비소모품) 규격 수치를 총량으로 오인할 상품명인가."""
    text = _normalize(name)
    if any(term in text for term in NON_LIQUID_CONTAINER_GUARD):
        return True
    return bool(_STANDALONE_PORT_GUARD_RE.search(text))


def _finish(
    *,
    price: int,
    unit_qty: float,
    total_count: int | float,
    unit_base: str,
    pattern: str,
    name: str,
) -> dict[str, Any]:
    """단가 계산·이상치 가드·표시 문자열 생성."""
    if unit_qty <= 0:
        return _null("AMOUNT_BELOW_MIN", pattern)
    unit_type = _unit_type_for(unit_base)
    # v2.1 — 비소모품·용기 용량 가드: 금액(ml/g) 배지로 계산되기 직전에 차단
    if unit_type in ("per_100ml", "per_100g") and _has_non_liquid_container_term(name):
        return _null("non_liquid_container_volume", pattern)
    if unit_type == "per_count":
        if unit_qty < 2:
            return _null("COUNT_BELOW_MIN", pattern)
        value = price / unit_qty
    else:
        if unit_qty < 10:
            return _null("AMOUNT_BELOW_MIN", pattern)
        value = price * 100.0 / unit_qty

    cap = GLOBAL_CEILING[unit_type]
    floor = GLOBAL_FLOOR[unit_type]
    for kw, kw_base, kw_cap in KEYWORD_CEILING:
        if kw in name and unit_base == kw_base:
            cap = min(cap, kw_cap)
    if value > cap or value < floor:
        return _null("OUTLIER_UNIT_PRICE", pattern)

    out_val: int | float = int(value + 0.5) if value >= 100 else round(value, 1)
    basis_label = f"100{unit_base}" if unit_type != "per_count" else unit_base
    badge = f"{basis_label}당 {_fmt_won(value)}원"
    total_count_out: int | float = (
        int(total_count) if float(total_count).is_integer() else round(float(total_count), 2)
    )
    unit_qty_out: int | float = (
        int(unit_qty) if float(unit_qty).is_integer() else round(float(unit_qty), 3)
    )
    return {
        "unit_badge": badge,
        "unit_type": unit_type,
        "unit_price_krw": out_val,
        "total_count": total_count_out,
        "unit_qty": unit_qty_out,
        "unit_base": unit_base,
        "confidence": "high",
        "null_reason": None,
        "matched_pattern": pattern,
    }


def _snip(text: str, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", text[start:end]).strip()[:48]


def _parse_mult(text: str, price: int, name: str) -> dict[str, Any] | None:
    """`x`/`*` 곱셈 패턴 시도. 해당 패턴이 없으면 None."""
    m = None
    for cand in _MULT_RE.finditer(text):
        m = cand
        break
    if m is None:
        return None
    # 곱셈 연산자가 앞뒤에 또 있으면(예: "3 x 500ml x 2") 단일 곱으로 단정하지 않는다.
    if re.search(r"[xX*]\s*\d", text[m.end():]) or re.search(r"\d\s*[xX*]", text[: m.start()]):
        return _null("AMBIGUOUS_MULTI_QUANTITY")
    pattern_snip = _snip(text, m.start(), m.end())
    l_raw = m.group("lunit") or ""
    r_raw = m.group("runit") or ""
    l_low = l_raw.lower()
    r_low = r_raw.lower()
    # 대문자 G(5G 등)는 중량이 아님
    if (l_low == "g" and l_raw == "G") or (r_low == "g" and r_raw == "G"):
        return _null("NO_QUANTITY_IN_NAME")
    lk = _classify(l_low) if l_raw else None
    rk = _classify(r_low) if r_raw else None
    if l_raw and lk is None:
        return None
    if r_raw and rk is None:
        return None
    lnum = float(m.group("lnum").replace(",", ""))
    rnum = float(m.group("rnum").replace(",", ""))
    if lnum <= 0 or rnum <= 0:
        return _null("INVALID_PRICE")
    if lk and rk:
        if lk[0] == "amount" and rk[0] == "amount":
            return _null("MULT_UNIT_MISMATCH", f"MULT_UNIT_MISMATCH|{pattern_snip}")
        if lk[0] == "amount":  # amount x count
            qty = lnum * lk[2] * rnum
            return _finish(
                price=price, unit_qty=qty, total_count=rnum, unit_base=lk[1],
                pattern=f"AMOUNT_X_COUNT|{pattern_snip}", name=name,
            )
        if rk[0] == "amount":  # count x amount
            qty = rnum * rk[2] * lnum
            return _finish(
                price=price, unit_qty=qty, total_count=lnum, unit_base=rk[1],
                pattern=f"COUNT_X_AMOUNT|{pattern_snip}", name=name,
            )
        # count x count
        qty = lnum * rnum
        total_count = qty if lk[1] == rk[1] else rnum
        return _finish(
            price=price, unit_qty=qty, total_count=total_count, unit_base=lk[1],
            pattern=f"COUNT_X_COUNT|{pattern_snip}", name=name,
        )
    if lk and not rk:  # unit x number
        if lk[0] == "amount":
            return _finish(
                price=price, unit_qty=lnum * lk[2] * rnum, total_count=rnum,
                unit_base=lk[1], pattern=f"AMOUNT_X_NUM|{pattern_snip}", name=name,
            )
        return _finish(
            price=price, unit_qty=lnum * rnum, total_count=rnum, unit_base=lk[1],
            pattern=f"COUNT_X_NUM|{pattern_snip}", name=name,
        )
    if rk and not lk:  # number x unit
        if rk[0] == "amount":
            return _finish(
                price=price, unit_qty=rnum * rk[2] * lnum, total_count=lnum,
                unit_base=rk[1], pattern=f"NUM_X_AMOUNT|{pattern_snip}", name=name,
            )
        return _finish(
            price=price, unit_qty=lnum * rnum, total_count=lnum, unit_base=rk[1],
            pattern=f"NUM_X_COUNT|{pattern_snip}", name=name,
        )
    return _null("MULT_NO_UNIT", f"MULT_NO_UNIT|{pattern_snip}")


def _parse_plus(text: str, price: int, name: str) -> dict[str, Any]:
    """`+` 패턴 처리 (호출 전 PLUS_RE 존재 확인)."""
    if BARE_PROMO_RE.search(text):
        return _null("PLUS_PROMO_AMBIGUOUS")
    if _MULT_RE.search(text):
        return _null("AMBIGUOUS_MULTI_QUANTITY")
    parts = [p for p in PLUS_RE.split(text)]
    toks: list[dict[str, Any]] = []
    for part in parts:
        ts = _tokenize(part)
        if len(ts) == 0:
            return _null("MIXED_SET_NO_QTY")
        if len(ts) > 1:
            return _null("AMBIGUOUS_MULTI_QUANTITY")
        toks.append(ts[0])
    kinds = {t["kind"] for t in toks}
    if kinds != {"amount"} and kinds != {"count"}:
        return _null("MIXED_UNIT_SUM")
    bases = {t["base"] for t in toks}
    if len(bases) != 1:
        return _null("MIXED_UNIT_SUM")
    base = toks[0]["base"]
    if kinds == {"amount"}:
        total = sum(t["qty"] for t in toks)
        pattern = f"PLUS_SAME_UNIT|{_snip(text, 0, len(text))}"
        return _finish(
            price=price, unit_qty=total, total_count=len(toks), unit_base=base,
            pattern=pattern, name=name,
        )
    total_cnt = sum(t["num"] for t in toks)
    pattern = f"PLUS_SAME_UNIT|{_snip(text, 0, len(text))}"
    return _finish(
        price=price, unit_qty=total_cnt, total_count=total_cnt, unit_base=base,
        pattern=pattern, name=name,
    )


def parse_unit_badge(
    name: str,
    price_krw: Any,
    category: str = "",
    product_category: str = "",
) -> dict[str, Any]:
    """상품명·가격·카테고리로 단가 배지를 계산한다. 모호하면 null + reason."""
    if not isinstance(name, str) or not name.strip():
        return _null("EMPTY_NAME")
    try:
        price = int(price_krw)
    except (TypeError, ValueError):
        return _null("INVALID_PRICE")
    if price <= 0:
        return _null("INVALID_PRICE")

    category = category or ""
    product_category = product_category or ""
    if any(frag in category for frag in BLOCKED_CATEGORY_FRAGMENTS):
        return _null("BLOCKED_CATEGORY")
    if any(frag in product_category for frag in BLOCKED_PRODUCT_CATEGORY_FRAGMENTS):
        return _null("BLOCKED_CATEGORY")
    text = _normalize(name)

    # v2.1 — 비소모품·용기 용량 가드: 규격 부피·중량 토큰이 있는 용기·가전·잡화는
    # 금액(ml/g) 배지로 계산되기 전에 차단한다. (개수 토큰만 있으면 기존 파싱 유지)
    if _has_non_liquid_container_term(name):
        amount_tok = next((t for t in _tokenize(text) if t["kind"] == "amount"), None)
        if amount_tok is not None:
            snip = _snip(text, amount_tok["start"], amount_tok["end"])
            return _null("non_liquid_container_volume", f"NON_LIQUID_CONTAINER|{snip}")

    for term in BLOCKED_NAME_TERMS:
        if term in name:
            return _null("BLOCKED_TERM")

    # main(762304db) 핫픽스 승계 — 용기 용량 표기 리터 토큰을 수량에서 제외(개수 기반 단가는 그대로 계산)
    if CAPACITY_SPEC_NAME_RE.search(text):
        text = CAPACITY_LITER_RE.sub(" ", text)

    if RANGE_RE.search(text):
        return _null("RANGE_EXPRESSION")
    if AMBIGUOUS_OPTION_RE.search(text):
        return _null("AMBIGUOUS_OPTION")
    if VARIETY_RE.search(text):
        return _null("ASSORTED_VARIETY")

    if PLUS_RE.search(text):
        return _parse_plus(text, price, name)

    mult = _parse_mult(text, price, name)
    if mult is not None:
        return mult

    tokens = _tokenize(text)

    if len(tokens) == 0:
        if LENGTH_RE.search(text):
            return _null("DIMENSION_PAIR")
        if BOX_SET_WORD_RE.search(text):
            return _null("BOX_OR_SET_NO_UNIT")
        return _null("NO_QUANTITY_IN_NAME")

    if len(tokens) == 1:
        t = tokens[0]
        snip = _snip(text, t["start"], t["end"])
        if t["kind"] == "amount":
            if t["qty"] < 10:
                return _null("AMOUNT_BELOW_MIN", f"AMOUNT_BELOW_MIN|{snip}")
            if BOX_SET_WORD_RE.search(text):
                return _null("BOX_OR_SET_NO_UNIT")
            fresh = _is_fresh_context(name, category, product_category)
            if fresh:
                return _finish(
                    price=price, unit_qty=t["qty"], total_count=1, unit_base=t["base"],
                    pattern=f"SINGLE_AMOUNT_FRESH|{snip}", name=name,
                )
            if t["qty"] >= 500:
                return _finish(
                    price=price, unit_qty=t["qty"], total_count=1, unit_base=t["base"],
                    pattern=f"SINGLE_AMOUNT_LARGE|{snip}", name=name,
                )
            return _null("SMALL_AMOUNT_PER_UNIT_ONLY", f"SMALL_AMOUNT_PER_UNIT_ONLY|{snip}")
        # count token
        if t["num"] < 2:
            return _null("COUNT_BELOW_MIN", f"COUNT_BELOW_MIN|{snip}")
        explicit_total = (
            t["raw_unit"] == "개입"
            or ("세트" in text and "박스" not in text)
        )
        if explicit_total:
            return _finish(
                price=price, unit_qty=t["num"], total_count=t["num"], unit_base=t["base"],
                pattern=f"SINGLE_COUNT_EXPLICIT|{snip}", name=name,
            )
        return _null("SINGLE_COUNT_PER_UNIT_ONLY", f"SINGLE_COUNT_PER_UNIT_ONLY|{snip}")

    if len(tokens) == 2:
        t1, t2 = tokens
        gap = text[t1["end"]:t2["start"]]
        if gap.strip() != "":
            return _null("AMBIGUOUS_MULTI_QUANTITY")
        snip = _snip(text, t1["start"], t2["end"])
        if t1["kind"] == "amount" and t2["kind"] == "count":
            if t1["qty"] < 500:
                return _finish(
                    price=price, unit_qty=t1["qty"] * t2["num"], total_count=t2["num"],
                    unit_base=t1["base"], pattern=f"ADJACENT_AMOUNT_COUNT|{snip}", name=name,
                )
            if t2["base"] == "구":  # 예: "1.8kg 30구" → 중량은 총량
                return _finish(
                    price=price, unit_qty=t1["qty"], total_count=t2["num"],
                    unit_base=t1["base"], pattern=f"ADJACENT_AMOUNT_TOTAL|{snip}", name=name,
                )
            return _null("AMBIGUOUS_TOTAL_AND_COUNT", f"AMBIGUOUS_TOTAL_AND_COUNT|{snip}")
        if t1["kind"] == "count" and t2["kind"] == "amount":
            if t2["qty"] < 500 and t1["base"] in _CONTAINER_BASES:
                return _finish(
                    price=price, unit_qty=t2["qty"] * t1["num"], total_count=t1["num"],
                    unit_base=t2["base"], pattern=f"ADJACENT_COUNT_AMOUNT|{snip}", name=name,
                )
            return _null("AMBIGUOUS_TOTAL_AND_COUNT", f"AMBIGUOUS_TOTAL_AND_COUNT|{snip}")
        if t1["kind"] == "count" and t2["kind"] == "count":
            if t2["base"] in _CONTAINER_BASES and t2["base"] != t1["base"]:
                return _finish(
                    price=price, unit_qty=t1["num"] * t2["num"], total_count=t2["num"],
                    unit_base=t1["base"], pattern=f"ADJACENT_COUNT_PACK|{snip}", name=name,
                )
            return _null("AMBIGUOUS_MULTI_QUANTITY", f"AMBIGUOUS_MULTI_QUANTITY|{snip}")
        return _null("AMBIGUOUS_MULTI_QUANTITY")

    return _null("AMBIGUOUS_MULTI_QUANTITY")


# v1 호환 별칭
parse_unit_price = parse_unit_badge


def legacy_compatible_fields(result: dict[str, Any]) -> dict[str, Any]:
    """v1 과 같은 3필드(unit_badge / unit_price_krw / unit_basis)로 변환."""
    if not result or not result.get("unit_badge"):
        return {"unit_badge": None, "unit_price_krw": None, "unit_basis": None}
    ut = result.get("unit_type")
    if ut == "per_100g":
        basis = "100g"
    elif ut == "per_100ml":
        basis = "100ml"
    else:
        basis = result.get("unit_base")
    return {
        "unit_badge": result["unit_badge"],
        "unit_price_krw": result["unit_price_krw"],
        "unit_basis": basis,
    }


def apply_unit_fields(items: list[dict[str, Any]]) -> int:
    """v1 드롭인: items 에 unit_badge / unit_price_krw / unit_basis 를 채운다. 부착 건수 반환."""
    attached = 0
    for it in items:
        res = parse_unit_badge(
            str(it.get("name") or ""),
            it.get("price_krw") or 0,
            str(it.get("category") or ""),
            str(it.get("product_category") or ""),
        )
        legacy = legacy_compatible_fields(res)
        it["unit_badge"] = legacy["unit_badge"]
        it["unit_price_krw"] = legacy["unit_price_krw"]
        it["unit_basis"] = legacy["unit_basis"]
        if legacy["unit_badge"]:
            attached += 1
    return attached


def _selfcheck() -> int:
    samples = [
        ("제주삼다수 2L x 6병", 7200, "", "", "100ml당 60원"),
        ("크리넥스 키친타올 150매 x 8롤", 6990, "", "", "매당 5.8원"),
        ("무항생제 신선 특란 1.8kg", 8990, "식품", "로켓프레시", "100g당 499원"),
        ("핫팩 50g 10개입", 7980, "", "", "100g당 1,596원"),
        ("모나리자 키친타올 250매", 11730, "", "", None),
        ("코멧 핫팩 100g", 5000, "", "", None),
        ("생수 2L", 1000, "", "", "100ml당 50원"),
        ("물티슈 70매 택1", 9900, "", "", None),
        # v2.1 가드: 휴지통 용량(27리터)은 액체 부피가 아니다
        ("매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", 15000, "생활용품", "출산/유아", None),
        ("세탁세제 2L", 9000, "생활용품", "생활용품", "100ml당 450원"),
    ]
    ok = True
    for name, price, cat, pcat, want in samples:
        got = parse_unit_badge(name, price, cat, pcat)["unit_badge"]
        flag = "OK" if got == want else "FAIL"
        if got != want:
            ok = False
        print(f"[{flag}] {name} -> {got!r} (want {want!r})")
    return 0 if ok else 1


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="TrueDeal unit_badge parser v2.1")
    ap.add_argument("--input", help="truedeal_goldbox.json 스냅샷 경로")
    ap.add_argument("--limit", type=int, default=0, help="앞 N건만 출력")
    ap.add_argument("--selfcheck", action="store_true")
    args = ap.parse_args(argv)
    if args.selfcheck:
        return _selfcheck()
    if not args.input:
        ap.print_help()
        return 2
    doc = json.loads(Path(args.input).read_text(encoding="utf-8"))
    items = doc.get("items", []) if isinstance(doc, dict) else doc
    if args.limit:
        items = items[: args.limit]
    attached = 0
    for i, it in enumerate(items, 1):
        res = parse_unit_badge(
            str(it.get("name") or ""), it.get("price_krw") or 0,
            str(it.get("category") or ""), str(it.get("product_category") or ""),
        )
        if res["unit_badge"]:
            attached += 1
        print(f"{i}\t{it.get('price_krw')}\t{res['unit_badge']}\t{res['null_reason'] or ''}\t{res['matched_pattern'] or ''}\t{it.get('name')}")
    print(f"# attached {attached}/{len(items)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
