"""100점 루브릭 자동 채점·노출 게이트(75점)·배지 경계(80점) 테스트."""

from __future__ import annotations

import math

import pytest

from truedeal_pipeline.history import PricePoint
from truedeal_pipeline.rubric import (
    BADGES,
    CATEGORY_WEIGHTS,
    HISTORY_SHORT_CAP,
    MAX_SCORE,
    MIN_HISTORY_DAYS,
    MIN_HISTORY_POINTS,
    PASS_THRESHOLD,
    VERIFIED_THRESHOLD,
    WEIGHTS,
    passes_threshold,
    round_half_up,
    score_item,
)

TODAY = "2026-12-25"


def _hist(points_factory, prices, end="2026-12-24"):
    return points_factory(prices, end)


def _strong_history(points_factory, days=89, normal=25000):
    """오늘 이전 89일: 대부분 25,000원, 마지막 6일만 현재가와 같은 15,000원인 강한 특가 이력."""
    prices = [normal] * (days - 6) + [15000] * 6
    return _hist(points_factory, prices, end="2026-12-24")


def test_weights_sum_to_100():
    assert sum(WEIGHTS.values()) == 100 == MAX_SCORE
    assert WEIGHTS == {"price_drop": 40, "trend_stability": 15, "trust": 15, "demand_category": 15, "honesty": 15}
    # 2026-12-27 노출 게이트 80 → 75 완화 (소스·딜이 쌓이면 80으로 되올린다)
    assert PASS_THRESHOLD == 75
    # 배지 '우수 등급' 경계는 게이트 완화와 무관하게 80 유지
    assert VERIFIED_THRESHOLD == 80


def test_strong_deal_scores_90_plus_and_verified(item_factory, points_factory, ):
    item = item_factory(price_krw=15000)
    res = score_item(item, _strong_history(points_factory), today=TODAY)

    assert res.enough_history is True
    assert res.details["history_points"] == 90
    assert res.details["history_days"] == 90
    assert res.details["median"] == 25000
    assert res.details["min"] == 15000
    assert res.factors["price_drop"] == 40          # 24 (≤0.80 중앙값) + 16 (신저가)
    assert res.factors["trend_stability"] == 12     # 10 (최근 7일 0.6배) + 2 (CV≈0.11)
    assert res.factors["trust"] == 12               # 8 + 3 (평점 없음) + 1 (리뷰 정보 없음)
    assert res.factors["demand_category"] == 15     # 10 (C1) + 5 (demand_signal 1.0)
    assert res.factors["honesty"] == 10             # 정가 정보 없음 → 중립
    assert res.total == round_half_up(sum(res.factors.values()))
    assert res.total == 89
    assert res.total >= 85
    assert res.badge == "verified"
    assert passes_threshold(res) is True
    assert "HISTORY_SHORT" not in res.flags


def test_moderate_discount_passes_75_gate_but_stays_conditional(item_factory, points_factory):
    # 평시 25,000 → 이미 며칠 21,000 특가였고 오늘은 22,000 (최저가보다 4.8% 비쌈) → 77점
    item = item_factory(price_krw=22000, demand_signal=None)
    prices = [25000] * 83 + [21000] * 6
    res = score_item(item, _hist(points_factory, prices), today=TODAY)
    assert 75 <= res.total < 80
    assert res.factors["price_drop"] == 28
    assert res.badge == "conditional"            # 배지 경계 80 은 그대로
    assert res.badge_label_ko == "조건 확인 필요"
    assert passes_threshold(res) is True         # 완화된 게이트 75 는 통과
    assert res.total < VERIFIED_THRESHOLD


def test_insufficient_history_is_capped_below_gate_and_flagged(item_factory, points_factory):
    item = item_factory(price_krw=15000)
    history = _hist(points_factory, [25000] * 5, end="2026-12-24")   # 6일/6포인트 → 14일 미만
    res = score_item(item, history, today=TODAY)
    assert res.enough_history is False
    assert "HISTORY_SHORT" in res.flags
    assert res.total <= HISTORY_SHORT_CAP == 69
    assert res.badge != "verified"
    assert passes_threshold(res) is False
    # 이력 부족 상태에서는 A(최저가 대비 할인) 상한이 10점
    assert res.factors["price_drop"] <= 10


