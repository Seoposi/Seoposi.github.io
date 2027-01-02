/*!
 * TrueDeal 멀티몰(G마켓 큐레이터) 카드 로더 스켈레톤 v1.2 — 2027-01-02 (공개 JSON 정화 반영)
 * ---------------------------------------------------------------------
 * - 공개 JSON(data/gmarket_curator_links.json)의 각 슬롯은 public 객체만 담는다.
 * - 소비자 화면에는 슬롯의 public 객체만 렌더한다.
 * - 정렬: 인기 순위(public.popularity_rank) 오름차순(없으면 뒤로), 같으면 slot_id 순.
 * - 링크가 없거나(enabled=false · 빈 URL) 안전하지 않으면 카드는 표시하되 버튼 대신 "링크 준비 중" 비활성 상태로 둔다.
 * - G마켓 URL 은 https://link.gmarket.co.kr/gate/curator/<token> 패턴만 허용한다.
 *   (임의 도메인 · http · javascript: · data: · vbscript: · file: · 공백/제어문자 거부)
 * - 사용: <script src="gmarket_multimall_card.js"></script> + <script type="application/json" id="gmm-links-data">…</script>
 *   (프리뷰 문서는 <body data-gmm-preview="1"> 일 때만 example_slots 를 함께 읽는다)
 */
