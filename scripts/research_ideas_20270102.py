#!/usr/bin/env python3
"""
每日深度研究 2027-01-02：漲停買不到、跟著漲的同伴，隔天當沖放空（dt_spillfade）

現象掃描（scripts/research_phenomena.py spill_dn、spill_up，各 1,566 格、共 3,132 格）：
  spill_dn（跌停賣不掉 → 賣同伴）：過 6 格、隨機約 4.2 格 → 沒有現象
  spill_up（漲停買不到 → 買同伴）：過 41 格，全部是「之後走弱」，其中 37 格是隔天開→收；不加條件隔天跳空 +0.15%／+0.12%、開→收 −0.29%／−0.18%
  取一格做策略：隔天開→收 × 成交值 ≥ 10 億 × 已經跟漲 ≥ 2%，樣本內 −0.71%（41 格裡 |月 t| 前幾大、量夠大才借得到券、空得到），樣本外 −0.33%
格子用樣本內挑，但掃描表同時列出樣本外 → 標樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；cmin 0.4、rise 2%、val 10 億、最多 5 檔；鄰近 cmin 0.3／0.4／0.5、rise 1%／2%／3%、val 5 億／10 億／20 億
  停損昨收 +7.5%（規定）；處置中、除息前後暫停先賣後買、沒有融資券資格的不做；同一天太多檔時 20 日均成交大的優先
  最重要的反問：是「漲停股的同伴」才跌，還是大型股當天漲 ≥ 2% 隔天本來就開高走低？→ 比同一天、當天漲幅／20 天漲幅／成交值／振幅最像、但不是同伴的 5 檔
用法：python scripts/research_ideas_20270102.py
輸出：docs/research/dt_spillfade.md、data/research/ideas/20270102_dt.json
"""
from __future__ import annotations

import bisect
import glob
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50 as DT50  # noqa: E402  共用：不能先賣後買的日子
import research_ideas_20261224 as D24  # noqa: E402  共用：處置、錯價過濾、事件統計、逐筆檢查
import research_ideas_20261225 as D25  # noqa: E402  共用：官方日線
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20270102_dt.json"
STOP = ("prev", 0.075)

DT = Spec(
    id="dt_spillfade", name="漲停股的大型同伴跟漲後，隔天放空（當沖空）", kind="daytrade",
    idea="今天有股票漲停、買不到，想追的人改買走勢最像的大型股。這些同伴自己沒有漲停，隔天開盤還有人追 → 隔天開盤空、收盤補。",
    economics="誰虧錢給你：買不到漲停、退而求其次去追同伴的短線客。"
              "為什麼沒被套利掉：每天的名單要自己算走勢相關；盤中放空有軋空風險，每筆賺得薄。"
              "什麼情況會失效：題材是真的，同伴隔天也漲停；大多頭時追價的人源源不絕。",
    hypothesis="買不到漲停的錢推高同伴，沒有消息支撐，隔天開高走低",
    factors=[("今天有股票收漲停，和它 60 天走勢相關 ≥ 0.4、最像的 5 檔", "買不到漲停的人會找最像的買（推測）", "@@F1@@"),
             ("同伴今天已經漲 ≥ 2%、自己沒漲停", "看得到追價的錢真的進來了（推測）", "@@F2@@"),
             ("20 日均成交 ≥ 10 億", "大錢換得過去，也比較空得到、滑價小", "@@F3@@"),
             ("同一天太多檔時，20 日均成交大的優先，最多 5 檔", "只是比較好成交，不是選股因子", "@@F4@@"),
             ("不在處置中、不在除息前後暫停先賣後買的日子、有融資券", "交易限制，不是選股因子", "@@F5@@")],
    universe="上市櫃普通股、20 日均成交 ≥ val、收盤 ≥ 10 元；進場日要能先賣後買",
    entry="收盤後算：今天收漲停的股票（20 日均成交 ≥ 5000 萬、不在處置中），各取 60 天超額報酬相關 ≥ cmin 的前 5 檔；"
          "同伴今天漲 ≥ rise、沒收漲停 → 隔天開盤空；開盤漲停或跌停不空；最多 5 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（碰到就補）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天晚上決定、開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲；另用 1 分 K 看 09:01、09:05 才空差多少",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/disposal_hist.json（處置公告，2012 起）", "data/research/margin_stock*.json.gz（融資融券，判斷有沒有信用交易資格）",
          "data/research/intraday_1m（1 分 K，只有部分股票、部分日子）"],
    start="2014-07-01", is_end=IS_END, params={"cmin": 0.4, "rise": 0.02, "val": 1e9},
    grid={"cmin": [0.3, 0.4, 0.5], "rise": [0.01, 0.02, 0.03], "val": [5e8, 1e9, 2e9]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 5 檔；沒有訊號的日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20270102.py",
    oos_clean=False, notes=["格子用樣本內挑，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,132 格（隨機約 8.5 格是運氣），通過 6＋41 格"])


