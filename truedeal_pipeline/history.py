"""30~365일 롤링 가격 이력 저장소 (`data/history.json`).

- 상품(딜) ID 별로 하루 1포인트(그날 마지막 관측가)를 누적한다.
- 보관 기간(retention_days, 기본 365일 · 30~365 범위로 보정)을 벗어난 포인트는 prune 에서 제거한다.
- 포인트는 배송비 제외 `price` 와 `shipping` 을 함께 저장하고, 비교에는 `delivered = price + shipping` 을 쓴다.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from .config import clamp_retention_days
from .models import DealItem, clean_number


class HistoryFormatError(ValueError):
    """history.json 이 손상되었거나 스키마와 다를 때. 파이프라인은 이 경우 파일을 덮어쓰지 않고 중단한다."""


def to_date_str(value: date | datetime | str) -> str:
    """date/datetime/'YYYY-MM-DD' → 'YYYY-MM-DD'."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    raise ValueError(f"invalid date: {value!r}")


def _parse_date(value: str) -> date:
    return date.fromisoformat(to_date_str(value))


@dataclass(frozen=True)
class PricePoint:
    date: str          # YYYY-MM-DD (KST 기준 관측일)
    price: float       # 배송비 제외 판매가 (KRW)
    shipping: float = 0.0

    @property
    def delivered(self) -> float:
        return float(self.price) + max(0.0, float(self.shipping or 0.0))

    def to_dict(self) -> dict[str, Any]:
        return {"date": self.date, "price": clean_number(self.price), "shipping": clean_number(self.shipping)}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PricePoint | None":
        try:
            d = to_date_str(raw["date"])
            price = float(raw["price"])
            shipping = float(raw.get("shipping", 0.0) or 0.0)
        except (KeyError, TypeError, ValueError):
            return None
        if price <= 0:
            return None
        return cls(date=d, price=price, shipping=max(0.0, shipping))


