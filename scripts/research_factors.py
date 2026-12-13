#!/usr/bin/env python3
"""
因子日曆（使用者給的 364 張因子卡）逐一測試：能用台股現有資料算的就算，不能算的寫清楚缺什麼
  個股截面因子：每月最後一個交易日收盤算因子（只用當天以前的資料）→ 隔天開盤進場、抱到下個月底收盤；
               股池＝普通股、收盤 ≥ 10 元、20 日均成交 ≥ 5000 萬（research_newstrat_lib.liquid）
               看：每月 Rank IC（因子 vs 下個月報酬的等級相關）、五分位超額報酬（對股池等權）、
                   Q5−Q1 多空、只做多 Q5（扣換手成本 bt.costs stock_swing）；樣本內 ≤ 2019-12、之後樣本外
  時間序列因子（大盤擇時）：因子 vs 加權指數之後 20 個交易日報酬，五分位切點只用樣本內
判定（一次測很多因子，門檻比單一研究嚴）：
  有效＝全期 IC t 值 |t| ≥ 3，且樣本內外方向相同、樣本外 |t| ≥ 1.5
  可能有效＝全期 |t| ≥ 2 且兩段方向相同；其他＝無效
結果寫 data/research/factors/<批次>.json
用法：python scripts/research_factors.py xs <因子…>   （個股截面，要 yahoo_adj → GitHub Actions）
      python scripts/research_factors.py ts <因子…>   （大盤擇時，repo 內資料就能跑）
"""
from __future__ import annotations

import gzip
import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTDIR = DATA / "research" / "factors"
IS_END = "2019-12-31"
IS_1M = "2025-06-30"   # 1 分 K 2024 前每天只有 30～80 檔，股池 ≥ 50 檔的月份從 2024 才有，切點放 2025 年中


