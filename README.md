# 💎 TrueDeal Radar — 자동 수집 파이프라인 (`truedeal-pipeline/`)

무료 **공식 API 4종 + 공식 RSS 피드**에서만 상품 가격을 수집해 → 상품별 **365일 롤링 가격 이력**(`data/history.json`)을 쌓고 → **100점 루브릭**으로 자동 채점해 → **노출 게이트(2026-12-27 현재 75점) 이상만** `data/deals.json`에 출력하는 GitHub Actions 기반 파이프라인입니다.

> **메모(2026-12-27)**: 지금은 KCA 참가격 단일 소스라 80점 통과 딜이 0건이라 노출 게이트를 **80 → 75로 완화**했다. 수집 소스·딜이 충분히 쌓이면(네이버·쿠팡 등 추가 가동 후) `truedeal_pipeline/config.py` 의 `DEFAULT_MIN_SCORE` 를 **80으로 되올린다**(`rubric.PASS_THRESHOLD` 가 이 값을 그대로 쓴다). 75~79점 딜은 배지 경계(80)가 그대로라 `conditional`(조건 확인 필요) 배지로 게재된다.

- 서버비 0원 · 무단 크롤링 0건 (공식 OpenAPI·공식 RSS 이외의 요청 없음)
- 키/식별자 하드코딩 0건 — 전부 환경변수/GitHub Secrets 주입, 미설정 시 **안전 폴백**(경고 로그 + 빈 결과, 예외 없음)
- 이 폴더를 **그대로 GitHub 저장소 루트**로 올리면 `.github/workflows/update-deals.yml` 이 동작합니다.
- 기존 TrueDeal 기획(`deliverables/truedeal-spec/`)과 정합:
  - 카테고리: **C1 영양제·건강기능식품(4.15) → C3 대용량 생활소모품(3.88) → C2 데일리 스킨케어·퍼스널케어(3.65) → C4 디지털 주변기기(3.10)** 가중치 그대로 사용
  - 배지 등급: **verified ≥80 / conditional ≥55 / unconfirmed** — `truedeal_rubric_v1.js` 와 동일한 이름
  - 배송비 포함 실구매가·정가 부풀리기(할인 과장 폭)·조건부 할인 감점 규칙도 루브릭 v1 과 같은 기준 사용

---

## 1. 폴더 구조

```
truedeal-pipeline/                      ← GitHub 저장소 루트로 사용
├── .github/workflows/update-deals.yml  # 하루 3회 cron(KST 09:10/15:10/21:10) + workflow_dispatch
├── data/
│   ├── history.json                    # 상품별 롤링 가격 이력 (기본 365일, 30~365 설정 가능)
│   └── deals.json                      # 노출 게이트(현재 75점) 이상 딜만 (스케줄 워크플로가 자동 커밋·푸시)
├── truedeal_pipeline/
│   ├── __init__.py / __main__.py / cli.py
│   ├── config.py                       # 환경변수 → 설정 (보관일 30~365 보정, 키워드·환율)
│   ├── models.py                       # DealItem 표준 스키마 + 카테고리 분류(C1/C3/C2/C4)
│   ├── http_client.py                  # requests 래퍼 (+ 테스트용 FakeHttp)
│   ├── history.py                      # HistoryStore: 기록·같은날 교체·롤링 prune·원자적 저장
│   ├── rubric.py                       # 100점 루브릭 score_item()
│   ├── pipeline.py                     # 수집 → 기록 → 채점 → 노출 게이트(75점) 필터 → JSON 저장
│   └── adapters/
│       ├── base.py                     # 안전 폴백 공통 기반 (절대 예외를 던지지 않음)
│       ├── kca_price.py                # ① 한국소비자원 참가격 오픈API (XML)
│       ├── naver_shopping.py           # ② 네이버 쇼핑 검색 API (JSON)
│       ├── coupang_partners.py         # ③ 쿠팡 파트너스 API (HMAC-SHA256 CEA 서명)
│       ├── global_feeds.py             # ④ eBay Browse API · AliExpress Affiliate API · 공식 RSS/Atom
│       └── xml_utils.py
├── tests/                              # pytest (어댑터 폴백·파싱·HMAC·이력·루브릭·e2e·워크플로 위생)
├── requirements.txt · pytest.ini · .gitignore
└── README.md
```

