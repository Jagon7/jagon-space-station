#!/usr/bin/env python3
"""
每週檢討的長期對照表（2026-12-31；只研究）：把 weekly_missed.py 的同一套規則放到 2020-01 起的全市場日線，
每個條件「只被這一條擋掉」的股票、每個因子，樣本內（2023 以前）與樣本外（2024 起）各算一次 → data/research/weekly_missed/long.json（每週報告直接附上）
資料：/mnt/project-files/research/essfac/px_1..4.npz（日線）、dt_hist（當沖量）、margin_stock_*（融資融券）、disposal_hist（處置）、limitup_brokers（2022 起）、otc_index
和線上不同的地方：沒有逐日「暫停先賣後買」名單、沒有法人買賣超（股性黑K 偏黑分數少 2 項）、發行股數和族群成員用現在的；開盤口徑
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import essfac_lib as EL  # noqa: E402
import limitup_lock as LL  # noqa: E402
import research_weekly_missed_check as CK  # noqa: E402
import weekly_missed as W  # noqa: E402
from research_px import limits  # noqa: E402

FROM, CUT = "2020-01-01", "2024-01-01"
OUT = W.OUT / "long.json"
_j = W.R.V._json


def build() -> dict:
    G = CK.px()
    a = int(np.searchsorted(G["days"], "2019-08-01"))
    days, codes = [str(x) for x in G["days"][a:]], [str(c) for c in G["codes"]]
    keep = [j for j, c in enumerate(codes) if len(c) == 4 and c.isdigit() and c[0] != "0"]
    codes = [codes[j] for j in keep]
    M = {k: np.where(G["BAD"][a:][:, keep], np.nan, G[k][a:][:, keep]) for k in ("O", "H", "L", "C", "REF")}
    vol = G["V"][a:][:, keep].astype(float)
    M["tw"] = [float(x) for x in G["tw"][a:]]
    del G
    S, ci = M["C"].shape, {c: j for j, c in enumerate(codes)}
    M["V"] = np.where(np.isfinite(M["C"]), vol / 1000, np.nan)
    M["days"], M["codes"], M["ci"], M["names"] = days, codes, ci, {}
    C = M["C"]
    with np.errstate(invalid="ignore", divide="ignore"):
        M["VAL"] = C * vol
        M["r1"], M["intr"], M["on"] = C / M["REF"] - 1, C / M["O"] - 1, M["O"] / M["REF"] - 1
        halt = ~np.isfinite(C) & (np.cumsum(np.isfinite(C), axis=0) > 0)
        M["on"][halt], M["intr"][halt] = 0.0, 0.0
        M["on"][np.abs(M["on"]) > .11], M["intr"][np.abs(M["intr"]) > .25] = np.nan, np.nan
        M["G"] = C - M["REF"]
        up, dn = limits(M["REF"], .10)
        M["lu"], M["ld"] = up * (1 - W.R.V.TOL), dn * (1 + W.R.V.TOL)
        cum = np.cumsum(np.log1p(np.nan_to_num(M["r1"])), axis=0)
        for k in (5, 20):
            x = np.full(S, np.nan)
            x[k:] = np.exp(cum[k:] - cum[:-k]) - 1
            M[f"r{k}"] = x
        for nm, src in (("val20", M["VAL"]), ("v20", M["V"])):
            cs = np.vstack([np.zeros(S[1]), np.cumsum(np.nan_to_num(src), 0)])
            x = np.full(S, np.nan)
            x[19:] = (cs[20:] - cs[:-20]) / 20
            M[nm] = x
        M["pool"] = (M["VAL"] > 5e7) & (C >= 10)
        cs, bad = np.vstack([np.zeros(S[1]), np.cumsum(np.nan_to_num(C), 0)]), np.vstack([np.zeros(S[1]), np.cumsum(~np.isfinite(C), 0)])
        ma = np.full(S, np.nan)
        ma[19:] = np.where(bad[20:] - bad[:-20] == 0, (cs[20:] - cs[:-20]) / 20, np.nan)
        M["ext"] = C / ma - 1
        g = M["on"].copy()
        g[~np.isfinite(C)] = np.nan
        M["gap"] = g
        sp = M["REF"] * (1 + W.STOP)
        x = np.where(M["H"] >= sp, sp, C)
        ret = (-(x / M["O"] - 1) - W.COST) * 100
        ret[(M["O"] >= sp) | ~np.isfinite(g) | (np.abs(M["r1"]) > .11)] = np.nan
        M["ret"] = ret
        T, has = EL.dt_mat(days, codes)
        amt = T * C
        M["dtr"] = np.where(has[:, None], np.where(np.isfinite(T), T / vol, np.where(3e7 / M["VAL"] <= .05, 0.0, np.nan)), np.nan)
        shr = _j(W.DATA / "strategy" / "shares.json", {}).get("shares") or {}
        M["turn"] = vol / np.array([float(shr.get(c) or np.nan) for c in codes])
        del amt, T
    mg, sh = np.full(S, np.nan), np.full(S, np.nan)
    import gzip
    di = {d: i for i, d in enumerate(days)}
    for n in ("margin_stock_hist", "margin_stock_recent"):
        d = json.load(gzip.open(W.DATA / "research" / f"{n}.json.gz"))
        ix = [di.get(x) for x in d["days"]]
        for c, rows in d["codes"].items():
            if c in ci:
                for i, r in zip(ix, rows):
                    if i is not None and r and r[0] is not None:
                        mg[i, ci[c]], sh[i, ci[c]] = r[0], r[SHORT]
    M["MG"], M["SH"], M["MB"] = mg, sh, mg
    M["FI"], M["IT"] = np.full(S, np.nan), np.full(S, np.nan)
    D = np.zeros(S, bool)
    sp_ = [r[:3] for r in _j(W.DATA / "strategy" / "disposition.json", {}).get("items", [])] + [[r[1], r[3], r[4]] for r in _j(W.DATA / "research" / "disposal_hist.json", {}).get("rows", [])]
    da = np.array(days)
    for c, x, y in sp_:
        if c in ci and y >= days[0]:
            D[np.searchsorted(da, x):np.searchsorted(da, y, "right"), ci[c]] = True
    M["DIS"], M["nosell"] = D, [None] * len(days)
    L = set()
    for v in json.loads((W.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"].values():
        L |= {tuple(sorted({ci[c] for c in lf["codes"] if c in ci})) for lf in v["leaves"].values()}
    M["groups"] = [np.array(x) for x in sorted(L) if len(x) >= 5]
    M["otc"] = {r[0]: r[4] for r in _j(W.DATA / "research" / "otc_index.json", [])}
    M["par"], M["store"] = _j(W.DATA / "strategy" / "daytrade_params.json", {}).get("current"), LL.Store()
    import theme_groups as TG
    M["tg"] = {k: [ci[c] for c in cs if c in ci] for k, cs in (TG.weak_groups(W.DATA) or {}).items()}
    return M


SHORT = 4   # margin_stock 的欄位：[融資餘額, 買進, 賣出, ?, 融券餘額]；main 會用重疊日核對


def slim(M):
    """judge 只看前後 130 天，切小塊給 entry_score.pre 用（它對整段算平均，全長會很慢）"""
    keys = [k for k, v in M.items() if isinstance(v, np.ndarray) and v.ndim == 2]

    def cut(t):
        a = max(0, t - 200)
        m = {**M, **{k: M[k][a:t + 1] for k in keys}, "days": M["days"][a:t + 1], "tw": M["tw"][a:t + 1], "nosell": M["nosell"][a:t + 1]}
        return m, t - a
    return cut


_G: dict = {}


def work(t):
    m, i = _G["cut"](t)
    return t, {k: [{x: r[x] for x in ("j", "ret", "hard", "go")} | {"f": [a for a, _ in r["f"]]} for r in W.judge(m, k, i)] for k in W.NAMES if k != "luLock" or m["days"][i] >= "2022-01-04"}


def main():
    from multiprocessing import get_context
    M = build()
    print("日線", M["C"].shape, M["days"][0], M["days"][-1], flush=True)
    # 核對：最近的日子和線上口徑（data/daily）的結果比
    A = W.load()
    d = "2026-12-17"
    ta, tb = A["days"].index(d), M["days"].index(d)
    _G["cut"] = slim(M)
    mb, ib = _G["cut"](tb)
    for k in W.NAMES:
        ga = {A["codes"][r["j"]] for r in W.judge(A, k, ta) if r["go"]}
        gb = {M["codes"][r["j"]] for r in W.judge(mb, k, ib) if r["go"]}
        print("核對", d, W.NAMES[k], "線上口徑", len(ga), "長期口徑", len(gb), "重疊", len(ga & gb), flush=True)
    if "--check" in sys.argv:
        c = [x for x in ("2330", "2317", "3443") if x in M["ci"]]
        for x in c:
            print(x, "融券 線上", A["SH"][ta, A["ci"][x]], "長期", M["SH"][tb, M["ci"][x]], "融資", A["MG"][ta, A["ci"][x]], M["MG"][tb, M["ci"][x]], "張", A["V"][ta, A["ci"][x]], M["V"][tb, M["ci"][x]], "當沖比", A["dtr"][ta, A["ci"][x]], M["dtr"][tb, M["ci"][x]])
        t0 = time.time()
        work(tb)
        print("一天", round(time.time() - t0, 2), "秒")
        return
    a = int(np.searchsorted(np.array(M["days"]), FROM))
    t0, J = time.time(), {k: {} for k in W.NAMES}
    with get_context("fork").Pool(3) as p:
        for n, (t, r) in enumerate(p.imap_unordered(work, range(a, len(M["days"])), chunksize=10)):
            for k, v in r.items():
                for x in v:
                    x["f"] = [(f, "") for f in x["f"]]
                J[k][t] = v
            if n % 300 == 0:
                print(n, round(time.time() - t0), "秒", flush=True)
    doc = {"from": M["days"][a], "to": M["days"][-1], "cut": CUT, "strats": {}}
    for k in W.NAMES:
        o = {}
        for lab, ok in (("is", lambda d: d < CUT), ("oos", lambda d: d >= CUT)):
            F, X, S = W.audit(M, {t: v for t, v in J[k].items() if ok(M["days"][t])}, k)
            o[lab] = {"filters": {x["filter"]: {y: x[y] for y in ("n", "days", "avg", "win", "t", "vsGo", "vsT")} for x in F}, "factors": {x["factor"]: {y: x[y] for y in ("t", "hi", "lo", "days", "used")} for x in X}, "go": S}
        doc["strats"][k] = o
        print("\n##", W.NAMES[k], "樣本內", o["is"]["go"], "樣本外", o["oos"]["go"])
        for f in sorted(set(o["is"]["filters"]) | set(o["oos"]["filters"])):
            print("  條件", f, o["is"]["filters"].get(f), "｜", o["oos"]["filters"].get(f))
        for f, x in o["is"]["factors"].items():
            y = o["oos"]["factors"].get(f)
            if y and abs(x["t"]) >= 2.5 and abs(y["t"]) >= 2 and x["t"] * y["t"] > 0:
                print("  因子", f, "（已用）" if x["used"] else "", x, "｜", y)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
