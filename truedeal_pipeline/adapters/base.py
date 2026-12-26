"""어댑터 공통 기반 — 환경변수 미설정/네트워크 오류 시 예외 없이 경고 로그 + 빈 결과(안전 폴백)."""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Mapping

from ..config import KST, parse_keywords
from ..http_client import RequestsHttpClient
from ..models import DealItem


class BaseAdapter(ABC):
    """모든 수집 어댑터의 부모.

    하위 클래스는 `name`, `required_env()`(또는 `is_configured()`), `_collect()` 를 구현한다.
    `collect()` 는 절대 예외를 밖으로 던지지 않는다.
    """

    name: str = "base"
    #: 공식 API/피드 기준 신뢰 등급은 rubric.SOURCE_TRUST 에서 source 별로 관리한다.

    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        *,
        http: Any | None = None,
        logger: logging.Logger | None = None,
        timeout: float = 10.0,
        now: datetime | None = None,
        keywords: list[str] | None = None,
    ):
        self.env: dict[str, str] = dict(os.environ if env is None else env)
        self.http = http if http is not None else RequestsHttpClient(timeout)
        self.logger = logger or logging.getLogger("truedeal_pipeline")
        self.timeout = timeout
        self._now = now
        self.keywords: list[str] = keywords if keywords is not None else parse_keywords(self.env.get("TRUEDEAL_KEYWORDS"))
        self.status: dict[str, Any] = {"status": "pending", "reason": "", "items": 0}

    # ---- 시간 -------------------------------------------------------------
    @property
    def now(self) -> datetime:
        return self._now or datetime.now(timezone.utc)

    def observed_at(self) -> str:
        return self.now.astimezone(KST).isoformat(timespec="seconds")

    # ---- 설정 확인 ---------------------------------------------------------
    def required_env(self) -> tuple[str, ...]:
        return ()

    def missing_env(self) -> list[str]:
        return [k for k in self.required_env() if not (self.env.get(k) or "").strip()]

    def is_configured(self) -> bool:
        return not self.missing_env()

    def skip_reason(self) -> str:
        missing = self.missing_env()
        return "missing env: " + ", ".join(missing) if missing else "not configured"

    # ---- 수집 --------------------------------------------------------------
    def collect(self) -> list[DealItem]:
        """안전 폴백을 포함한 수집 진입점. 실패해도 빈 리스트를 반환한다."""
        try:
            if not self.is_configured():
                reason = self.skip_reason()
                self.status = {"status": "skipped", "reason": reason, "items": 0}
                self.logger.warning("[%s] skipped — %s (safe fallback: empty result)", self.name, reason)
                return []
            raw_items = self._collect() or []
            valid: list[DealItem] = []
            seen_ids: set[str] = set()
            for item in raw_items:
                if isinstance(item, DealItem) and item.is_valid() and item.id not in seen_ids:
                    seen_ids.add(item.id)
                    valid.append(item)
            dropped = len(raw_items) - len(valid)
            reason = f"dropped {dropped} invalid/duplicate item(s)" if dropped else ""
            self.status = {"status": "ok", "reason": reason, "items": len(valid)}
            self.logger.info("[%s] collected %d item(s)%s", self.name, len(valid), f" ({reason})" if reason else "")
            return valid
        except Exception as exc:  # noqa: BLE001 — 어떤 오류도 파이프라인을 죽이지 않는다
            self.status = {"status": "error", "reason": f"{type(exc).__name__}: {exc}", "items": 0}
            self.logger.warning("[%s] failed — %s: %s (safe fallback: empty result)", self.name, type(exc).__name__, exc)
            return []

    @abstractmethod
    def _collect(self) -> list[DealItem]:
        ...

    # ---- 공통 헬퍼 ---------------------------------------------------------
    def _max_keywords(self, env_key: str, default: int = 3) -> int:
        try:
            n = int(self.env.get(env_key) or default)
        except ValueError:
            n = default
        return max(1, n)

    def _env_int(self, key: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
        try:
            n = int(self.env.get(key) or default)
        except ValueError:
            n = default
        if lo is not None:
            n = max(lo, n)
        if hi is not None:
            n = min(hi, n)
        return n

    def _env_float(self, key: str, default: float) -> float:
        try:
            v = float(self.env.get(key) or default)
            return v if v > 0 else default
        except ValueError:
            return default


def require_ok(response: Any, label: str) -> Any:
    """HTTP 상태가 200이 아니면 예외 → BaseAdapter.collect 가 안전 폴백한다."""
    status = getattr(response, "status_code", 0)
    if status != 200:
        body = (getattr(response, "text", "") or "")[:200]
        raise RuntimeError(f"{label} HTTP {status}: {body}")
    return response
