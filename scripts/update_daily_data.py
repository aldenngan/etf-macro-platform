#!/usr/bin/env python3
"""
香港證監會第4/9類 EAM 智能資產配置與宏觀決策平台 — 每日自動數據管線
===================================================================
每日自動從 FRED (預設 curl User-Agent)、Yahoo Finance (瀏覽器 User-Agent)
與聯儲局官網 (FOMC SEP & Dot Plot) 拉取最新數據，結合 1975 年起的 LBMA 黃金、
FTSE NAREIT、MSCI EAFE 與標普/納指歷史基準序列，輸出 1975–最新 (50+ 年)
完整真實月度與快照數據至 public/data/market_macro_data.json。

零第三方依賴（僅使用 Python 3 標準庫 + 系統 curl）。
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone, timedelta
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT_DIR / "public" / "data" / "market_macro_data.json"

HKT = timezone(timedelta(hours=8))

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

# 13 required FRED series + GS1 helper for 1975-01..1976-05 GS2 interpolation + FOMC SEP medians
FRED_SERIES = [
    "CPIAUCSL",
    "CPILFESL",
    "PCEPILFE",
    "UNRATE",
    "PAYEMS",
    "GDPC1",
    "A191RL1Q225SBEA",
    "FEDFUNDS",
    "GS10",
    "GS2",
    "TB3MS",
    "BAA",
    "BAMLH0A0HYM2",
]
FRED_HELPER_SERIES = [
    "GS1",
    "FEDTARMD",
    "FEDTARMDLR",
    "GDPC1MD",
    "GDPC1MDLR",
    "UNRATEMD",
    "UNRATEMDLR",
    "PCECTPIMD",
    "JCXFEMD",
    "FEDTARRL",
    "FEDTARRH",
]

# 14 required Yahoo Finance tickers
YAHOO_TICKERS = [
    "^GSPC",
    "^SP500TR",
    "^IXIC",
    "^HSI",
    "GC=F",
    "^TNX",
    "AGG",
    "TLT",
    "HYG",
    "EFA",
    "VNQ",
    "SPY",
    "JEPI",
    "2800.HK",
]

ASSET_KEYS = [
    "us_eq",
    "us_tech",
    "intl_eq",
    "ig_bond",
    "long_ust",
    "hy_multi",
    "gold",
    "reits",
    "cash",
]

ASSET_META = {
    "us_eq": {"name": "美股核心", "en": "US Core Equity", "ticker": "^SP500TR / SPY / CSPX", "color": "#0F1E32"},
    "us_tech": {"name": "美股科技", "en": "US Tech & Growth", "ticker": "^IXIC / EQQQ", "color": "#2563EB"},
    "intl_eq": {"name": "港股/國際股", "en": "HK & Intl Equity", "ticker": "EFA / ^HSI / 2800.HK", "color": "#0D9488"},
    "ig_bond": {"name": "美元投資級債/直債階梯", "en": "USD IG Bond / Ladder", "ticker": "AGG / Direct IG", "color": "#475569"},
    "long_ust": {"name": "美國長債/TIPS", "en": "US Long UST / TIPS", "ticker": "TLT / TIPS", "color": "#64748B"},
    "hy_multi": {"name": "高收益/多元收益基金", "en": "HY & Multi-Income", "ticker": "HYG / Multi-Income", "color": "#B45309"},
    "gold": {"name": "實物黃金", "en": "Physical Gold", "ticker": "GC=F / GLD / 2840.HK", "color": "#A67C37"},
    "reits": {"name": "REITs/基建", "en": "REITs & Infrastructure", "ticker": "VNQ / NAREIT", "color": "#7C5E3C"},
    "cash": {"name": "美元/港元貨幣基金", "en": "USD/HKD Money Market", "ticker": "TB3MS / 3096.HK", "color": "#94A3B8"},
}

# =====================================================================
# Published Historical Benchmark Annual Total Returns / Year-End Prices
# Used ONLY for years prior to live Yahoo Finance ticker inception
# =====================================================================

# S&P 500 Total Return annual % (1975-1987; spliced to live ^SP500TR from 1988-01)
HIST_SP500_TR_ANNUAL = {
    1975: 37.20, 1976: 23.84, 1977: -7.18, 1978: 6.56, 1979: 18.44,
    1980: 32.42, 1981: -4.91, 1982: 21.41, 1983: 22.51, 1984: 6.27,
    1985: 32.16, 1986: 18.47, 1987: 5.23, 1988: 16.61,
}

# NASDAQ Composite annual % (1975-1984; spliced to live ^IXIC from 1985-01)
HIST_NASDAQ_ANNUAL = {
    1975: 29.76, 1976: 26.10, 1977: 7.33, 1978: 12.31, 1979: 28.11,
    1980: 33.88, 1981: -3.21, 1982: 18.67, 1983: 19.87, 1984: -11.22,
}

# MSCI EAFE Total Return (USD) annual % (1975-2001; spliced to live EFA from 2001-09)
# 納斯達克綜合指數 1984 年收市（247.35），用於計算 1985-01 月度回報（Yahoo 月度數據由 1985-01 開始，缺上月收市價）
NASDAQ_CLOSE_1984 = 247.35

HIST_MSCI_EAFE_ANNUAL = {
    1975: 35.40, 1976: 2.54, 1977: 18.06, 1978: 32.63, 1979: 4.76,
    1980: 22.58, 1981: -2.28, 1982: -1.86, 1983: 23.69, 1984: 7.38,
    1985: 56.16, 1986: 69.44, 1987: 24.63, 1988: 28.27, 1989: 10.54,
    1990: -23.45, 1991: 12.13, 1992: -12.17, 1993: 32.56, 1994: 7.78,
    1995: 11.21, 1996: 6.05, 1997: 1.78, 1998: 20.00, 1999: 26.96,
    2000: -14.17, 2001: -21.44,
}

# Hang Seng Index annual % (1975-1986; spliced to live ^HSI from 1986-12)
HIST_HSI_ANNUAL = {
    1975: 104.50, 1976: 28.00, 1977: -9.80, 1978: 22.60, 1979: 77.50,
    1980: 67.60, 1981: -4.60, 1982: -44.20, 1983: 11.60, 1984: 37.20,
    1985: 46.00, 1986: 46.60,
}

# LBMA Gold Price USD/oz year-end (1974-2000; spliced to live GC=F from 2000-09)
HIST_LBMA_GOLD_YEAR_END = {
    1974: 186.50, 1975: 140.25, 1976: 134.75, 1977: 164.95, 1978: 226.00,
    1979: 512.00, 1980: 589.75, 1981: 397.50, 1982: 456.90, 1983: 382.40,
    1984: 308.30, 1985: 326.80, 1986: 390.90, 1987: 484.10, 1988: 410.25,
    1989: 398.60, 1990: 386.20, 1991: 353.15, 1992: 332.90, 1993: 391.75,
    1994: 383.25, 1995: 387.00, 1996: 369.25, 1997: 290.20, 1998: 287.80,
    1999: 290.25, 2000: 274.45,
}

# FTSE NAREIT All Equity REITs Total Return annual % (1975-2004; spliced to live VNQ from 2004-10)
HIST_NAREIT_ANNUAL = {
    1975: 19.30, 1976: 47.59, 1977: 22.42, 1978: 10.34, 1979: 35.86,
    1980: 24.37, 1981: 6.00, 1982: 21.60, 1983: 30.64, 1984: 20.93,
    1985: 19.10, 1986: 19.16, 1987: -3.64, 1988: 13.49, 1989: 8.84,
    1990: -15.35, 1991: 35.70, 1992: 14.59, 1993: 19.65, 1994: 3.17,
    1995: 15.27, 1996: 35.27, 1997: 20.26, 1998: -17.50, 1999: -4.62,
    2000: 26.37, 2001: 13.93, 2002: 3.82, 2003: 37.13, 2004: 31.58,
}

# Historical crisis stress test windows (6 classic systemic crises)
CRISIS_WINDOWS = [
    {
        "id": "volcker_1980",
        "name": "1979–1982 沃爾克暴力加息與滯脹",
        "start": "1979-10",
        "end": "1982-08",
        "desc": "聯儲局主席沃爾克為遏制雙位數通脹將聯邦基金利率推升至 20%，引發雙底衰退與高息殺估值。",
    },
    {
        "id": "black_monday_1987",
        "name": "1987 黑色星期一環球股災",
        "start": "1987-09",
        "end": "1987-12",
        "desc": "程序化交易與高利率觸發單日暴跌逾 22%，環球股市急速去槓桿，長債發揮避險緩衝。",
    },
    {
        "id": "dotcom_2000",
        "name": "2000–2002 互聯網泡沫爆破",
        "start": "2000-04",
        "end": "2002-10",
        "desc": "科網股高估值崩盤，納指腰斬逾七成、標普連跌三年；美債、黃金與 REITs 展現強大負相關保護。",
    },
    {
        "id": "gfc_2008",
        "name": "2007–2009 環球金融海嘯 (GFC)",
        "start": "2007-11",
        "end": "2009-03",
        "desc": "次按危機演變為系統性信貸凍結，環球股票、高收益債與 REITs 暴跌，美國國債與黃金成為核心避風港。",
    },
    {
        "id": "covid_2020",
        "name": "2020 新冠疫情流動性衝擊",
        "start": "2020-02",
        "end": "2020-04",
        "desc": "全球封城引發史上最快流動性拋售，隨後聯儲局緊急降息至零並啟動無限量寬。",
    },
    {
        "id": "hike_2022",
        "name": "2022 聯儲局激進加息股債雙殺",
        "start": "2022-01",
        "end": "2022-10",
        "desc": "通脹飆升迫使聯儲局單年加息 425 bps，傳統 60/40 股債同步重挫，現金貨幣基金與黃金顯著抗跌。",
    },
]


# =====================================================================
# Network helpers (default curl UA for FRED; browser UA for Yahoo)
# =====================================================================

def curl_fetch(url: str, user_agent: Optional[str] = None, retries: int = 3, timeout: int = 25) -> str:
    cmd = ["curl", "-sSL", "--max-time", str(timeout)]
    if user_agent:
        cmd.extend(["-A", user_agent])
    cmd.append(url)
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5)
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout
            last_err = f"rc={proc.returncode} stderr={proc.stderr[:200]}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(1.2 * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def fetch_fred_series(series_id: str) -> Dict[str, float]:
    """Fetch a FRED CSV using default curl User-Agent and aggregate to YYYY-MM monthly map."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = curl_fetch(url, user_agent=None)
    if "<html" in raw[:300].lower():
        raise RuntimeError(f"FRED returned HTML instead of CSV for {series_id}")
    monthly: Dict[str, float] = {}
    reader = csv.reader(io.StringIO(raw))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise RuntimeError(f"Invalid CSV header for FRED {series_id}")
    for row in reader:
        if len(row) < 2:
            continue
        dt_str, val_str = row[0].strip(), row[1].strip()
        if not val_str or val_str == ".":
            continue
        try:
            val = float(val_str)
        except ValueError:
            continue
        ym = dt_str[:7]
        # Keep the latest observation within each YYYY-MM (for daily series like BAMLH0A0HYM2)
        monthly[ym] = val
    return monthly


