#!/usr/bin/env python3
"""
Qullamaggie 三種交易（突破／EP 跳空／拋物線做空）回測；規格 docs/research/qulla/prereg.md；只算、不下單
  need   數各種參數範圍要多少 1 分 K、缺多少，輸出缺的清單 data/research/qulla/need_1m.json（intraday_qulla 抓）
  lead   重建後最好的兩版再攻一次＋缺 1 分 K 有沒有偏 → lead.json
  scan   三種策略 × 原文／台股版 × 收盤／盤中：單筆統計、帳戶、逐一拿掉規則 → scan.json
用法：python scripts/research_qulla.py need｜scan｜rebuild｜lead（個股日線只有 Actions 有：research.yml job=study）
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_qulla_lib as Q  # noqa: E402

G = Q.G
WIDE = {"bo 主版本": Q.BO, "bo 原文": Q.LIT["bo"], "bo 鄰近": {**Q.BO, "rank": .8, "adr": .03, "run": .2, "age": 5}, "bo 不看型態": {**Q.BO, "hl": False, "contr": False},
        "bo 近10天高": {**Q.BO, "line": "top10"}, "bo 全拿掉": {**Q.BO, "hl": False, "contr": False, "trend": False},
        "ep 主版本": Q.EP, "ep 原文": Q.LIT["ep"], "ep 原文不看財報": {**Q.LIT["ep"], "rev": None, "eps": None}, "ep 鄰近": {**Q.EP, "gap": .04, "rev": 0.0},
        "ep 不看營收": {**Q.EP, "rev": None}, "ps 主版本": Q.PS, "ps 原文": Q.LIT["ps"], "ps 鄰近": {**Q.PS, "up": .4}, "ps 不管券": {**Q.PS, "short": False}}
# 抓的優先順序：永豐每天有流量上限，主版本先抓齊；同一級裡日子隨機排，抓到一半也不會偏向某段行情
FETCH = ["bo 主版本", "ep 主版本", "ps 主版本", "bo 原文", "ep 原文不看財報", "ps 原文", "bo 不看型態", "bo 全拿掉", "bo 近10天高", "bo 鄰近", "ep 不看營收", "ep 鄰近", "ps 鄰近"]


def dump(nm, x):
    Q.OUT.mkdir(parents=True, exist_ok=True)
    f = lambda v: round(float(v), 4) if isinstance(v, (float, np.floating)) else int(v) if isinstance(v, np.integer) else str(v)  # noqa: E731
    clean = lambda v: {str(k): clean(z) for k, z in v.items()} if isinstance(v, dict) else [clean(z) for z in v] if isinstance(v, (list, tuple)) else \
        v if v is None or isinstance(v, (int, str, bool)) else f(v)  # noqa: E731
    (Q.OUT / f"{nm}.json").write_text(json.dumps(clean(x), ensure_ascii=False, indent=0), encoding="utf-8")


def need():
    F, have, res, tot = Q.feats(), {}, {}, {}
    for f in sorted((Q.L.D / "intraday_1m").glob("*.json.gz")):
        have[f.name[:7]] = set(json.loads(gzip.decompress(f.read_bytes())))
    pc = Q.sh(Q.L.ff(G["C"]))
    for nm, p in WIDE.items():
        m = Q.need_mask(p)
        ks = [(int(t), int(j)) for t, j in zip(*np.nonzero(m))]
        miss = [k for k in ks if f"{G['days'][k[0]]}|{G['codes'][k[1]]}" not in have.get(G["days"][k[0]][:7], ())]
        E = Q.events_close(p)
        res[nm] = {"要": len(ks), "缺": len(miss), "收盤版事件": len(E["t"]), "收盤版 2020 前": sum(G["days"][t] < "2020" for t in E["t"])}
        if nm in FETCH:
            for k, h in zip(miss, np.random.default_rng(1).random(len(miss))):
                tot[k] = min(tot.get(k, (99, h)), (FETCH.index(nm), h))
        print(nm, res[nm], flush=True)
    rows = [[G["days"][t], G["codes"][j], round(float(pc[t, j]), 4)] for t, j in sorted(tot, key=tot.get)]
    res["各級要抓"] = {nm: sum(v[0] == i for v in tot.values()) for i, nm in enumerate(FETCH)}
    res["合計要抓"] = len(rows)
    res["日線"] = {"起": G["days"][0], "迄": G["days"][-1], "檔數": len(G["codes"]), "整天刪掉": G["dropped"], "燈號天數（紅黃綠）": np.bincount(F["light"], minlength=3).tolist()}
    dump("need", res)
    (Q.OUT / "need_1m.json").write_text(json.dumps(rows), encoding="utf-8")
    print(res["合計要抓"], res["日線"])


CUT = {"close": "2019-12-31", "min": "2023-12-31"}
BASES = {"bo": Q.BO, "ep": Q.EP, "ps": Q.PS}
_EV: dict = {}
ENTRY = ("kind", "side", "rank", "adr", "run", "age", "base", "hl", "contr", "trend", "width", "orn", "line", "gap", "vol", "pace", "rev", "eps", "quiet",
         "up", "small", "short", "above", "way", "stop")


def events(p, mode, delay=1, seed=None):
    k = (mode, delay, seed, *(repr(p.get(x)) for x in ENTRY))
    if k not in _EV:
        E = Q.events_close(p) if mode == "close" else Q.events_min(p, delay, seed)
        _EV[k] = rand_like(E, p, seed) if mode == "close" and seed is not None else E
    return _EV[k]


def rand_like(E, p, seed):
    """收盤版隨機對照：同一天、同樣檔數，從股池隨機挑（多單一樣要收紅、沒漲停、停損寬度不超過規定；空單一樣要有券）"""
    F, rng = Q.feats(), np.random.default_rng(100 + seed)
    A, C, O = G["A"], G["C"], G["O"]
    T, J, X, S = [], [], [], []
    for t in np.unique(E["t"]):
        n = int((E["t"] == t).sum())
        with np.errstate(invalid="ignore", divide="ignore"):
            if E["side"] > 0:
                w = A[t] / F["La"][t] - 1
                ok = F["U"][t] & ~G["BAD"][t] & (C[t] > O[t]) & (C[t] < G["lu"][t]) & (w > 0) & (w <= (p["width"] or 9) * F["adr"][t])
                px, st = A[t], F["La"][t]
            else:
                st = np.nanmax(F["Ha"][t - 5:t], 0)
                px = F["Oa"][t]
                ok = F["U"][t] & ~G["BAD"][t] & F["short"][t] & ~F["disp"][t] & (O[t] > G["ld"][t]) & (O[t] < G["lu"][t]) & (st > px)
        js = np.flatnonzero(ok)
        js = rng.choice(js, min(n, len(js)), replace=False)
        T += [t] * len(js); J += list(js); X += list(px[js]); S += list(st[js])
    return Q._ev(T, J, X, S, E["side"], [999 if E["side"] > 0 else -1] * len(T))


def one(p, mode, size=Q.SIZE, mult=1.0, seed=None, delay=1, start=None, slip=None, rnd=None):
    E = events(p, mode, delay, seed)
    P = Q.paths(E, p, mult, slip)
    return E, P, Q.book([(E, P, p)], start or (Q.START if mode == "close" else Q.M_START), size=size, rnd=rnd)


def row(p, mode, luck=0, **k):
    E, P, R = one(p, mode, **k)
    c = CUT[mode]
    st = k.get("start") or (Q.START if mode == "close" else Q.M_START)
    m = np.array([G["days"][t] >= st for t in E["t"]], bool)
    o = {"單筆": Q.split(E, P, p, c, mask=m), "帳戶": {"all": Q.acct(R), "IS": Q.acct(R, st, c), "OOS": Q.acct(R, Q.V._next_day(c))}, "資金不夠跳過": R.extra["skip"]}
    if luck:
        z = [Q.acct(Q.book([(E, P, p)], st, size=k.get("size", Q.SIZE), rnd=i)) for i in range(luck)]
        o["抽籤中位"] = {x: float(np.median([q[x] for q in z])) for x in ("sharpe", "ann", "mdd")} | {"最差回撤": float(min(q["mdd"] for q in z))} if E["t"].size > 5 else {}
    return o


def brief(o):
    f = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    a = o["單筆"].get("all", {"n": 0})
    s = f"n{a['n']} 每筆{f(a.get('avg'))} t{f(a.get('t'), 1)} 勝{f(a.get('win'), 0)} R{f(a.get('R'))} 去頭5%{f(a.get('ex5'))}"
    for k in ("IS", "OOS"):
        s += f" {k}{f((o['單筆'].get(k) or {}).get('avg'))}"
    b = o["帳戶"]
    return s + "｜" + " ".join(f"{k} 夏{f(b[k]['sharpe'])} 年{f(b[k]['ann'], 1)} DD{f(b[k]['mdd'], 0)}" for k in ("all", "IS", "OOS")) + (f"｜抽籤{f(o['抽籤中位'].get('sharpe'))}" if o.get("抽籤中位") else "")


def scan(kind=None, only=None):
    F = Q.feats()
    kinds = [kind] if kind else ["bo", "ep", "ps"]
    modes = [only] if only else ["close", "min"]
    m = np.zeros(G["C"].shape, bool)
    for nm, p in WIDE.items():
        if nm in FETCH and nm[:2] in kinds:
            m |= Q.need_mask(p)
    res = {"1分K": Q.load_bars(m) if "min" in modes else None, "asOf": G["days"][-1]}
    print(res)
    for kd in kinds:
        B = BASES[kd]
        V = {"台股版": {}, "原文版": Q.LIT[kd]}
        if kd != "ps":
            V |= {"不看燈": {"gate": 0, "half": None}, "只在綠燈": {"gate": 2, "half": None}, "紅燈不做": {"gate": 1, "half": None}, "不先賣一半": {"part": 0}, "第3天賣一半": {"part_day": 3},
                  "賣1/3": {"part": 0.33}, "停損不移成本": {"be": False}, "20日線出": {"ma": 20}, "5日線出": {"ma": 5}, "不停損": {"stop": False}, "隔天開盤賣": {"exit_at": "open"},
                  "不限停損寬度": {"width": None}, "停損寬度減半": {"width": B["width"] / 2}, "20日線＋不賣一半": {"ma": 20, "part": 0}}
        if kd == "bo":
            V |= {f"排名前{100 - r * 100:.0f}%": {"rank": r} for r in (.8, .95, .98)} | {f"ADR≥{a:.0%}": {"adr": a} for a in (.03, .05)} | {f"起漲{a:.0%}": {"run": a} for a in (.2, .5)} \
                | {f"橫盤≥{a}天": {"age": a} for a in (5, 15)} | {"不看低點墊高": {"hl": False}, "不看收斂": {"contr": False}, "不看均線": {"trend": False}, "都不看型態": {"hl": False, "contr": False},
                                                          "上沿改近10天高": {"line": "top10"}}
        if kd == "ep":
            V |= {f"跳空≥{a:.0%}": {"gap": a} for a in (.04, .06, .07)} | {f"量≥{a}倍": {"vol": a, "pace": z} for a, z in ((0, 0), (2, .67), (4, 1.5), (6, 2))} \
                | {"不看營收": {"rev": None}, "營收≥0": {"rev": 0.0}, "營收≥50%": {"rev": .5}, "營收≥100%": {"rev": 1.0}, "加季EPS≥25%": {"eps": .25}, "前半年漲≤20%": {"quiet": .2}, "前半年漲≤0": {"quiet": 0.0},
                   "原文不看財報": {**Q.LIT["ep"], "rev": None, "eps": None}}
        if kd == "ps":
            V |= {f"拋物線≥{a:.0%}": {"up": a} for a in (.4, .6, .8)} | {f"連漲≥{a}天": {"run": a} for a in (2, 4, 5)} | {"只准平盤上空": {"above": True}, "不管券": {"short": False}, "當天回補": {"cover": "day"},
                  "不停損": {"stop": False}, "抱5天": {"cover": "x", "maxd": 5}, "抱10天": {"cover": "x", "maxd": 10}, "停損寬度≤2ADR": {"width": 2.0}}
        for mode in modes:
            W = dict(V)
            if mode == "min":
                W |= {"開盤1分鐘": {"orn": 1}, "開盤15分鐘": {"orn": 15}, "開盤60分鐘": {"orn": 60}}
                if kd == "ps":
                    W |= {f"進場法{i}": {"way": i} for i in "123"}
            out = {}
            for nm, ch in W.items():
                out[nm] = row({**B, **ch}, mode, luck=20 if nm in ("台股版", "原文版") else 0)
                print(kd, mode, nm, brief(out[nm]), flush=True)
            for nm, k in {"成本加倍": {"mult": 2.0}, "等權10%不看停損": {"size": {"risk": None, "cap": .1}}, "等權20%": {"size": {"risk": None, "cap": .2}}, "風險0.5%": {"size": {"risk": .005, "cap": .2}},
                          "風險0.25%": {"size": {"risk": .0025, "cap": .2}}, "小帳戶25%×4檔": {"size": {"risk": .01, "cap": .25, "n": 4}}, "風險2%": {"size": {"risk": .02, "cap": .3}},
                          **{f"隨機{i}": {"seed": i} for i in range(5)}, **({"晚3分鐘": {"delay": 3}, "晚10分鐘": {"delay": 10}, "滑價0": {"slip": 0.0}, "滑價0.6%": {"slip": .006}} if mode == "min" else {"2020-03 起": {"start": Q.M_START}})}.items():
                out[nm] = row(B, mode, **k)
                print(kd, mode, nm, brief(out[nm]), flush=True)
            # 分燈號
            p = {**B, "gate": 0}
            E = events(p, mode)
            P = Q.paths(E, p)
            lt = F["light"][E["t"]] if len(E["t"]) else np.array([])
            out["燈號"] = {c: Q.split(E, P, p, CUT[mode], mask=lt == i) for i, c in enumerate("紅黃綠")}
            yr = np.array([G["days"][t][:4] for t in E["t"]])
            out["逐年單筆"] = {y: [int((yr == y).sum()), float(np.mean([h["ret"] for h, q in zip(P, yr == y) if q]) * 100)] for y in np.unique(yr)}
            print(kd, mode, {c: (x.get("all", {}).get("n"), x.get("all", {}).get("avg")) for c, x in out["燈號"].items()}, out["逐年單筆"], flush=True)
            res[f"{kd}_{mode}"] = out
    dump("scan_" + "_".join(kinds + modes), res)


def restop(E, w):
    """停損改成固定 −w（多）／+w（空）；w=None 不動"""
    return E if w is None else Q.daystop({**E, "stop": E["px"] * (1 - E["side"] * w)})


def rebuild():
    """破壞與重建：核心如果是「少數大贏家＋隔夜溢價」，停損放寬、抱久、收盤買應該變好；每一版都和同一天隨機挑的股票比（5 次平均）"""
    F = Q.feats()
    m = np.zeros(G["C"].shape, bool)
    for nm in ("bo 主版本", "bo 近10天高", "ep 主版本"):
        m |= Q.need_mask(WIDE[nm])
    print(Q.load_bars(m))
    LOOSE = {"stop": True, "part": 0, "ma": 20}
    V = {
        "bo": {"第0版：圖中規則": ({}, None), "第1版：停損放寬到 10%": ({}, .10), "第2版：再加不賣一半、跌破20日線才出": (LOOSE, .10), "第2b版：跌破60日線才出": ({**LOOSE, "ma": 60}, .15), "第2c版：固定抱60天": ({"part": 0, "ma": None, "maxd": 60}, .15),
               "第3版：第2版＋不限停損寬度": ({**LOOSE, "width": None}, .10), "第3b版：第3版＋不看橫盤型態": ({**LOOSE, "width": None, "hl": False, "contr": False, "trend": False, "age": 5}, .10),
               "第3c版：第3版＋上沿改近10天高": ({**LOOSE, "width": None, "line": "top10"}, .10), "第4版：3b＋跌破60日線才出": ({**LOOSE, "ma": 60, "width": None, "hl": False, "contr": False, "trend": False, "age": 5}, .15)},
        "ep": {"第0版：圖中規則": ({}, None), "第1版：停損放寬到 10%": ({}, .10), "第2版：再加不賣一半、跌破20日線才出": (LOOSE, .10), "第2b版：跌破60日線才出": ({**LOOSE, "ma": 60}, .15), "第2c版：固定抱60天": ({"part": 0, "ma": None, "maxd": 60}, .15),
               "第3版：第2版＋不看量": ({**LOOSE, "vol": 0, "pace": 0.0, "width": None}, .10), "第3b版：第3版＋前半年漲 ≤20%": ({**LOOSE, "vol": 0, "pace": 0.0, "width": None, "quiet": .2}, .10)}}
    res = {}
    for kd, W in V.items():
        for mode in ("close", "min"):
            for nm, (ch, w) in W.items():
                p = {**BASES[kd], **ch}
                st = Q.START if mode == "close" else Q.M_START
                E = restop(events(p, mode), w)
                P = Q.paths(E, p)
                R = Q.book([(E, P, p)], st)
                o = {"單筆": Q.split(E, P, p, CUT[mode]), "帳戶": {"all": Q.acct(R), "IS": Q.acct(R, st, CUT[mode]), "OOS": Q.acct(R, Q.V._next_day(CUT[mode]))}}
                Ec = events(p, mode)
                r = []
                for sd in range(5):                       # 同一天、同樣檔數、隨機股票，一律收盤買（盤中版也用收盤買的隨機股比，沒有全市場 1 分 K）
                    X = restop(rand_like(Ec, p, sd), w)
                    y = Q.split(X, Q.paths(X, p), p, CUT[mode])
                    r.append([y[k].get("avg", np.nan) for k in ("all", "IS", "OOS")])
                o["隨機股每筆（全、內、外）"] = np.nanmean(np.array(r, float), 0).tolist()
                z = [Q.acct(Q.book([(E, P, p)], st, rnd=i)) for i in range(10)]
                o["抽籤中位"] = {x: float(np.median([q[x] for q in z])) for x in ("sharpe", "ann", "mdd")}
                res[f"{kd}_{mode}_{nm}"] = o
                print(kd, mode, nm, brief(o), "隨機股", [round(v, 2) for v in o["隨機股每筆（全、內、外）"]], flush=True)
    # EP 反面：跳空 ≥5% 開盤空、收盤補（一定在平盤上；當沖成本＋來回滑價 0.2%）
    for g0, g1 in ((.03, .05), (.05, .07), (.07, .095)):
        for nm, rv in (("全部", None), ("營收年增≥25%", .25)):
            gp = G["O"] / G["REF"] - 1
            with np.errstate(invalid="ignore"):
                m = F["U"] & ~G["BAD"] & (gp >= g0) & (gp < g1) & (G["O"] < G["lu"]) & ~F["disp"] & (True if rv is None else F["yoy"] >= rv)
                m[:Q.bisect.bisect_left(G["days"], "2014-07-01")] = False   # 當沖先賣後買 2014-06-30 才開放
                x = np.where(G["C"] >= G["lu"], G["C"] / G["O"] - 1, G["C"] / G["O"] - 1)
                hit = G["H"] >= G["REF"] * 1.075
                x = np.where(hit, np.maximum(G["REF"] * 1.075, G["O"]) / G["O"] - 1, x) if g1 <= .07 else x
            t, j = np.nonzero(m)
            d = np.array([G["days"][a] for a in t])
            r = -x[t, j] - Q.CD - Q.SLIP
            k = f"反面：跳空 {g0:.0%}～{g1:.1%} 開盤空、收盤補・{nm}"
            res[k] = {a: Q.stat(r[q], r[q], np.ones(q.sum()), np.array([z[:10] for z in d[q]])) for a, q in (("all", d > ""), ("IS", d <= "2019-12-31"), ("OOS", d > "2019-12-31"))}
            print(k, {a: (v["n"], round(float(v["avg"]), 2), round(float(v["t"]), 1)) for a, v in res[k].items()}, flush=True)
    dump("rebuild", res)


L0 = {"stop": True, "part": 0, "width": None}
LEAD = {"ep": ({**Q.EP, **L0, "ma": 20, "vol": 0, "pace": 0.0}, .10), "bo": ({**Q.BO, **L0, "ma": 60, "hl": False, "contr": False, "trend": False, "age": 5}, .15)}   # 重建版（規則, 停損寬度）；ep 就是紙上追蹤的規則


def lead():
    """重建後唯一比 0050 好看的兩版（盤中版）再攻一次：鄰近參數、延遲、滑價、逐年、對 0050 的超額、同一天隨機股票的整個帳戶；另查缺 1 分 K 的股票日有沒有偏"""
    F, bench, res = Q.feats(), Q.L.bench_0050(), {}
    AF, Oa = G["AF"], Q._F["Oa"]
    for kd, (B, w) in LEAD.items():
        m = Q.need_mask(B)
        out = {"1分K": Q.load_bars(m)}
        t, j = np.nonzero(m)
        k = t < len(G["days"]) - 11
        t, j = t[k], j[k]
        has = np.array([Q.BARS.get((a, c)) is not None for a, c in zip(t, j)], bool)
        with np.errstate(invalid="ignore"):
            z = {"開盤到收盤%": AF[t, j] / Oa[t, j] - 1, "收盤後 10 天%": AF[t + 10, j] / AF[t, j] - 1}
        out["缺的有沒有偏"] = {nm: {"筆數": int(q.sum()), **{x: round(float(np.nanmean(v[q]) * 100), 2) for x, v in z.items()}, "近 20 天被處置%": round(float(np.mean([F["disp"][max(0, a - 20):a + 1, c].any() for a, c in zip(t[q], j[q])]) * 100), 1)}
                          for nm, q in (("有 1 分 K", has), ("沒有", ~has)) if q.any()}
        print(kd, out, flush=True)

        def acc(ch=None, wd=w, mode="min", rand=None, luck=0, delay=1, **kw):
            p = {**B, **(ch or {})}
            E = events(p, mode, delay)
            E = restop(E if rand is None else rand_like(E, p, rand), wd)
            P = Q.paths(E, p, kw.get("mult", 1.0), kw.get("slip"))
            R = Q.book([(E, P, p)], Q.M_START, size=kw.get("size", Q.SIZE))
            st = np.array([G["days"][a] >= Q.M_START for a in E["t"]], bool)
            o = {"單筆": Q.split(E, P, p, CUT["min"], mask=st), "帳戶": {"all": Q.acct(R), "IS": Q.acct(R, Q.M_START, CUT["min"]), "OOS": Q.acct(R, Q.V._next_day(CUT["min"]))}, "alpha": Q.L.alpha(R.rets(), bench)}
            ds = sorted(R.eq)
            last = {d[:4]: R.eq[d] for d in ds}
            ys = sorted(last)
            o["逐年%"] = {y: round((last[y] / (last[ys[i - 1]] if i else R.eq[ds[0]]) - 1) * 100, 1) for i, y in enumerate(ys)}
            if luck:
                q = [Q.acct(Q.book([(E, P, p)], Q.M_START, rnd=i)) for i in range(luck)]
                o["抽籤"] = {"夏普中位": float(np.median([x["sharpe"] for x in q])), "夏普最差": float(min(x["sharpe"] for x in q)), "最差回撤": float(min(x["mdd"] for x in q))}
            return o
        W = {"重建版": dict(luck=20), "收盤買（同期）": dict(mode="close"), "晚 3 分鐘": dict(delay=3), "晚 10 分鐘": dict(delay=10), "晚 30 分鐘": dict(delay=30), "滑價 0.6%": dict(slip=.006), "滑價 1%": dict(slip=.01), "成本加倍": dict(mult=2.0),
             "停損 5%": dict(wd=.05), "停損 7%": dict(wd=.07), "停損 10%": dict(wd=.10), "停損 15%": dict(wd=.15), "停損 20%": dict(wd=.20), "10 日線出": dict(ch={"ma": 10}), "20 日線出": dict(ch={"ma": 20}), "60 日線出": dict(ch={"ma": 60}), "賣一半": dict(ch={"part": .5}),
             "不看燈": dict(ch={"gate": 0, "half": None}), "紅燈不做": dict(ch={"gate": 1, "half": None}), "只在綠燈": dict(ch={"gate": 2, "half": None}), "等權 10%": dict(size={"risk": None, "cap": .1}), "開盤 1 分鐘高": dict(ch={"orn": 1}), "開盤 15 分鐘高": dict(ch={"orn": 15}),
             **({"跳空 ≥4%": dict(ch={"gap": .04}), "跳空 ≥6%": dict(ch={"gap": .06}), "跳空 ≥7%": dict(ch={"gap": .07}), "不看營收": dict(ch={"rev": None}), "營收 ≥0": dict(ch={"rev": 0.0}), "營收 ≥50%": dict(ch={"rev": .5}), "量 ≥2 倍": dict(ch={"vol": 2, "pace": .67})} if kd == "ep" else
                {"排名前 20%": dict(ch={"rank": .8}), "排名前 5%": dict(ch={"rank": .95}), "ADR ≥5%": dict(ch={"adr": .05}), "起漲 50%": dict(ch={"run": .5}), "前高 ≥10 天前": dict(ch={"age": 10})}),
             **{f"同一天隨機股票收盤買 {i}": dict(rand=i) for i in range(5)}}
        for nm, a in W.items():
            out[nm] = acc(**a)
            print(kd, nm, brief(out[nm]), out[nm]["alpha"], out[nm]["逐年%"], out[nm].get("抽籤", ""), flush=True)
        res[kd] = out
    res["0050 逐年%"] = {y: round((max((d, v) for d, v in bench.items() if d[:4] == y)[1] / (max((d, v) for d, v in bench.items() if d < y + "-01-01")[1] if y > "2020" else min((d, v) for d, v in bench.items() if d >= Q.M_START)[1]) - 1) * 100, 1) for y in map(str, range(2020, 2027))}
    dump("lead", res)


if __name__ == "__main__":
    a = time.time()
    Q.L.load()
    {"need": need, "scan": scan, "rebuild": rebuild, "lead": lead}[sys.argv[1]](*sys.argv[2:])
    print("秒", round(time.time() - a))
