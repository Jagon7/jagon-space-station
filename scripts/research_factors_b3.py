#!/usr/bin/env python3
"""
因子日曆第 3 批（卡片 4/23～12/31 中、第 1～2 批沒測過、台股有資料可算的）。
測法、判定、股池、成本都跟 research_factors.py 一樣（共用 xs_test；2026-12-13 起判定看「方向用樣本內 IC＋分組報酬差＋殘差 IC」）。
  日 K 因子：樣本內 ≤ 2019-12、之後樣本外
  1 分 K 因子：切點 2025-06（1 分 K 2024 年前每天只有 30～80 檔，樣本短，結論只供參考）
  卡片原本是期貨品種截面的 → 改個股截面；A 股專屬或台股沒資料的 → NOT_TESTABLE
用法：python scripts/research_factors_b3.py xs [因子…]   → data/research/factors/batch3_xs.json
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_factors as F  # noqa: E402
import research_factors_b2 as B2  # noqa: E402

IS_END, IS_1M = F.IS_END, F.IS_1M
_G, _adj, _roll, _decay20, _m = B2._G, B2._adj, B2._roll, B2._decay20, B2._m


def _turn():
    """日換手率＝成交股數 ÷ 現在的股本（沒有歷史股本 → 有偏差）"""
    G = _G()
    try:
        sh = json.loads((F.DATA / "strategy" / "shares.json").read_text(encoding="utf-8")).get("shares") or {}
    except (OSError, ValueError):
        sh = {}
    shv = np.array([float(sh.get(c) or np.nan) for c in G["codes"]])
    with np.errstate(invalid="ignore", divide="ignore"):
        t = G["V"] / shv[None, :]
    t[~np.isfinite(t)] = np.nan
    return t


def _mkt():
    import research_newstrat_lib as N
    r = F._rets()
    return r, np.nanmean(np.where(N.liquid(False), r, np.nan), axis=1)


def _at_month_ends(fn, need: int):
    """只在月底算（逐檔要迴圈的因子）：fn(t) → 一列值"""
    G = _G()
    out = np.full(G["C"].shape, np.nan)
    for t in F._month_ends(G["days"]):
        if t >= need:
            out[t] = fn(t)
    return out


# ================================================================== 日 K
def f_turn_avg():
    """4/26 平均換手率：過去 20 天換手率平均（交易活躍度；預期負）"""
    return _roll(_turn(), 20, "mean", 15), -1


def f_pskew():
    """11/?? 皮爾遜偏度（原卡期貨 → 個股）：過去 63 天日報酬 3×(平均−中位數)÷標準差；做多負偏度（預期負）"""
    r = F._rets()
    m, md, sd = _roll(r, 63, "mean", 45), _roll(r, 63, "median", 45), _roll(r, 63, "std", 45)
    with np.errstate(invalid="ignore", divide="ignore"):
        x = 3 * (m - md) / sd
    x[~np.isfinite(x)] = np.nan
    return x, -1


def f_ideal_amp():
    """9/?? 理想振幅（開源證券）：過去 20 天，收盤最高 25% 那幾天的平均振幅 − 收盤最低 25% 那幾天的平均振幅（預期負）"""
    G = _G()
    A = G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        amp = G["H"] / G["L"] - 1

    def row(t):
        a, c = amp[t - 19:t + 1], A[t - 19:t + 1]
        out = np.full(a.shape[1], np.nan)
        ok = np.isfinite(a) & np.isfinite(c)
        for j in np.flatnonzero(ok.sum(0) >= 16):
            cj, aj = c[ok[:, j], j], a[ok[:, j], j]
            k = max(1, int(round(len(cj) * 0.25)))
            o = np.argsort(cj)
            out[j] = aj[o[-k:]].mean() - aj[o[:k]].mean()
        return out
    return _at_month_ends(row, 20), -1


def f_ivol():
    """9/?? 特質波動率（原卡期貨多因子 → 個股，只用股池等權報酬當因子）：過去 20 天殘差標準差（預期負）"""
    r, mk = _mkt()

    def row(t):
        y, x = r[t - 19:t + 1], mk[t - 19:t + 1]
        out = np.full(y.shape[1], np.nan)
        for j in range(y.shape[1]):
            ok = np.isfinite(y[:, j]) & np.isfinite(x)
            if ok.sum() >= 15:
                b = np.polyfit(x[ok], y[ok, j], 1)
                out[j] = np.std(y[ok, j] - np.polyval(b, x[ok]))
        return out
    return _at_month_ends(row, 20), -1


def f_turn_ivol():
    """5/?? 特異質換手波動率（原卡 FF 四因子 → 只用股池平均換手）：過去 21 天換手率對市場平均換手回歸的殘差標準差（預期負）"""
    import research_newstrat_lib as N
    tu = _turn()
    mt = np.nanmean(np.where(N.liquid(False), tu, np.nan), axis=1)

    def row(t):
        y, x = tu[t - 20:t + 1], mt[t - 20:t + 1]
        out = np.full(y.shape[1], np.nan)
        for j in range(y.shape[1]):
            ok = np.isfinite(y[:, j]) & np.isfinite(x)
            if ok.sum() >= 15 and np.std(x[ok]) > 0:
                b = np.polyfit(x[ok], y[ok, j], 1)
                out[j] = np.std(y[ok, j] - np.polyval(b, x[ok]))
        return out
    return _at_month_ends(row, 21), -1


def f_salience():
    """凸顯性收益 STR：σ＝|r−rm|÷(|r|+|rm|+0.1)，月內依 σ 由大到小排名 k，權重 ∝ 0.7^k（標準化），STR＝cov(權重, r)（預期負）"""
    r, mk = _mkt()

    def row(t):
        y, x = r[t - 20:t + 1], mk[t - 20:t + 1]
        out = np.full(y.shape[1], np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            sg = np.abs(y - x[:, None]) / (np.abs(y) + np.abs(x[:, None]) + 0.1)
        for j in range(y.shape[1]):
            ok = np.isfinite(sg[:, j])
            if ok.sum() < 15:
                continue
            s, rr = sg[ok, j], y[ok, j]
            k = np.empty(len(s))
            k[np.argsort(-s)] = np.arange(1, len(s) + 1)
            w = 0.7 ** k
            w = w / w.mean() / len(w)
            out[j] = np.cov(w, rr)[0, 1]
        return out
    return _at_month_ends(row, 21), -1


def _tk(rs):
    """Tversky-Kahneman 前景價值：α=0.88、λ=2.25、γ=0.61（賺）、δ=0.69（賠）"""
    a, lam, g, d = 0.88, 2.25, 0.61, 0.69
    n = len(rs)

    def w(p, c):
        return p ** c / (p ** c + (1 - p) ** c) ** (1 / c)
    neg, pos = np.sort(rs[rs < 0]), np.sort(rs[rs >= 0])
    v = 0.0
    m = len(neg)
    for i, x in enumerate(neg):                         # 由最賠到少賠
        pi = w((i + 1) / n, d) - w(i / n, d)
        v += -lam * (-x) ** a * pi
    for i, x in enumerate(pos):                         # 由少賺到最賺
        k = len(pos) - i
        pi = w(k / n, g) - w((k - 1) / n, g)
        v += x ** a * pi
    return v if m + len(pos) == n else np.nan


def f_tk():
    """8/?? 前景價值 TK：過去 60 天日報酬當報酬分布，套前景理論價值函數與機率權重（預期負：TK 高的被追捧）"""
    r = F._rets()

    def row(t):
        y = r[t - 59:t + 1]
        out = np.full(y.shape[1], np.nan)
        for j in range(y.shape[1]):
            yy = y[np.isfinite(y[:, j]), j]
            if len(yy) >= 45:
                out[j] = _tk(yy)
        return out
    return _at_month_ends(row, 60), -1


def f_cgo():
    """未實現盈利量 CGO（Grinblatt-Han）：參考價 RP＝Σ 換手加權過去 100 天收盤（權重 V_{t−n}×Π(1−V)），CGO＝(P−RP)/P（預期正）"""
    A = _G()["A"]
    tu = np.clip(np.nan_to_num(_turn(), nan=0.0), 0, 1)

    def row(t):
        p, v = A[t - 99:t + 1][::-1], tu[t - 99:t + 1][::-1]   # 第 0 列＝今天
        keep = np.cumprod(np.vstack([np.ones((1, v.shape[1])), 1 - v[:-1]]), axis=0)
        w = v * keep
        ok = np.isfinite(p)
        w = np.where(ok, w, 0)
        s = w.sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            rp = np.where(s > 0, np.nansum(np.where(ok, p, 0) * w, 0) / s, np.nan)
            return (A[t] - rp) / A[t]
    return _at_month_ends(row, 100), 1


def f_arpp_d():
    """時間加權相對價格位置（日 K 版，1 分 K 版第 2 批測過）：過去 20 天 (收盤平均 − 最低) ÷ (最高 − 最低)（預期負）"""
    O, H, L, A = _adj()
    mc, hh, ll = _roll(A, 20, "mean", 15), _roll(H, 20, "max", 15), _roll(L, 20, "min", 15)
    with np.errstate(invalid="ignore", divide="ignore"):
        x = (mc - ll) / (hh - ll)
    x[~np.isfinite(x)] = np.nan
    return x, -1


def f_pos_rev():
    """正向日內逆轉的異常頻率：當月「隔夜跌、日內漲」天數比例 − 過去 12 個月平均（預期負：隔夜交易者和日內交易者拉鋸）"""
    O, H, L, A = _adj()
    prev = np.vstack([np.full((1, A.shape[1]), np.nan), A[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        ev = ((O / prev - 1 < 0) & (A / O - 1 > 0)).astype(float)
    ev[~np.isfinite(O) | ~np.isfinite(prev) | ~np.isfinite(A)] = np.nan
    f = _roll(ev, 21, "mean", 15)
    base = _roll(f, 252, "mean", 200)
    return f - base, -1


def f_ma_align():
    """均線排列：Σ_{N=5,10,…,60} sign(收盤 − N 日均線)，−12～+12（趨勢；預期正）"""
    A = _G()["A"]
    s = np.zeros(A.shape)
    for n in range(5, 61, 5):
        s += np.sign(A - _roll(A, n, "mean", n))
    s[~np.isfinite(s)] = np.nan
    return s, 1


def f_aroon():
    """阿隆指標（日 K 版）：25 天內 (25 − 距最高天數)/25 − (25 − 距最低天數)/25（預期正）"""
    import pandas as pd
    A = _G()["A"]
    df = pd.DataFrame(A)
    up = df.rolling(26, min_periods=26).apply(lambda x: np.argmax(x), raw=True).to_numpy()
    dn = df.rolling(26, min_periods=26).apply(lambda x: np.argmin(x), raw=True).to_numpy()
    return (up - dn) / 25, 1


def f_cum_amp():
    """日內累計振幅：過去 20 天平均 [(高−低)×sign(收−開) − (收−開)] ÷ 收（預期負）"""
    G = _G()
    O, H, L, C = G["O"], G["H"], G["L"], G["C"]
    with np.errstate(invalid="ignore", divide="ignore"):
        x = ((H - L) * np.sign(C - O) - (C - O)) / C
    x[~np.isfinite(x)] = np.nan
    return _roll(x, 20, "mean", 15), -1


def f_intra_ret():
    """日內收益（原卡期貨開盤 3 分鐘 → 日 K 開盤到收盤）：過去 20 天平均 (收 ÷ 開 − 1)（預期正）"""
    G = _G()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = G["C"] / G["O"] - 1
    x[~np.isfinite(x)] = np.nan
    return _roll(x, 20, "mean", 15), 1


def f_decay_vol():
    """衰減加權月頻成交量：過去 20 天成交金額線性衰減加權 ÷ 過去 120 天平均（預期負）"""
    G = _G()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = _decay20(G["VAL"]) / _roll(G["VAL"], 120, "mean", 90)
    x[~np.isfinite(x)] = np.nan
    return x, -1


def f_gk():
    """Garman-Klass 波動率（原卡商品 → 個股）：過去 20 天 0.5 ln(H/L)² − (2ln2−1) ln(C/O)² 的平均開根號（預期負）"""
    G = _G()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = 0.5 * np.log(G["H"] / G["L"]) ** 2 - (2 * math.log(2) - 1) * np.log(G["C"] / G["O"]) ** 2
    x[~np.isfinite(x)] = np.nan
    return np.sqrt(np.clip(_roll(x, 20, "mean", 15), 0, None)), -1


# ================================================================== 1 分 K（每天一個值 → 20 天衰減加權）
def _psy(o, h, l, c, v):
    return float(np.mean(c[1:] > c[:-1]))


def _cmo(o, h, l, c, v):
    d = np.diff(c)
    su, sd = d[d > 0].sum(), -d[d < 0].sum()
    return (su - sd) / (su + sd) * 100 if su + sd > 0 else None


def _ddi(o, h, l, c, v):
    hl, phl = h[1:] + l[1:], h[:-1] + l[:-1]
    mv = np.maximum(np.abs(h[1:] - h[:-1]), np.abs(l[1:] - l[:-1]))
    dmz, dmf = np.where(hl <= phl, 0, mv).sum(), np.where(hl > phl, 0, mv).sum()
    return (dmz - dmf) / (dmz + dmf) * 100 if dmz + dmf > 0 else None


def _acd(o, h, l, c, v):
    pc = c[:-1]
    dif = np.where(c[1:] > pc, c[1:] - np.minimum(l[1:], pc), c[1:] - np.maximum(h[1:], pc))
    dif = np.where(c[1:] == pc, 0, dif)
    return float(dif.sum())


def _trend_strength(o, h, l, c, v):
    d = np.abs(np.diff(c)).sum()
    return (c[-1] - c[0]) / d if d > 0 else None


def _hurst(o, h, l, c, v):
    y = c - c.mean()
    z = np.cumsum(y)
    s = np.std(np.diff(c))
    rs = (z.max() - z.min()) / s if s > 0 else None
    return math.log(rs) / math.log(len(c)) if rs and rs > 0 else None


def _jump(o, h, l, c, v):
    """日內跳躍度：每分鐘 (單利 − 連續複利)×2 − 連續複利² 的平均（≈ r³/3，衡量跳躍方向與大小）"""
    p = np.concatenate([[o[0]], c])
    r = p[1:] / p[:-1] - 1
    lr = np.log(p[1:] / p[:-1])
    return float(np.mean((r - lr) * 2 - lr ** 2)) * 1e6


def _dazzle(o, h, l, c, v):
    """耀眼收益率（未減截面平均，月底再取 |x − 截面平均| 不好做 → 直接取絕對值的近似）：成交量環比激增那幾分鐘的平均報酬"""
    dv = np.diff(v)
    r = c[1:] / c[:-1] - 1
    k = dv > dv.mean() + dv.std()
    return float(r[k].mean()) * 1e4 if k.sum() else None


def _vol_peaks(o, h, l, c, v):
    k = np.flatnonzero(v > v.mean() + v.std())
    if not len(k):
        return 0.0
    return float(1 + np.sum(np.diff(k) > 1))


def _up_share(o, h, l, c, v):
    r = np.diff(np.log(c))
    s = np.sum(r ** 2)
    return float(np.sum(r[r > 0] ** 2) / s) if s > 0 else None


def _cvar(o, h, l, c, v):
    r = np.sort(np.diff(np.log(c)))
    k = max(1, int(len(r) * 0.05))
    return float(r[:k].mean()) * 1e4


def _inflect(o, h, l, c, v):
    d = np.sign(np.diff(c))
    d = d[d != 0]
    return float(np.sum(d[1:] != d[:-1]) / max(1, len(d)))


def _vol_at_high(o, h, l, c, v):
    """b 型／p 型成交量分布：成交量落在當天價格區間上 1/3 的比例 − 下 1/3 的比例"""
    hi, lo = h.max(), l.min()
    if hi <= lo or v.sum() <= 0:
        return None
    pos = (c - lo) / (hi - lo)
    return float((v[pos >= 2 / 3].sum() - v[pos <= 1 / 3].sum()) / v.sum())


def _follow_corr(o, h, l, c, v):
    """極端跟隨行為_相關性（簡化：成交量門檻用當天 90 百分位、不用過去 5 天）：
    趨勢資金分鐘成交額 vs 之後 5 分鐘內最大成交額 的相關"""
    amt = v * c
    th = np.quantile(amt, 0.9)
    a, b = [], []
    for i in np.flatnonzero(amt > th):
        if i + 1 < len(amt):
            a.append(amt[i])
            b.append(amt[i + 1:i + 6].max())
    if len(a) < 5 or np.std(a) == 0 or np.std(b) == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


_SIGN = {"psy_1m": -1, "cmo_1m": -1, "ddi_1m": -1, "acd_1m": -1, "trend_1m": -1, "hurst_1m": -1, "jump_1m": -1,
         "dazzle_1m": -1, "peaks_1m": -1, "upshare_1m": -1, "cvar_1m": 1, "inflect_1m": 1, "volhigh_1m": -1, "follow_1m": -1}

XS = {
    "turn_avg": (f_turn_avg, "4/26 平均換手率（股本用現在的，有偏差）"),
    "pskew": (f_pskew, "皮爾遜偏度係數（期貨 → 個股 63 天）"),
    "ideal_amp": (f_ideal_amp, "理想振幅（高價日振幅 − 低價日振幅，20 天）"),
    "ivol": (f_ivol, "特質波動率（期貨多因子 → 個股對股池等權報酬，20 天）"),
    "turn_ivol": (f_turn_ivol, "特異質換手波動率（FF 四因子 → 只用市場平均換手）"),
    "salience": (f_salience, "凸顯性收益 STR（21 天）"),
    "tk": (f_tk, "前景價值 TK（60 天日報酬）"),
    "cgo": (f_cgo, "未實現盈利量 CGO（100 天、股本用現在的）"),
    "arpp_d": (f_arpp_d, "時間加權相對價格位置（日 K 20 天版）"),
    "pos_rev": (f_pos_rev, "正向日內逆轉的異常頻率"),
    "ma_align": (f_ma_align, "均線排列值（5～60 日 12 條）"),
    "aroon": (f_aroon, "阿隆指標（日 K 25 天版）"),
    "cum_amp": (f_cum_amp, "日內累計振幅（20 天）"),
    "intra_ret": (f_intra_ret, "日內收益（期貨開盤 3 分 → 個股開盤到收盤 20 天）"),
    "decay_vol": (f_decay_vol, "衰減加權月頻成交量（÷ 120 天平均）"),
    "gk": (f_gk, "Garman-Klass 波動率（20 天）"),
    "psy_1m": (_m(_psy), "心理指標 PSY（1 分 K，20 天衰減）", IS_1M),
    "cmo_1m": (_m(_cmo), "錢德動量擺動 CMO（1 分 K）", IS_1M),
    "ddi_1m": (_m(_ddi), "方向標準離差 DDI（1 分 K）", IS_1M),
    "acd_1m": (_m(_acd), "收集派發 ACD（1 分 K）", IS_1M),
    "trend_1m": (_m(_trend_strength), "趨勢強度（1 分 K 路徑效率）", IS_1M),
    "hurst_1m": (_m(_hurst), "Hurst 指標（1 分 K）", IS_1M),
    "jump_1m": (_m(_jump), "日內跳躍度（1 分 K）", IS_1M),
    "dazzle_1m": (_m(_dazzle), "耀眼收益率（1 分 K，簡化）", IS_1M),
    "peaks_1m": (_m(_vol_peaks), "成交量波峰計數（1 分 K）", IS_1M),
    "upshare_1m": (_m(_up_share), "高頻上行波動占比（1 分 K）", IS_1M),
    "cvar_1m": (_m(_cvar), "日內條件在險價值（1 分 K 最差 5% 分鐘報酬平均）", IS_1M),
    "inflect_1m": (_m(_inflect), "價格拐點（1 分 K 方向改變比例）", IS_1M),
    "volhigh_1m": (_m(_vol_at_high), "b 型／p 型成交量分布（1 分 K）", IS_1M),
    "follow_1m": (_m(_follow_corr), "極端跟隨行為_相關性（1 分 K，簡化門檻）", IS_1M),
}

NOT_TESTABLE = {
    "基本面（單季淨利、綜合收益、現金流、應收、存貨跌價、壞帳、福利、稅、折舊、匯兌、未分配利潤、回歸版 PE／PB／銷售／ROE／股息率、價值掘金、MISV、內涵價值等約 45 張）":
        "repo 只有 2023Q3 起 13 季財報、沒有每股淨值與科目明細 → 不能測",
    "分析師（目標價、錨定偏差、盈利預測上調、異常覆蓋、共同覆蓋動量與波動、業績超預期、EPS 增速跳躍等約 12 張）": "沒有分析師預測歷史 → 不能測",
    "供應鏈／客戶／產業鏈（客戶動量、供應商動量、節點度、中心性、上下游傳導、瓶頸公司、產業鏈地位等約 20 張）": "沒有客戶與供應商名單 → 不能測",
    "新聞／論壇／搜尋／點擊（新聞情緒、新聞網路、媒體關注、論壇情緒、搜尋強度、點擊量、自選股占比、年度搜尋比例等約 22 張）": "沒有歷史新聞、論壇、搜尋資料 → 不能測",
    "文本（年報長度、Flesch 易讀度、霧指數、競爭提及等約 6 張）": "沒有年報全文 → 不能測",
    "招聘與專利（職位數、技能、地點、員工淨流出、權利要求項數、新技術採納等約 14 張）": "沒有招聘與專利資料 → 不能測",
    "業務構成（業務複雜度、相似業務聯動、業務動量、業務殘餘波動、結合業務複雜度的相似等約 8 張）": "沒有營收分部資料 → 不能測",
    "A 股國家隊（持倉市值、股數占比、入場擇時、股價空間）": "台股沒有對應資料；股價空間已用全股池改測（price_space）",
    "商品期貨持倉／倉單／庫存／展期／期限結構／套保與投機壓力／會員持倉／主力多空（約 25 張）": "只有台指期，沒有商品期貨與會員持倉明細 → 不能測",
    "Level-2 委託簿與逐筆（買賣委託比、訂單斜率、訂單失衡、盤口深度、主次價差、大單影響力、超大單、每筆成交量差分、知情交易概率、買入意願等約 14 張）":
        "只有 1 分 K，沒有委託簿與逐筆成交 → 不能測",
    "機構／基金／外資券商網路（機構持倉、機構交易熱度、基金關聯牽引、外資券商關聯牽引、個人投資者熱度）": "沒有持股明細與券商分點歷史 → 不能測",
    "盈餘公告（公告次日換手比、開盤跳空超額比）": "沒有歷史財報公布日 → 不能測",
    "宏觀（消費指數變動、通膨衝擊回歸）": "要月頻宏觀序列且樣本太短 → 不做",
    "第 1～2 批已測過的重複卡（Amihud、Amivest、CSAD×3、穩健動量、時序回歸、空間網路中心度、平均異常日收益率、注意力捕捉×4、極端收益、價格波動率、時間序列動量等）":
        "結果見 batch1/batch2",
    "1 分 K 但定義太依賴卡片沒寫清楚的參數（孤雁出群、西顯效應、待著而救、隨波逐流、模糊價差／金額比／數量比、趨勢資金淨支撐、淨支撐成交量、EMD 分解、多層加權信噪比等約 12 張）":
        "OCR 看不清楚完整定義，不亂套 → 未測；要測需要使用者提供原卡文字",
}


def main():
    kind, names = sys.argv[1], sys.argv[2:]
    F.OUTDIR.mkdir(parents=True, exist_ok=True)
    p = F.OUTDIR / f"batch3_{kind}.json"
    out = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for n in names or list(XS):
        fn, note, *rest = XS[n]
        v, sgn = (fn(), _SIGN[n]) if n.endswith("_1m") else fn()
        out[n] = F.xs_test(n, v, sgn, note, is_end=rest[0] if rest else IS_END)
        print(n, out[n]["verdict"], flush=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (F.OUTDIR / "batch3_untestable.json").write_text(json.dumps(NOT_TESTABLE, ensure_ascii=False, indent=1), encoding="utf-8")
    print("→", p)


if __name__ == "__main__":
    main()
