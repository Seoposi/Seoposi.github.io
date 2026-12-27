"""표준 딜 스키마(DealItem)와 카테고리 분류.

기존 TrueDeal 기획서(deliverables/truedeal-spec/truedeal-category-and-fake-deal-spec-20261219.md)의
고전환 카테고리 체계(C1→C3→C2→C4)를 그대로 사용한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# 카테고리 ID → 국문명 (기존 TrueDeal 스펙 §2 와 동일)
CATEGORY_NAMES: dict[str, str] = {
    "C1": "영양제·건강기능식품",
    "C3": "대용량 생활소모품",
    "C2": "데일리 스킨케어·퍼스널케어",
    "C4": "디지털 주변기기·가전 액세서리",
    "OTHER": "기타",
}

# 선언 순서가 동점일 때의 우선순위(TOP3 순위와 같은 C1 → C3 → C2 → C4).
_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "C1": (
        "영양제", "건강기능식품", "건기식", "비타민", "오메가", "유산균", "프로바이오틱스",
        "마그네슘", "콜라겐", "루테인", "홍삼", "아연", "철분", "엽산", "단백질", "프로틴",
        "보충제", "비타민d", "vitamin", "supplement", "omega", "probiotic", "collagen",
        "protein", "magnesium", "folate",
    ),
    "C3": (
        "세탁세제", "액체세제", "분말세제", "섬유세제", "섬유유연제", "주방세제", "화장지", "두루마리", "물티슈", "티슈", "면도날",
        "면도기", "기저귀", "생수", "쌀", "원두", "커피", "마스크", "비누", "손소독",
        "쓰레기봉투", "detergent", "toilet paper", "tissue", "razor", "diaper", "coffee",
        "beans", "bulk",
    ),
    "C2": (
        "선크림", "썬크림", "로션", "클렌저", "치약", "샴푸", "컨디셔너", "바디워시", "세럼",
        "토너", "크림", "마스크팩", "퍼스널케어", "스킨케어", "skincare", "lotion", "shampoo",
        "conditioner", "cleanser", "toothpaste", "sunscreen", "serum", "toner",
    ),
    "C4": (
        "충전기", "케이블", "이어폰", "헤드폰", "마우스", "키보드", "보조배터리", "케이스",
        "모니터", "ssd", "usb", "메모리카드", "허브", "스탠드", "거치대", "charger", "cable",
        "earphone", "headphones", "mouse", "keyboard", "power bank", "hub",
    ),
}


def classify_category(text: str) -> str:
    """상품명·카테고리 문자열에서 TrueDeal 카테고리 ID를 추정한다 (키워드 최다 적중, 동점은 선언 순서)."""
    t = (text or "").lower()
    best, best_hits = "OTHER", 0
    for cid, keywords in _CATEGORY_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in t)
        if hits > best_hits:
            best, best_hits = cid, hits
    return best


def to_float(value: Any) -> float | None:
    """'27,900' · '₩27,900' · '$19.99' · 27900 같은 값을 float 로 파싱한다. 실패 시 None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    s = s.replace(",", "").replace(" ", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def clean_number(value: Any) -> Any:
    """JSON 직렬화용 숫자 정리 — 정수값 float 은 int 로, 나머지는 소수 2자리."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return round(value, 2)
    return value


@dataclass
class DealItem:
    """수집 어댑터가 공통으로 반환하는 표준 딜 레코드.

    가격은 모두 KRW(원) 기준으로 정규화한다. 할인율·최저가 비교는
    `delivered_price_krw`(price + shipping) 기준으로 한다.
    """

    source: str                      # kca | naver | coupang | ebay | aliexpress | rss
    source_item_id: str              # 소스 내 상품/딜 식별자
    title: str
    url: str
    price_krw: float
    shipping_fee_krw: float = 0.0
    list_price_krw: float | None = None   # 판매 페이지 표시 정가(없으면 None)
    currency: str = "KRW"                 # 원 결제 통화
    category: str = "OTHER"               # C1 | C3 | C2 | C4 | OTHER
    seller: str = ""
    seller_official: bool = False         # 공식 브랜드/판매처 스토어 여부
    seller_rating: float | None = None    # 5점 만점
    review_count: int | None = None
    demand_signal: float | None = None    # 0..1 (어댑터가 추정한 수요 지표)
    unit_amount: float | None = None      # 용량/수량 (g, ml, 개 …)
    unit_label: str | None = None
    conditions: dict[str, bool] = field(default_factory=dict)  # card/membership/…
    observed_at: str = ""                 # ISO-8601 (KST)

    @property
    def id(self) -> str:
        return f"{self.source}:{self.source_item_id}"

    @property
    def delivered_price_krw(self) -> float:
        return float(self.price_krw) + max(0.0, float(self.shipping_fee_krw or 0.0))

    def is_valid(self) -> bool:
        return bool(self.source and self.source_item_id and self.title) and self.price_krw is not None and self.price_krw > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "source_item_id": self.source_item_id,
            "title": self.title,
            "url": self.url,
            "category": self.category,
            "category_name_ko": CATEGORY_NAMES.get(self.category, CATEGORY_NAMES["OTHER"]),
            "price_krw": clean_number(float(self.price_krw)),
            "shipping_fee_krw": clean_number(float(self.shipping_fee_krw or 0.0)),
            "delivered_price_krw": clean_number(self.delivered_price_krw),
            "list_price_krw": clean_number(self.list_price_krw),
            "currency": self.currency,
            "seller": self.seller,
            "seller_official": bool(self.seller_official),
            "seller_rating": clean_number(self.seller_rating),
            "review_count": self.review_count,
            "demand_signal": clean_number(self.demand_signal),
            "unit_amount": clean_number(self.unit_amount),
            "unit_label": self.unit_label,
            "conditions": dict(self.conditions or {}),
            "observed_at": self.observed_at,
        }