## 2. 동작 흐름

```
[GitHub Actions cron 3회/일]
        │
        ▼
① KCA 참가격  ② 네이버 쇼핑  ③ 쿠팡 파트너스  ④ eBay/AliExpress/RSS
        │  (키 미설정·오류 → 경고 로그 + 빈 결과, 나머지 어댑터는 계속)
        ▼
DealItem 정규화 (가격 KRW, 배송비, 정가, 판매처, 평점, 카테고리, 수요신호)
        ▼
data/history.json — 상품ID(=`source:item_id`)별 하루 1포인트(배송비 제외가+배송비)
   · 같은 날 재실행 시 그날 포인트 교체   · 오늘 포함 365일 밖 포인트는 prune
        ▼
rubric.score_item() — 100점 채점 (배송비 포함 실구매가 vs 롤링 중앙값·최저가)
        ▼
total ≥ 75 (기본 노출 게이트) 인 딜만 점수 내림차순으로 data/deals.json 출력 (+전체 요약·어댑터 상태)
        ▼
deals.json / history.json 이 바뀐 경우에만 bot 커밋 & push
```

실행:

```bash
# 로컬
python -m truedeal_pipeline --output-dir data          # data/history.json · data/deals.json 갱신
python -m truedeal_pipeline --output-dir data --dry-run  # 파일 쓰지 않고 요약 JSON만 출력
python -m truedeal_pipeline --min-score 75 --retention-days 365 -v    # 80으로 되올릴 때는 --min-score 80

# 테스트 (저장소 루트에서)
python -m pytest -q
```

의존성: `pip install -r requirements.txt` (requests · pytest · PyYAML)

## 3. 수집 어댑터 4종

| # | 모듈 | 소스(공식) | 필수 환경변수 | 선택 환경변수 | 미설정/오류 시 |
|---|---|---|---|---|---|
| ① | `adapters/kca_price.py` | 한국소비자원 참가격(생필품 가격 정보) 오픈API — `apis.data.go.kr/B551919/ProductPriceInfoService` (XML) | `DATA_GO_KR_API_KEY` | `KCA_GOOD_IDS`(기본: 샴푸 `1308,1309,1311,1660` · 세탁세제 `1276,1274,1286` · 화장지 `1563` · 치약 `1317` · 선크림 `1557` · 로션 `1297,1298`), `KCA_MAX_GOODS`(20), `KCA_MAX_ITEMS`(200), `KCA_NUM_ROWS`(50), `KCA_INSPECT_DAY`(YYYYMMDD, 없으면 최근 공개 금요일 자동 탐색), `KCA_BACKFILL_SURVEYS`(auto — 비우거나 auto 면 365일 창의 과거 조사일 중 최신 조사일 상품 집합이 이력에 충분히 없는 날만 자동 백필; 0=최신만; N=강제 N회) | 경고 로그 + `[]`, status=`skipped` |
| ② | `adapters/naver_shopping.py` | 네이버 쇼핑 검색 API — `openapi.naver.com/v1/search/shop.json` | `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` | `NAVER_DISPLAY`(20), `NAVER_SORT`(sim), `NAVER_MAX_KEYWORDS`(4) | 경고 로그 + `[]` |
| ③ | `adapters/coupang_partners.py` | 쿠팡 파트너스 오픈 API — `api-gateway.coupang.com/v2/providers/affiliate_open_api/apis/openapi/products/search` | `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY` | `COUPANG_LIMIT`(10), `COUPANG_MAX_KEYWORDS`(3) | 경고 로그 + `[]` |
| ④ | `adapters/global_feeds.py` | eBay Browse API(`api.ebay.com/buy/browse/v1/item_summary/search`, OAuth client_credentials) / AliExpress Affiliate API(`api.taobao.com/router/rest`, TOP MD5 서명) / 공식 RSS·Atom | 셋 중 하나: `EBAY_APP_ID`+`EBAY_CLIENT_SECRET` · `ALIEXPRESS_APP_KEY`+`ALIEXPRESS_APP_SECRET` · `GLOBAL_RSS_URLS` | `EBAY_CERT_ID`, `EBAY_LIMIT`(10), `EBAY_MAX_KEYWORDS`(2), `ALIEXPRESS_TRACKING_ID`, `ALIEXPRESS_PAGE_SIZE`(10), `ALIEXPRESS_MAX_KEYWORDS`(2), `RSS_DEFAULT_CURRENCY`(KRW) | 경고 로그 + `[]` |

