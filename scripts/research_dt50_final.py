#!/usr/bin/env python3
"""
當沖 50 想法：過樣本內關卡後的驗證（研究用、只算不下單）。過關標準在 docs/research/dt50/gate.md，看樣本外之前寫死
  m1 [代號…]   本機：signals.json.gz 的訊號用 1 分 K，09:05 那根開盤成交 → data/research/dt50/m1.json
               只算「那一天的訊號全部查過 1 分 K」的日子（既有 1 分 K 偏爆量股，缺漏的日子整天不算，才不會偏）
成本：當沖來回 0.23%＋滑價 0.10%＝0.33%；停損昨收 +7.5%；每天前 10 檔、每檔 1/10 本金、不複利
"""
from __future__ import annotations

import glob
import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "dt50"
SLIP, TOP, STOP, CUT = 0.001, 10, 0.075, "2023-12-31"
_C: dict = {}
# signals.json.gz 欄位
D, CODE, REF, O, H, L, C, SC, VAL, R1, R20, DTR, AMP, TWR, LU, OLD = range(16)


def sources():
    sys.argv, a = [sys.argv[0], "m1"], sys.argv      # blackk2 看到 m1 才不會去載日線
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import research_blackk2 as B
    sys.argv = a
    return B


def load(sg, days):
    """→ {代號: [(訊號列, 對齊日線開盤的 [分, 開, 高, 低, 收, 量])]}、{代號: 可用的交易日}"""
    want = {f"{r[D]}|{r[CODE]}" for v in sg.values() for r in v}
    M = {}
    for f in sorted(glob.glob(str(ROOT / "data" / "research" / "intraday_1m" / "*.json.gz"))):
        for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
            if k in want:
                M[k] = v[1] if v and v[1] and v[1][0][0] == 0 else None
    out, use = {}, {}
    for k, rows in sg.items():
        bad = {r[D] for r in rows if f"{r[D]}|{r[CODE]}" not in M}
        use[k] = [d for d in days if d not in bad]
        o = []
        for r in rows:
            b = M.get(f"{r[D]}|{r[CODE]}")
            if r[D] in bad or b is None:
                continue
            a = np.array(b, float)
            a[:, 1:5] = r[O] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
            o.append((r, a))
        out[k] = o
    return out, use


def summ(x, days, cap=1.0):
    """x＝[(日期, 扣成本報酬, 停損否)] → 摘要；cap＝每檔佔本金"""
    p = dict.fromkeys(days, 0.0)
    for d, r, _ in x:
        p[d] += r * cap
    v, q = np.array([p[d] for d in days]), np.array([r for _, r, _ in x])
    if len(q) < 20:
        return {"n": len(q)}
    c = np.cumsum(v)
    dd = c - np.maximum.accumulate(np.maximum(c, 0))
    run = best = 0
    for z in dd:
        run = run + 1 if z < 0 else 0
        best = max(best, run)
    s = lambda w: float(w.mean() / w.std(ddof=1) * 245 ** .5) if len(w) > 20 and w.std() > 0 else None  # noqa: E731
    da = np.array(days)
    act = np.array([p[d] for d in sorted({d for d, _, _ in x})])
    yr = {y: round(float(v[[d[:4] == y for d in days]].sum() * 100), 1) for y in sorted({d[:4] for d in days})}
    return {"n": len(q), "avg": float(q.mean() * 100), "med": float(np.median(q) * 100), "win": float((q > 0).mean() * 100), "stop": float(np.mean([z for _, _, z in x]) * 100),
            "sharpe": s(v), "sh1": s(v[da <= CUT]), "sh2": s(v[da > CUT]), "ann": float(v.mean() * 24500), "mdd": float(dd.min() * 100), "mddDays": best,
            "t": float(act.mean() / (act.std(ddof=1) / len(act) ** .5)), "days": len(days), "act": len(act), "yearly": yr,
            "avg1": float(np.mean([r for d, r, _ in x if d <= CUT] or [np.nan]) * 100), "avg2": float(np.mean([r for d, r, _ in x if d > CUT] or [np.nan]) * 100)}


