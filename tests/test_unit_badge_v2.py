#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unit_badge_parser_v2 단위 테스트.

- 정상(high) 케이스: 복합 곱셈·소수점·한글/영문 단위 혼용·동일 단위 합·인접 수량·명시적 총개수
- 모호/함정(null) 케이스: 범위·택1·2+1·사은품·본품+리필·세트/박스·치수·비소모품·이상 단가 등

실행:
  cd /workspace/truedeal_unit_badge_v2 && python3 -m unittest -v
  또는 /workspace 에서 python3 -m unittest discover -s truedeal_unit_badge_v2 -v
"""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG_DIR = HERE.parent
# 저장소 배치: scripts/unit_badge_parser_v2.py · data/truedeal_goldbox.json
SCRIPTS_DIR = PKG_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import unit_badge_parser_v2 as v2  # noqa: E402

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
    # main(762304db) 09:29 핫픽스 회귀 케이스 승계 — 휴지통·리필 봉투 이름이어도 리터 용량을 뺀 개수 수량은 그대로 단가를 계산한다(과차단 방지)
    ("매직캔 리필 봉투 250매 x 2팩", 14200, "생활용품", "출산/유아", "매당 28.4원", "per_count", 28.4, 2, 500, "매", "COUNT_X_COUNT"),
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
    # main(762304db) 09:29 핫픽스 회귀 케이스 승계 — 휴지통·리필 봉투의 '27리터/20L'는 통의 용량 표기.
    # main 은 좁은 수리(NO_QUANTITY_IN_NAME / SINGLE_COUNT_PER_UNIT_ONLY)로 막았고, v2.1 은 금액 토큰을
    # 먼저 차단해 같은 3건을 non_liquid_container_volume 으로 막는다(사유만 구체화, unit_badge=None 동일).
    ("매직캔 휴지통 27리터 M280 MJ280 MH280 리필 봉투 280RB", 14200, "생활용품", "출산/유아", "non_liquid_container_volume"),
    ("매직캔 리필봉투 27리터 280RB", 14200, "생활용품", "출산/유아", "non_liquid_container_volume"),
    ("매직캔 리필 봉투 20L 250매", 14200, "생활용품", "출산/유아", "non_liquid_container_volume"),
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

# 2026-12-31 분리: data/truedeal_goldbox.json 은 쿠팡 자동 동기화(chore(truedeal): auto-sync coupang offers)로
# 상품 수·상품명·가격이 매번 바뀐다. 고정 149종 회귀 스냅샷은 2e421c7 시점 실측본을 저장소에 동봉한
# 고정 픽스처만 읽는다(라이브 파일 비의존). 라이브 파일 대상 불변성/오표기 방지 스모크는
# tests/test_goldbox_live_smoke.py 로 분리했다.
SNAPSHOT_FIXTURE = HERE / "fixtures" / "truedeal_goldbox_149_2e421c7.json"
SNAPSHOT_FIXTURE_MD5_FILE = HERE / "fixtures" / "truedeal_goldbox_149_2e421c7.md5"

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
        # 라이브 data/truedeal_goldbox.json(자동 동기화·수량 가변)에는 의존하지 않는다.
        cls.snapshot = SNAPSHOT_FIXTURE
        if not cls.snapshot.exists():
            raise unittest.SkipTest(f"pinned goldbox snapshot fixture not found: {SNAPSHOT_FIXTURE}")

    def test_snapshot_fixture_is_pinned_2e421c7(self):
        """스냅샷 픽스처가 2e421c7 실측 149종 바이트 그대로인지 고정(드리프트 방지)."""
        want = SNAPSHOT_FIXTURE_MD5_FILE.read_text(encoding="utf-8").split()[0]
        self.assertEqual(hashlib.md5(SNAPSHOT_FIXTURE.read_bytes()).hexdigest(), want)
        doc = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertEqual(len(doc["items"]), 149)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
