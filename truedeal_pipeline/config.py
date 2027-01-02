"""환경변수 → 파이프라인 설정. 키/식별자는 절대 코드에 하드코딩하지 않는다."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Mapping
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

DEFAULT_KEYWORDS: tuple[str, ...] = (
    "유산균", "오메가3", "비타민D", "세탁세제", "화장지", "샴푸", "선크림", "치약",
)

#: 2026-12-31: 참가격 공공데이터(data/history.json) 보관 창 90 → 365일 확장.
DEFAULT_RETENTION_DAYS = 365
MIN_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 365
#: 보드 노출 게이트(점수 ≥ 이 값). 2026-12-27 80 → 75 완화.
#: NOTE(2026-12-27): 지금은 KCA 참가격 단일 소스라 80점 통과 딜이 0건이라 75로 낮춰 첫 딜을 노출한다.
#: 수집 소스·딜이 충분히 쌓이면(네이버·쿠팡 등 가동 후) 80으로 되올린다.
DEFAULT_MIN_SCORE = 75
DEFAULT_USD_KRW = 1400.0
DEFAULT_MAX_KEYWORDS = 3


def parse_keywords(raw: str | None, default: tuple[str, ...] = DEFAULT_KEYWORDS) -> list[str]:
    if not raw:
        return list(default)
    parts = [p.strip() for p in str(raw).replace("\n", ",").split(",")]
    out = [p for p in parts if p]
    return out or list(default)


def clamp_retention_days(days: Any, logger: logging.Logger | None = None) -> int:
    """롤링 보관 기간을 30~365일 범위로 보정한다. 숫자가 아니면 기본 365일."""
    try:
        n = int(days)
    except (TypeError, ValueError):
        if days is not None and logger is not None:
            logger.warning("HISTORY_RETENTION_DAYS=%r is not an integer — using %d", days, DEFAULT_RETENTION_DAYS)
        return DEFAULT_RETENTION_DAYS
    if n < MIN_RETENTION_DAYS:
        if logger is not None:
            logger.warning("HISTORY_RETENTION_DAYS=%d is below %d — clamped", n, MIN_RETENTION_DAYS)
        return MIN_RETENTION_DAYS
    if n > MAX_RETENTION_DAYS:
        if logger is not None:
            logger.warning("HISTORY_RETENTION_DAYS=%d is above %d — clamped", n, MAX_RETENTION_DAYS)
        return MAX_RETENTION_DAYS
    return n


def _float_env(env: Mapping[str, str], key: str, default: float, logger: logging.Logger | None = None) -> float:
    raw = env.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        val = float(str(raw).replace(",", "").strip())
        if val <= 0:
            raise ValueError("must be positive")
        return val
    except ValueError:
        if logger is not None:
            logger.warning("%s=%r is invalid — using %.1f", key, raw, default)
        return default


def _int_env(env: Mapping[str, str], key: str, default: int, logger: logging.Logger | None = None) -> int:
    raw = env.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        if logger is not None:
            logger.warning("%s=%r is invalid — using %d", key, raw, default)
        return default


@dataclass
class PipelineConfig:
    output_dir: str = "data"
    min_score: int = DEFAULT_MIN_SCORE
    retention_days: int = DEFAULT_RETENTION_DAYS
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))
    usd_krw: float = DEFAULT_USD_KRW
    max_keywords: int = DEFAULT_MAX_KEYWORDS
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        output_dir: str | None = None,
        min_score: int | None = None,
        retention_days: int | None = None,
        keywords: list[str] | None = None,
        logger: logging.Logger | None = None,
    ) -> "PipelineConfig":
        env = os.environ if env is None else env
        warnings: list[str] = []
        rd_raw = retention_days if retention_days is not None else env.get("HISTORY_RETENTION_DAYS")
        rd = clamp_retention_days(rd_raw if rd_raw not in (None, "") else DEFAULT_RETENTION_DAYS, logger)
        if rd_raw not in (None, "") and str(rd_raw) != str(rd):
            warnings.append(f"HISTORY_RETENTION_DAYS clamped to {rd}")
        ms = min_score if min_score is not None else _int_env(env, "TRUEDEAL_MIN_SCORE", DEFAULT_MIN_SCORE, logger)
        kw = keywords if keywords is not None else parse_keywords(env.get("TRUEDEAL_KEYWORDS"))
        usd = _float_env(env, "TRUEDEAL_USD_KRW", DEFAULT_USD_KRW, logger)
        max_kw = max(1, _int_env(env, "TRUEDEAL_MAX_KEYWORDS", DEFAULT_MAX_KEYWORDS, logger))
        out = output_dir if output_dir is not None else (env.get("TRUEDEAL_OUTPUT_DIR") or "data")
        return cls(
            output_dir=str(out),
            min_score=max(0, min(100, ms)),
            retention_days=rd,
            keywords=kw,
            usd_krw=usd,
            max_keywords=max_kw,
            warnings=warnings,
        )
