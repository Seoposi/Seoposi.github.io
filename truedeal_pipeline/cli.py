"""CLI: `python -m truedeal_pipeline [--output-dir data] [--dry-run]`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Sequence

from .history import HistoryFormatError
from .pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="truedeal_pipeline",
        description="TrueDeal Radar — 공식 API/RSS 수집 → 365일 가격 이력 → 100점 루브릭 → 노출 게이트(기본 75점)+ deals.json",
    )
    parser.add_argument("--output-dir", default=None, help="data 폴더 (기본: env TRUEDEAL_OUTPUT_DIR 또는 'data')")
    parser.add_argument("--min-score", type=int, default=None, help="deals.json 노출 게이트 점수 (기본 75, 2026-12-27 80→75 완화)")
    parser.add_argument("--retention-days", type=int, default=None, help="이력 롤링 보관 일수 30~365 (기본 365)")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    parser.add_argument("-v", "--verbose", action="store_true", help="상세 로그")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    logger = logging.getLogger("truedeal_pipeline")
    try:
        result = run_pipeline(
            output_dir=args.output_dir,
            min_score=args.min_score,
            retention_days=args.retention_days,
            dry_run=args.dry_run,
            logger=logger,
        )
    except HistoryFormatError as exc:
        logger.error("history.json is unreadable — aborting without overwriting files: %s", exc)
        return 2
    except OSError as exc:
        logger.error("I/O error — %s", exc)
        return 1
    print(json.dumps(result.summary(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
