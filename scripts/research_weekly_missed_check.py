#!/usr/bin/env python3
"""
每週檢討標出來的可疑因子／條件，用長期日線再驗一次（2026-12-31；只研究，不改線上規則）
  事前寫死：2024-01-01 以前＝樣本內、之後＝樣本外；切點用樣本內中位數（或直接寫的門檻），看樣本外方向有沒有一樣
  口徑同 weekly_missed.py：開盤放空、昨收 +7.5% 停損、收盤回補，扣 0.33%（成本 0.23%＋滑價 0.10%）；t 值以「天」為樣本
資料：/mnt/project-files/research/essfac/px_1..4.npz（全部普通股日線 2011～2026-12，價格 ×100）、data/research/margin_stock_*.json.gz、limitup_brokers、
      /mnt/project-files/research/blackk3/data/rows.json.gz（股性黑K 的股池與因子）
限制：族群成員是現在的（有後見偏差）；處置、暫停先賣後買沒有逐日名單，沒排除；成交 < 1 億的漲停股沒有分點資料
"""
from __future__ import annotations

import gzip
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import essfac_lib as EL  # noqa: E402
import limitup_lock as LL  # noqa: E402

PF = Path(os.environ.get("JSS_PF", "/mnt/project-files/research"))
OUT = Path(__file__).resolve().parent.parent / "data" / "research" / "weekly_missed" / "check_2026-12-31.json"
STOP, COST, CUT = .075, .0033, "2024-01-01"


def px():
    G = {}
    for i in range(1, 5):
        z = np.load(PF / "essfac" / f"px_{i}.npz")
        G |= {k: z[k] for k in z.files}
    for k in "OHLC":
        G[k] = np.where(G[k] > 0, G[k] / 100, np.nan)
    G["REF"] = np.where(G["REF"] > 0, G["REF"] / 100, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        G["VAL"], G["r1"], G["gap"] = G["C"] * G["V"], G["C"] / G["REF"] - 1, G["O"] / G["REF"] - 1
        sp = G["REF"] * (1 + STOP)
        x = np.where(G["H"] >= sp, sp, G["C"])
        r = -(x / G["O"] - 1) - COST
        bad = G["BAD"] | (G["O"] >= sp) | (np.abs(G["gap"]) > .098) | (np.abs(G["r1"]) > .11) | ~np.isfinite(G["O"])
        G["ret"] = np.where(bad, np.nan, r * 100)
        G["LU"] = G["r1"] >= .0945
        G["LU"] &= np.abs(G["C"] - G["H"]) < 1e-6
    return G


def st(days, x, cap=10):
    """days：每筆的日期；x：每筆 % → 筆數、每筆、勝率、以天為樣本的 t、夏普（每筆 1/cap 本金）"""
    if len(x) < 20:
        return {"n": int(len(x))}
    u, i = np.unique(days, return_inverse=True)
    s, n = np.bincount(i, x), np.bincount(i)
    m = s / n
    return {"n": int(len(x)), "days": int(len(u)), "avg": round(float(x.mean()), 2), "win": round(float((x > 0).mean() * 100), 1), "t": round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)}


def two(name, days, x, good, lab_good, lab_bad):
    """good／bad 兩組，樣本內外；差距的 t＝同一天兩組都有的日子、每天相減"""
    out = {"name": name, "groups": [lab_good, lab_bad]}
    for lab, m in (("樣本內（2023 以前）", days < CUT), ("樣本外（2024 起）", days >= CUT)):
        g, b = m & good, m & ~good
        d = []
        idx = {}
        for a, v, k in zip(days[m], x[m], good[m]):
            idx.setdefault(a, ([], []))[0 if k else 1].append(v)
        d = np.array([np.mean(p) - np.mean(q) for p, q in idx.values() if p and q])
        out[lab] = {"符合": st(days[g], x[g]), "不符合": st(days[b], x[b]), "差距": round(float(d.mean()), 2) if len(d) else None,
                    "差距t": round(float(d.mean() / (d.std(ddof=1) / math.sqrt(len(d)))), 2) if len(d) > 5 else None, "差距天數": len(d)}
    return out


