#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unit_badge v2.1 단위 테스트 (v2.0.0 기존 케이스 전부 + v2.1 용기 용량 가드).

저장소 배치(2026-12-31 v18.1 통합)
  - 파서: `scripts/unit_badge_parser_v2.py` — 내용이 v2.1.0(`unit_badge_parser_v2_1.py` 바이트 동일)으로
    올라갔고 파일명·모듈명은 그대로다. `scripts/truedeal_goldbox_sync.py` 가
    `import unit_badge_parser_v2 as unit_badge_v2` 로 그대로 쓰므로 import 경로 변경이 없다.
  - 스냅샷: `tests/fixtures/truedeal_goldbox_149_2e421c7.json`(149종) ·
    `tests/fixtures/truedeal_goldbox_2113b37_153.json`(153종) — MD5·다이제스트 기대값은
    tests/**/*.py 안 32자 이상 hex 리터럴 금지 규칙 때문에 sidecar 파일에 둔다.

- 정상(high) 케이스: 복합 곱셈·소수점·한글/영문 단위 혼용·동일 단위 합·인접 수량·명시적 총개수
- 모호/함정(null) 케이스: 범위·택1·2+1·사은품·본품+리필·세트/박스·치수·비소모품·이상 단가 등

v2.1 추가분
- `GUARD_CASES`: rk-8703221845 실측 원문 포함, 용기·가전·잡화의 L/리터/ml/g/kg 규격 수치를
  `non_liquid_container_volume` 으로 차단하는 케이스(경계 포함)
- `GUARD_ALLOW_CASES`: 세탁세제·주방세제·생수·우유·샴푸·섬유유연제 등 진짜 액체·식품 회귀 0 검증
- `TestUnitBadgeV21Snapshot153`: 라이브 2113b37 골드박스 153종 전수(배지 5→4, 가드 2건)

실행:
  python3 -m pytest -q tests/test_unit_badge_v2_1.py
  또는 python3 -m unittest tests.test_unit_badge_v2_1 -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG_DIR = HERE.parent
# 저장소 배치: scripts/unit_badge_parser_v2.py (= v2.1.0)
SCRIPTS_DIR = PKG_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import unit_badge_parser_v2 as v2  # noqa: E402  (v2.1.0 · 파일명·모듈명은 호환을 위해 유지)