def test_history_exactly_at_minimum_is_enough(item_factory, points_factory):
    item = item_factory(price_krw=15000)
    # 14일 창에 7포인트 (격일 관측)
    points = [
        PricePoint(date=f"2026-12-{d:02d}", price=25000.0)
        for d in (12, 14, 16, 18, 20, 22, 24)
    ]
    res = score_item(item, points, today=TODAY)
    assert res.details["history_days"] == MIN_HISTORY_DAYS
    assert res.details["history_points"] >= MIN_HISTORY_POINTS
    assert res.enough_history is True
    assert "HISTORY_SHORT" not in res.flags


def test_no_prior_history_scores_low(item_factory):
    res = score_item(item_factory(price_krw=15000), [], today=TODAY)
    assert res.details["history_days"] == 1 and res.details["history_points"] == 1
    assert res.enough_history is False
    assert "HISTORY_SHORT" in res.flags
    assert res.total < 80


def test_price_drop_thresholds_are_monotonic(item_factory, points_factory):
    """현재가가 이력보다 비쌀수록 price_drop 점수는 내려간다."""
    prices = [25000] * 84
    scores = []
    for price in (15000, 20000, 22500, 24000, 25000, 26000, 30000):
        res = score_item(item_factory(price_krw=price, demand_signal=None), _hist(points_factory, prices), today=TODAY)
        scores.append(res.factors["price_drop"])
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == 40 and scores[-1] == 0


def test_shipping_is_included_in_delivered_price(item_factory, points_factory):
    cheap_free = score_item(item_factory(price_krw=15000, shipping_fee_krw=0), _hist(points_factory, [25000] * 84), today=TODAY)
    cheap_paid = score_item(item_factory(price_krw=19000, shipping_fee_krw=3000), _hist(points_factory, [25000] * 84), today=TODAY)
    assert cheap_paid.details["delivered_price"] == 22000
    assert cheap_paid.factors["price_drop"] < cheap_free.factors["price_drop"]


def test_trend_falling_is_rewarded_and_rising_is_not(item_factory, points_factory):
    falling = score_item(item_factory(price_krw=15000), _strong_history(points_factory), today=TODAY)
    # 상승 추세: 과거 20,000 → 최근 25,000 (현재가도 25,000)
    rising_prices = [20000] * 83 + [25000] * 7
    rising = score_item(item_factory(price_krw=25000, demand_signal=None), _hist(points_factory, rising_prices), today=TODAY)
    assert falling.details["trend_ratio"] < 0.9
    assert rising.details["trend_ratio"] > 1.10
    assert falling.factors["trend_stability"] > rising.factors["trend_stability"]


def test_stability_penalizes_volatility(item_factory, points_factory):
    stable = score_item(item_factory(price_krw=15000), _hist(points_factory, [25000] * 84), today=TODAY)
    volatile_prices = [10000 if i % 2 else 40000 for i in range(84)]
    volatile = score_item(item_factory(price_krw=15000, demand_signal=None), _hist(points_factory, volatile_prices), today=TODAY)
    assert stable.details["cv"] <= 0.05
    assert volatile.details["cv"] > 0.35
    assert stable.factors["trend_stability"] > volatile.factors["trend_stability"]


def test_recent_7_day_average_vs_prior(item_factory, points_factory):
    # 12-01~12-18 = 20,000 / 12-19~12-24 = 18,000 / 오늘(12-25) = 15,000 → 최근 7일 창(12-19~12-25)
    prices = [20000] * 18 + [18000] * 6
    res = score_item(item_factory(price_krw=15000), _hist(points_factory, prices), today=TODAY)
    assert res.details["recent_avg"] == pytest.approx((18000 * 6 + 15000) / 7)
    assert res.details["prior_avg"] == pytest.approx(20000)
    assert res.details["trend_ratio"] == pytest.approx(((18000 * 6 + 15000) / 7) / 20000, rel=1e-3)


