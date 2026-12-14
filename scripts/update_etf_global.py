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
        url += "&events=div&includeAdjustedClose=true"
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

    price = float(meta.get("regularMarketPrice") or close[-1])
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
    div_list = sorted(({"ts": int(d["date"]), "amt": float(d["amount"])} for d in divs if d.get("amount")), key=lambda d: d["ts"])
    ttm = [d for d in div_list if d["ts"] > now_ts - 365 * day]
    ttm_sum = sum(d["amt"] for d in ttm)
    ttm_yield = ttm_sum / price * 100 if price and ttm_sum else 0.0
    n = len(ttm)
    # 數據缺漏檢查：若過去 24 個月派息次數顯示較高頻率，而 TTM 次數明顯偏少（數據源可能漏記），
    # 不作任何估算，派息率標示為「沒有數據」並列入數據異常報告
    hist24 = [d for d in div_list if d["ts"] > now_ts - 730 * day]
    freq_hist = len(hist24) / 2.0
    yld_note = None
    div_gap = False
    if freq_hist >= 2 and n < freq_hist * 0.75 and ttm:
        div_gap = True
    freq = "月派" if n >= 10 else "季派" if n >= 3 else "半年派" if n == 2 else "年派" if n == 1 else "不派息"
    if n >= 40:
        freq = "週派"
    # 異常派息率（數據源單位錯誤等）：備兌策略以外 >15%、或任何 >40% 視為待核實
    is_cc = meta_u.get("cat") == "covered_call" or meta_u.get("sub") in ("美股類", "港股類")
    is_struct_inc = meta_u.get("cat") == "structured" and meta_u.get("sub") == "單一股票期權收益"
    if is_struct_inc:
        if ttm_yield > 250:
            yld_note = f"數據源派息率 {ttm_yield:.1f}% 異常，待核實"
            ttm_yield = None
    elif (ttm_yield > 15 and not is_cc and meta_u.get("cat") != "structured") or ttm_yield > 60:
        yld_note = f"數據源派息率 {ttm_yield:.1f}% 異常，待核實"
        ttm_yield = None
    if div_gap and ttm_yield is not None:
        yld_note = f"數據源過去 12 個月只記錄 {n} 次派息（過去 24 個月平均每年 {freq_hist:.0f} 次），派息紀錄可能不完整，待核實"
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
        "date": datetime.fromtimestamp(now_ts, HKT).strftime("%Y-%m-%d"),
        "chg_1d": r2(chg_1d),
        "ytd": r2(ytd),
        "ytd_tr": r2(ytd_tr),
        "r1m": r2(ret_1m), "r3m": r2(ret_3m), "r6m": r2(ret_6m),
        "r1y": r2(ret_1y), "r3y": r2(ret_3y), "r5y": r2(ret_5y), "r10y": r2(ret_10y),
        "vol1y": r2(vol_1y), "mdd1y": r2(mdd_1y), "mdd3y": r2(mdd_3y),
        "yld": r2(ttm_yield) if ttm_yield is not None else None, "yld_note": yld_note, "freq": freq, "ndiv": n,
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
