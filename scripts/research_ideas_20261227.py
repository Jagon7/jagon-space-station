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
sw 跑完才加做的第二支（dt_rightsd3，跑之前寫死，但看過 sw 的逐日拆解才想到 → 樣本外不乾淨）：
  逐日拆開後，效果幾乎全在「除權前第 3 個交易日的盤中」（開→收超額 樣本內 −1.15%、t −5.1／樣本外 −1.17%、t −5.0），其他天沒有
  那天是融券最後回補日的隔天，現股暫停先賣後買（dt50 的 R7 就是這樣作廢的）→ 只能用個股期，同 dt_exday 的做法
  主規則：不加 20 天走勢條件、有個股期（現在的名單）、開盤空收盤補、停損昨收 +7.5%；鄰近 k 2／3／4、r20 −100%／0／+10%、top 2／3／5
第三支（dt_covernext，跑之前寫死，但看過 dt 的對照組才想到 → 樣本外不乾淨）：
  對照組顯示這不是現增獨有：純除息、股東常會的「最後回補日隔天」盤中也跌，融券越多跌越多 → 核心是「停券第一天」，不是「不想繳款」
  主規則：證交所／櫃買停券預告的最後回補日（任何原因）的下一個交易日，有個股期的，開盤空、收盤補、停損昨收 +7.5%，不加融券條件
  鄰近：off（最後回補日後第幾天）0／1／2、q（5 天前券資比下限）0／2%／5%、top 5／10／20；停券預告上市從 2015 起 → 回測從 2015 起
用法：python scripts/research_ideas_20261227.py [sw|dt|cn]；cn1m＝第三支的補充檢查（讀存好的逐筆明細和 1 分 K）
輸出：docs/research/sw_rightspre.md、dt_rightsd3.md、dt_covernext.md、data/research/ideas/20261227_sw.json、20261227_dt.json、20261227_cn.json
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


# ------------------------------------------------------------------ 第二支：除權前第 3 個交易日，個股期開盤空、收盤補
DT = Spec(
    id="dt_rightsd3", name="現金增資除權前第 3 天放空（個股期，開盤空、收盤補）", kind="daytrade",
    idea="現金增資除權前第 3 個交易日，是融券最後回補日的隔天。被迫回補的買盤前一天剛用完，不想繳款的原股東還在賣 → 那天開盤用個股期放空、收盤回補。",
    economics="誰虧錢給你：那天還在賣的原股東（避開繳款，不在意價格），和開盤還在追價的人。"
              "為什麼沒被套利掉：那幾天融券停券、現股暫停先賣後買，只剩個股期和借券能空；一年只有十幾檔有個股期，容量小。"
              "什麼情況會失效：停券制度取消或改日期；認購價折價很大、大家搶著參加；公司在除權前顧股價。",
    hypothesis="強制回補的買盤在前一天結束，不想參加增資的賣壓還在，除權前第 3 天盤中走弱",
    universe="上市櫃普通股、有原股東認購的現金增資、有個股期（現在的名單）、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="現金增資除權日往前 k 個交易日開盤空（除權日事先公告，前一天就列得出來）；開盤漲停或跌停不空；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（碰到就補）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額",
    execution="用股票的開盤價放空、收盤價回補（個股期的價差、基差沒算）；成本保守用現股當沖 0.23%；沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/swing50/exright.json.gz（除權除息計算結果，2012 起）",
          "data/strategy/stockfutures.json（現在有個股期的名單；拿來回測過去有前視偏差，早年有些股票還沒有個股期）"],
    start="2012-02-01", is_end=IS_END, params={"k": 3, "r20": -1.0, "top": 3},
    grid={"k": [2, 3, 4], "r20": [-1.0, 0.0, 0.10], "top": [2, 3, 5]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；一年只有十幾筆，資金大部分時間閒置", live="未上線（研究）", script="scripts/research_ideas_20261227.py dt",
    oos_clean=False, notes=["看過 sw_rightspre 的逐日拆解（包含樣本外）才想到 → 樣本外不乾淨", "現象掃描 3,192 格，加上逐日與時點拆解約 80 格"])


