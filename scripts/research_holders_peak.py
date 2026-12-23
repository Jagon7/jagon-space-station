#!/usr/bin/env python3
"""
大戶／散戶／股東人數能不能預測股票高點（2026-12-23 使用者，起因是經濟日報航海王、記憶體三雄的籌碼文章）

  python scripts/research_holders_peak.py fill [--minutes 75]
      補集保官方查詢（qryStock，最近約 52 週）缺的格子：曾經進過「當週成交值前 300 名」的股票，其他週也要有，
      不然剛變熱門的股票（最需要看的）沒有 4～13 週前的資料可以比。先補每 4 週一格，再補中間的週。
      → data/research/holders_peak/fill.json.gz {資料日: {代號: [股東人數, 千張%, 400張以上%, 50張以下%, 千張人數, 集保總股數]}}
  python scripts/research_holders_peak.py study → opts → charts → report（依序跑）
      A 融資餘額（2013 起，涵蓋 2021 航海王；散戶代理）B 集保（最近約 52 週，真的股東人數／大戶／散戶）
      各做：飆股（價格 ≥ 一年低點 2 倍、離一年高點 20% 內）裡，籌碼發散之後的報酬、見頂機率、加在價格之上有沒有多出預測力、
      領先還是落後、代理準不準、已經回檔 20% 之後能不能分辨「真頭部」和「洗盤」
      → data/research/holders_peak/study.json

時點：集保資料日＝每週最後交易日，週末公布 → 下一個交易日開盤才能動；融資當天晚上公布 → 隔天開盤才能動。報酬一律從隔天開盤起算。
見頂（事後才知道的答案）：之後 H 天最高漲不到 10%，而且最低跌 ≥ 30%。
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "data" / "research" / "holders_peak"
FILL = OUT / "fill.json.gz"
FULL_FROM = "2026-10-08"      # 這週起 data/holders 有全市場


def _dump(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), mtime=0))


def _load(p: Path) -> dict:
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}


def fill(minutes: float):
    import fetch_holders as FH
    import research_holders_whale as W
    w, doc = W.weeks(), _load(FILL)
    tok, dates = FH.qry_session()
    state = {"tok": tok, "first": dates[0]}
    ds = list(w)
    pool = sorted({c for d in ds if d < FULL_FROM for c in w[d]})
    order = [d for k in (0, 2, 1, 3) for i, d in enumerate(ds) if i % 4 == k]
    end, n, miss = time.time() + minutes * 60, 0, 0
    for d in order:
        wk = d.replace("-", "")
        if wk not in dates:
            continue
        cur = doc.setdefault(d, {})
        for c in pool:
            if c in w[d] or c in cur:
                continue
            if time.time() > end or miss > 40:
                _dump(FILL, doc)
                print(f"停止：抓了 {n} 筆，連續沒資料 {miss}", flush=True)
                return
            lv = FH.qry(c, wk, state, raw=True)
            if lv:
                cur[c] = FH.summarize({k: (x[0], x[2]) for k, x in lv.items()}) + [int(lv.get(17, (0, 0, 0))[1])]
                n, miss = n + 1, 0
            else:
                cur[c] = None       # 那週還沒掛牌
                miss += 1
            time.sleep(0.6)
        _dump(FILL, doc)
        print(d, len(cur), f"累計 {n}", flush=True)


# ---------------- 面板 ----------------
SHIP = ("2603", "2609", "2615")
MEM = ("2408", "2344", "2337")


def base():
    """價格矩陣（A 還原收盤、OA 還原開盤，短缺補前值）、融資餘額矩陣"""
    import numpy as np
    import pandas as pd
    import research_newstrat_lib as N
    G, F = N.G, N.feats()
    ff = lambda x, k: pd.DataFrame(x).ffill(limit=k).to_numpy()  # noqa: E731
    A = ff(G["A"], 10)
    OA = np.where(np.isfinite(G["O"] * G["K"]) & ~G["BAD"], G["O"] * G["K"], A)
    M = np.full(A.shape, np.nan)
    ci = {c: j for j, c in enumerate(G["codes"])}
    for f in ("margin_stock_hist", "margin_stock_recent"):
        d = json.loads(gzip.decompress((ROOT / "data" / "research" / f"{f}.json.gz").read_bytes()))
        ix = [G["di"].get(x, -1) for x in d["days"]]
        for c, rows in d["codes"].items():
            j = ci.get(c)
            if j is not None:
                for t, r in zip(ix, rows):
                    if t >= 0 and r:
                        M[t, j] = r[0]
    M = ff(M, 5)
    roll = pd.DataFrame(A).rolling(250, min_periods=200)
    return {"G": G, "F": F, "A": A, "OA": OA, "M": M, "hi": roll.max().to_numpy(), "lo": roll.min().to_numpy(), "ci": ci}


def holders():
    """{資料日: {代號: [人數, 千張%, 400%, 50張以下%, 千張人數, 總股數]}}，官方每週檔＋補的格子"""
    import research_holders_whale as W
    w = W.weeks()
    for d, x in _load(FILL).items():
        for c, v in x.items():
            if v and d in w and c not in w[d]:
                w[d][c] = v
    return w


def forward(B, t, js, hs, Htop):
    """從 t+1 開盤起算：各 h 天報酬、扣掉同日股池平均的超額；之後 Htop 天的最高／最低"""
    import numpy as np
    A, OA = B["A"], B["OA"]
    T = len(A)
    out = {}
    p0 = OA[t + 1, js]
    for h in hs:
        if t + h < T:
            r = A[t + h, js] / p0 - 1
            out[f"f{h}"], out[f"x{h}"] = r, r - np.nanmean(r)
        else:
            out[f"f{h}"] = out[f"x{h}"] = np.full(len(js), np.nan)
    if t + Htop < T:
        w = A[t + 1:t + Htop + 1, js]
        out["mx"], out["mn"] = np.nanmax(w, 0) / p0 - 1, np.nanmin(w, 0) / p0 - 1
    else:
        out["mx"] = out["mn"] = np.full(len(js), np.nan)
    return out


def week_ends(days, start):
    from datetime import date
    wk = [date.fromisoformat(d).isocalendar()[:2] for d in days]
    return [t for t in range(len(days) - 1) if wk[t] != wk[t + 1] and days[t] >= start]


def panel_margin(B, H=120, start="2013-10-01"):
    import numpy as np
    import pandas as pd
    A, M, F, G = B["A"], B["M"], B["F"], B["G"]
    mlo = pd.DataFrame(M).rolling(250, min_periods=60).min().to_numpy()
    out = []
    for t in week_ends(G["days"], start):
        ok = (F["val20"][t] >= 1e8) & (G["C"][t] >= 10) & np.isfinite(B["hi"][t]) & (M[t - 60] >= 500) & (M[t - 20] > 0) & np.isfinite(M[t]) & np.isfinite(B["OA"][t + 1])
        js = np.flatnonzero(ok)
        a = A[t, js]
        out.append(pd.DataFrame({"d": G["days"][t], "t": t, "j": js, "up": a / B["lo"][t, js], "dist": a / B["hi"][t, js], "r20": a / A[t - 20, js] - 1,
                                 "r60": a / A[t - 60, js] - 1, "m20": M[t, js] / M[t - 20, js] - 1, "m60": M[t, js] / M[t - 60, js] - 1,
                                 "mlow": M[t, js] / np.maximum(mlo[t, js], 100), **forward(B, t, js, (20, 60, 120), H)}))
    return pd.concat(out, ignore_index=True)


def panel_holders(B, H=60, lags=(4, 13), step=1):
    """只留兩期總股數變動 ≤ 3% 的（增資、減資會讓人數跳動）；lag 4、13 週；step=4 只用每 4 週一格（716 檔全補齊的週）"""
    import numpy as np
    import pandas as pd
    G, F, A, M = B["G"], B["F"], B["A"], B["M"]
    w = holders()
    ds = list(w)
    tt = [max(i for i, x in enumerate(G["days"]) if x <= d) for d in ds]
    out = []
    for i in range(4, len(ds), step):
        t = tt[i]
        if t + 1 >= len(A):
            continue
        rows = []
        for c, x in w[ds[i]].items():
            j = B["ci"].get(c)
            if j is None or not x[0] or not (F["val20"][t, j] >= 1e8 and G["C"][t, j] >= 10 and np.isfinite(B["hi"][t, j]) and np.isfinite(B["OA"][t + 1, j])):
                continue
            r = {"j": j, "N": x[0], "b400": x[2], "r50": x[3]}
            for lag in lags:
                y = w[ds[i - lag]].get(c) if i >= lag else None
                if y and y[0] and not (x[5] and y[5] and abs(x[5] / y[5] - 1) > 0.03):
                    r[f"n{lag}"], r[f"b{lag}"], r[f"s{lag}"] = x[0] / y[0] - 1, x[2] - y[2], x[3] - y[3]
                    r[f"p{lag}"], r[f"mg{lag}"] = A[t, j] / A[tt[i - lag], j] - 1, (M[t, j] / M[tt[i - lag], j] - 1) if M[tt[i - lag], j] >= 500 else np.nan
            rows.append(r)
        X = pd.DataFrame(rows)
        js = X.j.to_numpy()
        a = A[t, js]
        X = X.assign(d=ds[i], t=t, up=a / B["lo"][t, js], dist=a / B["hi"][t, js], r20=a / A[t - 20, js] - 1, r60=a / A[t - 60, js] - 1, **forward(B, t, js, (20, 60), H))
        out.append(X)
    return pd.concat(out, ignore_index=True)


# ---------------- 統計 ----------------
def clus(x, g):
    """平均（%）與群集穩健 t（同一季／同一月的樣本一起漲跌，當一個群集）"""
    import numpy as np
    x = x[np.isfinite(x)]
    g = g[x.index]
    if len(x) < 30 or g.nunique() < 4:
        return [None if not len(x) else round(float(x.mean() * 100), 2), None]
    m = x.mean()
    s = (x - m).groupby(g).sum()
    k = len(s)
    return [round(float(m * 100), 2), round(float(m / (np.sqrt((s ** 2).sum() * k / (k - 1)) / len(x))), 1)]


def row(X, hs, key):
    ok = X[X.mx.notna()]
    r = {"n": len(X), "stocks": int(X.j.nunique()), "top%": round(float(ok.top.mean() * 100), 1) if len(ok) else None,
         "up30%": round(float((ok.mx >= .3).mean() * 100), 1) if len(ok) else None}
    for h in hs:
        r[f"x{h}"] = clus(X[f"x{h}"], X[key])
        r[f"f{h}"] = clus(X[f"f{h}"], X[key])
    return r


def winners(D):
    import numpy as np
    W = D[(D.up >= 2) & (D.dist >= 0.8)].copy()
    W["top"] = np.where(W.mx.isna(), np.nan, ((W.mx < 0.10) & (W.mn <= -0.30)).astype(float))
    return W


def auc(W, price, chip, tr, te):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    Z = W.dropna(subset=["top"] + price + chip)
    a, b = Z[tr(Z.d)], Z[te(Z.d)]
    out = {"訓練筆數": len(a), "檢驗筆數": len(b), "檢驗期見頂%": round(float(b.top.mean() * 100), 1)}
    for nm, cols in (("只看價格", price), ("只看籌碼", chip), ("價格＋籌碼", price + chip)):
        x, y = a[cols].clip(-1, 5), b[cols].clip(-1, 5)
        mu, sd = x.mean(), x.std()
        m = LogisticRegression(max_iter=1000).fit((x - mu) / sd, a.top)
        out[nm] = round(float(roc_auc_score(b.top, m.predict_proba((y - mu) / sd)[:, 1])), 3)
    return out


def fm(D, y, xs, lags):
    """每週橫斷面：排名（0～1）對報酬回歸，第一個變數係數＝最多減最少的報酬差（%）；t 用 Newey-West"""
    import numpy as np
    b = []
    for _, g in D.groupby("d"):
        g = g[[y] + xs].dropna()
        if len(g) >= 60:
            X = np.c_[np.ones(len(g)), g[xs].rank(pct=True) - .5]
            b.append(np.linalg.lstsq(X, g[y].clip(-.6, 1.5), rcond=None)[0][1])
    b = np.array(b)
    if len(b) < 10:
        return None
    v = b - b.mean()
    L = min(lags, len(b) // 3)
    s = v @ v / len(b) + 2 * sum((1 - k / (L + 1)) * (v[k:] @ v[:-k]) / len(b) for k in range(1, L + 1))
    return {"差%": round(float(b.mean() * 100), 2), "t": round(float(b.mean() / np.sqrt(s / len(b))), 1), "週": len(b)}


def pullback(B, sig, start, H=120, end=None):
    """飆股從一年高點第一次收盤回檔 ≥ 20%：sig(t_hi, t, j) 分組 → 之後 H 天有沒有創新高"""
    import numpy as np
    import pandas as pd
    A, F, G = B["A"], B["F"], B["G"]
    T, S = A.shape
    t0 = next(i for i, d in enumerate(G["days"]) if d >= start)
    ev = []
    for j in range(S):
        a, last = A[:, j], -1
        for t in range(max(t0, 250), T - 1):
            hi = B["hi"][t, j]
            if not (a[t] <= hi * .8 and F["val20"][t, j] >= 1e8 and hi >= 2 * B["lo"][t, j]):
                continue
            th = t - 249 + int(np.nanargmax(a[t - 249:t + 1]))
            if th == last or t - th > 60:
                continue
            last = th
            s = sig(th, t, j)
            if s is None or not np.isfinite(s):
                continue
            p0, full = B["OA"][t + 1, j], t + H < T
            liq = F["val20"][t] >= 1e8
            mk = np.nanmean(A[t + H, liq] / B["OA"][t + 1, liq] - 1) if full else np.nan
            ev.append({"d": G["days"][t], "j": j, "s": s, "newhi": float(np.nanmax(a[t + 1:t + H + 1]) > hi) if full else np.nan,
                       "f": a[t + H] / p0 - 1 if full else np.nan, "x": a[t + H] / p0 - 1 - mk if full else np.nan, "mn": np.nanmin(a[t + 1:t + H + 1]) / p0 - 1 if full else np.nan})
    return pd.DataFrame(ev)


def study():
    import numpy as np
    import pandas as pd
    B = base()
    G = B["G"]
    R = {}
    # A 融資（長歷史）
    D = panel_margin(B)
    D["q"] = pd.PeriodIndex(D.d, freq="Q").astype(str)
    W = winners(D)
    W["g"] = pd.qcut(W.m60, 5, labels=False)
    hs = (20, 60, 120)
    a = {"全部飆股": row(W, hs, "q")}
    for g in range(5):
        a[f"融資 60 日變化 第 {g + 1} 組（中位 {W[W.g == g].m60.median() * 100:+.0f}%）"] = row(W[W.g == g], hs, "q")
    for x in (2, 3, 5):
        a[f"融資 ≥ 一年低點 {x} 倍"] = row(W[W.mlow >= x], hs, "q")
    a["融資 60 日增 ≥ 100%"] = row(W[W.m60 >= 1], hs, "q")
    a["價漲 ≥ 30% 但融資減（大戶還在）"] = row(W[(W.r60 >= .3) & (W.m60 < 0)], hs, "q")
    R["margin"] = {"期間": [D.d.min(), D.d.max()], "股週": len(D), "組": a}
    P, K = ["up", "dist", "r20", "r60"], ["m20", "m60", "mlow"]
    R["margin"]["AUC"] = {"≤2019 訓練→2020 起": auc(W, P, K, lambda d: d < "2019-07", lambda d: d >= "2020"),
                          "2020～2023-06 訓練→2024 起": auc(W, P, K, lambda d: (d >= "2020") & (d < "2023-07"), lambda d: d >= "2024")}
    R["margin"]["橫斷面 60 天"] = {n: {"單獨": fm(X, "x60", ["m60"], 26), "控制漲幅": fm(X, "x60", ["m60", "r20", "r60", "up"], 26)}
                               for n, X in (("全期", D), ("≤2019", D[D.d < "2020"]), ("2020 起", D[D.d >= "2020"]))}
    R["margin"]["相關"] = {"和過去 60 天漲幅": round(float(D.m60.corr(D.r60, "spearman")), 3), "和未來 60 天超額": round(float(D.m60.corr(D.x60, "spearman")), 3)}
    yr = {}
    for y, X in W.groupby(W.d.str[:4]):
        hi, lo = X[X.m60 >= X.m60.quantile(.8)], X[X.m60 <= X.m60.quantile(.2)]
        yr[y] = [len(X), round(float((hi.x60.mean() - lo.x60.mean()) * 100), 1)]
    R["margin"]["逐年：融資增最多 − 最少（60 天超額差 %）"] = yr
    # B 集保（一年）
    E = panel_holders(B)
    E["q"] = E.d.str[:7]
    V = winners(E)
    h2 = (20, 60)
    b = {"全部飆股": row(V, h2, "q")}
    for k, nm, bad in (("n13", "股東人數 13 週增幅", 1), ("b13", "400 張大戶 13 週變化", -1), ("s13", "50 張以下散戶 13 週變化", 1),
                       ("n4", "股東人數 4 週增幅", 1), ("b4", "400 張大戶 4 週變化", -1)):
        X = V.dropna(subset=[k])
        q = pd.qcut(X[k], 3, labels=False)
        q = q if bad > 0 else 2 - q
        for g, t in ((2, "最發散"), (0, "最集中")):
            b[f"{nm}：{t} 1/3（中位 {X[q == g][k].median() * (100 if k[0] == 'n' else 1):+.1f}{'%' if k[0] == 'n' else ' 百分點'}）"] = row(X[q == g], h2, "q")
    X = V[(V.n13 >= .3) & (V.b13 <= -3)]
    b["文章型：13 週股東 +30% 以上且大戶 −3 百分點以上"] = row(X, h2, "q")
    X = V[(V.n4 >= .15) & (V.b4 <= -2)]
    b["快版：4 週股東 +15% 以上且大戶 −2 百分點以上"] = row(X, h2, "q")
    R["holders"] = {"期間": [E.d.min(), E.d.max()], "週": int(E.d.nunique()), "股週": len(E), "檔": int(E.j.nunique()), "組": b}
    R["holders"]["橫斷面"] = {f"{k}→{h} 天": {"單獨": fm(E, f"x{h}", [k], h // 5), "控制漲幅": fm(E, f"x{h}", [k, "r20", "r60", "up"], h // 5)}
                           for k in ("n4", "b4", "s4", "n13", "b13", "s13") for h in (20, 60)}
    R["holders"]["相關（spearman）"] = {k: {"同期股價": round(float(E[k].corr(E["p" + k[1:]], "spearman")), 3), "未來 20 天超額": round(float(E[k].corr(E.x20, "spearman")), 3),
                                   "同期融資變化": round(float(E[k].corr(E["mg" + k[1:]], "spearman")), 3)} for k in ("n4", "b4", "s4", "n13", "b13", "s13")}
    # 實際頭部：2026 年內一年低點起漲 ≥ 100%、見高後 60 天內跌 ≥ 30%
    w = holders()
    ds = list(w)
    names = _names()
    peaks = []
    A = B["A"]
    for j, c in enumerate(G["codes"]):
        t0 = G["di"][ds[13]] if ds[13] in G["di"] else 0
        seg = A[t0:, j]
        if not np.isfinite(seg).any():
            continue
        tp = t0 + int(np.nanargmax(seg))
        if tp + 5 >= len(A) or not (A[tp, j] >= 2 * B["lo"][tp, j]) or np.nanmin(A[tp:tp + 61, j]) > .7 * A[tp, j] or not B["F"]["val20"][tp, j] >= 1e8:
            continue
        i = max(k for k, d in enumerate(ds) if d <= G["days"][tp])
        g = lambda k: w[ds[k]].get(c) if 0 <= k < len(ds) else None  # noqa: E731,B023
        x, y, z = g(i), g(i - 13), g(i + 13)
        if not x or not y or not x[0] or not y[0] or (x[5] and y[5] and abs(x[5] / y[5] - 1) > .03):
            continue
        ser = [(ds[k], g(k)) for k in range(max(0, i - 26), i + 1) if g(k) and g(k)[0]]
        peaks.append({"code": c, "name": names.get(c, ""), "peak": G["days"][tp], "up": round(float(A[tp, j] / B["lo"][tp, j]), 1),
                      "drop": round(float(np.nanmin(A[tp:tp + 61, j]) / A[tp, j] - 1) * 100, 1), "n13": round((x[0] / y[0] - 1) * 100, 1), "b13": round(x[2] - y[2], 1),
                      "after_n": round((z[0] / x[0] - 1) * 100, 1) if z and z[0] else None, "after_b": round(z[2] - x[2], 1) if z else None,
                      "bigMaxWk": max(ser, key=lambda q: q[1][2])[0]})
    K_ = pd.DataFrame(peaks)
    R["peaks"] = {"檔數": len(K_), "list": peaks}
    if len(K_):
        n = K_
        R["peaks"].update({"見高前 13 週：股東增 ≥ 30%": round(float((n.n13 >= 30).mean() * 100)), "見高前 13 週：大戶減": round(float((n.b13 < 0).mean() * 100)),
                           "兩個都有（≥30%、≤−3）": round(float(((n.n13 >= 30) & (n.b13 <= -3)).mean() * 100)),
                           "前 13 週中位（股東%、大戶百分點）": [float(n.n13.median()), float(n.b13.median())],
                           "後 13 週中位（股東%、大戶百分點）": [float(n.after_n.median()), float(n.after_b.median())], "後 13 週有資料": int(n.after_b.notna().sum())})
    # 回檔 20% 之後：籌碼能不能分辨真頭部
    M = B["M"]
    ev = pullback(B, lambda th, t, j: M[t, j] / M[th, j] - 1 if M[th, j] >= 500 else None, "2013-10-01")
    ev["q"] = pd.PeriodIndex(ev.d, freq="Q").astype(str)
    X = ev.dropna(subset=["f"]).copy()
    X["g"] = pd.qcut(X.s, 3, labels=False)
    R["pullback_margin"] = {f"第 {g + 1} 組（從高點起融資中位 {x.s.median() * 100:+.0f}%）": {"n": len(x), "半年內創新高%": round(float(x.newhi.mean() * 100), 1),
                            "120 天報酬": clus(x.f, x.q), "120 天超額": clus(x.x, x.q), "再跌 ≥ 20%": round(float((x.mn <= -.2).mean() * 100), 1)} for g, x in X.groupby("g")}
    wt = {G["di"][d]: d for d in ds if d in G["di"]}
    keys = sorted(wt)

    def chip(th, t, j):
        a_ = [k for k in keys if k <= th]
        b_ = [k for k in keys if k <= t]
        if not a_ or not b_ or a_[-1] == b_[-1]:
            return None
        x, y = w[wt[b_[-1]]].get(G["codes"][j]), w[wt[a_[-1]]].get(G["codes"][j])
        return x[2] - y[2] if x and y and x[0] and y[0] else None
    ev = pullback(B, chip, ds[0], H=60)
    X = ev.dropna(subset=["f"]).copy()
    X["q"] = X.d.str[:7]
    X["g"] = pd.qcut(X.s, 3, labels=False)
    R["pullback_holders"] = {f"第 {g + 1} 組（從高點起大戶中位 {x.s.median():+.1f} 百分點）": {"n": len(x), "60 天內創新高%": round(float(x.newhi.mean() * 100), 1),
                             "60 天報酬": clus(x.f, x.q), "60 天超額": clus(x.x, x.q), "再跌 ≥ 20%": round(float((x.mn <= -.2).mean() * 100), 1)} for g, x in X.groupby("g")}
    # 案例
    cs = {}
    for c in SHIP:
        j = B["ci"][c]
        t = [k for k in week_ends(G["days"], "2020-06-01") if G["days"][k] < "2022-04-01"][::2]
        cs[c] = [[G["days"][k], round(float(A[k, j]), 2), None if not np.isfinite(M[k, j]) else int(M[k, j])] for k in t]
    for c in MEM + ("2330", "2603"):
        cs["w" + c] = [[d, round(float(A[G["di"][d], B["ci"][c]]), 1), w[d][c][0], w[d][c][2], w[d][c][3]] for d in ds if c in w[d] and d in G["di"]]
    R["cases"] = cs
    # 離高點遠近、每檔第一次出現、逐月
    Z = V.dropna(subset=["n13", "b13"])
    z = {}
    for nm, lo, hi in (("離一年高點 3% 內", .97, 9), ("3%～10%", .9, .97), ("10%～20%", .8, .9)):
        X = Z[(Z.dist >= lo) & (Z.dist < hi)]
        z[nm + "：股東 13 週增 ≥ 20%"], z[nm + "：其餘"] = row(X[X.n13 >= .2], h2, "q"), row(X[X.n13 < .2], h2, "q")
    f1 = Z[Z.n13 >= .2].sort_values("t").drop_duplicates("j")
    z["每檔只算第一次出現股東 ≥ 20%"] = row(f1, h2, "q")
    R["holders"]["離高點遠近"] = z
    R["holders"]["逐月（股東 ≥ 20% 對 其餘，60 天超額 %）"] = {m: [int((x.n13 >= .2).sum()), round(float(x[x.n13 >= .2].x60.mean() * 100), 1), round(float(x[x.n13 < .2].x60.mean() * 100), 1)]
                                                 for m, x in Z[Z.x60.notna()].groupby("q")}
    R["holders"]["AUC"] = auc(Z, P, ["n13", "b13", "s13"], lambda d: d < "2026-06-15", lambda d: d >= "2026-06-15")
    k = Z[Z.top.notna()]
    sg = k.n13 >= .2
    R["holders"]["當警報"] = {"訊號次數": int(sg.sum()), "命中率%": round(float(k[sg].top.mean() * 100), 1), "沒訊號時見頂%": round(float(k[~sg].top.mean() * 100), 1),
                            "抓到幾成的見頂週%": round(float((k.top[sg].sum()) / k.top.sum() * 100), 1)}
    # 補齊檢查：每 4 週一格的週別，716 檔全部有資料（沒有「剛變熱門所以缺 13 週前」的問題）
    g4 = winners(panel_holders(B, lags=(12,), step=4)).dropna(subset=["n12"])
    g4["q"] = g4.d
    R["holders"]["補齊檢查（每 4 週、12 週增幅）"] = {"週": sorted(g4.d.unique()), "股東 ≥ 20%": row(g4[g4.n12 >= .2], h2, "q"), "其餘": row(g4[g4.n12 < .2], h2, "q")}
    # 頭部前後的中位路徑
    path = {}
    if len(K_):
        for wk_ in range(-20, 14):
            ns, bs = [], []
            for q in peaks:
                i = max(k_ for k_, d in enumerate(ds) if d <= q["peak"])
                if not 0 <= i + wk_ < len(ds):
                    continue
                x, y = w[ds[i + wk_]].get(q["code"]), w[ds[i]].get(q["code"])
                if x and y and x[0] and y[0] and not (x[5] and y[5] and abs(x[5] / y[5] - 1) > .03):
                    ns.append((x[0] / y[0] - 1) * 100)
                    bs.append(x[2] - y[2])
            path[wk_] = [len(ns), round(float(np.median(ns)), 2), round(float(np.median(bs)), 2)] if len(ns) >= 20 else None
    R["path"] = path
    # 反例：籌碼發散卻續漲
    X = V[(V.n13 >= .3) & (V.b13 <= -3) & (V.mx >= .3)].sort_values("mx", ascending=False).drop_duplicates("j")
    R["counter"] = [{"code": G["codes"][int(r.j)], "name": names.get(G["codes"][int(r.j)], ""), "d": r.d, "n13": round(r.n13 * 100), "b13": round(r.b13, 1), "之後60天最高": round(r.mx * 100)} for r in X.head(12).itertuples()]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "study.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return R


# ---------------- 應用：強勢股續抱，籌碼發散就避開／賣出 ----------------
IS_END = "2026-07-31"        # 先定好：集保只有約 8 個月能用（要先有 13 週前的資料），約對半切
_C: dict = {}


def chips():
    """每個集保資料日：{t: {j: (股東增幅, 大戶變化, 散戶變化)}}，lag 4／13 週；t＝資料日收盤"""
    if "chips" in _C:
        return _C["chips"]
    B = _C.setdefault("B", base())
    w = holders()
    ds = list(w)
    di = B["G"]["di"]
    out = {}
    for lag in (4, 13):
        z = {}
        for i in range(lag, len(ds)):
            t = di.get(ds[i])
            if t is None:
                continue
            q = {}
            for c, x in w[ds[i]].items():
                y, j = w[ds[i - lag]].get(c), B["ci"].get(c)
                if j is not None and y and x[0] and y[0] and not (x[5] and y[5] and abs(x[5] / y[5] - 1) > 0.03):
                    q[j] = (x[0] / y[0] - 1, x[2] - y[2], x[3] - y[3])
            z[t] = q
        out[lag] = z
    _C["chips"] = out
    return out


def bad_chip(p, t, j, B):
    """籌碼發散？沒有資料 → None"""
    m = p["mode"]
    if m == "none":
        return False
    if m == "margin":
        M = B["M"]
        return bool(M[t, j] / M[t - 60, j] - 1 >= p["th"]) if t >= 60 and M[t - 60, j] >= 500 else None
    v = chips()[p["lag"]].get(t, {}).get(j)
    if v is None:
        return None
    return {"n": v[0] >= p["th"], "big": v[1] <= -p["bth"], "retail": v[2] >= p["bth"], "both": v[0] >= p["th"] and v[1] <= -p["bth"]}[m]


def run(p, cost_mult=1.0, seed=None, slip=0.0, start=None):
    """每週一次。資料日 t 收盤的價格＋當週集保（週末公布）→ t+1：先開盤賣、收盤買（使用者的「收盤買、早盤賣」）"""
    import numpy as np
    from bt import Result, costs
    B = _C.setdefault("B", base())
    G, F, A, OA = B["G"], B["F"], B["A"], B["OA"]
    cst = costs.cost("stock_swing", cost_mult) + slip * 2
    days, T = G["days"], len(G["days"])
    wk = sorted(chips()[13]) if p["mode"] != "margin" and start is None else week_ends(days, start)
    wks = {t + 1 + p["delay"] * 5: t for t in wk if t + 1 + p["delay"] * 5 < T}
    rng = np.random.default_rng(seed) if seed is not None else None
    cash, pos, eq, expo, trades, blocked, days_n = 1.0, {}, {}, {}, [], {"漲停買不到": 0, "跌停延後賣": 0}, 0
    tw60 = F["tw_ma60"]
    sell = set()
    amt_ratio = []

    def close(j, t, px, why):
        nonlocal cash
        q = pos.pop(j)
        v = q["val"] * px / q["last"] * (1 - cst / 2)
        cash += v
        trades.append({"in": days[q["t"]], "out": days[t], "ret": float(v / q["amt"] - 1), "hold": t - q["t"], "code": G["codes"][j], "why": why})

    for t in range(min(wks), T):
        s = wks.get(t)
        why = {}
        cand = []
        if s is not None:
            ok = (F["val20"][s] >= 1e8) & (G["C"][s] >= 10) & (A[s] >= 2 * B["lo"][s]) & (A[s] >= p["near"] * B["hi"][s]) & (A[s] > F["ma60"][s])
            js = np.flatnonzero(ok)
            bc = {int(j): bad_chip(p, s, j, B) for j in set(js) | set(pos)}
            if rng is not None:      # 隨機對照：同樣比例的股票被「籌碼」擋掉／賣掉，但抽籤決定
                rate = np.mean([bool(v) for v in bc.values()]) if bc else 0
                bc = {j: (v if v is None else bool(rng.random() < rate)) for j, v in bc.items()}
            for j in list(pos):
                if p["ma"] and A[s, j] < F["ma60"][s, j]:
                    why[j] = "跌破 60 日線"
                elif p["use"] in ("exit", "all") and bc.get(j):
                    why[j] = "籌碼發散"
            cand = [int(j) for j in js if j not in pos and not (p["use"] in ("avoid", "all") and bc.get(int(j)) is not False)]
            if p["use"] == "exit":
                cand = [j for j in cand if bc.get(j) is not None or p["mode"] == "none"]
            cand.sort(key=lambda j: -(A[s, j] / A[s - 60, j]))
            if p["tw"] and not G["TW"][s] > tw60[s]:
                cand = []
        for j in list(pos):          # 賣：開盤（或收盤）
            if j in why or j in sell:
                if G["BAD"][t, j] or not np.isfinite(G["O"][t, j]) or (G["O"][t, j] if p["sell"] == "open" else G["C"][t, j]) <= F["ld"][t, j]:
                    sell.add(j)
                    blocked["跌停延後賣"] += 1
                    continue
                sell.discard(j)
                close(j, t, OA[t, j] if p["sell"] == "open" else A[t, j], why.get(j, "延後賣出"))
        if p["stop"]:                # 停損：盤中觸價，跳空用開盤
            for j in list(pos):
                sp, lo = pos[j]["px"] * (1 - p["stop"]), G["L"][t, j] * G["K"][t, j]
                if np.isfinite(lo) and not G["BAD"][t, j] and lo <= sp and G["C"][t, j] > F["ld"][t, j]:
                    close(j, t, min(OA[t, j], sp), "停損")
        for j, q in pos.items():
            if np.isfinite(A[t, j]):
                q["val"] *= A[t, j] / q["last"]
                q["last"] = A[t, j]
        nav = cash + sum(q["val"] for q in pos.values())
        for j in cand:
            if len(pos) >= p["N"]:
                break
            if j in pos or G["BAD"][t, j] or not np.isfinite(G["C"][t, j]):
                continue
            at_open = p["buy"] == "open"
            if (G["O"][t, j] if at_open else G["C"][t, j]) >= F["lu"][t, j]:
                blocked["漲停買不到"] += 1
                continue
            px = OA[t, j] if at_open else A[t, j]
            amt = min(cash, nav / p["N"])
            if amt < nav * 0.01:
                break
            cash -= amt
            amt_ratio.append(float(G["VAL"][t, j]))
            pos[j] = {"t": t, "px": px, "amt": amt, "val": amt * (1 - cst / 2) * A[t, j] / px, "last": A[t, j]}
        nav = cash + sum(q["val"] for q in pos.values())
        eq[days[t]], expo[days[t]] = nav, 1 - cash / nav
    op = [{"code": G["codes"][j], "in": days[q["t"]], "ret": float(q["val"] / q["amt"] - 1)} for j, q in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"open": op, "blocked": blocked, "val": amt_ratio, "curves": _bench(min(eq))})


PARAMS = dict(N=10, mode="n", lag=13, th=.2, bth=3, use="all", near=.8, ma=True, tw=False, stop=None, buy="close", sell="open", delay=0)


def spec():
    from bt import Spec
    return Spec(
        id="sw_holders_exit", name="強勢股續抱＋股東人數暴增就避開或賣出", kind="swing",
        idea="已經漲一倍以上的強勢股，如果股東人數 13 週內暴增（散戶大量進場），就不買；手上有的就賣。航海王和記憶體股的文章說：籌碼從大戶流到散戶，就是頭部。",
        economics="假設：大戶資訊多、先賣，散戶追高接手，之後沒有人再買。沒被套利掉的原因可能是集保一週才公布一次，而且高點附近放空很危險。"
                  "會失效的情況：股東人數增加只是因為股票變熱門（大多頭裡，熱門股會繼續漲），或是下跌途中散戶攤平（頭部早就過了，訊號太晚）。",
        hypothesis="強勢股裡，股東人數 13 週增 ≥ 20% 的，之後報酬比其他強勢股差",
        universe="普通股、20 日均成交值 ≥ 1 億、收盤 ≥ 10 元、收盤 ≥ 一年低點 2 倍、離一年高點 20% 內、站上 60 日線、有 13 週前的集保資料",
        entry="每週集保資料公布後，下一個交易日收盤買；股東 13 週增幅 < 20% 的才買，依近 60 天漲幅取前面的，補滿 10 檔",
        exit="股東 13 週增幅 ≥ 20% 或收盤跌破 60 日線（每週檢查一次）→ 下一個交易日開盤賣", stop="不另設停損（另測 −10%、−15%）",
        sizing="10 格等權、複利", execution="資料日收盤的價格＋週末公布的集保 → 下一個交易日開盤賣、收盤買；收盤漲停買不到；開盤跌停賣不掉順延",
        data=["集保股權分散表官方查詢（最近約 52 週）", "data/research/yahoo_adj（還原日線）", "data/research/margin_stock_*（融資，2013 起，另測用）"],
        start="2026-04-01", is_end=IS_END, params=PARAMS, grid={"th": [.1, .2, .3], "lag": [4, 13], "N": [5, 10, 20], "near": [.8, .9]},
        cost="stock_swing", capital_note="10 格等權，每格 1/10 資金（例：本金 100 萬，每檔 10 萬，最多同時 10 檔）", script="scripts/research_holders_peak.py", oos_clean=False)


def opts():
    """10 個優化點＋十輪攻防要的數字（全部實測）→ data/research/holders_peak/opts.json"""
    import numpy as np
    from bt import validate as V
    B = _C.setdefault("B", base())

    def q(p, r=None, **k):
        r = r or run({**PARAMS, **p}, **k)
        m, a, b = V.metrics(r), V.metrics(r, None, IS_END), V.metrics(r, "2026-08-01")
        t = m.get("trades") or {}
        return {"夏普": round(m["sharpe"], 2), "年化": round(m["cagr"], 1), "DD": round(m["mdd"], 1), "筆數": t.get("n"), "每筆": None if t.get("avg") is None else round(t["avg"], 2),
                "勝率": None if t.get("win") is None else round(t["win"]), "累計": round((list(r.eq.values())[-1] - 1) * 100, 1),
                "前半夏普": a and round(a["sharpe"], 2), "後半夏普": b and round(b["sharpe"], 2)}
    b0 = run(PARAMS)
    O = {"基準（股東 ≥ 20% 避開＋賣出）": q({}, b0), "沒有籌碼條件": q({"mode": "none"})}
    for nm, p in (("只避開不賣", {"use": "avoid"}), ("只賣不避開", {"use": "exit"}), ("有集保資料才買，但不用籌碼條件", {"th": 99}), ("門檻 10%", {"th": .1}), ("門檻 30%", {"th": .3}), ("門檻 50%", {"th": .5}), ("看 4 週（≥ 10%）", {"lag": 4, "th": .1}),
                  ("改看大戶 −3 百分點", {"mode": "big"}), ("改看散戶 +3 百分點", {"mode": "retail"}), ("股東＋大戶都要（文章型）", {"mode": "both"}), ("5 檔", {"N": 5}), ("20 檔", {"N": 20}),
                  ("停損 −10%", {"stop": .1}), ("停損 −15%", {"stop": .15}), ("不看 60 日線", {"ma": False}), ("加權在 60 日線上才買", {"tw": True}), ("離高點 10% 內", {"near": .9}),
                  ("改成開盤買", {"buy": "open"}), ("改成收盤賣", {"sell": "close"}), ("晚一週才動作", {"delay": 1})):
        O[nm] = q(p)
    O["成本加倍"], O["每邊多 0.3% 滑價"] = q({}, cost_mult=2.0), q({}, slip=.003)
    rnd = [q({}, seed=i) for i in range(20)]
    O["隨機擋掉同樣比例（20 次平均）"] = {k: round(float(np.mean([x[k] for x in rnd])), 2) for k in ("夏普", "年化", "DD", "累計")}
    O["隨機擋掉：贏過基準的次數"] = int(sum(x["累計"] >= O["基準（股東 ≥ 20% 避開＋賣出）"]["累計"] for x in rnd))
    for nm, p in (("融資版 2013 起：沒有籌碼條件", {"mode": "none"}), ("融資版 2013 起：融資 60 日增 ≥ 50% 避開＋賣出", {"mode": "margin", "th": .5}), ("融資版 2013 起：≥ 100%", {"mode": "margin", "th": 1.0})):
        O[nm] = q(p, start="2013-10-01")
    v = np.array(b0.extra["val"])
    names = json.loads((ROOT / "data" / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    ind = {c: x["name"] for x in names.values() for lf in x["leaves"].values() for c in lf["codes"]}
    by, day = {}, [d for d in b0.eq]
    for x in b0.trades + [{**o, "out": "9999"} for o in b0.extra["open"]]:
        for d in day:
            if x["in"] <= d < x["out"]:
                by.setdefault(d, []).append(ind.get(x["code"], "不知道"))
    top = [max(z.count(i) for i in set(z)) / len(z) for z in by.values() if len(z) >= 3]
    tr = b0.trades
    O["_攻防"] = {"買進股當天成交值（中位／最低 10%，億）": [round(float(np.median(v)) / 1e8, 1), round(float(np.percentile(v, 10)) / 1e8, 1)], **b0.extra["blocked"],
                 "單一產業占持股（平均／最高 %）": [round(float(np.mean(top)) * 100), round(float(np.max(top)) * 100)],
                 "賣出原因": {w: [sum(x["why"] == w for x in tr), round(float(np.mean([x["ret"] for x in tr if x["why"] == w])) * 100, 2)] for w in {x["why"] for x in tr}},
                 "起訖": [day[0], day[-1]], "加權同期 %": round(float(B["G"]["TW"][B["G"]["di"][day[-1]]] / B["G"]["TW"][B["G"]["di"][day[0]]] - 1) * 100, 1),
                 "0050 同期（不含息）%": (lambda c: round((c[max(c)] / c[min(c)] - 1) * 100, 1))(_bench(day[0])["0050（不含息）"])}
    (OUT / "opts.json").write_text(json.dumps(O, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return O


def charts():
    """docs/research/img/holders_peak_{path,ship,winners}.png"""
    import datetime as dt

    from bt import report
    plt = report.plt_setup()
    R = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    img = ROOT / "docs" / "research" / "img"
    BL, OR, INK, G2 = "#257de0", "#f47230", "#1f1f1f", "#6b6b6b"
    plt.rcParams.update({"text.color": INK, "axes.labelcolor": G2, "xtick.color": G2, "ytick.color": G2, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#c9c9c9", "grid.color": "#e8e8e8", "axes.grid": True, "axes.axisbelow": True, "font.size": 11})
    # 1 真正的頭部前後
    pt = [(int(k), v[1], v[2]) for k, v in R["path"].items() if v]
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.4))
    for a, i, c, t in ((ax[0], 1, BL, "股東人數（和見高那週比，%）"), (ax[1], 2, OR, "400 張以上大戶持股（和見高那週比，百分點）")):
        a.axvline(0, color=G2, lw=1)
        a.axhline(0, color="#c9c9c9", lw=1)
        a.plot([x[0] for x in pt], [x[i] for x in pt], color=c, lw=2)
        a.set_title(t, loc="left", fontsize=12)
        a.set_xlabel("離股價最高點幾週（0＝見高）")
    fig.suptitle(f"{R['peaks']['檔數']} 檔漲一倍以上、見高後跌 30% 以上的股票：籌碼是見高之後才散開（中位數，2026 年）", x=.01, ha="left", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, .95))
    fig.savefig(img / "holders_peak_path.png", dpi=170)
    plt.close(fig)
    # 2 長榮：融資早就暴增，股價後來才漲
    z = [x for x in R["cases"]["2603"] if x[2]]
    X = [dt.date.fromisoformat(x[0]) for x in z]
    fig, ax = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    ip = max(range(len(z)), key=lambda i: z[i][1])
    im = next(i for i, x in enumerate(z) if x[2] >= 5 * z[0][2])
    for a, i, c, t in ((ax[0], 1, BL, "長榮還原股價（元）"), (ax[1], 2, OR, "長榮融資餘額（張）")):
        a.plot(X, [x[i] for x in z], color=c, lw=2)
        a.set_title(t, loc="left", fontsize=12)
        a.set_ylim(0)
        for k in (im, ip):
            a.axvline(X[k], color=G2, lw=1, ls=":")
    ax[1].yaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    top = z[ip][1]
    ax[0].text(X[im], top * .8, f" {z[im][0][:7]}：融資已是起點 5 倍\n 股價 {z[im][1]:.0f} 元", fontsize=10)
    ax[0].text(X[ip], top * 1.0, f" {z[ip][0]}：股價 {top:.0f} 元", fontsize=10, va="top")
    fig.tight_layout()
    fig.savefig(img / "holders_peak_ship.png", dpi=170)
    plt.close(fig)
    # 3 強勢股：股東暴增後的 60 天超額報酬，逐月
    m = R["holders"]["逐月（股東 ≥ 20% 對 其餘，60 天超額 %）"]
    ks = list(m)
    fig, ax = plt.subplots(figsize=(10, 4.4))
    for o, i, c, t in ((-.19, 1, OR, "股東 13 週增 20% 以上"), (.19, 2, BL, "其他強勢股")):
        b = ax.bar([x + o for x in range(len(ks))], [m[k][i] for k in ks], width=.35, color=c, label=t)
        ax.bar_label(b, fmt="%+.1f", fontsize=9, color=INK, padding=2)
    ax.axhline(0, color=G2, lw=1)
    ax.set_xticks(range(len(ks)), ks)
    ax.grid(axis="x", visible=False)
    ax.margins(y=.15)
    ax.set_title("強勢股之後 60 個交易日的報酬，扣掉同日全體股票平均（%，依訊號月份）", loc="left", fontsize=12)
    ax.legend(frameon=False, loc="best")
    fig.tight_layout()
    fig.savefig(img / "holders_peak_winners.png", dpi=170)
    plt.close(fig)


def make_report(only_doc=False):
    """docs/research/holders_peak.md（能不能預測高點）＋ docs/research/sw_holders_exit.md（避開／賣出規則，制式流程）"""
    from bt import report, run_pipeline
    R = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    O = json.loads((OUT / "opts.json").read_text(encoding="utf-8"))
    docs = ROOT / "docs" / "research"
    H, M, K = R["holders"], R["margin"], R["peaks"]
    f = lambda v, h: "—" if v.get(h) is None or v[h][0] is None else f"{v[h][0]:+.1f}%（t {v[h][1] if v[h][1] is not None else '—'}）"  # noqa: E731
    tbl = lambda g, h: "\n".join([f"| 分組 | 樣本（股週）／檔數 | 見頂機率 | 之後又漲 ≥ 30% | {h[1:]} 天超額報酬 |", "|---|---|---|---|---|"]  # noqa: E731
                                 + [f"| {k} | {v['n']:,}／{v['stocks']} | {v['top%']}% | {v['up30%']}% | {f(v, h)} |" for k, v in g.items()])
    al, mo = H["當警報"], H["逐月（股東 ≥ 20% 對 其餘，60 天超額 %）"]
    body = (OUT / "text.md").read_text(encoding="utf-8")
    parts = {
        "{{集保表}}": tbl(H["組"], "x60"), "{{遠近表}}": tbl(H["離高點遠近"], "x60"), "{{融資表}}": tbl(M["組"], "x60"),
        "{{頭部}}": "\n".join([f"- 共 {K['檔數']} 檔", f"- 見高前 13 週，股東增 ≥ 30%：{K['見高前 13 週：股東增 ≥ 30%']}%；大戶減少：{K['見高前 13 週：大戶減']}%；兩個都有（大戶減 ≥ 3 百分點）：{K['兩個都有（≥30%、≤−3）']}%",
                             "- 見高前 13 週中位數：股東 {:+.1f}%、大戶 {:+.1f} 百分點".format(*K["前 13 週中位（股東%、大戶百分點）"]),
                             "- 見高後 13 週中位數：股東 {:+.1f}%、大戶 {:+.1f} 百分點（{} 檔有資料）".format(*K["後 13 週中位（股東%、大戶百分點）"], K["後 13 週有資料"])]),
        "{{AUC}}": "\n".join(["| 資料 | 檢驗筆數 | 只看價格 | 只看籌碼 | 價格＋籌碼 |", "|---|---|---|---|---|"]
                             + [f"| {k} | {v['檢驗筆數']:,} | {v['只看價格']} | {v['只看籌碼']} | {v['價格＋籌碼']} |" for k, v in {**{"融資 " + a: b for a, b in M["AUC"].items()}, "集保（2026-06-15 前訓練→之後）": H["AUC"]}.items()]),
        "{{逐月}}": "\n".join(["| 月份 | 股東 ≥ 20%（股週） | 股東 ≥ 20% 超額 | 其他強勢股超額 |", "|---|---|---|---|"] + [f"| {k} | {v[0]} | {v[1]:+.1f}% | {v[2]:+.1f}% |" for k, v in mo.items()]),
        "{{警報}}": "、".join(f"{k} {v}" for k, v in al.items()),
        "{{相關}}": "\n".join(["| 籌碼變化 | 和同期股價 | 和未來 20 天超額 | 和同期融資變化 |", "|---|---|---|---|"] + [f"| {n} | {H['相關（spearman）'][k]['同期股價']:+.2f} | {H['相關（spearman）'][k]['未來 20 天超額']:+.2f} | {H['相關（spearman）'][k]['同期融資變化']:+.2f} |"
                              for k, n in (("n13", "股東人數 13 週增幅"), ("b13", "400 張大戶 13 週變化"), ("s13", "50 張以下散戶 13 週變化"))]),
        "{{反例}}": "\n".join(f"- {x['code']} {x['name']}（{x['d']}）：前 13 週股東 +{x['n13']}%、大戶 {x['b13']} 百分點，之後 60 天內最高又漲 {x['之後60天最高']}%" for x in R["counter"][:8]),
        "{{回檔}}": "\n".join([f"- 融資 {k}：{v['n']} 次，半年內創新高 {v['半年內創新高%']}%、再跌 ≥ 20% {v['再跌 ≥ 20%']}%" for k, v in R["pullback_margin"].items()]
                             + [f"- 集保 {k}：{v['n']} 次，60 天內創新高 {v['60 天內創新高%']}%、再跌 ≥ 20% {v['再跌 ≥ 20%']}%" for k, v in R["pullback_holders"].items()])}
    for k, v in parts.items():
        body = body.replace(k, v.replace("飆股", "強勢股"))
    (docs / "holders_peak.md").write_text(body, encoding="utf-8")
    if only_doc:
        return
    sp = spec()
    out = run_pipeline(sp, run, n_random=5, walk_forward=False)
    t = json.loads((OUT / "exit_text.json").read_text(encoding="utf-8"))
    sh = lambda k: "夏普 {夏普}、每筆 {每筆}%、勝率 {勝率}%、DD {DD}%、累計 {累計}%".format(**O[k])  # noqa: E731
    ol = [(n + "（已測）", "；".join(f"{k} → {sh(k)}" for k in ks)) for n, ks in t["opt"]]
    import research_newstrat_lib as N
    md = report.build(out, t["conclusion"], ol, t["app"], t["cases"], N.data_check_px() + "；集保：官方查詢，兩期總股數變動 > 3% 的不比（增減資會讓人數跳動；部分週別沒有總股數，無法檢查）",
                      "只有現在還掛牌的股票（沒有下市股）；集保股池是「曾進過當週成交值前 300 名」；歷史只有約 52 週")
    print(report.save(out, md + "\n" + (docs / "sw_holders_exit_debate.md").read_text(encoding="utf-8")))


def _bench(d0):
    """0050 含息（還原價）"""
    r = json.loads((ROOT / "data" / "research" / "yahoo" / "0050.TW.json").read_text(encoding="utf-8"))["d"]
    return {"0050（不含息）": {x[0]: x[4] for x in r if x[0] >= d0 and x[4]}}


def _names():
    from bt import report
    return report._names()


if __name__ == "__main__":
    if sys.argv[1:2] == ["study"]:
        study()
    if sys.argv[1:2] == ["opts"]:
        opts()
    if sys.argv[1:2] == ["report"]:
        make_report("--doc" in sys.argv)
    if sys.argv[1:2] == ["charts"]:
        charts()
    if sys.argv[1:2] == ["fill"]:
        fill(float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 75)