# (name, price, category, product_category, badge, unit_type, unit_price, total_count, unit_qty, unit_base, pattern_prefix)
POSITIVE_CASES = [
    # --- 생수·음료: L/ml → 100ml당 -------------------------------------------------
    ("제주삼다수 2L x 6병", 7200, "식품", "식품", "100ml당 60원", "per_100ml", 60, 6, 12000, "ml", "AMOUNT_X_COUNT"),
    ("제주삼다수 2L×6병", 7200, "식품", "식품", "100ml당 60원", "per_100ml", 60, 6, 12000, "ml", "AMOUNT_X_COUNT"),
    ("코카콜라 제로 500ml*20", 20000, "식품", "식품", "100ml당 200원", "per_100ml", 200, 20, 10000, "ml", "AMOUNT_X_NUM"),
    ("500ml x 20병", 10000, "식품", "식품", "100ml당 100원", "per_100ml", 100, 20, 10000, "ml", "AMOUNT_X_COUNT"),
    ("1.5L x 4병", 6000, "식품", "식품", "100ml당 100원", "per_100ml", 100, 4, 6000, "ml", "AMOUNT_X_COUNT"),
    ("1.5L×4병", 6000, "식품", "식품", "100ml당 100원", "per_100ml", 100, 4, 6000, "ml", "AMOUNT_X_COUNT"),
    ("1.8L+1.8L", 3600, "식품", "식품", "100ml당 100원", "per_100ml", 100, 2, 3600, "ml", "PLUS_SAME_UNIT"),
    ("1L+500ml", 3000, "식품", "식품", "100ml당 200원", "per_100ml", 200, 2, 1500, "ml", "PLUS_SAME_UNIT"),
    ("500ml+500ml", 2000, "식품", "식품", "100ml당 200원", "per_100ml", 200, 2, 1000, "ml", "PLUS_SAME_UNIT"),
    ("2L x 6", 6000, "식품", "식품", "100ml당 50원", "per_100ml", 50, 6, 12000, "ml", "AMOUNT_X_NUM"),
    ("3 x 500ml", 3000, "식품", "식품", "100ml당 200원", "per_100ml", 200, 3, 1500, "ml", "NUM_X_AMOUNT"),
    ("500ML x 12병", 12000, "식품", "식품", "100ml당 200원", "per_100ml", 200, 12, 6000, "ml", "AMOUNT_X_COUNT"),
    ("생수 500ml x 20병", 6000, "식품", "식품", "100ml당 60원", "per_100ml", 60, 20, 10000, "ml", "AMOUNT_X_COUNT"),
    ("맥주 500ml x 12캔", 24000, "식품", "식품", "100ml당 400원", "per_100ml", 400, 12, 6000, "ml", "AMOUNT_X_COUNT"),
    ("콜라 355ml*24", 21300, "식품", "식품", "100ml당 250원", "per_100ml", 250, 24, 8520, "ml", "AMOUNT_X_NUM"),
    ("우유 200ml x 24개", 24000, "식품", "식품", "100ml당 500원", "per_100ml", 500, 24, 4800, "ml", "AMOUNT_X_COUNT"),
    ("두유 190ml x 24팩", 14820, "식품", "식품", "100ml당 325원", "per_100ml", 325, 24, 4560, "ml", "AMOUNT_X_COUNT"),
    ("홍삼정 10ml x 30포", 30000, "식품", "식품", "100ml당 10,000원", "per_100ml", 10000, 30, 300, "ml", "AMOUNT_X_COUNT"),
    ("생수 2L+2L", 3000, "식품", "식품", "100ml당 75원", "per_100ml", 75, 2, 4000, "ml", "PLUS_SAME_UNIT"),

    # --- 중량·과자·간편식: g/kg → 100g당 -------------------------------------------
    ("210g x 12개", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "AMOUNT_X_COUNT"),
    ("210g*12개", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "AMOUNT_X_COUNT"),
    ("210g×12개", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "AMOUNT_X_COUNT"),
    ("과자 60g x 10봉", 12000, "식품", "식품", "100g당 2,000원", "per_100g", 2000, 10, 600, "g", "AMOUNT_X_COUNT"),
    ("12개 x 210g", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "COUNT_X_AMOUNT"),
    ("50g 10개입", 7980, "생활용품", "생활용품", "100g당 1,596원", "per_100g", 1596, 10, 500, "g", "ADJACENT_AMOUNT_COUNT"),
    ("210g 12개", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "ADJACENT_AMOUNT_COUNT"),
    ("100g 30개입", 15000, "생활용품", "생활용품", "100g당 500원", "per_100g", 500, 30, 3000, "g", "ADJACENT_AMOUNT_COUNT"),
    ("핫팩 50g 10개입", 7980, "생활용품", "생활용품", "100g당 1,596원", "per_100g", 1596, 10, 500, "g", "ADJACENT_AMOUNT_COUNT"),
    ("핫팩 100g x 30개입", 14500, "생활용품", "생활용품", "100g당 483원", "per_100g", 483, 30, 3000, "g", "AMOUNT_X_COUNT"),
    ("특란 1.8kg", 8990, "식품", "로켓프레시", "100g당 499원", "per_100g", 499, 1, 1800, "g", "SINGLE_AMOUNT_FRESH"),
    ("무항생제 신선 특란 1.8kg", 8990, "식품", "로켓프레시", "100g당 499원", "per_100g", 499, 1, 1800, "g", "SINGLE_AMOUNT_FRESH"),
    ("계란 1.8kg", 8990, "", "", "100g당 499원", "per_100g", 499, 1, 1800, "g", "SINGLE_AMOUNT_FRESH"),
    ("한우 등심 300g", 30000, "식품", "로켓프레시", "100g당 10,000원", "per_100g", 10000, 1, 300, "g", "SINGLE_AMOUNT_FRESH"),
    ("1.8kg 30구", 8990, "식품", "로켓프레시", "100g당 499원", "per_100g", 499, 30, 1800, "g", "ADJACENT_AMOUNT_TOTAL"),
    ("1.8kg", 9000, "식품", "식품", "100g당 500원", "per_100g", 500, 1, 1800, "g", "SINGLE_AMOUNT_LARGE"),
    ("6kg", 12000, "생활용품", "생활용품", "100g당 200원", "per_100g", 200, 1, 6000, "g", "SINGLE_AMOUNT_LARGE"),
    ("세제 6kg", 12900, "생활용품", "생활용품", "100g당 215원", "per_100g", 215, 1, 6000, "g", "SINGLE_AMOUNT_LARGE"),
    ("라면 120g x 5봉", 4000, "식품", "식품", "100g당 667원", "per_100g", 667, 5, 600, "g", "AMOUNT_X_COUNT"),
    ("즉석밥 210g x 12개", 12600, "식품", "식품", "100g당 500원", "per_100g", 500, 12, 2520, "g", "AMOUNT_X_COUNT"),
    ("과자 30g x 6봉", 3000, "식품", "식품", "100g당 1,667원", "per_100g", 1667, 6, 180, "g", "AMOUNT_X_COUNT"),
    ("참치캔 150g x 10캔", 15000, "식품", "식품", "100g당 1,000원", "per_100g", 1000, 10, 1500, "g", "AMOUNT_X_COUNT"),
    ("커피믹스 12g x 100T", 15000, "식품", "식품", "100g당 1,250원", "per_100g", 1250, 100, 1200, "g", "AMOUNT_X_COUNT"),
    ("녹차 티백 2g x 50개입", 10000, "식품", "식품", "100g당 10,000원", "per_100g", 10000, 50, 100, "g", "AMOUNT_X_COUNT"),
    ("스틱 2g x 30개", 15000, "식품", "식품", "100g당 25,000원", "per_100g", 25000, 30, 60, "g", "AMOUNT_X_COUNT"),

    # --- 매·롤·개·포·정·캡슐 등 개수 단가 -----------------------------------------
    ("코멧 키친타올 150매 x 8롤", 6990, "주방용품", "생활용품", "매당 5.8원", "per_count", 5.8, 8, 1200, "매", "COUNT_X_COUNT"),
    ("모나리자 키친타올 250매 x 12롤", 11730, "주방용품", "생활용품", "매당 3.9원", "per_count", 3.9, 12, 3000, "매", "COUNT_X_COUNT"),
    ("30롤 x 2팩", 36000, "생활용품", "생활용품", "롤당 600원", "per_count", 600, 2, 60, "롤", "COUNT_X_COUNT"),
    ("30롤*2팩", 36000, "생활용품", "생활용품", "롤당 600원", "per_count", 600, 2, 60, "롤", "COUNT_X_COUNT"),
    ("두루마리 화장지 30롤 x 2팩", 36000, "생활용품", "생활용품", "롤당 600원", "per_count", 600, 2, 60, "롤", "COUNT_X_COUNT"),
    ("물티슈 70매 10팩", 7000, "출산/유아동", "출산/유아", "매당 10원", "per_count", 10, 10, 700, "매", "ADJACENT_COUNT_PACK"),
    ("물티슈 70매 x 10팩", 7000, "출산/유아동", "출산/유아", "매당 10원", "per_count", 10, 10, 700, "매", "COUNT_X_COUNT"),
    ("70매 10팩", 7000, "출산/유아동", "출산/유아", "매당 10원", "per_count", 10, 10, 700, "매", "ADJACENT_COUNT_PACK"),
    ("150매 8롤", 6990, "주방용품", "생활용품", "매당 5.8원", "per_count", 5.8, 8, 1200, "매", "ADJACENT_COUNT_PACK"),
    ("30롤 2팩", 36000, "생활용품", "생활용품", "롤당 600원", "per_count", 600, 2, 60, "롤", "ADJACENT_COUNT_PACK"),
    ("1,200매 x 2팩", 12000, "생활용품", "생활용품", "매당 5원", "per_count", 5.0, 2, 2400, "매", "COUNT_X_COUNT"),
    ("마스크 50매 x 10팩", 30000, "생활용품", "생활용품", "매당 60원", "per_count", 60, 10, 500, "매", "COUNT_X_COUNT"),
    ("70매+70매", 4000, "생활용품", "생활용품", "매당 28.6원", "per_count", 28.6, 140, 140, "매", "PLUS_SAME_UNIT"),
    ("150매+150매", 6000, "생활용품", "생활용품", "매당 20원", "per_count", 20, 300, 300, "매", "PLUS_SAME_UNIT"),
    ("10개입 x 3팩", 9000, "생활용품", "생활용품", "개당 300원", "per_count", 300, 3, 30, "개", "COUNT_X_COUNT"),
    ("3개입 x 10개", 9000, "생활용품", "생활용품", "개당 300원", "per_count", 300, 30, 30, "개", "COUNT_X_COUNT"),
    ("100개입 x 10개", 50000, "생활용품", "생활용품", "개당 50원", "per_count", 50, 1000, 1000, "개", "COUNT_X_COUNT"),
    ("아바드 캐릭터 코튼 가제손수건 K형 20개입 세트", 11800, "생활용품", "패션의류", "개당 590원", "per_count", 590, 20, 20, "개", "SINGLE_COUNT_EXPLICIT"),
    ("오즈맘 유아동용 캐릭터 가제 손수건 10p 세트", 6440, "생활용품", "패션의류", "개당 644원", "per_count", 644, 10, 10, "개", "SINGLE_COUNT_EXPLICIT"),
    ("10p 세트", 3000, "생활용품", "생활용품", "개당 300원", "per_count", 300, 10, 10, "개", "SINGLE_COUNT_EXPLICIT"),
    ("30개입", 9000, "생활용품", "생활용품", "개당 300원", "per_count", 300, 30, 30, "개", "SINGLE_COUNT_EXPLICIT"),
    ("유산균 30정 x 2개", 30000, "식품", "식품", "정당 500원", "per_count", 500, 2, 60, "정", "COUNT_X_COUNT"),
    ("면봉 200입 x 3개", 6000, "뷰티", "뷰티", "개당 10원", "per_count", 10, 600, 600, "개", "COUNT_X_COUNT"),
    ("배터리 AA 20알 x 2팩", 12000, "생활용품", "생활용품", "알당 300원", "per_count", 300, 2, 40, "알", "COUNT_X_COUNT"),
    ("10개입 x 3팩", 9000, "생활용품", "생활용품", "개당 300원", "per_count", 300, 3, 30, "개", "COUNT_X_COUNT"),
    ("생수 2L", 1000, "식품", "식품", "100ml당 50원", "per_100ml", 50, 1, 2000, "ml", "SINGLE_AMOUNT_LARGE"),
    ("500ml", 1000, "생활용품", "생활용품", "100ml당 200원", "per_100ml", 200, 1, 500, "ml", "SINGLE_AMOUNT_LARGE"),
    ("1L", 2000, "생활용품", "생활용품", "100ml당 200원", "per_100ml", 200, 1, 1000, "ml", "SINGLE_AMOUNT_LARGE"),
    ("샴푸 1L", 12000, "생활용품", "생활용품", "100ml당 1,200원", "per_100ml", 1200, 1, 1000, "ml", "SINGLE_AMOUNT_LARGE"),
]

