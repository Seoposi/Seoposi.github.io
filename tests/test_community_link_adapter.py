#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""커뮤니티 6곳 저부하 링크 카드 어댑터 검증 테스트.

증명 항목
- 기본 전량 OFF (6/6)
- 1줄 플래그(설정/환경변수/CLI) ON 시 해당 1곳만 활성, 나머지 5곳 OFF
- 10~30분(600~1800초) 간격 하한/상한 강제 + 쿨다운 스킵
- 본문·이미지·댓글·작성자·가격 숫자 필드 유입 시 완전 제거/거부
- 허락 없는 네트워크 호출 차단 증명 (0 API, 0 HTTP) — 소켓 가드 autouse
- 출력 JSON 에 title·published_at·source_url·source_badge 외 금지 필드 0건
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import community_link_adapter as cla  # noqa: E402

CONFIG_PATH = ROOT / "config" / "community_sources.json"
ADAPTER_PATH = ROOT / "community_link_adapter.py"
BASE_CFG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
T0 = dt.datetime(2027, 1, 1, 10, 0, 0, tzinfo=dt.timezone.utc)
ALLOWED = {"title", "published_at", "source_url", "source_badge"}


# ── 공통 가드·목 ────────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """이 테스트 모음에서 소켓 연결이 시도되면 즉시 실패시킨다(0 HTTP 증명)."""
    def deny(*_args, **_kwargs):
        raise AssertionError("network call attempted — adapter must perform 0 HTTP")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    yield


class CountingClient:
    """호출 횟수·소스 id 를 기록하는 주입형 http_client 목."""

    name = "CountingClient"

    def __init__(self, items=None, exc=None):
        self.calls = []
        self.items = items if items is not None else []
        self.exc = exc

    def fetch(self, source):
        self.calls.append(source["id"])
        if self.exc is not None:
            raise self.exc
        out = []
        for i, it in enumerate(self.items):
            if callable(it):
                out.append(it(source, len(self.calls), i))
            else:
                out.append(copy.deepcopy(it))
        return out


def cfg_copy():
    return copy.deepcopy(BASE_CFG)


def raw_item(url="https://www.clien.net/service/board/jirum?sample=1", title="주방 소모품 정리 팁", published_at="2027-01-01", **extra):
    item = {"title": title, "published_at": published_at, "url": url}
    item.update(extra)
    return item


_UNSET = object()


def make_adapter(tmp_path=None, *, cfg=None, items=_UNSET, client=None, env=None, cli_enabled=None, on_forbidden=None):
    """items 를 넘기면 CountingClient 주입, 아무것도 안 넘기면 기본 BlockedHttpClient 유지."""
    if client is None and items is not _UNSET:
        client = CountingClient(items=items)
    adapter = cla.CommunityLinkAdapter(
        config=cfg if cfg is not None else cfg_copy(),
        http_client=client,
        env={} if env is None else env,
        cli_enabled=cli_enabled,
    )
    if on_forbidden:
        adapter.on_forbidden = on_forbidden
    return adapter, client


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k != cla.ENV_ENABLED_VAR}
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


# ── 1. 기본 전량 OFF (6/6) ─────────────────────────────────────────────────────
def test_config_has_exact_six_communities():
    assert tuple(s["id"] for s in BASE_CFG["sources"]) == cla.EXPECTED_SOURCE_IDS
    assert [s["name"] for s in BASE_CFG["sources"]] == ["뽐뿌", "클리앙", "루리웹", "쿨엔조이", "퀘이사존", "에펨코리아"]
    assert [s["source_badge"] for s in BASE_CFG["sources"]] == ["뽐뿌", "클리앙", "루리웹", "쿨엔조이", "퀘이사존", "에펨코리아"]
    assert all(s["enabled"] is False for s in BASE_CFG["sources"])
    # 루리웹(11:18 거절)·에펨코리아(20:32 거절)는 영구 제외 — 나머지 4곳만 허락 대기
    assert [s["approval_status"] for s in BASE_CFG["sources"]] == [
        "pending", "pending", "rejected", "pending", "pending", "rejected",
    ]