def trades(B, rows, m=5, slip=SLIP, mult=1.0, keep=None, top=TOP, **kw):
    cst = B.costs.cost("stock_daytrade", mult) + slip
    by = {}
    for r, a in rows:
        if keep and not keep(r, a):
            continue
        by.setdefault(r[D], []).append((r, a))
    out = []
    for d in sorted(by):
        for r, a in sorted(by[d], key=lambda z: -z[0][SC])[:top]:
            x = B.m1_ret(r, a, m, **kw)
            if x is not None:
                out.append((d, x[0] - cst, x[1], r, a))
    return out


def tick(p):
    return next(t for c, t in ((10, .01), (50, .05), (100, .1), (500, .5), (1000, 1), (9e9, 5)) if p < c)


def first5(r, a):
    """09:05 前最後一根收盤 ÷ 開盤 − 1"""
    return a[a[:, 0] < 5][-1, 4] / r[O] - 1


def one(k):
    B, R, use, chg, live = _C["x"]
    rows, days, X = R[k], use[k], {}

    def go(lab, cap=1 / TOP, **kw):
        X[lab] = summ([z[:3] for z in trades(B, rows, **kw)], days, cap)
    go("正式：09:05 空、收盤補")
    for m, lab in ((1, "09:01"), (3, "09:03"), (10, "09:10"), (20, "09:20"), (30, "09:30"), (60, "10:00")):
        go(f"進場 {lab}", m=m)
    for m, lab in ((60, "10:00"), (120, "11:00"), (180, "12:00"), (240, "13:00"), (260, "13:20")):
        go(f"出場 {lab}", exit_m=m)
    for s in (0.03, 0.05):
        go(f"停損 進場 +{s:.0%}", stop=s, side_stop="open")
    go("停損 昨收 +5%", stop=.05)
    go("停損 不設", stop=9.0)
    go("停損 成交在那分鐘最高價", fill="high")
    for n in (3, 5):
        go(f"檔數 前 {n} 檔", top=n, cap=1 / n)
    g = lambda r: r[O] / r[REF] - 1  # noqa: E731
    F = {"開盤 0～1%": lambda r, a: 0 <= g(r) < .01, "開盤 1～3%": lambda r, a: .01 <= g(r) < .03, "開盤 3～5%": lambda r, a: g(r) >= .03,
         "成交 < 1 億": lambda r, a: r[VAL] < 1, "成交 ≥ 1 億": lambda r, a: r[VAL] >= 1, "成交 ≥ 3 億": lambda r, a: r[VAL] >= 3, "成交 ≥ 10 億": lambda r, a: r[VAL] >= 10,
         "T 日加權漲 < 1%": lambda r, a: (r[TWR] or 0) < .01, "T 日加權漲 ≥ 1%": lambda r, a: (r[TWR] or 0) >= .01, "T 日加權收跌": lambda r, a: (r[TWR] or 0) < 0,
         "09:05 低於開盤": lambda r, a: first5(r, a) < 0, "09:05 高於開盤": lambda r, a: first5(r, a) > 0,
         "一檔 ≤ 股價 0.2%": lambda r, a: tick(r[REF]) / r[REF] <= .002, "一檔 > 股價 0.2%": lambda r, a: tick(r[REF]) / r[REF] > .002,
         "當沖比 ≥ 50%": lambda r, a: (r[DTR] or 0) >= .5, "當沖比 < 50%": lambda r, a: (r[DTR] or 0) < .5, "20 日漲 < 10%": lambda r, a: (r[R20] or 0) < .1, "20 日漲 ≥ 10%": lambda r, a: (r[R20] or 0) >= .1,
         "現行 6 策略沒選到的": lambda r, a: not r[OLD], "現行 6 策略也選到的": lambda r, a: bool(r[OLD])}
    sc = np.array([r[SC] for r, _ in rows if r[D] <= CUT])
    if len(sc) > 50:
        q = float(np.median(sc))
        F["分數高的一半（門檻用 2023 前）"] = lambda r, a: r[SC] >= q
        F["分數低的一半"] = lambda r, a: r[SC] < q
    for lab, f in F.items():
        go(lab, keep=f)
    for s in (0, .002, .003, .004):
        go(f"滑價 {s:.1%}", slip=s)
    go("成本加倍", mult=2.0)
    go("毛（不扣成本、不扣滑價）", mult=0.0, slip=0)
    # 實務檢查
    T = trades(B, rows)
    p = dict.fromkeys(days, 0.0)
    for z in T:
        p[z[0]] += z[1] / TOP
    e = {}
    for lab, f in (("漲 ≥ 1%", lambda c: c >= .01), ("漲 0～1%", lambda c: 0 <= c < .01), ("跌 0～1%", lambda c: -.01 < c < 0), ("跌 ≥ 1%", lambda c: c <= -.01)):
        v = [p[d] * 100 for d in days if d in chg and f(chg[d])]
        e[lab] = [len(v), round(float(np.mean(v)), 3)] if v else [0, None]
    amt = np.array([(a[(a[:, 0] >= 1) & (a[:, 0] <= 5)][:, 4] * a[(a[:, 0] >= 1) & (a[:, 0] <= 5)][:, 5]).sum() / 10 for *_, r, a in T])
    lk = [z for z in T if z[2] and z[3][C] >= z[3][REF] * 1.095]
    mon = {}
    for d in days:
        mon[d[:7]] = mon.get(d[:7], 0) + p[d] * 100
    X["_"] = {"當天加權": e, "和加權當天漲跌相關": float(np.corrcoef([p[d] for d in days if d in chg], [chg[d] for d in days if d in chg])[0, 1]),
              "09:01～09:05 成交金額（萬）p10 p25 p50": [round(float(v)) for v in np.percentile(amt, (10, 25, 50))], "停損後收在漲停附近／停損筆數": [len(lk), sum(z[2] for z in T)],
              "股價 一張 ≤ 10 萬／30 萬／100 萬 %": [round(float(np.mean([r[REF] <= v for *_, r, _ in T]) * 100)) for v in (100, 300, 1000)],
              "一檔占股價 % 平均": float(np.mean([tick(r[REF]) / r[REF] for *_, r, _ in T]) * 100), "單筆虧超過 8% 筆數": sum(z[1] < -.08 for z in T),
              "最差 5 天": [[d, round(v * 100, 1)] for d, v in sorted(p.items(), key=lambda x: x[1])[:5]], "最差月": min(mon.items(), key=lambda x: x[1]), "賺錢月 %": float(np.mean([v > 0 for v in mon.values()]) * 100),
              "可用天數／全部": [len(days), len(_C["days"])], "每天平均筆數": len(T) / max(1, len(days))}
    return k, X, {d: round(v, 6) for d, v in p.items()}, [[z[0], z[3][CODE], round(z[3][REF], 2), round(z[1] * 100, 3), int(z[2])] for z in T]