# (name, price, category, product_category, expected null_reason)
NULL_CASES = [
    # 입력 검증
    ("", 1000, "", "", "EMPTY_NAME"),
    ("   ", 1000, "", "", "EMPTY_NAME"),
    ("생수 2L x 6병", 0, "식품", "식품", "INVALID_PRICE"),
    ("생수 2L x 6병", -100, "식품", "식품", "INVALID_PRICE"),
    ("생수 2L x 6병", "abc", "식품", "식품", "INVALID_PRICE"),
    # 카테고리·비소모품 차단
    ("생수 2L x 6병", 7200, "국내투어", "국내투어", "BLOCKED_CATEGORY"),
    ("패딩 500ml x 2", 20000, "패션의류", "패션의류", "BLOCKED_CATEGORY"),
    ("프라이팬 2L x 2", 20000, "주방용품", "가전디지털", "BLOCKED_CATEGORY"),
    ("가계부 30매 x 10", 10000, "도서/음반", "도서/음반", "BLOCKED_CATEGORY"),
    ("주방저울 1kg x 2", 10000, "주방용품", "주방용품", "BLOCKED_TERM"),
    ("전자레인지 20L", 50000, "주방용품", "주방용품", "BLOCKED_TERM"),
    ("종이용기 520ml", 5000, "주방용품", "주방용품", "BLOCKED_TERM"),
    ("가스버너 + 케이스", 15000, "주방용품", "주방용품", "BLOCKED_TERM"),
    ("보조배터리 10000mAh", 18000, "가전디지털", "가전디지털", "BLOCKED_CATEGORY"),
    ("드럼세탁기 10kg", 500000, "생활용품", "생활용품", "BLOCKED_TERM"),
    # 옵션·증정·범위·혼합
    ("물티슈 70매 택1", 9900, "출산/유아동", "출산/유아", "AMBIGUOUS_OPTION"),
    ("샴푸 500ml 옵션선택", 9000, "뷰티", "뷰티", "AMBIGUOUS_OPTION"),
    ("세제 2L 랜덤발송", 9000, "생활용품", "생활용품", "AMBIGUOUS_OPTION"),
    ("생수 2L x 6병 증정", 7200, "식품", "식품", "AMBIGUOUS_OPTION"),
    ("세제 기획", 9000, "생활용품", "생활용품", "AMBIGUOUS_OPTION"),
    ("물티슈 모음", 9000, "생활용품", "생활용품", "AMBIGUOUS_OPTION"),
    ("샴푸 500ml+사은품", 9000, "뷰티", "뷰티", "AMBIGUOUS_OPTION"),
    ("1.8L+1.8L+증정", 3600, "식품", "식품", "AMBIGUOUS_OPTION"),
    ("생수 500ml~2L", 3000, "식품", "식품", "RANGE_EXPRESSION"),
    ("물티슈 70매~100매", 9000, "출산/유아동", "출산/유아", "RANGE_EXPRESSION"),
    ("코니 턱받이 5종 세트", 31000, "생활용품", "출산/유아", "ASSORTED_VARIETY"),
    ("세제 2+1", 9000, "생활용품", "생활용품", "PLUS_PROMO_AMBIGUOUS"),
    ("생수 2L 2+1", 3000, "식품", "식품", "PLUS_PROMO_AMBIGUOUS"),
    ("2+1 기획", 9000, "생활용품", "생활용품", "AMBIGUOUS_OPTION"),
    ("본품+리필", 15000, "생활용품", "생활용품", "MIXED_SET_NO_QTY"),
    ("본품+리필 500ml", 15000, "생활용품", "생활용품", "MIXED_SET_NO_QTY"),
    ("+ 케이스 포함", 15000, "생활용품", "생활용품", "MIXED_SET_NO_QTY"),
    ("500ml+100g", 9000, "생활용품", "생활용품", "MIXED_UNIT_SUM"),
    ("70매+10롤", 9000, "생활용품", "생활용품", "MIXED_UNIT_SUM"),
    ("500ml+10개입", 9000, "생활용품", "생활용품", "MIXED_UNIT_SUM"),
    ("1.8kg+30구", 9000, "식품", "식품", "MIXED_UNIT_SUM"),
    ("500ml x 100g", 9000, "생활용품", "생활용품", "MULT_UNIT_MISMATCH"),
    ("10g x 20ml", 9000, "생활용품", "생활용품", "MULT_UNIT_MISMATCH"),
    ("500ml x 2 + 500ml", 9000, "생활용품", "생활용품", "AMBIGUOUS_MULTI_QUANTITY"),
    ("3 x 500ml x 2", 9000, "생활용품", "생활용품", "AMBIGUOUS_MULTI_QUANTITY"),
    # 길이 치수
    ("크린랩 크린백 25cm x 35cm", 6120, "주방용품", "주방용품", "DIMENSION_PAIR"),
    ("문풍지 테이프 45mm x 5m", 3000, "홈인테리어", "생활용품", "DIMENSION_PAIR"),
    ("박스테이프 48mm*40m", 3410, "홈인테리어", "생활용품", "DIMENSION_PAIR"),
    ("테이프 클리너 16cm x 12m", 10890, "홈인테리어", "생활용품", "DIMENSION_PAIR"),
    ("셀카봉 171.7cm", 12900, "생활용품", "생활용품", "BLOCKED_TERM"),
    ("스마트폰 거치대 171.7cm", 12900, "생활용품", "생활용품", "DIMENSION_PAIR"),
    # 박스·세트 단독
    ("생수 1박스", 6000, "식품", "식품", "BOX_OR_SET_NO_UNIT"),
    ("물티슈 1세트", 9000, "출산/유아동", "출산/유아", "BOX_OR_SET_NO_UNIT"),
    ("1박스 생수 500ml", 6000, "식품", "식품", "BOX_OR_SET_NO_UNIT"),
    # 단일 토큰(총량 미확정) — 쿠팡 productName 옵션 수량 미포함 대비
    ("코멧 깨끗한 천연펄프 2겹 키친타월 150매", 6990, "주방용품", "생활용품", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("모나리자 스마트 다용도 키친타올 250매", 11730, "주방용품", "생활용품", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("프로그 향기나는 기저귀봉투 베이비파우더향 100p", 5560, "생활용품", "출산/유아", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("케라타 휴대용 기저귀 확실한 냄새 차단 배변봉투 SS 210p", 18810, "생활용품", "출산/유아", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("베이비베어 가제무지 면 손수건 10p", 6420, "생활용품", "패션의류", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("손수건 10p", 6420, "생활용품", "출산/유아", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("100매", 5000, "생활용품", "생활용품", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("비타민 30정", 30000, "식품", "식품", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("해피데이 따뜻해 포켓용 핫팩 100g", 14630, "홈인테리어", "생활용품", "SMALL_AMOUNT_PER_UNIT_ONLY"),
    ("불곰하사 파스형 쏘핫 붙이는 핫팩 50g", 8990, "홈인테리어", "생활용품", "SMALL_AMOUNT_PER_UNIT_ONLY"),
    ("샴푸 200ml", 9000, "뷰티", "뷰티", "SMALL_AMOUNT_PER_UNIT_ONLY"),
    ("세제 300g", 9000, "생활용품", "생활용품", "SMALL_AMOUNT_PER_UNIT_ONLY"),
    ("핫팩 100g", 5000, "생활용품", "생활용품", "SMALL_AMOUNT_PER_UNIT_ONLY"),
    ("애호박 1입", 2790, "식품", "로켓프레시", "COUNT_BELOW_MIN"),
    ("계란 1구", 500, "식품", "로켓프레시", "COUNT_BELOW_MIN"),
    ("참기름 5g", 3000, "식품", "식품", "AMOUNT_BELOW_MIN"),
    ("사프란 5g", 5000, "식품", "식품", "AMOUNT_BELOW_MIN"),
    ("2 x 3", 3000, "생활용품", "생활용품", "MULT_NO_UNIT"),
    ("2x4", 3000, "생활용품", "생활용품", "MULT_NO_UNIT"),
    ("500ml 10개입", 5000, "생활용품", "생활용품", "AMBIGUOUS_TOTAL_AND_COUNT"),
    ("1.2kg 100T", 15000, "식품", "식품", "AMBIGUOUS_TOTAL_AND_COUNT"),
    ("1L 500ml", 3000, "식품", "식품", "AMBIGUOUS_MULTI_QUANTITY"),
    ("500ml 2L 3L", 3000, "식품", "식품", "AMBIGUOUS_MULTI_QUANTITY"),
    ("양파 3개 5개", 3000, "식품", "식품", "AMBIGUOUS_MULTI_QUANTITY"),
    ("500ml x 0병", 3000, "식품", "식품", "INVALID_PRICE"),
    ("500ml x 0", 3000, "식품", "식품", "INVALID_PRICE"),
    # 이상치 단가
    ("생수 2L x 6병", 100, "식품", "식품", "OUTLIER_UNIT_PRICE"),
    ("생수 500ml x 20병", 50, "식품", "식품", "OUTLIER_UNIT_PRICE"),
    ("핫팩 50g 10개입", 50000, "생활용품", "생활용품", "OUTLIER_UNIT_PRICE"),
    ("물티슈 70매 10팩", 500000, "출산/유아동", "출산/유아", "OUTLIER_UNIT_PRICE"),
    ("50kg", 1000, "생활용품", "생활용품", "OUTLIER_UNIT_PRICE"),
    # 수량 없음·숫자 오인식 함정
    ("코멧 니트릴장갑 블랙", 6990, "주방용품", "주방용품", "NO_QUANTITY_IN_NAME"),
    ("퓨어덤 옴므 아쿠아 올인원 로션", 14000, "뷰티", "뷰티", "NO_QUANTITY_IN_NAME"),
    ("무선 2포트 어댑터", 4900, "생활용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("2개월 할인권", 9900, "생활용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("1인권", 20000, "생활용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("2X 크림", 7920, "뷰티", "뷰티", "NO_QUANTITY_IN_NAME"),
    ("서울우유 나 100% 우유", 5660, "식품", "로켓프레시", "NO_QUANTITY_IN_NAME"),
    ("탐사 순도74% 제설용 염화칼슘", 8390, "홈인테리어", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("Apple 2025 에어팟 프로 3 USB-C", 289900, "가전디지털", "가전디지털", "BLOCKED_CATEGORY"),
    ("매직캔 250 그린 로고리필 기저귀 쓰레기봉투", 16070, "생활용품", "출산/유아", "NO_QUANTITY_IN_NAME"),
    ("3겹 키친타올", 6860, "주방용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("코멧 2겹 키친타올 150매", 6990, "주방용품", "생활용품", "SINGLE_COUNT_PER_UNIT_ONLY"),
    ("5G 요금제 100GB", 9900, "생활용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("탐사 무인쇄 종이용기 520ml", 5190, "주방용품", "주방용품", "BLOCKED_TERM"),
    ("홈플래닛 초음파 가습기 4L", 23690, "가전디지털", "가전디지털", "BLOCKED_CATEGORY"),
    ("테크 실내건조 베이직 뉴 액체세제 일반용 단캡 본품", 15810, "생활용품", "생활용품", "NO_QUANTITY_IN_NAME"),
    ("신라명과 쫄깃한 생우유 식빵", 3420, "식품", "로켓프레시", "NO_QUANTITY_IN_NAME"),
    ("코카콜라 제로 무라벨", 22280, "식품", "식품", "NO_QUANTITY_IN_NAME"),
    ("제주삼다수 그린 무라벨", 6450, "식품", "식품", "NO_QUANTITY_IN_NAME"),
    ("탐사 캐릭터 스케치북 130g", 5950, "출산/유아동", "문구/사무용품", "BLOCKED_CATEGORY"),
]

# --------------------------------------------------------------------------- #
# v2.1 — 비소모품·용기 용량 가드 케이스 (경계·반례 포함 37건)
#   모두 unit_badge=None + null_reason="non_liquid_container_volume" 이어야 한다.
#   (name, price_krw, category, product_category, expected matched_pattern)
# --------------------------------------------------------------------------- #
GUARD_CASES = [
    # 실측 적발 원문 (라이브 2113b37 rk-8703221845)
    ("매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", 15000, "생활용품", "출산/유아", "NON_LIQUID_CONTAINER|27리터"),
    ("매직캔 휴지통 27리터", 15000, "생활용품", "출산/유아", "NON_LIQUID_CONTAINER|27리터"),
    # 휴지통·쓰레기통·종량제·리필봉투
    ("휴지통 20리터", 12000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|20리터"),
    ("쓰레기통 30L", 20000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|30L"),
    ("스테인리스 쓰레기통 50리터", 45000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|50리터"),
    ("종량제봉투 20L", 9900, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|20L"),
    ("종량제 봉투 50L x 10매", 15000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|50L"),
    ("리필 봉투 2L", 10000, "생활용품", "출산/유아", "NON_LIQUID_CONTAINER|2L"),
    ("기저귀 쓰레기봉투 30리터", 15900, "생활용품", "출산/유아", "NON_LIQUID_CONTAINER|30리터"),
    # 보관·수납
    ("보관함 30L", 15900, "가구/홈인테리어", "가구/홈인테리어", "NON_LIQUID_CONTAINER|30L"),
    ("수납함 45L", 21900, "가구/홈인테리어", "가구/홈인테리어", "NON_LIQUID_CONTAINER|45L"),
    # 밀폐·주방 용기·음용 용기
    ("밀폐용기 2L", 8900, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|2L"),
    ("물병 1.5L", 12000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|1.5L"),
    ("텀블러 900ml", 18000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|900ml"),
    ("보온병 2L", 25000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|2L"),
    ("물통 10L", 12900, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|10L"),
    ("양동이 15L", 9900, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|15L"),
    # 종이컵·종이용기류 (실측 153종 rk-1277818179 포함)
    ("탐사 고평량 종이컵 무인쇄 380ml", 6790, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|380ml"),
    ("종이컵 500ml x 100개", 10000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|500ml"),
    # 주방 가전·조리기구
    ("쿠쿠 전기밥솥 6L", 89000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|6L"),
    ("테팔 전기포트 1.7L", 35000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|1.7L"),
    ("커피포트 1.5L", 19900, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|1.5L"),
    ("테팔 포트 1.5L", 25000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|1.5L"),
    ("제습기 20L", 199000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|20L"),
    ("미니 건조기 4kg", 159000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|4kg"),
    ("냄비 5L", 35000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|5L"),
    ("프라이팬 2.5L", 25000, "주방용품", "주방용품", "NON_LIQUID_CONTAINER|2.5L"),
    ("가습기 4L", 23690, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|4L"),
    ("청소기 2L", 250000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|2L"),
    # 여행·레저 잡화
    ("캐리어 28인치 5kg", 89000, "여행/캠핑", "생활용품", "NON_LIQUID_CONTAINER|5kg"),
    ("배낭 30L", 39000, "여행/캠핑", "생활용품", "NON_LIQUID_CONTAINER|30L"),
    ("캠핑 텐트 5kg", 89000, "여행/캠핑", "생활용품", "NON_LIQUID_CONTAINER|5kg"),
    ("아이스박스 20L", 25900, "여행/캠핑", "생활용품", "NON_LIQUID_CONTAINER|20L"),
    ("가방 20L", 39000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|20L"),
    # 경계: 500ml 미만·금액 토큰이 있는 경우도 가드, 옵션 문구보다 가드 우선
    ("휴지통 300ml", 5000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|300ml"),
    ("휴지통 27리터 택1", 15000, "생활용품", "생활용품", "NON_LIQUID_CONTAINER|27리터"),
]

# (name, price, cat, product_category, expected badge) — 진짜 액체·식품·기존 정확 배지 회귀 0
GUARD_ALLOW_CASES = [
    ("세탁세제 2L", 12500, "생활용품", "생활용품", "100ml당 625원"),
    ("액체세탁세제 2L", 9900, "생활용품", "생활용품", "100ml당 495원"),
    ("주방세제 1.5L", 6900, "생활용품", "생활용품", "100ml당 460원"),
    ("주방세제 1L x 3개", 9900, "생활용품", "생활용품", "100ml당 330원"),
    ("제주삼다수 2L x 6병", 7200, "식품", "식품", "100ml당 60원"),
    ("서울우유 나 1L", 3200, "식품", "로켓프레시", "100ml당 320원"),
    ("샴푸 1L", 12000, "뷰티", "뷰티", "100ml당 1,200원"),
    ("섬유유연제 2L", 9900, "생활용품", "생활용품", "100ml당 495원"),
    ("린스 1.5L", 12000, "뷰티", "뷰티", "100ml당 800원"),
    ("바디워시 1L", 8900, "뷰티", "뷰티", "100ml당 890원"),
    ("핸드워시 500ml x 3개", 9000, "뷰티", "뷰티", "100ml당 600원"),
    ("식용유 1.8L", 6900, "식품", "식품", "100ml당 383원"),
    ("간장 1.5L", 6000, "식품", "식품", "100ml당 400원"),
    ("콜라 500ml x 20병", 20000, "식품", "식품", "100ml당 200원"),
    # '포트' 단독어 가드의 반례: 포트와인은 액체 상품(오차단 0)
    ("포트와인 750ml", 15000, "식품", "식품", "100ml당 2,000원"),
    # 개수 기반 배지는 가드 대상이 아니다(기존 정확 배지 유지)
    ("쓰레기봉투 100p x 10팩", 30000, "생활용품", "생활용품", "개당 30원"),
    ("물티슈 70매 10팩", 7000, "출산/유아동", "출산/유아", "매당 10원"),
    ("아바드 캐릭터 코튼 가제손수건 K형 20개입 세트", 11800, "생활용품", "패션의류", "개당 590원"),
    # 용기 단어가 없으면 기존 g/kg·ml 배지 그대로
    ("핫팩 50g 10개입", 7980, "홈인테리어", "생활용품", "100g당 1,596원"),
    ("특란 1.8kg", 8990, "식품", "로켓프레시", "100g당 499원"),
    ("커피믹스 12g x 100T", 15000, "식품", "식품", "100g당 1,250원"),
    ("과자 60g x 10봉", 12000, "식품", "식품", "100g당 2,000원"),
    ("핫팩 100g x 30개입", 14500, "생활용품", "생활용품", "100g당 483원"),
]

# 스냅샷: tests/fixtures 고정 픽스처(149종 2e421c7 · 153종 2113b37). 기대값은 sidecar 파일에서 읽는다.
FIXTURES = HERE / "fixtures"
SNAPSHOT_149 = FIXTURES / "truedeal_goldbox_149_2e421c7.json"
SNAPSHOT_153 = FIXTURES / "truedeal_goldbox_2113b37_153.json"
SNAPSHOT_149_MD5_FILE = FIXTURES / "truedeal_goldbox_149_2e421c7.md5"
SNAPSHOT_153_MD5_FILE = FIXTURES / "truedeal_goldbox_2113b37_153.md5"
DIGESTS_FILE = FIXTURES / "unit_badge_v21_digests.json"


def _expected_md5(sidecar: Path) -> str:
    return sidecar.read_text(encoding="utf-8").split()[0]


def _expected_digests() -> dict:
    return json.loads(DIGESTS_FILE.read_text(encoding="utf-8"))

RESULT_KEYS = {
    "unit_badge", "unit_type", "unit_price_krw", "total_count", "unit_qty",
    "unit_base", "confidence", "null_reason", "matched_pattern",
}


class TestUnitBadgeV2Positive(unittest.TestCase):
    def test_positive_cases(self):
        for (name, price, cat, pcat, badge, utype, uval, tcnt, uqty, ubase, pat) in POSITIVE_CASES:
            with self.subTest(name=name, price=price):
                res = v2.parse_unit_badge(name, price, cat, pcat)
                self.assertEqual(set(res.keys()), RESULT_KEYS)
                self.assertEqual(res["unit_badge"], badge, res)
                self.assertEqual(res["unit_type"], utype, res)
                self.assertEqual(res["unit_price_krw"], uval, res)
                self.assertEqual(res["total_count"], tcnt, res)
                self.assertEqual(res["unit_qty"], uqty, res)
                self.assertEqual(res["unit_base"], ubase, res)
                self.assertEqual(res["confidence"], "high", res)
                self.assertIsNone(res["null_reason"], res)
                self.assertTrue(str(res["matched_pattern"]).startswith(pat), res["matched_pattern"])
                self.assertTrue(badge.endswith("원"), badge)

    def test_badge_formula_recompute(self):
        """부착된 모든 케이스: price × (100 또는 1) ÷ unit_qty == unit_price_krw(반올림)."""
        for (name, price, cat, pcat, *_rest) in POSITIVE_CASES:
            with self.subTest(name=name):
                res = v2.parse_unit_badge(name, price, cat, pcat)
                if res["unit_type"] == "per_count":
                    raw = price / res["unit_qty"]
                else:
                    raw = price * 100.0 / res["unit_qty"]
                want = int(raw + 0.5) if raw >= 100 else round(raw, 1)
                self.assertEqual(res["unit_price_krw"], want, f"{name}: raw={raw}")

    def test_legacy_compatible_fields(self):
        res = v2.parse_unit_badge("제주삼다수 2L x 6병", 7200, "식품", "식품")
        legacy = v2.legacy_compatible_fields(res)
        self.assertEqual(legacy, {"unit_badge": "100ml당 60원", "unit_price_krw": 60, "unit_basis": "100ml"})
        null_legacy = v2.legacy_compatible_fields(v2.parse_unit_badge("키친타올 150매", 6990))
        self.assertEqual(null_legacy, {"unit_badge": None, "unit_price_krw": None, "unit_basis": None})
        res2 = v2.parse_unit_badge("물티슈 70매 10팩", 7000)
        self.assertEqual(v2.legacy_compatible_fields(res2)["unit_basis"], "매")

    def test_apply_unit_fields_dropin(self):
        items = [
            {"name": "제주삼다수 2L x 6병", "price_krw": 7200, "category": "식품", "product_category": "식품"},
            {"name": "모나리자 키친타올 250매", "price_krw": 11730, "category": "주방용품", "product_category": "생활용품"},
            {"name": "하루온 붙이는 핫팩 50g 10개입", "price_krw": 7980, "category": "홈인테리어", "product_category": "생활용품"},
        ]
        attached = v2.apply_unit_fields(items)
        self.assertEqual(attached, 2)
        self.assertEqual(items[0]["unit_badge"], "100ml당 60원")
        self.assertIsNone(items[1]["unit_badge"])
        self.assertIsNone(items[1]["unit_price_krw"])
        self.assertIsNone(items[1]["unit_basis"])
        self.assertEqual(items[2]["unit_badge"], "100g당 1,596원")
        self.assertEqual(items[2]["unit_basis"], "100g")


class TestUnitBadgeV2Null(unittest.TestCase):
    def test_null_cases(self):
        for (name, price, cat, pcat, reason) in NULL_CASES:
            with self.subTest(name=name, price=price):
                res = v2.parse_unit_badge(name, price, cat, pcat)
                self.assertEqual(set(res.keys()), RESULT_KEYS)
                self.assertIsNone(res["unit_badge"], res)
                self.assertIsNone(res["unit_type"], res)
                self.assertIsNone(res["unit_price_krw"], res)
                self.assertIsNone(res["total_count"], res)
                self.assertIsNone(res["unit_qty"], res)
                self.assertIsNone(res["unit_base"], res)
                self.assertIsNone(res["confidence"], res)
                self.assertEqual(res["null_reason"], reason, res)
                if res["matched_pattern"] is not None:
                    self.assertIsInstance(res["matched_pattern"], str)

    def test_null_reason_in_enum(self):
        for (name, price, cat, pcat, reason) in NULL_CASES:
            self.assertIn(reason, v2.NULL_REASONS, reason)

    def test_all_null_cases_are_null(self):
        self.assertGreaterEqual(len(NULL_CASES), 30)
        self.assertGreaterEqual(len(POSITIVE_CASES) + len(NULL_CASES), 80)


class TestUnitBadgeV2Snapshot(unittest.TestCase):
    """실제 골드박스 149종 스냅샷(2e421c7) 전수 실행 회귀 테스트."""

    @classmethod
    def setUpClass(cls):
        import hashlib
        cls.snapshot = SNAPSHOT_149 if SNAPSHOT_149.exists() else None
        if cls.snapshot is None:
            raise unittest.SkipTest("goldbox snapshot not found")
        assert hashlib.md5(cls.snapshot.read_bytes()).hexdigest() == _expected_md5(SNAPSHOT_149_MD5_FILE)

    def test_snapshot_149(self):
        doc = json.loads(self.snapshot.read_text(encoding="utf-8"))
        items = doc["items"]
        self.assertEqual(len(items), 149)
        attached = []
        for it in items:
            res = v2.parse_unit_badge(
                str(it.get("name") or ""), it.get("price_krw") or 0,
                str(it.get("category") or ""), str(it.get("product_category") or ""),
            )
            self.assertEqual(set(res.keys()), RESULT_KEYS)
            if res["unit_badge"]:
                attached.append((it["item_id"], res["unit_badge"]))
        self.assertEqual(attached, [
            ("rk-8609429313", "100g당 499원"),
            ("rk-9643335", "개당 590원"),
            ("rk-117235005", "개당 644원"),
            ("rk-8391768862", "100g당 1,596원"),
        ])

    def test_snapshot_prevents_known_mislabeled_legacy(self):
        """기존 v1 이 붙인 키친타월 매당·핫팩 100g당(옵션 수량 누락)은 v2 에서 모두 null 이어야 한다."""
        doc = json.loads(self.snapshot.read_text(encoding="utf-8"))
        must_be_null_ids = {
            "rk-169280610", "rk-8291072955", "rk-7572829529", "rk-8274844249",  # 키친타월 4
            "rk-8520281997", "rk-8510780911",  # 기저귀봉투 100p 2
            "rk-9032104227", "rk-9670451408", "rk-9254396859",  # 핫팩 단일 g 3
            "rk-7746926863", "rk-9389565227", "rk-7217658918",  # 핫팩 단일 g 3
            "rk-8703221845",  # (수량 없음)
        }
        found = set()
        for it in doc["items"]:
            res = v2.parse_unit_badge(
                str(it.get("name") or ""), it.get("price_krw") or 0,
                str(it.get("category") or ""), str(it.get("product_category") or ""),
            )
            if it["item_id"] in must_be_null_ids:
                found.add(it["item_id"])
                self.assertIsNone(res["unit_badge"], f"{it['item_id']} {it['name']} -> {res}")
        self.assertEqual(found, must_be_null_ids)

    def test_no_duplicate_positive_names(self):
        names = [c[0] for c in POSITIVE_CASES]
        # 완전 중복은 의도적 재검증(동일 케이스 반복)만 허용
        dupes = {n for n in names if names.count(n) > 1}
        self.assertTrue(dupes <= {"10개입 x 3팩"}, dupes)


RESULT_SNAPSHOT_KEYS = (
    "unit_badge", "unit_price_krw", "unit_type", "total_count", "unit_qty",
    "unit_base", "confidence", "null_reason", "matched_pattern",
)


def _snapshot_digest(path):
    import hashlib
    doc = json.loads(path.read_text(encoding="utf-8"))
    lines = []
    for it in doc["items"]:
        r = v2.parse_unit_badge(
            str(it.get("name") or ""), it.get("price_krw") or 0,
            str(it.get("category") or ""), str(it.get("product_category") or ""),
        )
        rec = {"id": it["item_id"]}
        rec.update({k: r[k] for k in RESULT_SNAPSHOT_KEYS})
        lines.append(json.dumps(rec, ensure_ascii=False, sort_keys=True))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


class TestUnitBadgeV21Guard(unittest.TestCase):
    """v2.1 비소모품·용기 용량 가드."""

    def test_guard_cases_blocked_with_reason(self):
        for (name, price, cat, pcat, pat) in GUARD_CASES:
            with self.subTest(name=name, price=price):
                res = v2.parse_unit_badge(name, price, cat, pcat)
                self.assertEqual(set(res.keys()), RESULT_KEYS)
                self.assertIsNone(res["unit_badge"], res)
                self.assertIsNone(res["unit_type"], res)
                self.assertIsNone(res["unit_price_krw"], res)
                self.assertIsNone(res["total_count"], res)
                self.assertIsNone(res["unit_qty"], res)
                self.assertIsNone(res["unit_base"], res)
                self.assertIsNone(res["confidence"], res)
                self.assertEqual(res["null_reason"], "non_liquid_container_volume", res)
                self.assertEqual(res["matched_pattern"], pat, res)

    def test_guard_reason_in_enum(self):
        self.assertIn("non_liquid_container_volume", v2.NULL_REASONS)
        self.assertEqual(v2.PARSER_VERSION, "2.1.0")

    def test_rk_8703221845_live_name_is_blocked(self):
        """라이브 2113b37 실측 오표기: 100ml당 55.6원 → None + non_liquid_container_volume."""
        name = "매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB"
        res = v2.parse_unit_badge(name, 15000, "생활용품", "출산/유아")
        self.assertIsNone(res["unit_badge"])
        self.assertEqual(res["null_reason"], "non_liquid_container_volume")
        self.assertEqual(res["matched_pattern"], "NON_LIQUID_CONTAINER|27리터")
        self.assertEqual(
            v2.legacy_compatible_fields(res),
            {"unit_badge": None, "unit_price_krw": None, "unit_basis": None},
        )

    def test_guard_allow_cases_no_regression(self):
        """세탁세제·주방세제·생수·우유·샴푸·섬유유연제 등 진짜 액체는 그대로 배지 부착."""
        for (name, price, cat, pcat, badge) in GUARD_ALLOW_CASES:
            with self.subTest(name=name, price=price):
                res = v2.parse_unit_badge(name, price, cat, pcat)
                self.assertEqual(res["unit_badge"], badge, res)
                self.assertEqual(res["confidence"], "high", res)
                self.assertIsNone(res["null_reason"], res)
                self.assertNotEqual(res["null_reason"], "non_liquid_container_volume")

    def test_new_case_count_minimum(self):
        self.assertGreaterEqual(len(GUARD_CASES), 20)
        self.assertGreaterEqual(len(GUARD_CASES) + len(GUARD_ALLOW_CASES), 50)

    def test_apply_unit_fields_drops_guarded_badge(self):
        items = [
            {"name": "매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", "price_krw": 15000,
             "category": "생활용품", "product_category": "출산/유아"},
            {"name": "세탁세제 2L", "price_krw": 12500, "category": "생활용품", "product_category": "생활용품"},
        ]
        attached = v2.apply_unit_fields(items)
        self.assertEqual(attached, 1)
        self.assertIsNone(items[0]["unit_badge"])
        self.assertIsNone(items[0]["unit_basis"])
        self.assertEqual(items[1]["unit_badge"], "100ml당 625원")
        self.assertEqual(items[1]["unit_basis"], "100ml")


class TestUnitBadgeV21Snapshot153(unittest.TestCase):
    """라이브 2113b37 골드박스 153종 전수 회귀 + v2 대비 변화 고정."""

    @classmethod
    def setUpClass(cls):
        import hashlib
        if not SNAPSHOT_153.exists():
            raise unittest.SkipTest("153 snapshot not found")
        cls.md5 = hashlib.md5(SNAPSHOT_153.read_bytes()).hexdigest()
        cls.doc = json.loads(SNAPSHOT_153.read_text(encoding="utf-8"))

    def test_snapshot_153_pinned(self):
        self.assertEqual(self.md5, _expected_md5(SNAPSHOT_153_MD5_FILE))
        self.assertEqual(len(self.doc["items"]), 153)

    def test_snapshot_153_attached_after_guard(self):
        attached = []
        guard_ids = []
        for it in self.doc["items"]:
            res = v2.parse_unit_badge(
                str(it.get("name") or ""), it.get("price_krw") or 0,
                str(it.get("category") or ""), str(it.get("product_category") or ""),
            )
            self.assertEqual(set(res.keys()), RESULT_KEYS)
            if res["unit_badge"]:
                attached.append((it["item_id"], res["unit_badge"]))
            if res["null_reason"] == "non_liquid_container_volume":
                guard_ids.append(it["item_id"])
        self.assertEqual(attached, [
            ("rk-8609429313", "100g당 499원"),
            ("rk-9643335", "개당 590원"),
            ("rk-117235005", "개당 644원"),
            ("rk-8391768862", "100g당 1,596원"),
        ])
        self.assertEqual(sorted(guard_ids), ["rk-1277818179", "rk-8703221845"])

    def test_snapshot_153_rk_8703221845_guard(self):
        item = next(it for it in self.doc["items"] if it["item_id"] == "rk-8703221845")
        res = v2.parse_unit_badge(item["name"], item["price_krw"], item["category"], item["product_category"])
        self.assertIsNone(res["unit_badge"])
        self.assertEqual(res["null_reason"], "non_liquid_container_volume")
        self.assertEqual(res["matched_pattern"], "NON_LIQUID_CONTAINER|27리터")

    def test_snapshot_153_digest(self):
        self.assertEqual(
            _snapshot_digest(SNAPSHOT_153),
            _expected_digests()["snapshot_153_2113b37_sha256"],
        )

    def test_snapshot_149_zero_regression(self):
        """2e421c7 149종: v2 와 v2.1 결과 다이제스트 동일(변화 0)."""
        self.assertEqual(
            _snapshot_digest(SNAPSHOT_149),
            _expected_digests()["snapshot_149_2e421c7_sha256"],
        )
        doc = json.loads(SNAPSHOT_149.read_text(encoding="utf-8"))
        guard_hits = [
            it["item_id"] for it in doc["items"]
            if v2.parse_unit_badge(
                str(it.get("name") or ""), it.get("price_krw") or 0,
                str(it.get("category") or ""), str(it.get("product_category") or ""),
            )["null_reason"] == "non_liquid_container_volume"
        ]
        self.assertEqual(guard_hits, [])


class TestSyncDelegationV21(unittest.TestCase):
    """scripts/truedeal_goldbox_sync.py 가 unit_badge_parser_v2 모듈(=v2.1.0)로 위임하는지 통합 확인.

    저장소 배치: scripts/unit_badge_parser_v2.py 를 v2.1.0 내용으로 올렸고 모듈명을 유지했으므로
    동기화 스크립트는 무수정으로 v2.1 가드를 그대로 쓰게 된다.
    """

    def test_sync_uses_v21_parser_module(self):
        from scripts import truedeal_goldbox_sync as gb
        self.assertIs(gb.unit_badge_v2, v2)
        self.assertEqual(gb.unit_badge_v2.PARSER_VERSION, "2.1.0")

    def test_sync_parse_unit_price_blocks_magiccan_27l_and_paper_cup(self):
        from scripts import truedeal_goldbox_sync as gb
        self.assertIsNone(gb.parse_unit_price(
            "매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", 15000, "생활용품", "출산/유아"))
        self.assertIsNone(gb.parse_unit_price("탐사 고평량 종이컵 무인쇄 380ml", 6790, "주방용품", "주방용품"))

    def test_sync_parse_unit_price_keeps_true_liquid_badges(self):
        from scripts import truedeal_goldbox_sync as gb
        self.assertEqual(
            gb.parse_unit_price("제주삼다수 2L x 6병", 7200, "식품", "식품"),
            {"unit_badge": "100ml당 60원", "unit_price_krw": 60, "unit_basis": "100ml"},
        )

    def test_sync_apply_unit_fields_drops_guarded_badge(self):
        from scripts import truedeal_goldbox_sync as gb
        items = [
            {"name": "매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", "price_krw": 15000,
             "category": "생활용품", "product_category": "출산/유아"},
            {"name": "세탁세제 2L", "price_krw": 12500, "category": "생활용품", "product_category": "생활용품"},
        ]
        self.assertEqual(gb.apply_unit_fields(items), 1)
        self.assertIsNone(items[0]["unit_badge"])
        self.assertIsNone(items[0]["unit_price_krw"])
        self.assertIsNone(items[0]["unit_basis"])
        self.assertEqual(items[1]["unit_badge"], "100ml당 625원")
        self.assertEqual(items[1]["unit_basis"], "100ml")


if __name__ == "__main__":
    unittest.main(verbosity=2)
