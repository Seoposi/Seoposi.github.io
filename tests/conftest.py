"""테스트 공용 픽스처.

주의: 이 저장소에는 실제 키·더미 키를 하드코딩하지 않는다. 테스트용 자격증명이 필요하면
실행 시점에 `secrets.token_hex()` 로 무작위 생성해 monkeypatch 로만 주입한다.
"""

from __future__ import annotations

import secrets
from datetime import date, timedelta

import pytest

from truedeal_pipeline.history import PricePoint
from truedeal_pipeline.models import DealItem


@pytest.fixture
def cred():
    """실행 시점에만 존재하는 무작위 테스트 자격증명 생성기 (저장소에 값이 남지 않는다)."""
    counter = {"n": 0}

    def _new(nbytes: int = 12) -> str:
        counter["n"] += 1
        return f"unit-test-{secrets.token_hex(nbytes)}-{counter['n']}"

    return _new


@pytest.fixture
def item_factory():
    """강한 특가 기본값을 가진 DealItem 생성기 — 테스트에서 필요한 필드만 덮어쓴다."""

    def _make(**overrides) -> DealItem:
        base = dict(
            source="coupang",
            source_item_id="9001",
            title="프로바이오틱스 60캡슐",
            url="https://example.com/p/9001",
            price_krw=15000.0,
            shipping_fee_krw=0.0,
            list_price_krw=None,
            currency="KRW",
            category="C1",
            seller="쿠팡",
            seller_official=False,
            seller_rating=None,
            review_count=None,
            demand_signal=1.0,
            conditions={},
            observed_at="2026-12-25T12:00:00+09:00",
        )
        base.update(overrides)
        return DealItem(**base)

    return _make


@pytest.fixture
def points_factory():
    """`prices` 를 하루 간격으로 end_date 에서 거꾸로 배치한 PricePoint 리스트."""

    def _make(prices, end_date: str | date, shipping: float = 0.0) -> list[PricePoint]:
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        n = len(prices)
        return [
            PricePoint(
                date=(end - timedelta(days=n - 1 - i)).isoformat(),
                price=float(price),
                shipping=float(shipping),
            )
            for i, price in enumerate(prices)
        ]

    return _make
