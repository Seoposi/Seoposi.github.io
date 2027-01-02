#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""라이브 골드박스(data/truedeal_goldbox.json) 스모크 테스트 — 수량 가변 허용.

배경
  data/truedeal_goldbox.json 은 쿠팡 자동 동기화(chore(truedeal): auto-sync coupang offers)로
  상품 수(149 -> 153 -> ...)·상품명·가격이 매번 바뀐다. 고정 149종 회귀 스냅샷은
  tests/test_unit_badge_v2.py 가 tests/fixtures/truedeal_goldbox_149_2e421c7.json 고정 픽스처로
  검증하고, 이 파일은 "지금 저장소에 들어 있는 실데이터"의 불변성·오표기 방지 계약만 본다.

원칙
  - 상품 수·상품 ID·특정 상품명을 하드코딩하지 않는다(어떤 수량이 와도 통과).
  - 오표기 방지: 파일에 저장된 unit_badge / unit_price_krw / unit_basis 가
    unit_badge_parser_v2(= v2.1.0)의 현재 판정 결과와 1건도 어긋나지 않아야 한다
    (구버전 v1 이 붙인 '키친타월 매당'·'핫팩 100g당' 같은 legacy 오표기 잔존 금지).
  - 배지 부착 항목은 high 신뢰도 + 공식 재계산 일치, 미부착 항목은 null_reason 이 enum 안.

v2.1 통합(2026-12-31) — known-legacy 예외 1건
  2113b37 파일은 v2.0.0 파서가 쓴 저장값을 그대로 들고 있다. rk-8703221845
  ("매직캔 휴지통 27리터 … 리필 봉투")의 '100ml당 55.6원' 은 v2.0.0 이 휴지통 용량 27리터를
  액체 부피로 오인한 오표기다. v2.1.0 은 이 상품을 non_liquid_container_volume 으로 차단(배지 None)
  하므로, 다음 자동 동기화가 파일을 다시 쓰기 전까지는 저장값과 파서 판정이 이 1건에서만 다르다.
  아래 KNOWN_LEGACY_PRE_V21 에 상품명·저장값·사유·패턴을 정확히 고정해 그 1건만 허용하며,
  동기화 후 저장값이 None 으로 승계되면 예외 사용 건수는 0 이 된다(두 상태 모두 통과).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PKG_DIR = HERE.parent
SCRIPTS_DIR = PKG_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import unit_badge_parser_v2 as v2  # noqa: E402

LIVE = PKG_DIR / "data" / "truedeal_goldbox.json"
REQUIRED_ITEM_KEYS = ("item_id", "name", "price_krw", "category", "product_category", "url")
RESULT_KEYS = {
    "unit_badge", "unit_type", "unit_price_krw", "total_count", "unit_qty",
    "unit_base", "confidence", "null_reason", "matched_pattern",
}
UNIT_FIELDS = ("unit_badge", "unit_price_krw", "unit_basis")
NULL_UNIT_FIELDS = {"unit_badge": None, "unit_price_krw": None, "unit_basis": None}

# v2.1 통합 전 v2.0.0 이 파일에 저장한 구 오표기 1건(다음 자동 동기화 전까지 유효한 예외).
# 항목이 파일에서 사라지면(상품 교체) 예외도 함께 필요 없어진다.
KNOWN_LEGACY_PRE_V21 = {
    "rk-8703221845": {
        "name_contains": "매직캔 휴지통 27리터",
        "stored": {"unit_badge": "100ml당 55.6원", "unit_price_krw": 55.6, "unit_basis": "100ml"},
        "pattern": "NON_LIQUID_CONTAINER|27리터",
    },
}


@pytest.fixture(scope="module")
def live_doc():
    assert LIVE.exists(), f"live goldbox file missing: {LIVE}"
    doc = json.loads(LIVE.read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def _items(doc):
    items = doc.get("items")
    assert isinstance(items, list) and items, "items must be a non-empty list"
    return items


def _parse(it):
    return v2.parse_unit_badge(
        str(it.get("name") or ""), it.get("price_krw") or 0,
        str(it.get("category") or ""), str(it.get("product_category") or ""),
    )


def _stored(it):
    return {k: it.get(k) for k in UNIT_FIELDS}


def _is_known_legacy_exception(it, stored, legacy, res):
    """저장값 != v2.1 판정 1건이 '다음 동기화 전 known-legacy' 인지 정확히 대조한다."""
    spec = KNOWN_LEGACY_PRE_V21.get(it.get("item_id"))
    if spec is None:
        return False
    assert spec["name_contains"] in it["name"], f"known-legacy 상품명 불일치: {it['name']!r}"
    assert stored == spec["stored"], f"known-legacy 저장값 불일치: {stored}"
    assert legacy == NULL_UNIT_FIELDS, legacy
    assert res["null_reason"] == "non_liquid_container_volume", res
    assert res["matched_pattern"] == spec["pattern"], res
    return True


def test_live_goldbox_schema_and_variable_count(live_doc):
    """수량 가변 허용: 고정 개수 기대 없이 스키마·필수 키·ID 유일성·요약 정합만 본다."""
    assert live_doc.get("schema") == "truedeal.goldbox.v1"
    items = _items(live_doc)
    # 하한만 방어(빈 파일·잘린 동기화 방지). 149/153 같은 고정값 기대 금지.
    assert len(items) >= 50, f"goldbox item count suspiciously small: {len(items)}"
    ids = [it.get("item_id") for it in items]
    assert len(ids) == len(set(ids)), "duplicate item_id in live goldbox"
    for it in items:
        for k in REQUIRED_ITEM_KEYS:
            assert k in it, f"missing key {k}: {it.get('item_id')}"
        assert isinstance(it["item_id"], str) and it["item_id"]
        assert isinstance(it["name"], str) and it["name"].strip()
        assert isinstance(it["price_krw"], (int, float)) and it["price_krw"] > 0
        assert isinstance(it["url"], str) and it["url"].startswith("https://")
    summary = live_doc.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("total"), int):
        assert summary["total"] == len(items), "summary.total must equal len(items)"
    assert isinstance(live_doc.get("generated_at"), str)
    datetime.fromisoformat(live_doc["generated_at"])  # ISO-8601 파싱 가능


