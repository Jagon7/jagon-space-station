#!/usr/bin/env python3
"""
當沖 50 想法（2026-12-25 使用者要求）：先登記、再篩選；研究用、只算不下單

流程（跑之前寫死，docs/research/dt50/prereg.md）
  1 登記 IDEAS：每個想法一組規則、一個方向、一組參數，看結果前 commit
  2 樣本內 2014-07-01～2019-12-31（資料比較晚開始的想法：樣本內＝該資料前 60% 的日子，目前只有 F3 借券）
  3 樣本外只看一次；`scan` 只會算、只會印樣本內
共同規則
  股池：T 日成交金額 > 5000 萬、收盤 ≥ 10 元、T+1 不在處置中、沒暫停融券（2022 起上市）；T 日收跌停的隔天不空（平盤以下不得放空）
  T+1 開盤位階在 −5%～+5% 才做；每天分數最高 10 檔、每檔 1/10 本金；收盤出場
  停損：空單 昨收 +7.5%（使用者規定）、多單 昨收 −7.5%；收在漲（跌）停出不掉 → 隔天開盤出
  成本：當沖來回 0.23%＋滑價 0.10%（篩選用開盤價成交；留下的再用 1 分 K 驗證 09:05 成交）
對照：同一天、同波動（近 60 日平均 |K 棒| 五等分）× 同前一天漲幅（五等分）的股票平均；跟開盤跳空有關的想法改用 波動 × 跳空
用法：python scripts/research_dt50.py prereg｜scan [代號…]
"""
from __future__ import annotations

import bisect
import glob
import gzip
import io
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_ideas as I  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTD, DOCD = ROOT / "data" / "research" / "dt50", ROOT / "docs" / "research" / "dt50"
START, IS_END, STOP, SLIP, TOP = "2014-07-01", "2019-12-31", 0.075, 0.001, 10


