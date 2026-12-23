#!/usr/bin/env python3
"""
處置股出關前做多：2026-08-10 新制（每 2 分鐘撮合、處置 5 天）之後還有沒有效？（sw_disprule；使用者 2026-12-23 提問）

官方規則（證交所、櫃買，2026-08-10 起）：一般處置 10 天→5 天、當沖過高併計 12 天→7 天；第一次每 5 分鐘、第二次以上每 20 分鐘 → 一律約每 2 分鐘；
  預收款券門檻沒變（第一次單筆 ≥ 10 張或累計 ≥ 30 張；第二次以上每筆都要）；處置中一樣不能現股當沖；變更交易方法的股票不適用 2 分鐘。
  2026-12-18 再改「注意股」門檻（6 日漲跌 32%→35% 等），撮合和天數沒動。查不到「3 分鐘」。
修正舊研究（sw_dispexit）的資料錯誤：跨 8/10 的處置，名單上還是舊結束日，實際上多半提前出關 → 全部剔除。

事先寫死（看新制結果之前）：
  主檢定＝sw_dispexit 原規則一字不改（lead 3、val 5000 萬、N 5），新制樣本＝處置起日 ≥ 2026-08-10 而且撮合 2 分鐘
  主指標＝每筆「減掉配對對照」的毛報酬（同日進出、20 天漲幅和成交值最像、沒處置的 5 檔），標準誤依「週」分群
  判定：新制 95% 區間下緣 > 0 → 有效；上緣 < 舊制平均的一半 → 明顯變弱；其餘 → 樣本不足、無法判定
  其他天數、出場、條件全部是次要（多重比較），只列出來，不拿來挑
用法：python scripts/research_disprule.py            （Actions：Yahoo 還原日線，全部重算＋報告）
      python scripts/research_disprule.py --daily    （data/daily 證交所／櫃買官方日線，2026-06 起，含之後下市的；只做新制交叉核對）
輸出：data/research/disprule/{result,daily}.json、docs/research/sw_disprule.md、docs/research/img/sw_disprule*.png、
      data/research/reports/sw_disprule_trades.csv（全期）、sw_disprule_new_trades.csv（新制）
"""
from __future__ import annotations

import bisect
import csv
import glob
import gzip
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_px as P  # noqa: E402

DAILY = "--daily" in sys.argv


def load_daily():
    """data/daily（官方日線）→ 跟 research_px.load() 同格式。漲跌欄＝對參考價；除權息日漲跌記 0 的當成價格不可信"""
    fs = sorted(glob.glob(str(P.DATA / "daily" / "2*.json")))
    raw = [json.loads(Path(f).read_text(encoding="utf-8")) for f in fs]
    days = [d["date"] for d in raw]
    codes = sorted({c for d in raw for c in d["q"] if len(c) == 4 and c.isdigit() and c[0] != "0"})
    ci = {c: j for j, c in enumerate(codes)}
    T, S = len(days), len(codes)
    O, H, L, C, V, VAL, REF, A = (np.full((T, S), np.nan) for _ in range(8))
    for t, d in enumerate(raw):
        for c, q in d["q"].items():
            j = ci.get(c)
            if j is None or not q[2] or not q[5]:
                continue
            O[t, j], H[t, j], L[t, j], C[t, j] = q[2:6]
            V[t, j], VAL[t, j] = (q[7] or 0) * 1000, q[8] or 0
            if q[6] is not None:
                REF[t, j] = q[5] - q[6]
    last = np.full(S, np.nan)
    f = np.ones(S)
    for t in range(T):
        ok = np.isfinite(C[t])
        exd = ok & np.isfinite(last) & (np.abs(C[t] - REF[t]) < 1e-9) & (np.abs(C[t] / last - 1) > 1e-9)   # 除權息標記，參考價不知道
        REF[t, exd] = np.nan
        g = ok & np.isfinite(last) & np.isfinite(REF[t]) & (REF[t] > 0)
        f[g] *= last[g] / REF[t, g]
        A[t, ok] = C[t, ok] * f[ok]
        last[ok] = C[t, ok]
    with np.errstate(invalid="ignore", divide="ignore"):
        K = A / C
        BAD = np.isnan(REF) | np.isnan(O) | (np.abs(O / REF - 1) > 0.106) | (np.abs(C / REF - 1) > 0.106)
    ix = np.array([(d.get("ix") or [np.nan])[0] for d in raw], float)
    P._G.update(days=days, codes=codes, O=O, H=H, L=L, C=C, A=A, K=K, V=V, VAL=VAL, REF=REF, LIM=np.full((T, S), 0.10), BAD=BAD,
                TW=ix, OTC=np.full(T, np.nan), di={d: i for i, d in enumerate(days)})


if DAILY:
    load_daily()
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, costs, report, run_pipeline  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
NEW = "2026-08-10"
IS_END = "2019-12-31"
OUTD = P.DATA / "research" / "disprule"
TEXTS = OUTD / "texts.json"     # 看完結果才寫的結論、攻防

