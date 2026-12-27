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
MINS = (0, 1, 2, 3, 5, 7, 10, 15, 20, 22, 30, 45, 60, 90)
_W: dict = {}


def _cache(f):
    """一個月的 1 分 K → /tmp/w/m_YYYY-MM.npz，只留用得到的股票日（之後 sim 讀這個，快很多）"""
    ks, ix, o = [], [0], []
    for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
        if k in _W and v and v[1]:
            ks.append(k)
            o.append(np.array(v[1], np.int32))
            ix.append(ix[-1] + len(v[1]))
    np.savez(f"/tmp/w/m_{Path(f).name[:7]}.npz", k=np.array(ks), ix=np.array(ix), a=np.vstack(o))


def cache():
    """訊號（feat）＋其他前一晚就選好的名單（dt50 兩輪；算「其他熱門股、同業」盤中平均用）"""
    from multiprocessing import get_context
    R = ROOT / "data" / "research"
    rd = lambda p: json.loads(gzip.decompress((R / p).read_bytes()))  # noqa: E731
    _W.update({r[0] + "|" + r[1]: 1 for r in rd("dtentry/feat.json.gz")["rows"]})
    for p in ("dt50/signals.json.gz", "dt50/second/signals.json.gz", "blackk2/signals.json.gz"):
        for v in rd(p).values():
            _W.update({r[0] + "|" + r[1]: 1 for r in v})
    Path("/tmp/w").mkdir(exist_ok=True)
    with get_context("fork").Pool(3) as p:
        p.map(_cache, [f for f in sorted(glob.glob(str(R / "intraday_1m/*.gz"))) if Path(f).name >= "2020-06"])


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


OPENF = G_PRE + G_OPEN + ["K類股1日", "K類股5日", "K類股實體", "個股減類股", "今開K類股跳空", "今開減類股", "今開跳空"]   # 09:01 就知道的
LAM = 1000.0


def ranks(P, cols, ref):
    """每個條件換成樣本內的百分位 −0.5～+0.5；缺值當 0（中間）"""
    out = np.zeros((len(P), len(cols)))
    for n, c in enumerate(cols):
        r = np.sort(ref[c].dropna().astype(float).to_numpy())
        x = P[c].astype(float).to_numpy()
        ok = np.isfinite(x)
        out[ok, n] = np.searchsorted(r, x[ok]) / len(r) - .5
    return out


def ridge(Z, y, lam=LAM):
    A = np.c_[np.ones(len(Z)), Z]
    W = np.eye(A.shape[1]) * lam
    W[0, 0] = 0
    return np.linalg.solve(A.T @ A + W, A.T @ y)


def pool():
    load("A")
    D = _W["D"]
    return D[D.bar & D.ks.str.contains("[AHGWTVXL]") & (D.d <= OOS[1]) & (D["今開跳空"] < STOP)]


def scores():
    """進場分數＝預估每筆淨報酬 %（樣本內的股票訓練；樣本內每一年用另外三年訓練的係數，不自己考自己）
    回傳 {(日期, 代號): (09:05 版, 09:01 版)}、係數"""
    import pandas as pd
    P = pool()
    D = _W["D"]
    D = D[D.bar & (D.d <= OOS[1])]
    res, coef = pd.DataFrame({"d": D.d, "c": D.c}), {}
    for lab, cols, ent in (("s5", FACT, "m5"), ("s1", OPENF, "m1")):
        T = P[P[ent].notna() & (P.d <= IS[1])]
        y, yr = (T[ent] - COST).to_numpy() * 100, T.d.str[:4].to_numpy()
        Zt, Za = ranks(T, cols, T), ranks(D, cols, T)
        b = ridge(Zt, y)
        s = b[0] + Za @ b[1:]
        for v in np.unique(yr):
            g = (D.d.str[:4] == v).to_numpy()
            bb = ridge(Zt[yr != v], y[yr != v])
            s[g] = bb[0] + Za[g] @ bb[1:]
        res[lab], coef[lab] = s, dict(zip(["常數", *cols], b))
        q = res.loc[T.index, lab]
        coef[lab + "_切點"] = {p_: float(np.quantile(q, p_ / 100)) for p_ in (20, 30, 40, 50, 60, 70, 80)}
    return res, coef


