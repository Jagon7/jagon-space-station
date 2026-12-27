#!/usr/bin/env python3
"""
當沖進場優化（2026-12-27 使用者要求）：13 個現行當沖策略，測「要不要進場」（大盤、類股）和「等反向力道轉弱再進場」；只研究，不改線上規則
事前登記 docs/research/dtentry/prereg.md；前置資料 research_dtentry_pre.py（Actions）
  sim   本機：逐檔 1 分 K 算每一種進場的毛報酬 → /tmp/dtentry_sim.pkl（約 1 分鐘）
  scan  單一條件、進場觸發、樣本內挑 → 樣本外驗證 → data/research/dtentry/scan.json
分鐘：0＝09:00；進場＝那一分鐘 1 分 K 的開盤價，訊號只用之前收完的 K 棒
"""
from __future__ import annotations

import glob
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTD, SIM = ROOT / "data" / "research" / "dtentry", Path("/tmp/dtentry_sim.pkl")
STOP, LAST, COST = 0.075, 90, costs.cost("stock_daytrade") + 0.001
NAME = {"L": "漲停隔日黑K", "G": "85g", "W": "族群弱勢", "X": "早盤力竭", "A": "股性黑K", "H": "隔夜強日內弱", "T": "人氣王收紅", "V": "當沖比暴增",
        "C": "融券最後回補日隔天放空", "D": "除息日開盤放空", "E": "狂歡開盤放空", "P": "恐慌開盤搶反彈", "M": "連跌開低掛單"}
BASE = {"L": "m5", "G": "m5", "W": "m20", "X": "ex45", "A": "m5", "H": "m5", "T": "m5", "V": "ev45", "C": "m0", "D": "m0", "E": "m0", "P": "m0", "M": "m0"}
LONG = "PM"
X1325 = "X"          # 出場照各策略總表口徑：早盤力竭 13:25，其他收盤
MINS = (0, 1, 5, 10, 15, 20, 30, 45, 60, 90)
_W: dict = {}


def five(a, last):
    """[(5 分 K 起點, 高, 低, 收)]，只到 last 分鐘以前收完的"""
    out = []
    for s in range(0, last, 5):
        i, j = np.searchsorted(a[:, 0], (s, s + 5))
        if j > i:
            out.append((s, a[i:j, 2].max(), a[i:j, 3].min(), a[j - 1, 4]))
    return out


def ex(a, ref, last, up=.02, lo=.03, hi=.09, runs=2):
    """力竭：拉高 ≥ up（占昨收）、最高在昨收 +lo～+hi、連續創高的 5 分 K ≥ runs 根，之後 5 分 K 收盤跌破前一根最低 → 下一分鐘"""
    o, pk, pl, run, best = a[0, 1], -1.0, None, 0, 0
    prev_new = False
    for s, h, lw, c in five(a, last):
        if h > pk:
            run = run + 1 if prev_new else 1
            pk, prev_new, best = h, True, run
        else:
            prev_new = False
            if pl is not None and c < pl and pk - o >= up * ref and lo <= pk / ref - 1 < hi and best >= runs:
                return s + 5
        pl = lw
    return None


def loose(a, ref, last, up=.01):
    o, pk, pl = a[0, 1], 0.0, None
    for s, h, lw, c in five(a, last):
        if pl is not None and pk >= o * (1 + up) and c < pl:
            return s + 5
        pk, pl = max(pk, h), lw
    return None


def scan1(a, last, up, f):
    """1 分 K 版：到第 i 根收完，之前最高 ≥ 開盤 ×(1+up)，而且 f(i) → 下一根"""
    pk = np.maximum.accumulate(a[:, 2])
    ok = np.r_[False, pk[:-1] >= a[0, 1] * (1 + up)] & f(pk) & (a[:, 0] >= 1) & (a[:, 0] < last)
    q = np.flatnonzero(ok)
    return int(a[q[0], 0]) + 1 if len(q) else None


def climax(a, last, mult=3.0):
    v, pk, low = a[:, 5], 0.0, None
    for i in range(len(a)):
        if a[i, 0] >= last:
            return None
        if low is not None and a[i, 4] < low:
            return int(a[i, 0]) + 1
        if i >= 3 and a[i, 2] > pk and a[i, 4] > a[i, 1] and v[i] >= mult * v[:i].mean():
            low = a[i, 3]
        pk = max(pk, a[i, 2])
    return None


