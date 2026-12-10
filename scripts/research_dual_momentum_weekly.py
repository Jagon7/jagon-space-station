#!/usr/bin/env python3
"""資產雙動能：每週最後一個交易日檢查（不是月底）＋各種回看期；訊號收盤決定、隔一個交易日收盤換，換一次扣 0.27%
用法：python scripts/research_dual_momentum_weekly.py"""
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))
import research_dual_momentum as RD  # noqa: E402
import strat_metrics  # noqa: E402

e = json.load(open(os.path.join(os.path.dirname(__file__), "..", "data", "research", "dm_assets.json")))
raw = RD.clean({k: {d: a for d, _c, a in v if a} for k, v in e.items()})
cal = sorted(d for d in raw["0050.TW"] if d >= "2009-01-01" and d in raw["^TWII"])
fx = raw["TWD=X"]
A = {"TW": RD.ffill(raw["0050.TW"], cal), "US": RD.twd(raw["^SP500TR"], fx, cal), "TLT": RD.twd(raw["TLT"], fx, cal), "CASH": {d: 1.0 for d in cal}}
tb = RD.tbill_12m(raw["^IRX"], cal)
wk = [i + 1 == len(cal) or date.fromisoformat(cal[i + 1]).isocalendar()[:2] != date.fromisoformat(cal[i]).isocalendar()[:2] for i in range(len(cal))]
me = [i + 1 == len(cal) or cal[i + 1][:7] != cal[i][:7] for i in range(len(cal))]


def run(n, freq, weak="TLT", buf=0.0):
    sig, cur, held = [], None, []
    for i, d in enumerate(cal):
        if i >= n and (wk[i] if freq == "w" else me[i]):
            p = cal[i - n]
            r = {k: A[k][d] / A[k][p] - 1 for k in ("TW", "US") if d in A[k] and p in A[k]}
            if len(r) == 2:
                b = max(r, key=r.get)
                if cur in ("TW", "US") and cur != b and r[b] - r[cur] < buf:   # 緩衝：贏不夠多就不換
                    b = cur
                cur = b if r[b] > tb.get(d, 0) * n / 252 else weak
        sig.append(cur)
    v, eq, sw = 1.0, {}, 0
    for i in range(1, len(cal)):
        if cal[i] < "2012-01-01" or i < 3:
            continue
        a, a0 = sig[i - 2], sig[i - 3]
        if a and cal[i] in A[a] and cal[i - 1] in A[a]:
            v *= A[a][cal[i]] / A[a][cal[i - 1]]
        if a != a0 and a0 is not None:
            v *= 1 - 0.0027
            sw += 1
        eq[cal[i]] = v
    return eq, sw


def parts(eq):
    o = []
    for a, b in (("2012", "2019"), ("2019", "2023"), ("2023", "2100")):
        r = strat_metrics.report({d: x for d, x in eq.items() if a <= d < b})
        o.append(f"{r['cagr']:+.0f}/{r['mdd']:.0f}/{r['sharpe']:.2f}")
    return " ".join(o)


if __name__ == "__main__":
    for freq in ("m", "w"):
        for n in (21, 42, 63, 84, 126, 189, 252):
            for buf in ((0.0,) if freq == "m" else (0.0, 0.05)):
                eq, sw = run(n, freq, buf=buf)
                r = strat_metrics.report(eq)
                print(f"{'每月' if freq == 'm' else '每週'} 回看{n // 21:2d}月 緩衝{buf:.0%} 年化 {r['cagr']:5.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:6.1f}% "
                      f"最長DD {r['mddDays']:4d}天 換{sw / 14.9:4.1f}次/年 | {parts(eq)}")
    eq = {d: A["TW"][d] for d in cal if d >= "2012-01-01"}
    r = strat_metrics.report(eq)
    print(f"0050 年化 {r['cagr']:.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:.1f}% | {parts(eq)}")
