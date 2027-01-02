"""참가격 공공데이터 이력 보관 창 `90일 → 365일` 확장 검증 테스트 (`data/history.json`).

검증 항목
  1. 기본/최대 보관일 = 365 · clamp 30~365 · `PipelineConfig.from_env({})` → 365 · `HistoryStore()` → 365
  2. 365일 창 경계 — `today-364`(365일째, 유지) / `today-365`(366일째, 가지치기) · 400일치 중 35개 제거 후 365개 유지
  3. KCA 참가격 백필 창 — `auto` 백필이 `today-364`까지 거슬러 조사일을 조회(기존 89일 → 364일)
  4. 기존 90일 데이터 무손실 호환
     - `retention_days: 90`으로 저장된 legacy history.json → 365 창으로 로드 시 포인트 손실 0,
       파이프라인 1회 실행 후 `retention_days: 365` · `history_window_days: 365`로 승계 + 포인트 보존
     - 저장소 실데이터 `data/history.json`(200 items · 1065 points · 2026-10-09~2026-12-18) 그대로 보존
  5. `TRUEDEAL_ENABLE_COUPANG_HISTORY` 기본 OFF 유지 (goldbox 이력 코드는 이 패치로 무수정)

실행(패치 적용한 저장소 루트에서): `python -m pytest tests/test_price_history_365d.py -q`
(`tests/` 밖에서 실행할 때는 `TRUEDEAL_REPO_ROOT=<저장소 루트>` 환경변수로 루트를 지정)
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(os.environ.get("TRUEDEAL_REPO_ROOT") or Path(__file__).resolve().parents[1])
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from truedeal_pipeline.config import (  # noqa: E402
    DEFAULT_RETENTION_DAYS,
    MAX_RETENTION_DAYS,
    MIN_RETENTION_DAYS,
    PipelineConfig,
    clamp_retention_days,
)
from truedeal_pipeline.history import HistoryStore, PricePoint  # noqa: E402
from truedeal_pipeline.http_client import FakeHttp, FakeResponse  # noqa: E402
from truedeal_pipeline.models import DealItem  # noqa: E402
from truedeal_pipeline.pipeline import run_pipeline  # noqa: E402

TODAY = date(2026, 12, 31)
NOW = datetime(2026, 12, 31, 3, 0, tzinfo=timezone.utc)   # KST 2026-12-31 12:00


def _item(pid: str = "1308:1", price: float = 10000.0) -> DealItem:
    return DealItem(
        source="kca", source_item_id=pid, title="참가격 테스트 상품", url="https://www.price.go.kr",
        price_krw=price, category="C2", seller="가상마트", observed_at="2026-12-31T12:00:00+09:00",
    )


# ---------------------------------------------------------------------------
# 1. 기본값 365 · clamp 30~365
# ---------------------------------------------------------------------------
def test_defaults_and_clamp_are_365():
    assert DEFAULT_RETENTION_DAYS == 365
    assert MAX_RETENTION_DAYS == 365
    assert MIN_RETENTION_DAYS == 30
    assert PipelineConfig.from_env({}).retention_days == 365
    assert PipelineConfig.from_env({"HISTORY_RETENTION_DAYS": ""}).retention_days == 365
    assert PipelineConfig.from_env({"HISTORY_RETENTION_DAYS": "90"}).retention_days == 90   # 명시값은 존중
    assert PipelineConfig.from_env({"HISTORY_RETENTION_DAYS": "400"}).retention_days == 365  # 상한 365
    assert clamp_retention_days(None) == 365
    assert clamp_retention_days(90) == 90
    assert clamp_retention_days(365) == 365
    assert clamp_retention_days(366) == 365
    assert clamp_retention_days(1000) == 365
    assert HistoryStore().retention_days == 365


# ---------------------------------------------------------------------------
# 2. 365일 이내 유지 · 366일 초과 가지치기
# ---------------------------------------------------------------------------
def test_365_day_window_keeps_within_and_prunes_beyond():
    store = HistoryStore()                      # 기본 365일
    item = _item()
    keep_edge = TODAY - timedelta(days=364)    # 오늘 포함 365일 창의 첫날 (유지)
    drop_edge = TODAY - timedelta(days=365)    # 366일째 (가지치기)
    store.record(item, drop_edge)
    store.record(item, keep_edge)
    store.record(item, TODAY)

    pruned = store.prune(TODAY)
    assert pruned == 1
    assert [p.date for p in store.points(item.id)] == [keep_edge.isoformat(), TODAY.isoformat()]


def test_400_day_seed_prunes_exactly_35_and_keeps_365():
    store = HistoryStore(retention_days=365)
    item = _item("1308:400")
    days = 400
    for i in range(days):
        d = TODAY - timedelta(days=days - 1 - i)
        store.extend([(item.id, PricePoint(date=d.isoformat(), price=12900.0))])
    assert len(store.points(item.id)) == 400

    pruned = store.prune(TODAY)
    pts = store.points(item.id)
    assert pruned == 35                          # 400 - 365
    assert len(pts) == 365
    assert pts[0].date == (TODAY - timedelta(days=364)).isoformat()
    assert pts[-1].date == TODAY.isoformat()


# ---------------------------------------------------------------------------
# 3. KCA 참가격 auto 백필 창 89 → 364
# ---------------------------------------------------------------------------
def test_kca_auto_backfill_window_reaches_364_days_back():
    from truedeal_pipeline.adapters.kca_price import KcaPriceAdapter

    empty_xml = "<response><header><resultCode>00</resultCode></header><body><items></items></body></response>"
    http = FakeHttp([("GET", "https://apis.data.go.kr", FakeResponse(200, text=empty_xml))])
    adapter = KcaPriceAdapter(
        env={"DATA_GO_KR_API_KEY": "unit-test-dummy", "KCA_BACKFILL_SURVEYS": "auto"},
        http=http, now=NOW,
    )
    latest = "20261218"                          # 최근 공개 조사일(금)
    adapter._earlier_survey_days(
        adapter.DEFAULT_BASE_URL, "serviceKey", "dummy", "1308", 50, latest, count=None,
        history_index=None, universe=None,
    )
    asked = {c["params"]["goodInspectDay"] for c in http.calls if c.get("params")}
    assert asked, "백필 조회가 한 건도 없음"
    oldest_asked = min(asked)
    oldest_window_day = TODAY - timedelta(days=364)          # 365일 창의 첫날 (기존 90일 창이면 89일 전)
    asked_date = datetime.strptime(oldest_asked, "%Y%m%d").date()
    assert oldest_window_day <= asked_date < oldest_window_day + timedelta(days=7)
    assert oldest_asked < (TODAY - timedelta(days=350)).strftime("%Y%m%d")   # 기존 89일 창이면 도달 불가


# ---------------------------------------------------------------------------
# 4. 기존 90일 데이터 무손실 호환
# ---------------------------------------------------------------------------
def _write_legacy_90_day_history(path: Path) -> dict:
    """실데이터와 같은 모양의 legacy 파일(retention_days=90 · 격주 조사일 6포인트 × 2상품)."""
    dates = ["2026-10-09", "2026-10-23", "2026-11-06", "2026-11-20", "2026-12-04", "2026-12-18"]
    items = {}
    for pid, base in (("1308:1", 12900), ("1308:2", 14500)):
        pts = [{"date": d, "price": base + i * 100, "shipping": 0} for i, d in enumerate(dates)]
        items[pid] = {"title": "참가격 legacy 상품", "source": "kca", "category": "C2",
                      "first_seen": dates[0], "last_seen": dates[-1], "points": pts}
    doc = {"schema": "truedeal.history.v1", "retention_days": 90,
           "updated_at": "2026-12-18T21:10:00+09:00", "items": items}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def test_legacy_90_day_history_loads_lossless_into_365_window(tmp_path):
    legacy = _write_legacy_90_day_history(tmp_path / "history.json")

    # (a) 저장된 90일 설정을 명시 없이 읽으면 그대로 90 (기존 호출 호환)
    plain = HistoryStore.load(tmp_path / "history.json")
    assert plain.retention_days == 90 and plain.total_points() == 12

    # (b) 365 창으로 읽으면 365로 승계되고 포인트·값이 한 개도 변하지 않는다
    store = HistoryStore.load(tmp_path / "history.json", retention_days=365)
    assert store.retention_days == 365
    assert store.prune(TODAY) == 0
    assert store.item_count() == 2 and store.total_points() == 12
    for pid, entry in legacy["items"].items():
        got = store.to_dict()["items"][pid]["points"]
        assert got == entry["points"]            # 날짜·가격·배송비 순서까지 동일 (무손실)


def test_first_pipeline_run_upgrades_legacy_file_to_365_without_loss(tmp_path):
    legacy = _write_legacy_90_day_history(tmp_path / "history.json")
    result = run_pipeline(tmp_path, env={}, adapters=[], now=NOW, dry_run=False)

    hist_doc = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    deals_doc = json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))
    assert result.retention_days == 365
    assert hist_doc["retention_days"] == 365
    assert deals_doc["history_window_days"] == 365
    assert result.history_items == 2 and result.history_points == 12
    assert result.pruned_points == 0
    for pid, entry in legacy["items"].items():
        assert hist_doc["items"][pid]["points"] == entry["points"]   # 무손실


def test_shipped_90_day_history_json_is_preserved_losslessly(tmp_path):
    """저장소 실데이터 data/history.json(90일 설정으로 생성된 파일)을 365 창으로 1회 실행."""
    real = ROOT / "data" / "history.json"
    raw = json.loads(real.read_text(encoding="utf-8"))
    raw_points = sum(len(e.get("points") or []) for e in raw["items"].values())
    assert raw["retention_days"] == 90            # 기준선(5acd3cb) 실파일은 90일 설정으로 저장돼 있다
    assert raw["items"], "data/history.json 비어 있음"

    out = tmp_path / "out"
    out.mkdir()
    (out / "history.json").write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    res = run_pipeline(out, env={}, adapters=[], now=NOW, dry_run=False)

    hist_doc = json.loads((out / "history.json").read_text(encoding="utf-8"))
    deals_doc = json.loads((out / "deals.json").read_text(encoding="utf-8"))
    assert hist_doc["retention_days"] == 365
    assert deals_doc["history_window_days"] == 365
    assert hist_doc["items"] == raw["items"]      # 아이템·포인트 전건 동일 (무손실)
    assert res.history_items == len(raw["items"])
    assert res.history_points == raw_points
    assert res.pruned_points == 0


# ---------------------------------------------------------------------------
# 5. TRUEDEAL_ENABLE_COUPANG_HISTORY 기본 OFF 유지
# ---------------------------------------------------------------------------
def test_coupang_history_flag_defaults_off_unchanged(monkeypatch):
    from scripts import truedeal_goldbox_sync as gb

    monkeypatch.delenv(gb.HISTORY_ENABLE_ENV, raising=False)
    assert gb.HISTORY_ENABLE_ENV == "TRUEDEAL_ENABLE_COUPANG_HISTORY"
    assert gb.coupang_history_enabled() is False                 # 기본 OFF
    for v in ("0", "true", "TRUE", "yes", "", " 2 "):
        monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, v)
        assert gb.coupang_history_enabled() is False
    monkeypatch.setenv(gb.HISTORY_ENABLE_ENV, " 1 ")
    assert gb.coupang_history_enabled() is True                   # 정확히 1일 때만 ON


def test_goldbox_history_file_is_not_created_by_pipeline(tmp_path):
    """이 패치는 참가격(data/history.json)만 다룬다 — goldbox_history.json은 건드리지 않는다."""
    _write_legacy_90_day_history(tmp_path / "history.json")
    run_pipeline(tmp_path, env={}, adapters=[], now=NOW, dry_run=False)
    assert (tmp_path / "history.json").exists()
    assert not (tmp_path / "goldbox_history.json").exists()
