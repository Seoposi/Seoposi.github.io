/*!
 * truedeal-radar-loader.js — v1.0.0
 * TrueDeal Radar 정적 페이지(seoposi.github.io 통합 리팩터링본)용 데이터 로더 + 렌더러.
 *
 * - 외부 라이브러리 0 · 외부 요청은 같은 사이트의 데이터 JSON(deals.json / history.json) 뿐.
 *   (deals.json·history.json 안에는 공개 상품 정보만 있으며 API 키·개인정보는 없습니다.)
 * - 읽는 스키마: truedeal.deals.v1 / truedeal.history.v1 (deliverables/truedeal-pipeline 출력 그대로)
 * - 빈 데이터([]), 404, 네트워크 오류, 잘못된 JSON, history.json 누락, 필드 누락, XSS 문자열에도
 *   화면이 깨지지 않는 fallback 내장 (마지막 성공 응답을 localStorage 에 보관해 오류 시 대신 표시).
 *
 * 사용법 (가장 짧게):
 *   <section id="truedeal-radar" data-deals-url="data/deals.json" data-history-url="data/history.json"></section>
 *   <script src="./truedeal-radar-loader.js" defer></script>
 *
 * 설정(선택) — 우선순위: 마운트 요소 data-* > window.TRUEDEAL_RADAR_CONFIG > 로더 <script data-*> > 기본값
 *   window.TRUEDEAL_RADAR_CONFIG = {
 *     mount: '#truedeal-radar',     // 마운트 선택자 (없으면 자동 생성)
 *     dealsUrl: '/data/deals.json', // 절대경로(권장: /data/...) 또는 페이지 기준 상대경로
 *     historyUrl: '/data/history.json',
 *     lang: 'ko',                   // 'ko' | 'en' (기본: <html lang> 자동)
 *     maxDeals: 0,                  // 0 = 전체
 *     timeoutMs: 8000,
 *     useHistory: true,
 *     staleAfterHours: 26,          // 이 시간보다 오래되면 지연 경고 배너
 *     cacheTtlHours: 12,            // 오류 시 대신 보여 줄 마지막 성공 응답 보관 시간
 *     autoMount: true,              // 마운트가 없으면 본문 끝에 자동 생성
 *     auto: true                    // false 면 자동 실행하지 않음(window.TrueDealRadar.load() 호출)
 *   };
 *
 * 공개 API: window.TrueDealRadar = { version, load(opts?), refresh(), getState(), _internals }
 */