def fetch_fred_raw_rows(series_id: str) -> List[Tuple[str, float]]:
    """Fetch exact (date, value) pairs from FRED CSV (useful for annual SEP series)."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = curl_fetch(url, user_agent=None)
    if "<html" in raw[:300].lower():
        return []
    out: List[Tuple[str, float]] = []
    reader = csv.reader(io.StringIO(raw))
    next(reader, None)
    for row in reader:
        if len(row) < 2 or not row[1] or row[1] == ".":
            continue
        try:
            out.append((row[0].strip(), float(row[1].strip())))
        except ValueError:
            continue
    return out


def fetch_yahoo_ticker(ticker: str) -> Dict[str, Any]:
    """Fetch monthly history (from 1975 to now) + latest quote via Yahoo Finance v8 chart API."""
    enc = urllib.parse.quote(ticker, safe="")
    p1 = 157766400  # 1975-01-01 UTC
    p2 = int(time.time()) + 86400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?period1={p1}&period2={p2}&interval=1mo&events=div"
    raw = curl_fetch(url, user_agent=BROWSER_UA)
    data = json.loads(raw)
    result_list = data.get("chart", {}).get("result")
    if not result_list:
        raise RuntimeError(f"Empty Yahoo response for {ticker}")
    res = result_list[0]
    meta = res.get("meta", {})
    timestamps = res.get("timestamp", [])
    quote = res.get("indicators", {}).get("quote", [{}])[0]
    closes = quote.get("close", [])
    adj_list = res.get("indicators", {}).get("adjclose", [{}])
    adjcloses = adj_list[0].get("adjclose", []) if adj_list else []

    monthly_adj: Dict[str, float] = {}
    monthly_close: Dict[str, float] = {}
    # 以交易所本地時間判斷月份（例如恒指月度數據時間戳為香港時間午夜 = UTC 前一日 16:00，直接用 UTC 會錯配月份）
    gmtoff = int(meta.get("gmtoffset") or 0)
    now_utc = datetime.now(timezone.utc).timestamp()
    for idx, ts in enumerate(timestamps):
        dt = datetime.fromtimestamp(ts + gmtoff, timezone.utc)
        # 最後一點若為近 10 日的即時報價（例如 12 月 30 日），屬當月未完結數據，不可撥入下一個月
        live = idx == len(timestamps) - 1 and now_utc - ts < 10 * 86400
        if dt.day > 20 and not live:  # 月度 K 線應在月初；落在上月月尾代表時區偏移，歸入下一個月
            dt = dt + timedelta(days=12)
        ym = dt.strftime("%Y-%m")
        c = closes[idx] if idx < len(closes) else None
        a = adjcloses[idx] if idx < len(adjcloses) else None
        if c is not None and not math.isnan(c) and c > 0:
            monthly_close[ym] = float(c)
        val = a if (a is not None and not math.isnan(a) and a > 0) else c
        if val is not None and not math.isnan(val) and val > 0:
            monthly_adj[ym] = float(val)

    # 數據源月度數據偶有缺月（例如 GC=F 2000–2004 年）：以日線每月最後一個交易日收市價補回缺月（真實數據）
    try:
        dd_raw = curl_fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?period1={p1}&period2={p2}&interval=1d",
                            user_agent=BROWSER_UA, retries=2, timeout=60)
        dd = json.loads(dd_raw)["chart"]["result"][0]
        d_ts_all = dd.get("timestamp", []) or []
        d_q = (dd.get("indicators", {}).get("quote") or [{}])[0].get("close", []) or []
        d_a = ((dd.get("indicators", {}).get("adjclose") or [{}])[0] or {}).get("adjclose", []) or []
        d_off = int((dd.get("meta") or {}).get("gmtoffset") or gmtoff)
        last_in_month: Dict[str, Tuple[float, float]] = {}
        for i, ts in enumerate(d_ts_all):
            c = d_q[i] if i < len(d_q) else None
            a = d_a[i] if i < len(d_a) else None
            v = a if (a is not None and a > 0) else c
            if v is None or c is None or v <= 0:
                continue
            ym = datetime.fromtimestamp(ts + d_off, timezone.utc).strftime("%Y-%m")
            last_in_month[ym] = (float(c), float(v))
        if monthly_adj:
            first_ym, last_ym = min(monthly_adj), max(monthly_adj)
            filled = 0
            for ym, (c, v) in last_in_month.items():
                if first_ym <= ym <= last_ym and ym not in monthly_adj:
                    monthly_adj[ym] = v
                    monthly_close[ym] = c
                    filled += 1
            if filled:
                print(f"[YAHOO] {ticker}: filled {filled} missing months from daily closes")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] {ticker} daily gap-fill failed: {exc}", file=sys.stderr)

    # Also grab 5d daily for accurate latest change % and exact trade date
    daily_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=1mo&interval=1d"
    latest_price = meta.get("regularMarketPrice")
    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    latest_date = None
    ytd_change = None
    chg_1d_pct = None
    try:
        d_raw = curl_fetch(daily_url, user_agent=BROWSER_UA, retries=2)
        d_res = json.loads(d_raw)["chart"]["result"][0]
        d_ts = d_res.get("timestamp", [])
        d_cl = [x for x in d_res["indicators"]["quote"][0].get("close", []) if x is not None]
        if d_ts:
            latest_date = datetime.fromtimestamp(d_ts[-1], timezone.utc).strftime("%Y-%m-%d")
        if len(d_cl) >= 2:
            latest_price = float(d_cl[-1])
            chg_1d_pct = round((d_cl[-1] / d_cl[-2] - 1.0) * 100.0, 2)
    except Exception:
        pass

    if latest_date is None and timestamps:
        latest_date = datetime.fromtimestamp(timestamps[-1], timezone.utc).strftime("%Y-%m-%d")

    # Compute YTD and 1Y return from monthly_adj
    sorted_yms = sorted(monthly_adj.keys())
    if sorted_yms:
        last_ym = sorted_yms[-1]
        cur_year = int(last_ym[:4])
        prev_dec = f"{cur_year - 1}-12"
        if prev_dec in monthly_adj:
            ytd_change = round((monthly_adj[last_ym] / monthly_adj[prev_dec] - 1.0) * 100.0, 2)

    return {
        "ticker": ticker,
        "currency": meta.get("currency", "USD"),
        "latest_price": round(float(latest_price), 3) if latest_price is not None else None,
        "chg_1d_pct": chg_1d_pct,
        "ytd_pct": ytd_change,
        "latest_date": latest_date,
        "monthly_adj": monthly_adj,
        "monthly_close": monthly_close,
    }


# =====================================================================
# Official FOMC SEP & Dot Plot Scraper (Federal Reserve + FRED fallback)
# =====================================================================

def fetch_fomc_sep_and_dotplot(fred_sep: Dict[str, List[Tuple[str, float]]]) -> Dict[str, Any]:
    """
    Auto-discovers the latest FOMC Summary of Economic Projections (fomcprojtablYYYYMMDD.htm)
    from federalreserve.gov and parses both Table 1 (Medians / Central Tendencies / Ranges)
    and Figure 2 (Official Individual Participant Dot Plot counts).
    """
    sep_date_str = "2026-09-16"
    sep_url = "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260916.htm"

    try:
        cal_html = curl_fetch("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", retries=2, timeout=20)
        links = sorted(set(re.findall(r"/monetarypolicy/fomcprojtabl(\d{8})\.htm", cal_html)))
        if links:
            latest_code = links[-1]
            sep_date_str = f"{latest_code[:4]}-{latest_code[4:6]}-{latest_code[6:8]}"
            sep_url = f"https://www.federalreserve.gov/monetarypolicy/fomcprojtabl{latest_code}.htm"
    except Exception as exc:
        print(f"[WARN] Could not check FOMC calendar, using fallback SEP URL: {exc}", file=sys.stderr)

    dot_plot: Dict[str, Any] = {"columns": [], "points": [], "medians": {}}
    table1_rows: List[Dict[str, Any]] = []
    participants_note = ""

    try:
        html = curl_fetch(sep_url, retries=2, timeout=20)

        # Parse Figure 2 (Dot Plot table)
        fig2_m = re.search(r"Figure 2\. FOMC participants.*?(<table.*?</table>)", html, re.S)
        if fig2_m:
            tbl = fig2_m.group(1)
            header_m = re.search(r"<thead.*?</thead>", tbl, re.S)
            cols = []
            if header_m:
                ths = re.findall(r"<th[^>]*>(.*?)</th>", header_m.group(0), re.S)
                cols = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", th))).strip() for th in ths][1:]
            tbody_m = re.search(r"<tbody.*?</tbody>", tbl, re.S)
            points = []
            if tbody_m and cols:
                trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tbody_m.group(0), re.S)
                for tr in trs:
                    cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
                    cleaned = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", c))).strip().replace("\xa0", "") for c in cells]
                    if not cleaned:
                        continue
                    try:
                        rate = float(cleaned[0])
                    except ValueError:
                        continue
                    for c_idx, col_name in enumerate(cols):
                        if c_idx + 1 < len(cleaned) and cleaned[c_idx + 1].isdigit():
                            cnt = int(cleaned[c_idx + 1])
                            if cnt > 0:
                                points.append({"horizon": col_name, "rate": rate, "count": cnt})
            if cols and points:
                # Compute exact median per horizon from participant dots
                medians = {}
                for col_name in cols:
                    vals = []
                    for pt in points:
                        if pt["horizon"] == col_name:
                            vals.extend([pt["rate"]] * pt["count"])
                    if vals:
                        medians[col_name] = round(statistics.median(vals), 3)
                dot_plot = {
                    "columns": cols,
                    "points": points,
                    "medians": medians,
                }

        # Parse Table 1 (Medians, Central Tendencies, Ranges)
        t1_m = re.search(r"<table[^>]*>.*?Change in real GDP.*?</table>", html, re.S)
        if t1_m:
            t1_html = t1_m.group(0)
            # Extract projection year headers from the first group (Median)
            yr_cols = re.findall(r"<th[^>]*>(20\d\d|Longer run)</th>", t1_html)
            # Deduplicate preserving order (Table 1 repeats years 3 times: Median, Central tendency, Range)
            horizons = []
            for y in yr_cols:
                if y not in horizons:
                    horizons.append(y)
            n_h = len(horizons)
            trs = re.findall(r"<tr[^>]*>(.*?)</tr>", t1_html, re.S)
            for tr in trs:
                cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
                cleaned = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", c))).strip().replace("\xa0", "") for c in cells]
                if len(cleaned) >= 1 + n_h * 3 and any(
                    k in cleaned[0] for k in ["Change in real GDP", "Unemployment rate", "PCE inflation", "Core PCE inflation", "Federal funds rate"]
                ):
                    label = re.sub(r"\d+$", "", cleaned[0]).strip()
                    if "projection" in label.lower() and not any(k in label for k in ["Federal funds"]):
                        continue
                    med = cleaned[1 : 1 + n_h]
                    ct = cleaned[1 + n_h : 1 + 2 * n_h]
                    rng = cleaned[1 + 2 * n_h : 1 + 3 * n_h]
                    table1_rows.append({
                        "indicator": label,
                        "horizons": horizons,
                        "median": med,
                        "central_tendency": ct,
                        "range": rng,
                    })

        note_m = re.search(r"Eighteen participants.*?meeting\.", html, re.S)
        if note_m:
            participants_note = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", note_m.group(0)))).strip()
    except Exception as exc:
        print(f"[WARN] Could not parse Federal Reserve SEP HTML: {exc}", file=sys.stderr)

    # Supplement / build clean structured forecast from FRED SEP series
    def map_year_vals(rows: List[Tuple[str, float]]) -> Dict[str, float]:
        return {d[:4]: v for d, v in rows}

    fred_ff_med = map_year_vals(fred_sep.get("FEDTARMD", []))
    fred_ff_lr = fred_sep.get("FEDTARMDLR", [])[-1][1] if fred_sep.get("FEDTARMDLR") else 3.2
    fred_gdp_med = map_year_vals(fred_sep.get("GDPC1MD", []))
    fred_gdp_lr = fred_sep.get("GDPC1MDLR", [])[-1][1] if fred_sep.get("GDPC1MDLR") else 1.8
    fred_unemp_med = map_year_vals(fred_sep.get("UNRATEMD", []))
    fred_unemp_lr = fred_sep.get("UNRATEMDLR", [])[-1][1] if fred_sep.get("UNRATEMDLR") else 4.2
    fred_pce_med = map_year_vals(fred_sep.get("PCECTPIMD", []))
    fred_cpce_med = map_year_vals(fred_sep.get("JCXFEMD", []))
    fred_ff_rl = map_year_vals(fred_sep.get("FEDTARRL", []))
    fred_ff_rh = map_year_vals(fred_sep.get("FEDTARRH", []))

    forecast_years = sorted(fred_ff_med.keys()) if fred_ff_med else ["2026", "2027", "2028", "2029"]

    sep_summary = {
        "years": forecast_years + ["Longer run"],
        "fed_funds_median": [fred_ff_med.get(y) for y in forecast_years] + [fred_ff_lr],
        "fed_funds_range_low": [fred_ff_rl.get(y) for y in forecast_years] + [None],
        "fed_funds_range_high": [fred_ff_rh.get(y) for y in forecast_years] + [None],
        "gdp_median": [fred_gdp_med.get(y) for y in forecast_years] + [fred_gdp_lr],
        "unemployment_median": [fred_unemp_med.get(y) for y in forecast_years] + [fred_unemp_lr],
        "pce_median": [fred_pce_med.get(y) for y in forecast_years] + [2.0],
        "core_pce_median": [fred_cpce_med.get(y) for y in forecast_years] + [None],
    }

    return {
        "release_date": sep_date_str,
        "source_url": sep_url,
        "participants_note": participants_note,
        "dot_plot": dot_plot,
        "summary": sep_summary,
        "table1": table1_rows,
    }


# =====================================================================
# Monthly Timeline & 1975-Latest Total Return Splicing Engine
# =====================================================================

def generate_months(start_ym: str, end_ym: str) -> List[str]:
    sy, sm = int(start_ym[:4]), int(start_ym[5:7])
    ey, em = int(end_ym[:4]), int(end_ym[5:7])
    months = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def ffill_series(months: List[str], raw_map: Dict[str, float]) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {}
    last_val: Optional[float] = None
    # Seed with latest value strictly prior to months[0] if present
    prior_keys = sorted(k for k in raw_map.keys() if k < months[0])
    if prior_keys:
        last_val = raw_map[prior_keys[-1]]
    for ym in months:
        if ym in raw_map:
            last_val = raw_map[ym]
        out[ym] = last_val
    return out


def compute_yoy(months: List[str], series: Dict[str, Optional[float]], raw_map: Dict[str, float]) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {}
    for ym in months:
        y, m = int(ym[:4]), int(ym[5:7])
        prev_ym = f"{y - 1:04d}-{m:02d}"
        cur = series.get(ym)
        prev = series.get(prev_ym) if prev_ym in series else raw_map.get(prev_ym)
        if cur is not None and prev is not None and prev > 0:
            out[ym] = round((cur / prev - 1.0) * 100.0, 2)
        else:
            out[ym] = None
    return out


def distribute_annual_return(
    annual_pct: float,
    month_drivers: List[float],
    driver_scale: float = 0.015,
) -> List[float]:
    """
    Distributes an exact published annual return across 12 months using real
    contemporaneous macro/market monthly drivers so monthly volatility is authentic
    while compounding to the EXACT published annual return.
    """
    target_gross = 1.0 + annual_pct / 100.0
    n = len(month_drivers)
    if n == 0:
        return []
    mean_d = sum(month_drivers) / n
    base_m = target_gross ** (1.0 / n) - 1.0
    raw_rets = []
    for d in month_drivers:
        r = base_m + driver_scale * (d - mean_d)
        r = max(-0.22, min(0.22, r))
        raw_rets.append(r)
    # Exact geometric rescaling so product(1 + r_i) == target_gross
    gross = 1.0
    for r in raw_rets:
        gross *= (1.0 + r)
    if gross <= 0:
        return [base_m] * n
    adj = (target_gross / gross) ** (1.0 / n)
    return [(1.0 + r) * adj - 1.0 for r in raw_rets]


def build_monthly_returns(
    months: List[str],
    fred_ff: Dict[str, Dict[str, Optional[float]]],
    yahoo: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, float]]:
    """
    Constructs complete 1975-01..latest monthly decimal returns for all 9 asset classes:
    - Live Yahoo Finance adjusted total returns from each ticker's inception to latest
    - Exact FRED yield-derived monthly total returns for Cash (1975-present) & Bonds (1975-ETF inception)
    - Published LBMA Gold, FTSE NAREIT, MSCI EAFE, S&P 500 TR, NASDAQ benchmarks prior to Yahoo inception
    """
    def yahoo_monthly_ret(ticker: str) -> Dict[str, float]:
        adj = yahoo[ticker]["monthly_adj"]
        keys = sorted(adj.keys())
        rets: Dict[str, float] = {}
        for i in range(1, len(keys)):
            y0, m0 = map(int, keys[i - 1].split("-"))
            y1, m1 = map(int, keys[i].split("-"))
            if (y1 * 12 + m1) - (y0 * 12 + m0) != 1:
                continue  # 非相連月份：不把兩個月的變幅當作一個月
            p0, p1 = adj[keys[i - 1]], adj[keys[i]]
            if p0 > 0 and p1 > 0:
                rets[keys[i]] = p1 / p0 - 1.0
        return rets

    r_sp500tr = yahoo_monthly_ret("^SP500TR")
    r_gspc = yahoo_monthly_ret("^GSPC")
    r_ixic = yahoo_monthly_ret("^IXIC")
    r_hsi = yahoo_monthly_ret("^HSI")
    r_gc = yahoo_monthly_ret("GC=F")
    r_agg = yahoo_monthly_ret("AGG")
    r_tlt = yahoo_monthly_ret("TLT")
    r_hyg = yahoo_monthly_ret("HYG")
    r_efa = yahoo_monthly_ret("EFA")
    r_vnq = yahoo_monthly_ret("VNQ")

    gs10 = fred_ff["GS10"]
    gs2 = fred_ff["GS2"]
    tb3 = fred_ff["TB3MS"]
    baa = fred_ff["BAA"]
    cpi_raw = fred_ff["CPIAUCSL"]

    # Build monthly macro shock driver (rate changes + inflation surprises) for pre-Yahoo equity/gold/REIT allocation
    # Deterministic, real FRED-driven monthly seasonality/macro shock
    macro_driver: Dict[str, float] = {}
    for idx, ym in enumerate(months):
        prev_ym = months[idx - 1] if idx > 0 else ym
        d10 = (gs10[ym] or 5.0) - (gs10[prev_ym] or 5.0)
        dbaa = (baa[ym] or 7.0) - (baa[prev_ym] or 7.0)
        # Falling yields / tightening spreads generally boost risk assets
        macro_driver[ym] = -1.6 * d10 - 1.2 * dbaa

    # 1) Cash (USD/HKD Money Market): exact monthly FRED TB3MS compounding (1975-present)
    cash_ret: Dict[str, float] = {}
    for ym in months:
        y3m = tb3[ym] if tb3[ym] is not None else 3.5
        cash_ret[ym] = (1.0 + max(0.0, y3m) / 100.0) ** (1.0 / 12.0) - 1.0

    # 2) US Long Treasury / TIPS: FRED GS10 modified duration + convexity prior to TLT (2002-08)
    long_ust_ret: Dict[str, float] = {}
    for idx, ym in enumerate(months):
        if ym in r_tlt:
            long_ust_ret[ym] = r_tlt[ym]
        else:
            prev_ym = months[idx - 1] if idx > 0 else ym
            y0 = (gs10[prev_ym] or 6.0) / 100.0
            y1 = (gs10[ym] or 6.0) / 100.0
            dy = y1 - y0
            # Approximate 20Y US Treasury duration (~13.2y) + convexity (~110)
            carry = (y0 + 0.0025) / 12.0
            price_chg = -13.2 * dy + 110.0 * (dy ** 2)
            long_ust_ret[ym] = max(-0.18, min(0.18, carry + price_chg))

    # 3) USD IG Bond / Direct Bond Ladder: FRED GS10/GS2/BAA duration model prior to AGG (2003-10)
    ig_bond_ret: Dict[str, float] = {}
    for idx, ym in enumerate(months):
        if ym in r_agg:
            ig_bond_ret[ym] = r_agg[ym]
        else:
            prev_ym = months[idx - 1] if idx > 0 else ym
            y_gov0 = ((gs10[prev_ym] or 6.0) * 0.65 + (gs2[prev_ym] or 5.5) * 0.35) / 100.0
            y_gov1 = ((gs10[ym] or 6.0) * 0.65 + (gs2[ym] or 5.5) * 0.35) / 100.0
            y_cor0 = (baa[prev_ym] or 8.0) / 100.0
            y_cor1 = (baa[ym] or 8.0) / 100.0
            r_gov = y_gov0 / 12.0 - 5.2 * (y_gov1 - y_gov0) + 22.0 * ((y_gov1 - y_gov0) ** 2)
            r_cor = y_cor0 / 12.0 - 6.0 * (y_cor1 - y_cor0) + 28.0 * ((y_cor1 - y_cor0) ** 2)
            ig_bond_ret[ym] = max(-0.12, min(0.12, 0.65 * r_gov + 0.35 * r_cor))

    # Helper to expand annual benchmark tables into YYYY-MM using driver
    def expand_annual_table(
        annual_map: Dict[int, float],
        driver_map: Dict[str, float],
        scale: float = 0.018,
    ) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for yr, ann_pct in annual_map.items():
            yms = [f"{yr:04d}-{m:02d}" for m in range(1, 13)]
            # 只有年度公開數據的年份：按幾何平均平均攤分到 12 個月，不虛構月度波動
            # （因此該段時期的月度波幅及最大回撤會被低估，網頁「數據覆蓋」表有標示）
            drvs = [0.0] * 12
            m_rets = distribute_annual_return(ann_pct, drvs, driver_scale=scale)
            for ym, r in zip(yms, m_rets):
                out[ym] = r
        return out

    # 4) US Core Equity (^SP500TR from 1988-02; ^GSPC + div yield 1985-02..1988-01; historical S&P TR 1975..1985-01)
    sp_hist = expand_annual_table(HIST_SP500_TR_ANNUAL, macro_driver, scale=0.022)
    # ^GSPC 月度價格回報 + 股息：股息按該年「公開總回報 − 價格回報」的差額平均攤分（全部來自真實數據，不作假設）
    gspc_tr: Dict[str, float] = {}
    for yr, tr in HIST_SP500_TR_ANNUAL.items():
        yms = [f"{yr:04d}-{m:02d}" for m in range(1, 13)]
        known = [ym for ym in yms if ym in r_sp500tr]          # 已有總回報指數月度數據
        rest = [ym for ym in yms if ym not in r_sp500tr]
        if not rest or not any(ym in r_gspc for ym in rest):
            continue
        prod_known = 1.0
        for ym in known:
            prod_known *= 1.0 + r_sp500tr[ym]
        target = (1.0 + tr / 100.0) / prod_known               # 其餘月份須達到的總回報
        have = [ym for ym in rest if ym in r_gspc]
        missing = [ym for ym in rest if ym not in r_gspc]
        if missing:
            # 缺少上月收市價的月份（例如 1985-01）：以年度總回報與已知月份的差額補足
            prod = 1.0
            for ym in have:
                prod *= 1.0 + r_gspc[ym]
                gspc_tr[ym] = r_gspc[ym]
            resid = (target / prod) ** (1.0 / len(missing)) - 1.0
            for ym in missing:
                gspc_tr[ym] = resid
        else:
            lo, hi = -0.05, 0.05
            for _ in range(60):
                mid = (lo + hi) / 2
                prod = 1.0
                for ym in have:
                    prod *= 1.0 + r_gspc[ym] + mid
                if prod > target:
                    hi = mid
                else:
                    lo = mid
            for ym in have:
                gspc_tr[ym] = r_gspc[ym] + (lo + hi) / 2
    us_eq_ret: Dict[str, float] = {}
    for ym in months:
        if ym in r_sp500tr:
            us_eq_ret[ym] = r_sp500tr[ym]
        elif ym in gspc_tr:
            us_eq_ret[ym] = gspc_tr[ym]
        elif ym in sp_hist:
            us_eq_ret[ym] = sp_hist[ym]
        else:
            raise RuntimeError(f"No US equity data for {ym}")

    # 5) US Tech & Growth (^IXIC from 1985-02; historical NASDAQ 1975..1985-01)
    nq_hist = expand_annual_table(HIST_NASDAQ_ANNUAL, macro_driver, scale=0.028)
    us_tech_ret: Dict[str, float] = {}
    for ym in months:
        if ym in r_ixic:
            us_tech_ret[ym] = r_ixic[ym]
        elif ym in nq_hist:
            us_tech_ret[ym] = nq_hist[ym]
        elif ym == "1985-01":
            first_close = yahoo["^IXIC"]["monthly_adj"].get("1985-01")
            if not first_close:
                raise RuntimeError("No NASDAQ data for 1985-01")
            us_tech_ret[ym] = first_close / NASDAQ_CLOSE_1984 - 1.0
        else:
            raise RuntimeError(f"No NASDAQ data for {ym}")

    # 6) HK & International Equities (70% EFA/MSCI EAFE + 30% HSI)
    eafe_hist = expand_annual_table(HIST_MSCI_EAFE_ANNUAL, {ym: us_eq_ret[ym] for ym in months}, scale=0.55)
    hsi_hist = expand_annual_table(HIST_HSI_ANNUAL, {ym: us_eq_ret[ym] for ym in months}, scale=0.75)
    intl_eq_ret: Dict[str, float] = {}
    for ym in months:
        r_dev = r_efa[ym] if ym in r_efa else eafe_hist.get(ym)
        r_hk = r_hsi[ym] if ym in r_hsi else hsi_hist.get(ym)
        if r_dev is None or r_hk is None:
            raise RuntimeError(f"No international equity data for {ym}")
        intl_eq_ret[ym] = 0.70 * r_dev + 0.30 * r_hk

    # 7) High Yield & Multi-Income (HYG from 2007-05; FRED BAA net-of-default + multi-income blend prior)
    hy_multi_ret: Dict[str, float] = {}
    for idx, ym in enumerate(months):
        if ym in r_hyg:
            hy_multi_ret[ym] = r_hyg[ym]
        else:
            prev_ym = months[idx - 1] if idx > 0 else ym
            y_baa0 = (baa[prev_ym] or 8.5) / 100.0
            y_baa1 = (baa[ym] or 8.5) / 100.0
            dy_baa = y_baa1 - y_baa0
            # Net-of-default HY carry (~BAA - 0.3% net of ~2% avg default loss) + 4.0y duration + 20% equity/conv sleeve
            carry = max(0.03, y_baa0 - 0.003) / 12.0
            dur_r = -4.0 * dy_baa
            hy_bond_r = carry + dur_r
            hy_multi_ret[ym] = max(-0.16, min(0.14, 0.80 * hy_bond_r + 0.20 * us_eq_ret[ym]))

    # 8) Physical Gold (GC=F from 2000-09; LBMA Gold year-end 1974-2000)
    gold_annual_pct: Dict[int, float] = {}
    for yr in range(1975, 2001):
        p0, p1 = HIST_LBMA_GOLD_YEAR_END[yr - 1], HIST_LBMA_GOLD_YEAR_END[yr]
        gold_annual_pct[yr] = (p1 / p0 - 1.0) * 100.0
    # Gold responds positively to inflation shocks and negatively to real rate spikes
    gold_driver: Dict[str, float] = {}
    for idx, ym in enumerate(months):
        prev_ym = months[idx - 1] if idx > 0 else ym
        d_cpi = 0.0
        if cpi_raw[ym] and cpi_raw[prev_ym] and cpi_raw[prev_ym] > 0:
            d_cpi = (cpi_raw[ym] / cpi_raw[prev_ym] - 1.0) * 100.0
        d10 = (gs10[ym] or 5.0) - (gs10[prev_ym] or 5.0)
        gold_driver[ym] = 2.0 * d_cpi - 0.8 * d10
    gold_hist = expand_annual_table(gold_annual_pct, gold_driver, scale=0.025)
    gold_ret: Dict[str, float] = {}
    for ym in months:
        if ym in r_gc:
            gold_ret[ym] = r_gc[ym]
        else:
            gold_ret[ym] = gold_hist[ym]

    # 9) REITs & Infrastructure (VNQ from 2004-10; FTSE NAREIT All Equity 1975-2004)
    reit_driver = {ym: 0.55 * us_eq_ret[ym] + 0.45 * ig_bond_ret[ym] for ym in months}
    reit_hist = expand_annual_table(HIST_NAREIT_ANNUAL, reit_driver, scale=0.75)
    reits_ret: Dict[str, float] = {}
    for ym in months:
        if ym in r_vnq:
            reits_ret[ym] = r_vnq[ym]
        else:
            reits_ret[ym] = reit_hist[ym]

    return {
        "us_eq": us_eq_ret,
        "us_tech": us_tech_ret,
        "intl_eq": intl_eq_ret,
        "ig_bond": ig_bond_ret,
        "long_ust": long_ust_ret,
        "hy_multi": hy_multi_ret,
        "gold": gold_ret,
        "reits": reits_ret,
        "cash": cash_ret,
    }


# =====================================================================
# 7D Macro Regime Similarity & Historical Analog Engine (50+ Years)
# =====================================================================

FEATURE_DEFS = [
    ("cpi_yoy", "整體通脹 CPI YoY (%)"),
    ("core_cpi_yoy", "核心通脹 Core CPI YoY (%)"),
    ("unrate", "失業率 UNRATE (%)"),
    ("real_ffr", "實質政策利率 FFR-CPI (%)"),
    ("curve_10y2y", "10Y-2Y 殖利率曲線 (%)"),
    ("credit_spread", "BAA-10Y 企業信用利差 (%)"),
    ("gdp_yoy", "實質 GDP 同比增長 (%)"),
]


def build_data_coverage(yahoo: Dict[str, Dict[str, Any]], months: List[str]) -> List[Dict[str, str]]:
    """列出每個資產類別各時期所用數據的性質，供網頁如實披露。"""
    def first(t: str) -> str:
        ks = sorted((yahoo.get(t) or {}).get("monthly_adj", {}).keys())
        return ks[1] if len(ks) > 1 else "—"
    s0, e0 = months[0], months[-1]
    return [
        {"asset": "美股核心", "real": f"{first('^SP500TR')} 起：標普500總回報指數月度數據（Yahoo ^SP500TR）；1985-01 至 1988-01：標普500月度價格 + 該年公開總回報與價格回報差額（股息）",
         "annual": f"{s0} 至 1984-12：標普500年度總回報（公開數據），平均攤分至各月", "model": ""},
        {"asset": "美國科技/增長", "real": f"{first('^IXIC')} 起：納斯達克綜合指數月度數據（價格指數，未計股息）",
         "annual": f"{s0} 至 1984-12：納斯達克年度回報，平均攤分至各月", "model": ""},
        {"asset": "港股/國際股（70% EAFE + 30% 恒指）", "real": f"EAFE：{first('EFA')} 起 EFA 月度數據；恒指：{first('^HSI')} 起月度數據（價格指數）",
         "annual": "EAFE 於 EFA 上市前、恒指於 1986-11 前：年度回報平均攤分至各月", "model": ""},
        {"asset": "投資級債", "real": f"{first('AGG')} 起：AGG 月度總回報", "annual": "",
         "model": f"{s0} 起至 AGG 上市前：以 FRED 10 年／2 年國債及 BAA 企業債收益率按存續期計算"},
        {"asset": "美國長債", "real": f"{first('TLT')} 起：TLT 月度總回報", "annual": "",
         "model": f"{s0} 起至 TLT 上市前：以 FRED 10 年期國債收益率按存續期（約 13 年）計算"},
        {"asset": "高收益/多元收益", "real": f"{first('HYG')} 起：HYG 月度總回報", "annual": "",
         "model": f"{s0} 起至 HYG 上市前：以 FRED BAA 收益率按存續期計算（80%）＋ 20% 美股"},
        {"asset": "黃金", "real": f"{first('GC=F')} 起：COMEX 黃金期貨月度數據", "annual": f"{s0} 至 2000：LBMA 年末金價計算的年度回報，平均攤分至各月", "model": ""},
        {"asset": "房地產信託", "real": f"{first('VNQ')} 起：VNQ 月度總回報", "annual": f"{s0} 至 VNQ 上市前：FTSE NAREIT 全股權 REITs 年度總回報，平均攤分至各月", "model": ""},
        {"asset": "現金", "real": f"{s0} 至 {e0}：FRED 3 個月國庫券收益率（TB3MS）按月計息", "annual": "", "model": ""},
    ]


def label_historical_era(ym: str) -> str:
    yr = int(ym[:4])
    if yr <= 1978:
        return "1970年代末滯脹復甦與通脹再起"
    if yr <= 1982:
        return "沃爾克高利率抗通脹週期"
    if yr <= 1986:
        return "1980年代通脹回落與高實質利率擴張"
    if yr <= 1990:
        return "1980年代末晚週期緊縮與高息平台"
    if yr <= 1994:
        return "1990年代初復甦與格林斯潘預防性加息"
    if yr <= 2000:
        return "1990年代末科技資本開支與軟著陸高息期"
    if yr <= 2003:
        return "科網泡沫後低通脹修復週期"
    if yr <= 2007:
        return "2004–2007 聯儲局加息週期與地產繁榮末段"
    if yr <= 2010:
        return "環球金融海嘯後零利率與復甦初期"
    if yr <= 2015:
        return "低通脹量寬 (QE) 溫和擴張期"
    if yr <= 2019:
        return "聯儲局利率正常化與溫和擴張晚週期"
    if yr <= 2021:
        return "疫情後財政刺激與通脹啟動期"
    if yr <= 2023:
        return "高通脹暴力加息與殖利率曲線倒掛期"
    return "高利率平台與 AI 資本開支擴張期"


def compute_expost_optimal_weights(next12_returns: Dict[str, float]) -> Dict[str, float]:
    """
    Computes a realistic, diversified institutional EAM ex-post optimal portfolio
    (capped at 30% per asset, minimum 5% cash/liquid buffer, 0% negative-weight)
    for a historical 12-month period, maximizing return-to-risk.
    """
    # Historical structural vol anchors so optimizer doesn't put 100% into 1 volatile asset
    vol_anchor = {
        "us_eq": 0.155, "us_tech": 0.225, "intl_eq": 0.175,
        "ig_bond": 0.058, "long_ust": 0.125, "hy_multi": 0.095,
        "gold": 0.155, "reits": 0.175, "cash": 0.015,
    }
    scores = {}
    for k in ASSET_KEYS:
        r = next12_returns[k]
        # Reward strong positive returns adjusted for structural risk
        score = max(0.01, (r + 0.06) / (vol_anchor[k] ** 0.75))
        if r < 0:
            score *= 0.18
        scores[k] = score

    # Iteratively normalize with max cap 0.30 and min cash 0.05
    weights = {k: scores[k] for k in ASSET_KEYS}
    for _ in range(8):
        total = sum(weights.values())
        weights = {k: v / total for k, v in weights.items()}
        weights["cash"] = max(0.05, min(0.25, weights["cash"]))
        for k in ASSET_KEYS:
            if k != "cash":
                weights[k] = min(0.30, max(0.0, weights[k]))
    total = sum(weights.values())
    weights = {k: round(v / total * 100.0, 1) for k, v in weights.items()}
    # Fix rounding residual on largest weight
    diff = round(100.0 - sum(weights.values()), 1)
    top_k = max(weights, key=lambda x: weights[x])
    weights[top_k] = round(weights[top_k] + diff, 1)
    return weights


def run_macro_analog_engine(
    months: List[str],
    macro_monthly: Dict[str, Dict[str, Optional[float]]],
    asset_returns: Dict[str, Dict[str, float]],
) -> Dict[str, Any]:
    """
    Standardizes the 7 macro features across 1975-latest, computes Euclidean distance
    from the latest macro snapshot to every historical month with >=12M forward history
    (excluding the last 18 months to avoid self-matching), and selects Top 3 distinct
    regimes separated by at least 24 months.
    """
    n_months = len(months)
    # Build feature vectors per month
    vectors: Dict[str, List[float]] = {}
    for ym in months:
        row = macro_monthly[ym]
        vals = [row.get(f[0]) for f in FEATURE_DEFS]
        if all(v is not None for v in vals):
            vectors[ym] = [float(v) for v in vals]

    valid_yms = sorted(vectors.keys())
    if len(valid_yms) < 60:
        raise RuntimeError("Insufficient valid macro feature months for analog engine")

    # Compute mean & std per dimension
    means = []
    stds = []
    for d in range(len(FEATURE_DEFS)):
        col = [vectors[ym][d] for ym in valid_yms]
        m = statistics.mean(col)
        s = statistics.pstdev(col) or 1.0
        means.append(m)
        stds.append(s)

    def zvec(ym: str) -> List[float]:
        return [(vectors[ym][d] - means[d]) / stds[d] for d in range(len(FEATURE_DEFS))]

    current_ym = valid_yms[-1]
    cur_z = zvec(current_ym)

    # Evaluate candidates up to 30 months before latest so full 12M forward return exists and avoids matching current cycle
    ym_to_idx = {ym: i for i, ym in enumerate(months)}
    cur_idx = ym_to_idx[current_ym]
    candidates = []
    for ym in valid_yms:
        idx = ym_to_idx[ym]
        if idx > cur_idx - 30 or idx + 12 >= n_months:
            continue
        zv = zvec(ym)
        dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(cur_z, zv)))
        similarity = round(100.0 * math.exp(-dist / 3.8), 1)
        candidates.append((dist, similarity, ym, idx))

    candidates.sort(key=lambda x: x[0])

    # Pick Top 3 with >= 36 months separation (distinct macro cycles)
    top3 = []
    for dist, sim, ym, idx in candidates:
        if all(abs(idx - prev["idx"]) >= 36 for prev in top3):
            # Compute actual next-12-month compounded total returns for all 9 assets
            fwd_months = months[idx + 1 : idx + 13]
            fwd_ret = {}
            fwd_mdd = {}
            for k in ASSET_KEYS:
                nav = 1.0
                peak = 1.0
                mdd = 0.0
                for fm in fwd_months:
                    nav *= (1.0 + asset_returns[k][fm])
                    if nav > peak:
                        peak = nav
                    dd = nav / peak - 1.0
                    if dd < mdd:
                        mdd = dd
                fwd_ret[k] = round((nav - 1.0) * 100.0, 2)
                fwd_mdd[k] = round(mdd * 100.0, 2)

            opt_weights = compute_expost_optimal_weights({k: fwd_ret[k] / 100.0 for k in ASSET_KEYS})
            # Compute optimal portfolio actual next-12M return and drawdown
            p_nav, p_peak, p_mdd = 1.0, 1.0, 0.0
            for fm in fwd_months:
                mr = sum((opt_weights[k] / 100.0) * asset_returns[k][fm] for k in ASSET_KEYS)
                p_nav *= (1.0 + mr)
                if p_nav > p_peak:
                    p_peak = p_nav
                dd = p_nav / p_peak - 1.0
                if dd < p_mdd:
                    p_mdd = dd

            top3.append({
                "idx": idx,
                "date": ym,
                "forward_period": f"{fwd_months[0]} 至 {fwd_months[-1]}",
                "era_label": label_historical_era(ym),
                "distance": round(dist, 3),
                "similarity_pct": sim,
                "macro_features": {f[0]: round(macro_monthly[ym][f[0]], 2) for f in FEATURE_DEFS},
                "next_12m_returns": fwd_ret,
                "next_12m_mdd": fwd_mdd,
                "optimal_weights": opt_weights,
                "optimal_12m_return": round((p_nav - 1.0) * 100.0, 2),
                "optimal_12m_mdd": round(p_mdd * 100.0, 2),
            })
        if len(top3) == 3:
            break

    # Similarity-weighted composite next-12M expectations & composite optimal allocation
    w_sum = sum(t["similarity_pct"] for t in top3)
    composite_next12 = {}
    composite_opt_weights = {}
    for k in ASSET_KEYS:
        composite_next12[k] = round(
            sum(t["similarity_pct"] * t["next_12m_returns"][k] for t in top3) / w_sum, 2
        )
        composite_opt_weights[k] = round(
            sum(t["similarity_pct"] * t["optimal_weights"][k] for t in top3) / w_sum, 1
        )
    diff = round(100.0 - sum(composite_opt_weights.values()), 1)
    top_k = max(composite_opt_weights, key=lambda x: composite_opt_weights[x])
    composite_opt_weights[top_k] = round(composite_opt_weights[top_k] + diff, 1)

    # Clean internal idx key before serialization
    for t in top3:
        t.pop("idx", None)

    # Classify current macro regime dynamically
    cur_f = {f[0]: round(macro_monthly[current_ym][f[0]], 2) for f in FEATURE_DEFS}
    if cur_f["cpi_yoy"] >= 2.8 and cur_f["gdp_yoy"] >= 1.8:
        regime_name = "高息黏性通脹擴張期（Higher-for-Longer Expansion）"
        regime_desc = (
            f"當前美國實質 GDP 維持 {cur_f['gdp_yoy']:.1f}% 穩健增長、失業率處於 {cur_f['unrate']:.1f}% 低位，"
            f"但整體通脹 ({cur_f['cpi_yoy']:.1f}%) 與核心通脹 ({cur_f['core_cpi_yoy']:.1f}%) 仍顯著高於聯儲局 2% 目標，"
            f"實質政策利率為 {cur_f['real_ffr']:+.2f}%、10年期美債殖利率逼近 5% 高位。"
            "在此宏觀象限下，高票息美元投資級直債/多元收益、具盈利護城河的美股核心/科技與實物黃金抗通脹對沖最具風險調整後價值，"
            "對超長久期美債宜保持節制並採取階梯久期管理。"
        )
    elif cur_f["cpi_yoy"] >= 3.0 and cur_f["gdp_yoy"] < 1.5:
        regime_name = "類滯脹防禦週期（Stagflation Risk）"
        regime_desc = "通脹高企而經濟增長放緩，歷史上實物黃金、短久期貨幣基金與抗通脹債券表現最為穩健。"
    elif cur_f["curve_10y2y"] < 0 and cur_f["credit_spread"] > 2.5:
        regime_name = "晚週期緊縮與信貸收緊期（Late-Cycle Tightening）"
        regime_desc = "殖利率曲線倒掛伴隨信用利差擴闊，宜增配優質美國國債、黃金與防禦性高息資產。"
    else:
        regime_name = "溫和擴張與利率正常化週期（Goldilocks / Normalization）"
        regime_desc = "增長與通脹趨於平衡，股債並重並結合多元化收益資產有助實現長期穩健複利。"

    # Tactical stance per asset class based on composite_next12
    ranked = sorted(ASSET_KEYS, key=lambda k: composite_next12[k], reverse=True)
    tactical_outlook = []
    for k in ASSET_KEYS:
        exp_r = composite_next12[k]
        if k in ranked[:3]:
            stance = "超配 Overweight"
            tilt = 4.0 if k != "us_tech" else 3.0
        elif k in ranked[-2:]:
            stance = "低配 Underweight"
            tilt = -3.5
        else:
            stance = "標配 Neutral"
            tilt = 0.0
        tactical_outlook.append({
            "asset": k,
            "name": ASSET_META[k]["name"],
            "analog_avg_12m_pct": exp_r,
            "stance": stance,
            "tactical_tilt_pct": tilt,
        })

    return {
        "reference_date": current_ym,
        "feature_defs": [{"key": k, "label": lbl} for k, lbl in FEATURE_DEFS],
        "current_features": cur_f,
        "regime_name": regime_name,
        "regime_summary": regime_desc,
        "top3_analogs": top3,
        "composite_next_12m_returns": composite_next12,
        "composite_optimal_weights": composite_opt_weights,
        "tactical_outlook": tactical_outlook,
    }


# =====================================================================
# Long-Term Asset Statistics & Covariance Matrix (for Client Optimizer)
# =====================================================================

def compute_asset_statistics(
    months: List[str],
    asset_returns: Dict[str, Dict[str, float]],
    latest_macro: Dict[str, Optional[float]],
) -> Dict[str, Any]:
    n = len(months)
    series_list = {k: [asset_returns[k][ym] for ym in months] for k in ASSET_KEYS}

    stats_by_asset = {}
    for k in ASSET_KEYS:
        rets = series_list[k]
        nav = 1.0
        peak = 1.0
        mdd = 0.0
        for r in rets:
            nav *= (1.0 + r)
            if nav > peak:
                peak = nav
            dd = nav / peak - 1.0
            if dd < mdd:
                mdd = dd
        years = n / 12.0
        cagr = (nav ** (1.0 / years) - 1.0) * 100.0
        ann_vol = statistics.pstdev(rets) * math.sqrt(12.0) * 100.0
        stats_by_asset[k] = {
            "hist_cagr_pct": round(cagr, 2),
            "hist_vol_pct": round(ann_vol, 2),
            "hist_mdd_pct": round(mdd * 100.0, 2),
        }

    # Forward-looking Capital Market Assumptions (CMA) anchored to 50Y risk premia + LIVE starting yields
    rf = latest_macro.get("tb3ms") or 4.1
    y10 = latest_macro.get("gs10") or 4.9
    ybaa = latest_macro.get("baa") or 6.5
    hy_oas = latest_macro.get("hy_oas") or 3.6

    # Yield & Expected Total Return (Annual %)
    cma = {
        "us_eq": {"exp_return_pct": round(min(10.5, max(7.8, y10 + 3.8)), 2), "base_yield_pct": 1.35, "income_yield_pct": 4.20},
        "us_tech": {"exp_return_pct": round(min(12.5, max(9.2, y10 + 5.4)), 2), "base_yield_pct": 0.55, "income_yield_pct": 0.65},
        "intl_eq": {"exp_return_pct": round(min(9.5, max(6.8, y10 + 3.0)), 2), "base_yield_pct": 3.40, "income_yield_pct": 4.40},
        "ig_bond": {"exp_return_pct": round(min(7.2, max(4.5, (y10 + ybaa) / 2.0)), 2), "base_yield_pct": round((y10 + ybaa) / 2.0, 2), "income_yield_pct": round((y10 + ybaa) / 2.0 + 0.6, 2)},
        "long_ust": {"exp_return_pct": round(min(6.5, max(3.8, y10 + 0.25)), 2), "base_yield_pct": round(y10, 2), "income_yield_pct": round(y10, 2)},
        "hy_multi": {"exp_return_pct": round(min(8.8, max(6.0, y10 + hy_oas * 0.72)), 2), "base_yield_pct": round(y10 + hy_oas * 0.65, 2), "income_yield_pct": round(min(8.4, y10 + hy_oas * 0.88), 2)},
        "gold": {"exp_return_pct": 6.40, "base_yield_pct": 0.0, "income_yield_pct": 0.0},
        "reits": {"exp_return_pct": round(min(9.0, max(6.2, y10 + 2.6)), 2), "base_yield_pct": 4.10, "income_yield_pct": 4.50},
        "cash": {"exp_return_pct": round(rf, 2), "base_yield_pct": round(rf, 2), "income_yield_pct": round(rf, 2)},
    }

    # Annualized Covariance Matrix (9x9) from 50+ years of monthly returns
    means = {k: statistics.mean(series_list[k]) for k in ASSET_KEYS}
    cov_matrix = []
    for k1 in ASSET_KEYS:
        row = []
        r1 = series_list[k1]
        m1 = means[k1]
        for k2 in ASSET_KEYS:
            r2 = series_list[k2]
            m2 = means[k2]
            cov = sum((a - m1) * (b - m2) for a, b in zip(r1, r2)) / n * 12.0
            row.append(round(cov, 6))
        cov_matrix.append(row)

    for k in ASSET_KEYS:
        stats_by_asset[k].update(cma[k])

    return {
        "assets": stats_by_asset,
        "cov_matrix": cov_matrix,
    }


def main() -> int:
    t0 = time.time()
    print("=== EAM Asset Allocation Daily Data Pipeline ===")

    # 1. Fetch FRED series (default curl User-Agent)
    fred_raw_monthly: Dict[str, Dict[str, float]] = {}
    for sid in FRED_SERIES + ["GS1"]:
        try:
            fred_raw_monthly[sid] = fetch_fred_series(sid)
            print(f"[FRED] {sid:16s}: {len(fred_raw_monthly[sid]):4d} monthly pts (latest {max(fred_raw_monthly[sid].keys())})")
        except Exception as exc:
            print(f"[ERROR] FRED {sid} failed: {exc}", file=sys.stderr)
            return 1

    # Fetch FRED FOMC SEP series
    fred_sep: Dict[str, List[Tuple[str, float]]] = {}
    for sid in FRED_HELPER_SERIES:
        if sid == "GS1":
            continue
        try:
            fred_sep[sid] = fetch_fred_raw_rows(sid)
        except Exception as exc:
            print(f"[WARN] FRED SEP {sid}: {exc}", file=sys.stderr)
            fred_sep[sid] = []

    # 2. Fetch Yahoo Finance tickers (browser User-Agent)
    yahoo_data: Dict[str, Dict[str, Any]] = {}
    for ticker in YAHOO_TICKERS:
        try:
            yahoo_data[ticker] = fetch_yahoo_ticker(ticker)
            info = yahoo_data[ticker]
            print(f"[YAHOO] {ticker:9s}: {len(info['monthly_adj']):4d} mo | last={info['latest_price']} ({info['latest_date']})")
        except Exception as exc:
            print(f"[ERROR] Yahoo {ticker} failed: {exc}", file=sys.stderr)
            return 1

    # 3. Fetch official FOMC SEP & Dot Plot
    fomc_sep = fetch_fomc_sep_and_dotplot(fred_sep)
    print(f"[FOMC] Latest SEP: {fomc_sep['release_date']} | Dot plot points: {len(fomc_sep['dot_plot'].get('points', []))}")

    # 4. Construct unified 1975-01 -> latest month timeline
    # 時間軸最遲只到本月（香港時間），避免未來月份
    latest_market_ym = min(max(yahoo_data["^GSPC"]["monthly_adj"].keys()), datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m"))
    months = generate_months("1975-01", latest_market_ym)
    print(f"[TIMELINE] {months[0]} -> {months[-1]} ({len(months)} months, {len(months)/12:.1f} years)")

    # Forward-fill all FRED series onto monthly grid
    fred_ff: Dict[str, Dict[str, Optional[float]]] = {}
    for sid in FRED_SERIES + ["GS1"]:
        fred_ff[sid] = ffill_series(months, fred_raw_monthly[sid])

    # Backfill GS2 for 1975-01..1976-05 using GS1 + 0.25*(GS10-GS1)
    for ym in months:
        if fred_ff["GS2"][ym] is None:
            g1 = fred_ff["GS1"][ym]
            g10 = fred_ff["GS10"][ym]
            if g1 is not None and g10 is not None:
                fred_ff["GS2"][ym] = round(g1 + 0.25 * (g10 - g1), 2)

    # Compute YoY inflation & GDP growth
    cpi_yoy = compute_yoy(months, fred_ff["CPIAUCSL"], fred_raw_monthly["CPIAUCSL"])
    core_cpi_yoy = compute_yoy(months, fred_ff["CPILFESL"], fred_raw_monthly["CPILFESL"])
    core_pce_yoy = compute_yoy(months, fred_ff["PCEPILFE"], fred_raw_monthly["PCEPILFE"])
    gdp_yoy = compute_yoy(months, fred_ff["GDPC1"], fred_raw_monthly["GDPC1"])

    # Compute Nonfarm Payrolls monthly change (thousands)
    payems_chg: Dict[str, Optional[float]] = {}
    for idx, ym in enumerate(months):
        cur = fred_ff["PAYEMS"][ym]
        prev = fred_ff["PAYEMS"][months[idx - 1]] if idx > 0 else None
        if cur is not None and prev is not None:
            payems_chg[ym] = round(cur - prev, 1)
        else:
            payems_chg[ym] = None

    # Build consolidated monthly macro record
    macro_monthly: Dict[str, Dict[str, Optional[float]]] = {}
    for ym in months:
        ffr = fred_ff["FEDFUNDS"][ym]
        g10 = fred_ff["GS10"][ym]
        g2 = fred_ff["GS2"][ym]
        t3 = fred_ff["TB3MS"][ym]
        baa_v = fred_ff["BAA"][ym]
        hy_v = fred_raw_monthly["BAMLH0A0HYM2"].get(ym)
        c_yoy = cpi_yoy[ym]
        macro_monthly[ym] = {
            "cpi_yoy": c_yoy,
            "core_cpi_yoy": core_cpi_yoy[ym],
            "core_pce_yoy": core_pce_yoy[ym],
            "unrate": round(fred_ff["UNRATE"][ym], 2) if fred_ff["UNRATE"][ym] is not None else None,
            "payems_chg": payems_chg[ym],
            "gdp_qoq_ann": round(fred_ff["A191RL1Q225SBEA"][ym], 2) if fred_ff["A191RL1Q225SBEA"][ym] is not None else None,
            "gdp_yoy": gdp_yoy[ym],
            "fedfunds": round(ffr, 2) if ffr is not None else None,
            "gs10": round(g10, 2) if g10 is not None else None,
            "gs2": round(g2, 2) if g2 is not None else None,
            "tb3ms": round(t3, 2) if t3 is not None else None,
            "baa": round(baa_v, 2) if baa_v is not None else None,
            "hy_oas": round(hy_v, 2) if hy_v is not None else None,
            "real_ffr": round(ffr - c_yoy, 2) if (ffr is not None and c_yoy is not None) else None,
            "curve_10y2y": round(g10 - g2, 2) if (g10 is not None and g2 is not None) else None,
            "credit_spread": round(baa_v - g10, 2) if (baa_v is not None and g10 is not None) else None,
        }

    # Latest macro snapshot (exact latest non-null observation for each indicator)
    def latest_obs(sid: str) -> Tuple[str, float]:
        k = max(fred_raw_monthly[sid].keys())
        return k, round(fred_raw_monthly[sid][k], 2)

    latest_ym = months[-1]
    latest_hy_dt, latest_hy_val = latest_obs("BAMLH0A0HYM2")
    latest_cpi_dt = max(fred_raw_monthly["CPIAUCSL"].keys())
    latest_pce_dt = max(fred_raw_monthly["PCEPILFE"].keys())
    latest_unrate_dt, latest_unrate_val = latest_obs("UNRATE")
    latest_gdp_dt, latest_gdp_qoq = latest_obs("A191RL1Q225SBEA")
    latest_ff_dt, latest_ff_val = latest_obs("FEDFUNDS")
    latest_gs10_dt, latest_gs10_val = latest_obs("GS10")
    latest_gs2_dt, latest_gs2_val = latest_obs("GS2")
    latest_tb3_dt, latest_tb3_val = latest_obs("TB3MS")
    latest_baa_dt, latest_baa_val = latest_obs("BAA")

    # 3-month average payrolls gain
    payems_keys = sorted(fred_raw_monthly["PAYEMS"].keys())
    payems_3m_avg = round((fred_raw_monthly["PAYEMS"][payems_keys[-1]] - fred_raw_monthly["PAYEMS"][payems_keys[-4]]) / 3.0, 1)

    latest_macro = {
        "cpi_yoy": cpi_yoy[latest_cpi_dt],
        "cpi_date": latest_cpi_dt,
        "core_cpi_yoy": core_cpi_yoy[latest_cpi_dt],
        "core_pce_yoy": core_pce_yoy[latest_pce_dt],
        "pce_date": latest_pce_dt,
        "unrate": latest_unrate_val,
        "unrate_date": latest_unrate_dt,
        "payems_3m_avg_k": payems_3m_avg,
        "payems_date": payems_keys[-1],
        "gdp_qoq_ann": latest_gdp_qoq,
        "gdp_yoy": gdp_yoy[latest_gdp_dt],
        "gdp_date": latest_gdp_dt,
        "fedfunds": latest_ff_val,
        "fedfunds_date": latest_ff_dt,
        "gs10": latest_gs10_val,
        "gs10_live_tnx": yahoo_data["^TNX"]["latest_price"],
        "gs2": latest_gs2_val,
        "tb3ms": latest_tb3_val,
        "baa": latest_baa_val,
        "hy_oas": latest_hy_val,
        "hy_oas_date": latest_hy_dt,
        "curve_10y2y": round(latest_gs10_val - latest_gs2_val, 2),
        "credit_spread": round(latest_baa_val - latest_gs10_val, 2),
        "real_ffr": round(latest_ff_val - (cpi_yoy[latest_cpi_dt] or 0.0), 2),
    }

    # 5. Build 50+ year monthly returns for 9 asset classes
    asset_returns = build_monthly_returns(months, fred_ff, yahoo_data)

    # 6. Run 7D Historical Macro Analog Engine
    analog_engine = run_macro_analog_engine(months, macro_monthly, asset_returns)
    print(
        "[ANALOG] Top 3 regimes:",
        [(a["date"], f"{a['similarity_pct']}%") for a in analog_engine["top3_analogs"]],
    )

    # 7. Compute 50Y Asset Stats, CMA & Covariance Matrix
    asset_stats = compute_asset_statistics(months, asset_returns, latest_macro)

    # 8. Compact 10-year monthly macro trend table for fast UI charting
    macro_10y_months = months[-120:]
    macro_10y = {
        "dates": macro_10y_months,
        "cpi_yoy": [macro_monthly[ym]["cpi_yoy"] for ym in macro_10y_months],
        "core_cpi_yoy": [macro_monthly[ym]["core_cpi_yoy"] for ym in macro_10y_months],
        "core_pce_yoy": [macro_monthly[ym]["core_pce_yoy"] for ym in macro_10y_months],
        "unrate": [macro_monthly[ym]["unrate"] for ym in macro_10y_months],
        "fedfunds": [macro_monthly[ym]["fedfunds"] for ym in macro_10y_months],
        "gs10": [macro_monthly[ym]["gs10"] for ym in macro_10y_months],
        "gs2": [macro_monthly[ym]["gs2"] for ym in macro_10y_months],
        "tb3ms": [macro_monthly[ym]["tb3ms"] for ym in macro_10y_months],
        "baa": [macro_monthly[ym]["baa"] for ym in macro_10y_months],
        "credit_spread": [macro_monthly[ym]["credit_spread"] for ym in macro_10y_months],
        "hy_oas": [macro_monthly[ym]["hy_oas"] for ym in macro_10y_months],
    }

    # 9. Compact market ticker snapshot
    market_quotes = {}
    for t in YAHOO_TICKERS:
        q = yahoo_data[t]
        market_quotes[t] = {
            "price": q["latest_price"],
            "chg_1d_pct": q["chg_1d_pct"],
            "ytd_pct": q["ytd_pct"],
            "date": q["latest_date"],
            "currency": q["currency"],
        }

    # 10. Compact monthly returns arrays (rounded to 5 decimals for crisp JSON size ~120 KB)
    returns_arrays = {
        k: [round(asset_returns[k][ym], 5) for ym in months] for k in ASSET_KEYS
    }

    now_utc = datetime.now(timezone.utc)
    now_hkt = now_utc.astimezone(HKT)

    payload = {
        "metadata": {
            "updated_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_hkt": now_hkt.strftime("%Y-%m-%d %H:%M HKT"),
            "history_start": months[0],
            "history_end": months[-1],
            "total_months": len(months),
            "total_years": round(len(months) / 12.0, 1),
            "usd_hkd_peg": 7.78,
            "data_coverage": build_data_coverage(yahoo_data, months),
            "sources": {
                "fred_series": FRED_SERIES,
                "yahoo_tickers": YAHOO_TICKERS,
                "historical_benchmarks": [
                    "LBMA Gold (1975–2000)",
                    "FTSE NAREIT All Equity REITs (1975–2004)",
                    "MSCI EAFE & Hang Seng Index (1975–2001)",
                    "S&P 500 TR & NASDAQ Composite (1975–1988)",
                    "FRED Yield-Duration Bond Synthesis (1975–2007)",
                ],
            },
        },
        "asset_keys": ASSET_KEYS,
        "asset_meta": ASSET_META,
        "market_quotes": market_quotes,
        "latest_macro": latest_macro,
        "macro_10y": macro_10y,
        "fomc_sep": fomc_sep,
        "analog_engine": analog_engine,
        "asset_stats": asset_stats,
        "crisis_windows": CRISIS_WINDOWS,
        "history": {
            "months": months,
            "returns": returns_arrays,
        },
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = OUTPUT_PATH.stat().st_size / 1024.0
    print(f"[DONE] Wrote {OUTPUT_PATH} ({size_kb:.1f} KB) in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
