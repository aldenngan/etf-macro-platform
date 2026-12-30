#!/usr/bin/env python3
"""
每日數據異常報告 → public/data/data_quality.json

於每日數據更新後執行，檢查網頁上所有數據的「及時性、完整性、合理性及一致性」：
  1. 更新程序：各數據抓取步驟是否成功、檔案是否於今日更新
  2. 及時性：美國宏觀數據、各經濟體高頻數據、ETF 價格、指數／匯率的最新日期是否過期
  3. 完整性：ETF 價格／派息／規模缺失、經濟體數據缺失
  4. 合理性：ETF 單日異常變動、派息率異常、規模單日大幅變動（與上一版比較）、5 年走勢圖跳變
  5. 一致性：追蹤同一指數／資產的 ETF 單日回報是否吻合（例如 SPY／VOO／IVV、GLD／IAU、2800／2833）
  6. 研究觀點：12 個月觀點是否超過 35 日未更新

level: error（數據可能錯誤，網頁已標示或隱藏）／ warn（需留意）／ info（僅供參考）
"""
import json
import re
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data")
OUT = os.path.join(DATA, "data_quality.json")
HKT = timezone(timedelta(hours=8))
NOW = datetime.now(HKT)
TODAY = NOW.date()

# 追蹤同一指數／資產的 ETF：單日回報應非常接近（容許差異：港股與美股收市時間不同不比較）
TWINS = [
    ["SPY", "VOO", "IVV", "SPLG"], ["QQQ", "QQQM"], ["GLD", "IAU", "GLDM"], ["TLT", "VGLT"], ["AGG", "BND"],
    ["VTI", "ITOT"], ["EFA", "IEFA"], ["IEMG", "VWO"], ["SGOV", "BIL"], ["2800.HK", "2833.HK"],
    ["3033.HK", "3067.HK", "3032.HK"],
]

items: List[Dict[str, Any]] = []


try:
    VERIFIED = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "verified_events.json"), encoding="utf-8"))
except Exception:  # noqa: BLE001
    VERIFIED = {}


def add(level: str, area: str, item: str, msg: str) -> None:
    items.append({"level": level, "area": area, "item": item, "msg": msg})