def out(a, ref, c1, i, side=-1, sp=None, touched=False):
    """第 i 根開盤進場 → (收盤出毛報酬, 停損, 13:25 出毛報酬)。touched：進場前碰過停損價、現在回到下面的還能空（現行早盤力竭就是這樣；固定時間進場的不行）"""
    e, k = a[i, 1], max(i, int(np.searchsorted(a[:, 0], 265, side="right")) - 1)
    if side > 0:
        return (c1 / e - 1, 0, a[k, 4] / e - 1) if ref * .905 < e < ref * 1.095 else None
    hard = ref * (1 + STOP)
    if e >= hard or (not touched and i and a[:i, 2].max() >= hard):
        return None
    sp = hard if sp is None else min(sp, hard)
    q = np.flatnonzero(a[i:, 2] >= sp)
    if len(q):
        z = i + int(q[0])
        x = -((max(sp, a[z, 1]) if z > i else sp) / e - 1)
        return x, 1, (x if z <= k else -(a[k, 4] / e - 1))
    return -(c1 / e - 1), 0, -(a[k, 4] / e - 1)


def one(r, b):
    """一檔一天：r＝特徵列，b＝1 分 K（萬分比）"""
    ref, O, H, L, C = r["REF"], r["O"], r["H"], r["L"], r["C"]
    a = b.astype(float)
    a[:, 1:5] = O / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
    if a[-1, 0] >= 265 and abs(a[-1, 4] / C - 1) > .015:
        return None
    side = 1 if set(r["ks"]) <= set(LONG) else -1
    d, m = {}, a[:, 0]

    def put(k, t, sp=None, tol=2, touched=False):
        if t is None:
            return
        i = int(np.searchsorted(m, t))
        if i < len(a) and m[i] <= t + tol:
            x = out(a, ref, C, i, side, sp, touched)
            if x is not None:
                d[k], d["t_" + k], d["s_" + k], d["z_" + k], d["e_" + k] = x[0], int(m[i]), x[1], x[2], a[i, 1] / ref - 1
    for t in MINS:
        put(f"m{t}", t)
    cv = np.cumsum((a[:, 2] + a[:, 3] + a[:, 4]) / 3 * a[:, 5]) / np.maximum(np.cumsum(a[:, 5]), 1e-9)
    if side < 0:
        for k, t in {"ex45": ex(a, ref, 40), "ex90": ex(a, ref, LAST), "ev45": ex(a, ref, 45, runs=1), "ev90": ex(a, ref, LAST, runs=1), "lo45": loose(a, ref, 45), "lo90": loose(a, ref, LAST), "vw": scan1(a, LAST, .01, lambda pk: a[:, 4] < cv),
                     "op": scan1(a, LAST, .01, lambda pk: a[:, 4] < a[0, 1]), "pb": scan1(a, LAST, .01, lambda pk: a[:, 4] <= pk * .985), "cl": climax(a, LAST),
                     "vw2": scan1(a, LAST, .02, lambda pk: a[:, 4] < cv), "vw05": scan1(a, LAST, .005, lambda pk: a[:, 4] < cv),
                     "pb1": scan1(a, LAST, .01, lambda pk: a[:, 4] <= pk * .99), "pb2": scan1(a, LAST, .01, lambda pk: a[:, 4] <= pk * .98), "lo90b": loose(a, ref, LAST, .02)}.items():
            if t is not None:
                put(k, t, tol=5, touched=k != "ev45")          # 當沖比暴增現行版不做碰過停損價的
                i = int(np.searchsorted(m, t))
                if i:
                    put(k + "_s", t, sp=a[:i, 2].max() * 1.005, tol=5, touched=True)
        for t0 in (0, 5, 20):                                # 掛高：原定時間的價格 +1%、+2% 掛賣到 10:30（要漲過掛價才算成交）
            i0 = int(np.searchsorted(m, t0))
            if i0 >= len(a) or m[i0] > t0 + 2:
                continue
            for q in (1, 2):
                px = a[i0, 1] * (1 + q / 100)
                z = np.flatnonzero((a[i0:, 2] > px + 1e-9) & (m[i0:] < LAST))
                if not len(z) or px >= ref * (1 + STOP):
                    continue
                i = i0 + int(z[0])
                if i and a[:i, 2].max() >= ref * (1 + STOP):
                    continue
                hit = a[i:, 2] >= ref * (1 + STOP)
                d[f"li{t0}_{q}"], d[f"t_li{t0}_{q}"], d[f"s_li{t0}_{q}"] = (-(ref * (1 + STOP) / px - 1) if hit.any() else -(C / px - 1)), int(m[i]), int(hit.any())
    for t in (5, 20):
        i = int(np.searchsorted(m, t))
        if 0 < i < len(a):
            d[f"漲{t}"], d[f"均{t}"] = a[i - 1, 4] / a[0, 1] - 1, a[i - 1, 4] / cv[i - 1] - 1
    d["高前5"] = a[:max(1, int(np.searchsorted(m, 5))), 2].max() / a[0, 1] - 1
    return d


