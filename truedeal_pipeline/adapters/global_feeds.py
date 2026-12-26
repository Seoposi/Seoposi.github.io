"""④ 해외 소스 어댑터 — eBay 공식 Browse API · AliExpress 공식 Affiliate API · 공식 RSS/Atom 피드.

셋 중 하나라도 설정되면 동작하고, 아무것도 없으면 경고 로그 + 빈 결과(안전 폴백)다.

- eBay: `EBAY_APP_ID`(또는 `EBAY_CLIENT_ID`) + `EBAY_CLIENT_SECRET`(또는 `EBAY_CERT_ID`)
  → OAuth client_credentials 토큰 → GET https://api.ebay.com/buy/browse/v1/item_summary/search
- AliExpress: `ALIEXPRESS_APP_KEY` + `ALIEXPRESS_APP_SECRET` (+ 선택 `ALIEXPRESS_TRACKING_ID`)
  → POST https://api.taobao.com/router/rest (method=aliexpress.affiliate.product.query, TOP MD5 서명)
- 공식 RSS: `GLOBAL_RSS_URLS` (쉼표 구분 URL 목록, 키 불필요) → RSS 2.0 `<item>` / Atom `<entry>` 파싱.

환율: `TRUEDEAL_USD_KRW` (기본 1400, 고정 가정값). USD 외 통화는 건너뛴다.
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any

from ..models import DealItem, classify_category, to_float
from .base import BaseAdapter, require_ok
from .xml_utils import local_name

EBAY_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
EBAY_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
EBAY_SCOPE = "https://api.ebay.com/oauth/api_scope"

ALIEXPRESS_ENDPOINT = "https://api.taobao.com/router/rest"
ALIEXPRESS_METHOD = "aliexpress.affiliate.product.query"

_KRW_RE = re.compile(r"(?:₩|KRW)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*원")
_USD_RE = re.compile(r"(?:\$|USD)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*USD")


def build_aliexpress_sign(params: dict[str, Any], app_secret: str) -> str:
    """TOP MD5 서명: md5(secret + key1value1key2value2…(키 ASCII 정렬) + secret).upper()."""
    items = sorted((str(k), str(v)) for k, v in params.items() if k != "sign" and v is not None)
    joined = "".join(f"{k}{v}" for k, v in items)
    return hashlib.md5(f"{app_secret}{joined}{app_secret}".encode("utf-8")).hexdigest().upper()


def convert_to_krw(value: float | None, currency: str | None, usd_krw: float) -> float | None:
    """KRW 는 그대로, USD 는 고정 환율로 환산. 그 외 통화는 None."""
    if value is None:
        return None
    cur = (currency or "KRW").upper()
    if cur in ("KRW", "원"):
        return float(value)
    if cur in ("USD", "US$", "$"):
        return round(float(value) * usd_krw, 2)
    return None


def extract_price_from_text(text: str, default_currency: str = "KRW") -> tuple[float | None, str | None]:
    """설명문에서 가격을 찾는다: '₩12,345' · '12,345원' · '$19.99' · '19.99 USD'."""
    if not text:
        return None, None
    m = _KRW_RE.search(text)
    if m:
        raw = m.group(1) or m.group(2)
        return to_float(raw), "KRW"
    m = _USD_RE.search(text)
    if m:
        raw = m.group(1) or m.group(2)
        return to_float(raw), "USD"
    return None, None


def parse_ratio_rating(raw: Any) -> float | None:
    """'4.8' · '4.8/5' · '97.5%' → 5점 만점 평점."""
    if raw is None:
        return None
    s = str(raw).strip()
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return None
    val = float(m.group(0))
    if "%" in s or val > 5.0:
        if val > 100.0:
            return None
        return round(min(5.0, val / 20.0), 2)
    return round(val, 2)


def orders_to_signal(orders: Any) -> float | None:
    """누적 주문수 → 0..1 수요 신호 (log10 정규화: 10건≈0.25, 1,000건≈0.75, 10,000건≈1.0)."""
    try:
        n = int(float(orders))
    except (TypeError, ValueError):
        return None
    if n < 0:
        return None
    return round(min(1.0, math.log10(n + 1) / 4.0), 3)


class GlobalFeedsAdapter(BaseAdapter):
    name = "global"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.usd_krw = self._env_float("TRUEDEAL_USD_KRW", 1400.0)

    # ---- 설정 -------------------------------------------------------------
    def _ebay_credentials(self) -> tuple[str, str] | None:
        client_id = (self.env.get("EBAY_CLIENT_ID") or self.env.get("EBAY_APP_ID") or "").strip()
        client_secret = (self.env.get("EBAY_CLIENT_SECRET") or self.env.get("EBAY_CERT_ID") or "").strip()
        if client_id and client_secret:
            return client_id, client_secret
        return None

    def _aliexpress_credentials(self) -> tuple[str, str] | None:
        key = (self.env.get("ALIEXPRESS_APP_KEY") or "").strip()
        secret = (self.env.get("ALIEXPRESS_APP_SECRET") or "").strip()
        if key and secret:
            return key, secret
        return None

    def _rss_urls(self) -> list[str]:
        raw = self.env.get("GLOBAL_RSS_URLS") or ""
        return [u.strip() for u in raw.replace("\n", ",").split(",") if u.strip()]

    def is_configured(self) -> bool:
        return bool(self._ebay_credentials() or self._aliexpress_credentials() or self._rss_urls())

    def skip_reason(self) -> str:
        return "missing env: EBAY_APP_ID/EBAY_CLIENT_SECRET or ALIEXPRESS_APP_KEY/ALIEXPRESS_APP_SECRET or GLOBAL_RSS_URLS"

    # ---- 수집 -------------------------------------------------------------
    def _collect(self) -> list[DealItem]:
        items: list[DealItem] = []
        errors: list[str] = []

        if self._ebay_credentials():
            try:
                items.extend(self._collect_ebay())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"ebay: {type(exc).__name__}: {exc}")
                self.logger.warning("[global] ebay failed — %s: %s", type(exc).__name__, exc)

        if self._aliexpress_credentials():
            try:
                items.extend(self._collect_aliexpress())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"aliexpress: {type(exc).__name__}: {exc}")
                self.logger.warning("[global] aliexpress failed — %s: %s", type(exc).__name__, exc)

        for url in self._rss_urls():
            try:
                items.extend(self._collect_rss(url))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"rss({url}): {type(exc).__name__}: {exc}")
                self.logger.warning("[global] rss %s failed — %s: %s", url, type(exc).__name__, exc)

        if errors and not items:
            raise RuntimeError("; ".join(errors))
        return items

    # ---- eBay -------------------------------------------------------------
    def _collect_ebay(self) -> list[DealItem]:
        creds = self._ebay_credentials()
        assert creds is not None
        client_id, client_secret = creds
        basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        token_resp = self.http.post(
            self.env.get("EBAY_TOKEN_URL") or EBAY_TOKEN_URL,
            headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "scope": EBAY_SCOPE},
            timeout=self.timeout,
        )
        require_ok(token_resp, "eBay token")
        token = (token_resp.json() or {}).get("access_token")
        if not token:
            raise RuntimeError("eBay token response has no access_token")

        search_url = self.env.get("EBAY_SEARCH_URL") or EBAY_SEARCH_URL
        marketplace = self.env.get("EBAY_MARKETPLACE_ID") or "EBAY_US"
        limit = self._env_int("EBAY_LIMIT", 10, lo=1, hi=200)
        max_kw = self._env_int("EBAY_MAX_KEYWORDS", 2, lo=1, hi=20)

        items: list[DealItem] = []
        errors: list[str] = []
        for keyword in self.keywords[:max_kw]:
            try:
                resp = self.http.get(
                    search_url,
                    params={"q": keyword, "limit": limit},
                    headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": marketplace},
                    timeout=self.timeout,
                )
                require_ok(resp, f"eBay search ({keyword})")
                items.extend(self.parse_ebay_payload(resp.json() or {}))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{keyword}: {type(exc).__name__}: {exc}")
                self.logger.warning("[global] ebay keyword=%r failed — %s", keyword, exc)
        if errors and not items:
            raise RuntimeError("; ".join(errors))
        return items

    def parse_ebay_payload(self, payload: dict[str, Any]) -> list[DealItem]:
        out: list[DealItem] = []
        for raw in payload.get("itemSummaries") or []:
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("itemId") or "").strip()
            title = str(raw.get("title") or "").strip()
            price_obj = raw.get("price") or {}
            price_krw = convert_to_krw(to_float(price_obj.get("value")), price_obj.get("currency") or "USD", self.usd_krw)
            if not item_id or not title or price_krw is None or price_krw <= 0:
                continue
            shipping_krw = 0.0
            opts = raw.get("shippingOptions") or []
            if opts and isinstance(opts[0], dict):
                cost = opts[0].get("shippingCost") or {}
                conv = convert_to_krw(to_float(cost.get("value")), cost.get("currency") or price_obj.get("currency") or "USD", self.usd_krw)
                if conv is not None and conv > 0:
                    shipping_krw = conv
            seller = raw.get("seller") or {}
            feedback_pct = to_float(seller.get("feedbackPercentage"))
            rating = round(feedback_pct / 20.0, 2) if feedback_pct is not None else None
            out.append(
                DealItem(
                    source="ebay",
                    source_item_id=item_id,
                    title=title,
                    url=str(raw.get("itemWebUrl") or ""),
                    price_krw=price_krw,
                    shipping_fee_krw=shipping_krw,
                    list_price_krw=None,
                    currency=str(price_obj.get("currency") or "USD"),
                    category=classify_category(title),
                    seller=str(seller.get("username") or "eBay seller"),
                    seller_official=False,
                    seller_rating=rating,
                    review_count=None,
                    demand_signal=None,
                    observed_at=self.observed_at(),
                )
            )
        return out

    # ---- AliExpress -------------------------------------------------------
    def _collect_aliexpress(self) -> list[DealItem]:
        creds = self._aliexpress_credentials()
        assert creds is not None
        app_key, app_secret = creds
        endpoint = self.env.get("ALIEXPRESS_ENDPOINT") or ALIEXPRESS_ENDPOINT
        page_size = self._env_int("ALIEXPRESS_PAGE_SIZE", 10, lo=1, hi=50)
        max_kw = self._env_int("ALIEXPRESS_MAX_KEYWORDS", 2, lo=1, hi=20)

        items: list[DealItem] = []
        errors: list[str] = []
        for keyword in self.keywords[:max_kw]:
            try:
                timestamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
                params: dict[str, Any] = {
                    "method": ALIEXPRESS_METHOD,
                    "app_key": app_key,
                    "sign_method": "md5",
                    "timestamp": timestamp,
                    "format": "json",
                    "v": "2.0",
                    "keywords": keyword,
                    "page_size": page_size,
                    "target_currency": "USD",
                    "target_language": "EN",
                    "ship_to_country": self.env.get("ALIEXPRESS_SHIP_TO") or "KR",
                }
                tracking_id = (self.env.get("ALIEXPRESS_TRACKING_ID") or "").strip()
                if tracking_id:
                    params["tracking_id"] = tracking_id
                params["sign"] = build_aliexpress_sign(params, app_secret)
                resp = self.http.post(
                    endpoint,
                    headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"},
                    data=urllib.parse.urlencode(params),
                    timeout=self.timeout,
                )
                require_ok(resp, f"AliExpress ({keyword})")
                items.extend(self.parse_aliexpress_payload(resp.json() or {}))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{keyword}: {type(exc).__name__}: {exc}")
                self.logger.warning("[global] aliexpress keyword=%r failed — %s", keyword, exc)
        if errors and not items:
            raise RuntimeError("; ".join(errors))
        return items

    def parse_aliexpress_payload(self, payload: dict[str, Any]) -> list[DealItem]:
        node = payload.get("aliexpress_affiliate_product_query_response") or {}
        result = node.get("result") or ((node.get("resp_result") or {}).get("result")) or {}
        products_node = result.get("products") if isinstance(result, dict) else None
        if isinstance(products_node, dict):
            products = products_node.get("product") or []
        elif isinstance(products_node, list):
            products = products_node
        else:
            products = []
        if isinstance(products, dict):
            products = [products]

        out: list[DealItem] = []
        for raw in products:
            if not isinstance(raw, dict):
                continue
            pid = str(raw.get("product_id") or "").strip()
            title = str(raw.get("product_title") or "").strip()
            sale_cur = raw.get("target_sale_price_currency") or "USD"
            price_krw = convert_to_krw(to_float(raw.get("target_sale_price")), sale_cur, self.usd_krw)
            if not pid or not title or price_krw is None or price_krw <= 0:
                continue
            orig_cur = raw.get("target_original_price_currency") or sale_cur
            orig_krw = convert_to_krw(to_float(raw.get("target_original_price")), orig_cur, self.usd_krw)
            list_price = orig_krw if (orig_krw is not None and orig_krw > price_krw) else None
            out.append(
                DealItem(
                    source="aliexpress",
                    source_item_id=pid,
                    title=title,
                    url=str(raw.get("product_detail_url") or ""),
                    price_krw=price_krw,
                    shipping_fee_krw=0.0,
                    list_price_krw=list_price,
                    currency=str(sale_cur),
                    category=classify_category(title),
                    seller=str(raw.get("shop_url") or "AliExpress seller"),
                    seller_official=False,
                    seller_rating=parse_ratio_rating(raw.get("evaluate_rate")),
                    review_count=None,
                    demand_signal=orders_to_signal(raw.get("lastest_volume") or raw.get("latest_volume")),
                    observed_at=self.observed_at(),
                )
            )
        return out

    # ---- 공식 RSS / Atom ---------------------------------------------------
    def _collect_rss(self, url: str) -> list[DealItem]:
        resp = self.http.get(url, timeout=self.timeout)
        require_ok(resp, f"RSS {url}")
        return self.parse_rss_payload(resp.text or "", feed_url=url)

    def parse_rss_payload(self, xml_text: str, feed_url: str = "") -> list[DealItem]:
        root = ET.fromstring(xml_text)
        host = urllib.parse.urlparse(feed_url).netloc or "rss"
        default_cur = self.env.get("RSS_DEFAULT_CURRENCY") or "KRW"
        out: list[DealItem] = []
        for entry in root.iter():
            if local_name(entry.tag).lower() not in ("item", "entry"):
                continue
            fields: dict[str, str] = {}
            link = ""
            price_text = None
            price_cur = None
            list_text = None
            for child in list(entry):
                name = local_name(child.tag).lower()
                text = (child.text or "").strip()
                if name == "link":
                    link = text or (child.get("href") or "").strip() or link
                if not text:
                    continue
                fields.setdefault(name, text)
                if name in ("price", "saleprice", "sale_price") and price_text is None:
                    price_text = text
                    price_cur = child.get("currency") or child.get("Currency")
                elif name in ("listprice", "originalprice", "original_price", "msrp") and list_text is None:
                    list_text = text
            title = fields.get("title") or ""
            guid = fields.get("guid") or fields.get("id") or link
            if not title or not guid:
                continue
            if price_text is None:
                desc = " ".join(v for k, v in fields.items() if k in ("description", "summary", "content"))
                price_text, price_cur = extract_price_from_text(desc, default_cur)
            if price_text is None:
                continue  # 가격이 없는 피드 항목은 가격 이력을 만들 수 없으므로 건너뛴다
            parsed = to_float(price_text)
            if parsed is None:
                continue
            if price_cur is None or not str(price_cur).strip():
                if "$" in str(price_text) or "USD" in str(price_text).upper():
                    price_cur = "USD"
                elif "₩" in str(price_text) or "원" in str(price_text) or "KRW" in str(price_text).upper():
                    price_cur = "KRW"
                else:
                    price_cur = default_cur
            price_krw = convert_to_krw(parsed, str(price_cur), self.usd_krw)
            if price_krw is None or price_krw <= 0:
                continue
            list_krw = None
            if list_text:
                lp = to_float(list_text)
                lp_cur = "USD" if "$" in list_text.upper() else price_cur
                list_krw = convert_to_krw(lp, str(lp_cur), self.usd_krw)
                if list_krw is not None and list_krw <= price_krw:
                    list_krw = None
            out.append(
                DealItem(
                    source="rss",
                    source_item_id=guid[:120],
                    title=title,
                    url=link or guid,
                    price_krw=price_krw,
                    shipping_fee_krw=0.0,
                    list_price_krw=list_krw,
                    currency=str(price_cur),
                    category=classify_category(title),
                    seller=host,
                    seller_official=False,
                    seller_rating=None,
                    review_count=None,
                    demand_signal=None,
                    observed_at=self.observed_at(),
                )
            )
        return out