def test_default_all_six_off():
    adapter, client = make_adapter()
    assert client is None  # 기본 BlockedHttpClient 유지
    status = adapter.status_report()
    assert status["total_sources"] == 6
    assert status["enabled_count"] == 0
    assert status["enabled_ids"] == []
    assert len(status["sources"]) == 6
    for row in status["sources"]:
        assert row["enabled"] is False
        assert row["config_enabled"] is False
        assert row["flag_enabled"] is False
        assert row["approval_status"] == ("rejected" if row["id"] in ("ruliweb", "fmkorea") else "pending")
        assert 600 <= row["interval_sec"] <= 1800
    assert status["live_fetch_enabled_in_build"] is False
    assert status["http_client"] == "BlockedHttpClient"
    assert status["price_history_storage"] is False
    assert status["allowed_output_fields"] == list(cla.ALLOWED_OUTPUT_FIELDS)
    assert status["http_calls_total"] == 0


def test_disabled_sources_never_call_http_client():
    adapter, client = make_adapter(items=[raw_item()])
    outcomes = adapter.run_all(now=T0)
    assert [o.source_id for o in outcomes] == list(cla.EXPECTED_SOURCE_IDS)
    assert all(o.status == "disabled" for o in outcomes)
    assert all(o.http_calls == 0 for o in outcomes)
    assert all(o.items == [] for o in outcomes)
    assert client.calls == []
    assert adapter.status_report()["http_calls_total"] == 0


def test_disabled_source_helper_raises_and_calls_zero():
    adapter, client = make_adapter(items=[])
    with pytest.raises(cla.SourceDisabledError):
        adapter.fetch_or_raise_if_disabled("clien", now=T0)
    assert client.calls == []
    assert adapter._http_calls_total == 0


# ── 2. 1줄 플래그 ON → 해당 1곳만 활성, 나머지 5곳 OFF ───────────────────────────
def test_one_line_config_flag_enables_only_one():
    cfg = cfg_copy()
    cfg["sources"][1]["enabled"] = True  # clien 한 줄만 ON
    adapter, client = make_adapter(cfg=cfg, items=[raw_item()])
    assert adapter.enabled_ids() == ["clien"]
    rows = {r["id"]: r for r in adapter.status_report()["sources"]}
    assert rows["clien"]["enabled"] is True and rows["clien"]["config_enabled"] is True
    for sid in cla.EXPECTED_SOURCE_IDS:
        if sid == "clien":
            continue
        assert rows[sid]["enabled"] is False
        assert rows[sid]["config_enabled"] is False
        out = adapter.fetch(sid, now=T0)
        assert out.status == "disabled" and out.http_calls == 0
    ok = adapter.fetch("clien", now=T0)
    assert ok.status == "ok" and ok.http_calls == 1 and len(ok.items) == 1
    assert client.calls == ["clien"]


def test_env_flag_enables_only_one():
    adapter, client = make_adapter(env={cla.ENV_ENABLED_VAR: "clien"}, items=[raw_item()])
    assert adapter.enabled_ids() == ["clien"]
    for sid in cla.EXPECTED_SOURCE_IDS:
        if sid != "clien":
            assert adapter.is_enabled(sid) is False
    assert adapter.fetch("ruliweb", now=T0).status == "disabled"
    assert adapter.fetch("clien", now=T0).status == "ok"
    assert client.calls == ["clien"]


def test_env_flag_is_trimmed_lowercased_and_case_insensitive():
    adapter, _ = make_adapter(env={cla.ENV_ENABLED_VAR: "  CLien ;; "})
    assert adapter.enabled_ids() == ["clien"]
    assert adapter.status_report()["enabled_count"] == 1


def test_cli_flag_enables_only_one():
    adapter, client = make_adapter(cli_enabled=["quasarzone"], items=[raw_item(url="https://quasarzone.com/bbs/qb_saleinfo?sample=1")])
    assert adapter.enabled_ids() == ["quasarzone"]
    assert adapter.status_report()["enabled_count"] == 1
    assert adapter.fetch("quasarzone", now=T0).status == "ok"
    assert client.calls == ["quasarzone"]
    for sid in cla.EXPECTED_SOURCE_IDS:
        if sid != "quasarzone":
            assert adapter.fetch(sid, now=T0).status == "disabled"


def test_explicit_multi_flag_allows_only_named_sources():
    adapter, _ = make_adapter(cli_enabled="clien,quasarzone")
    assert adapter.enabled_ids() == ["clien", "quasarzone"]
    assert adapter.status_report()["enabled_count"] == 2


@pytest.mark.parametrize("wild", ["all", "*", "전체", "6곳", "ALL", "everyone", "모두"])
def test_wildcard_flag_rejected_env_and_cli(wild):
    with pytest.raises(cla.UnsafeFlagError):
        make_adapter(env={cla.ENV_ENABLED_VAR: wild})
    with pytest.raises(cla.UnsafeFlagError):
        make_adapter(cli_enabled=[wild])