공통:

- `TRUEDEAL_KEYWORDS` — 검색 키워드(쉼표 구분). 기본: 유산균, 오메가3, 비타민D, 세탁세제, 화장지, 샴푸, 선크림, 치약
- `TRUEDEAL_USD_KRW` — USD→KRW 환산 가정값(기본 1400, News: 실시간 환율 API 없이 **고정 가정**). USD 외 통화는 건너뜀.
- `TRUEDEAL_MAX_KEYWORDS` — 어댑터별 최대 키워드 수 상한(기본 3)
- `HISTORY_RETENTION_DAYS` — 롤링 보관 일수(기본 365, **30~365 범위로 자동 보정**)
- `TRUEDEAL_MIN_SCORE` — 노출 게이트 점수(기본 75, 2026-12-27 80→75 완화 · 소스·딜이 쌓이면 80으로 되올림)

**쿠팡 서명 구조**: `message = signed-date + method + path + query` → `signature = hex(HMAC_SHA256(secret_key, message))` → 헤더
`Authorization: CEA algorithm=HmacSHA256,access-key=…,signed-date=yyMMdd'T'HHmmss'Z',signature=…` (테스트 `tests/test_coupang_hmac.py`).

## 4. 100점 루브릭 — TrueDeal Radar Score v1

배송비 포함 실구매가(`price + shipping`)를 **오늘까지 포함한 롤링 이력**의 중앙값·최저가와 비교합니다. 같은 입력이면 항상 같은 점수(결정적)입니다.

| 항목 | 배점 | 산식 (요약) |
|---|---|---|
| **A. 최저가 대비 할인** `price_drop` | 0~40 | 중앙값 대비: ≤0.80→24 · ≤0.90→20 · ≤0.95→15 · ≤1.00→8 · ≤1.05→3 · 그 외 0<br>최저가 대비: 신저가(≤min)→16 · ≤1.02min→12 · ≤1.05min→8 · ≤1.10min→4 · 그 외 0 |
| **B. 가격 추세·안정성** `trend_stability` | 0~15 | 최근 7일 평균 ÷ 직전 기간 평균: ≤0.90→10 · ≤0.97→7 · ≤1.03→4 · ≤1.10→2 · 그 외 0 (직전 3포인트 미만이면 중립 4)<br>변동계수 CV: ≤0.05→5 · ≤0.10→4 · ≤0.20→2 · ≤0.35→1 · 그 외 0 |
| **C. 공식 판매처·신뢰도** `trust` | 0~15 | 소스 신뢰: 공식 거래형 API(쿠팡·네이버·eBay·AliExpress) 8 · 참가격 6 · RSS 5 · 미상 0<br>판매처: 공식 스토어 5 · 평점≥4.5 4 · ≥4.0 3 · <4.0 1 · 정보 없음 3<br>리뷰 근거: ≥100건 2 · ≥10건 1 · 정보 없음 1 · 10건 미만 0 |
| **D. 수요·카테고리 가중치** `demand_category` | 0~15 | 카테고리 가중(10점 만점): **C1 10.0 · C3 9.3 · C2 8.8 · C4 7.5 · OTHER 4.8**<br>수요 신호: 어댑터 `demand_signal`(0~1)×5, 없으면 리뷰 수 대체(정보 없음 → 중립 2) |
| **E. 표시가 정합성·조건** `honesty` | 0~15 | 정가 표시가 있으면 할인 과장 폭(표시 할인율 − 실제 중앙값 대비 할인율, %p): <10→15 · <20→11 · <30→7 · ≥30→2 (실제 할인 없으면 0). ≥20%p 면 `LIST_PRICE_INFLATED`<br>정가 정보 없으면 중립 10(실제 할인 없으면 5)<br>조건부 할인 감점: 카드 6 · 멤버십 5 · 등급 4 · 첫 구매 3 · 앱 전용 2 · 중첩 3 · 결제 단계 숨김 4 |

