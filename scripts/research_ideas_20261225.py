#!/usr/bin/env python3
"""
每日深度研究 2026-12-25：融券戶被迫買回，兩個做法各跑一次八步驗證
  dt_squeezefade：軋空回補（融券 3 天大減、股價 3 天大漲）的隔天開盤放空、收盤回補（當沖）
  sw_shorttrap：空單被套（融券 5 天大增、股價 5 天大漲）的隔天開盤買、抱 20 天（波段）

現象掃描（scripts/research_phenomena.py short_squeeze 1,302 格、short_trapped 1,062 格，共 2,364 格）：兩個事前假設的方向都對
格子怎麼挑（照 2026-12-24 的慣例：單層裡樣本內 t 最高的；掃描表同時列出樣本外，挑的時候看得到 → 樣本外不乾淨）：
  short_squeeze：隔天開→收 × 券資比 < 20%（t −3.3）；short_trapped：20 天 × 成交值 2～10 億（t 5.2）
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；同一天太多檔時 20 日均成交大的優先（好成交，不是看報酬挑的）
  dt：排除做不到的 —— 處置中（不能當沖）、融券剩 ≤ 10% 或 8 個交易日內除權息（多半在停券期間，不能先賣後買）；停損昨收 +7.5%
      cut 0.3、rise 0.10、top 5，鄰近 cut 0.2／0.3／0.4、rise 0.08／0.10／0.12、top 3／5／10
  sw：g 1.5、H 20、N 20，鄰近 g 1.3／1.5／2.0、H 10／20／30、N 10／20／30；本體不設停損，停損當變體測
  最重要的對照：漲幅條件一樣、但融券沒有減（沒有增）→ 分得出是融券的資訊，還是只是短線動能／過熱
用法：python scripts/research_ideas_20261225.py [dt|sw]
輸出：docs/research/dt_squeezefade.md、sw_shorttrap.md、data/research/ideas/20261225_dt.json、20261225_sw.json
"""
from __future__ import annotations

import bisect
import glob
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：處置、錯價過濾、事件統計、逐筆檢查
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec, report  # noqa: E402
from bt import validate as V  # noqa: E402

G, b, sh = N.G, PH.b, PH._shift
IS_END = "2019-12-31"
OUTD = N.P.DATA / "research" / "ideas"
SURV = "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差；放空的回測可能偏保守、做多的可能偏樂觀（推測，影響多大不知道）"
DATA = ["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
        "data/research/margin_stock_hist、margin_stock_recent（證交所、櫃買每日融資融券，2013 起，當天晚上公布）",
        "data/research/disposal_hist.json（處置公告，2012 起）"]
NOTES = ["格子用現象掃描單層樣本內 t 最高的，但掃描表同時列出樣本外，挑的時候看得到 → 標樣本外不乾淨",
         "現象掃描共 2,364 格；同時測了 dt_squeezefade、sw_shorttrap 兩個做法"]

