#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""루리웹·에펨코리아 영구 제외 회귀 테스트 (2027-01-01 거절 회신).

근거: 루리웹 회신 "게시글 작성자 저작권, 수집 불가"(11:18) → 영구 제외.
      에펨코리아 회신 "관련 부분을 에펨코리아에 대해 진행하지 말아주시길 바랍니다"(20:32) → 영구 제외.
  - config: ruliweb/fmkorea = approval_status "rejected" · enabled false · permanently_excluded true
            · approval_received_at · rejection_reason
  - 나머지 4곳(뽐뿌·클리앙·쿨엔조이·퀘이사존)은 기존과 동일 pending · enabled false
  - 어댑터: 영구 제외 소스는 설정 1줄(enabled true)·환경변수·CLI 플래그 어느 경로로도 켤 수 없다
  - 보드: 커뮤니티 OFF 영역은 4곳(허락 대기)만 노출 · 루리웹·에펨코리아 카드 0개 · 외부 링크 0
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
BOARD_PATH = ROOT / "truedeal-board.html"
BASE_CFG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
T0 = dt.datetime(2027, 1, 1, 10, 0, 0, tzinfo=dt.timezone.utc)

REJECTED_AT = "2027-01-01T11:18:00+09:00"
REJECTED_REASON = "게시글 작성자 저작권, 수집 불가"
PENDING_IDS = ("ppomppu", "clien", "coolenjoy", "quasarzone")
EXCLUDED_IDS = ("ruliweb", "fmkorea")
FM_REJECTED_AT = "2027-01-01T20:32:00+09:00"
FM_REJECTED_REASON = "거절 회신 — 관련 부분을 에펨코리아에 대해 진행하지 말아주시길 바랍니다"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """이 테스트 모음에서 소켓 연결이 시도되면 즉시 실패시킨다(0 HTTP 증명)."""
    def deny(*_args, **_kwargs):
        raise AssertionError("network call attempted — ruliweb must stay excluded with 0 HTTP")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    yield


def cfg_copy():
    return copy.deepcopy(BASE_CFG)


def ruliweb_of(cfg):
    return next(s for s in cfg["sources"] if s["id"] == "ruliweb")


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k != cla.ENV_ENABLED_VAR}
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


# ── 1. 설정: 루리웹 영구 제외 기록 ─────────────────────────────────────────────
def test_config_records_ruliweb_rejection_as_permanent_exclusion():
    ruliweb = ruliweb_of(BASE_CFG)
    assert ruliweb["enabled"] is False
    assert ruliweb["approval_status"] == "rejected"
    assert ruliweb["permanently_excluded"] is True
    assert ruliweb["approval_received_at"] == REJECTED_AT
    assert ruliweb["rejection_reason"] == REJECTED_REASON
    assert ruliweb["parser"] is None
    # 문의 시각은 그대로 보존(10:29 문의 → 11:18 거절 회신)
    assert ruliweb["approval_requested_at"] == "2027-01-01T10:29:00+09:00"


def test_fmkorea_rejection_recorded_as_permanent_exclusion():
    fm = next(s for s in BASE_CFG["sources"] if s["id"] == "fmkorea")
    assert fm["enabled"] is False
    assert fm["approval_status"] == "rejected"
    assert fm["permanently_excluded"] is True
    assert fm["approval_received_at"] == FM_REJECTED_AT
    assert fm["rejection_reason"] == FM_REJECTED_REASON
    assert fm["parser"] is None
    assert fm["approval_requested_at"] == "2027-01-01T10:29:00+09:00"


def test_other_four_sources_stay_pending_and_disabled():
    by_id = {s["id"]: s for s in BASE_CFG["sources"]}
    for sid in PENDING_IDS:
        src = by_id[sid]
        assert src["enabled"] is False
        assert src["approval_status"] == "pending"
        assert src["approval_received_at"] is None
        assert "permanently_excluded" not in src
        assert "rejection_reason" not in src
    # 소스 6곳 고정 계약은 그대로(제외는 기록으로, 목록 삭제가 아니다)
    assert [s["id"] for s in BASE_CFG["sources"]] == [
        "ppomppu", "clien", "ruliweb", "coolenjoy", "quasarzone", "fmkorea",
    ]