(function (global) {
  'use strict';

  var ALLOWED_PREFIX = 'https://link.gmarket.co.kr/gate/curator/';
  var COMPARE_URL_PREFIX = 'https://link.coupang.com/';
  var MAX_URL_LENGTH = 512;
  var URL_TOKEN_RE = /^[A-Za-z0-9_-]+$/;
  var COMPARE_URL_RE = /^https:\/\/link\.coupang\.com\/[^\s"'<>]+$/i;

  /* ── 1. URL 화이트리스트 ─────────────────────────────────────────── */
  function isSafeCuratorUrl(raw) {
    if (typeof raw !== 'string' || raw.length === 0) return false;
    if (raw.length > MAX_URL_LENGTH) return false;
    if (/[\s\u0000-\u001f\u007f\\]/.test(raw)) return false;
    if (raw.indexOf(ALLOWED_PREFIX) !== 0) return false;
    var token = raw.slice(ALLOWED_PREFIX.length);
    if (!URL_TOKEN_RE.test(token)) return false;
    if (typeof URL !== 'function') return false;
    try {
      var u = new URL(raw);
      if (u.protocol !== 'https:') return false;
      if (u.hostname !== 'link.gmarket.co.kr') return false;
      if (u.port) return false;
      if (u.username || u.password) return false;
      if (u.pathname !== '/gate/curator/' + token) return false;
      if (u.search || u.hash) return false;
    } catch (e) {
      return false;
    }
    return true;
  }

  // 쿠팡 현재가 비교 링크는 link.coupang.com 만 허용한다(빈 값 = 비교 링크 없음).
  function isSafeCompareUrl(raw) {
    if (typeof raw !== 'string' || raw.length === 0 || raw.length > MAX_URL_LENGTH) return false;
    if (raw.indexOf(COMPARE_URL_PREFIX) !== 0) return false;
    if (!COMPARE_URL_RE.test(raw)) return false;
    try {
      var u = new URL(raw);
      if (u.protocol !== 'https:') return false;
      if (u.hostname !== 'link.coupang.com') return false;
      if (u.port || u.username || u.password) return false;
    } catch (e) {
      return false;
    }
    return true;
  }

  /* ── 2. 표시/링크 게이트 (공개 필드 public 만 사용) ─────────────── */
  // 소비자 카드로 표시할 수 있는 슬롯인가 — 공개 뷰모델로 옮길 public 객체가 있는 G마켓 슬롯만.
  function isDisplayable(slot) {
    if (!slot || !slot.public || typeof slot.public !== 'object') return false;
    return slot.public.mall === 'gmarket';
  }

  // 실제로 이동 가능한 안전한 링크가 붙어 있는가
  function hasSafeLink(slot) {
    if (!slot || !slot.public) return false;
    if (slot.public.enabled !== true) return false;
    return isSafeCuratorUrl(slot.public.url);
  }

  // 비교 버튼 부착(렌더) 가능 = 표시 가능 + 안전한 링크
  function isRenderable(slot) {
    return isDisplayable(slot) && hasSafeLink(slot);
  }

  function compareHotSlots(a, b) {
    var ra = Number((a.public && a.public.popularity_rank) || 9999);
    var rb = Number((b.public && b.public.popularity_rank) || 9999);
    if (ra !== rb) return ra - rb;                             // 인기 순위 오름차순
    var ia = String((a && a.slot_id) || '');
    var ib = String((b && b.slot_id) || '');
    return ia < ib ? -1 : ia > ib ? 1 : 0;                     // 같은 순위는 slot_id 순
  }

  /* ── 3. 소비자 화이트리스트 뷰모델 (public 필드만) ──────────────── */
  function toPublicView(slot) {
    var p = (slot && slot.public) || {};
    var rank = p.popularity_rank;
    var compareUrl = String(p.compare_url || '');
    return {
      slotId: String(slot && slot.slot_id || ''),
      mallLabel: String(p.mall_label || 'G마켓'),
      displayName: String(p.display_name || ''),
      popularityRank: (typeof rank === 'number' && isFinite(rank)) ? rank : null,
      unitBadge: String(p.unit_badge || ''),
      popularityBadge: String(p.popularity_badge || ''),
      priceLabel: String(p.price_label || ''),
      priceNote: String(p.price_note || ''),
      compareLabel: String(p.compare_label || ''),
      compareUrl: isSafeCompareUrl(compareUrl) ? compareUrl : '',
      compareNote: String(p.compare_note || ''),
      url: String(p.url || ''),
      linkStatus: String(p.link_status || '')
    };
  }

  /* ── 4. 스타일 주입 ─────────────────────────────────────────────── */
  var STYLE_ID = 'gmm-card-style';
  var STYLE_CSS = [
    '.gmm-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,205px),1fr));gap:10px;margin-top:10px;align-items:stretch}',
    '@media (max-width:560px){.gmm-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}',
    '.gmm-card{display:flex;flex-direction:column;gap:6px;min-width:0;padding:9px 9px 10px;background:#fff;border:1.5px solid #e6d8b4;border-radius:12px;box-shadow:0 1px 2px rgba(15,27,45,.06)}',
    '.gmm-card-mall{align-self:flex-start;display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;background:#067a4a;color:#fff;font-size:10px;font-weight:900;letter-spacing:.02em;line-height:1.5}',
    '.gmm-badges{display:flex;flex-wrap:wrap;gap:4px}',
    '.gmm-badge{display:inline-flex;align-items:center;padding:2px 6px;border-radius:7px;font-size:10.5px;font-weight:800;line-height:1.45;white-space:nowrap}',
    '.gmm-badge--rank{background:#eef4ff;border:1px solid #b7cffb;color:#153e90}',
    '.gmm-badge--pop{background:#fff1e0;border:1px solid #f0b26a;color:#8a4b00}',
    '.gmm-badge--unit{background:#e2f5e9;border:1px solid #8fd0a9;color:#0a6b38}',
    '.gmm-card-name{margin:0;font-size:12.5px;line-height:1.38;font-weight:800;letter-spacing:-.01em;color:#131a24;word-break:keep-all;overflow-wrap:anywhere}',
    '.gmm-price{margin-top:2px;font-size:19px;font-weight:900;letter-spacing:-.03em;line-height:1.25;color:#131a24}',
    '.gmm-price-note{margin:0;font-size:10.5px;line-height:1.45;color:#5B6674;word-break:keep-all;overflow-wrap:anywhere}',
    '.gmm-compare{display:inline-flex;align-items:flex-start;align-self:flex-start;margin-top:3px;padding:4px 7px;border-radius:8px;font-size:11px;font-weight:800;line-height:1.35;word-break:keep-all;overflow-wrap:anywhere}',
    '.gmm-compare.is-cheaper{background:#e2f5e9;border:1px solid #8fd0a9;color:#0a6b38}',
    '.gmm-compare.is-higher{background:#fff1e0;border:1px solid #f0b26a;color:#8a4b00}',
    'a.gmm-compare{text-decoration:none}',
    'a.gmm-compare:focus-visible{outline:3px solid #067a4a;outline-offset:2px}',
    '.gmm-go{display:flex;align-items:center;justify-content:center;width:100%;box-sizing:border-box;min-height:40px;padding:6px 10px;border-radius:9px;background:#067a4a;border:1px solid #067a4a;color:#fff !important;font-weight:800;font-size:12.5px;text-decoration:none;line-height:1.3;text-align:center;white-space:nowrap}',
    '.gmm-go:hover{background:#045c37}',
    '.gmm-go:focus-visible{outline:3px solid #067a4a;outline-offset:2px}',
    '.gmm-go.is-pending{background:#eef2f6;border-color:#d5dde6;color:#586576 !important;pointer-events:none}',
    '.gmm-card .gmm-go{margin-top:auto}',
    '.tdg-actions.gmm-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px;align-items:stretch}',
    '.tdg-actions.gmm-pair .tdg-go,.tdg-actions.gmm-pair .gmm-go{width:auto;min-width:0;margin-top:0;min-height:40px;padding:6px 4px;font-size:12px;white-space:nowrap}',
    '.tdg-actions .gmm-lbl-short{display:none}',
    '.tdg-actions.gmm-pair .gmm-lbl-full{display:none}',
    '.tdg-actions.gmm-pair .gmm-lbl-short{display:inline}',
    '@media (max-width:560px){.tdg-actions.gmm-pair .tdg-go,.tdg-actions.gmm-pair .gmm-go{font-size:11.5px;min-height:38px}}'
  ].join('\n');

  function ensureStyles(doc) {
    if (!doc || doc.getElementById(STYLE_ID)) return;
    var head = doc.head || doc.getElementsByTagName('head')[0];
    if (!head) return;
    var style = doc.createElement('style');
    style.id = STYLE_ID;
    style.textContent = STYLE_CSS;
    head.appendChild(style);
  }

  /* ── 5. 핫 특가 카드 렌더 ───────────────────────────────────────── */
  function el(doc, tag, className, text) {
    var node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function buildHotCard(doc, v, hasLink) {
    var card = el(doc, 'article', 'gmm-card');
    card.setAttribute('data-gmm-slot', v.slotId);
    card.setAttribute('data-gmm-kind', 'gmarket_hot');
    if (v.linkStatus === 'issued_pending_deploy') card.setAttribute('data-gmm-issued', '1');

    card.appendChild(el(doc, 'span', 'gmm-card-mall', v.mallLabel));

    var badges = el(doc, 'div', 'gmm-badges');
    if (v.popularityRank !== null) badges.appendChild(el(doc, 'span', 'gmm-badge gmm-badge--rank', '인기 ' + v.popularityRank + '위'));
    if (v.popularityBadge) badges.appendChild(el(doc, 'span', 'gmm-badge gmm-badge--pop', v.popularityBadge));
    if (v.unitBadge) badges.appendChild(el(doc, 'span', 'gmm-badge gmm-badge--unit', v.unitBadge));
    card.appendChild(badges);

    card.appendChild(el(doc, 'h3', 'gmm-card-name', v.displayName));

    if (v.priceLabel) card.appendChild(el(doc, 'div', 'gmm-price num', v.priceLabel));
    if (v.priceNote) card.appendChild(el(doc, 'p', 'gmm-price-note', v.priceNote));
    if (v.compareLabel) {
      var cmpClass = v.compareLabel.indexOf('높음') >= 0 ? 'gmm-compare is-higher' : 'gmm-compare is-cheaper';
      var cmp = v.compareUrl ? el(doc, 'a', cmpClass, v.compareLabel) : el(doc, 'span', cmpClass, v.compareLabel);
      if (v.compareUrl) {
        cmp.setAttribute('href', v.compareUrl);
        cmp.setAttribute('target', '_blank');
        cmp.setAttribute('rel', 'sponsored noopener noreferrer');
        cmp.setAttribute('data-gmm-compare', 'coupang');
      }
      cmp.setAttribute('data-gmm-compare-label', '1');
      if (v.compareNote) cmp.setAttribute('title', v.compareNote);
      card.appendChild(cmp);
    }

    if (hasLink) {
      var a = el(doc, 'a', 'gmm-go', 'G마켓에서 보기 →');
      a.setAttribute('data-gmm-go', '1');
      a.setAttribute('href', v.url);
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'sponsored noopener noreferrer');
      a.setAttribute('aria-label', v.displayName + ' — G마켓에서 보기 (새 창)');
      card.appendChild(a);
    } else {
      // 링크 발급 전 placeholder — 깨진 링크 없이 비활성 "링크 준비 중" 상태
      var span = el(doc, 'span', 'gmm-go is-pending', '링크 준비 중');
      span.setAttribute('data-gmm-pending', '1');
      span.setAttribute('aria-disabled', 'true');
      card.appendChild(span);
    }
    return card;
  }

  function renderHot(root, slots) {
    if (!root) return 0;
    var doc = root.ownerDocument || global.document;
    while (root.firstChild) root.removeChild(root.firstChild);
    var list = (Array.isArray(slots) ? slots : []).filter(function (s) {
      return s && s.kind === 'gmarket_hot' && isDisplayable(s);
    }).sort(compareHotSlots);
    var count = 0;
    for (var i = 0; i < list.length; i++) {
      var s = list[i];
      root.appendChild(buildHotCard(doc, toPublicView(s), hasSafeLink(s)));
      count++;
    }
    root.setAttribute('data-gmm-rendered', String(count));
    return count;
  }

  /* ── 6. 비교 버튼 부착 (기존 쿠팡 버튼 옆에 G마켓) ───────────────── */
  function prepareCollapsibleLabel(anchor, shortText) {
    if (!anchor || anchor.querySelector('.gmm-lbl-full')) return;
    var full = anchor.textContent;
    while (anchor.firstChild) anchor.removeChild(anchor.firstChild);
    var doc = anchor.ownerDocument;
    anchor.appendChild(el(doc, 'span', 'gmm-lbl-full', full));
    anchor.appendChild(el(doc, 'span', 'gmm-lbl-short', shortText || '쿠팡 보기'));
  }

  function enhanceCompare(root, slotMap) {
    var stats = { paired: 0, single: 0, skipped: 0 };
    if (!root) return stats;
    var doc = root.ownerDocument || global.document;
    var cards = root.querySelectorAll('[data-gmm-slot]');
    for (var i = 0; i < cards.length; i++) {
      var card = cards[i];
      if (card.getAttribute('data-gmm-kind') === 'gmarket_hot') continue;
      var slotId = card.getAttribute('data-gmm-slot');
      var slot = slotMap ? slotMap[slotId] : null;
      var actions = card.querySelector('.tdg-actions');
      if (!actions) { stats.skipped++; continue; }
      if (actions.querySelector('.gmm-go')) continue; // 멱등
      if (slot && isRenderable(slot)) {
        var v = toPublicView(slot);
        var a = el(doc, 'a', 'gmm-go');
        a.setAttribute('data-gmm-go', '1');
        a.setAttribute('href', v.url);
        a.setAttribute('target', '_blank');
        a.setAttribute('rel', 'sponsored noopener noreferrer');
        a.setAttribute('aria-label', v.displayName + ' — G마켓 비교 (새 창)');
        a.appendChild(el(doc, 'span', 'gmm-lbl-full', 'G마켓 비교 →'));
        a.appendChild(el(doc, 'span', 'gmm-lbl-short', 'G마켓 보기'));
        actions.appendChild(a);
        actions.classList.add('gmm-pair');
        actions.classList.remove('gmm-single');
        var couping = actions.querySelector('.tdg-go');
        if (couping) prepareCollapsibleLabel(couping, couping.getAttribute('data-gmm-short') || '쿠팡 보기');
        stats.paired++;
      } else {
        // 링크가 비었거나 enabled=false 인 슬롯 → 기존 쿠팡 버튼 1개만 풀폭 유지
        actions.classList.add('gmm-single');
        stats.single++;
      }
    }
    return stats;
  }

  /* ── 7. 데이터 로드 · 적용 ──────────────────────────────────────── */
  function slotMapOf(slots) {
    var map = {};
    var list = Array.isArray(slots) ? slots : [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].slot_id) map[list[i].slot_id] = list[i];
    }
    return map;
  }

  function applyData(doc, data) {
    doc = doc || global.document;
    if (!data || typeof data !== 'object') return { hotRendered: 0, compare: null };
    ensureStyles(doc);
    var slots = Array.isArray(data.slots) ? data.slots : [];
    var hotRoot = doc.querySelector('[data-gmm-hot-grid]');
    var hotCount = hotRoot ? renderHot(hotRoot, slots) : 0;

    var compareSlots = slots.slice();
    var isPreview = !!(doc.body && doc.body.getAttribute('data-gmm-preview') === '1');
    if (isPreview && Array.isArray(data.example_slots)) {
      compareSlots = compareSlots.concat(data.example_slots);
    }
    var compareRoot = doc.querySelector('[data-gmm-compare-grid]');
    var compareStats = compareRoot ? enhanceCompare(compareRoot, slotMapOf(compareSlots)) : null;

    var rootEl = doc.documentElement;
    if (rootEl) rootEl.setAttribute('data-gmm-ready', '1');
    return { hotRendered: hotCount, compare: compareStats };
  }

  function loadData(doc) {
    var inline = doc.getElementById('gmm-links-data');
    if (inline) {
      try {
        return Promise.resolve(JSON.parse(inline.textContent));
      } catch (e) {
        return Promise.reject(e);
      }
    }
    var src = doc.body && doc.body.getAttribute('data-gmm-src');
    if (!src || typeof fetch !== 'function') return Promise.resolve(null);
    return fetch(src, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error('gmm data ' + r.status);
      return r.json();
    });
  }

  function initFromDocument(doc) {
    doc = doc || global.document;
    ensureStyles(doc);
    return loadData(doc).then(function (data) {
      return applyData(doc, data);
    }).catch(function () {
      var rootEl = doc.documentElement;
      if (rootEl) rootEl.setAttribute('data-gmm-error', '1');
      return null;
    });
  }

  function boot() {
    var doc = global.document;
    if (!doc) return;
    if (doc.readyState === 'loading') {
      doc.addEventListener('DOMContentLoaded', function () { initFromDocument(doc); });
    } else {
      initFromDocument(doc);
    }
  }

  var api = {
    ALLOWED_PREFIX: ALLOWED_PREFIX,
    COMPARE_URL_PREFIX: COMPARE_URL_PREFIX,
    MAX_URL_LENGTH: MAX_URL_LENGTH,
    isSafeCuratorUrl: isSafeCuratorUrl,
    isSafeCompareUrl: isSafeCompareUrl,
    isDisplayable: isDisplayable,
    hasSafeLink: hasSafeLink,
    isRenderable: isRenderable,
    compareHotSlots: compareHotSlots,
    toPublicView: toPublicView,
    renderHot: renderHot,
    enhanceCompare: enhanceCompare,
    applyData: applyData,
    initFromDocument: initFromDocument
  };

  if (typeof module === 'object' && module.exports) module.exports = api;
  global.GMarketMultimall = api;
  boot();
})(typeof window !== 'undefined' ? window : this);