TRIG = {"ex90": "現行力竭，等到 10:30", "ev90": "現行力竭（不限連續創高），等到 10:30", "lo90": "拉高 1% 後 5 分 K 跌破前一根低點", "lo90b": "拉高 2% 後 5 分 K 跌破前一根低點", "vw": "拉高 1% 後跌回當天均價以下",
        "vw05": "拉高 0.5% 後跌回當天均價以下", "vw2": "拉高 2% 後跌回當天均價以下", "op": "拉高 1% 後跌破開盤價", "pb": "拉高 1% 後從高點回落 1.5%", "pb1": "拉高 1% 後從高點回落 1%",
        "pb2": "拉高 1% 後從高點回落 2%", "cl": "爆量高點之後跌破那根低點"}
KEEP, PS = .7, (0, 20, 30, 40, 50, 60)


def versions(k, q):
    """{(進場方式, 等不到／停損)：每筆毛報酬}；家族：fix 固定時間、wait 等轉弱、mix 混合"""
    b0 = BASE[k]
    t0 = int(b0[1:]) if b0[0] == "m" else 5
    fx, V = q[f"m{t0}"], {}
    for m in MINS:
        V[("fix", f"{9 + m // 60:02d}:{m % 60:02d} 直接進場")] = q[f"m{m}"]
    up = q[f"漲{t0}"] if t0 else q["漲5"]
    if t0:
        V[("fix", "開盤後在漲的才進場")] = fx.where(up > 0)
        V[("fix", "開盤後在跌的才進場")] = fx.where(up < 0)
        V[("fix", "前 5 分鐘漲 ≥ 1% 的不做")] = fx.where(~(q["漲5"] >= .01))
    if k in LONG:
        return V
    for c, n in TRIG.items():
        r = q[c]
        V[("wait", n + "｜等不到放棄")] = r
        V[("wait", n + "｜等不到放棄，停損改高點上方 0.5%")] = q[c + "_s"]
        V[("wait", n + "｜等不到 10:30 照空")] = r.where(r.notna(), q.m90)
        if t0:
            V[("mix", n + "｜在跌的先空、在漲的才等")] = fx.where(~(up > 0), r.where(q["t_" + c] >= t0))
            half = fx.add(r, fill_value=0) / 2 + 0
            V[("mix", n + "｜一半先空、一半等")] = half.where(fx.notna())
    for p in (1, 2):
        r = q[f"li{t0}_{p}"]
        V[("wait", f"掛高 {p}% 等成交｜沒成交放棄")] = r
        V[("wait", f"掛高 {p}% 等成交｜沒成交 10:30 照空")] = r.where(r.notna(), q.m90)
    return V


def ncap(q, r, c0):
    n = q[r.notna()].groupby("d").size()
    return max(c0, int(np.quantile(n, .9, method="lower")) if len(n) else 1)


def placebo(q, r, keep, cap, n=300, seed=1):
    """隨機對照：每天留下的比例換成別天的（整段平移），再從當天隨機留那麼多檔 → 樣本外夏普的分布"""
    m = (r.notna() & (q.d >= OOS[0])).to_numpy()
    x, d, kp = r[m].to_numpy() - COST, q.d[m].to_numpy(), keep[m].to_numpy()
    days, ix = np.unique(d, return_inverse=True)
    all_ = _W["days"][_W["days"] >= OOS[0]]
    frac, rng, out = np.bincount(ix, kp) / np.bincount(ix), np.random.default_rng(seed), []
    for _ in range(n):
        g = rng.random(len(x)) < np.roll(frac, rng.integers(5, max(6, len(days) - 5)))[ix]
        p = np.bincount(ix, x * g, len(days)) / cap
        out.append(p.sum() / len(all_) / max(np.sqrt((p ** 2).sum() / len(all_) - (p.sum() / len(all_)) ** 2), 1e-9) * 245 ** .5)
    return np.array(out)