def test_policy_stays_off_and_price_storage_false():
    policy = BASE_CFG["policy"]
    assert policy["live_collection_default"] == "OFF"
    assert policy["approval_required_before_live"] is True
    assert policy["price_history_storage"] is False
    assert policy["allowed_output_fields"] == ["title", "published_at", "source_url", "source_badge"]


# ── 2. 어댑터 잠금: 어떤 경로로도 켤 수 없다 ───────────────────────────────────
def test_validate_config_rejects_enabled_true_for_permanently_excluded():
    cfg = cfg_copy()
    ruliweb_of(cfg)["enabled"] = True
    with pytest.raises(cla.ConfigPolicyError):
        cla.validate_config(cfg)
    with pytest.raises(cla.ConfigPolicyError):
        cla.CommunityLinkAdapter(config=cfg, env={})


def test_permanently_excluded_must_keep_rejected_status():
    cfg = cfg_copy()
    ruliweb_of(cfg)["approval_status"] = "pending"      # permanently_excluded true 인데 pending 으로 되돌림
    with pytest.raises(cla.ConfigPolicyError):
        cla.validate_config(cfg)
    cfg2 = cfg_copy()
    ruliweb_of(cfg2)["approval_status"] = "approved"    # 거절을 승인으로 덮어쓰기 시도
    with pytest.raises(cla.ConfigPolicyError):
        cla.validate_config(cfg2)


def test_env_flag_cannot_enable_ruliweb():
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=cfg_copy(), env={cla.ENV_ENABLED_VAR: "ruliweb"})
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=cfg_copy(), env={cla.ENV_ENABLED_VAR: "clien,ruliweb"})


def test_cli_flag_cannot_enable_ruliweb():
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=cfg_copy(), env={}, cli_enabled=["ruliweb"])
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=cfg_copy(), env={}, cli_enabled=["RULIWEB"])


def test_other_sources_can_still_be_enabled_one_by_one():
    # 잠금이 나머지 5곳의 기존 1줄 ON 경로를 막지 않는다
    for sid in PENDING_IDS:
        cfg = cfg_copy()
        next(s for s in cfg["sources"] if s["id"] == sid)["enabled"] = True
        adapter = cla.CommunityLinkAdapter(config=cfg, env={})
        assert adapter.enabled_ids() == [sid]
    adapter = cla.CommunityLinkAdapter(config=cfg_copy(), env={}, cli_enabled=["clien"])
    assert adapter.enabled_ids() == ["clien"]


def test_status_report_marks_ruliweb_permanently_excluded():
    adapter = cla.CommunityLinkAdapter(CONFIG_PATH, env={})
    status = adapter.status_report()
    assert status["total_sources"] == 6
    assert status["enabled_count"] == 0 and status["enabled_ids"] == []
    rows = {r["id"]: r for r in status["sources"]}
    rw = rows["ruliweb"]
    assert rw["enabled"] is False
    assert rw["config_enabled"] is False
    assert rw["flag_enabled"] is False
    assert rw["approval_status"] == "rejected"
    assert rw["permanently_excluded"] is True
    assert rw["rejection_reason"] == REJECTED_REASON
    assert rw["approval_received_at"] == REJECTED_AT
    for sid in PENDING_IDS:
        assert rows[sid]["permanently_excluded"] is False
        assert rows[sid]["approval_status"] == "pending"
    fm = rows["fmkorea"]
    assert fm["enabled"] is False and fm["config_enabled"] is False and fm["flag_enabled"] is False
    assert fm["approval_status"] == "rejected"
    assert fm["permanently_excluded"] is True
    assert fm["rejection_reason"] == FM_REJECTED_REASON
    assert fm["approval_received_at"] == FM_REJECTED_AT
    assert adapter.fetch("fmkorea", now=T0).status == "disabled"
    assert adapter.is_enabled("fmkorea") is False
    # 비활성 소스 fetch 는 disabled · 0 HTTP
    out = adapter.fetch("ruliweb", now=T0)
    assert out.status == "disabled" and out.http_calls == 0 and out.items == []
    assert status["http_calls_total"] == 0
    assert adapter.is_enabled("ruliweb") is False
    assert adapter.http_client_name() == "BlockedHttpClient"