@pytest.mark.parametrize("bad", ["pomppu", "naver", "clien2", "dcinside"])
def test_unknown_flag_rejected(bad):
    with pytest.raises(cla.UnknownSourceError):
        make_adapter(env={cla.ENV_ENABLED_VAR: bad})
    with pytest.raises(cla.UnknownSourceError):
        make_adapter(cli_enabled=[bad])


# ── 3. 10~30분 간격 강제 + 쿨다운 ────────────────────────────────────────────────
@pytest.mark.parametrize(
    "requested,expected",
    [(0, 600), (-5, 600), (60, 600), (599, 600), (600, 600), (900, 900), (1500, 1500), (1800, 1800), (1801, 1800), (99999, 1800)],
)
def test_clamp_interval_sec(requested, expected):
    assert cla.clamp_interval_sec(requested) == expected
    assert cla.ENFORCED_MIN_INTERVAL_SEC <= cla.clamp_interval_sec(requested) <= cla.ENFORCED_MAX_INTERVAL_SEC


@pytest.mark.parametrize("bad", ["900", None, True, 900.5, [], {}])
def test_clamp_interval_rejects_non_numbers(bad):
    with pytest.raises(cla.IntervalPolicyError):
        cla.clamp_interval_sec(bad)


@pytest.mark.parametrize("bad", [0, 1, 60, 300, 599, -600])
def test_config_interval_below_600_rejected(bad):
    cfg = cfg_copy()
    cfg["sources"][0]["interval_sec"] = bad
    with pytest.raises(cla.IntervalPolicyError):
        make_adapter(cfg=cfg)


@pytest.mark.parametrize("bad", [1801, 3600, 6000])
def test_config_interval_above_1800_rejected(bad):
    cfg = cfg_copy()
    cfg["sources"][0]["interval_sec"] = bad
    with pytest.raises(cla.IntervalPolicyError):
        make_adapter(cfg=cfg)


def test_validate_interval_sec_rejects_out_of_range():
    assert cla.validate_interval_sec(600) == 600
    assert cla.validate_interval_sec(900) == 900
    assert cla.validate_interval_sec(1800) == 1800
    for bad in (120, 599, 1801):
        with pytest.raises(cla.IntervalPolicyError):
            cla.validate_interval_sec(bad)
    with pytest.raises(cla.IntervalPolicyError):
        cla.validate_interval_sec("900")
    with pytest.raises(cla.IntervalPolicyError):
        cla.validate_interval_sec(True)


def test_default_config_intervals_within_10_to_30_minutes():
    adapter, _ = make_adapter()
    for row in adapter.status_report()["sources"]:
        assert 600 <= row["interval_sec"] <= 1800
        assert 10 <= row["interval_min"] <= 30


def test_cooldown_skip_until_interval_elapsed():
    adapter, client = make_adapter(cli_enabled=["clien"], items=[raw_item()])
    first = adapter.fetch("clien", now=T0)
    assert first.status == "ok" and first.http_calls == 1 and len(first.items) == 1
    assert client.calls == ["clien"]

    # 599초 뒤: 간격(900초) 미달 → 쿨다운 스킵, HTTP 0
    skipped = adapter.fetch("clien", now=T0 + dt.timedelta(seconds=599))
    assert skipped.status == "cooldown_skipped"
    assert skipped.http_calls == 0 and skipped.items == []
    assert "cooldown active" in skipped.reason
    assert len(client.calls) == 1

    # 899초 뒤도 스킵
    skipped2 = adapter.fetch("clien", now=T0 + dt.timedelta(seconds=899))
    assert skipped2.status == "cooldown_skipped"
    assert len(client.calls) == 1

    # 900초 정각: 허용 → HTTP 2번째 호출(같은 URL 은 내부 중복 제거)
    allowed = adapter.fetch("clien", now=T0 + dt.timedelta(seconds=900))
    assert allowed.status == "ok" and allowed.http_calls == 1
    assert len(client.calls) == 2
    assert allowed.items == []  # 같은 source_url 중복은 카드로 다시 내보내지 않음
    assert adapter.status_report()["http_calls_total"] == 2


