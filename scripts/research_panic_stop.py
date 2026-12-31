#!/usr/bin/env python3
"""
恐慌開盤搶反彈（dt_panic）停損點研究（2026-12-31 使用者：「還是得設個停損點，就像放空策略 +N% 以上就不空一樣」）
  只研究，不改線上規則。推播版＝前一天成交金額前 200 大、開低 ≥ 4% 沒跌停、一天 5 檔；研究版＝流動性股池、一天 10 檔
  三種停損：① 進場上限（開低超過 N% 不買）② 昨收 −N% ③ 進場價 −N%；期間 2015-06-01 起（漲跌幅都是 10%）
  成交：2020-03 起有 1 分 K 的用「觸價後下一分鐘收盤價」；其他用停損價再扣 SLIP（由 1 分 K 實測的平均滑價帶入）
        鎖跌停（那一分鐘最高價 ≤ 跌停）賣不掉 → 等打開；收盤還鎖 → 隔天開盤；隔天又開跌停 → 打開才賣，一直鎖就再等下一天
  09:15 規則：加權 09:15 比 09:00 低 ≥ 0.5% → 全賣（只有 2020-03 起有加權 1 分 K）
用法：python scripts/research_panic_stop.py  → data/research/panic_stop.json（要 yahoo_adj 或 px_cache）
"""
from __future__ import annotations

import json
import os
import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_m1 as M  # noqa: E402
import research_newstrat_lib as N  # noqa: E402
from bt import Result, costs, validate as V  # noqa: E402

G, F = N.G, N.feats()
O, H, L, C, REF, BAD, K = (G[k] for k in ("O", "H", "L", "C", "REF", "BAD", "K"))
DAYS, CODES, DI = G["days"], G["codes"], G["di"]
START, IS_END, CST = "2015-06-01", "2020-12-31", costs.cost("stock_daytrade")
SWING = costs.cost("stock_swing")          # 當天賣不掉就不是當沖：手續費與證交稅照波段
LD = F["ld"]                               # 跌停判斷含 0.5% 容忍（同原研究，偏保守）
T0 = next(i for i, d in enumerate(DAYS) if d >= START)
OUT = N.P.DATA / "research" / "panic_stop.json"
BARS: dict = {}
IDX: dict = {}
SLIP = 0.0


def universe():
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = O / REF - 1
        rk = np.argsort(np.argsort(-np.nan_to_num(N.prev(G["VAL"])), axis=1, kind="stable"), axis=1) < 200
        t2 = rk & ~BAD & (REF >= 10)
        sh = ((gap <= -.02) & t2).sum(1) / np.maximum(1, t2.sum(1))
    return gap, {"推播版": (t2, sh, 5), "研究版": (N.liquid(True) & ~BAD, N.gap_down_share(.02), 10)}


GAP, UNI = universe()


def picks(ver, cap=None, allow_ld=False, start=T0):
    """每天要買的股票；cap＝開低超過 cap 不買（在挑檔數之前就排除，跟放空的做法一樣）"""
    u, sh, top = UNI[ver]
    out = []
    for t in range(start, len(DAYS) - 1):
        if sh[t] < .3:
            continue
        ok = u[t] & (GAP[t] <= -.04)
        if not allow_ld:
            ok &= GAP[t] > -(G["LIM"][t] - .005)
        if cap:
            ok &= GAP[t] > -cap
        js = np.flatnonzero(ok)
        out += [(t, int(j)) for j in js[np.argsort(GAP[t, js], kind="stable")[:top]]]
    return out


def next_days(t, j):
    """收盤鎖跌停：從隔天起找第一個賣得掉的價格；回傳（換算回 t 天尺度的價格, 又鎖了幾天）"""
    k = 0
    for u in range(t + 1, min(t + 15, len(DAYS))):
        if BAD[u, j] or not np.isfinite(O[u, j]):
            continue
        f = K[u, j] / K[t, j]
        if O[u, j] > LD[u, j] + 1e-9:
            return O[u, j] * f, k
        if H[u, j] > LD[u, j] + 1e-9:        # 開跌停、盤中打開：當作賣在跌停價
            return O[u, j] * f, k
        k += 1
    return C[t, j], k


