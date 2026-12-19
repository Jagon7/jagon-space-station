#!/usr/bin/env python3
"""
一次性重算（2026-12-19 使用者同意，只算不上線）：每週復盤提的兩個開高上限建議，改用實際放空時點（dt_entry.py）
  高當沖比 dtFade：gapMax 3 → 2（09:00 開盤放空）
  漲停隔日黑K luLock：gapMax 5 → 7（09:05 那根 1 分 K 開盤價放空）
口徑：weekly_review._dt_timed_run（訊號＝research_live_sop 上線參數；停損昨收 +7.5%、收盤回補、成本 0.23%；進場前已碰停損不空；
      2020-03 以前或沒有 1 分 K 退回開盤價）
用法：python scripts/dt_gap_recheck.py（要 data/research/yahoo_adj，只在 Actions）
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_live_sop as L  # noqa: E402
import weekly_review as W  # noqa: E402
from bt import validate as V  # noqa: E402

CASES = [("dtFade", "gapMax", 3.0, 2.0), ("luLock", "gapMax", 5.0, 7.0)]


def stats(res, a=None, b=None):
    tr = [t for t in res.trades if (a is None or t["in"] >= a) and (b is None or t["in"] <= b)]
    m = V.metrics(res, a, b) or {}
    r = [t["ret"] * 100 for t in tr]
    per = Counter(t["in"] for t in tr)
    return {"n": len(r), "avg": st.mean(r) if r else None, "win": sum(x > 0 for x in r) / len(r) * 100 if r else None,
            "stop": sum(bool(t.get("stopped")) for t in tr) / len(r) * 100 if r else None,
            "m1": sum(t.get("basis") == "1m" for t in tr), "sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"),
            "perYearPct": m.get("perYearPct"), "from": m.get("from"), "to": m.get("to"),
            "maxPerDay": max(per.values()) if per else 0, "avgPerDay": st.mean(per.values()) if per else 0}


def main():
    out = {}
    for name, k, cur, alt in CASES:
        spec, _, _ = L.JOBS[name]
        p0, p1 = dict(spec.params), {**spec.params, k: alt}
        run = W._dt_timed_run(name, [p0, p1])
        r0, r1 = run(p0), run(p1)
        r0c, r1c = run(p0, cost_mult=2.0), run(p1, cost_mult=2.0)
        days = sorted(r0.rets())
        d250 = days[-250]
        isE = spec.is_end
        o = {"params": [p0, p1], "is_end": isE}
        for lab, r, rc in (("cur", r0, r0c), ("alt", r1, r1c)):
            yr = defaultdict(float)
            cap = r.capital or 1
            for d, v in (r.pnl or {}).items():
                yr[d[:4]] += v
            o[lab] = {"full": stats(r), "m1era": stats(r, "2020-03-01"), "IS": stats(r, None, isE), "OOS": stats(r, isE[:8] + "99"),
                      "d250": stats(r, d250), "cost2": (V.metrics(rc) or {}).get("perYearPct"), "capUnits": (r.extra or {}).get("capUnits"),
                      "years": {y: round(v / cap * 100, 1) for y, v in sorted(yr.items())}}
        k0 = {(t["in"], t["code"]) for t in r0.trades}
        add = sorted([t for t in r1.trades if (t["in"], t["code"]) not in k0], key=lambda t: t["in"])
        rr = [t["ret"] * 100 for t in add]
        o["diff"] = {"n": len(add), "avg": st.mean(rr) if rr else None, "win": sum(x > 0 for x in rr) / len(rr) * 100 if rr else None,
                     "stop": sum(bool(t.get("stopped")) for t in add) / len(add) * 100 if add else None,
                     "recent": [[t["in"], t["code"], round(t["ret"] * 100, 2), t.get("basis")] for t in add[-12:]],
                     "worst": [[t["in"], t["code"], round(t["ret"] * 100, 2)] for t in sorted(add, key=lambda t: t["ret"])[:5]],
                     "best": [[t["in"], t["code"], round(t["ret"] * 100, 2)] for t in sorted(add, key=lambda t: -t["ret"])[:5]]}
        out[name] = o
        print(f"== {name} {k} {cur} → {alt}", flush=True)
    print("@@" + json.dumps(out, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
