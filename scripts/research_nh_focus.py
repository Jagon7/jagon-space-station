#!/usr/bin/env python3
"""
20 日波段（大型低當沖比股創 60 日新高，sw_nh_lowdt）集中版：只抱 3～5 檔「最可能飛」的（2026-12-21 使用者要求；只測試，上線設定不改）

現行：訊號＝20 日均成交 ≥ 10 億、還原收盤創 60 日新高、當天當沖比 < 20%；當沖比低的優先；10 格等權、抱 20 天、上線停損 −12%
集中版（看結果前寫死）：
  檔數 N：3／4／5
  排序（「最可能飛」的候選定義）：
    lowdt  當沖比低（現行）
    mom60  60 日漲幅高
    mom20  20 日漲幅高
    vol    今天成交值 ÷ 前 20 日均成交值（量能放大）
    hi250  離 250 日最高價近（創一年新高優先）
    combo  mom60、vol、hi250 三個在當天訊號股中的百分位平均
  選法：樣本內（≤ 2019）夏普最高的 N×排序；樣本外只驗證；再跑 8 步驗證
10 個優化點（全部實測）：檔數、排序、持有天數、停損、大盤濾網、只做 250 日新高、量能確認、當沖比門檻、成交值門檻、收盤進場
比較基準：現行 10 檔、0050 還原含息、加權指數
輸出：docs/research/sw_nh_focus.md、data/research/nh_focus.json（＋bt.report 的圖與逐筆明細）
用法：python scripts/research_nh_focus.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_newstrat_lib as N  # noqa: E402
import research_nh_lowdt as NL  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
OUT = ROOT / "data" / "research" / "nh_focus.json"
SCORES = ("lowdt", "mom60", "mom20", "vol", "hi250", "combo")
SNAME = {"lowdt": "當沖比低（現行）", "mom60": "60 日漲幅高", "mom20": "20 日漲幅高", "vol": "量能放大（今天成交值 ÷ 20 日均）",
         "hi250": "離 250 日高點近", "combo": "60 日漲幅＋量能＋離一年高點 綜合"}
_C = {}


def score(name, sig, lowdt, key=()):
    if (name, key) in _C:
        return _C[(name, key)]
    F = N.feats()
    with np.errstate(invalid="ignore", divide="ignore"):
        raw = {"lowdt": lowdt, "mom60": F["r60"], "mom20": F["r20"], "vol": G["VAL"] / F["val20p"], "hi250": G["A"] / F["hi250"]}
    if name != "combo":
        s = np.nan_to_num(raw[name], nan=-1e9)
    else:
        s = np.full(sig.shape, -1e9)
        for t in np.flatnonzero(sig.any(axis=1)):
            js = np.flatnonzero(sig[t])
            acc = np.zeros(len(js))
            for k in ("mom60", "vol", "hi250"):
                v = np.nan_to_num(raw[k][t, js], nan=-1e9)
                acc += v.argsort().argsort() / max(1, len(js) - 1)
            s[t, js] = acc / 3
    if name == "combo":
        _C[(name, key)] = s   # 只快取綜合分數（其他的現算就好，省記憶體）
    return s


def run(p, cost_mult=1.0, seed=None):
    F = N.feats()
    sig, lowdt = NL.signal({"H": p["H"], "dtr": p["dtr"], "val": p["val"]})
    with np.errstate(invalid="ignore"):
        if p.get("hi250only"):
            sig = sig & (G["A"] >= F["hi250"] - 1e-9)
        if p.get("volx"):
            sig = sig & (G["VAL"] >= p["volx"] * F["val20p"])
    sc = score(p["score"], sig, lowdt, (p.get("dtr"), p.get("val"), p.get("hi250only"), p.get("volx")))
    gate = None
    if p.get("gate"):
        with np.errstate(invalid="ignore"):
            gate = np.nan_to_num(G["TW"] > F["tw_ma60"], nan=False).astype(bool)
    stop = p.get("stop") or None
    return N.sw_sim(sig, sc, H=p["H"], N=p["N"], cost_mult=cost_mult, start=NL.SPEC.start, seed=seed, stop=stop, gate=gate,
                    entry=p.get("entry", "open"))


BASE = {"N": 5, "score": "lowdt", "H": 20, "dtr": 0.2, "val": 1e9, "stop": 0.12, "gate": 0, "hi250only": 0, "volx": 0, "entry": "open"}

SPEC = Spec(
    id="sw_nh_focus", name="20 日波段集中版（大型低當沖比創 60 日新高，只抱 3～5 檔）", kind="swing",
    idea="同 sw_nh_lowdt 的訊號（大型股、低當沖比、創 60 日新高），但不要 10 檔分散，只挑當天最可能大漲的 3～5 檔集中持有 20 天。",
    economics="同原策略：在舊高點解套賣出又追回的人、逆勢放空新高的人虧錢給你；集中版多押「排序能挑出更強的」這件事，"
              "如果排序沒資訊，集中只會放大個股風險（波動、回撤變大、報酬不變）。",
    hypothesis="訊號股裡，用動能／量能／新高程度排序的前幾名，20 天報酬比其他訊號股高",
    universe="普通股、20 日均成交 ≥ 10 億、收盤 ≥ 10 元",
    entry="t 收盤創 60 日新高、當沖比 < 20% → 依排序取前幾名，t+1 開盤買（開盤漲停買不到）；格子滿了不買",
    exit="持有 20 個交易日收盤賣；進場價 −12% 停損（同上線）", stop="進場價 −12%（另測不停損、−8%、−15%）",
    sizing="N 格等權（3～5）、複利", execution="收盤確認（當沖比當天晚上公布）、隔天開盤成交",
    data=["data/research/yahoo_adj（還原日線）", "data/research/dt_hist（個股當沖，2014 起）"],
    start=NL.SPEC.start, is_end="2019-12-31", params=dict(BASE),
    grid={"N": [3, 4, 5], "H": [10, 20, 40], "stop": [0.08, 0.12, 0.15]},
    cost="stock_swing", capital_note="N 格等權（每格＝本金 ÷ N）", script="scripts/research_nh_focus.py",
    oos_clean=False, notes=["訊號本身是現象掃描挑出來的（原 sw_nh_lowdt），排序與檔數用樣本內挑"])


def stats(res, a=None, b=None):
    m = V.metrics(res, a, b) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"),
            "avg": t.get("avg"), "win": t.get("win"), "med": t.get("med"), "expo": m.get("expo"), "yearly": m.get("yearly")}


def main():
    import research_winner as W
    rows = []
    cur10 = run({**BASE, "N": 10})
    for n in (3, 4, 5):
        for s in SCORES:
            p = {**BASE, "N": n, "score": s}
            r = run(p)
            rows.append({"p": p, "IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)})
            print(n, s, rows[-1]["IS"]["sharpe"], rows[-1]["OOS"]["sharpe"], flush=True)
    best = max(rows, key=lambda x: x["IS"]["sharpe"] or -9)
    SPEC.params = dict(best["p"])
    P = SPEC.params
    # 10 個優化點（每項都實測，從挑好的版本改一個條件）
    opt = {}
    def var(label, **ch):
        r = run({**P, **ch})
        opt[label] = {"IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)}
    for n in (3, 4, 5, 10):
        var(f"1 檔數 {n}", N=n)
    for s in SCORES:
        var(f"2 排序：{SNAME[s]}", score=s)
    for h in (10, 20, 40):
        var(f"3 持有 {h} 天", H=h)
    for sp in (0, 0.08, 0.12, 0.15):
        var(f"4 停損 {'不停損' if not sp else f'−{sp * 100:.0f}%'}", stop=sp)
    var("5 大盤濾網：加權在 60 日線上才買", gate=1)
    var("6 只做 250 日新高", hi250only=1)
    var("7 量能確認：今天成交值 ≥ 1.5 倍 20 日均", volx=1.5)
    for d in (0.1, 0.3):
        var(f"8 當沖比 < {d * 100:.0f}%", dtr=d)
    for v in (5e8, 2e9):
        var(f"9 20 日均成交 ≥ {v / 1e8:.0f} 億", val=v)
    var("10 訊號日收盤買（不等隔天開盤）", entry="close")
    base = run(P)
    # 十輪攻防要用的數字
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    di = G["di"]
    vals = []
    for x in base.trades:
        t, j = di.get(x["in"]), ci.get(x["code"])
        if t is not None and j is not None and t > 0:
            vals.append(float(F["val20"][t - 1, j]))
    why = Counter(x.get("why", "") for x in base.trades)
    gapstop = [x["ret"] for x in base.trades if x.get("why") == "停損（跳空）"]
    sig, lowdt = NL.signal({"H": P["H"], "dtr": P["dtr"], "val": P["val"]})
    sc = score(P["score"], sig, lowdt, (P.get("dtr"), P.get("val"), P.get("hi250only"), P.get("volx")))
    lu_skip = tot = 0
    for t in np.flatnonzero(sig.any(axis=1)):
        if t + 1 >= len(G["days"]):
            continue
        js = np.flatnonzero(sig[t])
        js = js[np.argsort(-sc[t, js])][:P["N"]]
        for j in js:
            tot += 1
            if G["O"][t + 1, j] >= F["lu"][t + 1, j] - 1e-9:
                lu_skip += 1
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
    days = G["days"]
    for x in base.trades:
        a, b = di.get(x["in"]), di.get(x["out"])
        if a is None or b is None:
            continue
        for t in range(a, b + 1):
            held[days[t]].append(ind.get(x["code"], x["code"]))
    conc = [max(Counter(v).values()) / len(v) for v in held.values() if len(v) >= 2]
    same_all = sum(1 for v in held.values() if len(v) >= 2 and len(set(v)) == 1)
    gate_on = np.nan_to_num(G["TW"] > F["tw_ma60"], nan=False)
    up = [x["ret"] for x in base.trades if di.get(x["in"]) and gate_on[di[x["in"]] - 1]]
    dn = [x["ret"] for x in base.trades if di.get(x["in"]) and not gate_on[di[x["in"]] - 1]]
    debate_nums = {"val20_median": float(np.median(vals)) if vals else None, "val20_p10": float(np.percentile(vals, 10)) if vals else None,
                   "why": dict(why), "gapstop_n": len(gapstop), "gapstop_avg": float(np.mean(gapstop)) * 100 if gapstop else None,
                   "lu_skip": lu_skip, "lu_tot": tot, "conc_avg": float(np.mean(conc)) if conc else None, "same_all_days": same_all,
                   "held_days": len(held), "up_avg": float(np.mean(up)) * 100 if up else None, "up_n": len(up),
                   "dn_avg": float(np.mean(dn)) * 100 if dn else None, "dn_n": len(dn)}
    bc = W.bench_curves(SPEC.start)
    b50 = bc.get("0050（還原含息）")
    if b50:
        base.extra["curves"] = {"0050（還原含息）": b50}
    bstat = {k: {"all": W._stats(v), "IS": W._stats(v, None, SPEC.is_end), "OOS": W._stats(v, "2020-01-01")} for k, v in bc.items()}
    OUT.write_text(json.dumps({"best": best, "rows": rows, "opt": opt, "cur10": {"IS": stats(cur10, SPEC.start, SPEC.is_end), "OOS": stats(cur10, "2020-01-01"), "all": stats(cur10)},
                               "debate": debate_nums, "bench": bstat}, ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    row = lambda v: f"{f2(v['ann'], 1)}% | {f2(v['sharpe'])} | {f2(v['mdd'], 1)}% | {v['n'] or 0} | {f2(v['avg'])}% | {f2(v['win'], 0)}%"  # noqa: E731
    hdr = "| 版本 | 段 | 年化 | 夏普 | DD | 筆數 | 每筆 | 勝率 |\n|---|---|---|---|---|---|---|---|"
    md = ["## 集中版選法（樣本內 ≤ 2019 夏普最高）", "", hdr]
    for r in sorted(rows, key=lambda x: -(x["IS"]["sharpe"] or -9)):
        tag = f"{r['p']['N']} 檔・{SNAME[r['p']['score']]}"
        md.append(f"| {tag} | 樣本內 | {row(r['IS'])} |")
        md.append(f"| 〃 | 樣本外 | {row(r['OOS'])} |")
    md += ["", "## 對比：現行 10 檔、0050 含息", "", hdr]
    for nm, v in (("集中版（挑出的）", best), ("現行 10 檔（停損 −12%）", {"IS": stats(cur10, SPEC.start, SPEC.is_end), "OOS": stats(cur10, "2020-01-01"), "all": stats(cur10)})):
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            md.append(f"| {nm} | {sl} | {row(v[s])} |")
    for k, v in bstat.items():
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            x = v[s]
            if x:
                md.append(f"| {k} | {sl} | {f2(x['ann'], 1)}% | {f2(x['sharpe'])} | {f2(x['mdd'], 1)}% | — | — | — |")
    md += ["", "## 10 個優化點（全部實測，從挑出的版本改一個條件）", "", hdr]
    for k, v in opt.items():
        md.append(f"| {k} | 樣本內 | {row(v['IS'])} |")
        md.append(f"| 〃 | 樣本外 | {row(v['OOS'])} |")
    d = debate_nums
    md += ["", "## 十輪攻防用的數字", "",
           f"- 持股 20 日均成交值：中位 {d['val20_median'] / 1e8:.1f} 億、最低 10% {d['val20_p10'] / 1e8:.1f} 億" if d["val20_median"] else "- 成交值：不知道",
           f"- 出場原因：" + "、".join(f"{k} {v}" for k, v in d["why"].items()),
           f"- 跳空穿過停損：{d['gapstop_n']} 筆、平均 {f2(d['gapstop_avg'])}%",
           f"- 排序前 {P['N']} 名隔天開盤漲停買不到：{d['lu_skip']}／{d['lu_tot']}",
           f"- 同時持股 ≥ 2 檔的 {d['held_days']} 天：同一細產業平均占 {d['conc_avg'] * 100:.0f}%、全部同一細產業 {d['same_all_days']} 天" if d["conc_avg"] else "- 集中度：不知道",
           f"- 進場前一天加權在 60 日線上：{d['up_n']} 筆、每筆 {f2(d['up_avg'])}%；線下：{d['dn_n']} 筆、每筆 {f2(d['dn_avg'])}%"]
    debate_path = ROOT / "docs" / "research" / "sw_nh_focus_debate.md"
    debate = debate_path.read_text(encoding="utf-8") if debate_path.exists() else ""
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {x['in']} 買、{x['out']} 賣（{x.get('why', '')}），{x['ret'] * 100:+.1f}%" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {x['in']} 買、{x['out']} 賣（{x.get('why', '')}），{x['ret'] * 100:+.1f}%" for x in tr[:5]]
    texts = {"conclusion": "（見回報；集中版 vs 現行 10 檔、0050 含息的比較在下方）",
             "opt": [(k, f"樣本內夏普 {f2(v['IS']['sharpe'])}／樣本外 {f2(v['OOS']['sharpe'])}、全期 DD {f2(v['all']['mdd'], 1)}%") for k, v in list(opt.items())[:0]]
                    + [("見下方「10 個優化點」表（全部實測）", "")],
             "app": "（待使用者決定；上線設定不改）", "cases": cases, "extra_md": "\n".join(md) + ("\n\n" + debate if debate else "")}
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差", walk=False)


if __name__ == "__main__":
    main()