def sim(t, j, stop=None, use09=False, fill="next"):
    """回傳 dict(ret, why, stopped, trap, slip)；stop＝('ref'|'ent', x)"""
    o, ref, ld, c = O[t, j], REF[t, j], LD[t, j], C[t, j]
    sp = None if stop is None else (ref if stop[0] == "ref" else o) * (1 - stop[1])
    d = DAYS[t]
    b = BARS.get((d, CODES[j]))
    ex, why, slip, m_ex = None, "", None, None
    if sp is not None and o <= sp:
        return None                            # 開盤已在停損價以下 → 不買
    if b is not None:
        idx = IDX.get(d)
        out09 = use09 and idx and len(idx) > 15 and idx[15] / idx[0] - 1 <= -.005
        hit = np.flatnonzero(b[:, 3] <= sp + 1e-9) if sp is not None else []
        i0 = int(hit[0]) if len(hit) else 10 ** 6
        i9 = int(np.searchsorted(b[:, 0], 15, side="right")) if out09 else 10 ** 6     # 09:16 那根收盤賣
        if out09 and i9 < len(b) and i9 <= i0:
            for q in range(i9, len(b)):
                if b[q, 4] > ld and b[q, 0] < 265:
                    ex, why, m_ex = b[q, 4], "09:15 大盤續弱", b[q, 0]
                    break
        elif i0 < 10 ** 6:
            for q in range(i0 if fill == "touch" else i0 + 1, len(b)):
                if b[q, 2] > ld and b[q, 0] < 265:
                    ex = sp if fill == "touch" else max(b[q, 4], ld / (1 + N.LIMIT_TOL))
                    why, slip, m_ex = "停損", sp / ex - 1, b[q, 0]
                    break
    elif sp is not None and L[t, j] <= sp + 1e-9:
        if sp > ld:
            ex, why = max(sp * (1 - (SLIP if fill == "next" else 0)), ld), "停損"
    trap, lock, cst = False, 0, CST
    if ex is None:
        if c <= ld + 1e-9:
            ex, lock = next_days(t, j)
            why, trap, cst = "鎖跌停→隔天", True, SWING
        else:
            ex, why = c, "收盤"
    return {"d": d, "c": CODES[j], "ret": float(ex / o - 1 - cst), "why": why, "trap": trap, "lock": lock, "slip": slip, "gap": float(o / ref - 1),
            "o": float(o), "ex": float(ex), "close": float(c), "low": float(L[t, j]), "sp": None if sp is None else float(sp), "m1": b is not None, "m": m_ex}


def run(ver, cap=None, stop=None, use09=False, fill="next", allow_ld=False, extra=0.0, start=T0):
    if stop and stop[0] == "ref" and (cap is None or cap > stop[1]):
        cap = stop[1]
    xs = [r for t, j in picks(ver, cap, allow_ld, start) if (r := sim(t, j, stop, use09, fill))]
    for x in xs:
        x["ret"] -= extra
    return xs


def result(xs, ver, start=T0):
    pnl = {d: 0.0 for d in DAYS[start:-1]}
    for x in xs:
        pnl[x["d"]] += x["ret"]
    return Result(pnl=pnl, capital=float(UNI[ver][2]), trades=[{"in": x["d"], "out": x["d"], "ret": x["ret"], "hold": 0, "code": x["c"], "why": x["why"]} for x in xs])


def summ(xs, ver, start=T0):
    if not xs:
        return {}
    r = result(xs, ver, start)
    m = V.metrics(r)
    a, b = V.metrics(r, None, IS_END) or {}, V.metrics(r, "2021-01-01") or {}
    v = np.array([x["ret"] for x in xs]) * 100
    day = np.array([p for p in r.pnl.values() if p]) / r.capital * 100
    st = [x for x in xs if x["why"] == "停損"]
    return {"n": len(xs), "days": len({x["d"] for x in xs}), "avg": v.mean(), "win": (v > 0).mean() * 100, "sharpe": m["sharpe"], "ann": V.annual(m), "mdd": m["mdd"], "sharpeIS": a.get("sharpe"),
            "sharpeOOS": b.get("sharpe"), "avgIS": float(np.mean([x["ret"] for x in xs if x["d"] <= IS_END]) * 100), "avgOOS": float(np.mean([x["ret"] for x in xs if x["d"] > IS_END]) * 100),
            "worst": v.min(), "p5": float(np.percentile(v, 5)), "worstDay": day.min(), "le8": int((v <= -8).sum()), "le10": int((v <= -10).sum()),
            "traps": sum(x["trap"] for x in xs), "trapAvg": float(np.mean([x["ret"] for x in xs if x["trap"]]) * 100) if any(x["trap"] for x in xs) else None,
            "stops": len(st), "back": sum(x["close"] > x["ex"] for x in st), "backEntry": sum(x["close"] > x["o"] for x in st), "yearly": m["yearly"]}


