#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETF 詳細資料（客戶說明用）— 每日更新
================================================================
輸出：public/data/etf_profiles.json（網頁點擊 ETF 時才載入）

每隻 ETF：
1. Yahoo Finance quoteSummary（需 cookie + crumb）：
   資產規模、總開支比率/管理費、基金公司、類別、成立日期、資產淨值、Beta、
   官方策略簡介、十大持倉、行業分佈、資產分佈（股/債/現金）、
   債券存續期與信貸評級分佈、股票估值（市盈率/市賬率）、
   官方 3/5/10 年風險統計（標準差、夏普、Alpha、Beta）。
2. Yahoo chart（上市至今月線，含除息）自行計算：
   10 年年化總回報（成立不足 10 年則用成立至今並標注成立日期）、
   成立至今年化、近 10 個曆年回報、逐年派息、10 年／成立至今最大回撤、
   年化波幅與夏普比率（無風險利率假設為 0%，網頁標明）。

零第三方依賴。任何 ETF 抓取失敗時保留上一版資料。
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNIVERSE_PATH = os.path.join(ROOT, "scripts", "etf_universe.json")
OUT_PATH = os.path.join(ROOT, "public", "data", "etf_profiles.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HKT = timezone(timedelta(hours=8))
MODULES = ",".join([
    "price", "summaryDetail", "defaultKeyStatistics", "fundProfile",
    "topHoldings", "fundPerformance", "assetProfile", "quoteType",
])

COOKIE_JAR = os.path.join(tempfile.gettempdir(), "yahoo_cookies.txt")
CRUMB: Optional[str] = None


def curl(url: str, cookies: bool = False, timeout: int = 30, retries: int = 3) -> str:
    cmd = ["curl", "-sSL", "--compressed", "--max-time", str(timeout), "-A", UA]
    if cookies:
        cmd += ["-b", COOKIE_JAR, "-c", COOKIE_JAR]
    cmd.append(url)
    last = ""
    for i in range(retries):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
            if r.returncode == 0 and r.stdout.strip():
                if '"code":"Too Many Requests"' in r.stdout or r.stdout.startswith("Too Many"):
                    last = "429"
                    time.sleep(3 * (i + 1))
                    continue
                return r.stdout
            last = r.stderr.strip() or f"exit {r.returncode}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{url} :: {last}")


def init_crumb() -> Optional[str]:
    """取得 Yahoo cookie 及 crumb（quoteSummary 必需）。"""
    try:
        if os.path.exists(COOKIE_JAR):
            os.remove(COOKIE_JAR)
        subprocess.run(["curl", "-sSL", "--max-time", "20", "-A", UA, "-c", COOKIE_JAR, "-o", os.devnull,
                        "https://fc.yahoo.com"], capture_output=True, timeout=30)
        subprocess.run(["curl", "-sSL", "--max-time", "20", "-A", UA, "-b", COOKIE_JAR, "-c", COOKIE_JAR,
                        "-o", os.devnull, "https://finance.yahoo.com/quote/SPY"], capture_output=True, timeout=30)
        c = curl("https://query2.finance.yahoo.com/v1/test/getcrumb", cookies=True, retries=2).strip()
        if c and len(c) < 40 and "<" not in c and "{" not in c:
            return c
        print(f"[CRUMB] unexpected response: {c[:80]!r}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[CRUMB] failed: {e}", file=sys.stderr)
    return None


def raw(o: Any) -> Any:
    if isinstance(o, dict):
        if "raw" in o:
            return o["raw"]
        if not o:
            return None
    return o


def r2(x: Any, n: int = 2) -> Optional[float]:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, n)


def pct(x: Any) -> Optional[float]:
    """Yahoo 以小數表示的百分比 → 百分數。"""
    v = r2(raw(x), 6)
    return r2(v * 100, 2) if v is not None else None


# --------------------------------------------------------------------------
# quoteSummary
# --------------------------------------------------------------------------
MODULES_MIN = "price,summaryDetail,defaultKeyStatistics,fundProfile,assetProfile,topHoldings"


