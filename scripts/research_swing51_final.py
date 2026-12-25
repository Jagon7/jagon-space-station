#!/usr/bin/env python3
"""
波段第二輪：凍結候選的保留期檢驗與完整報告
  oos          2020 年以後只看一次 → oos.json；p 值和第一輪 9 個一起做 Holm
  full [ids…]  過關者：SOP 八步、10 個優化點、攻防數字、和現行策略重疊、圖與持股明細 → docs/research/<id>.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_final as F  # noqa: E402
import research_swing50_lib as L  # noqa: E402
import research_swing51 as S  # noqa: E402
from research_swing51_ideas import LS  # noqa: E402

f, brief, BENCH = F.f, F.brief, F.BENCH
_S: dict = {}


def mk(r, p):
    k = (r.id, repr(sorted((a, b) for a, b in p.items() if a != "N")))
    if k not in _S:
        if len(_S) > 12:
            _S.clear()
        _S[k] = r.fn(**{a: b for a, b in p.items() if a != "N"})
    return _S[k]


def perm(o, q):
    return LS(L.permuted(o.long, q), L.permuted(o.short, q)) if isinstance(o, LS) else L.permuted(o, q)


def run_of(r):
    def run(p, cost_mult=1.0, seed=None, **k):
        o = mk(r, p)
        res = S.run(o if seed is None else perm(o, seed), r.start, N=p["N"], cost_mult=cost_mult, **k)
        res.extra["curves"] = {"0050（含息）": {d: v for d, v in BENCH.items() if d >= r.start}}
        return res
    return run


def oos(cands):
    L.load()
    BENCH.update(L.bench_0050())
    out, ser = {}, {}
    import research_swing50_rebuild as B
    for c in B.CANDS:
        if c.id in ("sw_month_start", "sw_slow_climb"):
            x = S.daily(F.mk(c, c.params), c.start)
            ser[c.id] = np.where(x["act"], x["net"], np.nan)
    for r in cands:
        run, o = run_of(r), mk(r, r.params)
        raw = S.daily(o, r.start)
        ser[r.id] = np.where(raw["act"], raw["net"], np.nan)
        x = {"name": r.name, "is": S.ev(o, r.start, None, L.IS_END, raw=raw), "oos": S.ev(o, r.start, "2020-01-01", raw=raw), "a2022": S.ev(o, r.start, "2020-01-01", "2022-12-31", raw=raw),
             "a2326": S.ev(o, r.start, "2023-01-01", raw=raw)}
        base = run(r.params)
        rets = base.rets()
        x["slot"] = {"full": brief(base), "is": brief(base, None, L.IS_END), "oos": brief(base, "2020-01-01")}
        lk = [run(r.params, rnd=k) for k in range(20)]
        md = lambda a: {k: float(np.median([brief(q, a)[k] for q in lk])) for k in ("sharpe", "ann", "mdd")}  # noqa: E731
        x["luck"] = {"full": md(None), "oos": md("2020-01-01")}
        x["alpha"] = {"full": L.alpha(rets, BENCH), "oos": L.alpha({d: v for d, v in rets.items() if d > L.IS_END}, BENCH)}
        yr = {}
        for d, v in rets.items():
            yr[d[:4]] = yr.get(d[:4], 1) * (1 + v)
        x["yearly"] = {y: (v - 1) * 100 for y, v in yr.items()}
        out[r.id] = x
        g = lambda v: f"{f(v.get('net'), 1)}%/t{f(v.get('t'))}({v.get('new')})"  # noqa: E731
        h = lambda b: f"夏普 {f(b['sharpe'])} 年化 {f(b['ann'], 1)} DD {f(b['mdd'], 0)} 每筆 {f(b.get('avg'))} 筆 {b.get('n')}"  # noqa: E731
        print(f"{r.id} {r.name}\n   淨超額 樣本內 {g(x['is'])}｜樣本外 {g(x['oos'])}｜20-22 {g(x['a2022'])}｜23-26 {g(x['a2326'])}" + (f"｜樣本外多空 {[round(q, 1) for q in x['oos']['legs']]}" if x["oos"].get("legs") else "") +
              f"\n   格子 全 {h(x['slot']['full'])}\n        內 {h(x['slot']['is'])}\n        外 {h(x['slot']['oos'])}｜隨機挑中位 全 {f(x['luck']['full']['sharpe'])} 外 {f(x['luck']['oos']['sharpe'])}"
              f"\n   alpha 外 {f(x['alpha']['oos']['alpha'], 1)}% beta {f(x['alpha']['oos']['beta'])} t {f(x['alpha']['oos']['t'])}\n   逐年 " + " ".join(f"{y}:{v:+.0f}" for y, v in x["yearly"].items()), flush=True)
    old = json.loads((L.SW / "oos.json").read_text(encoding="utf-8"))
    ps = sorted([(v["p"], "1:" + k) for k, v in old.items() if isinstance(v, dict) and "p" in v] + [(S.M.pval(v["oos"].get("t")), k) for k, v in out.items()])
    ok, top = True, 0.0
    for n, (p, k) in enumerate(ps):
        adj = top = max(top, min(1.0, p * (len(ps) - n)))
        ok = ok and adj <= 0.10
        if k in out:
            out[k].update(p=p, holm=adj, holm_ok=ok)
        print(f"Holm {k} p {p:.4f} 校正後 {adj:.3f}", flush=True)
    m = np.array(L.G["days"]) >= "2020-01-01"
    out["_corr"] = {}
    for a in ser:
        out["_corr"][a] = {b: float(np.corrcoef(*(v[m & np.isfinite(ser[a]) & np.isfinite(ser[b])] for v in (ser[a], ser[b])))[0, 1]) for b in ser}
        print(f"{a:18s}" + " ".join(f"{f(v):>6s}" for v in out["_corr"][a].values()), flush=True)
    (S.OUT / "oos.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    from research_swing51_rebuild import CANDS
    if sys.argv[1] == "oos":
        oos(CANDS)