**게이트 규칙**

- `total = round(A+B+C+D+E)` (0~100), **`total >= 75`(노출 게이트, `min_score`) 만 `data/deals.json` 에 출력** — 2026-12-27 80→75 완화, 소스·딜이 쌓이면 80으로 되올림
- 배지: `verified`(≥80, 검증된 특가) / `conditional`(55~79, 조건 확인 필요) / `unconfirmed`(<55, 표시 할인 미확인) — 배지 경계는 게이트 완화와 무관하게 80 유지(게이트 75인 동안 75~79점 딜은 `conditional` 배지로 게재)
- **이력 부족 상한**: 이력이 14일 미만이거나 7포인트 미만이면 플래그 `HISTORY_SHORT` 를 붙이고 **total 을 69 이하로 상한** → 새 상품은 이력이 쌓이기 전까지 노출 게이트(75점)를 통과할 수 없음(첫날 1포인트만으로 '신저가'가 되는 착시 차단)
- 플래그(법적 안전 문구): `HISTORY_SHORT` · `LIST_PRICE_INFLATED` · `CONDITIONS_ATTACHED` · `CONDITIONS_HIDDEN` · `AT_OR_ABOVE_MEDIAN`
- 어댑터가 주는 수요 신호: 쿠팡 검색 순위(1위 1.0 … 10위 0.1), AliExpress 누적 주문수(`log10(orders+1)/4`)

## 5. 데이터 스키마

### `DealItem` (어댑터 공통 표준)

`source` · `source_item_id` · `title` · `url` · `price_krw` · `shipping_fee_krw` · `list_price_krw` · `currency` · `category`(C1/C3/C2/C4/OTHER) · `seller` · `seller_official` · `seller_rating` · `review_count` · `demand_signal` · `unit_amount` · `unit_label` · `conditions` · `observed_at`
— `id = "{source}:{source_item_id}"`, `delivered_price_krw = price_krw + shipping_fee_krw`

### `data/history.json` (`truedeal.history.v1`)

```json
{
  "schema": "truedeal.history.v1",
  "retention_days": 365,
  "updated_at": "2026-12-25T12:30:00+09:00",
  "items": {
    "coupang:7654321": {
      "title": "비타민D3 90정", "source": "coupang", "category": "C1",
      "first_seen": "2026-09-27", "last_seen": "2026-12-25",
      "points": [{"date": "2026-09-27", "price": 25000, "shipping": 0}]
    }
  }
}
```

### `data/deals.json` (`truedeal.deals.v1`)

```json
{
  "schema": "truedeal.deals.v1",
  "generated_at": "2026-12-25T12:30:00+09:00",
  "rubric": {"name": "TrueDeal Radar Score", "version": "1.0", "max_score": 100, "pass_threshold": 75, "weights": {"...": "..."}},
  "history_window_days": 365,
  "min_score": 75,
  "summary": {"collected": 8, "unique_items": 8, "scored": 8, "passed": 5, "history_items": 8, "history_points": 542},
  "adapters": {"kca": {"status": "ok", "reason": "", "items": 1}, "naver": {"status": "skipped", "reason": "missing env: NAVER_CLIENT_ID", "items": 0}},
  "deals": [
    {
      "id": "coupang:7654321", "source": "coupang", "title": "비타민D3 90정", "url": "https://www.coupang.com/...",
      "category": "C1", "category_name_ko": "영양제·건강기능식품",
      "price_krw": 12900, "shipping_fee_krw": 0, "delivered_price_krw": 12900,
      "score": {"total": 88, "badge": "verified", "badge_label_ko": "검증된 특가",
                 "factors": {"price_drop": 40, "trend_stability": 11, "trust": 12, "demand_category": 15, "honesty": 10},
                 "details": {"median": 25000, "min": 12900, "history_days": 365, "ratio_to_median": 0.516},
                 "flags": [], "flag_text": []}
    }
  ],
  "disclaimer": "본 정보는 각 판매처 공개 정보를 수집 시점에 정리한 참고 자료이며…"
}
```

