#!/usr/bin/env python3
"""
每月 ETF 庫更新（scripts/etf_universe.json；每月最後一日香港時間上午 9 時執行）

1. 發掘新 ETF
   - 美股：Yahoo Finance lookup（按熱度排序的 ETF 清單 + 主題關鍵字），只取美國交易所、無後綴代號
   - 港股：掃描港股 ETF 代號區間（2800-2849、3000-3199、3400-3599）及槓桿反向產品（7200-7799）
2. 篩選：槓桿／反向、單一股票、期權收益、緩衝型及波動率產品歸入「槓桿/反向/結構性」類別（另設名額）；
   新上市（15 個月內）且流動性足夠（美股 20 日均成交額 ≥ US$3M；港股 ≥ US$0.2M），
   或已上市但成交額大（美股 ≥ US$25M、港股 ≥ US$2M）而 ETF 庫未收錄
3. 按英文名稱關鍵字自動分類（類別／子類別／配置部分）；無法可靠分類的（如一般債券基金）只記錄、不加入
4. 移除超過 45 日沒有成交（已除牌）的 ETF
5. 結果寫回 etf_universe.json，並在 "refresh" 記錄本次新增／移除／待人工分類名單

用法：python3 scripts/discover_etfs.py [--dry-run]
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNIVERSE_PATH = os.path.join(ROOT, "scripts", "etf_universe.json")
HKT = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
US_EXCH = {"PCX", "NGM", "NMS", "NYQ", "BTS", "ASE", "NCM", "NAS", "NYS", "CXI"}
HKD_PER_USD = 7.8
MAX_NEW_US = 20       # 每月最多納入新上市美股 ETF
MAX_NEW_HK = 10       # 每月最多納入新上市港股 ETF
MAX_ESTABLISHED = 10  # 每月最多補入已上市但未收錄的大型 ETF
MAX_STRUCT_US = 15    # 每月最多納入美股槓桿/反向/結構性產品
MAX_STRUCT_HK = 10    # 每月最多納入港股槓桿及反向產品

KEYWORDS = [
    "ETF", "semiconductor", "memory", "artificial intelligence", "AI", "robotics", "humanoid", "data center",
    "power", "nuclear", "uranium", "cybersecurity", "software", "cloud", "quantum", "defense", "aerospace", "space",
    "infrastructure", "bitcoin", "ethereum", "crypto", "gold", "silver", "copper", "rare earth", "oil", "energy",
    "biotech", "healthcare", "obesity", "bank", "financial", "homebuilders", "consumer", "travel", "covered call",
    "premium income", "dividend", "treasury", "t-bill", "japan", "india", "korea", "taiwan", "china", "europe",
    "emerging", "latin america", "vietnam", "saudi", "nasdaq 100", "S&P 500", "equal weight", "momentum", "small cap",
]

# 槓桿／反向、單一股票、期權收益、緩衝型等結構性產品：獨立歸入「槓桿/反向/結構性」類別
STRUCT_LEV = re.compile(r"(\d(?:\.\d+)?)\s*x\b|ultrapro|ultrashort|\bultra\b|\bbull\b|\bbear\b|inverse|leverag|daily target|\bdaily\b.*\b(long|short)\b", re.I)
STRUCT_INCOME = re.compile(r"option income strategy|weeklypay|yieldmax|\bincome blast\b", re.I)
STRUCT_BUFFER = re.compile(r"buffer|defined (outcome|protection|wealth)|target outcome|\bfloor\b|hedged equity|autocall|max(imum)? protection|accelerat", re.I)
STRUCT_VOL = re.compile(r"\bvix\b|volatility", re.I)
INDEX_WORDS = re.compile(r"s&p|nasdaq|qqq|dow|russell|small cap|semiconductor|technology|financial|biotech|health|energy|oil|gas|gold|silver|miners|"
                         r"real estate|treasury|bond|china|ftse|csi|hang seng|nikkei|kospi|bitcoin|ether|crypto|index|sector|msci|emerging|chinext|"
                         r"natural gas|crude|copper|homebuild|regional bank|aerospace|retail|transport|utilities|industrial", re.I)
SHORTISH = re.compile(r"\bbear\b|\bshort\b|inverse|-\d", re.I)


def classify_structured(name: str):
    n = re.sub(r"ultra[- ]short(-term)?(?! (s&p|qqq|dow|russell|20))", "", name.lower())
    if STRUCT_VOL.search(n):
        return "波動率", None
    if STRUCT_INCOME.search(n):
        return "單一股票期權收益", None
    if STRUCT_BUFFER.search(n):
        return "緩衝/界定回報", None
    if STRUCT_LEV.search(n) or re.search(r"\bshort (s&p|qqq|dow|russell|msci|bitcoin|ether|20\+|7-10|high yield|ftse|financ|real estate)", n):
        m = re.search(r"(\d(?:\.\d+)?)\s*x\b", n)
        lev = float(m.group(1)) if m else (3.0 if "ultrapro" in n else 2.0 if ("ultra" in n or "ultrashort" in n) else 1.0)
        if SHORTISH.search(n) or "ultrashort" in n:
            lev = -abs(lev)
        if re.search(r"treasury|bond|gold|silver|oil|crude|gas|bitcoin|ether|crypto|commodit", n) and not re.search(r"miners", n):
            sub = "債券/商品/加密槓桿"
        elif INDEX_WORDS.search(n):
            sub = "指數槓桿/反向"
        else:
            sub = "單一股票槓桿/反向"
        return sub, (int(lev) if lev == int(lev) else lev)
    return None


# (正則, 類別, 子類別, 配置部分)；由上而下，第一個符合即用
RULES_US = [
    (r"money market|\bt-?bills?\b|0-3 month|0-1 year|ultra short treasury|treasury bill", "ust_cash", "現金/T-Bill", "cash"),
    (r"\btips\b|inflation.?protected|inflation.?linked", "ust_cash", "通脹掛鈎 TIPS", "ig_bond"),
    (r"treasury.*(20\+|25\+|10\+|long)|long.?term treasury", "ust_cash", "長債 10年+", "long_ust"),
    (r"treasury.*1-3|short.?term treasury|2 year treasury", "ust_cash", "短債 1-3年", "ig_bond"),
    (r"treasury|u\.s\. government bond", "ust_cash", "中債 3-10年", "ig_bond"),
    (r"bond|credit|loan|\bclo\b|municipal|muni\b|aggregate|corporate|fixed income|mortgage|securitized", None, None, None),
    (r"all weather|risk parity", "multi_asset", "全天候/風險平價", "us_eq"),
    (r"return stacked|efficient core|efficient gold", "multi_asset", "回報疊加", "us_eq"),
    (r"managed futures|global macro|trend following", "multi_asset", "管理期貨/宏觀", "us_eq"),
    (r"tail risk|market neutral|anti-beta|merger arbitrage|hedge multi|black ?swan", "multi_asset", "對沖/尾部保護", "us_eq"),
    (r"\d0/\d0 .*allocation|balanced allocation|moderate allocation|conservative allocation|aggressive allocation|multi-asset", "multi_asset", "股債平衡", "us_eq"),
    (r"covered call|premium income|option income|buy.?write|enhanced income|equity premium", "covered_call", None, None),
    (r"\bmlp\b|midstream|pipeline", "theme", "能源", "us_eq"),
    (r"memory|\bdram\b|\bhbm\b|storage chip", "theme", "存儲/HBM", "us_tech"),
    (r"semiconductor|\bchips?\b|quantum", "theme", "半導體/AI", "us_tech"),
    (r"artificial intelligence|\bai\b|generative|machine learning", "theme", "半導體/AI", "us_tech"),
    (r"robot|humanoid|automation|autonomous|physical ai", "theme", "機械人/自動化", "us_tech"),
    (r"data cent|electrif|\bgrid\b|\bpower\b|utilit", "theme", "數據中心/電力", "us_eq"),
    (r"nuclear|uranium|clean energy|solar|\bwind\b|hydrogen|renewable", "theme", "能源轉型/核能", "us_eq"),
    (r"cyber|software|cloud|saas", "theme", "軟件/雲端/網絡安全", "us_tech"),
    (r"internet|fintech|e-?commerce|digital pay|social media", "theme", "互聯網/金融科技", "us_tech"),
    (r"bitcoin|ether|crypto|blockchain|solana|\bxrp\b|digital asset", "theme", "虛擬資產", "gold"),
    (r"defen[cs]e|aerospace|\bspace\b|drone|infrastructure|industrial|reshor|manufactur", "theme", "國防/基建", "us_eq"),
    (r"(gold|silver|copper|lithium|metal|rare earth|uranium) min|mining|miners|rare earth|strategic metal", "theme", "資源股", "intl_eq"),
    (r"\bgold\b", "commodity", "黃金", "gold"),
    (r"silver|platinum|palladium|precious", "commodity", "貴金屬", "gold"),
    (r"oil|natural gas|energy|\bmlp\b|midstream", "theme", "能源", "us_eq"),
    (r"biotech|health|pharma|medical|genom|obesity|glp-?1|life science", "theme", "醫療/生科", "us_eq"),
    (r"\bbank|financial|insurance|broker|capital markets", "theme", "金融", "us_eq"),
    (r"\breit|real estate", "dividend_income", "REITs", "reits"),
    (r"homebuild|housing|construction", "theme", "地產/建築", "us_eq"),
    (r"transport|airline|shipping|logistics", "theme", "運輸/旅遊", "us_eq"),
    (r"consumer|retail|travel|leisure|gaming|esports|sports|luxury|restaurant", "theme", "消費/零售", "us_eq"),
    (r"dividend growth|dividend appreciation|dividend achievers", "dividend_income", "股息增長", "us_eq"),
    (r"dividend|high yield|shareholder yield", "dividend_income", "股息股", "us_eq"),
    (r"japan", "region", "日本", "intl_eq"), (r"india", "region", "印度", "intl_eq"),
    (r"korea", "region", "南韓", "intl_eq"), (r"taiwan", "region", "台灣", "intl_eq"),
    (r"china|chinese|hong kong", "region", "中國", "intl_eq"), (r"europe|euro|germany|\buk\b|united kingdom", "region", "歐洲", "intl_eq"),
    (r"emerging", "region", "新興市場", "intl_eq"), (r"brazil|latin|mexico", "region", "拉美", "intl_eq"),
    (r"asean|vietnam|indonesia|singapore|thailand|malaysia|philippin", "region", "東盟", "intl_eq"),
    (r"saudi|middle east|israel|gulf", "region", "中東", "intl_eq"),
    (r"developed|eafe|international|ex-us|world ex", "region", "已發展市場", "intl_eq"),
    (r"momentum|high beta", "broad", "動量因子", "us_eq"),
    (r"min(imum)? vol|low vol", "broad", "低波動因子", "us_eq"),
    (r"quality|wide moat|garp", "broad", "質素因子", "us_eq"),
    (r"\bvalue\b|cash cows", "broad", "價值因子", "us_eq"),
    (r"multifactor|multi-factor|equal weight|size factor", "broad", "多因子/等權", "us_eq"),
    (r"nasdaq|growth|technology|tech\b", "broad", "美國/全球大盤", "us_tech"),
    (r"s&p 500|total (stock )?market|russell|large.?cap|mid.?cap|small.?cap|equal weight|momentum|quality|value|world|global|all.?country|core equity", "broad", "美國/全球大盤", "us_eq"),
]

RULES_HK = [
    (r"money market|cash|t-?bill|treasury bill", "ust_cash", "貨幣市場", "cash"),
    (r"treasury", "ust_cash", "中債 3-10年", "ig_bond"),
    (r"bond|credit|fixed income|government", None, None, None),
    (r"covered call|premium|option", "covered_call", "港股類", "intl_eq"),
    (r"bitcoin|ether|crypto|solana|digital asset", "theme", "虛擬資產", "gold"),
    (r"\bgold\b", "commodity", "黃金", "gold"),
    (r"silver|precious", "commodity", "貴金屬", "gold"),
    (r"memory|semicon|chip", "theme", "半導體/AI", "intl_eq"),
    (r"optical|pcb|5g|communication", "theme", "光通訊/PCB", "intl_eq"),
    (r"robot|humanoid|automation", "theme", "機械人/自動化", "intl_eq"),
    (r"hang seng tech|hstech|star ?50|chinext|sci-?tech|china.*(tech|innovation|internet|cloud|\bai\b)|\bai\b|artificial", "theme", "中國科技", "intl_eq"),
    (r"biotech|health|pharma|medical|innovative drug", "theme", "醫療/生科", "intl_eq"),
    (r"\bev\b|electric vehicle|new energy|clean energy|solar|photovoltaic|battery", "theme", "能源轉型/核能", "intl_eq"),
    (r"consum|liquor|baijiu", "theme", "消費/零售", "intl_eq"),
    (r"dividend|high yield|income", "dividend_income", "港股高息", "intl_eq"),
    (r"\breit", "dividend_income", "REITs", "reits"),
    (r"japan", "region", "日本", "intl_eq"), (r"india", "region", "印度", "intl_eq"),
    (r"korea|kospi", "region", "南韓", "intl_eq"), (r"taiwan", "region", "台灣", "intl_eq"),
    (r"saudi|middle east|gulf", "region", "中東", "intl_eq"), (r"asean|vietnam|indonesia|singapore", "region", "東盟", "intl_eq"),
    (r"europe|germany", "region", "歐洲", "intl_eq"),
    (r"nasdaq|s&p ?500|us |u\.s\.|america", "broad", "美國/全球大盤", "us_tech"),
    (r"hang seng|hsi|csi ?300|csi ?500|a50|msci china|ftse china|china", "broad", "港股/A股/美股大盤", "intl_eq"),
]


def fetch(url: str) -> str:
    for k in range(4):
        r = subprocess.run(["curl", "-s", "--max-time", "20", "-A", UA, url], capture_output=True, text=True).stdout
        if "Too Many Requests" in r or not r.strip():
            time.sleep(20 * (k + 1))
            continue
        return r
    return ""


def lookup(query: str, start: int = 0, count: int = 250):
    url = ("https://query1.finance.yahoo.com/v1/finance/lookup?formatted=false&type=etf"
           f"&query={urllib.parse.quote(query)}"
           f"&count={count}&start={start}")
    try:
        return json.loads(fetch(url))["finance"]["result"][0]["documents"]
    except Exception:  # noqa: BLE001
        return []


def chart_meta(sym: str):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"
    try:
        res = json.loads(fetch(url))["chart"]["result"][0]
    except Exception:  # noqa: BLE001
        return None
    m = res.get("meta", {})
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    c, v = q.get("close") or [], q.get("volume") or []
    pairs = [(a, b) for a, b in zip(c[-20:], v[-20:]) if a and b is not None]
    adv = sum(a * b for a, b in pairs) / len(pairs) if pairs else 0.0
    if m.get("currency") == "HKD":
        adv /= HKD_PER_USD
    return {
        "name": m.get("longName") or m.get("shortName") or "",
        "type": m.get("instrumentType"),
        "ccy": m.get("currency"),
        "first": m.get("firstTradeDate"),
        "last": m.get("regularMarketTime"),
        "adv_usd": adv,
    }


def classify(name: str, rules, market: str):
    n = name.lower()
    for pat, cat, sub, sleeve in rules:
        if re.search(pat, n):
            if cat is None:
                return None
            if cat == "covered_call" and sub is None:
                if re.search(r"nasdaq|100|tech", n):
                    sub, sleeve = "納指100類", "us_tech"
                elif re.search(r"s&p ?500|\b500\b", n):
                    sub, sleeve = "標普500類", "us_eq"
                else:
                    sub, sleeve = "美股類", "us_eq"
            if market == "HK" and cat == "theme" and sleeve == "us_tech":
                sleeve = "intl_eq"
            return cat, sub, sleeve
    return None


def short_name(name: str) -> str:
    n = re.sub(r"\s+(ETF|Fund|Trust|Index Fund|UCITS)\b.*$", "", name.strip(), flags=re.I)
    return n[:48] or name[:48]


def main():
    dry = "--dry-run" in sys.argv
    uni = json.load(open(UNIVERSE_PATH, encoding="utf-8"))
    have = {e["t"] for e in uni["etfs"]}
    now = datetime.now(HKT)
    now_ts = now.timestamp()

    # ---- 1. 候選名單 ----
    cands = {}
    for start in range(0, 3000, 250):
        for d in lookup("ETF", start):
            s = d.get("symbol", "")
            if d.get("exchange") in US_EXCH and re.fullmatch(r"[A-Z]{2,5}", s):
                cands.setdefault(s, "US")
            elif s.endswith(".HK"):
                cands.setdefault(s, "HK")
        time.sleep(0.5)
    for kw in KEYWORDS[1:]:
        for d in lookup(kw, 0):
            s = d.get("symbol", "")
            if d.get("exchange") in US_EXCH and re.fullmatch(r"[A-Z]{2,5}", s):
                cands.setdefault(s, "US")
            elif s.endswith(".HK"):
                cands.setdefault(s, "HK")
        time.sleep(0.4)
    for c in list(range(2800, 2850)) + list(range(3000, 3200)) + list(range(3400, 3600)) + list(range(7200, 7800)):
        cands.setdefault(f"{c:04d}.HK", "HK")
    new = [s for s in cands if s not in have]
    print(f"[DISCOVER] {len(cands)} candidates, {len(new)} not in universe")

    # ---- 2. 篩選及分類 ----
    added, review, structs = [], [], []

    def item_inc(m):
        return datetime.fromtimestamp(m["first"], HKT).strftime("%Y-%m") if m["first"] else None

    for s in new:
        m = chart_meta(s)
        time.sleep(0.25)
        if not m or m["type"] != "ETF" or not m["last"] or now_ts - m["last"] > 10 * 86400:
            continue
        mkt = cands[s]
        name = m["name"]
        st = classify_structured(name)
        age_m = (now_ts - m["first"]) / (30.44 * 86400) if m["first"] else 999
        adv = m["adv_usd"]
        if mkt == "US":
            ok = (age_m <= 15 and adv >= 3e6) or adv >= 25e6
        else:
            ok = (age_m <= 15 and adv >= 0.2e6) or adv >= 2e6
        if not ok:
            continue
        if st:
            sub_s, lev = st
            e = {"t": s, "m": mkt, "cat": "structured", "sub": sub_s, "zh": short_name(name),
                 "sleeve": "us_tech" if re.search(r"nasdaq|qqq|semicon|tech", name, re.I) else ("intl_eq" if mkt == "HK" else "us_eq"),
                 "auto": True, "added": now.strftime("%Y-%m-%d"), "inception": item_inc(m)}
            if lev is not None:
                e["lev"] = lev
            structs.append((e, adv, age_m <= 15))
            continue
        cls = classify(name, RULES_US if mkt == "US" else RULES_HK, mkt)
        item = {"t": s, "name": name, "adv_usd": round(adv), "inception": datetime.fromtimestamp(m["first"], HKT).strftime("%Y-%m") if m["first"] else None}
        if not cls:
            review.append(item)
            continue
        cat, sub, sleeve = cls
        added.append(({"t": s, "m": mkt, "cat": cat, "sub": sub, "zh": short_name(name), "sleeve": sleeve,
                       "auto": True, "added": now.strftime("%Y-%m-%d"), "inception": item["inception"]}, adv, age_m <= 15))
    # 新上市優先（按成交額排序），再補少量已上市大型 ETF
    fresh = sorted([x for x in added if x[2]], key=lambda x: -x[1])
    estab = sorted([x for x in added if not x[2]], key=lambda x: -x[1])
    f_us = [x for x in fresh if x[0]["m"] == "US"]
    f_hk = [x for x in fresh if x[0]["m"] == "HK"]
    overflow = [{"t": e["t"], "name": e["zh"], "adv_usd": round(a)} for e, a, _ in f_us[MAX_NEW_US:] + f_hk[MAX_NEW_HK:] + estab[MAX_ESTABLISHED:]]
    print(f"[DISCOVER] new listings passing filters: {[(e['t'], e['zh'], round(a / 1e6, 1)) for e, a, _ in fresh]}")
    s_us = sorted([x for x in structs if x[0]["m"] == "US"], key=lambda x: (not x[2], -x[1]))
    s_hk = sorted([x for x in structs if x[0]["m"] == "HK"], key=lambda x: (not x[2], -x[1]))
    added = [e for e, _, _ in f_us[:MAX_NEW_US] + f_hk[:MAX_NEW_HK] + estab[:MAX_ESTABLISHED] + s_us[:MAX_STRUCT_US] + s_hk[:MAX_STRUCT_HK]]
    for e in added:
        e.pop("inception", None)

    # ---- 3. 已除牌 ----
    removed = []
    keep = []
    for e in uni["etfs"]:
        m = chart_meta(e["t"])
        time.sleep(0.2)
        if m is None or (m["last"] and now_ts - m["last"] > 45 * 86400):
            if m is None:
                # 抓取失敗不等於除牌：再試一次，仍失敗才記錄但保留
                m = chart_meta(e["t"])
                if m is None:
                    keep.append(e)
                    continue
            removed.append({"t": e["t"], "name": e.get("zh")})
            continue
        keep.append(e)

    uni["etfs"] = keep + added
    uni["refresh"] = {
        "date": now.strftime("%Y-%m-%d"),
        "added": [{"t": e["t"], "name": e["zh"], "cat": e["cat"], "sub": e["sub"]} for e in added],
        "removed": removed,
        "review": review[:40] + overflow[:20],
        "total": len(uni["etfs"]),
    }
    print(f"[DISCOVER] added {len(added)}: {[e['t'] for e in added]}")
    print(f"[DISCOVER] removed {len(removed)}: {[e['t'] for e in removed]}")
    print(f"[DISCOVER] needs manual classification {len(review)}: {[r['t'] for r in review][:40]}")
    if not dry:
        with open(UNIVERSE_PATH, "w", encoding="utf-8") as f:
            json.dump(uni, f, ensure_ascii=False, indent=0)
        print(f"[DISCOVER] wrote {UNIVERSE_PATH} ({len(uni['etfs'])} ETFs)")


if __name__ == "__main__":
    main()
