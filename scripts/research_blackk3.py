#!/usr/bin/env python3
"""
股性黑K 重做（2026-12-29 使用者的兩步驟想法）：先挑常態「日內同向波動」的股票，再判斷當天偏黑或偏紅。研究用、只算不下單
事前登記 docs/research/blackk3/prereg.md
  scan   日線（只有 Actions 有 yahoo_adj）：第一步的延續性、和波動的關係；第二步的因子排名相關；合成分數的空、多組合 → data/research/blackk3/scan.json
  rows   候選股逐筆特徵（2020-03 起，給本機接 1 分 K、分點用）→ data/research/blackk3/rows.json.gz
時點：t＝交易日；特徵都是 T＝t−1 收盤或當晚公布的，只有「今天跳空」是 t 開盤才知道
"""
from __future__ import annotations

import bisect
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "blackk3"
START, IS_END, COST, TOP, W = "2014-07-01", "2019-12-31", 0.0033, 10, 60


def setup():
    global Q, X, G, F, N, P, PH, B, prev
    import research_dt50 as Q
    Q.setup()
    X, G, F, N, P, PH, B = Q.I.X, Q.G, Q.F, Q.N, Q.P, Q.PH, Q.B
    prev = N.prev


def rm(x, n, mp=.9):
    return P.rmean(x, n, int(n * mp))


def traits():
    """第一步：T−59～T 的股性（T 收盤知道）"""
    body = X["intr"]
    with np.errstate(invalid="ignore", divide="ignore"):
        rng = np.where(np.isfinite(body), (G["H"] - G["L"]) / G["O"], np.nan)
        eff = np.where(rng > 0, np.abs(body) / rng, np.where(np.isfinite(rng), 0.0, np.nan))
        ok = np.isfinite(eff)
        f = lambda m: np.where(ok, m.astype(float), np.nan)  # noqa: E731
        return {"同向度": rm(np.abs(body), W) / rm(rng, W), "同向日比例": rm(f(eff >= .6), W), "大同向日比例": rm(f((eff >= .6) & (np.abs(body) >= .03)), W),
                "平均實體": rm(np.abs(body), W), "黑K平均幅度": B.amp("black", W), "收黑比例": rm(f(body < 0), W), "平均帶號實體": rm(body, W)}, eff


def factors(TR):
    """第二步：方向因子（T 收盤或當晚知道；X 開頭「今天跳空」是 t 開盤知道）"""
    V, VAL, C, L, H, O, A = (G[k] for k in ("V", "VAL", "C", "L", "H", "O", "A"))
    body = X["intr"]
    red = np.nan_to_num(X["red"]).astype(float)
    run = np.zeros(red.shape)
    for t in range(1, len(red)):
        run[t] = np.where(red[t] > 0, np.maximum(run[t - 1], 0) + 1, np.minimum(run[t - 1], 0) - 1)
    M, S = PH.margin_bal(), PH.short_bal()
    lagn = lambda x, k: np.vstack([np.full((k, x.shape[1]), np.nan), x[:-k]])  # noqa: E731
    with np.errstate(invalid="ignore", divide="ignore"):
        D = {"量比": X["vr20"], "昨量比前量": V / lagn(V, 1), "成交值": VAL, "T日實體": body, "T日漲跌": X["r1"], "T日跳空": X["on"],
             "收盤位置": np.where(H > L, (C - L) / (H - L), np.nan), "上影線": X["us"], "5日漲幅": F["r5"], "20日漲幅": F["r20"], "離60日高": A / P.rmax(A, 60) - 1,
             "近5日實體": rm(body, 5, .8), "近20日實體": rm(body, 20), "連紅天數": run, "收黑比例60": TR["收黑比例"], "平均帶號實體60": TR["平均帶號實體"],
             "當沖比": PH.dt_ratio(), "融資5日變化": M / lagn(M, 5) - 1, "券資比": S / np.where(M > 0, M, np.nan), "外資占量": PH.insti_share(0), "投信占量": PH.insti_share(1),
             "同族漲跌": PH.peer_ret(), "平均實體60": TR["平均實體"], "同向度60": TR["同向度"], "大同向日比例60": TR["大同向日比例"], "黑K平均幅度60": TR["黑K平均幅度"]}
    D = {k: prev(np.asarray(v, float)) for k, v in D.items()}
    D["今天跳空"] = X["on"]
    return D


def rank(x, m):
    """每天在 m 裡面排名，換成 −0.5～0.5"""
    r = pd.DataFrame(np.where(m, x, np.nan)).rank(axis=1)
    return (r.sub(r.mean(axis=1), axis=0)).div(r.count(axis=1), axis=0).to_numpy()


