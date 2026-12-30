/* 宏觀周期模型、七市場頂／底評分（Template v1）及配置傾斜 —— 讀取 data/regime.json（每日更新） */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const TB = (lv, info) => (window.TL ? window.TL.badge(lv, info) : '');
  const SIG = { r: '<span class="rg-sig rg-r">🔴 頂部警號</span>', n: '<span class="rg-sig rg-n">· 中性</span>', g: '<span class="rg-sig rg-g">🟢 底部訊號</span>' };
  const ARROW = d => (d >= 2 ? '▲▲ 加碼' : d === 1 ? '▲ 偏多' : d === 0 ? '— 中性' : d === -1 ? '▼ 偏少' : '▼▼ 減碼');
  const DIRTXT = d => (d > 0 ? '<span class="rg-up">↑</span>' : d < 0 ? '<span class="rg-dn">↓</span>' : '<span class="rg-flat">→</span>');
  const QUADS = [['過熱', '增長↑ 通脹↑'], ['復甦', '增長↑ 通脹↓'], ['滯脹', '增長↓ 通脹↑'], ['放緩／衰退', '增長↓ 通脹↓']];
  let R = null;

  function srcBadge(row) {
    if (row.basis === 'auto') return TB(/FRED|BIS|OECD|iShares/.test(row.src) ? 'g' : 's', { src: row.src, date: row.date || '', check: /FRED|BIS|OECD|iShares/.test(row.src) ? '官方一手來源，每日自動計算' : '單一數據源，每日自動計算' });
    if (row.basis === 'research') return TB('s', { src: row.src, date: row.date || '', check: '每月研究更新（經 Alden 批核）', note: '網上公開資料，非即時數據' });
    return '';
  }
  function gauge(label, v, cls) {
    if (v == null) return `<div class="rg-gauge"><span class="etf-sub">${label}</span><strong class="na">數據不足</strong></div>`;
    return `<div class="rg-gauge"><span class="etf-sub">${label}</span><strong class="${cls}">${v.toFixed(1)}<small>/10</small></strong><span class="rg-bar"><i class="${cls}" style="width:${v * 10}%"></i></span></div>`;
  }
  function marketCard(m) {
    const rows = m.indicators.map(r => `<tr><td>${esc(r.dim)}<span class="etf-sub"> T${r.tier}</span></td><td>${esc(r.name)}</td><td>${r.value ? esc(r.value) + srcBadge(r) : '<span class="na">沒有數據</span>'}</td><td>${r.signal ? SIG[r.signal] : '<span class="etf-sub">剔除</span>'}</td><td class="etf-sub">${esc(r.why || '')}${r.date && r.value ? `（${esc(String(r.date).slice(0, 10))}）` : ''}</td></tr>`).join('');
    const partial = !m.enough && m.top_partial != null ? `<p class="etf-sub">有數據指標權重 ${m.used_w}/${m.total_w}，不足一半，暫不出總分（只計現有指標：頂部 ${m.top_partial}／見底 ${m.bottom_partial}）。</p>` : '';
    return `<div class="rg-mkt">
      <div class="rg-mkt-head"><strong>${esc(m.name)}</strong><span class="etf-sub">${m.phase ? `周期：${esc(m.phase)} · ` : ''}信心：${esc(m.conf)} · 有數據 ${m.used}/${m.total} 項</span></div>
      <div class="rg-gauges">${gauge('頂部風險', m.top, 'rg-r')}${gauge('見底機會', m.bottom, 'rg-g')}</div>
      ${partial}
      <details class="rg-ind"><summary>指標明細</summary><div class="table-scroll"><table class="mini-table"><thead><tr><th>維度</th><th>指標</th><th>現值</th><th>判定</th><th>原理／狀態</th></tr></thead><tbody>${rows}</tbody></table></div></details>
    </div>`;
  }
  function tiltTable(compact) {
    return `<table class="mini-table rg-tilt"><thead><tr><th>資產</th><th>方向</th>${compact ? '' : '<th>理由</th>'}</tr></thead><tbody>${R.tilts.map(t => `<tr><th>${esc(t.asset)}</th><td class="rg-dir rg-d${t.dir}">${ARROW(t.dir)}${TB('p', { src: '宏觀周期模型（規則推導）', note: t.why.join('；') })}</td>${compact ? '' : `<td class="etf-sub">${t.why.map(esc).join('；')}</td>`}</tr>`).join('')}</tbody></table>`;
  }
  function quadGrid() {
    return `<div class="rg-quad">${QUADS.map(([n, d]) => `<div class="${n === R.quadrant.name ? 'on' : ''}"><strong>${n}</strong><span>${d}</span></div>`).join('')}</div>`;
  }
  function render() {
    const host = $('regime-card');
    if (host) {
      const q = R.quadrant;
      const sigRows = (arr, lab) => arr.map(s => `<tr><td>${lab}</td><td>${esc(s.name)}</td><td>${esc(s.value)}${TB('g', { src: '聯儲 FRED（BLS／BEA 官方數據）', date: s.date || '', check: '官方一手來源' })}</td><td>${DIRTXT(s.dir)}</td></tr>`).join('');
      const trig = R.triggers.map(t => `<li>${t.lit === null ? '<span class="na">沒有數據</span>' : t.lit ? '<span class="rg-r">● 已亮</span>' : '<span class="rg-g">○ 未亮</span>'} ${esc(t.name)}${t.value ? `<span class="etf-sub">（現值 ${esc(t.value)}${t.date ? `，${esc(String(t.date).slice(0, 10))}` : ''}）</span>` : ''}</li>`).join('');
      const anc = R.anchors.map(a => `<tr><td>${esc(a.name)}</td><td>${a.value ? esc(a.value) + srcBadge({ basis: a.value ? 'auto' : 'none', src: a.src, date: a.date }) : '<span class="na">沒有數據</span>'}</td><td>${a.signal ? SIG[a.signal] : '<span class="etf-sub">—</span>'}</td><td class="etf-sub">${esc(a.why || '')}</td></tr>`).join('');
      const imf = (R.imf_regimes || []).map(x => `<tr><td>${esc(x.code)}</td><td class="num">${x.gdp[0]}% → ${x.gdp[1]}%</td><td class="num">${x.cpi[0]}% → ${x.cpi[1]}%</td><td>${esc(x.quad)}</td></tr>`).join('');
      host.innerHTML = `
        <div class="card-header"><div><h3 class="card-title">宏觀周期模型與七市場頂／底評分 ${TB('p', { src: '模型（規則推導）', date: R.generated_hkt, note: '經濟周期四象限、Template v1 評分及配置傾斜；每日自動更新' })}</h3>
          <div class="card-subtitle">每日更新 · ${esc(R.generated_hkt)} · 評分按 Alden 七市場 Template v1（兩軸獨立；T1×3、T2×2、T3×1、T4×0.5）</div></div>
          <button type="button" class="btn-link rg-export" data-export="regime-card">匯出圖片</button></div>
        <div class="grid-2 rg-top">
          <div>
            <h4 class="sub-h">① 經濟周期四象限（美國）：<span class="rg-qname">${esc(q.name)}</span></h4>
            ${quadGrid()}
            <p class="etf-sub">${esc(q.desc)}</p>
            <div class="table-scroll"><table class="mini-table"><thead><tr><th></th><th>指標</th><th>現值</th><th>方向</th></tr></thead><tbody>${sigRows(q.growth.signals, '增長')}${sigRows(q.inflation.signals, '通脹')}</tbody></table></div>
            <p class="etf-sub">增長分 ${q.growth.score}、通脹分 ${q.inflation.score}（各指標 ↑ +1、↓ −1 加總；增長 ≥0 視為向上，通脹 >0 視為向上）。</p>
          </div>
          <div>
            <h4 class="sub-h">② 配置傾斜（由象限及評分推導）</h4>
            ${tiltTable(false)}
            <p class="etf-sub">傾斜只供參考；組合建議仍以研究部每月批核的 12 個月預期回報為準。</p>
            <h4 class="sub-h" style="margin-top:12px">③ 系統性錨與三大擴散觸發</h4>
            <div class="table-scroll"><table class="mini-table"><tbody>${anc}</tbody></table></div>
            <ul class="rg-trig">${trig}</ul>
            <p class="etf-sub">三個觸發全亮 = 由窄幅調整升級為周期見頂。</p>
          </div>
        </div>
        <h4 class="sub-h" style="margin-top:16px">④ 七市場頂／底評分（各市場獨立，不排名）</h4>
        <div class="rg-mkts">${R.markets.map(marketCard).join('')}</div>
        <p class="etf-sub">軸分＝Σ亮燈×權重 ÷ Σ有數據指標最大權重 ×10；信心：T1＋T2 同向亮燈 ≥3 面＝高、2 面＝中、少於 2＝低。沒有免費數據源的指標由每月研究更新填入（經 Alden 批核，超過 45 日視為過期）；兩者皆無則剔除計分並顯示「沒有數據」。有數據指標權重不足一半的市場不出總分。</p>
        ${imf ? `<details class="fold"><summary>各經濟體周期方向（IMF 預測）</summary><div class="table-scroll"><table class="mini-table"><thead><tr><th>經濟體</th><th class="num">GDP 增長</th><th class="num">CPI</th><th>象限</th></tr></thead><tbody>${imf}</tbody></table></div><p class="etf-sub">來源：IMF《世界經濟展望》預測；以兩年預測的增長及通脹方向劃分象限。</p></details>` : ''}`;
    }
    const mini = $('etf-regime');
    if (mini) {
      const head = $('etf-regime-head');
      if (head) head.textContent = `${R.quadrant.name} · ${R.tilts.map(t => `${t.asset}${t.dir > 0 ? '↑' : t.dir < 0 ? '↓' : '→'}`).join(' ')}`;
      mini.innerHTML = `<div class="grid-2"><div>${quadGrid()}<p class="etf-sub">${esc(R.quadrant.desc)}</p></div><div>${tiltTable(true)}<p class="etf-sub">詳細指標及七市場評分見分頁 04。</p></div></div>`;
    }
  }
  function load() {
    fetch('data/regime.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).then(j => { if (j) { R = j; render(); } }).catch(() => {});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load); else load();
})();