def scan(ks=None, show=True):
    import warnings
    warnings.filterwarnings("ignore")
    SC, CO = scores()
    res = {}
    for k in ks or NAME:
        q = load(k)
        if q.base.notna().sum() < 60:
            print(NAME[k], "樣本太少", int(q.base.notna().sum()))
            continue
        q = q.merge(SC, on=["d", "c"], how="left")
        c0, B, m0 = cap_of(q), {}, BASE[k] == "m0"
        V = {("now", "現行"): q.base, **versions(k, q)}
        rows = []
        for (fam, n), r in V.items():
            early = n[:5] in ("09:00", "09:01", "09:02", "09:03") or (m0 and fam == "now")
            S, ct = (q.s1, CO["s1_切點"]) if early else (q.s5, CO["s5_切點"])
            for p in ((0,) if k in LONG else PS):
                keep = S >= ct[p] if p else S.notna() | True
                x = r.where(keep)
                cap = ncap(q, x, c0)
                a, b = met(q, x, cap, *IS), met(q, x, cap, *OOS)
                if "sh" in a and "sh" in b:
                    rows.append({"fam": fam, "name": n, "p": p, "cap": cap, "is": a, "oos": b, "gate": ""})
        if not rows:
            print(NAME[k], "樣本內或樣本外不到 20 筆")
            continue
        if k not in LONG:                                        # 單一條件：砍樣本內最差的三分之一
            for c in FACT:
                if m0 and c in G_IN + ["同業盤中5", "漲5"]:
                    continue
                x = q[c].astype(float)
                i = q.base.notna() & x.notna() & (q.d <= IS[1])
                if i.sum() < 60:
                    continue
                lo, hi = x[i].quantile([1 / 3, 2 / 3])
                t = np.where(x.isna(), 9, np.where(x <= lo, 0, np.where(x > hi, 2, 1)))
                w = int(np.argmin([q.base[i & (t == j)].mean() for j in range(3)]))
                r = q.base.where(pd_series(t != w, q))
                a, b = met(q, r, c0, *IS), met(q, r, c0, *OOS)
                if "sh" in a and "sh" in b:
                    rows.append({"fam": "one", "name": f"{LAB[c]}：不做最{'低中高'[w]}的三分之一", "p": 0, "cap": c0, "is": a, "oos": b, "gate": c, "w": w, "cut": [float(lo), float(hi)]})
        B = rows[0]
        res[k] = {"base": B, "rows": rows, "n": len(rows)}
        if not show:
            continue
        f = lambda o: f"n{o['n']:5d} 夏普{o['sh']:5.2f} 每筆{o['avg']:+.2f} 回撤{o['dd']:4.0f} 總{o['sum']:4.0f}"  # noqa: E731
        print(f"\n## {NAME[k]}（{len(rows)} 種）現行 cap{B['cap']} 內 {f(B['is'])} | 外 {f(B['oos'])}")
        for lab, sel in (("單一條件", lambda t: t["fam"] == "one"), ("現行＋分數", lambda t: t["fam"] == "now" and t["p"]), ("換時間", lambda t: t["fam"] == "fix" and not t["p"]),
                         ("等轉弱", lambda t: t["fam"] == "wait" and not t["p"]), ("混合", lambda t: t["fam"] == "mix" and not t["p"]), ("進場＋分數", lambda t: t["fam"] in ("fix", "wait", "mix") and t["p"])):
            xs = [t for t in rows if sel(t)]
            ok = [t for t in xs if t["is"]["sum"] >= KEEP * B["is"]["sum"]]
            for t in sorted(ok, key=lambda t: -t["is"]["sh"])[:2]:
                print(f"  {lab:6s} {t['name'][:34]:36s} ≥{t['p']:2d}% cap{t['cap']} 內 {f(t['is'])} | 外 {f(t['oos'])}")
            if not ok:
                print(f"  {lab:6s} 沒有一個總獲利 ≥ 七成（{len(xs)} 種）")
    return res


def _one(k):
    import contextlib
    import io
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        r = scan([k])
    return r, b.getvalue()


def scan_all():
    from multiprocessing import get_context
    res = {}
    with get_context("fork").Pool(4) as p:
        for r, t in p.imap(_one, NAME, chunksize=1):
            res.update(r)
            print(t, end="", flush=True)
    (OUTD / "scan.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")


def pd_series(x, q):
    import pandas as pd
    return pd.Series(x, index=q.index)


SLIP = {0: .10, 1: .201, 2: .179, 3: .162, 5: .157, 7: .15, 10: .145, 15: .14, 20: .134}   # 抽樣 626 筆的真實滑價（成交價比買一高多少 %，quotes.json）；09:20 以後用 0.134
FAM = {"one": "單一條件", "score": "現行＋分數", "fix": "換固定時間", "wait": "等轉弱", "mix": "混合", "both": "換進場＋分數"}


def real_cost(t):
    """每筆依進場分鐘扣真實滑價（收盤集合競價補，出場不另外算）"""
    ks = np.array(sorted(SLIP))
    v = np.array([SLIP[x] for x in ks])
    return costs.cost("stock_daytrade") + v[np.clip(np.searchsorted(ks, np.nan_to_num(t), side="right") - 1, 0, len(ks) - 1)] / 100


