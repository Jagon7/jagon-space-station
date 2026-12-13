#!/usr/bin/env python3
"""
因子日曆第 2 批（卡片 1/17～4/22）。測法、判定、股池、成本都跟 research_factors.py 一樣（共用 xs_test / ts_test）。
  日 K 因子：樣本內 ≤ 2019-12、之後樣本外
  1 分 K 因子：1 分 K 2024 年前每天只有 30～80 檔，股池 ≥ 50 檔的月份大多在 2024 後 → 切點 2025-06（樣本很短，結論只供參考）
  卡片原本是「期貨品種截面」的，改成個股截面測；原本是 A 股專屬資料（國家隊、分析師、新聞、供應鏈、專利、招聘）的，寫進 NOT_TESTABLE
用法：python scripts/research_factors_b2.py xs [因子…] ／ ts [因子…]   → data/research/factors/batch2_{xs,ts}.json
"""
from __future__ import annotations

import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_factors as F  # noqa: E402

IS_END, IS_1M = F.IS_END, F.IS_1M


def _G():
    import research_newstrat_lib as N
    return N.G


def _adj():
    """還原後的 開高低收（A＝還原收盤，K＝A/C）"""
    G = _G()
    K = G["K"]
    return G["O"] * K, G["H"] * K, G["L"] * K, G["A"]


def _roll(x, n, how, minp=None):
    import pandas as pd
    r = pd.DataFrame(x).rolling(n, min_periods=minp or max(2, int(n * 0.75)))
    return getattr(r, how)().to_numpy()


def _decay20(x):
    """卡片的「過去 20 天線性衰減加權」降頻：權重 j/20（最近一天最大），至少 10 天有值"""
    w = np.arange(1, 21, dtype=float)
    out = np.full(x.shape, np.nan)
    for t in range(19, x.shape[0]):
        seg = x[t - 19:t + 1]
        ok = np.isfinite(seg)
        num = np.nansum(np.where(ok, seg, 0) * w[:, None], 0)
        den = (ok * w[:, None]).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[t] = np.where(ok.sum(0) >= 10, num / den, np.nan)
    return out


def _sector_groups():
    import research_new_high as nh
    G = _G()
    sec = nh.sector_map()
    g = defaultdict(list)
    for j, c in enumerate(G["codes"]):
        if sec.get(c):
            g[sec[c]].append(j)
    return {k: np.array(v) for k, v in g.items() if len(v) >= 5}


# ================================================================== 日 K 個股截面
def f_abnretavg():
    """2/07 平均異常日收益率：過去 21 天（個股日報酬 − 股池日報酬中位數）² 的平均；注意力過高 → 預期負"""
    import research_newstrat_lib as N
    r = F._rets()
    u = N.liquid(False)
    with np.errstate(invalid="ignore"):
        md = np.nanmedian(np.where(u, r, np.nan), axis=1)
    return _roll((r - md[:, None]) ** 2, 21, "mean"), -1