- `history.json` 이 손상돼 있으면 파이프라인은 **파일을 덮어쓰지 않고** 종료 코드 2 로 중단합니다.
- 저장은 `.tmp` 파일 → `os.replace` 원자적 쓰기입니다.

## 6. 로컬 실행 · 테스트

```bash
cd truedeal-pipeline
python -m pip install -r requirements.txt

# 단위 테스트 전체
python -m pytest -q

# 키 없이 안전 폴백 확인 (모든 어댑터 skipped, 빈 deals.json 골격 생성)
python -m truedeal_pipeline --output-dir data --dry-run

# 실제 키를 환경변수로 주입해 1회 실행 (예: ~/.bashrc 또는 direnv, 커밋 금지)
export DATA_GO_KR_API_KEY=...          # 공공데이터포털 일반 인증키
export NAVER_CLIENT_ID=... NAVER_CLIENT_SECRET=...
export COUPANG_ACCESS_KEY=... COUPANG_SECRET_KEY=...
export EBAY_APP_ID=... EBAY_CLIENT_SECRET=...   # 또는 ALIEXPRESS_APP_KEY/SECRET, GLOBAL_RSS_URLS
python -m truedeal_pipeline --output-dir data
```

테스트 구성 (`tests/`):

| 파일 | 검증 내용 |
|---|---|
| `test_adapters_fallback.py` | 키 미설정·공백·네트워크 예외·HTTP 500 에서 crash 없이 `[]` + 상태 기록 |
| `test_adapters_parsing.py` | 4종 어댑터의 모킹 응답 파싱(참가격 XML, 네이버 JSON, 쿠팡 JSON, eBay OAuth+검색, AliExpress 서명+파싱, RSS/Atom) |
| `test_coupang_hmac.py` | CEA HMAC-SHA256 서명 메시지 구성·형식·민감도 |
| `test_history.py` | 30~365일 롤링 누적·경계·같은 날 교체·보관일 보정·손상 파일 오류·왕복 저장 |
| `test_rubric.py` | 100점 채점 각 항목·이력 부족 상한 69·75점 게이트(75 통과 / 74 탈락)·80점 배지 경계(77점은 conditional)·결정성 |
| `test_pipeline_e2e.py` | 4종 어댑터 모킹 e2e: 수집→이력→채점→75점+ 게이트→파일 저장, 멱등성, dry-run, 키 없음, 손상 이력, CLI |
| `test_workflow_and_hygiene.py` | 워크플로 스케줄(1~4회)·dispatch·Secrets 주입·커밋 단계, 하드코딩 키 0, README 5줄 체크리스트 |

## 7. 키 발급 · GitHub Secrets 등록 체크리스트 (5줄)

1. **공공데이터포털**(data.go.kr) 회원가입 → 「한국소비자원_생필품 가격 정보」 활용신청(자동승인) → 일반 인증키를 저장소 Secret `DATA_GO_KR_API_KEY` 로 등록(상품 ID 고정 시 Variable `KCA_GOOD_IDS` 도 등록).
2. **네이버 개발자센터**(developers.naver.com) → 애플리케이션 등록 → 사용 API에 「검색」 추가 → Client ID/Secret 을 Secret `NAVER_CLIENT_ID`·`NAVER_CLIENT_SECRET` 로 등록.
3. **쿠팡 파트너스**(partners.coupang.com) → 추가 기능 > 파트너스 API 에서 Access/Secret Key 발급(판매 실적 조건 있음) → Secret `COUPANG_ACCESS_KEY`·`COUPANG_SECRET_KEY` 로 등록(검색 API는 시간당 10회 제한).
4. **해외 소스 중 최소 하나**: eBay Developer Program Application Keys(App ID + Cert ID) → Secret `EBAY_APP_ID`·`EBAY_CLIENT_SECRET`(Cert ID) / 또는 AliExpress Open Platform Affiliate App → Secret `ALIEXPRESS_APP_KEY`·`ALIEXPRESS_APP_SECRET`(+선택 `ALIEXPRESS_TRACKING_ID`) / 또는 키가 필요 없는 공식 RSS URL들을 저장소 Variable `GLOBAL_RSS_URLS`(쉼표 구분)에 등록.
5. 저장소 **Settings > Secrets and variables > Actions** 에서 위 Secrets 를 모두 등록하고 Variables 에 `TRUEDEAL_KEYWORDS`·`HISTORY_RETENTION_DAYS`(30~365, 기본 365)·`TRUEDEAL_USD_KRW`·`GLOBAL_RSS_URLS`·`KCA_GOOD_IDS` 를 등록한 뒤, **Actions > Update TrueDeal deals > Run workflow**(dry_run 체크)로 1회 수동 실행해 로그와 커밋을 확인.

