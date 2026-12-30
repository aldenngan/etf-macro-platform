#!/usr/bin/env python3
"""宏觀周期模型 + 七市場頂／底評分（Alden Template v1）+ 配置傾斜。

輸出 public/data/regime.json，每日更新。

一、經濟周期四象限（美國）：增長方向 × 通脹方向，以 FRED 官方數據判斷。
二、七市場頂／底評分：兩軸獨立（頂部風險 /10、見底機會 /10）；分級權重 T1×3、T2×2、T3×1、T4×0.5；
    軸分 = Σ亮燈×權重 ÷ Σ有數據指標的最大權重 × 10；信心：T1+T2 同向亮燈 ≥3 = 高、2 = 中、<2 = 低。
    可自動取得的指標每日計算；其餘由每月研究更新（global_outlook.json → scorecard_inputs，經 Alden 批核）填入，
    超過 45 日視為過期；兩者皆無則顯示「沒有數據」並剔除計分。
三、配置傾斜：由象限及評分推導股、債、商品、現金的加減方向，並列出理由。
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

HKT = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TODAY = datetime.now(HKT).date()
W = {1: 3.0, 2: 2.0, 3: 1.0, 4: 0.5}


def curl(url: str, ua: Optional[str] = UA, timeout: int = 40) -> str:
    last = None
    for i in range(3):
        try:
            cmd = ["curl", "-sSL", "--max-time", str(timeout), "-w", "\n%{http_code}"]
            if ua:
                cmd += ["-A", ua]
            r = subprocess.run(cmd + [url], capture_output=True, timeout=timeout + 15)
            body, _, code = r.stdout.decode("utf-8", "replace").rpartition("\n")
            if code.strip() == "200" and body:
                return body
            last = f"HTTP {code.strip()}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(2 * (i + 1))
    raise RuntimeError(last or "fetch failed")


def fred(sid: str, start: str = "2023-01-01") -> List[Tuple[str, float]]:
    raw = curl(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}", ua=None)
    out = []
    rd = csv.reader(io.StringIO(raw))
    next(rd, None)
    for row in rd:
        if len(row) < 2:
            continue
        try:
            out.append((row[0], float(row[1])))
        except ValueError:
            continue
    return out


def yahoo(sym: str, rng: str = "1y") -> List[Tuple[str, float]]:
    from urllib.parse import quote
    j = json.loads(curl(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?range={rng}&interval=1d"))
    r = j["chart"]["result"][0]
    off = int(r["meta"].get("gmtoffset") or 0)
    out = []
    for t, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []):
        if c is not None:
            out.append((datetime.fromtimestamp(t + off, timezone.utc).strftime("%Y-%m-%d"), float(c)))
    return out


def bis_hist(areas: List[str]) -> Dict[str, List[Tuple[str, float]]]:
    raw = curl(f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{'+'.join(areas)}/all?startPeriod={(TODAY - timedelta(days=400)).isoformat()}&format=csv", ua=None)
    out: Dict[str, List[Tuple[str, float]]] = {}
    for row in csv.DictReader(io.StringIO(raw)):
        try:
            out.setdefault(row["REF_AREA"], []).append((row["TIME_PERIOD"], float(row["OBS_VALUE"])))
        except (KeyError, ValueError, TypeError):
            continue
    for k in out:
        out[k].sort()
    return out


def at_or_before(ser: List[Tuple[str, float]], d: str) -> Optional[float]:
    v = None
    for dd, x in ser:
        if dd <= d:
            v = x
        else:
            break
    return v


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def safe(fn, name: str):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"  [REGIME] {name} failed: {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
def main() -> int:
    mm = json.load(open(os.path.join(DATA, "market_macro_data.json"), encoding="utf-8"))
    eg = json.load(open(os.path.join(DATA, "etf_global_data.json"), encoding="utf-8"))
    outlook = json.load(open(os.path.join(DATA, "global_outlook.json"), encoding="utf-8"))
    manual = outlook.get("scorecard_inputs") or {}

    S: Dict[str, Any] = {}
    for sid, start in (("BAMLH0A0HYM2", "2024-01-01"), ("T10Y2Y", "2023-01-01"), ("WALCL", "2024-01-01"), ("DFEDTARU", "2024-01-01"),
                       ("IRLTLT01ITM156N", "2024-01-01"), ("IRLTLT01DEM156N", "2024-01-01"), ("IRLTLT01JPM156N", "2024-01-01")):
        S[sid] = safe(lambda sid=sid, start=start: fred(sid, start), f"FRED {sid}") or []
    for sym in ("^VIX", "^SKEW", "JPY=X"):
        S[sym] = safe(lambda sym=sym: yahoo(sym), f"Yahoo {sym}") or []
    bis = safe(lambda: bis_hist(["JP", "KR", "XM", "US"]), "BIS") or {}
    print(f"[REGIME] series: " + ", ".join(f"{k}:{len(v)}" for k, v in S.items()) + f" | BIS {list(bis)}")

    def last(sid):
        s = S.get(sid) or []
        return s[-1] if s else (None, None)

    def ind(dim, tier, name, src, auto=None):
        return {"dim": dim, "tier": tier, "name": name, "src": src, "auto": auto}

    # ---- 自動判定函數：回傳 (現值文字, 判定 r/n/g, 數據日期, 說明) ----
    def hy_oas():
        d, v = last("BAMLH0A0HYM2")
        if v is None:
            return None
        s = S["BAMLH0A0HYM2"]
        m1 = at_or_before(s, ago(30))
        peak6 = max((x for dd, x in s if dd >= ago(183)), default=v)
        sig = "n"
        why = "300–350bp 之間"
        if v < 3.0:
            sig, why = "r", "低於 300bp，信用市場無緩衝"
        elif v >= 3.5 and m1 is not None and v > m1:
            sig, why = "r", f"走闊並高於 350bp（一個月前 {m1 * 100:.0f}bp）"
        elif peak6 > 8.0 and v < peak6:
            sig, why = "g", f"曾高於 800bp（{peak6 * 100:.0f}bp）後收窄"
        return f"{v * 100:.0f}bp", sig, d, why

    def curve():
        d, v = last("T10Y2Y")
        if v is None:
            return None
        s = S["T10Y2Y"]
        inv24 = any(x < 0 for dd, x in s if dd >= ago(730))
        v6 = at_or_before(s, ago(183))
        f = S["DFEDTARU"]
        f6 = at_or_before(f, ago(183))
        fl = f[-1][1] if f else None
        cut = f6 is not None and fl is not None and fl <= f6 - 0.5
        if v < 0:
            return f"{v * 100:+.0f}bp", "r", d, "孳息曲線倒掛"
        if v6 is not None and v - v6 > 0.75 and cut:
            return f"{v * 100:+.0f}bp", "g", d, f"半年內大幅變陡 {(v - v6) * 100:+.0f}bp 並減息"
        if inv24:
            return f"{v * 100:+.0f}bp", "r", d, "倒掛後重新變陡（過去兩年曾倒掛）"
        return f"{v * 100:+.0f}bp", "n", d, "正常斜率"

    def fed_liq():
        w = S["WALCL"]
        f = S["DFEDTARU"]
        if not w or not f:
            return None
        w13 = at_or_before(w, ago(91))
        chg = (w[-1][1] / w13 - 1) * 100 if w13 else 0
        f6 = at_or_before(f, ago(183))
        df = f[-1][1] - f6 if f6 is not None else 0
        txt = f"資產負債表 13 週 {chg:+.1f}%；利率上限半年 {df:+.2f}pp"
        if df > 0 or chg < -0.5:
            return txt, "r", w[-1][0], "加息或縮表（QT）"
        if df <= -0.5 and chg > 0:
            return txt, "g", w[-1][0], "減息轉向並擴表"
        return txt, "n", w[-1][0], "按兵不動／溫和"

    def vix():
        d, v = last("^VIX")
        sd, sk = last("^SKEW")
        if v is None:
            return None
        txt = f"VIX {v:.1f}" + (f"・SKEW {sk:.0f}" if sk else "")
        if v < 13 or (sk and sk > 145):
            return txt, "r", d, "VIX 低於 13 自滿" if v < 13 else "SKEW 高於 145，尾部對沖需求高"
        if v > 40:
            return txt, "g", d, "VIX 高於 40 恐慌"
        return txt, "n", d, "中性"

    def policy_dir(area, label):
        def f():
            s = bis.get(area) or []
            if not s:
                return None
            v, v6 = s[-1][1], at_or_before(s, ago(183))
            if v6 is None:
                return None
            d = v - v6
            txt = f"{label} {v:.2f}%（半年 {d:+.2f}pp）"
            if d > 0:
                return txt, "r", s[-1][0], "半年內加息（收緊）"
            if d < 0:
                return txt, "g", s[-1][0], "半年內減息（放寬）"
            return txt, "n", s[-1][0], "利率不變"
        return f

    def jgb():
        s = S["IRLTLT01JPM156N"]
        if not s:
            return None
        v, v3 = s[-1][1], at_or_before(s, ago(100))
        if v3 is None:
            return None
        txt = f"10 年期日債 {v:.2f}%（3 個月 {v - v3:+.2f}pp）"
        return (txt, "r", s[-1][0], "日債收益率急升") if v - v3 > 0.25 else (txt, "n", s[-1][0], "平穩")

    def usdjpy():
        s = S["JPY=X"]
        if not s:
            return None
        v, v1, v6 = s[-1][1], at_or_before(s, ago(31)), at_or_before(s, ago(183))
        c1 = (v / v1 - 1) * 100 if v1 else 0
        c6 = (v / v6 - 1) * 100 if v6 else 0
        txt = f"USDJPY {v:.1f}（1 個月 {c1:+.1f}%，半年 {c6:+.1f}%）"
        if c1 < -5:
            return txt, "g", s[-1][0], "日圓急升，套息平倉警報"
        if c6 > 8:
            return txt, "r", s[-1][0], "日圓持續走弱，套息交易堆積"
        return txt, "n", s[-1][0], "中性"

    def btp_bund():
        it, de = S["IRLTLT01ITM156N"], S["IRLTLT01DEM156N"]
        if not it or not de:
            return None
        sp = (it[-1][1] - (at_or_before(de, it[-1][0]) or de[-1][1])) * 100
        d3 = at_or_before(it, ago(100))
        de3 = at_or_before(de, ago(100))
        sp3 = (d3 - de3) * 100 if d3 is not None and de3 is not None else sp
        txt = f"意德息差 {sp:.0f}bp（3 個月 {sp - sp3:+.0f}bp）"
        if sp - sp3 > 30:
            return txt, "r", it[-1][0], "息差擴闊"
        if sp - sp3 < -30:
            return txt, "g", it[-1][0], "息差收窄"
        return txt, "n", it[-1][0], "平穩"

    def tsmc_weight():
        fn = os.path.join(DATA, "holdings", "EWT.json")
        if not os.path.exists(fn):
            return None
        h = json.load(open(fn, encoding="utf-8"))
        if not h.get("full"):
            return None
        w = sum(r[2] for r in h["h"] if r[5] in ("2330", "TSM"))
        txt = f"台積電佔 MSCI 台灣（EWT）{w:.1f}%"
        return (txt, "r", h.get("asof") or "", "集中度高於 35%，指數脆弱") if w > 35 else (txt, "n", h.get("asof") or "", "未超過 35%")

    def anchor_s5th():
        return None

    # ---- 七市場指標清單（Template v1；源與閾值照錄）----
    R = {
        "USA": ("🇺🇸 美股", [
            ind("槓桿", 1, "Margin debt 按年（FINRA）", "FINRA"),
            ind("廣度", 1, "S5TH（標普 500 高於 200 日線比例）", "INDEX:S5TH"),
            ind("情緒", 1, "AAII 牛熊差／Put-Call", "AAII・CBOE"),
            ind("信用", 2, "HY OAS", "FRED BAMLH0A0HYM2", hy_oas),
            ind("波動率", 3, "VIX・SKEW", "CBOE（Yahoo Finance）", vix),
            ind("估值", 4, "Forward P/E", "研究部"),
        ]),
        "HKG": ("🇭🇰 港股", [
            ind("資金流", 1, "南向資金", "HKEX"),
            ind("廣度", 1, "漲跌家數及輪動", "HKEX"),
            ind("槓桿", 1, "賣空比率", "HKEX"),
            ind("波動率", 3, "VHSI", "恒生指數公司"),
            ind("估值", 4, "恒指 P/B", "恒生指數公司"),
            ind("情緒", 4, "IPO 集資額", "HKEX"),
        ]),
        "CHN": ("🇨🇳 A 股", [
            ind("槓桿", 1, "兩融餘額", "滬深交易所"),
            ind("換手", 1, "成交額", "滬深交易所"),
            ind("資金流", 1, "北向資金／新增開戶", "交易所・中登"),
            ind("廣度", 1, "漲跌家數", "滬深交易所"),
            ind("波動率", 3, "50ETF 隱含波幅", "上交所"),
            ind("政策", 1, "社融／國家隊", "人民銀行"),
        ]),
        "JPN": ("🇯🇵 日股", [
            ind("流動性", 1, "日本央行政策利率", "BIS WS_CBPOL", policy_dir("JP", "日本央行")),
            ind("流動性", 1, "10 年期日債", "FRED IRLTLT01JPM156N", jgb),
            ind("槓桿", 1, "套息交易（USDJPY）", "Yahoo Finance", usdjpy),
            ind("槓桿", 1, "信用倍率", "JPX"),
            ind("波動率", 3, "日經 VI", "日經"),
            ind("廣度", 1, "東證漲跌", "JPX"),
            ind("估值", 4, "TOPIX P/B", "JPX"),
        ]),
        "KOR": ("🇰🇷 韓股", [
            ind("波動率", 3, "VKOSPI", "KRX"),
            ind("槓桿", 1, "信用融資餘額", "KRX"),
            ind("資金流", 1, "外資淨買", "KRX"),
            ind("微結構", 1, "Sidecar／熔斷", "KRX"),
            ind("政策", 1, "南韓央行政策利率", "BIS WS_CBPOL", policy_dir("KR", "南韓央行")),
            ind("專門", 4, "記憶體周期（三星／SK 海力士）", "研究部"),
        ]),
        "TWN": ("🇹🇼 台股", [
            ind("估值", 4, "大盤 P/B", "財報狗"),
            ind("集中", 1, "台積電權重", "iShares EWT 完整持股", tsmc_weight),
            ind("資金流", 1, "外資買賣超", "TWSE"),
            ind("槓桿", 1, "融資餘額", "TWSE"),
            ind("情緒", 3, "台指 P/C OI", "TAIFEX"),
            ind("波動率", 3, "台指 VIX", "TAIFEX"),
            ind("政策", 1, "國安基金", "財政部"),
        ]),
        "EURO": ("🇪🇺 歐股", [
            ind("波動率", 3, "VSTOXX", "STOXX"),
            ind("廣度", 1, "Stoxx 600 輪動", "STOXX"),
            ind("信用", 2, "意大利－德國 10 年期息差", "FRED（OECD 月度）", btp_bund),
            ind("政策", 1, "歐洲央行政策利率", "BIS WS_CBPOL", policy_dir("XM", "歐洲央行")),
            ind("估值", 4, "Stoxx P/E", "STOXX"),
        ]),
    }

    markets = []
    for code, (name, roster) in R.items():
        rows = []
        for i, x in enumerate(roster):
            key = f"{x['dim']}|{x['name']}"
            res = safe(x["auto"], f"{code} {x['name']}") if x["auto"] else None
            row = {"dim": x["dim"], "tier": x["tier"], "name": x["name"], "src": x["src"], "auto": bool(x["auto"])}
            if res:
                row.update(value=res[0], signal=res[1], date=res[2], why=res[3], basis="auto")
            else:
                mi = (manual.get(code) or {}).get(x["name"]) or (manual.get(code) or {}).get(key)
                ok = False
                if mi and mi.get("signal") in ("r", "n", "g") and mi.get("date"):
                    try:
                        ok = (TODAY - datetime.strptime(mi["date"][:10], "%Y-%m-%d").date()).days <= 45
                    except ValueError:
                        ok = False
                if ok:
                    row.update(value=mi.get("value") or "", signal=mi["signal"], date=mi["date"], why=mi.get("why") or "",
                               basis="research", src=mi.get("src") or x["src"])
                else:
                    row.update(value=None, signal=None, date=(mi or {}).get("date"), why=("研究數據超過 45 日，已過期" if mi else "自動數據源今次未能取得；亦未有研究數據" if x["auto"] else "沒有免費數據源；待每月研究更新填入"),
                               basis="none")
            rows.append(row)
        have = [r for r in rows if r["signal"]]
        maxw = sum(W[r["tier"]] for r in have)
        top = round(sum(W[r["tier"]] for r in have if r["signal"] == "r") / maxw * 10, 1) if maxw else None
        bot = round(sum(W[r["tier"]] for r in have if r["signal"] == "g") / maxw * 10, 1) if maxw else None
        t12r = sum(1 for r in have if r["tier"] in (1, 2) and r["signal"] == "r")
        t12g = sum(1 for r in have if r["tier"] in (1, 2) and r["signal"] == "g")
        lit = max(t12r, t12g)
        conf = "高" if lit >= 3 else "中" if lit == 2 else "低"
        phase = None
        if top is not None:
            if bot is not None and bot >= 6:
                phase = "capitulation／底部區"
            elif bot is not None and bot >= 4:
                phase = "底部區"
            elif top >= 6:
                phase = "頂部區"
            elif top >= 4.5:
                phase = "late-cycle"
            else:
                phase = "mid-cycle"
        total_w = sum(W[r["tier"]] for r in rows)
        enough = maxw >= 0.5 * total_w
        if not enough:
            phase = None
        markets.append({"code": code, "name": name, "top": top if enough else None, "bottom": bot if enough else None,
                        "top_partial": top, "bottom_partial": bot, "enough": enough, "conf": conf if enough else "低", "phase": phase,
                        "used": len(have), "total": len(rows), "used_w": maxw, "total_w": sum(W[r["tier"]] for r in rows), "indicators": rows})

    # ---- 系統性錨及三大擴散觸發 ----
    anchors = []
    for nm, src, fn in (("HY OAS", "FRED BAMLH0A0HYM2", hy_oas), ("2s10s", "FRED T10Y2Y", curve), ("聯儲流動性", "FRED WALCL・DFEDTARU", fed_liq)):
        r = safe(fn, nm)
        anchors.append({"name": nm, "src": src, "value": r[0] if r else None, "signal": r[1] if r else None, "date": r[2] if r else None, "why": r[3] if r else "沒有數據"})
    us_manual = manual.get("USA") or {}
    s5 = us_manual.get("S5TH（標普 500 高於 200 日線比例）") or {}
    anchors.append({"name": "美股廣度 S5TH", "src": s5.get("src") or "INDEX:S5TH", "value": s5.get("value"), "signal": s5.get("signal"), "date": s5.get("date"),
                    "why": s5.get("why") or "沒有免費數據源；待每月研究更新填入"})
    hy_d, hy_v = last("BAMLH0A0HYM2")
    md = us_manual.get("Margin debt 按年（FINRA）") or {}
    trig = [
        {"name": "HY OAS 穿 350bp", "lit": (hy_v is not None and hy_v >= 3.5), "value": f"{hy_v * 100:.0f}bp" if hy_v is not None else None, "date": hy_d},
        {"name": "S5TH 跌穿 50%", "lit": s5.get("num") is not None and s5.get("num") < 50, "value": s5.get("value"), "date": s5.get("date")},
        {"name": "美股孖展按年轉負", "lit": md.get("num") is not None and md.get("num") < 0, "value": md.get("value"), "date": md.get("date")},
    ]
    for t in trig:
        if t["value"] is None:
            t["lit"] = None

    # ---- 經濟周期四象限（美國）----
    m10 = mm.get("macro_10y") or {}
    lm = mm.get("latest_macro") or {}
    dates = m10.get("dates") or []

    def series_at(key, back):
        v = m10.get(key) or []
        return v[-1 - back] if len(v) > back else None

    g_sig, i_sig = [], []
    u_now = lm.get("unrate")
    u_arr = (m10.get("unrate") or [])[-13:]
    if u_now is not None and u_arr:
        u3 = sum(u_arr[-3:]) / 3
        umin = min(u_arr[:-1]) if len(u_arr) > 1 else u3
        d = u3 - umin
        g_sig.append({"name": "失業率（3 個月平均較 12 個月低位）", "value": f"{u3:.2f}%（{d:+.2f}pp）", "dir": -1 if d >= 0.3 else (1 if d <= 0.1 else 0), "date": lm.get("unrate_date")})
    pay = lm.get("payems_3m_avg_k")
    if pay is not None:
        g_sig.append({"name": "非農就業 3 個月平均", "value": f"{pay:.0f} 千", "dir": 1 if pay >= 150 else (-1 if pay < 50 else 0), "date": lm.get("payems_date")})
    gq = lm.get("gdp_qoq_ann")
    if gq is not None:
        g_sig.append({"name": "實質 GDP 按季年化", "value": f"{gq:.1f}%", "dir": 1 if gq >= 2.5 else (-1 if gq < 1.0 else 0), "date": lm.get("gdp_date")})
    for key, nm in (("core_cpi_yoy", "核心 CPI 按年（較 6 個月前）"), ("core_pce_yoy", "核心 PCE 按年（較 6 個月前）"), ("cpi_yoy", "整體 CPI 按年（較 6 個月前）")):
        v, v6 = series_at(key, 1), series_at(key, 7)
        if v is not None and v6 is not None:
            d = v - v6
            i_sig.append({"name": nm, "value": f"{v:.2f}%（{d:+.2f}pp）", "dir": 1 if d > 0.2 else (-1 if d < -0.2 else 0), "date": dates[-2] if len(dates) > 1 else None})
    gs = sum(x["dir"] for x in g_sig)
    is_ = sum(x["dir"] for x in i_sig)
    gup, iup = gs >= 0, is_ > 0
    QUAD = {(True, False): ("復甦", "增長向上、通脹回落：股票最受惠，債券中性，現金吸引力下降"),
            (True, True): ("過熱", "增長向上、通脹上升：商品及週期股受惠，長債受壓"),
            (False, True): ("滯脹", "增長放緩、通脹上升：現金及商品較佳，股債皆受壓"),
            (False, False): ("放緩／衰退", "增長放緩、通脹回落：長債及防守資產受惠，股票受壓")}
    qn, qd = QUAD[(gup, iup)]
    quadrant = {"name": qn, "desc": qd, "growth": {"score": gs, "signals": g_sig}, "inflation": {"score": is_, "signals": i_sig}}

    # 各經濟體（IMF 預測方向）
    imf = (eg.get("global") or {}).get("imf") or {}
    yrs = sorted(imf.get("years") or [])
    imf_reg = []
    if len(yrs) >= 2:
        y1, y2 = yrs[-2], yrs[-1]
        for code, d in (imf.get("data") or {}).items():
            g1, g2 = (d.get("gdp") or {}).get(str(y1)), (d.get("gdp") or {}).get(str(y2))
            c1, c2 = (d.get("cpi") or {}).get(str(y1)), (d.get("cpi") or {}).get(str(y2))
            if None in (g1, g2, c1, c2):
                continue
            q = QUAD[(g2 >= g1, c2 > c1)][0]
            imf_reg.append({"code": code, "gdp": [g1, g2], "cpi": [c1, c2], "years": [y1, y2], "quad": q})

    # ---- 配置傾斜 ----
    base = {"復甦": {"股票": 1, "債券": 0, "商品": 0, "現金": -1}, "過熱": {"股票": 0, "債券": -1, "商品": 1, "現金": 0},
            "滯脹": {"股票": -1, "債券": -1, "商品": 1, "現金": 1}, "放緩／衰退": {"股票": -1, "債券": 1, "商品": -1, "現金": 1}}[qn]
    tilt = {k: {"dir": v, "why": [f"經濟周期處於「{qn}」象限"]} for k, v in base.items()}
    us = next(m for m in markets if m["code"] == "USA")
    lit_n = sum(1 for t in trig if t["lit"])
    if us["top"] is not None and us["top"] >= 6:
        tilt["股票"]["dir"] -= 1
        tilt["股票"]["why"].append(f"美股頂部風險 {us['top']}/10")
    if lit_n >= 2:
        tilt["股票"]["dir"] -= 1
        tilt["現金"]["dir"] += 1
        tilt["股票"]["why"].append(f"三大擴散觸發已亮 {lit_n} 個")
    an = {a["name"]: a for a in anchors}
    if (an.get("HY OAS") or {}).get("signal") == "r":
        tilt["債券"]["why"].append("高收益債息差偏窄或走闊：信用債宜減、偏向國債")
    for m in markets:
        if m["bottom"] is not None and m["bottom"] >= 6:
            tilt["股票"]["why"].append(f"{m['name']}見底機會 {m['bottom']}/10，可分段增持該市場")
        if m["top"] is not None and m["top"] >= 6 and m["code"] != "USA":
            tilt["股票"]["why"].append(f"{m['name']}頂部風險 {m['top']}/10，宜減持該市場")
    for k in tilt:
        tilt[k]["dir"] = max(-2, min(2, tilt[k]["dir"]))

    out = {"generated_hkt": datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT"), "quadrant": quadrant, "imf_regimes": imf_reg,
           "anchors": anchors, "triggers": trig, "markets": markets, "tilts": [{"asset": k, **v} for k, v in tilt.items()],
           "manual_as_of": (manual.get("_as_of") if isinstance(manual, dict) else None)}
    json.dump(out, open(os.path.join(DATA, "regime.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"[REGIME] quadrant {qn} (g {gs}, i {is_}); " + "; ".join(f"{m['code']} top {m['top']} bot {m['bottom']} ({m['used']}/{m['total']})" for m in markets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