def test_live_goldbox_disclosure_and_affiliate_block_present(live_doc):
    disc = live_doc.get("disclosure")
    assert isinstance(disc, dict) and "쿠팡 파트너스" in str(disc.get("required", ""))
    assert isinstance(live_doc.get("affiliate"), dict) and live_doc["affiliate"]


def test_live_goldbox_stored_unit_fields_match_parser_v2(live_doc):
    """오표기 방지: 저장된 unit_* 3필드 == v2.1 현재 판정(legacy_compatible_fields).

    유일한 허용 불일치는 KNOWN_LEGACY_PRE_V21 에 정확히 고정된 '동기화 전 구 저장값 1건'뿐이다.
    """
    legacy_pending = []
    for it in _items(live_doc):
        res = _parse(it)
        legacy = v2.legacy_compatible_fields(res)
        stored = _stored(it)
        if stored == legacy:
            continue
        assert _is_known_legacy_exception(it, stored, legacy, res), (
            f"{it.get('item_id')} {it.get('name')!r}: stored={stored} vs parser_v21={legacy} res={res}"
        )
        legacy_pending.append(it["item_id"])
    assert len(legacy_pending) <= len(KNOWN_LEGACY_PRE_V21), legacy_pending


def test_live_goldbox_parser_is_v2_1():
    """통합된 파서가 v2.1.0 이고 새 차단 사유가 NULL_REASONS 에 있는지 고정한다."""
    assert v2.PARSER_VERSION == "2.1.0"
    assert "non_liquid_container_volume" in v2.NULL_REASONS


def test_live_goldbox_v21_known_legacy_migration_state(live_doc):
    """rk-8703221845(휴지통 27리터)의 v2.1 차단 상태를 동기화 전·후 두 상태 모두에서 고정한다.

    - 파서: 이 상품이 파일에 남아 있는 한 절대 '100ml당 …원' 배지를 받지 않는다
      (배지 None · null_reason non_liquid_container_volume · NON_LIQUID_CONTAINER|27리터).
    - 저장값: 아직 v2.0.0 저장값(100ml당 55.6원)이면 '동기화 대기 1건', 이미 None 으로
      다시 쓰였으면 승계 완료다. 그 밖의 값이면 실패.
    """
    for it in _items(live_doc):
        spec = KNOWN_LEGACY_PRE_V21.get(it.get("item_id"))
        if spec is None:
            continue
        assert spec["name_contains"] in it["name"], it["name"]
        res = _parse(it)
        assert res["unit_badge"] is None, res
        assert res["null_reason"] == "non_liquid_container_volume", res
        assert res["matched_pattern"] == spec["pattern"], res
        assert _stored(it) in (spec["stored"], NULL_UNIT_FIELDS), _stored(it)


def test_live_goldbox_badge_invariants(live_doc):
    """배지 부착 항목은 high 신뢰도·공식 재계산 일치, 미부착 항목은 null_reason 이 enum 안."""
    for it in _items(live_doc):
        res = _parse(it)
        assert set(res.keys()) == RESULT_KEYS
        if res["unit_badge"]:
            assert res["confidence"] == "high", res
            assert res["unit_badge"].endswith("원"), res
            assert isinstance(res["unit_qty"], (int, float)) and res["unit_qty"] > 0, res
            if res["unit_type"] == "per_count":
                raw = it["price_krw"] / res["unit_qty"]
            else:
                raw = it["price_krw"] * 100.0 / res["unit_qty"]
            want = int(raw + 0.5) if raw >= 100 else round(raw, 1)
            assert res["unit_price_krw"] == want, f"{it['name']}: raw={raw}, {res}"
        else:
            assert res["null_reason"] in v2.NULL_REASONS, res
            assert res["unit_price_krw"] is None and res["confidence"] is None, res
            assert res["unit_qty"] is None and res["unit_type"] is None, res
