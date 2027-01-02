"""파이프라인 오케스트레이션: 수집 → 이력 기록·롤링 → 100점 채점 → 노출 게이트(75점)+ 필터 → JSON 저장."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .adapters import (
    CoupangPartnersAdapter,
    GlobalFeedsAdapter,
    KcaPriceAdapter,
    NaverShoppingAdapter,
)
from .config import KST, PipelineConfig
from .history import HistoryStore
from .models import CATEGORY_NAMES, DealItem
from .rubric import (
    CATEGORY_WEIGHTS,
    MAX_SCORE,
    PASS_THRESHOLD,
    RUBRIC_NAME,
    RUBRIC_VERSION,
    WEIGHTS,
    ScoreResult,
    passes_threshold,
    score_item,
)

DEALS_SCHEMA = "truedeal.deals.v1"

DISCLAIMER_KO = (
    "본 정보는 각 판매처 공개 정보를 수집 시점에 정리한 참고 자료이며, 판매처의 공식 입장이 아닙니다. "
    "가격·재고·쿠폰 조건은 예고 없이 달라질 수 있고, 최종 결제대금은 판매처 결제 화면에서 확인해야 합니다. "
    "점수·배지는 한국소비자원 참가격(price.go.kr) 공공데이터 이력과 정해진 산식으로 계산한 결과입니다. "
    "이 페이지에는 제휴 링크가 포함되어 있으며, 링크를 통한 구매 시 일정액의 수수료를 제공받습니다. 상품 가격에는 영향을 주지 않습니다."
)


def build_adapters(
    env: Mapping[str, str] | None = None,
    *,
    http: Any | None = None,
    logger: logging.Logger | None = None,
    now: datetime | None = None,
    keywords: list[str] | None = None,
    timeout: float | None = None,
) -> list[Any]:
    """4종 어댑터 인스턴스를 만든다 (키 미설정 어댑터는 collect() 시 스스로 skip).

    HTTP 타임아웃 기본값은 25초(`TRUEDEAL_HTTP_TIMEOUT` 로 조정). 공공데이터포털이
    해외 러너에서 10초 안에 핸드셰이크를 못 끝내 ConnectTimeout 으로 죽는 경우가 있어 넉넉히 둔다.
    """
    if timeout is None:
        raw = (env if env is not None else os.environ).get("TRUEDEAL_HTTP_TIMEOUT")
        try:
            timeout = float(str(raw).strip()) if raw not in (None, "") else 25.0
        except ValueError:
            timeout = 25.0
        if timeout <= 0:
            timeout = 25.0
    kwargs = dict(env=env, http=http, logger=logger, now=now, keywords=keywords, timeout=timeout)
    return [
        KcaPriceAdapter(**kwargs),
        NaverShoppingAdapter(**kwargs),
        CoupangPartnersAdapter(**kwargs),
        GlobalFeedsAdapter(**kwargs),
    ]


def build_deal_record(item: DealItem, result: ScoreResult) -> dict[str, Any]:
    """deals.json 에 들어가는 단일 딜 레코드 (DealItem + 100점 채점 결과)."""
    rec = item.to_dict()
    rec["score"] = result.to_dict()
    return rec


@dataclass
class PipelineResult:
    generated_at: str
    output_dir: str
    min_score: int
    retention_days: int
    keywords: list[str]
    collected: int
    unique_items: int
    scored: int
    passed: int
    history_items: int
    history_points: int
    pruned_points: int
    adapter_status: dict[str, dict[str, Any]]
    deals: list[dict[str, Any]] = field(default_factory=list)
    dry_run: bool = False
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "output_dir": self.output_dir,
            "dry_run": self.dry_run,
            "min_score": self.min_score,
            "retention_days": self.retention_days,
            "keywords": list(self.keywords),
            "collected": self.collected,
            "unique_items": self.unique_items,
            "scored": self.scored,
            "passed": self.passed,
            "history": {"items": self.history_items, "points": self.history_points, "pruned_points": self.pruned_points},
            "adapters": self.adapter_status,
            "top_deals": [
                {"id": d["id"], "title": d["title"], "score": d["score"]["total"], "category": d["category"],
                 "delivered_price_krw": d["delivered_price_krw"]}
                for d in self.deals[:10]
            ],
            "warnings": list(self.warnings),
        }


def _atomic_write_json(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run_pipeline(
    output_dir: str | os.PathLike | None = None,
    *,
    env: Mapping[str, str] | None = None,
    adapters: list[Any] | None = None,
    http: Any | None = None,
    now: datetime | None = None,
    keywords: list[str] | None = None,
    min_score: int | None = None,
    retention_days: int | None = None,
    dry_run: bool = False,
    logger: logging.Logger | None = None,
) -> PipelineResult:
    """수집 → 이력 누적 → 채점 → 노출 게이트(기본 75점) 이상 필터 → `deals.json`·`history.json` 저장.

    - 어댑터 하나가 실패해도 나머지로 계속 진행한다.
    - `history.json` 이 손상돼 있으면 HistoryFormatError 를 그대로 올려(파일 덮어쓰기 방지) 중단한다.
    - `dry_run=True` 면 파일을 쓰지 않는다.
    """
    logger = logger or logging.getLogger("truedeal_pipeline")
    env = dict(os.environ if env is None else env)
    config = PipelineConfig.from_env(
        env,
        output_dir=str(output_dir) if output_dir is not None else None,
        min_score=min_score,
        retention_days=retention_days,
        keywords=keywords,
        logger=logger,
    )
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_kst = now_utc.astimezone(KST)
    today = now_kst.date()
    generated_at = now_kst.isoformat(timespec="seconds")

    out = Path(config.output_dir)
    history_path = out / "history.json"
    deals_path = out / "deals.json"

    # 1) 이력 로드 (손상 시 HistoryFormatError → 파일 보존)
    store = HistoryStore.load(history_path, retention_days=config.retention_days, logger=logger)

    # 2) 수집
    if adapters is None:
        adapters = build_adapters(env, http=http, logger=logger, now=now_utc, keywords=config.keywords)

    collected = 0
    items_by_id: dict[str, DealItem] = {}
    history_observations: list[DealItem] = []
    adapter_status: dict[str, dict[str, Any]] = {}

    # 소스별 이력 인덱스 {날짜: {상품 이력 키}} — 어댑터가 주면(auto 백필) 그 날짜에 최신 조사일 상품이
    # 다 들어 있을 때만 다시 받지 않는다.
    history_index: dict[str, dict[str, set[str]]] = {}
    for item_id, entry in store.items.items():
        if not isinstance(entry, dict):
            continue
        src = str(entry.get("source") or str(item_id).split(":", 1)[0])
        by_date = history_index.setdefault(src, {})
        for pt in entry.get("points") or []:
            if isinstance(pt, dict) and pt.get("date"):
                by_date.setdefault(str(pt["date"])[:10], set()).add(str(item_id))

    for adapter in adapters:
        name = getattr(adapter, "name", type(adapter).__name__)
        setattr(adapter, "history_index", {d: set(ids) for d, ids in history_index.get(name, {}).items()})
        items = adapter.collect() or []
        collected += len(items)
        for item in items:
            items_by_id[item.id] = item
        # 어댑터가 과거 조사일 백필 관측치를 따로 내주면(예: KCA goodInspectDay) 날짜별로 이력에 기록한다
        for obs in getattr(adapter, "history_observations", None) or ():
            if isinstance(obs, DealItem) and obs.is_valid():
                history_observations.append(obs)
        adapter_status[name] = dict(getattr(adapter, "status", {"status": "unknown", "reason": "", "items": len(items)}))

    # 3) 이력 기록 + 롤링 정리 — 관측일(observed_at)이 있으면 그 날짜 포인트로 병합한다(없으면 오늘).
    def _observed_date(item: DealItem) -> Any:
        raw = str(getattr(item, "observed_at", "") or "")[:10]
        try:
            return date.fromisoformat(raw) if len(raw) == 10 else today
        except ValueError:
            return today

    for item in history_observations:
        store.record(item, _observed_date(item))
    for item in items_by_id.values():
        store.record(item, _observed_date(item))
    pruned = store.prune(today)

    # 4) 100점 채점
    scored_pairs: list[tuple[DealItem, ScoreResult]] = []
    for item in items_by_id.values():
        result = score_item(item, store.points(item.id), today=today, retention_days=config.retention_days)
        scored_pairs.append((item, result))

    # 5) 노출 게이트(기본 75점) 이상만 필터 (점수 내림차순 → 중앙값 대비 할인 큰 순 → id)
    passed_pairs = [(it, res) for it, res in scored_pairs if passes_threshold(res, config.min_score)]
    passed_pairs.sort(key=lambda pair: (
        -pair[1].total,
        pair[1].details.get("ratio_to_median", 99.0),
        pair[0].id,
    ))
    deals = [build_deal_record(it, res) for it, res in passed_pairs]

    deals_doc: dict[str, Any] = {
        "schema": DEALS_SCHEMA,
        "generated_at": generated_at,
        "rubric": {
            "name": RUBRIC_NAME,
            "version": RUBRIC_VERSION,
            "max_score": MAX_SCORE,
            "pass_threshold": config.min_score,
            "weights": WEIGHTS,
            "category_weights": CATEGORY_WEIGHTS,
            "category_names": CATEGORY_NAMES,
        },
        "history_window_days": config.retention_days,
        "min_score": config.min_score,
        "summary": {
            "collected": collected,
            "unique_items": len(items_by_id),
            "scored": len(scored_pairs),
            "passed": len(deals),
            "history_items": store.item_count(),
            "history_points": store.total_points(),
        },
        "adapters": adapter_status,
        "deals": deals,
        "disclaimer": DISCLAIMER_KO,
    }

    if not dry_run:
        store.save(history_path, updated_at=generated_at)
        _atomic_write_json(deals_path, deals_doc)
        logger.info(
            "wrote %s (%d deals ≥%d) and %s (%d items / %d points, pruned %d)",
            deals_path, len(deals), config.min_score, history_path,
            store.item_count(), store.total_points(), pruned,
        )
    else:
        logger.info(
            "[dry-run] collected=%d unique=%d scored=%d passed=%d (≥%d) — no files written",
            collected, len(items_by_id), len(scored_pairs), len(deals), config.min_score,
        )

    return PipelineResult(
        generated_at=generated_at,
        output_dir=str(out),
        min_score=config.min_score,
        retention_days=config.retention_days,
        keywords=config.keywords,
        collected=collected,
        unique_items=len(items_by_id),
        scored=len(scored_pairs),
        passed=len(deals),
        history_items=store.item_count(),
        history_points=store.total_points(),
        pruned_points=pruned,
        adapter_status=adapter_status,
        deals=deals,
        dry_run=dry_run,
        warnings=list(config.warnings),
    )