def quote_summary(sym: str) -> Dict[str, Any]:
    if not CRUMB:
        return {}
    enc = urllib.parse.quote(sym, safe="")
    res = None
    err = None
    for mods in (MODULES, MODULES_MIN, "price,summaryDetail,defaultKeyStatistics"):
        url = (f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{enc}"
               f"?modules={mods}&crumb={urllib.parse.quote(CRUMB)}")
        data = json.loads(curl(url, cookies=True))
        res = ((data.get("quoteSummary") or {}).get("result") or [None])[0]
        if res:
            break
        err = (data.get("quoteSummary") or {}).get("error")
    if not res:
        raise RuntimeError(f"no quoteSummary: {err}")
    sd = res.get("summaryDetail") or {}
    ks = res.get("defaultKeyStatistics") or {}
    fp = res.get("fundProfile") or {}
    th = res.get("topHoldings") or {}
    perf = res.get("fundPerformance") or {}
    ap = res.get("assetProfile") or {}
    pr = res.get("price") or {}
    fees = fp.get("feesExpensesInvestment") or {}

    out: Dict[str, Any] = {
        "aum": raw(sd.get("totalAssets")) or raw(ks.get("totalAssets")),
        "nav": r2(raw(sd.get("navPrice")), 4),
        "beta3y": r2(raw(ks.get("beta3Year")) or raw(sd.get("beta")), 2),
        "family": fp.get("family") or ks.get("fundFamily") or pr.get("exchangeName"),
        "category": fp.get("categoryName") or ks.get("category"),
        "legal_type": fp.get("legalType") or ks.get("legalType"),
        "exchange": pr.get("exchangeName"),
        "inception_ts": raw(ks.get("fundInceptionDate")),
        "er": pct(fees.get("annualReportExpenseRatio")) or pct(sd.get("expenseRatio")) or pct(ks.get("annualReportExpenseRatio")),
        "net_er": pct(fees.get("netExpRatio")) or pct(sd.get("netExpenseRatio")),
        "turnover": pct(fees.get("annualHoldingsTurnover")) or pct(ks.get("annualHoldingsTurnover")),
        "summary": (ap.get("longBusinessSummary") or ks.get("longBusinessSummary") or "").strip()[:1200] or None,
        "yld_official": pct(sd.get("yield")) or pct(ks.get("yield")),
    }
    # 持倉
    holds = []
    for h in (th.get("holdings") or [])[:10]:
        holds.append({"s": h.get("symbol"), "n": h.get("holdingName"), "w": pct(h.get("holdingPercent"))})
    out["holdings"] = holds or None
    sectors = []
    for item in th.get("sectorWeightings") or []:
        for k, v in item.items():
            w = pct(v)
            if w and w > 0.05:
                sectors.append({"k": k, "w": w})
    out["sectors"] = sorted(sectors, key=lambda x: -x["w"]) or None
    out["alloc"] = {k: pct(th.get(f)) for k, f in
                    [("stock", "stockPosition"), ("bond", "bondPosition"), ("cash", "cashPosition"),
                     ("preferred", "preferredPosition"), ("convertible", "convertiblePosition"), ("other", "otherPosition")]
                    if pct(th.get(f)) not in (None, 0.0)} or None
    eq = th.get("equityHoldings") or {}
    # Yahoo 以倒數形式提供（如 0.05 = 市盈率 20 倍）
    es = {}
    for k, f in [("pe", "priceToEarnings"), ("pb", "priceToBook"), ("ps", "priceToSales")]:
        v = r2(raw(eq.get(f)), 6)
        if v and v > 0:
            es[k] = r2(1 / v if v < 1 else v, 1)
    out["equity_stats"] = es or None
    ratings = []
    for item in th.get("bondRatings") or []:
        for k, v in item.items():
            w = pct(v)
            if w and w > 0.05:
                ratings.append({"k": k, "w": w})
    out["bond_ratings"] = ratings or None
    # 官方期間回報 & 風險統計
    tr = perf.get("trailingReturns") or {}
    out["trailing_official"] = {k: pct(tr.get(k)) for k in ["ytd", "oneYear", "threeYear", "fiveYear", "tenYear"] if pct(tr.get(k)) not in (None, 0.0)} or None
    rs = []
    for x in ((perf.get("riskOverviewStatistics") or {}).get("riskStatistics") or []):
        if not any(raw(x.get(f)) for f in ("stdDev", "sharpeRatio", "alpha", "beta")):
            continue
        rs.append({"p": x.get("year"), "sd": r2(raw(x.get("stdDev")), 2), "sharpe": r2(raw(x.get("sharpeRatio")), 2),
                   "alpha": r2(raw(x.get("alpha")), 2), "beta": r2(raw(x.get("beta")), 2), "r2": r2(raw(x.get("rSquared")), 1)})
    out["risk_official"] = rs or None
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


