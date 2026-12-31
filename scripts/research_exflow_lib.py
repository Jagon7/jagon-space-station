#!/usr/bin/env python3
"""
早盤拉抬是散戶還是法人：共用資料（事前登記 docs/research/exflow/prereg.md）
  table()  早盤力竭每筆交易＋盤後買方身分（法人、分點、當沖比、融資）＋逐筆特徵 F1～F10
逐筆特徵只用進場那一分鐘開始之前的成交；拉高段＝09:00 到最高價那一筆，退潮段＝最高價之後到進場
"""
from __future__ import annotations

import glob
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dtentry as R  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RS = ROOT / "data" / "research"
OUTD = RS / "exflow"
FOREIGN = ("美林", "摩根", "高盛", "瑞銀", "花旗環球", "麥格理", "野村", "法銀", "巴克萊", "匯豐", "瑞士信貸", "德意志", "里昂", "大和", "東方匯理", "法興", "美商", "港商", "新加坡商", "星展")
TH = (30, 50, 100, 300, 500, 1000)          # 大單門檻（萬元）


def rd(p):
    return json.loads(gzip.decompress(Path(p).read_bytes()))


def load_ticks():
    out = {}
    d = OUTD / "ticks"                               # 原始逐筆 14 MB 不進 repo，備份在專案檔案區
    d = d if d.exists() else Path("/mnt/project-files/research/exflow")
    for f in sorted(glob.glob(str(d / "*.json.gz"))):
        out.update(rd(f))
    return out


def orders(v, end):
    """逐筆 → 09:00～end 分鐘前的 (毫秒, 最後價, 金額萬元, 方向, 張)；同一毫秒同方向併成一筆委託"""
    a = np.array(v, float)
    if not len(a):
        return None
    a[:, 0] = np.cumsum(a[:, 0])
    a = a[a[:, 0] < end * 60000]
    if len(a) < 20:
        return None
    g = np.flatnonzero(np.r_[True, (np.diff(a[:, 0]) != 0) | (np.diff(a[:, 3]) != 0)])
    last = np.r_[g[1:], len(a)] - 1
    return np.c_[a[g, 0], np.maximum.reduceat(a[:, 1], g), np.add.reduceat(a[:, 1] * a[:, 2] / 10, g), a[g, 3], np.add.reduceat(a[:, 2], g), a[last, 1]]


def flow(v, end, val_y):
    """val_y：昨天成交值（億）。回傳特徵；開盤集合競價那一筆不分內外盤，另外記"""
    o = orders(v, end)
    if o is None:
        return None
    op, o = o[0], o[1:]
    pk = int(np.argmax(np.maximum(o[:, 1], 0)))
    amt, side = o[:, 2], o[:, 3]
    up = np.arange(len(o)) <= pk
    r = lambda x, y: float(x / y) if y > 0 else np.nan  # noqa: E731
    B, S = side == 1, side == 2
    rel = val_y * 1e4 * .0002                       # 昨天成交值的 0.02%（萬元）
    f = {"開盤筆占比": r(op[2], amt.sum() + op[2]), "分": o[pk, 0] / 6e4, "成交": amt.sum(), "昨值比": amt.sum() / (val_y * 1e4)}
    for q in TH:
        L = amt >= q
        f[f"買大占{q}"] = r(amt[up & B & L].sum(), amt[up & B].sum())
        f[f"大淨{q}"] = r(amt[B & L].sum() - amt[S & L].sum(), amt.sum())
        f[f"拉大淨{q}"] = r(amt[up & B & L].sum() - amt[up & S & L].sum(), amt[up].sum())
        f[f"退大淨{q}"] = r(amt[~up & B & L].sum() - amt[~up & S & L].sum(), amt[~up].sum())
        f[f"大占{q}"] = r(amt[L].sum(), amt.sum())
        f[f"小淨{q}"] = r(amt[B & ~L].sum() - amt[S & ~L].sum(), amt.sum())
    w = o[:, 0] >= (end - 10) * 6e4                  # 進場前 10 分鐘
    f["末10大淨"] = r(amt[w & B & (amt >= 100)].sum() - amt[w & S & (amt >= 100)].sum(), amt[w].sum())
    f["拉外盤比"] = r(amt[up & B].sum(), amt[up & (B | S)].sum())
    f["退外盤比"] = r(amt[~up & B].sum(), amt[~up & (B | S)].sum())
    f["全外盤比"] = r(amt[B].sum(), amt[B | S].sum())
    f["F1"], f["F2"], f["F3"] = f["買大占100"], f["大淨100"], f["拉外盤比"]
    f["F4"] = f["退外盤比"] - f["拉外盤比"]
    f["F5"] = r(amt[up & B].sum(), (up & B).sum())
    f["F6"] = 1 - f["買大占30"]
    f["F7"] = r(amt[up & B & (amt >= rel)].sum(), amt[up & B].sum())
    return f


