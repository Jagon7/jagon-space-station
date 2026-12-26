#!/usr/bin/env python3
"""
每日深度研究 2026-12-27：現金增資除權前放空（sw_rightspre）

現象掃描（scripts/research_phenomena.py rights_pre、rights_ex、rights_late 各 846 格、stockdiv_ex 654 格，共 3,192 格）：
  rights_pre 通過 24 格（隨機約 2.3 格），方向和事前假設一樣：除權前弱；rights_ex 1 格、rights_late 0 格、對照的無償配股 0 格
  單層樣本內 t 最高的格子＝3 天 × 20 天走勢漲（−1.94%、t −5.3；樣本外 −0.89%）→ 拿這格做策略
  掃描表同時列出樣本外，挑的時候看得到 → 樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；lead 6（除權日往前 6 個交易日的收盤決定）、H 3、r20 > 0、最多同時 3 檔；
  鄰近 lead 5／6／7／8、H 2／3／4／5、r20 −100%（不看）／0／+10%、top 2／3／5；同一天太多檔時 20 日均成交大的優先；本體不設停損，停損當變體測
  最重要的實務問題：除權日前 4 個交易日是融券最後回補日（停券預告，2015 年起幾乎都是）→ 用融券做，最晚那天就要補回來；
  所以另外測「只抱到最後回補日」（H 2）、「有融券可用的才做」、借券賣出當天有沒有量
用法：python scripts/research_ideas_20261227.py
輸出：docs/research/sw_rightspre.md、data/research/ideas/20261227_sw.json
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：錯價過濾、事件統計、配對對照、逐筆檢查
import research_ideas_20261225 as D25  # noqa: E402  共用：官方日線比對
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Result, Spec, costs  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261227_sw.json"
COVER = 4            # 融券最後回補日＝除權日往前 4 個交易日（2015 起；2012～2014 多半是 5）

SW = Spec(
    id="sw_rightspre", name="現金增資除權前放空（20 天漲的股票，除權前第 5 天開盤空、抱 3 天）", kind="swing",
    idea="公司辦現金增資，原股東要嘛掏錢認購、要嘛稀釋。不想掏錢的人會趕在除權前賣掉，除權日又是早就公告的 → 除權前第 5 個交易日開盤空，抱 3 天、收盤回補。",
    economics="誰虧錢給你：不想或沒錢參加增資、趕在除權前賣掉的原股東，他們在意的是避開繳款，不是價格。"
              "為什麼沒被套利掉：除權前融券要強制回補、停券，一般人正好在這幾天空不到；借券券源不一定有；一年只有約 20 檔，容量小。"
              "什麼情況會失效：認購價折價很大，大家搶著參加；公司或承銷商在除權前顧股價；大家都提早賣，跌幅跑到更前面。",
    hypothesis="不想繳款的原股東在除權前集中賣出，除權前 5～3 天續弱",
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、有原股東認購的現金增資",
    entry="現金增資除權日往前 lead 個交易日收盤、20 天漲幅 > r20 → 隔天開盤空；開盤漲停或跌停不空；20 日均成交大的優先",
    exit="抱 H 個交易日、收盤回補（收漲停補不回 → 隔天再補）", stop="本體不設停損（+5%、+7.5%、+10% 當變體測）",
    sizing="每檔等額、最多同時 top 檔；資金＝top × 每檔金額", execution="除權日事先公告，前一天收盤後決定、隔天開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/swing50/exright.json.gz（證交所、櫃買除權除息計算結果，2012 起）",
          "data/research/swing51/term.json.gz（停券預告，2008 起）", "data/research/margin_stock_hist、recent（融券餘額，2013 起）"],
    start="2012-02-01", is_end=IS_END, params={"lead": 6, "H": 3, "r20": 0.0, "top": 3},
    grid={"lead": [5, 6, 7, 8], "H": [2, 3, 4, 5], "r20": [-1.0, 0.0, 0.10], "top": [2, 3, 5]}, cost="stock_swing",
    capital_note="每檔等額、最多同時 top 檔；一年只有約 20 筆，資金大部分時間閒置", live="未上線（研究）", script="scripts/research_ideas_20261227.py",
    oos_clean=False, notes=["用單層樣本內 t 最高的格子，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,192 格",
                            "除權日要先公告才能停止過戶、停券；確切公告日沒有資料，假設除權日往前 6 個交易日已經知道"])


# ------------------------------------------------------------------ 訊號
def cash_ex() -> list:
    """純除息日 [(t, j, 0)]（對照：一樣要停券、強制回補，但股東不用掏錢）"""
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    z, out = json.load(gzip.open(N.P.DATA / "research" / "swing50" / "exright.json.gz")), set()
    for mk in ("tw", "tp"):
        for blk in z[mk]:
            for r in blk["rows"]:
                d = dict(zip(blk["fields"], r))
                if d["權/息"] not in ("息", "除息"):
                    continue
                y, m, dd = [int(x) for x in "".join(k if k.isdigit() else " " for k in (d.get("除權息日期") or d.get("資料日期"))).split()[:3]]
                t, j = di.get(f"{y + 1911}-{m:02d}-{dd:02d}"), ci.get(d.get("代號") or d.get("股票代號"))
                if t and j is not None:
                    out.add((t, j, 0.0))
    return sorted(out)


def mark(kind: str, lead: int) -> np.ndarray:
    E = np.zeros(G["C"].shape, bool)
    for t, j, _ in (cash_ex() if kind == "cash" else PH._rights()[kind]):
        if t - lead >= 0:
            E[t - lead, j] = True
    return E


def rval(lead: int) -> np.ndarray:
    X = np.full(G["C"].shape, np.nan)
    for t, j, v in PH._rights()["rights"]:
        if t - lead >= 0:
            X[t - lead, j] = v
    return X


def cond(name: str, lead: int) -> np.ndarray:
    F = N.feats()
    one = np.ones(G["C"].shape, bool)
    tp = np.zeros(one.shape, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        if name in ("tp", "tw"):
            q = json.loads(sorted((N.P.DATA / "daily").glob("20*.json"))[-1].read_text(encoding="utf-8"))["q"]
            tp[:, [(q.get(c) or [0, 0])[1] == 1 for c in G["codes"]]] = True     # 現在的市場別（以前從上櫃轉上市的會分錯）
            return tp if name == "tp" else ~tp
        if name in ("lowv", "highv"):
            v = rval(lead)
            return b(v < 0.02) if name == "lowv" else b(v >= 0.02)
        if name == "gapok":
            return b(np.vstack([G["O"][1:] / G["REF"][1:] - 1, np.full((1, one.shape[1]), np.nan)]) >= 0)
        if name == "margin":
            return b(PH.short_bal() > 0)
        return b({"r20dn": F["r20"] <= 0, "up": (G["TW"] > F["tw_ma60"])[:, None] & one, "down": (G["TW"] <= F["tw_ma60"])[:, None] & one,
                  "val2": F["val20"] < 2e8, "val2up": F["val20"] >= 2e8, "nodisp": ~D24.next_disposal()}[name])


def sig(p, flt=(), kind="rights") -> np.ndarray:
    S = mark(kind, p["lead"]) & N.liquid(False) & D24.clean(p["H"])
    if p["r20"] > -1:
        with np.errstate(invalid="ignore"):
            S = S & b(N.feats()["r20"] > p["r20"])
    for f in flt:
        S = S & cond(f, p["lead"])
    return S


def run(p, cost_mult=1.0, seed=None, flt=(), stop=None, kind="rights", side="short", lag=0) -> Result:
    """固定本金：每檔 1 單位、最多同時 top 檔；每天用收盤（還原）估值；跌停、漲停照規則順延"""
    O, H_, A, K, C, BAD, F = G["O"], G["H"], G["A"], G["K"], G["C"], G["BAD"], N.feats()
    S, val, days, T = sig(p, flt, kind), np.nan_to_num(F["val20"]), G["days"], len(G["days"])
    cst, sg = costs.cost("stock_swing", cost_mult), (-1 if side == "short" else 1)
    rng = np.random.default_rng(seed) if seed is not None else None
    t0 = next(i for i, d in enumerate(days) if d >= SW.start)
    pos, pnl, trades, expo = {}, {}, [], {}
    for t in range(t0, T):
        day, s = 0.0, t - 1 - lag
        js = np.flatnonzero(S[s])
        if rng is not None and len(js):
            pool = np.flatnonzero(N.liquid(False)[s])
            js = rng.choice(pool, size=len(js), replace=False)
        for j in js[np.argsort(-val[s, js], kind="stable")]:
            if len(pos) >= p["top"]:
                break
            if j in pos or BAD[t, j] or O[t, j] >= F["lu"][t, j] - 1e-9 or O[t, j] <= F["ld"][t, j] + 1e-9:
                continue
            e = O[t, j] * K[t, j]
            pos[j] = {"t": t, "e": e, "last": e, "o": O[t, j]}
            day -= cst / 2
        for j in list(pos):
            x = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            px, why = A[t, j], None
            if stop is not None:
                sp = x["e"] * (1 + stop)
                if t > x["t"] and O[t, j] * K[t, j] >= sp:
                    px, why = O[t, j] * K[t, j], "停損（跳空）"
                elif H_[t, j] * K[t, j] >= sp:
                    px, why = sp, "停損"
            lock = C[t, j] >= F["lu"][t, j] - 1e-9 if side == "short" else C[t, j] <= F["ld"][t, j] + 1e-9
            if why and lock and O[t, j] >= F["lu"][t, j] - 1e-9:
                px, why = A[t, j], None                                          # 開盤就鎖漲停：補不到
            if why is None and t - x["t"] + 1 >= p["H"] and not lock:
                why = f"持有 {p['H']} 天" if t - x["t"] + 1 == p["H"] else "鎖住順延"
            day += sg * (px - x["last"]) / x["e"]
            x["last"] = px
            if why:
                day -= cst / 2
                trades.append({"in": days[x["t"]], "out": days[t], "ret": float(sg * (px / x["e"] - 1) - cst), "hold": t - x["t"] + 1,
                               "code": G["codes"][j], "why": why, "side": "空" if side == "short" else "多", "open": float(x["o"])})
                del pos[j]
        pnl[days[t]] = float(day)
        expo[days[t]] = len(pos) / p["top"]
    op = [{"code": G["codes"][j], "in": days[x["t"]], "ret": float(sg * (x["last"] / x["e"] - 1))} for j, x in pos.items()]
    return Result(pnl=pnl, capital=float(p["top"]), trades=trades, expo=expo, extra={"open": op})


# ------------------------------------------------------------------ 事件層級的檢查（全部事件，不受最多幾檔限制；都是股價漲跌，負的＝空單賺）
def pick(m, h, lag=1):
    F = N.feats()
    t, j = np.nonzero(m)
    k = t + lag + h - 1 < len(m)
    t, j = t[k], j[k]
    o = G["O"][t + lag, j]
    with np.errstate(invalid="ignore"):
        ok = ~G["BAD"][t + lag, j] & ~b(o >= F["lu"][t + lag, j] - 1e-9) & ~b(o <= F["ld"][t + lag, j] + 1e-9)
    return t[ok], j[ok]


def pool_ret(h, lag=1) -> np.ndarray:
    """同日股池：t+lag 開盤 → 再 h−1 天後收盤"""
    if ("PR", h, lag) not in G:
        A, U, z = G["A"], N.liquid(False) & ~G["BAD"], lag + h - 1
        r = np.full(A.shape, np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            r[:-z] = A[z:] / (G["O"] * G["K"])[lag:len(A) - h + 1] - 1
        G[("PR", h, lag)] = (r, np.array([np.nanmean(x[u]) if u.sum() > 20 and np.isfinite(x[u]).any() else np.nan for x, u in zip(r, U)]))
    return G[("PR", h, lag)]


def event_checks() -> dict:
    p, X, days = SW.params, {}, np.array(G["days"])
    F = N.feats()

    def put(lab, m, h=3, lag=1):
        r, pm = pool_ret(h, lag)
        t, j = pick(m, h, lag)
        X[lab] = {"毛報酬": D24.stat(t, r[t, j]), "減同日股池": D24.stat(t, r[t, j] - pm[t])}
        return t, j

    E, E0 = sig(p), sig({**p, "r20": -1.0})
    t, j = put("採用版（20 天漲）", E)
    put("不看 20 天走勢", E0)
    put("反過來：20 天跌", sig({**p, "r20": -1.0}, ("r20dn",)))
    r = pool_ret(3)[0][t, j]
    ctl = D24.matched(t, j, 3)
    X["配對對照（同日、20 天漲幅和成交值最像的 5 檔）"] = D24.stat(t, ctl)
    X["減掉配對對照後"] = D24.stat(t, r - ctl)
    d = days[t]
    X["逐年毛報酬"] = {y: {"n": int(np.char.startswith(d, y).sum()), "avg": float(np.nanmean(r[np.char.startswith(d, y)])) * 100} for y in sorted({x[:4] for x in d})}
    # 1 對照：一樣要停券、強制回補，但不用掏錢
    for lab, k in (("無償配股", "stock"), ("純除息", "cash")):
        put(f"對照：{lab}除權息前同一段（20 天漲）", sig(p, (), k))
    # 2 認股權價值、3 時點 × 天數
    for n in ("lowv", "highv", "tw", "tp", "val2", "val2up", "up", "down", "margin", "nodisp", "gapok"):
        put("分組：" + n, sig(p, (n,)))
    X["時點 × 天數（減同日股池，樣本內／樣本外 %）"] = {}
    for ld in range(3, 13):
        for h in (1, 2, 3, 5):
            if ld - h < 1:
                continue
            a, c = pick(sig({**p, "lead": ld, "H": h}), h)
            q, pm = pool_ret(h)
            s = D24.stat(a, q[a, c] - pm[a])
            X["時點 × 天數（減同日股池，樣本內／樣本外 %）"][f"除權前第 {ld - 1} 天開盤、抱 {h} 天"] = [s[z] and [round(s[z]["avg"], 2), round(s[z]["t日"] or 0, 1)] for z in ("IS", "OOS")]
    # 逐日：除權日往前 12 天～往後 10 天，隔夜、盤中、整天超額（除權日把認股權價值加回去）
    A, U = G["A"], N.liquid(False)
    with np.errstate(invalid="ignore", divide="ignore"):
        on, intr = np.where(G["BAD"], np.nan, G["O"] / G["REF"] - 1), np.where(G["BAD"], np.nan, G["C"] / G["O"] - 1)
        pon, pin = [np.array([np.nanmean(x[u]) if u.sum() > 20 and np.isfinite(x[u]).any() else np.nan for x, u in zip(z, U)]) for z in (on, intr)]
    ex = [(t_, j_, v) for t_, j_, v in PH._rights()["rights"] if t_ >= 13 and t_ + 10 < len(A) and U[t_ - 6, j_] and F["r20"][t_ - 6, j_] > 0]
    et, ej, ev_ = (np.array(z) for z in zip(*ex))
    X["逐日超額（樣本內 [隔夜, 盤中]／樣本外 [隔夜, 盤中]，%）"] = {}
    for k in range(-12, 11):
        a, c = on[et + k, ej] - pon[et + k] + (ev_ if k == 0 else 0), intr[et + k, ej] - pin[et + k]
        s = days[et] <= IS_END
        X["逐日超額（樣本內 [隔夜, 盤中]／樣本外 [隔夜, 盤中]，%）"][str(k)] = [[round(float(np.nanmean(z[q])) * 100, 2) for z in (a, c)] for q in (s, ~s)]
    # 停券：最後回補日離除權日幾天；進場日有沒有借券賣出、有沒有融券
    term = defaultdict(list)
    for mk, c, a, z, why in json.load(gzip.open(N.P.DATA / "research" / "swing51" / "term.json.gz")):
        if a in G["di"]:
            term[c].append((G["di"][a], z))
    off = Counter()
    for a, c in zip(t, j):
        q = [a + p["lead"] - x for x, _ in term[G["codes"][c]] if 0 < a + p["lead"] - x <= 8]
        off[str(min(q)) if q else "沒有停券紀錄"] += 1
    X["融券最後回補日在除權日往前幾個交易日"] = dict(off)
    sb = {}
    for y in sorted({x[:4] for x in d}):
        for fp in (N.P.DATA / "research" / "swing51" / f"sbl_{y}.json.gz", N.P.DATA / "research" / "lu_short" / f"sbl_{y}.json.gz"):
            if fp.exists():
                sb.update({k: v for k, v in json.load(gzip.open(fp)).items() if v})
                break
    have = [(sb[days[a + 1]].get(G["codes"][c]), k, a) for k, (a, c) in enumerate(zip(t, j)) if days[a + 1] in sb]
    yes = np.array([bool(v) and len(v) > 2 and (v[2] or 0) > 0 for v, _, _ in have])
    idx = np.array([k for _, k, _ in have])
    X["進場日有借券賣出（有人借得到券）"] = {"有資料": len(have), "有借券賣出": int(yes.sum()), "2020 起比例": float(np.mean([y for y, (_, _, a) in zip(yes, have) if days[a] > IS_END] or [0])),
                              "有的毛報酬": D24.stat(t[idx[yes]], r[idx[yes]]) if yes.any() else None, "沒有的毛報酬": D24.stat(t[idx[~yes]], r[idx[~yes]]) if (~yes).any() else None}
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
    X["進場日成交金額（萬元）"] = {"全部": q(G["VAL"][t + 1, j]), "2023 起": q(G["VAL"][t + 1, j][d >= "2023"])}
    o = np.array(sorted(r))
    X["集中度"] = {"檔數": len(set(j.tolist())), "重複增資的事件": int(len(j) - len(set(j.tolist()))), "全部平均%": float(o.mean() * 100),
                "拿掉跌最多的 5% 後%": float(o[max(1, len(o) // 20):].mean() * 100), "中位%": float(np.median(o) * 100)}
    X["之後會不會彈回（除權前第 2 天開盤買）"] = {}
    for h in (3, 5, 10):
        a, c = pick(E, h, 4)
        z, pm = pool_ret(h, 4)
        X["之後會不會彈回（除權前第 2 天開盤買）"][f"抱 {h} 天（跨除權，沒加回認股權價值）"] = D24.stat(a, z[a, c] - pm[a])
    # 對現有做多策略有沒有用：持有期整段蓋到除權前第 5～3 天的筆數、那 3 天的報酬
    ev3 = {(G["codes"][c], a + 1): x for a, c, x in zip(*np.nonzero(E0), pool_ret(3)[0][np.nonzero(E0)])}
    by = defaultdict(list)
    for (c, a), x in ev3.items():
        by[c].append((a, x))
    X["現有波段做多研究：抱著股票經過這 3 天"] = {}
    for f in sorted((N.P.DATA / "research" / "reports").glob("s[wx]_*_trades.csv")):
        rows = [z for z in csv.reader(open(f, encoding="utf-8-sig"))][1:]
        rows = [z for z in rows if len(z) > 6 and z[2] == "多" and z[3] in G["di"] and z[4] in G["di"]]
        hit = [x for z in rows for a, x in by.get(z[0], []) if G["di"][z[3]] < a and G["di"][z[4]] >= a + 2 and np.isfinite(x)]
        if hit:
            X["現有波段做多研究：抱著股票經過這 3 天"][f.name[:-11]] = [len(hit), len(rows), round(float(np.mean(hit)) * 100, 2)]
    return X


VAR = [("不看 20 天走勢", {"q": {"r20": -1.0}}), ("反過來：只做 20 天跌的", {"q": {"r20": -1.0}, "flt": ("r20dn",)}),
       ("用融券做得到的版本：只抱到最後回補日（2 天）、有融券餘額的才做", {"q": {"H": 2}, "flt": ("margin",)}),
       ("提早到除權前第 7 天空、抱到最後回補日（4 天）、有融券餘額的才做", {"q": {"lead": 8, "H": 4}, "flt": ("margin",)}),
       ("只做認股權價值 < 前收 2%（折價小）", {"flt": ("lowv",)}), ("只做認股權價值 ≥ 前收 2%（折價大）", {"flt": ("highv",)}),
       ("只做 20 日均成交 < 2 億", {"flt": ("val2",)}), ("只做 20 日均成交 ≥ 2 億", {"flt": ("val2up",)}),
       ("只做上市", {"flt": ("tw",)}), ("只做上櫃", {"flt": ("tp",)}), ("只在加權季線上做", {"flt": ("up",)}), ("只在加權季線下做", {"flt": ("down",)}), ("只做開平或開高（不在平盤下空）", {"flt": ("gapok",)}),
       ("進場日在處置中的不做", {"flt": ("nodisp",)}), ("晚一天才空", {"lag": 1}),
       ("停損 +5%", {"stop": 0.05}), ("停損 +7.5%", {"stop": 0.075}), ("停損 +10%", {"stop": 0.10}),
       ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.00471}), ("對照：無償配股除權前", {"kind": "stock"}), ("對照：純除息前", {"kind": "cash"}),
       ("反過來：同一段做多", {"side": "long"})]


def main():
    X, res = event_checks(), {}
    for label, kw in VAR:
        kw = dict(kw)
        r = run({**SW.params, **kw.pop("q", {})}, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(SW.params)
    X["組合逐筆"] = D24.trade_checks(base, SW.params["H"])
    X["官方日線比對"] = D25.official(base)
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "（判讀中，數字見下表）", "opt": [("、".join(f"{k} {'／'.join(map(str, v))}" for k, v in SW.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "（判讀中）", "cases": cs}
    oc = X["官方日線比對"]
    N.main_for(SW, run, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    main()