def _t(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    if len(xs) < 6:
        return {"n": len(xs), "mean": None, "t": None}
    m, sd = st.mean(xs), st.pstdev(xs)
    return {"n": len(xs), "mean": m, "t": m / (sd / math.sqrt(len(xs))) if sd else None}


def _verdict(full, ins, oos, sign=1):
    if full["t"] is None or ins["t"] is None or oos["t"] is None:
        return "資料不足"
    same = (ins["mean"] > 0) == (oos["mean"] > 0)
    if abs(full["t"]) >= 3 and same and abs(oos["t"]) >= 1.5:
        return "有效"
    if abs(full["t"]) >= 2 and same:
        return "可能有效"
    return "無效"


def _verdict2(icv, d, lsf, lso, rf):
    """可交易判定（2026-12-13 起）：排名 IC 顯著不代表等權買賣賺得到。
    有效＝IC 有效＋好端減壞端每月報酬差 t≥2＋樣本外報酬差同號＋控制流動性與波動後殘差 IC 同號 |t|≥2。"""
    if icv == "資料不足" or lsf["t"] is None:
        return "資料不足"
    spread_ok = lsf["t"] >= 2 and lso["mean"] is not None and lso["mean"] > 0
    resid_ok = rf["t"] is not None and rf["mean"] * d > 0 and abs(rf["t"]) >= 2
    if icv == "有效" and spread_ok and resid_ok:
        return "有效"
    if icv in ("有效", "可能有效") and lsf["t"] >= 1.5 and (lso["mean"] or 0) > 0:
        return "可能有效"
    if icv in ("有效", "可能有效"):
        return "IC顯著但賺不到"
    return "無效"


_CTRL = None


def _controls():
    """控制變數：20 天平均成交金額（log，近似規模／流動性）、20 天日報酬標準差"""
    global _CTRL
    if _CTRL is None:
        import pandas as pd
        import research_newstrat_lib as N
        with np.errstate(invalid="ignore", divide="ignore"):
            liq = np.log(pd.DataFrame(N.G["VAL"]).rolling(20, min_periods=15).mean().to_numpy())
        liq[~np.isfinite(liq)] = np.nan
        vol = pd.DataFrame(_rets()).rolling(20, min_periods=15).std().to_numpy()
        _CTRL = (liq, vol)
    return _CTRL


def _rank(a):
    """一維 nan-aware 等級（0～1）"""
    out = np.full(a.shape, np.nan)
    ok = np.isfinite(a)
    if ok.sum() < 2:
        return out
    r = a[ok].argsort().argsort().astype(float)
    out[ok] = r / (ok.sum() - 1)
    return out


# ================================================================== 個股截面
def _month_ends(days):
    return [i for i in range(len(days) - 1) if days[i][:7] != days[i + 1][:7]]


def xs_test(name: str, fac: np.ndarray, sign_hint: int, note: str, is_end: str = IS_END) -> dict:
    """fac[t,j]：第 t 天收盤就知道的因子值；在月底取值"""
    import research_newstrat_lib as N
    from bt import costs
    G = N.G
    days, O, A, K = G["days"], G["O"], G["A"], G["K"]
    univ = N.liquid(False)
    me = [i for i in _month_ends(days) if days[i] >= "2012-01-01"]
    cst = costs.cost("stock_swing")
    liq, vol = _controls()
    ics, ics_is, ics_oos = [], [], []
    rics = []                         # 控制流動性＋波動後的殘差 IC
    qret = defaultdict(list)          # 五分位 → 每月超額報酬
    qsets, rows = [], []
    for a, b in zip(me[:-1], me[1:]):
        if a + 1 >= len(days):
            break
        x = np.where(univ[a], fac[a], np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            fwd = A[b] / (O[a + 1] * K[a + 1]) - 1     # 隔天開盤（還原）買、下個月底收盤
        ok = np.isfinite(x) & np.isfinite(fwd) & ~G["BAD"][a + 1]
        if ok.sum() < 50:
            continue
        xr, fr = _rank(np.where(ok, x, np.nan)), _rank(np.where(ok, fwd, np.nan))
        ic = float(np.corrcoef(xr[ok], fr[ok])[0, 1])
        ics.append(ic)
        (ics_is if days[a] <= is_end else ics_oos).append(ic)
        okc = ok & np.isfinite(liq[a]) & np.isfinite(vol[a])
        if okc.sum() >= 50:
            Z = np.column_stack([np.ones(okc.sum()), _rank(np.where(okc, liq[a], np.nan))[okc], _rank(np.where(okc, vol[a], np.nan))[okc]])
            y = _rank(np.where(okc, x, np.nan))[okc]
            res = y - Z @ np.linalg.lstsq(Z, y, rcond=None)[0]
            if np.std(res) > 0:
                rics.append((days[a], float(np.corrcoef(res, _rank(np.where(okc, fwd, np.nan))[okc])[0, 1])))
        bench = float(np.mean(fwd[ok]))
        q = np.minimum((xr * 5).astype(int), 4)
        qs = {}
        for k in range(5):
            m = ok & (q == k)
            if m.sum():
                qs[k] = float(np.mean(fwd[m])) - bench
                qret[k].append((days[a], qs[k]))
        qsets.append((days[a], qs, {k: (set(np.flatnonzero(ok & (q == k)).tolist()), fwd, bench) for k in (0, 4)}))
        rows.append(days[a])
    full, ins, oos = _t(ics), _t(ics_is), _t(ics_oos)
    # 方向只用樣本內 IC 決定（不用卡片猜的方向，也不偷看樣本外）
    d = (1 if ins["mean"] > 0 else -1) if ins["mean"] is not None else sign_hint
    ls, top, prev_top = [], [], set()
    for day, qs, sets in qsets:
        if 0 in qs and 4 in qs:
            ls.append((day, (qs[4] - qs[0]) * d))
        sel, fwd, bench = sets[4 if d > 0 else 0]
        if sel:
            turn = 1 - len(sel & prev_top) / len(sel)
            top.append((day, float(np.mean(fwd[list(sel)])) - bench - cst * turn))
            prev_top = sel
    lsf = _t([v for _, v in ls])
    lsi, lso = _t([v for dd, v in ls if dd <= is_end]), _t([v for dd, v in ls if dd > is_end])
    rf = _t([v for _, v in rics])
    tp = [v for _, v in top]
    icv = _verdict(full, ins, oos)
    return {"name": name, "kind": "xs", "note": note, "months": len(ics), "from": rows[0] if rows else None, "to": rows[-1] if rows else None,
            "ic": full, "icIS": ins, "icOOS": oos, "icir": (full["mean"] / st.pstdev(ics) * math.sqrt(12)) if ics and st.pstdev(ics) else None,
            "residIC": {**rf, "is": _t([v for dd, v in rics if dd <= is_end]), "oos": _t([v for dd, v in rics if dd > is_end])},
            "quintiles": {k + 1: _t([v for _, v in qret[k]]) for k in range(5)},
            "direction": d, "signHint": sign_hint,
            "longShort": {**lsf, "is": lsi, "oos": lso},
            "longOnly": {**_t(tp), "annExcess": (st.mean(tp) * 12) if tp else None,
                         "is": _t([v for dd, v in top if dd <= is_end]), "oos": _t([v for dd, v in top if dd > is_end])},
            "icVerdict": icv, "verdict": _verdict2(icv, d, lsf, lso, rf), "isEnd": is_end}


def _rets():
    import research_newstrat_lib as N
    G = N.G
    A = G["A"]
    r = np.full(A.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = A[1:] / A[:-1] - 1
    r[G["BAD"]] = np.nan
    return r


def _rollmean(x, n, minp):
    import pandas as pd
    return pd.DataFrame(x).rolling(n, min_periods=minp).mean().to_numpy()


def f_max_abn():
    """1/08 最大異常日收益率 ABNRETD：過去 21 天 |個股日報酬 − 股池等權日報酬| 的最大值（注意力 → 之後反轉，預期負）"""
    import pandas as pd
    import research_newstrat_lib as N
    r = _rets()
    u = N.liquid(False)
    mkt = np.nanmean(np.where(u, r, np.nan), axis=1)
    ab = np.abs(r - mkt[:, None])
    return pd.DataFrame(ab).rolling(21, min_periods=15).max().to_numpy(), -1


def f_amihud():
    """1/12 Amihud 非流動性（原卡是期貨，改用個股）：過去 20 天 |日報酬| ÷ 成交金額 的平均（預期正：非流動性補償）"""
    import research_newstrat_lib as N
    r = _rets()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = np.abs(r) / N.G["VAL"]
    x[~np.isfinite(x)] = np.nan
    return _rollmean(x, 20, 15) * 1e8, 1


def f_mom_j20_l3():
    """1/09 截面動量（原卡是期貨，改用個股）：回看 J=20 天、跳過最近 L=3 天的報酬（預期正）"""
    import research_newstrat_lib as N
    A = N.G["A"]
    x = np.full(A.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        x[23:] = A[20:-3] / A[:-23] - 1
    return x, 1


def f_peer_mom():
    """1/04 動量溢出（卡片原意是地理鄰近，台股沒有公司所在地資料 → 改用同產業）：同產業其他公司市值加權的過去 21 天報酬
    市值＝現在的股本 × 當天收盤（股本用現在的，有偏差）；預期正"""
    import research_new_high as nh
    import research_newstrat_lib as N
    G = N.G
    sec = nh.sector_map()
    try:
        sh = json.loads((DATA / "strategy" / "shares.json").read_text(encoding="utf-8")).get("shares") or {}
    except (OSError, ValueError):
        sh = {}
    A, C = G["A"], G["C"]
    r21 = np.full(A.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        r21[21:] = A[21:] / A[:-21] - 1
    cap = C * np.array([float(sh.get(c) or np.nan) for c in G["codes"]])[None, :]
    groups = defaultdict(list)
    for j, c in enumerate(G["codes"]):
        if sec.get(c):
            groups[sec[c]].append(j)
    out = np.full(A.shape, np.nan)
    for js in groups.values():
        if len(js) < 3:
            continue
        js = np.array(js)
        w = np.nan_to_num(cap[:, js])
        rv = np.nan_to_num(r21[:, js])
        has = np.isfinite(r21[:, js]) & (w > 0)
        w = np.where(has, w, 0)
        tot_w, tot_wr = w.sum(1, keepdims=True), (w * rv).sum(1, keepdims=True)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[:, js] = np.where((tot_w - w) > 0, (tot_wr - w * rv) / (tot_w - w), np.nan)
    return out, 1


def f_herd_margin():
    """1/05 散戶羊群效應的代理版（台股沒有小單資金流）：過去 20 天「日報酬 R_t」和「隔天融資餘額變化 ΔM_{t+1}」的等級相關
    融資戶追漲殺跌越明顯 → 預期負。只在月底算（每月底用到 t−1 為止的配對，ΔM_t 當天晚上才公布）"""
    import research_newstrat_lib as N
    G = N.G
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        z = json.load(gzip.open(DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None:
                    M[t, j] = x[0]
    with np.errstate(invalid="ignore", divide="ignore"):
        dM = np.full(M.shape, np.nan)
        dM[1:] = M[1:] / M[:-1] - 1
    r = _rets()
    out = np.full(M.shape, np.nan)
    for t in _month_ends(G["days"]):
        if t < 25:
            continue
        R = r[t - 21:t - 1]          # R_k，k＝t−21 … t−2
        S = dM[t - 20:t]             # ΔM_{k+1}
        for j in range(M.shape[1]):
            a, b = R[:, j], S[:, j]
            ok = np.isfinite(a) & np.isfinite(b)
            if ok.sum() >= 15 and np.std(a[ok]) > 0 and np.std(b[ok]) > 0:
                out[t, j] = np.corrcoef(_rank(a[ok]), _rank(b[ok]))[0, 1]
    return out, -1


_BARS = None


def _bars():
    global _BARS
    if _BARS is None:
        import research_intraday as ri
        _BARS = ri.load_bars()
    return _BARS


def _intraday_daily(fn):
    """每天每檔（有 1 分 K 的）算一個值 → 對齊 N.G；fn(m 分鐘 bars, pc) → 值"""
    import research_newstrat_lib as N
    G = N.G
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    out = np.full(G["C"].shape, np.nan)
    for d, stocks in _bars().items():
        t = di.get(d)
        if t is None:
            continue
        for c, s in stocks.items():
            j = ci.get(c)
            if j is None or not s["m"]:
                continue
            v = fn(s["m"], s["pc"])
            if v is not None:
                out[t, j] = v
    return out


def f_extreme_rev():
    """1/07 極端收益反轉（要 1 分 K；只有 intraday_1m 有的熱門股，股池有選樣偏差）：
    每天找「偏離當天分鐘報酬中位數最多」那一根的報酬 r1、和它前一根的報酬 r0；月底取過去 20 天平均，rank(r1)＋rank(r0)；預期負（反轉）"""
    def fn(m, pc):
        ks = sorted(m)
        px = [m[k][3] for k in ks]                       # 收盤（相對昨收 bp）
        if len(px) < 60:
            return None
        rr = [((1 + px[i] / 1e4) / (1 + px[i - 1] / 1e4) - 1) for i in range(1, len(px))]
        md = st.median(rr)
        i = max(range(len(rr)), key=lambda k: abs(rr[k] - md))
        return rr[i], (rr[i - 1] if i > 0 else 0.0)
    import research_newstrat_lib as N
    G = N.G
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    r1 = np.full(G["C"].shape, np.nan)
    r0 = np.full(G["C"].shape, np.nan)
    for d, stocks in _bars().items():
        t = di.get(d)
        if t is None:
            continue
        for c, s in stocks.items():
            j = ci.get(c)
            if j is None or not s["m"]:
                continue
            v = fn(s["m"], s["pc"])
            if v:
                r1[t, j], r0[t, j] = v
    a, b = _rollmean(r1, 20, 10), _rollmean(r0, 20, 10)
    out = np.full(a.shape, np.nan)
    for t in range(a.shape[0]):
        if np.isfinite(a[t]).sum() >= 20:
            out[t] = _rank(a[t]) + _rank(b[t])
    return out, -1


def f_bias_1m():
    """1/11 乖離率（1 分 K 高頻版）：收盤價相對當天 1 分 K 收盤平均（≈ 全天均價）的偏離 %，過去 20 天線性衰減加權；預期負（偏離越多越回檔）"""
    def fn(m, pc):
        cl = [m[k][3] for k in sorted(m)]
        if len(cl) < 60:
            return None
        ma = st.mean(1 + x / 1e4 for x in cl)
        return ((1 + cl[-1] / 1e4) / ma - 1) * 100
    x = _intraday_daily(fn)
    w = np.arange(1, 21, dtype=float)
    out = np.full(x.shape, np.nan)
    for t in range(20, x.shape[0]):
        seg = x[t - 19:t + 1]
        ok = np.isfinite(seg)
        cnt = ok.sum(0)
        num = np.nansum(np.where(ok, seg, 0) * w[:, None], 0)
        den = (ok * w[:, None]).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[t] = np.where(cnt >= 10, num / den, np.nan)
    return out, -1


XS = {
    "max_abn": (f_max_abn, "1/08 最大異常日收益率（行為金融－注意力）"),
    "amihud": (f_amihud, "1/12 Amihud 非流動性（原卡期貨 → 改個股）"),
    "mom_j20_l3": (f_mom_j20_l3, "1/09 截面動量 J=20、L=3（原卡期貨 → 改個股）"),
    "peer_mom": (f_peer_mom, "1/04 動量溢出（地理 → 改同產業，台股沒有公司所在地資料）"),
    "herd_margin": (f_herd_margin, "1/05 散戶羊群效應（小單資金流 → 改用融資餘額變化代理）"),
    "extreme_rev": (f_extreme_rev, "1/07 極端收益反轉（1 分 K，只有熱門股）", IS_1M),
    "bias_1m": (f_bias_1m, "1/11 乖離率高頻版（1 分 K，只有熱門股）", IS_1M),
}


# ================================================================== 大盤擇時（時間序列）
def _twii():
    return {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}


def ts_test(name, sig: dict, sign_hint: int, note: str, h: int = 20, is_end: str = IS_END) -> dict:
    """sig：{日期: 因子值}（當天收盤就知道）→ 加權指數之後 h 天報酬；五分位切點只用樣本內"""
    tw = _twii()
    ds = sorted(tw)
    ix = {d: i for i, d in enumerate(ds)}
    pts = []
    for d, v in sorted(sig.items()):
        i = ix.get(d)
        if i is None or i + h >= len(ds) or v is None or not math.isfinite(v):
            continue
        pts.append((d, v, (tw[ds[i + h]] / tw[d] - 1) * 100))
    ins = sorted(v for d, v, _ in pts if d <= is_end)
    if len(ins) < 50:
        return {"name": name, "kind": "ts", "note": note, "verdict": "資料不足（樣本內太少）", "n": len(pts)}
    cuts = [ins[int(len(ins) * k / 5)] for k in range(1, 5)]

    def q(v):
        return sum(v >= c for c in cuts)
    res = {}
    for part, f in (("全期", lambda d: True), ("樣本內", lambda d: d <= is_end), ("樣本外", lambda d: d > is_end)):
        g = defaultdict(list)
        for d, v, r in pts:
            if f(d):
                g[q(v)].append(r)
        res[part] = {k + 1: {"n": len(g[k]), "avg": st.mean(g[k]) if g[k] else None} for k in range(5)}
    # 非重疊（每 h 天取一次）的 Q5−Q1：避免重疊報酬灌水
    sp = []
    for k in range(0, len(pts), h):
        d, v, r = pts[k]
        sp.append((d, q(v), r))
    hi = [r for d, qq, r in sp if qq == 4]
    lo = [r for d, qq, r in sp if qq == 0]
    diff = (st.mean(hi) - st.mean(lo)) * sign_hint if hi and lo else None
    sd = math.sqrt(st.pvariance(hi) / len(hi) + st.pvariance(lo) / len(lo)) if len(hi) > 1 and len(lo) > 1 else None

    def part_diff(fp):
        a = [r for d, qq, r in sp if qq == 4 and fp(d)]
        b = [r for d, qq, r in sp if qq == 0 and fp(d)]
        return ((st.mean(a) - st.mean(b)) * sign_hint) if a and b else None
    di_, do_ = part_diff(lambda d: d <= is_end), part_diff(lambda d: d > is_end)
    t = diff / sd if diff is not None and sd else None
    same = di_ is not None and do_ is not None and (di_ > 0) == (do_ > 0)
    verdict = "有效" if t is not None and abs(t) >= 3 and same else "可能有效" if t is not None and abs(t) >= 2 and same else "無效"
    return {"name": name, "kind": "ts", "note": note, "h": h, "isEnd": is_end, "n": len(pts), "from": pts[0][0], "to": pts[-1][0], "cuts": cuts,
            "quintiles": res, "q5q1": {"diff": diff, "t": t, "is": di_, "oos": do_, "nonOverlap": len(sp)}, "verdict": verdict, "signHint": sign_hint}


def t_vol5w():
    """1/01 價格波動率（Pindyck；原卡是商品期貨用近月／次近月推現貨）→ 台股直接用加權指數：
    過去 5 週的日對數報酬，依「距上個交易日天數 n」用全期標準差 s_n/s_1 調整（週一、長假後），算標準差"""
    tw = _twii()
    ds = sorted(tw)
    import datetime as dt
    gaps, rets = [], []
    for i in range(1, len(ds)):
        n = (dt.date.fromisoformat(ds[i]) - dt.date.fromisoformat(ds[i - 1])).days
        gaps.append(min(n, 5))
        rets.append(math.log(tw[ds[i]] / tw[ds[i - 1]]))
    by = defaultdict(list)
    for n, r in zip(gaps, rets):
        by[n].append(r)
    s1 = st.pstdev(by[1]) if len(by[1]) > 10 else st.pstdev(rets)
    sn = {n: (st.pstdev(v) if len(v) > 10 else s1) for n, v in by.items()}
    adj = [r / (sn[n] / s1) for n, r in zip(gaps, rets)]
    out = {}
    for i in range(25, len(adj)):
        out[ds[i + 1]] = st.pstdev(adj[i - 24:i + 1]) * math.sqrt(245) * 100
    return out, -1


def t_basis():
    """1/02 基差因子（原卡是商品期貨截面）→ 台指期近月（TXFR1）日盤收盤 vs 加權收盤的年化基差、過去 K=5 天平均
    基差＝−(期貨 − 現貨)／現貨 × 365／距結算天數（貼水越深值越大）；預期正（逆價差深 → 之後指數表現較好？要驗證）"""
    import datetime as dt
    tw = _twii()
    fut = {}
    for f in sorted((DATA / "futures" / "day").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            b = v.get("bars") or []
            if b:
                fut[d] = b[-1][4]

    def expiry(y, m):
        d = dt.date(y, m, 1)
        wd = (2 - d.weekday()) % 7
        return d + dt.timedelta(days=wd + 14)
    raw = {}
    for d, F in sorted(fut.items()):
        if d not in tw:
            continue
        x = dt.date.fromisoformat(d)
        e = expiry(x.year, x.month)
        if x > e:
            e = expiry(x.year + (x.month == 12), x.month % 12 + 1)
        days = max((e - x).days, 1)
        raw[d] = -(F - tw[d]) / tw[d] * 365 / days * 100
    ks = sorted(raw)
    return {ks[i]: st.mean(raw[k] for k in ks[i - 4:i + 1]) for i in range(4, len(ks))}, 1


TS = {"vol5w": (t_vol5w, "1/01 價格波動率（期貨 → 加權指數 5 週已實現波動）", IS_END),
      "basis": (t_basis, "1/02 基差（商品期貨截面 → 台指期近月年化基差，2020-03 起）", "2023-12-31")}

NOT_TESTABLE = {
    "1/03 價值盲區掘金": "要單季歸母淨利 8 季以上（repo 只有 2023Q3 起 13 季）、分析師一致預期 FY3（沒有）→ 不能測",
    "1/06 客戶加權毛利率": "要供應鏈客戶名單與權重 → 沒有資料，不能測",
    "1/10 供應商加權毛利率": "要供應鏈供應商名單與權重 → 沒有資料，不能測",
    "1/13 計入預期後的新聞情緒": "要逐則新聞與情緒分數 → 沒有歷史新聞資料，不能測",
    "1/14 加權預期收益率（分析師目標價）": "要分析師目標價歷史 → 沒有資料，不能測",
    "1/15 錯誤定價 MISV_TTM": "要每股淨值（帳面價值）歷史與 TTM 淨利（淨值沒有、淨利只有 13 季）→ 不能測",
    "1/16 對新聞的反應波動性": "要逐則新聞的發布時間 → 沒有資料，不能測",
}


def main():
    kind, names = sys.argv[1], sys.argv[2:]
    batch = os.environ.get("FACTOR_BATCH", "batch1")
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / f"{batch}_{kind}.json"
    out = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    reg = XS if kind == "xs" else TS
    for n in names or list(reg):
        fn, note, *rest = reg[n]
        v, sgn = fn()
        out[n] = xs_test(n, v, sgn, note, is_end=rest[0] if rest else IS_END) if kind == "xs" else ts_test(n, v, sgn, note, is_end=rest[0] if rest else IS_END)
        print(n, out[n]["verdict"], flush=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (OUTDIR / f"{batch}_untestable.json").write_text(json.dumps(NOT_TESTABLE, ensure_ascii=False, indent=1), encoding="utf-8")
    print("→", p)


if __name__ == "__main__":
    main()