# --------------------------------------------------------------------------
# 長期歷史（自行計算）
# --------------------------------------------------------------------------
def long_history(sym: str) -> Dict[str, Any]:
    enc = urllib.parse.quote(sym, safe="")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}"
           f"?range=max&interval=1mo&events=div%7Csplit&includeAdjustedClose=true")
    data = json.loads(curl(url))
    res = ((data.get("chart") or {}).get("result") or [None])[0]
    if not res:
        raise RuntimeError("no chart")
    meta = res.get("meta") or {}
    ts = res.get("timestamp") or []
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    adj = ((res.get("indicators", {}).get("adjclose") or [{}])[0]).get("adjclose") or q.get("close") or []
    close = q.get("close") or []
    pts = [(t, float(a)) for t, a, c in zip(ts, adj, close) if a and c and a > 0]
    # 重採樣為月末數列（Yahoo 對較新 ETF 的 max 範圍可能回傳較密的數據點）
    mon: Dict[str, Any] = {}
    for t, a in pts:
        mon[datetime.fromtimestamp(t, HKT).strftime("%Y-%m")] = (t, a)
    keys = sorted(mon)
    tsv = [mon[k][0] for k in keys]
    adjv = [mon[k][1] for k in keys]
    # 短暫錯誤數據點：月線跳變 >2.5 倍後兩個月內回到原水平 → 剔除
    bad = set()
    for i in range(1, len(adjv) - 1):
        r0 = adjv[i] / adjv[i - 1]
        if r0 < 0.4 or r0 > 2.5:
            for k in range(i + 1, min(len(adjv), i + 3)):
                if abs(adjv[k] / adjv[i - 1] - 1) < 0.2:
                    bad.update(range(i, k))
                    break
    if bad:
        keys = [x for n_, x in enumerate(keys) if n_ not in bad]
        tsv = [x for n_, x in enumerate(tsv) if n_ not in bad]
        adjv = [x for n_, x in enumerate(adjv) if n_ not in bad]
    # 未調整拆股（月線跳變 >3.3 倍且持續）
    for i in range(1, len(adjv)):
        ratio = adjv[i] / adjv[i - 1]
        nxt = adjv[i + 1:i + 4]
        if (ratio < 0.3 or ratio > 3.3) and ((not nxt) or all(abs(x / adjv[i] - 1) < 0.35 for x in nxt)):
            for j in range(i):
                adjv[j] *= ratio
    if len(adjv) < 3:
        raise RuntimeError("short history")
    first_trade = meta.get("firstTradeDate") or tsv[0]
    now = tsv[-1]
    years_listed = (now - first_trade) / (365.25 * 86400)

    def ann(years: int) -> Optional[float]:
        if years_listed < years - 0.05:
            return None
        m = years * 12
        if len(adjv) <= m:
            return None
        r = adjv[-1] / adjv[-1 - m]
        return r2((r ** (1 / years) - 1) * 100)

    span_si = (now - tsv[0]) / (365.25 * 86400)
    out: Dict[str, Any] = {
        "first_trade": datetime.fromtimestamp(first_trade, HKT).strftime("%Y-%m-%d"),
        "hist_start": keys[0],
        "years_listed": r2(years_listed, 1),
        "ann_10y": ann(10),
        "ann_5y": ann(5),
        "ann_3y": ann(3),
        "ann_si": r2(((adjv[-1] / adjv[0]) ** (1 / span_si) - 1) * 100) if span_si >= 1 else None,
        "cum_si": r2((adjv[-1] / adjv[0] - 1) * 100),
    }
    # 年化波幅、夏普（0% 無風險利率）、最大回撤：近 10 年或成立至今（月度數據）
    win = adjv[-121:]
    rets = [win[i] / win[i - 1] - 1 for i in range(1, len(win))]
    if len(rets) >= 12:
        mu = sum(rets) / len(rets)
        sd = math.sqrt(sum((x - mu) ** 2 for x in rets) / (len(rets) - 1))
        out["vol_win"] = r2(sd * math.sqrt(12) * 100)
        yrs = len(rets) / 12
        cagr = (win[-1] / win[0]) ** (1 / yrs) - 1
        out["sharpe_win"] = r2(cagr / (sd * math.sqrt(12)), 2) if sd > 0 else None
        peak, mdd, mdd_at = win[0], 0.0, None
        for i, v in enumerate(win):
            peak = max(peak, v)
            dd = v / peak - 1
            if dd < mdd:
                mdd, mdd_at = dd, i
        out["mdd_win"] = r2(mdd * 100)
        out["win_years"] = r2(yrs, 1)
        base = len(adjv) - len(win)
        if mdd_at is not None:
            out["mdd_date"] = datetime.fromtimestamp(tsv[base + mdd_at], HKT).strftime("%Y-%m")
        out["best_month"] = r2(max(rets) * 100)
        out["worst_month"] = r2(min(rets) * 100)
        out["pos_months"] = r2(sum(1 for x in rets if x > 0) / len(rets) * 100, 0)
    # 曆年回報
    ye: Dict[int, float] = {}
    for t, v in zip(tsv, adjv):
        ye[datetime.fromtimestamp(t, HKT).year] = v
    yrs_sorted = sorted(ye)
    cal = []
    for i in range(1, len(yrs_sorted)):
        y0, y1 = yrs_sorted[i - 1], yrs_sorted[i]
        cal.append({"y": y1, "r": r2((ye[y1] / ye[y0] - 1) * 100), "ytd": y1 == datetime.fromtimestamp(now, HKT).year})
    out["calendar"] = cal[-11:]
    # 逐年派息
    divs = ((res.get("events") or {}).get("dividends") or {}).values()
    per_year: Dict[int, float] = {}
    cnt: Dict[int, int] = {}
    for d in divs:
        if not d.get("amount"):
            continue
        y = datetime.fromtimestamp(int(d["date"]), HKT).year
        per_year[y] = per_year.get(y, 0) + float(d["amount"])
        cnt[y] = cnt.get(y, 0) + 1
    out["div_years"] = [{"y": y, "amt": r2(per_year[y], 4), "n": cnt[y]} for y in sorted(per_year)][-10:] or None
    out["ccy"] = meta.get("currency")
    return out


