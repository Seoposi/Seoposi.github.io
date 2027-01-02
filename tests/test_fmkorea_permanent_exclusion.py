#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""에펨코리아 영구 제외 회귀 테스트 (2027-01-01 20:32 KST 거절 회신).

근거: 에펨코리아 회신 "관련 부분을 에펨코리아에 대해 진행하지 말아주시길 바랍니다." → 영구 제외.
  - config: fmkorea = approval_status "rejected" · enabled false · permanently_excluded true
            · approval_received_at "2027-01-01T20:32:00+09:00" · rejection_reason
  - 나머지 4곳(뽐뿌·클리앙·쿨엔조이·퀘이사존)만 pending · enabled false
  - 어댑터: 환경변수·CLI 플래그로도 켤 수 없다(UnsafeFlagError · exit 2)
  - 보드: 커뮤니티 OFF 영역 4곳만 노출 · 에펨코리아 카드/문구 0개 · 외부 링크 0
"""
from __future__ import annotations

import json
import os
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

FM_REJECTED_AT = "2027-01-01T20:32:00+09:00"
FM_REJECTED_REASON = "거절 회신 — 관련 부분을 에펨코리아에 대해 진행하지 말아주시길 바랍니다"


def _clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k != cla.ENV_ENABLED_VAR}
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def test_fmkorea_config_is_rejected_and_permanently_excluded():
    fm = next(s for s in BASE_CFG["sources"] if s["id"] == "fmkorea")
    assert fm["enabled"] is False
    assert fm["approval_status"] == "rejected"
    assert fm["permanently_excluded"] is True
    assert fm["approval_received_at"] == FM_REJECTED_AT
    assert fm["rejection_reason"] == FM_REJECTED_REASON
    assert fm["parser"] is None


def test_fmkorea_cannot_be_enabled_by_env_or_cli_flag():
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=BASE_CFG, env={cla.ENV_ENABLED_VAR: "fmkorea"})
    with pytest.raises(cla.UnsafeFlagError):
        cla.CommunityLinkAdapter(config=BASE_CFG, env={}, cli_enabled=["fmkorea"])


def test_fmkorea_enable_true_is_config_policy_error():
    import copy
    cfg = copy.deepcopy(BASE_CFG)
    next(s for s in cfg["sources"] if s["id"] == "fmkorea")["enabled"] = True
    with pytest.raises(cla.ConfigPolicyError):
        cla.validate_config(cfg)


def test_cli_enable_fmkorea_exits_2():
    proc = subprocess.run(
        [sys.executable, str(ADAPTER_PATH), "--enable", "fmkorea"],
        capture_output=True, text=True, env=_clean_env(), cwd=str(ROOT), timeout=30,
    )
    assert proc.returncode == 2, (proc.stdout, proc.stderr)
    data = json.loads(proc.stdout)
    assert data["ok"] is False and data["error"] == "UnsafeFlagError"


def test_board_has_no_fmkorea_and_only_four_pending_sources():
    board = BOARD_PATH.read_text(encoding="utf-8")
    assert "fmkorea" not in board.lower()
    assert "에펨코리아" not in board
    assert "5곳" not in board and "6곳" not in board
    assert "뽐뿌 · 클리앙 · 쿨엔조이 · 퀘이사존 4곳에" in board