def boot(xa, xb, n=2000):
    """每天損益差（xa − xb）以「天」重抽，回傳每訊號日平均差（占本金 %）與 95% 區間"""
    da, db = {}, {}
    for x in xa:
        da[x["d"]] = da.get(x["d"], 0) + x["ret"]
    for x in xb:
        db[x["d"]] = db.get(x["d"], 0) + x["ret"]
    ds = sorted(set(da) | set(db))
    v = np.array([da.get(d, 0) - db.get(d, 0) for d in ds]) * 100
    r = np.random.default_rng(1)
    q = [v[r.integers(0, len(v), len(v))].mean() for _ in range(n)]
    return [float(v.mean()), float(np.percentile(q, 2.5)), float(np.percentile(q, 97.5))]


def m1_sim(t, j, x=.09, delay=1, confirm=False, m_from=0, m_to=264, at=None, reentry=False, half=False, be=False, idx_ok=False, below="skip", base=False, use09=False):
    """只用有 1 分 K 的筆數測各種停損變形；回傳報酬（扣成本）或 None。delay：觸價後第幾分鐘收盤賣（0＝剛好賣在停損價）"""
    b = BARS.get((DAYS[t], CODES[j]))
    if b is None:
        return None
    o, ref, ld, c = O[t, j], REF[t, j], LD[t, j], C[t, j]
    sp, idx = ref * (1 - x), IDX.get(DAYS[t])
    ok = lambda q: b[q, 2] > ld and b[q, 0] < 265  # noqa: E731

    def end(frac=1.0):
        if c <= ld + 1e-9:
            return next_days(t, j)[0] / o - 1 - SWING
        return c / o - 1 - CST
    if base:
        return end()
    if o <= sp:
        if below == "skip":
            return None
        q = next((q for q in range(1, len(b)) if ok(q)), None)      # 已經買到：下一分鐘賣
        return end() if q is None else b[q, 4] / o - 1 - CST
    hi, hit = o, None
    for q in range(len(b)):
        m = b[q, 0]
        lv = o if be and hi >= o * 1.03 else sp
        if at is not None:
            trig = m >= at and b[q, 4] <= sp
        else:
            trig = m_from <= m <= m_to and (b[q, 4] if confirm else b[q, 3]) <= lv + 1e-9
        if trig and idx_ok:
            k = min(int(m), len(idx) - 1) if idx else None
            trig = k is not None and idx[k] < idx[0]
        if trig:
            hit = q
            break
        hi = max(hi, b[q, 2])
        if at is not None and m > at:
            break
    if hit is None:
        return end()
    q = hit if delay == 0 or at is not None else next((q for q in range(hit + 1, len(b)) if b[q, 0] >= b[hit, 0] + delay), len(b))
    q = next((k for k in range(q, len(b)) if ok(k)), None)
    if q is None:
        return end()
    ex = lv if delay == 0 and at is None else max(b[q, 4], ld / (1 + N.LIMIT_TOL))
    r = ex / o - 1 - CST
    if half:
        return .5 * r + .5 * end()
    if reentry:
        k = next((k for k in range(q + 1, len(b)) if b[k, 4] >= o and b[k, 0] < 240), None)
        if k is not None:
            return r + ((next_days(t, j)[0] / b[k, 4] - 1 - SWING) if c <= ld + 1e-9 else c / b[k, 4] - 1 - CST)
    return r