def prereg():
    DOCD.mkdir(parents=True, exist_ok=True)
    L = ["# 當沖想法登記表（看結果之前寫死）", "", __doc__.split("用法")[0].strip(), "",
         f"共 **{len(I.IDEAS)}** 個想法。方向：空＝先賣後買，多＝先買後賣。T＝訊號日，T+1＝交易日。", ""]
    cat = None
    for k, v in I.IDEAS.items():
        if v["cat"] != cat:
            cat = v["cat"]
            L += [f"## {cat}", "", "| 代號 | 方向 | 名稱 | 規則 | 誰虧錢給你、為什麼還在、何時失效 |", "|---|---|---|---|---|"]
        L.append(f"| {k} | {'空' if v['side'] < 0 else '多'} | {v['name']} | {v['rule']} | {v['econ']} |")
        nxt = list(I.IDEAS)[list(I.IDEAS).index(k) + 1:][:1]
        if not nxt or I.IDEAS[nxt[0]]["cat"] != cat:
            L.append("")
    (DOCD / "prereg.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(len(I.IDEAS), "→", DOCD / "prereg.md")


# ------------------------------------------------------------------ 以下要日線（只有 Actions 有）
def setup():
    global B, N, P, PH, G, F
    import research_blackk2 as B
    N, P, PH, G = B.N, B.P, B.PH, B.G
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    X = I.X
    X.update(G=G, F=F, N=N, P=P, PH=PH, B=B, ci=ci, prev=N.prev, b=B.b, T=len(G["days"]), S=len(G["codes"]))
    with np.errstate(invalid="ignore", divide="ignore"):
        X["on"] = np.where(G["BAD"], np.nan, G["O"] / G["REF"] - 1)
        X["intr"] = np.where(G["BAD"], np.nan, B.body())
        X["r1"] = np.where(G["BAD"], np.nan, F["r1"])
        X["us"] = np.where(G["BAD"], np.nan, (G["H"] - np.fmax(G["O"], G["C"])) / G["REF"])
        X["ls"] = np.where(G["BAD"], np.nan, (np.fmin(G["O"], G["C"]) - G["L"]) / G["REF"])
        X["rng"] = np.where(G["BAD"], np.nan, (G["H"] - G["L"]) / G["REF"])
        X["red"], X["black"] = B.b(G["C"] > G["O"]), B.b(G["C"] < G["O"])
        X["vr20"], X["pool"] = G["V"] / F["v20p"], B.pool(5e7) & B.b(G["C"] >= 10)
        X["islu"], X["isld"] = B.b(G["C"] >= F["lu"] - 1e-9), B.b(G["C"] <= F["ld"] + 1e-9)
    X["zs"] = lambda x: B.zs(x, X["pool"])[0]
    tw = G["TW"]
    X["mkt"] = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    X["insti"], X["notice"] = insti, notice


def side_file(name):
    """波段研究分支（swing50）抓的公開資料：本地沒有就從那個分支讀"""
    p = ROOT / "data" / "research" / "swing50" / name
    if p.exists():
        raw = p.read_bytes()
    else:
        br = "claude/project-thread-s4m2eq"
        if "fetched" not in I.X:
            subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", br], cwd=ROOT, check=True)
            I.X["fetched"] = subprocess.run(["git", "rev-parse", "FETCH_HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
            print("swing50 資料版本", I.X["fetched"], flush=True)
        r = subprocess.run(["git", "show", f"{I.X['fetched']}:data/research/swing50/{name}"], cwd=ROOT, capture_output=True)
        if r.returncode:
            return None
        raw = r.stdout
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def insti():
    """外資、投信、自營避險、自營自行 買賣超（股）；沒資料的日子 nan"""
    if "INS" in I.X:
        return I.X["INS"]
    A = [np.full(G["C"].shape, np.nan) for _ in range(4)]
    n = 0
    for y in range(2014, 2027):
        z = side_file(f"insti_{y}.json.gz")
        for d, v in (z or {}).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            n += 1
            for a in A:
                a[t] = 0
            for c, q in v.items():
                j = I.X["ci"].get(c)
                if j is not None:
                    for a, x in zip(A, q):
                        a[t, j] = x * 1000
    print("法人資料天數", n, flush=True)
    if n < 1000:
        raise RuntimeError(f"法人資料只有 {n} 天，還沒抓完")
    I.X["INS"] = A
    return A


def notice():
    if "NOT" in I.X:
        return I.X["NOT"]
    z = side_file("notice.json.gz")
    if not z:
        raise RuntimeError("還沒有注意股資料")
    M = np.zeros(G["C"].shape, bool)
    for r in z:
        t, j = G["di"].get(r[2]), I.X["ci"].get(str(r[1]))
        if t is not None and j is not None:
            M[t, j] = True
    print("注意股筆數", int(M.sum()), flush=True)
    I.X["NOT"] = M
    return M


def gross():
    """(空單毛報酬, 多單毛報酬)：T+1 開盤進、停損或收盤出；做不了＝nan"""
    if "GR" in I.X:
        return I.X["GR"]
    O, H, L, C, REF, K = (G[k] for k in ("O", "H", "L", "C", "REF", "K"))
    with np.errstate(invalid="ignore", divide="ignore"):
        nx = np.vstack([O[1:] * K[1:] / K[:-1], np.full((1, C.shape[1]), np.nan)])
        nx = np.where(np.abs(nx / C - 1) < 0.12, nx, np.nan)
        ok = ~G["BAD"] & (O > F["ld"]) & (O < F["lu"]) & (np.abs(O / REF - 1) <= 0.05)
        su, sd = REF * (1 + STOP), REF * (1 - STOP)
        lim = I.X["islu"], I.X["isld"]
        es = np.where(B.b(H >= su), su, np.where(lim[0] & np.isfinite(nx), nx, C))
        el = np.where(B.b(L <= sd), sd, np.where(lim[1] & np.isfinite(nx), nx, C))
        s, l_ = np.where(ok & ~N.prev(lim[1]), 1 - es / O, np.nan), np.where(ok, el / O - 1, np.nan)
    I.X["GR"] = s, l_
    return I.X["GR"]


def base_mask():
    if "BM" not in I.X:
        m = N.prev(I.X["pool"]) & B.tradable()
        m[:bisect.bisect_left(G["days"], START)] = False
        I.X["BM"] = m
    return I.X["BM"]


def control(side, how):
    """同日對照組平均毛報酬：波動 5 × （前一天漲幅｜開盤跳空）5"""
    k = ("CT", side, how)
    if k in I.X:
        return I.X[k]
    R = gross()[0 if side < 0 else 1]
    m = base_mask() & np.isfinite(R)
    v, q = N.prev(B.amp("abs", 60)), (N.prev(I.X["r1"]) if how == "r1" else I.X["on"])
    out = np.full(R.shape, np.nan)
    for t in range(len(R)):
        js = np.flatnonzero(m[t] & np.isfinite(v[t]) & np.isfinite(q[t]))
        if len(js) < 100:
            continue
        a = np.argsort(np.argsort(v[t, js])) * 5 // len(js)
        cell = np.zeros(len(js), int)
        for g in range(5):
            w = np.flatnonzero(a == g)
            cell[w] = g * 5 + np.argsort(np.argsort(q[t, js[w]])) * 5 // len(w)
        s, n = np.bincount(cell, R[t, js], 25), np.bincount(cell, minlength=25)
        out[t, js] = (s / np.maximum(n, 1))[cell]
    I.X[k] = out
    return out


def picks(k, top=TOP, sig=None):
    """[(t, j, 分數)]：交易日 t、每天分數最高 top 檔"""
    v = I.IDEAS[k]
    m, sc = sig or v["fn"]()
    R = gross()[0 if v["side"] < 0 else 1]
    m = m & base_mask() & np.isfinite(R) & np.isfinite(sc)
    out = []
    for t in np.flatnonzero(m.any(1)):
        js = np.flatnonzero(m[t])
        if len(js) > top:
            js = js[np.argsort(-sc[t, js], kind="stable")[:top]]
        out += [(int(t), int(j), float(sc[t, j])) for j in js]
    return out, m


def window(k, m):
    """(樣本內第一天, 樣本內最後一天)：預設 START～IS_END；資料較晚開始的（late）＝該資料有訊號期間的前 60%"""
    d = G["days"]
    if not I.IDEAS[k].get("late"):
        return START, IS_END
    t = np.flatnonzero(m.any(1))
    i0 = bisect.bisect_left(d, I.IDEAS[k]["late"])
    return d[max(i0, t[0])], d[i0 + int((len(d) - i0) * 0.6)]


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / len(x) ** 0.5)) if len(x) > 5 and x.std() > 0 else 0.0


def summarize(k, pk, d0, d1):
    v = I.IDEAS[k]
    R, C_ = gross()[0 if v["side"] < 0 else 1], control(v["side"], v.get("ctl", "r1"))
    cst = B.costs.cost("stock_daytrade") + SLIP
    d = G["days"]
    rows = [(t, R[t, j], C_[t, j]) for t, j, _ in pk if d0 <= d[t] <= d1]
    nd = bisect.bisect_right(d, d1) - bisect.bisect_left(d, d0)
    if len(rows) < 30:
        return {"n": len(rows)}, {}
    a = np.array(rows, float)
    df = pd.DataFrame(a, columns=["t", "g", "c"])
    by = df.groupby("t")
    port = by["g"].apply(lambda x: float((x - cst).sum() / TOP))
    day, ex = by["g"].mean() - cst, (df["g"] - df["c"]).groupby(df["t"]).mean().dropna()
    pn = np.zeros(nd)
    pn[:len(port)] = port.to_numpy()                       # 夏普跟順序無關
    yr = {}
    for t, x in port.items():
        yr[d[int(t)][:4]] = yr.get(d[int(t)][:4], 0) + x * 100
    cum = np.cumsum(port.to_numpy())
    return {"n": len(a), "days": len(day), "from": d0, "to": d1, "gross": a[:, 1].mean() * 100, "net": (a[:, 1].mean() - cst) * 100, "win": float((a[:, 1] > cst).mean() * 100),
            "t_net": tstat(port), "t_gross": tstat(by["g"].mean()), "excess": float(ex.mean() * 100), "t_ex": tstat(ex), "sharpe": float(pn.mean() / pn.std(ddof=1) * 245 ** 0.5),
            "mdd": float((cum - np.maximum.accumulate(np.maximum(cum, 0))).min() * 100), "ann": float(pn.mean() * 24500), "perday": len(a) / len(day),
            "yearly": {y: round(x, 1) for y, x in yr.items()}}, {d[int(t)]: round(float(x), 6) for t, x in port.items()}


def scan(only=()):
    setup()
    OUTD.mkdir(parents=True, exist_ok=True)
    fp = OUTD / "is_scan.json"
    out = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    pp = OUTD / "is_daily.json.gz"
    daily = json.loads(gzip.decompress(pp.read_bytes())) if pp.exists() else {}
    for k, v in I.IDEAS.items():
        if v.get("m1") or (only and k not in only):
            continue
        try:
            pk, m = picks(k)
            d0, d1 = window(k, m)
            s, day = summarize(k, pk, d0, d1)
        except Exception as e:  # noqa: BLE001
            print(k, "失敗", repr(e)[:300], flush=True)
            out[k] = {"err": repr(e)[:300]}
            continue
        out[k], daily[k] = s, day
        if s["n"] < 30:
            print(k, v["name"], "筆數", s["n"], flush=True)
            continue
        print(f"{k:4s}{'空' if v['side'] < 0 else '多'} {v['name'][:22]:24s} n {s['n']:6d} 天 {s['days']:5d} 毛 {s['gross']:+.3f}% 淨 {s['net']:+.3f}% 勝 {s['win']:.0f}% t淨 {s['t_net']:+.1f} "
              f"超額 {s['excess']:+.3f}%（t {s['t_ex']:+.1f}）夏普 {s['sharpe']:+.2f} DD {s['mdd']:.0f}% {s['from']}～{s['to']}", flush=True)
        fp.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    fp.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    pp.write_bytes(gzip.compress(json.dumps(daily, separators=(",", ":")).encode(), 9, mtime=0))


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"prereg": prereg, "scan": lambda: scan(a)}[c]()