def test_trust_factors(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    base = score_item(item_factory(price_krw=15000), hist, today=TODAY)

    official = score_item(item_factory(price_krw=15000, seller_official=True, review_count=150, seller_rating=4.8), hist, today=TODAY)
    assert official.factors["trust"] == 15          # 8 + 5 + 2
    assert base.factors["trust"] == 12

    rated_low = score_item(item_factory(price_krw=15000, seller_rating=3.0, review_count=3), hist, today=TODAY)
    assert rated_low.factors["trust"] == 8 + 1 + 0

    kca = score_item(item_factory(source="kca", price_krw=15000), hist, today=TODAY)
    rss = score_item(item_factory(source="rss", price_krw=15000), hist, today=TODAY)
    unknown = score_item(item_factory(source="unknown", price_krw=15000), hist, today=TODAY)
    assert kca.factors["trust"] == 10 and rss.factors["trust"] == 9 and unknown.factors["trust"] == 4


def test_category_weights_follow_existing_truedeal_priority(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    totals = {
        cat: score_item(item_factory(price_krw=15000, category=cat, demand_signal=None), hist, today=TODAY).factors["demand_category"]
        for cat in ("C1", "C3", "C2", "C4", "OTHER")
    }
    assert CATEGORY_WEIGHTS["C1"] > CATEGORY_WEIGHTS["C3"] > CATEGORY_WEIGHTS["C2"] > CATEGORY_WEIGHTS["C4"] > CATEGORY_WEIGHTS["OTHER"]
    assert totals["C1"] > totals["C3"] > totals["C2"] > totals["C4"] > totals["OTHER"]
    assert totals["C1"] - totals["OTHER"] == pytest.approx(10.0 - 4.8)


def test_demand_signal_and_review_fallback(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    sig_high = score_item(item_factory(price_krw=15000, demand_signal=1.0), hist, today=TODAY)
    sig_low = score_item(item_factory(price_krw=15000, demand_signal=0.0), hist, today=TODAY)
    assert sig_high.factors["demand_category"] == 15
    assert sig_low.factors["demand_category"] == 10

    no_sig_no_reviews = score_item(item_factory(price_krw=15000, demand_signal=None, review_count=None), hist, today=TODAY)
    many_reviews = score_item(item_factory(price_krw=15000, demand_signal=None, review_count=2500), hist, today=TODAY)
    assert no_sig_no_reviews.details["demand_score"] == 2
    assert many_reviews.details["demand_score"] == 5


def test_honest_list_price_vs_inflated_list_price(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    honest = score_item(item_factory(price_krw=20000, list_price_krw=26000), hist, today=TODAY)
    inflated = score_item(item_factory(price_krw=20000, list_price_krw=50000), hist, today=TODAY)

    assert honest.factors["honesty"] == 15
    assert inflated.factors["honesty"] == 2
    assert "LIST_PRICE_INFLATED" in inflated.flags
    assert "LIST_PRICE_INFLATED" not in honest.flags
    assert honest.total > inflated.total


def test_condition_deductions_match_rubric_v1(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    clean = score_item(item_factory(price_krw=15000), hist, today=TODAY)
    card = score_item(item_factory(price_krw=15000, conditions={"card": True}), hist, today=TODAY)
    stacked = score_item(item_factory(price_krw=15000, conditions={"card": True, "membership": True, "hidden_at_checkout": True}), hist, today=TODAY)
    assert card.factors["honesty"] == 10 - 6
    assert stacked.factors["honesty"] == 0                       # 10 - 15 → floor 0
    assert stacked.details["condition_deduction"] == 15
    assert "CONDITIONS_ATTACHED" in stacked.flags and "CONDITIONS_HIDDEN" in stacked.flags
    assert "CONDITIONS_ATTACHED" not in clean.flags
    assert clean.total > card.total > stacked.total


def test_at_or_above_median_flag(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    res = score_item(item_factory(price_krw=25000, demand_signal=None), hist, today=TODAY)
    assert "AT_OR_ABOVE_MEDIAN" in res.flags
    below = score_item(item_factory(price_krw=24000, demand_signal=None), hist, today=TODAY)
    assert "AT_OR_ABOVE_MEDIAN" not in below.flags


def test_today_point_in_history_is_replaced_by_current_price(item_factory, points_factory):
    """호출자가 오늘 포인트를 잘못된 값으로 넘겨도 현재 item 가격으로 대체된다 (중복 계산 없음)."""
    hist = _hist(points_factory, [25000] * 84)
    today_point = PricePoint(date=TODAY, price=999999.0)
    res = score_item(item_factory(price_krw=15000), hist + [today_point], today=TODAY)
    assert res.details["history_points"] == 85
    assert res.details["min"] == 15000


def test_invalid_item_scores_zero(item_factory):
    res = score_item(item_factory(price_krw=0), [], today=TODAY)
    assert res.total == 0
    assert res.badge == "unconfirmed"
    assert "INVALID_ITEM" in res.flags


def test_score_is_bounded_and_deterministic(item_factory, points_factory):
    hist = _hist(points_factory, [25000] * 84)
    a = score_item(item_factory(price_krw=15000, seller_official=True, review_count=500, conditions={"card": True}), hist, today=TODAY)
    b = score_item(item_factory(price_krw=15000, seller_official=True, review_count=500, conditions={"card": True}), hist, today=TODAY)
    assert a.to_dict() == b.to_dict()
    assert 0 <= a.total <= MAX_SCORE
    assert round_half_up(sum(a.factors.values())) == a.total


def test_passes_threshold_accepts_exactly_75():
    assert passes_threshold(75) is True
    assert passes_threshold(74) is False
    assert passes_threshold(79) is True            # 75~79점도 게이트 통과(배지는 conditional)
    assert passes_threshold(75, 75) is True
    assert passes_threshold(75, 76) is False
    # 게이트를 80으로 되올리면 80 통과 / 79 탈락
    assert passes_threshold(80, 80) is True
    assert passes_threshold(79, 80) is False


@pytest.mark.parametrize("price,expect_pass", [(15000, True), (16000, True), (24000, False), (25000, False)])
def test_75_point_gate_examples(item_factory, points_factory, price, expect_pass):
    hist = _hist(points_factory, [25000] * 84)
    res = score_item(item_factory(price_krw=price), hist, today=TODAY)
    assert (res.total >= PASS_THRESHOLD) is expect_pass
    assert passes_threshold(res) is expect_pass


def test_score_details_are_json_safe(item_factory, points_factory):
    import json

    res = score_item(item_factory(price_krw=15000), _strong_history(points_factory), today=TODAY)
    d = res.to_dict()
    json.dumps(d, ensure_ascii=False)  # 직렬화 가능
    assert d["badge"] == "verified"
    assert d["badge_label_ko"] == "우수 등급"
    assert d["badge_label_en"] == "Top grade"
    assert set(d["factors"]) == set(WEIGHTS)
    for v in d["factors"].values():
        assert not (isinstance(v, float) and math.isnan(v))


def test_classify_category_covers_high_conversion_six_goods():
    """고전환 생필품 6종 상품명이 올바른 카테고리(C3·C2)로 분류된다."""
    from truedeal_pipeline.models import classify_category

    for title in ("테크 실내건조 액체세제(2.7L)", "때가 쏙 비트 분말세제(6kg)", "크리넥스 수프림소프트 3겹 화장지(30롤)"):
        assert classify_category(title) == "C3", title
    for title in (
        "미쟝센 퍼펙트 오리지널 세럼 샴푸(680ml)", "바세린 데일리 선크림(50ml)",
        "메디안 치석 치약 오리지널(3개)", "닥터아토 트리플 히알루론 모이스춰 로션(310ml)",
    ):
        assert classify_category(title) == "C2", title


def test_badge_labels_match_board_and_loader_wording():
    """배지 라벨은 KO 보드(P0-A)·로더(P0-A-2)와 같은 '우수 등급' / 'Top grade' 를 쓴다."""
    assert BADGES["verified"] == {"ko": "우수 등급", "en": "Top grade"}
    assert BADGES["conditional"] == {"ko": "조건 확인 필요", "en": "Check Conditions"}
    assert BADGES["unconfirmed"] == {"ko": "표시 할인 미확인", "en": "Discount Not Confirmed"}
