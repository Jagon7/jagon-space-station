#!/usr/bin/env python3
"""
每日深度研究 2026-12-24：連續漲停（≥ 2 天）打開之後做多，兩個做法各跑一次八步驗證
  sw_luopen：加權在季線上，打開隔天開盤買、抱 10 天（波段）
  dt_luopen：打開那天收黑或平，隔天開盤買、收盤賣（當沖）

現象掃描（scripts/research_phenomena.py lock_dn_open lock_up_open，各 1,302 格）：
  事前假設「漲停打開＝散戶擁擠 → 之後走弱」不成立，方向相反：打開後 10 天超額樣本內 +1.47%（t 3.7）。
  跌停打開（lock_dn_open）不加條件沒有現象，不做。
格子怎麼挑（只看樣本內 t，但掃描表同時列出樣本外，挑的時候看得到 → 樣本外不乾淨）：
  當沖類：單層最強＝隔天開→收 × 打開當天收黑或平（t 7.0）；波段類：單層最強＝10 天 × 大盤季線上（t 4.2）
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；同一天太多檔時 20 日均成交大的優先（好成交，不是看報酬挑的）；本體不設停損，停損當變體測
  sw：k 2、H 10、N 10，鄰近 k 2／3／4、H 5／10／20、N 5／10／20
  dt：k 2、body 0（收 ÷ 開 − 1 ≤ body）、top 5，鄰近 k 2／3／4、body 0／−2%／−4%、top 3／5／10；處置中的不做（不能當沖）
第一次跑完後的修正（規則、參數都沒改，只修資料）：
  6949 沛爾生醫 2026-08-27～09-04 停牌做股票分割，Yahoo 沒還原 → 假的 −96%；持有期間還原價單日變動超過漲跌幅 +2% 的訊號剔除，隔天停牌（量 0）的不買
看過第一次結果才加做的拆解（follow，不影響判定）：報酬是不是只來自「進場時正在處置」
用法：python scripts/research_ideas_20261224.py [sw|dt|follow]
輸出：docs/research/sw_luopen.md、dt_luopen.md、data/research/ideas/20261224_sw.json、20261224_dt.json
"""
from __future__ import annotations

import bisect
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec, report  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
b = PH.b
IS_END = "2019-12-31"
OUTD = N.P.DATA / "research" / "ideas"
SURV = "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差；連續漲停的多半是投機股，下市的比較多，做多的回測可能偏樂觀（推測，影響多大不知道）"
ECON = ("誰虧錢給你：打開那天急著獲利了結的人（鎖了幾天終於賣得掉，賣在價格還沒走完的地方）。"
        "為什麼沒被套利掉：漲停把價格卡住，消息要好幾天才反映完；打開時波動大、很多會進處置，法人不方便追。"
        "什麼情況會失效：漲跌幅放寬、處置變嚴、行情轉空時打開就是最高點；大家都知道「打開還會漲」之後。")
DATA = ["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
        "data/research/disposal_hist.json（證交所、櫃買處置公告，2012 起）"]
NOTES = ["格子用現象掃描的樣本內 t 挑單層最強的，但掃描表同時列出樣本外，挑的時候看得到 → 標樣本外不乾淨",
         "現象掃描掃了 lock_dn_open、lock_up_open 各 1,302 格（共 2,604 格，隨機約 7 格是運氣）；同時測了 sw_luopen、dt_luopen 兩個做法"]

