#!/usr/bin/env python3
"""
當沖 50 想法：過樣本內關卡後的驗證（研究用、只算不下單）。過關標準在 docs/research/dt50/gate.md，看樣本外之前寫死
  m1 [代號…]   本機：signals.json.gz 的訊號用 1 分 K，09:05 那根開盤成交 → data/research/dt50/m1.json
               只算「那一天的訊號全部查過 1 分 K」的日子（既有 1 分 K 偏爆量股，缺漏的日子整天不算，才不會偏）
  oos 代號…    Actions：樣本外（2020 起）只看一次；代號要先在 gate.md 定案
  sop 代號…    Actions：八步驗證＋優化點＋十輪攻防 → docs/research/dt50_<代號>.md、registry
  mkt 代號…    Actions：m1 看到的共同修正（T 日加權漲 ≥ 1% 不做等）拿回日線口徑的樣本內外各驗一次
  combo        本機：彼此相關、和股性黑K的相關、合起來的效果 → combo.json
  figs         畫 09:05 版的圖、逐筆 csv（sop 會先跑）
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
OVERVIEW = "dt50_overview.png"
_C: dict = {}
T: dict = {}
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


# ------------------------------------------------------------------ 以下要日線（只有 Actions 有）
TH_GRID = {"H1": [.75, 1, 1.25], "H8": [.75, 1, 1.5], "H11": [.75, 1, 1.25], "V1": [.1, .15, .2], "V3": [.6, .7, .8], "X7": [1.5, 2, 2.5], "F1": [.06, .08, .12], "S3": [.55, .6, .65],
           "S2": [.75, 1, 1.5], "S4": [1, 1.5, 2], "F4": [.07, .1, .15], "F5": [.03, .05, .08], "F10": [.1, .15, .2], "F11": [.02, .03, .05]}


def params(k):
    g = TH_GRID.get(k.rstrip("+"))
    return {**({"th": g[1]} if g else {}), "top": TOP, "minval": 5e7, "gap": .05}


def run(k, p=None, cost_mult=1.0, seed=None):
    """T+1 開盤放空（只當參考，能不能用看 1 分 K 09:05）；成本＋滑價 0.10%"""
    from bt import Result
    p = {**params(k), **(p or {})}
    I.X["th"] = {0: p["th"]} if "th" in p else {}
    v, R, G = I.IDEAS[k], Q.gross()[0], Q.G
    el = Q.base_mask() & np.isfinite(R)
    with np.errstate(invalid="ignore"):
        el = el & (Q.N.prev(G["VAL"]) >= p["minval"]) & (I.X["on"] <= p["gap"])
        if v.get("reb"):
            el = el & (I.X["on"] >= 0) & ~Q.N.prev(I.X["islu"])
    m, sc = v["fn"]()
    I.X["th"] = {}
    m, cst = m & el & np.isfinite(sc), Q.B.costs.cost("stock_daytrade", cost_mult) + SLIP
    rng = np.random.default_rng(seed) if seed is not None else None
    t0 = int(np.flatnonzero(m.any(1))[0]) if m.any() else 0
    pnl, tr, days = {}, [], G["days"]
    for t in range(t0, len(days) - 1):
        js = np.flatnonzero(m[t])
        if len(js) > p["top"]:
            js = js[np.argsort(-sc[t, js], kind="stable")[:p["top"]]]
        if rng is not None and len(js):
            q = np.flatnonzero(el[t])
            js = rng.choice(q, size=min(len(js), len(q)), replace=False)
        r = R[t, js] - cst
        pnl[days[t]] = float(r.sum() / p["top"])
        stp = G["H"][t, js] >= G["REF"][t, js] * (1 + STOP)
        tr += [{"in": days[t], "out": days[t], "ret": float(x), "hold": 0, "code": G["codes"][j], "side": "空", "why": "停損" if z else "收盤", "_": (t, int(j))} for x, j, z in zip(r, js, stp)]
    return Result(pnl=pnl, capital=1.0, trades=tr)


def oos(only):
    from bt.validate import metrics
    Q.setup()
    live, out, daily = Q.live_sets(), {}, {}
    st = lambda m: {**{a: (m or {}).get(a) for a in ("sharpe", "perYearPct", "mdd", "mddDays", "yearly")}, **{a: ((m or {}).get("trades") or {}).get(a) for a in ("n", "avg", "med", "win")}}  # noqa: E731
    for k in only:
        r = run(k)
        a, z = st(metrics(r, None, Q.IS_END)), st(metrics(r, "2020-01-01"))
        R, new = Q.gross()[0], [t["_"] for t in r.trades if t["in"] > Q.IS_END]
        for nm, how in (("ex", I.IDEAS[k].get("ctl", "r1")), ("ex_strict", "strict")):
            C2, by = Q.control(-1, how), {}
            for t, j in new:
                if np.isfinite(C2[t, j]):
                    by.setdefault(t, []).append(R[t, j] - C2[t, j])
            v = [float(np.mean(x)) for x in by.values()]
            z[nm], z[nm + "_t"] = float(np.mean(v)) * 100, Q.tstat(v)
        z["重疊%"] = {n: round(100 * len(set(new) & s) / max(1, len(new)), 1) for n, s in live.items()}
        z["過關（日線口徑）"] = bool(z["avg"] > 0 and z["sharpe"] >= .5 and z["ex"] > 0)
        out[k], daily[k] = {"is": a, "oos": z}, {d: round(x, 6) for d, x in r.pnl.items()}
        g = lambda x: {q: round(y, 3) if isinstance(y, float) else y for q, y in x.items()}  # noqa: E731
        print(k, I.IDEAS[k]["name"], "\n   內", g(a), "\n   外", g(z), flush=True)
    import pandas as pd
    print(pd.DataFrame(daily).fillna(0)[lambda x: x.index > Q.IS_END].corr().round(2).to_string(), flush=True)
    fp = OUTD / "oos_scan.json"
    old = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    fp.write_text(json.dumps({**old, **out}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (OUTD / "oos_daily.json.gz").write_bytes(gzip.compress(json.dumps(daily).encode(), 9, mtime=0))


# ------------------------------------------------------------------ 報告
SURV = "只有現在還掛牌的股票（沒有下市股）→ 存活者偏差；放空策略少了下市前大跌的股票，回測可能偏保守（推測，影響多大不知道）"
F_ = lambda v: f"夏普 {v['sharpe']:.2f}、每筆 {v['avg']:+.2f}%、回撤 {v['mdd']:.0f}%、{v['n']} 筆（2023 前夏普 {_n(v['sh1'])}／2024 起 {_n(v['sh2'])}）" if v.get("sharpe") is not None else f"筆數太少（{v.get('n')}）"  # noqa: E731


def _n(x, nd=2):
    return "不知道" if x is None or x != x else f"{x:.{nd}f}"


def sid(k):
    return "dt50_" + k.rstrip("+").lower()


def rule(k):
    b = k.rstrip("+")
    return I.IDEAS[b]["rule"] + ("；" + I.IDEAS[k]["rule"].split("＋", 1)[1] if k != b else "")


def spec(k):
    from bt import Spec
    v, p = I.IDEAS[k], params(k)
    parts = v["econ"].split("失效：")
    grid = {**({"th": TH_GRID[k.rstrip("+")]} if "th" in p else {}), "top": [5, 10, 20], "minval": [5e7, 1e8, 3e8], "gap": [.02, .03, .05]}
    return Spec(id=sid(k), name=v["name"].replace("（重建）", "") + "（隔日當沖空）", kind="daytrade", idea=T[k]["idea"],
                economics=parts[0] + ("什麼情況會失效：" + parts[1] if len(parts) > 1 else ""), hypothesis=T[k]["hyp"],
                universe="上市櫃普通股、T 日成交金額 > 5000 萬、收盤 ≥ 10 元、T+1 不在處置中、不在停止過戶前的暫停先賣後買期間、沒暫停融券、T 日沒收跌停",
                entry=rule(k) + "；T+1 開盤位階 ≤ +5%；分數最高的 10 檔；T+1 09:05 放空", exit="T+1 收盤回補（13:20 起掛單）", stop="昨收 +7.5%（盤中觸價就回補）",
                sizing="每檔 1/10、固定本金不複利", execution="第 2 節那張表用 T+1 開盤價＋滑價 0.10%（只當參考，開盤價空不到）；能不能用看 09:05 那根 1 分 K 開盤成交的版本",
                data=["data/research/yahoo_adj（Yahoo 日線，2011 起）", "data/research/intraday_1m（永豐 1 分 K，2020-06 起，只查行情）", "data/research/disposal_hist.json（處置）", "融資餘額、當沖比、三大法人（證交所、櫃買公開資料）"],
                start=Q.START, is_end=Q.IS_END, params=p, grid=grid, cost="stock_daytrade", capital_note="最多同時 10 檔、每檔 1/10；例：本金 1,000 萬＝每檔 100 萬。高價股一張就超過，要跳過或加本金",
                live="未上線（研究）", script="scripts/research_dt50_final.py sop", notes=["99 條規則一起篩，過關標準見 docs/research/dt50/gate.md"])


def opts(x):
    j = lambda *q: "；".join(f"{b} {F_(x[a])}" for a, b in q)  # noqa: E731
    same = lambda *q: j(*[(a, a) for a in q])  # noqa: E731
    base = ("正式：09:05 空、收盤補", "正式版")
    return [("進場時間", j(base, *[(f"進場 {t}", t) for t in ("09:01", "09:03", "09:10", "09:20", "09:30", "10:00")])),
            ("出場時間", j(*[(f"出場 {t}", t) for t in ("10:00", "11:00", "12:00", "13:00", "13:20")]) + "；收盤＝正式版"),
            ("停損", same("停損 進場 +3%", "停損 進場 +5%", "停損 昨收 +5%", "停損 不設") + "（不設停損沒算足鎖漲停補不回的風險，不能當真）"),
            ("每天檔數", same("檔數 前 3 檔", "檔數 前 5 檔") + "；前 10 檔＝正式版"),
            ("開盤位階", same("開盤 0～1%", "開盤 1～3%", "開盤 3～5%")),
            ("成交金額門檻", same("成交 < 1 億", "成交 ≥ 1 億", "成交 ≥ 3 億", "成交 ≥ 10 億")),
            ("大盤濾網（T 日加權）", same("T 日加權漲 < 1%", "T 日加權漲 ≥ 1%", "T 日加權收跌")),
            ("進場前確認（09:05 對開盤價）", same("09:05 低於開盤", "09:05 高於開盤")),
            ("分數門檻", same("分數高的一半（門檻用 2023 前）", "分數低的一半")),
            ("股價跳動單位", same("一檔 ≤ 股價 0.2%", "一檔 > 股價 0.2%")),
            ("當沖比", same("當沖比 ≥ 50%", "當沖比 < 50%")),
            ("前 20 日漲幅", same("20 日漲 < 10%", "20 日漲 ≥ 10%")),
            ("去掉現行 6 個放空策略也選到的", same("現行 6 策略沒選到的", "現行 6 策略也選到的"))]


def debate(k, x, z):
    b, q = x["正式：09:05 空、收盤補"], x["_"]
    g = lambda a: F_(x[a])  # noqa: E731
    p10, p25, p50 = q["09:01～09:05 成交金額（萬）p10 p25 p50"]
    lk, st = q["停損後收在漲停附近／停損筆數"]
    e = q["當天加權"]
    R = [("成交價與滑價", "09:05 掛空單，實際成交比 K 棒開盤差一檔怎麼辦？", f"正式版已含 0.10% 滑價。0.2% {g('滑價 0.2%')}；0.3% {g('滑價 0.3%')}；0.4% {g('滑價 0.4%')}。一檔平均占股價 {q['一檔占股價 % 平均']:.2f}%"),
         ("流動性與容量", "量不夠，自己的單會把價格壓下去", f"09:01～09:05 五分鐘成交金額：最差一成 {p10:,} 萬、四分之一 {p25:,} 萬、中位 {p50:,} 萬。以不超過五分鐘量的 5% 計，中位的股票每檔約 {p50 * .05:,.0f} 萬、四分之一的股票只有 {p25 * .05:,.0f} 萬"),
         ("漲跌停", "碰停損後鎖漲停，補不回來", f"停損 {st} 筆，其中 {lk} 筆收盤在漲停附近（占 {100 * lk / max(1, st):.0f}%）；這些可能成交不到，要當天 18:00 前申報借券、費率上限 7%。停損成交在那分鐘最高價：{g('停損 成交在那分鐘最高價')}"),
         ("資料延遲與決策時點", "訊號要的資料，前一晚拿得到嗎？", T[k]["delay"] + f"。T+1 開盤位階 09:00 才知道，09:05 下單有 5 分鐘。晚到 09:10：{g('進場 09:10')}；09:30：{g('進場 09:30')}"),
         ("成本與稅", "當沖稅減半到 2027-12-31，取消怎麼辦？", f"成本 0.23%＋滑價 0.10%；不扣成本 {g('毛（不扣成本、不扣滑價）')}；成本加倍（0.46%＋0.10%）{g('成本加倍')}"),
         ("跳空與停損執行", "一根 K 棒直接跳過停損價", f"回測碰到停損價才出，K 棒開盤已超過就用開盤價；單筆虧超過 8% 有 {q['單筆虧超過 8% 筆數']:.0f} 筆／{b['n']} 筆。最差 5 天（佔本金 %）：" + "、".join(f"{d} {v}" for d, v in q["最差 5 天"])),
         ("集中度", "同一天空一堆同族群的股票，一起軋", f"平均每天 {q['每天平均筆數']:.1f} 檔、每檔 1/10。前 3 檔 {g('檔數 前 3 檔')}；最差月 {q['最差月'][0]} {q['最差月'][1]:.1f}%"),
         ("存活者偏差與還原價", "沒有下市股、還原價錯誤", SURV + "。還原價可疑的日子整天跳過；1 分 K 開盤對齊日線開盤"),
         ("市場狀態", "只是空頭或大跌日賺錢？", "當天加權 " + "、".join(f"{a}（{v[0]} 天）平均 {v[1]:+.2f}%" for a, v in e.items() if v[1] is not None) + f"；和加權漲跌相關 {q['和加權當天漲跌相關']:.2f}。扣掉同日同類股票後樣本外超額 {z['ex']:+.2f}%（t {z['ex_t']:.1f}）、嚴格對照 {z['ex_strict']:+.2f}%（t {z['ex_strict_t']:.1f}）"),
         ("執行紀律", "撐得住嗎？做得來嗎？", f"最長回撤 {b['mddDays']} 個交易日、最大回撤 {b['mdd']:.0f}%；賺錢月 {q['賺錢月 %']:.0f}%。每天最多 10 檔、09:05 一次下完，停損要用觸價單，不能手動")]
    s2, s3, hi = x["滑價 0.2%"], x["滑價 0.3%"], x["停損 成交在那分鐘最高價"]
    v = [f"要修：滑價 0.2% 每筆剩 {s2['avg']:+.2f}%、0.3% 剩 {s3['avg']:+.2f}%，成交價決定成敗", f"可接受，但單檔不要超過 {max(10, round(p25 * .05, -1)):.0f} 萬左右；再大要分批",
         f"風險在：最差成交時夏普剩 {hi['sharpe']:.2f}，不做已接近漲停的股票", "可接受；但要準時，晚 5 分鐘夏普就變 " + f"{x['進場 09:10']['sharpe']:.2f}",
         "有風險：成本加倍就" + ("虧損" if x["成本加倍"]["avg"] < 0 else "只剩一點點") + "，2027 年底當沖稅減半到期前要重算", "可接受：已算進報酬", "可接受：每檔上限 1/10，不要集中到 3 檔",
         "影響多大不知道", "樣本外仍有選股能力" if z["ex_t"] >= 2 else "樣本外沒有顯著選股能力，賺的是「高波動股收紅後回吐」這一大類", "可接受，前提是全自動停損" if b["mddDays"] < 400 else "難熬：回撤期太長，不適合單獨做"]
    return "\n".join(["## 9. 十輪實務攻防", "", "| 輪 | 題目 | 攻 | 守（實測） | 結論 |", "|---|---|---|---|---|"] + [f"| {i} | {a} | {c} | {d} | {w} |" for i, ((a, c, d), w) in enumerate(zip(R, v), 1)])


def m1_table(x):
    b = x["正式：09:05 空、收盤補"]
    q = x["_"]
    return "\n".join(["| 項目（2020-06 起，1 分 K，全是樣本外） | 數值 |", "|---|---|", f"| 夏普 | {b['sharpe']:.2f}（2023 前 {_n(b['sh1'])}、2024 起 {_n(b['sh2'])}） |",
                      f"| 平均損益率（每筆，扣 0.33%）／勝率 | {b['avg']:+.2f}%（中位 {b['med']:+.2f}%）／{b['win']:.0f}% |", f"| 最大回撤／最長回撤 | {b['mdd']:.1f}%（佔本金）／{b['mddDays']} 個交易日 |",
                      f"| 每年損益（佔本金，不複利） | {b['ann']:+.1f}% |", "| 逐年（佔本金） | " + "、".join(f"{y} {v:+.0f}%" for y, v in b["yearly"].items()) + " |",
                      f"| 筆數 | {b['n']} 筆，平均每天 {q['每天平均筆數']:.1f} 筆；碰停損 {b['stop']:.0f}% |", "| 預計使用資金 | 最多 10 檔、每檔 1/10，平均用掉 " + f"{q['每天平均筆數'] * 10:.0f}% |", "| 持倉 | 當天 |", "| 停損 | 昨收 +7.5%，1 分 K 碰到就出 |",
                      f"| 可用天數 | {q['可用天數／全部'][0]}／{q['可用天數／全部'][1]} 天（只算訊號全部有 1 分 K 的日子） |"])


def mkt(only):
    from bt import Result
    from bt.validate import metrics
    Q.setup()
    tw, G, out = I.X["mkt"], Q.G, {}
    val = Q.N.prev(G["VAL"])
    F = {"原版": lambda t, j: True, "T 日加權漲 < 1%": lambda t, j: tw[t - 1] < .01, "T 日加權收跌": lambda t, j: tw[t - 1] < 0, "成交 ≥ 3 億": lambda t, j: val[t, j] >= 3e8}
    for k in only:
        r = run(k)
        for lab, f in F.items():
            p, tr = dict.fromkeys(r.pnl, 0.0), []
            for x in r.trades:
                if f(*x["_"]):
                    p[x["in"]] += x["ret"] / TOP
                    tr.append(x)
            q = Result(pnl=p, capital=1.0, trades=tr)
            for nm, a, z in (("樣本內", None, Q.IS_END), ("樣本外", "2020-01-01", None)):
                m = metrics(q, a, z)
                out.setdefault(k, {}).setdefault(lab, {})[nm] = [m["sharpe"], m["trades"]["avg"], m["perYearPct"], m["mdd"]]
        print(k, {a: {b: [round(v, 2) for v in w] for b, w in x.items()} for a, x in out[k].items()}, flush=True)
    (OUTD / "mkt.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def combo(_=()):
    import pandas as pd
    B = sources()
    res = json.loads((OUTD / "m1.json").read_text(encoding="utf-8"))
    d = json.loads(gzip.decompress((OUTD / "m1_daily.json.gz").read_bytes()))
    tr = json.loads(gzip.decompress((OUTD / "m1_trades.json.gz").read_bytes()))
    s = [r for r in json.loads(gzip.decompress((B.OUTD / "signals.json.gz").read_bytes()))["A"] if r[0] >= "2020-06-01"]
    s = [r[:9] + [None, None, r[9], None, r[11], r[12], ""] for r in s]
    days = sorted(set().union(*d.values()))
    R, use = load({"A": s}, days)
    p = dict.fromkeys(use["A"], 0.0)
    for z in trades(B, R["A"]):
        p[z[0]] = p.get(z[0], 0) + z[1] / TOP
    d["股性黑K"], tr["股性黑K"] = p, [[r[0], r[1]] for r in s]
    df = pd.DataFrame(d).sort_index()
    sh = lambda v: float(v.mean() / v.std(ddof=1) * 245 ** .5)  # noqa: E731
    dd = lambda v: float((v.cumsum() - v.cumsum().cummax().clip(lower=0)).min() * 100)  # noqa: E731
    c, z = df.corr(), df.fillna(0)
    K = [k for k in d if k != "股性黑K" and res[k]["正式：09:05 空、收盤補"]["sharpe"] >= .8]
    S = {k: {(a[0], a[1]) for a in tr[k]} for k in tr}
    X = {"corr": c.round(3).to_dict(), "solo": {k: [sh(df[k].dropna()), dd(df[k].dropna())] for k in df}, "keep": K,
         "加進股性黑K（各半）": {k: [sh(z[[k, "股性黑K"]].mean(axis=1)), dd(z[[k, "股性黑K"]].mean(axis=1))] for k in K},
         "全部平均": [sh(z[K].mean(axis=1)), dd(z[K].mean(axis=1)), float(z[K].mean(axis=1).mean() * 24500)], "全部＋股性黑K平均": [sh(z[K + ["股性黑K"]].mean(axis=1)), dd(z[K + ["股性黑K"]].mean(axis=1))],
         "同一檔重疊%": {a: {b: round(100 * len(S[a] & S[b]) / max(1, len(S[a])), 1) for b in S if b != a} for a in S}}
    print(c.round(2).to_string(), "\n", json.dumps({a: b for a, b in X.items() if a not in ("corr", "同一檔重疊%")}, ensure_ascii=False, indent=0))
    (OUTD / "combo.json").write_text(json.dumps(X, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def figs(_=()):
    import csv
    import datetime as dt
    from bt import report
    res = json.loads((OUTD / "m1.json").read_text(encoding="utf-8"))
    d, tr = (json.loads(gzip.decompress((OUTD / f).read_bytes())) for f in ("m1_daily.json.gz", "m1_trades.json.gz"))
    names, rd = report._names(), ROOT / "data" / "research" / "reports"
    for k, rows in tr.items():
        with open(rd / f"{sid(k)}_0905_trades.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["日期", "代號", "名稱", "方向", "昨收", "進場", "報酬%（扣 0.33%）", "出場"])
            w.writerows([r[0], r[1], names.get(r[1], ""), "空", r[2], "09:05", r[3], "停損 昨收+7.5%" if r[4] else "收盤回補"] for r in rows)
    plt = report.plt_setup()
    if plt is None:
        return
    img, ink, blue, red = report.DOCS / "img", "#52514e", "#2a78d6", "#e34948"
    cum = {k: ([dt.date.fromisoformat(q) for q in sorted(v)], np.cumsum([v[q] for q in sorted(v)]) * 100) for k, v in d.items()}
    nm = lambda k: I.IDEAS[k]["name"].replace("（重建）", "")  # noqa: E731

    def tidy(a):
        a.grid(axis="y", color="#e1e0d9", lw=.8)
        a.set_axisbelow(True)
        for q in ("top", "right", "left"):
            a.spines[q].set_visible(False)
        a.tick_params(colors=ink, length=0)
    for k, (x, c) in cum.items():
        if res[k]["正式：09:05 空、收盤補"]["sharpe"] < .8:       # 沒過最後一關的只放總圖
            continue
        n = {}
        for r in tr[k]:
            n[r[0]] = n.get(r[0], 0) + 1
        c2 = c - np.cumsum([n.get(q.isoformat(), 0) * .001 / TOP for q in x]) * 100
        F, ax = plt.subplots(3, 1, figsize=(10, 9.5), gridspec_kw={"height_ratios": [3, 1.4, 1.6]})
        ax[0].plot(x, c, color=blue, lw=2, label="已扣成本 0.23%＋滑價 0.10%")
        ax[0].plot(x, c2, color=ink, lw=1.2, ls="--", label="每筆再多付 0.10% 滑價")
        ax[0].legend(frameon=False, loc="upper left")
        ax[0].set_title(f"{nm(k)}：09:05 放空、收盤回補，累積損益（佔本金 %，不複利）", loc="left")
        ax[1].fill_between(x, c - np.maximum.accumulate(np.maximum(c, 0)), 0, color=red, alpha=.35, lw=0)
        ax[1].set_title(f"回撤（最大 {res[k]['正式：09:05 空、收盤補']['mdd']:.0f}%）", loc="left")
        y = res[k]["正式：09:05 空、收盤補"]["yearly"]
        b = ax[2].bar(list(y), list(y.values()), width=.55, color=[blue if v >= 0 else red for v in y.values()])
        ax[2].bar_label(b, [f"{v:+.0f}%" for v in y.values()], fontsize=9, color=ink, padding=2)
        ax[2].axhline(0, color="#c3c2b7", lw=1)
        ax[2].margins(y=.2)
        ax[2].set_title(f"逐年損益（佔本金 %；2020 從 6 月起、2026 到 {x[-1]:%m-%d}）", loc="left")
        for a in ax:
            tidy(a)
        F.tight_layout()
        F.savefig(img / f"{sid(k)}_0905.png", dpi=110)
        plt.close(F)
    ks = sorted(cum, key=lambda k: -res[k]["正式：09:05 空、收盤補"]["sharpe"])
    F, ax = plt.subplots(-(-len(ks) // 3), 3, figsize=(13, 2.9 * -(-len(ks) // 3)), sharey=True, sharex=True, squeeze=False)
    for a, k in zip(ax.flat, ks):
        b = res[k]["正式：09:05 空、收盤補"]
        a.plot(*cum[k], color=blue, lw=1.6)
        a.set_title(f"{nm(k)}{'（淘汰）' if b['sharpe'] < .8 else ''}\n夏普 {b['sharpe']:.2f}、每筆 {b['avg']:+.2f}%、回撤 {b['mdd']:.0f}%", loc="left", fontsize=10)
        tidy(a)
    for a in list(ax.flat)[len(ks):]:
        a.set_visible(False)
    F.suptitle("09:05 放空、收盤回補：累積損益（佔本金 %，不複利，已扣 0.33%），2020-06 起", x=.01, ha="left")
    F.tight_layout(h_pad=1.6)
    F.savefig(img / OVERVIEW, dpi=110)


def sop(only):
    global T
    from bt import report, run_pipeline
    Q.setup()
    T = json.loads((OUTD / "texts.json").read_text(encoding="utf-8"))
    X1, Z = (json.loads((OUTD / f).read_text(encoding="utf-8")) for f in ("m1.json", "oos_scan.json"))
    tr = json.loads(gzip.decompress((OUTD / "m1_trades.json.gz").read_bytes()))
    names = report._names()
    figs()
    for k in only:
        x, z = X1[k], Z[k]["oos"]
        out = run_pipeline(spec(k), lambda p, cost_mult=1.0, seed=None, k=k: run(k, p, cost_mult, seed), n_random=5, walk_forward=True)
        b, g = x["正式：09:05 空、收盤補"], out["gate"]
        ok = b["sharpe"] >= .8 and b["avg"] > 0
        g["checks"].append({"name": "09:05 放空還能賺（2020-06 起，1 分 K）", "ok": bool(ok), "detail": f"夏普 {b['sharpe']:+.2f}、每筆 {b['avg']:+.2f}%（門檻夏普 ≥ 0.8）"})
        g["pass" if ok else "fail"] += 1
        if not ok:
            g["verdict"] = "不建議"
        w = sorted(tr[k], key=lambda r: r[3])
        cs = [f"{lab}：{r[0]} {r[1]} {names.get(r[1], '')} 09:05 空，{r[3]:+.2f}%（{'停損' if r[4] else '收盤回補'}）" for lab, rs in (("最好", w[-3:][::-1]), ("最差", w[:3]), ("最近", tr[k][-4:])) for r in rs]
        md = report.build(out, conclusion=T[k]["conclusion"], optimizations=opts(x), application=T[k]["app"], cases=cs, survivorship=SURV,
                          data_check=Q.N.data_check_px() + "；09:05 版只用訊號整天查齊 1 分 K 的日子；1 分 K 程式用股性黑K已知結果核對過（夏普 2.54 vs 2.55）", live_check="沒有實盤紀錄；訊號重疊：" + "、".join(f"{n} {v}%" for n, v in z["重疊%"].items()))
        md = md.replace("## 3. 交易想法", f"### 09:05 放空版（能不能用看這張）\n\n{m1_table(x)}\n\n![09:05 放空：累積損益、回撤、逐年](img/{sid(k)}_0905.png)\n\n- 逐筆明細（09:05 版）：`data/research/reports/{sid(k)}_0905_trades.csv`\n\n## 3. 交易想法", 1)
        md += "\n## 8. 破壞與重建\n\n" + T["rounds"] + "\n\n" + T[k]["rounds"] + "\n\n" + debate(k, x, z) + "\n\n## 10. SOP\n\n" + T[k]["sop"] + "\n" + T["sop"] + "\n"
        md = md.replace("（至少 10 個；沒測的標「未測」）", "（全部實測，09:05 版）")
        print(report.save(out, md), g["verdict"])
        for c in g["checks"]:
            print("  ", c["ok"], c["name"], c["detail"], flush=True)


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    if c not in ("m1", "combo"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import research_dt50 as Q
        import research_dt50_ideas as I
    {"m1": m1, "oos": oos, "sop": sop, "mkt": mkt, "combo": combo, "figs": figs}[c](a)