def month(f):
    z = np.load(f)
    ks, ix, A, res = z["k"], z["ix"], z["a"], {}
    for n, k in enumerate(ks):
        k = str(k)
        b = A[ix[n]:ix[n + 1]]
        if b[0, 0] != 0:
            continue
        if k in _W:
            d = one(_W[k], b)
            if d is not None:
                res[k] = d
        i = int(np.searchsorted(b[:, 0], 5))                 # 名單熱門股的開盤 5 分、20 分走勢（盤中的類股、熱門股平均用）
        j = int(np.searchsorted(b[:, 0], 20))
        g = lambda q: (1 + b[q - 1, 4] / 1e4) / (1 + b[0, 1] / 1e4) - 1  # noqa: E731
        res["~" + k] = (g(i), g(j))
    return res


def feats():
    X = json.loads(gzip.decompress((OUTD / "feat.json.gz").read_bytes()))
    rows = []
    for x in X["rows"]:
        r = dict(zip(X["cols"], x))
        r.update(r.pop("類"))
        rows.append(r)
    return X, rows


def tx():
    """台指期：{日期: 今天開盤跳空（08:45 對昨天日盤收盤）、09:00 前、09:00～09:05／09:20 漲跌、離當天均價}"""
    res, pc = {}, None
    for f in sorted(glob.glob(str(ROOT / "data/futures/day/*.json"))):
        for d, v in sorted(json.loads(Path(f).read_text()).items()):
            b = np.array(v["bars"], float)
            if len(b) < 60:
                continue
            m, e = b[:, 0] - 15, {}
            if pc:
                e["台指跳空"] = b[0, 1] / pc - 1
            i9 = int(np.searchsorted(m, 0))
            e["台指盤前"] = b[i9, 1] / b[0, 1] - 1
            cv = np.cumsum(b[:, 2:5].mean(1) * b[:, 5]) / np.cumsum(b[:, 5])
            for t in (5, 20):
                i = int(np.searchsorted(m, t))
                e[f"台指{t}"], e[f"台指均{t}"] = b[i - 1, 4] / b[i9, 1] - 1, b[i - 1, 4] / cv[i - 1] - 1
                if pc:
                    e[f"台指全{t}"] = b[i - 1, 4] / pc - 1
            i5 = int(np.searchsorted(m, 5))
            e["結果台指"] = b[-1, 4] / b[i5, 1] - 1
            res[d], pc = e, b[-1, 4]
    return res


def sim():
    from multiprocessing import get_context

    import pandas as pd
    X, rows = feats()
    _W.update({r["d"] + "|" + r["c"]: r for r in rows if not r["BAD"] and r["O"] and r["REF"]})
    fs, R = sorted(glob.glob("/tmp/w/m_*.npz")), {}
    with get_context("fork").Pool(4) as p:
        for x in p.imap_unordered(month, fs):
            R.update(x)
    hot = {k[1:]: v for k, v in R.items() if k[0] == "~"}
    D = pd.DataFrame([{**r, **R.get(r["d"] + "|" + r["c"], {}), "bar": r["d"] + "|" + r["c"] in R} for r in rows])
    ind = {c: g for g, cs in json.loads((ROOT / "config/main_business.json").read_text())["groups"].items() for c in cs}
    Hh = pd.DataFrame([(k[:10], k[11:], ind.get(k[11:]), *v) for k, v in hot.items()], columns=["d", "c", "g", "h5", "h20"])
    for t in (5, 20):
        for lab, by in (("熱門股", ["d"]), ("同業盤中", ["d", "g"])):   # 扣掉自己
            s = Hh.groupby(by)[f"h{t}"].agg(["sum", "count"]).reset_index().rename(columns={"g": "主業"})
            D = D.merge(s, how="left", on=["d"] if len(by) == 1 else ["d", "主業"])
            own = D[f"漲{t}"].fillna(0)
            n = D["count"] - D[f"漲{t}"].notna()
            D[f"{lab}{t}"] = np.where(n >= 2, (D["sum"] - own) / n.clip(lower=1), np.nan)
            D = D.drop(columns=["sum", "count"])
    T = pd.DataFrame(tx()).T
    D = D.merge(T, how="left", left_on="d", right_index=True).merge(pd.DataFrame(X["mk"]).T, how="left", left_on="d", right_index=True)
    D["今開跳空"] = D.O / D.REF - 1
    D["個股減類股"], D["今開減類股"] = D["個股1日"] - D["K類股1日"], D["今開跳空"] - D["今開K類股跳空"]
    D["days"] = None
    D = D.drop(columns="days")
    D.attrs["days"] = sorted(X["mk"])
    D.to_pickle(SIM)
    for k in NAME:
        q = D[D.ks.str.contains(k)]
        print(NAME[k], len(q), "有 1 分 K", round(q.bar.mean() * 100, 1), {y: round(g.bar.mean() * 100) for y, g in q.groupby(q.d.str[:4])}, flush=True)


