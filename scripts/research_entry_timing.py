#!/usr/bin/env python3
"""
做多波段的進出場時點：訊號日收盤買／隔天開盤買／隔天收盤買 × 收盤賣／早盤賣（2026-12-23 使用者要求；只研究，不改上線設定）

使用者的原則：「台股常態開高走低 → 買盡量買收盤、賣盡量賣早盤，除非很強勢要追價才提早買」
看結果前寫死：
  1 先用全市場資料確認「開高走低」：隔夜（昨收→今開）和日內（今開→今收）分開算，依日期聚合算 t
  2 每個策略用同一批訊號、同一段期間，只換成交時點；主要比較＝現行 vs「隔天收盤買＋到期隔天開盤賣」（晚上推名單也做得到）
     訊號日收盤買分兩種：「偷看版」用收盤後才有的資料（只當上限）、「13:15 版」只用 13:15 前拿得到的（價格用 1 分 K，沒有的用抽樣誤差代替；當沖比用前一天）
  3 樣本內 ≤ 2019-12-31（動能輪動沿用原研究 ≤ 2018-12-31），用樣本內選、樣本外只驗證
策略：newHigh 創新高動能、nhLowdt 大型低當沖比創 60 日新高、momo 動能輪動、theme 族群點火、volsurge 出量做多、bottom 底部訊號
  （量價齊揚 sw_climb_hybrid 已經是收盤前買、隔天開盤賣，不重做）
用法：python scripts/research_entry_timing.py calc｜charts（calc 要 yahoo_adj，只有 Actions 有）→ data/research/entry_timing/result.json、curves.json.gz、<策略>_trades.csv
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, costs  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
P = N.P
OUTD = P.DATA / "research" / "entry_timing"
DAYS = G["days"]
T, S = G["C"].shape
CI = {c: j for j, c in enumerate(G["codes"])}
IS_END = "2019-12-31"
F = N.feats()
A, O, C, K, BAD = G["A"], G["O"], G["C"], G["K"], G["BAD"]
with np.errstate(invalid="ignore"):
    OA, LA = O * K, G["L"] * K
    LU_O, LU_C = O >= F["lu"] - 1e-9, C >= F["lu"] - 1e-9       # 開盤／收盤漲停：買不到
    LD_O, LD_C = O <= F["ld"] + 1e-9, C <= F["ld"] + 1e-9       # 開盤／收盤跌停：賣不掉
with np.errstate(invalid="ignore"):
    LDP = F["ld"] * K + 1e-9                                     # 還原後的跌停價
MARKS = (0, 5, 15, 30, 60, 120, 180, 240, 254, 264)             # 09:00 起算的分鐘；254＝13:14 那根的收盤＝13:15 看到的價
RES: dict = {}
CURVES: dict = {}


def b(x):
    return np.nan_to_num(x, nan=False).astype(bool)


def lag(x, k=1):
    y = np.zeros_like(x) if x.dtype == bool else np.full_like(x, np.nan, dtype=float)
    y[k:] = x[:-k]
    return y


def tstat(vals, keys):
    """依 keys（日期或月份）聚合後的平均與 t：同一天進場的交易會一起漲跌，不能當獨立樣本"""
    g = defaultdict(list)
    for v, k in zip(vals, keys):
        if np.isfinite(v):
            g[k].append(v)
    allv = [v for x in g.values() for v in x]
    if len(g) < 5:
        return {"n": len(allv)}
    n = len(allv)
    m = float(np.mean(allv))
    s = np.array([sum(x) - m * len(x) for x in g.values()])     # 群集穩健標準誤
    se = float(np.sqrt((s ** 2).sum() * len(g) / (len(g) - 1)) / n)
    return {"n": n, "days": len(g), "avg": m * 100, "t": m / se if se > 0 else None, "pos": float(np.mean(np.array(allv) > 0) * 100)}


# ---------------- A 開高走低成不成立 ----------------
def phenomenon():
    with np.errstate(invalid="ignore", divide="ignore"):
        g, d = O / G["REF"] - 1, C / O - 1
    ok = ~BAD & np.isfinite(g) & np.isfinite(d)
    liq = N.liquid(True)
    big = b(F["val20p"] >= 1e9) & liq
    nh = lag(b(A >= F["hi60"]))
    up5 = lag(b(F["r1"] >= 0.05))
    r20 = lag(b(F["r20"] >= 0.2))
    bull = np.r_[False, b(G["TW"] > F["tw_ma60"])[:-1]][:, None]
    masks = {"全部可交易股（20 日均成交 ≥ 5000 萬）": liq, "大型股（20 日均成交 ≥ 10 億）": big, "前一天創 60 日新高": liq & nh,
             "大型股＋前一天創 60 日新高": big & nh, "前一天漲 ≥ 5%": liq & up5, "近 20 天漲 ≥ 20%": liq & r20,
             "加權在季線上": liq & bull, "加權在季線下": liq & ~bull}
    yr = np.array([x[:4] for x in DAYS])
    out = {}
    for nm, m in masks.items():
        m = m & ok
        rows = {}
        for seg, a, z in (("全期", "2012", "2100"), ("≤2019", "2012", "2020"), ("2020+", "2020", "2100"), ("2025+", "2025", "2100")):
            ix = np.flatnonzero((yr >= a) & (yr < z) & m.any(axis=1))
            if len(ix) < 60:
                continue
            mm = m[ix]
            cnt = mm.sum(1)
            dg, di = np.where(mm, g[ix], 0).sum(1) / cnt, np.where(mm, d[ix], 0).sum(1) / cnt
            gg, dd = g[ix][mm], d[ix][mm]
            tv = lambda x: float(x.mean() / x.std(ddof=1) * np.sqrt(len(x)))  # noqa: E731
            rows[seg] = {"天數": len(ix), "股日": int(mm.sum()), "隔夜%": float(dg.mean() * 100), "隔夜t": tv(dg), "日內%": float(di.mean() * 100), "日內t": tv(di),
                         "開高比例": float((gg > 0).mean() * 100), "收黑比例": float((dd < 0).mean() * 100), "收紅比例": float((dd > 0).mean() * 100),
                         "開高時收黑": float((dd[gg > 0] < 0).mean() * 100), "開高走低占全部": float(((gg > 0) & (dd < 0)).mean() * 100)}
        out[nm] = rows
    base = masks["全部可交易股（20 日均成交 ≥ 5000 萬）"] & ok
    out["逐年（全部可交易股）"] = {}
    for y in sorted(set(yr)):
        ix = np.flatnonzero((yr == y) & base.any(axis=1))
        if y >= "2012" and len(ix):
            c = base[ix].sum(1)
            out["逐年（全部可交易股）"][y] = [float((np.where(base[ix], x[ix], 0).sum(1) / c).mean() * 100) for x in (g, d)]
    # 0050：真的買賣得到的大盤（加權指數的開盤價有落後成分，不能用）
    r = json.loads((P.DATA / "research" / "yahoo" / "0050.TW.json").read_text(encoding="utf-8"))["d"]
    z = [(q[0], q[1] / p[4] - 1, q[4] / q[1] - 1) for p, q in zip(r, r[1:]) if q[0] >= "2012" and p[4] and q[1] and q[4] and q[5]]
    z = [x for x in z if abs(x[1]) < 0.105 and abs(x[2]) < 0.105]
    x = np.array([v[1:] for v in z])
    out["0050"] = {"天數": len(z), "隔夜%": float(x[:, 0].mean() * 100), "日內%": float(x[:, 1].mean() * 100),
                   "隔夜t": float(x[:, 0].mean() / x[:, 0].std() * len(x) ** .5), "日內t": float(x[:, 1].mean() / x[:, 1].std() * len(x) ** .5),
                   "開高時收黑": float((x[x[:, 0] > 0, 1] < 0).mean() * 100), "註": "隔夜沒把除息加回來，實際略高"}
    RES["開高走低"] = out


# ---------------- 1 分 K ----------------
def _m1(f):
    out = {}
    for key, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
        d, c = key.split("|")
        t, j = G["di"].get(d), CI.get(c)
        if t is None or j is None or not v or not v[1] or not np.isfinite(O[t, j]):
            continue
        B = v[1]
        o = v[0] * (1 + B[0][1] / 1e4)
        sc = O[t, j] / o if o > 0 else 0
        if not 0.2 < sc < 5 or B[-1][0] < 250:
            continue
        mi = [x[0] for x in B]
        px = []
        for m in MARKS:
            a = np.searchsorted(mi, m, "right") - 1
            px.append(v[0] * (1 + B[a][4] / 1e4) * sc if a >= 0 else np.nan)
        px[0] = O[t, j]
        if abs(px[-1] / C[t, j] - 1) < 0.06:                    # 和日線收盤差太多＝價格基準不同，不用
            out[(t, j)] = np.array(px)
    return out


def load_1m():
    fs = sorted((P.DATA / "research" / "intraday_1m").glob("*.json.gz"))
    M = {}
    with Pool(4) as pool:
        for x in pool.imap_unordered(_m1, fs):
            M.update(x)
    return M


# ---------------- 訂單、模擬器 ----------------
def order(t, j, ph, H, tx, xph, sc=0.0, w=1.0, eid=None):
    """t 天的 ph（open／close）買 j；tx 天的 xph 賣（還原價）。買不到回 None"""
    if not 0 <= t < T or BAD[t, j]:
        return None
    px = OA[t, j] if ph == "open" else A[t, j]
    if not np.isfinite(px) or (LU_O if ph == "open" else LU_C)[t, j]:
        return None
    return {"t": t, "j": j, "ph": ph, "px": px, "tx": tx, "xph": xph, "sc": sc, "w": w, "eid": eid, "H": H}


def pts(sig, score=None):
    """訊號矩陣 → [(t, j, 分數)]"""
    return [(int(t), int(j), float(score[t, j]) if score is not None else 0.0) for t, j in zip(*np.nonzero(sig))]


def sig_orders(sigs, H, entry="open", exit="close", start="2012-01-02", chase=None, rev=False, confirm=False, half=False, delay=1, cap=None, gate=None):
    """sigs＝[(t, j, 分數)]，第 t 天收盤成立。entry：open＝t+1 開盤；close＝t+1 收盤；same＝t 收盤
    到期日固定（t+H），所以不同進場時點賣在同一天；exit：close＝第 H 天收盤、open＝第 H 天開盤、next＝第 H+1 天開盤
    entry=close 時：chase＝開盤跳空 ≥ x 就開盤追；rev＝開低（≤ 0）就開盤買；confirm＝收盤 ≥ 訊號日收盤才買；cap＝收盤漲幅 > x 不買；delay＝等幾天"""
    t0 = next(i for i, d in enumerate(DAYS) if d >= start)
    out = []
    for t, j, sc in sigs:
        if t < t0 or t + 1 >= T or BAD[t, j] or (gate is not None and not gate[t]):
            continue
        tx, xph = (t + H, "close") if exit == "close" else (t + H, "open") if exit == "open" else (t + H + 1, "open")
        kw = dict(H=H, tx=tx, xph=xph, sc=sc, eid=(t, j))
        if entry == "same":
            os_ = [order(t, j, "close", **kw)]
        elif entry == "open":
            os_ = [order(t + 1, j, "open", **kw)]
        else:
            u = t + delay
            if u >= T:
                continue
            gap = OA[u, j] / A[u - 1, j] - 1
            if (chase is not None and gap >= chase) or (rev and gap <= 0):
                os_ = [order(u, j, "open", **kw)]
            elif (confirm and not A[u, j] >= A[t, j]) or (cap is not None and not A[u, j] / A[u - 1, j] - 1 <= cap):
                continue
            else:
                os_ = [order(u, j, "close", **kw)]
            if half:
                os_ = [order(u, j, "open", w=0.5, **kw), order(u, j, "close", w=0.5, **kw)]
        out += [x for x in os_ if x]
    return out


def leg(x, stop=None):
    """一筆單的路徑：[(t, 相對買價的報酬)]、出場原因；還沒到期的 done=False"""
    j, px, path = x["j"], x["px"], []
    sp = px * (1 - stop) if stop else None
    last = 0.0
    if x["ph"] == "close":
        path.append((x["t"], 0.0))
    for t in range(x["t"] + (x["ph"] == "close"), T):
        if not np.isfinite(A[t, j]) or BAD[t, j]:
            path.append((t, last))
            continue
        fresh = t == x["t"]
        if not fresh and (t > x["tx"] or (t == x["tx"] and x["xph"] == "open")) and not LD_O[t, j]:
            return path + [(t, OA[t, j] / px - 1)], "到期開盤", True
        if sp and not (LD_C[t, j] and sp <= LDP[t, j]):          # 停損價在跌停以下又鎖跌停：賣不掉
            if not fresh and OA[t, j] <= sp:
                return path + [(t, OA[t, j] / px - 1)], "停損（跳空）", True
            if LA[t, j] <= sp:
                return path + [(t, -stop)], "停損", True
        if t >= x["tx"] and x["xph"] == "close" and not LD_C[t, j]:
            return path + [(t, A[t, j] / px - 1)], "到期收盤", True
        last = A[t, j] / px - 1
        path.append((t, last))
    return path, "未到期", False


def unit(orders, cap, cost_mult=1.0, stop=None, start=None):
    """每個訊號固定 1 單位、不複利、名單全做（現行創新高動能、族群點火的總表口徑）；cap＝本金幾單位"""
    cst = costs.cost("stock_swing", cost_mult)
    pnl, ev = defaultdict(float), {}
    conc = defaultdict(float)
    for x in orders:
        path, why, done = leg(x, stop)
        prev = 0.0
        for n, (t, v) in enumerate(path):
            v2 = v - cst / 2 - (cst / 2 if done and n == len(path) - 1 else 0)
            pnl[t] += (v2 - prev) * x["w"]
            conc[t] += x["w"]
            prev = v2
        e = ev.setdefault(x["eid"], {"in": path[0][0], "out": path[-1][0], "r": 0.0, "w": 0.0, "done": True, "why": why, "js": []})
        e["r"] += prev * x["w"]
        e["w"] += x["w"]
        e["out"] = max(e["out"], path[-1][0])
        e["done"] &= done
        e["js"].append(x["j"])
    t0 = next(i for i, d in enumerate(DAYS) if d >= start) if start else min(pnl)
    tr = [{"in": DAYS[e["in"]], "out": DAYS[e["out"]], "ret": e["r"] / e["w"], "hold": e["out"] - e["in"] + 1, "code": "+".join(G["codes"][j] for j in dict.fromkeys(e["js"])),
           "why": e["why"], "eid": k} for k, e in ev.items() if e["done"]]
    tr.sort(key=lambda x: x["in"])
    r = Result(pnl={DAYS[t]: pnl.get(t, 0.0) for t in range(t0, T)}, capital=float(cap), trades=tr, expo={DAYS[t]: conc.get(t, 0) / cap for t in range(t0, T)})
    r.extra["maxConc"] = max(conc.values(), default=0)
    r.extra["open"] = [{"code": "+".join(G["codes"][j] for j in dict.fromkeys(e["js"])), "in": DAYS[e["in"]], "ret": e["r"] / e["w"]} for e in ev.values() if not e["done"]]
    return r


def port(orders, n=10, cost_mult=1.0, stop=None, start="2014-01-06", keep=None):
    """n 格等權、複利、滿了不買；同一時點分數高的先買。順序：開盤賣 → 開盤買 → 盤中停損 → 收盤賣 → 收盤買"""
    cst = costs.cost("stock_swing", cost_mult)
    by = defaultdict(list)
    for x in orders:
        if keep is None or keep[x["eid"]]:
            by[(x["t"], x["ph"])].append(x)
    t0 = next(i for i, d in enumerate(DAYS) if d >= start)
    cash, pos, eq, expo, tr = 1.0, {}, {}, {}, []

    def buy(t, ph):
        nonlocal cash
        for x in sorted(by.get((t, ph), ()), key=lambda x: -x["sc"]):
            if sum(p["w"] for p in pos.values()) + x["w"] > n + 1e-9:
                break
            if x["j"] in pos and pos[x["j"]]["eid"] != x["eid"]:
                continue
            tot = cash + sum(p["v"] for p in pos.values())
            amt = min(cash, tot / n * x["w"])
            if amt <= tot * 0.004:
                break
            cash -= amt
            if x["j"] in pos:                                    # 一半開盤、一半收盤
                p = pos[x["j"]]
                p["v"] += amt * (1 - cst / 2)
                p["amt"] += amt
                p["w"] += x["w"]
            else:
                pos[x["j"]] = {**x, "amt": amt, "v": amt * (1 - cst / 2), "last": x["px"]}

    def sell(t, j, px, why):
        nonlocal cash
        p = pos.pop(j)
        v = p["v"] * px / p["last"] * (1 - cst / 2)
        cash += v
        tr.append({"in": DAYS[p["t"]], "out": DAYS[t], "ret": float(v / p["amt"] - 1), "hold": t - p["t"] + 1, "code": G["codes"][j], "why": why, "eid": p["eid"]})

    for t in range(t0, T):
        for j in list(pos):
            p = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]) or LD_O[t, j]:
                continue
            if t > p["tx"] or (t == p["tx"] and p["xph"] == "open"):
                sell(t, j, OA[t, j], "到期開盤")
            elif stop and OA[t, j] <= p["px"] * (1 - stop):
                sell(t, j, OA[t, j], "停損（跳空）")
        buy(t, "open")
        for j in list(pos):
            p = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            if stop and LA[t, j] <= p["px"] * (1 - stop) and not (LD_C[t, j] and p["px"] * (1 - stop) <= LDP[t, j]):
                sell(t, j, p["px"] * (1 - stop), "停損")
            elif t >= p["tx"] and p["xph"] == "close" and not LD_C[t, j]:
                sell(t, j, A[t, j], "到期收盤")
            else:
                p["v"] *= A[t, j] / p["last"]
                p["last"] = A[t, j]
        buy(t, "close")
        nav = cash + sum(p["v"] for p in pos.values())
        eq[DAYS[t]], expo[DAYS[t]] = nav, 1 - cash / nav
    op = [{"code": G["codes"][j], "in": DAYS[p["t"]], "ret": float(p["v"] / p["amt"] - 1)} for j, p in pos.items()]
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op})


# ---------------- 統計 ----------------
def st(r, is_end=IS_END):
    def one(a=None, z=None):
        m = V.metrics(r, a, z) or {}
        t = m.get("trades") or {}
        return {"夏普": m.get("sharpe"), "年化": V.annual(m), "DD": m.get("mdd"), "回撤天數": m.get("mddDays"), "DD日": m.get("mddAt"), "n": t.get("n"), "每筆": t.get("avg"),
                "中位": t.get("med"), "勝率": t.get("win"), "最差": t.get("worst"), "最好": t.get("best"), "連虧": t.get("lossStreak"),
                "持有": [t.get("holdAvg"), t.get("holdMed"), t.get("holdMax")], "資金使用": m.get("expo") if m.get("expo") is not None else (float(np.mean(list(r.expo.values())) * 100) if r.expo else None), "最多同時": r.extra.get("maxConc"), "每年筆數": m.get("perYear"), "逐年": m.get("yearly")}
    o = one()
    slim = lambda x: {k: x[k] for k in ("夏普", "年化", "DD", "n", "每筆", "勝率")}  # noqa: E731
    o["IS"], o["OOS"] = slim(one(None, is_end)), slim(one(V._next_day(is_end)))
    o["parts"] = {nm: slim(one(a, z)) for nm, a, z in V.PARTS}
    return o


def bdiff(a, c, n=2000, blk=20):
    """新舊兩版每日報酬差的年化平均與 95% 區間（20 天區塊抽樣）"""
    ra, rc = a.rets(), c.rets()
    ds = sorted(set(ra) & set(rc))
    d = np.array([rc[x] - ra[x] for x in ds])
    rng = np.random.default_rng(0)
    m = len(d) // blk
    cs = np.r_[0, np.cumsum(d)]
    s = rng.integers(0, len(d) - blk, size=(n, m))
    bs = (cs[s + blk] - cs[s]).sum(1) / (m * blk) * 245 * 100
    return {"年化差": float(d.mean() * 245 * 100), "95%": [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], "變好機率": float((bs > 0).mean() * 100)}


def pairs(trades, lab, by="day", M1=None):
    """同一批現行交易：買在前一天收盤／當天開盤／當天收盤、賣在當天開盤／收盤／隔天開盤，各差多少"""
    ti, to, j = [], [], []
    for x in trades:
        for c in x["code"].split("+"):
            ti.append(G["di"][x["in"]])
            to.append(G["di"][x["out"]])
            j.append(CI[c])
    ti, to, j = map(np.array, (ti, to, j))
    key = [DAYS[t] if by == "day" else DAYS[t][:7] for t in ti]
    ko = [DAYS[t] if by == "day" else DAYS[t][:7] for t in to]
    gi, di = OA[ti, j] / A[ti - 1, j] - 1, A[ti, j] / OA[ti, j] - 1
    do = A[to, j] / OA[to, j] - 1
    t1 = np.minimum(to + 1, T - 1)
    go = np.where(to + 1 < T, OA[t1, j] / A[to, j] - 1, np.nan)
    tot = A[to, j] / OA[ti, j] - 1
    for v, t in ((gi, ti), (di, ti), (do, to)):
        v[BAD[t, j]] = np.nan
    go[BAD[t1, j]] = np.nan
    isq = np.array([DAYS[t] <= IS_END for t in ti])
    out = {}
    for nm, v, k in (("進場日隔夜（前收→開盤）", gi, key), ("進場日盤中（開盤→收盤）", di, key), ("出場日盤中（開盤→收盤）", do, ko), ("出場隔夜（收盤→隔天開盤）", go, ko)):
        k = np.array(k)
        out[nm] = {"全期": tstat(v, k), "IS": tstat(v[isq], k[isq]), "OOS": tstat(v[~isq], k[~isq])}
    out["進場日開高走低比例"] = float(np.mean((gi > 0) & (di < 0)) * 100)
    bk = {}
    for nm, lo, hi in (("開低", -1, 0), ("開高 0～1%", 0, .01), ("開高 1～3%", .01, .03), ("開高 3～5%", .03, .05), ("開高 ≥ 5%", .05, 1)):
        q = (gi > lo) & (gi <= hi)
        bk[nm] = {"盤中": tstat(di[q], np.array(key)[q]), "開盤買抱到出場": tstat(tot[q], np.array(key)[q]), "收盤買抱到出場": tstat((A[to, j] / A[ti, j] - 1)[q], np.array(key)[q])}
    out["依開盤跳空"] = bk
    if M1:
        for nm, tt in (("進場日", ti), ("出場日", to)):
            rows = [M1[(int(t), int(q))] / O[t, q] - 1 for t, q in zip(tt, j) if (int(t), int(q)) in M1]
            if len(rows) >= 30:
                R = np.array(rows)
                cl = [C[t, q] / O[t, q] - 1 for t, q in zip(tt, j) if (int(t), int(q)) in M1]
                out[f"{nm}分時（相對開盤%）"] = {"n": len(rows), "占比": len(rows) / len(j) * 100, **{f"{(540 + m) // 60:02d}:{(540 + m) % 60:02d}": float(np.nanmean(R[:, i]) * 100) for i, m in enumerate(MARKS)}, "收盤": float(np.mean(cl) * 100)}
    RES.setdefault("同批交易拆解", {})[lab] = out


def keep_curve(lab, var, r):
    v, c = 1.0, {}
    if r.eq:
        c = {d: round(float(x), 5) for d, x in r.eq.items()}
    else:
        for d, x in sorted(r.pnl.items()):
            v += x / r.capital
            c[d] = round(float(v), 5)
    CURVES[f"{lab}|{var}"] = c


def save_trades(lab, var, r, names):
    with open(OUTD / f"{lab}_{var}_trades.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["代號", "名稱", "方向", "進場日", "出場日", "持有交易日", "報酬%（扣成本）", "出場原因"])
        for x in r.trades:
            w.writerow([x["code"], "+".join(names.get(c, "") for c in x["code"].split("+")), "多", x["in"], x["out"], x["hold"], round(x["ret"] * 100, 2), x.get("why", "")])


VARS = {   # 名稱: (entry, exit)；到期日都一樣，只差成交時點
    "現行：隔天開盤買、到期收盤賣": ("open", "close"),
    "隔天開盤買、到期日開盤賣": ("open", "open"),
    "隔天開盤買、到期隔天開盤賣": ("open", "next"),
    "隔天收盤買、到期收盤賣": ("close", "close"),
    "隔天收盤買、到期日開盤賣": ("close", "open"),
    "隔天收盤買、到期隔天開盤賣": ("close", "next"),
}
CUR, NEW = "現行：隔天開盤買、到期收盤賣", "隔天收盤買、到期隔天開盤賣"


def study(lab, mk, sim, H, stop, names, is_end=IS_END, rnd=None, by="day", M1=None, luck=False):
    """mk(entry, exit, H, **kw) → 訂單；sim(orders, cost_mult, stop, keep) → Result"""
    out: dict = {"比較": {}}
    runs = {}
    for nm, (e, x) in VARS.items():
        runs[nm] = sim(mk(e, x, H), stop=stop)
        out["比較"][nm] = st(runs[nm], is_end)
        print(lab, nm, {k: out["比較"][nm][k] for k in ("夏普", "年化", "DD", "n", "每筆", "勝率")}, "IS", out["比較"][nm]["IS"]["夏普"], "OOS", out["比較"][nm]["OOS"]["夏普"], flush=True)
    cur, new = runs[CUR], runs[NEW]
    out["新減舊"] = {nm: bdiff(cur, r) for nm, r in runs.items() if nm != CUR}
    pairs(cur.trades, lab, by, M1)
    opt = {}

    def o(nm, r):
        opt[nm] = st(r, is_end)
        print("  優化", nm, opt[nm]["夏普"], opt[nm]["IS"]["夏普"], opt[nm]["OOS"]["夏普"], opt[nm]["每筆"], flush=True)
    q = lambda **k: mk("close", "next", H, **k)  # noqa: E731
    for g in (.01, .03, .05):
        o(f"1 很強才追：開高 ≥ {g:.0%} 開盤追，其他收盤買", sim(q(chase=g), stop=stop))
    o("2 開低就開盤買，開高等收盤", sim(q(rev=True), stop=stop))
    o("3 收盤要站在訊號日收盤之上才買", sim(q(confirm=True), stop=stop))
    o("4 一半開盤買、一半收盤買", sim(q(half=True), stop=stop))
    for c in (.05, .08):
        o(f"5 當天漲超過 {c:.0%} 不追收盤", sim(q(cap=c), stop=stop))
    for s in (None, .08, .12):
        o(f"6 停損 {'不設' if not s else f'−{s:.0%}'}", sim(q(), stop=s))
    for h in (H // 2, H * 3 // 2, H * 2):
        o(f"7 持有 {h} 天", sim(mk("close", "next", h), stop=stop))
    gate = b(G["TW"] > F["tw_ma60"])
    o("8 加權在季線上才買", sim(q(gate=gate), stop=stop))
    for d in (2, 3):
        o(f"9 晚 {d - 1} 天、第 {d} 天收盤才買", sim(q(delay=d), stop=stop))
    o("10 成本加倍（每筆多 0.47%）", sim(q(), stop=stop, cost_mult=2))
    o("對照：現行版成本加倍", sim(mk("open", "close", H), stop=stop, cost_mult=2))
    out["優化"] = opt
    if rnd is not None:
        out["隨機"] = {}
        for nm in (CUR, NEW):
            e, x = VARS[nm]
            z = [st(sim(mk(e, x, H, seed=k), stop=stop), is_end) for k in range(5)]
            out["隨機"][nm] = {"年化": [y["年化"] for y in z], "夏普": [y["夏普"] for y in z]}
    if luck:
        ms = [np.random.default_rng(k).random((T, S)) < 0.8 for k in range(12)]
        out["抽樣"] = {}
        for nm in (CUR, "隔天收盤買、到期收盤賣", NEW):
            od = mk(*VARS[nm], H)
            z = [st(sim(od, stop=stop, keep=m), is_end) for m in ms]
            out["抽樣"][nm] = {k: [float(np.median([y[k] for y in z])), float(min(y[k] for y in z)), float(max(y[k] for y in z))] for k in ("夏普", "年化", "DD")}
    # 容量、漲停買不到、跳空停損
    v20 = [F["val20p"][G["di"][x["in"]], CI[c]] for x in new.trades for c in x["code"].split("+")]
    sig_n = len({x["eid"] for x in mk("open", "close", H)}), len({x["eid"] for x in mk("close", "next", H)})
    why = defaultdict(list)
    for x in new.trades:
        why[x["why"]].append(x["ret"])
    out["實務"] = {"20日均成交中位": float(np.nanmedian(v20)), "20日均成交P10": float(np.nanpercentile(v20, 10)), "可成交訊號（開盤／收盤）": sig_n,
                 "新版出場原因": {k: [len(v), float(np.mean(v) * 100)] for k, v in why.items()}, "新版目前持股": new.extra.get("open")}
    for nm, r in runs.items():
        keep_curve(lab, nm, r)
    save_trades(lab, "現行", cur, names)
    save_trades(lab, "收盤買早盤賣", new, names)
    RES[lab] = out
    return runs


# ---------------- 策略訊號 ----------------
def rnd_sig(sig, seed, vmin=5e7):
    """隨機對照：同一天同樣檔數，改從可交易股隨機挑"""
    rng = np.random.default_rng(seed)
    pool = ~BAD & b(F["val20"] >= vmin) & b(C >= 10)
    out = np.zeros_like(sig)
    for t in np.flatnonzero(sig.any(1)):
        p = np.flatnonzero(pool[t])
        if len(p):
            out[t, rng.choice(p, size=min(len(p), int(sig[t].sum())), replace=False)] = True
    return out


def preclose(lab, sigf, H, sim, stop, cur, names, M1, thr=None):
    """13:15 判斷、訊號日收盤買（可執行版）＋到期隔天開盤賣：完整驗證與 10 個優化點
    sigf(ratio, thr) → [(t, j, 分數)]；ratio＝判斷當下看到的價格 ÷ 收盤價"""
    big = b(F["val20p"] >= 1e9)
    real, sds = {}, {}
    for m in (240, 254, 264):
        x, i = np.full((T, S), np.nan), MARKS.index(m)
        for k, v in M1.items():
            x[k] = v[i] / C[k]
        real[m], sds[m] = x, float(np.nanstd(np.clip(np.log(x[big & np.isfinite(x)]), -.05, .05)))

    def ratio(m=254, seed=0):
        return np.where(np.isfinite(real[m]), real[m], np.exp(-np.random.default_rng(seed).normal(0, sds[m], (T, S))))
    R0 = ratio()
    p0 = sigf(R0, thr)
    od = lambda q=p0, x="next", h=H, **k: sig_orders(q, h, "same", x, start="2012-01-02" if lab == "newHigh" else "2014-01-06", **k)  # noqa: E731
    base = sim(od(), stop=stop)
    z = [base] + [sim(od(sigf(ratio(seed=k), thr)), stop=stop) for k in range(1, 5)]
    zs = [st(x) for x in z]
    out = {"主結果（抽樣 0）": zs[0], "五次抽樣": {q: [x[q] for x in zs] for q in ("夏普", "年化", "DD", "每筆", "勝率", "n")}, "五次抽樣IS": [x["IS"]["夏普"] for x in zs],
           "五次抽樣OOS": [x["OOS"]["夏普"] for x in zs], "新減舊": bdiff(cur, base), "判斷誤差標準差%": {str(k): v * 100 for k, v in sds.items()}}
    opt = {}

    def o(nm, r):
        opt[nm] = st(r)
        print("  13:15 優化", lab, nm, opt[nm]["夏普"], opt[nm]["IS"]["夏普"], opt[nm]["OOS"]["夏普"], opt[nm]["每筆"], opt[nm]["DD"], flush=True)
    for nm, x in (("到期收盤賣", "close"), ("到期日開盤賣", "open"), ("到期隔天開盤賣（採用）", "next")):
        o(f"1 賣出：{nm}", sim(od(x=x), stop=stop))
    for v in (None, .08, .12):
        o(f"2 停損 {'不設' if not v else f'−{v:.0%}'}", sim(od(), stop=v))
    for h in (H // 2, H * 3 // 2, H * 2):
        o(f"3 持有 {h} 天", sim(od(h=h), stop=stop))
    g = np.r_[False, b(G["TW"] > F["tw_ma60"])[:-1]]
    o("4 前一天加權在季線上才買", sim(od(gate=g), stop=stop))
    r1 = F["r1"]
    for c in (.03, .05, .08):
        o(f"5 當天漲超過 {c:.0%} 不買", sim(od([x for x in p0 if r1[x[0], x[1]] <= c]), stop=stop))
    o("6 13:00 就判斷", sim(od(sigf(ratio(240), thr)), stop=stop))
    o("6 13:24 才判斷", sim(od(sigf(ratio(264), thr)), stop=stop))
    o("7 13:15 馬上買，不等收盤競價", sim([{**x, "px": x["px"] * R0[x["t"], x["j"]]} for x in od()], stop=stop))
    half = [{**x, "w": .5} for x in od()] + [{**x, "w": .5} for x in sig_orders(p0, H, "open", "next", start="2012-01-02" if lab == "newHigh" else "2014-01-06")]
    o("8 一半當天收盤、一半隔天開盤", sim(half, stop=stop))
    if lab == "newHigh":
        o("9 只做 20 日均成交 ≥ 10 億", sim(od([x for x in p0 if big[x[0], x[1]]]), stop=stop))
        o("9 只做 20 日均成交 < 10 億", sim(od([x for x in p0 if not big[x[0], x[1]]]), stop=stop))
    else:
        for v in (.1, .3):
            o(f"9 前一天當沖比 < {v:.0%}", sim(od(sigf(R0, v)), stop=stop))
        for v in (5, 8, 15):
            o(f"9 同時最多 {v} 檔", port(od(), v, stop=stop))
    o("10 成本加倍（每筆多 0.47%）", sim(od(), stop=stop, cost_mult=2))
    out["優化"] = opt
    sg = np.zeros((T, S), bool)
    for t, j, _ in p0:
        sg[t, j] = True
    rz = [st(sim(od(pts(rnd_sig(sg, k, 5e7 if lab == "newHigh" else 1e9))), stop=stop)) for k in range(5)]
    out["隨機"] = {"年化": [x["年化"] for x in rz], "夏普": [x["夏普"] for x in rz]}
    if lab != "newHigh":
        z = [st(port(od(), 10, stop=stop, keep=np.random.default_rng(k).random((T, S)) < .8)) for k in range(12)]
        out["抽樣"] = {k: [float(np.median([y[k] for y in z])), float(min(y[k] for y in z)), float(max(y[k] for y in z))] for k in ("夏普", "年化", "DD")}
    v20 = [F["val20p"][G["di"][x["in"]], CI[x["code"]]] for x in base.trades]
    why = defaultdict(list)
    for x in base.trades:
        why[x["why"]].append(x["ret"])
    out["實務"] = {"20日均成交中位": float(np.nanmedian(v20)), "20日均成交P10": float(np.nanpercentile(v20, 10)), "訊號": len(p0), "收盤漲停買不到": sum(bool(LU_C[t, j]) for t, j, _ in p0),
                 "出場原因": {k: [len(v), float(np.mean(v) * 100)] for k, v in why.items()}, "目前持股": base.extra.get("open")}
    keep_curve(lab, "13:15 判斷、訊號日收盤買、到期隔天開盤賣", base)
    save_trades(lab, "1315收盤買早盤賣", base, names)
    RES[lab + "_1315"] = out


def newhigh_signal(dec=None, cands=None):
    """創新高動能的買點日 b（規則和 research_scorecard.newhigh_trades 相同）；dec(t, j)＝判斷當下看到的還原價（None＝用收盤）"""
    import research_new_high as nh
    import research_revtime as RT
    import statistics as sta
    if "NH" not in G:
        px_, _ = nh.load()
        ft, top = nh.build(px_)
        rev = {}
        try:
            rev.update(json.loads((P.DATA / "research" / "revenue_hist.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        for fp in sorted((P.DATA / "fund" / "revenue").glob("20*.json")):
            doc = json.loads(fp.read_text(encoding="utf-8"))
            rev[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
        mkt = nh.twii()
        sec = nh.sector_map()
        peers = defaultdict(list)
        for c, f in ft.items():
            s_ = sec.get(c)
            if s_:
                for i in range(250, len(f["d"])):
                    if c in top.get(f["d"][i], ()):
                        peers[(f["d"][i], s_)].append((f["c"][i] / f["c"][i - 20] - 1, c))
        G["NH"] = (ft, top, rev, mkt, sec, peers, RT.deadlines(mkt))
    ft, top, rev, mkt, sec, peers, dl = G["NH"]
    months = sorted(rev)

    def accel(c, day):
        lm = RT.latest_known(day, dl, decide_close=dec is None)   # 盤中判斷：截止日當天還不算知道
        ks = [k for k in months if k <= lm][-4:]
        if not ks or ks[-1] != lm:
            return None
        yo = [(x[0] / x[1] - 1) * 100 if x and x[0] is not None and x[1] else None for x in (rev[k].get(c) for k in ks)]
        prev = [x for x in yo[:-1] if x is not None]
        return None if yo[-1] is None or not prev else yo[-1] - sta.mean(prev)
    sig = np.zeros((T, S), bool)
    for c, f in ft.items():
        if c not in CI:
            continue
        d, o, cl, v = f["d"], f["o"], f["c"], f["v"]
        for i in range(250, len(d) - 2):
            if d[i] < "2012-01-01" or i in f["bad"] or c not in top.get(d[i], ()) or not mkt.get(d[i]):
                continue
            prior = max(cl[i - 250:i])
            if cl[i] <= prior or cl[i] <= nh.ma(cl, i, 120) or (cl[i] / cl[i - 1] - 1) * 100 < 4:
                continue
            av20 = nh.ma(v, i - 1, 20)
            ps = peers.get((d[i], sec.get(c)))
            if not av20 or v[i] < 2 * av20 or not ps or max(ps)[1] != c:
                continue
            for k in (1, 2, 3):
                x = i + k
                if x >= len(cl) or x in f["bad"]:
                    break
                t = G["di"].get(d[x])
                if cands is not None:                            # 盤中可能成立的日子：當天最高有碰到前高（不看收盤結果）
                    if t is not None and f["h"][x] >= prior:
                        cands.add((t, CI[c]))
                    if cl[x] < prior:
                        break
                    continue
                p = cl[x]
                if dec is not None and t is not None:
                    p = cl[x] * dec(t, CI[c])
                m5 = (sum(cl[x - 4:x]) + p) / 5
                if p >= prior and (p <= o[x] or abs(p / o[x] - 1) <= 0.003) and p > m5:
                    a = accel(c, d[x])
                    if (a is None or a >= -3.1) and t is not None:
                        sig[t, CI[c]] = True
                    break
                if cl[x] < prior:
                    break
    return sig


def theme_events():
    """族群點火的 (t, [三檔])：和 research_scorecard.theme_trades(top=3) 相同"""
    import research_scorecard as SC
    ev = []
    for x in SC.theme_trades():
        if x.get("picks"):
            ev.append((G["di"].get(x["sig"]), [CI[c] for c in x["picks"] if c in CI], x["code"]))
    return [e for e in ev if e[0] is not None and e[1]]


def theme_mk(ev, entry, exit, H, seed=None, **kw):
    out = []
    pool = ~BAD & b(F["val20"] >= 5e7) & b(C >= 10)
    rng = np.random.default_rng(seed) if seed is not None else None
    for n, (t, js, _) in enumerate(ev):
        if rng is not None:
            if pool[t].sum() < len(js):
                continue
            js = [int(x) for x in rng.choice(np.flatnonzero(pool[t]), size=len(js), replace=False)]
        out += [{**x, "w": x["w"] / len(js), "eid": (n, 0)} for x in sig_orders([(t, j, 0.0) for j in js], H, entry, exit, **kw)]
    return out


# ---------------- 訊號日收盤買 ----------------
def same_close(M1):
    """訊號日收盤買：偷看版 vs 13:15 就判斷的可執行版"""
    big = b(F["val20p"] >= 1e9)
    e = np.array([np.log(C[k] / v[MARKS.index(254)]) for k, v in M1.items() if big[k] and np.isfinite(v[8])])
    sd = float(np.std(np.clip(e, -.05, .05)))
    out = {"13:15 到收盤的價格差": {"n": len(e), "平均%": float(e.mean() * 100), "標準差%": sd * 100}}
    P15 = np.full((T, S), np.nan)
    for k, v in M1.items():
        P15[k] = v[8] / C[k]

    def ratio(seed):
        r = np.exp(-np.random.default_rng(seed).normal(0, sd, (T, S)))
        return np.where(np.isfinite(P15), P15, r)
    # 大型低當沖比新高
    from research_phenomena import dt_ratio
    R = dt_ratio()
    R1 = lag(R)
    pre = b(F["val20p"] >= 1e9) & N.liquid(True) & ~BAD
    with np.errstate(invalid="ignore"):
        full = b((A >= F["hi60"] - 1e-9) & (F["val20"] >= 1e9) & N.liquid(False) & (R < .2))
        swap = b((A >= F["hi60"] - 1e-9) & pre & (R1 < .2))
        z = {}
        sm = lambda s, sc, x="next", **k: port(sig_orders(pts(s, sc), 20, "same", x, start="2014-01-06"), 10, stop=.12, **k)  # noqa: E731
        n0, n1 = -np.nan_to_num(R, nan=1.), -np.nan_to_num(R1, nan=1.)
        z["偷看版（當天當沖比＋收盤價）、到期收盤賣"] = st(sm(full, n0, "close"))
        z["偷看版（當天當沖比＋收盤價）"] = st(sm(full, n0))
        z["當沖比改用前一天，價格仍用收盤"] = st(sm(swap, n1))
        rs = []
        for k in range(5):
            d = b((A * ratio(k) >= F["hi60"] - 1e-9) & pre & (R1 < .2))
            r = sm(d, n1)
            rs.append((st(r), int((d & swap).sum()), int((d & ~swap).sum()), int((swap & ~d).sum())))
            if k == 0:
                keep_curve("nhLowdt", "13:15 判斷、訊號日收盤買", r)
        z["13:15 版（可執行）"] = {q: float(np.median([x[0][q] for x in rs])) for q in ("夏普", "年化", "DD", "n", "每筆", "勝率")}
        z["13:15 版（可執行）"]["IS"] = {"夏普": float(np.median([x[0]["IS"]["夏普"] for x in rs]))}
        z["13:15 版（可執行）"]["OOS"] = {"夏普": float(np.median([x[0]["OOS"]["夏普"] for x in rs]))}
        z["13:15 判斷和收盤判斷"] = {"相同": rs[0][1], "買了但收盤不符": rs[0][2], "漏掉": rs[0][3], "有 1 分 K 的比例": float(np.isfinite(P15[swap]).mean() * 100)}
        for nm, s, sc in (("隔天開盤買", swap, n1),):
            z[f"當沖比用前一天，{nm}、到期收盤賣"] = st(port(sig_orders(pts(s, sc), 20, "open", "close", start="2014-01-06"), 10, stop=.12))
    out["nhLowdt"] = z
    # 創新高動能
    sg = G["SIG_NH"]
    z = {"收盤判斷": st(unit(sig_orders(pts(sg), 11, "same", "next"), 11)), "收盤判斷、到期收盤賣": st(unit(sig_orders(pts(sg), 11, "same", "close"), 11))}
    rs = []
    for k in range(5):
        rt = ratio(k)
        d = newhigh_signal(lambda t, j: rt[t, j])
        r = unit(sig_orders(pts(d), 11, "same", "next"), 11)
        rs.append((st(r), int((d & sg).sum()), int((d & ~sg).sum()), int((sg & ~d).sum())))
        if k == 0:
            keep_curve("newHigh", "13:15 判斷、訊號日收盤買", r)
    z["13:15 版（可執行）"] = {q: float(np.median([x[0][q] for x in rs])) for q in ("夏普", "年化", "DD", "n", "每筆", "勝率")}
    z["13:15 版（可執行）"]["IS"] = {"夏普": float(np.median([x[0]["IS"]["夏普"] for x in rs]))}
    z["13:15 版（可執行）"]["OOS"] = {"夏普": float(np.median([x[0]["OOS"]["夏普"] for x in rs]))}
    z["13:15 判斷和收盤判斷"] = {"相同": rs[0][1], "買了但收盤不符": rs[0][2], "漏掉": rs[0][3], "有 1 分 K 的比例": float(np.isfinite(P15[sg]).mean() * 100)}
    out["newHigh"] = z
    RES["訊號日收盤買"] = out
    print(json.dumps(out, ensure_ascii=False, default=float)[:3000], flush=True)
    return sd


# ---------------- 動能輪動 ----------------
def momo(sd, names, M1):
    import random
    import research_momo_rotation as R
    import research_momo_sop as SOP
    SOP._prep()
    g = R.G
    D, Oo, Cc, Cf = g["days"], g["O"], g["C"], g["Cf"]
    hi250 = R.roll_max(Cc, 250)
    base = {**SOP.LIVE}

    def sim(px="open", wd=1, chase=None, rev=False, confirm=False, half=False, cap=None, stop=0, H=20, NN=5, seed=None, cost=1.0, noise=None, late_mkt=False):
        """px：open＝隔天開盤賣和買（現行）；late＝隔天開盤賣、隔天收盤買；same＝訊號日收盤買、隔天開盤賣（賣款還沒進來，隔夜會超過 100%）；allclose＝訊號日收盤買賣"""
        cst = costs.cost("stock_swing", cost)
        cfg = {**base, "wd": wd, "H": H, "N": NN}
        rnd = random.Random(seed) if seed is not None else None
        old = {k: g[k] for k in ("r20", "nh5", "ma50", "bull_both60")}
        if noise is not None:                                     # 13:15 看到的價格
            q = np.exp(-np.random.default_rng(noise).normal(0, sd, Cc.shape))
            p = Cc * q
            with np.errstate(invalid="ignore"):
                n5 = b(p > hi250)
                for k in range(1, 5):
                    n5 |= np.roll(g["nh"], k, axis=0)
                g["nh5"], g["r20"] = n5, (1 + g["r20"]) * q - 1
                g["ma50"] = np.where(p > old["ma50"] + (p - Cc) / 50, 0, np.inf)
        if late_mkt or noise is not None:
            g["bull_both60"] = np.r_[False, old["bull_both60"][:-1]]
        t0 = next(i for i, d in enumerate(D) if d >= R.START)
        cash, pos, eq, tr = 1.0, {}, {}, []
        ps, pb = [], []

        def sell(t, ss, M):
            nonlocal cash
            for s in ss:
                if s in pos:
                    x = M[t, s] if np.isfinite(M[t, s]) else Cf[t - 1, s]
                    sh, ti, pi, w = pos.pop(s)
                    cash += sh * x * (1 - cst)
                    tr.append({"in": D[ti], "out": D[t], "code": g["codes"][s], "ret": x / pi * (1 - cst) - 1, "hold": t - ti, "why": ""})

        def buy(t, bs, M, ok, n_free, lev=False, w=1.0):
            nonlocal cash
            tot = cash + sum(p[0] * Cf[t, s] for s, p in pos.items())
            for s in bs:
                if n_free <= 0:
                    break
                x, pc = M[t, s], Cc[t - 1, s]
                if s in pos and pos[s][3] == w == .5 and pos[s][1] == t:
                    amt = min(cash, tot / NN * w)
                    sh = pos[s][0] + amt / x
                    pos[s] = [sh, t, (pos[s][0] * pos[s][2] + amt) / sh, 1.0]
                    cash -= amt
                    continue
                if s in pos or not np.isfinite(x) or not np.isfinite(pc) or x >= pc * 1.095 or not ok(t, s):
                    continue
                amt = tot / NN * w if lev else min(cash, tot / NN * w)
                if amt <= tot * .002:
                    break
                pos[s] = [amt / x, t, x, w]
                cash -= amt
                n_free -= 1
        yes = lambda t, s: True  # noqa: E731
        for t in range(t0, len(D)):
            if ps or pb:
                sell(t, ps, Oo)
                if px == "open":
                    buy(t, pb, Oo, yes, NN - len(pos))
                elif px == "late":
                    gap = lambda t, s: Oo[t, s] / Cc[t - 1, s] - 1  # noqa: E731
                    if half:
                        buy(t, pb, Oo, yes, NN - len(pos), w=.5)
                        hs = [s for s in pos if pos[s][3] == .5 and pos[s][1] == t]
                        buy(t, hs, Cc, yes, len(hs), w=.5)
                    else:
                        if chase is not None:
                            buy(t, pb, Oo, lambda t, s: gap(t, s) >= chase, NN - len(pos))
                        if rev:
                            buy(t, pb, Oo, lambda t, s: gap(t, s) <= 0, NN - len(pos))
                        buy(t, pb, Cc, lambda t, s: (not confirm or Cc[t, s] >= Cc[t - 1, s]) and (cap is None or Cc[t, s] / Cc[t - 1, s] - 1 <= cap), NN - len(pos))
            ps, pb = [], []
            if t == len(D) - 1:
                eq[D[t]] = cash + sum(p[0] * Cf[t, s] for s, p in pos.items())
                break
            chk = R.is_check(cfg, t, t0)
            od = R.ranked(cfg, t, rnd)
            top = set(od[:cfg["K"]]) if rnd is None and chk else None
            for s, p in pos.items():
                if np.isfinite(Cc[t, s]) and (t - p[1] >= H or (top is not None and s not in top) or (stop and Cc[t, s] < p[2] * (1 - stop))):
                    ps.append(s)
            free = NN - len(pos) + len(ps)
            if free > 0 and R.bull(cfg, t):
                pb = [s for s in od if s not in pos][:free + 10]
            if px == "allclose":
                sell(t, ps, Cc)
                buy(t, pb, Cc, yes, NN - len(pos))
                ps, pb = [], []
            elif px == "same":
                buy(t, pb, Cc, yes, free, lev=True)
                pb = []
            eq[D[t]] = cash + sum(p[0] * Cf[t, s] for s, p in pos.items())
        g.update(old)
        r = Result(eq=eq, trades=tr)
        r.extra["open"] = [{"code": g["codes"][s], "in": D[p[1]], "ret": float(Cf[len(D) - 1, s] / p[2] - 1)} for s, p in pos.items()]
        return r

    def vol(r, c=1.0):
        e, w = SOP.volscale(r.eq, .4, c)
        return Result(eq=e, trades=r.trades, expo=w, extra=r.extra)
    ie = SOP.SPEC.is_end
    chk, tr0 = R.sim(base)
    c0 = sim()
    a0, a1 = R.stats(chk)["all"], R.stats(c0.eq)["all"]
    print("動能輪動對帳（原程式／本程式）", a0, a1, len(tr0), len(c0.trades), flush=True)
    vs = {CUR.replace("到期收盤賣", "隔天開盤賣"): {}, "隔天開盤賣、隔天收盤買": {"px": "late"}, "訊號日收盤買、隔天開盤賣（偷看收盤、隔夜超額資金）": {"px": "same"},
          "訊號日收盤買賣（偷看收盤）": {"px": "allclose"}, "訊號日收盤買、隔天開盤賣（13:15 判斷）": {"px": "same", "noise": 1}, "訊號日收盤買賣（13:15 判斷）": {"px": "allclose", "noise": 1}}
    out: dict = {"對帳": [a0, a1], "比較": {}, "比較（未加波動控制）": {}, "五個檢查日": {}}
    runs = {}
    for nm, k in vs.items():
        raw = sim(**k)
        runs[nm] = vol(raw)
        out["比較"][nm], out["比較（未加波動控制）"][nm] = st(runs[nm], ie), st(raw, ie)
        w5 = [st(vol(sim(**{**k, "wd": w})), ie) for w in range(5)]
        out["五個檢查日"][nm] = {q: [y[q] for y in w5] for q in ("夏普", "年化", "DD")}
        if "noise" in k:
            z = [st(vol(sim(**{**k, "noise": s})), ie) for s in range(2, 6)] + [out["比較"][nm]]
            out["比較"][nm]["五次抽樣中位"] = {q: float(np.median([y[q] for y in z])) for q in ("夏普", "年化", "DD")}
        keep_curve("momo", nm, runs[nm])
        print("momo", nm, {q: out["比較"][nm][q] for q in ("夏普", "年化", "DD", "n", "每筆")}, out["比較"][nm]["IS"]["夏普"], out["比較"][nm]["OOS"]["夏普"], out["五個檢查日"][nm]["夏普"], flush=True)
    nms = list(vs)
    out["新減舊"] = {nm: bdiff(runs[nms[0]], r) for nm, r in runs.items() if nm != nms[0]}
    good = [x for x in runs[nms[0]].trades if x["in"] in G["di"] and x["out"] in G["di"] and x["code"] in CI]
    pairs(good, "momo", M1=M1)
    opt = {}

    def o(nm, k, c=1.0):
        r5 = [st(vol(sim(**{"px": "late", "cost": c, **k, "wd": w}), c), ie) for w in range(5)]
        opt[nm] = {**r5[1], "五日夏普平均": float(np.mean([y["夏普"] for y in r5]))}
        print("  優化", nm, opt[nm]["夏普"], opt[nm]["五日夏普平均"], opt[nm]["OOS"]["夏普"], flush=True)
    for x in (.01, .03, .05):
        o(f"1 很強才追：開高 ≥ {x:.0%} 開盤追，其他收盤買", {"chase": x})
    o("2 開低就開盤買，開高等收盤", {"rev": True})
    o("3 收盤要站在訊號日收盤之上才買", {"confirm": True})
    o("4 一半開盤買、一半收盤買", {"half": True})
    for x in (.05, .08):
        o(f"5 當天漲超過 {x:.0%} 不追收盤", {"cap": x})
    for x in (.08, .12):
        o(f"6 停損 −{x:.0%}（收盤判斷、隔天開盤賣）", {"stop": x})
    for x in (10, 30, 40):
        o(f"7 持有 {x} 天", {"H": x})
    o("8 大盤濾網多看一天前", {"late_mkt": True})
    for x in (3, 8):
        o(f"9 持股 {x} 檔", {"NN": x})
    o("10 成本加倍（每筆多 0.47%）", {}, 2.0)
    o("對照：現行版成本加倍", {"px": "open"}, 2.0)
    out["優化"] = opt
    out["隨機"] = {nm: {"年化": [y["年化"] for y in z], "夏普": [y["夏普"] for y in z]} for nm, z in
                 ((nm, [st(vol(sim(**{**vs[nm], "seed": s})), ie) for s in range(5)]) for nm in nms[:2])}
    v20 = [F["val20p"][G["di"][x["in"]], CI[x["code"]]] for x in runs[nms[1]].trades if x["in"] in G["di"] and x["code"] in CI]
    out["實務"] = {"20日均成交中位": float(np.nanmedian(v20)), "20日均成交P10": float(np.nanpercentile(v20, 10)), "新版目前持股": runs[nms[1]].extra["open"]}
    save_trades("momo", "現行", runs[nms[0]], names)
    save_trades("momo", "收盤買早盤賣", runs[nms[1]], names)
    RES["momo"] = out


# ---------------- 出量做多、底部訊號 ----------------
def volsurge():
    import research_volsurge_focus as VS
    p = {**VS.BASE, "score": "val1", "N": 10, "zmin": 2, "gate": 1}
    g = np.r_[False, b(G["TW"] > F["tw_ma60"])[:-1]]
    sg, sc = VS.signal(p), VS.score("val1", VS.signal(p))
    sg = sg & g[:, None]
    s1, z1 = np.zeros_like(sg), np.zeros_like(sc)               # 名單 T−1 收盤就知道 → 往前移一天，T 開盤也買得到
    s1[:-1], z1[:-1] = sg[1:], sc[1:]
    s1 &= ~BAD
    out, runs = {}, {}
    for nm, e, x, h in (("現行：T 收盤買、第 11 天開盤賣", "close", "open", 11), ("T 開盤買、第 11 天開盤賣", "open", "open", 11), ("T 收盤買、第 10 天收盤賣", "close", "close", 10),
                        ("T 開盤買、第 10 天收盤賣", "open", "close", 10)):
        runs[nm] = port(sig_orders(pts(s1, z1), h, e, x, start="2012-06-01"), 10, start="2012-06-01")
        out[nm] = st(runs[nm])
        keep_curve("volsurge", nm, runs[nm])
        print("volsurge", nm, {q: out[nm][q] for q in ("夏普", "年化", "DD", "n", "每筆")}, out[nm]["IS"]["夏普"], out[nm]["OOS"]["夏普"], flush=True)
    r = port(sig_orders(pts(s1, z1), 11, "close", "open", start="2012-06-01", delay=2), 10, start="2012-06-01")
    out["晚一天（T+1 收盤買）"] = st(r)
    k = list(runs)
    out["新減舊"] = {nm: bdiff(runs[k[0]], runs[nm]) for nm in k[1:]}
    pairs(runs[k[1]].trades, "volsurge")
    RES["volsurge"] = out


def bottom():
    import research_scorecard as SC
    tr, days = SC.bottom_trades()
    r = {x[0]: x for x in json.loads((P.DATA / "research" / "yahoo" / "0050.TW.json").read_text(encoding="utf-8"))["d"]}
    rows = []
    for x in tr:
        d, z = x["path"][0][0], x["path"][-1][0]
        n = days[days.index(d) + 1]
        i = days.index(z)
        nz = days[i + 1] if i + 1 < len(days) else None
        if d in r and n in r and z in r and nz in r and r[d][5] and r[n][5]:
            rows.append((d, r[d][4] / r[d][1] - 1, r[n][1] / r[d][4] - 1, r[z][4] / r[z][1] - 1, r[nz][1] / r[z][4] - 1, x["path"][-1][1]))
    v = np.array([q[1:] for q in rows])
    k = [q[0] for q in rows]
    RES["bottom"] = {"n": len(rows), "期間": [k[0], k[-1]], "訊號日開盤→收盤（0050）": tstat(v[:, 0], k), "訊號日收盤→隔天開盤": tstat(v[:, 1], k),
                     "出場日開盤→收盤": tstat(v[:, 2], k), "出場日收盤→隔天開盤": tstat(v[:, 3], k), "現行每筆%": float(v[:, 4].mean())}
    print(RES["bottom"], flush=True)


def bench():
    import research_winner as W
    out = {}
    for nm, c in W.bench_curves("2012-01-02").items():
        ds, v = sorted(c), [1.0]
        for a, z in zip(ds, ds[1:]):
            r = c[z] / c[a] - 1
            v.append(v[-1] * (1 + (0 if abs(r) > .11 else r)))    # Yahoo 0050 有錯價
        out[nm] = dict(zip(ds, v))
        CURVES[f"基準|{nm}"] = {d: round(float(x), 5) for d, x in out[nm].items()}
    RES["基準"] = {nm: {s: {k: v for k, v in st(Result(eq={d: x for d, x in c.items() if d >= s})).items() if k in ("夏普", "年化", "DD", "逐年", "IS", "OOS")}
                     for s in ("2012-01-02", "2014-01-06")} for nm, c in out.items()}


def calc():
    OUTD.mkdir(parents=True, exist_ok=True)
    from bt.report import _names
    names = _names()

    def dump():
        (OUTD / "result.json").write_text(json.dumps(RES, ensure_ascii=False, default=float, indent=1), encoding="utf-8")
        (OUTD / "curves.json.gz").write_bytes(gzip.compress(json.dumps(CURVES, ensure_ascii=False, separators=(",", ":")).encode()))
    RES["資料"] = {"檢核": N.data_check_px(), "期間": [DAYS[0], DAYS[-1]]}
    phenomenon()
    M1 = load_1m()
    RES["資料"]["1分K股日"] = len(M1)
    print("1 分 K", len(M1), flush=True)
    dump()
    # 創新高動能：每個訊號 1 單位、本金 11 單位（總表口徑）
    sg = G["SIG_NH"] = newhigh_signal()
    mk = lambda e, x, H, seed=None, **k: sig_orders(pts(sg if seed is None else rnd_sig(sg, seed)), H, e, x, **k)  # noqa: E731
    runs = study("newHigh", mk, lambda o, cost_mult=1.0, stop=None, keep=None: unit(o, 11, cost_mult, stop), 11, None, names, rnd=1, M1=M1)
    dump()
    preclose("newHigh", lambda q, _: pts(newhigh_signal(lambda t, j: q[t, j])), 11, lambda o, cost_mult=1.0, stop=None: unit(o, 11, cost_mult, stop), None, runs[CUR], names, M1)
    dump()
    # 大型低當沖比新高
    import research_nh_lowdt as NL
    s2, sc2 = NL.signal(NL.SPEC.params)
    r = N.sw_sim(s2, sc2, H=20, N=10, start="2014-01-06", stop=.12)
    RES["nhLowdt對帳（原程式 −12% 停損）"] = st(r)
    print("對帳", {k: RES["nhLowdt對帳（原程式 −12% 停損）"][k] for k in ("夏普", "年化", "DD", "n", "每筆")}, flush=True)
    mk = lambda e, x, H, seed=None, **k: sig_orders(pts(s2 if seed is None else rnd_sig(s2, seed, 1e9), sc2), H, e, x, start="2014-01-06", **k)  # noqa: E731
    runs = study("nhLowdt", mk, lambda o, cost_mult=1.0, stop=None, keep=None: port(o, 10, cost_mult, stop, keep=keep), 20, .12, names, rnd=1, M1=M1, luck=True)
    dump()
    R1 = lag(NL.PH.dt_ratio())                                  # 當天的當沖比晚上才公布 → 盤中只能用前一天的
    pre = b(F["val20p"] >= 1e9) & N.liquid(True) & ~BAD

    def low_sig(q, thr):
        with np.errstate(invalid="ignore"):
            return pts(b((A * q >= F["hi60"] - 1e-9) & (R1 < thr)) & pre, -np.nan_to_num(R1, nan=1.0))
    preclose("nhLowdt", low_sig, 20, lambda o, cost_mult=1.0, stop=None: port(o, 10, cost_mult, stop), .12, runs[CUR], names, M1, thr=.2)
    dump()
    sd = same_close(M1)
    dump()
    volsurge()
    bottom()
    dump()
    # 族群點火：回測寫訊號日收盤買，但推播 21:00 才發
    ev = theme_events()
    print("族群點火訊號", len(ev), flush=True)
    cap = 41
    sm = lambda o, cost_mult=1.0, stop=None, keep=None: unit(o, cap, cost_mult, stop)  # noqa: E731
    study("theme", lambda e, x, H, seed=None, **k: theme_mk(ev, e, x, H, seed, **k), sm, 120, None, names, rnd=1, by="month")
    for nm, x in (("回測口徑：訊號日收盤買、到期收盤賣（推播晚上才發，買不到）", "close"), ("訊號日收盤買、到期隔天開盤賣（買不到）", "next")):
        r = sm(theme_mk(ev, "same", x, 120))
        RES["theme"]["比較"][nm] = st(r)
        keep_curve("theme", nm, r)
    dump()
    momo(sd, names, M1)
    bench()
    dump()


# ---------------- 圖 ----------------
LABS = {"newHigh": "創新高動能（11 天）", "nhLowdt": "大型低當沖比創 60 日新高（20 天）", "momo": "動能輪動（5 檔，40% 波動控制）", "theme": "族群點火（120 天）"}
_S = [("現行", CUR), ("只改賣出：到期隔天開盤賣", "隔天開盤買、到期隔天開盤賣"), ("13:15 判斷當天收盤買＋隔天開盤賣", "13:15 判斷、訊號日收盤買、到期隔天開盤賣")]
SERIES = {"newHigh": _S, "nhLowdt": _S,
          "momo": [("現行", "現行：隔天開盤買、隔天開盤賣"), ("隔天開盤賣、隔天收盤買", "隔天開盤賣、隔天收盤買"), ("13:15 判斷當天收盤買、隔天開盤賣", "訊號日收盤買、隔天開盤賣（13:15 判斷）")],
          "theme": [("隔天開盤買、到期收盤賣", CUR), ("隔天收盤買＋到期隔天開盤賣", NEW), ("回測寫法：訊號日收盤買（買不到）", "回測口徑：訊號日收盤買、到期收盤賣（推播晚上才發，買不到）")]}


def charts():
    """每個策略一張：權益曲線（現行／收盤買早盤賣／0050 含息）、回撤、逐年報酬 → docs/research/img/entry_timing_<策略>.png"""
    import datetime as dt
    from bt.report import DOCS, logfmt, plt_setup
    plt = plt_setup()
    cv = json.loads(gzip.decompress((OUTD / "curves.json.gz").read_bytes()))
    b50 = cv.get("基準|0050（還原含息）")
    ink, mute, grid = "#191919", "#666666", "#e4e4e4"
    for lab, name in LABS.items():
        ser = [(x, cv[f"{lab}|{y}"], col) for (x, y), col in zip(SERIES[lab], ("#257de0", "#f47230", "#6a4ce2"))]
        if b50:
            ser.append(("0050 含息", b50, "#00b894"))
        d0 = min(ser[0][1])
        fig, ax = plt.subplots(3, 1, figsize=(10, 9.5), gridspec_kw={"height_ratios": [3, 1.4, 1.6]}, facecolor="white")
        yr = {}
        for k, (nm, c, col) in enumerate(ser):
            ds = sorted(d for d in c if d >= d0)
            v = np.array([c[d] for d in ds]) / c[ds[0]]
            x = [dt.date.fromisoformat(d) for d in ds]
            ax[0].plot(x, v, color=col, lw=1.8 if k < 3 else 1.3, label=nm)
            add = lab in ("newHigh", "theme") and k < 3           # 固定金額：回撤、逐年都用占本金 %，和總表同口徑
            pk = np.maximum.accumulate(v)
            dd = (v - pk if add else v / pk - 1) * 100
            ax[1].plot(x, dd, color=col, lw=1.3, label=f"{nm} {dd.min():.1f}%")
            last, y = 1.0, {}
            for d, q in zip(ds, v):
                y[d[:4]] = q
            for q in sorted(y):
                yr.setdefault(q, []).append((y[q] - last if add else y[q] / last - 1) * 100)
                last = y[q]
        fixed = lab in ("newHigh", "theme")
        if not fixed:
            ax[0].set_yscale("log")
            logfmt(ax[0])
        ax[0].set_title(f"{name}：權益曲線（起點＝1 倍{'，策略每筆固定金額不複利' if fixed else '，對數刻度'}）", color=ink, loc="left")
        ax[1].set_title("回撤 %（離高點；圖例是最深的一次）", color=ink, loc="left")
        ax[2].set_title("逐年報酬 %", color=ink, loc="left")
        ys = sorted(yr)
        w = .8 / len(ser)
        for k, (_, _, col) in enumerate(ser):
            ax[2].bar([i + (k - (len(ser) - 1) / 2) * w for i in range(len(ys))], [yr[y][k] for y in ys], w * .86, color=col)
        ax[2].set_xticks(range(len(ys)), ys)
        ax[2].axhline(0, color=mute, lw=.8)
        cut = dt.date.fromisoformat("2018-12-31" if lab == "momo" else IS_END)
        for q in ax[:2]:
            q.axvline(cut, color=mute, ls=":", lw=1)
        ax[0].text(cut, .02, " 樣本外 →", color=mute, fontsize=9, transform=ax[0].get_xaxis_transform())
        ax[0].legend(loc="upper left", fontsize=10, frameon=False)
        ax[1].legend(loc="lower left", fontsize=8, frameon=False, ncol=2)
        for q in ax:
            q.grid(color=grid, lw=.6, axis="y")
            q.set_axisbelow(True)
            q.tick_params(colors=mute)
            for sp in ("top", "right"):
                q.spines[sp].set_visible(False)
        fig.tight_layout()
        (DOCS / "img").mkdir(parents=True, exist_ok=True)
        fig.savefig(DOCS / "img" / f"entry_timing_{lab}.png", dpi=130)
        plt.close(fig)


def lowdt_pre():
    """大型低當沖比新高：前一晚就知道的條件（20 日均成交、股價、前一天當沖比）；回傳 (名單, 前一天當沖比)"""
    from research_phenomena import dt_ratio
    R1 = lag(dt_ratio())
    with np.errstate(invalid="ignore"):
        return b(F["val20p"] >= 1e9) & N.liquid(True) & ~BAD & b(R1 < .2), R1


def candidates(d0="2020-03-02"):
    """盤中有機會成立的（日, 股）：只看當天最高有沒有碰到前高，不看收盤結果，避免用收盤挑樣本"""
    nh = set()
    newhigh_signal(cands=nh)
    pre, _ = lowdt_pre()
    with np.errstate(invalid="ignore"):
        lo = pre & b(G["H"] * K >= F["hi60"] - 1e-9)
    t0 = next(i for i, d in enumerate(DAYS) if d >= d0)
    return {x for x in nh if x[0] >= t0}, {(int(t), int(j)) for t, j in zip(*np.nonzero(lo)) if t >= t0}


def need():
    """要補抓的 1 分 K 清單 → data/research/entry_timing/need_1m.json"""
    nh, lo = candidates()
    OUTD.mkdir(parents=True, exist_ok=True)
    ks = sorted(nh, reverse=True) + sorted(lo - nh, reverse=True)
    out = [[DAYS[t], G["codes"][j], round(float(C[t - 1, j]), 2)] for t, j in ks if np.isfinite(C[t - 1, j])]
    (OUTD / "need_1m.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print("候選：創新高動能", len(nh), "大型低當沖比新高", len(lo), "清單", len(out))


def real_1m(M1):
    """只用真實 1 分 K：同一批股票、同一段期間，當天收盤買 vs 隔天開盤買，都在到期隔天開盤賣"""
    nh, lo = candidates()
    i15 = MARKS.index(254)
    px = {k: v[i15] / C[k] for k, v in M1.items() if np.isfinite(v[i15])}
    q = np.full((T, S), np.nan)
    for k, v in px.items():
        q[k] = v
    pre, R1 = lowdt_pre()
    # 沒有 1 分 K → 比較不成立 → 不買（兩版都不算），不用抽樣補
    s15 = {"newHigh": newhigh_signal(lambda t, j: q[t, j]) & np.isfinite(q)}
    with np.errstate(invalid="ignore"):
        s15["nhLowdt"] = pre & b(A * q >= F["hi60"] - 1e-9)
        sc = {"newHigh": None, "nhLowdt": -np.nan_to_num(R1, nan=1.0)}
        cl = {"newHigh": newhigh_signal(), "nhLowdt": pre & b(A >= F["hi60"] - 1e-9)}
    start, out = "2020-03-02", {}
    cst = costs.cost("stock_swing")
    for lab, cand, H, stop, sim in (("newHigh", nh, 11, None, lambda o: unit(o, 11, start=start)), ("nhLowdt", lo, 20, .12, lambda o: port(o, 10, stop=.12, start=start))):
        have = {k for k in cand if k in px}
        yr = defaultdict(lambda: [0, 0])
        for k in cand:
            yr[DAYS[k[0]][:4]][0] += 1
            yr[DAYS[k[0]][:4]][1] += k in have
        p0 = [x for x in pts(s15[lab], sc[lab]) if (x[0], x[1]) in have]
        o_same, o_open = sig_orders(p0, H, "same", "next", start=start), sig_orders(p0, H, "open", "next", start=start)
        both = {x["eid"] for x in o_same} & {x["eid"] for x in o_open}
        r = {"候選": len(cand), "有1分K": len(have), "各年涵蓋": {y: v for y, v in sorted(yr.items())}, "訊號": len(p0), "當天收盤買得到": len(o_same), "隔天開盤買得到": len(o_open), "兩種都買得到": len(both)}
        z = {"當天收盤買": o_same, "隔天開盤買": o_open, "13:15 馬上買": [{**x, "px": x["px"] * q[x["t"], x["j"]]} for x in o_same]}
        r["組合"] = {nm: st(sim(o)) for nm, o in z.items()}
        r["組合（兩種都買得到的）"] = {nm: st(sim([x for x in o if x["eid"] in both])) for nm, o in z.items()}
        r["新減舊"] = bdiff(sim(o_open), sim(o_same))
        r["新減舊（兩種都買得到的）"] = bdiff(sim([x for x in o_open if x["eid"] in both]), sim([x for x in o_same if x["eid"] in both]))
        ret = {}
        for nm, o in z.items():
            for x in o:
                path, _, done = leg(x, stop)
                if done and x["eid"] in both:
                    ret.setdefault(x["eid"], {})[nm] = (path[-1][1] - cst) * 100
        ks = [k for k, v in ret.items() if len(v) == 3]

        def pack(kk):
            d = [ret[k]["當天收盤買"] - ret[k]["隔天開盤買"] for k in kk]
            return {"n": len(kk), **{nm: float(np.mean([ret[k][nm] for k in kk])) if kk else None for nm in z}, "差": float(np.mean(d)) if kk else None,
                    "t": tstat(d, [k[0] for k in kk]).get("t"), "較好%": float(np.mean([x > 0 for x in d]) * 100) if kk else None}
        r["同筆比較"] = {"全部": pack(ks), "2020～2022": pack([k for k in ks if DAYS[k[0]] < "2023"]), "2023 起": pack([k for k in ks if DAYS[k[0]] >= "2023"]),
                     "收盤仍符合": pack([k for k in ks if cl[lab][k]]), "收盤後不符合": pack([k for k in ks if not cl[lab][k]])}
        miss = [k for k in have if cl[lab][k] and not s15[lab][k]]
        r["13:15 對收盤"] = {"相同": sum(bool(cl[lab][x[0], x[1]]) for x in p0), "收盤後不符合": sum(not cl[lab][x[0], x[1]] for x in p0), "漏掉": len(miss)}
        out[lab] = r
        save_trades(lab, "真實1分K_當天收盤買", sim(o_same), NAMES)
        save_trades(lab, "真實1分K_隔天開盤買", sim(o_open), NAMES)
        print(lab, json.dumps({k: v for k, v in r.items() if not k.startswith("組合")}, ensure_ascii=False, default=float), flush=True)
        for nm, v in r["組合"].items():
            print("  ", nm, {k: v[k] for k in ("夏普", "年化", "DD", "n", "每筆", "勝率")}, flush=True)
    RES["真實1分K"] = out


NAMES: dict = {}


def recheck():
    """修正 13:15 版的營收截止日前視後重跑，並加真實 1 分 K 檢查；其他結果沿用 result.json"""
    from bt.report import _names
    import research_nh_lowdt as NL
    NAMES.update(_names())
    RES.update(json.loads((OUTD / "result.json").read_text()))
    CURVES.update(json.loads(gzip.decompress((OUTD / "curves.json.gz").read_bytes())))
    M1 = load_1m()
    RES["資料"]["1分K股日"] = len(M1)
    sg = G["SIG_NH"] = newhigh_signal()
    real_1m(M1)
    u = lambda o, cost_mult=1.0, stop=None: unit(o, 11, cost_mult, stop)  # noqa: E731
    preclose("newHigh", lambda q, _: pts(newhigh_signal(lambda t, j: q[t, j])), 11, u, None, u(sig_orders(pts(sg), 11)), NAMES, M1)
    s2, sc2 = NL.signal(NL.SPEC.params)
    pre = b(F["val20p"] >= 1e9) & N.liquid(True) & ~BAD
    R1 = lag(NL.PH.dt_ratio())

    def low_sig(q, thr):
        with np.errstate(invalid="ignore"):
            return pts(b((A * q >= F["hi60"] - 1e-9) & (R1 < thr)) & pre, -np.nan_to_num(R1, nan=1.0))
    w = lambda o, cost_mult=1.0, stop=None: port(o, 10, cost_mult, stop)  # noqa: E731
    preclose("nhLowdt", low_sig, 20, w, .12, w(sig_orders(pts(s2, sc2), 20, start="2014-01-06"), stop=.12), NAMES, M1, thr=.2)
    same_close(M1)
    (OUTD / "result.json").write_text(json.dumps(RES, ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    (OUTD / "curves.json.gz").write_bytes(gzip.compress(json.dumps(CURVES, ensure_ascii=False, separators=(",", ":")).encode()))


def sellonly():
    """建議版（隔天開盤買、到期隔天開盤賣）直接測 10 個優化點、隨機對照、逐筆明細；補進既有 result.json 的 <策略>_sell"""
    from bt.report import _names
    import research_nh_lowdt as NL
    names = _names()
    f = OUTD / "result.json"
    res = json.loads(f.read_text())
    gate, r1, big = b(G["TW"] > F["tw_ma60"]), F["r1"], b(F["val20p"] >= 1e9)
    s1 = G["SIG_NH"] = newhigh_signal()
    s2, sc2 = NL.signal(NL.SPEC.params)
    for lab, sig, sc, H, stop, start, vmin, sim in (
            ("newHigh", s1, None, 11, None, "2012-01-02", 5e7, lambda o, cost_mult=1.0, stop=None: unit(o, 11, cost_mult, stop)),
            ("nhLowdt", s2, sc2, 20, .12, "2014-01-06", 1e9, lambda o, cost_mult=1.0, stop=None: port(o, 10, cost_mult, stop))):
        p0 = pts(sig, sc)
        od = lambda q=p0, x="next", h=H, e="open", **k: sig_orders(q, h, e, x, start=start, **k)  # noqa: E731, B023
        base, opt = sim(od(), stop=stop), {}

        def o(nm, r):
            opt[nm] = st(r)  # noqa: B023
            print(lab, nm, {k: opt[nm][k] for k in ("夏普", "年化", "DD", "n", "每筆")}, opt[nm]["IS"]["夏普"], opt[nm]["OOS"]["夏普"], flush=True)  # noqa: B023
        for nm, x in (("到期收盤賣（現行）", "close"), ("到期日開盤賣", "open"), ("到期隔天開盤賣（採用）", "next")):
            o(f"1 賣出：{nm}", sim(od(x=x), stop=stop))
        for v in (None, .08, .12):
            o(f"2 停損 {'不設' if not v else f'−{v:.0%}'}", sim(od(), stop=v))
        for h in (H // 2, H * 3 // 2, H * 2):
            o(f"3 持有 {h} 天", sim(od(h=h), stop=stop))
        o("4 訊號日加權在季線上才買", sim(od(gate=gate), stop=stop))
        gap = lambda x: OA[x["t"], x["j"]] / A[x["t"] - 1, x["j"]] - 1  # noqa: E731
        for c in (.03, .05):
            o(f"5 隔天開高 ≥ {c:.0%} 不買", sim([x for x in od() if gap(x) < c], stop=stop))
        for c in (.05, .08):
            o(f"6 訊號日漲超過 {c:.0%} 不買", sim(od([x for x in p0 if r1[x[0], x[1]] <= c]), stop=stop))
        o("7 一半開盤買、一半收盤買", sim(od(e="close", half=True), stop=stop))
        late = [order(t + 2, j, "open", H, t + H + 1, "open", q, eid=(t, j)) for t, j, q in p0 if t + 2 < T and DAYS[t] >= start and not BAD[t, j]]
        o("8 晚 1 天、第 2 天開盤才買", sim([x for x in late if x], stop=stop))
        if lab == "newHigh":
            o("9 只做 20 日均成交 ≥ 10 億", sim(od([x for x in p0 if big[x[0], x[1]]]), stop=stop))
            o("9 只做 20 日均成交 < 10 億", sim(od([x for x in p0 if not big[x[0], x[1]]]), stop=stop))
        else:
            for v in (5, 8, 15):
                o(f"9 同時最多 {v} 檔", port(od(), v, stop=stop))
        o("10 成本加倍（每筆多 0.47%）", sim(od(), stop=stop, cost_mult=2))
        rz = [st(sim(od(pts(rnd_sig(sig, k, vmin), sc)), stop=stop)) for k in range(5)]
        res[lab + "_sell"] = {"主結果": st(base), "優化": opt, "隨機": {"年化": [x["年化"] for x in rz], "夏普": [x["夏普"] for x in rz]}, "目前持股": base.extra.get("open")}
        save_trades(lab, "只改賣出", base, names)
    f.write_text(json.dumps(res, ensure_ascii=False, default=float, indent=1), encoding="utf-8")


REPORT = [("newHigh", "創新高動能（上線）", ("現行：隔天開盤買、到期收盤賣", "隔天開盤買、到期隔天開盤賣", "隔天收盤買、到期收盤賣", "隔天收盤買、到期隔天開盤賣", "@1315"), "@1315",
           "每筆 1 單位，本金 11 單位，不複利", "不設停損；測過 −8%、−12%，夏普都變差"),
          ("nhLowdt", "大型低當沖比創 60 日新高（試行）", ("現行：隔天開盤買、到期收盤賣", "隔天開盤買、到期隔天開盤賣", "隔天收盤買、到期收盤賣", "隔天收盤買、到期隔天開盤賣", "@1315"), "隔天開盤買、到期隔天開盤賣",
           "10 格等權，每格＝本金 ÷ 10，複利", "−12%（維持）；測過不設、−8%"),
          ("theme", "族群點火（上線）", ("現行：隔天開盤買、到期收盤賣", "隔天開盤買、到期隔天開盤賣", "隔天收盤買、到期收盤賣", "隔天收盤買、到期隔天開盤賣", "回測口徑：訊號日收盤買、到期收盤賣（推播晚上才發，買不到）"), "隔天收盤買、到期隔天開盤賣",
           "每組 1 單位，本金 41 單位，不複利；最多時超過 41 組，要另備資金", "不設停損；測過 −8%、−12%，年化大減"),
          ("momo", "動能輪動（試行）", ("現行：隔天開盤買、隔天開盤賣", "隔天開盤賣、隔天收盤買", "訊號日收盤買、隔天開盤賣（13:15 判斷）"), "現行：隔天開盤買、隔天開盤賣",
           "5 檔、部位隨波動縮放（目標 40%），複利", "不設停損；測過 −8%、−12%，夏普都變差")]
N1315 = "13:15 判斷、訊號日收盤買、到期隔天開盤賣"


def real_md(r):
    """前視檢查＋真實 1 分 K 的比較"""
    o = ["", "## 1.5 盤中就能知道要買誰嗎（前視檢查，2026-12-23 使用者問）", "",
         "**可以。前一晚就能列出觀察名單，13:15 只看現價。查到 1 個前視問題，已修正。**", "",
         "| 條件 | 創新高動能 | 大型低當沖比新高 | 13:15 拿得到嗎 |", "|---|---|---|---|",
         "| 突破日的漲幅、成交量、族群龍頭、加權季線 | 用 | 不用 | 可以，1～3 天前就確定 |",
         "| 前高 | 前 250 天最高收盤 | 前 60 天最高收盤（不含今天） | 可以，前一晚確定 |",
         "| 現價守住或站上前高 | 用 | 用 | 可以，用 13:15 的價格 |", "| 收黑或十字星 | 現價 ≤ 開盤價 × 1.003 | 不用 | 可以 |",
         "| 5 日線 | 前 4 天收盤＋現價 | 不用 | 可以 |", "| 20 日均成交、股價 | 不用 | 到前一天為止 | 可以 |",
         "| 當沖比 | 不用 | 前一天的（當天的晚上才公布） | 可以 |",
         "| 月營收 | 用 | 不用 | **原本有前視**：截止日當天就用新月份，但公司可能晚上才公布。已改成隔天才算知道 |", "",
         "### 只用真實 1 分 K（2020-03 起，沒有任何模擬價格）", "",
         "樣本是「當天最高有碰到前高」的全部股票，不看收盤結果。兩版都在到期隔天開盤賣。", "",
         "| 策略 | 買點 | 夏普 | 年化 | DD | 筆數 | 每筆 | 勝率 |", "|---|---|---|---|---|---|---|---|"]
    for lab, nm in (("newHigh", "創新高動能"), ("nhLowdt", "大型低當沖比新高")):
        for k, v in r["真實1分K"][lab]["組合"].items():
            o.append(f"| {nm} | {k} | {v['夏普']:.2f} | {v['年化']:+.1f}% | {v['DD']:.1f}% | {v['n']:,} | {v['每筆']:+.2f}% | {v['勝率']:.1f}% |")
    o += ["", "同一筆訊號兩種買法都買得到時，直接相減（t 值以日期群集）：", "", "| 策略 | 期間 | 筆數 | 當天收盤買 | 隔天開盤買 | 差 | t | 當天較好的比例 |", "|---|---|---|---|---|---|---|---|"]
    for lab, nm in (("newHigh", "創新高動能"), ("nhLowdt", "大型低當沖比新高")):
        for k, v in r["真實1分K"][lab]["同筆比較"].items():
            o.append(f"| {nm} | {k} | {v['n']:,} | {v['當天收盤買']:+.2f}% | {v['隔天開盤買']:+.2f}% | {v['差']:+.2f}% | {v['t']:.1f} | {v['較好%']:.0f}% |")
    for lab, nm in (("newHigh", "創新高動能"), ("nhLowdt", "大型低當沖比新高")):
        v = r["真實1分K"][lab]
        d, m = v["新減舊"], v["13:15 對收盤"]
        o += ["", f"- **{nm}**：候選 {v['候選']:,} 筆，{v['有1分K']:,} 筆有可用的 1 分 K（{v['有1分K'] / v['候選'] * 100:.0f}%）。年化差 {d['年化差']:+.2f} 個百分點（95% 區間 {d['95%'][0]:+.2f}～{d['95%'][1]:+.2f}）。"
              f"13:15 和收盤判斷相同 {m['相同']:,} 筆、收盤後不符合 {m['收盤後不符合']} 筆、漏掉 {m['漏掉']} 筆。"]
    return o


def report():
    """result.json＋curves.json.gz＋entry_timing_debate.md → docs/research/entry_timing.md"""
    from bt.report import DOCS
    r = json.loads((OUTD / "result.json").read_text())
    cv = json.loads(gzip.decompress((OUTD / "curves.json.gz").read_bytes()))

    class Curve:
        def __init__(self, key, add):
            self.c, self.add = cv[key], add

        def rets(self):
            ds = sorted(self.c)
            return {q: (self.c[q] - self.c[p]) / (1 if self.add else self.c[p]) for p, q in zip(ds, ds[1:])}

    def diff(lab, a, c):
        d = bdiff(Curve(f"{lab}|{a}", lab in ("newHigh", "theme")), Curve(f"{lab}|{c}", lab in ("newHigh", "theme")))
        return f"{d['年化差']:+.2f}（{d['95%'][0]:+.2f}～{d['95%'][1]:+.2f}）"

    def get(lab, nm):
        return r[f"{lab}_1315"]["主結果（抽樣 0）"] if nm == "@1315" else r[lab]["比較"][nm]
    f2 = lambda x: "—" if x is None else f"{x:.2f}"  # noqa: E731
    row = lambda nm, v: f"| {nm} | {f2(v['夏普'])} | {v['年化']:+.1f}% | {v['DD']:.1f}% | {v['n']:,} | {v['每筆']:+.2f}% | {v['勝率']:.1f}% | {f2(v['IS']['夏普'])}／{f2(v['OOS']['夏普'])} |"  # noqa: E731
    head = "| 版本 | 夏普 | 年化 | DD | 筆數 | 每筆 | 勝率 | 樣本內／外夏普 |\n|---|---|---|---|---|---|---|---|"
    o = ["# 做多波段：收盤買、早盤賣有沒有比較好（entry_timing）", "",
         "> 程式 `scripts/research_entry_timing.py`（calc → charts → report）・資料截止 " + r["資料"]["期間"][1], "", "## 1. 結論", "",
         "**「賣早盤」成立而且最穩；「隔天收盤買」多數策略沒有比較好；訊號當天收盤買只對創新高動能有幫助。**", "",
         "- **創新高動能**：13:15 判斷、當天收盤買，到期隔天開盤賣。只用真實 1 分 K 重驗也成立（1.5 節）。",
         "- **大型低當沖比新高**：只把賣出改成到期隔天開盤，買點不變。",
         "- **族群點火**：改成隔天收盤買、到期隔天開盤賣，夏普略升、年化持平。原本回測寫「訊號日收盤買」，但通知 21:00 才發，那個價格買不到。",
         "- **動能輪動、出量做多、底部訊號**：不改。", "- **2026-12-23 使用者決定上線**，規格在 `docs/research/entry_timing_live.md`。", "",
         "### 買點和賣點各貢獻多少（年化差，百分點；括號是 95% 區間，跨過 0 就是不能確定）", "",
         "| 策略 | 只改賣出（到期隔天開盤） | 再改成隔天收盤買 | 再改成 13:15 判斷、當天收盤買 |", "|---|---|---|---|"]
    sell = "隔天開盤買、到期隔天開盤賣"
    for lab, nm in (("newHigh", "創新高動能"), ("nhLowdt", "大型低當沖比新高"), ("theme", "族群點火")):
        cur = "現行：隔天開盤買、到期收盤賣"
        o.append(f"| {nm} | {diff(lab, cur, sell)} | {diff(lab, sell, '隔天收盤買、到期隔天開盤賣')} | {diff(lab, sell, N1315) if lab != 'theme' else '晚上才有訊號，不能做'} |")
    o += real_md(r)
    o += ["", "## 2. 關鍵數值", ""]
    for lab, name, vs, pick, cap, stop in REPORT:
        o += [f"### {name}", "", head]
        for nm in vs:
            o.append(row("13:15 判斷、當天收盤買、到期隔天開盤賣" if nm == "@1315" else nm, get(lab, nm)))
        b0 = r["基準"]["0050（還原含息）"]["2014-01-06" if lab == "nhLowdt" else "2012-01-02"]
        o += ["", f"對照 0050 含息：夏普 {b0['夏普']:.2f}、年化 {b0['年化']:+.1f}%、DD {b0['DD']:.1f}%", ""]
        if lab in ("newHigh", "nhLowdt"):
            q = r[f"{lab}_1315"]["五次抽樣"]
            o += [f"13:15 版抽樣 5 次：夏普 {min(q['夏普']):.2f}～{max(q['夏普']):.2f}（中位 {np.median(q['夏普']):.2f}）、年化中位 {np.median(q['年化']):+.1f}%、DD 最差 {min(q['DD']):.1f}%。", ""]
        if lab == "momo":
            q = r["momo"]["五個檢查日"]
            o += ["換股日換成五個不同起點，平均夏普：" + "、".join(f"{nm} {np.mean(q[nm]['夏普']):.2f}" for nm in vs) + "。只看一個起點會誤判。", ""]
        o += ["| 項目 | 原本 | 上線版（2026-12-23） |", "|---|---|---|"]
        a, c = get(lab, vs[0]), get(lab, pick)
        h = lambda v: f"平均 {v['持有'][0]:.1f}、中位 {v['持有'][1]:.0f}、最長 {v['持有'][2]:.0f} 個交易日"  # noqa: E731
        o += [f"| 買賣時點 | {vs[0]} | {'不改' if pick == vs[0] else '13:15 判斷、當天收盤買、到期隔天開盤賣' if pick == '@1315' else pick} |", f"| 預計使用資金 | {cap}；平均使用率 {a['資金使用']:.0f}% | 同左；平均使用率 {c['資金使用']:.0f}% |",
              f"| 預計持倉天數 | {h(a)} | {h(c)} |", f"| 停損機制 | {stop} | 同左 |", f"| 每筆中位／最差 | {a['中位']:+.2f}%／{a['最差']:.1f}% | {c['中位']:+.2f}%／{c['最差']:.1f}% |",
              f"| 最長回撤、連虧 | {a['回撤天數']} 個交易日、{a['連虧']} 筆 | {c['回撤天數']} 個交易日、{c['連虧']} 筆 |", f"| 每年筆數 | {a['每年筆數']:.0f} | {c['每年筆數']:.0f} |",
              "| 逐年報酬 | " + "、".join(f"{y} {v:+.0f}%" for y, v in a["逐年"].items()) + " | " + "、".join(f"{y} {v:+.0f}%" for y, v in c["逐年"].items()) + " |", "",
              f"![權益曲線、回撤、逐年報酬](img/entry_timing_{lab}.png)", ""]
        fs = sorted(p.name for p in OUTD.glob(f"{lab}_*_trades.csv"))
        o += ["逐筆持股明細（`data/research/entry_timing/`）：" + "、".join(f"`{x}`" for x in fs), ""]
    o += ["### 已經符合原則的策略", "", head]
    o += [row(f"出量做多：{k}", v) for k, v in r["volsurge"].items() if "夏普" in v]
    bt_ = r["bottom"]
    o += ["", f"底部訊號（買 0050，{bt_['n']} 次）：訊號日收盤→隔天開盤 {bt_['訊號日收盤→隔天開盤']['avg']:+.2f}%（t {bt_['訊號日收盤→隔天開盤']['t']:.1f}），收盤買合理；"
          f"出場日盤中 {bt_['出場日開盤→收盤']['avg']:+.2f}%（t {bt_['出場日開盤→收盤']['t']:.1f}），改賣早盤沒有證據。", "",
          "## 3. 「開高走低」成立嗎", "", "**個股平均成立，但不是多數日子都開高走低；0050 不成立。**（2012 年起，依日期平均）", "",
          "- 全部可交易股：隔夜 +0.298%（t 20.1）、日內 −0.241%（t −12.9）。開高的比例 63.3%，開高後收黑 57.1%，「開高又收黑」占全部 36.2%。2012～2026 每年隔夜都正、日內都負。",
          "- 前一天創 60 日新高的股票：+0.565%／−0.337%；前一天漲 5% 以上：+0.95%／−0.55%。",
          "- 0050：隔夜 +0.056%（t 3.7）、日內 +0.006%（t 0.4），開高後收黑 43.4%。", "",
          "| 策略買賣的股票 | 進場日隔夜 | 進場日盤中 | 出場日盤中 | 出場後隔夜 |", "|---|---|---|---|---|"]
    for lab, name, *_ in REPORT:
        x = r["同批交易拆解"][lab]
        g = lambda k: f"{x[k]['全期']['avg']:+.2f}%（t {x[k]['全期']['t']:.1f}）"  # noqa: E731
        o.append(f"| {name} | " + " | ".join(g(k) for k in ("進場日隔夜（前收→開盤）", "進場日盤中（開盤→收盤）", "出場日盤中（開盤→收盤）", "出場隔夜（收盤→隔天開盤）")) + " |")
    o += ["", "- **交易想法**：散戶一早搶進、盤中獲利了結，報酬集中在隔夜；所以賣在早盤、買在尾盤。",
          "- **經濟意涵**：開盤追價的人付出溢價（推測）；當沖客不留倉，盤中要平掉（推測）。當沖稅費和隔夜跳空風險讓這個差距沒有被套利掉（推測）。盤中買盤變強或隔夜跳空變負時會失效。", "",
          "## 4. 回測框架與資料檢核", "", f"- 資料：Yahoo 還原日線。{r['資料']['檢核']}。1 分 K {r['資料']['1分K股日']:,} 個股日。",
          "- 期間：2012 年起（大型低當沖比新高 2014 年起）；樣本內到 2019-12-31（動能輪動到 2018-12-31）。原策略挑選時看過樣本外，所以不是全新資料。",
          "- 新舊版用同一批訊號、同一段期間，只換買賣時點；成本每筆 0.471%；漲停買不到、跌停賣不掉都有算。",
          "- 對帳：大型低當沖比新高原程式夏普 0.94／842 筆，本程式 0.96／843 筆；動能輪動原程式夏普 1.17／年化 42.7%，本程式 1.17／42.8%。",
          "- 偏差：只有現在還掛牌的股票（存活者偏差），影響多大不知道。", "",
          "### 上線門檻（`bt/validate.py`）", "", "| 版本 | 全期 ≥ 0.8 | 樣本外 ≥ 0.5 | 外／內 ≥ 0.5 | 成本加倍年化 > 0 | 三段都 > 0 | 換持有天數最多掉 30% | 贏隨機 | ≥ 100 筆 |", "|---|---|---|---|---|---|---|---|---|"]
    g = V.GATE
    for nm, v, opt, rd in (*((f"{x} 只改賣出", r[f"{k}_sell"]["主結果"], r[f"{k}_sell"]["優化"], r[f"{k}_sell"]["隨機"]) for k, x in (("newHigh", "創新高動能"), ("nhLowdt", "大型低當沖比新高"))),
                           ("創新高動能 13:15 版", get("newHigh", "@1315"), r["newHigh_1315"]["優化"], r["newHigh_1315"]["隨機"]),
                           ("大型低當沖比新高 13:15 版", get("nhLowdt", "@1315"), r["nhLowdt_1315"]["優化"], r["nhLowdt_1315"]["隨機"]),
                           ("族群點火 隔天收盤買、隔天開盤賣", get("theme", "隔天收盤買、到期隔天開盤賣"), r["theme"]["優化"], r["theme"]["隨機"]["隔天收盤買、到期隔天開盤賣"])):
        c2 = next(x for k, x in opt.items() if k.startswith("10 成本加倍"))
        pm = min(x["夏普"] for k, x in opt.items() if "持有 " in k)
        t = [(v["夏普"] >= g["sharpe_full"], f2(v["夏普"])), (v["OOS"]["夏普"] >= g["sharpe_oos"], f2(v["OOS"]["夏普"])), (v["OOS"]["夏普"] / v["IS"]["夏普"] >= g["oos_ratio"], f2(v["OOS"]["夏普"] / v["IS"]["夏普"])),
             (c2["年化"] > 0, f"{c2['年化']:+.1f}%"), (all(p["年化"] > 0 for p in v["parts"].values()), "／".join(f"{p['年化']:+.0f}%" for p in v["parts"].values())),
             (pm >= v["夏普"] * (1 - g["param_drop"]), f"最低 {pm:.2f}"), (v["年化"] - np.mean(rd["年化"]) >= g["random_edge"] * np.std(rd["年化"]), f"隨機平均 {np.mean(rd['年化']):+.1f}%"), (v["n"] >= g["min_trades"], f"{v['n']:,}")]
        o.append(f"| {nm} | " + " | ".join(("✓ " if a else "✗ ") + b_ for a, b_ in t) + " |")
    o += ["", "## 5. 10 個優化點（全部實測）", ""]
    for key, name in (("newHigh_sell", "創新高動能：隔天開盤買、到期隔天開盤賣"), ("nhLowdt_sell", "大型低當沖比新高：建議版（隔天開盤買、到期隔天開盤賣）"),
                      ("newHigh_1315", "創新高動能：上線版（13:15 判斷、當天收盤買、到期隔天開盤賣）"), ("nhLowdt_1315", "大型低當沖比新高：以 13:15 判斷、當天收盤買為底"),
                      ("newHigh", "創新高動能：以隔天收盤買、隔天開盤賣為底"), ("nhLowdt", "大型低當沖比新高：以隔天收盤買、隔天開盤賣為底"),
                      ("theme", "族群點火：以隔天收盤買、隔天開盤賣為底"), ("momo", "動能輪動：以隔天收盤買為底")):
        o += [f"### {name}", "", head] + [row(k, v) for k, v in r[key]["優化"].items()] + [""]
    o += [(DOCS / "entry_timing_debate.md").read_text().rstrip(), "", "## 10. 歷史案例", "", (DOCS / "entry_timing_cases.md").read_text().rstrip(), ""]
    (DOCS / "entry_timing.md").write_text("\n".join(o))


if __name__ == "__main__":
    {"charts": charts, "report": report, "sellonly": sellonly, "need": need, "recheck": recheck}.get(" ".join(sys.argv[1:]), calc)()
