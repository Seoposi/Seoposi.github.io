"""TrueDeal Radar — 자동 수집 파이프라인 (공식 API/RSS → 365일 이력 → 100점 루브릭 → 노출 게이트(75점)+ 필터)."""

__version__ = "1.0.0"

from .models import DealItem, CATEGORY_NAMES, classify_category  # noqa: F401
from .rubric import RUBRIC_NAME, RUBRIC_VERSION, PASS_THRESHOLD, VERIFIED_THRESHOLD, score_item  # noqa: F401

__all__ = [
    "__version__",
    "DealItem",
    "CATEGORY_NAMES",
    "classify_category",
    "RUBRIC_NAME",
    "RUBRIC_VERSION",
    "PASS_THRESHOLD",
    "VERIFIED_THRESHOLD",
    "score_item",
]
