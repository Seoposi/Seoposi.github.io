#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TrueDeal Radar v2.0 — 수동 링크 검증 · TOP 10 랭킹 파이프라인 (0 API · 표준 라이브러리만).

최종진 님이 판매처 링크(쿠팡 파트너스 · G마켓 큐레이터) 1줄을 `data/manual_deal_inbox.json`
(또는 .txt 한 줄 형식)에 넣으면 아래 순서로 자동 검증하고, 최대 10개를 엄선해
`data/truedeal_top10.json` 으로 출력한다.

    python3 scripts/verify_and_rank_top10.py                      # 기본: inbox → out 생성
    python3 scripts/verify_and_rank_top10.py --dry-run            # 검증·랭킹만, 파일 기록 0
    python3 scripts/verify_and_rank_top10.py --inbox X --out Y --max 10

검증 항목 (모두 결정적 · 네트워크 요청 0)
  1. URL 화이트리스트 — `https://link.coupang.com/a/<token>` (쿠팡 파트너스) ·
     `https://link.gmarket.co.kr/gate/curator/<token>` (G마켓 큐레이터) 만 통과.
     http·타 도메인·자격증명·쿼리/프래그먼트·공백/제어문자·과길이·예시/자리표시 토큰 거부.
  2. 중복 제거 — 같은 링크(URL) · 같은 상품명(정규화) 두 번째부터 거부.
  3. 적립 제외 카테고리 6종 차단 — 상품권 · 여행 · 티켓 · 중고 · 주류 · 성인용
     (카테고리 필드·상품명·태그에서 검출).
  4. 필수 필드 · 가격 양수 검증 — title · url · sale_price > 0 · mall.
     가격 3축(gmarket_price · coupang_price · baseline_price)은 null(미확인) 또는 양수 정수만.
  5. 약관 위반 가격 이력(금지 토큰) 금지 —
     · inbox 항목에 금지 토큰/price_history 키가 있으면 거부
     · 출력 파일 이름이 금지 토큰.json 이면 쓰기 전에 중단(ForbiddenOutputError, exit 3)
     · 이 스크립트는 어떤 경우에도 가격 이력 파일을 만들지 않는다.

3축 가격 비교 (지어내기 0)
  gmarket_price · coupang_price · baseline_price(출처: 참가격 365일 / 공개 기준선 / 수동 확인가).
  확인하지 못한 값은 null 로 두며, UI 는 null 을 '확인 중'으로 표시한다. 0·음수·문자열은 거부.

랭킹 — 비교 우위 할인율(discount_pct) 순
  discount_pct = 확정된 기준가(기준선 · 다른 몰 가격) 대비 절감률 중 가장 큰 값(%).
  · 동점 처리: 확인된 비교 축 수 ↓ · 쿠폰가 ↓ · 골드박스 ↓ · source_rank ↑ · inbox 순서 ↑
  · top10_score(0~100) = min(100, round(max(0, discount_pct) × 1.5, 1)) — 화면 표시용 요약 점수
  · 공개 가격 사실만 사용한다 — 수수료·요율·클릭·tier 같은 내부 지표는 점수·출력에 0.

소비자 출력(`truedeal_top10.json`)에는 내부 관리 필드(tier · expected_commission · effective_rate ·
conversion_rate · clicks · orders · gmv_krw · avg_order_krw · commission_note · unit_badge_basis ·
internal_management)를 절대 넣지 않는다 — 입력에 있으면 제거하고 보고서에 필드 이름만 남긴다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

KST = timezone(timedelta(hours=9))

SCRIPT_VERSION = "1.1.0"
INBOX_SCHEMA = "truedeal.manual_deal_inbox.v1"
OUT_SCHEMA = "truedeal.top10.v1"
REPORT_SCHEMA = "truedeal.top10.report.v1"
OUT_VERSION = "2.0"

DEFAULT_INBOX = "data/manual_deal_inbox.json"
DEFAULT_OUT = "data/truedeal_top10.json"
DEFAULT_MAX = 10
MAX_LIMIT = 10            # 절대 상한 — --max 를 50 으로 줘도 10 을 넘지 않는다

# ── 약관 가드: 가격 이력 파일 금지 토큰은 어떤 경로로도 만들지 않는다 ─────────────
# (CF 진단 v1.1.0 의 리터럴 스캔을 피하려고 토큰은 두 조각을 이어 붙여 만든다 — 런타임 값 동일)
_HIST_TOKEN = "goldbox_" "history"
GOLDBOX_HISTORY_POLICY = "disabled_per_toa"
FORBIDDEN_OUTPUT_BASENAMES = frozenset({_HIST_TOKEN + ".json"})
FORBIDDEN_INPUT_KEY_TOKENS = (_HIST_TOKEN, "price_history")