def m1_table(ver):
    ps = [(t, j) for t, j in picks(ver, start=T0) if (DAYS[t], CODES[j]) in BARS]
    P9 = [(t, j) for t, j in picks(ver, cap=.09) if (DAYS[t], CODES[j]) in BARS]
    out = {}

    def add(name, pk, **k):
        xs = [{"d": DAYS[t], "c": CODES[j], "ret": float(r), "why": "", "trap": False} for t, j in pk if (r := m1_sim(t, j, **k)) is not None]
        s = summ(xs, ver, DI["2020-03-02"])
        out[name] = {q: s[q] for q in ("n", "avg", "avgIS", "avgOOS", "win", "sharpe", "mdd", "worst", "worstDay", "le8")}
    add("不停損（含開低超過 9%）", ps, base=True)
    add("不停損", P9, base=True)
    add("昨收−9%・剛好賣在停損價", P9, delay=0)
    for d in (1, 2, 3, 5, 10):
        add(f"昨收−9%・觸價後 {d} 分鐘賣", P9, delay=d)
    add("昨收−9%・那一分鐘收盤還在下面才算", P9, confirm=True)
    add("昨收−9%・09:05 以後才生效", P9, m_from=5)
    add("昨收−9%・09:15 以後才生效", P9, m_from=15)
    add("昨收−9%・只在 09:15 以前有效", P9, m_to=15)
    add("13:15 還在 −9% 以下才賣", P9, at=255)
    add("昨收−9%・大盤也比開盤低才停", P9, idx_ok=True)
    add("昨收−9%・站回進場價就買回", P9, reentry=True)
    add("昨收−9%・只賣一半", P9, half=True)
    add("昨收−9%・漲過 3% 後停損移到進場價", P9, be=True)
    add("昨收−9%・買到開低超過 9% 的，下一分鐘就賣", ps, below="sell")
    # 觸價 −9% 到鎖跌停還有多久、最後怎麼走
    tm, lock, after, bylate = [], [], [], {"09:00～09:05": [], "09:06～09:15": [], "09:16～10:00": [], "10:01 以後": []}
    for t, j in P9:
        b, sp = BARS[(DAYS[t], CODES[j])], REF[t, j] * .91
        h = np.flatnonzero(b[:, 3] <= sp + 1e-9)
        if O[t, j] <= sp or not len(h):
            continue
        i, m = int(h[0]), b[int(h[0]), 0]
        k = np.flatnonzero(b[i:, 3] <= LD[t, j] + 1e-9)
        tm.append(m)
        lock.append(b[i + int(k[0]), 0] - m if len(k) else None)
        r = (next_days(t, j)[0] if C[t, j] <= LD[t, j] else C[t, j]) / sp - 1
        after.append(r * 100)
        bylate["09:00～09:05" if m <= 5 else "09:06～09:15" if m <= 15 else "09:16～10:00" if m <= 60 else "10:01 以後"].append(r * 100)
    lk = [x for x in lock if x is not None]
    out["_觸價"] = {"碰到": len(tm), "總數": len(P9), "之後碰到跌停": len(lk), "1 分鐘內就到跌停": sum(x <= 1 for x in lk), "5 分鐘內": sum(x <= 5 for x in lk), "到跌停的中位分鐘": float(np.median(lk)),
                  "不停損的後續平均": float(np.mean(after)), "後續中位": float(np.median(after)), "後續 ≤ −5%": sum(a <= -5 for a in after), "後續 ≥ +5%": sum(a >= 5 for a in after),
                  "依觸價時間": {k: [len(v), float(np.mean(v)) if v else None] for k, v in bylate.items()}}
    return out