def test_dry_run_keeps_ruliweb_disabled_and_zero_http():
    adapter = cla.CommunityLinkAdapter(CONFIG_PATH, env={})
    report = adapter.dry_run()
    assert report["http_calls"] == 0
    assert report["enabled_count"] == 0 and report["enabled_ids"] == []
    outcomes = {o["source_id"]: o for o in report["outcomes"]}
    assert len(report["outcomes"]) == 6
    assert outcomes["ruliweb"]["status"] == "disabled"
    assert outcomes["ruliweb"]["http_calls"] == 0
    assert all(o["status"] == "disabled" for o in report["outcomes"])


def test_cli_enable_ruliweb_exits_2_and_status_shows_rejected():
    proc = subprocess.run(
        [sys.executable, str(ADAPTER_PATH), "--enable", "ruliweb"],
        capture_output=True, text=True, env=clean_env(), cwd=str(ROOT), timeout=30,
    )
    assert proc.returncode == 2, (proc.stdout, proc.stderr)
    data = json.loads(proc.stdout)
    assert data["ok"] is False
    assert data["error"] == "UnsafeFlagError"

    proc2 = subprocess.run(
        [sys.executable, str(ADAPTER_PATH), "--status"],
        capture_output=True, text=True, env=clean_env(), cwd=str(ROOT), timeout=30,
    )
    assert proc2.returncode == 0, proc2.stderr
    status = json.loads(proc2.stdout)
    assert status["enabled_count"] == 0 and status["enabled_ids"] == []
    rows = {r["id"]: r for r in status["sources"]}
    assert rows["ruliweb"]["approval_status"] == "rejected"
    assert rows["ruliweb"]["permanently_excluded"] is True
    assert rows["ruliweb"]["enabled"] is False


def test_cli_env_ruliweb_exits_2():
    proc = subprocess.run(
        [sys.executable, str(ADAPTER_PATH), "--status"],
        capture_output=True, text=True,
        env=clean_env({cla.ENV_ENABLED_VAR: "ruliweb"}), cwd=str(ROOT), timeout=30,
    )
    assert proc.returncode == 2
    data = json.loads(proc.stdout)
    assert data["ok"] is False and data["error"] == "UnsafeFlagError"


# ── 3. 보드: 커뮤니티 OFF 영역 5곳(루리웹 카드 0) ───────────────────────────────
def _community_section() -> str:
    board = BOARD_PATH.read_text(encoding="utf-8")
    start = board.index("<!-- TRUEDEAL-COMMUNITY:START -->")
    end = board.index("<!-- TRUEDEAL-COMMUNITY:END -->")
    return board[start:end]


def test_board_community_section_lists_only_four_pending_sources():
    section = _community_section()
    ids = re.findall(r'data-community-id="([a-z]+)"', section)
    assert ids == ["ppomppu", "clien", "coolenjoy", "quasarzone"]
    names = re.findall(r'<span class="tdc-name">([^<]+)</span>', section)
    assert names == ["뽐뿌", "클리앙", "쿨엔조이", "퀘이사존"]
    badges = re.findall(r'<span class="tdc-badge">([^<]+)</span>', section)
    assert badges == ["허락 대기"] * 4
    # 루리웹·에펨코리아 카드·문구 0개 (보드 전체에서도 제거)
    board = BOARD_PATH.read_text(encoding="utf-8")
    assert "ruliweb" not in section and "fmkorea" not in section
    assert "루리웹" not in section and "에펨코리아" not in section
    assert "ruliweb" not in board.lower() and "fmkorea" not in board.lower()
    assert "루리웹" not in board and "에펨코리아" not in board
    assert "6곳" not in section and "5곳" not in section


def test_board_community_section_copy_is_four_source_basis():
    section = _community_section()
    sub = re.search(r'<p class="tdc-sub">(.*?)</p>', section, re.S).group(1)
    assert sub.startswith("뽐뿌 · 클리앙 · 쿨엔조이 · 퀘이사존 4곳에")
    assert "4곳" in sub
    for name in ("뽐뿌", "클리앙", "쿨엔조이", "퀘이사존"):
        assert name in sub
    assert "에펨코리아" not in sub
    assert "허락 대기 · OFF" in section
    assert "허락 회신 전까지 라이브 수집은 <b>OFF</b>" in sub


def test_board_community_section_stays_off_with_zero_external_links():
    section = _community_section()
    assert 'data-community-state="off"' in section
    assert 'data-community-enabled="[]"' in section
    assert "<a " not in section and "href=" not in section
    assert "http://" not in section and "https://" not in section