def m1(only=()):
    from multiprocessing import get_context
    B = sources()
    sg = json.loads(gzip.decompress((OUTD / "signals.json.gz").read_bytes()))
    sg = {k: v for k, v in sg.items() if not only or k in only}
    tw = {x[0]: x[4] for x in json.loads((ROOT / "data" / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if x[4]}
    ds = sorted(tw)
    hi = max(r[D] for v in sg.values() for r in v)
    days = sorted({d for d in ds if "2020-06-01" <= d <= hi} | {r[D] for v in sg.values() for r in v})
    R, use = load(sg, days)
    print({k: f"訊號 {len(sg[k])}、有 1 分 K {len(R[k])}、整天查齊 {len(use[k])}/{len(days)} 天" for k in sg}, flush=True)
    _C.update(x=(B, R, use, {d: tw[d] / tw[q] - 1 for q, d in zip(ds, ds[1:])}, None), days=days)
    res, daily, tr = {}, {}, {}
    with get_context("fork").Pool(min(4, os.cpu_count() or 1)) as p:
        for k, x, pn, t in p.imap(one, list(R)):
            res[k], daily[k], tr[k] = x, pn, t
            f = x["正式：09:05 空、收盤補"]
            print(k, {a: round(b, 3) if isinstance(b, float) else b for a, b in f.items()}, flush=True)
    (OUTD / "m1.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (OUTD / "m1_daily.json.gz").write_bytes(gzip.compress(json.dumps(daily).encode(), 9, mtime=0))
    (OUTD / "m1_trades.json.gz").write_bytes(gzip.compress(json.dumps(tr).encode(), 9, mtime=0))


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"m1": m1}[c](a)