(function (global) {
  'use strict';

  var VERSION = '1.0.0';
  var SCRIPT_EL = document.currentScript || (function () {
    var list = document.querySelectorAll('script[src]');
    for (var i = list.length - 1; i >= 0; i--) {
      if (/truedeal-radar-loader/i.test(list[i].getAttribute('src') || '')) return list[i];
    }
    return null;
  })();

  var DEFAULT_CONFIG = {
    mount: '#truedeal-radar',
    dealsUrl: 'data/deals.json',
    historyUrl: 'data/history.json',
    lang: '',
    maxDeals: 0,
    timeoutMs: 8000,
    useHistory: true,
    staleAfterHours: 26,
    cacheTtlHours: 12,
    autoMount: true,
    auto: true
  };

  var FACTOR_KEYS = ['price_drop', 'trend_stability', 'trust', 'demand_category', 'honesty'];
  var FACTOR_MAX_FALLBACK = { price_drop: 40, trend_stability: 15, trust: 15, demand_category: 15, honesty: 15 };
  var BADGE_KO = { verified: '우수 등급', conditional: '조건 확인 필요', unconfirmed: '표시 할인 미확인' };
  var BADGE_EN = { verified: 'Top grade', conditional: 'Check Conditions', unconfirmed: 'Discount Not Confirmed' };
  var BADGE_EMOJI = { verified: '🟢', conditional: '🟡', unconfirmed: '🔴' };
  var SOURCE_LABEL = {
    kca: '한국소비자원 참가격', coupang: '쿠팡 파트너스'
  };
  var ADAPTER_LABEL = {
    kca: '한국소비자원 참가격', naver: '쇼핑 소스', coupang: '쿠팡 파트너스', global: '해외 소스'
  };
  var CONDITION_LABEL = {
    ko: { card: '카드', membership: '멤버십', tier: '등급', first_purchase: '첫 구매', app_only: '앱 전용', stacked_extra: '중첩', hidden_at_checkout: '결제 단계 숨김' },
    en: { card: 'Card', membership: 'Membership', tier: 'Tier', first_purchase: 'First purchase', app_only: 'App only', stacked_extra: 'Stacked', hidden_at_checkout: 'Hidden at checkout' }
  };
  var FLAG_KO_FALLBACK = {
    HISTORY_SHORT: '가격 이력 14일 미만 — 추세 판단 보류(점수 상한 69)',
    LIST_PRICE_INFLATED: '표시 정가가 최근 이력 중앙값 대비 높게 책정됨',
    CONDITIONS_ATTACHED: '쿠폰·멤버십·카드 등 조건부 할인 포함',
    CONDITIONS_HIDDEN: '할인 조건이 결제 단계에서 표시됨',
    AT_OR_ABOVE_MEDIAN: '배송비 포함 실구매가가 최근 이력 중앙값 이상'
  };
  var FLAG_EN = {
    HISTORY_SHORT: 'Price history under 14 days — trend withheld (score capped at 69)',
    LIST_PRICE_INFLATED: 'Listed price is set above the Chamgagyeok price history median',
    CONDITIONS_ATTACHED: 'Conditional discount included (coupon, membership, card, etc.)',
    CONDITIONS_HIDDEN: 'Discount conditions shown only at checkout',
    AT_OR_ABOVE_MEDIAN: 'Delivered total is at or above the recent median'
  };

  var STR = {
    ko: {
      title: 'TrueDeal Radar', titleSub: '찐특가 레이더',
      lead: '한국소비자원 참가격 공공데이터 딜의 배송비 포함 실구매가를 참가격 이력(최대 365일 보관)의 중앙값·최저가와 비교해 채점한 목록입니다. 현재 게재 기준 {min}점 이상인 딜만 표시합니다.',
      updated: '마지막 갱신', updatedUnknown: '갱신 시각 없음',
      refresh: '새로고침', refreshing: '불러오는 중…',
      loading: '특가 데이터를 불러오는 중…',
      statDeals: '게재 특가', statVerified: '우수 등급', statSources: '연결된 소스', statHistory: '참가격 이력',
      statHistoryValue: '{items}종 · {points}포인트',
      statSourcesValue: '{ok}/{total}',
      badge: BADGE_KO, badgeFallback: '배지 정보 없음',
      delivered: '배송비 포함 실구매가', freeShip: '배송비 무료', shipIncl: '배송비 포함',
      productPrice: '상품가', shipping: '배송비', listPrice: '정가', advertisedOff: '표시 할인 {v}%',
      medianVs: '이력 중앙값 대비 {v}', medianAbove: '이력 중앙값 대비 +{v}%',
      newLow: '신저가', median: '이력 중앙값', lowest: '이력 최저가', history: '이력 {d}일 · {p}포인트',
      d1: '전일 대비', d7: '7일 대비', d30: '30일 대비', flat: '변동 없음',
      rubricTitle: '채점 기준 · {name} v{ver}', rubricSum: '합계 {total}/100',
      factor: { price_drop: 'A 최저가 대비 할인', trend_stability: 'B 추세·안정성', trust: 'C 판매처·신뢰도', demand_category: 'D 수요·카테고리', honesty: 'E 표시가·조건' },
      cta: '판매처에서 보기', ctaPending: '판매처 링크 준비 중',
      official: '공식 스토어', rating: '평점 {v}', reviews: '리뷰 {v}건', unitPrice: '단위가 {v}/{u}',
      collectedAt: '수집 {t}', observedUnknown: '수집 시각 없음',
      conditionChip: '조건부: {v}',
      emptyNoDealsTitle: '아직 게재된 특가가 없습니다',
      emptyNoDealsBody: 'TrueDeal Radar는 참가격 공공데이터 딜의 배송비 포함 실구매가를 참가격 이력(최대 365일 보관)의 중앙값·최저가와 비교해 100점으로 채점하고, 현재 게재 기준 {min}점 이상인 딜만 여기에 표시합니다. 참가격 이력이 14일·7포인트 미만인 상품은 점수 상한이 69점이라 아직 게재되지 않습니다.',
      emptyNoDealsSkipped: '수집 소스가 아직 연결되지 않았습니다. 운영자가 저장소 Secrets에 API 키를 등록하고 Actions에서 Update TrueDeal deals 워크플로를 실행하면 다음 갱신부터 자동으로 채워집니다.',
      emptyNoDealsOk: '수집은 정상 동작했지만 조건을 충족한 특가가 아직 없습니다. 하루 3회(09:10 · 15:10 · 21:10 KST) 자동 갱신됩니다.',
      emptyErrorTitle: '특가 데이터를 불러오지 못했습니다',
      emptyErrorBody: '화면의 다른 내용은 그대로 사용할 수 있습니다. 잠시 후 새로고침을 눌러 다시 시도해 주세요.',
      emptyErrorHint: '운영자 메모: GitHub Pages에 data/deals.json 이 배포되어 있는지, 워크플로가 data/ 파일을 커밋했는지 확인하세요.',
      adapterTitle: '수집 소스 상태',
      adapterStatus: { ok: '연결됨 · {n}개', skipped: '미연결 · 키 미설정', error: '오류', pending: '대기', unknown: '상태 미상' },
      bannerCached: '최신 데이터를 불러오지 못해 이 브라우저에 저장해 둔 최근 데이터를 표시합니다 (저장 시각 {t}).',
      bannerStale: '마지막 갱신이 {h}시간 전입니다. 자동 갱신(하루 3회 09:10 · 15:10 · 21:10 KST)이 지연되고 있을 수 있습니다.',
      bannerSkipped: '일부 수집 소스가 아직 연결되지 않았습니다: {v}. 나머지 소스 기준으로 표시합니다.',
      bannerHistory: '참가격 이력 파일을 불러오지 못해 가격 변동 배지와 추세선은 표시하지 않습니다.',
      bannerSchema: '예상과 다른 데이터 형식입니다. 표시할 수 있는 항목만 표시합니다.',
      bannerError: '특가 데이터를 불러오지 못했습니다 ({code}).',
      footNote: '자동 갱신: 하루 3회 09:10 · 15:10 · 21:10 KST (GitHub Actions) · 외부 서버 없음 · 이 위젯은 공개 데이터 JSON만 읽습니다.',
      footAffiliate: '판매처 링크에는 제휴 링크가 포함되어 있으며, 링크를 통한 구매 시 일정액의 수수료를 제공받습니다. 상품 가격에는 영향을 주지 않습니다.',
      footRubric: '점수·배지는 참가격 공공데이터 이력과 정해진 산식으로 계산한 결과입니다.',
      footWindow: '이력 기준 최근 {d}일 중앙값·최저가',
      noscript: 'JavaScript를 켜면 TrueDeal Radar 특가 목록이 표시됩니다.',
      errorPrefix: '오류', timeout: '응답 시간 초과'
    },
    en: {
      title: 'TrueDeal Radar', titleSub: '',
      lead: 'Deals from Korea Consumer Agency Chamgagyeok public data, scored on the delivered total including shipping against the median and low of its Chamgagyeok price history (kept for up to 365 days). Only deals at or above the current listing gate ({min} points) are shown.',
      updated: 'Last updated', updatedUnknown: 'No update time',
      refresh: 'Refresh', refreshing: 'Loading…',
      loading: 'Loading deals…',
      statDeals: 'Deals shown', statVerified: 'Top grade', statSources: 'Sources online', statHistory: 'Price history',
      statHistoryValue: '{items} items · {points} points',
      statSourcesValue: '{ok}/{total}',
      badge: BADGE_EN, badgeFallback: 'No badge',
      delivered: 'Delivered total (incl. shipping)', freeShip: 'Free shipping', shipIncl: 'incl. shipping',
      productPrice: 'Price', shipping: 'Shipping', listPrice: 'List price', advertisedOff: '{v}% off listed',
      medianVs: '{v}% vs price history median', medianAbove: '+{v}% vs price history median',
      newLow: 'New low', median: 'price history median', lowest: 'price history low', history: '{d} days · {p} points',
      d1: 'vs prev day', d7: 'vs 7 days', d30: 'vs 30 days', flat: 'No change',
      rubricTitle: 'Scoring · {name} v{ver}', rubricSum: 'Total {total}/100',
      factor: { price_drop: 'A Discount vs low', trend_stability: 'B Trend & stability', trust: 'C Source & trust', demand_category: 'D Demand & category', honesty: 'E Listing honesty' },
      cta: 'View at store', ctaPending: 'Link coming soon',
      official: 'Official store', rating: 'Rating {v}', reviews: '{v} reviews', unitPrice: 'Unit {v}/{u}',
      collectedAt: 'Collected {t}', observedUnknown: 'No collection time',
      conditionChip: 'Conditional: {v}',
      emptyNoDealsTitle: 'No deals are listed yet',
      emptyNoDealsBody: 'TrueDeal Radar scores each Korea Consumer Agency Chamgagyeok deal out of 100 against the median and low of its Chamgagyeok price history (kept for up to 365 days), and shows only deals at or above the current listing gate ({min} points). Products with less than 14 days / 7 points of history are capped at 69 and are not shown yet.',
      emptyNoDealsSkipped: 'No collection source is connected yet. Once the operator adds API keys to repository Secrets and runs the Update TrueDeal deals workflow, deals are filled in automatically on the next run.',
      emptyNoDealsOk: 'Collection ran fine, but no deal meets the threshold yet. It refreshes three times a day (09:10 · 15:10 · 21:10 KST).',
      emptyErrorTitle: 'Could not load deal data',
      emptyErrorBody: 'The rest of the page still works. Press Refresh in a moment to try again.',
      emptyErrorHint: 'Operator note: check that data/deals.json is published on GitHub Pages and that the workflow committed the data/ files.',
      adapterTitle: 'Collection source status',
      adapterStatus: { ok: 'Online · {n} items', skipped: 'Not connected · key missing', error: 'Error', pending: 'Pending', unknown: 'Unknown' },
      bannerCached: 'Could not load the latest data. Showing the most recent copy saved in this browser (saved {t}).',
      bannerStale: 'Last update was {h} hours ago. Automatic refresh (3× a day, 09:10 · 15:10 · 21:10 KST) may be delayed.',
      bannerSkipped: 'Some sources are not connected yet: {v}. Showing deals from the remaining sources.',
      bannerHistory: 'The Korea Consumer Agency Chamgagyeok price history file could not be loaded; price-change badges and trend lines are hidden.',
      bannerSchema: 'Unexpected data format. Showing only the fields that can be displayed.',
      bannerError: 'Could not load deal data ({code}).',
      footNote: 'Auto refresh: 3× a day at 09:10 · 15:10 · 21:10 KST (GitHub Actions) · no server · this widget reads public data JSON only.',
      footAffiliate: 'Store links may include affiliate links; we may receive a commission on purchases, at no extra cost to you.',
      footRubric: 'Scores and badges are calculated from Korea Consumer Agency Chamgagyeok public price data with a fixed formula.',
      footWindow: 'Median / low over the last {d} days',
      noscript: 'Turn on JavaScript to see the TrueDeal Radar deals.',
      errorPrefix: 'Error', timeout: 'Request timed out'
    }
  };

  /* 스타일은 truedeal-radar-widget-patch.html 의 <style id="tdr-style"> 과 같은 내용입니다.
     패치의 <style> 이 없으면(로더만 붙인 경우) 자동으로 주입합니다. */
  var EMBEDDED_CSS = [
    '#truedeal-radar{--tdr-bg:#f7f9fc;--tdr-card:#ffffff;--tdr-text:#131a24;--tdr-muted:#586576;--tdr-line:#d5dde6;--tdr-accent:#1f6feb;--tdr-accent-ink:#0b4bc0;--tdr-good:#0a6b38;--tdr-good-bg:#e2f5e9;--tdr-good-line:#8fd0a9;--tdr-warn:#7d5200;--tdr-warn-bg:#fff3d1;--tdr-warn-line:#e6c46a;--tdr-bad:#9e1b1b;--tdr-bad-bg:#fde7e7;--tdr-bad-line:#ee9f9f;--tdr-radius:12px;display:block;margin:20px 0;padding:16px;background:var(--tdr-bg);border:1px solid var(--tdr-line);border-radius:16px;color:var(--tdr-text);font-family:system-ui,-apple-system,"Segoe UI","Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",Arial,sans-serif;font-size:14.5px;line-height:1.55;overflow-wrap:anywhere;text-align:left}',
    '#truedeal-radar *,#truedeal-radar *::before,#truedeal-radar *::after{box-sizing:border-box}',
    '#truedeal-radar [hidden]{display:none !important}',
    '#truedeal-radar a{color:var(--tdr-accent-ink)}',
    '#truedeal-radar button{font:inherit;color:inherit}',
    '#truedeal-radar .tdr-head{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:flex-end;justify-content:space-between}',
    '#truedeal-radar .tdr-title{margin:0;font-size:21px;line-height:1.25;font-weight:800;letter-spacing:-.02em}',
    '#truedeal-radar .tdr-title small{font-size:13px;font-weight:700;color:var(--tdr-muted);margin-left:6px}',
    '#truedeal-radar .tdr-lead{margin:6px 0 0;color:var(--tdr-muted);font-size:13px;max-width:760px}',
    '#truedeal-radar .tdr-side{display:flex;flex-direction:column;align-items:flex-end;gap:6px;margin-left:auto}',
    '#truedeal-radar .tdr-updated{font-size:12.5px;color:var(--tdr-muted);font-weight:700}',
    '#truedeal-radar .tdr-updated strong{color:var(--tdr-text);font-variant-numeric:tabular-nums}',
    '#truedeal-radar .tdr-btn{min-height:36px;padding:6px 12px;border-radius:9px;border:1px solid var(--tdr-line);background:var(--tdr-card);font-weight:700;font-size:13px;cursor:pointer}',
    '#truedeal-radar .tdr-btn:hover{background:#eef2f6}',
    '#truedeal-radar .tdr-btn[disabled]{opacity:.55;cursor:progress}',
    '#truedeal-radar :focus-visible{outline:3px solid var(--tdr-accent);outline-offset:2px}',
    '#truedeal-radar .tdr-banners{display:flex;flex-direction:column;gap:8px;margin-top:12px}',
    '#truedeal-radar .tdr-banner{margin:0;padding:9px 12px;border-radius:10px;border:1px solid var(--tdr-line);background:#eef2f6;font-size:13px}',
    '#truedeal-radar .tdr-banner.tdr-info{background:#edf3ff;border-color:#b7cffb}',
    '#truedeal-radar .tdr-banner.tdr-warn{background:var(--tdr-warn-bg);border-color:var(--tdr-warn-line);color:var(--tdr-warn)}',
    '#truedeal-radar .tdr-banner.tdr-error{background:var(--tdr-bad-bg);border-color:var(--tdr-bad-line);color:var(--tdr-bad)}',
    '#truedeal-radar .tdr-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:8px;margin-top:12px}',
    '#truedeal-radar .tdr-stat{background:var(--tdr-card);border:1px solid var(--tdr-line);border-radius:10px;padding:8px 10px;min-width:0}',
    '#truedeal-radar .tdr-stat b{display:block;font-size:19px;line-height:1.25;font-variant-numeric:tabular-nums}',
    '#truedeal-radar .tdr-stat b.is-text{font-size:12.5px;padding:3px 0}',
    '#truedeal-radar .tdr-stat span{display:block;font-size:11.5px;color:var(--tdr-muted);margin-top:2px}',
    '#truedeal-radar .tdr-ads{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0;padding:0;list-style:none}',
    '#truedeal-radar .tdr-ad{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;border:1px solid var(--tdr-line);border-radius:999px;padding:2px 9px;background:var(--tdr-card);color:var(--tdr-muted);font-weight:700}',
    '#truedeal-radar .tdr-ad[data-status="ok"]{background:var(--tdr-good-bg);border-color:var(--tdr-good-line);color:var(--tdr-good)}',
    '#truedeal-radar .tdr-ad[data-status="skipped"]{background:var(--tdr-warn-bg);border-color:var(--tdr-warn-line);color:var(--tdr-warn)}',
    '#truedeal-radar .tdr-ad[data-status="error"]{background:var(--tdr-bad-bg);border-color:var(--tdr-bad-line);color:var(--tdr-bad)}',
    '#truedeal-radar .tdr-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:14px;margin-top:14px;align-items:start}',
    '#truedeal-radar .tdr-card{background:var(--tdr-card);border:1px solid var(--tdr-line);border-top:4px solid #9aa8b8;border-radius:var(--tdr-radius);padding:14px;display:flex;flex-direction:column;gap:9px;min-width:0;box-shadow:0 1px 2px rgba(15,27,45,.06)}',
    '#truedeal-radar .tdr-card[data-badge="verified"]{border-top-color:#2f9e5b}',
    '#truedeal-radar .tdr-card[data-badge="conditional"]{border-top-color:#d9a520}',
    '#truedeal-radar .tdr-card[data-badge="unconfirmed"]{border-top-color:#c84747}',
    '#truedeal-radar .tdr-card-top{display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:space-between}',
    '#truedeal-radar .tdr-badge{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:999px;font-weight:800;font-size:12.5px;border:1px solid;line-height:1.35}',
    '#truedeal-radar .tdr-badge[data-badge="verified"]{background:var(--tdr-good-bg);color:var(--tdr-good);border-color:var(--tdr-good-line)}',
    '#truedeal-radar .tdr-badge[data-badge="conditional"]{background:var(--tdr-warn-bg);color:var(--tdr-warn);border-color:var(--tdr-warn-line)}',
    '#truedeal-radar .tdr-badge[data-badge="unconfirmed"]{background:var(--tdr-bad-bg);color:var(--tdr-bad);border-color:var(--tdr-bad-line)}',
    '#truedeal-radar .tdr-score{font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}',
    '#truedeal-radar .tdr-score b{font-size:22px;line-height:1}',
    '#truedeal-radar .tdr-score small{font-size:11.5px;color:var(--tdr-muted);font-weight:700}',
    '#truedeal-radar .tdr-chips{display:flex;flex-wrap:wrap;gap:4px}',
    '#truedeal-radar .tdr-chip{font-size:11.5px;border:1px solid var(--tdr-line);border-radius:999px;padding:1px 8px;background:#eef2f6;color:var(--tdr-muted);line-height:1.45}',
    '#truedeal-radar .tdr-chip.tdr-cat{background:#edf3ff;border-color:#c3d6ff;color:#1a4ca5;font-weight:700}',
    '#truedeal-radar .tdr-chip.tdr-good{background:var(--tdr-good-bg);border-color:var(--tdr-good-line);color:var(--tdr-good);font-weight:700}',
    '#truedeal-radar .tdr-chip.tdr-warn{background:var(--tdr-warn-bg);border-color:var(--tdr-warn-line);color:var(--tdr-warn);font-weight:700}',
    '#truedeal-radar .tdr-chip.tdr-bad{background:var(--tdr-bad-bg);border-color:var(--tdr-bad-line);color:var(--tdr-bad);font-weight:700}',
    '#truedeal-radar .tdr-name{margin:0;font-size:15.5px;line-height:1.4;font-weight:800}',
    '#truedeal-radar .tdr-name a{color:var(--tdr-text);text-decoration:none}',
    '#truedeal-radar .tdr-name a:hover{text-decoration:underline;color:var(--tdr-accent-ink)}',
    '#truedeal-radar .tdr-price{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px;margin:0}',
    '#truedeal-radar .tdr-price b{font-size:22px;font-weight:800;font-variant-numeric:tabular-nums}',
    '#truedeal-radar .tdr-was{color:var(--tdr-muted);text-decoration:line-through;font-size:13px;font-variant-numeric:tabular-nums}',
    '#truedeal-radar .tdr-off{color:var(--tdr-good);font-weight:800;font-size:13px}',
    '#truedeal-radar .tdr-sub{font-size:12px;color:var(--tdr-muted);margin:0}',
    '#truedeal-radar .tdr-trend{display:flex;flex-wrap:wrap;gap:6px;align-items:center}',
    '#truedeal-radar .tdr-spark{width:96px;height:26px;flex:0 0 auto;display:block}',
    '#truedeal-radar .tdr-spark.tdr-down{color:#2f9e5b}',
    '#truedeal-radar .tdr-spark.tdr-up{color:#c84747}',
    '#truedeal-radar .tdr-spark.tdr-flat{color:#9aa8b8}',
    '#truedeal-radar .tdr-rubric{border:1px solid var(--tdr-line);border-radius:10px;padding:8px 10px;background:#fbfcfe;display:flex;flex-direction:column;gap:5px}',
    '#truedeal-radar .tdr-rubric-title{display:flex;justify-content:space-between;gap:8px;font-size:11.5px;font-weight:800;color:var(--tdr-muted)}',
    '#truedeal-radar .tdr-factor{display:grid;grid-template-columns:minmax(92px,42%) 1fr auto;gap:6px;align-items:center;font-size:11.5px}',
    '#truedeal-radar .tdr-bar{height:6px;border-radius:999px;background:#e6ecf3;overflow:hidden}',
    '#truedeal-radar .tdr-bar i{display:block;height:100%;background:var(--tdr-accent);border-radius:999px}',
    '#truedeal-radar .tdr-factor b{font-variant-numeric:tabular-nums;font-weight:700;color:var(--tdr-muted);white-space:nowrap}',
    '#truedeal-radar .tdr-flags{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:4px}',
    '#truedeal-radar .tdr-flags li{font-size:11.5px;color:var(--tdr-warn);background:var(--tdr-warn-bg);border:1px solid var(--tdr-warn-line);border-radius:8px;padding:3px 8px}',
    '#truedeal-radar .tdr-cta{display:flex;align-items:center;justify-content:center;min-height:44px;padding:8px 12px;border-radius:10px;background:var(--tdr-accent);color:#fff !important;font-weight:800;text-decoration:none;border:1px solid var(--tdr-accent);text-align:center;line-height:1.3}',
    '#truedeal-radar .tdr-cta:hover{background:var(--tdr-accent-ink)}',
    '#truedeal-radar .tdr-cta[aria-disabled="true"]{background:#eef2f6;color:var(--tdr-muted) !important;border-color:var(--tdr-line);pointer-events:none}',
    '#truedeal-radar .tdr-empty{border:1px dashed var(--tdr-line);border-radius:var(--tdr-radius);background:var(--tdr-card);padding:18px;margin-top:14px}',
    '#truedeal-radar .tdr-empty h3{margin:0 0 6px;font-size:16px;line-height:1.35}',
    '#truedeal-radar .tdr-empty p{margin:0 0 6px;font-size:13.5px}',
    '#truedeal-radar .tdr-empty ul{margin:8px 0 0;padding-left:18px;font-size:12.5px;color:var(--tdr-muted)}',
    '#truedeal-radar .tdr-empty ul b{color:var(--tdr-text)}',
    '#truedeal-radar .tdr-empty-code{font-size:12px;color:var(--tdr-muted);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}',
    '#truedeal-radar .tdr-loading{padding:18px;border:1px dashed var(--tdr-line);border-radius:var(--tdr-radius);background:var(--tdr-card);color:var(--tdr-muted);font-size:13.5px;margin-top:14px}',
    '#truedeal-radar .tdr-foot{margin-top:14px;padding-top:10px;border-top:1px solid var(--tdr-line);font-size:11.5px;color:var(--tdr-muted);display:flex;flex-direction:column;gap:4px}',
    '#truedeal-radar .tdr-foot p{margin:0}',
    '#truedeal-radar .tdr-noscript{padding:10px 12px;border:1px solid var(--tdr-warn-line);background:var(--tdr-warn-bg);color:var(--tdr-warn);border-radius:10px;font-size:13px}',
    '@media (max-width:520px){#truedeal-radar{padding:12px;border-radius:12px}#truedeal-radar .tdr-title{font-size:18px}#truedeal-radar .tdr-side{align-items:flex-start;margin-left:0}#truedeal-radar .tdr-price b{font-size:20px}}'
  ].join('\n');

  /* ------------------------------------------------------------------ *
   * 작은 유틸
   * ------------------------------------------------------------------ */
  function isObj(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }

  function numOrNull(v) {
    if (typeof v === 'number') return isFinite(v) ? v : null;
    if (typeof v === 'string' && v.trim() !== '') {
      var n = Number(v);
      return isFinite(n) ? n : null;
    }
    return null;
  }

  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function safeUrl(u) {
    if (typeof u !== 'string') return '';
    var s = u.trim();
    if (!/^https?:\/\/[^\s]+$/i.test(s)) return '';
    return s;
  }

  function comma(n) {
    var parts = String(n).split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return parts.join('.');
  }

  function fmtKrw(v) {
    var n = numOrNull(v);
    if (n === null) return '–';
    var rounded = Math.abs(n) >= 100 ? Math.round(n) : Math.round(n * 10) / 10;
    return comma(rounded) + '원'; // "원" is the KRW marker — kept in both languages
  }

  function fmtNum(v, digits) {
    var n = numOrNull(v);
    if (n === null) return '–';
    var d = digits === undefined ? 0 : digits;
    return comma(d ? (Math.round(n * Math.pow(10, d)) / Math.pow(10, d)).toFixed(d) : Math.round(n));
  }

  function fmtPct(v, digits) {
    var n = numOrNull(v);
    if (n === null) return '–';
    var d = digits === undefined ? 1 : digits;
    return (Math.round(n * Math.pow(10, d)) / Math.pow(10, d)).toFixed(d);
  }

  function parseIso(s) {
    if (typeof s !== 'string' || !s.trim()) return null;
    var t = Date.parse(s);
    return isNaN(t) ? null : t;
  }

  /** ms(UTC epoch) → "YYYY-MM-DD HH:mm" (Asia/Seoul 고정, 브라우저 시간대와 무관) */
  function fmtKst(ms, withYear) {
    if (ms === null || ms === undefined || isNaN(ms)) return '';
    var d = new Date(Number(ms) + 9 * 3600 * 1000);
    function p2(n) { return n < 10 ? '0' + n : '' + n; }
    var date = (withYear === false ? '' : d.getUTCFullYear() + '-') + p2(d.getUTCMonth() + 1) + '-' + p2(d.getUTCDate());
    return date + ' ' + p2(d.getUTCHours()) + ':' + p2(d.getUTCMinutes());
  }

  function relTime(ms, now) {
    var diff = Math.max(0, now - ms);
    var mins = Math.floor(diff / 60000);
    if (mins < 1) return '0m';
    if (mins < 60) return mins + 'm';
    var hrs = Math.floor(mins / 60);
    if (hrs < 24) return hrs + 'h';
    return Math.floor(hrs / 24) + 'd';
  }

  function shaLike(s) { // 캐시 키용 짧은 해시 (보안 목적 아님)
    var h = 5381, i = 0;
    for (i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }

  function tpl(s, map) {
    return String(s).replace(/\{(\w+)\}/g, function (m, k) {
      return Object.prototype.hasOwnProperty.call(map, k) ? String(map[k]) : m;
    });
  }

  function makeErr(code, message, status) {
    var e = new Error(message || code);
    e.code = code;
    e.status = status || 0;
    return e;
  }

  /* ------------------------------------------------------------------ *
   * 설정 · 마운트 · 스타일
   * ------------------------------------------------------------------ */
  function boolOf(v, dflt) {
    if (v === true || v === false) return v;
    if (v === null || v === undefined || v === '') return dflt;
    var s = String(v).toLowerCase();
    if (s === 'true' || s === '1' || s === 'yes') return true;
    if (s === 'false' || s === '0' || s === 'no') return false;
    return dflt;
  }

  function intOf(v, dflt) {
    var n = Number(v);
    return isFinite(n) ? Math.floor(n) : dflt;
  }

  function applyAttrs(cfg, el, map) {
    if (!el || !el.getAttribute) return;
    for (var i = 0; i < map.length; i++) {
      var attr = map[i][0], key = map[i][1], kind = map[i][2];
      var raw = el.getAttribute(attr);
      if (raw === null || raw === '') continue;
      if (kind === 'int') cfg[key] = intOf(raw, cfg[key]);
      else if (kind === 'bool') cfg[key] = boolOf(raw, cfg[key]);
      else cfg[key] = raw;
    }
  }

  var SCRIPT_ATTRS = [
    ['data-mount', 'mount', 'str'], ['data-deals-url', 'dealsUrl', 'str'], ['data-history-url', 'historyUrl', 'str'],
    ['data-lang', 'lang', 'str'], ['data-max-deals', 'maxDeals', 'int'], ['data-timeout-ms', 'timeoutMs', 'int'],
    ['data-use-history', 'useHistory', 'bool'], ['data-stale-after-hours', 'staleAfterHours', 'int'],
    ['data-cache-ttl-hours', 'cacheTtlHours', 'int'], ['data-auto-mount', 'autoMount', 'bool'], ['data-auto', 'auto', 'bool']
  ];
  var MOUNT_ATTRS = [
    ['data-deals-url', 'dealsUrl', 'str'], ['data-history-url', 'historyUrl', 'str'], ['data-lang', 'lang', 'str'],
    ['data-max-deals', 'maxDeals', 'int'], ['data-timeout-ms', 'timeoutMs', 'int'],
    ['data-use-history', 'useHistory', 'bool'], ['data-stale-after-hours', 'staleAfterHours', 'int'],
    ['data-cache-ttl-hours', 'cacheTtlHours', 'int'], ['data-auto-mount', 'autoMount', 'bool']
  ];

  function resolveOptions(overrides) {
    var cfg = {}, k;
    for (k in DEFAULT_CONFIG) if (Object.prototype.hasOwnProperty.call(DEFAULT_CONFIG, k)) cfg[k] = DEFAULT_CONFIG[k];
    applyAttrs(cfg, SCRIPT_EL, SCRIPT_ATTRS);
    if (isObj(global.TRUEDEAL_RADAR_CONFIG)) {
      for (k in global.TRUEDEAL_RADAR_CONFIG) {
        if (Object.prototype.hasOwnProperty.call(global.TRUEDEAL_RADAR_CONFIG, k)) cfg[k] = global.TRUEDEAL_RADAR_CONFIG[k];
      }
    }
    var mountEl = null;
    try { mountEl = cfg.mount ? document.querySelector(cfg.mount) : null; } catch (e) { mountEl = null; }
    if (mountEl) applyAttrs(cfg, mountEl, MOUNT_ATTRS);
    if (isObj(overrides)) for (k in overrides) if (Object.prototype.hasOwnProperty.call(overrides, k)) cfg[k] = overrides[k];
    // 정규화
    cfg.maxDeals = Math.max(0, intOf(cfg.maxDeals, 0));
    cfg.timeoutMs = Math.max(500, intOf(cfg.timeoutMs, 8000));
    cfg.staleAfterHours = Math.max(1, intOf(cfg.staleAfterHours, 26));
    cfg.cacheTtlHours = Math.max(0, intOf(cfg.cacheTtlHours, 12));
    cfg.useHistory = boolOf(cfg.useHistory, true);
    cfg.autoMount = boolOf(cfg.autoMount, true);
    cfg.auto = boolOf(cfg.auto, true);
    cfg._mountEl = mountEl;
    return cfg;
  }

  function ensureStyles() {
    if (document.getElementById('tdr-style')) return false;
    var st = document.createElement('style');
    st.id = 'tdr-style';
    st.textContent = EMBEDDED_CSS;
    (document.head || document.documentElement).appendChild(st);
    return true;
  }

  function ensureMount(cfg) {
    var el = cfg._mountEl;
    if (!el) {
      try { el = cfg.mount ? document.querySelector(cfg.mount) : null; } catch (e) { el = null; }
    }
    if (!el && cfg.autoMount) {
      var tag = (cfg.mount || '#truedeal-radar').replace(/^[#.]/, '').replace(/[^A-Za-z0-9_-]/g, '') || 'truedeal-radar';
      el = document.getElementById(tag);
      if (!el) {
        el = document.createElement('section');
        el.id = tag;
        el.className = 'truedeal-radar';
        var host = document.body || document.documentElement;
        host.appendChild(el);
      }
    }
    if (el && !el.getAttribute('role')) el.setAttribute('role', 'region');
    if (el && !el.getAttribute('aria-label')) el.setAttribute('aria-label', 'TrueDeal Radar');
    return el;
  }

  function detectLang(cfg) {
    var l = String(cfg.lang || document.documentElement.lang || 'ko').toLowerCase();
    return l.indexOf('en') === 0 ? 'en' : 'ko';
  }

  function absUrl(u) {
    try { return new URL(u, document.baseURI).href; } catch (e) { return String(u); }
  }

  /* ------------------------------------------------------------------ *
   * 데이터 가져오기 + 캐시
   * ------------------------------------------------------------------ */
  function fetchJson(url, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var done = false;
      var ctrl = (typeof global.AbortController === 'function') ? new global.AbortController() : null;
      var timer = setTimeout(function () {
        if (done) return;
        done = true;
        if (ctrl) { try { ctrl.abort(); } catch (e) { /* noop */ } }
        reject(makeErr('TIMEOUT', 'timeout after ' + timeoutMs + 'ms'));
      }, timeoutMs);
      function finish(fn, val) { if (done) return; done = true; clearTimeout(timer); fn(val); }
      var opts = { method: 'GET', cache: 'no-cache', credentials: 'omit', headers: { Accept: 'application/json' } };
      if (ctrl) opts.signal = ctrl.signal;
      var p;
      try { p = global.fetch(url, opts); } catch (e) { finish(reject, makeErr('NETWORK', e && e.message)); return; }
      if (!p || typeof p.then !== 'function') { finish(reject, makeErr('NETWORK', 'fetch unavailable')); return; }
      p.then(function (res) {
        if (!res || !res.ok) {
          var status = res ? res.status : 0;
          throw makeErr('HTTP_' + status, 'HTTP ' + status, status);
        }
        return res.text();
      }).then(function (txt) {
        var doc;
        try { doc = JSON.parse(txt); } catch (e) { throw makeErr('BAD_JSON', 'invalid JSON'); }
        finish(resolve, doc);
      })['catch'](function (err) {
        if (err && err.code) finish(reject, err);
        else if (err && err.name === 'AbortError') finish(reject, makeErr('TIMEOUT', 'aborted'));
        else finish(reject, makeErr('NETWORK', (err && err.message) || 'network error'));
      });
    });
  }

  var CACHE_PREFIX = 'truedeal-radar:v1:';

  function cacheGet(url, ttlHours) {
    if (!(ttlHours > 0)) return null;
    try {
      var raw = global.localStorage.getItem(CACHE_PREFIX + shaLike(url));
      if (!raw) return null;
      var o = JSON.parse(raw);
      if (!o || !o.doc) return null;
      if (Date.now() - Number(o.savedAt || 0) > ttlHours * 3600 * 1000) return null;
      return { doc: o.doc, savedAt: Number(o.savedAt) };
    } catch (e) { return null; }
  }

  function cacheSet(url, doc) {
    try { global.localStorage.setItem(CACHE_PREFIX + shaLike(url), JSON.stringify({ savedAt: Date.now(), doc: doc })); } catch (e) { /* 저장 불가(사생활 모드·용량) → 무시 */ }
  }

  function cacheClear(url) {
    try { global.localStorage.removeItem(CACHE_PREFIX + shaLike(url)); } catch (e) { /* noop */ }
  }

  /* ------------------------------------------------------------------ *
   * 계산 헬퍼 (순수 함수 — QA에서 직접 호출)
   * ------------------------------------------------------------------ */
  function validDealsDoc(doc) {
    return isObj(doc) && Array.isArray(doc.deals);
  }

  function validHistoryDoc(doc) {
    return isObj(doc) && isObj(doc.items);
  }

  function deriveBadge(total) {
    var t = numOrNull(total);
    if (t === null) return 'unconfirmed';
    if (t >= 80) return 'verified';
    if (t >= 55) return 'conditional';
    return 'unconfirmed';
  }

  function normalizeDeal(raw) {
    if (!isObj(raw)) return null;
    var title = typeof raw.title === 'string' ? raw.title.trim() : '';
    var price = numOrNull(raw.price_krw);
    if (!title || price === null || price <= 0) return null;
    var shipped = numOrNull(raw.shipping_fee_krw);
    shipped = shipped === null ? 0 : Math.max(0, shipped);
    var delivered = numOrNull(raw.delivered_price_krw);
    if (delivered === null) delivered = price + shipped;
    var sc = isObj(raw.score) ? raw.score : {};
    var total = numOrNull(sc.total);
    var badge = (sc.badge === 'verified' || sc.badge === 'conditional' || sc.badge === 'unconfirmed') ? sc.badge : deriveBadge(total);
    return {
      id: String(raw.id || (String(raw.source || 'item') + ':' + String(raw.source_item_id || title))),
      source: String(raw.source || ''),
      title: title,
      url: safeUrl(raw.url),
      category: String(raw.category || 'OTHER'),
      category_name_ko: String(raw.category_name_ko || raw.category || ''),
      price_krw: price,
      shipping_fee_krw: shipped,
      delivered_price_krw: delivered,
      list_price_krw: numOrNull(raw.list_price_krw),
      seller: String(raw.seller || ''),
      seller_official: raw.seller_official === true,
      seller_rating: numOrNull(raw.seller_rating),
      review_count: numOrNull(raw.review_count),
      unit_amount: numOrNull(raw.unit_amount),
      unit_label: raw.unit_label === null || raw.unit_label === undefined ? '' : String(raw.unit_label),
      conditions: isObj(raw.conditions) ? raw.conditions : {},
      observed_at: typeof raw.observed_at === 'string' ? raw.observed_at : '',
      score: {
        total: total === null ? 0 : total,
        max_score: numOrNull(sc.max_score) === null ? 100 : numOrNull(sc.max_score),
        badge: badge,
        badge_label_ko: typeof sc.badge_label_ko === 'string' ? sc.badge_label_ko : '',
        badge_label_en: typeof sc.badge_label_en === 'string' ? sc.badge_label_en : '',
        factors: isObj(sc.factors) ? sc.factors : {},
        details: isObj(sc.details) ? sc.details : {},
        flags: Array.isArray(sc.flags) ? sc.flags.map(String) : [],
        flag_text: Array.isArray(sc.flag_text) ? sc.flag_text.map(String) : [],
        enough_history: sc.enough_history !== false
      }
    };
  }

  /** history.json → 상품 이력 시계열(배송비 포함 실구매가)과 전일/7일/30일 변동률 */
  function computeHistoryDelta(historyDoc, dealId) {
    if (!validHistoryDoc(historyDoc)) return null;
    var entry = historyDoc.items[dealId];
    if (!isObj(entry) || !Array.isArray(entry.points)) return null;
    var series = [], i, p, price, ship;
    for (i = 0; i < entry.points.length; i++) {
      p = entry.points[i];
      if (!isObj(p)) continue;
      price = numOrNull(p.price);
      ship = numOrNull(p.shipping);
      if (price === null || price <= 0) continue;
      var d = String(p.date || '').slice(0, 10);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) continue;
      series.push({ date: d, v: price + Math.max(0, ship === null ? 0 : ship) });
    }
    if (!series.length) return null;
    series.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; });
    // 같은 날짜 중복은 마지막 값만
    var dedup = [];
    for (i = 0; i < series.length; i++) {
      if (dedup.length && dedup[dedup.length - 1].date === series[i].date) dedup[dedup.length - 1] = series[i];
      else dedup.push(series[i]);
    }
    series = dedup;
    var last = series[series.length - 1];
    function dateMinus(dateStr, days) {
      var t = Date.parse(dateStr + 'T00:00:00Z') - days * 86400000;
      var dd = new Date(t);
      function p2(n) { return n < 10 ? '0' + n : '' + n; }
      return dd.getUTCFullYear() + '-' + p2(dd.getUTCMonth() + 1) + '-' + p2(dd.getUTCDate());
    }
    function atOrBefore(dateStr) {
      var found = null;
      for (var j = 0; j < series.length; j++) if (series[j].date <= dateStr) found = series[j];
      return found;
    }
    function pct(base) {
      if (!base || base.date === last.date || !(base.v > 0)) return null;
      return (last.v - base.v) / base.v * 100;
    }
    var prev = series.length >= 2 ? series[series.length - 2] : null;
    return {
      points: series,
      last: last,
      prev: prev,
      d1: prev ? ((last.v - prev.v) / prev.v * 100) : null,
      d7: pct(atOrBefore(dateMinus(last.date, 7))),
      d30: pct(atOrBefore(dateMinus(last.date, 30))),
      min: Math.min.apply(null, series.map(function (x) { return x.v; })),
      max: Math.max.apply(null, series.map(function (x) { return x.v; }))
    };
  }

  function sparklineSvg(delta) {
    if (!delta || !delta.points || delta.points.length < 2) return '';
    var pts = delta.points.slice(-30);
    var min = Infinity, max = -Infinity, i;
    for (i = 0; i < pts.length; i++) { if (pts[i].v < min) min = pts[i].v; if (pts[i].v > max) max = pts[i].v; }
    var span = (max - min) || 1;
    var coords = [];
    for (i = 0; i < pts.length; i++) {
      var x = pts.length === 1 ? 50 : (i / (pts.length - 1)) * 100;
      var y = 24 - ((pts[i].v - min) / span) * 20;
      coords.push((Math.round(x * 10) / 10) + ',' + (Math.round(y * 10) / 10));
    }
    var dir = 'tdr-flat';
    var chg = delta.d7 !== null ? delta.d7 : (delta.last.v - pts[0].v);
    if (chg < -0.05) dir = 'tdr-down'; else if (chg > 0.05) dir = 'tdr-up';
    return '<svg class="tdr-spark ' + dir + '" viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true" focusable="false">' +
      '<polyline fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="' + coords.join(' ') + '"></polyline></svg>';
  }

  /* ------------------------------------------------------------------ *
   * 렌더링
   * ------------------------------------------------------------------ */
  function badgeLabel(deal, lang) {
    var b = deal.score.badge;
    if (lang === 'en' && deal.score.badge_label_en) return deal.score.badge_label_en;
    if (lang !== 'en' && deal.score.badge_label_ko) return deal.score.badge_label_ko;
    return (lang === 'en' ? BADGE_EN : BADGE_KO)[b] || (lang === 'en' ? BADGE_EN : BADGE_KO).unconfirmed;
  }

  function trendChip(label, pct, S) {
    if (pct === null || pct === undefined || !isFinite(pct)) return '';
    var abs = Math.abs(pct);
    var cls = abs < 0.05 ? '' : (pct < 0 ? ' tdr-good' : ' tdr-bad');
    var arrow = abs < 0.05 ? '–' : (pct < 0 ? '▼' : '▲');
    var txt = abs < 0.05 ? S.flat : (arrow + ' ' + fmtPct(abs) + '%');
    return '<span class="tdr-chip' + cls + '" data-tdr-trend="' + esc(label) + '">' + esc(label) + ' ' + esc(txt) + '</span>';
  }

  function factorRows(deal, rubric, S) {
    var weights = isObj(rubric && rubric.weights) ? rubric.weights : {};
    var rows = '', i, key, w, v, pct;
    for (i = 0; i < FACTOR_KEYS.length; i++) {
      key = FACTOR_KEYS[i];
      w = numOrNull(weights[key]);
      if (w === null || w <= 0) w = FACTOR_MAX_FALLBACK[key];
      v = numOrNull(deal.score.factors[key]);
      if (v === null) v = 0;
      pct = Math.max(0, Math.min(100, (v / w) * 100));
      rows += '<div class="tdr-factor" data-tdr-factor="' + key + '">' +
        '<span>' + esc(S.factor[key] || key) + '</span>' +
        '<span class="tdr-bar" role="img" aria-label="' + esc(fmtNum(v, 1) + ' / ' + fmtNum(w, 0)) + '"><i style="width:' + (Math.round(pct * 10) / 10) + '%"></i></span>' +
        '<b>' + esc(fmtNum(v, 1)) + '/' + esc(fmtNum(w, 0)) + '</b></div>';
    }
    return rows;
  }

  function buildCard(raw, ctx) {
    var deal = normalizeDeal(raw);
    if (!deal) return '';
    var S = ctx.S, lang = ctx.lang, d = deal.score.details, rubric = ctx.rubric;
    var total = deal.score.total, maxScore = deal.score.max_score || 100;
    var badge = deal.score.badge;
    var label = badgeLabel(deal, lang);
    var url = deal.url;
    var titleHtml = url
      ? '<a href="' + esc(url) + '" target="_blank" rel="sponsored nofollow noopener">' + esc(deal.title) + '</a>'
      : esc(deal.title);

    var chips = [];
    chips.push('<span class="tdr-chip tdr-cat" data-tdr-cat="' + esc(deal.category) + '">' + esc(deal.category_name_ko || deal.category) + '</span>');
    if (SOURCE_LABEL[deal.source]) chips.push('<span class="tdr-chip">' + esc(SOURCE_LABEL[deal.source]) + '</span>');
    if (deal.seller) chips.push('<span class="tdr-chip">' + esc(deal.seller) + '</span>');
    if (deal.seller_official) chips.push('<span class="tdr-chip tdr-good">' + esc(S.official) + '</span>');
    if (deal.seller_rating !== null) chips.push('<span class="tdr-chip">' + esc(tpl(S.rating, { v: fmtNum(deal.seller_rating, 1) })) + '</span>');
    if (deal.review_count !== null) chips.push('<span class="tdr-chip">' + esc(tpl(S.reviews, { v: fmtNum(deal.review_count, 0) })) + '</span>');
    if (deal.unit_amount !== null && deal.unit_amount > 0 && deal.unit_label) {
      chips.push('<span class="tdr-chip">' + esc(tpl(S.unitPrice, { v: fmtKrw(deal.price_krw / deal.unit_amount), u: deal.unit_label })) + '</span>');
    }

    var priceHtml = '<p class="tdr-price" data-tdr-price="' + esc(deal.delivered_price_krw) + '"><b>' + esc(fmtKrw(deal.delivered_price_krw)) + '</b>' +
      '<span class="tdr-sub">' + esc(S.delivered) + '</span>';
    if (deal.list_price_krw !== null && deal.list_price_krw > deal.price_krw) {
      var adv = (1 - deal.price_krw / deal.list_price_krw) * 100;
      priceHtml += '<span class="tdr-was">' + esc(S.listPrice + ' ' + fmtKrw(deal.list_price_krw)) + '</span>' +
        '<span class="tdr-off">' + esc(tpl(S.advertisedOff, { v: fmtPct(adv, 0) })) + '</span>';
    }
    priceHtml += '</p>';

    var priceDetail = '';
    if (deal.shipping_fee_krw > 0) {
      priceDetail = S.productPrice + ' ' + fmtKrw(deal.price_krw) + ' + ' + S.shipping + ' ' + fmtKrw(deal.shipping_fee_krw);
    } else {
      priceDetail = S.freeShip + ' · ' + S.productPrice + ' ' + fmtKrw(deal.price_krw);
    }

    // 이력 중앙값 대비 할인율 · 신저가
    var chips2 = [];
    var ratioMed = numOrNull(d.ratio_to_median);
    if (ratioMed !== null) {
      var disc = (1 - ratioMed) * 100;
      if (disc > 0.05) chips2.push('<span class="tdr-chip tdr-good" data-tdr-median-discount="' + esc(fmtPct(disc, 1)) + '">' + esc(tpl(S.medianVs, { v: '-' + fmtPct(disc, 1) + (S.medianVs.indexOf('%') === -1 ? '%' : '') })) + '</span>');
      else chips2.push('<span class="tdr-chip tdr-bad" data-tdr-median-discount="0">' + esc(tpl(S.medianAbove, { v: fmtPct(Math.abs(disc), 1) })) + '</span>');
    }
    var ratioMin = numOrNull(d.ratio_to_min);
    if (ratioMin !== null && ratioMin <= 1.00005 && deal.score.enough_history) {
      chips2.push('<span class="tdr-chip tdr-good" data-tdr-newlow="1">' + esc(S.newLow) + '</span>');
    }
    var conds = [];
    for (var ck in deal.conditions) {
      if (Object.prototype.hasOwnProperty.call(deal.conditions, ck) && deal.conditions[ck]) {
        conds.push((CONDITION_LABEL[lang] || CONDITION_LABEL.ko)[ck] || ck);
      }
    }
    if (conds.length) chips2.push('<span class="tdr-chip tdr-warn">' + esc(tpl(S.conditionChip, { v: conds.join(', ') })) + '</span>');

    // 가격 이력(history.json) 기반 변동 배지 + 추세선
    var delta = ctx.historyDoc ? computeHistoryDelta(ctx.historyDoc, deal.id) : null;
    var trendHtml = '';
    if (delta) {
      trendHtml = '<div class="tdr-trend" data-tdr-hist="1">' + sparklineSvg(delta) +
        trendChip(S.d1, delta.d1, S) + trendChip(S.d7, delta.d7, S) + trendChip(S.d30, delta.d30, S) + '</div>';
    }

    var detailBits = [];
    if (numOrNull(d.median) !== null) detailBits.push(S.median + ' ' + fmtKrw(d.median));
    if (numOrNull(d.min) !== null) detailBits.push(S.lowest + ' ' + fmtKrw(d.min));
    if (numOrNull(d.history_days) !== null) detailBits.push(tpl(S.history, { d: fmtNum(d.history_days, 0), p: fmtNum(numOrNull(d.history_points) === null ? 0 : d.history_points, 0) }));

    var flagsHtml = '';
    var flagTexts = deal.score.flag_text.length ? deal.score.flag_text : deal.score.flags.map(function (f) {
      return lang === 'en' ? (FLAG_EN[f] || f) : (FLAG_KO_FALLBACK[f] || f);
    });
    if (flagTexts.length) {
      flagsHtml = '<ul class="tdr-flags">';
      for (var fi = 0; fi < flagTexts.length; fi++) flagsHtml += '<li>' + esc(flagTexts[fi]) + '</li>';
      flagsHtml += '</ul>';
    }

    var obsMs = parseIso(deal.observed_at);
    var collected = obsMs !== null ? tpl(S.collectedAt, { t: fmtKst(obsMs, false) }) : S.observedUnknown;

    var cta = url
      ? '<a class="tdr-cta" href="' + esc(url) + '" target="_blank" rel="sponsored nofollow noopener" data-tdr-cta="1">' + esc(S.cta) + '</a>'
      : '<span class="tdr-cta" aria-disabled="true">' + esc(S.ctaPending) + '</span>';

    return '<article class="tdr-card" data-badge="' + esc(badge) + '" data-deal-id="' + esc(deal.id) + '" data-category="' + esc(deal.category) + '" data-source="' + esc(deal.source) + '" aria-labelledby="tdr-name-' + esc(ctx.index) + '">' +
      '<div class="tdr-card-top">' +
        '<span class="tdr-badge" data-badge="' + esc(badge) + '">' + BADGE_EMOJI[badge] + ' ' + esc(label) + '</span>' +
        '<span class="tdr-score" data-tdr-total="' + esc(total) + '"><b>' + esc(fmtNum(total, 0)) + '</b><small>/' + esc(fmtNum(maxScore, 0)) + '</small></span>' +
      '</div>' +
      '<div class="tdr-chips">' + chips.join('') + '</div>' +
      '<h3 class="tdr-name" id="tdr-name-' + esc(ctx.index) + '">' + titleHtml + '</h3>' +
      priceHtml +
      '<p class="tdr-sub">' + esc(priceDetail) + '</p>' +
      (chips2.length ? '<div class="tdr-chips">' + chips2.join('') + '</div>' : '') +
      trendHtml +
      '<div class="tdr-rubric">' +
        '<div class="tdr-rubric-title"><span>' + esc(tpl(S.rubricTitle, { name: (rubric && rubric.name) || 'TrueDeal Radar Score', ver: (rubric && rubric.version) || '1.0' })) + '</span><span>' + esc(tpl(S.rubricSum, { total: fmtNum(total, 0) })) + '</span></div>' +
        factorRows(deal, rubric, S) +
      '</div>' +
      (detailBits.length ? '<p class="tdr-sub">' + esc(detailBits.join(' · ')) + '</p>' : '') +
      flagsHtml +
      '<p class="tdr-sub">' + esc(collected) + '</p>' +
      cta +
    '</article>';
  }

  function adapterStateInfo(doc, lang) {
    var ads = doc && isObj(doc.adapters) ? doc.adapters : null;
    var list = [], key;
    if (!ads) return { list: list, ok: 0, total: 0, skipped: [], allSkipped: false };
    var S = STR[lang];
    for (key in ads) {
      if (!Object.prototype.hasOwnProperty.call(ads, key)) continue;
      var a = isObj(ads[key]) ? ads[key] : {};
      var st = String(a.status || 'unknown');
      var label = ADAPTER_LABEL[key] || key;
      var n = numOrNull(a.items);
      var statText = (S.adapterStatus[st] || S.adapterStatus.unknown);
      if (st === 'ok') statText = tpl(statText, { n: fmtNum(n === null ? 0 : n, 0) });
      var reason = typeof a.reason === 'string' ? a.reason.trim() : '';
      list.push({ key: key, label: label, status: st, items: n === null ? 0 : n, reason: reason, text: statText });
    }
    var total = list.length;
    var ok = 0, skipped = [];
    for (var i = 0; i < total; i++) { if (list[i].status === 'ok') ok++; if (list[i].status === 'skipped') skipped.push(list[i].label); }
    return { list: list, ok: ok, total: total, skipped: skipped, allSkipped: total > 0 && skipped.length === total };
  }

  function buildAdaptersHtml(info, S) {
    if (!info.list.length) return '';
    var h = '<ul class="tdr-ads" aria-label="' + esc(S.adapterTitle) + '">';
    for (var i = 0; i < info.list.length; i++) {
      var a = info.list[i];
      var title = a.reason || a.status;
      h += '<li class="tdr-ad" data-adapter="' + esc(a.key) + '" data-status="' + esc(a.status) + '" title="' + esc(title) + '">' +
        esc(a.label) + ' · ' + esc(a.text) + '</li>';
    }
    return h + '</ul>';
  }

  function buildBanners(state, S, opacity) {
    var out = [];
    if (state.cached && state.cachedAt) out.push('<p class="tdr-banner tdr-info" data-tdr-banner="cached">' + esc(tpl(S.bannerCached, { t: fmtKst(state.cachedAt) + ' KST' })) + '</p>');
    if (state.error && state.status === 'error') out.push('<p class="tdr-banner tdr-error" data-tdr-banner="error">' + esc(tpl(S.bannerError, { code: state.error.code || 'ERR' })) + '</p>');
    if (state.schemaWarn) out.push('<p class="tdr-banner tdr-warn" data-tdr-banner="schema">' + esc(S.bannerSchema) + '</p>');
    if (state.staleHours !== null && state.staleHours !== undefined) out.push('<p class="tdr-banner tdr-warn" data-tdr-banner="stale">' + esc(tpl(S.bannerStale, { h: state.staleHours })) + '</p>');
    if (state.skipped && state.skipped.length && state.status === 'ready') out.push('<p class="tdr-banner tdr-info" data-tdr-banner="skipped">' + esc(tpl(S.bannerSkipped, { v: state.skipped.join(', ') })) + '</p>');
    if (state.historyError && state.status === 'ready') out.push('<p class="tdr-banner tdr-info" data-tdr-banner="history">' + esc(S.bannerHistory) + '</p>');
    if (!out.length) return '';
    return '<div class="tdr-banners" aria-live="polite">' + out.join('') + '</div>';
  }

  function buildEmpty(state, S, lang) {
    var doc = state.dealsDoc || {};
    var minScore = numOrNull(doc.min_score);
    minScore = minScore === null ? 80 : minScore;
    var adInfo = adapterStateInfo(doc, lang);
    if (state.status === 'error') {
      return '<div class="tdr-empty" data-tdr-empty="error">' +
        '<h3>' + esc(S.emptyErrorTitle) + '</h3>' +
        '<p>' + esc(S.emptyErrorBody) + '</p>' +
        '<p class="tdr-empty-code">' + esc(state.error && state.error.code ? state.error.code : 'ERR') + (state.error && state.error.message ? ' — ' + esc(state.error.message) : '') + '</p>' +
        '<p class="tdr-sub">' + esc(S.emptyErrorHint) + '</p>' +
        '</div>';
    }
    var look = [];
    for (var i = 0; i < adInfo.list.length; i++) {
      var a = adInfo.list[i];
      look.push('<li data-adapter="' + esc(a.key) + '"><b>' + esc(a.label) + '</b> — ' + esc(a.text) + (a.reason ? ' <span class="tdr-empty-code">(' + esc(a.reason) + ')</span>' : '') + '</li>');
    }
    return '<div class="tdr-empty" data-tdr-empty="no-deals" data-tdr-all-skipped="' + (adInfo.allSkipped ? '1' : '0') + '">' +
      '<h3>' + esc(S.emptyNoDealsTitle) + '</h3>' +
      '<p>' + esc(tpl(S.emptyNoDealsBody, { min: fmtNum(minScore, 0) })) + '</p>' +
      '<p>' + esc(adInfo.allSkipped ? S.emptyNoDealsSkipped : S.emptyNoDealsOk) + '</p>' +
      (look.length ? '<p class="tdr-sub" style="margin-top:8px;font-weight:700">' + esc(S.adapterTitle) + '</p><ul>' + look.join('') + '</ul>' : '') +
      '</div>';
  }

  function render(root, state) {
    var S = STR[state.lang];
    var doc = state.dealsDoc;
    var minScore = doc && numOrNull(doc.min_score) !== null ? numOrNull(doc.min_score) : null;
    var windowDays = doc && numOrNull(doc.history_window_days) !== null ? numOrNull(doc.history_window_days) : null;
    var genMs = doc ? parseIso(doc.generated_at) : null;
    if (genMs === null && state.historyDoc) genMs = parseIso(state.historyDoc.updated_at);
    if (genMs === null && state.cachedAt) genMs = state.cachedAt;

    var updatedHtml;
    if (state.status === 'loading') updatedHtml = S.updated + ' <strong>—</strong>';
    else if (genMs === null) updatedHtml = esc(S.updatedUnknown);
    else updatedHtml = S.updated + ' <strong data-tdr-updated-iso="' + esc(new Date(genMs).toISOString()) + '">' + esc(fmtKst(genMs) + ' KST') + '</strong> <span class="tdr-sub">(' + esc(relTime(genMs, state.now)) + ')</span>';

    var statsHtml = '', bodyHtml;
    var count = 0, verified = 0, cond = 0, unc = 0, deals;
    if (state.status === 'ready' || state.status === 'empty') {
      deals = (doc.deals || []).map(normalizeDeal).filter(Boolean);
      count = deals.length;
      for (var i = 0; i < deals.length; i++) {
        if (deals[i].score.badge === 'verified') verified++;
        else if (deals[i].score.badge === 'conditional') cond++;
        else unc++;
      }
      var shown = state.opts.maxDeals > 0 ? deals.slice(0, state.opts.maxDeals) : deals;
      var adInfo = adapterStateInfo(doc, state.lang);
      var sum = isObj(doc.summary) ? doc.summary : {};
      var histItems = numOrNull(sum.history_items);
      if (histItems === null) histItems = state.historyDoc && isObj(state.historyDoc.items) ? Object.keys(state.historyDoc.items).length : 0;
      var histPoints = numOrNull(sum.history_points);
      if (histPoints === null && state.historyDoc && isObj(state.historyDoc.items)) {
        histPoints = 0;
        for (var k in state.historyDoc.items) {
          if (Object.prototype.hasOwnProperty.call(state.historyDoc.items, k) && state.historyDoc.items[k] && Array.isArray(state.historyDoc.items[k].points)) histPoints += state.historyDoc.items[k].points.length;
        }
      }
      if (histPoints === null) histPoints = 0;

      statsHtml = '<div class="tdr-stats" data-tdr-stats="1">' +
        '<div class="tdr-stat" data-tdr-stat="deals"><b>' + esc(fmtNum(count, 0)) + '</b><span>' + esc(S.statDeals) + '</span></div>' +
        '<div class="tdr-stat" data-tdr-stat="verified"><b>' + esc(fmtNum(verified, 0)) + '</b><span>' + esc(S.statVerified) + '</span></div>' +
        '<div class="tdr-stat" data-tdr-stat="sources"><b>' + esc(tpl(S.statSourcesValue, { ok: fmtNum(adInfo.ok, 0), total: fmtNum(adInfo.total, 0) })) + '</b><span>' + esc(S.statSources) + '</span></div>' +
        '<div class="tdr-stat" data-tdr-stat="history"><b class="is-text">' + esc(tpl(S.statHistoryValue, { items: fmtNum(histItems, 0), points: fmtNum(histPoints, 0) })) + '</b><span>' + esc(S.statHistory) + '</span></div>' +
        '</div>' + buildAdaptersHtml(adInfo, S);

      if (count === 0) {
        bodyHtml = buildEmpty(state, S, state.lang);
      } else {
        var cards = [];
        for (var j = 0; j < shown.length; j++) {
          var card = buildCard(shown[j], { S: S, lang: state.lang, rubric: doc.rubric, historyDoc: state.historyDoc, index: j });
          if (card) cards.push(card);
        }
        bodyHtml = '<div class="tdr-grid" role="list" data-tdr-grid="1">' + cards.join('') + '</div>';
        if (state.opts.maxDeals > 0 && deals.length > state.opts.maxDeals) {
          bodyHtml += '<p class="tdr-sub" style="margin-top:10px">' + esc((state.lang === 'en' ? 'Showing ' : '상위 ') + shown.length + (state.lang === 'en' ? ' of ' : ' / 전체 ') + deals.length + (state.lang === 'en' ? ' deals' : '개')) + '</p>';
        }
      }
    } else if (state.status === 'error') {
      bodyHtml = buildEmpty(state, S, state.lang);
    } else {
      bodyHtml = '<div class="tdr-loading" data-tdr-loading="1">' + esc(S.loading) + '</div>';
    }

    var foot = '<div class="tdr-foot">' +
      (doc && typeof doc.disclaimer === 'string' && doc.disclaimer ? '<p data-tdr-disclaimer="1">' + esc(doc.disclaimer) + '</p>' : '') +
      '<p>' + esc(S.footAffiliate) + '</p>' +
      '<p>' + esc(S.footRubric) + ' ' + esc(S.footNote) + (windowDays !== null ? ' · ' + esc(tpl(S.footWindow, { d: fmtNum(windowDays, 0) })) : '') + (minScore !== null ? ' · ' + esc((state.lang === 'en' ? 'Pass threshold ' : '게재 기준 ') + fmtNum(minScore, 0) + (state.lang === 'en' ? ' points' : '점')) : '') + '</p>' +
      '</div>';

    var head = '<div class="tdr-head">' +
      '<div><h2 class="tdr-title" id="tdr-heading">' + esc(S.title) + (S.titleSub ? '<small>' + esc(S.titleSub) + '</small>' : '') + '</h2>' +
      '<p class="tdr-lead">' + esc(tpl(S.lead, { min: fmtNum(minScore === null ? 80 : minScore, 0) })) + '</p></div>' +
      '<div class="tdr-side"><div class="tdr-updated" data-tdr-updated="1">' + updatedHtml + '</div>' +
      '<button type="button" class="tdr-btn" data-tdr-refresh="1"' + (state.status === 'loading' ? ' disabled' : '') + '>' + esc(state.status === 'loading' ? S.refreshing : S.refresh) + '</button></div>' +
      '</div>';

    root.innerHTML = head + buildBanners(state, S) + statsHtml + bodyHtml + foot;
    root.setAttribute('data-tdr-status', state.status);
    root.setAttribute('data-tdr-count', String(count));
    root.setAttribute('data-tdr-version', VERSION);
    var btn = root.querySelector('[data-tdr-refresh]');
    if (btn) btn.addEventListener('click', function () { refresh(); });
    if (doc && doc.schema && doc.schema !== 'truedeal.deals.v1') root.setAttribute('data-tdr-schema', String(doc.schema));
  }

  /* ------------------------------------------------------------------ *
   * 로드 흐름
   * ------------------------------------------------------------------ */
  var lastState = null;
  var loadSeq = 0;
  var resolvedOpts = null;

  function load(overrides) {
    var opts = resolveOptions(overrides);
    resolvedOpts = opts;
    var root = ensureMount(opts);
    if (!root) return Promise.reject(makeErr('NO_MOUNT', 'mount element not found'));
    ensureStyles();
    var lang = detectLang(opts);
    var seq = ++loadSeq;
    var dealsUrl = absUrl(opts.dealsUrl);
    var historyUrl = absUrl(opts.historyUrl);

    var loading = { status: 'loading', lang: lang, opts: opts, dealsDoc: null, historyDoc: null, now: Date.now() };
    lastState = loading;
    render(root, loading);

    var dealsP = fetchJson(dealsUrl, opts.timeoutMs).then(function (doc) { return { ok: true, doc: doc }; },
      function (err) { return { ok: false, err: err }; });
    var histP = opts.useHistory
      ? fetchJson(historyUrl, opts.timeoutMs).then(function (doc) { return { ok: true, doc: doc }; }, function (err) { return { ok: false, err: err }; })
      : Promise.resolve({ ok: false, err: makeErr('DISABLED', 'history disabled'), disabled: true });

    return Promise.all([dealsP, histP]).then(function (res) {
      if (seq !== loadSeq) return lastState;          // 더 최신 load 가 있으면 무시
      var now = Date.now();
      var dRes = res[0], hRes = res[1];
      var state = { status: 'error', lang: lang, opts: opts, dealsDoc: null, historyDoc: null, now: now, error: null, cached: false, cachedAt: null, staleHours: null, skipped: [], historyError: false, schemaWarn: false };

      if (hRes && hRes.ok && validHistoryDoc(hRes.doc)) {
        state.historyDoc = hRes.doc;
        cacheSet(historyUrl, hRes.doc);
      } else if (!(hRes && hRes.disabled)) {
        state.historyError = true;                    // 404·오류·형식 불일치 → 이력 없이 계속 진행
      }

      if (dRes.ok && validDealsDoc(dRes.doc)) {
        state.dealsDoc = dRes.doc;
        cacheSet(dealsUrl, dRes.doc);
        if (dRes.doc.schema && dRes.doc.schema !== 'truedeal.deals.v1') state.schemaWarn = true;
      } else {
        // 실패(404 · 네트워크 · JSON 오류 · 스키마 불일치) → 마지막 성공 캐시로 폴백
        state.error = dRes.ok ? makeErr('SCHEMA', 'deals[] array missing') : (dRes.err || makeErr('NETWORK', 'fetch failed'));
        var c = cacheGet(dealsUrl, opts.cacheTtlHours);
        if (c && validDealsDoc(c.doc)) {
          state.dealsDoc = c.doc;
          state.cached = true;
          state.cachedAt = c.savedAt;
          state.error = null;
          if (!state.historyDoc) {
            var hc = cacheGet(historyUrl, opts.cacheTtlHours);
            if (hc && validHistoryDoc(hc.doc)) { state.historyDoc = hc.doc; state.historyError = false; }
          }
          state.schemaWarn = !!(c.doc.schema && c.doc.schema !== 'truedeal.deals.v1');
        }
      }

      if (state.dealsDoc) {
        state.status = (state.dealsDoc.deals || []).length > 0 ? 'ready' : 'empty';
        var genMs = parseIso(state.dealsDoc.generated_at);
        if (genMs === null && state.historyDoc) genMs = parseIso(state.historyDoc.updated_at);
        if (genMs !== null && !state.cached) {
          var ageH = (now - genMs) / 3600000;
          if (ageH > opts.staleAfterHours) state.staleHours = Math.round(ageH);
        }
        var info = adapterStateInfo(state.dealsDoc, lang);
        state.skipped = info.skipped || [];
      } else {
        state.status = 'error';
        state.cached = false;
      }

      lastState = state;
      render(root, state);
      return state;
    });
  }

  function refresh() {
    return load();
  }

  function init() {
    if (global.TRUEDEAL_RADAR_INITIALIZED) return;
    global.TRUEDEAL_RADAR_INITIALIZED = true;
    var cfg = resolveOptions();
    if (!cfg.auto) return;
    load();
  }

  global.TrueDealRadar = {
    version: VERSION,
    load: load,
    refresh: refresh,
    getState: function () { return lastState; },
    _internals: {
      esc: esc, safeUrl: safeUrl, fmtKrw: fmtKrw, fmtKst: fmtKst, fmtPct: fmtPct,
      normalizeDeal: normalizeDeal, computeHistoryDelta: computeHistoryDelta,
      deriveBadge: deriveBadge, validDealsDoc: validDealsDoc, validHistoryDoc: validHistoryDoc,
      adapterStateInfo: adapterStateInfo, resolveOptions: resolveOptions,
      css: function () { return EMBEDDED_CSS; }
    }
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})(typeof window !== 'undefined' ? window : this);