def profile(u: Dict[str, Any]) -> Dict[str, Any]:
    sym = u["t"]
    row: Dict[str, Any] = {}
    errs = []
    try:
        row.update(long_history(sym))
    except Exception as e:  # noqa: BLE001
        errs.append(f"hist: {e}")
    try:
        row.update(quote_summary(sym))
    except Exception as e:  # noqa: BLE001
        errs.append(f"qs: {e}")
    if row.get("inception_ts"):
        row["inception"] = datetime.fromtimestamp(int(row.pop("inception_ts")), HKT).strftime("%Y-%m-%d")
    else:
        row.pop("inception_ts", None)
        row["inception"] = row.get("first_trade")
    if errs:
        row["_err"] = "; ".join(errs)[:300]
    return row


HIST_KEYS = {"first_trade", "hist_start", "years_listed", "ann_10y", "ann_5y", "ann_3y", "ann_si", "cum_si", "vol_win",
             "sharpe_win", "mdd_win", "win_years", "mdd_date", "best_month", "worst_month", "pos_months", "calendar",
             "div_years", "ccy"}
QS_KEYS = {"aum", "nav", "beta3y", "family", "category", "legal_type", "exchange", "inception", "er", "net_er", "turnover",
           "summary", "yld_official", "holdings", "sectors", "alloc", "equity_stats", "bond_ratings", "trailing_official",
           "risk_official"}