def test_cooldown_is_per_source():
    cfg = cfg_copy()
    cfg["sources"][1]["enabled"] = True  # clien
    cfg["sources"][3]["enabled"] = True  # coolenjoy (루리웹은 영구 제외라 켤 수 없음)
    per_source_urls = {
        "clien": "https://www.clien.net/service/board/jirum?sample=1",
        "coolenjoy": "https://www.coolenjoy.net/bbs/jirum?sample=1",
    }
    items = [lambda src, call, i: raw_item(url=per_source_urls[src["id"]])]
    adapter, client = make_adapter(cfg=cfg, items=items)
    assert adapter.fetch("clien", now=T0).status == "ok"
    # 같은 시각이라도 다른 소스(coolenjoy)는 자기 간격 기준으로 첫 호출 허용
    out = adapter.fetch("coolenjoy", now=T0)
    assert out.status == "ok" and out.http_calls == 1
    # clien 은 10초 뒤 재시도 스킵
    assert adapter.fetch("clien", now=T0 + dt.timedelta(seconds=10)).status == "cooldown_skipped"
    assert client.calls == ["clien", "coolenjoy"]


def test_blocked_attempt_also_starts_cooldown():
    adapter, _ = make_adapter(cli_enabled=["ppomppu"])  # 기본 BlockedHttpClient
    with pytest.raises(cla.LiveFetchDisabledError):
        adapter.fetch("ppomppu", now=T0)
    again = adapter.fetch("ppomppu", now=T0 + dt.timedelta(seconds=30))
    assert again.status == "cooldown_skipped" and again.http_calls == 0
    assert adapter.status_report()["http_calls_total"] == 0


def test_interval_cannot_be_shortened_runtime():
    with pytest.raises(cla.IntervalPolicyError):
        cla.validate_interval_sec(120)
    assert cla.clamp_interval_sec(120) == 600
    cfg = cfg_copy()
    cfg["sources"][0]["interval_sec"] = 120
    with pytest.raises(cla.IntervalPolicyError):
        make_adapter(cfg=cfg)


# ── 4. 금지 필드(본문·이미지·댓글·작성자·가격) 거부/제거 ──────────────────────────
FORBIDDEN_CASES = [
    ("body", "본문 전체 텍스트"),
    ("content", "<p>본문</p>"),
    ("summary", "요약문"),
    ("description", "설명"),
    ("image", "https://cdn.example/img.jpg"),
    ("images", ["https://cdn.example/a.jpg"]),
    ("thumbnail", "https://cdn.example/t.jpg"),
    ("author", "홍길동"),
    ("writer", "작성자아이디"),
    ("nickname", "닉네임"),
    ("user_id", "user123"),
    ("comments", [{"text": "댓글"}]),
    ("comment_count", 12),
    ("reply_count", 3),
    ("views", 1234),
    ("price", 9900),
    ("price_krw", 9900),
    ("discount", 33),
    ("discount_pct", 33),
    ("discount_rate", 33),
    ("history", [{"date": "2026-12-31", "price": 12900}]),
    ("price_history", [{"price": 12900}]),
    ("lowest_price", 8900),
    ("target_price", 8000),
    ("affiliate_url", "https://link.coupang.com/a/xxx"),
    ("coupon", "SAVE10"),
    ("가격", 9900),
    ("할인율", 20),
    ("가격이력", [1, 2, 3]),
    ("댓글", 5),
    ("작성자", "누군가"),
    ("본문", "텍스트"),
    ("이미지", "a.jpg"),
    ("썸네일", "t.jpg"),
    ("salePrice", 9900),
    ("priceHistory", []),
    ("commentCount", 4),
    ("imageUrl", "https://cdn.example/x.jpg"),
    ("authorName", "x"),
]


@pytest.mark.parametrize("field,value", FORBIDDEN_CASES)
def test_forbidden_field_rejected_by_default(field, value):
    raw = raw_item(**{field: value})
    adapter, client = make_adapter(cli_enabled=["clien"], items=[raw])
    with pytest.raises(cla.ForbiddenFieldError) as exc:
        adapter.fetch("clien", now=T0)
    assert field in str(exc.value)
    assert client.calls == ["clien"]
    assert adapter._http_calls_total == 1  # 응답 자체는 받았으나 저장 전에 거부
    assert adapter._seen_keys["clien"] == set()  # 거부 시 어떤 키도 남기지 않음


@pytest.mark.parametrize(
    "nested",
    [
        {"meta": {"price": 9900}},
        {"extra": {"body": "본문"}},
        {"deep": {"a": {"thumbnail": "x.jpg"}}},
        {"listfield": [{"price_krw": 1000}]},
        {"stats": {"comment_count": 2, "views": 9}},
    ],
)
def test_nested_forbidden_fields_rejected(nested):
    raw = raw_item(**nested)
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw])
    with pytest.raises(cla.ForbiddenFieldError):
        adapter.fetch("clien", now=T0)