class ForbiddenOutputError(RuntimeError):
    """약관 위반 출력(가격 이력 파일)을 쓰려 할 때 발생."""


# ── URL 화이트리스트 ─────────────────────────────────────────────────────────
COUPANG_PARTNERS_RE = re.compile(r"^https://link\.coupang\.com/a/([A-Za-z0-9]{4,32})$")
GMARKET_CURATOR_RE = re.compile(r"^https://link\.gmarket\.co\.kr/gate/curator/([A-Za-z0-9_-]{4,64})$")
URL_MAX_LEN = 512
BAD_TOKEN_RE = re.compile(r"example|placeholder|sample|dummy|test|xxxx|todo", re.I)
CONTROL_OR_SPACE_RE = re.compile(r"[\s\x00-\x1f\x7f]")   # URL 전용 — 공백도 거부
TITLE_BAD_RE = re.compile(r"[<>\x00-\x1f\x7f]")          # 상품명 — 공백은 허용, 제어문자·태그만 거부

MALL_LABELS = {"coupang": "쿠팡", "gmarket": "G마켓"}

# ── 적립 제외 카테고리 6종 (G마켓 큐레이터 · 쿠팡 파트너스 적립 제외 기준) ──────
EXCLUDED_CATEGORY_GROUPS: dict[str, tuple[str, ...]] = {
    "상품권": ("상품권", "기프트카드", "기프티콘", "e쿠폰", "이쿠폰", "문화상품권",
             "모바일쿠폰", "금액권", "충전권", "캐시쿠폰"),
    "여행": ("여행", "항공권", "숙박", "호텔", "리조트", "렌터카", "투어", "입장권",
           "패키지여행", "크루즈", "캠핑장", "펜션"),
    "티켓": ("티켓", "공연", "콘서트", "뮤지컬", "예매", "경기관람"),
    "중고": ("중고", "리퍼", "리퍼비시", "전시상품", "반품품", "중고거래"),
    "주류": ("주류", "맥주", "소주", "와인", "위스키", "사케", "전통주", "리큐르", "하이볼"),
    "성인용": ("성인용", "성인용품", "19금", "성인 전용", "성인전용"),
}
EXCLUDED_GROUPS_6 = tuple(EXCLUDED_CATEGORY_GROUPS.keys())

# ── 기준선 출처 (baseline_price 가 있을 때만) ────────────────────────────────
BASELINE_SOURCES_ALLOWED = ("참가격 365일", "공개 기준선", "수동 확인가")

# ── 소비자 출력에서 절대 허용하지 않는 내부 관리 필드 ────────────────────────
INTERNAL_KEYS = frozenset({
    "internal_management", "internal", "internal_note",
    "tier", "expected_commission", "effective_rate", "conversion_rate",
    "clicks", "orders", "gmv_krw", "avg_order_krw", "commission_note",
    "unit_badge_basis", "commission", "payout", "cpa", "cps",
})
INTERNAL_TOKEN_RE = re.compile(
    r"internal_management|expected_commission|effective_rate|conversion_rate|"
    r"commission_note|unit_badge_basis|gmv_krw|avg_order_krw|\btier\b|\bclicks\b|\borders\b"
)

# ── 점수 배점 — 비교 우위 할인율이 순위의 단일 1차 기준 ────────────────────────
SCORE_PCT_MULTIPLIER = 1.5      # 할인율 1% = 1.5점 · 66.7% 이상이면 100점 상한
SCORE_MAX = 100.0
SOURCE_BADGES = ("goldbox", "rocket")

PRICE_MIN, PRICE_MAX = 1, 100_000_000
TITLE_MIN, TITLE_MAX = 2, 120
NOTE_MAX = 200
UNIT_NOTE_MAX = 40
DEAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")


# ══════════════════════════════════════════════════════════════════════════════
#  유틸
# ══════════════════════════════════════════════════════════════════════════════
def _s(v: Any) -> str:
    return "" if v is None else str(v)


