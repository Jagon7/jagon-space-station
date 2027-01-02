#!/usr/bin/env python3
"""
每週檢討「漏掉的更好標的」（2026-12-31 使用者要求；每週復盤 weekly_review.py 呼叫）：現行當沖空策略，這週每天全市場同型態的股票裡
哪幾檔照同一套做法賺最多、我們有沒有做、沒做是被哪個條件擋掉、那個條件擋掉的輸家有多少

做法（每個策略、每個交易日）：
  1 同型態＝這個策略核心型態的寬鬆版（例：漲停隔日黑K＝昨天收盤鎖漲停的全部股票），見 POOL
  2 每檔都用同一個口徑算損益：開盤放空、昨收 +7.5% 停損、收盤回補，扣成本 0.23%＋滑價 0.10%（各策略實際 09:01～09:20 才進場；
    全市場沒有每檔的 1 分 K，要公平比只能統一用開盤價；有 1 分 K 的另外列照規則時間的結果）
  3 逐條檢查每個條件（不是只看第一個擋掉的）→ 只被一個條件擋掉的那群，才看得出放寬那一條會怎樣
  4 贏家事後一定找得到，所以同一個條件擋掉的輸家一起算；近約 80 個交易日的「只被這條擋掉」平均 vs 有做的平均，
    差距以「天」為樣本算 t 值（同一天的股票一起漲跌），t ≥ 2、天數 ≥ 15 才標「值得回測」，不直接改規則
  5 沒考慮到的因子：近約 80 天，同型態股票每天按因子排名和當天放空損益的相關，t ≥ 3 而且這個策略沒用到 → 標「值得研究」
     （一次看 8 個策略 × 約 17 個因子，門檻拉高才不會撿到運氣）
只讀 repo 既有資料，不推播、不下單、不改參數。
用法：python scripts/weekly_missed.py run --from 2026-12-28 --to 2026-12-31 [--print]｜need 清單檔 --from … --to …（要抓的 1 分 K）
輸出 data/research/weekly_missed/<週五>.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blackbody_score_paper as BK  # noqa: E402
import dt_review_live as RV  # noqa: E402
import entry_score as ES  # noqa: E402
import limitup_lock as LL  # noqa: E402
import research_dt50_live as R  # noqa: E402

DATA = R.DATA
OUT = DATA / "research" / "weekly_missed"
TPE = timezone(timedelta(hours=8))
STOP, COST = 0.075, R.COST + R.SLIP
WARM = 62                      # 前 62 天拿來算 60 日股性
NAMES = {"luLock": "漲停隔日黑K", "H1": "隔夜強日內弱", "exhaust": "早盤力竭反轉", "g85New": "85g 開高走低", "blackbody": "股性黑K", "gWeak": "空族群弱勢",
         "HOT": "人氣王收紅", "V1X": "當沖比暴增"}
ENTRY = {"luLock": 1, "H1": 1, "exhaust": None, "g85New": 5, "blackbody": 5, "gWeak": 20, "HOT": 5, "V1X": None}
POOL = {"luLock": "昨天收盤漲停的全部股票", "H1": "昨天收紅、隔夜強日內弱的程度高於平均（標準差 0.5 以上）、成交 5,000 萬以上", "exhaust": "昨天週轉率前 100 名、當沖比 50% 以上、收紅沒漲停、成交 1 億以上",
        "g85New": "昨天成交值前 100 名、前 5 天漲 3% 以上", "blackbody": "昨天收紅、收黑時跌得比平均深（標準差 0.5 以上）、成交 5,000 萬以上", "gWeak": "昨天同族群有股票漲停、自己也上漲但沒漲停",
        "HOT": "昨天成交值前 30 名、上漲收紅沒漲停", "V1X": "昨天當沖比比自己前 20 天平均高 10 個百分點以上、收紅沒漲停"}
HARD = "做不到"               # 交易限制，不是選股條件
MISS = "缺資料"
MIN_DAYS, T_FILTER, T_FACTOR = 15, 2.0, 3.0
# 長期對照表 long.json（scripts/research_weekly_missed_long.py，2020 年起，同一套規則）每個條件都有；下面是另外多做過組合測試的，蓋過自動判斷
# 樣本內＝2023 以前、樣本外＝2024 起，每筆已扣 0.33%，開盤口徑。(策略, 條件或因子): (結論, 依據)
VERIFIED = {
    ("luLock", "開盤太低"): ("先追蹤", "開高 0～2% 的也賺（2023 以前每筆 +0.51%、2024 起 +0.81%），但下限改成 0% 後夏普一段變差一段變好（2.90→2.53、2.22→2.70），回撤變深（−4.5%→−6.7%）"),
    ("g85New", "開盤太低"): ("先追蹤", "開低 0～2% 也空，夏普 2.45→2.80（2023 以前）、1.00→1.14（2024 起），每筆差不多，回撤 −17.4%→−19.8%；多扣 0.2% 滑價後 2024 起只有 0.46，好處太小"),
    ("luLock", "融資 5 日增減"): ("不加", "照規則會做的裡面，融資增加少的 2023 以前每筆 +1.28%（多的 +1.92%）、2024 起 +1.19%（多的 +0.57%），兩段方向相反"),
    ("gWeak", "昨天上影線"): ("不加", "照規則會做的裡面，上影線長的 2023 以前每筆 +0.34%（短的 +0.29%）、2024 起 +0.26%（短的 +0.44%），沒有比較好"),
    ("blackbody", "今天開盤漲跌"): ("先追蹤", "照規則會做的裡面，開平或開高的每筆 +0.20%、+0.20%，開低的 +0.01%、−0.04%；方向一樣，但差距還分不出是不是運氣（t 0.6、1.0，要 2）"),
}


# ------------------------------------------------------------------ 資料
def stop_px(ref):
    """停損價：昨收 +7.5% 往下取到一檔（實際掛單價；450×1.075＝483.75 → 483.5）"""
    sp = np.asarray(ref, float) * (1 + STOP)
    k = np.select([sp < 10, sp < 50, sp < 100, sp < 500, sp < 1000], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)
    return np.round(np.floor(sp / k + 1e-6) * k, 2)


def load() -> dict:
    orig, R.load = R.load, None
    R.load = lambda n=0: orig(400)
    try:
        M = BK.load()
    finally:
        R.load = orig
    M["ci"] = {c: j for j, c in enumerate(M["codes"])}
    M["tw"], last = [], None
    for d in M["days"]:
        v = (R.V._json(DATA / "daily" / f"{d}.json", {}).get("ix") or [None])[0]
        last = v or last
        M["tw"].append(last)
    M["otc"] = {r[0]: r[4] for r in R.V._json(DATA / "research" / "otc_index.json", [])}
    for i, d in enumerate(M["days"]):
        off = ((R.V._json(DATA / "daily" / f"{d}.json", {}).get("off") or {}).get("tpex") or {}).get("ix")
        if off:
            M["otc"].setdefault(d, off)
    M["ex"] = {(r[0], r[1]) for r in (R.V._json(DATA / "fund" / "events.json", {}) or {}).get("exdiv") or [] if r}
    M["par"] = {k: v for k, v in (R.V._json(DATA / "strategy" / "daytrade_params.json", {}).get("current") or {}).items()}
    M["store"] = LL.Store()
    import theme_groups as TG
    M["tg"] = {g: [M["ci"][c] for c in cs if c in M["ci"]] for g, cs in (TG.weak_groups(DATA) or {}).items()}
    with np.errstate(invalid="ignore", divide="ignore"):
        C = M["C"]
        ma = np.full(C.shape, np.nan)
        for t in range(19, len(C)):
            w = C[t - 19:t + 1]
            ma[t] = np.where(np.isfinite(w).all(0), w.mean(0), np.nan)
        M["ext"] = C / ma - 1
        g = M["O"] / M["REF"] - 1
        g[np.abs(g) > 0.11] = np.nan
        M["gap"] = g
        sp = stop_px(M["REF"])
        x = np.where(M["H"] >= sp, sp, C)
        ret = (-(x / M["O"] - 1) - COST) * 100
        ret[(M["O"] >= sp) | ~np.isfinite(g)] = np.nan
        M["ret"] = ret
    return M


def hard(M: dict, t: int, j: int) -> str:
    """t 這天做不到的原因（交易限制）；空字串＝可以"""
    b = BK.block(M, t, j)
    if b:
        return b
    return "開盤已過停損價" if M["O"][t, j] >= M["REF"][t, j] * (1 + STOP) else ""


# ------------------------------------------------------------------ 各策略：同型態、逐條檢查
def _gap(M, t, j, lo, hi, incl=False):
    g = round(float(M["gap"][t, j]) * 100, 2)
    if g < lo:
        return ("開盤太低", f"開盤 {g:+.1f}%（要 {lo:+g}% 以上）")
    if g > hi or (g == hi and not incl):
        return ("開盤太高", f"開盤 {g:+.1f}%（要 {hi:+g}% 以下）")
    return None


def escore(M: dict, t: int, js: list, key: str):
    """進場分數：t−1 收盤＋t 開盤 → {j: (分數, 門檻)}；大盤資料缺 → 空"""
    cs = [M["codes"][j] for j in js]
    p = ES.pre(M, t - 1, M["tw"], M["otc"], cs, M["days"][t][:7])
    if any(v is None for v in p["mk"].values()):
        return {}
    E = ES.EntryScore(p)
    ok = np.flatnonzero(np.isfinite(M["O"][t]) & np.isfinite(M["REF"][t]))
    E.opens({M["codes"][j]: float(M["O"][t, j]) for j in ok}, {M["codes"][j]: float(M["REF"][t, j]) for j in ok})
    out = {}
    for j, c in zip(js, cs):
        _, v, th = E.passed(key, c)
        if v is not None:
            out[j] = (v, th)
    return out


def rows_luLock(M, t):
    p, d, out = M["par"]["luLock"], M["days"][t - 1], []
    for j in np.flatnonzero(M["C"][t - 1] >= M["lu"][t - 1]):
        c, f = M["codes"][j], []
        if not M["VAL"][t - 1, j] >= 1e8:
            f.append(("成交太小", f"昨天成交 {M['VAL'][t - 1, j] / 1e8:.2f} 億（要 1 億）"))
        else:
            rec = M["store"].get(d, c, fetch=False)
            x = LL.features(rec) if rec else None
            if x is None:
                f.append((MISS, "沒有分點資料，不知道主鎖是誰"))
            else:
                if x["top1"] < p["top1"]:
                    f.append(("主鎖不夠集中", f"最大買方只占買超 {x['top1'] * 100:.0f}%（要 {p['top1'] * 100:.0f}%）"))
                if x["foreign"]:
                    f.append(("主鎖是外資", f"主鎖是 {x['main']}"))
        if (g := _gap(M, t, j, p["gapMin"], min(p["gapMax"], 7.5))):
            f.append(g)
        out.append({"j": int(j), "f": f, "o": 0.0})
    return out, None


def rows_H1(M, t):
    s = t - 1
    a, b = M["on"][s - 59:s + 1], M["intr"][s - 59:s + 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        f_ = lambda x: np.where(np.isfinite(x).sum(0) >= 54, np.nansum(x, 0) / np.isfinite(x).sum(0), np.nan)  # noqa: E731
        d = f_(a) - f_(b)
        y = d[M["pool"][s] & np.isfinite(d)]
        z = (d - y.mean()) / y.std(ddof=1)
        js = [int(j) for j in np.flatnonzero((M["C"][s] > M["O"][s]) & M["pool"][s] & (z > 0.5))]
    sc, out = escore(M, t, js, "H1"), []
    for j in js:
        f = []
        if z[j] <= 1:
            f.append(("股性不夠明顯", f"隔夜強日內弱程度 {z[j]:.2f}（要 1 以上）"))
        if M["C"][s, j] >= M["lu"][s, j]:
            f.append(("昨天漲停", "昨天收漲停"))
        if (g := _gap(M, t, j, 0, 5, True)):
            f.append(g)
        # 進場分數在排名之後才看（不遞補）
        out.append({"j": j, "f": f, "o": -float(z[j]), "post": ("進場分數不夠", f"進場分數 {sc[j][0]:+.2f}（要 {sc[j][1]:+.2f}）") if j in sc and sc[j][0] < sc[j][1] else None})
    return out, 10


def rows_g85(M, t):
    p, s, out = M["par"]["g85"], t - 1, []
    top = [int(j) for j in np.argsort(-np.nan_to_num(M["VAL"][s]), kind="stable")[:100]]
    with np.errstate(invalid="ignore"):
        r5, r1 = (M["C"][s] / M["C"][s - 5] - 1) * 100, (M["C"][s] / M["C"][s - 1] - 1) * 100
    js = [j for j in top if r5[j] >= 3]
    sc = escore(M, t, js, "g85")
    for j in js:
        f, k = [], top.index(j) + 1
        if k > p["top"]:
            f.append(("成交值排名不夠前", f"成交值第 {k} 名（要前 {p['top']} 名）"))
        if r5[j] < p["run5"] and r1[j] < 9.5:
            f.append(("前 5 天漲不夠多", f"前 5 天漲 {r5[j]:.1f}%（要 {p['run5']:g}%）"))
        if p.get("noLimit") and r1[j] >= 9.5:
            f.append(("昨天漲停", "昨天漲停"))
        if M["ext"][s, j] * 100 >= p.get("extMax", 99):
            f.append(("離月線太遠", f"離 20 日均線 +{M['ext'][s, j] * 100:.0f}%（要 {p['extMax']:g}% 以內）"))
        if (g := _gap(M, t, j, p["gapLo"], p["gapHi"], True)):
            f.append(g)
        if j in sc and sc[j][0] < sc[j][1]:
            f.append(("進場分數不夠", f"進場分數 {sc[j][0]:+.2f}（要 {sc[j][1]:+.2f}）"))
        out.append({"j": j, "f": f, "o": -(sc[j][0] if j in sc else -9.0)})
    return out, 7


def rows_blackbody(M, t):
    s = t - 1
    _, x = BK.feats(M, s)
    amp = x["黑K平均幅度60"]
    with np.errstate(invalid="ignore"):
        u = (M["VAL"][s] > 5e7) & (M["C"][s] >= 10)
        y = amp[u & np.isfinite(amp)]
        z = (amp - y.mean()) / y.std(ddof=1)
        js = [int(j) for j in np.flatnonzero(u & (M["C"][s] > M["O"][s]) & (z > 0.5))]
    W = json.loads(BK.MODEL.read_text(encoding="utf-8"))["weights"]
    ok = np.array([j for j in js if z[j] > 1 and not BK.block(M, t, j)], int)
    sc = dict(zip(ok.tolist(), sum(w * BK.rank(x[k][ok]) for k, w in W.items()).tolist())) if len(ok) else {}
    return [{"j": j, "f": [] if z[j] > 1 else [("股性不夠明顯", f"收黑跌幅程度 {z[j]:.2f}（要 1 以上）")], "o": -sc.get(j, -9.0)} for j in js], 10


def rows_gWeak(M, t):
    p, s, best = M["par"]["gWeak"], t - 1, {}
    A = M["C"][max(0, s - 61):s]                       # 到前一天為止（不含漲停那天）
    with np.errstate(invalid="ignore", divide="ignore"):
        rr = np.nan_to_num(A[1:] / A[:-1] - 1)
        r1 = (M["C"][s] / (M["C"][s] - M["G"][s]) - 1) * 100
    for g, mem in M["tg"].items():
        mem = [j for j in mem if np.isfinite(r1[j])]
        lead = [j for j in mem if M["C"][s, j] >= M["lu"][s, j]]
        if not lead:
            continue
        lc = max(lead, key=lambda j: M["VAL"][s, j])
        for j in mem:
            if j in lead or r1[j] <= 0 or not M["VAL"][s, j] >= 2e7:
                continue
            a, b = rr[:, lc], rr[:, j]
            cor = float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else 0.0
            if j not in best or cor > best[j][0]:
                best[j] = (cor, g, lc)
    out = []
    for j, (cor, g, lc) in best.items():
        f = []
        if not 2 <= r1[j] < 9:
            f.append(("昨天漲幅不在 2～9%", f"昨天漲 {r1[j]:.1f}%（要 2～9%）"))
        if cor < 0.4:
            f.append(("和漲停股走勢不像", f"和 {M['names'].get(M['codes'][lc], '')} 的相關 {cor:.3f}（要 0.4 以上）"))
        if M["VAL"][s, j] < 5e7:
            f.append(("成交太小", f"昨天成交 {M['VAL'][s, j] / 1e8:.2f} 億（要 0.5 億）"))
        # 名單先照成交金額取前 10 檔，隔天才看開盤（不遞補）
        out.append({"j": j, "f": f, "o": -float(M["VAL"][s, j]), "post": _gap(M, t, j, p["gapMin"], p["gapMax"]), "g": g})
    return out, 10


def rows_exhaust(M, t):
    s, out = t - 1, []
    with np.errstate(invalid="ignore"):
        red = (M["C"][s] >= M["O"][s]) & ~(M["C"][s] >= M["lu"][s]) & (M["r1"][s] >= 0) & (M["VAL"][s] >= 1e8)
    rk = {int(j): k for k, j in enumerate(np.argsort(-np.nan_to_num(np.where(M["VAL"][s] >= 1e8, M["turn"][s], 0)), kind="stable")[:100], 1)}
    for j, k in rk.items():
        dt = M["dtr"][s, j]
        if not red[j] or not dt >= 0.5:
            continue
        f = []
        if k > 50:
            f.append(("週轉率排名不夠前", f"週轉率第 {k} 名（要前 50 名）"))
        if dt < 0.6:
            f.append(("當沖比不夠高", f"當沖比 {dt * 100:.0f}%（要 60%）"))
        r20, h, lo = M["r20"][s, j], M["H"][s, j], M["L"][s, j]
        cl = (M["C"][s, j] - lo) / (h - lo) if h > lo else 0.5
        if r20 <= 0.14 and cl <= 0.33:
            f.append(("因子分數低於門檻", f"20 日漲 {r20 * 100:.0f}%、昨天收在當天低檔"))
        g = float(M["gap"][t, j]) * 100
        if g >= 3:
            f.append(("開盤太高", f"開盤 {g:+.1f}%（要 +3% 以下）"))
        out.append({"j": j, "f": f, "o": float(k), "exh": True})
    return out, None


def rows_HOT(M, t):
    s, out = t - 1, []
    for k, j in enumerate(np.argsort(-np.nan_to_num(M["VAL"][s]), kind="stable")[:30], 1):
        if not (M["C"][s, j] > M["O"][s, j] and M["r1"][s, j] > 0 and M["C"][s, j] < M["lu"][s, j]):
            continue
        f = []
        if k > 10:
            f.append(("成交值排名不夠前", f"成交值第 {k} 名（要前 10 名）"))
        if M["r1"][s, j] < 0.03:
            f.append(("昨天漲不夠多", f"昨天漲 {M['r1'][s, j] * 100:.1f}%（要 3%）"))
        if not M["turn"][s, j] >= 0.10:
            f.append(("週轉率不夠高", f"週轉率 {M['turn'][s, j] * 100:.1f}%（要 10%）"))
        if (g := _gap(M, t, j, 0, 5, True)):
            f.append(g)
        out.append({"j": int(j), "f": f, "o": float(k)})
    return out, 10


def rows_V1X(M, t):
    s, out = t - 1, []
    w = M["dtr"][s - 20:s]
    with np.errstate(invalid="ignore", divide="ignore"):
        n = np.isfinite(w).sum(0)
        x = M["dtr"][s] - np.where(n >= 10, np.nansum(w, 0) / n, np.nan)
        js = np.flatnonzero((M["C"][s] > M["O"][s]) & M["pool"][s] & (M["C"][s] < M["lu"][s]) & (x >= 0.10))
    for j in js:
        f = []
        if x[j] < 0.15:
            f.append(("當沖比增加不夠多", f"當沖比多 {x[j] * 100:.0f} 個百分點（要 15）"))
        if (g := _gap(M, t, j, 0, 5, True)):
            f.append(g)
        out.append({"j": int(j), "f": f, "o": -float(x[j]), "exh": True})
    return out, 10


FN = {"luLock": rows_luLock, "H1": rows_H1, "exhaust": rows_exhaust, "g85New": rows_g85, "blackbody": rows_blackbody, "gWeak": rows_gWeak, "HOT": rows_HOT, "V1X": rows_V1X}


def judge(M: dict, k: str, t: int) -> list[dict]:
    """這天這個策略的同型態股票，每檔：hard（做不到）、f（沒過的條件，全部列）、go（照規則會做；要等盤中訊號的＝候選）"""
    rows, cap = FN[k](M, t)
    out = []
    for r in rows:
        r["hard"] = hard(M, t, r["j"])
        r["ret"] = float(M["ret"][t, r["j"]])
        if r["hard"] or not math.isfinite(r["ret"]):
            r["hard"] = r["hard"] or "沒有可用的行情"
        out.append(r)
    order = sorted((r for r in out if not r["hard"] and not r["f"]), key=lambda r: r["o"])
    for n, r in enumerate(order, 1):
        r["rk"] = n
        if cap and n > cap:
            r["f"].append(("名額滿了", f"排第 {n} 名（一天最多 {cap} 檔）"))
    for r in out:
        if r.get("post"):
            r["f"].append(r["post"])
        r["go"] = not r["hard"] and not r["f"]
    return out


# ------------------------------------------------------------------ 因子：這個策略沒用到的，和損益有沒有關係
FEAT = {"今天開盤漲跌": "gap", "昨天漲跌幅": "r1", "前 5 天漲幅": "r5", "前 20 天漲幅": "r20", "離 20 日均線": "ext", "昨天 K 棒實體": "intr", "昨天收盤位置（高＝收在高點）": "clpos", "昨天上影線": "upper",
        "昨天量÷20 日均量": "volx", "昨天當沖比": "dtr", "昨天週轉率": "turn", "昨天成交金額": "VAL", "股價": "C", "融資 5 日增減": "mg5", "券資比": "sm", "外資買超占量": "fi", "投信買超占量": "it"}
USED = {"luLock": {"今天開盤漲跌", "昨天成交金額", "前 20 天漲幅"}, "H1": {"今天開盤漲跌", "昨天漲跌幅"}, "exhaust": {"今天開盤漲跌", "昨天當沖比", "昨天週轉率", "前 20 天漲幅", "昨天收盤位置（高＝收在高點）"},
        "g85New": {"今天開盤漲跌", "昨天成交金額", "前 5 天漲幅", "離 20 日均線", "昨天漲跌幅"},
        "blackbody": {"昨天量÷20 日均量", "昨天成交金額", "昨天 K 棒實體", "昨天漲跌幅", "昨天收盤位置（高＝收在高點）", "昨天上影線", "前 5 天漲幅", "前 20 天漲幅", "昨天當沖比", "融資 5 日增減", "券資比", "外資買超占量", "投信買超占量"},
        "gWeak": {"今天開盤漲跌", "昨天漲跌幅", "昨天成交金額"}, "HOT": {"今天開盤漲跌", "昨天漲跌幅", "昨天週轉率", "昨天成交金額"}, "V1X": {"今天開盤漲跌", "昨天當沖比"}}


def feature(M: dict, key: str, t: int) -> np.ndarray:
    s = t - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        if key == "gap":
            return M["gap"][t]
        if key == "clpos":
            return np.where(M["H"][s] > M["L"][s], (M["C"][s] - M["L"][s]) / (M["H"][s] - M["L"][s]), np.nan)
        if key == "upper":
            return (M["H"][s] - np.fmax(M["O"][s], M["C"][s])) / M["C"][s]
        if key == "volx":
            return M["V"][s] / M["v20"][s - 1]
        if key == "mg5":
            return M["MG"][s] / np.where(M["MG"][s - 5] > 0, M["MG"][s - 5], np.nan) - 1
        if key == "sm":
            return M["SH"][s] / np.where(M["MG"][s] > 0, M["MG"][s], np.nan)
        if key in ("fi", "it"):
            return M["FI" if key == "fi" else "IT"][s] / M["V"][s]
        return M[key][s]


def _rk(x):
    return np.argsort(np.argsort(x, kind="stable"), kind="stable").astype(float)


def tstat(v: list) -> tuple[float, float]:
    a = np.array(v, float)
    if len(a) < 5 or a.std(ddof=1) == 0:
        return (float(a.mean()) if len(a) else float("nan")), 0.0
    return float(a.mean()), float(a.mean() / (a.std(ddof=1) / math.sqrt(len(a))))


def audit(M: dict, J: dict, k: str) -> tuple[list, list]:
    """J[t]＝judge 的結果 → 條件檢查表、因子檢查表"""
    sole, diff, go_all = defaultdict(list), defaultdict(list), []
    for t, rows in J.items():
        go = [r["ret"] for r in rows if r["go"]]
        go_all += go
        byf = defaultdict(list)
        for r in rows:
            if not r["hard"] and len(r["f"]) == 1:
                byf[r["f"][0][0]].append(r["ret"])
        for f, v in byf.items():
            sole[f] += v
            diff[f].append((float(np.mean(v)), float(np.mean(go)) if go else None))
    base = float(np.mean(go_all)) if go_all else None
    ed = []                                                           # 有做的 − 同型態全部（每天一個樣本）＝選股條件有沒有加分
    for rows in J.values():
        g, al = [r["ret"] for r in rows if r["go"]], [r["ret"] for r in rows if not r["hard"]]
        if g and len(al) >= 5:
            ed.append(float(np.mean(g) - np.mean(al)))
    em, et = tstat(ed) if ed else (None, 0.0)
    A = []
    for f, v in sole.items():
        ds = [a for a, _ in diff[f]]
        m, t0 = tstat(ds)                                              # 擋掉的那群本身賺不賺（每天一個樣本）
        pair = [a - b for a, b in diff[f] if b is not None]
        dm, dt = tstat(pair) if pair else (None, 0.0)
        # 值得回測：擋掉的人自己就穩定賺（t ≥ 2），而且不比有做的差
        flag = f != MISS and len(ds) >= MIN_DAYS and t0 >= T_FILTER and (base is None or np.mean(v) >= base)
        A.append({"filter": f, "n": len(v), "days": len(ds), "avg": round(float(np.mean(v)), 2), "win": round(float(np.mean(np.array(v) > 0)) * 100), "t": round(t0, 1),
                  "vsGo": None if dm is None else round(dm, 2), "vsT": round(dt, 1), "flag": bool(flag)})
    A.sort(key=lambda x: -x["n"])
    F = []
    for lab, key in FEAT.items():
        ics, hi, lo = [], [], []
        for t, rows in J.items():
            js = [r["j"] for r in rows if not r["hard"]]
            if len(js) < 8:
                continue
            x, y = feature(M, key, t)[js], M["ret"][t, js]
            ok = np.isfinite(x) & np.isfinite(y)
            if ok.sum() < 8 or np.ptp(x[ok]) == 0:
                continue
            x, y = x[ok], y[ok]
            ics.append(float(np.corrcoef(_rk(x), _rk(y))[0, 1]))
            o, n3 = np.argsort(x), max(1, len(x) // 3)
            lo.append(float(y[o[:n3]].mean()))
            hi.append(float(y[o[-n3:]].mean()))
        if len(ics) < MIN_DAYS:
            continue
        m, tt = tstat(ics)
        F.append({"factor": lab, "ic": round(m, 3), "t": round(tt, 1), "days": len(ics), "hi": round(float(np.mean(hi)), 2), "lo": round(float(np.mean(lo)), 2), "used": lab in USED[k],
                  "flag": bool(abs(tt) >= T_FACTOR and lab not in USED[k])})
    F.sort(key=lambda x: -abs(x["t"]))
    return A, F, {"n": len(go_all), "avg": None if base is None else round(base, 2), "win": round(float(np.mean(np.array(go_all) > 0)) * 100) if go_all else None,
                  "edge": None if em is None else round(em, 2), "edgeT": round(et, 1), "edgeDays": len(ed)}


# ------------------------------------------------------------------ 這週
def sim_done() -> dict:
    """模擬單實際做的 {(日期, 策略): {代號: 損益}}"""
    out = defaultdict(dict)
    for x in R.V._json(DATA / "strategy" / "autotrade_sim.json", {}).get("days") or []:
        for r in x.get("rows") or []:
            out[(x["date"], r["strat"])][r["code"]] = r.get("ret")
    return out


def not_done(d: str, k: str, c: str) -> str:
    """照規則該做、當天卻沒進場的原因（模擬單紀錄；2026-12-29 起三個、12-30 起六個策略）；不在模擬單範圍 → 空字串"""
    if k in ("HOT", "V1X") or d < ("2026-12-29" if k in ("blackbody", "gWeak", "exhaust") else "2026-12-30"):
        return ""
    if d == "2026-12-29":
        return "當天沒進場：" + ("當時還在用舊排法（偏黑分數 12/30 才上線）" if k == "blackbody" else "12/30 起才記沒做的原因")
    day = next((x for x in R.V._json(DATA / "strategy" / "autotrade_sim.json", {}).get("days") or [] if x.get("date") == d), None)
    if not day:
        return "當天沒有紀錄"
    why = next((r.get("why") for r in day.get("pool") or [] if r["strat"] == k and r["code"] == c), None)
    if why:
        return f"當天沒進場：{why}"
    if k == "luLock" and "luLock" not in ((R.V._json(DATA / "strategy" / "daytrade_journal.json", {}).get(d) or {}).get("picks") or {"luLock": 1}):
        return "當天沒進場：分點資料當時沒抓到，名單是空的（資料問題，不是規則）"
    return "當天沒進場，紀錄裡沒寫原因"


def bars(a: str, b: str) -> dict:
    B = {}
    for ym in {a[:7], b[:7]}:
        for p in (DATA / "research" / "intraday_1m" / f"{ym}.json.gz",):
            if p.exists():
                import gzip
                B.update({k: v for k, v in json.loads(gzip.decompress(p.read_bytes())).items() if a <= k[:10] <= b and v})
    return B


def timed(M, t, k, r, B):
    """有 1 分 K：照規則時間進場的結果；要等力竭的先判訊號。→ {ret, at} 或 {why}"""
    j = r["j"]
    v = B.get(f"{M['days'][t]}|{M['codes'][j]}")
    if not v:
        return None
    m = ENTRY[k]
    if m is None:
        close, stop = float(M["REF"][t, j]), float(M["REF"][t, j]) * (1 + STOP)
        if k == "V1X":
            x = R.replay(M, t, j, v, True)
            return {"why": x["skip"]} if x and "skip" in x else {"ret": round(x["ret"], 2), "at": x["at"]} if x else None
        m, why = RV.exh_minute({"code": M["codes"][j], "name": "", "close": close, "stop": stop}, v)
        if m is None:
            return None if why == MISS else {"why": why}
    x = RV.replay(M, t, j, v, m, pre_skip=k != "exhaust", stop=float(stop_px(M["REF"][t, j])))
    return None if x.get("miss") else {"why": x["skip"]} if "skip" in x else {"ret": x["ret"], "at": x["in"]}


def item(M, t, k, r, B, S):
    j, c = r["j"], M["codes"][r["j"]]
    x = {"code": c, "name": M["names"].get(c, ""), "ret": None if not math.isfinite(r["ret"]) else round(r["ret"], 2), "gap": None if not np.isfinite(M["gap"][t, j]) else round(float(M["gap"][t, j]) * 100, 1),
         "go": r["go"], "hard": r["hard"], "why": [b for _, b in r["f"]], "keys": [a for a, _ in r["f"]]}
    s = S.get((M["days"][t], k), {})
    if c not in s and r["go"] and (w := not_done(M["days"][t], k, c)):
        x["notDone"] = w
    if (z := timed(M, t, k, r, B)) is not None:
        x["timed"] = z
    return x


def status(x: dict, exh: bool) -> str:
    if x["hard"]:
        return f"做不到：{x['hard']}"
    if x["why"]:
        return "；".join(x["why"])
    if x.get("notDone") and not (exh and "why" in (x.get("timed") or {})):
        return "照規則該做，" + x["notDone"]
    if exh:
        z = x.get("timed")
        return "是候選，但" + z["why"] if z and "why" in z else f"有做（{z['at']} 出現訊號）" if z else "是候選，沒有 1 分 K，不知道有沒有出現訊號"
    return "照規則有做" + ("" if "timed" not in x or "why" not in x["timed"] else f"（{x['timed']['why']}）")


def run(a: str, b: str) -> dict:
    M = load()
    T = range(WARM, len(M["days"]))
    wk = [t for t in T if a <= M["days"][t] <= b]
    hist = [t for t in T if M["days"][t] <= b]
    B, S = bars(a, b), sim_done()
    doc = {"from": a, "to": b, "days": [M["days"][t] for t in wk], "histFrom": M["days"][hist[0]], "histDays": len(hist), "createdAt": datetime.now(TPE).isoformat(timespec="minutes"), "strats": {}}
    for k in NAMES:
        J = {t: judge(M, k, t) for t in hist}
        exh, D, cnt = ENTRY[k] is None, [], Counter()
        for t in wk:
            rows = J[t]
            can = sorted((r for r in rows if not r["hard"]), key=lambda r: -r["ret"])
            go = [r for r in rows if r["go"]]
            top = [item(M, t, k, r, B, S) for r in can[:3]]
            for x in top:
                x["status"] = status(x, exh)
                if not x["go"]:
                    cnt.update(x["keys"][:1] if len(x["keys"]) == 1 else ["不只一個條件沒過"])
            done = [item(M, t, k, r, B, S) for r in sorted(go, key=lambda r: -r["ret"])]
            for x in done:
                x["status"] = status(x, exh)
            lost = sorted((r for r in rows if r["hard"] and math.isfinite(r["ret"])), key=lambda r: -r["ret"])
            D.append({"date": M["days"][t], "pool": len(rows), "can": len(can), "nGo": len(go), "poolAvg": round(float(np.mean([r["ret"] for r in can])), 2) if can else None,
                      "goAvg": round(float(np.mean([r["ret"] for r in go])), 2) if go else None, "goTimed": [x["timed"]["ret"] for x in done if "ret" in (x.get("timed") or {})], "top": top, "go": done, "miss": sum(any(f == MISS for f, _ in r["f"]) for r in rows),
                      "hardN": len(rows) - len(can), "hardBest": [item(M, t, k, r, B, S) for r in lost[:1] if r["ret"] > 0]})
        # 這週每個條件：只被它擋掉的有幾檔、賺賠各幾檔
        wf = defaultdict(list)
        for t in wk:
            for r in J[t]:
                if not r["hard"] and len(r["f"]) == 1:
                    wf[r["f"][0][0]].append(r["ret"])
        A, F, G = audit(M, J, k)
        for x in A:
            v = wf.get(x["filter"], [])
            x["week"] = {"n": len(v), "up": int(sum(y > 0 for y in v)), "avg": round(float(np.mean(v)), 2) if v else None}
        S1 = {"name": NAMES[k], "poolDef": POOL[k], "entry": None if exh else f"09:{ENTRY[k]:02d}", "days": D, "missWhy": dict(cnt.most_common()), "filters": A, "factors": F[:6], "flagF": [x for x in F if x["flag"]], "goHist": G, "histDays": len(hist)}
        for x in A + F:
            if (v := long_view(k, x.get("filter") or x["factor"], "filters" if "filter" in x else "factors")):
                x["verified"] = list(v)
        doc["strats"][k] = {**S1, "sum": summary(k, S1)}
    return doc


def need(p: Path, a: str, b: str):
    """這週每個策略每天：有做的＋同型態賺最多的 5 檔、賠最多的 2 檔 → 併進 1 分 K 清單"""
    M = load()
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    have = {(x[0], x[1]) for x in old}
    for t, d in enumerate(M["days"]):
        if t < WARM or not a <= d <= b:
            continue
        js = set()
        for k in NAMES:
            can = sorted((r for r in judge(M, k, t) if not r["hard"]), key=lambda r: -r["ret"])
            js |= {r["j"] for r in can if r["go"]} | {r["j"] for r in can[:5] + can[-2:]}
        old += [[d, M["codes"][j], round(float(M["C"][t - 1, j]), 4)] for j in sorted(js) if (d, M["codes"][j]) not in have and np.isfinite(M["C"][t - 1, j])]
    p.write_text(json.dumps(old), encoding="utf-8")
    print(f"漏掉的更好標的：1 分 K 清單共 {len(old)} 個股票日")


def long_view(k: str, f: str, kind: str) -> tuple[str, str] | None:
    """長期對照表的結論：(結論, 依據)；沒有這一條 → None"""
    if (v := VERIFIED.get((k, f))):
        return v
    s = ((R.V._json(OUT / "long.json", {}) or {}).get("strats") or {}).get(k)
    if not s:
        return None
    a, b = s["is"][kind].get(f), s["oos"][kind].get(f)
    if not a or not b:
        return None
    if kind == "filters":
        ga, gb = s["is"]["go"]["avg"], s["oos"]["go"]["avg"]
        tx = f"只被它擋掉的，2020～2023 {a['n']} 檔每筆 {pct(a['avg'])}（照規則做的 {pct(ga)}）、2024 起 {b['n']} 檔 {pct(b['avg'])}（{pct(gb)}）"
        if min(a["days"], b["days"]) < 30:
            return ("資料太少", tx)
        if ENTRY[k] is None:      # 要等盤中力竭的，開盤口徑只能參考
            return ("先追蹤" if a["avg"] > ga and b["avg"] > gb and min(a["avg"], b["avg"]) > 0 else "不放寬", tx + "；這個策略要等盤中轉弱才空，開盤口徑只能參考")
        if a["avg"] >= ga and b["avg"] >= gb and a["t"] >= T_FILTER and b["t"] >= T_FILTER:
            return ("值得做完整回測", tx)
        return ("不放寬" if a["avg"] < ga or b["avg"] < gb else "先追蹤", tx)
    same = a["t"] * b["t"] > 0 and min(abs(a["t"]), abs(b["t"])) >= 2 and (a["hi"] - a["lo"]) * (b["hi"] - b["lo"]) > 0 and min(abs(a["hi"] - a["lo"]), abs(b["hi"] - b["lo"])) >= 0.2
    return ("值得做完整回測" if same else "不加",
            f"同型態裡最高／最低三分之一，2020～2023 每筆 {pct(a['hi'])}／{pct(a['lo'])}、2024 起 {pct(b['hi'])}／{pct(b['lo'])}" + ("" if same else "，差距太小或前後不一致"))


def pct(v) -> str:
    return "不知道" if v is None else f"{v:+.2f}%".replace("-", "−")


def summary(k: str, s: dict) -> dict:
    """白話結論：{week 這週怎麼了, why 沒打到的原因, act 要不要改}"""
    D = [d for d in s["days"] if d["poolAvg"] is not None]
    if not D:
        return {"week": "這週沒有同型態的股票", "why": "", "act": []}
    pa = float(np.mean([d["poolAvg"] for d in D]))
    G = [d for d in D if d["goAvg"] is not None]
    n, tm = sum(d["nGo"] for d in G), [v for d in D for v in d["goTimed"]]
    w = f"這週同型態股票如果全部空，每天平均 {pct(pa)}"
    real = f"{len(tm)} 檔照規則時間進場、平均 {pct(float(np.mean(tm)))}" if tm else "沒有進場"
    if s["entry"] is None:
        w += f"；{n} 檔候選裡 {real}"
    elif G:
        ga, gp = float(np.mean([d["goAvg"] for d in G])), float(np.mean([d["poolAvg"] for d in G]))
        w += f"；照規則做的 {n} 檔用開盤價比是 {pct(ga)}（同幾天的同型態 {pct(gp)}）" + (f"，{real}" if tm else "")
        w += " → " + ("選到的比同型態差" if ga < gp - 0.5 else "選到的和同型態差不多" if ga <= gp + 0.5 else "選到的比同型態好") + ("，這幾天整個型態放空都賠" if gp < 0 else "")
    else:
        w += "；照規則 0 檔"
    o = (((R.V._json(OUT / "long.json", {}) or {}).get("strats") or {}).get(k) or {}).get("oos", {}).get("go")
    if o and s["entry"]:
        w += f"。長期（2024 起）選到的每天比同型態好 {pct(o['edge'])}" + ("" if o["edgeT"] >= 2 else "，還分不出是不是運氣")
    top = [(d["date"], x) for d in s["days"] for x in d["top"] if not x["go"] and (x["ret"] or 0) > 0]
    one, many = Counter(x["keys"][0] for _, x in top if len(x["keys"]) == 1), sum(len(x["keys"]) > 1 for _, x in top)
    why = f"每天賺最多的前 3 檔裡，沒打到的 {len(top)} 檔：" + "、".join([f"{a} {b} 檔" for a, b in one.most_common()] + ([f"同時不符合兩個以上條件 {many} 檔"] if many else [])) if top else "每天賺最多的前 3 檔都有做到，或同型態都賠"
    act = []
    A = {x["filter"]: x for x in s["filters"]}
    for f in [a for a, _ in one.most_common(2)] + [x["filter"] for x in s["filters"] if x["flag"]]:
        x = A.get(f)
        if not x or f == MISS or any(a.startswith(f"「{f}」") for a in act):
            continue
        v = long_view(k, f, "filters")
        t = f"「{f}」：只被這一條擋掉的，這週 {x['week']['n']} 檔（{x['week']['up']} 檔賺）平均 {pct(x['week']['avg'])}、近 {s['histDays']} 天 {x['n']} 檔平均 {pct(x['avg'])}"
        act.append(t + (f" → {v[0]}。{v[1]}" if v else " → 還沒做長期驗證"))
    for x in s["flagF"]:
        v = long_view(k, x["factor"], "factors")
        act.append(f"沒用到的因子「{x['factor']}」：近 {x['days']} 天同型態裡，最高的三分之一每筆 {pct(x['hi'])}、最低的三分之一 {pct(x['lo'])}" + (f" → {v[0]}。{v[1]}" if v else " → 還沒做長期驗證"))
    return {"week": w, "why": why, "act": act}


def card(doc: dict):
    """Telegram：每個策略一段"""
    from line_flex import Msg
    m = Msg("🔍 每週檢討：漏掉的更好標的", f"{doc['days'][0][5:].replace('-', '/')}～{doc['days'][-1][5:].replace('-', '/')}・只檢討，不改規則", accent="#4f8cff")
    for k, s in doc["strats"].items():
        z = s["sum"]
        m.section(s["name"])
        m.line(z["week"].split("。長期")[0])
        best = sorted(((x["ret"], d["date"], x) for d in s["days"] for x in d["top"] if not x["go"] and (x["ret"] or 0) > 0), key=lambda v: -v[0])[:2]
        for r, d, x in best:
            m.line(f"★ {d[5:].replace('-', '/')} {x['name']}{x['code']} {pct(r)}｜沒打到：{x['status'][:70]}", color="#475569")
        for a in (z["act"] or [])[:1]:
            m.line("🔧 " + a.split("。")[0], color="#475569")
    m.note("口徑：開盤放空、昨收 +7.5% 停損、收盤回補，扣成本和滑價 0.33%。★ 是收盤後才知道的贏家，同一個條件也擋掉輸家，所以看平均。完整內容：網頁「復盤檢討」")
    return m


def text(doc: dict) -> str:
    f = lambda v: "—" if v is None else f"{v:+.2f}%"  # noqa: E731
    L = []
    for k, s in doc["strats"].items():
        G = s["goHist"]
        L.append(f"\n## {s['name']}｜同型態：{s['poolDef']}\n近 {doc['histDays']} 天有做的（開盤口徑）{G['n']} 筆 {f(G['avg'])} 勝率 {G['win']}%；比同型態平均 {f(G['edge'])}（t {G['edgeT']}）")
        for d in s["days"]:
            L.append(f"{d['date']} 同型態 {d['pool']}（能做 {d['can']}，平均 {f(d['poolAvg'])}）有做 {d['nGo']} 平均 {f(d['goAvg'])}" + (f"｜缺資料 {d['miss']}" if d["miss"] else ""))
            for x in d["top"]:
                L.append(f"   ★ {x['name']}{x['code']} {f(x['ret'])} {x['status']}" + (f"｜照規則時間 {f(x['timed'].get('ret'))}" if x.get("timed", {}).get("ret") is not None else ""))
        z = s["sum"]
        L += ["  ▶ " + z["week"], "  ▶ " + z["why"]] + ["  🔧 " + a for a in z["act"]]
        L.append("  條件（只被這一條擋掉）：" + "；".join(f"{'⚑' if x['flag'] else ''}{x['filter']} {x['n']} 筆/{x['days']} 天 {f(x['avg'])} t{x['t']} 比有做的 {f(x['vsGo'])}(t{x['vsT']}) 週 {x['week']['n']} 筆 {f(x['week']['avg'])}" for x in s["filters"]))
        L.append("  因子：" + "；".join(f"{'⚑' if x['flag'] else ''}{x['factor']}{'(已用)' if x['used'] else ''} t{x['t']} 高 {f(x['hi'])}/低 {f(x['lo'])}" for x in s["factors"]))
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("run", "need"))
    ap.add_argument("path", nargs="?")
    ap.add_argument("--from", dest="a", help="不寫＝這一週（同 weekly_review.week_of）")
    ap.add_argument("--to", dest="b")
    ap.add_argument("--push", action="store_true", help="推 Telegram")
    ap.add_argument("--print", action="store_true", dest="show")
    x = ap.parse_args()
    if not x.a:
        from weekly_review import week_of
        x.a, x.b = week_of(datetime.now(TPE).date())
    x.b = x.b or (date.fromisoformat(x.a) + timedelta(days=4)).isoformat()
    if x.cmd == "need":
        need(Path(x.path), x.a, x.b)
        return 0
    doc = run(x.a, x.b)
    if not doc["days"]:
        print(f"{x.a}～{x.b} 沒有交易日的收盤行情，不檢討")
        return 0
    print(text(doc))
    if not x.show:
        OUT.mkdir(parents=True, exist_ok=True)
        fri = date.fromisoformat(x.a) + timedelta(days=4)
        (OUT / f"{fri}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if x.push:
        import notify
        notify.send_telegram(card(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