SW = Spec(
    id="sw_luopen", name="連續漲停打開後做多（大盤季線上，抱 10 天）", kind="swing",
    idea="股票連續兩天以上鎖漲停，想買的人排不到；第一天沒有鎖住時，大家才真的能成交。直覺是「打開＝主力倒貨」，"
         "但掃描結果相反，之後還會續漲 → 加權在季線上時，打開的隔天開盤買、抱 10 個交易日收盤賣。",
    economics=ECON, hypothesis="漲停板延遲了價格反映，打開後還沒漲完，多頭時 10 天內續漲",
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="前面連續收漲停 ≥ k 天、今天沒收漲停、加權收盤在 60 日線上（收盤後知道）→ 隔天開盤買；開盤漲停買不到；太多檔時 20 日均成交大的優先",
    exit="持有 H 個交易日、收盤賣（跌停順延）", stop="本體不設停損（−7%、−10%、−15% 當變體測）",
    sizing="N 個等權格子、複利", execution="收盤後決定、隔天開盤集合競價成交",
    data=DATA, start="2012-01-02", is_end=IS_END, params={"k": 2, "H": 10, "N": 10},
    grid={"k": [2, 3, 4], "H": [5, 10, 20], "N": [5, 10, 20]}, cost="stock_swing",
    capital_note="10 格等權、每格 10%；沒有訊號時資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261224.py sw",
    oos_clean=False, notes=NOTES)