def main():
    G = px()
    days, codes = G["days"], G["codes"]
    ci = {c: j for j, c in enumerate(codes)}
    MG = EL.mg_mat(list(days), list(codes))
    print(days[0], days[-1], G["O"].shape, "漲停數", int(G["LU"].sum()))
    res = []
    t0 = int(np.searchsorted(days, "2015-06-08"))     # 漲跌幅 10% 以後
    D, J = np.nonzero(G["LU"][:-1])
    m = D >= t0
    D, J = D[m], J[m]
    T = D + 1
    ok = np.isfinite(G["ret"][T, J])
    D, J, T = D[ok], J[ok], T[ok]
    dd, r, gap, val = days[T], G["ret"][T, J], np.round(G["gap"][T, J] * 100, 2), G["VAL"][D, J]
    with np.errstate(invalid="ignore", divide="ignore"):
        mg5 = MG[D, J] / np.where(MG[D - 5, J] > 0, MG[D - 5, J], np.nan) - 1
        mgok = np.isfinite(MG[D, J])                  # 有融資＝多半能先賣後買
    # 主鎖
    S = LL.Store()
    f1, frn = np.full(len(D), np.nan), np.zeros(len(D), bool)
    for i in np.flatnonzero((dd >= "2022") & (val >= 1e8)):
        rec = S.get(str(days[D[i]]), str(codes[J[i]]), fetch=False)
        x = LL.features(rec) if rec else None
        if x:
            f1[i], frn[i] = x["top1"], x["foreign"]
    big = val >= 1e8
    go = big & (f1 >= .6) & ~frn & (gap >= 2) & (gap < 5) & mgok
    print("漲停隔日", len(D), "有分點", int(np.isfinite(f1).sum()), "規則會做", int(go.sum()))
    q = np.isfinite(mg5) & big & mgok
    cut = float(np.median(mg5[q & (dd < CUT)]))
    res.append({"切點": cut, **two("漲停隔日：融資 5 日增幅低（全部漲停股、成交 1 億以上）", dd[q], r[q], mg5[q] <= cut, f"融資 5 日增幅 ≤ {cut * 100:.1f}%", "高於")})
    q = go & np.isfinite(mg5)
    res.append({"切點": cut, **two("漲停隔日黑K 規則會做的：再看融資 5 日增幅", dd[q], r[q], mg5[q] <= cut, f"融資 5 日增幅 ≤ {cut * 100:.1f}%", "高於")})
    q = (gap >= 2) & (gap < 5) & mgok & (val >= 2e7)
    res.append(two("漲停隔日開高 2～5%：昨天成交 0.2～1 億 vs 1 億以上（不看主鎖）", dd[q], r[q], ~big[q], "0.2～1 億", "1 億以上"))
    base = big & (f1 >= .6) & ~frn & mgok
    for lo, hi in ((-9.8, 0), (0, 2), (2, 5), (5, 7.5)):
        q = base & (gap >= lo) & (gap < hi)
        res.append({"name": f"漲停隔日黑K：主鎖條件都過，開盤 {lo:g}～{hi:g}%", "樣本內（2023 以前）": st(dd[q & (dd < CUT)], r[q & (dd < CUT)]), "樣本外（2024 起）": st(dd[q & (dd >= CUT)], r[q & (dd >= CUT)])})
    # 開盤下限放寬：每檔 1/10 本金、一天最多 10 檔（主鎖占比大的優先）→ 夏普、每筆、回撤、多扣 0.2% 滑價
    al = days[(days >= "2022-01-01")]
    for lab, lo in (("2～5%（現行）", 2), ("1～5%", 1), ("0～5%", 0), ("不設下限（−9.8～5%）", -9.8)):
        q = np.flatnonzero(base & (gap >= lo) & (gap < 5))
        q = q[np.lexsort((-f1[q], dd[q]))]
        k = np.array([n for a in np.unique(dd[q], return_counts=True)[1] for n in range(a)])
        q = q[k < 10]
        row = {"name": f"漲停隔日黑K 開盤 {lab}"}
        for per, a_, b_ in (("樣本內（2023 以前）", "2022", CUT), ("樣本外（2024 起）", CUT, "2099")):
            u = al[(al >= a_) & (al < b_)]
            z = q[(dd[q] >= a_) & (dd[q] < b_)]
            o = st(dd[z], r[z])
            for ex, key in ((0, ""), (.2, "多扣0.2%")):
                p = np.zeros(len(u))
                np.add.at(p, np.searchsorted(u, dd[z]), (r[z] - ex) / 10)
                e = np.r_[0, p.cumsum()]
                o["夏普" + key] = round(float(p.mean() / p.std(ddof=1) * 245 ** .5), 2)
                if not ex:
                    o["回撤"], o["合計%"] = round(float((e - np.maximum.accumulate(e)).min()), 1), round(float(p.sum()), 1)
                    o["逐年%"] = {y: round(float(p[np.char.startswith(u, y)].sum()), 1) for y in sorted({d[:4] for d in u})}
            row[per] = o
        res.append(row)
    # 主鎖門檻（開高 2～5%）
    for lo, hi in ((0, .3), (.3, .45), (.45, .6), (.6, 1.01)):
        q = big & (f1 >= lo) & (f1 < hi) & ~frn & mgok & (gap >= 2) & (gap < 5)
        res.append({"name": f"漲停隔日：開高 2～5%，最大買方占比 {lo * 100:.0f}～{min(hi, 1) * 100:.0f}%", "樣本內（2023 以前）": st(dd[q & (dd < CUT)], r[q & (dd < CUT)]), "樣本外（2024 起）": st(dd[q & (dd >= CUT)], r[q & (dd >= CUT)])})
    # 族群弱勢：昨天上影線
    import theme_groups as TG
    tg = [np.array([ci[c] for c in cs if c in ci]) for cs in (TG.weak_groups() or {}).values()]
    C = G["C"]
    with np.errstate(invalid="ignore", divide="ignore"):
        rr = np.nan_to_num(np.where(np.abs(G["r1"]) < .11, G["r1"], 0))
        up = (G["H"] - np.fmax(G["O"], C)) / C
    E = {}
    for d in range(max(t0, 61), len(days) - 1):
        lu = G["LU"][d]
        for mem in tg:
            L = mem[lu[mem]]
            if not len(L):
                continue
            lc = L[np.nanargmax(G["VAL"][d, L])]
            a = rr[d - 60:d, lc]
            sa = a.std()
            for j in mem:
                if lu[j] or not .02 <= G["r1"][d, j] < .09 or not G["VAL"][d, j] >= 5e7 or not np.isfinite(G["ret"][d + 1, j]):
                    continue
                b = rr[d - 60:d, j]
                if sa == 0 or b.std() == 0:
                    continue
                c = ((a - a.mean()) * (b - b.mean())).mean() / (sa * b.std())
                if c >= .4 and np.isfinite(MG[d, j]):
                    E[(d, j)] = 1
    D, J = np.array(sorted(E)).T
    g, x, u, dd = np.round(G["gap"][D + 1, J] * 100, 2), G["ret"][D + 1, J], up[D, J], days[D + 1]
    q = (g >= 0) & (g < 3)
    cut = float(np.median(u[q & (dd < CUT)]))
    res.append({"切點": cut, **two("空族群弱勢（開高 0～3%，不限前 10 檔）：昨天上影線長", dd[q], x[q], u[q] >= cut, f"上影線 ≥ {cut * 100:.1f}%", "短於")})
    rk = np.zeros(len(D), int)
    for d in np.unique(D):
        i = np.flatnonzero(D == d)
        rk[i[np.argsort(-G["VAL"][d, J[i]], kind="stable")]] = np.arange(1, len(i) + 1)
    q2 = q & (rk <= 10)
    res.append({"切點": cut, **two("空族群弱勢 規則會做的（成交金額前 10）：昨天上影線長", dd[q2], x[q2], u[q2] >= cut, f"上影線 ≥ {cut * 100:.1f}%", "短於")})
    res.append(two("空族群弱勢：成交金額前 10 名 vs 第 11 名以後", dd[q], x[q], rk[q] <= 10, "前 10 名", "第 11 名以後"))
    # 股性黑K：今天開盤
    R = json.loads(gzip.decompress((PF / "blackk3" / "data" / "rows.json.gz").read_bytes()))
    c = {k: i for i, k in enumerate(R["cols"])}
    bit = 1 << (len(R["pools"]) - 1)
    rows = [v for v in R["rows"] if v[c["股池"]] & bit and v[c["O"]] and v[c["REF"]]]
    dd = np.array([v[0] for v in rows])
    O, H, Cc, RF = (np.array([v[c[k]] or np.nan for v in rows], float) for k in ("O", "H", "C", "REF"))
    sp = RF * (1 + STOP)
    x = (-(np.where(H >= sp, sp, Cc) / O - 1) - COST) * 100
    g = O / RF - 1
    q = (O < sp) & np.isfinite(x) & (np.abs(g) < .098)
    print("股性黑K 股池", len(rows), min(dd), max(dd))
    res.append(two("股性黑K 股池：開平或開高 vs 開低", dd[q], x[q], g[q] >= 0, "開盤 ≥ 昨收", "開低"))
    sc = {}
    import csv
    import io
    for v in csv.DictReader(io.StringIO(gzip.decompress((PF / "blackk3" / "scores.csv.gz").read_bytes()).decode("utf-8-sig"))):
        sc[(v["交易日"], v["代號"])] = float(v["偏黑分數"])
    s = np.array([sc.get((v[0], v[c["c"]]), np.nan) for v in rows])
    top = np.zeros(len(rows), bool)
    for d in np.unique(dd[np.isfinite(s)]):
        i = np.flatnonzero((dd == d) & np.isfinite(s))
        top[i[np.argsort(-s[i], kind="stable")[:10]]] = True
    q3 = q & top
    res.append(two("股性黑K 規則會做的（偏黑分數前 10）：開平或開高 vs 開低", dd[q3], x[q3], g[q3] >= 0, "開盤 ≥ 昨收", "開低"))
    q4 = q & np.isfinite(s)
    res.append(two("股性黑K：偏黑分數前 10 名 vs 第 11 名以後", dd[q4], x[q4], top[q4], "前 10 名", "第 11 名以後"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for v in res:
        print("\n" + v["name"], v.get("groups", ""))
        for k in ("樣本內（2023 以前）", "樣本外（2024 起）"):
            print("  ", k, v[k])


if __name__ == "__main__":
    main()
