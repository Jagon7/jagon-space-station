#!/usr/bin/env python3
"""
sw2（月營收年增由負轉正）進場時點檢查（2026-12-22 使用者要求：很多公司 10 日當晚才公布，進場會不會早一天＝偷看未來）

先寫死（看結果前）：
  訊號：營收月份 m 前 2 個月年增 < 0、m 月年增 ≥ 10%（≤ 500%）；事件日 t＝m+1 月 10 日（含）以後第一個交易日
  原版：t 收盤後決定、t+1 開盤買（sw_sim entry=open）、抱 20 天、10 格等權
  1 事件研究：訊號股相對股池（20 日均成交 ≥ 5000 萬、收盤 ≥ 10）的每日超額報酬 t−10～t+5，
    特別看 t 收盤 → t+1 開盤的跳空（＝10 日收盤後才出來的消息）；分「10 日是交易日」和「10 日放假」
    每個事件日先平均、再對事件日算 t 值（同一天的股票會一起動）
  2 延後進場：t+1 開盤（原版）、t+2、t+3、t+6 開盤；對照「偷看」版：t 收盤買、t−1 收盤買
  3 延後 1 天版（t+2 開盤買）當保守版，跑八步驗證＋10 個優化點（每個只改一個條件）
  4 其他用「10 日」時點的營收策略：列在報告（程式碼檢查）
樣本內 ≤ 2019-12-31；比較基準 0050 還原含息
用法：python scripts/research_sw2_timing.py（要 Actions 的 yahoo_adj 快取）
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_newstrat_lib as N  # noqa: E402
import research_ideas_20261215 as I15  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
OUT = ROOT / "data" / "research" / "sw2_timing.json"
BENCH: dict = {}


def events(need_neg=2, ymin=0.10, ymax=5.0):
    """[(t, j, 年增, 月份, 10 日是否交易日)]；t＝10 日（含）後第一個交易日"""
    days = G["days"]
    yoy = I15.revenue_yoy()
    ci = {c: j for j, c in enumerate(G["codes"])}
    dset = set(days)
    out = []
    for m in sorted(yoy):
        y, mm = int(m[:4]), int(m[5:7]) + 1
        if mm > 12:
            y, mm = y + 1, 1
        d0 = f"{y}-{mm:02d}-10"
        t = next((i for i, d in enumerate(days) if d >= d0), None)
        if t is None or days[t][:7] != d0[:7]:
            continue
        cur = yoy[m]
        prevs = [yoy.get(I15._mprev(m, k), {}) for k in range(1, need_neg + 1)]
        for c, v in cur.items():
            j = ci.get(c)
            if j is None or v < ymin or v > ymax:
                continue
            if all(c in pv and pv[c] < 0 for pv in prevs):
                out.append((t, j, v, m, d0 in dset))
    return out


def signal(p):
    T, J = G["C"].shape
    sig = np.zeros((T, J), bool)
    sc = np.zeros((T, J))
    U = N.liquid(False)
    F = N.feats()
    A = G["A"]
    d = int(p.get("delay", 0))
    for t, j, v, _m, _ok in events(p.get("neg", 2), p.get("yoy", 0.10), p.get("ymax", 5.0)):
        if not U[t, j]:
            continue
        if p.get("r20max") is not None and t >= 20:
            r20 = A[t, j] / A[t - 20, j] - 1
            if np.isfinite(r20) and r20 > p["r20max"]:
                continue
        tt = t + d
        if 0 <= tt < T:
            sig[tt, j] = True
            s = p.get("score", "yoy")
            sc[tt, j] = v if s == "yoy" else (-v if s == "yoy_low" else F["val20"][t, j])
    return sig, sc


def run(p, cost_mult=1.0, seed=None):
    sig, sc = signal(p)
    gate = None
    if p.get("gate"):
        F = N.feats()
        with np.errstate(invalid="ignore"):
            g = np.nan_to_num(G["TW"] > F["tw_ma60"], nan=False).astype(bool)
        gate = g if p.get("entry", "open") == "open" else np.r_[False, g[:-1]]   # 開盤買用 t 收盤；收盤買用 t−1
    r = N.sw_sim(sig, sc, H=p["H"], N=p["N"], cost_mult=cost_mult, start=SPEC.start, seed=seed,
                 stop=p.get("stop") or None, gate=gate, entry=p.get("entry", "open"), exit="close")
    if BENCH:
        r.extra = {**(r.extra or {}), "curves": dict(BENCH)}
    return r


BASE = {"yoy": 0.10, "H": 20, "N": 10, "neg": 2, "delay": 0, "entry": "open", "stop": 0, "gate": 0, "score": "yoy",
        "ymax": 5.0, "r20max": None}
SAFE = {**BASE, "delay": 1}

SPEC = Spec(
    id="sw_revturn_timing", name="月營收年增由負轉正（延後 1 天保守版：10 日後第二個交易日開盤買）", kind="swing",
    idea="營收連 2 個月比去年衰退、這個月轉成年增 ≥ 10%＝拐點。公布截止日（10 日）後，多等 1 個交易日再買（避開 10 日晚上才公布的公司），抱 20 天。",
    economics="誰虧錢給你：還用「營收衰退」印象賣出的投資人、低估拐點持續性的人（公布後價格漂移）。"
              "為什麼沒被套利掉：單月營收雜訊大，很多拐點是假的，大資金不願只看一個月；中小型股研究少。"
              "什麼情況會失效：轉正只是去年基期低；市場早從訂單、同業看到，公布前就漲完。",
    hypothesis="營收年增由負轉正，公布後股價持續反應；延後 1 天進場績效不應大幅下降（若大降＝原版靠的是公布當下的跳空）",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；有月營收",
    entry="t＝m+1 月 10 日（含）後第一個交易日；t+2 開盤買（原版 t+1）；開盤漲停買不到；同一天年增高的優先；最多 10 檔",
    exit="持有 20 個交易日、第 20 天收盤賣（跌停賣不掉順延）", stop="不停損（另測 −8%、−12%）",
    sizing="10 格等權、複利", execution="10 日晚上公布截止 → 原版 11 日開盤買已經不偷看；保守版再晚 1 天",
    data=["data/research/revenue_hist.json（2011-01～2023-08）＋data/fund/revenue（2023-09 起）",
          "data/research/yahoo_adj（只有現在還掛牌的普通股）"],
    start="2012-01-02", is_end="2019-12-31", params=dict(SAFE), grid={"yoy": [0.05, 0.10, 0.20], "H": [10, 20, 40]},
    cost="stock_swing", capital_note="10 格等權（每格＝本金 ÷ 10）、複利；每月一批訊號",
    script="scripts/research_sw2_timing.py", live="未上線（研究）", oos_clean=True,
    notes=["月營收沒有歷史公布日期（觀測站不提供；data/fund/revenue_pub.json 只從 2026-12-17 開始記）"])


def stats(res, a=None, b=None):
    m = V.metrics(res, a, b) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"),
            "avg": t.get("avg"), "win": t.get("win"), "med": t.get("med"), "expo": m.get("expo")}


def three(r):
    return {"IS": stats(r, SPEC.start, SPEC.is_end), "OOS": stats(r, "2020-01-01"), "all": stats(r)}


def event_study():
    """訊號股的每日超額報酬（相對股池同日平均），事件日先平均再算 t"""
    A, O, K = G["A"], G["O"], G["K"]
    U = N.liquid(False)
    with np.errstate(invalid="ignore", divide="ignore"):
        Oa = O * K
        cc = A / np.roll(A, 1, axis=0) - 1
        gp = Oa / np.roll(A, 1, axis=0) - 1
        oc = A / Oa - 1
    cc[0] = gp[0] = np.nan

    def ex(X):
        Y = np.where(U, X, np.nan)
        with np.errstate(invalid="ignore"):
            mu = np.nanmean(np.where(np.abs(Y) < 0.11, Y, np.nan), axis=1)
        return X - mu[:, None]
    E = {"cc": ex(cc), "gap": ex(gp), "oc": ex(oc)}
    T = len(G["days"])
    keys = [("cc", k) for k in range(-10, 1)] + [("gap", 1), ("oc", 1)] + [("cc", k) for k in range(2, 6)]
    ev = [e for e in events() if U[e[0], e[1]] and G["days"][e[0]] >= "2012-01-02"]
    res = {}
    for grp, sel in (("全部", lambda e: True), ("10 日是交易日", lambda e: e[4]), ("10 日放假（t 在 11 日之後）", lambda e: not e[4])):
        rows = []
        for kind, k in keys:
            byd = {}
            for t, j, _v, _m, ok in ev:
                if not sel((t, j, _v, _m, ok)) or not 0 <= t + k < T:
                    continue
                x = E[kind][t + k, j]
                if np.isfinite(x) and abs(x) < 0.2:
                    byd.setdefault(t, []).append(x)
            m = [np.mean(v) for v in byd.values()]
            n = sum(len(v) for v in byd.values())
            mu = float(np.mean(m)) * 100 if m else None
            tv = float(np.mean(m) / (np.std(m, ddof=1) / np.sqrt(len(m)))) if len(m) > 2 and np.std(m) > 0 else None
            rows.append({"kind": kind, "k": k, "avg": mu, "t": tv, "n": n, "dates": len(m)})
        res[grp] = rows
    # 基準：同樣日期、股池內所有股票 t+1 跳空的絕對值（資訊量）比較
    tdays = sorted({e[0] for e in ev})
    allg = [np.nanmean(np.abs(np.where(U[t], gp[t + 1], np.nan))) for t in tdays if t + 1 < T]
    sg = [np.nanmean([abs(gp[t + 1, j]) for t2, j, *_ in ev if t2 == t and np.isfinite(gp[t + 1, j])]) for t in tdays if t + 1 < T]
    res["abs_gap"] = {"universe": float(np.nanmean(allg)) * 100, "signal": float(np.nanmean(sg)) * 100}
    res["n_events"] = len(ev)
    res["n_months"] = len(tdays)
    res["share_10_trading"] = float(np.mean([e[4] for e in ev])) * 100 if ev else None
    return res


OTHER = [
    ("research_ideas_20261215.py sw2（本報告）", "10 日（含）後第一個交易日收盤決定、隔天開盤買", "不偷看（10 日 24:00 前公布的都趕得上隔天開盤）"),
    ("research_ideas_20261216.py sw3（低檔高成長）", "同 sw2：10 日後第一個交易日決定、隔天開盤買", "不偷看（同上）"),
    ("research_phenomena.py rev_collapse（營收由正轉大幅衰退）", "事件日＝10 日後第一個交易日，量的是事件日之後的報酬（隔天跳空、開→收、3～20 天）", "不偷看；隔天跳空 −0.59% 正好是 10 日晚上才公布的消息"),
    ("research_scorecard.py newhigh accel／scan_new_high.py（新高加速，上線）", "日期 > 10 日才用上個月營收，否則用上上個月", "不偷看（11 日起才用；10 日當天只用上上個月）"),
    ("research_new_high_factors.py", "買點在 11 日以後才算知道 M 月營收", "不偷看"),
    ("research_big_move.py", "M 月營收當成 M+1 月 11 日後才知道", "不偷看"),
    ("research_winner.py／research_winner3.py", "月底重算，只用到上個月營收", "不偷看（月底早過 10 日）"),
]


def main():
    import research_winner as W
    es = event_study()
    print("事件研究", json.dumps({k: v for k, v in es.items() if k in ("abs_gap", "n_events", "n_months", "share_10_trading")}), flush=True)
    for r in es["全部"]:
        print("  ", r, flush=True)
    timing = {}
    for lab, ch in [("偷看：t−1 收盤買（早 2 天，明確偷看）", {"delay": -1, "entry": "close"}),
                    ("偷看：t 收盤買（10 日收盤，10 日晚上公布的會偷看）", {"entry": "close"}),
                    ("原版：t+1 開盤買", {}),
                    ("延後 1 天：t+2 開盤買", {"delay": 1}),
                    ("延後 2 天：t+3 開盤買", {"delay": 2}),
                    ("延後 5 天：t+6 開盤買", {"delay": 5})]:
        timing[lab] = three(run({**BASE, **ch}))
        print(lab, timing[lab]["all"], flush=True)
    P = dict(SAFE)
    opt = {}

    def var(label, **ch):
        opt[label] = three(run({**P, **ch}))
        print(label, opt[label]["IS"]["sharpe"], opt[label]["OOS"]["sharpe"], flush=True)
    for y in (0.05, 0.10, 0.20, 0.30):
        var(f"1 年增門檻 ≥ {y * 100:.0f}%", yoy=y)
    for h in (10, 20, 40):
        var(f"2 持有 {h} 天", H=h)
    for n in (0, 2, 3):
        var(f"3 前 {n} 個月衰退" if n else "3 不要求前面衰退（只要年增 ≥ 10%）", neg=n)
    for n in (5, 10, 20):
        var(f"4 格數 {n}", N=n)
    for sp in (0, 0.08, 0.12):
        var(f"5 停損 {'不停損' if not sp else f'−{sp * 100:.0f}%'}", stop=sp)
    var("6 大盤濾網：買進前一天加權在 60 日線上", gate=1)
    var("7 排序：年增低的優先", score="yoy_low")
    var("7 排序：成交值大的優先", score="val")
    for d in (0, 1, 2, 5):
        var(f"8 進場延後 {d} 天（t+{d + 1} 開盤）", delay=d)
    var("9 排除年增 > 100%（基期太低）", ymax=1.0)
    var("10 排除 20 日已漲 > 20%（公布前漲完）", r20max=0.20)
    base = run(P)
    # 十輪攻防數字
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    di = G["di"]
    vals = [float(F["val20"][di[x["in"]], ci[x["code"]]]) for x in base.trades if x["in"] in di and x["code"] in ci]
    why = Counter(x.get("why", "") for x in base.trades)
    rets = sorted(x["ret"] for x in base.trades)
    sig, _sc = signal(P)
    lu = tot = 0
    for t, j in zip(*np.nonzero(sig)):
        if t + 1 < len(G["days"]):
            tot += 1
            lu += int(G["O"][t + 1, j] >= F["lu"][t + 1, j] - 1e-9)
    dbt = {"val20_median": float(np.median(vals)) if vals else None, "val20_p10": float(np.percentile(vals, 10)) if vals else None,
           "why": dict(why), "lu": lu, "lu_tot": tot, "median": float(np.median(rets)) * 100 if rets else None,
           "drop_top5_avg": float(np.mean(rets[: int(len(rets) * 0.95)])) * 100 if rets else None}
    bc = W.bench_curves(SPEC.start)
    b50 = bc.get("0050（還原含息）")
    if b50:   # Yahoo 0050 2014-01-02 錯價：單日 |報酬| > 11% 視為壞價
        ds = sorted(b50)
        v = [1.0]
        for a0, a1 in zip(ds, ds[1:]):
            r_ = b50[a1] / b50[a0] - 1
            v.append(v[-1] * (1 + (0.0 if abs(r_) > 0.11 else r_)))
        b50 = dict(zip(ds, v))
        bc["0050（還原含息）"] = b50
        BENCH["0050（還原含息）"] = b50
        base.extra["curves"] = {"0050（還原含息）": b50}
    bstat = {k: {"all": W._stats(v), "IS": W._stats(v, None, SPEC.is_end), "OOS": W._stats(v, "2020-01-01")} for k, v in bc.items()}
    OUT.write_text(json.dumps({"event": es, "timing": timing, "opt": opt, "debate": dbt, "bench": bstat, "other": OTHER},
                              ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    row = lambda v: f"{f2(v['ann'], 1)}% | {f2(v['sharpe'])} | {f2(v['mdd'], 1)}% | {v['n'] or 0} | {f2(v['avg'])}% | {f2(v['win'], 0)}%"  # noqa: E731
    hdr = "| 版本 | 段 | 年化 | 夏普 | DD | 筆數 | 每筆 | 勝率 |\n|---|---|---|---|---|---|---|---|"
    lab = {("cc", 0): "t（10 日）當天", ("gap", 1): "t 收盤 → t+1 開盤（跳空）", ("oc", 1): "t+1 開盤 → 收盤"}
    md = ["## A. 事件研究：消息什麼時候進到股價（有數據支持）", "",
          f"- 訊號 {es['n_events']} 筆、{es['n_months']} 個月；10 日是交易日的占 {f2(es['share_10_trading'], 0)}%",
          f"- t+1 開盤跳空絕對值：訊號股 {es['abs_gap']['signal']:.2f}%、同日股池 {es['abs_gap']['universe']:.2f}%", ""]
    for grp in ("全部", "10 日是交易日", "10 日放假（t 在 11 日之後）"):
        md += [f"### {grp}", "", "| 時點 | 超額（相對股池） | t 值 | 筆數 | 事件日數 |", "|---|---|---|---|---|"]
        for r in es[grp]:
            nm = lab.get((r["kind"], r["k"]), f"t{r['k']:+d} 天（收→收）")
            md.append(f"| {nm} | {f2(r['avg'])}% | {f2(r['t'], 1)} | {r['n']} | {r['dates']} |")
        md.append("")
    md += ["## B. 進場時點比較（原版參數：年增 ≥ 10%、前 2 月衰退、抱 20 天、10 格）", "", hdr]
    for k, v in timing.items():
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            md.append(f"| {k} | {sl} | {row(v[s])} |")
    for k, v in bstat.items():
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            x = v[s]
            if x:
                md.append(f"| {k} | {sl} | {f2(x['ann'], 1)}% | {f2(x['sharpe'])} | {f2(x['mdd'], 1)}% | — | — | — |")
    md += ["", "## C. 10 個優化點（延後 1 天保守版，每次只改一個條件，全部實測）", "", hdr]
    for k, v in opt.items():
        md.append(f"| {k} | 樣本內 | {row(v['IS'])} |")
        md.append(f"| 〃 | 樣本外 | {row(v['OOS'])} |")
    md += ["", "## D. 其他用「10 日」時點的營收研究（程式碼檢查）", "", "| 程式 | 時點寫法 | 判斷 |", "|---|---|---|"]
    md += [f"| {a} | {b} | {c} |" for a, b, c in OTHER]
    d = dbt
    md += ["", "## 十輪攻防用的數字", "",
           f"- 持股 20 日均成交值：中位 {d['val20_median'] / 1e8:.1f} 億、最低 10% {d['val20_p10'] / 1e8:.2f} 億" if d["val20_median"] else "",
           "- 出場原因：" + "、".join(f"{k} {v}" for k, v in d["why"].items()),
           f"- 進場日開盤漲停買不到：{d['lu']}／{d['lu_tot']}",
           f"- 每筆中位 {f2(d['median'])}%；去掉最好 5% 後每筆 {f2(d['drop_top5_avg'])}%"]
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {x['in']} 買、{x['out']} 賣（{x.get('why', '')}），{x['ret'] * 100:+.1f}%" for x in tr[:5]]
    texts = {"conclusion": "（待補）", "opt": [("見下方 C「10 個優化點」表（全部實測）", "")], "app": "（待補）", "cases": cases,
             "extra_md": "\n".join(x for x in md if x is not None)}
    SPEC.params = dict(SAFE)
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差", walk=False)


if __name__ == "__main__":
    main()