DT = Spec(
    id="dt_squeezefade", name="軋空回補後隔天放空（融券大減＋急漲，當沖空）", kind="daytrade",
    idea="股價急漲時，融券戶虧損擴大，不管價格都得買回來。融券 3 天少了三成以上，代表被迫的買單已經用掉一大半 → 隔天開盤放空、收盤回補。",
    economics="誰虧錢給你：看到急漲、隔天開盤追進去的人，還有最後一批認賠回補的融券戶。"
              "為什麼沒被套利掉：剛軋完空的股票沒人敢空，波動大、可能再漲停；一年只有幾十次，容量小。"
              "什麼情況會失效：急漲是因為真的有大利多，還有新買單接手；融券餘額太少、軋空的人不夠多。",
    hypothesis="軋空的買單是被迫的、一次性的，用完之後隔天盤中走弱",
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；進場日不在處置中；融券剩 ≤ 10% 或 8 個交易日內除權息的不做",
    entry="融券餘額 3 天減 ≥ cut、還原價 3 天漲 ≥ rise、3 天前融券 ≥ 500 張、3 天前後較高的融券 ÷ 融資 < 20%（當天晚上公布融券後知道）"
          "→ 隔天開盤空；開盤漲停或跌停不空；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（碰到就補）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天晚上決定、開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=DATA, start="2014-07-01", is_end=IS_END, params={"cut": 0.3, "rise": 0.10, "top": 5},
    grid={"cut": [0.2, 0.3, 0.4], "rise": [0.08, 0.10, 0.12], "top": [3, 5, 10]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；沒有訊號的日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261225.py dt",
    oos_clean=False, notes=NOTES)

SW = Spec(
    id="sw_shorttrap", name="空單被套後做多（融券大增＋上漲，成交值 2～10 億，抱 20 天）", kind="swing",
    idea="股價一直漲、融券卻大增，代表很多人猜頭部去放空。只要不跌，這些人之後都得買回來 → 隔天開盤買、抱 20 個交易日。",
    economics="誰虧錢給你：憑感覺猜頭部的融券散戶，他們虧損沒有上限，遲早要買回。"
              "為什麼沒被套利掉：股票已經漲了一段，波動大，中型股法人放不進太多錢。"
              "什麼情況會失效：大盤轉空，空單變成對的；放空的不是散戶、而是有資訊的人。",
    hypothesis="逆勢放空的人是之後的被迫買盤，20 天內續強",
    universe="上市櫃普通股、20 日均成交 2～10 億、收盤 ≥ 10 元",
    entry="融券餘額 ≥ 5 天前的 g 倍、還原價 5 天漲 ≥ 10%、融券 ≥ 500 張（當天晚上公布融券後知道）→ 隔天開盤買；開盤漲停買不到；20 日均成交大的優先",
    exit="持有 H 個交易日、收盤賣（跌停順延）", stop="本體不設停損（−7%、−10%、−15% 當變體測）",
    sizing="N 個等權格子、複利", execution="當天晚上決定、隔天開盤集合競價成交",
    data=DATA, start="2013-01-15", is_end=IS_END, params={"g": 1.5, "H": 20, "N": 20},
    grid={"g": [1.3, 1.5, 2.0], "H": [10, 20, 30], "N": [10, 20, 30]}, cost="stock_swing",
    capital_note="20 格等權、每格 5%；沒有訊號時資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261225.py sw",
    oos_clean=False, notes=NOTES)


# ------------------------------------------------------------------ 訊號
def rk(k: int) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        return G["A"] / sh(G["A"], k) - 1


def ex_soon(n: int = 8) -> np.ndarray:
    """第 t 天看，t+1～t+n 有除權息（還原因子變動 > 0.2%）；除權息日會提前公告，不算偷看"""
    if "EXS" not in G:
        K = G["K"]
        with np.errstate(invalid="ignore", divide="ignore"):
            e = np.vstack([np.zeros((1, K.shape[1]), bool), b(np.abs(K[1:] / K[:-1] - 1) > 0.002)])
        x = np.zeros(K.shape, bool)
        for q in range(1, n + 1):
            x[:-q] |= e[q:]
        G["EXS"] = x
    return G["EXS"]


def cond(name: str, kind: str) -> np.ndarray:
    F, S, C, O = N.feats(), PH.short_bal(), G["C"], G["O"]
    one = np.ones(C.shape, bool)
    k = 3 if kind == "dt" else 5
    mon = np.array([d[5:7] for d in G["days"]])
    with np.errstate(invalid="ignore", divide="ignore"):
        s0 = sh(S, k)
        q = np.fmax(S, s0) / PH.margin_bal()
        x = {"lowq": q < 0.2, "highq": q >= 0.2, "shortable": ~D24.next_disposal() & ~b(S <= 0.1 * s0) & ~ex_soon(),
             "nodisp": ~D24.next_disposal(), "red": C > O, "black": C <= O, "noAGM": (~np.isin(mon, ["03", "04"]))[:, None] & one,
             "up": (G["TW"] > F["tw_ma60"])[:, None] & one, "down": (G["TW"] <= F["tw_ma60"])[:, None] & one,
             "nolu": C < F["lu"], "val2_10": (F["val20"] >= 2e8) & (F["val20"] < 1e9), "val10": F["val20"] >= 1e9, "val2": F["val20"] < 2e8,
             "gapup": np.vstack([O[1:] / G["REF"][1:] - 1 > 0, np.zeros((1, C.shape[1]), bool)]),
             "gap3": np.vstack([O[1:] / G["REF"][1:] - 1 <= 0.03, np.zeros((1, C.shape[1]), bool)])}[name]
    return b(x)


def ev_dt(cut, rise, short="down") -> np.ndarray:
    S = PH.short_bal()
    s3 = sh(S, 3)
    with np.errstate(invalid="ignore"):
        s = {"down": S <= (1 - cut) * s3, "flat": S >= 0.9 * s3}[short]
        return b(s & (rk(3) >= rise) & (s3 >= 500)) & N.liquid(False) & D24.clean(1)


def ev_sw(g, H, short="up", rise=0.10) -> np.ndarray:
    S = PH.short_bal()
    s5 = sh(S, 5)
    with np.errstate(invalid="ignore"):
        s = {"up": (S >= g * s5) & (S >= 500), "flat": (S < 1.1 * s5) & (S >= 500), "none": np.isfinite(S)}[short]
        return b(s & (rk(5) >= rise)) & N.liquid(False) & D24.clean(H)


def score(rank="val"):
    S = PH.short_bal()
    with np.errstate(invalid="ignore", divide="ignore"):
        x = {"val": N.feats()["val20"], "small": -N.feats()["val20"], "ratio": S / PH.margin_bal(), "r3": rk(3)}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run_dt(p, cost_mult=1.0, seed=None, flt=("lowq", "shortable"), stop=("prev", 0.075), short="down", rank="val"):
    S = ev_dt(p["cut"], p["rise"], short)
    for f in flt:
        S = S & cond(f, "dt")
    r = N.dt_sim(N.prev(S), N.prev(score(rank)), "short", cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "空"
    return r


def run_sw(p, cost_mult=1.0, seed=None, flt=("val2_10",), stop=None, short="up", rank="val"):
    S = ev_sw(p["g"], p["H"], short)
    for f in flt:
        S = S & cond(f, "sw")
    return N.sw_sim(S, score(rank), H=p["H"], N=p["N"], cost_mult=cost_mult, start=SW.start, seed=seed, stop=stop)


# ------------------------------------------------------------------ 事件層級的檢查（不經過資金格子）
def matched(kind, t, j, h, ev_any) -> tuple:
    """配對對照：同一天、近 5 天沒有這個事件、漲幅和成交值最像的 5 檔（dt：3 天漲幅、當天漲幅；sw：5 天、20 天漲幅）
    回傳 (對照毛報酬, 對照 − 事件的主要漲幅差)"""
    A, O, K, BAD = G["A"], G["O"], G["K"], G["BAD"]
    near = np.zeros(A.shape, bool)
    for q in range(6):
        near[q:] |= ev_any[:len(A) - q]
    f1, f2, s2 = (rk(3), N.feats()["r1"], 0.03) if kind == "dt" else (rk(5), N.feats()["r20"], 0.10)
    lv = np.log(np.maximum(np.nan_to_num(N.feats()["val20"], nan=1), 1))
    base = N.liquid(False) & ~near & D24.clean(h) & np.isfinite(f1) & np.isfinite(f2)
    ctl, gap = np.full(len(t), np.nan), np.full(len(t), np.nan)
    for tt in np.unique(t):
        with np.errstate(invalid="ignore", divide="ignore"):
            r = A[tt + h] / (O[tt + 1] * K[tt + 1]) - 1
        pool = np.flatnonzero(base[tt] & ~BAD[tt + 1] & np.isfinite(r))
        if len(pool) < 30:
            continue
        for i in np.flatnonzero(t == tt):
            z = ((f1[tt, pool] - f1[tt, j[i]]) / 0.03) ** 2 + ((f2[tt, pool] - f2[tt, j[i]]) / s2) ** 2 + (lv[tt, pool] - lv[tt, j[i]]) ** 2
            k = pool[np.argsort(z)[:5]]
            ctl[i], gap[i] = r[k].mean(), f1[tt, k].mean() - f1[tt, j[i]]
    return ctl, gap


def event_checks(kind: str) -> dict:
    O, H, L, C, A, K, VAL, BAD = (G[k] for k in ("O", "H", "L", "C", "A", "K", "VAL", "BAD"))
    F, T = N.feats(), len(G["A"])
    h = 1 if kind == "dt" else 20
    E = ev_dt(0.3, 0.10) if kind == "dt" else ev_sw(1.5, h)
    base_f = ("lowq", "shortable") if kind == "dt" else ("val2_10",)
    M = E.copy()
    for f in base_f:
        M &= cond(f, kind)
    spec = DT if kind == "dt" else SW
    X = {}
    fl = {n: cond(n, kind) for n in ("lowq", "highq", "shortable", "red", "black", "noAGM", "up", "down", "nolu", "val10", "val2_10", "val2")}

    def pick(m):
        m = m.copy()
        m[:bisect.bisect_left(G["days"], spec.start)] = False
        t, j = np.nonzero(m)
        k = t + h < T
        t, j = t[k], j[k]
        with np.errstate(invalid="ignore"):
            lu, ld = b(O[t + 1, j] >= F["lu"][t + 1, j] - 1e-9), b(O[t + 1, j] <= F["ld"][t + 1, j] + 1e-9)
        ok = ~BAD[t + 1, j] & ~lu & ~(ld if kind == "dt" else np.zeros(len(t), bool))
        return t[ok], j[ok], int(lu.sum()), int(ld.sum()), len(t)

    ret = lambda t, j: A[t + h, j] / (O[t + 1, j] * K[t + 1, j]) - 1  # noqa: E731
    for lab, m in (("採用版", M), ("事件不加條件", E)):
        t, j, nlu, nld, n0 = pick(m)
        r = ret(t, j)
        ctl, gap = matched(kind, t, j, h, E)
        X[lab] = {"事件數": n0, "開盤漲停": nlu, "開盤跌停": nld, "毛報酬（股價方向）": D24.stat(t, r), "配對對照": D24.stat(t, ctl),
                  "減掉配對對照": D24.stat(t, r - ctl), "對照的漲幅比事件少（個百分點）": -float(np.nanmean(gap)) * 100}
        if lab == "採用版":
            typ = (H + L + C) / 3
            X["用當天均價進場的毛報酬"] = D24.stat(t, A[t + h, j] / (typ[t + 1, j] * K[t + 1, j]) - 1)
            d = np.array(G["days"])[t]
            X["逐年毛報酬"] = {y: {"n": int((np.char.startswith(d, y)).sum()), "avg": float(np.nanmean(r[np.char.startswith(d, y)])) * 100}
                          for y in sorted({x[:4] for x in d})}
            q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
            X["進場日成交金額（萬元）"] = {"全部": q(VAL[t + 1, j]), "2023 起": q(VAL[t + 1, j][d >= "2023"])}
    t, j, *_ = pick(E)
    r = ret(t, j)
    for n, m in fl.items():
        s = m[t, j]
        X["分組（事件不加條件）：" + n] = D24.stat(t[s], r[s])
    if kind == "dt":
        s = ~fl["shortable"][t, j]
        X["分組：做不到的（處置、停券、快除權息）"] = D24.stat(t[s], r[s])
    return X


def official(res) -> dict:
    """2026-06 起的進場日，Yahoo 開盤、收盤 vs 證交所／櫃買官方日線（data/daily）"""
    ci, bad, n = {c: j for j, c in enumerate(G["codes"])}, [], 0
    by = defaultdict(set)
    for x in res.trades:
        by[x["in"]].add(x["code"])
    for d, cs in by.items():
        p = N.P.DATA / "daily" / f"{d}.json"
        if not p.exists():
            continue
        q = json.loads(p.read_text(encoding="utf-8"))["q"]
        for c in cs:
            v = q.get(c)
            if not v or not v[2] or not v[5]:
                continue
            n += 1
            t, j = G["di"][d], ci[c]
            if abs(G["O"][t, j] / v[2] - 1) > 0.002 or abs(G["C"][t, j] / v[5] - 1) > 0.002:
                bad.append(f"{d} {c} Yahoo {G['O'][t, j]:.2f}/{G['C'][t, j]:.2f} 官方 {v[2]}/{v[5]}")
    return {"比對筆數": n, "差 > 0.2%": len(bad), "例": bad[:5]}


def m1_check(res) -> dict:
    """有 1 分 K 的進場日：開盤空 vs 09:01 那根才空（同樣抱到收盤，不算停損），看晚一分鐘差多少"""
    want = {(x["in"], x["code"]): x for x in res.trades}
    a, c = [], []
    ms = {k[0][:4] for k in want}
    for f in sorted(glob.glob(str(N.P.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        if not any(y in Path(f).name for y in ms):
            continue
        for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
            d, code = k.split("|")
            x = want.get((d, code))
            bars = [z for z in v[1] if z[0] >= 1] if v and x else []
            if not bars or bars[0][0] > 5:
                continue
            p1 = v[0] * (1 + bars[0][1] / 10000)
            o = x["open"]
            if abs(p1 / o - 1) > 0.12:
                continue
            a.append(p1 / o - 1)
            c.append(x["ret"])
    return {"有 1 分 K": len(a), "全部": len(want), "09:01 的價格比開盤（%，負的＝空在比較低）": float(np.mean(a) * 100) if a else None,
            "這些交易的每筆淨報酬%": float(np.mean(c) * 100) if c else None}


VAR = {
    "dt": [("對照：漲幅一樣但融券沒減（剩 ≥ 90%）", {"short": "flat"}), ("不看券資比", {"flt": ("shortable",)}), ("反過來：券資比 ≥ 20%", {"flt": ("highq", "shortable")}),
           ("不排除做不到的（停券、快除權息、處置）", {"flt": ("lowq",)}), ("再排除 3～4 月（股東會強制回補季）", {"flt": ("lowq", "shortable", "noAGM")}),
           ("只做訊號日收紅", {"flt": ("lowq", "shortable", "red")}), ("只做訊號日收黑或平", {"flt": ("lowq", "shortable", "black")}),
           ("排除訊號日收漲停", {"flt": ("lowq", "shortable", "nolu")}), ("只在加權季線上做", {"flt": ("lowq", "shortable", "up")}),
           ("只做開高", {"flt": ("lowq", "shortable", "gapup")}), ("不設停損", {"stop": None}), ("停損改成開盤價 +5%", {"stop": ("open", 0.05)}),
           ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("只做 20 日均成交 ≥ 10 億", {"flt": ("lowq", "shortable", "val10")}),
           ("改成 3 天漲最多的優先", {"rank": "r3"})],
    "sw": [("對照：漲幅一樣但融券沒增（< 1.1 倍）", {"short": "flat"}), ("對照：只看 5 天漲 ≥ 10%、不看融券", {"short": "none"}),
           ("不看成交值", {"flt": ()}), ("成交值 ≥ 10 億", {"flt": ("val10",)}), ("成交值 < 2 億", {"flt": ("val2",)}),
           ("只在加權季線上做", {"flt": ("val2_10", "up")}), ("反過來：加權在季線下", {"flt": ("val2_10", "down")}),
           ("只做券資比 ≥ 20%", {"flt": ("val2_10", "highq")}), ("只做券資比 < 20%", {"flt": ("val2_10", "lowq")}),
           ("停損 −7%", {"stop": 0.07}), ("停損 −10%", {"stop": 0.10}), ("停損 −15%", {"stop": 0.15}),
           ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.00471}), ("進場日在處置中的不做", {"flt": ("val2_10", "nodisp")}),
           ("開盤高於參考價 3% 以上不追", {"flt": ("val2_10", "gap3")}), ("改成券資比高的優先", {"rank": "ratio"}), ("改成成交值小的優先", {"rank": "small"})],
}


def go(kind: str):
    spec, run = (DT, run_dt) if kind == "dt" else (SW, run_sw)
    p = spec.params
    X, res = event_checks(kind), {}
    for label, kw in VAR[kind]:
        r = run(p, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(p)
    X["組合逐筆"] = D24.trade_checks(base, p.get("H", 1))
    X["本體停損"] = D24.stop_stat(base)
    X["官方日線比對"] = official(base)
    if kind == "dt":
        X["1 分 K 比對"] = m1_check(base)
        for fid in ("live_dtfade", "live_g85", "live_gweak", "dt_crashfade", "live_lulock"):   # 和現有空單的重疊
            fp = N.P.DATA / "research" / "reports" / f"{fid}_trades.csv"
            if fp.exists():
                txt = {tuple(r.split(",")[i] for i in (0, 3)) for r in fp.read_text(encoding="utf-8-sig").splitlines()[1:] if r.count(",") > 3}
                X.setdefault("和現有空單同日同檔的比例", {})[fid] = float(np.mean([(x["code"], x["in"]) in txt for x in base.trades])) if base.trades else None
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / f"20261225_{kind}.json").write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "@@結論@@", "opt": [("、".join(f"{k} {'／'.join(map(str, v))}" for k, v in spec.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "@@應用@@", "cases": cs, "extra_md": "@@攻防@@"}
    oc = X["官方日線比對"]
    N.main_for(spec, run, texts, N.data_check_px, SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    for k in [a for a in sys.argv[1:] if a in VAR] or list(VAR):
        go(k)