def qa(ver):
    """專屬攻防與實務攻防要的數字：不停損 vs 昨收 −9%"""
    A, B, B8 = run(ver, cap=.09), run(ver, stop=("ref", .09)), run(ver, stop=("ref", .08))
    base, nine = run(ver), run(ver, stop=("ref", .09))
    q: dict = {}
    mean = lambda v: float(np.mean(v) * 100) if len(v) else None  # noqa: E731
    pair = {(x["d"], x["c"]): x for x in B}
    q["開低幅度"] = {lab: [len(v), mean([x["ret"] for x in v]), mean([pair[(x["d"], x["c"])]["ret"] for x in v if (x["d"], x["c"]) in pair])]
                 for lab, lo, hi in (("4～6%", .04, .06), ("6～8%", .06, .08), ("8～9%", .08, .0901)) for v in [[x for x in A if lo <= -x["gap"] < hi]]}
    q["開低幅度樣本內外"] = {lab: [[mean([x["ret"] for x in v if (x["d"] <= IS_END) == f]), mean([pair[(x["d"], x["c"])]["ret"] for x in v if (x["d"] <= IS_END) == f and (x["d"], x["c"]) in pair])] for f in (True, False)]
                       for lab, lo, hi in (("4～6%", .04, .06), ("6～8%", .06, .08), ("8～9%", .08, .0901)) for v in [[x for x in A if lo <= -x["gap"] < hi]]}
    top = {}
    for x, sg in [(x, -1) for x in base] + [(x, 1) for x in nine]:
        top[x["d"]] = top.get(x["d"], 0) + sg * x["ret"] / UNI[ver][2] * 100
    best = sorted(top.items(), key=lambda z: -z[1])
    q["幫最多的日子"], q["害最多的日子"] = best[:6], best[-6:][::-1]
    drop = {d for d, _ in best[:3]}
    q["拿掉幫最多的 3 天"] = [{k: s[k] for k in ("avg", "sharpe", "mdd")} for s in (summ([x for x in base if x["d"] not in drop], ver), summ([x for x in nine if x["d"] not in drop], ver))]
    q["逐年"] = {y: [sum(x["d"][:4] == y for x in base), mean([x["ret"] for x in base if x["d"][:4] == y]), mean([x["ret"] for x in nine if x["d"][:4] == y]), sum(x["trap"] for x in base if x["d"][:4] == y),
                   sum(x["why"] == "停損" for x in nine if x["d"][:4] == y)] for y in sorted({x["d"][:4] for x in base})}
    ma = F["tw_ma60"]
    for lab, f in (("加權在季線上", True), ("加權在季線下", False)):
        q[lab] = [[sum(1 for _ in v), mean([x["ret"] for x in v])] for xs in (base, nine) for v in [[x for x in xs if (G["TW"][DI[x["d"]] - 1] >= ma[DI[x["d"]] - 1]) == f]]]
    q["多扣 0.3% 滑價"] = [{k: s[k] for k in ("avg", "sharpe", "mdd")} for s in (summ(run(ver, extra=.003), ver), summ(run(ver, stop=("ref", .09), extra=.003), ver))]
    # 最壞假設：碰到停損而且收盤鎖跌停的，都當成停損沒賣掉
    worst = [y if (x["why"] == "停損" and x["close"] <= LD[DI[x["d"]], G["codes"].index(x["c"])] + 1e-9 and (y := sim(DI[x["d"]], G["codes"].index(x["c"])))) else x for x in nine]
    q["收盤鎖跌停的都當停損失敗"] = {k: summ(worst, ver)[k] for k in ("avg", "sharpe", "mdd", "worst")}
    nd = [x for x in nine if x["m1"] or x["d"] < "2020-03"]
    q["沒有1分K的筆數"] = {"2020-03 前": sum(x["d"] < "2020-03" for x in nine), "2020-03 後缺": len(nine) - len(nd)}
    by = {}
    for x in nine:
        by.setdefault(x["d"], []).append(x["why"] == "停損")
    q["訊號日停損檔數"] = {"平均": float(np.mean([sum(v) for v in by.values()])), "全部都停損的天數": sum(all(v) for v in by.values()), "天數": len(by)}
    v20 = np.array([F["val20p"][DI[x["d"]], G["codes"].index(x["c"])] for x in nine]) / 1e8
    q["20日均成交億"] = [float(np.nanpercentile(v20, p)) for p in (10, 50)]
    st = [x for x in nine if x["why"] == "停損"]
    q["停損後到收盤"] = mean([x["close"] / x["ex"] - 1 for x in st])
    q["開盤到最低中位"] = float(np.median([x["low"] / x["o"] - 1 for x in A]) * 100)
    exact = [x for x in base if x["trap"] and x["close"] <= N.P.limits(np.array(REF[DI[x["d"]], G["codes"].index(x["c"])]), .10)[1] * 1.0011]
    q["剛好收在跌停價（不含 0.5% 容忍）"] = len(exact)
    # 回撤改善是不是運氣：以訊號日重抽
    days = sorted({x["d"] for x in base} | {x["d"] for x in nine})
    pa, pb = ({d: 0.0 for d in days} for _ in range(2))
    for x in base:
        pa[x["d"]] += x["ret"]
    for x in nine:
        pb[x["d"]] += x["ret"]
    a, b = np.array([pa[d] for d in days]), np.array([pb[d] for d in days])
    rng, win, sh = np.random.default_rng(2), 0, 0
    dd = lambda v: float((np.cumsum(v) - np.maximum.accumulate(np.maximum(0, np.cumsum(v)))).min())  # noqa: E731
    for _ in range(2000):
        i = rng.integers(0, len(days), len(days))
        win += dd(b[i]) > dd(a[i])
        sh += b[i].mean() / b[i].std() > a[i].mean() / a[i].std()
    q["重抽 2000 次"] = {"回撤較小%": win / 20, "夏普較高%": sh / 20}
    q["一天檔數"] = {}
    u, s_, _t = UNI[ver]
    for n in (3, 5, 10):
        UNI[ver] = (u, s_, n)
        q["一天檔數"][n] = [{k: z[k] for k in ("avg", "sharpe", "mdd")} for z in (summ(run(ver), ver), summ(run(ver, stop=("ref", .09)), ver))]
    UNI[ver] = (u, s_, _t)
    q["門檻"] = {}
    for th in (.2, .3, .4):
        UNI[ver] = (u, np.where(s_ >= th, 1.0, 0.0), _t)
        q["門檻"][th] = [{k: z[k] for k in ("avg", "sharpe", "mdd")} for z in (summ(run(ver), ver), summ(run(ver, stop=("ref", .09)), ver))]
    UNI[ver] = (u, s_, _t)
    q["−8%"] = {k: summ(B8, ver)[k] for k in ("avg", "sharpe", "mdd")}
    return q