def volume():
    vol = {}
    for f in sorted(glob.glob("/tmp/w/m_*.npz")):
        z = np.load(f)
        cs = np.r_[0, np.cumsum(z["a"][:, 5].astype(np.int64))]
        ix = z["ix"]
        vol.update(zip(map(str, z["k"]), (cs[ix[1:]] - cs[ix[:-1]]).tolist()))
    return vol


def identity(s):
    """盤後買方身分（今天＝只能驗證）與前一晚就知道的 F8～F10"""
    I = {}
    for y in range(2020, 2027):
        I.update({k: v for k, v in rd(RS / f"swing50/insti_{y}.json.gz").items() if v})
    days = sorted(I)
    di = {d: i for i, d in enumerate(days)}
    V = volume()
    s["量今"] = [V[d + "|" + c] for d, c in zip(s.d, s.c)]
    ins = lambda d, c, k: I[days[di[d] - k]].get(c, [0] * 4) if d in di else [np.nan] * 4  # noqa: E731
    now = np.array([ins(d, c, 0) for d, c in zip(s.d, s.c)], float)
    s["外資今"], s["投信今"], s["自營今"] = now[:, 0] / s["量今"], now[:, 1] / s["量今"], (now[:, 2] + now[:, 3]) / s["量今"]
    s["法人今"] = s["外資今"] + s["投信今"]
    pv = np.array([[sum(ins(d, c, k)[:2]) for k in range(1, 21)] for d, c in zip(s.d, s.c)], float)
    vy, v20 = s["成交值"] * 1e5 / s.REF, s["量20"] * 1e5 / s.REF
    s["F8"], s["F9"] = pv[:, 0] / vy, np.abs(pv).mean(1) / v20
    M = [(m["codes"], {d: i for i, d in enumerate(m["days"])}) for m in (rd(RS / "margin_stock_hist.json.gz"), rd(RS / "margin_stock_recent.json.gz"))]

    def mb(d, c, k):
        if d not in di:
            return np.nan
        dd = days[di[d] - k]
        for cd, ix in M:
            if dd in ix and c in cd and ix[dd] < len(cd[c]) and cd[c][ix[dd]]:
                return cd[c][ix[dd]][1]
        return np.nan
    s["融買今"] = np.array([mb(d, c, 0) for d, c in zip(s.d, s.c)]) / s["量今"]
    s["F10"] = np.array([mb(d, c, 1) for d, c in zip(s.d, s.c)]) / vy
    H = {}
    for y in range(2020, 2027):
        H.update(json.loads((RS / f"dt_hist/{y}.json").read_text()))
    s["當沖今"] = [next((H[d][m][c] for m in ("tw", "tp") if c in H.get(d, {}).get(m, {})), np.nan) for d, c in zip(s.d, s.c)] / s["量今"] / 1000
    p = OUTD / "brokers.json.gz"
    if p.exists():
        BK = rd(p)
        top, fb = [], []
        for d, c, v in zip(s.d, s.c, s["量今"]):
            x = BK.get(d + "|" + c) or {}
            ok = "b" in x
            f = lambda k: sum(r[4] for r in x[k] if any(r[0].startswith(n) or n in r[0] for n in FOREIGN))  # noqa: E731,B023
            top.append(sum(r[4] for r in x["b"]) / v if ok else np.nan)
            fb.append((f("b") - abs(f("s"))) / v if ok else np.nan)
        s["買前15今"], s["外資分點今"] = top, fb
    return s


def table(k="X", ticks=None):
    import pandas as pd
    q = R.load(k)
    s = q[q.base.notna() if k == "X" else q.ex45.notna()].reset_index(drop=True)
    if k != "X":
        s["base"], s["t_base"] = s.z_ex45, s.t_ex45
    s["r"] = (s.base - R.COST) * 100
    s = identity(s)
    T = load_ticks() if ticks is None else ticks
    F = pd.DataFrame([flow(T[key], t, val) or {} if (key := d + "|" + c) in T else {} for d, c, t, val in zip(s.d, s.c, s.t_base, s["成交值"])], index=s.index)
    return pd.concat([s, F], axis=1)