# ------------------------------------------------------------------ 分析（本機，全部向量化）
IS, OOS = ("2020-06-01", "2023-12-31"), ("2024-01-01", "2026-12-18")
G_PRE = ["加權1日", "加權5日", "加權離20日線", "櫃買1日", "上漲家數比", "股池實體1日"]
G_OPEN = ["台指跳空", "今開股池跳空"]
G_IN = ["台指5", "台指均5", "熱門股5"]
G_SEC = ["K類股1日", "K類股5日", "K類股實體", "個股減類股", "今開K類股跳空", "今開減類股", "同業盤中5"]
G_OWN = ["今開跳空", "漲5"]
FACT = G_PRE + G_OPEN + G_IN + G_SEC + G_OWN
LAB = {"加權1日": "前一天加權漲跌", "加權5日": "加權前 5 天漲跌", "加權離20日線": "加權離 20 日線", "櫃買1日": "前一天櫃買漲跌", "上漲家數比": "前一天上漲家數比例", "股池實體1日": "前一天全市場平均 K 棒",
       "台指跳空": "台指期今天開盤跳空", "今開股池跳空": "全市場平均開盤跳空", "台指5": "台指期 09:00～09:05 漲跌", "台指均5": "台指期離當天均價", "熱門股5": "其他熱門股 09:00～09:05 平均漲跌",
       "K類股1日": "類股前一天漲跌", "K類股5日": "類股前 5 天漲跌", "K類股實體": "類股前一天平均 K 棒", "個股減類股": "個股前一天比類股多漲", "今開K類股跳空": "類股今天開盤跳空",
       "今開減類股": "個股開盤比類股高多少", "同業盤中5": "同業 09:00～09:05 平均漲跌", "今開跳空": "個股今天開盤跳空", "漲5": "個股 09:00～09:05 漲跌"}


def load(k):
    """一個策略的全部候選（有 1 分 K 的）＋ base：現行進場的毛報酬、時間"""
    import pandas as pd
    D = _W.get("D")
    if D is None:
        D = _W["D"] = pd.read_pickle(SIM)
        _W["days"] = np.array([d for d in D.attrs["days"] if IS[0] <= d <= OOS[1]])
    q = D[D.ks.str.contains(k) & D.bar & (D.d <= OOS[1])].copy()
    if k == "X":
        q = q[q["今開跳空"] < .03]
        for c in [c for c in q if c[:2] == "z_"]:
            q[c[2:]] = q[c]
    if k == "L":
        q = q[q.d >= "2022"]
    q["base"], q["t_base"] = q[BASE[k]], q["t_" + BASE[k]]
    return q.reset_index(drop=True)


def cap_of(q):
    n = q[q.base.notna()].groupby("d").size()
    return max(1, int(np.quantile(n, .9, method="lower")))


def met(q, r, cap, lo=IS[0], hi=OOS[1], cost=COST, full=False):
    """r：每筆毛報酬（nan＝不做）→ 固定本金每日損益的夏普、每筆、勝率、回撤、總獲利"""
    days = _W["days"]
    days = days[(days >= max(lo, q.d.min())) & (days <= hi)]
    ok = r.notna() & (q.d >= lo) & (q.d <= hi)
    x = r[ok] - cost
    p = x.groupby(q.d[ok]).sum().reindex(days, fill_value=0.0).to_numpy() / cap
    if len(x) < 20 or p.std() == 0:
        return {"n": int(len(x))}
    e = np.r_[0, p.cumsum()]
    dd = e - np.maximum.accumulate(e)
    o = {"n": int(len(x)), "sh": p.mean() / p.std(ddof=1) * 245 ** .5, "avg": x.mean() * 100, "win": (x > 0).mean() * 100, "dd": dd.min() * 100, "sum": p.sum() * 100, "ann": p.mean() * 24500}
    if full:
        o["p"], o["days"] = p, days
    return o


if __name__ == "__main__":
    {"sim": sim}[sys.argv[1]]()