SPEC = Spec(
    id="sw_disprule", name="處置股出關前 3 天做多：新制（2 分鐘、5 天）重驗", kind="swing",
    idea="處置結束日是公開的。處置期間分盤撮合、要預收款、不能當沖，短線客進不來；快結束時有人先買進卡位，等出關後當沖客回來再賣。"
         "2026-08-10 起撮合改成約每 2 分鐘、處置縮成 5 天，這篇重驗同一套規則還有沒有效。",
    economics="誰虧錢給你：處置中急著賣的人（分盤沒人接、只好賣低），以及出關後才回來追的當沖客。為什麼沒被套利掉：預收款券、不能當沖、量小。"
              "什麼情況會失效：撮合變快、處置變短，流動性折價變小（這正是 2026-08-10 的改變）；太多人提前卡位；大盤急跌時跌停賣不掉。",
    hypothesis="如果報酬來自「流動性快恢復」，撮合從 5／20 分鐘縮到 2 分鐘後應該變小；如果來自「不能當沖＋預收款」，應該還在",
    universe="上市櫃普通股、處置中、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；剔除跨 2026-08-10 的處置（結束日被新制提前）",
    entry="最後處置日往前數第 3 個交易日開盤買（新制 5 天處置＝第 3 天）；已公布會接著再處置的不買；開盤漲停買不到；太多檔時成交大的優先",
    exit="最後處置日收盤賣（持有 3 個交易日；跌停順延到不跌停那天收盤）", stop="本體不設停損（−7%、−10% 當變體測）",
    sizing="5 個等權格子、複利", execution="前一天收盤後決定、開盤集合競價成交；要預收款項，不能當沖",
    data=["data/research/yahoo_adj（Yahoo 日線，只有現在還掛牌的）", "data/research/disposal_hist.json（證交所、櫃買處置公告 2012 起）",
          "data/daily（官方日線 2026-06 起，交叉核對）", "data/research/intraday_1m（1 分 K，成交價檢查，只涵蓋一部分）"],
    start="2012-01-02", is_end=IS_END, params={"lead": 3, "val": 5e7, "N": 5},
    grid={"lead": [2, 3, 4], "val": [5e7, 1e8, 2e8], "N": [3, 5, 10]}, cost="stock_swing",
    capital_note="5 格等權、每格 20%；沒有處置股快出關時資金閒置", live="未上線（研究）", script="scripts/research_disprule.py", oos_clean=False,
    notes=["主檢定的規則沿用 sw_dispexit，沒有為了新制重新挑"])