def stat(v, days, lo, hi):
    s = np.array([lo <= d <= hi for d in days]) & np.isfinite(v)
    w = v[s]
    return None if len(w) < 30 else [round(float(w.mean()), 5), round(float(w.mean() / (w.std(ddof=1) / len(w) ** .5)), 2), int(len(w))]


SP = (("內", START, IS_END), ("外", "2020-01-01", "2099"), ("2024起", "2024-01-01", "2099"))


def daily_ic(a, b_):
    """兩個排名矩陣的逐日相關"""
    ok = np.isfinite(a) & np.isfinite(b_)
    n = ok.sum(1)
    a, b_ = np.where(ok, a, 0), np.where(ok, b_, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        ma, mb = a.sum(1) / n, b_.sum(1) / n
        cv = (a * b_).sum(1) / n - ma * mb
        r = cv / np.sqrt(((a * a).sum(1) / n - ma ** 2) * ((b_ * b_).sum(1) / n - mb ** 2))
    return np.where(n >= 20, r, np.nan)


def grp(x, m, y, q=5):
    """每天在 m 裡依 x 分 q 組，y 的逐日平均 → (天, 組)"""
    out = np.full((len(x), q), np.nan)
    for t in np.flatnonzero(m.any(1)):
        js = np.flatnonzero(m[t] & np.isfinite(x[t]) & np.isfinite(y[t]))
        if len(js) < q * 4:
            continue
        g = np.argsort(np.argsort(x[t, js])) * q // len(js)
        out[t] = np.bincount(g, y[t, js], q) / np.bincount(g, minlength=q)
    return out


def port(sc, m, side, top=TOP, cost=COST):
    """每天 m 裡 sc 最高 top 檔、每檔 1/top；回傳 (每日損益, 逐筆)"""
    R = Q.gross()[0 if side < 0 else 1]
    m = m & np.isfinite(R) & np.isfinite(sc)
    pnl, tr = np.zeros(len(R)), []
    for t in np.flatnonzero(m.any(1)):
        js = np.flatnonzero(m[t])
        if len(js) > top:
            js = js[np.argsort(-sc[t, js], kind="stable")[:top]]
        r = R[t, js] - cost
        pnl[t] = r.sum() / top
        tr += [(t, int(j), float(x)) for j, x in zip(js, r)]
    return pnl, tr


def perf(pnl, tr, days, label=""):
    o = {}
    for nm, lo, hi in SP + (("全", START, "2099"),):
        s = np.array([lo <= d <= hi for d in days])
        v = pnl[s]
        t = [x[2] for x in tr if s[x[0]]]
        c = np.cumsum(v)
        o[nm] = {"夏普": round(float(v.mean() / v.std(ddof=1) * 245 ** .5), 2) if v.std() > 0 else None, "每筆%": round(float(np.mean(t)) * 100, 3) if t else None,
                 "勝率": round(float(np.mean(np.array(t) > 0)) * 100, 1) if t else None, "n": len(t), "年%": round(float(v.mean() * 24500), 1),
                 "DD%": round(float((c - np.maximum.accumulate(np.maximum(c, 0))).min() * 100), 1)}
    print(f"{label:34s} " + " | ".join(f"{k} 夏普 {v['夏普']} 每筆 {v['每筆%']} n {v['n']}" for k, v in o.items()), flush=True)
    return o


def pools(TR, base):
    z = lambda k: prev(X["zs"](TR[k]))  # noqa: E731
    with np.errstate(invalid="ignore"):
        return {"全股池": base, "大同向日比例 Z>1（主定義）": base & (z("大同向日比例") > 1), "同向日比例 Z>1": base & (z("同向日比例") > 1), "同向度 Z>1": base & (z("同向度") > 1),
                "平均實體 Z>1": base & (z("平均實體") > 1), "黑K平均幅度 Z>1（現行、不看紅黑）": base & (z("黑K平均幅度") > 1),
                "現行（黑K幅度 Z>1＋收紅）": base & (z("黑K平均幅度") > 1) & prev(X["red"])}


def scan():
    setup()
    days, D0 = G["days"], bisect.bisect_left(G["days"], START)
    TR, eff = traits()
    base = Q.base_mask(-1) & np.isfinite(X["intr"]) & ~prev(X["isld"])
    y = np.where(base, X["intr"], np.nan)
    U = X["pool"]
    out: dict = {"期間": [START, days[-1]], "檔數": len(G["codes"])}
    # ---- 第一步：延續性（T 的股性 vs 之後 20 天不重疊的股性）、和波動的關係
    st = {}
    body = X["intr"]
    fut = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        rng = np.where(np.isfinite(body), (G["H"] - G["L"]) / G["O"], np.nan)
        ok = np.isfinite(eff)
        f = lambda m: np.where(ok, m.astype(float), np.nan)  # noqa: E731
        src = {"同向度": None, "同向日比例": f(eff >= .6), "大同向日比例": f((eff >= .6) & (np.abs(body) >= .03)), "平均實體": np.abs(body),
               "收黑比例": f(body < 0), "平均帶號實體": body}
        lead = lambda x: np.vstack([x[20:], np.full((20, x.shape[1]), np.nan)])  # noqa: E731
        for k, s in src.items():
            fut[k] = lead(rm(np.abs(body), 20) / rm(rng, 20)) if s is None else lead(rm(s, 20))
        bk = np.where(ok, (body < 0).astype(float), np.nan)
        fut["黑K平均幅度"] = lead(rm(np.where(ok, np.where(body < 0, -body, 0), np.nan), 20) / np.maximum(rm(bk, 20), .05))
    sub = np.zeros(U.shape, bool)
    sub[D0::20] = True
    vq = rank(TR["平均實體"], U & sub)
    for k in TR:
        a, c = rank(TR[k], U & sub), rank(fut[k], U & sub)
        st[k] = {"下20天還在（排名相關）": {n: stat(daily_ic(a, c), days, lo, hi) for n, lo, hi in SP}, "和波動（平均實體）的相關": stat(daily_ic(a, vq), days, START, "2099")}
        g = grp(TR[k], U & sub, fut[k])
        st[k]["下20天五組平均（低→高）"] = [round(float(np.nanmean(g[:, i])), 4) for i in range(5)]
        print(k, st[k], flush=True)
    # 扣掉波動：同一個波動 20 等分裡，同向日比例還延續嗎
    out["第一步"] = st
    res = np.full(U.shape, np.nan)
    ref = np.full(U.shape, np.nan)
    for t in np.flatnonzero((U & sub).any(1)):
        js = np.flatnonzero(U[t] & np.isfinite(TR["同向日比例"][t]) & np.isfinite(fut["同向日比例"][t]) & np.isfinite(TR["平均實體"][t]))
        if len(js) < 100:
            continue
        q = np.argsort(np.argsort(TR["平均實體"][t, js])) * 20 // len(js)
        for src_, dst in ((TR["同向日比例"], res), (fut["同向日比例"], ref)):
            v = src_[t, js]
            dst[t, js] = v - (np.bincount(q, v, 20) / np.bincount(q, minlength=20))[q]
    out["同向日比例扣掉波動後的延續"] = {n: stat(daily_ic(rank(res, U & sub), rank(ref, U & sub)), days, lo, hi) for n, lo, hi in SP}
    print("扣波動後延續", out["同向日比例扣掉波動後的延續"], flush=True)
    # ---- 核心對質：各股性分 5 組，隔天開→收；波動 × 同向 雙重分組
    q5 = {}
    for k in TR:
        g = grp(prev(TR[k]), base, y)
        q5[k] = {n: [round(float(np.nanmean(g[[lo <= d <= hi for d in days], i]) * 100), 3) for i in range(5)] for n, lo, hi in SP}
        for c, cm in (("收紅", prev(X["red"])), ("收黑", prev(X["black"]))):
            g = grp(prev(TR[k]), base & cm, y)
            q5[k][f"T日{c}"] = {n: [round(float(np.nanmean(g[[lo <= d <= hi for d in days], i]) * 100), 3) for i in range(5)] for n, lo, hi in SP}
        print("五組 隔天開→收%", k, q5[k], flush=True)
    out["五組隔天開收"] = q5
    fm = {}
    # Fama-MacBeth：每天用排名回歸隔天開→收
    D = factors(TR)
    for lab, cols, cm in (("全股池", ["平均實體60", "同向度60", "收黑比例60", "黑K平均幅度60", "T日實體"], base),
                          ("T日收紅", ["平均實體60", "同向度60", "收黑比例60", "黑K平均幅度60", "T日實體"], base & prev(X["red"])),
                          ("T日收紅、不放平均實體", ["同向度60", "收黑比例60", "黑K平均幅度60", "T日實體"], base & prev(X["red"]))):
        Z = [rank(D[c], cm) for c in cols]
        co = np.full((len(days), len(cols)), np.nan)
        for t in range(D0, len(days)):
            js = np.flatnonzero(cm[t] & np.isfinite(y[t]) & np.all([np.isfinite(z[t]) for z in Z], axis=0))
            if len(js) < 60:
                continue
            A_ = np.column_stack([np.ones(len(js))] + [z[t, js] for z in Z])
            co[t] = np.linalg.lstsq(A_, y[t, js] * 100, rcond=None)[0][1:]
        fm[lab] = {c: {n: stat(co[:, i], days, lo, hi) for n, lo, hi in SP} for i, c in enumerate(cols)}
        print("回歸", lab, fm[lab], flush=True)
    out["回歸"] = fm
    # ---- 第二步：因子排名相關
    PL = pools(TR, base)
    ic = {}
    for pn, m in PL.items():
        ry = rank(y, m)
        n_ = m[D0:].sum(1)
        ic[pn] = {"每天檔數中位": float(np.median(n_)), "隔天開→收%": {n: stat(np.nanmean(np.where(m, y, np.nan), axis=1) * 100, days, lo, hi) for n, lo, hi in SP},
                  "因子": {k: {n: stat(daily_ic(rank(v, m), ry), days, lo, hi) for n, lo, hi in SP} for k, v in D.items()}}
        print(pn, ic[pn]["每天檔數中位"], ic[pn]["隔天開→收%"], flush=True)
        for k, v in ic[pn]["因子"].items():
            print("   ", k, v, flush=True)
    out["因子"] = ic
    # ---- 合成（方向照各股池樣本內、|t| ≥ 3），空最高 10、多最低 10
    pf, use = {}, {}
    for pn, m in PL.items():
        for ver, ks in (("前一晚", [k for k in D if k != "今天跳空"]), ("加開盤跳空", list(D))):
            w = {k: -np.sign(ic[pn]["因子"][k]["內"][0]) for k in ks if ic[pn]["因子"][k]["內"] and abs(ic[pn]["因子"][k]["內"][1]) >= 3}
            use[f"{pn}｜{ver}"] = {k: float(v) for k, v in w.items()}
            if not w:
                continue
            Z = np.nansum([rank(D[k], m) * s for k, s in w.items()], axis=0)
            Z = np.where(m, Z, np.nan)
            pf[f"{pn}｜{ver}｜空前10"] = perf(*port(Z, m, -1), days, f"{pn}｜{ver}｜空")
            pf[f"{pn}｜{ver}｜多前10"] = perf(*port(-Z, m, 1), days, f"{pn}｜{ver}｜多")
            pf[f"{pn}｜{ver}｜分數排名相關"] = {n: stat(daily_ic(rank(Z, m), rank(y, m)), days, lo, hi) for n, lo, hi in SP}
            g = grp(Z, m, y)
            pf[f"{pn}｜{ver}｜五組開→收%"] = {n: [round(float(np.nanmean(g[[lo <= d <= hi for d in days], i]) * 100), 3) for i in range(5)] for n, lo, hi in SP}
            print("   ", pf[f"{pn}｜{ver}｜分數排名相關"], pf[f"{pn}｜{ver}｜五組開→收%"], flush=True)
        pf[f"{pn}｜照黑K幅度排｜空前10"] = perf(*port(prev(TR["黑K平均幅度"]), m, -1), days, f"{pn}｜照黑K幅度排｜空")
    out["合成"], out["合成用的因子"] = pf, use
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "scan.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def rows():
    setup()
    days = G["days"]
    TR, _ = traits()
    base = Q.base_mask(-1) & np.isfinite(X["intr"]) & ~prev(X["isld"])
    D = factors(TR)
    PL = pools(TR, base)
    m = np.zeros(base.shape, bool)
    for k in PL:
        if k != "全股池":
            m |= PL[k]
    m[:bisect.bisect_left(days, "2020-03-02")] = False
    cols = ["d", "t0", "c", "REF", "O", "H", "L", "C", "量20", "昨量", "股池"] + list(D)
    names = [k for k in PL if k != "全股池"]
    v20 = prev(F["v20"])
    Vp = prev(G["V"])
    f = lambda v: None if not np.isfinite(v) else float(f"{v:.5g}")  # noqa: E731
    out = []
    for t in np.flatnonzero(m.any(1)):
        for j in np.flatnonzero(m[t]):
            out.append([days[t], days[t - 1], G["codes"][j]] + [f(G[q][t, j]) for q in ("REF", "O", "H", "L", "C")] + [f(v20[t, j]), f(Vp[t, j]), sum(1 << i for i, k in enumerate(names) if PL[k][t, j])]
                       + [f(D[k][t, j]) for k in D])
    print("列數", len(out), flush=True)
    raw = gzip.compress(json.dumps({"cols": cols, "pools": names, "rows": out}, ensure_ascii=False, separators=(",", ":")).encode())
    print("大小 MB", len(raw) / 1e6, flush=True)
    (OUTD / "rows.json.gz").write_bytes(raw)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        {"scan": scan, "rows": rows}[a]()
