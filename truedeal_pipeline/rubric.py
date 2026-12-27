"""TrueDeal Radar Score v1 — 100점 만점 자동 채점 루브릭.

기존 TrueDeal 판별 루브릭(deliverables/truedeal-spec/truedeal_rubric_v1.js)의 철학을 이어받는다:
  - 가격 비교는 항상 '배송비 포함 실구매가(delivered)' 와 '최근 롤링 이력의 중앙값·최저가'로 한다.
  - 정가 부풀리기(표시 할인율 vs 실제 할인율 격차)와 조건부 할인(쿠폰·멤버십·카드)에 감점한다.
  - 이력 14일·7포인트 미만이면 '관측 부족'으로 점수 상한 69(→ 노출 게이트 75점 통과 불가).
  - 배지 등급(verified ≥80 / conditional ≥55 / unconfirmed)도 기존 루브릭과 동일한 이름을 쓴다.
    노출 게이트(PASS_THRESHOLD)와 배지 경계(VERIFIED_THRESHOLD)는 별개다 — 2026-12-27 게이트를
    80→75로 완화한 동안 75~79점 딜은 conditional(조건 확인 필요) 배지로 게재된다.

배점 (총 100)
  A. 최저가 대비 할인 (price_drop)        0~40
     - 중앙값 대비: ≤0.80 → 24 · ≤0.90 → 20 · ≤0.95 → 15 · ≤1.00 → 8 · ≤1.05 → 3 · 그 외 0
     - 최저가 대비: 신저가(≤min) → 16 · ≤1.02min → 12 · ≤1.05min → 8 · ≤1.10min → 4 · 그 외 0
  B. 가격 추세·안정성 (trend_stability)    0~15
     - 최근 7일 평균 ÷ 직전 기간 평균: ≤0.90 → 10 · ≤0.97 → 7 · ≤1.03 → 4 · ≤1.10 → 2 · 그 외 0
       (직전 포인트 3개 미만이면 중립 4)
     - 변동계수(CV=표준편차/평균): ≤0.05 → 5 · ≤0.10 → 4 · ≤0.20 → 2 · ≤0.35 → 1 · 그 외 0
  C. 공식 판매처·신뢰도 (trust)            0~15
     - 소스 신뢰(공식 거래형 API 8 · 참가격 6 · RSS 5 · 미상 0)
     - 판매처 신뢰(공식 스토어 5 · 평점≥4.5 4 · 평점≥4.0 3 · 평점<4.0 1 · 평점 정보 없음 3)
     - 리뷰 근거(≥100건 2 · ≥10건 1 · 정보 없음 1 · 10건 미만 0)
  D. 수요·카테고리 가중치 (demand_category) 0~15
     - 카테고리 가중(기존 스펙 가중점수 4.15/3.88/3.65/3.10/2.00 을 10점 만점으로 환산):
       C1 10.0 · C3 9.3 · C2 8.8 · C4 7.5 · OTHER 4.8
     - 수요 신호: 어댑터 demand_signal(0~1)×5, 없으면 리뷰 수로 대체(없음 → 중립 2)
  E. 표시가 정합성·조건 (honesty)          0~15
     - 정가 표시가 있으면: 할인 과장 폭(표시 할인율 − 실제 중앙값 대비 할인율, %p)
       <10 → 15 · <20 → 11 · <30 → 7 · ≥30 → 2 (실제 할인이 없으면 0). ≥20%p 면 LIST_PRICE_INFLATED.
     - 정가 정보가 없으면 중립 10 (실제 할인 없으면 5).
     - 조건부 할인 감점(기존 루브릭 v1 동일): 카드 6 · 멤버십 5 · 등급 4 · 첫 구매 3 · 앱 전용 2 ·
       중첩 3 · 결제 단계 숨김 4.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Sequence

from .config import DEFAULT_MIN_SCORE, KST
from .history import PricePoint, to_date_str
from .models import DealItem, clean_number

RUBRIC_NAME = "TrueDeal Radar Score"
RUBRIC_VERSION = "1.0"
MAX_SCORE = 100
#: 보드 노출 게이트 — config.DEFAULT_MIN_SCORE 와 같은 단일 출처.
#: NOTE(2026-12-27): 80 → 75 완화(소스·딜이 충분히 쌓이면 80으로 되올린다).
PASS_THRESHOLD = DEFAULT_MIN_SCORE
#: 배지 '검증된 특가(verified)' 경계 — 게이트 완화와 무관하게 80 유지.
VERIFIED_THRESHOLD = 80
CONDITIONAL_THRESHOLD = 55

WEIGHTS: dict[str, int] = {
    "price_drop": 40,
    "trend_stability": 15,
    "trust": 15,
    "demand_category": 15,
    "honesty": 15,
}

MIN_HISTORY_DAYS = 14
MIN_HISTORY_POINTS = 7
HISTORY_SHORT_CAP = 69   # 노출 게이트(75) 미달로 고정

# 기존 TrueDeal 스펙의 고전환 카테고리 가중점수(5점 만점)를 그대로 10점 만점으로 환산
CATEGORY_WEIGHTS: dict[str, float] = {
    "C1": 10.0,   # 4.15 / 5
    "C3": 9.3,    # 3.88 / 5
    "C2": 8.8,    # 3.65 / 5
    "C4": 7.5,    # 3.10 / 5
    "OTHER": 4.8, # 기준선 2.00 / 5
}

SOURCE_TRUST: dict[str, float] = {
    "coupang": 8.0,
    "naver": 8.0,
    "ebay": 8.0,
    "aliexpress": 8.0,
    "kca": 6.0,
    "rss": 5.0,
}

CONDITION_DEDUCTIONS: dict[str, float] = {
    "card": 6.0,
    "membership": 5.0,
    "tier": 4.0,
    "first_purchase": 3.0,
    "app_only": 2.0,
    "stacked_extra": 3.0,
    "hidden_at_checkout": 4.0,
}

BADGES: dict[str, dict[str, str]] = {
    "verified": {"ko": "검증된 특가", "en": "Verified Deal"},
    "conditional": {"ko": "조건 확인 필요", "en": "Check Conditions"},
    "unconfirmed": {"ko": "표시 할인 미확인", "en": "Discount Not Confirmed"},
}

FLAG_TEXT: dict[str, str] = {
    "HISTORY_SHORT": "가격 이력 14일 미만 — 추세 판단 보류(점수 상한 69)",
    "LIST_PRICE_INFLATED": "표시 정가가 최근 이력 중앙값 대비 높게 책정됨",
    "CONDITIONS_ATTACHED": "쿠폰·멤버십·카드 등 조건부 할인 포함",
    "CONDITIONS_HIDDEN": "할인 조건이 결제 단계에서 표시됨",
    "AT_OR_ABOVE_MEDIAN": "배송비 포함 실구매가가 최근 이력 중앙값 이상",
}


# ---------------------------------------------------------------------------
# 통계 헬퍼
# ---------------------------------------------------------------------------
def median(values: Sequence[float]) -> float | None:
    vals = sorted(float(v) for v in values if v is not None)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def mean(values: Sequence[float]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return None
    return sum(vals) / len(vals)


def pstdev(values: Sequence[float]) -> float:
    vals = [float(v) for v in values]
    if not vals:
        return 0.0
    m = sum(vals) / len(vals)
    variance = sum((v - m) ** 2 for v in vals) / len(vals)
    return math.sqrt(variance)


def round_half_up(x: float) -> int:
    return int(math.floor(float(x) + 0.5))


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


# ---------------------------------------------------------------------------
# 결과 객체
# ---------------------------------------------------------------------------
@dataclass
class ScoreResult:
    total: int
    badge: str
    factors: dict[str, float]
    details: dict[str, Any]
    flags: list[str] = field(default_factory=list)
    enough_history: bool = True

    @property
    def badge_label_ko(self) -> str:
        return BADGES[self.badge]["ko"]

    @property
    def badge_label_en(self) -> str:
        return BADGES[self.badge]["en"]

    def flag_text(self) -> list[str]:
        return [FLAG_TEXT.get(f, f) for f in self.flags]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "max_score": MAX_SCORE,
            "badge": self.badge,
            "badge_label_ko": self.badge_label_ko,
            "badge_label_en": self.badge_label_en,
            "factors": {k: clean_number(round(float(v), 2)) for k, v in self.factors.items()},
            "details": {k: clean_number(round(v, 3)) if isinstance(v, float) else v for k, v in self.details.items()},
            "flags": list(self.flags),
            "flag_text": self.flag_text(),
            "enough_history": self.enough_history,
        }


# ---------------------------------------------------------------------------
# 채점
# ---------------------------------------------------------------------------
def score_item(
    item: DealItem,
    points: Sequence[PricePoint] = (),
    *,
    today: date | datetime | str | None = None,
    retention_days: int = 90,
) -> ScoreResult:
    """단일 딜을 100점 만점으로 채점한다.

    `points` 는 이 딜의 롤링 가격 이력(오늘 이전 포인트들; 오늘 포인트가 들어 있어도
    현재 `item` 의 실구매가로 대체된다). 반환값은 결정적(같은 입력 → 같은 점수)이다.
    """
    delivered_now = item.delivered_price_krw
    price_now = float(item.price_krw)

    if today is None:
        today_s = datetime.now(KST).date().isoformat()
    else:
        today_s = to_date_str(today)
    today_d = date.fromisoformat(today_s)

    flags: list[str] = []

    if not item.is_valid() or delivered_now <= 0:
        return ScoreResult(
            total=0,
            badge="unconfirmed",
            factors={k: 0.0 for k in WEIGHTS},
            details={"delivered_price": clean_number(delivered_now), "history_days": 0, "history_points": 0},
            flags=["INVALID_ITEM"],
            enough_history=False,
        )

    # 오늘 이전 포인트(정렬) + 오늘 관측치
    past: list[tuple[str, float]] = []
    for pt in points or ():
        if pt is None:
            continue
        d = str(getattr(pt, "date", ""))[:10]
        try:
            val = float(pt.delivered)
        except (TypeError, ValueError):
            continue
        if d and d < today_s and val > 0:
            past.append((d, val))
    past.sort(key=lambda x: x[0])
    series: list[tuple[str, float]] = past + [(today_s, delivered_now)]
    prices = [p for _, p in series]

    hist_days = (today_d - date.fromisoformat(series[0][0])).days + 1
    n_points = len(series)
    enough = hist_days >= MIN_HISTORY_DAYS and n_points >= MIN_HISTORY_POINTS

    med = median(prices)
    min_h = min(prices)
    max_h = max(prices)
    assert med is not None

    ratio_med = delivered_now / med
    ratio_min = delivered_now / min_h
    details: dict[str, Any] = {
        "price_now": price_now,
        "shipping_fee": max(0.0, float(item.shipping_fee_krw or 0.0)),
        "delivered_price": delivered_now,
        "median": round(med, 2),
        "min": round(min_h, 2),
        "max": round(max_h, 2),
        "history_days": hist_days,
        "history_points": n_points,
        "retention_days": retention_days,
        "ratio_to_median": round(ratio_med, 4),
        "ratio_to_min": round(ratio_min, 4),
        "enough_history": enough,
    }

    # ---- A. 최저가 대비 할인 (0~40) ----------------------------------------
    if not enough:
        flags.append("HISTORY_SHORT")
        price_drop = 10.0 if delivered_now <= min_h * 1.05 else 0.0
    else:
        if ratio_med <= 0.80:
            base = 24.0
        elif ratio_med <= 0.90:
            base = 20.0
        elif ratio_med <= 0.95:
            base = 15.0
        elif ratio_med <= 1.00:
            base = 8.0
        elif ratio_med <= 1.05:
            base = 3.0
        else:
            base = 0.0
        if ratio_min <= 1.00:
            bonus = 16.0
        elif ratio_min <= 1.02:
            bonus = 12.0
        elif ratio_min <= 1.05:
            bonus = 8.0
        elif ratio_min <= 1.10:
            bonus = 4.0
        else:
            bonus = 0.0
        price_drop = min(40.0, base + bonus)

    # ---- B. 가격 추세·안정성 (0~15) ----------------------------------------
    cutoff_recent = today_d - timedelta(days=6)  # 최근 7일(오늘 포함)
    recent = [p for d, p in series if date.fromisoformat(d) >= cutoff_recent]
    prior = [p for d, p in series if date.fromisoformat(d) < cutoff_recent]
    recent_avg = mean(recent)
    prior_avg = mean(prior)
    if len(prior) < 3 or not prior_avg or not recent_avg:
        trend = 4.0
        trend_ratio = None
    else:
        trend_ratio = recent_avg / prior_avg
        if trend_ratio <= 0.90:
            trend = 10.0
        elif trend_ratio <= 0.97:
            trend = 7.0
        elif trend_ratio <= 1.03:
            trend = 4.0
        elif trend_ratio <= 1.10:
            trend = 2.0
        else:
            trend = 0.0
    avg_all = mean(prices) or 0.0
    cv = (pstdev(prices) / avg_all) if avg_all > 0 else 0.0
    if cv <= 0.05:
        stability = 5.0
    elif cv <= 0.10:
        stability = 4.0
    elif cv <= 0.20:
        stability = 2.0
    elif cv <= 0.35:
        stability = 1.0
    else:
        stability = 0.0
    trend_stability = trend + stability
    details.update({
        "recent_avg": round(recent_avg, 2) if recent_avg is not None else None,
        "prior_avg": round(prior_avg, 2) if prior_avg is not None else None,
        "trend_ratio": round(trend_ratio, 4) if trend_ratio is not None else None,
        "cv": round(cv, 4),
    })

    # ---- C. 공식 판매처·신뢰도 (0~15) --------------------------------------
    source_pts = SOURCE_TRUST.get(str(item.source).lower(), 0.0)
    if item.seller_official:
        seller_pts = 5.0
    elif item.seller_rating is None:
        seller_pts = 3.0
    elif item.seller_rating >= 4.5:
        seller_pts = 4.0
    elif item.seller_rating >= 4.0:
        seller_pts = 3.0
    else:
        seller_pts = 1.0
    if item.review_count is None:
        review_pts = 1.0
    elif item.review_count >= 100:
        review_pts = 2.0
    elif item.review_count >= 10:
        review_pts = 1.0
    else:
        review_pts = 0.0
    trust = source_pts + seller_pts + review_pts
    details.update({"source_trust": source_pts, "seller_trust": seller_pts, "review_evidence": review_pts})

    # ---- D. 수요·카테고리 가중치 (0~15) ------------------------------------
    category_pts = CATEGORY_WEIGHTS.get(str(item.category).upper(), CATEGORY_WEIGHTS["OTHER"])
    if item.demand_signal is not None:
        demand_pts = float(round_half_up(_clamp(float(item.demand_signal), 0.0, 1.0) * 5.0))
    else:
        rc = item.review_count
        if rc is None:
            demand_pts = 2.0
        elif rc >= 1000:
            demand_pts = 5.0
        elif rc >= 300:
            demand_pts = 4.0
        elif rc >= 100:
            demand_pts = 3.0
        elif rc >= 30:
            demand_pts = 2.0
        elif rc >= 1:
            demand_pts = 1.0
        else:
            demand_pts = 0.0
    demand_category = min(15.0, category_pts + demand_pts)
    details.update({"category_weight": category_pts, "demand_score": demand_pts})

    # ---- E. 표시가 정합성·조건 (0~15) --------------------------------------
    actual_vs_median = 1.0 - delivered_now / med
    details["actual_vs_median_pct"] = round(actual_vs_median * 100.0, 1)
    if not enough:
        base_e = 10.0
    elif item.list_price_krw is not None and item.list_price_krw > price_now:
        advertised = 1.0 - price_now / float(item.list_price_krw)
        gap_pp = max(0.0, (advertised - actual_vs_median) * 100.0)
        if gap_pp < 10:
            base_e = 15.0
        elif gap_pp < 20:
            base_e = 11.0
        elif gap_pp < 30:
            base_e = 7.0
        else:
            base_e = 2.0
        if actual_vs_median <= 0:
            base_e = 0.0
        if gap_pp >= 20:
            flags.append("LIST_PRICE_INFLATED")
        details.update({
            "advertised_discount_pct": round(advertised * 100.0, 1),
            "discount_gap_pp": round(gap_pp, 1),
        })
    else:
        base_e = 10.0 if actual_vs_median > 0 else 5.0
        details.update({"advertised_discount_pct": None, "discount_gap_pp": None})

    deduction = 0.0
    cond = item.conditions or {}
    for key, enabled in cond.items():
        if enabled:
            deduction += CONDITION_DEDUCTIONS.get(str(key), 0.0)
    if deduction > 0:
        flags.append("CONDITIONS_ATTACHED")
    if cond.get("hidden_at_checkout"):
        flags.append("CONDITIONS_HIDDEN")
    honesty = _clamp(base_e - deduction, 0.0, 15.0)
    details["condition_deduction"] = deduction

    if enough and delivered_now >= med:
        flags.append("AT_OR_ABOVE_MEDIAN")

    # ---- 합산 & 배지 -------------------------------------------------------
    factors = {
        "price_drop": price_drop,
        "trend_stability": trend_stability,
        "trust": trust,
        "demand_category": demand_category,
        "honesty": honesty,
    }
    raw_total = sum(factors.values())
    total = min(MAX_SCORE, max(0, round_half_up(raw_total)))
    if not enough:
        total = min(total, HISTORY_SHORT_CAP)
    if total >= VERIFIED_THRESHOLD:
        badge = "verified"
    elif total >= CONDITIONAL_THRESHOLD:
        badge = "conditional"
    else:
        badge = "unconfirmed"

    return ScoreResult(
        total=total,
        badge=badge,
        factors=factors,
        details=details,
        flags=flags,
        enough_history=enough,
    )


def passes_threshold(result: ScoreResult | int, min_score: int = PASS_THRESHOLD) -> bool:
    total = result.total if isinstance(result, ScoreResult) else int(result)
    return total >= min_score