# ---------------------------------------------------------------------------
# 基金貨幣核實：Yahoo 的 totalAssets／navPrice 以「基金基礎貨幣」報價（例如 2840.HK 以美元、
# A 股 ETF 以人民幣、3121.HK 以韓圜），並非交易貨幣。以「收市價 ÷ NAV」對比匯率判斷基礎貨幣，
# 再換算美元規模；無法可靠判斷時不顯示，避免錯誤數字。
# ---------------------------------------------------------------------------
FX_SYMS = {"USD": "HKD=X", "CNY": "CNYHKD=X", "JPY": "JPYHKD=X", "KRW": "KRWHKD=X", "EUR": "EURHKD=X",
           "SGD": "SGDHKD=X", "TWD": "TWDHKD=X", "INR": "INRHKD=X", "GBP": "GBPHKD=X", "AUD": "AUDHKD=X"}


def fx_to_hkd() -> Dict[str, float]:
    out = {"HKD": 1.0}
    for ccy, sym in FX_SYMS.items():
        try:
            j = json.loads(curl(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d"))
            px = j["chart"]["result"][0]["meta"].get("regularMarketPrice")
            if px:
                out[ccy] = float(px)
        except Exception:  # noqa: BLE001
            pass
    return out


def verify_fund_ccy(out: Dict[str, Any], uni) -> None:
    prices = {}
    try:
        g = json.load(open(os.path.join(ROOT, "public", "data", "etf_global_data.json"), encoding="utf-8"))
        prices = {e["t"]: e.get("price") for e in g["etf"]["etfs"]}
    except Exception:  # noqa: BLE001
        pass
    fx = fx_to_hkd()
    usd_hkd = fx.get("USD", 7.8)
    us_aum = {p.get("aum"): t for t, p in out.items() if not t.endswith(".HK") and p.get("aum")}
    n_bad = 0
    for u in uni:
        t = u["t"]
        p = out.get(t)
        if not p:
            continue
        for k in ("fund_ccy", "aum_usd", "aum_note", "nav_ccy"):
            p.pop(k, None)
        trade = "HKD" if t.endswith(".HK") else "USD"
        price, nav = prices.get(t), p.get("nav")
        base = None
        if trade == "USD":
            base = "USD"  # 美國上市 ETF 一律以美元計價
        elif price and nav and nav > 0:
            ratio = price / nav  # 每 1 單位基礎貨幣值多少港元
            best = min(fx.items(), key=lambda kv: abs(math.log(ratio / kv[1])))
            # 槓桿及反向產品（7xxx）價格波動極大，數據源 NAV 稍為滯後已會偏離，故要求更接近才接受
            tol = 0.1 if t[:1] == "7" else 0.2
            if abs(math.log(ratio / best[1])) < tol:
                base = best[0]
        if base is None:
            p["aum_note"] = "未能核實基金規模的貨幣單位，暫不顯示"
            if p.get("aum"):
                n_bad += 1
            continue
        p["fund_ccy"] = base
        p["nav_ccy"] = base
        aum = p.get("aum")
        if aum and aum > 0:
            hkd_val = aum * (fx.get(base, 1.0) if base != "USD" else usd_hkd)
            p["aum_usd"] = round(hkd_val / usd_hkd)
            if trade == "HKD" and aum in us_aum:
                p["aum_note"] = f"與 {us_aum[aum]} 為同一基金（香港第二上市），規模為全球總規模"
        elif aum is not None and aum <= 0:
            p.pop("aum", None)
    print(f"[CCY] fund currency verified; {n_bad} AUM values hidden (unverifiable currency); FX={ {k: round(v, 4) for k, v in fx.items()} }")


# ---------------------------------------------------------------------------
# 發行商官方數據（免費）：iShares 產品篩選器 JSON、SPDR（State Street）基金搜尋器 JSON
# 官方資產規模及費用率優先於 Yahoo；與 Yahoo 相差逾 3 倍時記錄於日誌（數據異常報告會比較前後變動）
# ---------------------------------------------------------------------------
def _num(x):
    if isinstance(x, dict):
        x = x.get("r")
    if isinstance(x, list) and len(x) > 1:
        x = x[1]
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fetch_issuer_data() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    # iShares（BlackRock 美國）
    try:
        raw = curl("https://www.ishares.com/us/product-screener/product-screener-v3.1.jsn?dcrPath=/templatedata/config/"
                   "product-screener-v3/data/en/us-ishares/ishares-product-screener-backend-config&siteEntryPassthrough=true",
                   timeout=90, retries=2)
        data = json.loads(raw)
        n = 0
        for rec in data.values():
            if not isinstance(rec, dict) or rec.get("productType") != "ISHARES_FUND_DATA":
                continue
            t = str(rec.get("localExchangeTicker") or "").strip().upper()
            if not t or t == "-":
                continue
            aum = _num(rec.get("totalNetAssetsFund")) or _num(rec.get("totalNetAssets"))
            er = _num(rec.get("netr"))
            if er is None:
                er = _num(rec.get("ter")) if _num(rec.get("ter")) is not None else _num(rec.get("fees"))
            asof = rec.get("totalNetAssetsFundAsOf")
            asof_r = _num(asof)
            asof_s = None
            if asof_r:
                a = str(int(asof_r))
                asof_s = f"{a[:4]}-{a[4:6]}-{a[6:8]}" if len(a) == 8 else None
            yld = _num(rec.get("twelveMonTrlYield"))
            ya = rec.get("twelveMonTrlYieldAsOf")
            yasof = None
            for cand in ((ya.get("r"), ya.get("d")) if isinstance(ya, dict) else (ya,)):
                c = str(cand or "").strip()
                for fmt in ("%Y%m%d", "%b %d, %Y", "%Y-%m-%d"):
                    try:
                        yasof = datetime.strptime(c.split(".")[0], fmt).strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        continue
                if yasof:
                    break
            out[t] = {"aum_usd": aum, "er": er, "asof": asof_s, "src": "iShares 官網",
                      "yld12": yld if yld is not None and 0 <= yld < 60 else None, "yld12_asof": yasof}
            n += 1
        print(f"[ISSUER] iShares: {n} funds")
    except Exception as e:  # noqa: BLE001
        print(f"  [ISSUER] iShares failed: {e}", file=sys.stderr)
    # SPDR（State Street）
    try:
        raw = curl("https://www.ssga.com/bin/v1/ssmp/fund/fundfinder?country=us&language=en&role=intermediary&product=etfs&ui=fund-finder",
                   timeout=90, retries=2)
        funds = json.loads(raw)["data"]["funds"]["etfs"]["datas"]
        n = 0
        for f in funds:
            t = str(f.get("fundFilter") or f.get("fundTicker") or "").replace("®", "").strip().upper()
            if not t:
                continue
            aum_m = _num(f.get("aum"))
            er = _num(f.get("ter"))
            asof = f.get("asOfDate")
            asof_s = asof[1] if isinstance(asof, list) and len(asof) > 1 else None
            out.setdefault(t, {"aum_usd": aum_m * 1e6 if aum_m else None, "er": er, "asof": asof_s,
                               "src": "SPDR 官網", "er_label": "總費用率（gross）"})
            n += 1
        print(f"[ISSUER] SPDR: {n} funds")
    except Exception as e:  # noqa: BLE001
        print(f"  [ISSUER] SPDR failed: {e}", file=sys.stderr)
    return out


def apply_issuer_data(out: Dict[str, Any], uni) -> None:
    iss = fetch_issuer_data()
    for p in out.values():
        for k in ("aum_src", "aum_asof", "er_official", "er_src", "yld12_official", "yld12_asof", "yld12_src"):
            p.pop(k, None)
    n_aum = n_er = 0
    for u in uni:
        t = u["t"]
        if t.endswith(".HK") or t not in iss:
            continue
        p = out.setdefault(t, {})
        d = iss[t]
        if d.get("aum_usd") and d["aum_usd"] > 0:
            y = p.get("aum_usd")
            if y and (d["aum_usd"] / y > 3 or d["aum_usd"] / y < 1 / 3):
                print(f"  [ISSUER] {t}: official AUM {d['aum_usd']/1e6:,.0f}M vs Yahoo {y/1e6:,.0f}M", file=sys.stderr)
            p["aum_usd"] = round(d["aum_usd"])
            p["aum"] = round(d["aum_usd"])
            p["fund_ccy"] = "USD"
            p["aum_src"] = d["src"]
            p["aum_asof"] = d.get("asof")
            p.pop("aum_note", None)
            n_aum += 1
        if d.get("yld12") is not None:
            p["yld12_official"] = round(d["yld12"], 3)
            p["yld12_asof"] = d.get("yld12_asof")
            p["yld12_src"] = d["src"]
        if d.get("er") is not None and 0 <= d["er"] < 10:
            p["er_official"] = round(d["er"], 4)
            p["er_src"] = d["src"] + (f"・{d['er_label']}" if d.get("er_label") else "")
            n_er += 1
    print(f"[ISSUER] applied official AUM to {n_aum} ETFs, expense ratio to {n_er} ETFs")


def main() -> int:
    global CRUMB
    uni = json.load(open(UNIVERSE_PATH, encoding="utf-8"))["etfs"]
    prev: Dict[str, Any] = {}
    if os.path.exists(OUT_PATH):
        try:
            prev = json.load(open(OUT_PATH, encoding="utf-8")).get("profiles", {})
        except Exception:  # noqa: BLE001
            prev = {}
    CRUMB = init_crumb()
    print(f"[CRUMB] {'ok' if CRUMB else 'unavailable — quoteSummary fields will be kept from previous run'}")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=2) as ex:
        rows = list(ex.map(profile, uni))
    # 第二輪：對 quoteSummary 失敗者稍後重試（Yahoo 限流）
    retry_idx = [i for i, r in enumerate(rows) if "qs:" in r.get("_err", "")]
    if retry_idx and CRUMB:
        time.sleep(20)
        for i in retry_idx:
            try:
                extra = quote_summary(uni[i]["t"])
                if extra:
                    if extra.get("inception_ts"):
                        extra["inception"] = datetime.fromtimestamp(int(extra.pop("inception_ts")), HKT).strftime("%Y-%m-%d")
                    rows[i].update(extra)
                    rows[i]["_err"] = rows[i]["_err"].replace("qs:", "qs-retried-ok:")
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.0)
        print(f"[RETRY] {len(retry_idx)} quoteSummary retries")
    out: Dict[str, Any] = {}
    n_qs = n_hist = 0
    for u, r in zip(uni, rows):
        old = prev.get(u["t"], {})
        err = r.get("_err", "")
        merged = {k: v for k, v in r.items() if v is not None}
        # 只在相應來源失敗時沿用上一版欄位，避免保留過時或錯誤數值
        keep = set()
        if "hist:" in err:
            keep |= HIST_KEYS
        # 基金資料（規模、費用、持倉等）變動緩慢：本次未取得的欄位一律沿用上一版
        keep |= QS_KEYS
        for k in keep:
            if k in old and k not in merged:
                merged[k] = old[k]
        out[u["t"]] = merged
        n_qs += 1 if (merged.get("aum") or merged.get("er") or merged.get("summary")) else 0
        n_hist += 1 if r.get("calendar") else 0
    verify_fund_ccy(out, uni)
    apply_issuer_data(out, uni)
    sample_errs = [f"{u['t']}: {r['_err']}" for u, r in zip(uni, rows) if r.get("_err")][:8]
    for s in sample_errs:
        print("  [ERR]", s, file=sys.stderr)
    now = datetime.now(timezone.utc)
    payload = {
        "metadata": {
            "updated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_hkt": now.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
            "count": len(out), "with_fund_profile": n_qs, "with_history": n_hist,
            "sources": ["Yahoo Finance quoteSummary (fundProfile/topHoldings/fundPerformance)", "Yahoo Finance chart (max, monthly, adjusted)"],
        },
        "profiles": out,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[PROFILES] {n_qs}/{len(uni)} with fund profile, {n_hist}/{len(uni)} with history; "
          f"{os.path.getsize(OUT_PATH)/1024:.0f} KB in {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