# ------------------------------------------------------------------ 處置名單
def disposals():
    """[(j, 處置前一日, 首日, 末日, 分鐘, 公布日, 制度 old/new/trans/other, 是否 30 個交易日內第 2 次以上)]（交易日索引）"""
    if "DR" in G:
        return G["DR"]
    days, ci = G["days"], {c: j for j, c in enumerate(G["codes"])}
    rows = json.loads((P.DATA / "research" / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]
    out, starts = [], {}
    for mk, c, ann, a, z, mins, cnt in rows:
        starts.setdefault(c, []).append(a)
    for mk, c, ann, a, z, mins, cnt in rows:
        j = ci.get(c)
        i0, i1 = bisect.bisect_left(days, a), bisect.bisect_right(days, z) - 1
        if j is None or i0 < 1 or i1 < i0 or z > days[-1]:
            continue
        lo = days[max(0, i0 - 30)]
        again = any(lo <= s < a for s in starts[c])
        reg = ("new" if mins == 2 else "other") if a >= NEW else ("trans" if z >= NEW else "old")
        out.append((j, i0 - 1, i0, i1, mins, ann or days[i0 - 1], reg, again))
    G["DR"] = out
    return out


def trades(lead=3, val=5e7, a=None, b=("E", 0, "C"), regs=("old", "new"), stop=None, flt=None, seed=None, short=False, maxroll=15):
    """逐筆事件。a＝進場 (錨, 位移, O/C)，錨 E＝最後處置日、S＝第一個處置日；預設 E−(lead−1) 開盤。b＝出場。
    訊號日＝進場前一天收盤（a 用收盤進場時也只用前一天以前的資料）。回傳 dict 陣列；報酬是毛的（做空已反號）"""
    a = a or ("E", 1 - lead, "O")
    F, U = N.feats(), N.liquid(False)
    O, C, L, A, K, BAD, days = (G[k] for k in ("O", "C", "L", "A", "K", "BAD", "days"))
    rng = np.random.default_rng(seed) if seed is not None else None
    by, T, out = {}, len(days), []
    for x in disposals():
        by.setdefault(x[0], []).append(x)
    for j0, xs in by.items():
        for _, ib, i0, i1, mins, ann, reg, again in xs:
            if reg not in regs:
                continue
            j = j0
            e = (i1 if a[0] == "E" else i0) + a[1]
            x = (i1 if b[0] == "E" else i0) + b[1]
            t = e - 1
            if t < 1 or e >= T or x >= T or x < e or ann > days[t]:
                continue
            if e < i0:      # 處置比提前天數還短
                continue
            if any(y[2] <= i1 + 1 <= y[3] and y[5] < days[t] for y in xs):     # 已知會接著再處置
                continue
            if not U[t, j] or not F["val20"][t, j] >= val:
                continue
            if rng is not None:
                j = int(rng.choice(np.flatnonzero(U[t] & ~BAD[e])))
            if BAD[e, j]:
                continue
            m = {"t": t, "e": e, "i0": i0, "i1": i1, "mins": mins, "again": again, "reg": reg, "len": i1 - i0 + 1,
                 "rin": A[t, j] / A[ib, j] - 1, "r5": F["r5"][t, j], "r20": F["r20"][t, j], "gap": O[e, j] / G["REF"][e, j] - 1,
                 "tw": G["TW"][t] > F["tw_ma60"][t], "v": F["val20"][t, j]}
            if flt and not flt(m):
                continue
            pin = (O if a[2] == "O" else C)[e, j]
            if (not short and pin >= F["lu"][e, j] - 1e-9) or (short and pin <= F["ld"][e, j] + 1e-9):
                continue        # 漲停買不到／跌停空不到
            p0, s, why, px = pin * K[e, j], x, "到期", None
            if stop:
                for q in range(e, x + 1):
                    if BAD[q, j]:
                        continue
                    sp = p0 * (1 - stop)
                    if L[q, j] * K[q, j] <= sp and not (C[q, j] <= F["ld"][q, j] + 1e-9):
                        px, s, why = min(sp, O[q, j] * K[q, j]) if q > e else sp, q, "停損"
                        break
            while px is None and s < min(T, x + maxroll):
                kind = b[2] if s == x or b[2] == "O" else "C"
                q = (O if kind == "O" else C)[s, j]
                lock = q <= F["ld"][s, j] + 1e-9 if not short else q >= F["lu"][s, j] - 1e-9
                if BAD[s, j] or lock:
                    s += 1
                    why = "鎖住順延"
                    continue
                px = q * K[s, j]
            if px is None or not np.isfinite(px):
                continue
            r = px / p0 - 1
            m.update(j=j, x=s, p0=p0, px=px, gross=-r if short else r, why=why, short=short)
            out.append(m)
    return out


def port(ev, NN=5, cost_mult=1.0, start=None, end=None):
    """事件 → NN 個等權格子、複利；同一天先買成交大的；同檔不重複。回 bt.Result"""
    A, days, cst = G["A"], G["days"], costs.cost("stock_swing", cost_mult)
    t0 = bisect.bisect_left(days, start or SPEC.start)
    t1 = len(days) if end is None else bisect.bisect_right(days, end)
    byd = {}
    for m in ev:
        byd.setdefault(m["e"], []).append(m)
    cash, pos, eq, tr, ex = 1.0, {}, {}, [], {}
    for t in range(t0, t1):
        tot = cash + sum(p["val"] for p in pos.values())
        for m in sorted(byd.get(t, []), key=lambda m: -m["v"]):
            if len(pos) >= NN or m["j"] in pos:
                continue
            amt = min(cash, tot / NN)
            if amt <= tot * 0.005:
                break
            cash -= amt
            pos[m["j"]] = {"m": m, "amt": amt, "val": amt * (1 - cst / 2)}
        for j in list(pos):
            p = pos[j]
            m = p["m"]
            px = m["px"] if t == m["x"] else A[t, j]
            if np.isfinite(px):
                g = px / m["p0"]
                p["val"] = p["amt"] * (1 - cst / 2) * ((2 - g) if m["short"] else g)
            if t == m["x"]:
                v = p["val"] * (1 - cst / 2)
                cash += v
                tr.append({"in": days[m["e"]], "out": days[t], "ret": float(v / p["amt"] - 1), "hold": t - m["e"] + 1, "code": G["codes"][j],
                           "why": m["why"], "side": "空" if m["short"] else "多", "mins": m["mins"], "rin": float(m["rin"])})
                del pos[j]
        nav = cash + sum(p["val"] for p in pos.values())
        eq[days[t]], ex[days[t]] = nav, (nav - cash) / nav
    return Result(eq=eq, trades=tr, expo=ex)


def run(p, cost_mult=1.0, seed=None):
    k = ("RUN", p["lead"], p["val"], seed)
    if k not in G:
        G[k] = trades(p["lead"], p["val"], seed=seed)
    return port(G[k], p["N"], cost_mult)


# ------------------------------------------------------------------ 統計
def matched(ev):
    """每筆的配對對照：同一天同價位進、同一天出，沒在處置（前 1～後 5 天）的股票裡 20 天漲幅、成交值最像的 5 檔平均毛報酬"""
    A, O, K, BAD = G["A"], G["O"], G["K"], G["BAD"]
    F, U = N.feats(), N.liquid(False)
    if "DMASK" not in G:
        d = np.zeros(A.shape, bool)
        for x in disposals():
            d[max(0, x[1]):x[3] + 6, x[0]] = True
        G["DMASK"] = d
    lv, out = np.log(np.maximum(F["val20"], 1)), np.full(len(ev), np.nan)
    for i, m in enumerate(ev):
        t, e, x, j = m["t"], m["e"], m["x"], m["j"]
        base = (O[e] * K[e]) if m.get("ein", "O") == "O" else A[e]
        last = (O[x] * K[x]) if m.get("xout", "C") == "O" else A[x]
        with np.errstate(invalid="ignore", divide="ignore"):
            r = last / base - 1
        pool = np.flatnonzero(U[t] & ~G["DMASK"][t] & ~BAD[e] & ~BAD[x] & np.isfinite(r) & np.isfinite(F["r20"][t]))
        if len(pool) < 30 or not np.isfinite(m["r20"]):
            continue
        z = ((F["r20"][t, pool] - m["r20"]) / 0.10) ** 2 + (lv[t, pool] - np.log(m["v"])) ** 2
        c = r[pool[np.argsort(z)[:5]]].mean()
        out[i] = -c if m["short"] else c
    return out


def st(x, e):
    """平均、依進場週分群的標準誤、95% 區間（%）"""
    x, e = np.asarray(x, float), np.asarray(e)
    k = np.isfinite(x)
    x, e = x[k], e[k]
    if len(x) < 5:
        return {"n": int(len(x))}
    wk = np.array([date.fromisoformat(G["days"][i]).isocalendar()[:2] for i in e])
    wk = wk[:, 0] * 100 + wk[:, 1]
    mu = x.mean()
    s = np.array([(x[wk == w] - mu).sum() for w in np.unique(wk)])
    W = len(s)
    se = float(np.sqrt((s ** 2).sum() * W / max(1, W - 1)) / len(x))
    return {"n": len(x), "weeks": W, "avg": mu * 100, "med": float(np.median(x)) * 100, "win": float((x > 0).mean()) * 100, "sd": float(x.std(ddof=1)) * 100,
            "se": se * 100, "t": mu / se if se else None, "lo": (mu - 1.96 * se) * 100, "hi": (mu + 1.96 * se) * 100,
            "worst": float(x.min()) * 100, "best": float(x.max()) * 100}


def diff(a, b):
    if "se" not in a or "se" not in b:
        return None
    d, se = a["avg"] - b["avg"], (a["se"] ** 2 + b["se"] ** 2) ** 0.5
    return {"diff": d, "se": se, "t": d / se, "lo": d - 1.96 * se, "hi": d + 1.96 * se}


def tag(ev, a="O", b="C"):
    for m in ev:
        m["ein"], m["xout"] = a, b
    return ev


def groups(ev, ctl):
    d = np.array([G["days"][m["e"]] for m in ev])
    old, new = np.array([m["reg"] == "old" for m in ev]), np.array([m["reg"] == "new" for m in ev])
    ag, mn = np.array([m["again"] for m in ev]), np.array([m["mins"] or 0 for m in ev])
    ln = np.array([m["len"] for m in ev])
    sel = {"舊制全部": old, "舊制 2012-2019": old & (d <= IS_END), "舊制 2020-2025": old & (d > IS_END) & (d < "2026"),
           "舊制 2023-2026/8": old & (d >= "2023"), "舊制 2026/1-8": old & (d >= "2026"),
           "舊制 5 分鐘": old & (mn == 5), "舊制 20 分鐘": old & (mn == 20), "舊制 25-90 分鐘": old & (mn >= 25),
           "舊制 第一次": old & ~ag, "舊制 第二次以上": old & ag,
           "新制全部（2 分鐘）": new, "新制 第一次": new & ~ag, "新制 第二次以上": new & ag, "新制 5 天": new & (ln == 5), "新制 7 天": new & (ln == 7)}
    for mo in ("2026-08", "2026-09", "2026-10", "2026-11", "2026-12"):
        sel[f"新制 {mo}"] = new & np.char.startswith(d, mo) if len(d) else new
    g, e = np.array([m["gross"] for m in ev]), np.array([m["e"] for m in ev])
    c = costs.cost("stock_swing")
    return {k: {"net": st(g[s] - c, e[s]), "ex": st((g - ctl)[s], e[s])} for k, s in sel.items() if s.any()}


def profile():
    """離最後處置日 k 天的單日超額（還原收盤對收盤，扣同日股池平均），新舊制分開；另給離首日 k 天"""
    A, F, U = G["A"], N.feats(), N.liquid(False)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.vstack([np.full((1, A.shape[1]), np.nan), A[1:] / A[:-1] - 1])
    r = np.where(G["BAD"], np.nan, r)
    r = r - np.nanmean(np.where(U, r, np.nan), axis=1)[:, None]
    out = {}
    for anc in ("E", "S"):
        for reg in ("old", "new"):
            for k in range(-5, 11):
                v, e = [], []
                for j, ib, i0, i1, mins, ann, rg, ag in disposals():
                    s = (i1 if anc == "E" else i0) + k
                    if rg == reg and 0 <= s < len(A) and U[ib, j]:
                        v.append(r[s, j])
                        e.append(s)
                out[f"{anc}|{reg}|{k}"] = st(v, e)
    return out


def mech():
    """處置中的量能、跌停鎖死、振幅（流動性有沒有變好）：處置前一天在股池內的股票，處置期間每個股票日"""
    F, U = N.feats(), N.liquid(False)
    out = {}
    H, L, C, REF, VAL, BAD = (G[k] for k in ("H", "L", "C", "REF", "VAL", "BAD"))
    for nm, f in (("舊制 5 分鐘", lambda r, m: r == "old" and m == 5), ("舊制 20 分鐘", lambda r, m: r == "old" and m == 20),
                  ("舊制 2026 年 5 分鐘", lambda r, m: r == "old26" and m == 5), ("舊制 2026 年 20 分鐘", lambda r, m: r == "old26" and m == 20),
                  ("新制 2 分鐘", lambda r, m: r == "new")):
        v, rg, dn, up, ab = [], [], [], [], []
        for j, ib, i0, i1, mins, ann, reg, ag in disposals():
            rr = "old26" if ("26" in nm and "舊" in nm and reg == "old" and G["days"][i0] >= "2026") else reg
            if not f(rr, mins) or not U[ib, j]:
                continue
            for s in range(i0, i1 + 1):
                if BAD[s, j]:
                    continue
                v.append(VAL[s, j] / F["val20"][ib, j])
                rg.append((H[s, j] - L[s, j]) / REF[s, j])
                dn.append(C[s, j] <= F["ld"][s, j] + 1e-9)
                up.append(C[s, j] >= F["lu"][s, j] - 1e-9)
                ab.append(abs(C[s, j] / REF[s, j] - 1))
        if v:
            out[nm] = {"股票日": len(v), "成交值÷處置前20日均（中位）": float(np.median(v)), "日振幅%中位": float(np.median(rg)) * 100,
                       "收跌停%": float(np.mean(dn)) * 100, "收漲停%": float(np.mean(up)) * 100, "收盤漲跌幅絕對值%平均": float(np.mean(ab)) * 100}
    return out


def fills(ev):
    """1 分 K：進場日開盤價 vs 9:00～9:30 均價、vs 全日均價；出場日收盤 vs 13:00 後均價；每天有成交的分鐘數（只有有存 1 分 K 的）"""
    cache = {}

    def bars(d, c):
        ym = d[:7]
        if ym not in cache:
            p = P.DATA / "research" / "intraday_1m" / f"{ym}.json.gz"
            cache.clear()
            cache[ym] = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        x = cache[ym].get(f"{d}|{c}")
        return x[1] if x and x[1] else None

    def vw(bs):
        q = sum(b[5] for b in bs)
        return sum((1 + b[4] / 1e4) * b[5] for b in bs) / q if q else np.nan

    R = {}
    for reg in ("old", "new"):
        X = {k: [] for k in ("first", "in30", "inday", "outlast", "nmin", "gapmin")}
        n = 0
        for m in sorted((m for m in ev if m["reg"] == reg), key=lambda m: m["e"]):
            n += 1
            c = G["codes"][m["j"]]
            bs = bars(G["days"][m["e"]], c)
            if bs:
                o = 1 + bs[0][1] / 1e4
                X["first"].append(bs[0][0])
                X["in30"].append(vw([b for b in bs if b[0] <= 30]) / o - 1)
                X["inday"].append(vw(bs) / o - 1)
                X["nmin"].append(len(bs))
                X["gapmin"].append(float(np.median(np.diff([b[0] for b in bs]))) if len(bs) > 2 else np.nan)
        for m in sorted((m for m in ev if m["reg"] == reg), key=lambda m: m["x"]):
            bs = bars(G["days"][m["x"]], G["codes"][m["j"]])
            if bs:
                X["outlast"].append((1 + bs[-1][4] / 1e4) / vw([b for b in bs if b[0] >= 240] or bs) - 1)
        q = lambda k, f=np.nanmean, s=100: float(f(X[k])) * s if X[k] else None  # noqa: E731
        R[reg] = {"事件": n, "有進場日1分K": len(X["first"]), "第一筆成交分鐘中位": q("first", np.nanmedian, 1), "9:00-9:30均價比開盤貴%": q("in30"),
                  "全日均價比開盤貴%": q("inday"), "收盤比13:00後均價高%": q("outlast"), "有出場日1分K": len(X["outlast"]),
                  "一天有成交的分鐘數中位": q("nmin", np.nanmedian, 1), "成交間隔分鐘中位": q("gapmin", np.nanmedian, 1)}
    return R


def pstat(ev, start=None, end=None, NN=5, cm=1.0):
    r = port(ev, NN, cm, start, end)
    m = V.metrics(r) or {}
    t = m.get("trades") or {}
    tot = (list(r.eq.values())[-1] - 1) * 100 if r.eq else None
    return {"sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "ann": V.annual(m), "total": tot, "n": t.get("n"), "avg": t.get("avg"), "med": t.get("med"),
            "win": t.get("win"), "expo": m.get("expo"), "hold": t.get("holdAvg"), "holdMax": t.get("holdMax")}


def variants():
    f = lambda g: {"flt": g}  # noqa: E731
    L3 = ("E", 0, "C")
    V_ = [("採用：倒數第 3 天開盤買、最後處置日收盤賣", {}, "O", "C"),
          ("1 改倒數第 2 天開盤買", {"lead": 2}, "O", "C"), ("2 改倒數第 4 天開盤買", {"lead": 4}, "O", "C"),
          ("3 處置第一天開盤買、抱到最後處置日收盤", {"a": ("S", 0, "O")}, "O", "C"),
          ("4 抱到出關第一天開盤賣", {"b": ("E", 1, "O")}, "O", "O"), ("5 抱到出關第一天收盤賣", {"b": ("E", 1, "C")}, "O", "C"),
          ("6 抱到出關第三天收盤賣", {"b": ("E", 3, "C")}, "O", "C"),
          ("7 停損 −7%", {"stop": 0.07}, "O", "C"), ("8 停損 −10%", {"stop": 0.10}, "O", "C"),
          ("9 只做處置期間跌的", f(lambda m: m["rin"] <= 0), "O", "C"), ("10 只做處置期間漲的", f(lambda m: m["rin"] > 0), "O", "C"),
          ("11 只做第一次處置", f(lambda m: not m["again"]), "O", "C"), ("12 只做第二次以上處置", f(lambda m: m["again"]), "O", "C"),
          ("13 加權在 60 日線上才做", f(lambda m: m["tw"]), "O", "C"), ("14 開高 3% 以上不追", f(lambda m: m["gap"] <= 0.03), "O", "C"),
          ("15 20 日均成交 ≥ 2 億", {"val": 2e8}, "O", "C"), ("16 前 5 天沒漲的", f(lambda m: m["r5"] <= 0), "O", "C"),
          ("17 反向：出關第一天開盤放空、第三天收盤補", {"a": ("E", 1, "O"), "b": ("E", 3, "C"), "short": True}, "O", "C"),
          ("18 進場日收盤才買", {"a": ("E", -2, "C"), "b": L3}, "C", "C")]
    out = {}
    for nm, kw, a, b in V_:
        ev = tag(trades(**kw), a, b)
        c = matched(ev)
        g = groups(ev, c)
        new = [m for m in ev if m["reg"] == "new"]
        old = [m for m in ev if m["reg"] == "old"]
        out[nm] = {"舊制": g.get("舊制全部"), "舊制 2023-2026/8": g.get("舊制 2023-2026/8"), "新制": g.get("新制全部（2 分鐘）"),
                   "port_new": pstat(new, NEW), "port_old": pstat(old, None, "2026-08-07") if not DAILY else None}
        x = out[nm]
        q = lambda y, k="ex": f"{y[k].get('avg', float('nan')):+.2f}(t{(y[k].get('t') or 0):.1f},n{y[k]['n']})" if y else "-"  # noqa: E731
        print(f"{nm[:26]:28s} 舊淨 {q(x['舊制'], 'net')} 舊超額 {q(x['舊制'])} | 新淨 {q(x['新制'], 'net')} 新超額 {q(x['新制'])} 新夏普 {x['port_new']['sharpe']} DD {x['port_new']['mdd']}", flush=True)
    return out


def stress(ev, ctl):
    """新制樣本的脆弱度：滑價、拿掉最好 5 筆、集中度、容量、大盤狀態、檢定力"""
    new = [i for i, m in enumerate(ev) if m["reg"] == "new"]
    old = [i for i, m in enumerate(ev) if m["reg"] == "old"]
    g, e, c = np.array([m["gross"] for m in ev]), np.array([m["e"] for m in ev]), costs.cost("stock_swing")
    ex = g - ctl
    X = {}
    for s in (0.003, 0.006, 0.01):
        X[f"新制 進出各多付 {s:.1%}"] = st(g[new] - c - 2 * s, e[new])
    so = [i for i in new if np.isfinite(ex[i])]
    k = sorted(so, key=lambda i: -g[i])
    X["新制 拿掉最好 5 筆"] = {"net": st(g[k[5:]] - c, e[k[5:]]), "ex": st(ex[k[5:]], e[k[5:]])}
    X["新制 拿掉最差 5 筆"] = {"net": st(g[k[:-5]] - c, e[k[:-5]]), "ex": st(ex[k[:-5]], e[k[:-5]])}
    for reg, ii in (("舊制", old), ("新制", new)):
        v = np.array([G["VAL"][ev[i]["e"], ev[i]["j"]] for i in ii]) / 1e4
        X[f"{reg} 進場日成交萬元"] = {f"p{q}": float(np.nanpercentile(v, q)) for q in (10, 25, 50, 75)}
        X[f"{reg} 進場日成交÷20日均"] = float(np.nanmedian([G["VAL"][ev[i]["e"], ev[i]["j"]] / ev[i]["v"] for i in ii]))
        X[f"{reg} 鎖跌停順延"] = {"n": sum(ev[i]["why"] == "鎖住順延" for i in ii), "of": len(ii),
                              "avg": float(np.mean([g[i] for i in ii if ev[i]["why"] == "鎖住順延"] or [np.nan])) * 100}
        X[f"{reg} 虧超過 10%"] = float(np.mean(g[ii] - c <= -0.10)) * 100
        tw = np.array([G["TW"][ev[i]["x"]] / G["TW"][ev[i]["t"]] - 1 for i in ii])
        X[f"{reg} 大盤狀態"] = {nm: st(g[np.array(ii)[s]] - c, e[np.array(ii)[s]]) for nm, s in
                             (("大盤跌 >1%", tw < -0.01), ("±1%", np.abs(tw) <= 0.01), ("大盤漲 >1%", tw > 0.01)) if s.any()}
    per = {}
    for i in new:
        per.setdefault(G["codes"][ev[i]["j"]], []).append(g[i])
    X["新制 股票檔數"] = len(per)
    X["新制 同一檔最多幾筆"] = max((len(v) for v in per.values()), default=0)
    X["新制 同日最多進場"] = int(np.max(np.unique(e[new], return_counts=True)[1])) if new else 0
    a, b = st(ex[old], e[old]), st(ex[new], e[new])
    if "se" in b and "se" in a:
        mde = 2.8 * b["se"]
        X["檢定力"] = {"新制標準誤": b["se"], "80% 檢定力最小可測": mde, "舊制平均": a["avg"], "週數": b["weeks"],
                    "要測出舊制一半需要幾週": b["weeks"] * (mde / (a["avg"] / 2)) ** 2, "要測出舊制全額需要幾週": b["weeks"] * (mde / a["avg"]) ** 2}
        X["新制減舊制（超額）"] = diff(b, a)
        r23 = [i for i in old if G["days"][ev[i]["e"]] >= "2023"]
        r26 = [i for i in old if G["days"][ev[i]["e"]] >= "2026"]
        X["新制減舊制 2023-2026/8（超額）"] = diff(b, st(ex[r23], e[r23]))
        X["新制減舊制 2026/1-8（超額）"] = diff(b, st(ex[r26], e[r26]))
        X["判定"] = "有效" if b["lo"] > 0 else ("明顯變弱" if b["hi"] < a["avg"] / 2 else "樣本不足、無法判定")
    return X


def ols(y, X, e):
    """最小平方法、依進場週分群的標準誤 → (係數, 標準誤)"""
    wk = np.array([date.fromisoformat(G["days"][i]).isocalendar()[:2] for i in e])
    wk = wk[:, 0] * 100 + wk[:, 1]
    B = np.linalg.inv(X.T @ X)
    b = B @ X.T @ y
    u = y - X @ b
    M = sum(np.outer(v, v) for v in (X[wk == w].T @ u[wk == w] for w in np.unique(wk)))
    return b, np.sqrt(np.diag(B @ M @ B))


def why(ev, ctl):
    """變弱是規則還是行情？(1) 2026 逐月 (2) 控制大盤後的新制差 (3) 用舊制的「撮合分鐘」關係外推到 2 分鐘（看完第一輪結果才加）"""
    g, e = np.array([m["gross"] for m in ev]), np.array([m["e"] for m in ev])
    ex, d = g - ctl, np.array([G["days"][i] for i in e])
    new = np.array([m["reg"] == "new" for m in ev])
    tw = np.array([G["TW"][m["x"]] / G["TW"][m["t"]] - 1 for m in ev])
    mn = np.array([m["mins"] or 0 for m in ev], float)
    R = {"2026逐月": {f"{mo}{'新' if q else '舊'}": {"net": st(g[s] - costs.cost("stock_swing"), e[s]), "ex": st(ex[s], e[s])}
                    for mo in sorted({x[:7] for x in d if x >= "2026"}) for q in (0, 1)
                    for s in [np.char.startswith(d, mo) & (new == bool(q))] if s.any()}}
    ok = np.isfinite(ex) & np.isfinite(tw)
    for lab, s in (("2012起", ok), ("2023起", ok & (d >= "2023")), ("2026起", ok & (d >= "2026")), ("2026-06起", ok & (d >= "2026-06"))):
        if (s & new).sum() > 10 and (s & ~new).sum() > 10:
            b, se = ols(ex[s] * 100, np.column_stack([np.ones(s.sum()), new[s], tw[s] * 100]), e[s])
            R[f"控制大盤後新制差（{lab}）"] = {"diff": b[1], "se": se[1], "t": b[1] / se[1], "大盤每漲1%": b[2], "n": int(s.sum())}
    s = ok & ~new & np.isin(mn, (5, 20))
    if s.sum() > 200:
        x = np.log(mn[s] / 2)
        b, se = ols(ex[s] * 100, np.column_stack([np.ones(s.sum()), x]), e[s])
        R["舊制外推到 2 分鐘"] = {"預測超額%": b[0], "se": se[0], "每 ln(分鐘) 斜率": b[1], "斜率t": b[1] / se[1]}
    return R


def fall_check():
    """候選「只做處置期間跌的」的穩健性（看完第一輪結果才加，屬事後檢查）"""
    out = {}
    for nm, th, kw in (("跌 ≤ 0（候選）", 0, {}), ("跌 ≤ −3%", -0.03, {}), ("跌 ≤ −5%", -0.05, {}), ("≤ +3%", 0.03, {}), ("倒數第 2 天買", 0, {"lead": 2}),
                       ("倒數第 4 天買", 0, {"lead": 4}), ("跌 ≤ 0＋成交 ≥ 2 億", 0, {"val": 2e8}), ("跌 ≤ 0＋停損 −10%", 0, {"stop": 0.10})):
        ev = tag(trades(flt=lambda m, th=th: m["rin"] <= th, **kw))
        c = matched(ev)
        g = groups(ev, c)
        new = [m for m in ev if m["reg"] == "new"]
        out[nm] = {k: g.get(a) for k, a in (("舊制", "舊制全部"), ("舊制 2023-2026/8", "舊制 2023-2026/8"), ("新制", "新制全部（2 分鐘）"))}
        out[nm]["port_new"] = pstat(new, NEW)
        if nm.endswith("（候選）"):
            G["FALL"] = port(new, 5, 1.0, NEW)
            i = [k for k, m in enumerate(ev) if m["reg"] == "new"]
            y, e = np.array([ev[k]["gross"] for k in i]), np.array([ev[k]["e"] for k in i])
            x = y - c[i]
            o = np.argsort(-y)[5:]
            cc = costs.cost("stock_swing")
            out["候選細節"] = {"逐月": {mo: v for mo, v in ((k, g.get(f"新制 {k}")) for k in ("2026-08", "2026-09", "2026-10", "2026-11", "2026-12")) if v},
                           "拿掉最好5筆": {"net": st(y[o] - cc, e[o]), "ex": st(x[o], e[o])}, "進出各多付0.3%": st(y - cc - 0.006, e), "進出各多付0.6%": st(y - cc - 0.012, e),
                           "10格": pstat(new, NEW, NN=10), "3格": pstat(new, NEW, NN=3), "成本加倍": pstat(new, NEW, cm=2.0),
                           "鎖跌停順延": sum(m["why"] == "鎖住順延" for m in new), "進場日成交萬元p10_p50": [float(np.percentile([G["VAL"][m["e"], m["j"]] / 1e4 for m in new], q)) for q in (10, 50)]}
            if not DAILY:
                old = [m for m in ev if m["reg"] == "old"]
                out["候選細節"]["舊制組合"] = pstat(old, None, "2026-08-07")
                out["候選細節"]["全期組合"] = pstat(ev)
    return out


def new_csv(res, name):
    names = report._names()
    p = P.DATA / "research" / "reports" / name
    with open(p, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["代號", "名稱", "方向", "進場日", "出場日", "持有交易日", "撮合分鐘", "處置開始到進場前漲跌%", "報酬%（扣成本）", "出場原因"])
        for t in res.trades:
            w.writerow([t["code"], names.get(t["code"], ""), t["side"], t["in"], t["out"], t["hold"], t["mins"], round(t["rin"] * 100, 2), round(t["ret"] * 100, 2), t["why"]])


def chart(R, res_new):
    plt = report.plt_setup()
    if plt is None:
        return
    BL, GY, OR = "#1f6feb", "#8b949e", "#d29922"
    fig, ax = plt.subplots(3, 1, figsize=(10, 12.5))
    ks = ["舊制 2012-2019", "舊制 2020-2025", "舊制 2026/1-8", "舊制 5 分鐘", "舊制 20 分鐘", "新制全部（2 分鐘）", "新制 第一次", "新制 第二次以上"]
    ks = [k for k in ks if "se" in R["groups"].get(k, {}).get("ex", {})]
    y = [R["groups"][k]["ex"]["avg"] for k in ks]
    er = [1.96 * R["groups"][k]["ex"]["se"] for k in ks]
    ax[0].bar(range(len(ks)), y, yerr=er, capsize=4, color=[BL if k.startswith("新") else GY for k in ks])
    ax[0].set_xticks(range(len(ks)), [f"{k}\n{R['groups'][k]['ex']['n']} 筆" for k in ks], fontsize=8)
    ax[0].set_title("每筆超額報酬 %（減掉條件相近、沒被處置的股票；線段＝95% 區間）")
    pf = R["profile"]
    for reg, c, dx, lb in (("old", GY, -0.2, "舊制（5／20 分鐘）"), ("new", BL, 0.2, "新制（2 分鐘）")):
        kk = [k for k in range(-4, 11) if "avg" in pf[f"E|{reg}|{k}"]]
        ax[1].bar([k + dx for k in kk], [pf[f"E|{reg}|{k}"]["avg"] for k in kk], 0.4, color=c, label=lb)
    ax[1].axvspan(-2.5, 0.5, color=OR, alpha=0.15)
    ax[1].set_xticks(range(-4, 11))
    ax[1].set_xlabel("離最後處置日幾個交易日（0＝最後處置日、1＝出關第一天；底色＝持有期間）")
    ax[1].set_title("每天的超額報酬 %（扣同日股池平均）")
    ax[1].legend(fontsize=9)
    ds = sorted(res_new.eq)
    X = [date.fromisoformat(d) for d in ds]
    ax[2].plot(X, [(res_new.eq[d] - 1) * 100 for d in ds], color=BL, label="策略（新制期間，5 格）")
    if "FALL" in G:
        ax[2].plot(X, [(G["FALL"].eq[d] - 1) * 100 for d in ds], color="#1a7f37", label="只做處置中下跌的（事後挑的候選）")
    tw = {d: v for d, v in zip(G["days"], G["TW"])}
    ax[2].plot(X, [(tw[d] / tw[ds[0]] - 1) * 100 for d in ds], color=GY, label="加權指數（不含息）")
    try:
        z = {r[0]: r[6] for r in json.loads((P.DATA / "research" / "yahoo" / "0050.TW.json").read_text(encoding="utf-8"))["d"] if len(r) > 6 and r[6]}
        zz = [z.get(d) for d in ds]
        if zz[0] and sum(v is not None for v in zz) > 0.9 * len(zz):
            ax[2].plot(X, [np.nan if v is None else (v / zz[0] - 1) * 100 for v in zz], color=OR, label="0050 含息")
    except (OSError, ValueError, KeyError, IndexError):
        pass
    ax[2].set_title("新制期間累計報酬 %（扣成本）")
    ax[2].legend(fontsize=9)
    for q in ax:
        q.axhline(0, color="#57606a", lw=0.8)
        q.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    (report.DOCS / "img").mkdir(parents=True, exist_ok=True)
    fig.savefig(report.DOCS / "img" / "sw_disprule_new.png", dpi=110)
    plt.close(fig)


def cases(res):
    nm = report._names()
    tr = sorted(res.trades, key=lambda x: x["ret"])
    if len(tr) < 8:
        return []
    f = lambda x: f"{x['in']}～{x['out']} {x['code']} {nm.get(x['code'], '')} {x['ret'] * 100:+.2f}%（{x['why']}）"  # noqa: E731
    return ["新制最好：" + f(x) for x in tr[-3:][::-1]] + ["新制中間：" + f(tr[len(tr) // 2])] + ["新制最差：" + f(x) for x in tr[:3]]


def main():
    OUTD.mkdir(parents=True, exist_ok=True)
    reg = {}
    for x in disposals():
        reg[x[6]] = reg.get(x[6], 0) + 1
    print("處置筆數", reg, G["days"][0], G["days"][-1], flush=True)
    ev = tag(trades())
    ctl = matched(ev)
    R = {"asOf": G["days"][-1], "source": "daily" if DAILY else "yahoo", "disposals": reg, "groups": groups(ev, ctl), "stress": stress(ev, ctl),
         "mech": mech(), "fills": fills(ev), "profile": profile()}
    for k, v in R["groups"].items():
        n, x = v["net"], v["ex"]
        if "avg" in n:
            print(f"{k:20s} n {n['n']:5d} 淨 {n['avg']:+.2f}% 中位 {n['med']:+.2f} 勝 {n['win']:.0f}% t {n['t']:.1f} | 超額 {x.get('avg', np.nan):+.2f}% [{x.get('lo', np.nan):+.2f},{x.get('hi', np.nan):+.2f}] t {x.get('t') or 0:.1f}", flush=True)
    for k in ("stress", "mech", "fills"):
        for a, b in R[k].items():
            print(k, a, json.dumps(b, ensure_ascii=False, default=lambda z: round(float(z), 3)), flush=True)
    for anc in "ES":
        for rg in ("old", "new"):
            print("profile", anc, rg, " ".join(f"{k}:{R['profile'][f'{anc}|{rg}|{k}'].get('avg', np.nan):+.2f}(t{R['profile'][f'{anc}|{rg}|{k}'].get('t') or 0:.1f})" for k in range(-5, 11)))
    R["variants"] = variants()
    R["why"], R["fall"] = why(ev, ctl), fall_check()
    for k, v in {**R["why"], **R["fall"]}.items():
        print("加測", k, json.dumps(v, ensure_ascii=False, default=lambda z: round(float(z), 3)), flush=True)
    new = [m for m in ev if m["reg"] == "new"]
    rn = port(new, 5, 1.0, NEW)
    R["port"] = {"新制": pstat(new, NEW), "新制成本加倍": pstat(new, NEW, cm=2.0), "新制 10 格": pstat(new, NEW, NN=10), "新制 3 格": pstat(new, NEW, NN=3)}
    if not DAILY:
        old = [m for m in ev if m["reg"] == "old"]
        R["port"]["舊制"] = pstat(old, None, "2026-08-07")
        R["port"]["舊制 2023-2026/8"] = pstat(old, "2023-01-01", "2026-08-07")
    ds = sorted(rn.eq)
    twr = {d: v for d, v in zip(G["days"], G["TW"])}
    R["port"]["加權同期%"] = (twr[ds[-1]] / twr[ds[0]] - 1) * 100
    for k, v in R["port"].items():
        print("port", k, v)
    R["cases"] = cases(rn)
    R["trades_new"] = rn.trades
    (OUTD / ("daily.json" if DAILY else "result.json")).write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    if DAILY:
        return
    new_csv(rn, "sw_disprule_new_trades.csv")
    chart(R, rn)
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=True)
    ok = R["stress"].get("判定") == "有效"
    x = R["groups"]["新制全部（2 分鐘）"]["ex"]
    out["gate"]["checks"].append({"name": "新制（2026-08-10 起）仍有效", "ok": ok,
                                  "detail": f"超額 {x['avg']:+.2f}%，95% 區間 {x['lo']:+.2f}%～{x['hi']:+.2f}%（{x['n']} 筆、{x['weeks']} 週）→ {R['stress'].get('判定')}"})
    out["gate"]["pass" if ok else "fail"] += 1
    if not ok and out["gate"]["verdict"] == "可用":
        out["gate"]["verdict"] = "小量試行"
    tx = json.loads(TEXTS.read_text(encoding="utf-8")) if TEXTS.exists() else {}
    fm = lambda y: f"每筆 {y['net']['avg']:+.2f}%、超額 {y['ex'].get('avg', float('nan')):+.2f}%（t {y['ex'].get('t') or 0:.1f}、{y['net']['n']} 筆）" if y and "avg" in y["net"] else "樣本不到 5 筆"  # noqa: E731
    opt = [(k.split(" ", 1)[-1] if k[0].isdigit() else k, f"新制 {fm(v['新制'])}，夏普 {v['port_new']['sharpe'] or 0:.2f}、回撤 {v['port_new']['mdd'] or 0:.1f}%；舊制 {fm(v['舊制'])}，夏普 {v['port_old']['sharpe'] or 0:.2f}、回撤 {v['port_old']['mdd'] or 0:.1f}%")
           for k, v in R["variants"].items()]
    md = report.build(out, conclusion=tx.get("conclusion", "@@結論@@"), optimizations=opt, application=tx.get("app", "@@應用@@"),
                      cases=R["cases"], data_check=N.data_check_px() + tx.get("data_check", ""),
                      survivorship="Yahoo 只有現在還掛牌的股票；新制期間另用官方日線（含之後下市的）核對", live_check="沒有實盤")
    md += "\n" + tx.get("extra_md", "@@攻防@@") + "\n"
    print(report.save(out, md))
    print(out["gate"]["verdict"], [(c["name"], c["ok"], c["detail"]) for c in out["gate"]["checks"]])


if __name__ == "__main__":
    main()