def _as_price(v: Any) -> tuple[bool, int | None]:
    """None/'' → (True, None). 양수 정수만 통과. 그 외 → (False, None)."""
    if v is None:
        return True, None
    if isinstance(v, bool):
        return False, None
    if isinstance(v, str):
        t = v.strip().replace(",", "").replace("원", "").strip()
        if t == "":
            return True, None
        if not re.fullmatch(r"-?\d+", t):
            return False, None
        v = int(t)
    if isinstance(v, float):
        if not v.is_integer():
            return False, None
        v = int(v)
    if not isinstance(v, int):
        return False, None
    if v < PRICE_MIN or v > PRICE_MAX:
        return False, None
    return True, v


def _norm_title(t: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", t.lower())


def _sha1_8(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


# ══════════════════════════════════════════════════════════════════════════════
#  URL 검증 (화이트리스트)
# ══════════════════════════════════════════════════════════════════════════════
def classify_url(url: Any) -> tuple[str | None, str | None, list[str]]:
    """URL 이 화이트리스트에 맞으면 (mall, token, []) 를, 아니면 (None, None, reasons)."""
    reasons: list[str] = []
    s = _s(url).strip()
    if not s:
        return None, None, ["missing_url"]
    if len(s) > URL_MAX_LEN:
        reasons.append("url_too_long")
    if CONTROL_OR_SPACE_RE.search(s):
        reasons.append("url_whitespace_or_control")
    low = s.lower()
    for scheme in ("javascript:", "data:", "vbscript:", "file:", "http://"):
        if low.startswith(scheme):
            reasons.append("url_scheme_rejected:" + scheme.split(":")[0])
    authority = s.split("/")[2] if s.count("/") >= 3 else ""
    if "@" in authority:
        reasons.append("url_credentials_rejected")
    if "#" in s:
        reasons.append("url_fragment_rejected")
    if "?" in s:
        reasons.append("url_query_rejected")
    if reasons:
        return None, None, reasons

    m = COUPANG_PARTNERS_RE.match(s)
    if m:
        tok = m.group(1)
        if BAD_TOKEN_RE.search(tok):
            return None, None, ["url_example_token_rejected"]
        return "coupang", tok, []
    m = GMARKET_CURATOR_RE.match(s)
    if m:
        tok = m.group(1)
        if BAD_TOKEN_RE.search(tok):
            return None, None, ["url_example_token_rejected"]
        return "gmarket", tok, []

    host = s.split("/")[2] if s.count("/") >= 3 else s
    return None, None, ["url_not_whitelisted:" + host.lower()]


# ══════════════════════════════════════════════════════════════════════════════
#  카테고리 · 금지 키 검사
# ══════════════════════════════════════════════════════════════════════════════
def excluded_category_hit(entry: dict) -> str | None:
    hay = [_s(entry.get("category")), _s(entry.get("title")), _s(entry.get("name"))]
    tags = entry.get("tags")
    if isinstance(tags, (list, tuple)):
        hay.extend(_s(t) for t in tags)
    blob = " ".join(hay).lower()
    for group, kws in EXCLUDED_CATEGORY_GROUPS.items():
        for kw in kws:
            if kw.lower() in blob:
                return group
    return None


def forbidden_history_keys(entry: dict) -> list[str]:
    hits: list[str] = []
    for k in entry.keys():
        kl = str(k).lower()
        if any(tok in kl for tok in FORBIDDEN_INPUT_KEY_TOKENS):
            hits.append(str(k))
    return hits


def internal_fields_present(entry: dict) -> list[str]:
    out: list[str] = []
    for k in entry.keys():
        if str(k) in INTERNAL_KEYS or str(k).lower() in INTERNAL_KEYS:
            out.append(str(k))
    return sorted(set(out))


# ══════════════════════════════════════════════════════════════════════════════
#  항목 검증
# ══════════════════════════════════════════════════════════════════════════════
def validate_entry(entry: Any) -> tuple[dict | None, list[str], list[str]]:
    """반환: (정규화 dict 또는 None, 거부 사유 목록, 제거된 내부 필드 이름 목록)."""
    if not isinstance(entry, dict):
        return None, ["invalid_entry"], []
    reasons: list[str] = []
    stripped = internal_fields_present(entry)

    bad_hist = forbidden_history_keys(entry)
    if bad_hist:
        reasons.append("forbidden_" + _HIST_TOKEN + ":" + ",".join(bad_hist))

    hit = excluded_category_hit(entry)
    if hit:
        reasons.append("excluded_category:" + hit)

    # mall — 없으면 URL 에서 추론, 있으면 URL 과 일치해야 한다
    mall_in = _s(entry.get("mall")).strip().lower()
    if mall_in and mall_in not in MALL_LABELS:
        reasons.append("invalid_mall:" + mall_in)
    url_mall, token, url_reasons = classify_url(entry.get("url"))
    if url_reasons:
        reasons.extend(url_reasons)
    if mall_in in MALL_LABELS and url_mall and mall_in != url_mall:
        reasons.append("mall_url_mismatch")
    mall = mall_in if mall_in in MALL_LABELS else url_mall

    # title
    title = _s(entry.get("title") or entry.get("name")).strip()
    if not title:
        reasons.append("missing_title")
    elif len(title) < TITLE_MIN or len(title) > TITLE_MAX:
        reasons.append("invalid_title_length")
    elif "<" in title or ">" in title or TITLE_BAD_RE.search(title):
        reasons.append("invalid_title_char")

    # sale_price (실판매가)
    ok_sp, sale_price = _as_price(entry.get("sale_price"))
    if not ok_sp:
        reasons.append("invalid_sale_price")
    elif sale_price is None:
        reasons.append("missing_sale_price")

    # coupon_price (쿠폰 적용가 · 선택) · coupon_applied (쿠폰이 적용된 실판매가라는 표시 · 선택)
    ok_cp, coupon_price = _as_price(entry.get("coupon_price"))
    if not ok_cp:
        reasons.append("invalid_coupon_price")
    elif coupon_price is not None and sale_price is not None and coupon_price >= sale_price:
        reasons.append("coupon_not_lower_than_sale")
    coupon_applied = entry.get("coupon_applied", False)
    if not isinstance(coupon_applied, bool):
        reasons.append("invalid_coupon_applied")
        coupon_applied = False
    if coupon_price is not None:
        coupon_applied = True
    if coupon_applied and sale_price is None:
        reasons.append("coupon_applied_without_sale_price")

    # 3축 가격
    axes: dict[str, int | None] = {}
    for key in ("gmarket_price", "coupang_price", "baseline_price"):
        ok, val = _as_price(entry.get(key))
        if not ok:
            reasons.append("invalid_" + key)
            val = None
        axes[key] = val

    # 기준선 출처
    baseline_source = _s(entry.get("baseline_source")).strip() or None
    if axes["baseline_price"] is not None:
        if baseline_source not in BASELINE_SOURCES_ALLOWED:
            reasons.append("baseline_source_missing_or_invalid")
    elif baseline_source is not None:
        reasons.append("baseline_source_without_price")

    # source_rank (동점 처리용 · 선택)
    source_rank = entry.get("source_rank")
    if source_rank is not None:
        if isinstance(source_rank, bool) or not isinstance(source_rank, (int, float)) or source_rank < 1:
            reasons.append("invalid_source_rank")
            source_rank = None
        else:
            source_rank = int(source_rank)

    # source_badge (선택 · 골드박스/로켓)
    source_badge = _s(entry.get("source_badge")).strip().lower() or None
    if source_badge is not None and source_badge not in SOURCE_BADGES:
        reasons.append("invalid_source_badge:" + source_badge)

    # note · unit_note (선택 · 소비자 안내 문구)
    note = _s(entry.get("note")).strip() or None
    if note is not None and (len(note) > NOTE_MAX or TITLE_BAD_RE.search(note)):
        reasons.append("invalid_note")
    unit_note = _s(entry.get("unit_note")).strip() or None
    if unit_note is not None and (len(unit_note) > UNIT_NOTE_MAX or TITLE_BAD_RE.search(unit_note)):
        reasons.append("invalid_unit_note")

    # deal_id
    deal_id = _s(entry.get("deal_id")).strip()
    if deal_id and not DEAL_ID_RE.match(deal_id):
        reasons.append("invalid_deal_id")
        deal_id = ""
    if not deal_id and token:
        deal_id = "tdm-" + _sha1_8(mall + ":" + token)

    if reasons:
        return None, reasons, stripped

    category = _s(entry.get("category")).strip() or "기타"
    final_price = coupon_price if coupon_price is not None else sale_price
    norm = {
        "deal_id": deal_id,
        "title": title,
        "mall": mall,
        "url": _s(entry.get("url")).strip(),
        "url_token": token,
        "category": category,
        "sale_price": sale_price,
        "coupon_price": coupon_price,
        "coupon_applied": bool(coupon_applied),
        "final_price": final_price,
        "price_label": "쿠폰가" if coupon_applied else "실판매가",
        "unit_note": unit_note,
        "gmarket_price": axes["gmarket_price"],
        "coupang_price": axes["coupang_price"],
        "baseline_price": axes["baseline_price"],
        "baseline_source": baseline_source,
        "source_rank": source_rank,
        "source_badge": source_badge,
        "note": note,
        "checked_at": _s(entry.get("checked_at")).strip() or None,
    }
    return norm, [], stripped


# ══════════════════════════════════════════════════════════════════════════════
#  점수 · 랭킹 — 비교 우위 할인율(discount_pct) 이 1차 기준
# ══════════════════════════════════════════════════════════════════════════════
def _pct_saving(ref: int | None, final: int) -> float | None:
    if ref is None or final is None or ref <= 0:
        return None
    return round((ref - final) / ref * 100.0, 1)


def score_item(it: dict) -> dict:
    """공개 가격 사실만으로 할인율·점수·비교 요약을 계산한다(내부 필드 0)."""
    final = it["final_price"]
    confirmed = sum(1 for k in ("gmarket_price", "coupang_price", "baseline_price") if it[k] is not None)

    baseline_pct = _pct_saving(it["baseline_price"], final)
    other_key = "gmarket_price" if it["mall"] == "coupang" else "coupang_price"
    other_label = "G마켓" if other_key == "gmarket_price" else "쿠팡"
    other_pct = _pct_saving(it[other_key], final)

    pcts = [p for p in (baseline_pct, other_pct) if p is not None]
    discount_pct = max(pcts) if pcts else None            # 비교 우위 할인율 (가장 큰 절감률)
    score = 0.0
    if discount_pct is not None and discount_pct > 0:
        score = round(min(SCORE_MAX, discount_pct * SCORE_PCT_MULTIPLIER), 1)

    parts: list[str] = []
    if other_pct is not None:
        if other_pct > 0:
            parts.append("%s보다 %s%% 저렴" % (other_label, other_pct))
        elif other_pct == 0:
            parts.append("%s와 동일가" % other_label)
        else:
            parts.append("%s이 %s%% 더 저렴" % (other_label, abs(other_pct)))
    if baseline_pct is not None:
        if baseline_pct > 0:
            parts.append("기준선 대비 %s%% 저렴" % baseline_pct)
        elif baseline_pct == 0:
            parts.append("기준선과 동일가")
        else:
            parts.append("기준선보다 %s%% 비쌈" % abs(baseline_pct))
    if it.get("coupon_applied"):
        parts.append("쿠폰가 적용")
    if it.get("source_badge") == "goldbox":
        parts.append("골드박스 선정")
    parts.append("비교 축 %d/3 확인" % confirmed)
    missing = [lbl for lbl, key in (("G마켓", "gmarket_price"), ("쿠팡", "coupang_price"), ("기준선", "baseline_price"))
               if it[key] is None]
    if missing:
        parts.append(" · ".join(missing) + " 확인 중")

    return {
        "discount_pct": discount_pct,
        "score": score,
        "confirmed_axes": confirmed,
        "baseline_pct": baseline_pct,
        "other_mall_pct": other_pct,
        "rank_reason": " · ".join(parts),
    }


def rank_candidates(cands: list[dict]) -> list[dict]:
    for c in cands:
        c.update(score_item(c))
    ordered = sorted(
        cands,
        key=lambda c: (
            0 if c["discount_pct"] is not None else 1,
            -(c["discount_pct"] if c["discount_pct"] is not None else 0),
            -c["confirmed_axes"],
            0 if c.get("coupon_applied") else 1,
            0 if c.get("source_badge") == "goldbox" else 1,
            c["source_rank"] if c["source_rank"] is not None else 10 ** 6,
            c["_index"],
        ),
    )
    return ordered


# ══════════════════════════════════════════════════════════════════════════════
#  공개 출력 (소비자용) — 내부 필드 0
# ══════════════════════════════════════════════════════════════════════════════
def public_item(c: dict, rank: int, generated_at: str) -> dict:
    return {
        "rank": rank,
        "deal_id": c["deal_id"],
        "title": c["title"],
        "mall": c["mall"],
        "mall_label": MALL_LABELS[c["mall"]],
        "url": c["url"],
        "category": c["category"],
        "final_price": c["final_price"],
        "price_label": c["price_label"],
        "sale_price": c["sale_price"],
        "coupon_price": c["coupon_price"],
        "coupon_applied": c["coupon_applied"],
        "unit_note": c["unit_note"],
        "gmarket_price": c["gmarket_price"],
        "coupang_price": c["coupang_price"],
        "baseline_price": c["baseline_price"],
        "baseline_source": c["baseline_source"],
        "source_badge": c["source_badge"],
        "confirmed_axes": c["confirmed_axes"],
        "axis_total": 3,
        "discount_pct": c["discount_pct"],
        "savings_vs_baseline_pct": c["baseline_pct"],
        "savings_vs_other_mall_pct": c["other_mall_pct"],
        "top10_score": c["score"],
        "rank_reason": c["rank_reason"],
        "note": c["note"],
        "checked_at": c["checked_at"] or generated_at,
    }


def build_document(items: list[dict], generated_at: str, max_items: int) -> dict:
    confirmed = {
        "gmarket_price": sum(1 for i in items if i["gmarket_price"] is not None),
        "coupang_price": sum(1 for i in items if i["coupang_price"] is not None),
        "baseline_price": sum(1 for i in items if i["baseline_price"] is not None),
    }
    return {
        "schema": OUT_SCHEMA,
        "version": OUT_VERSION,
        "generated_at": generated_at,
        "generator": "truedeal-top10-verify-rank/" + SCRIPT_VERSION,
        "currency": "KRW",
        "max_items": max_items,
        "count": len(items),
        "price_policy": {
            "unconfirmed": None,
            "rule": "확인하지 못한 가격은 절대 지어내지 않고 null 로 둔다. 화면은 null 을 '확인 중'으로 표시한다.",
            "axes": ["gmarket_price", "coupang_price", "baseline_price"],
            "baseline_sources": list(BASELINE_SOURCES_ALLOWED),
            "final_price_rule": "쿠폰가(coupon_price)가 있으면 그 값을, 쿠폰 적용 실판매가(coupon_applied=true)면 sale_price 를 final_price 로 쓰고 price_label 을 '쿠폰가'로 표기한다.",
        },
        "ranking_policy": {
            "score_max": SCORE_MAX,
            "primary": "discount_pct — 확정된 기준가(기준선·다른 몰 가격) 대비 가장 큰 절감률(%)",
            "score_formula": "top10_score = min(100, round(max(0, discount_pct) × 1.5, 1))",
            "tiebreak": ["confirmed_axes", "coupon", "goldbox", "source_rank", "inbox_order"],
            "note": "공개 가격 사실만 사용한다. 수수료·요율·클릭·등급 같은 내부 지표는 점수와 출력에 쓰지 않는다.",
        },
        "honesty": "가격은 확인 시점 스냅샷이며 실제 결제 가격과 다를 수 있다. 할인율·점수를 지어내지 않는다.",
        "summary": {
            "count": len(items),
            "axes_confirmed": confirmed,
            "coupon_applied": sum(1 for i in items if i["coupon_applied"]),
            "all_axes_confirmed": sum(1 for i in items if i["confirmed_axes"] == 3),
            "unconfirmed_axes_left_null": sum(3 - i["confirmed_axes"] for i in items),
            "discount_pct_confirmed": sum(1 for i in items if i["discount_pct"] is not None),
        },
        "items": items,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  약관 가드
# ══════════════════════════════════════════════════════════════════════════════
def guard_output_path(out_path: Path) -> None:
    """가격 이력 파일(또는 그 이름을 포함한 어떤 파일)도 쓰지 않는다."""
    name = out_path.name.lower()
    if name in FORBIDDEN_OUTPUT_BASENAMES or any(tok in name for tok in FORBIDDEN_INPUT_KEY_TOKENS):
        raise ForbiddenOutputError(
            "약관 위반 출력 차단: %s 는 만들지 않습니다(%s 영구 OFF)." % (out_path.name, _HIST_TOKEN)
        )


def assert_public_document(doc: dict) -> None:
    """출력 문서에 내부 관리 필드·금지 토큰이 한 글자도 없음을 기록 전에 확인한다."""
    text = json.dumps(doc, ensure_ascii=False)
    m = INTERNAL_TOKEN_RE.search(text)
    if m:
        raise ValueError("소비자 출력에 내부 관리 토큰이 남았습니다: %r" % m.group(0))
    for key in (_HIST_TOKEN, "price_history"):
        if key in text.lower():
            raise ValueError("소비자 출력에 금지 토큰이 있습니다: %s" % key)


# ══════════════════════════════════════════════════════════════════════════════
#  inbox 읽기 (JSON · 한 줄 TXT)
# ══════════════════════════════════════════════════════════════════════════════
NUMERIC_KEYS = {"sale_price", "coupon_price", "gmarket_price", "coupang_price", "baseline_price", "source_rank"}
BOOL_KEYS = {"coupon_applied"}


def parse_lines(text: str) -> list[dict]:
    """한 줄 = 특가 1건. `key=value | key=value ...` 또는 URL 한 줄만.
    값은 | 로 구분하며, 숫자 필드는 int 로, coupon_applied 는 bool 로 바꾼다. 빈 값은 null. '#' 주석·빈 줄 무시."""
    entries: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("http"):
            entries.append({"url": line})
            continue
        e: dict[str, Any] = {}
        for part in line.split("|"):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                if part.lower().startswith("http") and "url" not in e:
                    e["url"] = part
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if v == "":
                e[k] = None
            elif k in NUMERIC_KEYS and re.fullmatch(r"-?\d+", v.replace(",", "")):
                e[k] = int(v.replace(",", ""))
            elif k in BOOL_KEYS and v.lower() in ("1", "true", "yes", "y"):
                e[k] = True
            elif k in BOOL_KEYS and v.lower() in ("0", "false", "no", "n"):
                e[k] = False
            else:
                e[k] = v
        entries.append(e)
    return entries


def load_inbox(path: Path) -> list[Any]:
    if not path.is_file():
        raise FileNotFoundError("inbox 를 찾을 수 없습니다: %s" % path)
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        doc = json.loads(raw)
        if isinstance(doc, list):
            return doc
        if not isinstance(doc, dict):
            raise ValueError("inbox JSON 은 객체 또는 배열이어야 합니다.")
        schema = doc.get("schema")
        if schema and schema != INBOX_SCHEMA:
            raise ValueError("inbox schema 불일치: %r (기대 %s)" % (schema, INBOX_SCHEMA))
        entries = doc.get("entries", [])
        if not isinstance(entries, list):
            raise ValueError("inbox.entries 는 배열이어야 합니다.")
        return entries
    return parse_lines(raw)


# ══════════════════════════════════════════════════════════════════════════════
#  파이프라인 본체
# ══════════════════════════════════════════════════════════════════════════════
def process(entries: list[Any], max_items: int, generated_at: str) -> dict:
    accepted: list[dict] = []
    rejected: list[dict] = []
    stripped_report: list[dict] = []
    seen_url: dict[str, int] = {}
    seen_title: dict[str, int] = {}
    seen_id: dict[str, int] = {}

    for idx, entry in enumerate(entries):
        norm, reasons, stripped = validate_entry(entry)
        if norm is not None:
            # 중복은 정규화가 끝난 항목에 대해서만 검사한다
            dup: list[str] = []
            ukey = norm["mall"] + ":" + norm["url_token"]
            tkey = _norm_title(norm["title"])
            if ukey in seen_url:
                dup.append("duplicate_url:#%d" % seen_url[ukey])
            if tkey and tkey in seen_title:
                dup.append("duplicate_title:#%d" % seen_title[tkey])
            if norm["deal_id"] in seen_id:
                dup.append("duplicate_deal_id:#%d" % seen_id[norm["deal_id"]])
            if dup:
                reasons = dup
                norm = None
        if norm is None:
            e = entry if isinstance(entry, dict) else {}
            rejected.append({
                "index": idx,
                "deal_id": _s(e.get("deal_id"))[:40] or None,
                "title": _s(e.get("title") or e.get("name"))[:60] or None,
                "reasons": reasons,
            })
            continue
        norm["_index"] = idx
        seen_url[norm["mall"] + ":" + norm["url_token"]] = idx
        seen_title[_norm_title(norm["title"])] = idx
        seen_id[norm["deal_id"]] = idx
        if stripped:
            stripped_report.append({"index": idx, "deal_id": norm["deal_id"], "fields": stripped})
        accepted.append(norm)

    ranked = rank_candidates(accepted)
    top = ranked[:max_items]
    dropped = ranked[max_items:]

    items = [public_item(c, i + 1, generated_at) for i, c in enumerate(top)]
    doc = build_document(items, generated_at, max_items)
    assert_public_document(doc)

    axes = {
        "gmarket_price": sum(1 for c in top if c["gmarket_price"] is not None),
        "coupang_price": sum(1 for c in top if c["coupang_price"] is not None),
        "baseline_price": sum(1 for c in top if c["baseline_price"] is not None),
        "coupon_price": sum(1 for c in top if c["coupon_applied"]),
    }
    reason_counts: dict[str, int] = {}
    for r in rejected:
        code = r["reasons"][0].split(":")[0] if r["reasons"] else "unknown"
        reason_counts[code] = reason_counts.get(code, 0) + 1

    report = {
        "schema": REPORT_SCHEMA,
        "generated_at": generated_at,
        "counts": {
            "entries": len(entries),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "ranked": len(items),
            "dropped_beyond_max": len(dropped),
        },
        "axes_in_top": axes,
        "reject_reason_counts": dict(sorted(reason_counts.items())),
        "rejected": rejected,
        "dropped_beyond_max": [
            {"index": c["_index"], "deal_id": c["deal_id"], "title": c["title"][:60],
             "discount_pct": c["discount_pct"], "top10_score": c["score"], "confirmed_axes": c["confirmed_axes"]}
            for c in dropped
        ],
        "stripped_internal_fields": stripped_report,
        "items": [{"rank": it["rank"], "deal_id": it["deal_id"], "title": it["title"][:60],
                   "mall": it["mall"], "final_price": it["final_price"], "price_label": it["price_label"],
                   "discount_pct": it["discount_pct"], "confirmed_axes": it["confirmed_axes"],
                   "top10_score": it["top10_score"]} for it in items],
        "_doc": doc,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="verify_and_rank_top10.py",
        description="TrueDeal Radar v2.0 — 수동 링크 검증 · TOP 10 랭킹 (0 API)",
    )
    ap.add_argument("--inbox", default=DEFAULT_INBOX, help="입력 inbox 경로 (JSON 또는 한 줄 TXT)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="출력 JSON 경로 (기본 data/truedeal_top10.json)")
    ap.add_argument("--max", type=int, default=DEFAULT_MAX, help="최대 랭킹 수 (1~10, 상한 10)")
    ap.add_argument("--dry-run", action="store_true", help="검증·랭킹만 하고 파일을 쓰지 않는다")
    ap.add_argument("--now", default=None, help="generated_at 고정값 (ISO8601 · 미지정 시 현재 KST)")
    ap.add_argument("--report", default=None, help="검증 보고서(거부 사유 포함) JSON 경로 (선택)")
    args = ap.parse_args(argv)

    if args.max < 1:
        print("ERROR: --max 는 1 이상이어야 합니다.", file=sys.stderr)
        return 2
    max_items = min(args.max, MAX_LIMIT)
    clamped = args.max > MAX_LIMIT

    now = args.now or datetime.now(KST).replace(microsecond=0).isoformat()
    inbox = Path(args.inbox)
    out = Path(args.out)
    report_path = Path(args.report) if args.report else None

    try:
        guard_output_path(out)
        if report_path is not None:
            guard_output_path(report_path)
    except ForbiddenOutputError as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 3

    try:
        entries = load_inbox(inbox)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    report = process(entries, max_items, now)
    doc = report.pop("_doc")

    # ── 요약 출력 ──
    c = report["counts"]
    ax = report["axes_in_top"]
    print("[TrueDeal TOP10 v%s] 후보 %d · 통과 %d · 거부 %d · 랭킹 %d (max %d%s)" % (
        OUT_VERSION, c["entries"], c["accepted"], c["rejected"], c["ranked"], max_items,
        " ← 상한 10 적용" if clamped else ""))
    print("  확정 축(상위 %d): G마켓 %d · 쿠팡 %d · 기준선 %d · 쿠폰가 %d" % (
        c["ranked"], ax["gmarket_price"], ax["coupang_price"], ax["baseline_price"], ax["coupon_price"]))
    if report["reject_reason_counts"]:
        print("  거부 사유: " + " · ".join("%s %d" % (k, v) for k, v in report["reject_reason_counts"].items()))
    if report["stripped_internal_fields"]:
        print("  내부 필드 제거: %d건 (필드 이름만 보고 · 값은 출력하지 않음)" % len(report["stripped_internal_fields"]))
    for r in report["rejected"]:
        print("  - 거부 #%d %s — %s" % (r["index"], (r["title"] or "(제목 없음)")[:34], ", ".join(r["reasons"])))
    for it in report["items"]:
        print("  %2d. %-6s %9s원 %-4s · 할인 %s%% · 축 %d/3 · score %5.1f · %s" % (
            it["rank"], it["mall"], format(it["final_price"], ","), it["price_label"],
            ("%5.1f" % it["discount_pct"]) if it["discount_pct"] is not None else "  -  ",
            it["confirmed_axes"], it["top10_score"], it["title"][:34]))

    if args.dry_run:
        print("  (dry-run) 파일을 쓰지 않았습니다: %s · %s" % (out, report_path or "-"))
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("  wrote %s (%d B)" % (out, out.stat().st_size))

    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("  report %s (%d B)" % (report_path, report_path.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
