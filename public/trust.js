/* 數據可信度標示：每個數字旁的小圓點（綠＝已核實、灰＝單一來源、橙＝代理／推算、紅＝來源不一致）
 * 撳一下（手機／iPad）或滑鼠指住（電腦）顯示來源、數據日期及核對結果。 */
(function () {
  'use strict';
  const LEVELS = {
    g: { name: '已核實', desc: '官方一手來源，或兩個獨立來源核對一致' },
    s: { name: '單一來源', desc: '只有一個第三方數據源，未經第二來源核對' },
    p: { name: '代理／推算', desc: '以代理數據、模型或研究假設推算，並非實際觀察值' },
    r: { name: '來源不一致', desc: '不同來源數值不一致或數據異常，待核實' },
  };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // 官方一手來源（央行、統計機構、國際組織、基金發行商）
  const OFFICIAL = /FRED|聯儲|BIS|國際結算|金管局|HKMA|OECD|Eurostat|歐洲央行|ECB|IMF|BLS|BEA|統計|官網|iShares|SPDR|發行商/i;

  /**
   * 產生一粒可信度圓點。
   * @param {'g'|'s'|'p'|'r'} level
   * @param {{src?:string,date?:string,check?:string,note?:string}} info
   */
  function badge(level, info) {
    const L = LEVELS[level] || LEVELS.s;
    const i = info || {};
    return `<button type="button" class="tl tl-${level}" aria-label="數據可信度：${L.name}" data-tl="${level}" data-src="${esc(i.src || '')}" data-date="${esc(i.date || '')}" data-check="${esc(i.check || '')}" data-note="${esc(i.note || '')}"></button>`;
  }
  /** 按來源名稱判斷：官方 → 綠，其他 → 灰 */
  function bySource(src, info) {
    return badge(src && OFFICIAL.test(src) ? 'g' : 's', Object.assign({ src }, info || {}));
  }

  // ---- 彈出說明 ----
  let pop = null, cur = null;
  function ensurePop() {
    if (pop) return pop;
    pop = document.createElement('div');
    pop.className = 'tl-pop no-print';
    pop.setAttribute('role', 'tooltip');
    pop.hidden = true;
    document.body.appendChild(pop);
    return pop;
  }
  function show(btn) {
    const p = ensurePop();
    const L = LEVELS[btn.dataset.tl] || LEVELS.s;
    const row = (k, v) => v ? `<div class="tl-row"><span>${k}</span><b>${esc(v)}</b></div>` : '';
    p.innerHTML = `<div class="tl-head"><i class="tl tl-${btn.dataset.tl}"></i>${L.name}</div><div class="tl-desc">${L.desc}</div>
      ${row('來源', btn.dataset.src)}${row('數據日期', btn.dataset.date)}${row('核對', btn.dataset.check)}${row('備註', btn.dataset.note)}`;
    p.hidden = false;
    const r = btn.getBoundingClientRect();
    const w = Math.min(300, window.innerWidth - 16);
    p.style.width = `${w}px`;
    let left = r.left + r.width / 2 - w / 2;
    left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
    const below = r.bottom + 8 + p.offsetHeight < window.innerHeight;
    p.style.left = `${left + window.scrollX}px`;
    p.style.top = `${(below ? r.bottom + 8 : r.top - p.offsetHeight - 8) + window.scrollY}px`;
    cur = btn;
  }
  function hide() { if (pop) pop.hidden = true; cur = null; }
  const fine = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  document.addEventListener('click', ev => {
    const b = ev.target.closest('.tl[data-tl]');
    if (b) { ev.preventDefault(); ev.stopPropagation(); if (cur === b && !fine) hide(); else show(b); return; }
    if (!ev.target.closest('.tl-pop')) hide();
  }, true);
  if (fine) {
    document.addEventListener('mouseover', ev => { const b = ev.target.closest('.tl[data-tl]'); if (b && b !== cur) show(b); });
    document.addEventListener('mouseout', ev => { const b = ev.target.closest('.tl[data-tl]'); if (b && !(ev.relatedTarget && ev.relatedTarget.closest && ev.relatedTarget.closest('.tl-pop'))) hide(); });
  }
  window.addEventListener('scroll', () => { if (cur) hide(); }, { passive: true });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape') hide(); });

  window.TL = { badge, bySource, LEVELS, OFFICIAL };
})();