def rebuild(k, q, row, CO, dp=0, name=None):
    """掃描裡的一列 → (每筆毛報酬, 進場分鐘, 留下的遮罩, 沒加條件的報酬)"""
    V = {("now", "現行"): q.base, **versions(k, q)}
    n = name or row["name"]
    if row["fam"] == "one":
        lo, hi = row["cut"]
        x = q[row["gate"]].astype(float)
        t = np.where(x.isna(), 9, np.where(x <= lo, 0, np.where(x > hi, 2, 1)))
        keep, r = pd_series(t != row["w"], q), q.base
        return r.where(keep), q.t_base, keep, r
    r = V[(row["fam"], n)]
    early = n[:5] in ("09:00", "09:01", "09:02", "09:03") or (BASE[k] == "m0" and row["fam"] == "now")
    S, ct = (q.s1, CO["s1_切點"]) if early else (q.s5, CO["s5_切點"])
    p = row["p"] + dp if row["p"] else 0
    keep = S >= ct[p] if p else pd_series(np.ones(len(q), bool), q)
    if row["fam"] == "now":
        t = q.t_base
    elif n[2:3] == ":":
        t = pd_series(float(int(n[:2]) * 60 + int(n[3:5]) - 540), q)
    else:
        t = pd_series(30.0, q)
    return r.where(keep), t, keep, r


def winners(rows, B):
    """每一族只留樣本內夏普最高、總獲利 ≥ 七成的一個（機械挑，不看樣本外）"""
    out = {}
    for f, sel in (("one", lambda t: t["fam"] == "one"), ("score", lambda t: t["fam"] == "now" and t["p"]), ("fix", lambda t: t["fam"] == "fix" and not t["p"]), ("wait", lambda t: t["fam"] == "wait" and not t["p"]),
                   ("mix", lambda t: t["fam"] == "mix" and not t["p"]), ("both", lambda t: t["fam"] in ("fix", "wait", "mix") and t["p"])):
        xs = [t for t in rows if sel(t) and t["is"]["sum"] >= KEEP * B["is"]["sum"] and abs(t["is"]["sh"] - B["is"]["sh"]) > 1e-9]
        if xs:
            out[f] = max(xs, key=lambda t: t["is"]["sh"])
    return out


def _judge(k):
    import warnings
    warnings.filterwarnings("ignore")
    A = json.loads((OUTD / "scan.json").read_text())
    if k not in A or k in LONG:
        return k, None
    SC, CO = scores()
    q = load(k).merge(SC, on=["d", "c"], how="left")
    B, c0 = A[k]["base"], cap_of(q)
    fb = met(q, q.base, c0, full=True)
    res = {}
    for f, w in winners(A[k]["rows"], B).items():
        r, t, keep, r0 = rebuild(k, q, w, CO)
        cap = w["cap"]
        a, b, full = w["is"], w["oos"], met(q, r, cap, full=True)
        d = full["p"] - fb["p"]
        o = {"fam": f, "name": w["name"], "p": w["p"], "cap": cap, "is": a, "oos": b, "tdiff": float(d.mean() / d.std(ddof=1) * len(d) ** .5)}
        o["c1"] = a["sh"] > B["is"]["sh"] and a["sum"] >= KEEP * B["is"]["sum"]
        o["c2"] = b["sh"] > B["oos"]["sh"] and b["avg"] > B["oos"]["avg"] and b["sum"] >= KEEP * B["oos"]["sum"]
        o["c3"] = b["dd"] >= B["oos"]["dd"] - 2 and a["dd"] >= B["is"]["dd"] - 2
        gated, changed, c4 = w["p"] or f == "one", f in ("fix", "wait", "mix", "both"), True
        if gated:
            pl = placebo(q, r0, keep, cap, 1000)
            o["pl"], o["plp"] = float(np.median(pl)), float((pl >= b["sh"]).mean())
            c4 = o["plp"] < .05
        if changed:
            f0 = met(q, r0, ncap(q, r0, c0), full=True)
            d0 = f0["p"] - fb["p"]
            o["tentry"] = float(d0.mean() / d0.std(ddof=1) * len(d0) ** .5)
            c4 = c4 and o["tentry"] >= 2
        o["c4"] = bool(c4)
        s2 = [met(q, x, c, *R_, cost=COST + .002) for x, c in ((r, cap), (q.base, c0)) for R_ in (IS, OOS)]
        o["slip2"] = [x["sh"] for x in s2]
        rc = [met(q, x - pd_series(real_cost(tt), q), c, *R_, cost=0) for x, tt, c in ((r, t, cap), (q.base, q.t_base, c0)) for R_ in (IS, OOS)]
        o["real"], o["realbase"] = rc[:2], rc[2:]
        nb = []
        if w["p"]:
            nb += [rebuild(k, q, w, CO, dp=x)[0] for x in (-10, 10) if w["p"] + x in CO["s5_切點"]]
        if w["name"][2:3] == ":":
            m = int(w["name"][3:5])
            nx = next((x for x in MINS if x > m), None)
            if nx:
                nb.append(rebuild(k, q, w, CO, name=w["name"].replace(f":{m:02d}", f":{nx:02d}"))[0])
        o["nb"] = [[met(q, x, ncap(q, x, c0), *R_).get("sh") for R_ in (IS, OOS)] for x in nb]
        o["c5"] = bool(s2[1]["sh"] > s2[3]["sh"] and rc[1]["sh"] > rc[3]["sh"] and rc[0]["sh"] > rc[2]["sh"] and all(y[0] > B["is"]["sh"] * .95 and y[1] > B["oos"]["sh"] * .95 for y in o["nb"]))
        o["pass"] = sum(o[c] for c in ("c1", "c2", "c3", "c4", "c5"))
        res[f] = o
    return k, {"base": B, "fam": res}


