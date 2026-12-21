#!/usr/bin/env python3
"""
十日波段・出量做多（build_strategy.py ①）重建回測＋集中版（只買 3～5 檔最可能飛的；2026-12-21 使用者要求；只測試，上線設定不改）

訊號（照 build_strategy.py ① 的定義，T＝進場日，只用到 T-1 的資料）：
  前段＝T-25～T-6 共 20 日成交金額；近五日＝T-5～T-1
  放量Z＝(近五日均額－前段均額)／前段標準差 ≥ 1；近五日至少 3 天 > 前段均額＋1 個標準差
  時間量穩Z＝－(T-6 的 20 日 CV 在 T-65～T-6 這 60 個 CV 中的 z 分數) ≥ 1；市場量穩Z（時間量穩Z 在昨日成交 > 5000 萬股票中的標準化）≥ 1
  五日報酬 > 0、昨日成交金額 > 5000 萬；T 日收盤漲停買不到
  與上線的差異：歷史成交金額含鉅額交易（上線扣掉）；沒有歷史處置股名單（上線排除近 10 日處置）→ 會多一些訊號
進出場：T 日收盤買（上線是收盤前半小時，回測用收盤價近似）、持有 10 個交易日、第 11 天（T+10）開盤賣（上線開盤後半小時）
現行：名單全部都做（每天 ~10 檔、重疊 10 天）；回測用 20 格等權近似「分散版」，另列「全部訊號每筆平均」
集中版（看結果前寫死）：N＝3／4／5；排序：放量Z（現行名單順序）、時間量穩Z、五日報酬、昨日成交金額、20 日漲幅、綜合（放量Z＋量穩Z＋五日報酬百分位平均）
  選法：樣本內（≤ 2019）夏普最高的 N×排序；樣本外（2020 起）只驗證；8 步驗證
10 個優化點全部實測；比較基準：分散版、0050 還原含息、加權指數
用法：python scripts/research_volsurge_focus.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_newstrat_lib as N  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
OUT = ROOT / "data" / "research" / "volsurge_focus.json"
SCORES = ("zvol", "tz", "r5", "val1", "r20", "combo")
SNAME = {"zvol": "放量Z（現行名單順序）", "tz": "時間量穩Z", "r5": "五日報酬", "val1": "昨日成交金額", "r20": "20 日漲幅", "combo": "放量Z＋量穩Z＋五日報酬 綜合"}
_F = {}


def feats():
    """每個 T（列）只用 T-1 以前的資料；回傳 dict of T×S"""
    if _F:
        return _F
    VAL = pd.DataFrame(G["VAL"])
    m20, s20 = VAL.rolling(20).mean(), VAL.rolling(20).std()
    cv = (s20 / m20).where(m20 > 0)
    cvm, cvs = cv.rolling(60).mean(), cv.rolling(60).std()
    tz = -(cv - cvm) / cvs                       # 在 k＝T-6 算好
    pm, ps = m20.shift(6), s20.shift(6)          # 前段（T-25～T-6）
    rec = VAL.shift(1).rolling(5).mean()         # 近五日（T-5～T-1）
    zv = (rec - pm) / ps
    thr = pm + ps
    cnt = sum((VAL.shift(k) > thr).astype(float) for k in range(1, 6))
    tz6 = tz.shift(6)
    A = pd.DataFrame(G["A"])
    r5 = A.shift(1) / A.shift(6) - 1
    r20 = A.shift(1) / A.shift(21) - 1
    val1 = VAL.shift(1)
    elig = (val1 > 5e7) & tz6.notna() & (ps > 0) & r5.notna()
    t_ = tz6.where(elig)
    mz = t_.sub(t_.mean(axis=1), axis=0).div(t_.std(axis=1, ddof=0), axis=0)
    _F.update({k: v.to_numpy() for k, v in {"zv": zv, "cnt": cnt, "tz": tz6, "mz": mz, "r5": r5, "r20": r20, "val1": val1}.items()})
    _F["elig"] = elig.to_numpy()
    return _F


def signal(p):
    F = feats()
    with np.errstate(invalid="ignore"):
        s = (F["elig"] & (F["tz"] >= 1) & (F["mz"] >= 1) & (F["zv"] >= p.get("zmin", 1)) & (F["cnt"] >= 3) & (F["r5"] > 0)
             & (F["val1"] >= p.get("vmin", 5e7)) & (np.r_[np.zeros((1, G["C"].shape[1])), G["C"][:-1]] >= 10) & ~G["BAD"])  # 昨收 ≥ 10
        if p.get("r5max"):
            s &= F["r5"] <= p["r5max"]
    return np.nan_to_num(s, nan=False).astype(bool)


def score(name, sig):
    F = feats()
    if name != "combo":
        return np.nan_to_num({"zvol": F["zv"], "tz": F["tz"], "r5": F["r5"], "val1": F["val1"], "r20": F["r20"]}[name], nan=-1e9)
    s = np.full(sig.shape, -1e9)
    for t in np.flatnonzero(sig.any(axis=1)):
        js = np.flatnonzero(sig[t])
        acc = np.zeros(len(js))
        for k in ("zv", "tz", "r5"):
            acc += np.nan_to_num(F[k][t, js], nan=-1e9).argsort().argsort() / max(1, len(js) - 1)
        s[t, js] = acc / 3
    return s


BENCH: dict = {}   # 0050 含息曲線（畫圖用；main 算好後填）


def run(p, cost_mult=1.0, seed=None):
    sig = signal(p)
    sc = score(p["score"], sig)
    gate = None
    if p.get("gate"):
        F = N.feats()
        with np.errstate(invalid="ignore"):
            g = np.nan_to_num(G["TW"] > F["tw_ma60"], nan=False).astype(bool)
        # 2026-12-21 修正：T 日收盤前半小時進場時拿不到 T 收盤 → 用 T-1 收盤的加權 vs 60 日線（和推播一致）
        gate = np.r_[False, g[:-1]]
    # sw_sim 的 sig 是「第 t 天收盤前決定」；entry=close → 第 t 天收盤買
    r = N.sw_sim(sig, sc, H=p["H"], N=p["N"], cost_mult=cost_mult, start=SPEC.start, seed=seed, stop=p.get("stop") or None,
                 gate=gate, entry=p.get("entry", "close"), exit=p.get("exit", "open"))
    if BENCH:
        r.extra = {**(r.extra or {}), "curves": dict(BENCH)}
    return r


BASE = {"N": 5, "score": "zvol", "H": 10, "stop": 0, "gate": 0, "zmin": 1, "r5max": 0, "vmin": 5e7, "entry": "close", "exit": "open"}

SPEC = Spec(
    id="sw_volsurge_focus", name="十日波段・出量做多 試行版（10 檔＋放量Z≥2＋大盤濾網）", kind="swing",
    idea="成交金額平常很穩、最近五天突然持續放大、而且五天在漲的股票，T 日收盤前買、抱 10 個交易日。集中版：每天只挑最可能大漲的 3～5 檔。",
    economics="平常量很穩的股票突然持續放量，代表有新資金（法人、主力）開始建倉，資訊還沒完全反映；賣給你的是早先持有、看到上漲就賣的人。"
              "會失效：放量是出貨（價漲量大但隔週反轉）、大盤轉空、或量能訊號被大家追（擁擠）。",
    hypothesis="量能結構突變（穩→持續放量）＋價漲的股票，未來 10 天有超額報酬；集中版另外假設排序能挑出更強的",
    universe="普通股、昨日成交 > 5000 萬、收盤 ≥ 10 元",
    entry="T-1 收盤算好名單（放量Z、量穩Z、五日報酬），T 日收盤買（收盤漲停買不到）；依排序取前 N 名、格子滿了不買",
    exit="第 11 天（T+10）開盤賣；不設停損（另測 −8%、−12%）", stop="不停損（上線沒有停損；另測 −8%、−12%）",
    sizing="N 格等權、複利", execution="T 日收盤前半小時進場（回測用收盤價）；T+10 開盤後半小時出場（回測用開盤價）",
    data=["data/research/yahoo_adj（還原日線、成交金額＝收盤×成交股數，含鉅額交易）"],
    start="2012-06-01", is_end="2019-12-31", params=dict(BASE),
    grid={"N": [3, 4, 5], "H": [5, 10, 20]},
    cost="stock_swing", capital_note="N 格等權（每格＝本金 ÷ N）", script="scripts/research_volsurge_focus.py",
    notes=["歷史成交金額含鉅額、沒有歷史處置名單（上線兩者都有排除）"])


def stats(res, a=None, b=None):
    m = V.metrics(res, a, b) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"),
            "avg": t.get("avg"), "win": t.get("win"), "med": t.get("med"), "expo": m.get("expo")}


def allsig_avg(p):
    """現行「名單全部都做」：每個訊號的 10 天報酬（T 收盤買、T+10 開盤賣、扣成本），不受格子限制"""
    from bt import costs
    sig = signal(p)
    cst = costs.cost("stock_swing")
    F = N.feats()
    out = {"IS": [], "OOS": []}
    Oa = G["O"] * G["K"]
    T = len(G["days"])
    per = Counter()
    for t, j in zip(*np.nonzero(sig)):
        if G["days"][t] < SPEC.start or t + p["H"] >= T or G["C"][t, j] >= F["lu"][t, j] - 1e-9:
            continue
        r = Oa[t + p["H"], j] / G["A"][t, j] - 1 - cst
        if np.isfinite(r):
            out["IS" if G["days"][t] <= SPEC.is_end else "OOS"].append(r * 100)
            per[G["days"][t]] += 1
    f = lambda x: {"n": len(x), "avg": float(np.mean(x)) if x else None, "win": float(np.mean(np.array(x) > 0) * 100) if x else None}  # noqa: E731
    return {"IS": f(out["IS"]), "OOS": f(out["OOS"]), "perDayAvg": float(np.mean(list(per.values()))) if per else None,
            "perDayMax": max(per.values()) if per else None}


def main():
    import research_winner as W
    allv = allsig_avg(BASE)
    print("全部訊號", allv, flush=True)
    rows = []
    for n in (3, 4, 5):
        for s in SCORES:
            p = {**BASE, "N": n, "score": s}
            r = run(p)
            rows.append({"p": p, "IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)})
            print(n, s, rows[-1]["IS"]["sharpe"], rows[-1]["OOS"]["sharpe"], flush=True)
    best = max(rows, key=lambda x: x["IS"]["sharpe"] or -9)
    SPEC.params = dict(best["p"])
    P = SPEC.params
    div = {}
    for n in (10, 20):
        r = run({**BASE, "N": n})
        div[n] = {"IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)}
    opt = {}

    def var(label, **ch):
        r = run({**P, **ch})
        opt[label] = {"IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)}
    for n in (3, 4, 5, 10, 20):
        var(f"1 檔數 {n}", N=n)
    # 事後組合（看過上面單項結果才加，只當參考，不算樣本外）
    var("組合A 放量Z≥2＋大盤濾網（5 檔）", zmin=2, gate=1)
    var("組合B 放量Z≥2＋大盤濾網（3 檔）", zmin=2, gate=1, N=3)
    var("組合C 放量Z≥2＋大盤濾網（10 檔）", zmin=2, gate=1, N=10)
    for s in SCORES:
        var(f"2 排序：{SNAME[s]}", score=s)
    for h in (5, 10, 20):
        var(f"3 持有 {h} 天", H=h)
    for sp in (0, 0.08, 0.12):
        var(f"4 停損 {'不停損' if not sp else f'−{sp * 100:.0f}%'}", stop=sp)
    var("5 大盤濾網：加權在 60 日線上才買", gate=1)
    var("6 放量Z ≥ 2（現行 ≥ 1）", zmin=2)
    var("7 五日報酬 ≤ 15%（不追太高）", r5max=0.15)
    var("8 昨日成交 ≥ 3 億（現行 > 5000 萬）", vmin=3e8)
    var("9 隔天開盤買（不在 T 日收盤買）", entry="open")
    var("10 第 10 天收盤賣（不等第 11 天開盤）", exit="close")
    # 建議版：樣本內挑出的 5 檔＋放量Z≥2＋大盤濾網（看過單項結果才組合 → 事後組合，報告寫明）
    FINAL = {**P, "zmin": 2, "gate": 1, "N": 10}   # 2026-12-21 使用者選 10 檔版試行
    P = FINAL
    base = run(P)
    # 十輪攻防數字
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    di = G["di"]
    vals = []
    for x in base.trades:
        t, j = di.get(x["in"]), ci.get(x["code"])
        if t is not None and j is not None:
            vals.append(float(F["val20"][t, j]))
    why = Counter(x.get("why", "") for x in base.trades)
    sig = signal(P)
    sc = score(P["score"], sig)
    lu = tot = 0
    for t in np.flatnonzero(sig.any(axis=1)):
        js = np.flatnonzero(sig[t])
        for j in js[np.argsort(-sc[t, js])][:P["N"]]:
            tot += 1
            lu += int(G["C"][t, j] >= F["lu"][t, j] - 1e-9)
    ind = {}
    try:
        mj = json.loads((ROOT / "data" / "industry" / "moneydj.json").read_text(encoding="utf-8"))
        for v in mj["industries"].values():
            for lk, leaf in (v.get("leaves") or {}).items():
                for c in leaf.get("codes", []):
                    ind.setdefault(c, leaf.get("name", lk))
    except (OSError, ValueError, KeyError):
        pass
    held = defaultdict(list)
    for x in base.trades:
        a, b = di.get(x["in"]), di.get(x["out"])
        if a is not None and b is not None:
            for t in range(a, b + 1):
                held[G["days"][t]].append(ind.get(x["code"], x["code"]))
    conc = [max(Counter(v).values()) / len(v) for v in held.values() if len(v) >= 2]
    gon = np.nan_to_num(G["TW"] > F["tw_ma60"], nan=False)
    up = [x["ret"] for x in base.trades if di.get(x["in"]) is not None and gon[di[x["in"]]]]
    dn = [x["ret"] for x in base.trades if di.get(x["in"]) is not None and not gon[di[x["in"]]]]
    rets = sorted(x["ret"] for x in base.trades)
    top5 = rets[: int(len(rets) * 0.95)]
    dbt = {"val20_median": float(np.median(vals)) if vals else None, "val20_p10": float(np.percentile(vals, 10)) if vals else None,
           "why": dict(why), "lu": lu, "lu_tot": tot, "conc": float(np.mean(conc)) if conc else None,
           "up": (len(up), float(np.mean(up)) * 100 if up else None), "dn": (len(dn), float(np.mean(dn)) * 100 if dn else None),
           "drop_top5_avg": float(np.mean(top5)) * 100 if top5 else None, "median": float(np.median(rets)) * 100 if rets else None}
    bc = W.bench_curves(SPEC.start)
    b50 = bc.get("0050（還原含息）")
    if b50:   # Yahoo 0050 早年 adjclose 有錯價：單日 |報酬| > 11%（0050 不可能）視為壞價，當天報酬記 0
        ds = sorted(b50)
        v, bad = [1.0], []
        for a0, a1 in zip(ds, ds[1:]):
            r_ = b50[a1] / b50[a0] - 1
            if abs(r_) > 0.11:
                bad.append((a1, round(r_ * 100, 1)))
                r_ = 0.0
            v.append(v[-1] * (1 + r_))
        print("0050 壞價（已剔除）", bad, flush=True)
        b50 = dict(zip(ds, v))
        bc["0050（還原含息）"] = b50
        BENCH["0050（還原含息）"] = b50
    if b50:
        base.extra["curves"] = {"0050（還原含息）": b50}
    bstat = {k: {"all": W._stats(v), "IS": W._stats(v, None, SPEC.is_end), "OOS": W._stats(v, "2020-01-01")} for k, v in bc.items()}
    OUT.write_text(json.dumps({"best": best, "rows": rows, "opt": opt, "div": div, "allsig": allv, "debate": dbt, "bench": bstat},
                              ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    row = lambda v: f"{f2(v['ann'], 1)}% | {f2(v['sharpe'])} | {f2(v['mdd'], 1)}% | {v['n'] or 0} | {f2(v['avg'])}% | {f2(v['win'], 0)}%"  # noqa: E731
    hdr = "| 版本 | 段 | 年化 | 夏普 | DD | 筆數 | 每筆 | 勝率 |\n|---|---|---|---|---|---|---|---|"
    md = ["## 現行「名單全部都做」每筆平均（不受格子限制）", "",
          f"- 樣本內 {allv['IS']['n']} 筆、每筆 {f2(allv['IS']['avg'])}%、勝率 {f2(allv['IS']['win'], 0)}%；樣本外 {allv['OOS']['n']} 筆、每筆 {f2(allv['OOS']['avg'])}%、勝率 {f2(allv['OOS']['win'], 0)}%",
          f"- 有訊號的日子平均 {allv['perDayAvg']:.1f} 檔、最多 {allv['perDayMax']} 檔" if allv["perDayAvg"] else "",
          "", "## 集中版選法（樣本內 ≤ 2019 夏普最高）", "", hdr]
    for r in sorted(rows, key=lambda x: -(x["IS"]["sharpe"] or -9)):
        md.append(f"| {r['p']['N']} 檔・{SNAME[r['p']['score']]} | 樣本內 | {row(r['IS'])} |")
        md.append(f"| 〃 | 樣本外 | {row(r['OOS'])} |")
    md += ["", "## 對比：分散版（10／20 格）、0050 含息", "", hdr]
    for nm, v in [("試行版（10 檔＋放量Z≥2＋大盤濾網）", opt["組合C 放量Z≥2＋大盤濾網（10 檔）"]), ("5 檔＋放量Z≥2＋大盤濾網", opt["組合A 放量Z≥2＋大盤濾網（5 檔）"]), ("集中版（樣本內挑出）", best)] + [(f"分散 {n} 格", div[n]) for n in div]:
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            md.append(f"| {nm} | {sl} | {row(v[s])} |")
    for k, v in bstat.items():
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            x = v[s]
            if x:
                md.append(f"| {k} | {sl} | {f2(x['ann'], 1)}% | {f2(x['sharpe'])} | {f2(x['mdd'], 1)}% | — | — | — |")
    md += ["", "## 10 個優化點（全部實測，從樣本內挑出的 5 檔・昨日成交版改一個條件）", "", hdr]
    for k, v in opt.items():
        md.append(f"| {k} | 樣本內 | {row(v['IS'])} |")
        md.append(f"| 〃 | 樣本外 | {row(v['OOS'])} |")
    d = dbt
    md += ["", "## 十輪攻防用的數字", "",
           f"- 持股 20 日均成交值：中位 {d['val20_median'] / 1e8:.1f} 億、最低 10% {d['val20_p10'] / 1e8:.2f} 億" if d["val20_median"] else "",
           "- 出場原因：" + "、".join(f"{k} {v}" for k, v in d["why"].items()),
           f"- 排序前 {P['N']} 名 T 日收盤漲停買不到：{d['lu']}／{d['lu_tot']}",
           f"- 同時持股 ≥ 2 檔時，同一細產業平均占 {d['conc'] * 100:.0f}%" if d["conc"] else "",
           f"- 進場日加權在 60 日線上：{d['up'][0]} 筆、每筆 {f2(d['up'][1])}%；線下：{d['dn'][0]} 筆、每筆 {f2(d['dn'][1])}%",
           f"- 每筆中位 {f2(d['median'])}%；去掉最好 5% 後每筆 {f2(d['drop_top5_avg'])}%"]
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {x['in']} 買、{x['out']} 賣（{x.get('why', '')}），{x['ret'] * 100:+.1f}%" for x in tr[:5]]
    texts = {"conclusion": "（待補）", "opt": [("見下方「10 個優化點」表（全部實測）", "")], "app": "（待補）", "cases": cases,
             "extra_md": "\n".join(x for x in md if x is not None)}
    SPEC.params = dict(FINAL)
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差", walk=False)


if __name__ == "__main__":
    main()