## 8. 운영 메모

- **스케줄**: `10 0 * * *` / `10 6 * * *` / `10 12 * * *` (UTC) = KST 09:10 · 15:10 · 21:10, 하루 3회. `workflow_dispatch` 의 `dry_run=true` 면 파일을 쓰지 않고 요약만 출력.
- **KCA 조사일·백필**: 참가격 가격은 2주 간격 금요일 조사일(`goodInspectDay`) 단위로 공개됩니다. 이력 포인트는 각 조사일 날짜(`observed_at`)로 기록됩니다. `KCA_BACKFILL_SURVEYS` 기본(`auto`)이면 365일 보관 창 안의 과거 조사일 중 최신 조사일 상품 집합이 이력에 아직 충분히(기본 50% 이상, `KCA_BACKFILL_COVERAGE_MIN`) 없는 날짜만 자동으로 받아 백필합니다. `0`이면 최신 조사일만, 숫자 N이면 그 날짜가 이미 있어도 N회 강제 조회합니다. `KCA_INSPECT_DAY`(YYYYMMDD)로 조사일을 지정할 수도 있습니다. (`truedeal-workflow/update-deals.yml` 에 `kca_inspect_day`·`kca_backfill_surveys` 수동 실행 입력을 추가해 두었고, 이 워크플로 파일은 저장소 소유자 계정으로 1회 옮겨야 반영됩니다.)
- **호출 한도**: 쿠팡 파트너스 검색은 시간당 10회 → `COUPANG_MAX_KEYWORDS`(기본 3) × 3회/일 = 9회 이내로 제한. 네이버 개발계정 일일 25,000회, 공공데이터포털 개발계정 일일 1,000~2,000회, eBay Browse 5,000회/일 — 기본 설정으로는 모두 여유.
- **상품 이력 키**: `source:item_id`. 같은 상품이라도 소스가 다르면 별도 이력으로 쌓입니다(소스별 가격 구조 차이를 섞지 않기 위함).
- **환율**: 실시간 환율 조회 없이 `TRUEDEAL_USD_KRW` 고정 가정값으로 환산하며, 이 값이 바뀌면 해외 상품의 이력에도 그 날부터 새 환산가가 기록됩니다.
- **법·약관**: 공식 API/RSS 의 이용약관·호출 한도만 사용하며, 어떤 사이트도 크롤링하지 않습니다. 쿠팡 파트너스 링크를 게시할 경우 대가성 고지 문구를 함께 노출하고, `deals.json` 의 `disclaimer` 문구를 그대로 사용하세요. 표시 할인에 대한 단정 표현("가짜", "사기") 대신 루브릭 v1 과 같은 중립 표현만 사용합니다.
- **다음 연결**: `data/deals.json` 의 `deals[]` 를 `deliverables/truedeal-spec/board-mvp/truedeal-board.html` 의 `DEALS_DATA` 로 매핑하려면 각 딜의 `score.details`·`factors` 를 `rubric_result`·`display` 로 옮기면 됩니다(보드 스키마는 `truedeal_seed_deals_15.json` 참고).
