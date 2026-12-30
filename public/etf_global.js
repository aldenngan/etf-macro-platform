/* =========================================================================
   港美 ETF 庫 / ETF 配置方案 / 全球主要經濟體 — 擴充模組
   依賴：Chart.js（全域 Chart）、app.js 廣播的 eam:recomputed / eam:tab 事件
   數據：data/etf_global_data.json（scripts/update_etf_global.py 每日生成）
   ========================================================================= */
(() => {
  'use strict';

  const S = {
    d: null,
    eng: null,               // 最新配置引擎輸出 {weights, capital, currency, monthlyCf, risk, peg}
    mktPref: 'mixed',
    ustMode: 'engine',
    model: null,
    rec: null,
    optMode: 'sharpe',
    rows: null,
    solve: null,
    client: null,
    overrides: {},           // `${sleeve}|${i}` -> ticker
    sort: { key: 'r1y', dir: -1 },
    mkt: 'all', cat: 'all', sub: 'all', q: '', liquid: true,
    charts: {},
    rendered: new Set(),
    byT: {},
  };

  const SLEEVE_ZH_FALLBACK = {
    us_eq: '美股核心', us_tech: '美股科技', intl_eq: '港股/國際股', ig_bond: '美元投資級債/中短國債',
    long_ust: '美國長債/TIPS', hy_multi: '高收益/多元收益', gold: '黃金/商品', reits: 'REITs/基建', cash: '現金/T-Bill',
  };
  const CAT_COLORS = {
    broad: '#0F1E32', region: '#0D9488', theme: '#2563EB', covered_call: '#9A7432',
    dividend_income: '#B45309', commodity: '#A67C37', ust_cash: '#64748B', structured: '#B42318', multi_asset: '#7C3AED',
  };
  const SIGNAL_CLASS = { '正面': 'badge-jade', '中性偏正': 'badge-navy', '中性': 'badge-gold', '中性偏負': 'badge-amber', '負面': 'badge-crimson' };

  // ---------------- 工具 ----------------
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  const pct = (v, d = 1, plus = false) => (isNum(v) ? `${plus && v > 0 ? '+' : ''}${v.toFixed(d)}%` : '沒有數據');
  const cls = v => (isNum(v) ? (v > 0 ? 'pos' : v < 0 ? 'neg' : '') : '');
  const median = arr => {
    const a = arr.filter(isNum).sort((x, y) => x - y);
    if (!a.length) return null;
    const m = Math.floor(a.length / 2);
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  };
  const peg = () => (S.eng && S.eng.peg) || 7.78;
  const advUsd = e => (isNum(e.adv) ? (e.ccy === 'HKD' ? e.adv / peg() : e.adv) : null);
  const fmtAdv = e => {
    const v = advUsd(e);
    if (!isNum(v)) return '沒有數據';
    if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
    if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
    return `$${(v / 1e3).toFixed(0)}K`;
  };
  const tkr = t => t.replace('.HK', '');
  const sleeveZh = k => {
    const m = window.EAM_STATE && window.EAM_STATE.data && window.EAM_STATE.data.asset_meta;
    return (m && m[k] && m[k].name) || SLEEVE_ZH_FALLBACK[k] || k;
  };
  const money = (v) => {
    if (!isNum(v)) return '沒有數據';
    const ccy = (S.eng && S.eng.currency) || 'HKD';
    return `${ccy === 'HKD' ? 'HK$' : 'US$'}${Math.round(v).toLocaleString('en-US')}`;
  };
  const etfFlags = e => {
    const f = [];
    if (e.cat === 'structured') {
      f.push('<span class="etf-flag flag-crimson" title="槓桿／反向／單一股票／期權收益／緩衝型等結構性產品，屬 SFC 定義的複雜產品，只適合短線或熟悉產品機制的投資者">複雜產品</span>');
      if (isNum(e.lev)) f.push(`<span class="etf-flag flag-crimson" title="每日重設的目標倍數">${e.lev > 0 ? '' : '反向 '}${Math.abs(e.lev)}x</span>`);
    }
    if (e.cat === 'covered_call') f.push('<span class="etf-flag flag-amber" title="備兌認購期權策略，上行潛力受限，派息可能包含資本">備兌</span>');
    if (e.fut) f.push('<span class="etf-flag flag-crimson" title="期貨基礎，存在展期成本，屬複雜產品">期貨</span>');
    if (e.va) f.push('<span class="etf-flag flag-crimson" title="虛擬資產 ETF，只限專業投資者/需符合SFC虛擬資產要求">虛擬資產</span>');
    if (e.sub === '貨幣市場' && !(e.yld > 0)) f.push('<span class="etf-flag" title="累積型：不派息，回報反映於價格">累積型</span>');
    if (e.yld_note) f.push(`<span class="etf-flag ${e.yld == null ? 'flag-crimson' : ''}" title="${esc(e.yld_note)}">${e.yld == null ? '派息待核' : '派息估算'}</span>`);
    if (e.stale) f.push('<span class="etf-flag" title="本次未能更新，顯示上次數據">舊數據</span>');
    if (e.last_trade && e.last_trade === e.date && (Date.now() - new Date(e.date)) / 864e5 > 6) f.push(`<span class="etf-flag flag-amber" title="多日沒有成交，價格為 ${esc(e.last_trade)} 最近一次成交價">成交疏落</span>`);
    if (isNum(e.yld_special) && e.yld_special > 0) f.push(`<span class="etf-flag" title="過去 12 個月另有特別分派，相當於 ${e.yld_special.toFixed(1)}%，不計入派息率及現金流">特別分派</span>`);
    return f.join('');
  };

  function destroyChart(id) {
    if (S.charts[id]) { S.charts[id].destroy(); delete S.charts[id]; }
  }
  function makeChart(id, cfg) {
    destroyChart(id);
    const el = $(id);
    if (!el || typeof Chart === 'undefined') return null;
    S.charts[id] = new Chart(el.getContext('2d'), cfg);
    return S.charts[id];
  }
  const baseFont = { family: "'Inter','Noto Sans TC',sans-serif", size: 11 };

  // =========================================================================
  // ETF 配置建議引擎（客戶資料 × 12 個月宏觀主題 × 最大夏普 × 壓力情景）
  // =========================================================================
  const LADDER = { US: ['IBTH', 'IBTI', 'IBTJ', 'IBTK'], HK: ['3436.HK', '3450.HK'] };
  const MIXED_HK_BLOCKS = new Set(['hk_cn', 'gold', 'cash']);
  const SAT_BLOCKS = new Set(['us_ai', 'kr_tw', 'hk_cn', 'in', 'jp', 'eu_def', 'energy', 'reits', 'other_eq']);
  const CORE_CAP = { 3: 0.40, 4: 0.45, 5: 0.45 };
  const GROUP_COLORS = { '防守': '#64748B', '收益': '#B45309', '增長': '#0F1E32', '對沖': '#A67C37' };
  const STANCE_CLASS = { '超配': 'badge-jade', '標配': 'badge-gold', '低配': 'badge-crimson' };
  // 長歷史代理 ETF（用於回填較新 ETF 的歷史及計算協方差）
  const PROXY = {
    cash: ['BIL'], ust_short: ['SHY'], ig_credit: ['VCIT'], ust_long: ['TLT'], hy: ['HYG'], eq_income: ['SCHD'],
    us_core: ['SPY'], us_ai: ['QQQ'], kr_tw: ['EWY', 'EWT'], hk_cn: ['2800.HK'], in: ['INDA'], jp: ['DXJ'],
    eu_def: ['VGK'], gold: ['GLD'], energy: ['XLE'], reits: ['VNQ'], other_eq: ['ACWI'],
  };
  // 配置部分 → 50 年資產類別（供分頁 04 / 05 使用）
  const BLOCK_TO_ASSET = {
    cash: { cash: 1 }, ust_short: { cash: 0.4, ig_bond: 0.6 }, ig_credit: { ig_bond: 1 }, ust_long: { long_ust: 1 },
    hy: { hy_multi: 1 }, eq_income: { us_eq: 0.65, hy_multi: 0.35 }, us_core: { us_eq: 1 }, us_ai: { us_tech: 1 },
    kr_tw: { us_tech: 0.5, intl_eq: 0.5 }, hk_cn: { intl_eq: 1 }, in: { intl_eq: 1 }, jp: { intl_eq: 1 }, eu_def: { intl_eq: 1 },
    gold: { gold: 1 }, energy: { us_eq: 0.6, gold: 0.4 }, reits: { reits: 1 }, other_eq: { intl_eq: 0.6, us_eq: 0.4 },
  };
  const MODE_NAME = { sharpe: '最大夏普比率', target: '達成目標回報・最低風險', income: '收息優先', manual: '手動調整' };

  function readClient() {
    const num = (id, d) => { const v = parseFloat(String($(id).value).replace(/[,\s]/g, '')); return isNum(v) ? v : d; };
    const segVal = id => { const b = $(id).querySelector('button.active'); return b ? b.dataset.v : null; };
    const target = num('ef-target', 6), maxDd = Math.max(1, num('ef-maxdd', 20));
    const rk = deriveRisk(target, maxDd);
    return {
      capital: Math.max(0, num('ef-capital', 0)),
      ccy: segVal('ef-ccy') || 'HKD',
      target,
      maxDd,
      cf: Math.max(0, num('ef-cf', 0)),
      risk: rk.risk,
      needRisk: rk.need,
      residency: ($('ef-tax') && $('ef-tax').value) || 'HK',
      horizon: num('ef-horizon', 4),
    };
  }

  const RISK_NAMES = { 1: 'R1 極低風險（保本）', 2: 'R2 低風險（穩健）', 3: 'R3 中度風險（平衡）', 4: 'R4 中高風險（進取）', 5: 'R5 高風險（積極）' };
  function deriveRisk(target, maxDd) {
    // 承受能力：以可承受回撤判斷；回報需要：以目標回報判斷（對應研究部 12 個月預期回報水平）
    const byDd = maxDd <= 6 ? 1 : maxDd <= 12 ? 2 : maxDd <= 20 ? 3 : maxDd <= 28 ? 4 : 5;
    const byRet = target <= 4.5 ? 1 : target <= 5.5 ? 2 : target <= 7 ? 3 : target <= 8.5 ? 4 : 5;
    return { risk: byDd, need: byRet };
  }

  // ---- 稅務：按稅務居民身份估算 ETF 派息預扣稅／股息稅 ----
  const TREASURY_IRD = new Set(['BIL', 'SGOV', 'SHV', 'TBIL', 'USFR', 'TFLO', 'SHY', 'VGSH', 'SCHO', 'IEI', 'VGIT', 'IEF', 'GOVT', 'TLH', 'TLT', 'VGLT', 'EDV', 'ZROZ', 'TIP', 'SCHP', 'STIP', 'VTIP', 'IBTH', 'IBTI', 'IBTJ', 'IBTK', 'IBTL', 'IBTM', 'IBTO']);
  const IRD_SHARE = { MBB: 0.98, AGG: 0.92, BND: 0.92, VCIT: 0.9, LQD: 0.9, VCLT: 0.9, HYG: 0.75, JNK: 0.75 };
  const RES = {
    HK: { zh: '香港稅務居民', usDiv: 30, local: 0, note: '香港不徵收股息稅；美國與香港沒有全面性稅務協定，美國上市 ETF 的股息一般預扣 30%。' },
    CN: { zh: '中國內地稅務居民', usDiv: 10, local: 20, note: '中美稅務協定股息預扣 10%（需 W-8BEN 申報協定優惠）；境外股息屬「利息、股息、紅利所得」，按 20% 繳納個人所得稅，可抵免已在境外繳納的稅款。' },
    SG: { zh: '新加坡稅務居民', usDiv: 30, local: 0, note: '新加坡個人不就境外股息徵稅；美國上市 ETF 股息預扣 30%。' },
    MO: { zh: '澳門稅務居民', usDiv: 30, local: 0, note: '澳門不就個人股息徵稅；美國上市 ETF 股息預扣 30%。' },
    TW: { zh: '台灣稅務居民', usDiv: 30, local: 0, note: '美國上市 ETF 股息預扣 30%；台灣個人海外所得每年超過新台幣 100 萬元須計入最低稅負制（未計入本頁估算）。' },
    US: { zh: '美國人士', usDiv: 0, local: null, note: '美國上市 ETF 不預扣，但須按美國個人稅率申報（合資格股息 0–20% 加 3.8% NIIT）。香港上市 ETF 屬 PFIC（被動外國投資公司），稅務處理極不利，一般應避免持有。' },
    OT: { zh: '其他地區', usDiv: 30, local: 0, note: '假設與美國沒有股息稅協定：美國上市 ETF 股息預扣 30%；本地稅項請自行核實。' },
  };
  function taxInfo(e, res) {
    const R = RES[res] || RES.HK;
    if (!e) return { rate: 0, exempt: 0, note: '' };
    if (res === 'US') {
      return e.m === 'HK'
        ? { rate: 0, exempt: 0, pfic: true, label: 'PFIC', note: '香港上市基金對美國人士屬 PFIC，須按 PFIC 規則申報，稅務成本可遠高於美國上市同類 ETF' }
        : { rate: 0, exempt: 0, label: '申報', note: '不預扣，須按美國個人稅率申報' };
    }
    if (e.m === 'US') {
      const ex = TREASURY_IRD.has(e.t) ? 0.98 : (IRD_SHARE[e.t] || 0);
      const us = R.usDiv * (1 - ex);
      const total = R.local ? Math.max(R.local, us) : us; // 內地：境外已繳稅可抵免，總稅負約為兩者較高者
      return { rate: total, exempt: ex, us, label: ex > 0.5 ? '大部分豁免' : total > 0 ? `${total.toFixed(0)}%` : '0%',
        note: ex > 0 ? `約 ${(ex * 100).toFixed(0)}% 派息屬「利息相關股息」，非美國人士可豁免美國預扣稅（以發行商每年公佈比例及託管行實際處理為準）` : '股息按美國非居民預扣稅率扣稅' };
    }
    // 香港上市
    const total = R.local || 0;
    return { rate: total, exempt: 0, label: total ? `${total}%` : '0%',
      note: total ? '境外股息按當地個人所得稅繳納' : '香港不徵收股息稅（基金層面如持有美股，相關預扣稅已反映於派息）' };
  }
  const atYld = (e, res) => (e && isNum(e.yld) ? e.yld * (1 - taxInfo(e, res).rate / 100) : null);

  function fmtInput(id) {
    const el = $(id);
    const v = parseFloat(String(el.value).replace(/[,\s]/g, ''));
    if (isNum(v)) el.value = Math.round(v).toLocaleString('en-US');
  }

  function updateFormHints() {
    const c = readClient();
    const sym = c.ccy === 'USD' ? 'US$' : 'HK$';
    const alt = c.ccy === 'USD' ? `約 HK$${(c.capital * peg() / 1e6).toFixed(2)} 百萬` : `約 US$${(c.capital / peg() / 1e6).toFixed(2)} 百萬`;
    $('ef-capital-hint').textContent = c.capital > 0 ? `${sym}${Math.round(c.capital).toLocaleString('en-US')}（${alt}）` : '';
    const R = RES[c.residency] || RES.HK;
    $('ef-tax-hint').textContent = R.note;
    $('ef-cf-hint').textContent = c.capital > 0 && c.cf > 0 ? `每年 ${sym}${Math.round(c.cf * 12).toLocaleString('en-US')}，約本金 ${(c.cf * 12 / c.capital * 100).toFixed(2)}%` : '';
    const gap = c.needRisk - c.risk;
    const msg = gap > 0
      ? `<div class="risk-warn">目標回報 ${c.target}% 一般需要 <strong>R${c.needRisk}</strong> 程度的風險，但可承受回撤 -${c.maxDd}% 只對應 <strong>R${c.risk}</strong>。配置會以回撤承受能力為準，預期回報或未能達標；如要達標，需提高可承受回撤或下調目標。</div>`
      : gap < 0
        ? `<div class="risk-ok">可承受回撤（R${c.risk}）高於達成目標所需（R${c.needRisk}），組合會優先以較低風險達到目標回報。</div>`
        : `<div class="risk-ok">目標回報與可承受回撤一致。</div>`;
    $('ef-risk-box').innerHTML = `<span class="risk-badge r${c.risk}">R${c.risk}</span><div><strong>${RISK_NAMES[c.risk]}</strong>
      <div class="etf-sub">回撤承受能力對應 R${c.risk} · 目標回報需要 R${c.needRisk} · 單一衛星倉位及產品風險上限按 R${c.risk} 設定</div>${msg}</div>`;
  }

  function blockEtfs(b, client) {
    let mkt = client.residency === 'US' ? 'US' : S.mktPref === 'mixed' ? (MIXED_HK_BLOCKS.has(b.key) ? 'HK' : 'US') : S.mktPref;
    let list = mkt === 'HK' ? b.etf_hk : b.etf_us;
    let note = '';
    if (!list || !list.length) { list = b.etf_us; mkt = 'US'; note = '港股暫無合適同類 ETF，改用美股上市產品'; }
    if (b.key === 'ust_short' && S.ustMode === 'ladder') list = LADDER[mkt] || list;
    if (b.key === 'eq_income') {
      const yreq = client.capital > 0 ? (client.cf * 12 / client.capital) * 100 : 0;
      if (yreq > 4.5 || S.optMode === 'income') list = mkt === 'HK' ? ['3419.HK', '3466.HK'] : ['JEPI', 'JEPQ'];
    }
    list = (list || []).filter(t => S.byT[t] && S.byT[t].ok !== false);
    return { list, note };
  }

  // ---- 歷史數列（回填） ----
  const NM = () => S.d.etf.months.length;
  function proxySeries(blockKey) {
    if (!S._proxyCache) S._proxyCache = {};
    if (S._proxyCache[blockKey]) return S._proxyCache[blockKey];
    const ps = (PROXY[blockKey] || ['SPY']).map(t => S.byT[t]).filter(Boolean);
    const out = [];
    for (let i = 0; i < NM(); i++) {
      const v = ps.map(e => e.mr && e.mr[i]).filter(isNum);
      out.push(v.length ? v.reduce((a, c) => a + c, 0) / v.length : 0);
    }
    S._proxyCache[blockKey] = out;
    return out;
  }
  function etfSeries(t, blockKey) {
    const e = S.byT[t];
    const px = proxySeries(blockKey);
    let filled = 0;
    const s = px.map((p, i) => { const v = e && e.mr && e.mr[i]; if (isNum(v)) return v; filled++; return p; });
    return { s, filled };
  }
  function covOf(series) {
    const k = series.length, n = series[0].length;
    const mu = series.map(s => s.reduce((a, c) => a + c, 0) / n);
    const C = Array.from({ length: k }, () => new Array(k).fill(0));
    for (let a = 0; a < k; a++) for (let b = a; b < k; b++) {
      let c = 0;
      for (let i = 0; i < n; i++) c += (series[a][i] - mu[a]) * (series[b][i] - mu[b]);
      C[a][b] = C[b][a] = (c / (n - 1)) * 12 / 1e4; // 年化（小數）
    }
    return C;
  }
  const quad = (w, C) => { let v = 0; for (let a = 0; a < w.length; a++) { if (!w[a]) continue; for (let b = 0; b < w.length; b++) v += w[a] * w[b] * C[a][b]; } return v; };

  function guessBlock(e) {
    const sub = e.sub || '';
    if (e.cat === 'ust_cash') {
      if (sub === '現金/T-Bill' || sub === '貨幣市場') return 'cash';
      if (sub === '長債 10年+' || sub === '通脹掛鈎 TIPS') return 'ust_long';
      if (sub === '中債 3-10年') return (e.dur || 0) >= 6 ? 'ust_long' : 'ust_short';
      return 'ust_short';
    }
    if (e.cat === 'dividend_income') {
      if (sub === '投資級債' || sub === '債券') return 'ig_credit';
      if (sub === '優先股/信貸') return 'hy';
      if (sub === 'REITs') return 'reits';
      return 'eq_income';
    }
    if (e.cat === 'covered_call') return e.sleeve === 'long_ust' ? 'ust_long' : 'eq_income';
    if (e.cat === 'commodity') return (sub === '黃金' || sub === '貴金屬') ? 'gold' : 'energy';
    if (e.cat === 'region') {
      if (sub === '日本') return 'jp';
      if (sub === '印度') return 'in';
      if (sub === '南韓' || sub === '台灣') return 'kr_tw';
      if (sub === '歐洲') return 'eu_def';
      if (sub === '中國' || (sub === '亞太' && /香港/.test(e.zh))) return 'hk_cn';
      return 'other_eq';
    }
    if (e.cat === 'broad') {
      if (e.sleeve === 'us_eq') return 'us_core';
      if (e.sleeve === 'us_tech') return 'us_ai';
      return e.m === 'HK' ? 'hk_cn' : 'other_eq';
    }
    if (e.cat === 'structured' || e.cat === 'multi_asset') return 'other_eq';
    // theme
    if (sub === '國防/基建') return 'eu_def';
    if (sub === '能源') return 'energy';
    if (sub === '中國科技') return 'hk_cn';
    if (e.sleeve === 'reits') return 'reits';
    if (sub === '能源轉型/核能') return 'energy';
    if (sub === '資源股') return e.sleeve === 'gold' ? 'gold' : 'energy';
    if (sub === '板塊') return e.t === 'XLE' ? 'energy' : e.t === 'XLRE' ? 'reits' : e.sleeve === 'us_tech' ? 'us_ai' : 'us_core';
    if (e.sleeve === 'us_tech') return 'us_ai';
    if (/半導體|亞洲科技/.test(sub)) return e.m === 'HK' && e.sleeve === 'intl_eq' ? 'kr_tw' : 'us_ai';
    if (e.m === 'HK') return 'hk_cn';
    if (e.m === 'US' && e.sleeve === 'us_eq') return 'us_core';
    return 'other_eq';
  }

  // ---- 優化（配置部分層面） ----
  function solve(model, client, mode) {
    const blocks = model.blocks.map(b => {
      const { list, note } = blockEtfs(b, client);
      const ys = list.map(t => atYld(S.byT[t], client.residency)).filter(isNum);
      const yld = ys.length ? ys.reduce((a, c) => a + c, 0) / ys.length : 0;
      return { ...b, list, note, yld, ok: !b.manual_only && b.min_risk <= client.risk && list.length > 0 };
    });
    const n = blocks.length;
    const idx = Object.fromEntries(blocks.map((b, i) => [b.key, i]));
    const caps = model.caps[String(client.risk)] || model.caps['3'];
    const hz = client.horizon < 1 ? 0.5 : client.horizon < 3 ? 0.8 : client.horizon > 5 ? 1.1 : 1.0;
    const satTotal = Math.min(0.6, (caps.satellite_total || 0) * hz);
    const yreq = client.capital > 0 ? (client.cf * 12 / client.capital) * 100 : 0;
    const cashBuffer = client.capital > 0 ? Math.min(0.25, (client.cf * 6) / client.capital) : 0;
    const rf = (model.blocks.find(b => b.key === 'cash') || {}).er12m || 4;

    // 協方差：每個配置部分 = 所選 ETF 的平均月度回報（以代理回填）
    const bSeries = blocks.map(b => {
      const ss = (b.list.length ? b.list : (PROXY[b.key] || [])).map(t => etfSeries(t, b.key).s);
      return ss.length ? ss[0].map((_, i) => ss.reduce((a, s) => a + s[i], 0) / ss.length) : proxySeries(b.key);
    });
    const C = covOf(bSeries);

    const lb = new Array(n).fill(0), ub = new Array(n).fill(0);
    blocks.forEach((b, i) => {
      if (!b.ok) return;
      let u = 1;
      if (SAT_BLOCKS.has(b.key)) u = (caps.single_growth || 0) * hz;
      else if (b.key === 'us_core') u = CORE_CAP[client.risk] || 0;
      else if (caps[b.key] !== undefined) u = caps[b.key];
      ub[i] = Math.max(0, Math.min(1, u));
    });
    lb[idx.cash] = Math.min(cashBuffer, ub[idx.cash]);

    const scen = model.constraint_scenarios || Object.keys(model.scenarios);
    const allScen = Object.keys(model.scenarios);
    const loss = w => Math.max(...scen.map(s => -blocks.reduce((a, b, i) => a + w[i] * (b.shock[s] ?? 0), 0)));
    const er = w => blocks.reduce((a, b, i) => a + w[i] * b.er12m, 0);
    const yl = w => blocks.reduce((a, b, i) => a + w[i] * b.yld, 0);
    const vol = w => Math.sqrt(Math.max(1e-12, quad(w, C))) * 100;
    const sharpe = w => (er(w) - rf) / vol(w);
    const hhi = w => w.reduce((a, x) => a + x * x, 0);
    const satSum = w => blocks.reduce((a, b, i) => a + (SAT_BLOCKS.has(b.key) ? w[i] : 0), 0);
    const feasible = w => loss(w) <= client.maxDd + 1e-9 && satSum(w) <= satTotal + 1e-9;

    function search(w, obj, extraOk, steps = [0.05, 0.02, 0.01, 0.005]) {
      w = w.slice();
      let cur = obj(w);
      for (const step of steps) {
        for (let iter = 0; iter < 500; iter++) {
          let best = null, bestV = cur;
          for (let i = 0; i < n; i++) {
            if (w[i] - step < lb[i] - 1e-9) continue;
            for (let j = 0; j < n; j++) {
              if (i === j || w[j] + step > ub[j] + 1e-9) continue;
              w[i] -= step; w[j] += step;
              if (feasible(w) && (!extraOk || extraOk(w))) {
                const v = obj(w);
                if (v > bestV + 1e-9) { bestV = v; best = [i, j]; }
              }
              w[i] += step; w[j] -= step;
            }
          }
          if (!best) break;
          w[best[0]] -= step; w[best[1]] += step; cur = bestV;
        }
      }
      return w;
    }

    let w0 = lb.slice();
    w0[idx.cash] += 1 - w0.reduce((a, c) => a + c, 0);
    const incomePen = w => 2.5 * Math.max(0, yreq - yl(w));
    const wMax = search(w0, w => er(w) - incomePen(w) - 1.5 * hhi(w));
    const erMax = er(wMax);
    const erNoIncome = yreq > 0 ? er(search(w0, w => er(w) - 1.5 * hhi(w))) : erMax;
    let w;
    const msr = () => {
      // 最大夏普（切線組合）：現金只保留 6 個月現金流緩衝，其餘全數投入風險資產，再在約束下最大化夏普比率
      const start = wMax.slice();
      const extra = start[idx.cash] - lb[idx.cash];
      if (extra > 0) { start[idx.cash] = lb[idx.cash]; start[idx.ust_short] += extra; }
      const ubCash = ub[idx.cash];
      ub[idx.cash] = lb[idx.cash];
      const out = search(start, ww => sharpe(ww) + 0.002 * er(ww));
      ub[idx.cash] = ubCash;
      return out;
    };
    if (mode === 'sharpe') {
      w = msr();
    } else if (mode === 'income') {
      w = search(wMax, ww => yl(ww) + 0.25 * er(ww) - 1.0 * hhi(ww));
    } else {
      w = wMax;
      if (erMax > client.target + 0.3) {
        const floor = client.target + 0.2;
        const yFloor = Math.min(yreq, yl(wMax)) - 0.02;
        w = search(wMax, ww => -loss(ww) - incomePen(ww) - 3 * hhi(ww), ww => er(ww) >= floor && yl(ww) >= yFloor);
      }
    }
    w = w.map(x => Math.round(x * 200) / 200);
    const diff = 1 - w.reduce((a, c) => a + c, 0);
    w[idx.cash] = Math.max(0, w[idx.cash] + diff);
    const wSharpe = mode === 'sharpe' ? w : msr();
    return { blocks, w, erMax, erNoIncome, yreq, cashBuffer, satTotal, rf, maxSharpe: sharpe(wSharpe), maxSharpeEr: er(wSharpe), maxSharpeVol: vol(wSharpe) };
  }

  function rowsFromSolve(res) {
    const rows = [];
    res.blocks.forEach((b, i) => {
      const bw = res.w[i];
      if (bw < 0.0049) return;
      const per = bw / b.list.length;
      b.list.forEach((t0, k) => {
        const t = S.overrides[`${b.key}|${k}`] || t0;
        if (S.byT[t]) rows.push({ block: b.key, t, w: per, key: `${b.key}|${k}` });
      });
    });
    return rows;
  }

  // ---- 組合指標（ETF 層面） ----
  function histStats(rets, months, rfRets) {
    const n = rets.length;
    if (n < 12) return null;
    let v = 1, peak = 1, mdd = 0, mddAt = 0, peakAt = 0, ddStart = 0;
    rets.forEach((r, i) => { v *= 1 + r / 100; if (v > peak) { peak = v; peakAt = i; } const d = v / peak - 1; if (d < mdd) { mdd = d; mddAt = i; ddStart = peakAt; } });
    const yrs = n / 12;
    const cagr = (Math.pow(v, 1 / yrs) - 1) * 100;
    const mu = rets.reduce((a, c) => a + c, 0) / n;
    const sd = Math.sqrt(rets.reduce((a, c) => a + (c - mu) ** 2, 0) / (n - 1)) * Math.sqrt(12);
    let rv = 1; rfRets.forEach(r => { rv *= 1 + r / 100; });
    const rfAnn = (Math.pow(rv, 1 / yrs) - 1) * 100;
    const down = rets.filter(r => r < 0);
    const dsd = down.length > 1 ? Math.sqrt(down.reduce((a, c) => a + c * c, 0) / n) * Math.sqrt(12) : null;
    return { cagr, vol: sd, mdd: mdd * 100, sharpe: sd > 0 ? (cagr - rfAnn) / sd : null, sortino: dsd ? (cagr - rfAnn) / dsd : null,
      calmar: mdd < 0 ? cagr / Math.abs(mdd * 100) : null, rfAnn, worstM: Math.min(...rets), bestM: Math.max(...rets),
      mddFrom: months[ddStart], mddTo: months[mddAt], years: yrs };
  }

  function longProxyStats(rows) {
    const st = window.EAM_STATE;
    if (!st || !st.data || !st.data.history) return null;
    const aw = assetWeights(rows);
    const h = st.data.history;
    const rets = h.months.map((_, i) => Object.entries(aw).reduce((a, [k, w]) => a + w * ((h.returns[k] || [])[i] || 0), 0) * 100);
    const cashR = h.months.map((_, i) => (h.returns.cash[i] || 0) * 100);
    const s = histStats(rets, h.months, cashR);
    if (s) s.from = h.months[0];
    return s;
  }

  function assetWeights(rows) {
    const aw = {};
    const tot = rows.reduce((a, r) => a + r.w, 0) || 1;
    rows.forEach(r => Object.entries(BLOCK_TO_ASSET[r.block] || { us_eq: 1 }).forEach(([k, f]) => { aw[k] = (aw[k] || 0) + (r.w / tot) * f; }));
    return aw;
  }

  function metrics(rows, client) {
    const model = S.model;
    const B = Object.fromEntries(model.blocks.map(b => [b.key, b]));
    const tot = rows.reduce((a, r) => a + r.w, 0) || 1;
    const W = rows.map(r => r.w / tot);
    const er = rows.reduce((a, r, i) => a + W[i] * B[r.block].er12m, 0);
    const res = (client && client.residency) || 'HK';
    const yldGross = rows.reduce((a, r, i) => a + W[i] * (S.byT[r.t].yld || 0), 0);
    const yld = rows.reduce((a, r, i) => a + W[i] * (atYld(S.byT[r.t], res) || 0), 0);
    const ser = rows.map(r => etfSeries(r.t, r.block));
    const C = covOf(ser.map(x => x.s));
    const vol = Math.sqrt(Math.max(1e-12, quad(W, C))) * 100;
    const rf = (B.cash || {}).er12m || 4;
    const scenLoss = Object.fromEntries(Object.keys(model.scenarios).map(s => [s, -rows.reduce((a, r, i) => a + W[i] * ((B[r.block].shock || {})[s] ?? 0), 0)]));
    const binding = model.constraint_scenarios || Object.keys(model.scenarios);
    const loss = Math.max(...binding.map(s => scenLoss[s]));
    const months = S.d.etf.months;
    const port = months.map((_, i) => ser.reduce((a, x, k) => a + W[k] * x.s[i], 0));
    const cashR = proxySeries('cash');
    const n = months.length;
    const h10 = histStats(port, months, cashR);
    const h5 = histStats(port.slice(n - 60), months.slice(n - 60), cashR.slice(n - 60));
    const h3 = histStats(port.slice(n - 36), months.slice(n - 36), cashR.slice(n - 36));
    const filledW = rows.reduce((a, r, i) => a + W[i] * ser[i].filled, 0) / n;
    const filled5 = rows.reduce((a, r, i) => a + W[i] * ser[i].s.slice(n - 60).filter((_, j) => !isNum(S.byT[r.t].mr[n - 60 + j])).length, 0) / 60;
    const satW = rows.reduce((a, r, i) => a + (SAT_BLOCKS.has(r.block) ? W[i] : 0), 0);
    // 實際 ETF 數據期間：所有持倉都有實際月度回報的最早月份（之後連續有數據）
    let realStart = 0;
    rows.forEach((r, i) => {
      if (!(W[i] > 0)) return;
      const mr = (S.byT[r.t] || {}).mr || [];
      let k = n;
      while (k > 0 && isNum(mr[k - 1])) k--;
      realStart = Math.max(realStart, k);
    });
    const hReal = n - realStart >= 12 ? histStats(port.slice(realStart), months.slice(realStart), cashR.slice(realStart)) : null;
    return { W, er, yld, yldGross, vol, sharpe: (er - rf) / vol, rf, scenLoss, binding, loss, port, h10, h5, h3, filledW, filled5, long: longProxyStats(rows), satW, realStart, hReal };
  }

  function backtestSeries(port, realStart) {
    const months = S.d.etf.months;
    const spy = S.byT.SPY, agg = S.byT.AGG;
    const lab = ['起點'], pc = [100], bc = [100];
    let pv = 100, bv = 100;
    port.forEach((r, i) => {
      pv *= 1 + r / 100;
      const b = spy && agg && isNum(spy.mr[i]) && isNum(agg.mr[i]) ? 0.6 * spy.mr[i] + 0.4 * agg.mr[i] : 0;
      bv *= 1 + b / 100;
      lab.push(months[i]); pc.push(+pv.toFixed(2)); bc.push(+bv.toFixed(2));
    });
    const rs = realStart || 0;
    const real = pc.map((v, k) => (k >= rs ? v : null));
    const proxy = rs > 0 ? pc.map((v, k) => (k <= rs ? v : null)) : null;
    return { lab, pc, bc, real, proxy };
  }

  function moneyC(v, ccy) {
    if (!isNum(v)) return '沒有數據';
    return `${ccy === 'USD' ? 'US$' : 'HK$'}${Math.round(v).toLocaleString('en-US')}`;
  }

  function recompute() {
    if (!S.d || !S.model) return;
    const client = readClient();
    S.client = client;
    if (S.optMode !== 'manual' || !S.rows) {
      const mode = S.optMode === 'manual' ? 'sharpe' : S.optMode;
      S.solve = solve(S.model, client, mode);
      S.rows = rowsFromSolve(S.solve);
    } else if (!S.solve) {
      S.solve = solve(S.model, client, 'sharpe');
    }
    renderPlan();
  }

  function renderThemePicks(rows, m, client) {
    const el = $('etf-theme-picks');
    if (!el) return;
    if (!PURITY) { loadPurity().then(() => { if (PURITY && PURITY.status === 'approved') renderThemePicks(rows, m, client); }); }
    const openSet = S.themeOpen || (S.themeOpen = new Set([0]));
    const held = new Set(rows.filter((r, i) => m.W[i] > 0).map(r => r.t));
    const live = g => g.etfs.filter(x => S.byT[x] && S.byT[x].ok !== false).length;
    const themes = (S.model.themes || []).filter(t => (t.picks || []).some(live));
    el.innerHTML = themes.map((t, ti) => {
      const tw = rows.reduce((a, r, i) => a + (t.blocks.includes(r.block) ? m.W[i] : 0), 0);
      const n = t.picks.reduce((a, g) => a + live(g), 0);
      return `<details class="tp-details" data-i="${ti}"${openSet.has(ti) ? ' open' : ''}><summary><strong>${esc(t.name)}</strong> <span class="badge badge-navy">${esc(t.stance)}</span> <span class="etf-sub">${n} 隻 ETF · 組合現有曝險 ${(tw * 100).toFixed(1)}%</span></summary>
        <div class="etf-sub tp-view">${esc(t.view)}</div>${t.picks.map(g => pickGroup(g, held, client.residency)).join('')}</details>`;
    }).join('') + ((S.model.other_sectors || []).length ? `<details class="tp-details" data-i="99"${openSet.has(99) ? ' open' : ''}><summary><strong>其他行業／主題</strong> <span class="badge">中性</span> <span class="etf-sub">研究部未有明確 12 個月觀點，供客戶按個人看法自選，宜作小比重衛星倉位</span></summary>${S.model.other_sectors.map(g => pickGroup(g, held, client.residency)).join('')}</details>` : '');
  }

  let PURITY = null;
  function loadPurity() {
    if (PURITY) return Promise.resolve(PURITY);
    return fetch('data/theme_purity.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : {})).catch(() => ({})).then(j => (PURITY = j));
  }
  function purityCell(gname, t) {
    if (!PURITY || PURITY.status !== 'approved') return null;
    const x = ((PURITY.groups || {})[gname] || {})[t];
    if (!x) return `<td class="num"><span class="na">沒有數據</span></td>`;
    const b = TB(x.full ? 'g' : 's', { src: x.full ? '發行商完整持股 × 已批核核心股名單' : 'Yahoo 頭 10 大持股 × 已批核核心股名單', date: PURITY.as_of || '', check: x.full ? `持股覆蓋 ${isNum(x.cov) ? x.cov.toFixed(0) : '?'}%` : '只計頭 10 大持股，實際純度可能更高', note: x.hits && x.hits.length ? `命中：${x.hits.join('、')}` : '持股中沒有名單股票' });
    return `<td class="num"><strong>${x.full ? '' : '≥'}${x.p.toFixed(0)}%</strong>${b}</td>`;
  }

  function pickGroup(g, held, res) {
    const pf = (PROFILES && PROFILES.profiles) || {};
    const showPur = PURITY && PURITY.status === 'approved';
    const list = g.etfs.map(t => S.byT[t]).filter(e => e && e.ok !== false);
    if (!list.length) return '';
    const showAll = (S.tpShowAll || (S.tpShowAll = new Set())).has(g.name);
    const SHOW = 3;
    return `<div class="tp-group${showAll ? ' show-all' : ''}" data-g="${esc(g.name)}"><div class="tp-title">${esc(g.name)}${g.note ? `<span class="etf-sub"> — ${esc(g.note)}</span>` : ''}</div>
      <div class="table-scroll"><table class="mini-table tp-table"><thead><tr><th>ETF</th>${showPur ? '<th class="num" title="ETF 持股中屬此主題核心股名單的權重合計">主題純度</th>' : ''}<th class="num">1年</th><th class="num">3年年化</th><th class="num">1年波幅</th><th class="num">1年最大回撤</th><th class="num">規模(US$)</th><th class="num">費用</th><th class="num">稅後派息</th><th class="num">日均成交(US$)</th><th></th></tr></thead><tbody>${list.map(e => {
        const p = pf[e.t] || {};
        const er = (isNum(p.er_official) ? p.er_official : isNum(p.net_er) ? p.net_er : p.er);
        const lowLiq = (advUsd(e) || 0) < 1e6;
        const young = e.inception && (Date.now() - new Date(e.inception + '-01')) / (365.25 * 864e5) < 1;
        const more = list.indexOf(e) >= SHOW && !held.has(e.t);
        return `<tr class="${lowLiq ? 'tp-low' : ''}${more ? ' tp-more' : ''}"><td><button type="button" class="btn-link tp-detail" data-t="${esc(e.t)}"><strong>${esc(tkr(e.t))}</strong></button> ${esc(e.zh)}${e.m === 'HK' ? ' <span class="badge badge-sm">港</span>' : ''}${young ? ' <span class="badge badge-sm badge-warn">新上市</span>' : ''}${lowLiq ? ' <span class="badge badge-sm badge-warn">流動性低</span>' : ''}</td>${showPur ? purityCell(g.name, e.t) : ''}
          <td class="num ${cls(e.r1y ?? e.r_si)}">${isNum(e.r1y) ? pct(e.r1y, 1, true) : isNum(e.r_si) ? `${pct(e.r_si, 1, true)}<div class="etf-sub">上市至今</div>` : '沒有數據'}</td><td class="num ${cls(e.r3y)}">${pct(e.r3y, 1, true)}</td><td class="num">${pct(e.vol1y, 0)}</td><td class="num neg">${pct(e.mdd1y, 0)}</td>
          <td class="num">${isNum(e.aum_usd) ? fmtUsdShort(e.aum_usd) : '沒有數據'}</td><td class="num">${isNum(er) ? er.toFixed(2) + '%' : '沒有數據'}</td>
          <td class="num">${isNum(e.yld) ? pct(atYld(e, res), 2) : '沒有數據'}</td><td class="num">${fmtAdv(e)}</td>
          <td>${held.has(e.t) ? '<span class="chk-ok">✓ 已在組合</span>' : `<button type="button" class="btn-link tp-add" data-t="${esc(e.t)}">＋ 加入 2%</button>`}</td></tr>`;
      }).join('')}</tbody></table></div>${list.length > SHOW ? `<button type="button" class="btn-link tp-more-btn">${showAll ? '只顯示頭 3 隻' : `顯示全部 ${list.length} 隻`}</button>` : ''}</div>`;
  }

  function taxTag(e, res) {
    const ti = taxInfo(e, res);
    const cls_ = ti.pfic ? 'tax-bad' : ti.rate >= 20 ? 'tax-bad' : ti.rate > 0 ? 'tax-mid' : 'tax-ok';
    const txt = ti.pfic ? '⚠ PFIC：美國人士不宜持有' : res === 'US' ? '美國稅：按個人稅率申報' : ti.rate > 0 ? `股息稅 ${ti.rate.toFixed(ti.rate % 1 ? 1 : 0)}%` : (e.yld > 0 ? '股息免稅' : '不派息');
    return `<span class="tax-tag ${cls_}" title="${esc(ti.note)}">${txt}${ti.exempt > 0 && !ti.pfic && res !== 'US' ? `（${(ti.exempt * 100).toFixed(0)}% 利息豁免）` : ''}</span>`;
  }

  // 稅務較佳替代：同一配置部分、同類資產、相近風險（派息率及存續期相若），但稅率明顯較低
  function taxAlternative(t, blockKey, res) {
    const e = S.byT[t];
    if (!e || res === 'US') return null;
    const tiCur = taxInfo(e, res);
    if (tiCur.rate < 10 || !isNum(e.yld) || e.yld <= 0) return null;
    const cur = atYld(e, res) || 0;
    let best = null;
    S.d.etf.etfs.forEach(c => {
      if (c.ok === false || c.t === t || c.cat !== e.cat || c.cat === 'structured' || guessBlock(c) !== blockKey) return;
      if ((advUsd(c) || 0) < 2e6 || !isNum(c.yld) || c.yld_note || /0DTE/.test(c.zh)) return;
      if (e.cat === 'ust_cash' && c.sub !== e.sub) return;
      if (isNum(e.dur) && isNum(c.dur) && Math.abs(e.dur - c.dur) > 2) return;
      if (c.yld > e.yld + 1.5 || c.yld < e.yld * 0.6) return;
      const ti = taxInfo(c, res);
      if (ti.rate > tiCur.rate - 10) return;
      const v = atYld(c, res);
      if (v > cur + 0.3 && (!best || v > best.v)) best = { c, v, saving: tiCur.rate - ti.rate };
    });
    return best;
  }
  function taxSuggestion(r, k, client) {
    const alt = taxAlternative(r.t, k, client.residency);
    if (!alt) return '';
    return `<div class="tax-alt">💡 稅務較佳同類：<strong>${esc(tkr(alt.c.t))}</strong> ${esc(alt.c.zh)}（稅率低 ${alt.saving.toFixed(0)} 個百分點，稅後派息 ${pct(alt.v, 2)} vs ${pct(atYld(S.byT[r.t], client.residency), 2)}）
      <button type="button" class="btn-link tax-swap" data-key="${esc(r.key)}" data-to="${esc(alt.c.t)}">採用</button></div>`;
  }

  function renderPlan() {
    if (!S.d || !S.model || !S.rows) return;
    const client = S.client || readClient();
    const res = S.solve;
    const rows = S.rows.filter(r => r.w > 0);
    const m = metrics(rows, client);
    const cap = client.capital;
    const ccy = client.ccy;
    const M = v => moneyC(v, ccy);
    const tot = rows.reduce((a, r) => a + r.w, 0);
    const annualInc = cap * m.yld / 100 * Math.min(1, tot);
    const P = (PROFILES && PROFILES.profiles) || {};
    let erW = 0, erCov = 0;
    rows.forEach((r, i) => { const p = P[r.t] || {}; const x = (isNum(p.er_official) ? p.er_official : isNum(p.net_er) ? p.net_er : p.er); if (isNum(x)) { erW += m.W[i] * x; erCov += m.W[i]; } });
    const fee = erCov > 0 ? erW / erCov : null;
    const usW = rows.reduce((a, r, i) => a + (S.byT[r.t].m === 'US' ? m.W[i] : 0), 0);
    const ccW = rows.reduce((a, r, i) => a + (S.byT[r.t].cat === 'covered_call' ? m.W[i] : 0), 0);
    const okRet = m.er >= client.target - 0.05;
    const okDd = m.loss <= client.maxDd + 0.05;
    const okCf = annualInc / 12 >= client.cf - 1;
    const okSum = Math.abs(tot - 1) < 0.0015;
    const riskName = { 1: 'R1 保本', 2: 'R2 穩健', 3: 'R3 平衡', 4: 'R4 進取', 5: 'R5 積極' }[client.risk];
    const B = Object.fromEntries(S.model.blocks.map(b => [b.key, b]));
    const ineligible = rows.filter(r => B[r.block].min_risk > client.risk);

    $('etf-plan-sub').textContent = `${MODE_NAME[S.optMode]} · 客戶 ${riskName} · 本金 ${M(cap)} · 目標年回報 ${client.target}% · 可承受回撤 -${client.maxDd}% · 每月現金流 ${M(client.cf)} · 研究觀點 ${S.model.as_of}`;
    $('etf-plan-count').textContent = `${rows.length} 隻 ETF`;
    document.querySelectorAll('#etf-opt-mode button').forEach(b => b.classList.toggle('active', b.dataset.v === S.optMode));

    const grp = {};
    rows.forEach((r, i) => { const g = B[r.block].group; grp[g] = (grp[g] || 0) + m.W[i]; });
    const advice = [];
    if (!okSum) advice.push(`權重合計 ${(tot * 100).toFixed(1)}%，未等於 100%。請按「權重正規化至 100%」或自行調整；以下指標已按現有權重比例計算。`);
    if (ineligible.length) advice.push(`以下持倉的參考風險評級高於客戶 ${riskName}：${[...new Set(ineligible.map(r => B[r.block].zh))].join('、')}。如保留需記錄適當性理由。`);
    if (S.optMode === 'sharpe' && !okRet) {
      advice.push(`最大夏普組合追求每單位風險的最高回報，預期回報 ${m.er.toFixed(1)}% 低於目標 ${client.target}%。在相同限制下最高可達約 <strong>${res.erMax.toFixed(1)}%</strong>（夏普較低），可切換至「達成目標回報・最低風險」比較。`);
    } else if (!okRet && S.optMode !== 'manual') {
      const ddBinding = m.loss >= client.maxDd - 0.6;
      advice.push(ddBinding
        ? `在 ${riskName} 及可承受回撤 -${client.maxDd}% 的限制下，最高可達的預期 12 個月回報約 <strong>${res.erMax.toFixed(1)}%</strong>，低於目標 ${client.target}%。可考慮把目標調整至 ${res.erMax.toFixed(1)}% 左右、放寬可承受回撤或重新評估風險偏好。`
        : `受 ${riskName} 的產品風險及倉位上限${res.yreq > 0 ? '與收息要求' : ''}限制，最高預期 12 個月回報約 <strong>${res.erMax.toFixed(1)}%</strong>（目標 ${client.target}%）。如客戶可承受較高波動，需先更新 KYC 風險評級。`);
    }
    if (res.erNoIncome > res.erMax + 0.3 && S.optMode === 'target') advice.push(`每月現金流要求（年化約 ${res.yreq.toFixed(1)}% 本金）令組合偏重高息資產；若部分現金流由資本增值支付，預期回報可提升至約 <strong>${res.erNoIncome.toFixed(1)}%</strong>。`);
    if (!okCf && client.cf > 0) {
      const cashW = rows.reduce((a, r, i) => a + (r.block === 'cash' ? m.W[i] : 0), 0);
      const mm = (cashW * cap) / Math.max(1, client.cf - annualInc / 12);
      advice.push(`組合派息約每月 ${M(annualInc / 12)}，未完全覆蓋 ${M(client.cf)}。差額可先由現金部分支付（${mm > 60 ? '足夠支付逾 5 年差額' : `約可支付 ${Math.floor(mm)} 個月差額`}），其後於每年再平衡時提取資本增值；亦可切換「收息優先」比較。`);
    }
    $('etf-rec-summary').innerHTML = `
      <div class="rec-line">${Object.entries(grp).filter(([, v]) => v > 0.001).map(([g, v]) => `<span class="rec-chip" style="border-color:${GROUP_COLORS[g]}"><i style="background:${GROUP_COLORS[g]}"></i>${g} ${(v * 100).toFixed(1)}%</span>`).join('')}</div>
      <div class="rec-checks">
        <span class="${okRet ? 'chk-ok' : 'chk-bad'}">${okRet ? '✓' : '✗'} 預期 12 個月回報 ${m.er.toFixed(1)}%（目標 ${client.target}%）</span>
        <span class="${okDd ? 'chk-ok' : 'chk-bad'}">${okDd ? '✓' : '✗'} 最差壓力情景 -${m.loss.toFixed(1)}%（上限 -${client.maxDd}%）</span>
        <span class="${okCf ? 'chk-ok' : 'chk-warn'}">${okCf ? '✓' : '!'} 稅後預估月派息 ${M(annualInc / 12)}（需要 ${M(client.cf)}）</span>
        <span class="chk-ok">預期夏普比率 ${m.sharpe.toFixed(2)}${S.optMode !== 'sharpe' ? `（最大夏普組合 ${res.maxSharpe.toFixed(2)}）` : ''}</span>
      </div>
      ${advice.map(a => `<div class="rec-advice">${a}</div>`).join('')}`;

    $('etf-plan-kpis').innerHTML = [
      kpi('預期 12 個月回報', pct(m.er, 1) + tModel('各資產類別 12 個月預期回報按權重加權；預期波幅以過去 10 年月度回報計算（較新 ETF 以同類代理回填）'), `預期波幅 ${pct(m.vol, 1)} · 無風險利率 ${pct(m.rf, 1)}`),
      kpi('預期夏普比率', m.sharpe.toFixed(2) + tModel('由預期回報及預期波幅推算'), `(預期回報 − 現金) ÷ 波幅`),
      kpi('最差壓力情景損失', `<span class="neg">-${m.loss.toFixed(1)}%</span>` + tModel('按研究部壓力情景假設的各資產衝擊幅度計算', '研究部壓力情景假設'), `約 ${M(cap * m.loss / 100)}`),
      kpi('稅後派息率', pct(m.yld, 2) + (() => { const ws = rows.map((r, i) => [m.W[i], S.byT[r.t] || {}]).filter(([w]) => w > 0); const gW = ws.reduce((a, [w, e]) => a + (/核對|官網/.test(e.yld_src || '') ? w : 0), 0); const tot = ws.reduce((a, [w]) => a + w, 0) || 1; return TB(gW / tot >= 0.8 ? 'g' : 's', { src: '各 ETF 過去 12 個月派息（Yahoo；iShares 產品與官網核對）× 稅率', check: `${(gW / tot * 100).toFixed(0)}% 權重的派息率已與發行商官網核對` }); })(), `稅前 ${pct(m.yldGross, 2)} · 稅後年派息 ${M(annualInc)} · 稅務損耗每年約 ${M(cap * (m.yldGross - m.yld) / 100)}${(() => { const nd = rows.filter((r, i) => m.W[i] > 0 && !isNum((S.byT[r.t] || {}).yld) && (S.byT[r.t] || {}).freq !== '不派息'); return nd.length ? `<div class="chk-warn">⚠ ${nd.map(r => esc(tkr(r.t))).join('、')} 沒有可核實的派息數據，未計入派息及現金流</div>` : ''; })()}`),
      kpi('加權總開支比率', isNum(fee) ? `${fee.toFixed(2)}%` : '沒有數據', isNum(fee) ? `每年約 ${M(cap * fee / 100)}${erCov < 0.98 ? `（覆蓋 ${(erCov * 100).toFixed(0)}%）` : ''}` : '載入基金資料後顯示'),
      kpi('美股上市 / 備兌佔比', `${pct(usW * 100, 0)} / ${pct(ccW * 100, 0)}`, `衛星倉位 ${(m.satW * 100).toFixed(1)}%（建議上限 ${(res.satTotal * 100).toFixed(0)}%）`),
    ].join('');

    // 歷史表現表
    const hRow = (lbl, s, note) => s ? `<tr><th>${lbl}</th><td class="num ${cls(s.cagr)}">${pct(s.cagr, 2, true)}</td><td class="num">${pct(s.vol, 2)}</td>
      <td class="num neg">${pct(s.mdd, 1)}</td><td class="num">${s.mddFrom || ''} → ${s.mddTo || ''}</td><td class="num"><strong>${isNum(s.sharpe) ? s.sharpe.toFixed(2) : '沒有數據'}</strong></td>
      <td class="num">${isNum(s.sortino) ? s.sortino.toFixed(2) : '沒有數據'}</td><td class="num">${isNum(s.calmar) ? s.calmar.toFixed(2) : '沒有數據'}</td><td class="num neg">${pct(s.worstM, 1)}</td><td class="etf-sub">${note}</td></tr>` : '';
    const nM = S.d.etf.months.length;
    const isReal = len => nM - len >= m.realStart;
    const realFrom = S.d.etf.months[m.realStart];
    const realBadge = TB('s', { src: '各 ETF 經調整月度總回報（Yahoo Finance）', check: '全部為實際 ETF 價格，未用代理' });
    const proxyBadge = note => TB('p', { src: '同類代理 ETF／資產類別指數', note });
    const grpRow = (t, sub) => `<tr class="hist-grp"><th colspan="10">${t}<span class="etf-sub">${sub}</span></th></tr>`;
    const realRows = [
      m.hReal ? hRow(`實際數據全期（${realFrom} 起，${m.hReal.years.toFixed(1)} 年）${realBadge}`, m.hReal, '全部持倉均有實際價格') : '',
      isReal(36) ? hRow(`過去 3 年${realBadge}`, m.h3, '') : '',
      isReal(60) ? hRow(`過去 5 年${realBadge}`, m.h5, '') : '',
      isReal(120) ? hRow(`過去 10 年${realBadge}`, m.h10, '') : '',
    ].join('');
    const proxyRows = [
      !isReal(36) ? hRow(`過去 3 年${proxyBadge('部分持倉上市未滿 3 年')}`, m.h3, '部分期間以同類代理 ETF 回填') : '',
      !isReal(60) ? hRow(`過去 5 年${proxyBadge('部分持倉上市未滿 5 年')}`, m.h5, `${(m.filled5 * 100).toFixed(0)}% 數據以同類代理 ETF 回填`) : '',
      !isReal(120) ? hRow(`過去 10 年${proxyBadge('部分持倉上市未滿 10 年')}`, m.h10, `${(m.filledW * 100).toFixed(0)}% 數據以同類代理 ETF 回填`) : '',
      hRow(`${m.long ? m.long.from.slice(0, 4) : '1975'} 年至今（資產類別代理）${proxyBadge('以 9 大資產類別指數近似組合')}`, m.long, '以 9 大資產類別 50 年數據近似，詳見分頁 05'),
    ].join('');
    $('etf-hist-table').innerHTML = `<thead><tr><th>期間（每月再平衡）</th><th class="num">年化回報</th><th class="num">年化波幅</th><th class="num">最大回撤</th><th class="num">回撤區間</th><th class="num">夏普比率</th><th class="num">Sortino</th><th class="num">Calmar</th><th class="num">最差單月</th><th>備註</th></tr></thead><tbody>
      ${realRows ? grpRow('實際 ETF 數據', '　只計全部持倉都有實際價格的期間') + realRows : grpRow('實際 ETF 數據', '　部分持倉上市未滿 12 個月，未有足夠實際數據')}
      ${grpRow('代理延伸（只供參考）', '　ETF 上市前的期間以同類代理 ETF 或資產類別指數回填，並非實際表現')}
      ${proxyRows}
    </tbody>`;

    // 主表
    const byBlock = {};
    rows.forEach((r, i) => { (byBlock[r.block] = byBlock[r.block] || []).push({ ...r, Wn: m.W[i] }); });
    const econName = c => { const e = (S.d.global.economies || []).find(x => x.code === c); return e ? `${e.flag || ''}${e.zh}` : c; };
    const order = S.model.blocks.map(b => b.key);
    const editable = !!S.editMode;
    const card = $('etf-plan-card');
    if (card) card.classList.toggle('is-editing', editable);
    document.querySelectorAll('#etf-edit-mode button').forEach(b => b.classList.toggle('active', (b.dataset.v === 'edit') === editable));
    const body = order.filter(k => byBlock[k]).map(k => {
      const b = B[k];
      const rs = byBlock[k];
      const bw = rs.reduce((a, r) => a + r.w, 0);
      const etfCells = rs.map(r => {
        const e = S.byT[r.t];
        if (!editable) {
          return `<div class="etf-pick etf-pick-view"><div><a href="#" class="detail-link" data-detail="${esc(r.t)}"><strong>${esc(tkr(r.t))}</strong></a> ${esc(e.zh)}${e.m === 'HK' ? '（港）' : ''} ${etfFlags(e)}</div>
            <span class="etf-sub">${(r.w * 100).toFixed(1)}% · ${M(cap * r.w)} · 稅後派息 ${pct(atYld(e, client.residency), 2)}</span> ${taxTag(e, client.residency)}</div>`;
        }
        const opts = candidatesForBlock(k, r.t).map(c => `<option value="${esc(c.t)}" ${c.t === r.t ? 'selected' : ''}>${esc(tkr(c.t))} ${esc(c.zh)}${c.m === 'HK' ? '（港）' : ''}</option>`).join('');
        return `<div class="etf-pick"><div class="pick-row"><select class="etf-swap" data-key="${esc(r.key)}">${opts}</select>
          ${editable ? `<input class="w-input" type="number" min="0" max="100" step="0.5" value="${(r.w * 100).toFixed(1)}" data-key="${esc(r.key)}" aria-label="權重 %"/><span class="w-unit">%</span><button type="button" class="w-del" data-key="${esc(r.key)}" title="移除">✕</button>` : ''}</div>
          <span class="etf-sub">${M(cap * r.w)} · 派息 ${pct(e.yld, 2)} → 稅後 ${pct(atYld(e, client.residency), 2)} · 1年 ${pct(e.r1y, 1, true)} ${etfFlags(e)} <a href="#" class="detail-link" data-detail="${esc(r.t)}">詳細 ›</a></span>
          ${taxTag(e, client.residency)}${taxSuggestion(r, k, client)}</div>`;
      }).join('');
      const yb = rs.reduce((a, r) => a + r.w * (atYld(S.byT[r.t], client.residency) || 0), 0) / Math.max(1e-9, bw);
      return `<tr>
        <td><span class="dot-swatch" style="background:${GROUP_COLORS[b.group]}"></span><strong>${esc(b.zh)}</strong><div class="etf-sub">${esc(b.group)} · ${esc(b.theme)}${b.min_risk > client.risk ? ` · <span class="neg">需 R${b.min_risk}</span>` : ''}</div></td>
        <td><span class="badge ${STANCE_CLASS[b.stance] || 'badge-gold'}">${esc(b.stance)}</span></td>
        <td class="num"><strong>${(bw * 100).toFixed(1)}%</strong></td>
        <td class="num">${M(cap * bw)}</td>
        <td>${etfCells}</td>
        <td class="num">${pct(b.er12m, 1)}</td>
        <td class="num">${pct(yb, 2)}</td>
        <td class="num">${M(cap * bw * yb / 100)}</td>
        <td class="why-cell">${editable ? esc(b.why) : `<details class="why-fold"><summary>查看理由</summary>${esc(b.why)}</details>`}<div class="econ-chips">${(b.economies || []).map(c => `<a href="#" class="econ-chip" data-econ="${c}">${esc(econName(c))}</a>`).join('')}</div></td>
      </tr>`;
    }).join('');
    $('etf-plan-body').innerHTML = body;
    $('etf-plan-foot').innerHTML = `<tr><td colspan="2"><strong>合計</strong></td><td class="num"><strong class="${okSum ? '' : 'neg'}">${(tot * 100).toFixed(1)}%</strong></td><td class="num"><strong>${M(cap * tot)}</strong></td><td></td>
      <td class="num"><strong>${pct(m.er, 1)}</strong></td><td class="num"><strong>${pct(m.yld, 2)}</strong></td><td class="num"><strong>${M(annualInc)}</strong></td><td></td></tr>`;

    // 壓力情景
    const sc = S.model.scenarios;
    $('etf-scen-table').innerHTML = `<thead><tr><th>情景</th><th class="num">估算損失</th><th class="num">金額</th><th>對比上限</th></tr></thead><tbody>${
      Object.entries(m.scenLoss).map(([k, v]) => `<tr><td>${esc(sc[k])}</td><td class="num ${v > 0 ? 'neg' : 'pos'}">${v > 0 ? '-' : '+'}${Math.abs(v).toFixed(1)}%</td><td class="num">${M(-cap * v / 100)}</td><td>${!m.binding.includes(k) ? '<span class="etf-sub">參考情景</span>' : v <= client.maxDd + 0.05 ? '<span class="chk-ok">✓ 在上限內</span>' : '<span class="chk-bad">✗ 超出</span>'}</td></tr>`).join('')}
      ${m.h10 ? `<tr><td>過去 10 年實際最大回撤（${m.h10.mddFrom} → ${m.h10.mddTo}）</td><td class="num neg">${pct(m.h10.mdd, 1)}</td><td class="num">${M(cap * m.h10.mdd / 100)}</td><td>${Math.abs(m.h10.mdd) <= client.maxDd ? '<span class="chk-ok">✓ 在上限內</span>' : '<span class="chk-warn">! 超出上限</span>'}</td></tr>` : ''}</tbody>`;

    // 主題
    const openSet = S.themeOpen || (S.themeOpen = new Set([0]));
    const held = new Set(rows.filter((r, i) => m.W[i] > 0).map(r => r.t));
    $('etf-theme-list').innerHTML = (S.model.themes || []).map(t => {
      const tw = rows.reduce((a, r, i) => a + (t.blocks.includes(r.block) ? m.W[i] : 0), 0);
      return `<div class="theme-row"><div class="theme-row-head"><strong>${esc(t.name)}</strong><span class="badge badge-navy">${esc(t.stance)}</span><span class="theme-w">組合曝險 ${(tw * 100).toFixed(1)}%</span></div><div class="etf-sub">${esc(t.view)}</div></div>`;
    }).join('');
    renderThemePicks(rows, m, client);
    renderLookthrough(rows, m);
    renderGoalSim(rows, m, client);

    // 圖表
    const blkKeys = order.filter(k => byBlock[k]);
    makeChart('etf-plan-mix-chart', {
      type: 'doughnut',
      data: { labels: blkKeys.map(k => B[k].zh), datasets: [{ data: blkKeys.map(k => +(byBlock[k].reduce((a, r) => a + r.Wn, 0) * 100).toFixed(1)), backgroundColor: blkKeys.map((k, i) => shade(GROUP_COLORS[B[k].group], i)), borderWidth: 1, borderColor: '#fff' }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '55%', plugins: { legend: { position: 'right', labels: { font: baseFont, boxWidth: 10 } }, tooltip: { callbacks: { label: c => `${c.label}: ${c.parsed}%` } } } },
    });
    const bt = backtestSeries(m.port, m.realStart);
    makeChart('etf-plan-bt-chart', {
      type: 'line',
      data: { labels: bt.lab, datasets: [
        { label: m.realStart > 0 ? `ETF 組合（實際數據，${S.d.etf.months[m.realStart]} 起）` : 'ETF 組合（實際數據）', data: bt.real, borderColor: '#9A7432', backgroundColor: 'rgba(154,116,50,0.08)', fill: true, pointRadius: 0, borderWidth: 2, tension: 0.15, spanGaps: false },
        ...(bt.proxy ? [{ label: 'ETF 組合（代理延伸，只供參考）', data: bt.proxy, borderColor: '#D97706', pointRadius: 0, borderWidth: 1.5, borderDash: [3, 3], tension: 0.15, spanGaps: false }] : []),
        { label: '60/40（SPY/AGG）', data: bt.bc, borderColor: '#64748B', pointRadius: 0, borderWidth: 1.5, borderDash: [5, 4], tension: 0.15 },
      ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, plugins: { legend: { labels: { font: baseFont, boxWidth: 12 } } }, scales: { x: { ticks: { font: baseFont, maxTicksLimit: 7 } }, y: { ticks: { font: baseFont } } } },
    });

    // 備註
    const notes = ['<strong>方法與披露：</strong>'];
    notes.push(`歷史回測：實際 ETF 數據期間為 ${S.d.etf.months[m.realStart]} 至 ${S.d.etf.months[S.d.etf.months.length - 1]}（全部持倉均有實際價格）；${m.realStart > 0 ? `${S.d.etf.months[0]} 至 ${S.d.etf.months[Math.max(0, m.realStart - 1)]} 部分持倉尚未上市，以同類代理 ETF 回填（圖中橙色虛線），` : ''}1975 年起一行以 9 大資產類別指數近似，均只供參考，並非組合實際表現。`);
    notes.push(`最大夏普比率組合：以研究部未來 12 個月預期回報（${esc(S.model.as_of)}，結合各經濟體展望及主題觀點）及過去 10 年月度回報協方差（較新 ETF 以同類代理回填），在風險評級上限、可承受回撤（三個壓力情景）、衛星倉位上限及 6 個月現金流緩衝的約束下，最大化 (預期回報 − 現金收益) ÷ 預期波幅。`);
    notes.push(`歷史指標為每月再平衡的模擬結果；夏普比率以同期 T-Bill（BIL）回報作無風險利率。${esc(S.model.note)}`);
    if (usW > 0) notes.push(`美股上市 ETF 佔 ${pct(usW * 100, 0)}：非美國人士持有美國資產超過 US$60,000 或須繳美國遺產稅，股息預扣稅一般為 30%；如有顧慮可選「港股優先」。`);
    if (ccW > 0) notes.push(`備兌策略佔 ${pct(ccW * 100, 0)}：高派息來自期權金，升市時上行受限，部分派息或從資本中支付。`);
    const missing = rows.filter(r => S.byT[r.t].yld == null);
    if (missing.length) notes.push(`${missing.map(r => tkr(r.t)).join('、')} 派息數據待核實，未計入預估派息。`);
    notes.push(`稅務估算按「${esc((RES[client.residency] || RES.HK).zh)}」：${esc((RES[client.residency] || RES.HK).note)} 美國債券 ETF 的利息豁免比例為估算，以發行商每年公佈的 QII／利息相關股息比例及託管行實際處理為準；本頁不構成稅務意見。`);
    notes.push('以上為投資建議參考，須配合客戶適當性評估、產品風險評級及銷售文件；過往表現不代表將來回報。');
    $('etf-plan-notes').innerHTML = notes.map((x, i) => (i === 0 ? x : `<div>• ${x}</div>`)).join('');

    renderClientNotes(rows, m, client, M);
    if (S.cmpActive) renderCompare();
    window.EAM_ETF_SUMMARY = { mode: MODE_NAME[S.optMode], n: rows.length, er: m.er, sharpe: m.sharpe, yld: m.yld, monthlyInc: annualInc / 12,
      mdd10: m.h10 ? m.h10.mdd : null, sharpe10: m.h10 ? m.h10.sharpe : null };
    pushToBacktest(rows, client);
  }

  // ---- 客戶須知：適合性、曝險、流動性、遺產稅、執行與監察 ----
  const BLOCK_REGION = { us_core: '美國', us_ai: '美國', energy: '美國', reits: '美國', eq_income: null, hk_cn: '香港／中國', in: '印度', jp: '日本', kr_tw: '南韓／台灣', eu_def: '歐洲', other_eq: '環球其他' };
  const EQUITY_BLOCKS = new Set(['us_core', 'us_ai', 'energy', 'reits', 'eq_income', 'hk_cn', 'in', 'jp', 'kr_tw', 'eu_def', 'other_eq']);
  function ccyOf(r) {
    const e = S.byT[r.t];
    switch (r.block) {
      case 'hk_cn': return '港元／人民幣';
      case 'in': return '印度盧比';
      case 'kr_tw': return '韓圜／新台幣';
      case 'eu_def': return '歐元等歐洲貨幣';
      case 'jp': return /對沖/.test(e.zh) || ['DXJ', '3160.HK'].includes(r.t) ? '美元（日圓已對沖）' : '日圓';
      case 'eq_income': return e.m === 'HK' && /恒|港|國指|中/.test(e.zh) ? '港元／人民幣' : '美元';
      case 'other_eq': return '多種貨幣';
      default: return e.m === 'HK' && e.sleeve === 'intl_eq' ? '港元／人民幣' : '美元';
    }
  }
  function regionOf(r) {
    if (!EQUITY_BLOCKS.has(r.block)) return null;
    if (r.block === 'eq_income') { const e = S.byT[r.t]; return e.m === 'HK' && /恒|港|國指|中/.test(e.zh) ? '香港／中國' : '美國'; }
    return BLOCK_REGION[r.block] || '環球其他';
  }
  function barList(obj, color) {
    const arr = Object.entries(obj).filter(([, v]) => v > 0.0005).sort((a, b) => b[1] - a[1]);
    if (!arr.length) return '<p class="etf-sub">--</p>';
    const mx = arr[0][1];
    return `<div class="hbar-list">${arr.map(([k, v]) => `<div class="hbar-row wide"><span class="hbar-label">${esc(k)}</span><span class="hbar-track"><span class="hbar-fill" style="width:${v / mx * 100}%;background:${color}"></span></span><span class="hbar-val">${(v * 100).toFixed(1)}%</span></div>`).join('')}</div>`;
  }

  function renderClientNotes(rows, m, client, M) {
    const cap = client.capital;
    const toUsd = v => (client.ccy === 'HKD' ? v / peg() : v);
    const B = Object.fromEntries(S.model.blocks.map(b => [b.key, b]));
    const W = m.W;
    // 適合性
    const maxPrr = Math.max(...rows.map(r => B[r.block].min_risk));
    const complex = rows.filter(r => S.byT[r.t].fut || S.byT[r.t].va);
    const cc = rows.filter(r => S.byT[r.t].cat === 'covered_call');
    const sorted = rows.map((r, i) => ({ r, w: W[i] })).sort((a, b) => b.w - a.w);
    const top1 = sorted[0], top3 = sorted.slice(0, 3).reduce((a, x) => a + x.w, 0);
    const eqW = rows.reduce((a, r, i) => a + (EQUITY_BLOCKS.has(r.block) ? W[i] : 0), 0);
    // 曝險
    const ccy = {}, reg = {}, trade = {};
    rows.forEach((r, i) => {
      ccy[ccyOf(r)] = (ccy[ccyOf(r)] || 0) + W[i];
      const g = regionOf(r); if (g) reg[g] = (reg[g] || 0) + W[i] / Math.max(1e-9, eqW);
      const tc = S.byT[r.t].m === 'HK' ? '港股上市（港元櫃台）' : '美股上市（美元）';
      trade[tc] = (trade[tc] || 0) + W[i];
    });
    // 流動性（以 20% 日均成交額估算平倉所需交易日）
    const liq = rows.map((r, i) => {
      const e = S.byT[r.t];
      const posUsd = toUsd(cap * W[i]);
      const adv = advUsd(e) || 0;
      const days = adv > 0 ? posUsd / (0.2 * adv) : Infinity;
      return { t: r.t, zh: e.zh, posUsd, adv, days };
    }).sort((a, b) => b.days - a.days);
    const slow = liq.filter(x => x.days > 1);
    // 美國遺產稅
    const usVal = toUsd(rows.reduce((a, r, i) => a + (S.byT[r.t].m === 'US' ? cap * W[i] : 0), 0));
    const taxable = Math.max(0, usVal - 60000);
    // 股息稅
    const taxRows = rows.map((r, i) => { const e = S.byT[r.t]; const ti = taxInfo(e, client.residency); const g = e.yld || 0; const n = atYld(e, client.residency) || 0;
      return { t: r.t, rate: ti.rate, pfic: ti.pfic, g, n, tax: cap * W[i] * (g - n) / 100 }; }).sort((a, b) => b.tax - a.tax);
    const taxTotal = taxRows.reduce((a, x) => a + x.tax, 0);
    const grossInc = rows.reduce((a, r, i) => a + cap * W[i] * (S.byT[r.t].yld || 0) / 100, 0);
    const taxShare = grossInc > 0 ? taxTotal / grossInc * 100 : 0;
    const nAlt = rows.filter(r => taxAlternative(r.t, r.block, client.residency)).length;
    // 分段建倉
    const immediate = rows.reduce((a, r, i) => a + (['cash', 'ust_short', 'ig_credit', 'ust_long', 'hy', 'gold'].includes(r.block) ? W[i] : 0), 0);
    const staged = 1 - immediate;
    const ddNow = isNum(m.loss) ? m.loss : 0;

    $('etf-client-notes').innerHTML = `
      <h4 class="sub-h" style="margin-top:6px">客戶須知</h4>
      <div class="cn-grid">
        <section class="detail-sec">
          <h4>適合性摘要</h4>
          <table class="info-table">
            <tr><th>稅務居民身份</th><td>${esc((RES[client.residency] || RES.HK).zh)}</td></tr>
            <tr><th>對應風險評級</th><td><span class="risk-badge sm r${client.risk}">R${client.risk}</span> ${RISK_NAMES[client.risk]}</td></tr>
            <tr><th>組合內最高產品風險</th><td>${maxPrr > client.risk ? `<span class="neg">R${maxPrr}（高於客戶評級，需記錄理由）</span>` : `R${maxPrr}（不高於客戶評級）`}</td></tr>
            <tr><th>股票類資產比重</th><td>${pct(eqW * 100, 1)}</td></tr>
            <tr><th>最大單一持倉</th><td>${top1 ? `${esc(tkr(top1.r.t))} ${pct(top1.w * 100, 1)}` : '沒有數據'} · 前三大合計 ${pct(top3 * 100, 1)}</td></tr>
            <tr><th>複雜產品</th><td>${complex.length ? `<span class="neg">${complex.map(r => tkr(r.t)).join('、')}（需額外解釋產品特性）</span>` : '沒有'}</td></tr>
            <tr><th>備兌認購期權策略</th><td>${cc.length ? `${cc.map(r => tkr(r.t)).join('、')}：派息或從資本中支付，升市時上行受限` : '沒有'}</td></tr>
          </table>
        </section>
        <section class="detail-sec">
          <h4>貨幣曝險（相關資產）</h4>
          ${barList(ccy, '#0F1E32')}
          <h5>交易櫃台</h5>
          ${barList(trade, '#9A7432')}
          <div class="etf-sub" style="margin-top:6px">港元與美元掛鈎，美元資產對港元客戶匯率風險較低；其他貨幣（盧比、韓圜、歐元等）會直接影響回報。</div>
        </section>
        <section class="detail-sec">
          <h4>股票部分地區分佈</h4>
          ${barList(reg, '#0D9488')}
          <div class="etf-sub" style="margin-top:6px">以股票類資產（${pct(eqW * 100, 0)}）為 100% 計算。</div>
        </section>
        <section class="detail-sec">
          <h4>流動性</h4>
          <table class="mini-table"><thead><tr><th>ETF</th><th class="num">持倉（US$）</th><th class="num">日均成交額</th><th class="num">平倉約需</th></tr></thead><tbody>
          ${liq.slice(0, 5).map(x => `<tr><td>${esc(tkr(x.t))}</td><td class="num">${Math.round(x.posUsd).toLocaleString('en-US')}</td><td class="num">${fmtAdv(S.byT[x.t])}</td><td class="num ${x.days > 1 ? 'neg' : ''}">${isFinite(x.days) ? (x.days < 0.1 ? '< 0.1 日' : `${x.days.toFixed(1)} 日`) : '沒有數據'}</td></tr>`).join('')}
          </tbody></table>
          <div class="etf-sub" style="margin-top:6px">${slow.length ? `${slow.map(x => tkr(x.t)).join('、')} 持倉相對成交額偏大，宜分批或以莊家報價／限價盤交易。` : '所有持倉均可於 1 個交易日內按正常成交量平倉（假設佔日均成交額 20%）。'}</div>
        </section>
        <section class="detail-sec">
          <h4>股息稅影響（${esc((RES[client.residency] || RES.HK).zh)}）</h4>
          <table class="mini-table"><thead><tr><th>ETF</th><th class="num">稅率</th><th class="num">稅前→稅後派息</th><th class="num">每年稅款</th></tr></thead><tbody>
          ${taxRows.slice(0, 6).map(x => `<tr><td>${esc(tkr(x.t))}</td><td class="num ${x.rate >= 20 ? 'neg' : ''}">${x.pfic ? 'PFIC' : client.residency === 'US' ? '申報' : `${x.rate.toFixed(0)}%`}</td><td class="num">${pct(x.g, 2)} → ${pct(x.n, 2)}</td><td class="num">${M(x.tax)}</td></tr>`).join('')}
          </tbody></table>
          <div class="etf-sub" style="margin-top:6px">${client.residency === 'US' ? '美國人士的派息不預扣，但須按個人稅率申報；香港上市 ETF 屬 PFIC，建議全部使用美國上市產品。' : `組合每年股息稅約 <strong>${M(taxTotal)}</strong>（佔派息 ${pct(taxShare, 0)}）。美國國債 ETF 的利息派息大部分可豁免美國預扣稅，收息部分宜優先使用；股票收息可考慮港股上市版本。${nAlt ? `目前有 ${nAlt} 隻持倉有稅後較佳的同類選擇，可按「採用全部稅後較佳 ETF」。` : ''}`}</div>
        </section>
        <section class="detail-sec">
          <h4>${client.residency === 'US' ? 'PFIC 及美國稅務申報' : '美國遺產稅曝險'}</h4>
          ${client.residency === 'US' ? `<ul class="detail-list"><li>美國人士全球資產本已受美國遺產稅管轄，毋須另計非居民 US$60,000 豁免。</li><li>持有香港上市 ETF 屬 PFIC，每年須提交 Form 8621，並可能按超額分派規則徵稅及計息；建議改用美國上市同類 ETF。</li><li>${rows.some(r => S.byT[r.t].m === 'HK') ? `<span class="neg">目前組合仍有港股上市 ETF：${rows.filter(r => S.byT[r.t].m === 'HK').map(r => tkr(r.t)).join('、')}</span>` : '目前組合全部為美國上市 ETF。'}</li></ul>` : `
          <table class="info-table">
            <tr><th>美股上市 ETF 市值</th><td>US$${Math.round(usVal).toLocaleString('en-US')}</td></tr>
            <tr><th>超出 US$60,000 豁免額</th><td>${taxable > 0 ? `<span class="neg">US$${Math.round(taxable).toLocaleString('en-US')}</span>` : '未超出'}</td></tr>
            <tr><th>潛在遺產稅（最高 40% 稅率粗略估算）</th><td>${taxable > 0 ? `最多約 US$${Math.round(taxable * 0.4).toLocaleString('en-US')}` : '沒有數據'}</td></tr>
          </table>
          <div class="etf-sub" style="margin-top:6px">非美國人士直接持有美國註冊 ETF 屬美國境內資產。可考慮港股上市版本、愛爾蘭註冊 UCITS ETF，或透過公司／信託架構持有（請諮詢稅務顧問）。</div>`}
        </section>
        <section class="detail-sec">
          <h4>執行與監察建議</h4>
          <ul class="detail-list">
            <li><strong>分段建倉：</strong>現金、債券及黃金部分（${pct(immediate * 100, 0)}，約 ${M(cap * immediate)}）可即時建倉；股票部分（${pct(staged * 100, 0)}）建議分 3 個月平均投入，每月約 ${M(cap * staged / 3)}，減低入市時點風險。</li>
            <li><strong>再平衡：</strong>每季檢視；任何配置部分偏離目標 5 個百分點以上，或股票比重偏離 ±5%，即執行再平衡。</li>
            <li><strong>回撤警示：</strong>組合由高位回落 ${(client.maxDd * 0.5).toFixed(0)}%（上限一半）時檢視風險；回落 ${(client.maxDd * 0.75).toFixed(0)}% 時考慮降低衛星倉位。目前壓力情景估算最差為 -${ddNow.toFixed(1)}%。</li>
            <li><strong>現金緩衝：</strong>${client.cf > 0 ? `保持至少 6 個月現金流（約 ${M(client.cf * 6)}）；低於 3 個月時，從派息或表現最好的配置部分補回。` : '客戶毋須定期提取，現金部分可按需要降低。'}</li>
            <li><strong>觀點檢討：</strong>每月或於聯儲局議息、重大地緣事件後，更新 12 個月預期回報及主題觀點，並重新計算建議組合。</li>
          </ul>
        </section>
      </div>`;
  }

  // =========================================================================
  // 比較客戶現有組合
  // =========================================================================
  const CMP_KEYWORDS = [
    [/^(現金|存款|定期|cash|deposit)/i, 'SGOV', 'cash', '現金／存款'],
    [/^(科技股|美股科技|tech)/i, 'QQQ', 'us_ai', '美股科技個股'],
    [/^(美股個股|美股|us ?stocks?)/i, 'SPY', 'us_core', '美股個股'],
    [/^(港股個股|港股|hk ?stocks?|中概)/i, '2800.HK', 'hk_cn', '港股個股'],
    [/^(高息債|高收益債|hy)/i, 'HYG', 'hy', '高收益債'],
    [/^(債券基金|bond ?fund)/i, 'AGG', 'ig_credit', '債券基金'],
    [/^(債券|直債|bonds?)/i, 'VCIT', 'ig_credit', '債券（直債）'],
    [/^(股票基金|基金|equity ?fund|fund)/i, 'ACWI', 'other_eq', '股票基金'],
    [/^(黃金|gold)/i, 'GLD', 'gold', '黃金'],
    [/^(結構性產品|結構性|fcn|eln|structured)/i, 'JEPI', 'eq_income', '結構性產品（以備兌收益近似）'],
    [/^(房地產|reits?)/i, 'VNQ', 'reits', 'REITs'],
  ];

  function parseHoldings(text) {
    const items = [], errors = [];
    text.split(/\n+/).map(l => l.trim()).filter(Boolean).forEach(line => {
      const m = line.match(/^(.+?)[\s,:：=]+([\d,.]+)\s*(%|萬|m|M|百萬)?\s*$/);
      if (!m) { errors.push(line); return; }
      let key = m[1].trim();
      let val = parseFloat(m[2].replace(/,/g, ''));
      const unit = m[3] || '';
      if (!isNum(val) || val <= 0) { errors.push(line); return; }
      if (unit === '萬') val *= 1e4;
      if (/^(m|M|百萬)$/.test(unit)) val *= 1e6;
      const kw = CMP_KEYWORDS.find(([re]) => re.test(key));
      if (kw) { items.push({ label: kw[3], t: kw[1], block: kw[2], v: val, pct: unit === '%', generic: true }); return; }
      let t = key.toUpperCase().replace(/\s+/g, '');
      if (/^\d{1,5}$/.test(t)) t = `${t.padStart(4, '0')}.HK`;
      if (!S.byT[t] && S.byT[`${t}.HK`]) t = `${t}.HK`;
      const e = S.byT[t];
      if (!e) { errors.push(`${line}（不在 ETF 庫）`); return; }
      items.push({ label: `${tkr(t)} ${e.zh}`, t, block: guessBlock(e), v: val, pct: unit === '%' });
    });
    return { items, errors };
  }

  function renderCompare() {
    if (!S.d || !S.model || !S.rows) return;
    const client = S.client || readClient();
    const { items, errors } = parseHoldings($('cmp-text').value);
    $('cmp-parse-msg').innerHTML = errors.length ? `<span class="neg">未能識別：${errors.map(esc).join('；')}</span>` : `已識別 ${items.length} 項持倉`;
    if (!items.length) { $('cmp-out').innerHTML = ''; return; }
    const allPct = items.every(x => x.pct);
    const sumV = items.reduce((a, x) => a + x.v, 0);
    const base = allPct ? client.capital : sumV;
    const curRows = items.map((x, i) => ({ block: x.block, t: x.t, w: allPct ? x.v / 100 : x.v / sumV, key: `cur|${i}`, label: x.label, generic: x.generic }));
    const propRows = S.rows.filter(r => r.w > 0);
    const c2 = { ...client, capital: base };
    const mc = metrics(curRows, c2), mp = metrics(propRows, c2);
    const M = v => moneyC(v, client.ccy);
    const B = Object.fromEntries(S.model.blocks.map(b => [b.key, b]));
    const usShare = rows => { const tt = rows.reduce((a, r) => a + r.w, 0) || 1; return rows.reduce((a, r) => a + (S.byT[r.t].m === 'US' && !r.generic ? r.w : 0), 0) / tt; };
    const eqShare = (rows, m) => rows.reduce((a, r, i) => a + (['us_core', 'us_ai', 'energy', 'reits', 'eq_income', 'hk_cn', 'in', 'jp', 'kr_tw', 'eu_def', 'other_eq'].includes(r.block) ? m.W[i] : 0), 0);
    const maxW = m => Math.max(...m.W);
    const feeOf = (rows, m) => { const P = (PROFILES && PROFILES.profiles) || {}; let a = 0, cov = 0; rows.forEach((r, i) => { if (r.generic) return; const p = P[r.t] || {}; const x = (isNum(p.er_official) ? p.er_official : isNum(p.net_er) ? p.net_er : p.er); if (isNum(x)) { a += m.W[i] * x; cov += m.W[i]; } }); return cov > 0 ? a / cov : null; };
    const ddRating = loss => (loss <= 6 ? 1 : loss <= 12 ? 2 : loss <= 20 ? 3 : loss <= 28 ? 4 : 5);
    const line = (lbl, a, b, fmt, better, dfmt) => {
      const fa = fmt(a), fb = fmt(b);
      let win = '';
      if (isNum(a) && isNum(b) && Math.abs(a - b) > 1e-6 && better) win = (better === 'high' ? b > a : b < a) ? 'b' : 'a';
      return `<tr><th>${lbl}</th><td class="num ${win === 'a' ? 'cmp-win' : ''}">${fa}</td><td class="num ${win === 'b' ? 'cmp-win' : ''}">${fb}</td><td class="num">${isNum(a) && isNum(b) ? (dfmt ? dfmt(b - a) : `${b - a > 0 ? '+' : ''}${(b - a).toFixed(2)}`) : ''}</td></tr>`;
    };
    const P2 = v => pct(v, 2), P1 = v => pct(v, 1), N2 = v => (isNum(v) ? v.toFixed(2) : '沒有數據');
    const rows = [
      line('預期 12 個月回報', mc.er, mp.er, P2, 'high'),
      line('預期波幅', mc.vol, mp.vol, P2, 'low'),
      line('預期夏普比率', mc.sharpe, mp.sharpe, N2, 'high'),
      line('最差壓力情景損失', -mc.loss, -mp.loss, P1, 'high'),
      line('對應風險評級（按壓力損失）', ddRating(mc.loss), ddRating(mp.loss), v => `R${v}`, null, () => ''),
      line('稅後派息率', mc.yld, mp.yld, P2, 'high'),
      line(`稅後月派息（本金 ${M(base)}）`, base * mc.yld / 1200, base * mp.yld / 1200, v => M(v), 'high', d => `${d >= 0 ? '+' : '-'}${M(Math.abs(d))}`),
      line('加權總開支比率（ETF 部分）', feeOf(curRows, mc), feeOf(propRows, mp), v => (isNum(v) ? `${v.toFixed(2)}%` : '沒有數據'), 'low'),
      line('過去 5 年年化回報', mc.h5 && mc.h5.cagr, mp.h5 && mp.h5.cagr, P2, 'high'),
      line('過去 5 年最大回撤', mc.h5 && mc.h5.mdd, mp.h5 && mp.h5.mdd, P1, 'high'),
      line('過去 5 年夏普比率', mc.h5 && mc.h5.sharpe, mp.h5 && mp.h5.sharpe, N2, 'high'),
      line('過去 10 年年化回報', mc.h10 && mc.h10.cagr, mp.h10 && mp.h10.cagr, P2, 'high'),
      line('過去 10 年最大回撤', mc.h10 && mc.h10.mdd, mp.h10 && mp.h10.mdd, P1, 'high'),
      line('過去 10 年夏普比率', mc.h10 && mc.h10.sharpe, mp.h10 && mp.h10.sharpe, N2, 'high'),
      line('股票類比重', eqShare(curRows, mc) * 100, eqShare(propRows, mp) * 100, P1, null),
      line('最大單一持倉', maxW(mc) * 100, maxW(mp) * 100, P1, 'low'),
      line('美股上市 ETF 比重（遺產稅曝險）', usShare(curRows) * 100, usShare(propRows) * 100, P1, null),
    ].join('');

    // 診斷
    const diag = [];
    if (mc.loss > client.maxDd + 0.5) diag.push(`現有組合在壓力情景下估算損失 -${mc.loss.toFixed(1)}%，<strong>超出客戶可承受回撤 -${client.maxDd}%</strong>；建議組合為 -${mp.loss.toFixed(1)}%。`);
    if (mp.sharpe > mc.sharpe + 0.05) diag.push(`建議組合的預期夏普比率較高（${mp.sharpe.toFixed(2)} vs ${mc.sharpe.toFixed(2)}），即每承擔一單位風險的預期回報較佳。`);
    if (mp.er > mc.er + 0.2) diag.push(`預期 12 個月回報提升 ${(mp.er - mc.er).toFixed(1)} 個百分點，約每年 ${M(base * (mp.er - mc.er) / 100)}。`);
    else if (mp.er < mc.er - 0.2) diag.push(`建議組合預期回報低 ${(mc.er - mp.er).toFixed(1)} 個百分點，換取較低風險（波幅 ${mp.vol.toFixed(1)}% vs ${mc.vol.toFixed(1)}%）。`);
    if (maxW(mc) > 0.3) diag.push(`現有組合最大單一持倉佔 ${(maxW(mc) * 100).toFixed(0)}%，集中度偏高。`);
    if ((mp.yld - mc.yld) * base / 1200 > 1000) diag.push(`稅後月派息增加約 ${M((mp.yld - mc.yld) * base / 1200)}。`);
    const cashCur = curRows.reduce((a, r, i) => a + (r.block === 'cash' ? mc.W[i] : 0), 0);
    if (cashCur > 0.25) diag.push(`現有組合現金佔 ${(cashCur * 100).toFixed(0)}%，超過現金流緩衝所需，存在閒置資金。`);
    if (curRows.some(r => r.generic)) diag.push('現有組合中的個股、基金及結構性產品以代表性 ETF 近似，實際風險可能因個別持倉而更高或更低。');

    // 交易清單
    const map = {};
    curRows.forEach(r => { const k = r.generic ? `G:${r.label}` : r.t; map[k] = map[k] || { label: r.generic ? r.label : `${tkr(r.t)} ${S.byT[r.t].zh}`, cur: 0, prop: 0 }; map[k].cur += r.w * base; });
    const ptot = propRows.reduce((a, r) => a + r.w, 0) || 1;
    propRows.forEach(r => { map[r.t] = map[r.t] || { label: `${tkr(r.t)} ${S.byT[r.t].zh}`, cur: 0, prop: 0 }; map[r.t].prop += r.w / ptot * base; });
    const trades = Object.values(map).map(x => ({ ...x, d: x.prop - x.cur })).sort((a, b) => a.d - b.d);
    const sells = trades.filter(x => x.d < -1), buys = trades.filter(x => x.d > 1).reverse();

    $('cmp-out').innerHTML = `
      <div class="grid-2" style="margin-top:14px;">
        <div>
          <table class="mini-table cmp-table"><thead><tr><th>指標</th><th class="num">現有組合</th><th class="num">建議組合</th><th class="num">差異</th></tr></thead><tbody>${rows}</tbody></table>
          <div class="etf-sub" style="margin-top:6px">綠色底色為較佳一方。歷史指標以每月再平衡計，較新 ETF 及類別持倉以代表性 ETF 回填。</div>
        </div>
        <div>
          <h4 class="sub-h">主要差異</h4>
          <ul class="detail-list">${diag.map(d => `<li>${d}</li>`).join('') || '<li>兩個組合差異不大。</li>'}</ul>
          <h4 class="sub-h" style="margin-top:12px">近 10 年走勢比較</h4>
          <div class="chart-box" style="height:230px;"><canvas id="cmp-chart"></canvas></div>
        </div>
      </div>
      <h4 class="sub-h" style="margin-top:16px">轉換交易清單（以本金 ${M(base)} 計）</h4>
      <div class="grid-2">
        <div><table class="mini-table"><thead><tr><th>賣出／減持</th><th class="num">現有</th><th class="num">建議</th><th class="num">交易金額</th></tr></thead><tbody>
          ${sells.map(x => `<tr><td>${esc(x.label)}</td><td class="num">${M(x.cur)}</td><td class="num">${M(x.prop)}</td><td class="num neg">-${M(-x.d)}</td></tr>`).join('') || '<tr><td colspan="4">--</td></tr>'}
        </tbody></table></div>
        <div><table class="mini-table"><thead><tr><th>買入／增持</th><th class="num">現有</th><th class="num">建議</th><th class="num">交易金額</th></tr></thead><tbody>
          ${buys.map(x => `<tr><td>${esc(x.label)}</td><td class="num">${M(x.cur)}</td><td class="num">${M(x.prop)}</td><td class="num pos">+${M(x.d)}</td></tr>`).join('') || '<tr><td colspan="4">--</td></tr>'}
        </tbody></table></div>
      </div>
      <div class="etf-sub" style="margin-top:6px">轉換前請考慮：個股及基金的資本增值稅（如適用）、基金贖回費、結構性產品提前終止成本，以及分段執行以減低市場衝擊。</div>`;

    const btc = backtestSeries(mc.port), btp = backtestSeries(mp.port);
    makeChart('cmp-chart', {
      type: 'line',
      data: { labels: btp.lab, datasets: [
        { label: '建議組合', data: btp.pc, borderColor: '#9A7432', pointRadius: 0, borderWidth: 2 },
        { label: '現有組合', data: btc.pc, borderColor: '#0F1E32', pointRadius: 0, borderWidth: 1.5 },
        { label: '60/40', data: btp.bc, borderColor: '#94A3B8', pointRadius: 0, borderWidth: 1, borderDash: [4, 3] },
      ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, plugins: { legend: { labels: { font: baseFont, boxWidth: 10 } } }, scales: { x: { ticks: { font: baseFont, maxTicksLimit: 6 } }, y: { ticks: { font: baseFont } } } },
    });
  }

  let pushTimer = null;
  function pushToBacktest(rows, client) {
    clearTimeout(pushTimer);
    pushTimer = setTimeout(() => {
      if (typeof window.EAM_applyWeights !== 'function') return;
      const aw = assetWeights(rows.filter(r => r.w > 0));
      window.EAM_applyWeights(aw, { capital: client.capital, monthlyCf: client.cf, currency: client.ccy, target: client.target, maxDd: client.maxDd, risk: client.risk,
        rows: rows.map(r => ({ t: r.t, w: r.w, block: r.block })) });
    }, 250);
  }

  function candidatesForBlock(blockKey, current) {
    const ok = e => e.ok !== false && (guessBlock(e) === blockKey || e.t === current);
    return S.d.etf.etfs.filter(ok).sort((a, c) => (a.m === c.m ? (advUsd(c) || 0) - (advUsd(a) || 0) : a.m === 'HK' ? -1 : 1));
  }

  function toManual() {
    if (S.optMode !== 'manual') { S.optMode = 'manual'; }
  }
  function toast(msg) {
    let t = document.getElementById('etf-toast');
    if (!t) { t = document.createElement('div'); t.id = 'etf-toast'; t.className = 'etf-toast no-print'; t.setAttribute('role', 'status'); document.body.appendChild(t); }
    t.textContent = msg; t.classList.add('show');
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 2600);
  }
  function setEditMode(on) {
    S.editMode = !!on;
    renderPlan();
  }

  function bindPlanEditing() {
    const body = $('etf-plan-body');
    body.addEventListener('change', ev => {
      const sel = ev.target.closest('.etf-swap');
      if (sel) {
        const row = S.rows.find(r => r.key === sel.dataset.key);
        if (row) { row.t = sel.value; S.overrides[row.key] = sel.value; }
        renderPlan();
        return;
      }
      const inp = ev.target.closest('.w-input');
      if (inp) {
        const row = S.rows.find(r => r.key === inp.dataset.key);
        const v = parseFloat(inp.value);
        if (row && isNum(v)) { toManual(); row.w = Math.max(0, Math.min(100, v)) / 100; renderPlan(); }
      }
    });
    body.addEventListener('click', ev => {
      const sw = ev.target.closest('.tax-swap');
      if (sw) {
        const row = S.rows.find(r => r.key === sw.dataset.key);
        if (row) { row.t = sw.dataset.to; S.overrides[row.key] = sw.dataset.to; renderPlan(); }
        return;
      }
      const del = ev.target.closest('.w-del');
      if (del) { toManual(); S.rows = S.rows.filter(r => r.key !== del.dataset.key); renderPlan(); }
    });
    $('etf-add-select').addEventListener('change', ev => {
      const t = ev.target.value;
      ev.target.value = '';
      if (!t || !S.byT[t]) return;
      toManual();
      const blk = guessBlock(S.byT[t]);
      if (S.rows.some(r => r.t === t)) return;
      S.rows.push({ block: blk, t, w: 0.02, key: `add|${t}` });
      renderPlan();
    });
    $('etf-theme-picks').addEventListener('click', ev => {
      const mb = ev.target.closest('.tp-more-btn');
      if (mb) {
        const g = mb.closest('.tp-group'); const k = g.dataset.g; S.tpShowAll = S.tpShowAll || new Set();
        if (S.tpShowAll.has(k)) S.tpShowAll.delete(k); else S.tpShowAll.add(k);
        g.classList.toggle('show-all'); mb.textContent = g.classList.contains('show-all') ? '只顯示頭 3 隻' : `顯示全部 ${g.querySelectorAll('tbody tr').length} 隻`;
        return;
      }
      const d = ev.target.closest('.tp-detail');
      if (d) { showDetail(d.dataset.t); return; }
      const a = ev.target.closest('.tp-add');
      if (a) {
        const t = a.dataset.t;
        if (!S.byT[t] || S.rows.some(r => r.t === t)) return;
        toManual();
        S.rows.push({ block: guessBlock(S.byT[t]), t, w: 0.02, key: `add|${t}` });
        renderPlan();
        toast(`已把 ${tkr(t)} 以 2% 加入組合，可在持倉表調整比重`);
      }
    });
    $('etf-theme-picks').addEventListener('toggle', ev => {
      const dd = ev.target.closest && ev.target.closest('.tp-details');
      if (!dd) return;
      const i = +dd.dataset.i; S.themeOpen = S.themeOpen || new Set();
      if (dd.open) S.themeOpen.add(i); else S.themeOpen.delete(i);
    }, true);
    $('cmp-run').addEventListener('click', () => { S.cmpActive = true; renderCompare(); });
    // 分頁：建立方案／ETF 庫／組合比較
    const subBtns = document.querySelectorAll('.subnav-btn');
    const showSub = k => {
      subBtns.forEach(b => b.classList.toggle('active', b.dataset.sub === k));
      document.querySelectorAll('#panel-etf .subpanel').forEach(p => p.classList.toggle('active', p.dataset.sub === k));
      try { localStorage.setItem('etf-sub', k); } catch (e) { /* 私隱模式 */ }
      setTimeout(() => window.dispatchEvent(new Event('resize')), 30);
    };
    subBtns.forEach(b => b.addEventListener('click', () => showSub(b.dataset.sub)));
    try { const k = localStorage.getItem('etf-sub'); if (k && k !== 'plan' && document.querySelector(`.subnav-btn[data-sub="${k}"]`)) showSub(k); } catch (e) { /* 私隱模式 */ }
    S.showSub = showSub;
    $('etf-edit-mode').querySelectorAll('button').forEach(b => b.addEventListener('click', () => setEditMode(b.dataset.v === 'edit')));
    // 摺疊區打開時，令圖表按新尺寸重繪
    document.querySelectorAll('#panel-etf details.fold').forEach(d => d.addEventListener('toggle', () => { if (d.open) setTimeout(() => window.dispatchEvent(new Event('resize')), 30); }));
    // 列印：顯示「建立方案」、展開所有摺疊區、持倉表用檢視模式
    let printState = null;
    window.addEventListener('beforeprint', () => {
      if (document.body.classList.contains('print-etf')) return;
      const cur = document.querySelector('.subnav-btn.active');
      printState = { sub: cur ? cur.dataset.sub : 'plan', edit: !!S.editMode, open: [...document.querySelectorAll('#panel-etf details.fold')].map(d => d.open) };
      document.querySelectorAll('#panel-etf .subpanel').forEach(p => p.classList.toggle('active', p.dataset.sub === 'plan'));
      document.querySelectorAll('#panel-etf details.fold').forEach(d => { d.open = true; });
      if (S.editMode) { S.editMode = false; renderPlan(); }
      document.querySelectorAll('#etf-plan-body .why-fold').forEach(d => { d.open = true; });
    });
    window.addEventListener('afterprint', () => {
      if (!printState) return;
      const st = printState; printState = null;
      document.querySelectorAll('#panel-etf details.fold').forEach((d, i) => { d.open = st.open[i]; });
      showSub(st.sub);
      if (st.edit) { S.editMode = true; renderPlan(); }
    });
    $('etf-tax-optimize').addEventListener('click', () => {
      const res = (S.client || readClient()).residency;
      let n = 0;
      S.rows.forEach(r => { const alt = taxAlternative(r.t, r.block, res); if (alt) { r.t = alt.c.t; S.overrides[r.key] = alt.c.t; n++; } });
      if (!n) { $('etf-tax-optimize').textContent = '已是稅後較佳選擇'; setTimeout(() => { $('etf-tax-optimize').textContent = '採用全部稅後較佳 ETF'; }, 1800); }
      renderPlan();
    });
    $('etf-normalize').addEventListener('click', () => {
      const tot = S.rows.reduce((a, r) => a + r.w, 0);
      if (tot > 0) {
        toManual();
        S.rows.forEach(r => { r.w = Math.round((r.w / tot) * 2000) / 2000; });
        const resid = 1 - S.rows.reduce((a, r) => a + r.w, 0);
        const big = S.rows.reduce((a, r) => (r.w > a.w ? r : a), S.rows[0]);
        if (big) big.w = Math.max(0, big.w + resid);
        renderPlan();
      }
    });
    $('etf-reset').addEventListener('click', () => { S.optMode = 'sharpe'; S.overrides = {}; recompute(); });
    $('etf-opt-mode').querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
      if (b.dataset.v === 'manual') { S.optMode = 'manual'; S.editMode = true; renderPlan(); return; }
      S.optMode = b.dataset.v; S.overrides = {}; recompute();
    }));
    // 加入 ETF 下拉
    const cats = S.d.etf.categories;
    const groups = {};
    S.d.etf.etfs.filter(e => e.ok !== false).forEach(e => { (groups[e.cat] = groups[e.cat] || []).push(e); });
    $('etf-add-select').innerHTML = '<option value="">＋ 加入其他 ETF…</option>' + Object.entries(groups).map(([c, list]) =>
      `<optgroup label="${esc(cats[c] || c)}">${list.map(e => `<option value="${esc(e.t)}">${esc(tkr(e.t))} ${esc(e.zh)}${e.m === 'HK' ? '（港）' : ''}</option>`).join('')}</optgroup>`).join('');
  }

  function shade(hex, k) {
    const n = parseInt(hex.slice(1), 16);
    const f = 1 + (k % 4) * 0.18;
    const c = [n >> 16, (n >> 8) & 255, n & 255].map(v => Math.min(255, Math.round(v * f + (k % 4) * 18)));
    return `rgb(${c.join(',')})`;
  }

  function kpi(label, value, sub) {
    return `<div class="kpi-card"><div class="kpi-label">${label}</div><div class="kpi-value">${value}</div><div class="kpi-sub">${sub || ''}</div></div>`;
  }

  // ---- 數據可信度（見 trust.js）----
  const TB = (lv, info) => (window.TL ? window.TL.badge(lv, info) : '');
  const etfDate = () => (S.d && S.d.etf && S.d.etf.updated_hkt) || '';
  function tPrice(e) {
    if (!e || !isNum(e.price)) return '';
    if (e.stale) return TB('r', { src: 'Yahoo Finance', date: e.date, check: '今日未能更新，沿用上次數據' });
    const thin = e.last_trade && e.last_trade === e.date && (Date.now() - new Date(e.date)) / 864e5 > 6;
    return TB('s', { src: 'Yahoo Finance', date: e.date, check: thin ? `成交疏落，最近成交 ${e.last_trade}` : '每月以 TradingView 抽樣核對主要 ETF', note: '價格未經第二來源逐日核對' });
  }
  function tYld(e) {
    if (!e) return '';
    if (e.yld_note) return TB('r', { src: 'Yahoo Finance 派息紀錄', date: e.date, check: e.yld_note });
    if (!isNum(e.yld)) return '';
    const src = e.yld_src || 'Yahoo Finance 派息紀錄（過去 12 個月）';
    if (/核對|官網/.test(src)) return TB('g', { src, date: e.date, check: /已與/.test(src) ? '與發行商官網 12 個月往績派息率一致' : '採用發行商官網數據', note: e.yld_info || '' });
    return TB('s', { src, date: e.date, check: '未有第二來源', note: e.yld_info || '' });
  }
  function tAum(p) {
    if (!p || !isNum(p.aum_usd)) return '';
    if (p.aum_src) return TB('g', { src: p.aum_src, date: p.aum_asof || '', check: '發行商官方數據' });
    return TB('s', { src: 'Yahoo Finance', check: p.fund_ccy ? `基金貨幣 ${p.fund_ccy} 已按資產淨值與匯率核實` : '未有第二來源', note: p.aum_note || '' });
  }
  function tEr(p, er) {
    if (!p || !isNum(er)) return '';
    if (isNum(p.er_official)) return TB('g', { src: p.er_src || '發行商官網', check: '發行商官方數據' });
    return TB('s', { src: 'Yahoo Finance', check: '未有第二來源', note: '以產品資料概要（KFS）為準' });
  }
  function tRet(a, b) {
    if (!isNum(a)) return '';
    if (!isNum(b)) return TB('s', { src: '按 Yahoo 經調整價格計算', check: '數據源未提供第二組回報作核對' });
    const d = Math.abs(a - b);
    if (d <= 1) return TB('g', { src: '按經調整價格計算，並與數據源公佈回報比較', check: `兩者相差 ${d.toFixed(2)} 個百分點` });
    if (d > 3) return TB('r', { src: '按經調整價格計算，並與數據源公佈回報比較', check: `兩者相差 ${d.toFixed(2)} 個百分點（可能因計算截止日不同）` });
    return TB('s', { src: '按經調整價格計算，並與數據源公佈回報比較', check: `兩者相差 ${d.toFixed(2)} 個百分點` });
  }
  const tModel = (what, src) => TB('p', { src: src || `研究部 12 個月預期回報假設（${(S.model && S.model.as_of) || ''}）`, note: what });

  // =========================================================================
  // 美國國債年期地圖
  // =========================================================================
  function renderUst() {
    const yr = new Date().getFullYear();
    const list = S.d.etf.etfs.filter(e => e.cat === 'ust_cash' && e.ok !== false).map(e => {
      const d = isNum(e.dur) ? e.dur : (isNum(e.mat) ? Math.max(0.1, e.mat - yr + 0.95) : null);
      return { ...e, _d: d };
    }).sort((a, b) => (a._d ?? 99) - (b._d ?? 99));
    $('ust-body').innerHTML = list.map(e => `<tr data-t="${esc(e.t)}" class="clickable">
      <td class="isin-code">${esc(tkr(e.t))}</td><td>${esc(e.zh)}${etfFlags(e)}</td><td>${e.m === 'HK' ? '港股' : '美股'}</td><td>${esc(e.sub)}</td>
      <td class="num">${isNum(e.mat) ? `${e.mat}年12月到期` : isNum(e.dur) ? `${e.dur.toFixed(1)} 年` : '沒有數據'}</td>
      <td class="num"><strong>${pct(e.yld, 2)}</strong>${tYld(e)}</td><td class="num ${cls(e.ytd)}">${pct(e.ytd, 1, true)}</td>
      <td class="num ${cls(e.r1y)}">${pct(e.r1y, 1, true)}</td><td class="num neg">${pct(e.mdd1y, 1)}</td><td class="num">${fmtAdv(e)}</td></tr>`).join('');
    const pts = mkt => list.filter(e => e.m === mkt && isNum(e._d) && isNum(e.yld) && e.yld > 0 && !/TIPS/.test(e.sub) && e.t !== 'TLTW')
      .map(e => ({ x: +e._d.toFixed(2), y: e.yld, t: tkr(e.t) }));
    makeChart('ust-curve-chart', {
      type: 'scatter',
      data: { datasets: [
        { label: '美股上市', data: pts('US'), backgroundColor: '#0F1E32', pointRadius: 5 },
        { label: '港股上市', data: pts('HK'), backgroundColor: '#9A7432', pointRadius: 5, pointStyle: 'rectRot' },
      ] },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { labels: { font: baseFont } }, tooltip: { callbacks: { label: c => `${c.raw.t}：存續期 ${c.raw.x} 年 · TTM 派息率 ${c.raw.y.toFixed(2)}%` } } },
        scales: { x: { type: 'logarithmic', title: { display: true, text: '約存續期／距到期（年，對數）', font: baseFont }, ticks: { font: baseFont } },
          y: { title: { display: true, text: 'TTM 派息率 %', font: baseFont }, ticks: { font: baseFont } } } },
      plugins: [labelPlugin()],
    });
  }

  function labelPlugin() {
    return {
      id: 'ptLabels',
      afterDatasetsDraw(chart) {
        const { ctx } = chart;
        ctx.save();
        ctx.font = "10px 'Inter','Noto Sans TC',sans-serif";
        ctx.fillStyle = '#334155';
        const placed = [];
        chart.data.datasets.forEach((ds, di) => {
          const meta = chart.getDatasetMeta(di);
          if (meta.hidden) return;
          meta.data.forEach((pt, i) => {
            const raw = ds.data[i];
            const lbl = raw && (raw.t || raw.label);
            if (!lbl) return;
            const w = ctx.measureText(lbl).width;
            const box = { x: pt.x + 6, y: pt.y - 14, w, h: 12 };
            if (placed.some(b => box.x < b.x + b.w && box.x + box.w > b.x && box.y < b.y + b.h && box.y + box.h > b.y)) return;
            placed.push(box);
            ctx.fillText(lbl, pt.x + 6, pt.y - 5);
          });
        });
        ctx.restore();
      },
    };
  }

  // =========================================================================
  // ETF 篩選器
  // =========================================================================
  const COLS = [
    { k: 't', l: '代號' }, { k: 'zh', l: '名稱' }, { k: 'm', l: '市場' }, { k: 'cat', l: '類別' }, { k: 'sub', l: '子類' },
    { k: 'price', l: '現價', n: 1 }, { k: 'chg_1d', l: '1日', n: 1 }, { k: 'ytd', l: 'YTD', n: 1 }, { k: 'r1y', l: '1年總回報', n: 1 },
    { k: 'r3y', l: '3年年化', n: 1 }, { k: 'vol1y', l: '1年波幅', n: 1 }, { k: 'mdd1y', l: '1年最大回撤', n: 1 },
    { k: 'yld', l: 'TTM派息率', n: 1 }, { k: 'freq', l: '派息' }, { k: 'adv', l: '日均成交額(US$)', n: 1 }, { k: 'aum_usd', l: '資產規模(US$)', n: 1 }, { k: 'from_hi', l: '距52週高', n: 1 },
  ];

  function renderScreenerSkeleton() {
    const cats = S.d.etf.categories;
    $('etf-cat-filter').innerHTML = `<option value="all">全部類別</option>` + Object.entries(cats).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
    $('etf-head-row').innerHTML = COLS.map(c => `<th class="${c.n ? 'num' : ''} sortable" data-k="${c.k}">${c.l}<span class="sort-ind"></span></th>`).join('');
    $('etf-head-row').querySelectorAll('th').forEach(th => th.addEventListener('click', () => {
      const k = th.dataset.k;
      S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : (['t', 'zh', 'm', 'cat', 'sub', 'freq'].includes(k) ? 1 : -1) };
      renderScreener();
    }));
    // Category summary
    const all = S.d.etf.etfs.filter(e => e.ok !== false);
    $('etf-cat-summary').innerHTML = Object.entries(cats).map(([k, v]) => {
      const g = all.filter(e => e.cat === k);
      const best = g.filter(e => isNum(e.r1y)).sort((a, b) => b.r1y - a.r1y)[0];
      return `<button type="button" class="etf-cat-card" data-cat="${k}" style="border-top-color:${CAT_COLORS[k]}">
        <div class="etf-cat-name">${esc(v)}</div>
        <div class="etf-cat-stats"><span>${g.length} 隻</span><span>派息率中位數 ${pct(median(g.map(e => e.yld)), 1)}</span><span>1年中位數 <b class="${cls(median(g.map(e => e.r1y)))}">${pct(median(g.map(e => e.r1y)), 1, true)}</b></span></div>
        <div class="etf-cat-best">${best ? `最強：${esc(tkr(best.t))} ${pct(best.r1y, 1, true)}` : ''}</div>
      </button>`;
    }).join('');
    $('etf-cat-summary').querySelectorAll('.etf-cat-card').forEach(b => b.addEventListener('click', () => {
      S.cat = S.cat === b.dataset.cat ? 'all' : b.dataset.cat; S.sub = 'all';
      $('etf-cat-filter').value = S.cat; renderSubOptions(); renderScreener();
    }));
    renderSubOptions();
  }

  function renderSubOptions() {
    const subs = [...new Set(S.d.etf.etfs.filter(e => S.cat === 'all' || e.cat === S.cat).map(e => e.sub))];
    $('etf-sub-filter').innerHTML = `<option value="all">全部子類</option>` + subs.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
    $('etf-sub-filter').value = S.sub;
  }

  function isNewAdd(e) {
    return e.added && (Date.now() - new Date(e.added)) / 864e5 <= 45;
  }

  function renderRefreshNote() {
    const el = $('etf-refresh-note');
    const r = S.d.etf.refresh;
    if (!el) return;
    if (!r) { el.innerHTML = 'ETF 庫每月最後一日自動更新：發掘新上市港美股 ETF（排除槓桿／反向、單一股票及結構性產品），按流動性篩選後納入。'; return; }
    const lst = a => a.map(x => `<strong>${esc(tkr(x.t))}</strong> ${esc(x.name || '')}`).join('、');
    el.innerHTML = `ETF 庫上次每月更新：<strong>${esc(r.date)}</strong>（共 ${r.total} 隻）。`
      + (r.added && r.added.length ? `新納入 ${r.added.length} 隻：${lst(r.added)}。` : '本月沒有符合條件的新 ETF。')
      + (r.removed && r.removed.length ? ` 已除牌移除：${lst(r.removed)}。` : '')
      + (r.review && r.review.length ? ` <span class="etf-sub">另有 ${r.review.length} 隻流動性達標但未能自動分類（多為債券類），暫未納入。</span>` : '')
      + ' <span class="etf-sub">自動納入的 ETF 以英文名稱顯示，分類按名稱關鍵字判斷，建議使用前查看詳情。</span>';
  }

  function renderScreener() {
    renderRefreshNote();
    const q = S.q.trim().toLowerCase();
    let list = S.d.etf.etfs.filter(e => e.ok !== false)
      .filter(e => S.mkt === 'all' || e.m === S.mkt)
      .filter(e => S.cat === 'all' || e.cat === S.cat)
      .filter(e => S.sub === 'all' || e.sub === S.sub)
      .filter(e => !S.liquid || (advUsd(e) || 0) >= 1e6)
      .filter(e => !q || e.t.toLowerCase().includes(q) || (e.zh || '').toLowerCase().includes(q) || (e.name || '').toLowerCase().includes(q));
    const { key, dir } = S.sort;
    list.sort((a, b) => {
      let x = key === 'adv' ? advUsd(a) : a[key], y = key === 'adv' ? advUsd(b) : b[key];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      return (typeof x === 'string' ? x.localeCompare(y, 'zh-Hant') : x - y) * dir;
    });
    $('etf-count-badge').textContent = `${list.length} / ${S.d.etf.etfs.length} 隻`;
    $('etf-head-row').querySelectorAll('th').forEach(th => {
      th.querySelector('.sort-ind').textContent = th.dataset.k === key ? (dir > 0 ? ' ▲' : ' ▼') : '';
    });
    const cats = S.d.etf.categories;
    $('etf-body').innerHTML = list.map(e => `<tr data-t="${esc(e.t)}">
      <td class="isin-code">${esc(tkr(e.t))}</td>
      <td><div>${esc(e.zh)} ${etfFlags(e)}${isNewAdd(e) ? ' <span class="badge badge-sm badge-warn" title="每月 ETF 庫更新自動納入；分類按英文名稱自動判斷">新納入</span>' : ''}</div><div class="etf-sub">${esc(e.name || '')}</div></td>
      <td>${e.m === 'HK' ? '港股' : '美股'}</td>
      <td><span class="dot-swatch" style="background:${CAT_COLORS[e.cat]}"></span>${esc(cats[e.cat] || e.cat)}</td>
      <td>${esc(e.sub)}</td>
      <td class="num">${isNum(e.price) ? e.price.toLocaleString('en-US', { maximumFractionDigits: e.price < 10 ? 3 : 2 }) : '沒有數據'} <span class="etf-ccy">${esc(e.ccy || '')}</span>${tPrice(e)}</td>
      <td class="num ${cls(e.chg_1d)}">${pct(e.chg_1d, 2, true)}</td>
      <td class="num ${cls(e.ytd)}">${pct(e.ytd, 1, true)}</td>
      <td class="num ${cls(e.r1y)}"><strong>${pct(e.r1y, 1, true)}</strong></td>
      <td class="num ${cls(e.r3y)}">${pct(e.r3y, 1, true)}</td>
      <td class="num">${pct(e.vol1y, 1)}</td>
      <td class="num neg">${pct(e.mdd1y, 1)}</td>
      <td class="num"><strong>${pct(e.yld, 2)}</strong>${tYld(e)}</td>
      <td>${esc(e.freq || '沒有數據')}</td>
      <td class="num">${fmtAdv(e)}</td>
      <td class="num">${isNum(e.aum_usd) ? fmtUsdShort(e.aum_usd) : '<span class="etf-sub">--</span>'}</td>
      <td class="num ${cls(e.from_hi)}">${pct(e.from_hi, 1)}</td>
    </tr>`).join('') || '<tr><td colspan="17">沒有符合條件的 ETF。</td></tr>';
    $('etf-body').querySelectorAll('tr[data-t]').forEach(tr => tr.addEventListener('click', () => showDetail(tr.dataset.t)));
  }



  // =========================================================================
  // 達標機會率：1975 年起每月資產類別回報，連續 12 個月區塊重複抽樣，10,000 次
  // =========================================================================
  function mulberry32(a) {
    return function () { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  function hkInflation() {
    const imf = (S.d && S.d.global && S.d.global.imf) || {};
    const cpi = ((imf.data || {}).HKG || {}).cpi || {};
    const yrs = Object.keys(cpi).filter(y => isNum(cpi[y])).sort();
    const nextY = String(new Date().getFullYear() + 1);
    const y = cpi[nextY] != null ? nextY : yrs[yrs.length - 1];
    return y ? { v: cpi[y], year: y, src: `IMF《世界經濟展望》香港 ${y} 年 CPI 預測（${imf.fetched || ''}）` } : null;
  }
  function goalSim(rows, m, client) {
    const st = window.EAM_STATE;
    if (!st || !st.data || !st.data.history) return null;
    const h = st.data.history;
    const aw = assetWeights(rows);
    const r = h.months.map((_, i) => Object.entries(aw).reduce((a, [k, w]) => a + w * ((h.returns[k] || [])[i] || 0), 0));
    const N = r.length;
    if (N < 36) return null;
    const mean = r.reduce((a, x) => a + x, 0) / N;
    const target = Math.pow(1 + m.er / 100, 1 / 12) - 1;
    const shift = target - mean;
    const H = Math.max(1, Math.round(client.horizon || 1));
    const infl = hkInflation();
    const g = infl ? infl.v / 100 : 0;
    const cap = client.capital || 1e6, cf = client.cf || 0;
    const seedStr = [cap, cf, client.target, client.maxDd, H, ...rows.map((x, i) => `${x.t}:${(m.W[i] || 0).toFixed(4)}`)].join('|');
    let seed = 0; for (let i = 0; i < seedStr.length; i++) seed = (Math.imul(31, seed) + seedStr.charCodeAt(i)) | 0;
    const rnd = mulberry32(seed);
    const P = 10000, maxB = N - 12;
    let hitRet = 0, hitDd = 0, hitCf = 0, hitAll = 0;
    const ann = new Float64Array(P), mdds = new Float64Array(P);
    const yv = Array.from({ length: H }, () => new Float64Array(P));
    for (let p = 0; p < P; p++) {
      let V = cap, idx = 1, peak = 1, mdd = 0, dep = false;
      for (let y = 0; y < H; y++) {
        const b = Math.floor(rnd() * (maxB + 1));
        const wd = cf * Math.pow(1 + g, y);
        for (let k = 0; k < 12; k++) {
          const ret = r[b + k] + shift;
          idx *= 1 + ret;
          if (idx > peak) peak = idx;
          const dd = 1 - idx / peak;
          if (dd > mdd) mdd = dd;
          if (!dep) { V = V * (1 + ret) - wd; if (V <= 0) { V = 0; dep = true; } }
        }
        yv[y][p] = V;
      }
      const a = Math.pow(idx, 1 / H) - 1;
      ann[p] = a; mdds[p] = mdd;
      const okR = a * 100 >= client.target, okD = mdd * 100 <= client.maxDd, okC = cf <= 0 || !dep;
      hitRet += okR; hitDd += okD; hitCf += okC; hitAll += okR && okD && okC;
    }
    const q = (arr, pc) => { const s2 = Float64Array.from(arr).sort(); return s2[Math.min(s2.length - 1, Math.floor(pc * s2.length))]; };
    return {
      P, H, infl, cap, cf, from: h.months[0], to: h.months[N - 1], er: m.er,
      pRet: hitRet / P, pDd: hitDd / P, pCf: cf > 0 ? hitCf / P : null, pAll: hitAll / P,
      ann: { p10: q(ann, 0.1), p50: q(ann, 0.5), p90: q(ann, 0.9) },
      mdd: { p50: q(mdds, 0.5), p90: q(mdds, 0.9) },
      years: yv.map((arr, y) => ({ y: y + 1, p10: q(arr, 0.1), p50: q(arr, 0.5), p90: q(arr, 0.9) })),
    };
  }
  function renderGoalSim(rows, m, client) {
    const host = $('etf-goalsim');
    if (!host) return;
    const sim = goalSim(rows, m, client);
    const head = $('etf-sim-head');
    if (!sim) { host.innerHTML = '<p class="na">沒有數據（未能載入 1975 年起資產類別數據）</p>'; if (head) head.textContent = ''; return; }
    const M = v => moneyC(v, client.ccy);
    const pc = v => `${(v * 100).toFixed(0)}%`;
    const tone = v => (v >= 0.75 ? 'chk-ok' : v >= 0.5 ? 'sim-mid' : 'chk-bad');
    const b = TB('p', { src: `1975 年起每月資產類別回報（${sim.from} 至 ${sim.to}），按組合資產比重組合`, note: `連續 12 個月區塊重複抽樣 10,000 次；平均回報調整至研究部 12 個月預期回報 ${sim.er.toFixed(1)}%，波動及極端月份保留歷史實況` });
    if (head) head.innerHTML = `達標 ${pc(sim.pRet)} · 回撤受控 ${pc(sim.pDd)}${sim.pCf != null ? ` · 現金流持續 ${pc(sim.pCf)}` : ''}`;
    const card = (label, v, sub) => `<div class="sim-card"><span class="etf-sub">${label}</span><strong class="${tone(v)}">${pc(v)}</strong>${b}<span class="etf-sub">${sub}</span></div>`;
    host.innerHTML = `
      <div class="sim-cards">
        ${card(`${sim.H} 年年化回報達 ${client.target}% 或以上`, sim.pRet, `中位數 ${(sim.ann.p50 * 100).toFixed(1)}%（較差 10%：${(sim.ann.p10 * 100).toFixed(1)}%；較好 10%：${(sim.ann.p90 * 100).toFixed(1)}%）`)}
        ${card(`期間最大跌幅不超過 -${client.maxDd}%`, sim.pDd, `最大跌幅中位數 -${(sim.mdd.p50 * 100).toFixed(1)}%；較差 10% 情況 -${(sim.mdd.p90 * 100).toFixed(1)}%`)}
        ${sim.pCf != null ? card(`每月提取 ${M(sim.cf)} 至第 ${sim.H} 年末本金未耗盡`, sim.pCf, `提取額每年按 ${sim.infl ? `${sim.infl.v.toFixed(1)}%` : '0%'} 通脹上調`) : `<div class="sim-card"><span class="etf-sub">每月現金流</span><strong>不適用</strong><span class="etf-sub">客戶未設每月提取</span></div>`}
        ${card('三項同時達成', sim.pAll, '回報、回撤及現金流同時符合')}
      </div>
      <h4 class="sub-h" style="margin-top:14px">組合價值預測（已扣除每月提取）</h4>
      <div class="table-scroll"><table class="mini-table sim-table"><thead><tr><th>年末</th><th class="num">較差 10%</th><th class="num">中位數</th><th class="num">較好 10%</th></tr></thead><tbody>
        <tr><th>起點</th><td class="num" colspan="3" style="text-align:center">${M(sim.cap)}</td></tr>
        ${sim.years.map(x => `<tr><th>第 ${x.y} 年</th><td class="num">${M(x.p10)}</td><td class="num"><strong>${M(x.p50)}</strong></td><td class="num">${M(x.p90)}</td></tr>`).join('')}
      </tbody></table></div>
      <p class="etf-sub" style="margin-top:8px">方法：以 ${sim.from} 至 ${sim.to} 每月 9 大資產類別真實回報，按此組合的資產比重合成每月回報；每次模擬隨機抽取連續 12 個月為一個區塊，接駁成 ${sim.H} 年（保留市況連續性），共 10,000 次。每月平均回報調整至研究部 12 個月預期回報 ${sim.er.toFixed(1)}%，波動、極端月份及資產相關性維持歷史實況。每月提取額每年按${sim.infl ? ` ${esc(sim.infl.src)} ${sim.infl.v.toFixed(1)}%` : '通脹 0%（沒有數據）'}上調。年期按客戶輸入四捨五入至 ${sim.H} 年。結果為模型推算，並非保證；實際回報可能更差。</p>`;
  }

  // =========================================================================
  // 組合穿透分析：ETF → 實際持有的股票、行業、上市地；ETF 之間重疊
  // =========================================================================
  const HOLD = {};
  let HOLD_INDEX = null;
  function loadHoldIndex() {
    if (HOLD_INDEX) return Promise.resolve(HOLD_INDEX);
    return fetch('data/holdings_index.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : { funds: {} })).catch(() => ({ funds: {} })).then(j => (HOLD_INDEX = j));
  }
  function loadHold(t) {
    if (HOLD[t] !== undefined) return Promise.resolve(HOLD[t]);
    return fetch(`data/holdings/${encodeURIComponent(t)}.json`, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null).then(j => (HOLD[t] = j));
  }
  const normKey = sym => {
    let x = String(sym || '').trim().toUpperCase().split(' ')[0];
    const m = x.match(/^(.*)\.([A-Z]{1,3})$/);
    x = m && LT_SUFFIX.has(m[2]) ? m[1] : x.replace(/[.\-/]/g, '');
    return /^\d+$/.test(x) ? (x.replace(/^0+/, '') || '0') : x;
  };
  const LT_SUFFIX = new Set(['HK', 'SS', 'SZ', 'TW', 'TWO', 'KS', 'KQ', 'T', 'L', 'PA', 'DE', 'F', 'AS', 'SW', 'TO', 'AX', 'NS', 'BO', 'SA', 'MC', 'MI', 'ST', 'CO', 'HE', 'OL', 'SI', 'JK', 'BK', 'KL', 'MX', 'JO']);
  const SEC_ZH = { technology: '資訊科技', financial_services: '金融', healthcare: '醫療保健', consumer_cyclical: '非必需消費', communication_services: '通訊服務',
    industrials: '工業', consumer_defensive: '必需消費', energy: '能源', utilities: '公用事業', realestate: '地產', basic_materials: '原材料' };
  const ASSET_ZH = { stock: '股票', bond: '債券', cash: '現金', other: '商品及其他', preferred: '優先股', convertible: '可換股債' };
  function assetMix(e, p) {
    const a = p && p.alloc;
    if (a && Object.keys(a).length) {
      const tot = Object.values(a).reduce((x, y) => x + (y > 0 ? y : 0), 0) || 100;
      return Object.fromEntries(Object.entries(a).filter(([, v]) => v > 0).map(([k, v]) => [k, v / tot]));
    }
    if (e.cat === 'ust_cash') return /現金|T-Bill|貨幣/.test(e.sub || '') ? { cash: 1 } : { bond: 1 };
    if (e.cat === 'commodity') return { other: 1 };
    return { stock: 1 };
  }
  let ltToken = 0;
  function renderLookthrough(rows, m) {
    const host = $('etf-lookthrough');
    if (!host) return;
    const tok = ++ltToken;
    const live = rows.map((r, i) => ({ t: r.t, w: m.W[i] })).filter(x => x.w > 0);
    host.innerHTML = '<p class="etf-sub">載入持股數據中…</p>';
    Promise.all([loadProfiles(), loadHoldIndex(), ...live.map(x => loadHold(x.t))]).then(() => {
      // 基金中的基金（如 AOR 持有其他 ETF）：展開一層
      const inner = new Set();
      live.forEach(x => (HOLD[x.t] && HOLD[x.t].h || []).forEach(h => { if (S.byT[h[0]] && h[0] !== x.t) inner.add(h[0]); }));
      return Promise.all([...inner].map(loadHold));
    }).then(() => {
      if (tok !== ltToken) return;
      const pf = (PROFILES && PROFILES.profiles) || {};
      const asset = {}, sector = {}, ctry = {}, stocks = {};
      let eqTot = 0, eqCov = 0, ctryCov = 0;
      const fundInfo = [];
      const addStock = (h, wPort, via) => {
        const k = h[5] || normKey(h[0]);
        if (!k) return;
        const o = stocks[k] || (stocks[k] = { n: h[1], s: h[0], w: 0, via: {} });
        o.w += wPort; o.via[via] = (o.via[via] || 0) + wPort;
        if (h[3]) { ctry[h[3]] = (ctry[h[3]] || 0) + wPort; ctryCov += wPort; }
      };
      live.forEach(x => {
        const e = S.byT[x.t] || {}, p = pf[x.t] || {};
        const mix = assetMix(e, p);
        Object.entries(mix).forEach(([k, v]) => { asset[k] = (asset[k] || 0) + x.w * v; });
        const eqW = x.w * ((mix.stock || 0) + (mix.preferred || 0));
        eqTot += eqW;
        if (eqW > 0 && p.sectors && p.sectors.length) {
          const st = p.sectors.reduce((a, s2) => a + s2.w, 0) || 100;
          p.sectors.forEach(s2 => { const zh = SEC_ZH[s2.k] || s2.k; sector[zh] = (sector[zh] || 0) + eqW * s2.w / st; });
        } else if (eqW > 0) {
          sector['沒有數據'] = (sector['沒有數據'] || 0) + eqW;
        }
        const H = HOLD[x.t];
        if (H && eqW > 0) {
          let cov = 0;
          H.h.forEach(h => {
            const sub = HOLD[h[0]];
            if (S.byT[h[0]] && sub && sub.h && h[0] !== x.t) {
              sub.h.forEach(hh => { addStock(hh, x.w * h[2] / 100 * hh[2] / 100, x.t); cov += h[2] / 100 * hh[2]; });
            } else {
              addStock(h, x.w * h[2] / 100, x.t); cov += h[2];
            }
          });
          eqCov += Math.min(eqW, x.w * cov / 100);
        }
        fundInfo.push({ t: x.t, w: x.w, H, eqW });
      });
      const pctS = v => `${(v * 100).toFixed(v * 100 >= 10 ? 1 : 2)}%`;
      const top = Object.values(stocks).sort((a, b) => b.w - a.w).slice(0, 15);
      const big = top.filter(o => o.w >= 0.05);
      const covShare = eqTot > 0 ? eqCov / eqTot : 0;
      // 重疊：兩隻股票 ETF 共同持有部分（按各自權重取較小者加總）
      const eqFunds = fundInfo.filter(f => f.H && f.eqW > 0);
      const pairs = [];
      for (let a = 0; a < eqFunds.length; a++) for (let b = a + 1; b < eqFunds.length; b++) {
        const A = {}, Bm = {};
        eqFunds[a].H.h.forEach(h => { A[h[5]] = (A[h[5]] || 0) + h[2]; });
        eqFunds[b].H.h.forEach(h => { Bm[h[5]] = (Bm[h[5]] || 0) + h[2]; });
        let ov = 0; const common = [];
        Object.keys(A).forEach(k => { if (Bm[k]) { const v = Math.min(A[k], Bm[k]); ov += v; common.push([k, v]); } });
        if (ov >= 5) pairs.push({ a: eqFunds[a], b: eqFunds[b], ov, common: common.sort((x, y) => y[1] - x[1]).slice(0, 4).map(c => (stocks[c[0]] || {}).s || c[0]), partial: !(eqFunds[a].H.full && eqFunds[b].H.full) });
      }
      pairs.sort((x, y) => y.ov - x.ov);
      const srcBadge = f => {
        if (!f.H) return TB('r', { src: '沒有持股數據', check: '此 ETF 未能穿透' });
        return f.H.full ? TB('g', { src: f.H.src, date: f.H.asof || '', check: `完整持股 ${f.H.n} 項，覆蓋 ${f.H.cov.toFixed(0)}% 資產` })
          : TB('s', { src: f.H.src, check: `只有頭 ${f.H.n} 大持股，覆蓋約 ${f.H.cov.toFixed(0)}% 資產`, note: '其餘持股未能穿透' });
      };
      const bar = (obj, tot) => Object.entries(obj).filter(([, v]) => v > 0.0005).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<tr><th>${esc(k)}</th><td class="num">${pctS(v)}</td><td class="lt-bar-cell"><span class="lt-bar" style="width:${Math.min(100, v / (tot || 1) * 100).toFixed(1)}%"></span></td></tr>`).join('');
      const ctryKnown = Object.values(ctry).reduce((a, v) => a + v, 0);
      host.innerHTML = `
        <div class="lt-summary">
          <div class="lt-stat"><span class="etf-sub">股票部分</span><strong>${pctS(eqTot)}</strong></div>
          <div class="lt-stat"><span class="etf-sub">可穿透至個股</span><strong>${(covShare * 100).toFixed(0)}%</strong><span class="etf-sub">（股票部分）</span></div>
          <div class="lt-stat"><span class="etf-sub">最大單一股票</span><strong>${top[0] ? `${esc(top[0].n)} ${pctS(top[0].w)}` : '沒有數據'}</strong></div>
        </div>
        ${big.length ? `<div class="chk-warn" style="margin:8px 0">⚠ 單一股票佔組合超過 5%：${big.map(o => `${esc(o.n)} ${pctS(o.w)}`).join('、')}（經多隻 ETF 重複持有）</div>` : ''}
        ${covShare < 0.6 && eqTot > 0 ? `<p class="etf-sub">部分 ETF 只有頭 10 大持股數據，以下個股及上市地只反映可穿透部分；行業分佈按基金整體行業比重計算，覆蓋全部股票部分。</p>` : ''}
        <div class="grid-2 lt-grid">
          <div>
            <h4 class="sub-h">組合實際持有的頭 15 隻股票</h4>
            <div class="table-scroll"><table class="mini-table lt-table"><thead><tr><th>股票</th><th class="num">佔組合</th><th>經由</th></tr></thead><tbody>
              ${top.map(o => `<tr><th>${esc(o.n)}<span class="etf-sub"> ${esc(o.s)}</span></th><td class="num"><strong>${pctS(o.w)}</strong></td><td class="etf-sub">${Object.entries(o.via).sort((a, b) => b[1] - a[1]).map(([t, v]) => `${esc(tkr(t))} ${pctS(v)}`).join('、')}</td></tr>`).join('') || '<tr><td colspan="3" class="na">沒有數據</td></tr>'}
            </tbody></table></div>
          </div>
          <div>
            <h4 class="sub-h">資產類別</h4>
            <table class="mini-table lt-table"><tbody>${bar(Object.fromEntries(Object.entries(asset).map(([k, v]) => [ASSET_ZH[k] || k, v])), 1)}</tbody></table>
            <h4 class="sub-h" style="margin-top:12px">股票部分行業分佈</h4>
            <table class="mini-table lt-table"><tbody>${bar(sector, eqTot)}</tbody></table>
            <h4 class="sub-h" style="margin-top:12px">股票上市／註冊地 <span class="etf-sub">（已識別 ${eqTot > 0 ? (ctryKnown / eqTot * 100).toFixed(0) : 0}% 股票部分）</span></h4>
            <table class="mini-table lt-table"><tbody>${bar(ctry, ctryKnown) || '<tr><td class="na">沒有數據</td></tr>'}</tbody></table>
          </div>
        </div>
        <h4 class="sub-h" style="margin-top:14px">ETF 之間的持股重疊</h4>
        ${pairs.length ? `<table class="mini-table lt-table"><thead><tr><th>ETF 組合</th><th class="num">重疊</th><th>主要共同持股</th></tr></thead><tbody>${pairs.slice(0, 8).map(p2 => `<tr><th>${esc(tkr(p2.a.t))} × ${esc(tkr(p2.b.t))}</th><td class="num"><strong>${p2.ov.toFixed(0)}%</strong>${p2.partial ? '<span class="etf-sub">（只計頭 10 大）</span>' : ''}</td><td class="etf-sub">${p2.common.map(esc).join('、')}</td></tr>`).join('')}</tbody></table>
          <p class="etf-sub">重疊＝兩隻 ETF 共同持有的股票，按各自權重取較小者加總。重疊愈高，分散效果愈低。</p>` : '<p class="etf-sub">組合內股票 ETF 之間沒有明顯重疊（低於 5%），或持股數據不足。</p>'}
        <h4 class="sub-h" style="margin-top:14px">持股數據來源</h4>
        <div class="lt-src">${fundInfo.map(f => `<span>${esc(tkr(f.t))}${srcBadge(f)}<span class="etf-sub"> ${f.H ? (f.H.full ? `完整 ${f.H.n} 項${f.H.asof ? `（${esc(f.H.asof)}）` : ''}` : `頭 ${f.H.n} 大 · ${f.H.cov.toFixed(0)}%`) : '沒有數據'}</span></span>`).join('')}</div>`;
    });
  }

  // =========================================================================
  // ETF 詳細資料（客戶說明頁）
  // =========================================================================
  let PROFILES = null;
  let profilesLoading = null;
  function loadProfiles() {
    if (PROFILES) return Promise.resolve(PROFILES);
    if (!profilesLoading) {
      profilesLoading = fetch('data/etf_profiles.json', { cache: 'no-cache' })
        .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then(j => {
          PROFILES = j;
          const pf = j.profiles || {};
          (S.d ? S.d.etf.etfs : []).forEach(e => { const p = pf[e.t]; e.aum_usd = p && isNum(p.aum_usd) ? p.aum_usd : null; });
          return j;
        })
        .catch(err => { console.warn('etf_profiles.json', err); PROFILES = { profiles: {}, metadata: {} }; return PROFILES; });
    }
    return profilesLoading;
  }

  const SECTOR_ZH = {
    technology: '資訊科技', financial_services: '金融', healthcare: '醫療保健', consumer_cyclical: '非必需消費',
    consumer_defensive: '必需消費', communication_services: '通訊服務', industrials: '工業', energy: '能源',
    utilities: '公用事業', realestate: '房地產', basic_materials: '原材料',
  };
  const RATING_ZH = { us_government: '美國政府', aaa: 'AAA', aa: 'AA', a: 'A', bbb: 'BBB', bb: 'BB', b: 'B', below_b: 'B 以下', other: '其他/未評級' };
  const ALLOC_ZH = { stock: '股票', bond: '債券', cash: '現金', preferred: '優先股', convertible: '可換股/掛鈎票據', other: '其他' };
  const CC_UNDERLYING = { '標普500類': '標普500 成份股', '納指100類': '納指100 成份股', '港股類': '港股指數成份股', '美股類': '美國大型股', '其他': '相關指數/債券' };

  function strategyZh(e) {
    const sub = e.sub || '';
    if (e.cat === 'structured') {
      const L = isNum(e.lev) ? Math.abs(e.lev) : 2;
      if (sub === '單一股票期權收益') return '單一股票期權收益策略：透過衍生工具持有單一股票（或一籃子同類基金）的合成倉位，並沽出認購期權收取期權金，以月派或週派形式派發。派息率極高，但大部分來自期權金及資本返還；股價大升時上行被封頂，大跌時則全數承受，資產淨值長期往往下降。';
      if (sub === '緩衝/界定回報') return '緩衝／界定回報策略：以期權組合為相關指數提供預設的下跌緩衝（例如首 10%–15% 跌幅），代價是回報上限（cap）。緩衝及上限只適用於整個結果期（多為 1 年），中途買入或賣出的實際保障會不同；階梯式產品則把多個不同月份的結果期混合，減少入市時間的影響。';
      if (sub === '波動率') return '波動率產品：追蹤 VIX 期貨指數而非 VIX 指數本身。市況恐慌時可短時間急升，但平時期貨展期成本令價格長期大幅下滑，只適合極短線對沖或交易。';
      return `每日重設槓桿／反向策略：目標是每日回報為相關${sub.includes('單一股票') ? '股票' : '指數／資產'}單日回報的 ${e.lev > 0 ? '' : '負 '}${L} 倍，每日收市重設。持有超過一日，回報會因複利偏離「${L} 倍」。簡單例子：指數第一日升 10%、第二日跌 10%，兩日後指數跌 1%；${L} 倍產品則是先升 ${L * 10}%、再跌 ${L * 10}%，兩日後跌 ${((1 - (1 + L / 10) * (1 - L / 10)) * 100).toFixed(0)}%。波動越大、持有越久，損耗越明顯，只適合短線買賣並需每日監察。`;
    }
    if (e.cat === 'multi_asset') {
      if (sub === '全天候/風險平價') return '全天候／風險平價策略：按「風險」而非金額分配資產。股票波動大，所以只佔較少資金；債券、通脹掛鈎債及黃金／商品波動較細，透過較多資金（部分以期貨加槓桿）令各類資產對組合風險的貢獻相若。例子：傳統 60/40 組合約九成波動來自股票，風險平價則希望經濟增長、衰退、通脹、通縮四種環境下都不會只靠一種資產。債券與股票同跌時（如 2022 年）表現會受壓。';
      if (sub === '股債平衡') return '股債平衡配置：按固定比例持有股票及債券 ETF（例如 60% 股票、40% 債券），定期自動再平衡。一隻 ETF 即完成基本資產配置，股票比例越高，回報及波動越大。';
      if (sub === '回報疊加') return '回報疊加（Return Stacking）策略：以期貨在同一筆資金上疊加兩種曝險。例子：每 100 元持有約 90 元股票，再以期貨加約 60 元債券曝險（90/60），即 100 元做到約 150 元的投資效果。分散程度提高，但屬槓桿運用，兩種資產同跌時虧損會放大。';
      if (sub === '管理期貨/宏觀') return '管理期貨（趨勢跟蹤）策略：以股票、債券、外匯及商品期貨跟隨價格趨勢做多或做空。在持續的大跌市或通脹急升時（如 2022 年）往往表現突出，但市況反覆、無明確趨勢時會連續虧損，與股債相關性低，適合作分散用途。';
      return '對沖／尾部保護策略：透過認沽期權、做空高貝塔股票、市場中性或併購套利等方法，降低組合在大跌市的損失。平穩或上升市況下回報通常偏低甚至持續損耗，屬「保險」性質，宜作小比重配置。';
    }
    switch (e.cat) {
      case 'broad':
        if (sub === '動量因子') return '動量因子策略：按過去 6–12 個月股價升幅（部分經波動調整）挑選近期最強勢的股票，定期（多為每半年）重新篩選換股。例子：某股票過去一年升幅排名前列，下次調整時便會被納入或加重；轉弱就被剔除。牛市延續時往往跑贏大盤，但市場風格急轉（例如強勢股突然回落）時可大幅落後，持股亦較集中於當時的熱門行業。';
        if (sub === '質素因子') return '質素因子策略：挑選股本回報率高、盈利穩定、負債低的公司。熊市時一般較抗跌，長線表現穩健；但在低質素股急彈的反彈初期可能落後大盤。';
        if (sub === '低波動因子') return '低波動因子策略：挑選股價波動最低的股票，常集中於公用、必需消費及醫療等防守板塊。跌市時跌幅一般較小，但大牛市時明顯跑輸，對利率上升亦較敏感。';
        if (sub === '價值因子') return '價值因子策略：按市盈率、市賬率或自由現金流收益率等估值指標，挑選相對便宜的股票。估值修復或經濟復甦時表現較好，但可能長時間落後增長股。';
        if (sub === '多因子/等權') return '多因子／等權策略：同時考慮多個因子，或每隻成份股權重相同，以減低對少數超大型股的集中度。大型科技股領漲時會跑輸市值加權指數。';
        return '指數型被動投資：按指數規則（多為市值加權）持有成份股，目標貼近指數回報。費用低、持股分散，適合作為組合核心長線持倉。';
      case 'region':
        return `單一國家／地區股票（${sub}）：回報主要受當地經濟周期、企業盈利、政策及匯率變動影響。適合用作區域戰術配置，宜控制單一市場比重。`;
      case 'theme':
        if (sub === '虛擬資產') return '虛擬資產現貨 ETF：直接持有加密貨幣並由託管人保管，價格波動極大，24 小時交易市場與港股交易時段存在差異。屬複雜產品，只適合能承受極高風險的投資者。';
        if (sub === '板塊') return '單一行業板塊 ETF：持有指定行業的大型公司，用作行業輪動或增減特定板塊曝險。表現與行業景氣周期高度相關。';
        return `主題／行業 ETF（${sub}）：集中投資於相關產業鏈公司，增長潛力較高，但估值、集中度及波動風險亦較大。宜作衛星配置，比重一般不超過組合 5%–10%。`;
      case 'covered_call':
        return `指數備兌（Covered Call）策略：持有${CC_UNDERLYING[sub] || '相關資產'}，同時沽出認購期權收取期權金，以提供較高且穩定的派息。代價是升市時回報被封頂；跌市時期權金只能抵銷部分跌幅。派息率高不代表總回報高，部分派息可能來自資本。`;
      case 'dividend_income':
        if (sub === 'REITs') return '房地產投資信託：主要收入為租金，大部分可分派收入用作派息。對利率變化敏感，加息周期估值受壓。';
        if (sub === '優先股/信貸') return '高收益信貸／優先股／浮息貸款：票息較高，但信貸及違約風險較高，經濟放緩時價格可能明顯下跌。浮息貸款的票息隨短期利率上調。';
        if (sub === '投資級債' || sub === '債券') return '投資級債券：以票息收入為主，信貸質素較高。價格與利率反向變動，存續期越長，利率敏感度越高。';
        if (sub === '股息增長') return '股息增長策略：持有連續多年提高派息的公司，重視盈利質素及派息可持續性，而非單純追求高息率。';
        return '高股息策略：篩選股息率較高或派息穩定的公司，偏重金融、能源、公用、電訊等價值及防守板塊，提供較穩定的現金流，但科技成長股比重較低。';
      case 'commodity':
        if (e.fut) return '期貨型商品 ETF：透過期貨合約追蹤商品價格，需定期展期換月。期貨升水（contango）時會產生展期損耗，長期回報可明顯偏離現貨價格。屬複雜產品。';
        if (sub === '黃金' || sub === '貴金屬') return '實物貴金屬 ETF：基金持有實物金屬並存放於金庫，價格貼近現貨。用作對沖通脹、美元及地緣政治風險，本身不產生利息或股息。';
        return '商品相關 ETF：回報與商品價格掛鈎，波動較大。';
      case 'ust_cash':
        if (sub === '現金/T-Bill') return '短期美國國庫券／浮息票據：存續期極短、利率風險極低，收益基本跟隨聯儲局政策利率。適合作現金管理及流動性儲備。';
        if (sub === '貨幣市場') return '貨幣市場 ETF：投資短期存款及貨幣市場工具，波動極低，收益隨短期利率浮動。多為累積型（不派息，回報反映於價格）。';
        if (sub === '短債 1-3年') return '短年期美國國債（1–3 年）：利率風險低，收益高於現金但低於長債，適合保守收息。';
        if (sub === '中債 3-10年') return '中年期美國國債：平衡收益與利率風險，常用作股票組合的防守部分。';
        if (sub === '長債 10年+') return `長年期美國國債：存續期約 ${isNum(e.dur) ? e.dur.toFixed(0) : '15+'} 年，即利率每變動 1%，價格大約反向變動 ${isNum(e.dur) ? e.dur.toFixed(0) : '15+'}%。減息或經濟衰退時升值潛力大，但加息周期跌幅亦大。`;
        if (sub === '通脹掛鈎 TIPS') return '通脹掛鈎國債（TIPS）：本金隨美國 CPI 調整，可對沖通脹上升風險；實質利率上升時價格仍會下跌。';
        if (sub === '目標到期 iBonds') return `目標到期國債 ETF：只持有 ${e.mat || ''} 年到期的美國國債，基金於 ${e.mat || ''} 年 12 月清盤並派回現金。持有至到期的回報接近買入時的到期收益率，性質類似直接持有一隻國債，但更分散、入場門檻更低。`;
        return '美國國債 ETF。';
      default:
        return '';
    }
  }

  function risksZh(e) {
    const r = [];
    const add = s => r.push(s);
    if (e.cat === 'multi_asset') {
      add('策略風險：回報取決於管理人或指數規則的資產配置及模型，可能長時間落後傳統股票或股債組合。');
      if (['全天候/風險平價', '回報疊加', '管理期貨/宏觀'].includes(e.sub)) add('衍生工具及槓桿風險：以期貨或掉期取得部分曝險，股債同跌時虧損可能放大；部分產品屬證監會定義的複雜產品，分銷前須留意相關規定。');
      if (e.sub === '對沖/尾部保護') add('持續損耗：期權金及對沖成本令產品在平穩或上升市況下回報偏低。');
      if (e.inception && (Date.now() - new Date(e.inception + '-01')) / (365.25 * 864e5) < 3) add('歷史紀錄短：成立不足 3 年，未經歷完整市場周期。');
      add('利率及信貸風險：持有債券部分受利率變動影響。');
      return r;
    }
    if (e.cat === 'structured') {
      add(`複雜產品：屬證監會定義的複雜產品，分銷時須確保交易適合客戶，並提供有關產品重要資料及警告聲明${e.m === 'US' ? '；此產品在海外上市、未經證監會認可，分銷前須留意證監會對非認可複雜產品的相關規定' : ''}。`);
      if (isNum(e.lev)) { add('複利損耗：每日重設，持有多於一日的回報可大幅偏離目標倍數，波動市況下即使相關指數回到原點，產品亦可能錄得虧損。'); add(`槓桿虧損放大：相關資產單日下跌 ${(100 / Math.abs(e.lev)).toFixed(0)}% 已足以令 ${Math.abs(e.lev)} 倍產品接近歸零。`); }
      if (e.sub === '單一股票槓桿/反向' || e.sub === '單一股票期權收益') add('單一股票集中風險：只追蹤一隻股票，業績、監管或突發消息可令價格單日大幅波動。');
      if (e.sub === '單一股票期權收益') add('派息侵蝕本金：高派息很大部分屬資本返還，資產淨值可長期下降；股價急升時上行被封頂。');
      if (e.sub === '緩衝/界定回報') add('緩衝及上限只適用於完整結果期；中途買入的實際保障及上限可能與標示不同，跌幅超過緩衝部分仍會虧損。');
      if (e.sub === '波動率' || e.sub === '債券/商品/加密槓桿') add('期貨展期成本：以期貨為基礎，期貨曲線正價差時長期持有會出現顯著損耗。');
      add('交易對手及衍生工具風險：透過掉期或期貨達成目標倍數，市況極端時可能暫停增設、終止或提前清盤。');
      if (e.ccy !== 'HKD') add(`匯率風險：以 ${e.ccy || '外幣'} 交易。`);
      return r;
    }
    if (['broad', 'region', 'theme', 'covered_call'].includes(e.cat) || ['股息股', '股息增長', '港股高息', '亞太高息', '港美高息', 'REITs'].includes(e.sub)) add('市場風險：股票價格可大幅波動，可能損失本金。');
    if (e.cat === 'region') add('國家／集中風險：單一市場的政治、政策及監管變化影響較大。');
    if (e.cat === 'theme') add('主題集中風險：持股集中於少數行業，估值偏高時回調幅度可能遠大於大盤。');
    if (e.cat === 'covered_call') { add('上行受限：升市時期權被行使，回報明顯落後於相關指數。'); add('派息可能來自資本：高派息或令資產淨值逐步下降。'); }
    if (e.cat === 'ust_cash' || ['投資級債', '債券', '優先股/信貸'].includes(e.sub)) add('利率風險：利率上升時債券價格下跌，存續期越長跌幅越大。');
    if (e.sub === '優先股/信貸') add('信貸／違約風險：經濟下行時違約率上升，價格及派息可能下調。');
    if (e.fut) add('期貨展期風險：展期成本可令回報偏離現貨價格，屬 SFC 複雜產品。');
    if (e.va) add('虛擬資產風險：價格波動極大，監管、託管及網絡安全風險高，屬複雜產品。');
    if (e.cat === 'commodity' && !e.fut) add('商品價格風險：不產生收益，價格受美元、實質利率及供求影響。');
    const ccy = e.ccy || (e.m === 'HK' ? 'HKD' : 'USD');
    if (e.m === 'US' || ['region', 'theme'].includes(e.cat) || /美股|納指|標普|美國/.test(e.zh)) add(`匯率風險：相關資產以非港元計價；以 ${ccy} 交易，客戶以其他貨幣計算回報時需考慮匯率變動。`);
    const adv = advUsd(e);
    if (isNum(adv) && adv < 1e6) add('流動性風險：日均成交額偏低，買賣差價可能較闊，大額交易宜用限價盤或透過莊家報價。');
    add('追蹤誤差：基金表現可能因費用、現金拖累及抽樣複製而偏離指數。');
    return r;
  }

  function suggestedPrr(e) {
    if (e.cat === 'multi_asset') return e.sub === '股債平衡' ? (/30\/70|40\/60/.test(e.zh) ? 'R2' : 'R3') : (e.sub === '回報疊加' || /槓桿/.test(e.zh) ? 'R4' : 'R3');
    if (e.cat === 'structured') return e.sub === '緩衝/界定回報' ? 'R4' : 'R5';
    if (e.va || (e.cat === 'commodity' && e.fut)) return 'R5';
    if (e.cat === 'theme' || e.cat === 'region') return (e.vol1y || 0) > 30 ? 'R5' : 'R4';
    if (e.cat === 'covered_call' || e.cat === 'broad') return 'R4';
    if (e.cat === 'commodity') return 'R4';
    if (e.sub === '優先股/信貸' || e.sub === 'REITs' || /股息|高息/.test(e.sub)) return e.sub === '優先股/信貸' ? 'R3' : 'R4';
    if (e.cat === 'ust_cash') {
      if (['現金/T-Bill', '貨幣市場'].includes(e.sub)) return 'R1';
      if (['短債 1-3年', '目標到期 iBonds'].includes(e.sub)) return 'R2';
      return 'R3';
    }
    return 'R2';
  }

  function taxCompliance(e) {
    const out = [];
    const res = (S.client && S.client.residency) || 'HK';
    const ti = taxInfo(e, res);
    out.push(`<strong>按客戶身份（${(RES[res] || RES.HK).zh}）：</strong>${res === 'US' ? ti.note : `派息稅率約 ${ti.rate.toFixed(ti.rate % 1 ? 1 : 0)}%，稅後派息率約 ${pct(atYld(e, res), 2)}。${ti.note}`}`);
    if (e.m === 'US') {
      out.push('美國上市及註冊基金：非美國人士身故時，所持美國資產超過 US$60,000 部分或須繳交美國遺產稅（最高 40%）。');
      out.push('股息預扣稅：一般為 30%（香港居民無稅務協定優惠）；國債利息部分可按「利息相關股息」豁免，視乎基金申報。');
      out.push('需填寫 W-8BEN 表格；非證監會認可基金，一般只適合專業投資者或經適當性評估後透過私人銀行／券商購買。');
    } else {
      out.push('香港上市，一般為證監會認可基金，可向零售投資者銷售（仍須進行適當性評估）。');
      out.push('香港買賣 ETF 豁免印花稅；香港本地不徵收股息及資本增值稅，但基金層面或已被投資市場預扣稅項（如美股股息 30%）。');
      out.push('留意交易櫃台（港元／美元／人民幣）及莊家提供的流通量。');
    }
    if (e.cat === 'covered_call' || e.sub === 'REITs') out.push('派息政策：基金可酌情從資本中派息，須向客戶披露此舉可能令每單位資產淨值即時減少。');
    if (e.fut || e.va) out.push('屬證監會定義的「複雜產品」，銷售時須額外解釋產品特性及風險，並確保客戶具備相關知識。');
    return out;
  }

  function fmtUsdShort(v) {
    return v >= 1e9 ? `$${(v / 1e9).toFixed(v >= 1e10 ? 0 : 1)}B` : v >= 1e7 ? `$${(v / 1e6).toFixed(0)}M` : `$${(v / 1e6).toFixed(1)}M`;
  }

  function fmtAum(v, ccy, usd) {
    if (!isNum(v)) return '沒有數據';
    const sym = ccy === 'HKD' ? 'HK$' : ccy === 'USD' ? 'US$' : ccy === 'CNY' ? '人民幣 ' : `${ccy || ''} `;
    const s = v >= 1e12 ? `${sym}${(v / 1e12).toFixed(2)}T` : v >= 1e9 ? `${sym}${(v / 1e9).toFixed(2)}B` : `${sym}${(v / 1e6).toFixed(1)}M`;
    if (ccy === 'USD' || !isNum(usd)) return s;
    return `${s}<div class="etf-sub" style="font-size:.7rem">≈US$${usd >= 1e9 ? (usd / 1e9).toFixed(2) + 'B' : (usd / 1e6).toFixed(1) + 'M'}</div>`;
  }

  function bars(list, labelMap, color) {
    if (!list || !list.length) return '<p class="etf-sub">數據源未提供</p>';
    const max = Math.max(...list.map(x => x.w || 0), 1);
    return `<div class="hbar-list">${list.map(x => `<div class="hbar-row"><span class="hbar-label">${esc((labelMap && labelMap[x.k]) || x.k)}</span>
      <span class="hbar-track"><span class="hbar-fill" style="width:${(x.w / max) * 100}%;background:${color}"></span></span><span class="hbar-val">${x.w.toFixed(1)}%</span></div>`).join('')}</div>`;
  }

  function infoRow(k, v) { return `<tr><th>${k}</th><td>${v}</td></tr>`; }

  async function showDetail(t) {
    const e = S.byT[t];
    if (!e) return;
    const modal = $('etf-modal');
    modal.hidden = false;
    document.body.classList.add('modal-open');
    $('etf-modal-title').textContent = `${tkr(e.t)} · ${e.zh}`;
    $('etf-modal-sub').innerHTML = `${esc(e.name || '')} · ${e.m === 'HK' ? '香港交易所' : '美國交易所'} · ${esc(S.d.etf.categories[e.cat] || '')}／${esc(e.sub)} ${etfFlags(e)}`;
    $('etf-modal-body').innerHTML = '<p class="etf-sub">載入基金資料中…</p>';
    const P = await loadProfiles();
    const p = (P.profiles || {})[t] || {};
    const ccy = p.ccy || e.ccy;
    const now = new Date();
    const incep = p.inception || p.first_trade || e.inception;
    const incepD = incep ? new Date(incep) : null;
    const yrs = incepD ? (now - incepD) / (365.25 * 864e5) : p.years_listed;
    const under10 = !(yrs >= 9.95);
    const histNote = p.hist_start && incep && p.hist_start > incep.slice(0, 7) ? `（價格數據由 ${p.hist_start} 起）` : '';
    const longLabel = under10 ? `成立至今年化${histNote}` : '10 年年化總回報';
    const longVal = under10 ? p.ann_si : p.ann_10y;
    const er = (isNum(p.er_official) ? p.er_official : isNum(p.net_er) ? p.net_er : p.er);

    const kpis = [
      kpi('資產規模 (AUM)', isNum(p.aum_usd) ? fmtAum(p.aum, p.fund_ccy, p.aum_usd) + tAum(p) : '沒有數據', isNum(p.aum_usd) ? `${esc(p.aum_note || p.family || '')}<div class="etf-sub" style="font-size:.66rem">${p.aum_src ? `數據源：${esc(p.aum_src)}${p.aum_asof ? `（截至 ${esc(p.aum_asof)}）` : ''}` : '數據源：Yahoo Finance，或較發行商最新月報滯後'}</div>` : esc(p.aum_note || '數據源未提供，請參閱發行商月報')),
      kpi('總開支比率', isNum(er) ? `${er.toFixed(2)}%${tEr(p, er)}` : '沒有數據', !isNum(er) ? '數據源未提供，請參閱產品資料概要 (KFS)' : `${p.er_src && isNum(p.er_official) ? `數據源：${esc(p.er_src)}` : '數據源：Yahoo Finance'}${isNum(p.turnover) ? ` · 組合周轉率 ${p.turnover.toFixed(0)}%` : ''}`),
      kpi('成立日期', incep || '沒有數據', isNum(yrs) ? `已成立 ${yrs.toFixed(1)} 年` : ''),
      kpi(longLabel, `<span class="${cls(longVal)}">${pct(longVal, 2, true)}</span>`, under10 ? `成立未滿 10 年 · 成立於 ${incep || '沒有數據'}` : `成立至今年化 ${pct(p.ann_si, 2, true)}`),
      kpi('TTM 派息率', pct(e.yld, 2) + tYld(e), `${esc(e.freq || '')}${isNum(e.yld_special) ? ` · 另有特別分派 ${e.yld_special.toFixed(1)}%` : ''}${e.yld_src ? `<div class="etf-sub" style="font-size:.66rem">數據源：${esc(e.yld_src)}</div>` : ''}`),
      kpi('建議產品風險評級', suggestedPrr(e), '參考用，以分銷商／私銀評級為準'),
    ].join('');

    // 回報表
    const off = p.trailing_official || {};
    const retRows = [
      ['年初至今', e.ytd_tr ?? e.ytd, off.ytd],
      ['1 年', e.r1y, off.oneYear],
      ['3 年年化', p.ann_3y ?? e.r3y, off.threeYear],
      ['5 年年化', p.ann_5y ?? e.r5y, off.fiveYear],
      ['10 年年化', p.ann_10y, off.tenYear],
      [`成立至今年化${histNote}`, p.ann_si, null],
      ['成立至今累計', p.cum_si, null],
    ].map(([k, a, b]) => `<tr><th>${k}</th><td class="num ${cls(a)}">${pct(a, 2, true)}${tRet(a, b)}</td><td class="num ${cls(b)}">${pct(b, 2, true)}</td></tr>`).join('');

    // 風險
    const ro = (p.risk_official || []).filter(x => x.sd || x.sharpe || x.alpha || x.beta).map(x => `<tr><th>${esc(x.p)}</th><td class="num">${isNum(x.sd) ? x.sd.toFixed(2) + '%' : '沒有數據'}</td><td class="num">${x.sharpe ?? '沒有數據'}</td><td class="num">${x.alpha ?? '沒有數據'}</td><td class="num">${x.beta ?? '沒有數據'}</td></tr>`).join('');
    const winLbl = isNum(p.win_years) ? (p.win_years >= 9.9 ? '近 10 年' : `成立至今（${p.win_years} 年）`) : '';

    const holds = p.holdings && p.holdings.length
      ? `<table class="mini-table"><thead><tr><th>#</th><th>持倉</th><th class="num">比重</th></tr></thead><tbody>${p.holdings.map((h, i) => `<tr><td>${i + 1}</td><td>${esc(h.n || h.s)} <span class="etf-sub">${esc(h.s || '')}</span></td><td class="num">${isNum(h.w) ? h.w.toFixed(2) + '%' : '沒有數據'}</td></tr>`).join('')}</tbody></table>
         <div class="etf-sub">十大持倉合計 ${p.holdings.reduce((a, h) => a + (h.w || 0), 0).toFixed(1)}%</div>`
      : '<p class="etf-sub">數據源未提供持倉明細，請參閱發行商最新月報。</p>';
    const allocList = p.alloc ? Object.entries(p.alloc).map(([k, w]) => ({ k, w })).sort((a, b) => b.w - a.w) : null;
    const es = p.equity_stats || {};

    const links = [];
    links.push(`<a href="https://finance.yahoo.com/quote/${encodeURIComponent(e.t)}/profile" target="_blank" rel="noopener">Yahoo Finance 基金資料</a>`);
    if (e.m === 'HK') links.push(`<a href="https://www.hkex.com.hk/Market-Data/Securities-Prices/Exchange-Traded-Products/Exchange-Traded-Products-Quote?sym=${encodeURIComponent(tkr(e.t))}&sc_lang=zh-HK" target="_blank" rel="noopener">港交所產品頁</a>`);
    else links.push(`<a href="https://www.etf.com/${encodeURIComponent(e.t)}" target="_blank" rel="noopener">ETF.com</a>`);
    links.push(`<a href="https://www.google.com/search?q=${encodeURIComponent((e.name || e.t) + ' factsheet KFS')}" target="_blank" rel="noopener">搜尋發行商產品資料概要 / Factsheet</a>`);

    $('etf-modal-body').innerHTML = `
      <div class="kpi-grid">${kpis}</div>
      <section class="detail-sec px-sec">
        <div class="px-head">
          <h4>近 5 年走勢</h4>
          <div class="px-ctrls">
            <div class="segmented segmented-sm" id="px-range"><button type="button" data-v="1">1年</button><button type="button" data-v="3">3年</button><button type="button" data-v="5" class="active">5年</button></div>
            <div class="segmented segmented-sm" id="px-mode"><button type="button" data-v="a" class="active">股價（已調整派息）</button><button type="button" data-v="c">未調整股價</button></div>
          </div>
        </div>
        <div class="px-stats" id="px-stats"></div>
        <div class="chart-box" style="height:260px"><canvas id="etf-px-chart"></canvas></div>
        <div class="etf-sub" id="px-note"></div>
      </section>
      <section class="detail-sec">
        <div class="px-head"><h4>TradingView 對照圖</h4><button type="button" class="btn-link" id="tv-load">載入 TradingView 圖表</button></div>
        <div class="etf-sub">第二數據來源，用作對照上方走勢；圖表由 TradingView 提供，只供顯示。</div>
        <div id="tv-box" style="height:0"></div>
      </section>
      <div class="detail-grid">
        <section class="detail-sec">
          <h4>基本資料</h4>
          <table class="info-table">
            ${infoRow('基金公司／發行商', esc(p.family || '沒有數據'))}
            ${infoRow('上市地／交易所', `${e.m === 'HK' ? '香港' : '美國'}${p.exchange ? `（${esc(p.exchange)}）` : ''}`)}
            ${infoRow('交易貨幣', esc(ccy || '沒有數據'))}
            ${infoRow('基金類別（數據源）', esc(p.category || '沒有數據'))}
            ${infoRow('本平台分類', `${esc(S.d.etf.categories[e.cat] || '')}／${esc(e.sub)}${['multi_asset', 'structured'].includes(e.cat) ? '' : ` → ${esc(sleeveZh(e.sleeve))}`}`)}
            ${infoRow('現價', `${isNum(e.price) ? e.price : '沒有數據'} ${esc(e.ccy || '')}${tPrice(e)}`)}
            ${infoRow('每單位資產淨值', isNum(p.nav) && p.fund_ccy ? `${p.nav} ${esc(p.fund_ccy)} <span class="etf-sub">（數據源 NAV，日期可能較收市價滯後${p.fund_ccy !== e.ccy ? '；以基金基礎貨幣計' : ''}）</span>` : '沒有數據')}
            ${infoRow('20 日平均成交額', fmtAdv(e))}
            ${infoRow('52 週區間', `${e.lo52 ?? '沒有數據'} – ${e.hi52 ?? '沒有數據'}（距高位 ${pct(e.from_hi, 1)}）`)}
            ${infoRow('3 年 Beta', p.beta3y ?? '沒有數據')}
            ${isNum(e.dur) ? infoRow('約存續期', `${e.dur} 年`) : ''}${e.mat ? infoRow('到期年份', `${e.mat} 年 12 月`) : ''}
          </table>
        </section>
        <section class="detail-sec">
          <h4>投資策略</h4>
          <p>${esc(strategyZh(e))}</p>
          ${p.summary ? `<details><summary>基金官方投資目標（英文）</summary><p class="etf-sub" style="font-size:.76rem">${esc(p.summary)}</p></details>` : ''}
          <h4 style="margin-top:14px">主要風險</h4>
          <ul class="detail-list">${risksZh({ ...e, ccy }).map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        </section>
        <section class="detail-sec">
          <h4>回報表現</h4>
          <table class="mini-table"><thead><tr><th>期間</th><th class="num">本平台計算</th><th class="num">數據源公佈</th></tr></thead><tbody>${retRows}</tbody></table>
          <div class="etf-sub">總回報已計入派息再投資；${under10 ? `<strong>成立未滿 10 年，以成立至今（${incep || '沒有數據'}）年化代替 10 年年化。</strong>` : ''}</div>
          <h4 style="margin-top:14px">曆年回報</h4>
          <div class="chart-box" style="height:200px"><canvas id="etf-cal-chart"></canvas></div>
        </section>
        <section class="detail-sec">
          <h4>風險指標</h4>
          <table class="info-table">
            ${infoRow(`年化波幅（${winLbl}，月度）`, pct(p.vol_win, 2))}
            ${infoRow(`最大回撤（${winLbl}）`, `<span class="neg">${pct(p.mdd_win, 2)}</span>${p.mdd_date ? `（谷底 ${p.mdd_date}）` : ''}`)}
            ${infoRow('夏普比率（無風險利率假設 0%）', p.sharpe_win ?? '沒有數據')}
            ${infoRow('最佳／最差單月', `<span class="pos">${pct(p.best_month, 2, true)}</span> / <span class="neg">${pct(p.worst_month, 2)}</span>`)}
            ${infoRow('正回報月份比例', isNum(p.pos_months) ? `${p.pos_months}%` : '沒有數據')}
            ${infoRow('1 年波幅／1 年最大回撤（日線）', `${pct(e.vol1y, 1)} / ${pct(e.mdd1y, 1)}`)}
          </table>
          ${ro ? `<table class="mini-table" style="margin-top:8px"><thead><tr><th>數據源風險統計</th><th class="num">標準差</th><th class="num">夏普</th><th class="num">Alpha</th><th class="num">Beta</th></tr></thead><tbody>${ro}</tbody></table>` : ''}
        </section>
        <section class="detail-sec">
          <h4>派息紀錄</h4>
          <table class="info-table">
            ${infoRow('過去 12 個月派息率（經常性）', `${pct(e.yld, 2)}${e.yld_note ? ` <span class="etf-sub">（${esc(e.yld_note)}）</span>` : ''}${e.yld_info ? ` <span class="etf-sub">（${esc(e.yld_info)}）</span>` : ''}`)}
            ${e.yld_src ? infoRow('派息率數據源', esc(e.yld_src)) : ''}
            ${e.special_divs ? infoRow('特別分派（不計入派息率）', e.special_divs.map(d => `${d.date}：${d.amt} ${esc(ccy || '')}`).join('、') + `（相當於 ${pct(e.yld_special, 1)}；通常為資本增值分派，未必每年出現）`) : ''}
            ${infoRow('派息頻率', esc(e.freq || '沒有數據'))}
            ${infoRow('最近一次派息', e.last_div ? `${e.last_div.date}：${e.last_div.amt} ${esc(ccy || '')}` : '沒有數據')}
          </table>
          <div class="chart-box" style="height:170px;margin-top:8px"><canvas id="etf-div-chart"></canvas></div>
        </section>
        <section class="detail-sec">
          <h4>持倉與分佈</h4>
          ${holds}
          <div class="detail-two">
            <div><h5>行業分佈</h5>${bars(p.sectors, SECTOR_ZH, '#0F1E32')}</div>
            <div><h5>資產分佈</h5>${bars(allocList, ALLOC_ZH, '#9A7432')}
              ${p.bond_ratings ? `<h5 style="margin-top:10px">債券信貸評級</h5>${bars(p.bond_ratings, RATING_ZH, '#64748B')}` : ''}
              ${es.pe ? `<h5 style="margin-top:10px">估值（持股加權）</h5><div class="etf-sub">市盈率 ${es.pe} 倍 · 市賬率 ${es.pb ?? '沒有數據'} 倍 · 市銷率 ${es.ps ?? '沒有數據'} 倍</div>` : ''}
            </div>
          </div>
        </section>
        <section class="detail-sec detail-wide">
          <h4>稅務、合規與銷售須知</h4>
          <ul class="detail-list">${taxCompliance(e).map(x => `<li>${x.startsWith('<strong>') ? x : esc(x)}</li>`).join('')}</ul>
          <div class="etf-sub" style="margin-top:8px">資料來源：${links.join(' · ')}。基金數據更新：${esc((P.metadata || {}).updated_hkt || '沒有數據')}。
          本頁資料僅供參考，不構成要約或投資建議；買賣前請參閱基金銷售文件及產品資料概要（KFS）。</div>
        </section>
      </div>`;

    renderPriceChart(e, ccy, incep);
    $('tv-load').addEventListener('click', () => {
      const box = $('tv-box');
      box.style.height = '420px';
      const sym = e.t.endsWith('.HK') ? `HKEX:${parseInt(e.t, 10)}` : e.t;
      box.innerHTML = '<div class="tradingview-widget-container" style="height:100%;width:100%"><div class="tradingview-widget-container__widget" style="height:100%;width:100%"></div></div>';
      const sc = document.createElement('script');
      sc.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
      sc.async = true;
      sc.textContent = JSON.stringify({ autosize: true, symbol: sym, interval: 'W', range: '60M', timezone: 'Asia/Hong_Kong', theme: 'light', style: '1', locale: 'zh_TW', allow_symbol_change: false, hide_side_toolbar: true, support_host: 'https://www.tradingview.com' });
      box.firstChild.appendChild(sc);
      $('tv-load').remove();
    });

    // 曆年回報圖
    const cal = (p.calendar || []).slice(-10);
    if (cal.length) {
      makeChart('etf-cal-chart', {
        type: 'bar',
        data: { labels: cal.map(c => (c.ytd ? `${c.y} YTD` : String(c.y))), datasets: [{ data: cal.map(c => c.r), backgroundColor: cal.map(c => (c.r >= 0 ? '#0F766E' : '#B42318')) }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => `${c.parsed.y.toFixed(2)}%` } } },
          scales: { x: { ticks: { font: baseFont } }, y: { ticks: { font: baseFont, callback: v => `${v}%` } } } },
      });
    } else { $('etf-cal-chart').parentElement.innerHTML = '<p class="etf-sub">上市未滿一個完整年度。</p>'; }
    const dv = p.div_years || [];
    if (dv.length) {
      makeChart('etf-div-chart', {
        type: 'bar',
        data: { labels: dv.map(d => String(d.y)), datasets: [{ label: `每單位派息（${ccy || ''}）`, data: dv.map(d => d.amt), backgroundColor: '#C9A55C' }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { font: baseFont, boxWidth: 10 } },
          tooltip: { callbacks: { afterLabel: c => `派息 ${dv[c.dataIndex].n} 次` } } }, scales: { x: { ticks: { font: baseFont } }, y: { ticks: { font: baseFont } } } },
      });
    } else { $('etf-div-chart').parentElement.innerHTML = '<p class="etf-sub">此 ETF 不派息（累積型或不分派）。</p>'; }
  }

  function closeDetail() {
    $('etf-modal').hidden = true;
    document.body.classList.remove('modal-open');
    destroyChart('etf-cal-chart'); destroyChart('etf-div-chart'); destroyChart('etf-px-chart');
  }

  // ---- 近 5 年走勢（每週收市價；未有週線檔案時以月度總回報重建） ----
  const PX_CACHE = {};
  async function loadPx(e) {
    if (PX_CACHE[e.t]) return PX_CACHE[e.t];
    try {
      const r = await fetch(`data/px/${encodeURIComponent(e.t)}.json`, { cache: 'no-cache' });
      if (r.ok) { const j = await r.json(); if (j && j.d && j.d.length > 2) return (PX_CACHE[e.t] = { ...j, weekly: true }); }
    } catch (err) { /* fall through */ }
    // 後備：以 120 個月度總回報倒推月末價格
    const months = S.d.etf.months || [];
    const mr = (e.mr || []).slice(-60), ms = months.slice(-60);
    if (!mr.length || !isNum(e.price)) return null;
    const a = [e.price]; for (let i = mr.length - 1; i >= 0; i--) a.unshift(isNum(mr[i]) ? a[0] / (1 + mr[i] / 100) : null);
    const d = [], av = [];
    for (let i = 0; i < mr.length; i++) { if (isNum(mr[i]) && isNum(a[i + 1])) { d.push(ms[i]); av.push(a[i + 1]); } }
    return (PX_CACHE[e.t] = { d, a: av, c: null, weekly: false });
  }

  function maxDd(v) {
    let pk = -Infinity, dd = 0, pkI = 0, tr = { from: null, to: null }, cur = 0;
    v.forEach((x, i) => { if (x > pk) { pk = x; cur = i; } const r = x / pk - 1; if (r < dd) { dd = r; tr = { from: cur, to: i }; } });
    return { dd: dd * 100, ...tr };
  }

  async function renderPriceChart(e, ccy, incep) {
    const px = await loadPx(e);
    if ($('etf-modal').hidden || !$('etf-px-chart')) return;
    if (!px) { $('etf-px-chart').parentElement.innerHTML = '<p class="etf-sub">暫無價格走勢數據。</p>'; return; }
    let yrs = 5, mode = 'a';
    if (!px.c) $('px-mode').querySelector('[data-v="c"]').disabled = true;
    const draw = () => {
      const lastD = new Date(px.d[px.d.length - 1]);
      const cut = new Date(lastD); cut.setFullYear(cut.getFullYear() - yrs);
      const idx = px.d.map((d, i) => i).filter(i => new Date(px.d[i].length === 7 ? px.d[i] + '-28' : px.d[i]) >= cut);
      const ser = (mode === 'c' ? px.c : px.a);
      const lab = idx.map(i => px.d[i]);
      const v = idx.map(i => ser[i]);
      const base = v[0];
      const vals = v.map(x => +x.toFixed(4));
      // 40 週移動平均（≈200 日）
      const win = px.weekly ? 40 : 10;
      const full = ser;
      const ma = idx.map(i => { if (i < win - 1) return null; let s = 0; for (let k = i - win + 1; k <= i; k++) s += full[k]; const m = s / win; return +m.toFixed(4); });
      const first = new Date(px.d[0]);
      const short = (lastD - first) / (365.25 * 864e5) < yrs - 0.1;
      const ret = (v[v.length - 1] / v[0] - 1) * 100;
      const spanY = (new Date(lab[lab.length - 1]) - new Date(lab[0])) / (365.25 * 864e5);
      const ann = spanY > 1.05 ? (Math.pow(v[v.length - 1] / v[0], 1 / spanY) - 1) * 100 : null;
      const dd = maxDd(v);
      const tr = px.a ? (px.a[idx[idx.length - 1]] / px.a[idx[0]] - 1) * 100 : null;
      $('px-stats').innerHTML = [
        `<span>區間 <b>${esc(lab[0])} → ${esc(lab[lab.length - 1])}</b>${short ? '（上市至今）' : ''}</span>`,
        `<span>${mode === 'c' ? '股價變幅（未計派息）' : '總回報（已調整派息）'} <b class="${cls(ret)}">${pct(ret, 1, true)}</b></span>`,
        mode === 'c' && isNum(tr) ? `<span>含派息總回報 <b class="${cls(tr)}">${pct(tr, 1, true)}</b></span>` : '',
        ann != null ? `<span>${mode === 'c' ? '股價年化' : '總回報年化'} <b class="${cls(ann)}">${pct(ann, 1, true)}</b></span>` : '',
        `<span>區間最大回撤 <b class="neg">${pct(dd.dd, 1)}</b>${dd.from != null ? `（${esc(lab[dd.from])} → ${esc(lab[dd.to])}）` : ''}</span>`,
      ].filter(Boolean).join('');
      $('px-note').textContent = `${px.weekly ? '每週收市價' : '月末數據（由月度總回報重建）'}；虛線為 ${px.weekly ? '40 週（約 200 日）' : '10 個月'}移動平均。${short ? `此 ETF 於 ${incep || px.d[0]} 上市，未有完整 ${yrs} 年紀錄。` : ''}${mode === 'a' ? `已調整派息股價（${ccy || ''}）：過往價格已按其後派息及拆合股向下調整，最新價等於實際市價，走勢反映派息再投資的總回報。` : `未調整股價（${ccy || ''}），未計派息。`}`;
      makeChart('etf-px-chart', {
        type: 'line',
        data: { labels: lab, datasets: [
          { label: mode === 'c' ? `未調整股價（${ccy || ''}）` : `已調整派息股價（${ccy || ''}）`, data: vals, borderColor: '#0F1E32', backgroundColor: 'rgba(15,30,50,0.06)', fill: true, pointRadius: 0, borderWidth: 1.8, tension: 0.1 },
          { label: px.weekly ? '40 週平均' : '10 個月平均', data: ma, borderColor: '#9A7432', pointRadius: 0, borderWidth: 1.3, borderDash: [5, 4], tension: 0.1, spanGaps: true },
        ] },
        options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { font: baseFont, boxWidth: 12 } } },
          scales: { x: { ticks: { font: baseFont, maxTicksLimit: 8 } }, y: { ticks: { font: baseFont } } } },
      });
    };
    const segBind = (id, fn) => $(id).querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
      if (b.disabled) return;
      $(id).querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b)); fn(b.dataset.v); draw();
    }));
    segBind('px-range', v => { yrs = +v; });
    segBind('px-mode', v => { mode = v; });
    draw();
  }

  function bindEtfControls() {
    const seg = (id, fn) => $(id).querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
      $(id).querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
      fn(b.dataset.v);
    }));
    seg('etf-mkt-pref', v => { S.mktPref = v; S.overrides = {}; if (S.optMode === 'manual') S.optMode = 'sharpe'; recompute(); });
    seg('ef-ccy', v => {
      const prev = S.formCcy || 'HKD';
      if (prev !== v) {
        const f = v === 'USD' ? 1 / peg() : peg();
        ['ef-capital', 'ef-cf'].forEach(id => { const v = parseFloat(String($(id).value).replace(/[,\s]/g, '')) || 0; $(id).value = (Math.round(v * f / 1000) * 1000).toLocaleString('en-US'); });
      }
      S.formCcy = v;
      updateFormHints();
    });
    ['ef-capital', 'ef-cf'].forEach(id => $(id).addEventListener('blur', () => { fmtInput(id); updateFormHints(); }));
    ['ef-capital', 'ef-cf', 'ef-target', 'ef-maxdd'].forEach(id => $(id).addEventListener('input', updateFormHints));
    $('ef-tax').addEventListener('change', () => { updateFormHints(); S.overrides = {}; if (S.optMode === 'manual') S.optMode = 'sharpe'; recompute(); });
    updateFormHints();
    $('ef-run').addEventListener('click', () => { S.overrides = {}; if (S.optMode === 'manual') S.optMode = 'sharpe'; recompute(); $('etf-plan-card').scrollIntoView({ behavior: 'smooth', block: 'start' }); });
    ['ef-capital', 'ef-target', 'ef-maxdd', 'ef-cf'].forEach(id => $(id).addEventListener('keydown', ev => { if (ev.key === 'Enter') $('ef-run').click(); }));
    $('etf-plan-body').addEventListener('click', ev => {
      const c = ev.target.closest('[data-econ]');
      if (!c) return;
      ev.preventDefault();
      document.getElementById('tab-btn-global').click();
      setTimeout(() => { const el = $(`econ-${c.dataset.econ}`); if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1400); } }, 300);
    });
    seg('etf-ust-mode', v => { S.ustMode = v; S.overrides = {}; if (S.optMode === 'manual') S.optMode = 'sharpe'; recompute(); });
    seg('etf-mkt-filter', v => { S.mkt = v; renderScreener(); });
    $('etf-cat-filter').addEventListener('change', e => { S.cat = e.target.value; S.sub = 'all'; renderSubOptions(); renderScreener(); });
    $('etf-sub-filter').addEventListener('change', e => { S.sub = e.target.value; renderScreener(); });
    $('etf-search').addEventListener('input', e => { S.q = e.target.value; renderScreener(); });
    $('etf-liquid-only').addEventListener('change', e => { S.liquid = e.target.checked; renderScreener(); });
    $('etf-modal').querySelectorAll('[data-close]').forEach(el => el.addEventListener('click', closeDetail));
    document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !$('etf-modal').hidden) closeDetail(); });
    $('etf-modal-print').addEventListener('click', () => { document.body.classList.add('print-etf'); window.print(); setTimeout(() => document.body.classList.remove('print-etf'), 500); });
    $('etf-plan-body').addEventListener('click', ev => { const a = ev.target.closest('[data-detail]'); if (a) { ev.preventDefault(); showDetail(a.dataset.detail); } });
    $('ust-body').addEventListener('click', ev => { const tr = ev.target.closest('tr[data-t]'); if (tr) showDetail(tr.dataset.t); });
  }

  function importFromTab1() {
    const st = window.EAM_STATE;
    if (!st) return;
    const setSeg = (id, v) => $(id).querySelectorAll('button').forEach(b => b.classList.toggle('active', b.dataset.v === String(v)));
    $('ef-capital').value = st.capital;
    $('ef-cf').value = st.monthlyCf;
    $('ef-target').value = Number(st.targetRet).toFixed(1);
    $('ef-maxdd').value = Math.round(st.maxDd);
    setSeg('ef-ccy', st.currency);
    S.formCcy = st.currency;
  }

  function renderEtfTab() {
    if (!S.d) return;
    const md = S.d.metadata || {};
    $('etf-updated-badge').textContent = `數據更新：${md.updated_hkt || '沒有數據'} · ${md.etf_ok || '沒有數據'}/${md.etf_count || '沒有數據'} 隻`;
    if (!S.rendered.has('etf')) {
      renderScreenerSkeleton();
      bindEtfControls();
      bindPlanEditing();
      S.rendered.add('etf');
      recompute();
      loadProfiles().then(() => { renderPlan(); renderScreener(); });
    } else {
      renderPlan();
    }
    renderUst();
    renderScreener();
  }

  // =========================================================================
  // 全球主要經濟體
  // =========================================================================
  function imfVal(code, key, yIdx) {
    const imf = S.d.global.imf || {};
    const y = (imf.years || [])[yIdx];
    const v = imf.data && imf.data[code] && imf.data[code][key] && imf.data[code][key][y];
    return isNum(v) ? v : null;
  }

  // 高頻官方數據（FRED，每日更新）；沒有或過期 → 沒有數據
  function hfCell(e, k, inline) {
    const h = (e.hf || {})[k];
    if (!h || !isNum(h.v)) return '<span class="na">沒有數據</span>';
    const b = window.TL ? window.TL.bySource(h.src || '', { date: h.date, check: window.TL.OFFICIAL.test(h.src || '') ? '官方一手來源' : '未有第二來源' }) : '';
    const raw = hfCellRaw(e, k, inline, h);
    const i = raw.indexOf('<');
    return i < 0 ? raw + b : raw.slice(0, i) + b + raw.slice(i);
  }
  function hfCellRaw(e, k, inline, h) {
    const d = esc(k === 'policy' ? h.date : h.date.slice(0, 7));
    if (k === 'policy' && isNum(h.v_lo)) return inline ? `${h.v_lo.toFixed(2)}%–${h.v.toFixed(2)}%<span class="etf-sub">（${d}）</span>` : `${h.v_lo.toFixed(2)}–${h.v.toFixed(2)}%<div class="etf-sub" title="${esc(h.src)}">${d}</div>`;
    return inline ? `${h.v.toFixed(2)}%<span class="etf-sub">（${d}）</span>` : `${h.v.toFixed(2)}%<div class="etf-sub" title="${esc(h.src)}">${d}</div>`;
  }
  function policyCell(e, pol, inline) {
    const h = (e.hf || {}).policy;
    if (h && isNum(h.v)) return hfCell(e, 'policy', inline);
    // FRED 沒有該經濟體每日／每月政策利率：使用研究部記錄（須註明日期且不超過 35 日）
    const age = pol.asof ? (Date.now() - new Date(pol.asof)) / 864e5 : Infinity;
    const pb = TB('s', { src: '研究部每月記錄（網上公開資料）', date: pol.asof, check: '未有官方數據源每日核對' });
    if (pol.rate && /\d/.test(pol.rate) && age <= 35) return inline ? `${esc(pol.rate)}${pb}<span class="etf-sub">（研究部記錄 ${esc(pol.asof)}）</span>` : `${esc(pol.rate)}${pb}<div class="etf-sub">研究部 ${esc(pol.asof)}</div>`;
    return '<span class="na">沒有數據</span>';
  }

  function renderGlobalTab() {
    if (!S.d) return;
    const G = S.d.global;
    const imf = G.imf || {};
    const years = imf.years || ['沒有數據', '沒有數據', '沒有數據'];
    const meta = G.outlook_meta || {};
    $('global-asof-badge').textContent = `研究更新：${meta.as_of || '沒有數據'} · IMF：${imf.fetched || '待更新'}`;
    $('global-table-sub').textContent = `IMF WEO 預測年份：${years.join(' / ')}（${years[0]} 為實際/估算，其後為預測）`;

    const mk = G.markets || {};
    const q = s => mk[s] || {};
    const usaY10 = ((G.economies || []).find(x => x.code === 'USA') || {}).hf || {};
    const mkBadge = s => {
      const x = q(s);
      if (!isNum(x.last)) return '';
      if (x.stale) return TB('r', { src: 'Yahoo Finance', date: x.date, check: '今日未能更新，沿用上次數據' });
      if (s === '^TNX' && usaY10.y10 && isNum(usaY10.y10.v)) {
        const d = Math.abs(x.last - usaY10.y10.v);
        return TB(d <= 0.06 ? 'g' : 's', { src: 'Yahoo Finance（CBOE ^TNX）', date: x.date, check: `聯儲 FRED DGS10 ${usaY10.y10.v.toFixed(2)}%（${usaY10.y10.date}），相差 ${(d * 100).toFixed(1)}bp` });
      }
      return TB('s', { src: 'Yahoo Finance', date: x.date, check: '未有第二來源' });
    };
    const mkDate = s => `<div class="etf-sub" style="font-size:.66rem">${mkBadge(s)} 數據日期 ${esc(q(s).date || '沒有數據')}${q(s).stale ? '（今日未能更新，沿用上次數據）' : ''}</div>`;
    $('global-kpis').innerHTML = [
      kpi(`全球 GDP 增長 ${years[1]} → ${years[2]}`, `${pct(imfVal('WEOWORLD', 'gdp', 1), 1)} → ${pct(imfVal('WEOWORLD', 'gdp', 2), 1)}`, `已發展 ${pct(imfVal('ADVEC', 'gdp', 2), 1)} · 新興 ${pct(imfVal('OEMDC', 'gdp', 2), 1)}（${years[2]}）`),
      kpi(`全球通脹 ${years[1]} → ${years[2]}`, `${pct(imfVal('WEOWORLD', 'cpi', 1), 1)} → ${pct(imfVal('WEOWORLD', 'cpi', 2), 1)}`, 'IMF WEO'),
      kpi('美元指數 DXY', isNum(q('DX-Y.NYB').last) ? q('DX-Y.NYB').last.toFixed(2) : '沒有數據', `1日 ${pct(q('DX-Y.NYB').chg_1d, 2, true)} · YTD ${pct(q('DX-Y.NYB').ytd, 1, true)}${mkDate('DX-Y.NYB')}`),
      kpi('布蘭特原油', isNum(q('BZ=F').last) ? `US$${q('BZ=F').last.toFixed(2)}` : '沒有數據', `1日 ${pct(q('BZ=F').chg_1d, 2, true)} · YTD ${pct(q('BZ=F').ytd, 1, true)} · 1年 ${pct(q('BZ=F').r1y, 1, true)}${mkDate('BZ=F')}`),
      kpi('黃金期貨', isNum(q('GC=F').last) ? `US$${Math.round(q('GC=F').last).toLocaleString('en-US')}` : '沒有數據', `1日 ${pct(q('GC=F').chg_1d, 2, true)} · YTD ${pct(q('GC=F').ytd, 1, true)}${mkDate('GC=F')}`),
      kpi('美國 10 年期國債', isNum(q('^TNX').last) ? `${q('^TNX').last.toFixed(2)}%` : '沒有數據', `1日 ${isNum(q('^TNX').chg_bp) ? `${q('^TNX').chg_bp > 0 ? '+' : ''}${q('^TNX').chg_bp.toFixed(1)}bp` : '沒有數據'}${mkDate('^TNX')}`),
    ].join('');

    $('global-themes').innerHTML = (G.themes || []).map(t => `<div class="theme-card"><h4>${esc(t.title)}</h4><p>${esc(t.text)}</p></div>`).join('');

    // Table
    $('global-head').innerHTML = `<tr><th>經濟體</th><th>宏觀信號</th>
      <th class="num">GDP ${years[1]}</th><th class="num">GDP ${years[2]}F</th>
      <th class="num">CPI 最新</th><th class="num">CPI ${years[2]}F</th><th class="num">失業率 最新</th>
      <th class="num">政策利率</th><th class="num">10 年期國債</th>
      <th class="num">政府債務/GDP</th><th class="num">股指 YTD</th><th class="num">本幣兌美元 YTD</th></tr>`;
    const O = G.outlook || {};
    $('global-body').innerHTML = (G.economies || []).map(e => {
      const o = O[e.code] || {};
      const pol = o.policy || {};
      return `<tr data-code="${e.code}" class="clickable">
        <td><strong>${e.flag || ''} ${esc(e.zh)}</strong></td>
        <td>${o.signal ? `<span class="badge ${SIGNAL_CLASS[o.signal] || 'badge-gold'}">${esc(o.signal)}</span>` : '沒有數據'}</td>
        <td class="num"><strong>${pct(imfVal(e.code, 'gdp', 1), 1)}</strong></td>
        <td class="num ${cls((imfVal(e.code, 'gdp', 2) ?? 0) - (imfVal(e.code, 'gdp', 1) ?? 0))}">${pct(imfVal(e.code, 'gdp', 2), 1)}</td>
        <td class="num">${hfCell(e, 'cpi')}</td>
        <td class="num">${pct(imfVal(e.code, 'cpi', 2), 1)}</td>
        <td class="num">${hfCell(e, 'unemp')}</td>
        <td class="num">${policyCell(e, pol)}</td>
        <td class="num">${hfCell(e, 'y10')}</td>
        <td class="num">${pct(imfVal(e.code, 'debt', 1), 0)}</td>
        <td class="num ${cls(e.idx_q && e.idx_q.ytd)}">${pct(e.idx_q && e.idx_q.ytd, 1, true)}<div class="etf-sub">${esc(e.index_name || '')}</div></td>
        <td class="num ${cls(e.ccy_ytd_vs_usd)}">${e.fx ? pct(e.ccy_ytd_vs_usd, 1, true) : '掛鈎/本幣'}</td>
      </tr>`;
    }).join('');
    $('global-body').querySelectorAll('tr[data-code]').forEach(tr => tr.addEventListener('click', () => {
      const c = $(`econ-${tr.dataset.code}`);
      if (c) { c.scrollIntoView({ behavior: 'smooth', block: 'start' }); c.classList.add('flash'); setTimeout(() => c.classList.remove('flash'), 1400); }
    }));

    // Charts
    const ec = (G.economies || []);
    makeChart('global-gdp-chart', {
      type: 'bar',
      data: { labels: ec.map(e => e.zh), datasets: [
        { label: years[1], data: ec.map(e => imfVal(e.code, 'gdp', 1)), backgroundColor: '#0F1E32' },
        { label: `${years[2]}F`, data: ec.map(e => imfVal(e.code, 'gdp', 2)), backgroundColor: '#C9A55C' },
      ] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { font: baseFont } } },
        scales: { x: { ticks: { font: baseFont } }, y: { ticks: { font: baseFont, callback: v => `${v}%` } } } },
    });
    const sc = ec.map(e => ({ x: imfVal(e.code, 'cpi', 2), y: imfVal(e.code, 'gdp', 2), t: e.zh })).filter(p => isNum(p.x) && isNum(p.y));
    makeChart('global-scatter-chart', {
      type: 'scatter',
      data: { datasets: [{ label: `${years[2]}F`, data: sc, backgroundColor: '#9A7432', pointRadius: 6 }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false },
        tooltip: { callbacks: { label: c => `${c.raw.t}：增長 ${c.raw.y}% · 通脹 ${c.raw.x}%` } } },
        scales: { x: { grace: '8%', title: { display: true, text: `CPI 通脹 ${years[2]}F (%)`, font: baseFont }, ticks: { font: baseFont } },
          y: { grace: '12%', title: { display: true, text: `實質 GDP 增長 ${years[2]}F (%)`, font: baseFont }, ticks: { font: baseFont } } } },
      plugins: [labelPlugin()],
    });

    // Country cards
    const list = arr => (arr && arr.length ? `<ul>${arr.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '<p class="etf-sub">待更新</p>');
    $('econ-cards').innerHTML = ec.map(e => {
      const o = O[e.code] || {};
      const pol = o.policy || {};
      const src = (o.sources || []).map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">[${i + 1}]</a>`).join(' ');
      return `<article class="card econ-card" id="econ-${e.code}">
        <div class="econ-head">
          <div><h3>${e.flag || ''} ${esc(e.zh)}</h3>
            <div class="etf-sub">GDP ${years[1]} ${pct(imfVal(e.code, 'gdp', 1), 1)} → ${years[2]}F ${pct(imfVal(e.code, 'gdp', 2), 1)} · CPI ${years[2]}F ${pct(imfVal(e.code, 'cpi', 2), 1)}</div></div>
          ${o.signal ? `<span class="badge ${SIGNAL_CLASS[o.signal] || 'badge-gold'}">${esc(o.signal)}</span>` : ''}
        </div>
        <div class="econ-policy"><strong>${esc(pol.name || '政策利率')}：${policyCell(e, pol, true)}</strong>
          <div class="econ-hf">最新數據：CPI 按年 ${hfCell(e, 'cpi', true)} · 失業率 ${hfCell(e, 'unemp', true)} · 10 年期國債 ${hfCell(e, 'y10', true)}</div>
          ${(e.hf || {}).hibor_1m ? `<div class="econ-hf">1 個月 HIBOR ${hfCell(e, 'hibor_1m', true)} · 隔夜 HIBOR ${hfCell(e, 'hibor_on', true)}（香港金管局）</div>` : ''}
          <div>${esc(pol.note || '')}</div></div>
        <div class="econ-cols">
          <div><h4 class="h-issue">目前面臨的問題</h4>${list(o.current)}</div>
          <div><h4 class="h-risk">未來 12 個月風險</h4>${list(o.risks)}</div>
          <div><h4 class="h-engine">未來增長引擎</h4>${list(o.engines)}</div>
        </div>
        ${o.alloc ? `<div class="econ-alloc"><strong>配置含義：</strong>${esc(o.alloc)}</div>` : ''}
        ${src ? `<div class="econ-src">資料來源：${src}</div>` : ''}
      </article>`;
    }).join('');
  }

  // =========================================================================
  // 啟動
  // =========================================================================
  window.addEventListener('eam:recomputed', ev => { S.eng = ev.detail; });
  window.addEventListener('eam:tab', ev => {
    const t = ev.detail.tab;
    if (t === 'etf') renderEtfTab();
    if (t === 'global') { renderGlobalTab(); S.rendered.add('global'); }
  });

  async function load() {
    try {
      const r = await fetch('data/etf_global_data.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      S.d = await r.json();
      S.d.etf.etfs.forEach(e => { S.byT[e.t] = e; });
      try {
        const ro = await fetch('data/global_outlook.json', { cache: 'no-cache' });
        if (ro.ok) {
          const og = await ro.json();
          S.model = og.etf_model || null;
          // 以最新研究觀點覆蓋（毋須等待每日數據管線）
          S.d.global.outlook = og.economies || S.d.global.outlook;
          S.d.global.themes = og.global_themes || S.d.global.themes;
          S.d.global.outlook_meta = og.meta || S.d.global.outlook_meta;
        }
      } catch (e2) { console.warn('global_outlook.json', e2); }
      if (!S.eng && window.EAM_STATE) {
        const st = window.EAM_STATE;
        S.eng = { weights: { ...st.weights }, capital: st.capital, currency: st.currency, monthlyCf: st.monthlyCf, risk: st.clientRiskRating, peg: 7.78 };
      }
      const active = document.querySelector('.nav-tab.active');
      if (active && active.dataset.tab === 'etf') renderEtfTab();
      if (active && active.dataset.tab === 'global') renderGlobalTab();
    } catch (err) {
      console.error('Failed to load etf_global_data.json', err);
      ['panel-etf', 'panel-global'].forEach(id => {
        const p = $(id);
        if (p) p.insertAdjacentHTML('afterbegin', `<div class="callout callout-amber"><h4>無法載入 ETF / 全球經濟數據</h4><p>${esc(err.message)}。請確認 GitHub Action 已執行 <code>scripts/update_etf_global.py</code>。</p></div>`);
      });
    }
  }
  document.addEventListener('DOMContentLoaded', load);
})();