def canshort() -> np.ndarray:
    """第 t 天晚上看，t+1 可以先賣後買（不在處置中、不在暫停先賣後買期間、有融資券）"""
    if "CANS" not in G:
        DT50.setup()
        ns = DT50.no_short()                                       # 以進場日為準
        G["CANS"] = ~D24.next_disposal() & ~np.vstack([ns[1:], np.ones((1, ns.shape[1]), bool)])
    return G["CANS"]


def nolimit() -> np.ndarray:
    F = N.feats()
    return ~b(G["C"] >= F["lu"]) & ~b(G["C"] <= F["ld"])


def ev(cmin=0.4, rise=0.02, val=1e9, who="peer", k=5, rmax=9.0, filt=True) -> np.ndarray:
    """who：peer 同伴（本體）｜lock 至少一檔來源量縮鎖死｜vol 來源都有量｜mg 來源融資占股本 ≥ 5%｜n2 來源 ≥ 2 檔｜non 不是同伴（對照，連相關 ≥ 0.3 的都不算）｜any 不看是不是同伴"""
    F = N.feats()
    with np.errstate(invalid="ignore"):
        S = b(F["val20"] >= val) & b(F["r1"] >= rise) & b(F["r1"] < rmax) & nolimit() & N.liquid(False) & D24.clean(1)
    if who == "non":
        S = S & ~PH.limit_peers(True, cmin=0.3)["E"] & PH.limit_peers(True)["E"].any(1)[:, None]
    elif who != "any":
        P = PH.limit_peers(True, k=k, cmin=cmin)
        S = S & P["E"]
        S = S & {"peer": True, "lock": P["LOCK"], "vol": ~P["LOCK"], "mg": P["MG"] >= 0.05, "n2": P["N"] >= 2}[who]
    return S & canshort() if filt else S