DT = Spec(
    id="dt_luopen", name="連續漲停打開收黑、隔天開盤買收盤賣（當沖多）", kind="daytrade",
    idea="連續漲停後第一天打開，而且收黑或平盤（開盤追的人當天就套牢）。隔天開盤買、收盤賣，賭前一天的倒貨是一次性的。",
    economics=ECON, hypothesis="漲停打開當天的獲利了結賣壓是一次性的，隔天盤中會回補",
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、進場日不在處置期間（處置股不能當沖）",
    entry="前面連續收漲停 ≥ k 天、今天沒收漲停、收 ÷ 開 − 1 ≤ body（收盤後知道）→ 隔天開盤買；開盤漲停買不到；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤賣（收跌停賣不掉 → 隔天開盤）", stop="本體不設停損（開盤 −3%、−5% 當變體測）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天收盤後決定、開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=DATA, start="2014-01-06", is_end=IS_END, params={"k": 2, "body": 0.0, "top": 5},
    grid={"k": [2, 3, 4], "body": [0.0, -0.02, -0.04], "top": [3, 5, 10]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；沒有訊號的日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261224.py dt",
    oos_clean=False, notes=NOTES)


# ------------------------------------------------------------------ 訊號
def in_disposal() -> np.ndarray:
    """D[t,j]＝第 t 天在處置中，而且 t−1 天（含）以前已經公布（開盤前就知道）"""
    if "INDISP" in G:
        return G["INDISP"]
    days, ci = G["days"], {c: j for j, c in enumerate(G["codes"])}
    D = np.zeros(G["C"].shape, bool)
    for mk, c, ann, a, z, *_ in json.loads((N.P.DATA / "research" / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]:
        j = ci.get(c)
        i0, i1 = bisect.bisect_left(days, a), bisect.bisect_right(days, z) - 1
        if j is None or i0 < 1 or i1 < i0:
            continue
        D[i0:i1 + 1, j] = True
    G["INDISP"] = D
    return D


def next_disposal() -> np.ndarray:
    """第 t 天的訊號，進場日 t+1 在處置中（t 當晚已公布）"""
    D = in_disposal()
    return np.vstack([D[1:], np.zeros((1, D.shape[1]), bool)])


def opened(k: int) -> np.ndarray:
    p, op = PH._limit_chain(True)
    return op & (p >= k) & N.liquid(False)


def clean(H: int) -> np.ndarray:
    """資料錯誤過濾：第 t+1 天有成交（停牌日 Yahoo 會補價、量 0），而且 t+1～t+H+3 還原價沒有超過漲跌幅 +2% 的跳動（分割、減資沒還原）"""
    k = ("CLEAN", H)
    if k in G:
        return G[k]
    A, V_ = G["A"], G["V"]
    with np.errstate(invalid="ignore", divide="ignore"):
        jump = np.vstack([np.zeros((1, A.shape[1]), bool), b(np.abs(A[1:] / A[:-1] - 1) > G["LIM"][1:] + 0.02)])
    bad = np.zeros(A.shape, bool)
    for q in range(1, H + 4):
        bad[:-q] |= jump[q:]
    trade = np.vstack([b(V_[1:] > 0), np.ones((1, A.shape[1]), bool)])
    G[k] = ~bad & trade
    return G[k]


def masks(name: str) -> np.ndarray:
    F, O, C = N.feats(), G["O"], G["C"]
    one = np.ones(C.shape, bool)
    p = PH._limit_chain(True)[0]
    with np.errstate(invalid="ignore", divide="ignore"):
        ngap = np.vstack([O[1:] / G["REF"][1:] - 1, np.full((1, C.shape[1]), np.nan)])
        x = {"up": (G["TW"] > F["tw_ma60"])[:, None] & one, "down": (G["TW"] <= F["tw_ma60"])[:, None] & one,
             "black": C <= O, "red": C > O, "gap3": ngap <= 0.03, "gapdn": ngap <= 0, "vol3": G["V"] >= 3 * F["v20p"], "vollow": G["V"] < 3 * F["v20p"],
             "r20": F["r20"] > 0, "nodisp": ~next_disposal(), "disp": next_disposal(), "chain2": p == 2, "chain3": p >= 3,
             "val10": F["val20"] >= 1e9, "val2_10": (F["val20"] >= 2e8) & (F["val20"] < 1e9), "val2": F["val20"] < 2e8}[name]
    return b(x)


def score(kind="val"):
    return np.nan_to_num(N.feats()["val20"] if kind == "val" else -N.feats()["val20"] if kind == "small"
                         else PH._limit_chain(True)[0] * 1e6 + np.nan_to_num(N.feats()["r5"]), nan=0.0)


def run_sw(p, cost_mult=1.0, seed=None, flt=("up",), stop=None, rank="val", entry="open"):
    S = opened(p["k"]) & clean(p["H"])
    for f in flt:
        S = S & masks(f)
    return N.sw_sim(S, score(rank), H=p["H"], N=p["N"], cost_mult=cost_mult, start=SW.start, seed=seed, stop=stop, entry=entry)


def run_dt(p, cost_mult=1.0, seed=None, flt=("nodisp",), stop=None, body=True):
    O, C = G["O"], G["C"]
    S = opened(p["k"]) & clean(1)
    if body:
        with np.errstate(invalid="ignore", divide="ignore"):
            S = S & b(C / O - 1 <= p["body"])
    for f in flt:
        S = S & masks(f)
    return N.dt_sim(N.prev(S), N.prev(score()), "long", cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)


# ------------------------------------------------------------------ 事件層級的檢查（不經過資金格子）
def cl_t(keys, x):
    """同一群先平均再算 t"""
    g = defaultdict(list)
    for k, v in zip(keys, x):
        g[k].append(v)
    m = np.array([np.mean(v) for v in g.values()])
    return float(m.mean() / (m.std(ddof=1) / len(m) ** 0.5)) if len(m) > 5 and m.std() > 0 else None


def stat(t, x):
    x = np.asarray(x, float)
    ok = np.isfinite(x)
    t, x = np.asarray(t)[ok], x[ok]
    d = np.array(G["days"])[t]
    out = {}
    for nm, s in (("IS", d <= IS_END), ("OOS", d > IS_END)):
        y = x[s] * 100
        if len(y) < 10:
            out[nm] = None
            continue
        out[nm] = {"n": len(y), "avg": float(y.mean()), "med": float(np.median(y)), "win": float((y > 0).mean() * 100),
                   "t日": cl_t(d[s], y), "t月": cl_t([a[:7] for a in d[s]], y)}
    return out


def matched(t, j, h, among=None) -> np.ndarray:
    """配對對照：同一天、近 5 天沒有連續漲停過、20 天漲幅和成交值最像的 5 檔（among：限定從哪些股票挑）的平均毛報酬"""
    A, O, K, BAD, F, U = G["A"], G["O"], G["K"], G["BAD"], N.feats(), N.liquid(False)
    p = PH._limit_chain(True)[0]
    recent = np.zeros(A.shape, bool)
    for q in range(6):
        recent[q:] |= (p[:len(p) - q] >= 2)
    lv, r20 = np.log(np.maximum(np.nan_to_num(F["val20"], nan=1), 1)), F["r20"]
    ctl = np.full(len(t), np.nan)
    need = 30 if among is None else 3
    for tt in np.unique(t):
        with np.errstate(invalid="ignore", divide="ignore"):
            r = A[tt + h] / (O[tt + 1] * K[tt + 1]) - 1
        ok = U[tt] & ~recent[tt] & ~BAD[tt + 1] & clean(h)[tt] & np.isfinite(r) & np.isfinite(r20[tt])
        pool = np.flatnonzero(ok if among is None else ok & among[tt])
        if len(pool) < need:
            continue
        for i in np.flatnonzero(t == tt):
            if np.isfinite(r20[tt, j[i]]):
                z = ((r20[tt, pool] - r20[tt, j[i]]) / 0.10) ** 2 + (lv[tt, pool] - lv[tt, j[i]]) ** 2
                ctl[i] = r[pool[np.argsort(z)[:5]]].mean()
    return ctl


def event_checks(kind: str) -> dict:
    O, H, L, C, A, K, VAL, BAD = (G[k] for k in ("O", "H", "L", "C", "A", "K", "VAL", "BAD"))
    F, U = N.feats(), N.liquid(False)
    T = len(A)
    h = 10 if kind == "sw" else 1
    S = opened(2) & masks("up" if kind == "sw" else "black")
    raw = S.copy()
    S = S & clean(h)
    if kind == "dt":
        S = S & masks("nodisp")
        S[:bisect.bisect_left(G["days"], DT.start)] = False
    t, j = np.nonzero(S)
    k = t + h < T
    t, j = t[k], j[k]
    with np.errstate(invalid="ignore"):
        lu_open = b(O[t + 1, j] >= F["lu"][t + 1, j] - 1e-9)
        ok = ~BAD[t + 1, j] & ~lu_open
    names = report._names()
    X = {"因資料錯誤或隔天停牌剔除": [f"{G['days'][a]} {G['codes'][c]} {names.get(G['codes'][c], '')}" for a, c in zip(*np.nonzero(raw & ~clean(h)))],
         "事件數": int(len(t)), "隔天開盤漲停買不到": int(lu_open.sum()), "壞價": int(BAD[t + 1, j].sum())}
    adj = lambda P, dt: P[t + dt, j] * K[t + dt, j]  # noqa: E731
    allr = adj(C, h) / adj(O, 1) - 1
    X["買不到的那些（開盤漲停）毛報酬"] = stat(t[lu_open], allr[lu_open])
    t, j = t[ok], j[ok]
    base = adj(C, h) / adj(O, 1) - 1
    X["買得到的毛報酬"] = stat(t, base)
    typ = (H + L + C) / 3
    X["兩邊都用當天均價" if kind == "sw" else "進場用當天均價"] = stat(t, (adj(typ, h) if kind == "sw" else adj(C, 1)) / adj(typ, 1) - 1)
    ctl = matched(t, j, h)
    X["配對對照（同日、20 天漲幅和成交值最像的 5 檔）"] = stat(t, ctl)
    X["減掉配對對照後"] = stat(t, base - ctl)
    for lab, m in (("進場日在處置中", "disp"), ("進場日不在處置中", "nodisp"), ("連鎖剛好 2 天", "chain2"), ("連鎖 ≥ 3 天", "chain3"),
                   ("成交值 ≥ 10 億", "val10"), ("成交值 2～10 億", "val2_10"), ("成交值 < 2 億", "val2"), ("隔天開低或平", "gapdn")):
        s = masks(m)[t, j]
        X["分組：" + lab] = stat(t[s], base[s])
    d = np.array(G["days"])[t]
    X["逐年毛報酬"] = {y: {"n": int(np.char.startswith(d, y).sum()), "avg": float(np.nanmean(base[np.char.startswith(d, y)])) * 100}
                  for y in sorted({x[:4] for x in d})}
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (5, 10, 25, 50, 75)}  # noqa: E731
    X["進場日成交金額（萬元）"] = {"全部": q(VAL[t + 1, j]), "2023 起": q(VAL[t + 1, j][d >= "2023"])}
    return X


def industries() -> dict:
    z = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    out = {}
    for v in z.values():
        for lf in v["leaves"].values():
            for c in lf["codes"]:
                out.setdefault(c, v["name"])
    return out


def trade_checks(res, H) -> dict:
    """組合實際成交的逐筆檢查：大盤狀態、順延、集中度"""
    tr, di, tw = res.trades, G["di"], G["TW"]
    if not tr:
        return {}
    r = np.array([x["ret"] for x in tr]) * 100
    m = np.array([(tw[di[x["out"]]] / tw[di[x["in"]] - 1] - 1) for x in tr]) * 100
    X = {"大盤狀態（持有期間加權漲跌）": {lab: {"n": int(s.sum()), "avg": float(r[s].mean()) if s.any() else None} for lab, s in
         (("跌 > 3%", m < -3), ("跌 1～3%", (m >= -3) & (m < -1)), ("±1%", np.abs(m) <= 1), ("漲 1～3%", (m > 1) & (m <= 3)), ("漲 > 3%", m > 3))}}
    beta = float(np.cov(r, m)[0, 1] / m.var(ddof=1))
    X["對大盤 beta"] = beta
    X["扣掉大盤後每筆%"] = float((r - beta * m).mean())
    late = np.array([x["hold"] > H or "賣不掉" in x["why"] for x in tr])
    X["跌停賣不掉順延"] = {"n": int(late.sum()), "avg": float(r[late].mean()) if late.any() else None}
    X["單筆虧超過 10%"] = int((r <= -10).sum())
    s = np.sort(r)
    X["拿掉最好 5% 後每筆%"] = float(s[:-max(1, len(s) // 20)].mean())
    ind = industries()
    day = defaultdict(list)
    for x in tr:
        for u in range(di[x["in"]], di[x["out"]] + 1):
            day[u].append(ind.get(x["code"], "不知道"))
    full = [Counter(v).most_common(1)[0] + (len(v),) for v in day.values() if len(v) >= 5]
    if full:
        X["集中度（同時 ≥ 5 檔的日子）"] = {"天數": len(full), "最大產業平均占比%": float(np.mean([c / n for _, c, n in full]) * 100),
                               "超過一半的日子%": float(np.mean([c / n > 0.5 for _, c, n in full]) * 100)}
    X["產業筆數前 5"] = Counter(ind.get(x["code"], "不知道") for x in tr).most_common(5)
    if res.expo:
        e = np.array(list(res.expo.values()))
        X["資金使用率"] = {"平均%": float(e.mean() * 100), "滿倉日%": float((e > 0.9).mean() * 100), "空手日%": float((e == 0).mean() * 100)}
    return X


def stop_stat(res) -> str:
    st = [x for x in res.trades if x["why"].startswith("停損")]
    g = [x for x in st if "跳空" in x["why"]]
    f = lambda v: f"{np.mean([x['ret'] for x in v]) * 100:+.2f}%" if v else "—"  # noqa: E731
    return f"停損 {len(st)} 筆平均 {f(st)}，其中跳空穿過 {len(g)} 筆平均 {f(g)}"


def cases(res) -> list:
    nm = report._names()
    tr = sorted(res.trades, key=lambda x: x["ret"])
    f = lambda x: f"{x['in']}～{x['out']} {x['code']} {nm.get(x['code'], '')} {x['ret'] * 100:+.2f}%（{x['why']}）"  # noqa: E731
    m = len(tr) // 2
    return (["最好：" + f(x) for x in tr[-3:][::-1]] + ["中間：" + f(x) for x in tr[m - 1:m + 1]] + ["最差：" + f(x) for x in tr[:3]]
            + ["最近：" + f(x) for x in sorted(res.trades, key=lambda x: x["in"])[-6:]])


VAR = {
    "sw": [("不看大盤（拿掉季線條件）", {"flt": ()}), ("反過來：加權在季線下", {"flt": ("down",)}),
           ("停損 −7%", {"stop": 0.07}), ("停損 −10%", {"stop": 0.10}), ("停損 −15%", {"stop": 0.15}),
           ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.00471}), ("開盤高於參考價 3% 以上不追", {"flt": ("up", "gap3")}),
           ("打開當天收盤就買（要收盤前判斷）", {"entry": "close"}), ("只做打開當天收黑或平", {"flt": ("up", "black")}),
           ("只做打開當天收紅", {"flt": ("up", "red")}), ("只做打開當天量 ≥ 3 倍均量", {"flt": ("up", "vol3")}),
           ("只做進場日不在處置中", {"flt": ("up", "nodisp")}), ("只做 20 日均成交 ≥ 10 億", {"flt": ("up", "val10")}),
           ("改成連鎖天數長的優先", {"rank": "chain"}), ("改成成交值小的優先", {"rank": "small"})],
    "dt": [("不看打開當天紅黑", {"body": False}), ("反過來：打開當天收紅", {"body": False, "flt": ("nodisp", "red")}),
           ("停損：開盤價 −3%", {"stop": ("open", 0.03)}), ("停損：開盤價 −5%", {"stop": ("open", 0.05)}),
           ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("開盤高於參考價 3% 以上不追", {"flt": ("nodisp", "gap3")}),
           ("只做開低或平", {"flt": ("nodisp", "gapdn")}), ("只在加權季線上做", {"flt": ("nodisp", "up")}), ("只在加權季線下做", {"flt": ("nodisp", "down")}),
           ("只做打開當天量 ≥ 3 倍均量", {"flt": ("nodisp", "vol3")}), ("只做量 < 3 倍均量", {"flt": ("nodisp", "vollow")}),
           ("只做 20 日均成交 ≥ 10 億", {"flt": ("nodisp", "val10")}), ("處置中的也算（實際做不到，只當對照）", {"flt": ()})],
}


def follow():
    """看過第一次結果才加做：拆「進場時正在處置」和「不在處置中」（事後分析，只用來解釋，不改判定）"""
    A, O, K, C, BAD, F = G["A"], G["O"], G["K"], G["C"], G["BAD"], N.feats()
    h, days, X = 10, np.array(G["days"]), {}
    nd = next_disposal()
    S = opened(2) & masks("up") & clean(h)
    t, j = np.nonzero(S)
    k = t + h < len(A)
    t, j = t[k], j[k]
    with np.errstate(invalid="ignore"):
        k = ~BAD[t + 1, j] & ~b(O[t + 1, j] >= F["lu"][t + 1, j] - 1e-9)
    t, j = t[k], j[k]
    r = A[t + h, j] / (O[t + 1, j] * K[t + 1, j]) - 1
    diff = r - matched(t, j, h)
    dis = nd[t, j]
    c3 = masks("chain3")[t, j]
    X["進場日在處置中占比"] = {"IS": float(dis[days[t] <= IS_END].mean()), "OOS": float(dis[days[t] > IS_END].mean()),
                       "連鎖 2 天": float(dis[~c3].mean()), "連鎖 ≥ 3 天": float(dis[c3].mean())}
    for lab, m in (("處置中", dis), ("不在處置中", ~dis), ("不在處置中 × 連鎖 2 天", ~dis & ~c3), ("不在處置中 × 連鎖 ≥ 3 天", ~dis & c3)):
        X[f"減掉配對後：{lab}"] = stat(t[m], diff[m])
    # 處置中的：跟同一天其他也在處置、但近 5 天沒連續漲停的股票比 → 「漲停打開」本身有沒有多出來的報酬
    dd = r[dis] - matched(t[dis], j[dis], h, among=nd)
    X["處置中：減掉同日其他處置股"] = stat(t[dis], dd)
    new = days[t] >= "2026-08-10"
    X["處置新制（2026-08-10 起）處置中 n、毛報酬%"] = [int((dis & new).sum()), float(r[dis & new].mean() * 100) if (dis & new).any() else None]
    # 不在處置中的，抱到第 10 天之間有沒有「之後才被處置」
    D = in_disposal()
    later = np.array([D[a + 1:a + h + 1, c].any() for a, c in zip(t, j)]) & ~dis
    X["進場時沒處置、持有中才被處置"] = stat(t[later], r[later])
    X["從頭到尾都沒處置"] = stat(t[~later & ~dis], r[~later & ~dis])
    p, res = SW.params, {}
    for label, q, kw in (("只做進場日在處置中", p, {"flt": ("up", "disp")}), ("不在處置中、連鎖 ≥ 3 天", {**p, "k": 3}, {"flt": ("up", "nodisp")}),
                         ("不在處置中、連鎖長的優先", p, {"flt": ("up", "nodisp"), "rank": "chain"}),
                         ("不在處置中、成交值小的優先", p, {"flt": ("up", "nodisp"), "rank": "small"})):
        x = run_sw(q, **kw)
        m = N.quick(x, label)
        w = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": w.get("n"), "avg": w.get("avg"), "win": w.get("win"),
                      "is": (V.metrics(x, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(x, "2020-01-01") or {}).get("sharpe")}
    # 出場日成交值、和處置股出關策略的重疊
    X["sw_luopen 和 sw_dispexit 同日同檔持有的比例"] = None
    fp = N.P.DATA / "research" / "reports" / "sw_dispexit_trades.csv"
    if fp.exists():
        import csv
        hold = defaultdict(set)
        for row in list(csv.reader(open(fp, encoding="utf-8-sig")))[1:]:
            if row[3] not in G["di"]:
                continue
            for u in range(G["di"][row[3]], G["di"].get(row[4], G["di"][row[3]]) + 1):
                hold[row[0]].add(u)
        tr = run_sw(p).trades
        X["sw_luopen 和 sw_dispexit 同日同檔持有的比例"] = float(np.mean([any(u in hold[x["code"]] for u in range(G["di"][x["in"]], G["di"][x["out"]] + 1)) for x in tr]))
    for a, v in X.items():
        print(a, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    (OUTD / "20261224_follow.json").write_text(json.dumps({"checks": X, "variants": res}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def go(kind: str):
    spec, run = (SW, run_sw) if kind == "sw" else (DT, run_dt)
    p = spec.params
    X = event_checks(kind)
    res = {}
    for label, kw in VAR[kind]:
        r = run(p, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = stop_stat(r)
    base = run(p)
    X["組合逐筆"] = trade_checks(base, p.get("H", 1))
    cs = cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / f"20261224_{kind}.json").write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "@@結論@@", "opt": [("、".join(f"{k} {'／'.join(map(str, v))}" for k, v in spec.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "@@應用@@", "cases": cs, "extra_md": "@@攻防@@"}
    N.main_for(spec, run, texts, N.data_check_px, SURV)


if __name__ == "__main__":
    for k in [a for a in sys.argv[1:] if a in ("sw", "dt", "follow")] or ["sw", "dt", "follow"]:
        follow() if k == "follow" else go(k)
