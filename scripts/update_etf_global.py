#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
港美股 ETF 庫 + 全球主要經濟體數據 — 每日自動更新腳本
================================================================
輸出：public/data/etf_global_data.json

1. ETF 庫（scripts/etf_universe.json 定義）：由 Yahoo Finance chart API 拉取 10 年日線
   (含除息事件)，計算現價、1日/YTD/1年/3年年化總回報、1年波幅、1年/3年最大回撤、
   過去12個月 (TTM) 派息率、派息頻率、20日平均成交額，以及近 120 個月月度總回報
   (供網頁做 ETF 組合回測)。
2. 全球主要經濟體：
   - IMF World Economic Outlook (DataMapper API)：實質 GDP 增長、CPI 通脹、失業率、
     政府總債務/GDP、財政結餘/GDP、經常帳/GDP（上年實際、今年及明年預測）。
   - Yahoo Finance：各經濟體主要股指及兌美元匯率之最新價、YTD 與 1 年變幅。
   - 定性分析（目前問題 / 未來12個月風險 / 增長引擎 / 政策利率）來自
     public/data/global_outlook.json（研究團隊人手維護，標明更新日期）。

零第三方依賴：Python 3 標準庫 + 系統 curl。任何單一數據源失敗只會令該欄位留空，
不會中斷整個腳本；若某來源整體失敗，會保留上一版輸出中的對應數據。
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Tuple, Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNIVERSE_PATH = os.path.join(ROOT, "scripts", "etf_universe.json")
OUTLOOK_PATH = os.path.join(ROOT, "public", "data", "global_outlook.json")
OUT_PATH = os.path.join(ROOT, "public", "data", "etf_global_data.json")
PX_DIR = os.path.join(ROOT, "public", "data", "px")
PROFILES_PATH = os.path.join(ROOT, "public", "data", "etf_profiles.json")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HKT = timezone(timedelta(hours=8))

# --------------------------------------------------------------------------
# 經濟體設定：IMF 代碼、股指、匯率 (Yahoo)
# fx_invert=True 代表 Yahoo 報價為「每1美元兌本幣」(如 JPY=X)，本幣升值 = 數值下跌
# --------------------------------------------------------------------------
ECONOMIES: List[Dict[str, Any]] = [
    {"code": "USA", "zh": "美國", "flag": "🇺🇸", "index": "^GSPC", "index_name": "標普500", "fx": None},
    {"code": "EURO", "zh": "歐元區", "flag": "🇪🇺", "index": "^STOXX50E", "index_name": "歐洲STOXX50", "fx": "EURUSD=X", "fx_invert": False, "fx_name": "EUR/USD"},
    {"code": "CHN", "zh": "中國", "flag": "🇨🇳", "index": "000001.SS", "index_name": "上證綜指", "fx": "CNY=X", "fx_invert": True, "fx_name": "USD/CNY"},
    {"code": "JPN", "zh": "日本", "flag": "🇯🇵", "index": "^N225", "index_name": "日經225", "fx": "JPY=X", "fx_invert": True, "fx_name": "USD/JPY"},
    {"code": "DEU", "zh": "德國", "flag": "🇩🇪", "index": "^GDAXI", "index_name": "DAX", "fx": "EURUSD=X", "fx_invert": False, "fx_name": "EUR/USD"},
    {"code": "GBR", "zh": "英國", "flag": "🇬🇧", "index": "^FTSE", "index_name": "富時100", "fx": "GBPUSD=X", "fx_invert": False, "fx_name": "GBP/USD"},
    {"code": "FRA", "zh": "法國", "flag": "🇫🇷", "index": "^FCHI", "index_name": "CAC40", "fx": "EURUSD=X", "fx_invert": False, "fx_name": "EUR/USD"},
    {"code": "IND", "zh": "印度", "flag": "🇮🇳", "index": "^NSEI", "index_name": "Nifty 50", "fx": "INR=X", "fx_invert": True, "fx_name": "USD/INR"},
    {"code": "CAN", "zh": "加拿大", "flag": "🇨🇦", "index": "^GSPTSE", "index_name": "多倫多綜合", "fx": "CAD=X", "fx_invert": True, "fx_name": "USD/CAD"},
    {"code": "AUS", "zh": "澳洲", "flag": "🇦🇺", "index": "^AXJO", "index_name": "ASX200", "fx": "AUDUSD=X", "fx_invert": False, "fx_name": "AUD/USD"},
    {"code": "KOR", "zh": "南韓", "flag": "🇰🇷", "index": "^KS11", "index_name": "KOSPI", "fx": "KRW=X", "fx_invert": True, "fx_name": "USD/KRW"},
    {"code": "TWN", "zh": "台灣", "flag": "🇹🇼", "index": "^TWII", "index_name": "台灣加權", "fx": "TWD=X", "fx_invert": True, "fx_name": "USD/TWD"},
    {"code": "BRA", "zh": "巴西", "flag": "🇧🇷", "index": "^BVSP", "index_name": "Bovespa", "fx": "BRL=X", "fx_invert": True, "fx_name": "USD/BRL"},
    {"code": "HKG", "zh": "香港", "flag": "🇭🇰", "index": "^HSI", "index_name": "恒生指數", "fx": None},
]
IMF_INDICATORS = {
    "gdp": "NGDP_RPCH",       # 實質 GDP 增長 %
    "cpi": "PCPIPCH",         # CPI 通脹 (年均) %
    "unemp": "LUR",           # 失業率 %
    "debt": "GGXWDG_NGDP",    # 政府總債務 / GDP %
    "fiscal": "GGXCNL_NGDP",  # 財政結餘 / GDP %
    "ca": "BCA_NGDPD",        # 經常帳 / GDP %
}


# --------------------------------------------------------------------------
# 網絡
# --------------------------------------------------------------------------
def curl_fetch(url: str, user_agent: Optional[str] = BROWSER_UA, retries: int = 3, timeout: int = 30) -> str:
    cmd = ["curl", "-sSL", "--compressed", "--max-time", str(timeout)]
    if user_agent:
        cmd += ["-A", user_agent]
    cmd.append(url)
    last = None
    for i in range(retries):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout
            last = r.stderr.strip() or f"curl exit {r.returncode}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"fetch failed: {url} :: {last}")


