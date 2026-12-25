#!/usr/bin/env python3
"""
現行黑K／當沖放空策略的重疊率，以及「越多策略選到同一檔是否越好」（2026-12-25 使用者提問；只評估，不改任何上線設定、不下單）

跑之前寫死（2026-12-25）：
  策略：A 股性黑K、B 弱勢股急漲、L 漲停隔日黑K、G 85g、W 空族群弱勢、F 高當沖比、X 散戶擁擠力竭（盤中）；D 除權息黑K、E 狂歡開盤放空只比重疊
  「名單」＝前一晚符合條件；「成交」＝隔天開盤條件也過、實際會做的（A、B 是定案的前 10 檔；條件口徑則是全部符合的）
  共識數＝同一天同一檔被 A B L G W F 幾個策略選到（X 是盤中才知道，另外看）
  比較用同一個口徑：T+1 09:05 放空、收盤補、停損昨收 +7.5%、成本 0.23%；共識的效果要扣掉「同一天」和「同波動」才算數
  主要期間 2022 起（漲停分點 2022 起才有）；分段 2022-23、2024、2025 起
用法：python scripts/research_blackk_overlap.py pre_scorecard、pre_exhaust、pre_divid、dump（Actions，要 yahoo_adj，四次分開跑）｜m1（本機）｜fig
輸出：data/research/blackk2/overlap_signals.json.gz、overlap_need_1m.json、overlap.json
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "blackk2"
SIG = OUTD / "overlap_signals.json.gz"


def pre(which):
    """各策略的訊號（分開跑：日線、1 分 K 同時載入會把 Actions 的記憶體用完）→ /tmp/ov_*.json，每列 [交易日, 代號, 策略, 1 名單／4 成交, 早盤力竭報酬%]"""
    import research_scorecard as S
    out, since = [], {}
    if which == "scorecard":
        P = S.params()
        lu, since["L"] = S.sig_lulock(P)
        df, since["F"] = S.sig_dtfade(P)
        for k, sg in (("G", S.sig_g85(P)), ("W", S.sig_gweak(P)), ("L", lu), ("F", df)):
            for t, c, i, lo, hi in sg:
                d = S.px()[c]
                out.append((d[i + 1][0], c, k, 4 if S.short(d, i, lo, hi) else 1, None))
    elif which == "exhaust":
        out = [(d, c, "X", 4, r) for d, c, r, _ in S.exhaust_trades()] + [(d, c, "X", 1, None) for d, c in S.EX_SEEN]
        since["X"] = min(x[0] for x in out)
    else:
        for k, fn in (("D", lambda: [(x["path"][0][0], x["code"]) for x in S.exdiv_trades()]), ("E", lambda: [(x[0], x[1]) for x in S.euphoria_trades()])):
            xs = fn()
            since[k] = min(x[0] for x in xs)
            out += [(d, c, k, 4, None) for d, c in xs]
    Path(f"/tmp/ov_{which}.json").write_text(json.dumps({"since": since, "put": out}))
    print(which, len(out), since, flush=True)


def dump():
    import research_blackk2 as K
    G, N, PH, b = K.G, K.N, K.PH, K.b
    F, ci = N.feats(), {c: j for j, c in enumerate(G["codes"])}
    R0, _ = K.gross(("prev", K.STOP), "short")
    pm = N.prev(K.pool(5e7)) & K.tradable() & np.isfinite(R0)
    vol = N.prev(K.amp("abs", 60))
    t0 = G["di"][next(d for d in G["days"] if d >= K.START)]
    ctl, pool = np.full(R0.shape, np.nan), np.full(len(G["days"]), np.nan)
    volq = np.full(R0.shape, np.nan)
    for t in range(t0, len(G["days"])):          # 同一天、同波動（20 組）的股池平均：對照組
        js = np.flatnonzero(pm[t] & np.isfinite(vol[t]))
        if len(js) < 50:
            continue
        pool[t] = R0[t, js].mean()
        cut = np.quantile(vol[t, js], np.arange(1, 20) / 20)
        q = np.searchsorted(cut, vol[t, js])
        m = np.array([R0[t, js[q == g]].mean() if (q == g).any() else np.nan for g in range(20)])
        ok = np.isfinite(vol[t])
        qq = np.searchsorted(cut, vol[t, ok])
        ctl[t, ok], volq[t, ok] = m[qq], qq
    flags: dict = {}

    def put(d, c, k, v):
        if d >= K.START and c in ci and d in G["di"]:
            f = flags.setdefault((d, c), {})
            f[k] = max(f.get(k, 0), v)
    for k in "AB":                               # 1 前一晚符合、2 前一晚前 20 檔、3 隔天條件也過、4 定案前 10 檔
        s, z = K.sig(k, K.DEF[k])
        s, z = N.prev(s), N.prev(z)
        ok = K.trade_mask(k, K.DEF[k])[0] & np.isfinite(R0)
        for t in range(t0, len(G["days"]) - 1):
            js = np.flatnonzero(s[t])
            js = js[np.argsort(-z[t, js], kind="stable")]
            n = 0
            for r, j in enumerate(js):
                v = 2 if r < 20 else 1
                if ok[t, j]:
                    n += 1
                    v = 4 if n <= 10 else 3
                put(G["days"][t], G["codes"][j], k, v)
    since, exr = {}, {}
    for w in ("scorecard", "exhaust", "divid"):
        x = json.loads(Path(f"/tmp/ov_{w}.json").read_text())
        since.update(x["since"])
        for d, c, k, v, r in x["put"]:
            put(d, c, k, v)
            if r is not None:
                exr[(d, c)] = r
    VAL, dtr, r20, red = N.prev(G["VAL"]), N.prev(PH.dt_ratio()), N.prev(F["r20"]), N.prev(K.body())
    rT, luT = N.prev(K.ret1()), N.prev(b(G["C"] >= F["lu"] - 1e-9))
    f_ = lambda v, n=4: None if not np.isfinite(v) else round(float(v), n)  # noqa: E731
    have, need, rows = set(), [], []
    for f in sorted((ROOT / "data/research/intraday_1m").glob("*.json.gz")):
        have |= set(json.loads(gzip.decompress(f.read_bytes())))
    for (d, c), fl in sorted(flags.items()):
        t, j = G["di"][d], ci[c]
        rows.append([d, c, fl] + [f_(G[q][t, j]) for q in ("REF", "O", "H", "L", "C")]
                    + [f_(VAL[t, j] / 1e8, 2), f_(dtr[t, j], 3), f_(r20[t, j]), f_(red[t, j]), f_(rT[t, j]), int(luT[t, j]), f_(vol[t, j], 5),
                       f_(volq[t, j], 0), f_(R0[t, j], 5), f_(ctl[t, j], 5), int(K.tradable()[t, j]), f_(exr.get((d, c), np.nan), 3)])
        if d >= "2022-01-01" and f"{d}|{c}" not in have and any(v >= 3 for k, v in fl.items() if k in "ABLGWF") and t:
            need.append([d, c, f_(G["C"][t - 1, j])])
    cols = "d c fl REF O H L C val dtr r20 redT rT luT vol volq R ctl trd exr".split()
    X = {"cols": cols, "since": since, "last": G["days"][-1], "days": G["days"][t0:], "pool": [f_(x, 5) for x in pool[t0:]], "tw": [f_(x, 2) for x in G["TW"][t0:]],
         "rows": rows}
    SIG.write_bytes(gzip.compress(json.dumps(X, ensure_ascii=False, separators=(",", ":")).encode()))
    (OUTD / "overlap_need_1m.json").write_text(json.dumps(sorted(need, reverse=True), separators=(",", ":")), encoding="utf-8")
    print("列數", len(rows), "since", since, "缺 1 分 K（2022 起、隔天條件過）", len(need), flush=True)


# ------------------------------------------------------------------ 分析（本機，1 分 K）
S7, NM = "ABLGWFX", {"A": "股性黑K", "B": "弱勢股急漲", "L": "漲停隔日黑K", "G": "85g", "W": "空族群弱勢", "F": "高當沖比", "X": "散戶擁擠力竭", "D": "除權息黑K", "E": "狂歡開盤放空"}
CORE, COST, STOP = "ABLGWF", 0.0023, 0.075
OWN = {"A": 5, "B": 5, "L": 5, "G": 5, "W": 20, "F": 0}       # 各策略上線的進場分鐘
FROM = "2022-01-01"
PARTS = (("2022-23", "2022-01-01", "2023-12-31"), ("2024", "2024-01-01", "2024-12-31"), ("2025+", "2025-01-01", "2099"))


def bars_of(want):
    from concurrent.futures import ProcessPoolExecutor
    fs = [str(f) for f in sorted((ROOT / "data/research/intraday_1m").glob("*.json.gz")) if f.name[:7] >= "2020-06"]
    out = {}
    with ProcessPoolExecutor(4) as ex:
        for x in ex.map(_bars, fs, [{w for w in want if w[:7] == Path(f).name[:7]} for f in fs]):
            out.update(x)
    return out


def _bars(f, want):
    return {k: np.array(v[1], float) for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items() if k in want and v and v[1] and v[1][0][0] == 0}


def short_at(r, a, m, stop=STOP, entry_stop=None, exit_m=None, high=False):
    """09:m 放空（那根 1 分 K 開盤價）；回傳毛報酬，不能做＝None。r：訊號列（dict）；a：1 分 K 萬分比"""
    q = r["O"] / (1 + a[0, 1] / 1e4)
    p = q * (1 + a[:, 1:5] / 1e4)
    i = int(np.searchsorted(a[:, 0], m))
    if i >= len(a) or a[i, 0] > m + 2:
        return None
    ent, sp = p[i, 0], r["REF"] * (1 + stop)
    if (i and p[:i, 1].max() >= sp) or ent >= sp:
        return None
    if entry_stop:
        sp = min(sp, ent * (1 + entry_stop))
    z = len(a) if exit_m is None else int(np.searchsorted(a[:, 0], exit_m))
    h = np.flatnonzero(p[i:z, 1] >= sp)
    if len(h):
        j = i + int(h[0])
        return -((p[j, 1] if high else max(sp, p[j, 0] if j > i else sp)) / ent - 1)
    return -((r["C"] if z >= len(a) else p[z, 0]) / ent - 1)


def load():
    import pandas as pd
    X = json.loads(gzip.decompress(SIG.read_bytes()))
    D = pd.DataFrame(X["rows"], columns=X["cols"])
    for k in NM:
        D[k] = [f.get(k, 0) for f in D["fl"]]
    D = D[(D.d >= "2020-06-01") & D.O.notna() & D.REF.notna()].reset_index(drop=True)
    B = bars_of(set(D.d + "|" + D.c))
    rows = D.to_dict("records")
    for m in (0, 5, 20):
        D[f"r{m}"] = [np.nan if (a := B.get(r["d"] + "|" + r["c"])) is None or (x := short_at(r, a, m)) is None else x for r in rows]
    D["bar"] = [(r["d"] + "|" + r["c"]) in B for r in rows]
    # 高價股、壞資料：和 research_blackk2 同一套條件（R 有值才算能做）
    D["ok"] = D.R.notna()
    return X, D, B


def met(pnl, n=None):
    """每日損益（佔本金）→ 夏普、年化、最大回撤、最長回撤天數（不複利，和總表同口徑）"""
    x = np.asarray(pnl, float)
    e = np.r_[0, x.cumsum()]
    pk = np.maximum.accumulate(e)
    dd, run_, mx = e - pk, 0, 0
    for v in dd:
        run_ = run_ + 1 if v < -1e-12 else 0
        mx = max(mx, run_)
    return {"sharpe": x.mean() / x.std(ddof=1) * 245 ** .5 if x.std() else 0.0, "ann": x.mean() * 24500, "mdd": dd.min() * 100, "mddDays": int(mx), "worst": x.min() * 100}


def cl(g, col):
    """每筆平均、以「天」為一個樣本的 t 值（同一天一起漲跌，不能當獨立樣本）"""
    g = g[g[col].notna()]
    if len(g) < 5:
        return {"n": len(g), "avg": None, "t": None}
    s = g.groupby("d")[col].agg(["sum", "count"])
    mu = s["sum"].sum() / s["count"].sum()
    u = s["sum"] - mu * s["count"]
    se = (u ** 2).sum() ** .5 / s["count"].sum() * (len(s) / max(1, len(s) - 1)) ** .5
    return {"n": int(len(g)), "days": int(len(s)), "avg": float(mu * 100), "t": float(mu / se) if se else None}


def tab(g):
    """一組交易：09:05 口徑淨報酬、勝率、停損率、扣同日平均、扣同波動股池（開盤價口徑）、分段"""
    q = g[g.net.notna()]
    o = cl(q, "net")
    if o["avg"] is None:
        return o
    o.update(win=float((q.net > 0).mean() * 100), stop=float(q.hit.mean() * 100), dm=cl(q, "dm"), ctl=cl(g, "xs"), vol=float(q.volq.mean() + 1) * 5,
             lu=float(q.luT.mean() * 100), parts={n: cl(q[(q.d >= a) & (q.d <= z)], "net") for n, a, z in PARTS})
    return o


def prep(D):
    D = D[(D.d >= FROM) & D.ok].copy()
    D["n"] = sum((D[k] >= 4).astype(int) for k in CORE)
    D["nw"] = sum((D[k] >= 3).astype(int) for k in CORE)
    D["net"] = D.r5 - COST
    D["hit"] = D.H >= D.REF * (1 + STOP) - 1e-9        # 當天碰過停損價（日線最高價）
    D["xs"] = D.R - D.ctl
    s = D[(D.n >= 1) & D.net.notna()].groupby("d").net
    D["dm"] = D.net - D.d.map(s.mean())
    D.loc[D.n < 1, "dm"] = np.nan
    return D


def own_ret(r, k):
    """各策略照自己上線的進場時間（淨報酬）；沒有 1 分 K 的不算、另外報覆蓋率"""
    return r.exr / 100 if k == "X" else r[f"r{OWN[k]}"] - COST


def m1():
    from itertools import combinations
    X, D0, B = load()
    days = [d for d in X["days"] if d >= FROM and d <= max(D0.d)]
    D = prep(D0)
    di = {d: i for i, d in enumerate(days)}
    out = {"period": [days[0], days[-1], len(days)], "since": X["since"]}
    fin = {k: D[D[k] >= 4] for k in NM}
    out["cover"] = {k: {"n": len(v), "days": int(v.d.nunique()), "bar%": float(v.bar.mean() * 100)} for k, v in fin.items()}
    # 1 重疊率
    key = {k: set(zip(v.d, v.c)) for k, v in fin.items()}
    A0 = D0[D0.d >= FROM]
    nk = {k: set(zip(A0.d[A0[k] >= (2 if k in "AB" else 1)], A0.c[A0[k] >= (2 if k in "AB" else 1)])) for k in NM}
    wk = {k: set(zip(D.d[D[k] >= (3 if k in "AB" else 4)], D.c[D[k] >= (3 if k in "AB" else 4)])) for k in NM}
    for nm, S in (("final", key), ("night", nk), ("wide", wk)):
        out["ov_" + nm] = {a: {z: (len(S[a] & S[z]) / len(S[a]) * 100 if S[a] else None) for z in NM} for a in NM}
        out["ovn_" + nm] = {a: {z: len(S[a] & S[z]) for z in NM} for a in NM}
        out["any_" + nm] = {a: len({x for x in S[a] if any(x in S[z] for z in S7 if z != a)}) / max(1, len(S[a])) * 100 for a in NM}
    F = D[D.n >= 1]
    out["dist"] = {int(k): int(v) for k, v in F.n.value_counts().sort_index().items()}
    out["union_perday"] = float(len(F) / len(days))
    # 2 共識數 → 績效（同一口徑 09:05）
    out["byn"] = {str(k): tab(F[F.n == k]) for k in (1, 2, 3)} | {"≥2": tab(F[F.n >= 2]), "≥3": tab(F[F.n >= 3]), "≥4": tab(F[F.n >= 4])}
    W = D[D.nw >= 1]
    out["bynw"] = {str(k): tab(W[W.nw == k]) for k in (1, 2, 3)} | {"≥2": tab(W[W.nw >= 2]), "≥3": tab(W[W.nw >= 3])}
    out["within"] = {}
    for k in CORE:
        g = F[F[k] >= 4]
        a, z = g[g.n == 1], g[g.n >= 2]
        dd = g[g.net.notna()].assign(m=(g.n >= 2).astype(float))
        out["within"][k] = {"alone": tab(a), "multi": tab(z), "fe": fe(dd, ["m"])["m"], "fe_vol": fe(dd, ["m", "vol", "val", "red"])["m"]}
    out["pair"] = {a + z: tab(F[(F[a] >= 4) & (F[z] >= 4)]) for a, z in combinations(CORE, 2) if ((F[a] >= 4) & (F[z] >= 4)).sum() >= 30}
    F = F.assign(sig=["".join(k for k in CORE if r[k] >= 4) for r in F.to_dict("records")])
    out["exact"] = {c: tab(F[F.sig == c]) for c in F.sig.value_counts().index[:18]}
    gg = F[F.net.notna()].assign(m=lambda q: q.n - 1.0)
    out["reg"] = {"只看家數（同日比）": fe(gg, ["m"])["m"], "再控制波動、成交額、紅K": fe(gg, ["m", "vol", "val", "red"])["m"],
                  "控制是哪個策略": fe(gg.assign(**{f"s{k}": (gg[k] >= 4).astype(float) for k in CORE}).assign(m=(gg.n >= 2).astype(float)), ["m"] + [f"s{k}" for k in CORE])}
    # 3 每日損益
    P, cap = {}, {}
    for k in S7:
        v = fin[k].copy()
        v["y"] = own_ret(v, k)
        v = v[v.y.notna()]
        cap[k] = 10 if k in "AB" else int(np.quantile(v.groupby("d").size(), .9, method="higher"))
        s = v.groupby("d").y.sum() / cap[k]
        x = np.zeros(len(days))
        x[[di[d] for d in s.index]] = s.values
        P[k] = x
        out.setdefault("solo", {})[k] = met(x) | {"cap": cap[k], "n": len(v), "avg": float(v.y.mean() * 100), "win": float((v.y > 0).mean() * 100), "perday": len(v) / len(days),
                                                  "use": float(np.minimum(v.groupby("d").size(), cap[k]).sum() / cap[k] / len(days) * 100), "parts": pmet(x, days)}
    M = np.array([P[k] for k in S7])
    out["cap"] = cap
    pool = np.array([x if x is not None else 0.0 for d, x in zip(X["days"], X["pool"]) if d in di])
    res = np.array([x - np.polyval(np.polyfit(pool, x, 1), pool) for x in M])
    tw = np.array([x for d, x in zip(X["days"], X["tw"]) if d in di])
    twr = np.r_[0, tw[1:] / tw[:-1] - 1]
    out["corr"], out["corr_res"] = np.corrcoef(M).tolist(), np.corrcoef(res).tolist()
    out["corr_pool"], out["corr_tw"] = [float(np.corrcoef(x, pool)[0, 1]) for x in M], [float(np.corrcoef(x, twr)[0, 1]) for x in M]
    q10 = np.array([x <= np.quantile(x, .1) for x in M])
    out["tail"] = [[float((q10[i] & q10[j]).sum() / q10[i].sum() * 100) for j in range(7)] for i in range(7)]
    sub = {}
    for n in range(1, 8):
        for c in combinations(range(7), n):
            sub["".join(S7[i] for i in c)] = met(M[list(c)].mean(axis=0)) | {"oos": met(M[list(c)].mean(axis=0)[days.index(next(d for d in days if d >= "2025")):])["sharpe"]}
    out["subset"] = sub
    out["k"] = {n: {m: [float(f([v[m] for c, v in sub.items() if len(c) == n])) for f in (np.mean, np.min, np.max)] for m in ("sharpe", "ann", "mdd", "oos")} for n in range(1, 8)}
    # 4 固定資金：每天最多 10 檔、每檔 1/10，用家數門檻或家數排序選
    U = F[F.net.notna()].copy()
    out["pick"], pp = {}, {}
    rng = np.random.default_rng(1)
    U["rnd"] = rng.random(len(U))

    def port(q, w=None, top=10, col="net", order=("rnd",), asc=True):
        q = q[q[col].notna()].sort_values(["d", *order], ascending=[True] + [asc] * len(order)).groupby("d").head(top)
        y = q[col] * (1 if w is None else w(q))
        s = y.groupby(q.d).sum() / top
        x = np.zeros(len(days))
        x[[di[d] for d in s.index]] = s.values
        return x, q
    add = lambda lab, x, q, col="net": (pp.__setitem__(lab, x), out["pick"].__setitem__(lab, met(x) | {"n": len(q), "avg": float(q[col].mean() * 100), "win": float((q[col] > 0).mean() * 100),  # noqa: E731
                                                                                   "use": len(q) / len(days) * 10, "parts": pmet(x, days)}))
    add("全部訊號隨機挑 10 檔", *port(U))
    add("至少 2 個策略選到", *port(U[U.n >= 2]))
    add("至少 3 個策略選到", *port(U[U.n >= 3]))
    add("只有 1 個策略選到", *port(U[U.n == 1]))
    add("家數多的優先、挑 10 檔", *port(U.assign(o=-U.n), order=("o", "rnd")))
    out["opt"] = opts(U, D, B, days, di, P, M, port, pmet, X)
    out["attack"] = attack(F, U, fin, days, di, cap, P)
    out["pnl"] = {"days": days, **{k: [round(float(v), 6) for v in P[k]] for k in S7}, **{k: [round(float(v), 6) for v in x] for k, x in pp.items()}}
    # 逐筆：被 2 個以上策略選到的
    nm = names()
    T = F[(F.n >= 2) & F.net.notna()].sort_values("d")
    import csv
    with open(ROOT / "data/research/reports/blackk_overlap_trades.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow("日期 代號 名稱 選到的策略 家數 方向 進場 報酬%（扣成本） 碰停損價".split())
        for r in T.to_dict("records"):
            w.writerow([r["d"], r["c"], nm.get(r["c"], ""), "＋".join(NM[k] for k in r["sig"]), r["n"], "空", "09:05", round(r["net"] * 100, 2), "是" if r["hit"] else ""])
    T = T.assign(name=T.c.map(nm))
    ex = lambda g: [[r.d, r.c, r["name"], r.sig, round(r.net * 100, 2)] for _, r in g.iterrows()]  # noqa: E731
    out["cases"] = {"best": ex(T.nlargest(4, "net")), "worst": ex(T.nsmallest(4, "net")), "last": ex(T.tail(8))}
    (OUTD / "overlap.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=lambda v: v.item() if hasattr(v, "item") else str(v)), encoding="utf-8")
    return out


def pmet(x, days):
    d = np.array(days)
    return {n: {k: v for k, v in met(x[(d >= a) & (d <= z)]).items() if k in ("sharpe", "ann", "mdd")} for n, a, z in PARTS} | \
        {"y" + y: float(x[[t[:4] == y for t in days]].sum() * 100) for y in sorted({t[:4] for t in days})}


def names():
    f = sorted((ROOT / "data/daily").glob("20*.json"))[-1]
    return {c: v[0] for c, v in json.loads(f.read_text(encoding="utf-8"))["q"].items()}


def fe(g, xs):
    """同一天內比較（扣掉當天平均）的迴歸係數（%）與以天為群的 t 值"""
    g = g[g.net.notna()].copy()
    if "vol" in xs:
        g["val"], g["red"] = np.log(g.val.clip(lower=.01)), g.redT
        g = g[g[["vol", "val", "red"]].notna().all(axis=1)]
        for c in ("vol", "val", "red"):
            g[c] = (g[c] - g[c].mean()) / g[c].std()
    Z = g[xs + ["net"]].astype(float)
    Z = (Z - Z.groupby(g.d).transform("mean")).to_numpy()
    A, y = Z[:, :-1], Z[:, -1]
    iv = np.linalg.pinv(A.T @ A)
    b = iv @ A.T @ y
    e = (y - A @ b)[:, None] * A
    import pandas as pd
    s = pd.DataFrame(e).groupby(g.d.to_numpy()).sum().to_numpy()
    v = iv @ (s.T @ s) @ iv
    return {k: [float(b[i] * 100), float(b[i] / v[i, i] ** .5) if v[i, i] > 0 else None] for i, k in enumerate(xs)}


def opts(U, D, B, days, di, P, M, port, pmet, X):
    """10 個優化點（全部實測）；m＝被 2 個以上策略選到的那批"""
    o, R = {}, {}
    m = U[U.n >= 2]
    rows = m.to_dict("records")
    bar = [B[r["d"] + "|" + r["c"]] for r in rows]

    def rec(lab, x, q=None, col="net"):
        o[lab] = met(x) | {"parts": pmet(x, days)}
        if q is not None and len(q):
            o[lab] |= {"n": len(q), "avg": float(q[col].mean() * 100), "win": float((q[col] > 0).mean() * 100)}

    def var(lab, **kw):
        y = [np.nan if (v := short_at(r, a, **({"m": 5} | kw))) is None else v - COST for r, a in zip(rows, bar)]
        rec(lab, *port(m.assign(y=y), col="y"), col="y")
    # 1 進場時間 2 停損 3 出場
    for t in (1, 5, 10, 20, 30):
        var(f"重複股 09:{t:02d} 空", m=t)
    for s in (.03, .05):
        var(f"重複股 停損 進場 +{s:.0%}", entry_stop=s)
    var("重複股 不停損", stop=9.0)
    var("重複股 停損成交在那分鐘最高價", high=True)
    for z, l in ((180, "12:00"), (240, "13:00"), (260, "13:20")):
        var(f"重複股 {l} 補", exit_m=z)
    # 4 滑價、成本
    for s in (.001, .002, .003):
        rec(f"重複股 多付滑價 {s:.1%}", *port(m.assign(y=m.net - s), col="y"), col="y")
        rec(f"單一策略股 多付滑價 {s:.1%}", *port(U[U.n == 1].assign(y=U.net - s), col="y"), col="y")
    rec("重複股 成本加倍", *port(m.assign(y=m.net - COST), col="y"), col="y")
    # 5 重複股加碼：同一批股票（全部 6 策略），本金＝每天總單位數的 p90
    for lab, w in (("重複只做 1 份", np.ones(len(U))), ("重複照家數加碼", U.n.to_numpy(float)), ("重複不做", (U.n == 1).to_numpy(float)), ("只做重複", (U.n >= 2).to_numpy(float))):
        g = U.assign(w=w, y=U.net * w).groupby("d")[["w", "y"]].sum()
        x = np.zeros(len(days))
        x[[di[d] for d in g.index]] = (g.y / np.quantile(g.w[g.w > 0], .9)).values
        rec("加碼：" + lab, x)
        o["加碼：" + lab]["per_unit"] = float(g.y.sum() / g.w.sum() * 100)
    # 6 A、B 重複標籤：A 名單扣掉和 B 重複的／只留重複的（反過來也做）
    for a, z in (("A", "B"), ("B", "A")):
        q = U[U[a] >= 4]
        rec(f"{NM[a]} 原版", *port(q)), rec(f"{NM[a]} 扣掉和{NM[z]}重複的", *port(q[q[z] < 4])), rec(f"{NM[a]} 只做和{NM[z]}重複的", *port(q[q[z] >= 4]))
    # 7 共識口徑：條件符合（不限前 10 檔）、拿掉弱勢股急漲
    U2 = D[(D.nw >= 2) & D.net.notna()].assign(rnd=.5)
    rec("共識改用條件口徑（≥ 2）", *port(U2))
    nb = sum((U[k] >= 4).astype(int) for k in "ALGWF")
    rec("共識不算弱勢股急漲（≥ 2）", *port(U[nb >= 2]))
    # 8 大盤濾網、漲停、開盤位階
    td = dict(zip(X["days"][1:], X["days"]))
    twp = dict(zip(X["days"], X["tw"]))
    chg = {d: twp[td[d]] / twp[td[td[d]]] - 1 for d in days if d in td and td[d] in td}
    c1 = m.d.map(chg)
    rec("重複股 前一天加權漲 < 1% 才做", *port(m[c1 < .01])), rec("重複股 前一天加權漲 ≥ 1%", *port(m[c1 >= .01]))
    rec("重複股 排除前一天漲停", *port(m[m.luT == 0])), rec("重複股 開高 0～3%", *port(m[(m.O / m.REF - 1).between(0, .03)]))
    # 9 資金分配：等分 vs 依過去 60 天波動倒數
    for nm, ks in (("7 個", S7), ("使用者的 3 個", "AWX"), ("去掉弱勢股急漲的 6 個", "ALGWFX")):
        Q = np.array([P[k] for k in ks])
        rec(f"資金等分：{nm}", Q.mean(axis=0))
        w = np.array([[1 / max(q[max(0, t - 60):t].std(), .002) if t >= 20 else 1.0 for t in range(len(days))] for q in Q])
        rec(f"資金依波動倒數：{nm}", (Q * w / w.sum(axis=0)).sum(axis=0))
    # 10 從使用者的 3 個開始，多加一個
    for k in "LGFB":
        rec(f"3 個＋{NM[k]}", np.array([P[x] for x in "AWX" + k]).mean(axis=0))
    # 容量：09:01～09:05 成交金額（萬元）
    v = [r["O"] / (1 + a[0, 1] / 1e4) * (1 + a[(a[:, 0] >= 1) & (a[:, 0] <= 5), 4] / 1e4) @ a[(a[:, 0] >= 1) & (a[:, 0] <= 5), 5] / 10 for r, a in zip(rows, bar)]
    o["_容量萬元 p10,p50"] = [float(np.quantile(v, q)) for q in (.1, .5)]
    o["_每天重複檔數"] = m.groupby("d").size().reindex(days, fill_value=0).describe(percentiles=[.5, .9]).to_dict()
    o["_碰停損收漲停"] = [int(m.hit.sum()), int((m.hit & (m.C >= m.REF * 1.095)).sum())]
    o["_股價>1000%"] = float((m.O > 1000).mean() * 100)
    # 市場狀態（當天加權）
    ch = {d: twp[d] / twp[td[d]] - 1 for d in days if d in td}
    c = m.d.map(ch)
    o["_當天加權"] = {l: cl(m[k], "net") for l, k in (("漲≥1%", c >= .01), ("0～1%", (c >= 0) & (c < .01)), ("−1～0%", (c < 0) & (c > -.01)), ("跌≥1%", c <= -.01))}
    return o



def attack(F, U, fin, days, di, cap, P):
    """破壞：拿掉某一個策略後家數還有沒有用、A/B 重複和單獨比、和 X 重複、隨機抽同樣檔數、固定 20 份資金"""
    o = {"拿掉一個": {}, "重複−單獨": {}, "X重複": {}}
    for k in ("", *CORE, "BL"):
        ks = [x for x in CORE if x not in k]
        q = U.assign(q=sum((U[x] >= 4).astype(int) for x in ks))
        q = q[(q.q >= 1) & ((q.L < 4) if "L" in k else True)]
        q["m"] = (q.q >= 2).astype(float)
        q["dm"] = q.net - q.groupby("d").net.transform("mean")
        o["拿掉一個"][k or "全部"] = {"one": cl(q[q.q == 1], "net"), "two": cl(q[q.q >= 2], "net"), "fe": fe(q, ["m"])["m"], "fe_vol": fe(q, ["m", "vol", "val", "red"])["m"],
                                  "xs1": cl(q[q.q == 1], "xs"), "xs2": cl(q[q.q >= 2], "xs")}
    for a in CORE:
        for z in CORE:
            q = U[U[a] >= 4]
            if a != z and (q[z] >= 4).sum() >= 60:
                q = q.assign(m=(q[z] >= 4).astype(float))
                o["重複−單獨"][a + "|" + z] = {"dup": cl(q[q.m == 1], "net"), "no": cl(q[q.m == 0], "net"), "fe": fe(q, ["m"])["m"], "fe_vol": fe(q, ["m", "vol", "val", "red"])["m"]}
    x = fin["X"].assign(net=lambda q: q.exr / 100)
    for k in ("A", "W", "G", "B"):
        o["X重複"][k] = {"dup": cl(x[x[k] >= 4], "net"), "no": cl(x[x[k] < 4], "net")}
    x = x.assign(q=sum((x[k] >= 4).astype(int) for k in CORE))
    o["X重複"]["任一"] = {"dup": cl(x[x.q >= 1], "net"), "no": cl(x[x.q == 0], "net")}
    # 隨機：每天從全部訊號抽和「≥2 家」一樣多檔，1000 次的每筆平均
    rng, need = np.random.default_rng(7), U[U.n >= 2].groupby("d").size()
    g = {d: v.to_numpy() for d, v in U.groupby("d").net}
    s = np.array([sum(rng.choice(g[d], n, replace=False).sum() for d, n in need.items()) for _ in range(1000)]) / need.sum() * 100
    o["隨機抽"] = {"mean": float(s.mean()), "p99": float(np.quantile(s, .99)), "max": float(s.max()), "real": float(U[U.n >= 2].net.mean() * 100)}
    # 固定 20 份資金、每檔 1 份：先到先得（進場時間早的先，同時間隨機）；每天最多 20 份
    o["20份"] = {}
    for ks in ("A", "AW", "AWX", "ALWX", "AGWX", "ABWX", "AFWX", "ALGWX", "ALGWFX", "ABLGWFX"):
        for sl, one in ((0.0, ""), (.002, ""), (0.0, "AW"), (0.0, "ABLGWFX")):      # one：這幾個策略之間同一檔只押 1 份（留先進場的）
            if one and ks not in ("AWX", "ALWX"):
                continue
            pnl, use, dup = np.zeros(len(days)), np.zeros(len(days)), 0
            tr = []
            for i_, k in enumerate(sorted(ks, key=lambda k: "FLAGBWX".index(k))):
                v = fin[k]
                y = own_ret(v, k) - sl
                tr += [(d, i_, rng.random(), r, c) for d, c, r in zip(v.d, v.c, y) if np.isfinite(r)]   # 同一批隨機排，不能照報酬排
            seen, held = {}, {}
            for d, i_, _, r, c in sorted(tr):
                i = di[d]
                k = sorted(ks, key=lambda k: "FLAGBWX".index(k))[i_]
                if one and k in one and any(z in one for z in held.get((d, c), "")):
                    continue
                if use[i] < 20:
                    held[(d, c)] = held.get((d, c), "") + k
                    use[i] += 1
                    pnl[i] += r / 20
                    seen[(d, c)] = seen.get((d, c), 0) + 1
            o["20份"][ks + ("" if not sl else "＋滑價0.2%") + ("" if not one else "｜弱勢重複押 1 份" if one == "AW" else "｜同檔一律押 1 份")] = met(pnl) | {"use": float(use.mean()), "p90": float(np.quantile(use, .9)), "max": float(use.max()), "full": int((use >= 20).sum()),
                "n": len(tr), "avg": float(np.mean([x[3] for x in tr]) * 100), "win": float(np.mean([x[3] > 0 for x in tr]) * 100), "dupdays": len({d for (d, _), v in seen.items() if v > 1}), "dup": sum(v > 1 for v in seen.values()), "parts": pmet(pnl, days)}
    return o



def fig():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    have = {f.name for f in fm.fontManager.ttflist}
    plt.rcParams.update({"font.family": [f for f in ("Noto Sans CJK TC", "Noto Sans CJK JP", "WenQuanYi Zen Hei") if f in have] or "sans-serif", "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#c3c2b7", "xtick.color": "#52514e", "ytick.color": "#52514e", "text.color": "#0b0b0b",
                         "axes.grid": True, "grid.color": "#e8e7e1", "grid.linewidth": .6, "axes.axisbelow": True, "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb"})
    o = json.loads((OUTD / "overlap.json").read_text(encoding="utf-8"))
    C = ["#257de0", "#f47230", "#00b894"]
    f, ax = plt.subplots(1, 2, figsize=(14, 6), gridspec_kw={"width_ratios": [1.25, 1]})
    M = np.array([[o["ov_final"][a][z] for z in S7] for a in S7])
    np.fill_diagonal(M, np.nan)
    ax[0].imshow(M, cmap=matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#f4f8fd", "#257de0"]), vmin=0, vmax=25, aspect="auto")
    for i in range(7):
        for k in range(7):
            ax[0].text(k, i, "—" if i == k else f"{M[i, k]:.1f}%", ha="center", va="center", fontsize=11, color="#fff" if M[i, k] > 15 else "#0b0b0b")
    ax[0].set_xticks(range(7), [NM[k] for k in S7], rotation=25, ha="right"), ax[0].set_yticks(range(7), [NM[k] for k in S7])
    ax[0].grid(False), ax[0].set_title("這一列的策略，有多少比例也被那一欄選到（定案名單）", loc="left", fontsize=12)
    lab = [("1", "1 個策略"), ("2", "2 個策略"), ("≥3", "3 個以上")]
    b = [o["byn"][k] for k, _ in lab]
    ax[1].bar(range(3), [x["avg"] for x in b], width=.5, color=C[0])
    ax[1].errorbar(range(3), [x["avg"] for x in b], yerr=[1.96 * x["avg"] / x["t"] for x in b], fmt="none", ecolor="#52514e", capsize=4, lw=1.2)
    for i, x in enumerate(b):
        ax[1].text(i + .06, x["avg"] + .02, f"{x['avg']:+.2f}%", fontsize=12, va="bottom")
    ax[1].set_xticks(range(3), [f"{n}\n{x['n']:,} 筆" for (_, n), x in zip(lab, b)]), ax[1].axhline(0, color="#898781", lw=1), ax[1].grid(axis="x", visible=False)
    ax[1].set_title("同一檔被幾個策略選到 → 每筆平均（扣成本 %，直線是 95% 區間）", loc="left", fontsize=12)
    f.suptitle(f"黑K／當沖放空策略重疊　{o['period'][0]}～{o['period'][1]}", x=.01, ha="left", fontsize=14)
    f.tight_layout(), f.savefig(ROOT / "docs/research/img/blackk_overlap.png", dpi=130), plt.close(f)

    days = o["pnl"]["days"]
    x = [np.datetime64(d) for d in days]
    q = {n: np.mean([o["pnl"][k] for k in ks], axis=0) * 100 for n, ks in (("股性黑K＋空族群弱勢＋散戶擁擠力竭", "AWX"), ("再加漲停隔日黑K", "ALWX"), ("7 個全做", S7))}
    f, ax = plt.subplots(3, 1, figsize=(13, 11), gridspec_kw={"height_ratios": [2, 1, 1.2]})
    tw = {r[0]: r[4] for r in json.loads((ROOT / "data/research/yahoo/_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    ds = sorted(tw)
    r = {d: (tw[d] / tw[p] - 1) * 100 for p, d in zip(ds, ds[1:])}
    ax[0].plot(x, np.cumsum([r.get(d, 0) for d in days]), color="#898781", lw=1.5, label="加權指數（每日漲跌累加，不含息）")
    ys = sorted({d[:4] for d in days})
    for i, (n, v) in enumerate(q.items()):
        e = v.cumsum()
        ax[0].plot(x, e, color=C[i], lw=2, label=n)
        ax[1].plot(x, e - np.maximum(np.maximum.accumulate(e), 0), color=C[i], lw=1.5)
        h = [v[[d[:4] == y for d in days]].sum() for y in ys]
        bb = ax[2].bar(np.arange(len(ys)) + (i - 1) * .27, h, width=.24, color=C[i])
        ax[2].bar_label(bb, fmt="%.0f", fontsize=9, padding=2)
    ax[0].legend(frameon=False, loc="upper left"), ax[0].set_title("累積損益（% 佔本金，資金等分給各策略、不複利）", loc="left")
    ax[1].set_title("回撤（% 佔本金）", loc="left"), ax[2].set_title("逐年報酬（%）", loc="left")
    ax[2].set_xticks(range(len(ys)), ys), ax[2].grid(axis="x", visible=False), ax[2].axhline(0, color="#898781", lw=1)
    f.tight_layout(), f.savefig(ROOT / "docs/research/img/blackk_overlap_equity.png", dpi=120), plt.close(f)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        pre(a[4:]) if a.startswith("pre_") else globals()[a]()
