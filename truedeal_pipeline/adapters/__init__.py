"""수집 어댑터 4종 — ① 한국소비자원 참가격 ② 네이버 쇼핑 ③ 쿠팡 파트너스 ④ 해외(eBay/AliExpress/RSS)."""

from .base import BaseAdapter  # noqa: F401
from .kca_price import KcaPriceAdapter  # noqa: F401
from .naver_shopping import NaverShoppingAdapter  # noqa: F401
from .coupang_partners import CoupangPartnersAdapter  # noqa: F401
from .global_feeds import GlobalFeedsAdapter  # noqa: F401

__all__ = [
    "BaseAdapter",
    "KcaPriceAdapter",
    "NaverShoppingAdapter",
    "CoupangPartnersAdapter",
    "GlobalFeedsAdapter",
]