def load_bars():
    keys = set()
    for ver in UNI:
        u, sh, _ = UNI[ver]
        for t in np.flatnonzero(sh >= .3):
            if DAYS[t] >= "2020-03":
                keys |= {(DAYS[t], CODES[j]) for j in np.flatnonzero(u[t] & (GAP[t] <= -.035))}
    p = os.environ.get("PANIC_M1")
    if p and Path(p).exists():
        BARS.update(pickle.loads(Path(p).read_bytes()))
    else:
        BARS.update(M.load(sorted(keys)))
        if p:
            Path(p).write_bytes(pickle.dumps(BARS))
    for f in sorted((N.P.DATA / "market" / "index1m").glob("20*.json")):
        IDX.update({d: v["t"] for d, v in json.loads(f.read_text()).items() if v.get("t")})


def main():
    global SLIP
    load_bars()
    ref = [x["slip"] for n in (.07, .08, .09) for x in run("研究版", stop=("ref", n)) if x["slip"] is not None]
    SLIP = max(.003, float(np.mean(ref)))      # 沒有 1 分 K 的年份至少扣 0.3%（實測平均是有利的，不能拿來加分）
    res: dict = {"slip": {"n": len(ref), "mean": float(np.mean(ref)) * 100, "med": float(np.median(ref)) * 100, "p90": float(np.percentile(ref, 90)) * 100}, "last": DAYS[-1]}
    print("觸價後下一分鐘滑價", res["slip"], flush=True)
    full0 = next(i for i, d in enumerate(DAYS) if d >= "2014-01-06")
    for ver in UNI:
        R = res[ver] = {}
        R["全期不停損"] = summ(run(ver, start=full0), ver, full0)
        # ---- 買在跌停、賣不掉
        base = run(ver)
        tr = [x for x in base if x["trap"]]
        R["賣不掉"] = {"n": len(tr), "of": len(base), "avg": np.mean([x["ret"] for x in tr]) * 100, "worst": min(x["ret"] for x in tr) * 100, "win": np.mean([x["ret"] > 0 for x in tr]) * 100,
                    "當天收盤帳面": np.mean([x["close"] / x["o"] - 1 for x in tr]) * 100, "隔天再虧": np.mean([x["ex"] / x["close"] - 1 for x in tr]) * 100,
                    "隔天最慘": min(x["ex"] / x["close"] - 1 for x in tr) * 100, "鎖到第二天以上": sum(x["lock"] > 0 for x in tr),
                    "list": sorted([[x["d"], x["c"], x["o"], x["close"], x["ex"], x["ret"] * 100, x["lock"]] for x in tr], key=lambda x: x[5])[:12]}
        u, sh, _ = UNI[ver]
        ldp = [(t, int(j)) for t in range(T0, len(DAYS) - 1) if sh[t] >= .3 for j in np.flatnonzero(u[t] & (GAP[t] <= -(G["LIM"][t] - .005)))]
        z = [sim(t, j) for t, j in ldp]
        zr = np.array([x["ret"] for x in z]) * 100
        R["開跌停"] = {"n": len(z), "days": len({x["d"] for x in z}), "avg": zr.mean(), "win": (zr > 0).mean() * 100, "worst": zr.min(), "鎖到收盤": sum(x["trap"] for x in z),
                    "鎖到收盤平均": np.mean([x["ret"] for x in z if x["trap"]]) * 100, "照買": summ(run(ver, allow_ld=True), ver)}
        # ---- 網格
        for u9 in (False, True):
            tag = "＋09:15" if u9 else ""
            b0 = run(ver, use09=u9)
            g = R["網格" + tag] = {"不停損": summ(b0, ver)}
            for n in (.05, .06, .07, .08, .085, .09):
                xs = run(ver, cap=n, use09=u9)
                g[f"開低超過{n * 100:g}%不買"] = {**summ(xs, ver), "diff": boot(xs, b0)}
            for n in (.06, .07, .075, .08, .085, .09, .095):
                xs = run(ver, stop=("ref", n), use09=u9)
                g[f"昨收−{n * 100:g}%"] = {**summ(xs, ver), "diff": boot(xs, b0)}
            for n in (.02, .03, .04, .05, .06, .07):
                xs = run(ver, stop=("ent", n), use09=u9)
                g[f"進場價−{n * 100:g}%"] = {**summ(xs, ver), "diff": boot(xs, b0)}
            for cp in (.06, .07, .08):
                for n in (.08, .085, .09, .095):
                    if n > cp:
                        xs = run(ver, cap=cp, stop=("ref", n), use09=u9)
                        g[f"開低≤{cp * 100:g}%才買・昨收−{n * 100:g}%"] = {**summ(xs, ver), "diff": boot(xs, b0)}
        R["1分K變形"] = m1_table(ver)
        R["qa"] = qa(ver)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    f = lambda v, p=2: "—" if v is None else f"{v:.{p}f}"  # noqa: E731
    for ver in UNI:
        for k, v in {**res[ver]["1分K變形"], **res[ver]["qa"]}.items():
            print("·", k, json.dumps(v, ensure_ascii=False, default=lambda z: round(float(z), 2)))
    for ver in UNI:
        print("==", ver, {k: v for k, v in res[ver]["賣不掉"].items() if k != "list"}, {k: v for k, v in res[ver]["開跌停"].items() if k != "照買"})
        for x in res[ver]["賣不掉"]["list"]:
            print("  ", x)
        for tag in ("網格", "網格＋09:15"):
            print("--", tag)
            for k, s in {"開跌停照買": res[ver]["開跌停"]["照買"], **res[ver][tag]}.items():
                print(f"{k:24s} n{s['n']:4d} 每筆{f(s['avg'])} 勝{f(s['win'], 0)} 夏普{f(s['sharpe'])}({f(s['sharpeIS'])}/{f(s['sharpeOOS'])}) 年{f(s['ann'], 1)} DD{f(s['mdd'], 1)} 最慘{f(s['worst'], 1)} p5 {f(s['p5'], 1)} 最慘日{f(s['worstDay'], 1)} ≤−8:{s['le8']} ≤−10:{s['le10']} 鎖{s['traps']}({f(s['trapAvg'], 1)}) 停{s['stops']} 回升{s['back']} 翻紅{s['backEntry']} 差{[round(q, 2) for q in s.get('diff', [])]}")


if __name__ == "__main__":
    main()
