#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrueDeal 저부하 커뮤니티 링크 카드 어댑터 — 스켈레톤 (2027-01-01).

커뮤니티 6곳(뽐뿌·클리앙·루리웹·쿨엔조이·퀘이사존·에펨코리아)에 정식 허용 문의를 보낸 뒤
허락 회신에 대비해 미리 만들어 둔 **수집 OFF 스켈레톤**이다.

설계 원칙
1. 기본 전량 OFF — ``config/community_sources.json`` 의 모든 ``enabled`` 가 ``false``.
   허락받은 1곳만 (a) 설정 1줄 ``"enabled": true``, (b) 환경변수 1개
   ``TRUEDEAL_COMMUNITY_ENABLED=clien``, (c) CLI 플래그 1개 ``--enable clien`` 로 ON.
   와일드카드(all/*/전체)는 승인 없는 일괄 ON 을 막기 위해 거부한다.
   거절 회신으로 영구 제외된 곳(``approval_status: "rejected"`` · ``permanently_excluded: true``)은
   설정 1줄·환경변수·CLI 플래그 어느 경로로도 켤 수 없다(예: 루리웹 2027-01-01 11:18 회신,
   에펨코리아 2027-01-01 20:32 회신).
2. 저부하 — 소스별 수집 간격은 10~30분(600~1800초)만 허용. 600초 미만은
   ``clamp_interval_sec`` 이 600으로 클램프하고, 설정값 검증은 예외로 차단한다.
   실제 fetch 직전에 쿨다운(마지막 시도 시각 + 간격)을 검사해 간격 내 호출은 건너뛴다.
3. 최소 필드 — 저장·직렬화 payload 는 ``title``, ``published_at``, ``source_url``,
   ``source_badge`` 4개뿐. ``source_id``/``item_key`` 는 내부 식별용으로만 쓰고 payload 에 넣지 않는다.
4. 가격 0 — ``price``, ``price_krw``, ``discount_pct``, ``history`` 등 가격 필드와 가격 이력 DB 를
   저장하지 않는다. 금지 키가 들어오면 기본 정책 ``reject`` 로 통째로 거부하고,
   ``strip`` 모드에서도 저장 payload 에는 4개 필드 외 아무것도 남기지 않는다.
5. 라이브 차단 — HTTP 호출은 주입형 ``http_client`` 로만 이뤄지며, 기본값
   ``BlockedHttpClient`` 는 항상 ``LiveFetchDisabledError("Live fetch disabled: approval required")``
   를 던진다. 이 빌드에는 실제 네트워크 클라이언트가 배선되어 있지 않다(0 HTTP).

CLI 예시::

    python3 community_link_adapter.py --status
    python3 community_link_adapter.py --dry-run --enable ppomppu
    TRUEDEAL_COMMUNITY_ENABLED=clien python3 community_link_adapter.py --status
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "config" / "community_sources.json"

# ── 정책 상수(설정으로 완화할 수 없음) ─────────────────────────────────────────
ALLOWED_OUTPUT_FIELDS: tuple[str, ...] = ("title", "published_at", "source_url", "source_badge")
INTERNAL_ONLY_FIELDS: tuple[str, ...] = ("source_id", "item_key")

ENFORCED_MIN_INTERVAL_SEC = 600   # 10분
ENFORCED_MAX_INTERVAL_SEC = 1800  # 30분
DEFAULT_INTERVAL_SEC = 900        # 15분

EXPECTED_SOURCE_IDS: tuple[str, ...] = (
    "ppomppu",     # 뽐뿌
    "clien",       # 클리앙
    "ruliweb",     # 루리웹
    "coolenjoy",   # 쿨엔조이
    "quasarzone",  # 퀘이사존
    "fmkorea",     # 에펨코리아
)

ENV_ENABLED_VAR = "TRUEDEAL_COMMUNITY_ENABLED"
LIVE_FETCH_BLOCK_MESSAGE = "Live fetch disabled: approval required"
LIVE_FETCH_ENABLED_IN_BUILD = False   # 이 스켈레톤 빌드에는 라이브 클라이언트 없음
PRICE_HISTORY_ENABLED = False         # 가격 이력 DB 없음
PRICE_STORAGE_DISABLED = True         # 가격 숫자 저장 전면 금지
MAX_TITLE_LEN = 200
MAX_URL_LEN = 500

_WILDCARD_TOKENS = frozenset({"all", "*", "전체", "6곳", "everyone", "any", "모두"})

# ── 금지 키 가드 ────────────────────────────────────────────────────────────────
# 본문·이미지·댓글·작성자 계열 + 가격·할인·이력 계열.
_FORBIDDEN_EXACT = frozenset({
    # 본문·요약
    "body", "content", "contents", "summary", "description", "desc", "text", "article",
    "본문", "내용", "요약",
    # 이미지·미디어
    "image", "images", "img", "thumbnail", "thumb", "photo", "photos", "picture",
    "이미지", "썸네일", "사진",
    # 작성자·회원
    "author", "writer", "nickname", "nick", "user", "user_id", "username", "member",
    "member_id", "author_id", "ip", "작성자", "닉네임", "회원",
    # 댓글·반응
    "comment", "comments", "comment_count", "reply", "replies", "reply_count",
    "댓글", "댓글수", "답글",
    # 조회수
    "views", "view_count", "hit", "hits", "조회수",
    # 가격·할인·이력(가격 숫자 저장 금지)
    "price", "price_krw", "price_krw_int", "prices", "pricing", "sale_price", "salePrice",
    "discount", "discount_pct", "discount_rate", "discountPrice", "history", "price_history",
    "priceHistory", "lowest_price", "target_price", "affiliate_url", "coupon",
    "가격", "할인", "할인율", "가격이력", "최저가", "목표가", "쿠폰",
})

_FORBIDDEN_KEY_RE = re.compile(
    r"price|discount|history|comment|reply|author|writer|nickname|thumbnail|image|"
    r"body|content|summary|가격|할인|이력|댓글|작성자|본문|이미지|썸네일",
    re.IGNORECASE,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]")
_WS_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"^\s*(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?:[T\s].*)?$")


# ── 예외 ───────────────────────────────────────────────────────────────────────
class AdapterError(Exception):
    """커뮤니티 링크 어댑터 공통 예외."""


class LiveFetchDisabledError(AdapterError, RuntimeError):
    """허락·실클라이언트 배선 전 라이브 네트워크 호출 차단."""


class SourceDisabledError(AdapterError, PermissionError):
    """OFF 상태 소스에 대한 수집 시도."""


class UnknownSourceError(AdapterError, KeyError):
    """설정에 없는 커뮤니티 id."""


class UnsafeFlagError(AdapterError, ValueError):
    """와일드카드 등 일괄 ON 시도 거부."""


class IntervalPolicyError(AdapterError, ValueError):
    """수집 간격이 10~30분 정책을 벗어남."""


class ConfigPolicyError(AdapterError, ValueError):
    """설정 파일이 정책(필드·가격 저장 금지 등)을 위반함."""


class ForbiddenFieldError(AdapterError, ValueError):
    """본문·이미지·댓글·작성자·가격 등 금지 필드 유입."""


class InvalidLinkError(AdapterError, ValueError):
    """제목·날짜·URL 형식이 링크 카드로 쓸 수 없음."""


class PayloadSchemaError(AdapterError, ValueError):
    """직렬화 payload 스키마가 4개 필드와 다름."""


# ── 간격 정책 ──────────────────────────────────────────────────────────────────
def clamp_interval_sec(value: Any) -> int:
    """요청 간격(초)을 600~1800초로 클램프해 돌려준다. 숫자가 아니면 예외."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise IntervalPolicyError(f"interval_sec must be a number, got {value!r}")
    if isinstance(value, float) and not value.is_integer():
        raise IntervalPolicyError(f"interval_sec must be whole seconds, got {value!r}")
    ivalue = int(value)
    return max(ENFORCED_MIN_INTERVAL_SEC, min(ENFORCED_MAX_INTERVAL_SEC, ivalue))


def validate_interval_sec(value: Any) -> int:
    """설정 간격(초)을 검증한다. 600초 미만·1800초 초과는 예외로 차단."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise IntervalPolicyError(f"interval_sec must be an integer, got {value!r}")
    if value < ENFORCED_MIN_INTERVAL_SEC:
        raise IntervalPolicyError(
            f"interval_sec {value} is below minimum {ENFORCED_MIN_INTERVAL_SEC}s (10 min); "
            "low-load policy requires 600~1800s"
        )
    if value > ENFORCED_MAX_INTERVAL_SEC:
        raise IntervalPolicyError(
            f"interval_sec {value} is above maximum {ENFORCED_MAX_INTERVAL_SEC}s (30 min); "
            "low-load policy requires 600~1800s"
        )
    return value


# ── 금지 키 판별·스캔 ────────────────────────────────────────────────────────────
_FORBIDDEN_EXACT_LOWER = frozenset(x.lower() for x in _FORBIDDEN_EXACT)


def is_forbidden_key(key: Any) -> bool:
    """필드 이름이 금지 키(본문·이미지·댓글·작성자·가격·할인·이력)인지 판별한다."""
    if not isinstance(key, str):
        return False
    k = key.strip()
    if k in ALLOWED_OUTPUT_FIELDS:
        return False
    kl = k.lower()
    if kl in _FORBIDDEN_EXACT_LOWER or k in _FORBIDDEN_EXACT:
        return True
    return bool(_FORBIDDEN_KEY_RE.search(k))


def scan_forbidden_paths(obj: Any, _path: str = "") -> list[str]:
    """중첩 구조 전체에서 금지 키 경로를 찾는다(예: ``meta.price``)."""
    paths: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            child = f"{_path}.{k}" if _path else str(k)
            if is_forbidden_key(k):
                paths.append(child)
            paths.extend(scan_forbidden_paths(v, child))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            paths.extend(scan_forbidden_paths(v, f"{_path}[{i}]"))
    return paths


def assert_clean_payload(payload: Any) -> None:
    """직렬화 직전 payload 가 4개 문자열 필드뿐인지 재귀 검증한다."""
    if not isinstance(payload, list):
        raise PayloadSchemaError("payload must be a list of link card dicts")
    allowed = set(ALLOWED_OUTPUT_FIELDS)
    for idx, item in enumerate(payload):
        if not isinstance(item, Mapping):
            raise PayloadSchemaError(f"payload[{idx}] must be a dict")
        keys = set(item.keys())
        missing = allowed - keys
        extra = keys - allowed
        if missing:
            raise PayloadSchemaError(f"payload[{idx}] missing fields: {sorted(missing)}")
        if extra:
            forbidden = sorted(k for k in extra if is_forbidden_key(k))
            if forbidden:
                raise ForbiddenFieldError(f"payload[{idx}] forbidden fields: {forbidden}")
            raise PayloadSchemaError(f"payload[{idx}] has fields outside whitelist: {sorted(extra)}")
        for k, v in item.items():
            if not isinstance(v, str):
                raise ForbiddenFieldError(
                    f"payload[{idx}].{k} must be a string (numeric/price values are not stored), got {type(v).__name__}"
                )
        dirty = scan_forbidden_paths(item)
        if dirty:
            raise ForbiddenFieldError(f"payload[{idx}] forbidden fields: {dirty}")


# ── 텍스트·날짜·URL 정규화 ───────────────────────────────────────────────────────
def clean_title(value: Any) -> str:
    if not isinstance(value, str):
        raise InvalidLinkError("title must be a string")
    text = _HTML_TAG_RE.sub(" ", value)
    text = html.unescape(text)
    text = _CTRL_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if not text:
        raise InvalidLinkError("title is empty after sanitization")
    if len(text) > MAX_TITLE_LEN:
        text = text[: MAX_TITLE_LEN - 1].rstrip() + "…"
    return text


def normalize_published_at(value: Any) -> str:
    """등록일을 KST 날짜 기준 ``YYYY-MM-DD`` 로 정규화."""
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if not isinstance(value, str):
        raise InvalidLinkError(f"published_at must be a date string, got {type(value).__name__}")
    m = _DATE_RE.match(value)
    if not m:
        raise InvalidLinkError(f"published_at format not recognized: {value!r}")
    y, mo, d = (int(g) for g in m.groups())
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError as exc:
        raise InvalidLinkError(f"published_at is not a valid date: {value!r}") from exc


def validate_source_url(value: Any, allowed_hosts: Sequence[str]) -> str:
    if not isinstance(value, str):
        raise InvalidLinkError("source_url must be a string")
    url = value.strip()
    if not url or len(url) > MAX_URL_LEN:
        raise InvalidLinkError("source_url is empty or too long")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidLinkError(f"source_url scheme not allowed: {parts.scheme!r}")
    if parts.username or parts.password:
        raise InvalidLinkError("source_url must not contain credentials")
    host = (parts.hostname or "").lower()
    if not host:
        raise InvalidLinkError("source_url has no host")
    if parts.port not in (None, 80, 443):
        raise InvalidLinkError("source_url has a non-standard port")
    allowed = {h.lower() for h in allowed_hosts}
    if host not in allowed:
        raise InvalidLinkError(f"source_url host {host!r} is outside the approved host allowlist")
    return url


# ── 데이터 모델 ────────────────────────────────────────────────────────────────
@dataclasses.dataclass(frozen=True)
class CommunitySource:
    id: str
    name: str
    name_en: str
    source_badge: str
    badge_color: str
    board_url: str
    allowed_hosts: tuple[str, ...]
    enabled: bool
    interval_sec: int
    approval_status: str
    approval_requested_at: str | None
    approval_received_at: str | None
    parser: str | None
    permanently_excluded: bool = False
    rejection_reason: str | None = None

    def client_view(self, max_items: int) -> dict[str, Any]:
        """http_client 에 넘기는 공개 메타데이터(비밀·불필요 정보 없음)."""
        return {
            "id": self.id,
            "name": self.name,
            "board_url": self.board_url,
            "allowed_hosts": list(self.allowed_hosts),
            "interval_sec": self.interval_sec,
            "max_items": max_items,
        }


@dataclasses.dataclass(frozen=True)
class CommunityLink:
    """링크 카드 1건. source_id·item_key 는 내부 전용이며 payload 에 나가지 않는다."""

    title: str
    published_at: str
    source_url: str
    source_badge: str
    source_id: str = dataclasses.field(default="", compare=False, repr=False)
    item_key: str = dataclasses.field(default="", compare=False, repr=False)

    def to_payload(self) -> dict[str, str]:
        return {
            "title": self.title,
            "published_at": self.published_at,
            "source_url": self.source_url,
            "source_badge": self.source_badge,
        }


@dataclasses.dataclass
class FetchOutcome:
    source_id: str
    status: str  # disabled | cooldown_skipped | ok | blocked_live_fetch_disabled
    reason: str = ""
    items: list[dict[str, str]] = dataclasses.field(default_factory=list)
    http_calls: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "status": self.status,
            "reason": self.reason,
            "item_count": len(self.items),
            "http_calls": self.http_calls,
        }


# ── HTTP 클라이언트(주입형) ─────────────────────────────────────────────────────
class BlockedHttpClient:
    """기본 stub — 어떤 소스든 라이브 호출을 무조건 차단한다(0 HTTP 보장)."""

    name = "BlockedHttpClient"

    def fetch(self, source: Mapping[str, Any]) -> list[dict[str, Any]]:
        raise LiveFetchDisabledError(LIVE_FETCH_BLOCK_MESSAGE)


def build_live_http_client(*_args: Any, **_kwargs: Any) -> Any:
    """허락 회신 후 실제 수집 클라이언트를 배선할 자리. 이 빌드에서는 항상 차단."""
    raise LiveFetchDisabledError(
        "Live fetch disabled: approval required (no live http_client is wired in this build)"
    )


# ── 설정 로더 ──────────────────────────────────────────────────────────────────
def load_config(config_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def split_flag_tokens(value: Any) -> list[str]:
    """환경변수·CLI 플래그 문자열을 소문자 토큰 목록으로 분해."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = []
        for v in value:
            raw.extend(split_flag_tokens(v))
        return raw
    text = str(value).strip()
    if not text:
        return []
    tokens = [t.strip().lower() for t in re.split(r"[,;\s]+", text) if t.strip()]
    return tokens


def parse_enabled_tokens(tokens: Iterable[str], known_ids: Sequence[str]) -> set[str]:
    """플래그 토큰을 소스 id 집합으로 검증. 와일드카드·미지의 id 는 예외."""
    known = set(known_ids)
    enabled: set[str] = set()
    for tok in tokens:
        t = str(tok).strip().lower()
        if not t:
            continue
        if t in _WILDCARD_TOKENS:
            raise UnsafeFlagError(
                f"wildcard enable flag {tok!r} is not allowed: approval is per-community, "
                "enable only the community that replied"
            )
        if t not in known:
            raise UnknownSourceError(f"unknown community source id: {tok!r} (known: {sorted(known)})")
        enabled.add(t)
    return enabled


def validate_config(cfg: Mapping[str, Any]) -> None:
    """설정이 정책을 지키는지 검증한다(완화 불가 항목 포함)."""
    if not isinstance(cfg, Mapping):
        raise ConfigPolicyError("config must be a JSON object")
    policy = cfg.get("policy")
    if not isinstance(policy, Mapping):
        raise ConfigPolicyError("config.policy is missing")

    # 필드 화이트리스트: 4개 외 추가 불가
    allowed = policy.get("allowed_output_fields")
    if not isinstance(allowed, list) or tuple(allowed) != ALLOWED_OUTPUT_FIELDS:
        raise ConfigPolicyError(
            f"policy.allowed_output_fields must be exactly {list(ALLOWED_OUTPUT_FIELDS)}, got {allowed!r}"
        )

    # 가격 저장 금지: 어떤 이유로도 켤 수 없음
    if policy.get("price_history_storage") not in (False, None):
        raise ConfigPolicyError("policy.price_history_storage must remain false (price history DB is banned)")
    if policy.get("price_storage_enabled") not in (False, None):
        raise ConfigPolicyError("policy.price_storage_enabled must remain false (price digits are banned)")

    # 간격 하한/상한은 정책 범위 안에서만 선언 가능
    pmin = policy.get("interval_min_sec", ENFORCED_MIN_INTERVAL_SEC)
    pmax = policy.get("interval_max_sec", ENFORCED_MAX_INTERVAL_SEC)
    if not isinstance(pmin, int) or isinstance(pmin, bool) or pmin < ENFORCED_MIN_INTERVAL_SEC:
        raise ConfigPolicyError(
            f"policy.interval_min_sec {pmin!r} cannot be below {ENFORCED_MIN_INTERVAL_SEC}s"
        )
    if not isinstance(pmax, int) or isinstance(pmax, bool) or pmax > ENFORCED_MAX_INTERVAL_SEC:
        raise ConfigPolicyError(
            f"policy.interval_max_sec {pmax!r} cannot be above {ENFORCED_MAX_INTERVAL_SEC}s"
        )
    if pmin > pmax:
        raise ConfigPolicyError("policy.interval_min_sec is greater than interval_max_sec")

    if policy.get("forbidden_field_policy", "reject") not in ("reject", "strip"):
        raise ConfigPolicyError("policy.forbidden_field_policy must be 'reject' or 'strip'")

    max_items = policy.get("max_items_per_source", 30)
    if not isinstance(max_items, int) or isinstance(max_items, bool) or not (1 <= max_items <= 100):
        raise ConfigPolicyError("policy.max_items_per_source must be an integer in 1..100")

    # 소스 6곳 고정
    sources = cfg.get("sources")
    if not isinstance(sources, list) or len(sources) != len(EXPECTED_SOURCE_IDS):
        raise ConfigPolicyError(f"config.sources must list exactly {len(EXPECTED_SOURCE_IDS)} communities")
    ids = [s.get("id") for s in sources if isinstance(s, Mapping)]
    if tuple(ids) != EXPECTED_SOURCE_IDS:
        raise ConfigPolicyError(f"config.sources ids must be {list(EXPECTED_SOURCE_IDS)}, got {ids!r}")

    for s in sources:
        sid = s["id"]
        if not isinstance(s.get("enabled"), bool):
            raise ConfigPolicyError(f"source {sid}: 'enabled' must be a boolean (one-line flag)")
        if s.get("permanently_excluded") is True:
            # 거절 회신으로 영구 제외된 소스 — 어떤 이유로도 다시 켤 수 없다
            if s.get("enabled") is True:
                raise ConfigPolicyError(
                    f"source {sid}: permanently excluded (rejected reply) — 'enabled' cannot be true"
                )
            if s.get("approval_status") != "rejected":
                raise ConfigPolicyError(
                    f"source {sid}: permanently excluded source must keep approval_status 'rejected'"
                )
        validate_interval_sec(s.get("interval_sec"))
        if not isinstance(s.get("source_badge"), str) or not s["source_badge"].strip():
            raise ConfigPolicyError(f"source {sid}: source_badge is required")
        hosts = s.get("allowed_hosts")
        if not isinstance(hosts, list) or not hosts or not all(isinstance(h, str) and h for h in hosts):
            raise ConfigPolicyError(f"source {sid}: allowed_hosts must be a non-empty list")
        try:
            validate_source_url(s.get("board_url"), hosts)
        except InvalidLinkError as exc:
            raise ConfigPolicyError(f"source {sid}: invalid board_url: {exc}") from exc


def _to_utc(moment: dt.datetime | None) -> dt.datetime:
    if moment is None:
        return dt.datetime.now(dt.timezone.utc)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


# ── 어댑터 ─────────────────────────────────────────────────────────────────────
class CommunityLinkAdapter:
    """커뮤니티 6곳 저부하 링크 카드 어댑터(기본 전량 OFF)."""

    def __init__(
        self,
        config_path: str | os.PathLike[str] | None = None,
        *,
        config: Mapping[str, Any] | None = None,
        http_client: Any | None = None,
        env: Mapping[str, str] | None = None,
        cli_enabled: Iterable[str] | None = None,
    ) -> None:
        cfg = copy.deepcopy(dict(config)) if config is not None else load_config(config_path)
        validate_config(cfg)
        self.config: dict[str, Any] = cfg
        self.policy: Mapping[str, Any] = cfg["policy"]

        self._sources: dict[str, CommunitySource] = {}
        for raw in cfg["sources"]:
            self._sources[raw["id"]] = CommunitySource(
                id=raw["id"],
                name=raw["name"],
                name_en=raw.get("name_en", raw["id"]),
                source_badge=raw["source_badge"],
                badge_color=raw.get("badge_color", "#586576"),
                board_url=raw["board_url"],
                allowed_hosts=tuple(raw["allowed_hosts"]),
                enabled=raw["enabled"],
                interval_sec=validate_interval_sec(raw["interval_sec"]),
                approval_status=raw.get("approval_status", "pending"),
                approval_requested_at=raw.get("approval_requested_at"),
                approval_received_at=raw.get("approval_received_at"),
                parser=raw.get("parser"),
                permanently_excluded=raw.get("permanently_excluded") is True,
                rejection_reason=raw.get("rejection_reason"),
            )

        env_map = os.environ if env is None else env
        env_tokens = split_flag_tokens(env_map.get(ENV_ENABLED_VAR, ""))
        cli_tokens = split_flag_tokens(cli_enabled or [])
        self.env_enabled: set[str] = parse_enabled_tokens(env_tokens, EXPECTED_SOURCE_IDS)
        self.cli_enabled: set[str] = parse_enabled_tokens(cli_tokens, EXPECTED_SOURCE_IDS)

        # 영구 제외(거절 회신) 소스는 환경변수·CLI 플래그로도 켤 수 없다
        permanently_excluded = {sid for sid, src in self._sources.items() if src.permanently_excluded}
        flagged_locked = sorted(permanently_excluded & (self.env_enabled | self.cli_enabled))
        if flagged_locked:
            raise UnsafeFlagError(
                f"source(s) {flagged_locked} permanently excluded by a rejected reply — cannot be enabled by flag"
            )

        # 유효 활성 상태: 설정 enabled(1줄) OR 환경변수 OR CLI. (끄는 오버라이드 없음)
        self._effective_enabled: dict[str, bool] = {
            sid: bool(src.enabled or sid in self.env_enabled or sid in self.cli_enabled)
            for sid, src in self._sources.items()
        }

        self.http_client = http_client if http_client is not None else BlockedHttpClient()
        self.on_forbidden: str = str(self.policy.get("forbidden_field_policy", "reject"))
        self.max_items_per_source: int = int(self.policy.get("max_items_per_source", 30))
        self._last_attempt: dict[str, dt.datetime] = {}
        self._seen_keys: dict[str, set[str]] = {sid: set() for sid in self._sources}
        self._http_calls_total = 0

    # ── 상태 ──
    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(self._sources.keys())

    def source(self, source_id: str) -> CommunitySource:
        try:
            return self._sources[source_id]
        except KeyError as exc:
            raise UnknownSourceError(f"unknown community source id: {source_id!r}") from exc

    def is_enabled(self, source_id: str) -> bool:
        self.source(source_id)  # 검증
        return self._effective_enabled[source_id]

    def enabled_ids(self) -> list[str]:
        return [sid for sid in self.source_ids if self._effective_enabled[sid]]

    def http_client_name(self) -> str:
        return getattr(self.http_client, "name", type(self.http_client).__name__)

    def status_report(self) -> dict[str, Any]:
        rows = []
        for sid in self.source_ids:
            src = self._sources[sid]
            rows.append({
                "id": sid,
                "name": src.name,
                "source_badge": src.source_badge,
                "enabled": self._effective_enabled[sid],
                "config_enabled": src.enabled,
                "flag_enabled": sid in self.env_enabled or sid in self.cli_enabled,
                "approval_status": src.approval_status,
                "interval_sec": src.interval_sec,
                "interval_min": src.interval_sec // 60,
                "board_url": src.board_url,
                "approval_received_at": src.approval_received_at,
                "parser": src.parser,
                "permanently_excluded": src.permanently_excluded,
                "rejection_reason": src.rejection_reason,
            })
        return {
            "schema": "truedeal.community_link_adapter.status.v1",
            "live_fetch_enabled_in_build": LIVE_FETCH_ENABLED_IN_BUILD,
            "http_client": self.http_client_name(),
            "total_sources": len(self._sources),
            "enabled_count": len(self.enabled_ids()),
            "enabled_ids": self.enabled_ids(),
            "interval_bounds_sec": [ENFORCED_MIN_INTERVAL_SEC, ENFORCED_MAX_INTERVAL_SEC],
            "allowed_output_fields": list(ALLOWED_OUTPUT_FIELDS),
            "price_history_storage": False,
            "http_calls_total": self._http_calls_total,
            "sources": rows,
        }

    # ── 정제·가드 ──
    def sanitize_items(
        self,
        raw_items: Any,
        source: CommunitySource,
        *,
        on_forbidden: str | None = None,
        now: dt.datetime | None = None,
    ) -> list[CommunityLink]:
        """원시 항목 목록 → CommunityLink 목록. 금지 키는 정책에 따라 거부/폐기."""
        mode = on_forbidden or self.on_forbidden
        if mode not in ("reject", "strip"):
            raise ConfigPolicyError(f"on_forbidden must be 'reject' or 'strip', got {mode!r}")
        if isinstance(raw_items, (str, bytes, Mapping)) or not isinstance(raw_items, Sequence):
            raise AdapterError("http_client.fetch must return a list of raw item dicts")

        links: list[CommunityLink] = []
        seen = self._seen_keys[source.id]
        for idx, raw in enumerate(raw_items):
            if not isinstance(raw, Mapping):
                raise InvalidLinkError(f"raw item[{idx}] must be a mapping")
            dirty_paths = scan_forbidden_paths(raw)
            if dirty_paths:
                if mode == "reject":
                    raise ForbiddenFieldError(
                        f"forbidden field(s) in raw item[{idx}] from {source.id}: {dirty_paths}"
                    )
                # strip 모드: 금지 키는 아래 화이트리스트 매핑에서 아예 읽지 않아 폐기된다.
            title = clean_title(raw.get("title"))
            published_raw = raw.get("published_at", raw.get("date", raw.get("written_at")))
            published_at = normalize_published_at(published_raw)
            url_raw = raw.get("source_url", raw.get("url", raw.get("link")))
            source_url = validate_source_url(url_raw, source.allowed_hosts)
            item_key = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:16]
            if item_key in seen:
                continue
            seen.add(item_key)
            links.append(
                CommunityLink(
                    title=title,
                    published_at=published_at,
                    source_url=source_url,
                    source_badge=source.source_badge,  # 출처 배지는 설정값 강제(원시 값 무시)
                    source_id=source.id,
                    item_key=item_key,
                )
            )
            if len(links) >= self.max_items_per_source:
                break
        return links

    def serialize(self, items: Sequence[Mapping[str, Any]]) -> str:
        """링크 카드 payload 목록을 JSON 문자열로 직렬화(4개 필드만, 재검증)."""
        payload = [dict(it) for it in items]
        assert_clean_payload(payload)
        return json.dumps(payload, ensure_ascii=False, indent=2)

    # ── 수집 ──
    def fetch(
        self,
        source_id: str,
        *,
        now: dt.datetime | None = None,
        http_client: Any | None = None,
    ) -> FetchOutcome:
        """1곳에 대해 저부하 수집 경로를 1회 실행한다.

        - OFF 소스: 네트워크 호출 없이 ``disabled`` 반환(0 HTTP).
        - 간격 내 재시도: ``cooldown_skipped`` 반환(0 HTTP).
        - 기본 stub: ``LiveFetchDisabledError`` 를 던져 라이브 호출을 차단.
        """
        src = self.source(source_id)
        if not self._effective_enabled[source_id]:
            return FetchOutcome(source_id=source_id, status="disabled", reason="source_disabled", http_calls=0)

        moment = _to_utc(now)
        last = self._last_attempt.get(source_id)
        if last is not None:
            elapsed = (moment - last).total_seconds()
            if elapsed < src.interval_sec:
                remaining = int(src.interval_sec - elapsed)
                return FetchOutcome(
                    source_id=source_id,
                    status="cooldown_skipped",
                    reason=f"cooldown active: {remaining}s remaining of {src.interval_sec}s interval",
                    http_calls=0,
                )

        client = http_client if http_client is not None else self.http_client
        # 실제 호출 직전에 시도 시각을 기록해 실패·차단도 다음 간격까지 재시도를 막는다.
        self._last_attempt[source_id] = moment
        raw_items = client.fetch(src.client_view(self.max_items_per_source))
        self._http_calls_total += 1
        links = self.sanitize_items(raw_items, src, now=moment)
        payload = [link.to_payload() for link in links]
        assert_clean_payload(payload)
        return FetchOutcome(source_id=source_id, status="ok", items=payload, http_calls=1)

    def fetch_or_raise_if_disabled(self, source_id: str, **kwargs: Any) -> FetchOutcome:
        """명시적으로 OFF 소스 수집 시도를 예외로 알리고 싶을 때 사용."""
        if not self.is_enabled(source_id):
            raise SourceDisabledError(f"source {source_id!r} is disabled (approval required)")
        return self.fetch(source_id, **kwargs)

    def run_all(self, *, now: dt.datetime | None = None, http_client: Any | None = None) -> list[FetchOutcome]:
        """6곳 순서대로 fetch 경로를 태운다. 기본 설정에서는 6곳 모두 disabled(0 HTTP)."""
        outcomes: list[FetchOutcome] = []
        for sid in self.source_ids:
            try:
                outcomes.append(self.fetch(sid, now=now, http_client=http_client))
            except LiveFetchDisabledError as exc:
                outcomes.append(
                    FetchOutcome(
                        source_id=sid,
                        status="blocked_live_fetch_disabled",
                        reason=str(exc),
                        http_calls=0,
                    )
                )
        return outcomes

    def dry_run(self, *, now: dt.datetime | None = None) -> dict[str, Any]:
        """네트워크 없이 6곳의 상태·차단 결과를 요약 JSON 으로 돌려준다."""
        outcomes = self.run_all(now=now)
        return {
            "schema": "truedeal.community_link_adapter.dry_run.v1",
            "live_fetch_enabled_in_build": LIVE_FETCH_ENABLED_IN_BUILD,
            "http_client": self.http_client_name(),
            "total_sources": len(self._sources),
            "enabled_count": len(self.enabled_ids()),
            "enabled_ids": self.enabled_ids(),
            "http_calls": 0,
            "outcomes": [o.summary() for o in outcomes],
        }


# ── CLI ────────────────────────────────────────────────────────────────────────
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="community_link_adapter.py",
        description="TrueDeal 커뮤니티 6곳 저부하 링크 카드 어댑터 (기본 전량 OFF · 라이브 호출 차단)",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="community_sources.json 경로")
    parser.add_argument("--status", action="store_true", help="소스별 ON/OFF 상태를 JSON 으로 출력")
    parser.add_argument(
        "--enable",
        action="append",
        default=[],
        metavar="SOURCE_ID",
        help="이번 실행에서만 해당 커뮤니티 1곳을 ON (예: --enable clien). 와일드카드는 거부됨",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="활성 소스에 대해 fetch 경로를 태워 차단(0 HTTP) 결과를 JSON 으로 확인",
    )
    return parser


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    cli_tokens: list[str] = []
    for chunk in args.enable:
        cli_tokens.extend(split_flag_tokens(chunk))
    try:
        adapter = CommunityLinkAdapter(
            args.config,
            cli_enabled=cli_tokens,
            env=os.environ if env is None else env,
        )
    except AdapterError as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False))
        return 2

    do_status = args.status or not args.dry_run
    if do_status:
        print(json.dumps(adapter.status_report(), ensure_ascii=False, indent=2))
    if args.dry_run:
        report = adapter.dry_run()
        report["ok"] = True
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