def yahoo_chart(symbol: str, rng: str = "5y", interval: str = "1d", with_div: bool = True) -> Dict[str, Any]:
    enc = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range={rng}&interval={interval}"
    if with_div:
        url += "&events=div%2Csplit&includeAdjustedClose=true"
    data = json.loads(curl_fetch(url))
    res = (data.get("chart") or {}).get("result")
    if not res:
        raise RuntimeError(f"no chart result for {symbol}")
    return res[0]


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------
def r2(x: Optional[float], n: int = 2) -> Optional[float]:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(x, n)


def max_drawdown(vals: List[float]) -> Optional[float]:
    if len(vals) < 2:
        return None
    peak, mdd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return mdd * 100


def value_on_or_before(ts: List[int], vals: List[float], target: int) -> Optional[float]:
    """回傳 <= target 時間戳的最後一個值。"""
    lo, hi, ans = 0, len(ts) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if ts[mid] <= target:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return vals[ans] if ans is not None else None


def month_list(n: int) -> List[str]:
    now = datetime.now(HKT)
    y, m = now.year, now.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


MONTHS_60 = month_list(121)  # 121 個月末價 → 120 個月度回報（最後一個為本月至今）


# --------------------------------------------------------------------------
# ETF 統計
# --------------------------------------------------------------------------
def etf_stats(meta_u: Dict[str, Any]) -> Dict[str, Any]:
    sym = meta_u["t"]
    res = yahoo_chart(sym, "10y", "1d")
    # 數據源偶爾對 10 年範圍只回傳極少數據（如 3093.HK）：改用其他範圍再取
    for rng in ("max", "5y", "2y"):
        if sum(1 for c in (((res.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []) if c) >= 5:
            break
        time.sleep(1)
        res = yahoo_chart(sym, rng, "1d")
    meta = res.get("meta", {})
    ts_raw = res.get("timestamp") or []
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    adj_raw = ((res.get("indicators", {}).get("adjclose") or [{}])[0]).get("adjclose") or q.get("close") or []
    close_raw = q.get("close") or []
    vol_raw = q.get("volume") or []

    ts, close, adj, vol = [], [], [], []
    for i, t in enumerate(ts_raw):
        c = close_raw[i] if i < len(close_raw) else None
        a = adj_raw[i] if i < len(adj_raw) else None
        if c is None or a is None or c <= 0 or a <= 0:
            continue
        ts.append(t)
        close.append(float(c))
        adj.append(float(a))
        vol.append(float(vol_raw[i] or 0) if i < len(vol_raw) else 0.0)
    if len(ts) < 5:
        raise RuntimeError(f"insufficient history for {sym}")
    # 清除異常跳價（單日偏離前後兩日均 >35% 並即時回復 = 數據錯誤）
    keep = [True] * len(ts)
    for i in range(1, len(ts) - 1):
        a0, a1, a2 = adj[i - 1], adj[i], adj[i + 1]
        if (abs(a1 / a0 - 1) > 0.35 and abs(a1 / a2 - 1) > 0.35 and abs(a2 / a0 - 1) < 0.15):
            keep[i] = False
    # 短暫錯誤數據段：跳變 >2.5 倍後於 15 個交易日內回到原水平 → 剔除整段
    i = 1
    while i < len(ts):
        if keep[i] and keep[i - 1]:
            r0 = adj[i] / adj[i - 1]
            if r0 < 0.4 or r0 > 2.5:
                for k in range(i + 1, min(len(ts), i + 16)):
                    if abs(adj[k] / adj[i - 1] - 1) < 0.15:
                        for m in range(i, k):
                            keep[m] = False
                        i = k
                        break
        i += 1
    # 數據源公佈的拆股／合股事件（如 7347.HK 2026-10 的 5 合 1）：若價格未有調整（跳變幅度與比例吻合），將之前歷史按比例調整
    for sp in ((res.get("events") or {}).get("splits") or {}).values():
        try:
            fac = float(sp["denominator"]) / float(sp["numerator"])  # 合股 1:5 → 舊價 ×5
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        if fac <= 0 or abs(fac - 1) < 0.05:
            continue
        st = int(sp["date"])
        i = next((k for k, t in enumerate(ts) if t >= st - 3600), None)
        if not i or not keep[i] or not keep[i - 1]:
            continue
        jump = adj[i] / adj[i - 1]
        if abs(jump / fac - 1) < 0.35:
            for j in range(i):
                adj[j] *= fac
                close[j] *= fac
            print(f"  [SPLIT] {sym}: applied {sp.get('splitRatio')} at {datetime.fromtimestamp(st, HKT):%Y-%m-%d}", file=sys.stderr)
    # 未調整的拆股/合股：單日跳變 >2.5 倍或 <0.4 倍且新水平持續（或為最新數據點）→ 將之前歷史按比例調整
    # 多輪處理：數據源有時把一次合股拆成兩段錯誤跳變（如 3008.HK 2024-12），需重複直至沒有變動
    for _pass in range(4):
        changed = False
        for i in range(1, len(ts)):
            if not (keep[i] and keep[i - 1]):
                continue
            ratio = adj[i] / adj[i - 1]
            if ratio < 0.4 or ratio > 2.5:
                nxt = adj[i + 1:i + 11]
                persists = (not nxt) or (sorted(abs(x / adj[i] - 1) for x in nxt)[len(nxt) // 2] < 0.3)
                if persists:
                    for j in range(i):
                        adj[j] *= ratio
                        close[j] *= ratio
                    changed = True
        if not changed:
            break
    if not all(keep):
        ts = [x for x, k in zip(ts, keep) if k]
        close = [x for x, k in zip(close, keep) if k]
        adj = [x for x, k in zip(adj, keep) if k]
        vol = [x for x, k in zip(vol, keep) if k]

    # 最近成交（數據源報價，按交易所當地日期）：
    #  - 報價日期較日線新（數據源未補上當日日線，如 QQQM 2026-12-17）→ 以報價補上最新一點，令 1 日變動及日期一致
    #  - 報價日期較日線舊 → 屬成交疏落（多日無成交），日期顯示最近成交日
    off = int(meta.get("gmtoffset") or 0)
    loc = lambda t: datetime.fromtimestamp(int(t) + off, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    mt, mp = meta.get("regularMarketTime"), meta.get("regularMarketPrice")
    last_trade = loc(mt) if mt else None
    bar_date = loc(ts[-1])
    if last_trade and mp and last_trade > bar_date and float(mp) > 0:
        ts.append(int(mt))
        adj.append(adj[-1] * float(mp) / close[-1])
        close.append(float(mp))
        vol.append(float(meta.get("regularMarketVolume") or vol[-1]))
        bar_date = last_trade
    px_date = last_trade if last_trade and last_trade < bar_date else bar_date
    price = float(close[-1]) if px_date == bar_date else float(mp or close[-1])
    now_ts = ts[-1]
    day = 86400

    # 1日變幅
    chg_1d = (close[-1] / close[-2] - 1) * 100 if len(close) > 1 else None
    # YTD（價格）：對比上年最後收市
    last_dt = datetime.fromtimestamp(now_ts, HKT)
    ytd_anchor = int(datetime(last_dt.year, 1, 1, tzinfo=HKT).timestamp()) - 1
    c0 = value_on_or_before(ts, close, ytd_anchor)
    a0 = value_on_or_before(ts, adj, ytd_anchor)
    ytd = (close[-1] / c0 - 1) * 100 if c0 else None
    ytd_tr = (adj[-1] / a0 - 1) * 100 if a0 else None

    def tr_since(days: int, annualise: bool = False) -> Optional[float]:
        target = now_ts - days * day
        if ts[0] > target + 10 * day:  # 歷史不足
            return None
        v0 = value_on_or_before(ts, adj, target)
        if not v0:
            return None
        r = adj[-1] / v0
        if annualise:
            return (r ** (365.0 / days) - 1) * 100
        return (r - 1) * 100

    ret_1m = tr_since(30)
    ret_3m = tr_since(91)
    ret_6m = tr_since(182)
    ret_1y = tr_since(365)
    ret_3y = tr_since(365 * 3, annualise=True)
    ret_5y = tr_since(int(365 * 4.97), annualise=True)
    ret_10y = tr_since(int(365 * 9.97), annualise=True)

    # 1年波幅 / 最大回撤
    cut_1y = now_ts - 365 * day
    cut_3y = now_ts - 3 * 365 * day
    adj_1y = [v for t, v in zip(ts, adj) if t >= cut_1y]
    adj_3y = [v for t, v in zip(ts, adj) if t >= cut_3y]
    rets = [math.log(adj_1y[i] / adj_1y[i - 1]) for i in range(1, len(adj_1y))]
    vol_1y = None
    if len(rets) > 30:
        mu = sum(rets) / len(rets)
        var = sum((x - mu) ** 2 for x in rets) / (len(rets) - 1)
        vol_1y = math.sqrt(var) * math.sqrt(252) * 100
    mdd_1y = max_drawdown(adj_1y)
    mdd_3y = max_drawdown(adj_3y) if ts[0] <= cut_3y + 10 * day else None

    # 派息
    divs = ((res.get("events") or {}).get("dividends") or {}).values()
    raw = sorted(({"ts": int(d["date"]), "amt": float(d["amount"])} for d in divs if d.get("amount")), key=lambda d: d["ts"])
    div_list: List[Dict[str, Any]] = []
    for d in raw:  # 數據源重複記錄（同金額相隔 ≤5 日）只計一次
        if div_list and d["ts"] - div_list[-1]["ts"] <= 5 * day and abs(d["amt"] / div_list[-1]["amt"] - 1) < 0.01:
            continue
        div_list.append(d)
    # 特別分派：金額超過之前三年任何一次派息的 2.5 倍（通常為年底資本增值分派），不計入經常性派息率，另行列示
    for k, d in enumerate(div_list):
        prior = [x["amt"] for x in div_list[:k] if x["ts"] >= d["ts"] - 3 * 365 * day]
        d["special"] = len(prior) >= 2 and d["amt"] > 2.5 * max(prior)
    ttm_all = [d for d in div_list if d["ts"] > now_ts - 365 * day]
    ttm = [d for d in ttm_all if not d["special"]]
    ttm_spec = [d for d in ttm_all if d["special"]]
    ttm_sum = sum(d["amt"] for d in ttm)
    ttm_yield = ttm_sum / price * 100 if price and ttm_sum else 0.0
    spec_yield = sum(d["amt"] for d in ttm_spec) / price * 100 if price and ttm_spec else None
    n = len(ttm)
    yld_note = None
    yld_info = None
    freq = "月派" if n >= 10 else "季派" if n >= 3 else "半年派" if n == 2 else "年派" if n == 1 else "不派息"
    if n >= 40:
        freq = "週派"
    if n == 0 and ttm_spec:
        freq = "只有特別分派"
    # 派息節奏：以之前三年經常性派息的中位相隔日數估算每年應派次數
    reg = [d for d in div_list if not d["special"] and d["ts"] > now_ts - 3 * 365 * day]
    gaps = sorted(reg[k]["ts"] - reg[k - 1]["ts"] for k in range(1, len(reg)))
    med_gap = gaps[len(gaps) // 2] / day if gaps else None
    exp_n = round(365 / med_gap) if med_gap and med_gap > 4 else None
    # 有兩年以上往績時，以之前兩年（12–36 個月前）的實際每年派息次數為準（可處理每年集中派兩次等不規則節奏）
    if div_list:
        span = (now_ts - 365 * day - div_list[0]["ts"]) / (365 * day) + 0.12
        yrs = min(2, int(span)) if span >= 1 else 0
        if yrs:
            prior = [d for d in div_list if now_ts - (1 + yrs) * 365 * day < d["ts"] <= now_ts - 365 * day]
            if prior:
                exp_n = max(1, round(len(prior) / yrs))
    amts = sorted(d["amt"] for d in reg)
    med_amt = amts[len(amts) // 2] if amts else 0.0
    consistent = False
    if len(ttm) >= 4:
        a = [d["amt"] for d in ttm]
        mu = sum(a) / len(a)
        cv = math.sqrt(sum((x - mu) ** 2 for x in a) / len(a)) / mu if mu else 9
        ttm_gaps = [(ttm[k]["ts"] - ttm[k - 1]["ts"]) / day for k in range(1, len(ttm))]
        consistent = cv < 0.6 and bool(med_gap) and max(ttm_gaps) < 1.8 * med_gap and (exp_n is None or n >= exp_n * 0.8)
    # 港股基金常見：數據源把港元派息當作美元再乘匯率（約 7.8 倍）
    # 異常派息率：備兌策略以外 >15%、或任何 >60%；派息紀錄齊全而金額一致（如每月／每週穩定派息）則視為真實
    is_cc = meta_u.get("cat") == "covered_call" or meta_u.get("sub") in ("美股類", "港股類")
    is_struct = meta_u.get("cat") == "structured"
    limit = 400 if is_struct else 60 if is_cc else 15
    fx_suspect = sym.endswith(".HK") and ttm_yield > limit and 1 < ttm_yield / 7.8 < 12
    if ttm_yield > limit or fx_suspect:
        if consistent and not fx_suspect and ttm_yield <= 400:
            yld_info = f"派息率 {ttm_yield:.1f}% 偏高，但過去 12 個月 {n} 次派息節奏及金額一致，按數據源實際紀錄顯示"
        elif fx_suspect:
            yld_note = f"數據源派息金額疑似貨幣單位錯誤（派息率 {ttm_yield:.1f}%，約為正常水平的 7.8 倍，即港元／美元匯率），待核實"
            ttm_yield = None
        else:
            yld_note = f"數據源派息率 {ttm_yield:.1f}% 異常，待核實"
            ttm_yield = None
    # 紀錄缺漏：按派息節奏應有 exp_n 次但只記錄 n 次
    # 容許每年少一次（派息日子跨年度）；特別分派若落在原定派息期，亦視作該期已派
    first_ts = int(meta.get("firstTradeDate") or ts[0])
    win = min(365.0, max(0.0, (now_ts - max(first_ts, now_ts - 365 * day)) / day))
    exp_ok = int(exp_n * 0.92 * win / 365) if exp_n else None
    if ttm_yield is not None and exp_ok and n + len(ttm_spec) < exp_ok and ttm:
        missing = exp_ok - n - len(ttm_spec)
        bound = missing * med_amt / price * 100 if price else 99
        if bound <= 0.5:
            yld_info = (f"過去 12 個月記錄 {n} 次派息（按以往節奏約 {exp_n} 次）；部分期間可能未有派息，"
                        f"即使漏記，派息率最多低估約 {bound:.2f} 個百分點")
        else:
            yld_note = f"數據源過去 12 個月只記錄 {n} 次派息（按以往節奏約 {exp_n} 次），派息紀錄可能不完整，待核實"
            ttm_yield = None
    last_div = div_list[-1] if div_list else None

    # 成交額（20日平均，原幣）
    tail = list(zip(close[-20:], vol[-20:]))
    adv = sum(c * v for c, v in tail) / len(tail) if tail else 0.0

    # 52週
    hi52 = max(close[-252:])
    lo52 = min(close[-252:])

    # 月度總回報（月末 adj）
    month_end: Dict[str, float] = {}
    for t, v in zip(ts, adj):
        ym = datetime.fromtimestamp(t, HKT).strftime("%Y-%m")
        month_end[ym] = v
    m_rets: List[Optional[float]] = []
    for i in range(1, len(MONTHS_60)):
        p0, p1 = month_end.get(MONTHS_60[i - 1]), month_end.get(MONTHS_60[i])
        m_rets.append(r2((p1 / p0 - 1) * 100, 3) if p0 and p1 else None)

    # 5 年走勢（每週最後一個交易日收市價 + 總回報指數），寫入 public/data/px/{sym}.json 供詳情頁按需載入
    try:
        cut5 = now_ts - int(5 * 365.25 * day)
        wk: Dict[str, int] = {}
        for i, t in enumerate(ts):
            if t < cut5:
                continue
            iso = datetime.fromtimestamp(t, HKT).isocalendar()
            wk[f"{iso[0]}-{iso[1]:02d}"] = i
        idx = sorted(wk.values())
        if idx and idx[-1] != len(ts) - 1:
            idx.append(len(ts) - 1)
        if idx:
            os.makedirs(PX_DIR, exist_ok=True)
            px = {"t": sym, "ccy": meta.get("currency"),
                  "d": [datetime.fromtimestamp(ts[i], HKT).strftime("%Y-%m-%d") for i in idx],
                  "c": [r2(close[i], 4) for i in idx],
                  "a": [r2(adj[i], 4) for i in idx]}
            with open(os.path.join(PX_DIR, sym.replace("^", "_") + ".json"), "w", encoding="utf-8") as f:
                json.dump(px, f, separators=(",", ":"))
    except Exception as e:  # noqa: BLE001
        print(f"  [PX] {sym} failed: {e}", file=sys.stderr)

    first_trade = meta.get("firstTradeDate")
    return {
        "name": meta.get("longName") or meta.get("shortName") or sym,
        "ccy": meta.get("currency"),
        "price": r2(price, 4),
        "date": px_date, "last_trade": last_trade,
        "chg_1d": r2(chg_1d),
        "ytd": r2(ytd),
        "ytd_tr": r2(ytd_tr),
        "r1m": r2(ret_1m), "r3m": r2(ret_3m), "r6m": r2(ret_6m),
        "r1y": r2(ret_1y), "r3y": r2(ret_3y), "r5y": r2(ret_5y), "r10y": r2(ret_10y),
        "vol1y": r2(vol_1y), "mdd1y": r2(mdd_1y), "mdd3y": r2(mdd_3y),
        "yld": r2(ttm_yield) if ttm_yield is not None else None, "yld_note": yld_note, "yld_info": yld_info,
        "yld_special": r2(spec_yield),
        "special_divs": [{"date": datetime.fromtimestamp(d["ts"], HKT).strftime("%Y-%m-%d"), "amt": r2(d["amt"], 4)} for d in ttm_spec] or None,
        "div_ttm": [[datetime.fromtimestamp(d["ts"], HKT).strftime("%Y-%m-%d"), r2(d["amt"], 4)] for d in ttm_all],
        "freq": freq, "ndiv": n,
        "last_div": ({"date": datetime.fromtimestamp(last_div["ts"], HKT).strftime("%Y-%m-%d"),
                      "amt": r2(last_div["amt"], 4)} if last_div else None),
        "adv": round(adv),
        "hi52": r2(hi52, 4), "lo52": r2(lo52, 4),
        "from_hi": r2((price / hi52 - 1) * 100) if hi52 else None,
        "inception": datetime.fromtimestamp(first_trade, HKT).strftime("%Y-%m") if first_trade else None,
        "r_si": r2((adj[-1] / adj[0] - 1) * 100) if ts[0] > now_ts - 365 * day else None,
        "mr": m_rets,
    }


def build_etfs(prev: Dict[str, Any]) -> Dict[str, Any]:
    uni = json.load(open(UNIVERSE_PATH, encoding="utf-8"))
    prev_map = {e["t"]: e for e in (prev.get("etfs") or [])}

    def work(u: Dict[str, Any]) -> Dict[str, Any]:
        row = dict(u)
        try:
            row.update(etf_stats(u))
            row["ok"] = True
        except Exception as e:  # noqa: BLE001
            print(f"  [ETF] {u['t']} failed: {e}", file=sys.stderr)
            old = prev_map.get(u["t"])
            if old:
                row.update({k: v for k, v in old.items() if k not in u})
                row["stale"] = True
            row["ok"] = bool(old)
        return row

    with ThreadPoolExecutor(max_workers=int(os.environ.get("ETF_WORKERS", "6"))) as ex:
        rows = list(ex.map(work, uni["etfs"]))
    # 數據源偶有限流：首輪失敗或沿用舊數據的 ETF，稍候逐隻重試一次
    retry = [i for i, r in enumerate(rows) if not r.get("ok") or r.get("stale")]
    if retry:
        print(f"[ETF] retrying {len(retry)} ETFs")
        time.sleep(20)
        for i in retry:
            r2_ = work(uni["etfs"][i])
            if r2_.get("ok") and not r2_.get("stale"):
                rows[i] = r2_
            time.sleep(1.5)
    # 第二數據源：iShares 官網 12 個月往績派息率（只計收入分派，不含資本增值分派；月底數據）
    try:
        prof = json.load(open(PROFILES_PATH, encoding="utf-8")).get("profiles", {})
    except Exception:  # noqa: BLE001
        prof = {}
    n_chk = n_fix = 0
    for r in rows:
        p = prof.get(r["t"]) or {}
        off = p.get("yld12_official")
        if off is None or not r.get("ok"):
            continue
        n_chk += 1
        src = f"{p.get('yld12_src') or 'iShares 官網'} 12 個月往績派息率（{'截至 ' + p['yld12_asof'] if p.get('yld12_asof') else '月底數據'}）"
        y = r.get("yld")
        if y is None or abs(y - off) > max(0.3, 0.25 * off):
            r["yld_yahoo"] = y
            r["yld"] = round(off, 2)
            r["yld_src"] = src
            r["yld_info"] = (f"Yahoo 數據源計算為 {y:.2f}%，與發行商官網相差較大，改用官網數據" if y is not None
                             else f"Yahoo 派息紀錄不完整（{r.get('yld_note') or ''}），改用發行商官網數據")
            r["yld_note"] = None
            n_fix += 1
        else:
            r["yld_src"] = f"Yahoo（已與{src}核對，相差 {abs(y - off):.2f} 個百分點）"
    print(f"[ETF] dividend yield cross-checked with issuer data: {n_chk}, replaced by official: {n_fix}")
    ok = sum(1 for r in rows if r.get("ok"))
    print(f"[ETF] {ok}/{len(rows)} ETFs updated")
    return {"categories": uni["categories"], "months": MONTHS_60[1:], "etfs": rows, "refresh": uni.get("refresh")}


# --------------------------------------------------------------------------
# 全球經濟體
# --------------------------------------------------------------------------
def fetch_imf(prev_global: Dict[str, Any]) -> Dict[str, Any]:
    """逐項指標拉取 IMF WEO；任一指標失敗時保留上一版該指標的數值。"""
    year = datetime.now(HKT).year
    years = [str(year - 1), str(year), str(year + 1)]
    codes_all = [e["code"] for e in ECONOMIES] + ["WEOWORLD", "ADVEC", "OEMDC"]
    prev_imf = prev_global.get("imf") or {}
    prev_data = prev_imf.get("data") or {}
    out: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {c: dict(prev_data.get(c) or {}) for c in codes_all}
    fresh: List[str] = []
    for key, ind in IMF_INDICATORS.items():
        url = f"https://www.imf.org/external/datamapper/api/v1/{ind}"
        raw = ""
        try:
            raw = curl_fetch(url, user_agent=None, timeout=60)
            if not raw.lstrip().startswith("{"):
                raw = curl_fetch(url, user_agent=BROWSER_UA, timeout=60)
            data = json.loads(raw)
            vals = (data.get("values") or {}).get(ind) or {}
            if not vals:
                raise RuntimeError("empty values")
            for c in codes_all:
                row = vals.get(c) or {}
                out[c][key] = {y: (r2(float(row[y]), 2) if row.get(y) is not None else None) for y in years}
            fresh.append(key)
        except Exception as e:  # noqa: BLE001
            print(f"  [IMF] {ind} failed (keeping previous): {e} :: {raw[:160]!r}", file=sys.stderr)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {
        "years": years if fresh else (prev_imf.get("years") or years),
        "source": "IMF World Economic Outlook (DataMapper API)",
        "fetched": now if fresh else prev_imf.get("fetched"),
        "fresh_indicators": fresh,
        "data": out,
    }


def quote_summary(sym: str) -> Optional[Dict[str, Any]]:
    try:
        res = yahoo_chart(sym, "2y", "1d", with_div=False)
    except Exception as e:  # noqa: BLE001
        print(f"  [MKT] {sym} failed: {e}", file=sys.stderr)
        return None
    ts = res.get("timestamp") or []
    cl = ((res.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []
    pts = [(t, c) for t, c in zip(ts, cl) if c]
    if len(pts) < 5:
        return None
    ts2, cl2 = [p[0] for p in pts], [p[1] for p in pts]
    last = cl2[-1]
    last_dt = datetime.fromtimestamp(ts2[-1], HKT)
    y0 = value_on_or_before(ts2, cl2, int(datetime(last_dt.year, 1, 1, tzinfo=HKT).timestamp()) - 1)
    m12 = value_on_or_before(ts2, cl2, ts2[-1] - 365 * 86400)
    return {"last": r2(last, 4), "date": last_dt.strftime("%Y-%m-%d"),
            "chg_1d": r2((cl2[-1] / cl2[-2] - 1) * 100) if len(cl2) > 1 else None,
            "chg_bp": r2((cl2[-1] - cl2[-2]) * 100, 1) if sym == "^TNX" and len(cl2) > 1 else None,
            "ytd": r2((last / y0 - 1) * 100) if y0 else None,
            "r1y": r2((last / m12 - 1) * 100) if m12 else None}


# --------------------------------------------------------------------------
# 各經濟體高頻數據（FRED，每日拉取）：政策利率、10 年期國債收益率、CPI 按年變幅、失業率
# 每項按次序嘗試多個 FRED 序列，取最新而未過期的一個；全部失敗或過期 → None（網頁顯示「沒有數據」）
# --------------------------------------------------------------------------
HF_SERIES = {
    "policy": {
        "USA": ["DFEDTARU"], "EURO": ["ECBDFR"], "DEU": ["ECBDFR"], "FRA": ["ECBDFR"],
        "JPN": ["IRSTCB01JPM156N"], "GBR": ["IRSTCB01GBM156N"], "CHN": ["IRSTCB01CNM156N"],
        "IND": ["IRSTCB01INM156N"], "CAN": ["IRSTCB01CAM156N"], "AUS": ["IRSTCB01AUM156N"],
        "KOR": ["IRSTCB01KRM156N"], "BRA": ["IRSTCB01BRM156N"],
    },
    "y10": {
        "USA": ["DGS10"], "EURO": ["IRLTLT01EZM156N"], "DEU": ["IRLTLT01DEM156N"], "FRA": ["IRLTLT01FRM156N"],
        "JPN": ["IRLTLT01JPM156N"], "GBR": ["IRLTLT01GBM156N"], "CAN": ["IRLTLT01CAM156N"],
        "AUS": ["IRLTLT01AUM156N"], "KOR": ["IRLTLT01KRM156N"], "IND": ["INDIRLTLT01STM"],
    },
    "cpi": {  # 指數序列 → 計算按年變幅
        "USA": ["CPIAUCSL"], "EURO": ["CP0000EZ19M086NEST"], "DEU": ["CP0000DEM086NEST"], "FRA": ["CP0000FRM086NEST"],
        "GBR": ["GBRCPIALLMINMEI"], "JPN": ["JPNCPIALLMINMEI"], "CAN": ["CANCPIALLMINMEI"], "KOR": ["KORCPIALLMINMEI"],
        "CHN": ["CHNCPIALLMINMEI"], "IND": ["INDCPIALLMINMEI"], "BRA": ["BRACPIALLMINMEI"], "AUS": ["AUSCPIALLQINMEI"],
    },
    "unemp": {
        "USA": ["UNRATE"], "EURO": ["LRHUTTTTEZM156S"], "DEU": ["LRHUTTTTDEM156S"], "FRA": ["LRHUTTTTFRM156S"],
        "JPN": ["LRHUTTTTJPM156S"], "GBR": ["LRHUTTTTGBM156S"], "CAN": ["LRHUTTTTCAM156S"], "AUS": ["LRHUTTTTAUM156S"],
        "KOR": ["LRHUTTTTKRM156S"],
    },
}
HF_MAX_AGE_DAYS = {"policy": 100, "y10": 100, "cpi": 150, "unemp": 150}  # 超過即視為過期
_FRED_CACHE: Dict[str, Optional[List[Tuple[str, float]]]] = {}


def fred_rows(sid: str) -> Optional[List[Tuple[str, float]]]:
    if sid in _FRED_CACHE:
        return _FRED_CACHE[sid]
    rows: Optional[List[Tuple[str, float]]] = None
    try:
        # FRED 會拒絕瀏覽器 User-Agent（HTTP/2 錯誤），須用 curl 預設 User-Agent
        raw = curl_fetch(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", user_agent=None, retries=2, timeout=25)
        out = []
        for line in raw.splitlines()[1:]:
            parts = [x.strip().strip('"') for x in line.split(",")]
            if len(parts) >= 2:
                try:
                    datetime.strptime(parts[0][:10], "%Y-%m-%d")
                    out.append((parts[0][:10], float(parts[1])))
                except ValueError:
                    continue
        rows = out or None
    except Exception as e:  # noqa: BLE001
        print(f"  [FRED] {sid} failed: {e}", file=sys.stderr)
    _FRED_CACHE[sid] = rows
    return rows


def hf_indicator(kind: str, code: str) -> Optional[Dict[str, Any]]:
    today = datetime.now(HKT).date()
    for sid in HF_SERIES.get(kind, {}).get(code, []):
        rows = fred_rows(sid)
        if not rows:
            continue
        d, v = rows[-1]
        if kind == "cpi":
            # 與 12 個月前（季度序列為 4 期前）同期比較
            step = 4 if sid.endswith("Q") or "QINMEI" in sid else 12
            if len(rows) <= step:
                continue
            d0, v0 = rows[-1 - step]
            if not v0:
                continue
            v = (v / v0 - 1) * 100
        age = (today - datetime.strptime(d, "%Y-%m-%d").date()).days
        if age > HF_MAX_AGE_DAYS[kind]:
            print(f"  [FRED] {code} {kind}: {sid} latest {d} is stale ({age}d)", file=sys.stderr)
            continue
        out = {"v": r2(v, 2), "date": d, "src": f"FRED {sid}"}
        if sid == "DFEDTARU":  # 聯邦基金利率目標區間下限
            lo = fred_rows("DFEDTARL")
            if lo and lo[-1][0] == d:
                out["v_lo"] = r2(lo[-1][1], 2)
                out["src"] = "FRED DFEDTARL／DFEDTARU"
        return out
    return None


# 國際結算銀行（BIS）央行政策利率（WS_CBPOL，每日序列）：免費官方數據
BIS_AREA = {"EURO": "XM", "DEU": "XM", "FRA": "XM", "JPN": "JP", "GBR": "GB", "CHN": "CN", "IND": "IN",
            "CAN": "CA", "AUS": "AU", "KOR": "KR", "BRA": "BR", "HKG": "HK"}


def fetch_bis_policy() -> Dict[str, Dict[str, Any]]:
    import csv as _csv
    import io as _io
    areas = sorted(set(BIS_AREA.values()))
    out: Dict[str, Dict[str, Any]] = {}
    for freq in ("D", "M"):
        need = [a for a in areas if a not in out]
        if not need:
            break
        url = f"https://stats.bis.org/api/v1/data/WS_CBPOL/{freq}.{'+'.join(need)}/all?lastNObservations=1&format=csv"
        try:
            raw = curl_fetch(url, user_agent=None, retries=2, timeout=40)
            for row in _csv.DictReader(_io.StringIO(raw)):
                a, d, v = row.get("REF_AREA"), row.get("TIME_PERIOD"), row.get("OBS_VALUE")
                if not a or not d or v in (None, "", "NaN"):
                    continue
                try:
                    val = float(v)
                except ValueError:
                    continue
                if a not in out or d > out[a]["date"]:
                    out[a] = {"v": r2(val, 2), "date": d if len(d) > 7 else d + "-01", "src": f"BIS WS_CBPOL ({freq})"}
        except Exception as e:  # noqa: BLE001
            print(f"  [BIS] {freq} fetch failed: {e}", file=sys.stderr)
    print(f"[BIS] policy rates: {sorted(out)}")
    return out


def fetch_hkma() -> Optional[Dict[str, Any]]:
    """香港金管局開放數據：基本利率、隔夜及 1 個月 HIBOR（每日）。"""
    try:
        raw = curl_fetch("https://api.hkma.gov.hk/public/market-data-and-statistics/daily-monetary-statistics/"
                         "daily-figures-interbank-liquidity?pagesize=5", user_agent=None, retries=2, timeout=30)
        recs = json.loads(raw)["result"]["records"]
        recs = [r for r in recs if r.get("end_of_date")]
        recs.sort(key=lambda r: r["end_of_date"], reverse=True)
        r = recs[0]
        out = {"date": r["end_of_date"], "base_rate": r.get("disc_win_base_rate"),
               "hibor_on": r.get("hibor_overnight"), "hibor_1m": r.get("hibor_fixing_1m")}
        print(f"[HKMA] {out}")
        return out
    except Exception as e:  # noqa: BLE001
        print(f"  [HKMA] failed: {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
# 第二數據源（免費官方）：OECD（CPI 按年）、Eurostat（歐元區失業率、長債收益率）、歐洲央行（歐元區 10 年期收益率）
# 只在 FRED 沒有可用數據時補上，並標明來源及數據日期
# ---------------------------------------------------------------------------
OECD_AREA = {"CHN": "CHN", "JPN": "JPN", "GBR": "GBR", "IND": "IND", "CAN": "CAN", "AUS": "AUS", "KOR": "KOR", "BRA": "BRA",
             "DEU": "DEU", "FRA": "FRA", "USA": "USA"}


def _deep_merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in b.items():
        if k in a and isinstance(a[k], dict) and isinstance(v, dict):
            _deep_merge(a[k], v)
        else:
            a[k] = v
    return a


def _merge_pairs(pairs):
    # OECD SDMX-JSON 有時把同一序列分拆成多個重複鍵：逐層合併，避免後者覆蓋前者的觀察值
    out: Dict[str, Any] = {}
    for k, v in pairs:
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def fetch_oecd_cpi() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    start = (datetime.now(HKT) - timedelta(days=200)).strftime("%Y-%m")
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/"
           f"{'+'.join(sorted(set(OECD_AREA.values())))}.M.N.CPI.PA._T.N.GY?startPeriod={start}&format=jsondata")
    try:
        raw = curl_fetch(url, user_agent=None, retries=2, timeout=60)
        d = json.loads(raw, object_pairs_hook=_merge_pairs)
        data = d.get("data", d)
        st = data.get("structure") or (data.get("structures") or [{}])[0]
        sdims = st["dimensions"]["series"]
        area_vals = [v["id"] for v in next(x for x in sdims if x["id"] == "REF_AREA")["values"]]
        area_pos = next(i for i, x in enumerate(sdims) if x["id"] == "REF_AREA")
        tvals = [v["id"] for v in st["dimensions"]["observation"][0]["values"]]
        for key, ser in data["dataSets"][0]["series"].items():
            area = area_vals[int(key.split(":")[area_pos])]
            best = None
            for ti, ob in (ser.get("observations") or {}).items():
                if ob and ob[0] is not None:
                    per = tvals[int(ti)]
                    if best is None or per > best[0]:
                        best = (per, float(ob[0]))
            if best:
                out[area] = {"v": r2(best[1], 2), "date": best[0], "src": "OECD 消費物價（按年）"}
    except Exception as e:  # noqa: BLE001
        print(f"  [OECD] CPI failed: {e}", file=sys.stderr)
    print("[OECD] CPI: " + ", ".join(f"{k} {v['date']} {v['v']}" for k, v in sorted(out.items())))
    return out


def _jsonstat_latest(d: Dict[str, Any], geo_order: List[str]) -> Optional[Tuple[str, float, str]]:
    ids, size = d["id"], d["size"]
    cats = {k: d["dimension"][k]["category"]["index"] for k in ids}
    vals = d.get("value") or {}
    times = sorted(cats["time"], key=lambda t: cats["time"][t], reverse=True)
    for g in geo_order:
        if g not in cats.get("geo", {}):
            continue
        for t in times:
            idx = 0
            for k, n in zip(ids, size):
                pos = cats[k][g] if k == "geo" else cats[k][t] if k == "time" else 0
                idx = idx * n + pos
            v = vals.get(str(idx))
            if v is not None:
                return t, float(v), g
    return None


def fetch_euro_extra() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    geos = ["EA21", "EA20", "EA"]
    gq = "".join(f"&geo={g}" for g in geos)
    try:
        d = json.loads(curl_fetch("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/une_rt_m?"
                                  f"s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT&lastTimePeriod=4{gq}", user_agent=None, retries=2, timeout=40))
        r = _jsonstat_latest(d, geos)
        if r:
            out["unemp"] = {"v": r2(r[1], 2), "date": r[0], "src": f"Eurostat 失業率（{r[2]}，季節調整）"}
    except Exception as e:  # noqa: BLE001
        print(f"  [EUROSTAT] unemployment failed: {e}", file=sys.stderr)
    try:
        import csv as _csv
        import io as _io
        raw = curl_fetch("https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y?lastNObservations=1&format=csvdata",
                         user_agent=None, retries=2, timeout=40)
        rows = list(_csv.DictReader(_io.StringIO(raw)))
        if rows and rows[-1].get("OBS_VALUE"):
            out["y10"] = {"v": r2(float(rows[-1]["OBS_VALUE"]), 2), "date": rows[-1]["TIME_PERIOD"],
                          "src": "歐洲央行 歐元區 AAA 政府債 10 年期即期收益率"}
    except Exception as e:  # noqa: BLE001
        print(f"  [ECB] 10y failed: {e}", file=sys.stderr)
    if "y10" not in out:
        try:
            d = json.loads(curl_fetch("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/irt_lt_mcby_m?"
                                      f"lastTimePeriod=3{gq}", user_agent=None, retries=2, timeout=40))
            r = _jsonstat_latest(d, geos)
            if r:
                out["y10"] = {"v": r2(r[1], 2), "date": r[0], "src": f"Eurostat 長期政府債收益率（{r[2]}）"}
        except Exception as e:  # noqa: BLE001
            print(f"  [EUROSTAT] 10y failed: {e}", file=sys.stderr)
    print(f"[EURO] extra: {out}")
    return out


def build_hf(codes: List[str]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    bis = fetch_bis_policy()
    hkma = fetch_hkma()
    today = datetime.now(HKT).date()
    for c in codes:
        out[c] = {}
        for k in HF_SERIES:
            try:
                out[c][k] = hf_indicator(k, c)
            except Exception as e:  # noqa: BLE001
                print(f"  [FRED] {c} {k} failed: {e}", file=sys.stderr)
                out[c][k] = None
        # 政策利率優先次序：美國 = FRED 目標區間；香港 = 金管局基本利率；其他 = BIS；最後才用 FRED／OECD
        if c == "HKG" and hkma and hkma.get("base_rate") is not None:
            out[c]["policy"] = {"v": r2(float(hkma["base_rate"]), 2), "date": hkma["date"], "src": "香港金管局 基本利率"}
        elif c != "USA" and BIS_AREA.get(c) in bis:
            b = bis[BIS_AREA[c]]
            age = (today - datetime.strptime(b["date"][:10], "%Y-%m-%d").date()).days
            if age <= 120:
                out[c]["policy"] = b
        if c == "HKG" and hkma:
            for k2, lab in (("hibor_1m", "1 個月 HIBOR"), ("hibor_on", "隔夜 HIBOR")):
                if hkma.get(k2) is not None:
                    out[c][k2] = {"v": r2(float(hkma[k2]), 2), "date": hkma["date"], "src": f"香港金管局 {lab}"}
    # 第二數據源補漏（FRED 沒有可用數據時）
    oecd = fetch_oecd_cpi()
    euro = fetch_euro_extra()
    for c in out:
        if not out[c].get("cpi") and OECD_AREA.get(c) in oecd:
            b = oecd[OECD_AREA[c]]
            if (today - datetime.strptime(b["date"][:7] + "-01", "%Y-%m-%d").date()).days <= 150:
                out[c]["cpi"] = b
        if c == "EURO":
            for k in ("unemp", "y10"):
                if not out[c].get(k) and euro.get(k):
                    out[c][k] = euro[k]
    n_ok = sum(1 for c in out for k in out[c] if out[c][k])
    print(f"[HF] economy indicators: {n_ok}/{len(codes) * len(HF_SERIES)} available")
    return out


def build_global(prev: Dict[str, Any]) -> Dict[str, Any]:
    prev_global = prev.get("global") or {}
    imf = fetch_imf(prev_global)
    syms = sorted({e["index"] for e in ECONOMIES} | {e["fx"] for e in ECONOMIES if e.get("fx")} | {"DX-Y.NYB", "BZ=F", "GC=F", "^TNX"})
    with ThreadPoolExecutor(max_workers=int(os.environ.get("ETF_WORKERS", "6"))) as ex:
        quotes = dict(zip(syms, ex.map(quote_summary, syms)))
    prev_mkts = prev_global.get("markets") or {}
    for s in syms:
        if quotes.get(s) is None and prev_mkts.get(s):
            quotes[s] = dict(prev_mkts[s], stale=True)
    hf = build_hf([e["code"] for e in ECONOMIES])
    outlook = {}
    if os.path.exists(OUTLOOK_PATH):
        outlook = json.load(open(OUTLOOK_PATH, encoding="utf-8"))
    econ_rows = []
    for e in ECONOMIES:
        fx_q = quotes.get(e["fx"]) if e.get("fx") else None
        fx_vs_usd = None
        if fx_q and fx_q.get("ytd") is not None:
            # 本幣兌美元 YTD 變幅（正數 = 本幣升值）
            y = fx_q["ytd"] / 100
            fx_vs_usd = r2(((1 / (1 + y)) - 1) * 100) if e.get("fx_invert") else r2(y * 100)
        econ_rows.append({**e, "idx_q": quotes.get(e["index"]), "fx_q": fx_q, "ccy_ytd_vs_usd": fx_vs_usd,
                          "hf": hf.get(e["code"], {})})
    return {"economies": econ_rows, "imf": imf, "markets": quotes, "dxy": quotes.get("DX-Y.NYB"),
            "outlook_meta": outlook.get("meta", {}), "outlook": outlook.get("economies", {}),
            "themes": outlook.get("global_themes", [])}


def main() -> int:
    prev: Dict[str, Any] = {}
    if os.path.exists(OUT_PATH):
        try:
            prev = json.load(open(OUT_PATH, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            prev = {}
    t0 = time.time()
    etf = build_etfs(prev)
    glob = build_global(prev)
    now = datetime.now(timezone.utc)
    out = {
        "metadata": {
            "updated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_hkt": now.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
            "etf_count": len(etf["etfs"]),
            "etf_ok": sum(1 for r in etf["etfs"] if r.get("ok")),
            "sources": ["Yahoo Finance chart API", "IMF WEO DataMapper API", "FRED (St. Louis Fed)", "global_outlook.json (研究團隊)"],
        },
        "etf": etf,
        "global": glob,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[DONE] wrote {OUT_PATH} ({os.path.getsize(OUT_PATH)/1024:.0f} KB) in {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