def load(name: str) -> Optional[Dict[str, Any]]:
    try:
        return json.load(open(os.path.join(DATA, name), encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        add("error", "更新程序", name, f"無法讀取數據檔：{e}")
        return None


def load_prev(name: str) -> Optional[Dict[str, Any]]:
    """上一版（git HEAD）數據，用作比較；沒有則略過比較。"""
    try:
        raw = subprocess.run(["git", "show", f"HEAD:public/data/{name}"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        if raw.returncode == 0 and raw.stdout:
            return json.loads(raw.stdout)
    except Exception:  # noqa: BLE001
        pass
    return None


def days_since(d: Optional[str]) -> Optional[int]:
    if not d:
        return None
    try:
        if len(d) == 7:  # YYYY-MM（月度數據以該月首日計）
            return (TODAY - datetime.strptime(d + "-01", "%Y-%m-%d").date()).days
        return (TODAY - datetime.strptime(d[:10], "%Y-%m-%d").date()).days
    except ValueError:
        return None


def biz_days_since(d: Optional[str]) -> Optional[int]:
    """相隔的工作日數（週末不計）。"""
    if not d:
        return None
    try:
        d0 = datetime.strptime(d[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    n, cur = 0, d0
    while cur < TODAY:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            n += 1
    return n


def check_steps() -> None:
    names = {"STEP_MACRO": "美國宏觀數據（FRED／FOMC／50 年歷史）", "STEP_ETF": "ETF 價格及全球經濟體數據",
             "STEP_PROFILES": "ETF 基金資料（規模、費用）"}
    for env, label in names.items():
        v = os.environ.get(env)
        if v and v not in ("success", "skipped"):
            add("error", "更新程序", label, f"今日更新步驟未能完成（{v}），網頁沿用上一次成功更新的數據")


def check_macro(m: Dict[str, Any]) -> None:
    md = m.get("metadata", {})
    age = days_since((md.get("updated_hkt") or "")[:10])
    if age is None or age > 1:
        add("error", "美國宏觀", "整體", f"宏觀數據最後更新於 {md.get('updated_hkt') or '未知'}，並非今日")
    lm = m.get("latest_macro", {})
    # 月度數據以月初日期記錄：CPI／就業約於下月上旬至中旬公佈，PCE 約於下月底公佈，故 PCE 正常時距較長
    limits = [("cpi_date", "CPI", 80), ("pce_date", "PCE", 95), ("unrate_date", "失業率", 80), ("payems_date", "非農就業", 80),
              ("gdp_date", "GDP", 200), ("fedfunds_date", "聯邦基金利率", 70), ("hy_oas_date", "高收益債利差", 40)]
    for key, label, lim in limits:
        d = lm.get(key)
        a = days_since(d)
        if a is None:
            add("warn", "美國宏觀", label, "沒有數據日期")
        elif a > lim:
            add("warn", "美國宏觀", label, f"最新數據日期為 {d}（{a} 日前），可能未有更新")
    for key, label in [("cpi_yoy", "CPI 按年"), ("unrate", "失業率"), ("fedfunds", "聯邦基金利率"), ("gs10", "10 年期國債收益率")]:
        if lm.get(key) is None:
            add("error", "美國宏觀", label, "沒有數據")
    sep = m.get("fomc_sep", {})
    a = days_since(sep.get("release_date"))
    if a is not None and a > 100:
        add("warn", "美國宏觀", "FOMC 點陣圖", f"最新經濟預測摘要日期為 {sep.get('release_date')}，超過 100 日，請確認聯儲局有否發佈新一份")
    for t, q in (m.get("market_quotes") or {}).items():
        b = biz_days_since(q.get("date"))
        if b is not None and b > 3:
            add("warn", "市場報價", t, f"最新報價日期為 {q.get('date')}，已 {b} 個工作日沒有更新")
    hist = m.get("history", {})
    months = hist.get("months") or []
    if months:
        last = datetime.strptime(months[-1] + "-01", "%Y-%m-%d").date()
        if (TODAY - last).days > 70:
            add("warn", "50 年回測", "歷史數據", f"月度歷史數據只到 {months[-1]}")
        for k, arr in (hist.get("returns") or {}).items():
            bad = [months[i] for i, r in enumerate(arr) if r is None or abs(r) > 0.6]
            if bad:
                add("error", "50 年回測", k, f"有 {len(bad)} 個月份回報缺失或超過 ±60%（例如 {bad[0]}）")


def check_etf(g: Dict[str, Any], prev: Optional[Dict[str, Any]], prof: Optional[Dict[str, Any]], prev_prof: Optional[Dict[str, Any]]) -> None:
    md = g.get("metadata", {})
    age = days_since((md.get("updated_hkt") or "")[:10])
    if age is None or age > 1:
        add("error", "ETF", "整體", f"ETF 數據最後更新於 {md.get('updated_hkt') or '未知'}，並非今日")
    etfs = g.get("etf", {}).get("etfs", [])
    pmap = {e["t"]: e for e in (prev or {}).get("etf", {}).get("etfs", [])} if prev else {}
    byT = {e["t"]: e for e in etfs}
    n_fail, stale, thin, infos, specials = [], [], [], [], []
    for e in etfs:
        t = e["t"]
        if not e.get("ok") or e.get("price") is None:
            n_fail.append(t)
            continue
        b = biz_days_since(e.get("date") or e.get("last_date"))
        if b is not None and b > 4:
            if e.get("last_trade") and not e.get("stale") and e.get("last_trade") == e.get("date"):
                thin.append(f"{t}（{e['last_trade']}）")
            else:
                stale.append(f"{t}（{e.get('date') or e.get('last_date')}）")
        if e.get("yld_info"):
            infos.append(f"{t}：{e['yld_info']}")
        if e.get("special_divs"):
            specials.append(f"{t}（" + "、".join(f"{d['date']} {d['amt']}" for d in e["special_divs"]) + f"，相當於 {e.get('yld_special') or 0:.1f}%）")
        lev = abs(e.get("lev") or 1)
        d1 = e.get("chg_1d")
        lim = 25 * max(1, lev) if e.get("cat") not in ("structured",) else 40 * max(1, lev)
        if d1 is not None and abs(d1) > lim:
            add("error", "ETF", t, f"單日變動 {d1:+.1f}%，遠超正常範圍，可能是拆合股或數據錯誤，請核實")
        if e.get("yld_note"):
            add("warn", "ETF 派息", t, f"{e['yld_note']}；網頁派息率顯示「沒有數據」，不計入現金流")
        pe = pmap.get(t)
        if (pe and e.get("yld") is not None and pe.get("yld") is not None and abs(e["yld"] - pe["yld"]) > 3 and e.get("cat") != "structured"
                and not e.get("special_divs") and "special_divs" in pe and not e.get("yld_src")):
            add("warn", "ETF 派息", t, f"派息率由 {pe['yld']:.2f}% 變為 {e['yld']:.2f}%（一日內變動超過 3 個百分點）")
    if n_fail:
        add("error", "ETF", f"{len(n_fail)} 隻", "未能取得今日價格：" + "、".join(n_fail[:30]) + ("…" if len(n_fail) > 30 else ""))
    if stale:
        add("warn", "ETF", f"{len(stale)} 隻", "價格超過 4 個工作日沒有更新（可能停牌或已除牌）：" + "、".join(stale[:20]) + ("…" if len(stale) > 20 else ""))
    if thin:
        add("info", "ETF", f"{len(thin)} 隻", "成交疏落：數據源報價時間顯示多日沒有成交，網頁顯示最近一次成交價及日期（非數據錯誤）：" + "、".join(thin[:20]))
    if specials:
        add("info", "ETF 派息", f"{len(specials)} 隻", "特別分派（金額超過以往任何一次派息 2.5 倍，通常為資本增值分派），不計入經常性派息率及現金流，另行顯示：" + "、".join(specials[:20]))
    for x in infos[:40]:
        add("info", "ETF 派息", x.split("：")[0], x.split("：", 1)[1])

    # 一致性：同一指數 ETF 單日回報
    for grp in TWINS:
        rows = [(t, byT[t].get("chg_1d"), byT[t].get("date")) for t in grp if t in byT and byT[t].get("chg_1d") is not None]
        if len(rows) < 2:
            continue
        dates = {r[2] for r in rows}
        if len(dates) > 1:
            continue
        vals = [r[1] for r in rows]
        if max(vals) - min(vals) > 1.0:
            add("error", "一致性", "／".join(r[0] for r in rows), "追蹤同一指數的 ETF 單日回報相差超過 1 個百分點（" + "、".join(f"{r[0]} {r[1]:+.2f}%" for r in rows) + "），其中一隻數據可能有誤")

    # 規模（AUM）
    if prof:
        pf = prof.get("profiles", {})
        ppf = (prev_prof or {}).get("profiles", {}) if prev_prof else {}
        miss = [t for t in byT if not (pf.get(t) or {}).get("aum_usd") and byT[t].get("cat") != "ust_cash"]
        if miss:
            add("info", "ETF 規模", f"{len(miss)} 隻", "沒有可核實的資產規模數據，網頁顯示「沒有數據」：" + "、".join(miss[:25]) + ("…" if len(miss) > 25 else ""))
        for t, p in pf.items():
            a1, a0 = p.get("aum_usd"), (ppf.get(t) or {}).get("aum_usd")
            if a1 and a0 and (a1 / a0 > 2 or a1 / a0 < 0.5):
                add("error", "ETF 規模", t, f"資產規模由 US${a0/1e6:,.0f}M 變為 US${a1/1e6:,.0f}M（一日內變動超過一倍），可能是貨幣單位或數據錯誤")
        md2 = prof.get("metadata") or {}
        a = days_since((md2.get("updated_hkt") or md2.get("updated_utc") or "")[:10])
        if a is not None and a > 1:
            add("warn", "ETF 規模", "整體", f"基金資料最後更新於 {md2.get('updated_hkt') or md2.get('updated_utc')}")

    # 5 年走勢圖：每週收市價跳變
    pxdir = os.path.join(DATA, "px")
    if os.path.isdir(pxdir):
        jumps = []
        for fn in os.listdir(pxdir):
            try:
                x = json.load(open(os.path.join(pxdir, fn), encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            t = x.get("t") or fn[:-5]
            e = byT.get(t, {})
            lim = 2.2 if e.get("cat") == "structured" or e.get("sub") == "虛擬資產" else 1.6
            a = x.get("a") or []
            ver = {v["date"]: v for v in (VERIFIED.get("jumps", {}).get(t) or [])}
            for i in range(1, len(a)):
                if x["d"][i] in ver:
                    if a[i - 1] and a[i] and (a[i] / a[i - 1] > lim or a[i] / a[i - 1] < 1 / lim):
                        v = ver[x["d"][i]]
                        add("info", "走勢圖", t, f"{x['d'][i]} 單週大幅變動已核實為真實市況：{v.get('note')}（{v.get('source')}）")
                    continue
                if a[i - 1] and a[i] and (a[i] / a[i - 1] > lim or a[i] / a[i - 1] < 1 / lim):
                    jumps.append(f"{t}（{x['d'][i]}）")
                    break
        if jumps:
            add("warn", "走勢圖", f"{len(jumps)} 隻", "5 年走勢圖出現單週大幅跳變，請核實是否真實市況：" + "、".join(jumps[:20]))


def check_global(g: Dict[str, Any], outlook: Optional[Dict[str, Any]]) -> None:
    gl = g.get("global", {})
    labels = {"policy": "政策利率", "y10": "10 年期國債收益率", "cpi": "CPI 按年", "unemp": "失業率"}
    missing: Dict[str, List[str]] = {}
    for e in gl.get("economies", []):
        for k, lab in labels.items():
            if not (e.get("hf") or {}).get(k):
                missing.setdefault(lab, []).append(e["zh"])
        for qk, nm in (("idx_q", e.get("index_name")), ("fx_q", e.get("fx_name"))):
            q = e.get(qk)
            if (qk == "fx_q" and not e.get("fx")):
                continue
            if not q:
                add("error", "全球經濟體", f"{e['zh']} {nm}", "沒有數據")
                continue
            b = biz_days_since(q.get("date"))
            if q.get("stale") or (b is not None and b > 3):
                add("warn", "全球經濟體", f"{e['zh']} {nm}", f"最新數據日期為 {q.get('date')}，未有更新")
    for lab, lst in missing.items():
        add("info", "全球經濟體", lab, f"以下經濟體沒有可用的每日／每月官方數據，網頁顯示「沒有數據」：{'、'.join(lst)}")
    imf = gl.get("imf") or {}
    a = days_since(imf.get("fetched"))
    if a is None or a > 1:
        add("warn", "全球經濟體", "IMF 預測", f"IMF 數據今日未能更新（上次成功：{imf.get('fetched') or '未知'}），網頁沿用上一次數據")
    if outlook:
        meta = outlook.get("meta", {})
        a = days_since(meta.get("as_of"))
        if a is None or a > 35:
            add("warn", "研究觀點", "12 個月觀點", f"12 個月預期回報、主題及經濟體分析最後更新於 {meta.get('as_of') or '未知'}，已超過 35 日")


OFFICIAL_RE = re.compile(r"FRED|聯儲|BIS|國際結算|金管局|HKMA|OECD|Eurostat|歐洲央行|ECB|IMF|BLS|BEA|統計|官網|iShares|SPDR|發行商", re.I)


def build_trust(g: Optional[Dict[str, Any]], prof: Optional[Dict[str, Any]], outlook: Optional[Dict[str, Any]], m: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """數據可信度總覽：綠＝已核實（官方一手或兩個來源一致）、灰＝單一來源、橙＝代理／推算、紅＝來源不一致。"""
    rows: List[Dict[str, Any]] = []

    def row(cat: str, note: str, **k: int) -> None:
        r = {"cat": cat, "g": 0, "s": 0, "p": 0, "r": 0, "na": 0, "note": note}
        r.update(k)
        rows.append(r)

    etfs = ((g or {}).get("etf") or {}).get("etfs") or []
    P = (prof or {}).get("profiles") or {}
    ok = [e for e in etfs if e.get("ok") is not False]
    row("ETF 價格及回報", "Yahoo Finance 經調整價格；每月以 TradingView 抽樣核對主要 ETF",
        s=sum(1 for e in ok if e.get("price") is not None and not e.get("stale")),
        r=sum(1 for e in ok if e.get("stale")), na=len(etfs) - sum(1 for e in ok if e.get("price") is not None))
    yg = ys = yr = yna = 0
    for e in ok:
        if e.get("yld_note"):
            yr += 1
        elif e.get("yld") is None:
            yna += 1
        elif re.search("核對|官網", e.get("yld_src") or ""):
            yg += 1
        else:
            ys += 1
    row("ETF 派息率", "綠：與 iShares 官網 12 個月往績派息率核對；灰：只有 Yahoo 派息紀錄；紅：紀錄異常，網頁顯示沒有數據", g=yg, s=ys, r=yr, na=yna)
    ag = asg = ana = eg = es = ena = 0
    for e in ok:
        p = P.get(e["t"]) or {}
        if p.get("aum_usd") is None:
            ana += 1
        elif p.get("aum_src"):
            ag += 1
        else:
            asg += 1
        if p.get("er_official") is not None:
            eg += 1
        elif p.get("net_er") is not None or p.get("er") is not None:
            es += 1
        else:
            ena += 1
    row("ETF 資產規模", "綠：發行商官網（iShares、SPDR）；灰：Yahoo（已按資產淨值及匯率核實基金貨幣）", g=ag, s=asg, na=ana)
    row("ETF 總開支比率", "綠：發行商官網；灰：Yahoo", g=eg, s=es, na=ena)
    hg = hs = hna = 0
    for ec in ((g or {}).get("global") or {}).get("economies") or []:
        for k in ("policy", "y10", "cpi", "unemp"):
            h = (ec.get("hf") or {}).get(k)
            if not h or h.get("v") is None:
                hna += 1
            elif OFFICIAL_RE.search(h.get("src") or ""):
                hg += 1
            else:
                hs += 1
    row("各經濟體政策利率、10 年期國債、CPI、失業率", "綠：央行、統計機構或國際組織官方數據（FRED、BIS、金管局、OECD、Eurostat、歐洲央行）", g=hg, s=hs, na=hna)
    mk = ((g or {}).get("global") or {}).get("markets") or {}
    row("市場報價（美元指數、黃金、原油、美債等）", "Yahoo Finance；美國 10 年期國債另與 FRED DGS10 核對",
        s=sum(1 for v in mk.values() if v.get("last") is not None and not v.get("stale")), r=sum(1 for v in mk.values() if v.get("stale")))
    blocks = ((outlook or {}).get("etf_model") or {}).get("blocks") or []
    row("12 個月預期回報及主題觀點", "研究部假設（每月經 Alden 批核後發佈），屬推算", p=len(blocks))
    row("組合回測", "實際 ETF 數據期間為灰（單一來源）；ETF 上市前以代理回填、1975 年起以資產類別指數近似為橙", s=1, p=2)
    return rows


def main() -> int:
    check_steps()
    m = load("market_macro_data.json")
    g = load("etf_global_data.json")
    prof = load("etf_profiles.json")
    outlook = load("global_outlook.json")
    if m:
        check_macro(m)
    if g:
        check_etf(g, load_prev("etf_global_data.json"), prof, load_prev("etf_profiles.json"))
        check_global(g, outlook)
    order = {"error": 0, "warn": 1, "info": 2}
    items.sort(key=lambda x: (order[x["level"]], x["area"]))
    summary = {lv: sum(1 for i in items if i["level"] == lv) for lv in order}
    out = {"generated_hkt": NOW.strftime("%Y-%m-%d %H:%M HKT"), "summary": summary, "items": items,
           "trust": build_trust(g, prof, outlook, m)}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=0)
    print(f"[QUALITY] errors={summary['error']} warnings={summary['warn']} info={summary['info']}")
    for i in items:
        if i["level"] != "info":
            print(f"  [{i['level'].upper()}] {i['area']} · {i['item']}: {i['msg']}")
    # 供 GitHub Actions 開／更新 issue 通知
    md_path = os.path.join(ROOT, "data_quality_issue.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"**數據異常報告 · {out['generated_hkt']}**\n\n錯誤 {summary['error']} 項 · 警告 {summary['warn']} 項\n\n")
        for i in items:
            if i["level"] in ("error", "warn"):
                f.write(f"- {'🔴' if i['level'] == 'error' else '🟡'} **{i['area']} · {i['item']}**：{i['msg']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