def test_forbidden_fields_stripped_in_strip_mode():
    cfg = cfg_copy()
    cfg["policy"]["forbidden_field_policy"] = "strip"
    dirty = raw_item(
        body="본문 전체",
        image="https://cdn.example/i.jpg",
        thumbnail="https://cdn.example/t.jpg",
        author="홍길동",
        comments=[{"text": "댓글"}],
        comment_count=7,
        price=9900,
        price_krw=9900,
        discount_pct=33,
        history=[{"price": 12900}],
        meta={"price": 1, "body": "x"},
        unknown_extra="버려져야 함",
    )
    adapter, _ = make_adapter(cfg=cfg, cli_enabled=["clien"], items=[dirty])
    out = adapter.fetch("clien", now=T0)
    assert out.status == "ok" and len(out.items) == 1
    item = out.items[0]
    assert list(item.keys()) == list(cla.ALLOWED_OUTPUT_FIELDS)
    assert set(item.keys()) == ALLOWED
    text = adapter.serialize(out.items)
    for banned in ("body", "image", "thumbnail", "author", "comments", "comment_count", "price", "discount", "history", "unknown_extra", "meta"):
        assert f'"{banned}"' not in text
    assert "9900" not in text and "12900" not in text


def test_scan_forbidden_paths_and_key_guard():
    dirty = {"title": "t", "body": "x", "meta": {"price_krw": 1}, "list": [{"image": "a"}]}
    paths = cla.scan_forbidden_paths(dirty)
    assert "body" in paths and "meta.price_krw" in paths and "list[0].image" in paths
    for k in ("price", "price_krw", "discount_pct", "history", "body", "content", "image", "thumbnail", "author", "nickname", "comments", "comment_count", "작성자", "댓글", "가격", "할인율"):
        assert cla.is_forbidden_key(k) is True
    for k in cla.ALLOWED_OUTPUT_FIELDS:
        assert cla.is_forbidden_key(k) is False
    for k in ("url", "link", "date", "written_at"):
        assert cla.is_forbidden_key(k) is False


# ── 5. 출력 스키마: 4개 필드 외 금지 필드 0건 ─────────────────────────────────────
def test_output_schema_exact_four_fields():
    items = [
        raw_item(url="https://www.clien.net/service/board/jirum?sample=1", title="첫 번째 글", published_at="2027-01-01"),
        raw_item(url="https://www.clien.net/service/board/jirum?sample=2", title="두 번째 글", published_at="2027-01-01T08:30:00+09:00"),
    ]
    adapter, _ = make_adapter(cli_enabled=["clien"], items=items)
    out = adapter.fetch("clien", now=T0)
    assert out.status == "ok" and len(out.items) == 2
    for item in out.items:
        assert list(item.keys()) == ["title", "published_at", "source_url", "source_badge"]
        assert set(item.keys()) == ALLOWED
        assert all(isinstance(v, str) for v in item.values())
        assert cla.scan_forbidden_paths(item) == []
    text = adapter.serialize(out.items)
    parsed = json.loads(text)
    assert parsed == out.items
    assert '"source_id"' not in text and '"item_key"' not in text
    assert '"price"' not in text and '"body"' not in text
    for obj in parsed:
        assert set(obj.keys()) == ALLOWED
        assert cla.scan_forbidden_paths(obj) == []
        for k, v in obj.items():
            assert isinstance(v, str), f"{k} must stay a string, numeric price data is not stored"


def test_assert_clean_payload_rejects_dirty_payloads():
    good = [{"title": "t", "published_at": "2027-01-01", "source_url": "https://www.clien.net/x", "source_badge": "클리앙"}]
    cla.assert_clean_payload(good)  # 통과

    dirty_price = [dict(good[0], price=9900)]
    with pytest.raises(cla.ForbiddenFieldError):
        cla.assert_clean_payload(dirty_price)
    dirty_body = [dict(good[0], body="본문")]
    with pytest.raises(cla.ForbiddenFieldError):
        cla.assert_clean_payload(dirty_body)
    numeric_title = [dict(good[0], title=9900)]
    with pytest.raises(cla.ForbiddenFieldError):
        cla.assert_clean_payload(numeric_title)
    extra_unknown = [dict(good[0], foo="bar")]
    with pytest.raises(cla.PayloadSchemaError):
        cla.assert_clean_payload(extra_unknown)
    missing = [{"title": "t", "published_at": "2027-01-01", "source_url": "https://www.clien.net/x"}]
    with pytest.raises(cla.PayloadSchemaError):
        cla.assert_clean_payload(missing)
    with pytest.raises(cla.PayloadSchemaError):
        cla.assert_clean_payload({"title": "t"})
    adapter, _ = make_adapter()
    with pytest.raises(cla.ForbiddenFieldError):
        adapter.serialize(dirty_price)