def sig_dt(p, flt=(), kind="rights", sf=True) -> np.ndarray:
    import research_dt_exday as EX
    S = mark(kind, p["k"] + 1) & N.liquid(False) & D24.clean(1)
    if sf is not None:
        S = S & (EX.sf_mask()[None, :] == sf)
    if p["r20"] > -1:
        with np.errstate(invalid="ignore"):
            S = S & b(N.feats()["r20"] > p["r20"])
    for f in flt:
        S = S & cond(f, p["k"] + 1)
    return S


def run_dt(p, cost_mult=1.0, seed=None, flt=(), stop=("prev", 0.075), kind="rights", sf=True, side="short") -> Result:
    r = N.dt_sim(N.prev(sig_dt(p, flt, kind, sf)), N.prev(N.feats()["val20"]), side, cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "空" if side == "short" else "多"
    return r


def dt_checks() -> dict:
    p, X, days = DT.params, {}, np.array(G["days"])

    def put(lab, m):
        r, pm = pool_ret(1)
        t, j = pick(m, 1)
        X[lab] = {"毛報酬": D24.stat(t, r[t, j]), "減同日股池": D24.stat(t, r[t, j] - pm[t])}
        return t, j

    t, j = put("採用版（有個股期）", sig_dt(p))
    put("沒有個股期", sig_dt(p, sf=False))
    ta, ja = put("全部股票", sig_dt(p, sf=None))
    r = pool_ret(1)[0]
    for lab, a, c in (("採用版", t, j), ("全部股票", ta, ja)):
        X[f"減掉配對對照後（{lab}）"] = D24.stat(a, r[a, c] - D24.matched(a, c, 1))
        d = days[a]
        X[f"逐年毛報酬（{lab}）"] = {y: [int(np.char.startswith(d, y).sum()), round(float(np.nanmean(r[a, c][np.char.startswith(d, y)])) * 100, 2)] for y in sorted({x[:4] for x in d})}
    for n in ("lowv", "highv", "tw", "tp", "val2", "val2up", "up", "down", "margin", "nodisp", "gapok", "r20dn"):
        put(f"全部股票・分組：{n}", sig_dt(p, (n,), sf=None))
    put("全部股票・分組：20 天漲", sig_dt({**p, "r20": 0.0}, sf=None))
    M, Q = PH.margin_bal(), PH.short_bal()
    with np.errstate(invalid="ignore", divide="ignore"):
        q = PH._shift(Q, 5) / PH._shift(M, 5)                       # 最後回補日前幾天的券資比
        put("全部股票・5 天前券資比 ≥ 5%", sig_dt(p, sf=None) & b(q >= 0.05))
        put("全部股票・5 天前券資比 < 5%", sig_dt(p, sf=None) & b(q < 0.05))
    for lab, k in (("無償配股", "stock"), ("純除息", "cash")):
        put(f"對照：{lab}除權息前第 3 天（全部股票）", sig_dt(p, (), k, None))
        put(f"對照：{lab}除權息前第 3 天（有個股期）", sig_dt(p, (), k, True))
    # 股東會停券：最後回補日的隔天（一樣有強制回補、暫停先賣後買，但不用掏錢）
    E, C2 = np.zeros(G["C"].shape, bool), np.zeros(G["C"].shape, bool)
    ci, ex = {c: x for x, c in enumerate(G["codes"])}, defaultdict(list)
    for a, c, _ in PH._rights()["rights"]:
        ex[c].append(a)
    cov = {}
    for mk, c, a, z, why in json.load(gzip.open(N.P.DATA / "research" / "swing51" / "term.json.gz")):
        if a not in G["di"] or c not in ci or a < DT.start:
            continue
        x, y = G["di"][a], ci[c]
        if why == "股東常會":
            E[x, y] = True
        for e in ex[y]:
            if 0 < e - x <= 8:
                cov[(e, y)] = min(cov.get((e, y), 99), e - x)
    put("對照：股東常會最後回補日的隔天（全部股票）", E & N.liquid(False) & D24.clean(1))
    # 自然實驗：最後回補日在除權前第 4 天或第 5 天（2015 年前後制度不同）→ 弱的那天有沒有跟著移
    X["最後回補日 × 哪一天盤中（全部股票，減同日股池）"] = {}
    for off in (4, 5):
        for k in (2, 3, 4, 5):
            m = np.zeros(E.shape, bool)
            for (e, y), o in cov.items():
                if o == off and e - k - 1 >= 0:
                    m[e - k - 1, y] = True
            a, c = pick(m & N.liquid(False) & D24.clean(1), 1)
            v = (r[a, c] - pool_ret(1)[1][a]) * 100
            v = v[np.isfinite(v)]
            X["最後回補日 × 哪一天盤中（全部股票，減同日股池）"][f"最後回補日＝除權前第 {off} 天、看第 {k} 天"] = [len(v), round(float(v.mean()), 2), round(float(v.mean() / (v.std(ddof=1) / len(v) ** 0.5)), 1)] if len(v) > 9 else [len(v)]
    X["第 k 天開→收（減同日股池，樣本內／樣本外 %、t）"] = {}
    for sf, lab in ((None, "全部"), (True, "有個股期")):
        for k in range(1, 9):
            a, c = pick(sig_dt({**p, "k": k}, sf=sf), 1)
            s = D24.stat(a, r[a, c] - pool_ret(1)[1][a])
            X["第 k 天開→收（減同日股池，樣本內／樣本外 %、t）"][f"{lab} 除權前第 {k} 天"] = [s[z] and [s[z]["n"], round(s[z]["avg"], 2), round(s[z]["t日"] or 0, 1)] for z in ("IS", "OOS")]
    # 能不能空：暫停融券賣出（m）、暫停借券賣出（b）名單，2022 起
    sus = {}
    for y in range(2022, 2027):
        sus.update(json.loads((N.P.DATA / "research" / "lu_short" / f"susp_{y}.json").read_text(encoding="utf-8")))
    z = [(G["codes"][c] in sus[days[a + 1]]["m"], G["codes"][c] in sus[days[a + 1]]["b"]) for a, c in zip(ta, ja) if (sus.get(days[a + 1]) or {}).get("ok")]
    X["進場日在暫停名單（2022 起，全部股票）"] = {"有資料": len(z), "暫停融券賣出": sum(x for x, _ in z), "暫停借券賣出": sum(x for _, x in z)}
    o = np.sort(r[t, j])
    X["集中度"] = {"檔數": len(set(j.tolist())), "平均%": float(o.mean() * 100), "拿掉跌最多的 5% 後%": float(o[max(1, len(o) // 20):].mean() * 100), "中位%": float(np.median(o) * 100)}
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
    X["進場日成交金額（萬元）"] = q(G["VAL"][t + 1, j])
    return X


VAR_DT = [("全部股票（現股做不到，只當對照）", {"sf": None}), ("沒有個股期的（做不到，只當對照）", {"sf": False}), ("不設停損", {"stop": None}), ("停損：開盤價 +5%", {"stop": ("open", 0.05)}),
          ("成本改 0.10%（個股期實際約略）", {"cost_mult": 0.10 / 0.23}), ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("進出各多付 0.2% 滑價", {"cost_mult": 1 + 0.004 / 0.0023}),
          ("只做認股權價值 < 前收 2%", {"flt": ("lowv",)}), ("只做認股權價值 ≥ 前收 2%", {"flt": ("highv",)}), ("只做上市", {"flt": ("tw",)}), ("只做上櫃", {"flt": ("tp",)}),
          ("只在加權季線上做", {"flt": ("up",)}), ("只在加權季線下做", {"flt": ("down",)}), ("只做開平或開高", {"flt": ("gapok",)}), ("進場日在處置中的不做", {"flt": ("nodisp",)}),
          ("對照：純除息前第 3 天", {"kind": "cash"}), ("對照：無償配股前第 3 天", {"kind": "stock"}), ("反過來：開盤買、收盤賣", {"side": "long", "stop": None})]


def variants(var, base_p, fn) -> dict:
    res = {}
    for label, kw in var:
        kw = dict(kw)
        r = fn({**base_p, **kw.pop("q", {})}, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    return res


def main_dt():
    X, res = dt_checks(), variants(VAR_DT, DT.params, run_dt)
    base = run_dt(DT.params)
    X["停損"] = D24.stop_stat(base)
    X["組合逐筆"] = D24.trade_checks(base, 1)
    X["官方日線比對"] = D25.official(base)
    X["1 分 K 比對"] = D25.m1_check(base)
    finish(DT, run_dt, X, res, D24.cases(base), OUT.with_name("20261227_dt.json"))


# ------------------------------------------------------------------ 第三支：融券最後回補日的隔天（任何原因），個股期開盤空、收盤補
CN = Spec(
    id="dt_covernext", name="融券最後回補日隔天放空（個股期，開盤空、收盤補）", kind="daytrade",
    idea="除息、股東會、現金增資之前，融券一定要在「最後回補日」以前買回來。期限一過，被迫的買盤突然消失，股價當天盤中容易走弱 → 最後回補日的下一個交易日，開盤用個股期放空、收盤回補。",
    economics="誰虧錢給你：趕在期限前不看價格買回的融券戶把股價墊高，隔天開盤還在這個價位買進的人。"
              "為什麼沒被套利掉：那幾天融券停券、現股也暫停先賣後買，能放空的只剩個股期和借券，想套利的人工具不夠。"
              "什麼情況會失效：停券制度取消；融券戶改用借券或個股期，不用被迫回補；個股期已經先跌（逆價差），從期貨賺不到這一段。",
    hypothesis="強制回補是有期限的被迫買盤，期限過後的第一天買盤消失、盤中走弱",
    universe="上市櫃普通股、有個股期（現在的名單）、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="停券預告的最後回補日之後第 off 個交易日開盤空（日期事先公告，前一天就列得出來）；開盤漲停或跌停不空；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（碰到就補）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額",
    execution="用股票的開盤價放空、收盤價回補（⚠ 沒有個股期歷史價格，價差、逆價差都沒算）；成本保守用現股當沖 0.23%；沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/swing51/term.json.gz（證交所、櫃買停券預告；上市 2015 起）",
          "data/strategy/stockfutures.json（現在有個股期的名單；拿來回測過去有前視偏差，早年有些股票還沒有個股期）", "data/research/margin_stock_hist、recent（融資融券餘額，2013 起）"],
    start="2015-01-05", is_end=IS_END, params={"off": 1, "q": 0.0, "top": 10},
    grid={"off": [0, 1, 2], "q": [0.0, 0.02, 0.05], "top": [5, 10, 20]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；集中在 3～4 月（股東會）和 6～8 月（除息）", live="未上線（研究）", script="scripts/research_ideas_20261227.py cn",
    oos_clean=False, notes=["看過 dt_rightsd3 的對照組（包含樣本外）才想到 → 樣本外不乾淨", "同一天測了 sw_rightspre、dt_rightsd3、dt_covernext 三個做法；現象掃描 3,192 格，加上逐日與對照拆解約 100 格",
                            "2026-12 的 dt50 R7 測過類似想法（只看除息、高券資比），因為現股暫停先賣後買而作廢；這裡改用個股期"])
WHY = {"agm": ("股東常會",), "div": ("除息", "除權、息", "除權息", "除權"), "right": ("現金增資", "現增除權")}


def ev_cn(off=1, why=None) -> np.ndarray:
    """進場日 t＝最後回補日後第 off 個交易日 → 標在 t−1（前一天收盤就知道）"""
    k = ("CN", off, why)
    if k not in G:
        ci, E = {c: x for x, c in enumerate(G["codes"])}, np.zeros(G["C"].shape, bool)
        for mk, c, a, z, w in json.load(gzip.open(N.P.DATA / "research" / "swing51" / "term.json.gz")):
            if a in G["di"] and c in ci and a >= CN.start and (why is None or w in WHY[why]) and w != "減資":
                x = G["di"][a] + off - 1
                if 0 <= x < len(E):
                    E[x, ci[c]] = True
        G[k] = E
    return G[k].copy()


def short_ratio() -> np.ndarray:
    """5 天前的券資比（回補高峰之前；當天晚上公布，用的時候早就知道）"""
    with np.errstate(invalid="ignore", divide="ignore"):
        return PH._shift(PH.short_bal(), 5) / PH._shift(PH.margin_bal() if np.isfinite(PH.margin_bal()).any() else PH.margin_flow()[0], 5)


def sig_cn(p, flt=(), why=None, sf=True) -> np.ndarray:
    import research_dt_exday as EX
    S = ev_cn(p["off"], why) & N.liquid(False) & D24.clean(1)
    if sf is not None:
        S = S & (EX.sf_mask()[None, :] == sf)
    if p["q"] > 0:
        S = S & b(short_ratio() >= p["q"])
    F, mon = N.feats(), np.array([int(d[5:7]) for d in G["days"]])[:, None]
    for f in flt:
        with np.errstate(invalid="ignore"):
            S = S & (cond(f, 0) if f in ("tw", "tp", "up", "down", "nodisp", "gapok") else
                     b({"lowq": short_ratio() < 0.02, "gapdn": ~cond("gapok", 0), "r5up": F["r5"] > 0, "r5dn": F["r5"] <= 0, "val10": F["val20"] >= 1e9,
                        "vallow": F["val20"] < 1e9, "peak": np.isin(mon, (3, 4, 6, 7, 8)) & np.ones(S.shape, bool), "off": ~np.isin(mon, (3, 4, 6, 7, 8)) & np.ones(S.shape, bool)}[f]))
    return S


def run_cn(p, cost_mult=1.0, seed=None, flt=(), stop=("prev", 0.075), why=None, sf=True, side="short", rank="val") -> Result:
    sc = N.feats()["val20"] if rank == "val" else short_ratio()
    r = N.dt_sim(N.prev(sig_cn(p, flt, why, sf)), N.prev(np.nan_to_num(sc)), side, cost_mult=cost_mult, stop=stop, top=p["top"], start=CN.start, seed=seed)
    for x in r.trades:
        x["side"] = "空" if side == "short" else "多"
    return r


def cn_checks() -> dict:
    p, X, days = CN.params, {}, np.array(G["days"])
    r, pm = pool_ret(1)

    def put(lab, m):
        t, j = pick(m, 1)
        X[lab] = {"毛報酬": D24.stat(t, r[t, j]), "減同日股池": D24.stat(t, r[t, j] - pm[t])}
        return t, j

    t, j = put("採用版（有個股期，任何原因）", sig_cn(p))
    put("沒有個股期", sig_cn(p, sf=False))
    ta, ja = put("全部股票", sig_cn(p, sf=None))
    for w, lab in (("agm", "股東常會"), ("div", "除權息"), ("right", "現金增資")):
        put(f"原因：{lab}（有個股期）", sig_cn(p, why=w))
        put(f"原因：{lab}（全部股票）", sig_cn(p, why=w, sf=None))
    X["減掉配對對照後（採用版）"] = D24.stat(t, r[t, j] - D24.matched(t, j, 1))
    d = days[t]
    X["逐年 [筆數, 毛報酬, 減同日股池]"] = {y: [int(k.sum()), round(float(np.nanmean(r[t, j][k])) * 100, 2), round(float(np.nanmean((r[t, j] - pm[t])[k])) * 100, 2)]
                                for y in sorted({x[:4] for x in d}) for k in [np.char.startswith(d, y)]}
    for lo, hi in ((0, .01), (.01, .02), (.02, .05), (.05, .1), (.1, 9)):
        q = short_ratio()
        with np.errstate(invalid="ignore"):
            put(f"5 天前券資比 {lo:.0%}～{'' if hi > 1 else f'{hi:.0%}'}（有個股期）", sig_cn(p) & b((q >= lo) & (q < hi)))
    for n in ("tw", "tp", "up", "down", "nodisp", "gapok", "gapdn", "r5up", "r5dn", "val10", "vallow", "peak", "off"):
        put(f"分組：{n}", sig_cn(p, (n,)))
    A, U = G["A"], N.liquid(False)
    with np.errstate(invalid="ignore", divide="ignore"):
        on = np.where(G["BAD"], np.nan, G["O"] / G["REF"] - 1)
        pon = np.array([np.nanmean(x[u]) if u.sum() > 20 and np.isfinite(x[u]).any() else np.nan for x, u in zip(on, U)])
    X["逐日（有個股期，減同日股池 %）：[隔夜 樣本內, 樣本外]、[開→收 樣本內, t, 樣本外, t]"] = {}
    for off in range(-5, 8):
        a, c = pick(sig_cn({**p, "off": off}), 1)
        x, y = D24.stat(a, on[a + 1, c] - pon[a + 1]), D24.stat(a, r[a, c] - pm[a])
        X["逐日（有個股期，減同日股池 %）：[隔夜 樣本內, 樣本外]、[開→收 樣本內, t, 樣本外, t]"][f"最後回補日{off:+d}"] = [
            [round(x[z]["avg"], 2) for z in ("IS", "OOS")], [round(v, 2) for z in ("IS", "OOS") for v in (y[z]["avg"], y[z]["t日"] or 0)]]
    # 一多一空：空這些、同一天多同股池（用同日股池平均代替）；同一天很多檔時只算一個樣本
    ud = np.unique(t)
    dm = np.array([np.nanmean((r[t, j] - pm[t])[t == x]) for x in ud])
    X["每天先平均（減同日股池）"] = {"天數": len(ud), "平均%": float(np.nanmean(dm) * 100), "跌的天數比例%": float((dm < 0).mean() * 100),
                        "一天最多幾檔": int(np.bincount(t).max()), "拿掉最好 5% 的天後%": float(np.sort(dm)[max(1, len(dm) // 20):].mean() * 100)}
    sus = {}
    for y in range(2022, 2027):
        sus.update(json.loads((N.P.DATA / "research" / "lu_short" / f"susp_{y}.json").read_text(encoding="utf-8")))
    z = [(G["codes"][c] in sus[days[a + 1]]["m"], G["codes"][c] in sus[days[a + 1]]["b"]) for a, c in zip(t, j) if (sus.get(days[a + 1]) or {}).get("ok")]
    X["進場日在暫停名單（2022 起，有個股期）"] = {"有資料": len(z), "暫停融券賣出": sum(x for x, _ in z), "暫停借券賣出": sum(x for _, x in z)}
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
    X["進場日成交金額（萬元）"] = q(G["VAL"][t + 1, j])
    # 和除息日當沖空（dt_exday）、除息黑K（live_exdiv）同一檔 10 天內是否重疊：只算同一天同一檔
    mine = {(G["codes"][c], days[a + 1]) for a, c in zip(t, j)}
    for f in sorted((N.P.DATA / "research" / "reports").glob("*_trades.csv")):
        if f.name.startswith(("dt_covernext", "sw_rightspre")):
            continue
        o = {(x[0], x[3]) for x in csv.reader(open(f, encoding="utf-8-sig")) if len(x) > 3 and x[2] == "空"}
        if len(mine & o) >= 5:
            X.setdefault("同日同檔（佔本策略事件比例）", {})[f.name[:-11]] = round(len(mine & o) / len(mine), 3)
    return X


VAR_CN = [("全部股票（現股做不到，只當對照）", {"sf": None}), ("沒有個股期的（做不到，只當對照）", {"sf": False}), ("只做股東常會", {"why": "agm"}), ("只做除權息", {"why": "div"}),
          ("只做現金增資", {"why": "right"}), ("不設停損", {"stop": None}), ("停損：開盤價 +5%", {"stop": ("open", 0.05)}), ("成本改 0.10%（個股期實際約略）", {"cost_mult": 0.10 / 0.23}),
          ("進出各多付 0.05% 滑價", {"cost_mult": 1 + 0.001 / 0.0023}), ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("進出各多付 0.2% 滑價", {"cost_mult": 1 + 0.004 / 0.0023}),
          ("改成券資比高的優先", {"rank": "ratio"}), ("券資比 < 2%", {"flt": ("lowq",)}), ("只做開平或開高", {"flt": ("gapok",)}), ("只做開低", {"flt": ("gapdn",)}),
          ("只在加權季線上做", {"flt": ("up",)}), ("只在加權季線下做", {"flt": ("down",)}), ("前 5 天漲的才做", {"flt": ("r5up",)}), ("前 5 天跌的才做", {"flt": ("r5dn",)}),
          ("只做 20 日均成交 ≥ 10 億", {"flt": ("val10",)}), ("只做上市", {"flt": ("tw",)}), ("只做上櫃", {"flt": ("tp",)}), ("進場日在處置中的不做", {"flt": ("nodisp",)}),
          ("反過來：開盤買、收盤賣", {"side": "long", "stop": None})]


def main_cn():
    X, res = cn_checks(), variants(VAR_CN, CN.params, run_cn)
    base = run_cn(CN.params)
    X["停損"] = D24.stop_stat(base)
    X["組合逐筆"] = D24.trade_checks(base, 1)
    X["官方日線比對"] = D25.official(base)
    finish(CN, run_cn, X, res, D24.cases(base), OUT.with_name("20261227_cn.json"))


def cn_local():
    """不需要個股日線的補充檢查（用存好的逐筆明細＋1 分 K＋暫停名單）：跌在什麼時候、晚幾分鐘空差多少、集中在哪些股票"""
    import re
    tr = [x for x in csv.reader(open(N.P.DATA / "research" / "reports" / "dt_covernext_trades.csv", encoding="utf-8-sig"))][1:]
    want, X = {(x[3], x[0]): float(x[6]) for x in tr}, {}
    st = lambda v: {"n": len(v), "avg": round(float(np.mean(v)), 3), "med": round(float(np.median(v)), 3), "t": round(float(np.mean(v) / (np.std(v, ddof=1) / len(v) ** 0.5)), 1)} if len(v) > 9 else {"n": len(v)}  # noqa: E731
    rows = {}
    for f in sorted((N.P.DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for k, v in json.loads(gzip.decompress(f.read_bytes())).items():
            d, c = k.split("|")
            if (d, c) in want and v and v[1] and v[1][0][0] <= 2 and v[1][-1][0] >= 255:
                rows[(d, c)] = v[1]
    X["有 1 分 K 的筆數（2024 起、偏大型股）"] = [len(rows), len(want)]
    at = lambda bs, m: next((1 + b_[1] / 1e4 for b_ in bs if b_[0] >= m), None)  # noqa: E731
    seg = defaultdict(list)
    for bs in rows.values():
        o, z = 1 + bs[0][1] / 1e4, 1 + bs[-1][4] / 1e4
        for m in (1, 5, 15, 30, 60, 120, 180, 240):
            if at(bs, m):
                seg[f"空在 {9 + m // 60:02d}:{m % 60:02d}、收盤補的毛報酬%"].append(-(z / at(bs, m) - 1) * 100)
                seg[f"開盤到 {9 + m // 60:02d}:{m % 60:02d} 的漲跌%"].append((at(bs, m) / o - 1) * 100)
        seg["空在開盤、收盤補的毛報酬%"].append(-(z / o - 1) * 100)
    X["盤中時間"] = {k: st(v) for k, v in sorted(seg.items())}
    dt = json.loads((N.P.DATA / "strategy" / "daytrade.json").read_text(encoding="utf-8"))
    ds = {d: set(v["x"]) for d, v in dt["days"].items() if v.get("x")}
    k = [(d, c) for d, c in want if d in ds]
    X["進場日在現股「暫停先賣後買」名單（2026-06 起）"] = [sum(c in ds[d] for d, c in k), len(k)]
    by, day = defaultdict(list), defaultdict(list)
    for (d, c), r_ in want.items():
        by[c].append(r_)
        day[d].append(r_)
    s_ = sorted(by.values(), key=lambda v: -sum(v))
    X["集中度"] = {"檔數": len(by), "總和%": round(sum(map(sum, s_)), 1), "賺最多的 20 檔合計%": round(sum(map(sum, s_[:20])), 1),
                "拿掉賺最多 20 檔後每筆%": round(float(np.mean([x for v in s_[20:] for x in v])), 3), "有賺的檔數比例": round(float(np.mean([sum(v) > 0 for v in s_])), 3)}
    m = {k: [float(np.mean(v)) for d, v in day.items() if re.match(k, d)] for k in ("201[5-9]", "202[0-2]", "202[3-6]")}
    X["每天先平均的淨報酬%"] = {k: st(v) for k, v in m.items()}
    X["同一個月淨報酬合計為負的月份比例"] = round(float(np.mean([sum(sum(v) for d, v in day.items() if d[:7] == q) < 0 for q in {d[:7] for d in day}])), 3)
    X["分月每筆%"] = {f"{q} 月": [len(v), round(float(np.mean(v)), 2)] for q in range(1, 13) for v in [[r_ for (d, _), r_ in want.items() if int(d[5:7]) == q]] if v}
    OUT.with_name("20261227_cn1m.json").write_text(json.dumps(X, ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False), flush=True)


def main_sw():
    X, res = event_checks(), variants(VAR, SW.params, run)
    base = run(SW.params)
    X["組合逐筆"] = D24.trade_checks(base, SW.params["H"])
    X["官方日線比對"] = D25.official(base)
    finish(SW, run, X, res, D24.cases(base), OUT)


def finish(spec, fn, X, res, cs, out):
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "（判讀中，數字見下表）", "opt": [("、".join(f"{k} {'／'.join(map(str, v))}" for k, v in spec.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "（判讀中）", "cases": cs}
    oc = X["官方日線比對"]
    N.main_for(spec, fn, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    for a in [x for x in sys.argv[1:] if x in ("sw", "dt", "cn", "cn1m")] or ["sw", "dt", "cn"]:
        {"sw": main_sw, "dt": main_dt, "cn": main_cn, "cn1m": cn_local}[a]()
