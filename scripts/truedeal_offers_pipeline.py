#!/usr/bin/env python3
"""TrueDeal Radar 멀티몰 오퍼 파이프라인 (truedeal.offers.v1).

- data/deals.json 의 딜을 쿠팡 파트너스 Open API 로 검색·매칭하고,
  POST /deeplink 로 제휴 추적 링크를 받아 data/truedeal_offers.json 을 만든다.
- 표준 라이브러리만 사용한다(외부 의존성 0).
- 시크릿은 환경변수(COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY)로만 읽고,
  어떤 출력·파일·오류 메시지에도 값을 남기지 않는다.

CLI 계약:
  --deals PATH          deals.json 경로 (기본 data/deals.json)
  --dry-run             stdout 으로 JSON 만 출력, 파일 쓰기 0 (기본 동작)
  --write [PATH]        결과를 PATH 에 기록 (기본 data/truedeal_offers.json)
  --source coupang|linkprice|all   (기본 coupang)
  --max-deals N         스모크용 딜 수 제한

환경변수(이름만, 값은 GitHub Secrets/Variables 로 주입):
  COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY
  TRUEDEAL_COUPANG_APPROVED (기본 true, "false" 면 API 호출 없이 pending_approval)
  TRUEDEAL_COUPANG_SUB_ID (기본 AF7062424)
  TRUEDEAL_COUPANG_SEARCH_LIMIT (기본 10, 최대 10)
  TRUEDEAL_OFFERS_TTL_HOURS (기본 48)
  TRUEDEAL_HTTP_TIMEOUT_SECONDS (기본 20)
  TRUEDEAL_MAX_RETRIES (기본 2)
  TRUEDEAL_RETRY_BASE_SECONDS (기본 1)
  TRUEDEAL_LINKPRICE_ENABLED (기본 false — 이 단계에서는 링크프라이스 미연동)
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCHEMA = "truedeal.offers.v1"
GENERATOR = "truedeal-offers-pipeline/1.0.0"
CURRENCY = "KRW"

CHANNEL_ID = "AF7062424"
COUPANG_HOST = "https://api-gateway.coupang.com"
COUPANG_PREFIX = "/v2/providers/affiliate_open_api/apis/openapi/v1"
COUPANG_SEARCH_PATH = COUPANG_PREFIX + "/products/search"
COUPANG_DEEPLINK_PATH = COUPANG_PREFIX + "/deeplink"

DISCLOSURE_REQUIRED = (
    "이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
)
DISCLOSURE_RULE = (
    "공정거래위원회 「추천·보증 등에 관한 표시·광고 심사지침」: 확정형 문구를 페이지 최상단 배너와 "
    "제휴 고지에 그대로 표기한다. 조건부 표현('받을 수 있습니다' 등)은 쓰지 않는다."
)

PIPELINE_META = {
    "workflow": ".github/workflows/truedeal-offers.yml",
    "cadence": "1일 3회 (GitHub Actions schedule, 09:20/15:20/21:20 KST)",
    "requires_secrets": [
        "COUPANG_ACCESS_KEY",
        "COUPANG_SECRET_KEY",
        "LINKPRICE_A_ID",
        "LINKPRICE_API_KEY",
    ],
    "secret_values_included": False,
    "overwrites": "data/truedeal_offers.json",
}

ALLOWED_RESULT_HOSTS = ("link.coupang.com", "coupa.ng", "click.linkprice.com")
BANNED_URL_TOKENS = (
    "placeholder",
    "todo",
    "tbd",
    "dummy",
    "dryrun",
    "localhost",
    "example.com",
)

KST = timezone(timedelta(hours=9))
MAX_COUPANG_CALLS_PER_RUN = 15


# --------------------------------------------------------------------------- #
# 유틸
# --------------------------------------------------------------------------- #
class SourceSkipped(Exception):
    """시크릿 미설정 등으로 소스를 건너뛴다(기존 오퍼 유지)."""


class SourceAuthError(Exception):
    """401/403 — 키·시계·권한 문제. 재시도 금지, 파일 유지, job 실패."""


class SourceRateError(Exception):
    """429 — 호출 한도 초과. 재시도 금지, 파일 유지."""


class SourceTransientError(Exception):
    """5xx·타임아웃 소진 — 파일 유지."""


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def iso_kst(dt: datetime) -> str:
    return dt.astimezone(KST).replace(microsecond=0).isoformat()


def env_int(name: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
    raw = (os.environ.get(name) or "").strip()
    try:
        val = int(raw) if raw else default
    except ValueError:
        val = default
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val


def env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def env_bool(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in ("false", "0", "no", "off")


def env_present(name: str) -> bool:
    return bool((os.environ.get(name) or "").strip())


# --------------------------------------------------------------------------- #
# 쿠팡 파트너스 서명·HTTP
# --------------------------------------------------------------------------- #
def coupang_signed_date(dt_utc: datetime | None = None) -> str:
    dt = (dt_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return dt.strftime("%y%m%dT%H%M%SZ")


def coupang_authorization(
    method: str, path: str, query: str, access_key: str, secret_key: str, signed_date: str
) -> str:
    """CEA HMAC-SHA256 서명 헤더. message = signed-date + METHOD + PATH + QUERY (도메인·'?' 제외)."""
    message = f"{signed_date}{method.upper()}{path}{query}"
    signature = hmac.new(
        secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256, access-key={access_key}, "
        f"signed-date={signed_date}, signature={signature}"
    )


def _urlopen(
    url: str,
    method: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
    max_retries: int,
    retry_base: float,
) -> tuple[int, str]:
    """5xx·타임아웃·네트워크 오류만 지수 backoff 로 재시도. 401/403/429 는 즉시 예외."""
    attempt = 0
    while True:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                text = exc.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                text = ""
            if status == 401:
                raise SourceAuthError("HTTP 401 인증 실패(키·UTC 시계·서명 확인)") from None
            if status == 403:
                raise SourceAuthError("HTTP 403 권한 없음(Open API 미활성·정지 가능)") from None
            if status == 429:
                raise SourceRateError("HTTP 429 요청 한도 초과") from None
            if status >= 500 and attempt < max_retries:
                attempt += 1
                time.sleep(retry_base * (4 ** (attempt - 1)) + random.uniform(0, 1))
                continue
            if status >= 500:
                raise SourceTransientError(f"HTTP {status} 서버 오류(재시도 소진)") from None
            raise RuntimeError(f"HTTP {status}: {text[:160]}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < max_retries:
                attempt += 1
                time.sleep(retry_base * (4 ** (attempt - 1)) + random.uniform(0, 1))
                continue
            raise SourceTransientError(f"네트워크 오류(재시도 소진): {type(exc).__name__}") from None


class CoupangClient:
    """쿠팡 파트너스 Open API 클라이언트. 키는 메모리에서만 쓰고 절대 출력하지 않는다."""

    def __init__(
        self,
        access_key: str,
        secret_key: str,
        sub_id: str,
        timeout: float,
        max_retries: int,
        retry_base: float,
    ) -> None:
        self._access = access_key
        self._secret = secret_key
        self.sub_id = sub_id
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_base = retry_base
        self.calls = 0

    def _call(self, method: str, path: str, query: str, body_obj: dict | None = None) -> dict[str, Any]:
        if self.calls >= MAX_COUPANG_CALLS_PER_RUN:
            raise SourceRateError("자체 호출 상한(15회/실행) 도달")
        self.calls += 1
        signed_date = coupang_signed_date()
        auth = coupang_authorization(
            method, path, query, self._access, self._secret, signed_date
        )
        url = COUPANG_HOST + path + (("?" + query) if query else "")
        headers = {
            "Authorization": auth,
            "Content-Type": "application/json;charset=UTF-8",
            "X-Timestamp": signed_date,
        }
        body = json.dumps(body_obj, ensure_ascii=False).encode("utf-8") if body_obj is not None else None
        status, text = _urlopen(
            url, method, headers, body, self.timeout, self.max_retries, self.retry_base
        )
        try:
            payload = json.loads(text)
        except ValueError:
            raise SourceTransientError(f"HTTP {status} 비-JSON 응답") from None
        if not isinstance(payload, dict):
            raise SourceTransientError("예상 밖 응답 형식")
        return payload

    def search(self, keyword: str, limit: int) -> dict[str, Any]:
        query = urllib.parse.urlencode(
            [("keyword", keyword), ("limit", str(limit)), ("subId", self.sub_id)]
        )
        payload = self._call("GET", COUPANG_SEARCH_PATH, query)
        if str(payload.get("rCode")) != "0":
            raise RuntimeError(f"쿠팡 검색 실패 rCode={payload.get('rCode')}")
        data = payload.get("data") or {}
        return data if isinstance(data, dict) else {}

    def deeplink(self, coupang_urls: list[str]) -> dict[str, dict[str, str]]:
        """originalUrl → {shortenUrl, landingUrl} 매핑. 항목 단위 실패는 빈 매핑."""
        if not coupang_urls:
            return {}
        payload = self._call(
            "POST",
            COUPANG_DEEPLINK_PATH,
            "",
            {"coupangUrls": coupang_urls, "subId": self.sub_id},
        )
        if str(payload.get("rCode")) != "0":
            # 예: rCode 400 url convert failed (품절·판매종료·상품 URL 아님)
            return {}
        out: dict[str, dict[str, str]] = {}
        for row in payload.get("data") or []:
            if not isinstance(row, dict):
                continue
            orig = str(row.get("originalUrl") or "")
            if not orig:
                continue
            out[orig] = {
                "shortenUrl": str(row.get("shortenUrl") or ""),
                "landingUrl": str(row.get("landingUrl") or ""),
            }
        return out


# --------------------------------------------------------------------------- #
# 매칭·정규화
# --------------------------------------------------------------------------- #
_PAREN_RE = re.compile(r"[\(\[\{（【].*?[\)\]\}）】]")
_TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", _PAREN_RE.sub(" ", str(text or ""))).strip().lower()


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    return [t for t in _TOKEN_RE.findall(norm) if len(t) >= 2]


def keyword_from_deal(deal: dict[str, Any]) -> str:
    """딜 제목에서 규격 괄호를 떼어 검색 키워드로 쓴다. 예: '테크 실내건조 액체세제(2.7L)' → '테크 실내건조 액체세제'."""
    kw = re.sub(r"\s+", " ", _PAREN_RE.sub(" ", str(deal.get("title") or ""))).strip()
    return kw or str(deal.get("title") or "").strip()


def match_product(
    deal: dict[str, Any], products: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, float]:
    """키워드 토큰이 모두 상품명에 포함되는 상품 중 쿠팡 노출 순위(rank)가 가장 높은 것.

    완전 일치가 없으면 토큰 일치율 ≥ 0.6 인 상품 중 일치율→순위 순으로 고른다.
    """
    tokens = tokenize(keyword_from_deal(deal))
    if not tokens:
        return None, 0.0
    best: tuple[tuple[float, int], dict[str, Any]] | None = None
    for p in products:
        if not isinstance(p, dict):
            continue
        name = normalize_text(p.get("productName") or "")
        price = p.get("productPrice")
        try:
            price_val = float(price)
        except (TypeError, ValueError):
            continue
        if not name or price_val <= 0:
            continue
        matched = sum(1 for t in tokens if t in name)
        score = matched / len(tokens)
        if score < 0.6:
            continue
        try:
            rank = int(p.get("rank") or 9999)
        except (TypeError, ValueError):
            rank = 9999
        key = (-score, rank)
        if best is None or key < best[0]:
            best = (key, p)
    if best is None:
        return None, 0.0
    return best[1], -best[0][0]


def canonical_product_url(product_url: str) -> str | None:
    """검색 응답의 제휴 productUrl 에서 표준 상품 URL(/vp/products/{pageKey}?itemId&vendorItemId)을 복원.

    POST /deeplink 는 표준 상품 URL 만 변환한다(제휴 링크를 넣으면 rCode 400 url convert failed).
    """
    raw = str(product_url or "").strip()
    if not raw:
        return None
    parsed = urllib.parse.urlsplit(raw)
    qs = urllib.parse.parse_qs(parsed.query)
    page_key = (qs.get("pageKey") or [""])[0].strip()
    if page_key.isdigit():
        url = f"https://www.coupang.com/vp/products/{page_key}"
        extra = []
        for name in ("itemId", "vendorItemId"):
            val = (qs.get(name) or [""])[0].strip()
            if val.isdigit():
                extra.append(f"{name}={val}")
        if extra:
            url += "?" + "&".join(extra)
        return url
    if parsed.scheme == "https" and parsed.netloc in ("www.coupang.com", "coupang.com"):
        if "/vp/products/" in parsed.path:
            return raw
    return None


def is_safe_result_url(url: str, require_lptag: bool = False) -> bool:
    """결과 링크 allowlist 검증(https · host · 길이 · 금지 토큰)."""
    if not isinstance(url, str):
        return False
    s = url.strip()
    if not s or len(s) > 2048:
        return False
    if any(ch in s for ch in " \t\r\n\"'<>"):
        return False
    if not s.lower().startswith("https://"):
        return False
    low = s.lower()
    if any(tok in low for tok in BANNED_URL_TOKENS):
        return False
    host = (urllib.parse.urlsplit(s).hostname or "").lower()
    if host not in ALLOWED_RESULT_HOSTS:
        return False
    if require_lptag and f"lptag={CHANNEL_ID}" not in s:
        return False
    return True


def deal_slug(deal_id: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(deal_id).lower()).strip("-_")
    slug = re.sub(r"-{2,}", "-", slug)
    if not slug or not re.match(r"^[a-z0-9]", slug):
        slug = "deal-" + slug
    return slug[:48].rstrip("-_") or "deal"


def unique_offer_id(base: str, used: set[str]) -> str:
    candidate = base[:64]
    if candidate not in used:
        used.add(candidate)
        return candidate
    for n in range(2, 100):
        suffix = f"-{n}"
        candidate = base[: 64 - len(suffix)] + suffix
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise RuntimeError("offer_id 를 만들 수 없습니다")


_VOLUME_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|l|g|kg)\b", re.IGNORECASE)
_COUNT_RE = re.compile(r"(\d+)\s*(개입|개|롤|매|팩|통|병|입)")


def parse_unit_price(product_name: str, price_krw: float) -> tuple[float | None, str | None]:
    """상품명의 용량/수량으로 단가를 파생한다. 파싱 실패 시 (None, None)."""
    if not product_name or price_krw <= 0:
        return None, None
    multi = 1
    m_cnt = _COUNT_RE.search(product_name)
    if m_cnt:
        try:
            n = int(m_cnt.group(1))
            if 1 < n <= 1000:
                multi = n
        except ValueError:
            pass
    m_vol = _VOLUME_RE.search(product_name)
    if m_vol:
        amount = float(m_vol.group(1))
        unit = m_vol.group(2).lower()
        if unit == "l":
            ml = amount * 1000.0
        elif unit == "ml":
            ml = amount
        elif unit == "kg":
            ml = amount * 1000.0
        else:  # g
            ml = amount
        total = ml * multi
        if total > 0:
            per100 = round(price_krw / (total / 100.0), 2)
            return per100, ("100ml" if unit in ("l", "ml") else "100g")
        return None, None
    if m_cnt:
        total_cnt = multi
        if total_cnt > 0:
            return round(price_krw / total_cnt, 2), m_cnt.group(2)
    return None, None


# --------------------------------------------------------------------------- #
# 오퍼 생성
# --------------------------------------------------------------------------- #
def to_int_price(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    return int(round(num))


def shipping_from_product(product: dict[str, Any]) -> int | None:
    free = product.get("isFreeShipping")
    if free is True:
        return 0
    fee = to_int_price(product.get("shippingFee"))
    if free is False and fee is not None:
        return fee
    return None


def pending_offer(
    deal_id: str, offer_id: str, now: datetime, ttl_hours: int, note: str
) -> dict[str, Any]:
    return {
        "offer_id": offer_id,
        "deal_id": deal_id,
        "mall": "coupang",
        "price_krw": None,
        "shipping_krw": None,
        "unit_price_krw": None,
        "unit_label": None,
        "url": None,
        "is_affiliate": True,
        "affiliate_channel": CHANNEL_ID,
        "source_type": "coupang_api",
        "checked_at": iso_kst(now),
        "expires_at": iso_kst(now + timedelta(hours=ttl_hours)) if ttl_hours > 0 else None,
        "status": "pending_approval",
        "note": note[:200],
    }


def collect_coupang_offers(
    deals: list[dict[str, Any]],
    now: datetime,
    ttl_hours: int,
    search_limit: int,
) -> list[dict[str, Any]]:
    """딜별 쿠팡 검색→매칭→딥링크 변환. 호출 예산 내에서 처리한다."""
    access = (os.environ.get("COUPANG_ACCESS_KEY") or "").strip()
    secret = (os.environ.get("COUPANG_SECRET_KEY") or "").strip()
    if not access or not secret:
        raise SourceSkipped("시크릿 미설정(COUPANG_ACCESS_KEY/COUPANG_SECRET_KEY)")
    sub_id = (os.environ.get("TRUEDEAL_COUPANG_SUB_ID") or CHANNEL_ID).strip() or CHANNEL_ID
    client = CoupangClient(
        access,
        secret,
        sub_id,
        timeout=env_float("TRUEDEAL_HTTP_TIMEOUT_SECONDS", 20.0),
        max_retries=env_int("TRUEDEAL_MAX_RETRIES", 2, lo=0, hi=5),
        retry_base=env_float("TRUEDEAL_RETRY_BASE_SECONDS", 1.0),
    )

    used_ids: set[str] = set()
    matched: list[dict[str, Any]] = []
    skipped_notes: dict[str, str] = {}

    for deal in deals:
        deal_id = str(deal.get("id") or "")
        slug = deal_slug(deal_id)
        keyword = keyword_from_deal(deal)
        if not keyword:
            skipped_notes[deal_id] = "딜 제목 없음"
            continue
        try:
            data = client.search(keyword, search_limit)
        except (SourceAuthError, SourceRateError, SourceTransientError) as exc:
            # 소스 단위 중단: 이 딜부터는 pending 유지
            log(f"[coupang] search stopped: {type(exc).__name__}")
            raise
        products = data.get("productData") or []
        product, score = match_product(deal, products)
        if product is None:
            skipped_notes[deal_id] = "쿠팡 검색 매칭 상품 없음"
            log(f"[coupang] deal {deal_id}: no match among {len(products)} products")
            continue
        canon = canonical_product_url(product.get("productUrl"))
        if not canon:
            skipped_notes[deal_id] = f"productId={product.get('productId')} · 표준 상품 URL 복원 실패"
            log(f"[coupang] deal {deal_id}: canonical url unavailable")
            continue
        matched.append(
            {
                "deal_id": deal_id,
                "slug": slug,
                "keyword": keyword,
                "product": product,
                "score": score,
                "canonical_url": canon,
            }
        )

    # 딥링크 배치 변환 (1회 호출, ≤50)
    deeplinks: dict[str, dict[str, str]] = {}
    if matched:
        try:
            deeplinks = client.deeplink([m["canonical_url"] for m in matched[:50]])
        except (SourceAuthError, SourceRateError, SourceTransientError):
            raise
        except Exception as exc:  # noqa: BLE001
            log(f"[coupang] deeplink batch failed: {type(exc).__name__}")

    offers: list[dict[str, Any]] = []
    for m in matched:
        product = m["product"]
        pid = product.get("productId")
        pname = re.sub(r"\s+", " ", str(product.get("productName") or "")).strip()
        price = to_int_price(product.get("productPrice"))
        link = deeplinks.get(m["canonical_url"]) or {}
        shorten = str(link.get("shortenUrl") or "")
        landing = str(link.get("landingUrl") or "")

        url: str | None = None
        link_note = "deeplink 실패"
        lptag_ok = f"lptag={CHANNEL_ID}" in landing
        if lptag_ok and is_safe_result_url(shorten):
            url = shorten
            link_note = "deeplink ok"
        elif lptag_ok and is_safe_result_url(landing):
            url = landing
            link_note = "deeplink landing fallback"
        elif shorten or landing:
            link_note = "deeplink 링크 검증 실패"

        base_offer_id = f"{m['slug']}-coupang"
        offer_id = unique_offer_id(base_offer_id, used_ids)
        unit_price, unit_label = parse_unit_price(pname, float(price or 0))
        note = f"productId={pid} · {pname} · {link_note}"
        offer = {
            "offer_id": offer_id,
            "deal_id": m["deal_id"],
            "mall": "coupang",
            "price_krw": price,
            "shipping_krw": shipping_from_product(product),
            "unit_price_krw": unit_price,
            "unit_label": unit_label,
            "url": url,
            "is_affiliate": True,
            "affiliate_channel": CHANNEL_ID,
            "source_type": "coupang_api",
            "checked_at": iso_kst(now),
            "expires_at": iso_kst(now + timedelta(hours=ttl_hours)) if ttl_hours > 0 else None,
            "status": "live" if url and price else "pending_approval",
            "note": note[:200],
        }
        offers.append(offer)
        log(
            f"[coupang] deal {m['deal_id']} → productId={pid} price={price} "
            f"ship={offer['shipping_krw']} url={'ok' if url else 'none'} status={offer['status']}"
        )

    # 매칭 실패 딜은 pending_approval 로 남긴다
    for deal_id, note in skipped_notes.items():
        offer_id = unique_offer_id(f"{deal_slug(deal_id)}-coupang", used_ids)
        offers.append(pending_offer(deal_id, offer_id, now, ttl_hours, note))

    log(f"[coupang] calls={client.calls} offers={len(offers)} live={sum(1 for o in offers if o['status'] == 'live')}")
    return offers


# --------------------------------------------------------------------------- #
# 문서 조립·검증
# --------------------------------------------------------------------------- #
def load_json(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as fh:
            doc = json.load(fh)
        if isinstance(doc, dict) and doc.get("schema") == SCHEMA:
            return doc
    except (OSError, ValueError):
        return None
    return None


def build_summary(deals_count: int, offers: list[dict[str, Any]]) -> dict[str, Any]:
    by_status = {"live": 0, "pending_approval": 0, "soldout": 0}
    by_mall: dict[str, int] = {}
    for o in offers:
        st = o.get("status")
        if st in by_status:
            by_status[st] += 1
        mall = o.get("mall")
        if mall:
            by_mall[mall] = by_mall.get(mall, 0) + 1
    ordered_mall = {
        k: by_mall[k]
        for k in ("coupang", "gmarket", "auction", "lotteon", "11st", "aliexpress")
        if by_mall.get(k)
    }
    return {
        "deals": deals_count,
        "offers": len(offers),
        "by_status": by_status,
        "by_mall": ordered_mall,
    }


def validate_doc(doc: dict[str, Any], deal_ids: set[str]) -> list[str]:
    """경량 자체 검증 — 스키마 핵심 규칙(필수 필드·allOf 8개·집계) 확인."""
    errs: list[str] = []
    for key in ("schema", "generated_at", "currency", "disclosure", "affiliate", "offers"):
        if key not in doc:
            errs.append(f"missing top-level {key}")
    if doc.get("schema") != SCHEMA:
        errs.append("schema const mismatch")
    if doc.get("currency") != "KRW":
        errs.append("currency const mismatch")
    offers = doc.get("offers") or []
    seen: set[str] = set()
    for i, o in enumerate(offers):
        oid = o.get("offer_id")
        if not isinstance(oid, str) or not re.match(r"^[a-z0-9][a-z0-9_-]{2,63}$", oid):
            errs.append(f"offers[{i}].offer_id invalid")
        if oid in seen:
            errs.append(f"offers[{i}].offer_id duplicate")
        seen.add(oid)
        if o.get("deal_id") not in deal_ids:
            errs.append(f"offers[{i}].deal_id not in deals.json")
        if o.get("status") == "live":
            if o.get("url") is None or not is_safe_result_url(str(o.get("url"))):
                errs.append(f"offers[{i}] live without safe url")
            if not (isinstance(o.get("price_krw"), (int, float)) and o["price_krw"] > 0):
                errs.append(f"offers[{i}] live without positive price")
        else:
            if o.get("url") is not None:
                errs.append(f"offers[{i}] non-live offer must have url null")
        if o.get("source_type") == "coupang_api":
            if o.get("mall") != "coupang" or o.get("is_affiliate") is not True or o.get("affiliate_channel") != CHANNEL_ID:
                errs.append(f"offers[{i}] coupang_api const fields violated")
        if isinstance(o.get("note"), str) and len(o["note"]) > 200:
            errs.append(f"offers[{i}].note too long")
    expected = build_summary(int(doc.get("summary", {}).get("deals", 0)), offers)
    if doc.get("summary") != expected:
        errs.append("summary mismatch")
    if doc.get("pipeline", {}).get("secret_values_included") is not False:
        errs.append("pipeline.secret_values_included must be false")
    return errs


def build_doc(
    deals: list[dict[str, Any]],
    offers: list[dict[str, Any]],
    generated_at: datetime,
    approved: bool,
    linkprice_enabled: bool,
    is_sample: bool = False,
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": iso_kst(generated_at),
        "generator": GENERATOR,
        "currency": CURRENCY,
        "disclosure": {"required": DISCLOSURE_REQUIRED, "rule": DISCLOSURE_RULE},
        "affiliate": {
            "coupang_partners": {
                "program": "coupang_partners",
                "channel_id": CHANNEL_ID,
                "approved": approved,
            },
            "linkprice": {
                "enabled": linkprice_enabled,
                "merchant_id_env": "LINKPRICE_A_ID",
                "deeplink_env": "LINKPRICE_API_KEY",
            },
        },
        "pipeline": dict(PIPELINE_META),
        "sample_fixture": {
            "is_sample": is_sample,
            "based_on": [
                "data/deals.json (truedeal.deals.v1 · 라이브 딜 목록)",
                "쿠팡 파트너스 Open API products/search + deeplink 응답 (실호출)",
            ],
            "observed": "쿠팡 오퍼의 가격·배송·단가·제휴 링크는 파이프라인이 쿠팡 파트너스 Open API 실응답에서 만든 값이다.",
            "links": "live 오퍼의 url 은 POST /deeplink 응답의 shortenUrl(link.coupang.com)이며 landingUrl 에 lptag=AF7062424 를 확인한 것만 쓴다.",
        },
        "summary": build_summary(len(deals), offers),
        "offers": offers,
    }
    return doc


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def run(args: argparse.Namespace) -> int:
    deals_path = Path(args.deals)
    write_path = Path(args.write) if args.write else None
    existing_path = write_path or Path("data/truedeal_offers.json")

    with deals_path.open("r", encoding="utf-8") as fh:
        deals_doc = json.load(fh)
    deals = [d for d in (deals_doc.get("deals") or []) if isinstance(d, dict) and d.get("id")]
    if args.max_deals is not None:
        deals = deals[: max(0, args.max_deals)]
    deal_ids = {str(d["id"]) for d in deals}

    approved = env_bool("TRUEDEAL_COUPANG_APPROVED", True)
    linkprice_enabled = env_bool("TRUEDEAL_LINKPRICE_ENABLED", False)
    ttl_hours = env_int("TRUEDEAL_OFFERS_TTL_HOURS", 48, lo=0, hi=24 * 30)
    search_limit = env_int("TRUEDEAL_COUPANG_SEARCH_LIMIT", 10, lo=1, hi=10)

    existing = load_json(existing_path)
    existing_offers = [
        o for o in (existing or {}).get("offers", []) if o.get("deal_id") in deal_ids
    ]
    existing_coupang = [o for o in existing_offers if o.get("mall") == "coupang"]
    existing_other = [o for o in existing_offers if o.get("mall") != "coupang"]

    now = now_kst()
    sources = ["coupang", "linkprice"] if args.source == "all" else [args.source]

    coupang_offers: list[dict[str, Any]] | None = None  # None = 갱신 안 함(기존 유지)
    exit_code = 0
    source_note = "unchanged"

    if "coupang" in sources:
        if not approved:
            # 승인 전: API 호출 0, 전부 pending_approval · url null
            used: set[str] = set()
            coupang_offers = [
                pending_offer(
                    str(d["id"]),
                    unique_offer_id(f"{deal_slug(str(d['id']))}-coupang", used),
                    now,
                    ttl_hours,
                    "승인 전 — 최종 승인 후 실값으로 갱신",
                )
                for d in deals
            ]
            source_note = "pre-approval"
            log("[coupang] approved=false → API 호출 없이 pending_approval 오퍼 생성")
        else:
            try:
                coupang_offers = collect_coupang_offers(deals, now, ttl_hours, search_limit)
                source_note = "refreshed"
            except SourceSkipped as exc:
                source_note = f"skipped: {exc}"
                log(f"[coupang] skipped — {exc} (기존 오퍼 유지)")
                coupang_offers = None
            except (SourceAuthError, SourceRateError) as exc:
                log(f"[coupang] {exc} — 기존 오퍼 유지, job 실패")
                coupang_offers = None
                exit_code = 1
            except SourceTransientError as exc:
                log(f"[coupang] {exc} — 기존 오퍼 유지")
                coupang_offers = None

    if "linkprice" in sources:
        # 링크프라이스는 이 단계에서 미연동(키·머천트 승인 전) — 기존 오퍼 유지
        if not linkprice_enabled or not (env_present("LINKPRICE_A_ID") and env_present("LINKPRICE_API_KEY")):
            log("[linkprice] disabled 또는 키 없음 — 기존 오퍼 유지")
        else:
            log("[linkprice] 이 단계에서는 미구현 — 기존 오퍼 유지")

    if coupang_offers is None:
        # 쿠팡 소스 미갱신 → 기존 쿠팡 오퍼 유지(없으면 pending_approval 생성)
        if existing_coupang:
            coupang_offers = existing_coupang
        else:
            used = set()
            coupang_offers = [
                pending_offer(
                    str(d["id"]),
                    unique_offer_id(f"{deal_slug(str(d['id']))}-coupang", used),
                    now,
                    ttl_hours,
                    "시크릿 미설정 또는 소스 오류 — 기존 상태 유지",
                )
                for d in deals
            ]

    offers = coupang_offers + existing_other

    # 아무것도 새로 갱신되지 않았고 기존 live 문서가 있으면 --write 로도 파일을 건드리지 않는다(불필요한 커밋 방지)
    refreshed = (source_note == "refreshed") or (not approved)
    if write_path is not None and not refreshed and existing is not None and existing_coupang:
        log("no fresh offers — 기존 data/truedeal_offers.json 유지")
        return exit_code

    doc = build_doc(
        deals=deals,
        offers=offers,
        generated_at=now,
        approved=approved,
        linkprice_enabled=linkprice_enabled,
        is_sample=False,
    )
    errs = validate_doc(doc, deal_ids)
    if errs:
        log("validation failed: " + "; ".join(errs[:5]))
        return 1

    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    if write_path is None:
        sys.stdout.write(text)
        return exit_code

    write_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = write_path.with_suffix(write_path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, write_path)
    log(f"wrote {write_path} ({doc['summary']['offers']} offers · live {doc['summary']['by_status']['live']})")
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="TrueDeal Radar 멀티몰 오퍼 파이프라인 (truedeal.offers.v1)")
    p.add_argument("--deals", default="data/deals.json", help="deals.json 경로")
    p.add_argument("--dry-run", action="store_true", help="stdout 으로만 출력(기본)")
    p.add_argument("--write", nargs="?", const="data/truedeal_offers.json", default=None, metavar="PATH",
                   help="결과를 파일에 기록 (기본 경로 data/truedeal_offers.json)")
    p.add_argument("--source", choices=["coupang", "linkprice", "all"], default="coupang")
    p.add_argument("--max-deals", type=int, default=None, help="스모크용 딜 수 제한")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry_run and args.write:
        log("--dry-run 과 --write 는 함께 쓸 수 없습니다")
        return 2
    try:
        return run(args)
    except SourceAuthError as exc:  # pragma: no cover - run() 에서 처리
        log(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