# ── 6. 허락 없는 라이브 호출 차단 (0 API, 0 HTTP) ────────────────────────────────
def test_default_stub_raises_live_fetch_disabled():
    adapter, _ = make_adapter(cli_enabled=["ppomppu"])
    assert isinstance(adapter.http_client, cla.BlockedHttpClient)
    with pytest.raises(cla.LiveFetchDisabledError) as exc:
        adapter.fetch("ppomppu", now=T0)
    assert str(exc.value) == "Live fetch disabled: approval required"
    assert isinstance(exc.value, RuntimeError)
    assert adapter.status_report()["http_calls_total"] == 0


def test_run_all_with_blocked_stub_has_zero_http():
    adapter, _ = make_adapter(cli_enabled=["clien"])
    outcomes = adapter.run_all(now=T0)
    by_id = {o.source_id: o for o in outcomes}
    assert by_id["clien"].status == "blocked_live_fetch_disabled"
    assert by_id["clien"].reason == "Live fetch disabled: approval required"
    assert by_id["clien"].http_calls == 0
    for sid in cla.EXPECTED_SOURCE_IDS:
        if sid != "clien":
            assert by_id[sid].status == "disabled" and by_id[sid].http_calls == 0
    assert adapter.status_report()["http_calls_total"] == 0


def test_build_live_http_client_is_blocked_in_this_build():
    assert cla.LIVE_FETCH_ENABLED_IN_BUILD is False
    with pytest.raises(cla.LiveFetchDisabledError):
        cla.build_live_http_client()


def test_default_dry_run_zero_http_all_off():
    adapter, client = make_adapter(items=[raw_item()])
    report = adapter.dry_run(now=T0)
    assert report["enabled_count"] == 0
    assert report["http_calls"] == 0
    assert report["live_fetch_enabled_in_build"] is False
    assert len(report["outcomes"]) == 6
    assert all(o["status"] == "disabled" and o["http_calls"] == 0 for o in report["outcomes"])
    assert client.calls == []


def test_enabled_source_invokes_only_that_source_client():
    adapter, client = make_adapter(cli_enabled=["clien"], items=[raw_item()])
    outcomes = adapter.run_all(now=T0)
    assert client.calls == ["clien"]
    assert adapter.status_report()["http_calls_total"] == 1
    ok = [o for o in outcomes if o.status == "ok"]
    assert len(ok) == 1 and ok[0].source_id == "clien"


def test_zero_network_default_and_stub_blocked():
    # autouse no_network 소켓 가드가 살아 있는 상태: 소켓이 열리면 AssertionError.
    adapter, _ = make_adapter()
    assert all(o.status == "disabled" for o in adapter.run_all(now=T0))
    assert adapter.dry_run(now=T0)["http_calls"] == 0
    blocked, _ = make_adapter(cli_enabled=["quasarzone"])  # BlockedHttpClient
    with pytest.raises(cla.LiveFetchDisabledError):
        blocked.fetch("quasarzone", now=T0)
    assert blocked.status_report()["http_calls_total"] == 0


# ── 7. 입력 정제·URL 허용 호스트·중복 제거 ───────────────────────────────────────
@pytest.mark.parametrize(
    "bad_url",
    [
        "https://evil.example/hotdeal",
        "https://www.clien.net.evil.example/x",
        "http://www.clien.net@evil.example/x",
        "https://clien.net@www.clien.net/x",
        "javascript:alert(1)",
        "data:text/html,hi",
        "ftp://www.clien.net/x",
        "https://www.clien.net:8443/x",
        "",
        "   ",
        "//www.clien.net/x",
        "https://www.clien.net/" + "a" * 600,
    ],
)
def test_host_allowlist_rejects_foreign_or_dangerous_urls(bad_url):
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw_item(url=bad_url)])
    with pytest.raises(cla.InvalidLinkError):
        adapter.fetch("clien", now=T0)


