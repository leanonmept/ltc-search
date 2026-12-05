/* 장기요양 검색 — 앱 로직
   데이터: data.js (build_db.py 생성) · 검색: 제목/출처/본문 가중치 + 구어체 동의어 확장 */
(function () {
  'use strict';

  var D = window.LTC_DATA;
  var entries = D.entries || [];
  var SRC_LABEL = {
    guide: '2026 이용안내', act: '노인장기요양보험법', decree: '시행령',
    rule: '시행규칙', notice: '제공기준·산정 고시', goods: '복지용구 고시'
  };
  var SRC_ORDER = { guide: 0, act: 1, decree: 2, rule: 3, notice: 4, goods: 5 };
  var TABS = [
    { id: 'all', label: '전체' },
    { id: 'guide', label: '2026 이용안내' },
    { id: 'law', label: '법·시행령·시행규칙' },
    { id: 'notice', label: '고시·산정기준' }
  ];
  var PAGE_SIZE = 30;

  var $ = function (s) { return document.querySelector(s); };
  var qInput = $('#q'), tabsEl = $('#tabs'), chipsEl = $('#chips'),
      countEl = $('#count'), resultsEl = $('#results'), emptyEl = $('#empty'), barEl = $('#bar'),
      introEl = $('#intro'), noteEl = $('#expandNote'), clearBtn = $('#clear'),
      resetBtn = $('#reset');

  /* ---------------- 정규화 ------------- */
  function norm(s) {
    return String(s || '').toLowerCase()
      .replace(/,/g, '')
      .replace(/[\u3000\s]+/g, '')
      .replace(/[·ㆍ・•]/g, '')
      .replace(/[()\[\]{}"'`'“”‘’<>《》]/g, '');
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function escRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function tokensOf(s) {
    return String(s || '').toLowerCase().replace(/[^0-9a-z가-힣]+/g, ' ').split(' ').filter(Boolean);
  }
  entries.forEach(function (e) {
    e._t = norm(e.title);
    e._b = norm(e.badge);
    e._x = norm(e.text);
    e._src = e.src;
    // 두 글자 이하 검색어는 낱말 단위로만 맞춘다 ("점수가" 안의 "수가" 같은 오탐 방지)
    e._ts = new Set(tokensOf(e.title));
    e._bs = new Set(tokensOf(e.badge));
    e._xs = new Set(tokensOf(e.text));
  });
  function hit(term, flat, set) {
    if (term.length <= 2) return set.has(term);
    return flat.indexOf(term) !== -1;
  }

  /* ---------------- 동의어 사전 ------------- */
  var SYN = D.synonyms || {};
  var SYN_NORM = {};
  Object.keys(SYN).forEach(function (k) { SYN_NORM[norm(k)] = SYN[k]; });

  function expand(query) {
    var raw = query.trim();
    var terms = raw.split(/\s+/).filter(Boolean);
    var out = [];
    var added = [];
    function push(t, why) {
      var n = norm(t);
      if (!n || n.length < 1) return;
      if (out.indexOf(n) === -1) { out.push(n); added.push({ term: t, why: why }); }
    }
    terms.forEach(function (t) { push(t, 'raw'); });
    // 조각 단위 동의어 (한 단어)
    terms.forEach(function (t) {
      var v = SYN_NORM[norm(t)];
      if (v) v.forEach(function (x) { push(x, 'syn'); });
    });
    // 문장 전체 동의어 ("엄마 돌봄")
    var whole = SYN_NORM[norm(raw)];
    if (whole) whole.forEach(function (x) { push(x, 'syn'); });
    // 사전 키가 질의 안에 들어 있는 경우 ("우리 엄마 돌봄 어떻게")
    Object.keys(SYN_NORM).forEach(function (k) {
      if (k.length >= 3 && norm(raw).indexOf(k) !== -1) {
        SYN_NORM[k].forEach(function (x) { push(x, 'syn'); });
      }
    });
    return { terms: out, added: added, rawTerms: terms.map(norm) };
  }

  /* ---------------- 검색 ------------- */
  function search(query, tab) {
    var ex = expand(query);
    if (!ex.terms.length) return { items: [], ex: ex };
    var rawSet = {};
    ex.rawTerms.forEach(function (t) { rawSet[t] = 1; });

    var scored = [];
    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      if (tab !== 'all' && e.tab !== tab) continue;
      var score = 0, hits = 0;
      for (var j = 0; j < ex.terms.length; j++) {
        var t = ex.terms[j], isRaw = !!rawSet[t], matched = false, w = 0;
        if (hit(t, e._t, e._ts)) { w += 12; matched = true; }
        if (hit(t, e._b, e._bs)) { w += 8; matched = true; }
        if (hit(t, e._x, e._xs)) { w += 3; matched = true; }
        if (!matched) continue;
        // 사용자가 실제로 쓴 말이 걸린 항목을 동의어만 걸린 항목보다 앞세운다
        if (isRaw) w = Math.round(w * 1.6) + 5;
        score += w;
        hits++;
      }
      if (!hits) continue;
      score -= SRC_ORDER[e.src] * 2;
      scored.push({ e: e, s: score, hits: hits });
    }
    scored.sort(function (a, b) {
      if (b.s !== a.s) return b.s - a.s;
      if (b.hits !== a.hits) return b.hits - a.hits;
      return SRC_ORDER[a.e.src] - SRC_ORDER[b.e.src];
    });
    return { items: scored.map(function (x) { return x.e; }), ex: ex };
  }

  /* ---------------- 하이라이트 / 스니펫 ------------- */
  function hiTerms(ex) {
    var list = ex.added.filter(function (a) { return a.why === 'raw'; }).map(function (a) { return a.term; })
      .concat(ex.added.filter(function (a) { return a.why === 'syn'; }).map(function (a) { return a.term; }));
    // 원문 질의어를 우선, 긴 것부터
    list = list.filter(function (v, i, arr) { return arr.indexOf(v) === i; });
    list.sort(function (a, b) { return b.length - a.length; });
    return list.slice(0, 12);
  }
  function highlight(text, terms) {
    var out = esc(text);
    if (!terms.length) return out;
    var re = new RegExp('(' + terms.map(escRe).join('|') + ')', 'gi');
    return out.replace(re, '<mark class="mark-t">$1</mark>');
  }
  function snippet(text, rawTerms) {
    var t = text.replace(/\n+/g, ' ').trim();
    var idx = -1;
    for (var i = 0; i < rawTerms.length; i++) {
      var p = t.toLowerCase().indexOf(rawTerms[i]);
      if (p !== -1 && (idx === -1 || p < idx)) idx = p;
    }
    if (idx <= 60) return t.slice(0, 260) + (t.length > 260 ? '…' : '');
    var start = idx - 50;
    return '…' + t.slice(start, start + 260) + (t.length > start + 260 ? '…' : '');
  }

  /* ------------ 표 렌더 ------------- */
  var TABLE_HEAD = 10;
  function renderTable(tbl) {
    var html = '<div class="tbl-wrap"><div class="tbl-title">' + esc(tbl.title) +
      (tbl.page ? ' <span style="font-weight:600;color:#8b95a6">· 이용안내 p.' + esc(tbl.page) + '</span>' : '') + '</div>';
    html += '<table><thead><tr>' + tbl.cols.map(function (c) { return '<th>' + esc(c) + '</th>'; }).join('') + '</tr></thead>';
    function rowHtml(r) {
      return '<tr>' + r.map(function (c, i) {
        return i === 0 ? '<th scope="row">' + esc(c) + '</th>' : '<td>' + esc(c) + '</td>';
      }).join('') + '</tr>';
    }
    var long = tbl.rows.length > TABLE_HEAD + 2;
    html += '<tbody>' + tbl.rows.slice(0, long ? TABLE_HEAD : tbl.rows.length).map(rowHtml).join('');
    if (long) {
      html += '<tr class="tr-more"><td colspan="' + tbl.cols.length + '">' +
        '<button class="tbl-more" type="button">표 전체 보기 · ' + tbl.rows.length + '행</button></td></tr>';
    }
    html += '</tbody>';
    if (long) html += '<tbody class="tb-rest" hidden>' + tbl.rows.slice(TABLE_HEAD).map(rowHtml).join('') + '</tbody>';
    html += '</table>';
    if (tbl.cols.length >= 5) html += '<p class="tbl-hint">← 표를 옆으로 밀면 나머지 열까지 볼 수 있습니다</p>';
    html += '</div>';
    if (tbl.note) html += '<p class="tbl-note">※ ' + esc(tbl.note) + '</p>';
    return html;
  }

  /* ---------------- 렌더 ------------- */
  var state = { q: '', tab: 'all', items: [], shown: PAGE_SIZE, ex: null };

  function renderTabs() {
    var counts = { all: entries.length, guide: 0, law: 0, notice: 0 };
    entries.forEach(function (e) { counts[e.tab] = (counts[e.tab] || 0) + 1; });
    tabsEl.innerHTML = TABS.map(function (t) {
      return '<button class="tab" role="tab" data-tab="' + t.id + '" aria-selected="' +
        (state.tab === t.id) + '">' + t.label + '<span class="n">' + counts[t.id] + '</span></button>';
    }).join('');
  }

  function renderChips() {
    chipsEl.innerHTML = (D.chips || []).map(function (c) {
      return '<button class="chip" type="button" data-q="' + esc((D.chipQueries || {})[c] || c) + '">' + esc(c) + '</button>';
    }).join('');
  }

  function cardHtml(e, ex) {
    var terms = hiTerms(ex);
    var cls = e.src === 'act' ? 'b-act' : e.src === 'decree' ? 'b-decree' : e.src === 'rule' ? 'b-rule'
      : e.src === 'notice' ? 'b-notice' : e.src === 'goods' ? 'b-goods' : 'b-guide';
    var snip = snippet(e.text, ex.rawTerms.filter(function (t) { return t.length > 1; }));
    var h = '<article class="card" data-id="' + esc(e.id) + '">';
    h += '<button class="card-head" type="button" aria-expanded="false">';
    h += '<span class="badge ' + cls + '">' + highlight(e.badge, terms) + '</span>';
    h += '<h2>' + highlight(e.title, terms) + '</h2>';
    h += '</button>';
    h += '<p class="snippet">' + highlight(snip, terms) + '</p>';
    h += '<div class="full" hidden>';
    if (e.tables && e.tables.length) {
      if (e.table_note) h += '<p class="tbl-note" style="margin-top:10px">' + esc(e.table_note) + '</p>';
      e.tables.forEach(function (id) {
        var t = (D.tables || {})[id];
        if (t) h += renderTable(t);
      });
      h += '<div class="fulltext" style="margin-top:6px">' + highlight(e.text, terms) + '</div>';
    } else {
      h += '<div class="fulltext">' + highlight(e.text, terms) + '</div>';
    }
    if (e.text.indexOf('[표 — 국가법령정보센터 원문 참조]') !== -1) {
      h += '<p class="img-note">표·서식이 이미지로 제공되는 조문입니다. 금액은 「2026 이용안내」 p.11~17의 수가표에서 확인하세요.</p>';
    }
    h += '<a class="src-link" href="' + esc(e.url) + '" target="_blank" rel="noopener">' +
      (e.src === 'guide' ? '이용안내 e-book 열기 ↗' : '국가법령정보센터 원문 열기 ↗') + '</a>';
    h += '</div>';
    h += '<div class="foot"><span class="hint">' + esc(SRC_LABEL[e.src] || '') + '</span>' +
      '<button class="toggle" type="button" aria-expanded="false">전문 보기<span class="chev">▾</span></button></div>';
    h += '</article>';
    return h;
  }

  function renderResults() {
    var total = state.items.length;
    if (!state.q) { countEl.textContent = ''; return; }
    var head = '<b>' + total + '</b>건';
    if (total > 0) head += ' · ' + Object.keys(state.items.reduce(function (m, e) { m[e.src] = 1; return m; }, {})).length + '곳 자료';
    countEl.innerHTML = head;
  }

  function renderExpandNote(ex) {
    if (!ex || !state.q) { noteEl.innerHTML = ''; return; }
    var syn = ex.added.filter(function (a) { return a.why === 'syn'; }).map(function (a) { return a.term; });
    syn = syn.filter(function (v, i, arr) { return arr.indexOf(v) === i; }).slice(0, 6);
    if (!syn.length) { noteEl.innerHTML = ''; return; }
    noteEl.innerHTML = '<div class="expand-note"><b>‘' + esc(state.q) + '’</b>을(를) ' +
      esc(syn.join(' · ')) + ' 로도 찾았습니다.</div>';
  }

  function renderList() {
    var items = state.items.slice(0, state.shown);
    var html = items.map(function (e) { return cardHtml(e, state.ex); }).join('');
    if (state.items.length > state.shown) {
      html += '<button class="chip" id="more" type="button" style="align-self:center;margin:6px 0 2px">더 보기 (+' +
        Math.min(PAGE_SIZE, state.items.length - state.shown) + ')</button>';
    }
    resultsEl.innerHTML = html;
    resultsEl.hidden = !items.length;
  }

  function renderEmpty() {
    if (!state.q) { emptyEl.hidden = true; return; }
    if (state.items.length) { emptyEl.hidden = true; return; }
    var sugs = ['월 한도액', '가족요양비', '주야간보호 수가', '복지용구 지팡이', '감산'];
    emptyEl.innerHTML = '<div class="big">🔍</div><h3>찾는 자료가 없습니다</h3>' +
      '<p>다른 말로 찾아보시거나, 아래 실무 검색어를 눌러 보세요.</p>' +
      '<div class="sugs">' + sugs.map(function (s) {
        return '<button class="chip" type="button" data-q="' + esc(s) + '">' + esc(s) + '</button>';
      }).join('') + '</div>';
    emptyEl.hidden = false;
  }

  var RECENT_KEY = 'ltc-search-recent-v1';
  function getRecent() {
    try { return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]').slice(0, 6); } catch (e) { return []; }
  }
  function addRecent(q) {
    q = q.trim();
    if (!q) return;
    var list = getRecent().filter(function (x) { return x !== q; });
    list.unshift(q);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 6))); } catch (e) {}
  }

  var QUICKS = [
    { badge: '이용안내 p.11', t: '등급별 월 한도액', q: '월 한도액' },
    { badge: '제공기준 고시 제79조', t: '가족요양비 월 240,450원', q: '가족요양비' },
    { badge: '이용안내 p.13', t: '주·야간보호 수가', q: '주야간보호 급여비용' },
    { badge: '이용안내 p.24', t: '복지용구 품목·한도', q: '지팡이' }
  ];

  function renderIntro() {
    if (state.q) { introEl.innerHTML = ''; return; }
    var recent = getRecent();
    var html = '';
    if (recent.length) {
      html += '<h2>최근 검색</h2><div class="recent">' + recent.map(function (r) {
        return '<button type="button" data-q="' + esc(r) + '">' + esc(r) + '</button>';
      }).join('') + '</div>';
    }
    html += '<h2>바로 찾기</h2><div class="quick">' + QUICKS.map(function (q) {
      return '<button type="button" data-q="' + esc(q.q) + '"><span class="q-badge">' + esc(q.badge) +
        '</span><span class="q-t">' + esc(q.t) + '</span></button>';
    }).join('') + '</div>';
    var cnt = {};
    entries.forEach(function (e) {
      if (e.id.indexOf('-byul-') !== -1) return;
      cnt[e.src] = (cnt[e.src] || 0) + 1;
    });
    html += '<h2>이 앱이 담은 자료</h2>' +
      '<p style="font-size:12px;line-height:1.7;color:#5d6675;margin:0 2px">' +
      '2026 장기요양급여 이용 안내 ' + (cnt.guide || 0) + '쪽 · 노인장기요양보험법 ' + (cnt.act || 0) +
      '개 조문 · 시행령 ' + (cnt.decree || 0) + '개 · 시행규칙 ' + (cnt.rule || 0) + '개 · ' +
      '장기요양급여 제공기준 및 급여비용 산정방법 등에 관한 고시 ' + (cnt.notice || 0) + '개 · ' +
      '복지용구 급여범위 고시 ' + (cnt.goods || 0) + '개를 조문·페이지 단위로 담았습니다.</p>';
    introEl.innerHTML = html;
    introEl.hidden = false;
  }

  /* ---------------- 흐름 ------------- */
  function run(push) {
    state.q = qInput.value.trim();
    clearBtn.hidden = !state.q;
    resetBtn.hidden = !state.q;
    barEl.hidden = !state.q;
    state.shown = PAGE_SIZE;
    if (!state.q) {
      state.items = []; state.ex = null;
      resultsEl.innerHTML = ''; resultsEl.hidden = true;
      emptyEl.hidden = true; countEl.textContent = ''; noteEl.innerHTML = '';
      renderIntro();
      return;
    }
    introEl.innerHTML = ''; introEl.hidden = true;
    var r = search(state.q, state.tab);
    state.items = r.items; state.ex = r.ex;
    renderResults();
    renderExpandNote(r.ex);
    renderList();
    renderEmpty();
    if (push) addRecent(state.q);
  }

  /* ---------------- 이벤트 ---------------- */
  var t = null;
  qInput.addEventListener('input', function () {
    clearTimeout(t);
    t = setTimeout(function () { run(false); }, 110);
  });
  qInput.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); qInput.blur(); run(true); }
  });
  clearBtn.addEventListener('click', function () {
    qInput.value = ''; qInput.focus(); run(false);
  });
  resetBtn.addEventListener('click', function () {
    qInput.value = ''; state.tab = 'all'; renderTabs(); run(false); qInput.focus();
  });

  function scrollTabIntoView() {
    var el = tabsEl.querySelector('.tab[aria-selected="true"]');
    if (el && el.scrollIntoView) {
      try { el.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (e) {}
    }
  }

  tabsEl.addEventListener('click', function (ev) {
    var b = ev.target.closest('.tab');
    if (!b) return;
    state.tab = b.dataset.tab;
    renderTabs();
    scrollTabIntoView();
    run(false);
  });

  document.addEventListener('click', function (ev) {
    // 검색어 버튼(칩·바로 찾기·최근 검색·빈 결과 제안)
    var q = ev.target.closest('[data-q]');
    if (q) {
      qInput.value = q.getAttribute('data-q');
      run(true);
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    var more = ev.target.closest('#more');
    if (more) { state.shown += PAGE_SIZE; renderList(); return; }
    var tbMore = ev.target.closest('.tbl-more');
    if (tbMore) {
      var wrap = tbMore.closest('.tbl-wrap');
      var rest = wrap.querySelector('.tb-rest');
      if (rest) { rest.hidden = false; }
      var mr = tbMore.closest('.tr-more');
      if (mr) mr.hidden = true;
      return;
    }
    var head = ev.target.closest('.card-head, .toggle');
    if (head) {
      var card = head.closest('.card');
      var open = card.classList.toggle('open');
      card.querySelector('.full').hidden = !open;
      card.querySelectorAll('[aria-expanded]').forEach(function (b) {
        b.setAttribute('aria-expanded', String(open));
      });
    }
  });

  /* ---------------- 시작 ---------------- */
  renderTabs();
  renderChips();
  renderIntro();

  // 딥링크 ?q=…&tab=…
  try {
    var sp = new URLSearchParams(location.search);
    if (sp.get('tab') && TABS.some(function (x) { return x.id === sp.get('tab'); })) {
      state.tab = sp.get('tab'); renderTabs();
    }
    if (sp.get('q')) { qInput.value = sp.get('q'); run(false); }
  } catch (e) {}

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () {});
    });
  }
})();