def judge():
    from multiprocessing import get_context
    out = {}
    with get_context("fork").Pool(4) as p:
        for k, v in p.imap(_judge, NAME):
            if not v:
                continue
            out[k] = v
            B = v["base"]
            print(f"\n## {NAME[k]} 現行 內{B['is']['sh']:.2f}/{B['is']['avg']:+.2f}/{B['is']['dd']:.0f} 外{B['oos']['sh']:.2f}/{B['oos']['avg']:+.2f}/{B['oos']['dd']:.0f}")
            for f, o in v["fam"].items():
                a, b = o["is"], o["oos"]
                print(f" {FAM[f]:7s}{o['name'][:30]:32s}≥{o['p']:2d} 內{a['sh']:.2f}/{a['avg']:+.2f}/{a['dd']:.0f} 外{b['sh']:.2f}/{b['avg']:+.2f}/{b['dd']:.0f} 總比{a['sum'] / B['is']['sum']:.2f}/{b['sum'] / B['oos']['sum']:.2f} "
                      f"{''.join('✓' if o[c] else '✗' for c in ('c1', 'c2', 'c3', 'c4', 'c5'))} 隨機p{o.get('plp', float('nan')):.2f} 進場t{o.get('tentry', float('nan')):+.1f} 真實滑價 {o['real'][0]['sh']:.2f}/{o['real'][1]['sh']:.2f} 對 {o['realbase'][0]['sh']:.2f}/{o['realbase'][1]['sh']:.2f} 鄰近{[[round(z, 2) for z in y] for y in o['nb']]}", flush=True)
    (OUTD / "judge.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")


def live():
    """上線版（2026-12-28 起）逐筆，給策略總表：隔夜強日內弱 09:01＋09:00 版分數砍 30%；85g 09:05＋同一個 09:00 版分數砍 50%、一天分數最高 7 檔"""
    SC, CO = scores()
    L = ["策略,日期,代號,進場分數,報酬%（扣 0.33%）,出場"]
    for k, m, cut, top in (("H", "m1", 30, 10), ("G", "m5", 50, 7)):
        q = load(k).merge(SC, on=["d", "c"], how="left")
        q = q[q[m].notna() & (q.s1 >= CO["s1_切點"][cut])].copy()
        q = q[q.groupby("d").s1.rank(ascending=False, method="first") <= top]
        for a, b in ((IS, "樣本內"), (OOS, "樣本外"), ((IS[0], OOS[1]), "全期")):
            o = met(q, q[m], top, *a)
            print(NAME[k], b, {x: round(float(v), 2) for x, v in o.items()})
        L += [f"{NAME[k]},{o.d},{o.c},{o.s1:.3f},{(getattr(o, m) - COST) * 100:.3f},{'停損' if getattr(o, 's_' + m) == 1 else '收盤'}" for o in q.sort_values(["d", "c"]).itertuples()]
    (ROOT / "data/research/reports/dtentry_live_trades.csv").write_text("\ufeff" + "\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    {"live": live, "cache": cache, "sim": sim, "scan": scan_all, "judge": judge}[sys.argv[1]]()
