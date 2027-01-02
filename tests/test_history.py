"""30~365일 롤링 가격 이력 누적·보관 테스트."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from truedeal_pipeline.config import MAX_RETENTION_DAYS, MIN_RETENTION_DAYS, clamp_retention_days
from truedeal_pipeline.history import HistoryFormatError, HistoryStore, PricePoint

TODAY = date(2026, 12, 25)


def _seed_days(store: HistoryStore, item, end: date, days: int, price: float, shipping: float = 0.0) -> None:
    for i in range(days):
        d = end - timedelta(days=days - 1 - i)
        store.record(item, d)


def test_record_adds_point_and_same_day_replaces(item_factory):
    store = HistoryStore()
    item = item_factory(price_krw=15000, shipping_fee_krw=0)
    store.record(item, TODAY)
    store.record(item_factory(price_krw=14000, shipping_fee_krw=500), TODAY)  # 같은 날 재관측

    pts = store.points(item.id)
    assert len(pts) == 1
    assert pts[0].date == "2026-12-25"
    assert pts[0].price == 14000
    assert pts[0].shipping == 500
    assert pts[0].delivered == 14500
    entry = store.items[item.id]
    assert entry["first_seen"] == entry["last_seen"] == "2026-12-25"


def test_points_accumulate_sorted_by_date(item_factory):
    store = HistoryStore()
    item = item_factory()
    store.record(item, date(2026, 12, 23))
    store.record(item, date(2026, 12, 25))
    store.record(item, date(2026, 12, 24))
    assert [p.date for p in store.points(item.id)] == ["2026-12-23", "2026-12-24", "2026-12-25"]


def test_rolling_window_keeps_exactly_90_days(item_factory):
    """120일치를 넣으면 90일 윈도우(오늘 포함 90일)만 남고 30개가 잘린다."""
    store = HistoryStore(retention_days=90)
    item = item_factory()
    _seed_days(store, item, TODAY, 120, price=10000)
    pruned = store.prune(TODAY)

    pts = store.points(item.id)
    assert pruned == 30
    assert len(pts) == 90
    assert pts[0].date == (TODAY - timedelta(days=89)).isoformat()   # 경계 포함
    assert pts[-1].date == TODAY.isoformat()


def test_window_boundary_drops_only_older_than_cutoff(item_factory):
    store = HistoryStore(retention_days=90)
    item = item_factory()
    store.record(item, TODAY - timedelta(days=89))   # 유지
    store.record(item, TODAY - timedelta(days=90))   # 제거
    store.record(item, TODAY)
    assert store.prune(TODAY) == 1
    dates = [p.date for p in store.points(item.id)]
    assert dates == [(TODAY - timedelta(days=89)).isoformat(), TODAY.isoformat()]


def test_configurable_retention_30_days(item_factory):
    store = HistoryStore(retention_days=30)
    item = item_factory()
    _seed_days(store, item, TODAY, 45, price=10000)
    assert store.prune(TODAY) == 15
    pts = store.points(item.id)
    assert len(pts) == 30
    assert pts[0].date == (TODAY - timedelta(days=29)).isoformat()


@pytest.mark.parametrize("raw,expected", [
    (5, 30), (0, 30), (-10, 30), (30, 30), (60, 60), (90, 90), (120, 120), (365, 365), (400, 365), ("45", 45), (None, 365), ("abc", 365),
])
def test_retention_days_is_clamped_to_30_365(raw, expected):
    assert clamp_retention_days(raw) == expected
    assert MIN_RETENTION_DAYS == 30 and MAX_RETENTION_DAYS == 365


def test_item_removed_when_all_points_expire(item_factory):
    store = HistoryStore(retention_days=30)
    old_item = item_factory(source_item_id="old")
    fresh_item = item_factory(source_item_id="fresh")
    store.record(old_item, TODAY - timedelta(days=40))
    store.record(fresh_item, TODAY)
    assert store.prune(TODAY) == 1
    assert old_item.id not in store
    assert fresh_item.id in store


def test_save_and_load_roundtrip(tmp_path, item_factory):
    path = tmp_path / "data" / "history.json"
    store = HistoryStore(retention_days=60)
    item = item_factory(price_krw=12345, shipping_fee_krw=2500)
    _seed_days(store, item, TODAY, 10, price=12345, shipping=2500)
    store.save(path, updated_at="2026-12-25T12:00:00+09:00")

    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["schema"] == "truedeal.history.v1"
    assert doc["retention_days"] == 60
    assert len(doc["items"][item.id]["points"]) == 10
    assert doc["items"][item.id]["points"][-1] == {"date": "2026-12-25", "price": 12345, "shipping": 2500}

    loaded = HistoryStore.load(path)
    assert loaded.retention_days == 60
    assert loaded.points(item.id) == store.points(item.id)
    assert loaded.delivered_series(item.id)[-1] == ("2026-12-25", 14845)


def test_load_missing_file_returns_empty_store(tmp_path):
    store = HistoryStore.load(tmp_path / "nope.json", retention_days=45)
    assert store.item_count() == 0 and store.retention_days == 45


def test_load_corrupt_file_raises_format_error(tmp_path):
    bad = tmp_path / "history.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(HistoryFormatError):
        HistoryStore.load(bad)
    wrong_schema = tmp_path / "history2.json"
    wrong_schema.write_text(json.dumps({"schema": "x", "items": []}), encoding="utf-8")
    with pytest.raises(HistoryFormatError):
        HistoryStore.load(wrong_schema)


def test_prune_ignores_malformed_points(item_factory):
    store = HistoryStore(retention_days=90)
    item = item_factory()
    store.record(item, TODAY)
    store.items[item.id]["points"].insert(0, {"date": "bad", "price": "x"})
    store.items[item.id]["points"].insert(0, {"date": "2026-12-01", "price": 0})
    assert store.prune(TODAY) == 2
    assert len(store.points(item.id)) == 1
