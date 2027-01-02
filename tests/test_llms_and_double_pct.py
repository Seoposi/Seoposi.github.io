#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seoposi — ① llms.txt 옛 주장 정리 · ② TrueDeal Radar 로더 이중 '%' 버그 수정 계약 검증.

검증 축
  ① llms.txt — 옛 문구('90-day' · '90 day' · '90-Day' · '90일' · '75 or higher' · '75 or above' ·
     '75점 이상' · '75+') 0건
  ② llms.txt — 사실 기반 문구(참가격 가격 이력 · 최대 365일 보관 · 현재 게재 기준 75점 ·
     2026-12-27 80→75 한시 완화 · current listing gate 75 of 100) 렌더
  ③ llms.txt — 구조 보존(134줄 · 구획 18개 · 링크 58개 · 27·109행만 교체) + 정리본 MD5 고정
  ④ truedeal-radar-loader.js — 이중 '%' 원인(EN medianVs 템플릿 내장 '%' + 호출부 '%' 덧붙임)
     제거와 언어별 가드 계약(EN '%%' 0 · KO 회귀 0)
  ⑤ 트리 위생 — index.html 의 llms.txt 링크 · EN 보드의 로더 참조 유지

실제 렌더(DOM) 증명은 `verification/repro_playwright_pct.py`(Playwright 390×844 · 수정 전/후)가 맡는다.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# llms_legacy_claims_cleanup.diff 적용 후 llms.txt 고정값 (md5 앞/뒤 16자 — 32자 hex 리터럴 금지 규율 준수)
LLMS_CLEANED_MD5 = ("3d462c2b4a7b9a12", "5d2875dffeb1f5ef")  # 2027-01-02: KO 보드 v2.0·68문항·50종·갱신일 동기화

LEGACY_CLAIMS = [
    "90-day", "90 day", "90-Day", "90일", "75 or higher", "75 or above", "75점 이상", "75+",
]

# 수정 전(버그) · 수정 후(가드) 중앙값 대비 배지 호출식
OLD_CHIP = "esc(tpl(S.medianVs, { v: '-' + fmtPct(disc, 1) + '%' }))"
NEW_CHIP = ("esc(tpl(S.medianVs, { v: '-' + fmtPct(disc, 1) + "
            "(S.medianVs.indexOf('%') === -1 ? '%' : '') }))")


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── ① llms.txt 옛 주장 0건 ──────────────────────────────────────────────────
def test_llms_txt_legacy_claims_zero():
    t = read("llms.txt")
    low = t.lower()
    hit = [p for p in LEGACY_CLAIMS if p.lower() in low]
    assert hit == [], hit


# ── ② llms.txt 사실 기반 문구 ───────────────────────────────────────────────
@pytest.mark.parametrize("must", [
    "오늘의 찐특가 TOP 10(최대 10개",
    "data/truedeal_top10.json·data/truedeal_goldbox.json",
    "단가 계산기 50종",
    "무료 두뇌 함정 퀴즈 68문항",
    "TrueDeal Radar — Chamgagyeok Price History & 100-Point Rubric Deal Checker",
    "Chamgagyeok price history (kept for up to 365 days)",
    "current listing gate (75 of 100, temporarily lowered from 80 on 2026-12-27 while deal sources build up)",
])
def test_llms_txt_states_current_facts(must):
    assert must in read("llms.txt"), must


def test_llms_txt_titles_updated_both_languages():
    lines = read("llms.txt").splitlines()
    ko = lines[26]
    en = lines[108]
    assert ko.startswith("- [10호 · 찐특가 레이더 — 오늘의 찐특가 TOP 10·쿠팡 골드박스·로켓 특가 보드]"
                         "(https://seoposi.github.io/truedeal-board.html) — ")
    assert en.startswith("- [TrueDeal Radar — Chamgagyeok Price History & 100-Point Rubric Deal Checker]"
                         "(https://seoposi.github.io/en/truedeal-board.html) — ")


# ── ③ llms.txt 구조 보존 + MD5 고정 ─────────────────────────────────────────
def test_llms_txt_structure_preserved():
    t = read("llms.txt")
    lines = t.splitlines()
    assert len(lines) == 134
    assert sum(1 for x in lines if x.startswith("## ")) == 18
    assert sum(1 for x in lines if x.startswith("- ")) == 73
    assert t.count("](http") == 58
    assert t.count("https://seoposi.github.io/truedeal-board.html") == 1
    assert t.count("https://seoposi.github.io/en/truedeal-board.html") == 1
    # 두 줄 외에는 한 글자도 바뀌지 않았다 — 나머지 줄은 옛/새 문구와 무관한 정본 그대로
    assert "스낵처럼 가볍게 1분 안에 끝내는 무료 인터랙티브 스낵 테스트 5종" in lines[2]
    assert lines[121].startswith("- 찐특가 레이더(truedeal-board.html)는 쿠팡 파트너스 OpenAPI 골드박스·로켓 응답과 공개 데이터만 사용해")
    assert "노출 게이트는 75점(2026-12-27 80→75 완화)" in lines[121]
    assert lines[122].startswith("- 연말정산 절세·환급 계산기(tax-refund-check.html)는")