def cond(name: str) -> np.ndarray:
    F, O, C, tw = N.feats(), G["O"], G["C"], G["TW"]
    one = np.ones(C.shape, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        if name.startswith("gap"):
            g = np.vstack([O[1:] / G["REF"][1:] - 1, np.full((1, C.shape[1]), np.nan)])
            return b({"gapup": g > 0, "gapdn": g <= 0, "gap3": (g > 0) & (g <= 0.03)}[name])
        d = np.r_[np.nan, tw[1:] / tw[:-1] - 1][:, None] * one
        R = PH.dt_ratio()
        return b({"up": (tw > F["tw_ma60"])[:, None] & one, "down": (tw <= F["tw_ma60"])[:, None] & one, "twdn": d < 0, "twup": d >= 0,
                  "red": C > O, "black": C <= O, "r20up": F["r20"] > 0, "r20dn": F["r20"] <= 0, "dt40": R >= 0.4, "dt20": R < 0.2}[name])


def score(rank="val"):
    F = N.feats()
    x = {"val": F["val20"], "small": -F["val20"], "r1": F["r1"], "r20": F["r20"]}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=(), stop=STOP, rank="val", lag=0, side="short", top=5, **kw):
    S = ev(**{**p, **kw})
    for f in flt:
        S = S & cond(f)
    sg, sc = N.prev(S), N.prev(score(rank))
    for _ in range(lag):
        sg, sc = N.prev(sg), N.prev(sc)
    r = N.dt_sim(sg, sc, side, cost_mult=cost_mult, stop=stop, top=top, start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "空" if side == "short" else "多"
    return r


# ------------------------------------------------------------------ 事件層級（全部事件；數字是股價方向，負的對放空有利，沒扣成本）
def event_checks() -> dict:
    O, H, L, C, A, VAL, BAD = (G[k] for k in ("O", "H", "L", "C", "A", "VAL", "BAD"))
    F, T, X = N.feats(), len(G["C"]), {}
    days = np.array(G["days"])
    t0 = bisect.bisect_left(G["days"], DT.start)
    with np.errstate(invalid="ignore", divide="ignore"):
        oc, on = np.where(BAD, np.nan, C / O - 1), np.where(BAD, np.nan, O / G["REF"] - 1)
        amp = N.P.rmean(np.where(BAD, np.nan, (H - L) / G["REF"]), 20, 15)
        oc = np.where(b(O >= F["lu"] - 1e-9) | b(O <= F["ld"] + 1e-9), np.nan, oc)      # 開盤漲跌停空不到
    U = N.liquid(False)
    u = N.prev(U) & ~BAD
    pool, pon = np.nanmean(np.where(u, oc, np.nan), axis=1), np.nanmean(np.where(u, on, np.nan), axis=1)
    lv, red = np.log(np.maximum(np.nan_to_num(F["val20"], nan=1), 1)), b(C > O)
    nx = np.vstack([oc[1:], np.full((1, C.shape[1]), np.nan)])       # 第 t 列＝t+1 的開→收

    def pick(m):
        m = m & np.isfinite(nx)
        m[:t0] = False
        return np.nonzero(m)

    def matched(t, j, among):
        """同一天，當天漲幅、20 天漲幅、成交值、20 天平均振幅最像、當天同樣收紅或收黑的 5 檔"""
        out, dist = np.full(len(t), np.nan), np.full(len(t), np.nan)
        for i, (a, c) in enumerate(zip(t, j)):
            ps = np.flatnonzero(among[a] & np.isfinite(nx[a]) & np.isfinite(F["r20"][a]) & np.isfinite(amp[a]) & (red[a] == red[a, c]))
            if len(ps) < 10 or not np.isfinite(F["r20"][a, c] + amp[a, c]):
                continue
            z = (((F["r1"][a, ps] - F["r1"][a, c]) / 0.01) ** 2 + ((F["r20"][a, ps] - F["r20"][a, c]) / 0.10) ** 2
                 + (lv[a, ps] - lv[a, c]) ** 2 + ((amp[a, ps] - amp[a, c]) / 0.01) ** 2)
            q = ps[np.argsort(z)[:5]]
            out[i], dist[i] = nx[a, q].mean(), np.sqrt(np.sort(z)[:5].mean())
        return out, dist

    E = ev()
    t, j = pick(E)
    r, d = nx[t, j], days[t]
    X["事件數"], X["每年"], X["有訊號的天數"] = int(len(t)), dict(sorted(Counter(a[:4] for a in d).items())), int(len(set(t)))
    X["隔天開→收 毛報酬"], X["減同日股池"] = D24.stat(t, r), D24.stat(t, r - pool[t + 1])
    X["隔夜跳空（減股池）"] = D24.stat(t, on[t + 1, j] - pon[t + 1])
    X["同日股池自己開→收"] = D24.stat(np.arange(t0, T - 1), pool[t0 + 1:])
    notpeer = U & nolimit() & ~PH.limit_peers(True, cmin=0.3)["E"] & canshort()
    m, dist = matched(t, j, notpeer)
    X["配對對照（同日、條件最像、不是同伴）"], X["減掉配對對照"] = D24.stat(t, m), D24.stat(t, r - m)
    X["配對距離中位"] = float(np.nanmedian(dist))
    lab = [("同伴（採用）", {}), ("不是同伴（同樣 ≥ 10 億、漲 ≥ 2%）", {"who": "non"}), ("漲停股至少一檔量縮鎖死", {"who": "lock"}), ("漲停股都有量", {"who": "vol"}),
           ("漲停股融資占股本 ≥ 5%", {"who": "mg"}), ("同時是 ≥ 2 檔漲停股的同伴", {"who": "n2"}), ("還沒跟漲（−2%～+2%）", {"rise": -0.02, "rmax": 0.02}),
           ("跟漲 2～4%", {"rmax": 0.04}), ("跟漲 4～6%", {"rise": 0.04, "rmax": 0.06}), ("跟漲 ≥ 6%", {"rise": 0.06}), ("只取最像的 1 檔", {"k": 1}),
           ("相關 ≥ 0.5", {"cmin": 0.5}), ("相關 ≥ 0.6", {"cmin": 0.6}), ("成交值 2～10 億以上都算", {"val": 2e8}), ("做不到先賣後買的也算", {"filt": False})]
    for nm, kw in lab:
        a, c = pick(ev(**kw))
        X["條件：" + nm] = D24.stat(a, nx[a, c] - pool[a + 1])
    # 配對後：鎖死 vs 有量（溢出機制的直接檢定）
    lk = PH.limit_peers(True)["LOCK"][t, j]
    X["減配對：量縮鎖死"], X["減配對：有量"] = D24.stat(t[lk], (r - m)[lk]), D24.stat(t[~lk], (r - m)[~lk])
    for nm, c in (("季線上", "up"), ("季線下", "down"), ("訊號日加權跌", "twdn"), ("訊號日加權漲", "twup"), ("同伴收紅", "red"), ("同伴收黑或平", "black"), ("隔天開高", "gapup"),
                  ("隔天開低或平", "gapdn"), ("當沖比 ≥ 40%", "dt40"), ("當沖比 < 20%", "dt20"), ("20 天漲", "r20up"), ("20 天跌", "r20dn")):
        s = cond(c)[t, j]
        X["分組：" + nm] = {"減股池": D24.stat(t[s], (r - pool[t + 1])[s]), "減配對": D24.stat(t[s], (r - m)[s])}
    X["逐年（減股池／減配對，%）"] = {y: [round(float(np.nanmean((q)[np.char.startswith(d, y)])) * 100, 2) for q in (r - pool[t + 1], r - m)] for y in sorted({x[:4] for x in d})}
    for h in (1, 2, 3, 5):                                          # 之後每一天的開→收，看是不是只有第一天
        k = t + h < T
        X[f"第 {h} 天開→收減股池"] = D24.stat(t[k], oc[t[k] + h, j[k]] - pool[t[k] + h])
    # 隔天的同伴自己有沒有漲停（風險）
    X["隔天收漲停的比例%"] = float(b(C >= F["lu"])[t + 1, j].mean() * 100)
    X["隔天碰到昨收 +7.5% 的比例%"] = float(b(H >= G["REF"] * 1.075)[t + 1, j].mean() * 100)
    X["進場日成交金額（億）p10／p50"] = [float(np.nanpercentile(VAL[t + 1, j], z)) / 1e8 for z in (10, 50)]
    return X


def m1_entry(res) -> dict:
    """有 1 分 K 的交易：開盤／09:01／09:05 空，同樣抱到收盤、停損昨收 +7.5%（進場後 1 分 K 最高碰到才算）、扣成本；同一批交易互比"""
    want = {(x["in"], x["code"]): x for x in res.trades}
    ci, out, dd = {c: j for j, c in enumerate(G["codes"])}, [], []
    for f in sorted(glob.glob(str(N.P.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
            d, code = k.split("|")
            x = want.get((d, code))
            if not x or not v or not v[1]:
                continue
            t, j = G["di"][d], ci[code]
            px = lambda q: v[0] * (1 + q / 10000)  # noqa: E731
            bars = [z for z in v[1] if z[0] <= 270]
            if len(bars) < 100 or abs(px(bars[0][1]) / x["open"] - 1) > 0.02:    # 1 分 K 和日線價格基準要對得上
                continue
            row = []
            for m in (0, 1, 5):
                q = [z for z in bars if z[0] >= m]
                e = x["open"] if m == 0 else px(q[0][1])
                sp = G["REF"][t, j] * 1.075
                hit = next((z for z in q if px(z[2]) >= sp), None) if e < sp else None
                row.append(np.nan if e >= sp else -((max(sp, px(hit[1])) if hit else G["C"][t, j]) / e - 1) - 0.0023)
            out.append(row)
            dd.append(d)
    a = np.array(out)
    if not len(a):
        return {"有 1 分 K": 0}
    ok = np.isfinite(a).all(1)
    a, dd = a[ok] * 100, np.array(dd)[ok]
    f = lambda s: {"n": int(s.sum()), **{k: round(float(a[s, i].mean()), 3) for i, k in enumerate(("開盤", "09:01", "09:05"))}}  # noqa: E731
    return {"有 1 分 K": int(len(a)), "全部": len(want), "每筆淨報酬%": f(np.ones(len(a), bool)), "逐年": {y: f(np.char.startswith(dd, y)) for y in sorted({x[:4] for x in dd})}}


def overlap(res) -> dict:
    """和其他當沖空策略：同日同檔的比例、每日報酬相關（只算兩邊都有交易的日子）、別的策略沒選到的那些每筆（OVL 是現行或追蹤中的）"""
    mine, out, seen = {(x["code"], x["in"]): x["ret"] * 100 for x in res.trades}, {}, set()
    day = lambda z: {d: float(np.mean(v)) for d, v in _by(z).items()}  # noqa: E731
    a = day(mine)
    for nm, f in OVL:
        p = N.P.DATA / "research" / "reports" / f"{f}_trades.csv"
        if not p.exists():
            continue
        rows = [r.split(",") for r in p.read_text(encoding="utf-8-sig").splitlines()]
        h = rows[0]
        i, k, m = h.index("代號"), h.index("日期" if "日期" in h else "進場日"), next(x for x, c in enumerate(h) if c.startswith("報酬%"))
        o = {(q[i], q[k]): float(q[m]) for q in rows[1:] if len(q) > m}          # 這些策略都只放空
        c = day(o)
        ds = sorted(set(a) & set(c))
        out[nm] = {"同日同檔%": round(100 * len(set(mine) & set(o)) / len(mine), 1), "相關": round(float(np.corrcoef([a[d] for d in ds], [c[d] for d in ds])[0, 1]), 2) if len(ds) > 30 else None,
                   "共同天數": len(ds)}
        seen |= set(o)
    k = np.array([x in seen for x in mine])
    r, d = np.array(list(mine.values())), np.array([x[1] for x in mine])
    f = lambda s: {"n": int(s.sum()), "每筆%": round(float(r[s].mean()), 3)} if s.any() else None  # noqa: E731
    w = d >= "2020-06-01"                                           # 其他策略的 09:05 明細從 2020-06 開始
    out["2020-06 起：別的策略也有的"], out["2020-06 起：只有這個策略有的"] = f(k & w), f(~k & w)
    return out


def as_factor() -> dict:
    """看過第一次結果才加做：既有當沖空策略的逐筆明細裡，前一天是「漲停股同伴」的 vs 不是的，每筆淨報酬差多少（同日差＝同一天兩組都有才算）"""
    E, ci, out = PH.limit_peers(True)["E"], {c: j for j, c in enumerate(G["codes"])}, {}
    for nm, f in OVL:
        p = N.P.DATA / "research" / "reports" / f"{f}_trades.csv"
        if not p.exists():
            continue
        rows = [r.split(",") for r in p.read_text(encoding="utf-8-sig").splitlines()]
        h = rows[0]
        i, k, m = h.index("代號"), h.index("日期" if "日期" in h else "進場日"), next(x for x, c in enumerate(h) if c.startswith("報酬%"))
        A = [(q[k], float(q[m]), E[G["di"][q[k]] - 1, ci[q[i]]]) for q in rows[1:] if len(q) > m and q[k] in G["di"] and q[i] in ci]
        d, y, e = (np.array(x) for x in zip(*A))
        z = {f"{a}{lab}": {"n": int((s & w).sum()), "每筆%": round(float(y[s & w].mean()), 2)} for a, s in (("同伴", e), ("不是同伴", ~e))
             for lab, w in (("～2022", d < "2023"), ("2023～", d >= "2023")) if (s & w).sum() >= 20}
        ds = np.array([y[w & e].mean() - y[w & ~e].mean() for w in (d == a for a in np.unique(d[e])) if (w & ~e).any()])
        z["同日差%"], z["t"], z["天數"] = round(float(ds.mean()), 2), round(float(ds.mean() / (ds.std(ddof=1) / len(ds) ** 0.5)), 1), len(ds)
        out[nm] = z
    return out


def _by(z) -> dict:
    g = {}
    for (c, d), v in z.items():
        g.setdefault(d, []).append(v)
    return g


def rhythm(res) -> dict:
    """最長連虧天數、同時幾檔、拿掉最好 5% 後樣本內外每筆、股池部分有多大"""
    dd = sorted(d for d in {x["in"] for x in res.trades})
    g = {d: 0.0 for d in dd}
    for x in res.trades:
        g[x["in"]] += x["ret"]
    run_, best = 0, 0
    for d in dd:
        run_ = run_ + 1 if g[d] < 0 else 0
        best = max(best, run_)
    out = {"有交易的天數": len(dd), "最長連虧天數": best, "每天檔數": dict(sorted(Counter(Counter(x["in"] for x in res.trades).values()).items()))}
    for nm, s in (("樣本內", lambda d: d <= IS_END), ("樣本外", lambda d: d > IS_END)):
        r = np.sort([x["ret"] * 100 for x in res.trades if s(x["in"])])
        out["拿掉最好 5% 每筆%：" + nm] = round(float(r[:-max(1, len(r) // 20)].mean()), 3)
    return out


OVL = [("股性黑K", "dt_blackbody_0905"), ("隔夜強日內弱", "dt50_h1_0905"), ("人氣王收紅", "dt50b_hot_0905"), ("當沖比暴增", "dt50_v1x_0905"), ("超高當沖比收紅", "dt50_s3_0905"),
       ("比同類股多漲太多", "dt50_x7_0905"), ("價漲量縮", "dt50_v3_0905"), ("族群弱勢", "live_gweak")]
VAR = [("只做漲停股量縮鎖死的", {"who": "lock"}), ("只做漲停股有量的", {"who": "vol"}), ("對照：不是同伴，同樣 ≥ 10 億、漲 ≥ 2%", {"who": "non"}), ("只做漲停股融資占股本 ≥ 5%", {"who": "mg"}),
       ("只做同時是 ≥ 2 檔漲停股的同伴", {"who": "n2"}), ("還沒跟漲的（−2%～+2%）", {"rise": -0.02, "rmax": 0.02}), ("只取最像的 1 檔", {"k": 1}),
       ("只做隔天開高", {"flt": ("gapup",)}), ("只做隔天開高 0～3%", {"flt": ("gap3",)}), ("只做隔天開低或平", {"flt": ("gapdn",)}), ("只做訊號日加權下跌", {"flt": ("twdn",)}),
       ("只做訊號日加權上漲", {"flt": ("twup",)}), ("只在加權季線上", {"flt": ("up",)}), ("只在加權季線下", {"flt": ("down",)}), ("只做同伴收紅", {"flt": ("red",)}),
       ("只做同伴收黑或平", {"flt": ("black",)}), ("只做當沖比 ≥ 40%", {"flt": ("dt40",)}), ("最多 3 檔", {"top": 3}), ("最多 10 檔", {"top": 10}),
       ("改成當天漲最多的優先", {"rank": "r1"}), ("改成成交值小的優先", {"rank": "small"}), ("晚一天才空", {"lag": 1}), ("不設停損", {"stop": None}), ("停損：開盤價 +5%", {"stop": ("open", 0.05)}),
       ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("進出各多付 0.2% 滑價", {"cost_mult": 1 + 0.004 / 0.0023}),
       ("反過來：隔天開盤做多（不停損）", {"side": "long", "stop": None})]


def main():
    X, res = event_checks(), {}
    base = run(DT.params)
    for label, kw in VAR:
        r = run(DT.params, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    X["組合逐筆"], X["採用版停損"] = D24.trade_checks(base, 1), D24.stop_stat(base)
    X["官方日線比對"], X["1 分 K 進場時間"] = D25.official(base), m1_entry(base)
    X["和其他當沖策略"] = overlap(base)
    X["節奏"] = rhythm(base)
    X["當成既有策略的加分條件"] = as_factor()
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "（判讀中，數字見下表）", "opt": [("相關門檻 0.3／0.4／0.5、當天漲幅 1%／2%／3%、成交值 5／10／20 億", "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "（判讀中）", "cases": cs}
    oc = X["官方日線比對"]
    N.main_for(DT, run, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    main()
