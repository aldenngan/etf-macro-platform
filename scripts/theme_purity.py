#!/usr/bin/env python3
"""主題純度：每隻主題 ETF 的持股中，屬於該主題核心股名單（global_outlook.json → theme_universe）的權重合計。

只計已批核的名單（theme_universe.status == "approved"）。輸出 public/data/theme_purity.json：
  {as_of, status, groups: {細分主題: {ETF: {p: 純度%, full: 是否完整持股, cov: 持股覆蓋%, hits: [頭 5 隻命中股票]}}}}
完整持股 → 實際純度；只有頭 10 大持股 → 純度下限（至少）。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update_holdings import norm_key  # noqa: E402

HKT = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data")


def main() -> int:
    o = json.load(open(os.path.join(DATA, "global_outlook.json"), encoding="utf-8"))
    tu = o.get("theme_universe") or {}
    out = {"generated_hkt": datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT"), "as_of": tu.get("as_of"), "status": tu.get("status"), "groups": {}}
    if tu.get("status") != "approved":
        print("[PURITY] theme_universe not approved yet; skipped")
        json.dump(out, open(os.path.join(DATA, "theme_purity.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        return 0
    picks = {g["name"]: g["etfs"] for th in o["etf_model"]["themes"] for g in th.get("picks", [])}
    n = 0
    for g, members in (tu.get("groups") or {}).items():
        keys = {}
        for m in members:
            for sym in [m["s"], *(m.get("alt") or [])]:
                keys[norm_key(sym)] = m["n"]
        res = {}
        for t in picks.get(g, []):
            fn = os.path.join(DATA, "holdings", f"{t}.json")
            if not os.path.exists(fn):
                continue
            h = json.load(open(fn, encoding="utf-8"))
            hits = [(keys[r[5]], r[2]) for r in h.get("h") or [] if r[5] in keys]
            p = sum(w for _, w in hits)
            res[t] = {"p": round(p, 1), "full": bool(h.get("full")), "cov": h.get("cov"),
                      "hits": [f"{nm} {w:.1f}%" for nm, w in sorted(hits, key=lambda x: -x[1])[:5]]}
            n += 1
        out["groups"][g] = res
    json.dump(out, open(os.path.join(DATA, "theme_purity.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"[PURITY] computed for {n} ETF-theme pairs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