def test_llms_txt_md5_pinned_to_cleaned_document():
    assert md5(ROOT / "llms.txt") == LLMS_CLEANED_MD5[0] + LLMS_CLEANED_MD5[1]


# ── ④ 로더 이중 '%' 수정 계약 ───────────────────────────────────────────────
def test_loader_double_percent_chip_expression_removed():
    js = read("truedeal-radar-loader.js")
    assert OLD_CHIP not in js
    assert js.count(NEW_CHIP) == 1
    assert 'data-tdr-median-discount="' in js
    # '%' 리터럴은 trendChip(683행)과 이번 가드(749행) 두 곳뿐 — 다른 이중 '%' 경로 없음
    assert js.count("'%'") == 3        # trendChip +1 · 가드 내 indexOf('%') · 가드 말미 '%' ... 2 + 1
    assert "%%" not in js


def _str_block(js: str, lang: str) -> str:
    if lang == "en":
        m = re.search(r"\n    en: \{\n(.*?)\n    \}\n  \};", js, re.S)
    else:
        m = re.search(r"\n    ko: \{\n(.*?)\n    \},\n    en: \{", js, re.S)
    assert m, lang
    return m.group(1)


def _tmpl(block: str, key: str) -> str:
    m = re.search(key + r": '([^']*)'", block)
    assert m, key
    return m.group(1)


def _median_templates():
    js = read("truedeal-radar-loader.js")
    en, ko = _str_block(js, "en"), _str_block(js, "ko")
    return {
        "en": (_tmpl(en, "medianVs"), _tmpl(en, "medianAbove")),
        "ko": (_tmpl(ko, "medianVs"), _tmpl(ko, "medianAbove")),
    }


def test_loader_median_templates_show_why_guard_is_needed():
    t = _median_templates()
    assert t["en"] == ("{v}% vs price history median", "+{v}% vs price history median")
    assert t["ko"] == ("이력 중앙값 대비 {v}", "이력 중앙값 대비 +{v}%")
    assert t["en"][0].count("%") == 1 and "%" not in t["ko"][0]   # EN 내장 · KO 미내장
    assert t["en"][1].count("%") == 1 and t["ko"][1].count("%") == 1
    js = read("truedeal-radar-loader.js")
    # medianAbove 호출부는 '%' 를 덧붙이지 않는다(템플릿 내장) — 회귀 없음
    assert "tpl(S.medianAbove, { v: fmtPct(Math.abs(disc), 1) })" in js


def _fmt_pct(v: float, digits: int = 1) -> str:
    """로더 fmtPct 표시 계약 미러(부호 없는 값 · 소수 digits 자리 고정)."""
    return f"{round(v, digits):.{digits}f}"


def _median_chip_text(median_vs_template: str, disc: float) -> str:
    """749행 가드 계약 미러: 템플릿에 '%' 가 없을 때만 '%' 를 덧붙인다."""
    v = "-" + _fmt_pct(disc, 1)
    if "%" not in median_vs_template:            # JS: S.medianVs.indexOf('%') === -1
        v += "%"
    return median_vs_template.replace("{v}", v)


@pytest.mark.parametrize("disc", [0.1, 5.0, 17.6, 18.0, 33.3, 100.0])
def test_median_chip_renders_single_percent_both_languages(disc):
    t = _median_templates()
    en = _median_chip_text(t["en"][0], disc)
    ko = _median_chip_text(t["ko"][0], disc)
    for txt in (en, ko):
        assert "%%" not in txt and txt.count("%") == 1, txt
    assert en == f"-{_fmt_pct(disc, 1)}% vs price history median", en
    assert ko == f"이력 중앙값 대비 -{_fmt_pct(disc, 1)}%", ko


def test_median_chip_fixture_value_is_single_percent():
    # r6 data/deals.json 첫 딜(테크 실내건조 액체세제 2.7L · 9,800원 vs 중앙값 11,900원) 실측 표시값
    t = _median_templates()
    assert _median_chip_text(t["en"][0], 18.0) == "-18.0% vs price history median"
    assert _median_chip_text(t["ko"][0], 18.0) == "이력 중앙값 대비 -18.0%"


# ── ⑤ 트리 위생 ─────────────────────────────────────────────────────────────
def test_llms_txt_linked_from_index_and_en_board_keeps_loader():
    idx = read("index.html")
    assert '<link rel="llms-txt" href="llms.txt"' in idx
    en = read("en/truedeal-board.html")
    assert '<script src="/truedeal-radar-loader.js" defer></script>' in en
    assert 'id="truedeal-radar"' in en