def test_allowed_hosts_accepts_https_and_www_variants():
    for url in (
        "https://www.clien.net/service/board/jirum?sample=1",
        "https://clien.net/service/board/jirum/123",
        "http://www.clien.net/service/board/jirum",
    ):
        adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw_item(url=url)])
        out = adapter.fetch("clien", now=T0)
        assert out.status == "ok" and out.items[0]["source_url"] == url


def test_title_date_sanitized_and_badge_forced():
    raw = {
        "title": "  <b>겨울</b> &nbsp; 이불   정보\n\n공유\t정리  ",
        "published_at": "2027.1.1 09:30",
        "url": "https://www.clien.net/service/board/jirum?sample=1",
        "source_badge": "가짜배지",
    }
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw])
    out = adapter.fetch("clien", now=T0)
    item = out.items[0]
    assert item["title"] == "겨울 이불 정보 공유 정리"
    assert item["published_at"] == "2027-01-01"
    assert item["source_badge"] == "클리앙"  # 원시 source_badge 무시, 설정 배지 강제
    for value in ("2027/01/01T23:59:59+09:00", "2027-01-01", dt.date(2027, 1, 1), dt.datetime(2027, 1, 1, 12, 0)):
        assert cla.normalize_published_at(value) == "2027-01-01"


@pytest.mark.parametrize("bad_date", ["어제", "2027-02-30", "01/01/2027", "", None, 20270101])
def test_invalid_published_at_rejected(bad_date):
    with pytest.raises(cla.InvalidLinkError):
        cla.normalize_published_at(bad_date)


@pytest.mark.parametrize("bad_title", ["", "   ", "<b> </b>", "&nbsp;", None, 123])
def test_invalid_title_rejected(bad_title):
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw_item(title=bad_title)])
    with pytest.raises(cla.InvalidLinkError):
        adapter.fetch("clien", now=T0)


def test_long_title_truncated_to_200():
    long_title = "가" * 260
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw_item(title=long_title)])
    item = adapter.fetch("clien", now=T0).items[0]
    assert len(item["title"]) == cla.MAX_TITLE_LEN
    assert item["title"].endswith("…")


def test_dedupe_by_source_url_and_internal_key_not_persisted():
    u1 = "https://www.clien.net/service/board/jirum?sample=1"
    u2 = "https://www.clien.net/service/board/jirum?sample=2"
    adapter, client = make_adapter(
        cli_enabled=["clien"],
        items=[raw_item(url=u1, title="첫 글"), raw_item(url=u1, title="중복 글"), raw_item(url=u2, title="둘째 글")],
    )
    out = adapter.fetch("clien", now=T0)
    assert out.status == "ok" and len(out.items) == 2
    assert [it["title"] for it in out.items] == ["첫 글", "둘째 글"]
    # 내부 식별자(item_key)는 분리되어 있고 payload 에는 없다
    links = adapter.sanitize_items([], cla.CommunityLinkAdapter(config=cfg_copy(), env={}).source("clien"))
    assert links == []
    internal_key = cla.hashlib.sha256(u1.encode()).hexdigest()[:16]
    assert internal_key in adapter._seen_keys["clien"]
    text = adapter.serialize(out.items)
    assert internal_key not in text
    assert "source_id" not in text and "item_key" not in text


def test_max_items_per_source_cap():
    cfg = cfg_copy()
    cfg["policy"]["max_items_per_source"] = 2
    items = [raw_item(url=f"https://www.clien.net/service/board/jirum?sample={i}", title=f"글 {i}") for i in range(5)]
    adapter, _ = make_adapter(cfg=cfg, cli_enabled=["clien"], items=items)
    out = adapter.fetch("clien", now=T0)
    assert len(out.items) == 2


def test_payload_has_no_price_or_forbidden_text_keys_in_full_flow():
    raw = raw_item()
    adapter, _ = make_adapter(cli_enabled=["clien"], items=[raw])
    out = adapter.fetch("clien", now=T0)
    text = adapter.serialize(out.items)
    forbidden_keys = ["price", "price_krw", "discount_pct", "history", "body", "content", "image", "thumbnail", "author", "nickname", "comments", "comment_count"]
    parsed = json.loads(text)
    keys = set()
    for obj in parsed:
        keys.update(obj.keys())
    assert keys == ALLOWED
    for fk in forbidden_keys:
        assert fk not in keys
        # 키 이름이 JSON 키로 등장하지 않아야 한다
        assert not re.search(rf'"{re.escape(fk)}"\s*:', text)


