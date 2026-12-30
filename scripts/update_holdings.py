#!/usr/bin/env python3
"""ETF 持股（穿透分析用）。

來源優先次序：
  1. 發行商官方完整持股：iShares（latest-holdings.csv）、SPDR（holdings-daily xlsx）、Invesco（holdings API）
  2. 其他 ETF：Yahoo Finance 頭 10 大持股（已存於 etf_profiles.json），標明覆蓋率

輸出：
  public/data/holdings/<代號>.json   {t, src, asof, n, cov, full, h:[[代號, 名稱, 權重%, 國家, 行業, 標準化鍵]]}
  public/data/holdings_index.json    {updated_hkt, funds:{代號:{src, asof, n, cov, full}}, stats}

每月更新一次（月底 ETF 庫更新時，或檔案超過 35 日／不存在時）。失敗不影響其他數據。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

HKT = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data")
OUT_DIR = os.path.join(DATA, "holdings")
INDEX = os.path.join(DATA, "holdings_index.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MAX_ROWS = 400
MAX_AGE_DAYS = 35

SUFFIX_COUNTRY = {"HK": "香港", "SS": "中國", "SZ": "中國", "TW": "台灣", "TWO": "台灣", "KS": "韓國", "KQ": "韓國", "T": "日本",
                  "L": "英國", "PA": "法國", "DE": "德國", "F": "德國", "AS": "荷蘭", "SW": "瑞士", "TO": "加拿大", "AX": "澳洲",
                  "NS": "印度", "BO": "印度", "SA": "巴西", "MC": "西班牙", "MI": "意大利", "ST": "瑞典", "CO": "丹麥", "HE": "芬蘭",
                  "OL": "挪威", "SI": "新加坡", "JK": "印尼", "BK": "泰國", "KL": "馬來西亞", "MX": "墨西哥", "JO": "南非"}
COUNTRY_ZH = {"United States": "美國", "China": "中國", "Hong Kong": "香港", "Taiwan": "台灣", "Korea (South)": "韓國", "Japan": "日本",
              "United Kingdom": "英國", "France": "法國", "Germany": "德國", "Netherlands": "荷蘭", "Switzerland": "瑞士", "Canada": "加拿大",
              "Australia": "澳洲", "India": "印度", "Brazil": "巴西", "Spain": "西班牙", "Italy": "意大利", "Sweden": "瑞典", "Denmark": "丹麥",
              "Finland": "芬蘭", "Norway": "挪威", "Singapore": "新加坡", "Indonesia": "印尼", "Thailand": "泰國", "Malaysia": "馬來西亞",
              "Mexico": "墨西哥", "South Africa": "南非", "Ireland": "愛爾蘭", "Israel": "以色列", "Belgium": "比利時", "Saudi Arabia": "沙特阿拉伯",
              "United Arab Emirates": "阿聯酋", "Poland": "波蘭", "Chile": "智利", "Philippines": "菲律賓", "Turkey": "土耳其", "Austria": "奧地利",
              "Portugal": "葡萄牙", "New Zealand": "新西蘭", "Kuwait": "科威特", "Qatar": "卡塔爾", "Greece": "希臘", "Peru": "秘魯",
              "Colombia": "哥倫比亞", "Luxembourg": "盧森堡", "Macau": "澳門", "Argentina": "阿根廷", "Bermuda": "百慕達", "Cayman Islands": "開曼群島"}
SECTOR_ZH = {"Information Technology": "資訊科技", "Communication": "通訊服務", "Communication Services": "通訊服務",
             "Consumer Discretionary": "非必需消費", "Consumer Staples": "必需消費", "Financials": "金融", "Health Care": "醫療保健",
             "Industrials": "工業", "Energy": "能源", "Utilities": "公用事業", "Real Estate": "地產", "Materials": "原材料"}


def norm_key(sym: str) -> str:
    """標準化股票代號：去交易所後綴、數字代號去前導零（0700.HK→700、00939→939、005930.KS→5930）。"""
    s = str(sym or "").strip().upper()
    if not s or s in ("-", "--"):
        return ""
    s = s.split(" ")[0]
    if "." in s and s.rsplit(".", 1)[1] in SUFFIX_COUNTRY:
        base = s.rsplit(".", 1)[0]
    else:
        base = s.replace(".", "").replace("-", "").replace("/", "")
    if base.isdigit():
        base = base.lstrip("0") or "0"
    return base


def curl(url: str, timeout: int = 60, binary: bool = False, retries: int = 2, headers: Optional[List[str]] = None) -> Any:
    last = None
    for i in range(retries + 1):
        try:
            hdr = sum((["-H", h] for h in (headers or [])), [])
            r = subprocess.run(["curl", "-sSL", "--compressed", "-A", UA, *hdr, "--max-time", str(timeout), "-w", "\n%{http_code}", url],
                               capture_output=True, timeout=timeout + 15)
            body, _, code = r.stdout.rpartition(b"\n")
            if code.strip() == b"200" and body:
                return body if binary else body.decode("utf-8", "replace")
            last = f"HTTP {code.decode().strip()}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(last or "fetch failed")


def fnum(x: Any) -> Optional[float]:
    try:
        return float(str(x).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
def ishares_pages() -> Dict[str, str]:
    raw = curl("https://www.ishares.com/us/product-screener/product-screener-v3.1.jsn?dcrPath=/templatedata/config/"
               "product-screener-v3/data/en/us-ishares/ishares-product-screener-backend-config&siteEntryPassthrough=true", timeout=90)
    out = {}
    for rec in json.loads(raw).values():
        if isinstance(rec, dict) and rec.get("productPageUrl") and rec.get("localExchangeTicker"):
            out[str(rec["localExchangeTicker"]).strip().upper()] = rec["productPageUrl"]
    return out


def fetch_ishares(page: str) -> Dict[str, Any]:
    raw = curl(f"https://www.ishares.com{page}/latest-holdings.csv")
    lines = raw.splitlines()
    asof = None
    hdr = None
    for i, ln in enumerate(lines[:20]):
        if ln.startswith("Fund Holdings as of"):
            m = re.search(r'"([^"]+)"', ln)
            if m:
                try:
                    asof = datetime.strptime(m.group(1), "%b %d, %Y").strftime("%Y-%m-%d")
                except ValueError:
                    asof = None
        if ln.startswith("Ticker,"):
            hdr = i
            break
    if hdr is None:
        raise RuntimeError("no header")
    rows = []
    for r in csv.DictReader(io.StringIO("\n".join(lines[hdr:]))):
        w = fnum(r.get("Market Weight") or r.get("Weight (%)"))
        if w is None or not r.get("Name"):
            continue
        if (r.get("Asset Class") or "").lower() in ("cash", "money market", "futures", "cash collateral and margins", "fx"):
            continue
        rows.append({"s": (r.get("Ticker") or "").strip(), "n": r["Name"].strip(), "w": w,
                     "c": COUNTRY_ZH.get((r.get("Location") or "").strip(), (r.get("Location") or "").strip() or None),
                     "sec": SECTOR_ZH.get((r.get("Sector") or "").strip()), "ac": (r.get("Asset Class") or "").strip()})
    return {"rows": rows, "asof": asof, "src": "iShares 官網完整持股"}


def fetch_spdr(t: str) -> Dict[str, Any]:
    from openpyxl import load_workbook  # 延遲載入
    b = curl(f"https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{t.lower()}.xlsx", binary=True)
    ws = load_workbook(io.BytesIO(b), read_only=True, data_only=True).active
    asof, hdr, rows = None, None, []
    for row in ws.iter_rows(values_only=True):
        cells = [c for c in row]
        if hdr is None:
            if cells and isinstance(cells[0], str) and cells[0].startswith("Holdings:"):
                m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", str(cells[1] or ""))
                if m:
                    asof = datetime.strptime(m.group(1), "%d-%b-%Y").strftime("%Y-%m-%d")
            if cells and cells[0] == "Name" and "Weight" in cells:
                hdr = {str(c): i for i, c in enumerate(cells) if c}
            continue
        if not cells or not cells[0]:
            continue
        w = fnum(cells[hdr["Weight"]])
        if w is None:
            continue
        name = str(cells[0]).strip()
        if name.upper().startswith(("CASH", "US DOLLAR", "SSI US GOV MONEY", "STATE STREET INST")):
            continue
        sec = cells[hdr["Sector"]] if "Sector" in hdr else None
        rows.append({"s": str(cells[hdr.get("Ticker", 1)] or "").strip(), "n": name, "w": w, "c": None,
                     "sec": SECTOR_ZH.get(str(sec).strip()) if sec and sec != "-" else None, "ac": ""})
    return {"rows": rows, "asof": asof, "src": "SPDR 官網完整持股"}


def fetch_invesco(t: str) -> Dict[str, Any]:
    raw = curl(f"https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/{t}/holdings/fund?idType=ticker&interval=monthly&productType=ETF",
               headers=["Accept: application/json, text/plain, */*", "Origin: https://www.invesco.com", "Referer: https://www.invesco.com/"])
    raw = raw[raw.index("{"): raw.rindex("}") + 1]
    j = json.loads(raw)
    rows = []
    for h in j.get("holdings") or []:
        w = fnum(h.get("percentageOfTotalNetAssets"))
        if w is None:
            continue
        if (h.get("securityTypeCode") or "").upper() in ("CASH", "MMF"):
            continue
        rows.append({"s": (h.get("ticker") or "").strip(), "n": (h.get("issuerName") or "").strip(), "w": w, "c": None, "sec": None,
                     "ac": h.get("securityTypeName") or ""})
    return {"rows": rows, "asof": j.get("effectiveBusinessDate") or j.get("effectiveDate"), "src": "Invesco 官網完整持股"}


# ---------------------------------------------------------------------------
def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    uni = json.load(open(os.path.join(ROOT, "scripts", "etf_universe.json"), encoding="utf-8"))["etfs"]
    prof = json.load(open(os.path.join(DATA, "etf_profiles.json"), encoding="utf-8")).get("profiles", {})
    try:
        idx = json.load(open(INDEX, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        idx = {"funds": {}}
    force = os.environ.get("HOLDINGS_FORCE") == "1"
    today = datetime.now(HKT).date()

    def fresh(t: str) -> bool:
        f = idx.get("funds", {}).get(t) or {}
        if not f.get("fetched") or not os.path.exists(os.path.join(OUT_DIR, f"{t.replace('/', '_')}.json")):
            return False
        return (today - datetime.strptime(f["fetched"], "%Y-%m-%d").date()).days < MAX_AGE_DAYS

    fam0 = {u["t"]: (prof.get(u["t"], {}).get("family") or "") for u in uni}
    bondish = lambda t: ((prof.get(t, {}).get("alloc") or {}).get("bond") or 0) >= 50  # noqa: E731
    issuer = lambda u: (not u["t"].endswith(".HK") and u.get("cat") not in ("ust_cash", "commodity") and not bondish(u["t"])  # noqa: E731
                        and any(k in fam0[u["t"]] for k in ("iShares", "State Street", "SPDR", "Invesco")))
    # 發行商有完整持股、但現存只有 Yahoo 頭 10 大的基金：每日重試（只限該批）
    need = [u["t"] for u in uni if force or not fresh(u["t"]) or (issuer(u) and not (idx.get("funds", {}).get(u["t"]) or {}).get("full"))]
    print(f"[HOLD] funds needing refresh: {len(need)}")
    if not need:
        return 0
    ish: Dict[str, str] = {}
    try:
        ish = ishares_pages()
        print(f"[HOLD] iShares pages: {len(ish)}")
    except Exception as e:  # noqa: BLE001
        print(f"  [HOLD] iShares screener failed: {e}", file=sys.stderr)

    fam = {u["t"]: (prof.get(u["t"], {}).get("family") or "") for u in uni}
    raw: Dict[str, Dict[str, Any]] = {}
    n_ok = {"iShares": 0, "SPDR": 0, "Invesco": 0}
    for u in uni:
        t = u["t"]
        if t.endswith(".HK") or t not in need or u.get("cat") in ("ust_cash", "commodity") or bondish(t):
            continue
        try:
            if t in ish:
                raw[t] = fetch_ishares(ish[t]); n_ok["iShares"] += 1
            elif "State Street" in fam[t] or "SPDR" in fam[t]:
                raw[t] = fetch_spdr(t); n_ok["SPDR"] += 1
            elif "Invesco" in fam[t]:
                raw[t] = fetch_invesco(t); n_ok["Invesco"] += 1
            else:
                continue
            time.sleep(0.4)
        except Exception as e:  # noqa: BLE001
            print(f"  [HOLD] {t}: {e}", file=sys.stderr)
    print(f"[HOLD] full holdings fetched: {n_ok}")

    # 由官方完整持股建立「代號 → 國家／行業」對照，套用於其他來源的持股
    cmap: Dict[str, str] = {}
    smap: Dict[str, str] = {}
    for d in raw.values():
        for r in d["rows"]:
            k = norm_key(r["s"])
            if not k:
                continue
            if r.get("c") and k not in cmap:
                cmap[k] = r["c"]
            if r.get("sec") and k not in smap:
                smap[k] = r["sec"]
    # 保留舊檔已建立的對照（月內未重新下載的基金）
    for fn in os.listdir(OUT_DIR):
        try:
            x = json.load(open(os.path.join(OUT_DIR, fn), encoding="utf-8"))
            for h in x.get("h") or []:
                if h[5] and h[3] and h[5] not in cmap:
                    cmap[h[5]] = h[3]
                if h[5] and h[4] and h[5] not in smap:
                    smap[h[5]] = h[4]
        except Exception:  # noqa: BLE001
            continue

    def country_of(sym: str, k: str) -> Optional[str]:
        s = str(sym or "").upper()
        if "." in s:
            suf = s.rsplit(".", 1)[1]
            if suf in SUFFIX_COUNTRY:
                return SUFFIX_COUNTRY[suf]
        return cmap.get(k)

    funds = idx.get("funds", {})
    written = 0
    for u in uni:
        t = u["t"]
        if t in raw:
            d = raw[t]
            rows = sorted(d["rows"], key=lambda r: -r["w"])
            full = True
            src, asof = d["src"], d["asof"]
        else:
            if t not in need:
                continue
            ph = prof.get(t, {}).get("holdings") or []
            if not ph:
                continue
            rows = [{"s": h.get("s") or "", "n": h.get("n") or "", "w": float(h.get("w") or 0), "c": None, "sec": None} for h in ph]
            full = False
            src, asof = "Yahoo Finance 頭 10 大持股", None
        cov = round(sum(r["w"] for r in rows), 2)
        out_rows = []
        for r in rows[:MAX_ROWS]:
            k = norm_key(r["s"]) or re.sub(r"[^A-Z0-9]", "", (r["n"] or "").upper())[:24]
            out_rows.append([r["s"], r["n"], round(r["w"], 4), r.get("c") or country_of(r["s"], k), r.get("sec") or smap.get(k), k])
        rec = {"t": t, "src": src, "asof": asof, "n": len(rows), "cov": cov, "full": full, "h": out_rows}
        with open(os.path.join(OUT_DIR, f"{t.replace('/', '_')}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, separators=(",", ":"))
        funds[t] = {"src": src, "asof": asof, "n": len(rows), "cov": cov, "full": full, "fetched": today.isoformat()}
        written += 1
    stats = {"full": sum(1 for v in funds.values() if v.get("full")), "top10": sum(1 for v in funds.values() if not v.get("full")),
             "none": sum(1 for u in uni if u["t"] not in funds)}
    json.dump({"updated_hkt": datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT"), "funds": funds, "stats": stats},
              open(INDEX, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"[HOLD] written {written} files; coverage {stats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