def f_abnvold():
    """3/03 每日最大異常成交量：過去 21 天 max(當天量 ÷ 前 250 天平均量)；預期負"""
    G = _G()
    V = G["V"].astype(float)
    base = _roll(V, 250, "mean", 120)
    base = np.vstack([np.full((1, V.shape[1]), np.nan), base[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        x = V / base
    x[~np.isfinite(x)] = np.nan
    return _roll(x, 21, "max", 15), -1


def f_abnvolavg():
    """4/22 每日平均異常成交：過去 21 天（當天量 ÷ 前 250 天平均量）的平均；預期負"""
    G = _G()
    V = G["V"].astype(float)
    base = _roll(V, 250, "mean", 120)
    base = np.vstack([np.full((1, V.shape[1]), np.nan), base[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        x = V / base
    x[~np.isfinite(x)] = np.nan
    return _roll(x, 21, "mean", 15), -1


def f_overnight_abs():
    """2/08 隔夜跳空：過去 20 天 |ln(還原開盤 ÷ 前一天還原收盤)| 加總；跳空越多 → 預期負"""
    O, _, _, A = _adj()
    x = np.full(A.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        x[1:] = np.abs(np.log(O[1:] / A[:-1]))
    x[_G()["BAD"]] = np.nan
    return _roll(x, 20, "mean", 15) * 20, -1


def f_shadow_std():
    """4/21 上下影線 ÷ 收盤的標準差（過去 21 天）；博弈劇烈 → 預期負"""
    O, H, L, A = _adj()
    with np.errstate(invalid="ignore"):
        x = ((H - np.maximum(O, A)) + (np.minimum(O, A) - L)) / A
    x[_G()["BAD"]] = np.nan
    return _roll(x, 21, "std", 15), -1


def f_vol20():
    """2/01 簡單波動率（原卡期貨做多高波動 → 改個股）：過去 20 天日報酬標準差。台股文獻多是低波動異常，做多端取低波動（預期負）"""
    return _roll(F._rets(), 20, "std", 15), -1


def f_cv():
    """4/12 變異係數（原卡期貨 → 改個股）：過去 60 天日報酬 變異數 ÷ |平均|；卡片做多高的（預期正）"""
    r = F._rets()
    m, v = _roll(r, 60, "mean", 45), _roll(r, 60, "var", 45)
    with np.errstate(invalid="ignore", divide="ignore"):
        x = v / np.abs(m)
    x[~np.isfinite(x)] = np.nan
    return x, 1


def f_trend_r2():
    """1/23 時序回歸因子（原卡期貨 → 改個股）：過去 J=60 天 log 還原收盤 對 t、t² 回歸，b×R²（預期正）；只在月底算"""
    G = _G()
    A = G["A"]
    lp = np.log(A)
    J = 60
    t = np.arange(J, dtype=float)
    X = np.column_stack([np.ones(J), t, t * t])
    P = np.linalg.pinv(X)
    out = np.full(A.shape, np.nan)
    for i in F._month_ends(G["days"]):
        if i < J:
            continue
        Y = lp[i - J + 1:i + 1]
        ok = np.isfinite(Y).all(0)
        if not ok.any():
            continue
        Yk = Y[:, ok]
        beta = P @ Yk
        res = Yk - X @ beta
        sst = ((Yk - Yk.mean(0)) ** 2).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            r2 = 1 - (res ** 2).sum(0) / sst
        o = np.full(A.shape[1], np.nan)
        o[ok] = beta[1] * r2
        out[i] = o
    return out, 1


def f_robust_mom():
    """2/19 穩健動量（原卡期貨 → 改個股）：每天把日報酬在股池內排名、標準化成 (rank−(N+1)/2)/√((N+1)(N−1)/12)，取過去 20 天平均（預期正）"""
    import research_newstrat_lib as N
    r = F._rets()
    u = N.liquid(False)
    z = np.full(r.shape, np.nan)
    for t in range(r.shape[0]):
        x = np.where(u[t], r[t], np.nan)
        ok = np.isfinite(x)
        n = ok.sum()
        if n < 30:
            continue
        rk = x[ok].argsort().argsort() + 1.0
        zz = np.full(x.shape, np.nan)
        zz[ok] = (rk - (n + 1) / 2) / math.sqrt((n + 1) * (n - 1) / 12)
        z[t] = zz
    return _roll(z, 20, "mean", 12), 1


def f_bias60():
    """4/10 乖離率（原卡期貨 → 改個股）：(收 − 60 日均) ÷ (60 日報酬標準差 × 60 天前收盤)；卡片當趨勢用（預期正）"""
    A = _G()["A"]
    ma = _roll(A, 60, "mean", 45)
    sd = _roll(F._rets(), 60, "std", 45)
    p0 = np.full(A.shape, np.nan)
    p0[60:] = A[:-60]
    with np.errstate(invalid="ignore", divide="ignore"):
        x = (A - ma) / (sd * p0)
    x[~np.isfinite(x)] = np.nan
    return x, 1


def f_amivest():
    """4/20 Amivest 流動性比率（原卡期貨 → 改個股）：過去 40 天 成交金額 ÷ |日報酬| 平均；卡片做多流動性差的（預期負）"""
    G = _G()
    r = F._rets()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = G["VAL"] / np.abs(r)
    x[~np.isfinite(x)] = np.nan
    return np.log(_roll(x, 40, "mean", 25)), -1


def f_price_space():
    """4/18 股價空間（原卡只看國家隊持股 → 台股沒有，改全股池）：過去 250 天最高還原收盤 ÷ 今天收盤；類似反轉（預期正）"""
    A = _G()["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        return _roll(A, 250, "max", 200) / A, 1


def f_scc():
    """2/28 空間網路相對中心度：近 20 天和其他股票的平均相關 ρ̄ → 1/(2(1−ρ̄))。
    簡化：ρ̄ 用「和股池其他股票等權報酬的相關」代替兩兩相關平均（算量太大）；只在月底算；卡片沒寫方向，先當正"""
    import research_newstrat_lib as N
    G = _G()
    r = F._rets()
    u = N.liquid(False)
    out = np.full(r.shape, np.nan)
    for i in F._month_ends(G["days"]):
        if i < 21:
            continue
        R = np.where(u[i][None, :], r[i - 19:i + 1], np.nan)
        ok = np.isfinite(R).all(0)
        if ok.sum() < 50:
            continue
        Rk = R[:, ok]
        tot = Rk.sum(1, keepdims=True)
        mex = (tot - Rk) / (ok.sum() - 1)
        a, b = Rk - Rk.mean(0), mex - mex.mean(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            rho = (a * b).sum(0) / np.sqrt((a * a).sum(0) * (b * b).sum(0))
        o = np.full(r.shape[1], np.nan)
        o[ok] = 1 / (2 * (1 - np.clip(rho, -0.99, 0.99)))
        out[i] = o
    return out, 1


def f_tcc():
    """3/17 時間網路相對中心度：z＝(個股日報酬 − 股池平均) ÷ 股池截面標準差，過去 20 天 √mean(z²) → 1/z̄²（越貼著大盤走越大；方向卡片沒寫，先當正）"""
    import research_newstrat_lib as N
    r = F._rets()
    u = N.liquid(False)
    x = np.where(u, r, np.nan)
    with np.errstate(invalid="ignore"):
        m, s = np.nanmean(x, 1), np.nanstd(x, 1)
    z = (r - m[:, None]) / s[:, None]
    zb = _roll(z * z, 20, "mean", 15)
    with np.errstate(invalid="ignore", divide="ignore"):
        return 1 / zb, 1


def f_csad_small():
    """4/14 CSAD 小型板塊羊群：每月底，用過去 120 天日報酬找相關最高的 9 檔＋自己＝10 檔板塊，
    算板塊每天 CSAD＝mean|r_i − r̄|，用 120 天標準化，取最近 20 天平均的負號（板塊越同步 → 越被關注 → 預期正）"""
    import research_newstrat_lib as N
    G = _G()
    r = F._rets()
    u = N.liquid(False)
    out = np.full(r.shape, np.nan)
    for i in F._month_ends(G["days"]):
        if i < 125 or G["days"][i] < "2011-06-01":
            continue
        R = r[i - 119:i + 1]
        cand = u[i] & (np.isfinite(R).sum(0) >= 100)
        idx = np.flatnonzero(cand)
        if len(idx) < 50:
            continue
        Rk = np.nan_to_num(R[:, idx] - np.nanmean(R[:, idx], 0))
        sd = np.sqrt((Rk * Rk).sum(0))
        sd[sd == 0] = np.nan
        Z = Rk / sd
        C = Z.T @ Z
        np.fill_diagonal(C, -np.inf)
        nb = np.argpartition(-np.nan_to_num(C, nan=-np.inf), 9, axis=1)[:, :9]
        Rraw = R[:, idx]
        o = np.full(r.shape[1], np.nan)
        for k in range(len(idx)):
            grp = Rraw[:, np.r_[k, nb[k]]]
            with np.errstate(invalid="ignore"):
                cs = np.nanmean(np.abs(grp - np.nanmean(grp, 1, keepdims=True)), 1)
            mu, sg = np.nanmean(cs), np.nanstd(cs)
            if sg and np.isfinite(sg):
                o[idx[k]] = -np.nanmean((cs[-20:] - mu) / sg)
        out[i] = o
    return out, 1


def _attention_beta(proxy_fn):
    """1/24、3/11 共用：每月用當月日資料，個股日報酬 對（所屬產業的關注代理、股池等權大盤報酬）回歸，取 |β_代理|。
    卡片還控制 SMB/HML/UMD，台股沒有現成每日三因子 → 只控制大盤（有偏差）。捕捉越強 → 股價高估 → 預期負"""
    import research_newstrat_lib as N
    G = _G()
    r = F._rets()
    u = N.liquid(False)
    with np.errstate(invalid="ignore"):
        mkt = np.nanmean(np.where(u, r, np.nan), 1)
    groups = _sector_groups()
    prox = np.full(r.shape, np.nan)
    for js in groups.values():
        p = proxy_fn(r[:, js], js)
        prox[:, js] = p[:, None]
    out = np.full(r.shape, np.nan)
    me = F._month_ends(G["days"])
    for a, b in zip(me[:-1], me[1:]):
        seg = slice(a + 1, b + 1)
        y, x1, x2 = r[seg], prox[seg], mkt[seg]
        o = np.full(r.shape[1], np.nan)
        for j in np.flatnonzero(u[b]):
            ok = np.isfinite(y[:, j]) & np.isfinite(x1[:, j]) & np.isfinite(x2)
            if ok.sum() < 12 or np.std(x1[ok, j]) == 0:
                continue
            X = np.column_stack([np.ones(ok.sum()), x1[ok, j], x2[ok]])
            beta = np.linalg.lstsq(X, y[ok, j], rcond=None)[0]
            o[j] = abs(beta[1])
        out[b] = o
    return out, -1


def f_attn_abn():
    """1/24 基於異常收益的注意力捕捉：產業內 |日報酬| ≥ 7% 的家數占比當關注代理"""
    def p(rs, js):
        with np.errstate(invalid="ignore"):
            n = np.isfinite(rs).sum(1)
            return np.where(n >= 3, (np.abs(rs) >= 0.07).sum(1) / np.maximum(n, 1), np.nan)
    return _attention_beta(p)


def f_attn_turn():
    """3/11 基於換手率的注意力捕捉：產業內成分股日換手率的截面標準差當關注代理（股本用現在的，有偏差）"""
    G = _G()
    try:
        sh = json.loads((F.DATA / "strategy" / "shares.json").read_text(encoding="utf-8")).get("shares") or {}
    except (OSError, ValueError):
        sh = {}
    shv = np.array([float(sh.get(c) or np.nan) for c in G["codes"]])
    with np.errstate(invalid="ignore", divide="ignore"):
        turn = G["V"] / shv[None, :]

    def p(rs, js):
        x = turn[:, js]
        with np.errstate(invalid="ignore"):
            return np.where(np.isfinite(x).sum(1) >= 3, np.nanstd(x, 1), np.nan)
    return _attention_beta(p)


# ================================================================== 1 分 K 個股截面（每天一個值 → 20 天線性衰減加權）
def _px(m):
    ks = sorted(m)
    a = np.array([m[k] for k in ks], dtype=float)      # o h l c v（價格是相對昨收的 bp）
    if len(a) < 60:
        return None
    p = 1 + a[:, :4] / 1e4
    return p[:, 0], p[:, 1], p[:, 2], p[:, 3], a[:, 4]


def _m(fn, decay=True):
    def run():
        def g(m, pc):
            z = _px(m)
            return None if z is None else fn(*z)
        x = F._intraday_daily(g)
        return _decay20(x) if decay else x
    return run


def _cci(o, h, l, c, v):
    hlc = (h + l + c) / 3
    md = np.mean(np.abs(hlc - hlc.mean()))
    return (hlc[-1] - hlc.mean()) / (0.015 * md) if md > 0 else None


def _ar(o, h, l, c, v):
    d = np.sum(o - l)
    return np.sum(h - o) / d * 100 if d > 0 else None


def _br(o, h, l, c, v):
    pc = c[:-1]
    d = np.sum(np.maximum(0, pc - l[:-1]))   # 卡片分母寫 Close_{t−1} − Low_{t−1}
    return np.sum(np.maximum(0, h[1:] - pc)) / d * 100 if d > 0 else None


def _cr(o, h, l, c, v):
    m = (h + l + c) / 3
    d = np.sum(np.maximum(0, m[:-1] - l[1:]))
    return np.sum(np.maximum(0, h[1:] - m[:-1])) / d * 100 if d > 0 else None


def _rsi(o, h, l, c, v):
    dc = np.diff(c)
    d = np.sum(np.abs(dc))
    return np.sum(np.maximum(dc, 0)) / d * 100 if d > 0 else None


def _elder(o, h, l, c, v):
    # 多頭力道 − 空頭力道 ＝ High − Low（EMA 相減抵消），卡片的 Elder 等於每分鐘振幅 ÷ 收盤 → 取全天平均
    return float(np.mean((h - l) / c))


def _arpp(o, h, l, c, v):
    H, L = h.max(), l.min()
    tw = np.mean((o + h + l + c) / 4)
    return (tw - L) / (H - L) if H > L else None


def _vsa(c, v, h, l):
    """成交量支撐區：同價成交量 → 最大量價 VSP → 由近到遠擴到累積量 ≥ 全天 50% 的最小區間"""
    px = np.round(c, 6)
    up = np.unique(px)
    vol = np.array([v[px == p].sum() for p in up])
    tot = vol.sum()
    if tot <= 0:
        return None
    k = int(vol.argmax())
    lo = hi = k
    acc = vol[k]
    while acc < 0.5 * tot:
        left = vol[lo - 1] if lo > 0 else -1
        right = vol[hi + 1] if hi < len(up) - 1 else -1
        if left < 0 and right < 0:
            break
        if right > left:
            hi += 1
            acc += right
        else:
            lo -= 1
            acc += left
    return up[lo], up[hi]


def _vsa_b(o, h, l, c, v):     # 1/20 b 型：VSA 上限 − 當天最低（越小越像 b 型 → 預期跌，所以因子值越大越好）
    z = _vsa(c, v, h, l)
    return None if z is None else (z[1] - l.min()) / l.min()


def _vsa_p(o, h, l, c, v):     # 4/06 p 型：VSA 下限 − 當天最高（越接近 0 越像 p 型 → 預期漲，所以取負：值越大越好）
    z = _vsa(c, v, h, l)
    return None if z is None else (z[0] - h.max()) / h.max()


def _vsa_ratio(o, h, l, c, v):  # 3/12 VSA 下限 − 收盤（收盤跌穿越多 → 之後回彈，預期正）
    z = _vsa(c, v, h, l)
    return None if z is None else (z[0] - c[-1]) / c[-1]


def _rsj(o, h, l, c, v):
    r = np.diff(np.log(c))
    rv = np.sum(r * r)
    return (np.sum(r[r > 0] ** 2) - np.sum(r[r < 0] ** 2)) / rv if rv > 0 else None


def _illiq(o, h, l, c, v):
    sc = 2 * (h - l) - np.abs(c - o)
    val = v * c
    ok = val > 0
    return float(np.sum(sc[ok] / val[ok])) * 1e6 if ok.sum() > 30 else None


def _infl(o, h, l, c, v):
    d = np.sign(np.diff(c))
    d = d[d != 0]
    return float(np.sum(d[1:] != d[:-1])) if len(d) > 2 else None


def _entropy(o, h, l, c, v, bins=10):
    if v.max() <= v.min():
        return None
    cnt, _ = np.histogram(v, bins=bins, range=(v.min(), v.max()))
    p = cnt / cnt.sum()
    p = p[p > 0]
    return float(-(p * np.log(p)).sum())


def _tide(o, h, l, c, v):
    """3/09 潮汐：9 分鐘鄰域量；頂峰 t、之前最低 m（第 5 分鐘起）、之後最低 n（到倒數第 5 分鐘），(Cn−Cm)/Cm/(n−m)"""
    if len(v) < 30:
        return None
    nv = np.convolve(v, np.ones(9), "same")
    a, b = 4, len(v) - 5
    t = a + int(np.argmax(nv[a:b]))
    if t - a < 1 or b - t < 2:
        return None
    m = a + int(np.argmin(nv[a:t]))
    n = t + 1 + int(np.argmin(nv[t + 1:b]))
    return (c[n] - c[m]) / c[m] / (n - m) * 1e4 if n > m else None


def f_infl():
    """3/04 價格拐點（原卡期貨）：當天 1 分 K 收盤方向改變次數 − 前 5 天平均；分歧大 → 預期負（月底取最近值，不衰減加權）"""
    x = _m(_infl, decay=False)()
    prev = _roll(x, 5, "mean", 3)
    prev = np.vstack([np.full((1, x.shape[1]), np.nan), prev[:-1]])
    return x - prev, -1


def f_entropy_std():
    """2/11 成交量分桶熵：每天 1 分 K 量分 10 桶算熵，取近 20 天標準差（越大 → 不穩定 → 預期負）"""
    return _roll(_m(_entropy, decay=False)(), 20, "std", 10), -1


XS = {
    "abnretavg": (f_abnretavg, "2/07 平均異常日收益率（日 K）"),
    "abnvold": (f_abnvold, "3/03 每日最大異常成交量（日 K）"),
    "abnvolavg": (f_abnvolavg, "4/22 每日平均異常成交（日 K）"),
    "overnight_abs": (f_overnight_abs, "2/08 隔夜跳空絕對值加總（日 K）"),
    "shadow_std": (f_shadow_std, "4/21 上下影線/收盤的標準差（日 K）"),
    "vol20": (f_vol20, "2/01 簡單波動率（期貨 → 個股，取低波動端）"),
    "cv": (f_cv, "4/12 變異係數（期貨 → 個股）"),
    "trend_r2": (f_trend_r2, "1/23 時序回歸因子 b×R²（期貨 → 個股，J=60）"),
    "robust_mom": (f_robust_mom, "2/19 穩健動量（期貨 → 個股，K=20）"),
    "bias60": (f_bias60, "4/10 乖離率（期貨 → 個股，J=60）"),
    "amivest": (f_amivest, "4/20 Amivest 流動性比率（期貨 → 個股）"),
    "price_space": (f_price_space, "4/18 股價空間（國家隊持股 → 全股池，一年最高 ÷ 收盤）"),
    "scc": (f_scc, "2/28 空間網路相對中心度（簡化：和大盤等權報酬的相關）"),
    "tcc": (f_tcc, "3/17 時間網路相對中心度"),
    "csad_small": (f_csad_small, "4/14 CSAD 小型板塊羊群因子"),
    "attn_abn": (f_attn_abn, "1/24 基於異常收益的注意力捕捉（只控制大盤）"),
    "attn_turn": (f_attn_turn, "3/11 基於換手率的注意力捕捉（只控制大盤、股本用現在的）"),
    "cci_1m": (_m(_cci), "1/26 商品通道 CCI 高頻版（1 分 K）", IS_1M),
    "ar_1m": (_m(_ar), "2/15 人氣指數 AR 高頻版（1 分 K）", IS_1M),
    "rsi_1m": (_m(_rsi), "2/27 相對強弱 RSI 高頻版（1 分 K）", IS_1M),
    "cr_1m": (_m(_cr), "3/18 能量指標 CR 高頻版（1 分 K）", IS_1M),
    "br_1m": (_m(_br), "3/28 買賣意願 BR 高頻版（1 分 K）", IS_1M),
    "elder_1m": (_m(_elder), "4/13 透視指標 Elder 高頻版（1 分 K；化簡後＝分鐘振幅）", IS_1M),
    "arpp_1m": (_m(_arpp), "1/29 時間加權相對價格位置 ARPP（1 分 K）", IS_1M),
    "vsa_b_1m": (_m(_vsa_b), "1/20 b 型成交量分布 vsa_high2min（1 分 K）", IS_1M),
    "vsa_p_1m": (_m(_vsa_p), "4/06 p 型成交量分布 vsa_low2max（1 分 K）", IS_1M),
    "vsa_ratio_1m": (_m(_vsa_ratio), "3/12 成交量支撐區下限與收盤差（1 分 K）", IS_1M),
    "rsj_1m": (_m(_rsj), "2/21 上下行波動不對稱 RSJ（1 分 K）", IS_1M),
    "illiq_1m": (_m(_illiq), "2/18 K 線最短路徑非流動性（1 分 K）", IS_1M),
    "infl_1m": (f_infl, "3/04 價格拐點（期貨 → 個股 1 分 K）", IS_1M),
    "entropy_1m": (f_entropy_std, "2/11 成交量分桶熵 20 天標準差（1 分 K）", IS_1M),
    "tide_1m": (_m(_tide), "3/09 成交量潮汐價格變動速率（1 分 K）", IS_1M),
}
# 方向：卡片說「值越大越好」的用 +1，「越大越差」用 −1；1 分 K 技術指標卡片多沒寫方向，先用 −1（台股短線反轉居多），IC 正負號照實報
_SIGN = {"cci_1m": -1, "ar_1m": -1, "rsi_1m": -1, "cr_1m": -1, "br_1m": -1, "elder_1m": -1, "arpp_1m": -1, "vsa_b_1m": 1,
         "vsa_p_1m": 1, "vsa_ratio_1m": 1, "rsj_1m": -1, "illiq_1m": 1, "tide_1m": -1}


# ================================================================== 大盤擇時
def t_tsmom(h):
    """3/26 時間序列動量（原卡期貨 → 加權指數）：過去 h 天報酬 ÷ 過去 60 天波動（只看方向＋波動調整）"""
    def run():
        tw = F._twii()
        ks = sorted(tw)
        px = [tw[k] for k in ks]
        out = {}
        for i in range(max(h, 61), len(ks)):
            rr = [px[j] / px[j - 1] - 1 for j in range(i - 59, i + 1)]
            sd = st.pstdev(rr)
            if sd:
                out[ks[i]] = (px[i] / px[i - h] - 1) / (sd * math.sqrt(252))
        return out, 1
    return run


def t_csad_herd():
    """3/24 CSAD（1/18 CSSD 同類）羊群：過去 120 天 CSAD＝a＋b1|Rm|＋b2 Rm² 的 b2（越負＝極端行情時越同步）；
    卡片是檢驗用，不是預測用 → 這裡試它能不能預測加權指數之後 20 天（方向不知道，先當負）"""
    import research_newstrat_lib as N
    G = N.G
    r = F._rets()
    u = N.liquid(False)
    x = np.where(u, r, np.nan)
    with np.errstate(invalid="ignore"):
        rm = np.nanmean(x, 1)
        csad = np.nanmean(np.abs(x - rm[:, None]), 1)
    out = {}
    for t in range(140, len(rm)):
        if t % 5:
            continue
        y, m = csad[t - 119:t + 1], rm[t - 119:t + 1]
        ok = np.isfinite(y) & np.isfinite(m)
        if ok.sum() < 100:
            continue
        X = np.column_stack([np.ones(ok.sum()), np.abs(m[ok]), m[ok] ** 2])
        out[G["days"][t]] = float(np.linalg.lstsq(X, y[ok], rcond=None)[0][2])
    return out, -1


TS = {"tsmom250": (t_tsmom(250), "3/26 時間序列動量（加權指數，回看 250 天）", IS_END),
      "tsmom60": (t_tsmom(60), "3/26 時間序列動量（加權指數，回看 60 天）", IS_END),
      "csad_herd": (t_csad_herd, "3/24 CSAD 羊群係數 b2 當擇時訊號（1/18 CSSD 同類，合併測）", IS_END)}

_NO = "沒有資料，不能測"
NOT_TESTABLE = {
    "1/17 市價偏離度 MPB": "要每筆成交的買一／賣一價 → 只有 1 分 K OHLCV，" + _NO,
    "1/18 CSSD 模型": "卡片是羊群效應的檢驗（大盤層級），併到 3/24 CSAD 一起當擇時訊號測（csad_herd）",
    "1/19 Flesch-Kincaid 年級水平": "要英文 10-K 年報文字 → 台股年報是中文且沒有歷史文字庫，" + _NO,
    "1/21 買入意願因子": "要盤口快照（買一＞賣一的次數）→ 只有 1 分 K，" + _NO,
    "1/22 新聞網路節點度": "要歷史新聞標題與內文的股票共現 → " + _NO,
    "1/25 客戶重要性 PageRank": "要供應鏈上下游名單 → " + _NO,
    "1/27 套期保值比例": "原卡是商品期貨品種截面；台指期只有一個品種、沒有長期未平倉歷史（tx_oi 只有選擇權最大未平倉）→ 不能測",
    "1/28 招聘廣告數量": "要招聘網站歷史 → " + _NO,
    "1/30 國家隊持倉市值變動": "A 股專屬（中央匯金等十大股東）；台股的「國安基金」沒有逐股持股歷史 → 不能測",
    "1/31 錯誤定價 MISV_FY1": "要分析師一致預期淨利、每股淨值 → " + _NO,
    "2/02 複雜公司動量": "要分業務營收占比 → " + _NO,
    "2/03 主次價差因子": "原卡是商品期貨品種截面；台指期近遠月價差類似 1/02 基差（已測無效）→ 不重測",
    "2/04 日內信噪比（EMD）": "可以用 1 分 K 算，但要 EMD 分解套件（Actions 沒裝）→ 這批未測，下一批補",
    "2/05 招聘廣告數量變動": "要招聘網站歷史 → " + _NO,
    "2/06 海外運營信息": "要各國營收占比與各國產業報酬 → " + _NO,
    "2/09 價值掘金因子": "要 MISV（分析師預期、淨值）→ " + _NO,
    "2/10 相似業務收益聯動": "要年報業務描述文字 → " + _NO,
    "2/12 EPS 增速跳躍": "要 8 季以上單季 EPS 同比增速；repo 只有 2023Q3 起 13 季，能算的只有約 5 季 → 樣本太短，這批未測",
    "2/13 分析師共同覆蓋改進換手率": "要分析師覆蓋名單 → " + _NO + "（卡片說可改用產業關聯，下一批可試）",
    "2/14 國家隊股數占比變動": "A 股專屬 → 不能測",
    "2/16 大單影響力": "要逐筆成交 → " + _NO,
    "2/17 分析師共同覆蓋改進波動率": "要分析師覆蓋名單 → " + _NO + "（卡片說可改用產業關聯，下一批可試）",
    "2/20 對新聞的反應敏感度": "要新聞發布時間 → " + _NO,
    "2/22 產業鏈地位優勢": "要上下游產品營收 → " + _NO,
    "2/23 持倉量變動因子": "原卡是商品期貨品種截面；台指期沒有長期每日未平倉歷史 → 不能測",
    "2/24 權利要求項項數平均值": "要專利資料 → " + _NO,
    "2/25 預期外經營現金流入": "要季度現金流量表 → " + _NO,
    "2/26 凸顯效應（新聞熱度）": "要 15 分鐘新聞熱度 → " + _NO,
    "3/01 Sentiment Beta": "要市場情緒指數 CSMS 歷史 → " + _NO,
    "3/02 多層加權日內信噪比": "要 EMD 分解（同 2/04）→ 這批未測",
    "3/05 回歸版帳面市值比": "要每股淨值歷史 → " + _NO,
    "3/06 業務殘餘波動率": "要分業務營收 → " + _NO,
    "3/07 行業動量溢出效應": "做法和 1/04 改造版（同產業市值加權報酬 peer_mom）相同 → 結果看第 1 批 peer_mom",
    "3/08 早盤主動淨流入率穩定性": "要主動買賣（內外盤）金額 → 1 分 K 沒有方向，" + _NO,
    "3/10 技術密集度": "要招聘資料 → " + _NO,
    "3/13 回歸版市盈率倒數": "要單季淨利；只有 13 季、市值用現在股本 → 樣本外太短，這批未測",
    "3/14 改進客戶動量（錨定偏差）": "要客戶名單 → " + _NO,
    "3/15 套保者對沖壓力": "要期交所交易人分類部位長期歷史（insti 只從 2026-05 起）→ 不能測",
    "3/16 跳躍強度": "可以用 1 分 K 算，公式較複雜，這批未測，下一批補",
    "3/19 倉單因子": "商品期貨專屬 → 不能測",
    "3/20 新聞熱度異常": "要新聞熱度 → " + _NO,
    "3/21 國家隊入場擇時": "A 股專屬 → 不能測",
    "3/22 逐檔訂單失衡率 SOIR": "要五檔委買委賣歷史 → " + _NO,
    "3/23 業務動量": "要分業務營收 → " + _NO,
    "3/25 帳面價值的內涵價值／價格": "要分析師盈餘預估、淨值 → " + _NO,
    "3/27 改進客戶動量（信息離散度）": "要客戶名單 → " + _NO,
    "3/29 近遠月價差": "台指期同 1/02 基差（已測無效）→ 不重測",
    "3/30 職位地區重要性": "要招聘資料 → " + _NO,
    "3/31 買單集中度": "要逐筆委託單號 → " + _NO,
    "4/01 展期收益": "台指期同 1/02 基差（已測無效）→ 不重測",
    "4/02 隔夜新聞情緒": "要新聞情緒 → " + _NO,
    "4/03 跳躍顯著程度加權上下行跳躍不對稱": "依賴 3/16 跳躍檢定 → 這批未測",
    "4/04 投機者對沖壓力": "同 3/15 → 不能測",
    "4/05 基於業務構成重構的 PE": "要分析師預估 PE 與分業務營收 → " + _NO,
    "4/07 壽命月數平均值": "要專利資料 → " + _NO,
    "4/08 公司特徵相似度動量": "要帳面市值比、營業利益率、資產成長 → 淨值沒有，" + _NO,
    "4/09 回歸版單季淨利同比增速": "要 t−4 季淨利，只剩約 9 季 → 樣本太短，這批未測",
    "4/11 境外貨幣占貨幣資金比": "要財報附註 → " + _NO,
    "4/15 客戶動量（銷售占比）": "要客戶名單 → " + _NO,
    "4/16 回歸版現金流市值比": "要季度現金流 → " + _NO,
    "4/17 信噪比增強反轉": "依賴 EMD 信噪比（同 2/04）→ 這批未測",
    "4/19 技術性職位招聘數量": "要招聘資料 → " + _NO,
}


def main():
    kind, names = sys.argv[1], sys.argv[2:]
    F.OUTDIR.mkdir(parents=True, exist_ok=True)
    p = F.OUTDIR / f"batch2_{kind}.json"
    out = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    reg = XS if kind == "xs" else TS
    for n in names or list(reg):
        fn, note, *rest = reg[n]
        v, sgn = fn() if not n.endswith("_1m") or n in ("infl_1m", "entropy_1m") else (fn(), _SIGN[n])
        ie = rest[0] if rest else IS_END
        out[n] = F.xs_test(n, v, sgn, note, is_end=ie) if kind == "xs" else F.ts_test(n, v, sgn, note, is_end=ie)
        print(n, out[n]["verdict"], flush=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (F.OUTDIR / "batch2_untestable.json").write_text(json.dumps(NOT_TESTABLE, ensure_ascii=False, indent=1), encoding="utf-8")
    print("→", p)


if __name__ == "__main__":
    main()