# ── 8. 가격 이력 저장 절대 없음 ──────────────────────────────────────────────────
def test_price_storage_flags_are_hard_disabled():
    assert cla.PRICE_HISTORY_ENABLED is False
    assert cla.PRICE_STORAGE_DISABLED is True
    assert cla.LIVE_FETCH_ENABLED_IN_BUILD is False
    adapter, _ = make_adapter()
    attrs = [a for a in dir(adapter) if "price" in a.lower() or "history" in a.lower()]
    assert attrs == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c["policy"].__setitem__("price_history_storage", True),
        lambda c: c["policy"].__setitem__("price_storage_enabled", True),
        lambda c: c["policy"].__setitem__("allowed_output_fields", list(cla.ALLOWED_OUTPUT_FIELDS) + ["price"]),
        lambda c: c["policy"].__setitem__("allowed_output_fields", ["title", "published_at", "source_url"]),
        lambda c: c["policy"].__setitem__("interval_min_sec", 60),
        lambda c: c["policy"].__setitem__("interval_max_sec", 3600),
        lambda c: c["policy"].__setitem__("forbidden_field_policy", "ignore"),
    ],
)
def test_config_policy_cannot_be_loosened(mutate):
    cfg = cfg_copy()
    mutate(cfg)
    with pytest.raises(cla.ConfigPolicyError):
        make_adapter(cfg=cfg)


def test_config_source_count_and_ids_locked():
    cfg = cfg_copy()
    cfg["sources"] = cfg["sources"][:5]
    with pytest.raises(cla.ConfigPolicyError):
        make_adapter(cfg=cfg)
    cfg2 = cfg_copy()
    cfg2["sources"][0]["enabled"] = "yes"
    with pytest.raises(cla.ConfigPolicyError):
        make_adapter(cfg=cfg2)


# ── 9. CLI (서브프로세스) ────────────────────────────────────────────────────────
def run_cli(args, *, env_extra=None, cwd=None):
    return subprocess.run(
        [sys.executable, str(ADAPTER_PATH), *args],
        capture_output=True,
        text=True,
        env=clean_env(env_extra),
        cwd=str(cwd) if cwd else None,
        timeout=30,
    )


def test_cli_status_default_all_off_and_creates_no_files(tmp_path):
    proc = run_cli(["--status"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["total_sources"] == 6
    assert data["enabled_count"] == 0 and data["enabled_ids"] == []
    assert data["http_calls_total"] == 0
    assert data["live_fetch_enabled_in_build"] is False
    assert all(s["enabled"] is False for s in data["sources"])
    assert list(tmp_path.iterdir()) == []  # DB·이력 파일 0개


def test_cli_dry_run_enable_one_blocked_zero_http(tmp_path):
    proc = run_cli(["--dry-run", "--enable", "ppomppu"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["enabled_count"] == 1 and data["enabled_ids"] == ["ppomppu"]
    assert data["http_calls"] == 0
    out = {o["source_id"]: o for o in data["outcomes"]}
    assert out["ppomppu"]["status"] == "blocked_live_fetch_disabled"
    assert out["ppomppu"]["reason"] == "Live fetch disabled: approval required"
    assert out["ppomppu"]["http_calls"] == 0
    assert all(out[sid]["status"] == "disabled" for sid in cla.EXPECTED_SOURCE_IDS if sid != "ppomppu")
    assert list(tmp_path.iterdir()) == []


def test_cli_env_flag_one_source(tmp_path):
    proc = run_cli(["--status"], env_extra={cla.ENV_ENABLED_VAR: "quasarzone"}, cwd=tmp_path)
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["enabled_count"] == 1 and data["enabled_ids"] == ["quasarzone"]
    rows = {r["id"]: r for r in data["sources"]}
    assert rows["quasarzone"]["enabled"] is True and rows["quasarzone"]["flag_enabled"] is True
    assert sum(1 for r in data["sources"] if r["enabled"]) == 1


def test_cli_wildcard_and_unknown_rejected(tmp_path):
    for bad in ("all", "*", "전체", "unknownsns"):
        proc = run_cli(["--enable", bad], cwd=tmp_path)
        assert proc.returncode == 2, (bad, proc.stdout, proc.stderr)
        data = json.loads(proc.stdout)
        assert data["ok"] is False
        assert data["error"] in ("UnsafeFlagError", "UnknownSourceError")
    assert list(tmp_path.iterdir()) == []