class HistoryStore:
    SCHEMA = "truedeal.history.v1"

    def __init__(self, retention_days: int = 365, items: dict[str, dict[str, Any]] | None = None,
                 updated_at: str | None = None):
        self.retention_days = clamp_retention_days(retention_days)
        self.items: dict[str, dict[str, Any]] = items if items is not None else {}
        self.updated_at = updated_at

    # ---- 입출력 ------------------------------------------------------------
    @classmethod
    def load(cls, path: str | os.PathLike, retention_days: int | None = None,
             logger: logging.Logger | None = None) -> "HistoryStore":
        p = Path(path)
        if not p.exists():
            return cls(retention_days=365 if retention_days is None else retention_days)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HistoryFormatError(f"{p}: invalid JSON ({exc})") from exc
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), dict):
            raise HistoryFormatError(f"{p}: expected an object with an 'items' mapping")
        for item_id, entry in doc["items"].items():
            if not isinstance(entry, dict) or not isinstance(entry.get("points", []), list):
                raise HistoryFormatError(f"{p}: invalid history entry for {item_id!r}")
        stored_retention = doc.get("retention_days")
        rd = retention_days if retention_days is not None else (stored_retention or 365)
        if logger is not None and stored_retention is not None:
            try:
                if int(stored_retention) != int(clamp_retention_days(retention_days if retention_days is not None else stored_retention)):
                    logger.info("history retention_days: stored=%s → effective=%s", stored_retention, rd)
            except (TypeError, ValueError):
                pass
        return cls(retention_days=rd, items=doc["items"], updated_at=doc.get("updated_at"))

    def to_dict(self) -> dict[str, Any]:
        items_sorted: dict[str, Any] = {}
        for item_id in sorted(self.items):
            entry = self.items[item_id]
            points = sorted(
                [pt for pt in (PricePoint.from_dict(p) for p in entry.get("points", [])) if pt is not None],
                key=lambda pt: pt.date,
            )
            items_sorted[item_id] = {
                "title": entry.get("title", ""),
                "source": entry.get("source", item_id.split(":", 1)[0]),
                "category": entry.get("category", "OTHER"),
                "first_seen": points[0].date if points else entry.get("first_seen"),
                "last_seen": points[-1].date if points else entry.get("last_seen"),
                "points": [pt.to_dict() for pt in points],
            }
        return {
            "schema": self.SCHEMA,
            "retention_days": self.retention_days,
            "updated_at": self.updated_at,
            "items": items_sorted,
        }

    def save(self, path: str | os.PathLike, updated_at: str | None = None) -> None:
        self.updated_at = updated_at
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, p)

    # ---- 갱신 --------------------------------------------------------------
    def record(self, item: DealItem, observed_date: date | datetime | str) -> PricePoint:
        """그날 관측치를 기록한다. 같은 날짜 포인트가 있으면 최신 값으로 교체한다."""
        ds = to_date_str(observed_date)
        point = PricePoint(date=ds, price=float(item.price_krw), shipping=max(0.0, float(item.shipping_fee_krw or 0.0)))
        entry = self.items.get(item.id)
        if entry is None:
            entry = {"title": item.title, "source": item.source, "category": item.category, "points": []}
            self.items[item.id] = entry
        entry["title"] = item.title
        entry["source"] = item.source
        entry["category"] = item.category
        points = entry.setdefault("points", [])
        replaced = False
        for idx, existing in enumerate(points):
            if isinstance(existing, dict) and str(existing.get("date", ""))[:10] == ds:
                points[idx] = point.to_dict()
                replaced = True
                break
        if not replaced:
            points.append(point.to_dict())
            points.sort(key=lambda p: str(p.get("date", "")))
        entry["first_seen"] = points[0]["date"]
        entry["last_seen"] = points[-1]["date"]
        return point

    def prune(self, today: date | datetime | str) -> int:
        """롤링 윈도우(오늘 포함 retention_days 일) 밖으로 나간 포인트를 제거한다. 제거한 포인트 수를 반환."""
        today_d = _parse_date(to_date_str(today))
        cutoff = (today_d - timedelta(days=self.retention_days - 1)).isoformat()
        removed = 0
        for item_id in list(self.items):
            entry = self.items[item_id]
            raw_points = entry.get("points") or []
            kept: list[dict[str, Any]] = []
            for raw in raw_points:
                pt = PricePoint.from_dict(raw) if isinstance(raw, dict) else None
                if pt is None or pt.date < cutoff:
                    removed += 1
                    continue
                kept.append(pt.to_dict())
            if not kept:
                del self.items[item_id]
                continue
            kept.sort(key=lambda p: p["date"])
            entry["points"] = kept
            entry["first_seen"] = kept[0]["date"]
            entry["last_seen"] = kept[-1]["date"]
        return removed

    # ---- 조회 --------------------------------------------------------------
    def points(self, item_id: str) -> list[PricePoint]:
        entry = self.items.get(item_id)
        if not entry:
            return []
        out = []
        for raw in entry.get("points", []):
            if isinstance(raw, dict):
                pt = PricePoint.from_dict(raw)
                if pt is not None:
                    out.append(pt)
        out.sort(key=lambda pt: pt.date)
        return out

    def delivered_series(self, item_id: str) -> list[tuple[str, float]]:
        return [(pt.date, pt.delivered) for pt in self.points(item_id)]

    def item_count(self) -> int:
        return len(self.items)

    def total_points(self) -> int:
        return sum(len(e.get("points", [])) for e in self.items.values())

    def __contains__(self, item_id: object) -> bool:
        return item_id in self.items

    def extend(self, points_by_id: Iterable[tuple[str, PricePoint]]) -> None:
        """테스트/마이그레이션용 일괄 주입."""
        for item_id, pt in points_by_id:
            entry = self.items.setdefault(item_id, {"title": "", "source": item_id.split(":", 1)[0], "category": "OTHER", "points": []})
            entry["points"] = [p for p in entry["points"] if p.get("date") != pt.date] + [pt.to_dict()]
            entry["points"].sort(key=lambda p: p["date"])
            entry["first_seen"] = entry["points"][0]["date"]
            entry["last_seen"] = entry["points"][-1]["date"]
