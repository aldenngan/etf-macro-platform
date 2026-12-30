/* 數據異常報告：讀取 data/data_quality.json，於頁頂顯示狀態，點擊查看全部項目 */
(function () {
  'use strict';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LV = { error: ['dq-err', '錯誤'], warn: ['dq-warn', '警告'], info: ['dq-info', '資料'] };

  function render(q) {
    const host = document.getElementById('dq-status');
    if (!host) return;
    const s = q.summary || {};
    const cls = s.error ? 'dq-err' : s.warn ? 'dq-warn' : 'dq-ok';
    const label = s.error ? `${s.error} 項錯誤` : s.warn ? `${s.warn} 項警告` : '正常';
    host.innerHTML = `數據狀態：<button type="button" class="dq-badge ${cls}" id="dq-open">${label}</button>`;
    document.getElementById('dq-open').addEventListener('click', () => open(q));
  }

  function trustTable(tr) {
    if (!tr || !tr.length) return '';
    const dot = l => `<i class="tl tl-${l}"></i>`;
    const n = (v, l) => (v ? `<span class="tl-n tl-n-${l}">${v}</span>` : '<span class="etf-sub">–</span>');
    const rows = tr.map(r => `<tr><th>${esc(r.cat)}<div class="etf-sub">${esc(r.note)}</div></th><td class="num">${n(r.g, 'g')}</td><td class="num">${n(r.s, 's')}</td><td class="num">${n(r.p, 'p')}</td><td class="num">${n(r.r, 'r')}</td><td class="num">${r.na ? r.na : '–'}</td></tr>`).join('');
    return `<h4 class="sub-h" style="margin-top:6px">數據可信度總覽</h4>
      <div class="tl-legend" style="margin:4px 0 8px">${dot('g')}已核實（官方一手來源或兩個來源一致）${dot('s')}單一來源${dot('p')}代理／推算${dot('r')}來源不一致</div>
      <p class="etf-sub" style="margin:0 0 8px">網頁上每個數字旁的小圓點顏色與此相同，撳一下可查看來源、數據日期及核對結果。</p>
      <div class="table-scroll"><table class="data-table dq-table trust-table"><thead><tr><th>數據類別</th><th class="num">${dot('g')}</th><th class="num">${dot('s')}</th><th class="num">${dot('p')}</th><th class="num">${dot('r')}</th><th class="num">沒有數據</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function open(q) {
    let m = document.getElementById('dq-modal');
    if (!m) {
      m = document.createElement('div');
      m.id = 'dq-modal';
      m.className = 'dq-modal';
      document.body.appendChild(m);
      m.addEventListener('click', ev => { if (ev.target === m || ev.target.closest('.dq-close')) m.hidden = true; });
      document.addEventListener('keydown', ev => { if (ev.key === 'Escape') m.hidden = true; });
    }
    const s = q.summary || {};
    const rows = (q.items || []).map(i => `<tr><td><span class="dq-badge ${LV[i.level][0]}">${LV[i.level][1]}</span></td><td>${esc(i.area)}</td><td><strong>${esc(i.item)}</strong></td><td>${esc(i.msg)}</td></tr>`).join('');
    m.innerHTML = `<div class="dq-dialog" role="dialog" aria-label="數據異常報告">
      <div class="dq-head"><div><h3>數據異常報告</h3><div class="etf-sub">檢查時間：${esc(q.generated_hkt)} · 每日數據更新後自動檢查及時性、完整性、合理性及一致性</div></div><button type="button" class="dq-close" aria-label="關閉">✕</button></div>
      <div class="dq-sum"><span class="dq-badge dq-err">錯誤 ${s.error || 0}</span><span class="dq-badge dq-warn">警告 ${s.warn || 0}</span><span class="dq-badge dq-info">資料 ${s.info || 0}</span></div>
      ${trustTable(q.trust)}
      <h4 class="sub-h" style="margin-top:16px">今日檢查結果</h4>
      <p class="etf-sub">錯誤：數據可能有誤，相關數字已標示或不顯示；警告：數據未有更新或需要留意；資料：沒有官方數據來源的項目，網頁顯示「沒有數據」。網頁不會自行估算或填補缺失數據。</p>
      ${rows ? `<div class="table-scroll" style="max-height:60vh"><table class="data-table dq-table"><thead><tr><th>級別</th><th>範疇</th><th>項目</th><th>說明</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p>今日所有檢查均通過。</p>'}
    </div>`;
    m.hidden = false;
  }

  fetch('data/data_quality.json', { cache: 'no-cache' })
    .then(r => (r.ok ? r.json() : null))
    .then(q => {
      if (q) render(q);
      else { const h = document.getElementById('dq-status'); if (h) h.innerHTML = '數據狀態：<span class="dq-badge dq-warn">沒有檢查報告</span>'; }
    })
    .catch(() => {});
})();
