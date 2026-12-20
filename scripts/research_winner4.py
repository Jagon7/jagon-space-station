#!/usr/bin/env python3
"""
贏勢股第四輪：好球帶目標價改用 FactSet 共識預估 EPS（2026-12-20 使用者：「試試看」，照 sw_fcst_rev 回報的建議做）

規則在看結果之前寫死（Spec）：
  股池：鉅亨網 FactSet 有涵蓋的台股（月底前 180 天內有 EPS 預估文章、有當年度預估）
  每月底（2023-02 起）：
    預估 EPS＝最新一則文章的「當年度」共識中位數 × 0.9（sw_fcst_rev：離年底 6～12 個月共識平均高估 13%）
    同業本益比＝全市場同產業（≥ 3 家、近四季 EPS > 0）收盤 ÷ 近四季 EPS 的中位數，限 8～40 倍；不到 3 家用全市場中位數
    目標價＝預估 EPS × 同業本益比；報酬率 R＝目標價 ÷ 收盤 − 1
    條件 1 近 30 天共識上修：最新中位數 > 21 個交易日前的中位數（沒有更早的文章就用文章裡的前次中位數）
    條件 2 股價在 60 日線上（sw_fcst_rev：上修只在「已經在漲」的股票有效）
    虧損率 L＝R ÷ 3（限 5%～30%）；期望值 EV＝0.5 R − 0.5 L（書：勝率先設 50%）
    EV > 0 → 依 EV 取前 10 檔；比重＝EV ÷ 前 10 檔 EV 總和，單一檔 ≤ 20%（超過的部分留現金）
  執行：隔天開盤賣掉不在名單的、買進新名單（開盤漲停買不到、跌停賣不掉順延）；已持有的不再平衡
  出場（收盤判斷、隔天開盤賣）：滾動停損（持有後最高收盤回落 L）、收盤 ≥ 目標價（知足）、月底不在名單
  樣本內 2023-03～2024-12；樣本外 2025-01 起
用法：python scripts/research_winner4.py（Actions，要股價）
"""
from __future__ import annotations

import bisect
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import research_fcst as FC   # noqa: E402

IS_END = "2024-12-31"
START = "2023-03-01"
BASE = {"N": 10, "cap": 0.20, "hc": 0.9, "rev": 0.0, "ma": 60, "wt": "ev", "stop": "r3", "tp": 1, "eps": "fs", "fy1": 0, "slip": 0.0}
VARIANTS = [
    ("基準", "FactSet 預估×0.9＋近 30 天上修＋60 日線上", {}),
    ("預估", "目標價用近四季 EPS（不用預估，對照第三輪）", {"eps": "ttm"}),
    ("預估", "預估不打折（×1.0）", {"hc": 1.0}),
    ("預估", "下半年用當年／明年預估各半", {"fy1": 1}),
    ("條件", "不要上修條件", {"rev": None}),
    ("條件", "上修 ≥ 3% 才算", {"rev": 0.03}),
    ("條件", "不要 60 日線條件", {"ma": 0}),
    ("比重", "等權", {"wt": "eq"}),
    ("檔數", "5 檔", {"N": 5, "cap": 0.30}),
    ("檔數", "20 檔", {"N": 20, "cap": 0.10}),
    ("出場", "不停損", {"stop": None}),
    ("出場", "不到目標價賣（不知足）", {"tp": 0}),
    ("實務", "每筆多 0.3% 滑價", {"slip": 0.003}),
]

_C: dict = {}


def ctx():
    if _C:
        return _C
    import research_newstrat_lib as N_
    import research_winner as W
    G, F = N_.G, N_.feats()
    _, _, _, IND, NAME, _ = W._fund()
    days = G["days"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    # FactSet 文章 → 每檔依可用日排序 [(t, {年: 中位數}, 前次中位數, 預估年度)]
    arts = defaultdict(list)
    for x in FC.news().values():
        s = x["est"]
        if s.get("kind") != "eps" or not s.get("eps"):
            continue
        j = ci.get(x["code"])
        if j is None:
            continue
        t = FC.sig_day(days, x["date"][:10], x["date"][11:16])
        if t < 0:
            continue
        arts[j].append((t, {y: v[0] for y, v in s["eps"].items() if v and v[0] is not None}, s.get("prev_med"), s.get("fy")))
    for j in arts:
        arts[j].sort(key=lambda a: a[0])
    qe = FC.quarterly_eps()
    me = [t for t in range(len(days) - 1) if days[t][:7] != days[t + 1][:7] and days[t] >= "2023-02-01"]
    ind_of = [IND.get(c, "") for c in G["codes"]]
    _C.update(G=G, F=F, NAME=NAME, arts=arts, qe=qe, me=me, ind_of=ind_of, ci=ci)
    return _C


_PE: dict = {}


def peer_pe(t):
    """{產業: 本益比中位數}、全市場中位數；近四季 EPS 用當天已過法定期限的季報"""
    if t in _PE:
        return _PE[t]
    X = ctx()
    G = X["G"]
    d = G["days"][t]
    ky, kq = FC.known_q(d)
    by = defaultdict(list)
    allp = []
    ttm = {}
    for j, c in enumerate(G["codes"]):
        e = FC.ttm(X["qe"].get(c, {}), ky, kq)
        ttm[j] = e
        px = G["C"][t, j]
        if e is None or e <= 0 or not np.isfinite(px):
            continue
        pe = px / e
        if 0 < pe < 200:
            by[X["ind_of"][j]].append(pe)
            allp.append(pe)
    med = {k: float(np.clip(np.median(v), 8, 40)) for k, v in by.items() if len(v) >= 3 and k}
    _PE[t] = (med, float(np.clip(np.median(allp), 8, 40)) if allp else 15.0, ttm)
    return _PE[t]


def pool(p, t):
    """月底名單 [(EV, j, R, L, 目標價)]"""
    X = ctx()
    G = X["G"]
    A, C = G["A"], G["C"]
    med, allm, ttm = peer_pe(t)
    yr = G["days"][t][:4]
    mo = int(G["days"][t][5:7])
    out = []
    for j, al in X["arts"].items():
        k = bisect.bisect_right([a[0] for a in al], t) - 1
        if k < 0 or t - al[k][0] > 125:
            continue
        cur = al[k]
        if not np.isfinite(C[t, j]) or C[t, j] < 10 or G["BAD"][t, j]:
            continue
        if p["eps"] == "ttm":
            fe = ttm.get(j)
        else:
            fe = cur[1].get(yr)
            if fe is None:
                continue
            if p["fy1"] and mo >= 7 and cur[1].get(str(int(yr) + 1)) is not None:
                fe = 0.5 * fe + 0.5 * cur[1][str(int(yr) + 1)]
            fe *= p["hc"]
        if fe is None or fe <= 0:
            continue
        if p["rev"] is not None:
            now = cur[1].get(yr)
            if now is None:
                continue
            kb = bisect.bisect_right([a[0] for a in al], t - 21) - 1
            then = al[kb][1].get(yr) if kb >= 0 else None
            if then is None:
                then = cur[2] if cur[3] == yr else None
            if then is None or abs(then) < 0.1 or (now - then) / abs(then) <= p["rev"]:
                continue
        if p["ma"] and (t < p["ma"] or not A[t, j] > np.nanmean(A[t - p["ma"] + 1:t + 1, j])):
            continue
        pe = med.get(X["ind_of"][j], allm)
        tgt = fe * pe
        R = tgt / C[t, j] - 1
        L = float(np.clip(R / 3, 0.05, 0.30))
        ev = 0.5 * R - 0.5 * L
        if ev > 0:
            out.append((ev, j, R, L, tgt))
    out.sort(key=lambda x: -x[0])
    return out


def run(p, cost_mult=1.0, seed=None):
    from bt import Result, costs
    X = ctx()
    G, F, NAME = X["G"], X["F"], X["NAME"]
    O, A, K, C, BAD = G["O"], G["A"], G["K"], G["C"], G["BAD"]
    days = G["days"]
    cst = costs.cost("stock_swing", cost_mult) + 2 * p.get("slip", 0.0)
    rng = np.random.default_rng(seed) if seed is not None else None
    t0 = next(i for i, d in enumerate(days) if d >= START)
    me = set(X["me"])
    cash, pos, eq, trades, expo = 1.0, {}, {}, [], {}
    pend_buy, pend_sell = {}, {}
    st = {"blk_buy": 0, "delay_sell": 0, "gap_stop": [], "val20": [], "ind_max": [], "w_max": [], "picks": {}}
    blocked = set()
    for t in range(t0 - 1, len(days)):
        if t >= t0:
            # 1 開盤：先賣後買
            for j in list(pend_sell):
                q = pos.get(j)
                if q is None:
                    pend_sell.pop(j)
                    continue
                if BAD[t, j] or not np.isfinite(O[t, j]):
                    continue
                if O[t, j] <= F["ld"][t, j] + 1e-9:
                    st["delay_sell"] += 1
                    continue
                px = O[t, j] * K[t, j]
                v = q["val"] * px / q["last"]
                cash += v * (1 - cst / 2)
                why = pend_sell.pop(j)
                if why.startswith("停損") and q.get("stopx"):
                    st["gap_stop"].append(px / q["stopx"] - 1)
                trades.append({"in": days[q["t"]], "out": days[t], "ret": float(v * (1 - cst / 2) / q["amt"] - 1), "hold": t - q["t"],
                               "code": G["codes"][j], "name": NAME.get(G["codes"][j], ""), "why": why})
                del pos[j]
            if pend_buy:
                nav = cash + sum(q["val"] for q in pos.values())
                for j, (w, tgt, L) in list(pend_buy.items()):
                    if j in pos or BAD[t, j] or not np.isfinite(O[t, j]):
                        continue
                    if O[t, j] >= F["lu"][t, j] - 1e-9:
                        st["blk_buy"] += 1
                        continue
                    amt = min(cash, nav * w)
                    if amt <= nav * 0.005:
                        continue
                    cash -= amt
                    px = O[t, j] * K[t, j]
                    pos[j] = {"t": t, "amt": amt, "val": amt * (1 - cst / 2), "last": px, "pk": px, "tgt": tgt, "L": L}
                    st["val20"].append(float(F["val20"][t - 1, j]) if np.isfinite(F["val20"][t - 1, j]) else np.nan)
                pend_buy = {}
            # 2 收盤估值、出場判斷
            for j, q in pos.items():
                a = A[t, j]
                if not np.isfinite(a) or BAD[t, j]:
                    continue
                q["val"] *= a / q["last"]
                q["last"] = a
                q["pk"] = max(q["pk"], a)
                if j in pend_sell:
                    continue
                if p["stop"] and a < q["pk"] * (1 - q["L"]):
                    pend_sell[j] = "停損（最高收盤回落 L）"
                    q["stopx"] = q["pk"] * (1 - q["L"])
                    blocked.add(j)
                elif p["tp"] and C[t, j] >= q["tgt"]:
                    pend_sell[j] = "到目標價（知足）"
                    blocked.add(j)
            nav = cash + sum(q["val"] for q in pos.values())
            eq[days[t]] = nav
            expo[days[t]] = (nav - cash) / nav if nav > 0 else 0
            if pos and nav > 0:
                iw = Counter()
                for j, q in pos.items():
                    iw[X["ind_of"][j]] += q["val"] / nav
                st["ind_max"].append(max(iw.values()))
                st["w_max"].append(max(q["val"] for q in pos.values()) / nav)
        # 3 月底換股
        if t in me and t + 1 < len(days):
            cand = pool(p, t)
            if rng is not None:
                allc = pool(dict(p, rev=None, ma=0), t)
                k = min(len(cand), len(allc))
                idx = rng.choice(len(allc), size=k, replace=False) if k else []
                cand = [allc[i] for i in idx]
            top = cand[:p["N"]]
            if p["wt"] == "eq" or rng is not None:
                w = np.full(len(top), 1 / max(1, len(top))) if top else np.array([])
            else:
                ev = np.array([c[0] for c in top])
                w = ev / ev.sum() if len(top) else ev
            w = np.minimum(w, p["cap"]) if len(top) else w
            st["picks"][days[t]] = [[G["codes"][c[1]], round(float(wi), 3), round(c[2], 3)] for c, wi in zip(top, w)]
            keep = {c[1] for c in top}
            blocked = set()
            for j in pos:
                if j not in keep and j not in pend_sell:
                    pend_sell[j] = "月底不在名單（理由消失／找到更好的）"
            for c, wi in zip(top, w):
                if c[1] not in pos:
                    pend_buy[c[1]] = (float(wi), c[4], c[3])
                else:
                    pos[c[1]]["tgt"] = c[4]
    nav = cash + sum(q["val"] for q in pos.values())
    tl = len(days) - 1
    open_ = [{"code": G["codes"][j], "name": NAME.get(G["codes"][j], ""), "in": days[q["t"]], "ret": float(q["val"] * (1 - cst / 2) / q["amt"] - 1),
              "w": float(q["val"] / nav), "tgt": float(q["tgt"]), "stop": float(q["pk"] * (1 - q["L"]))} for j, q in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"open": open_, "stats": st, "last": days[tl], "curves": {}})


def main():
    import research_newstrat_lib as N_
    import research_winner as W
    from bt import Spec
    from bt import report as RP
    from bt import validate as V
    X = ctx()
    NAME = X["NAME"]
    npool = [len(pool(BASE, t)) for t in X["me"]]
    nall = [len(pool(dict(BASE, rev=None, ma=0), t)) for t in X["me"]]
    print(f"月底 {len(X['me'])} 次；符合條件中位 {np.median(npool):.0f} 檔（最少 {min(npool)}、最多 {max(npool)}）；不加條件、EV>0 中位 {np.median(nall):.0f}", flush=True)
    bc = W.bench_curves(START)
    b50 = bc.get("0050（還原含息）")
    rows, res = [], {}
    f1 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    for g, nm, o in VARIANTS:
        r = run(dict(BASE, **o))
        res[nm] = r
        m, a, b = V.metrics(r) or {}, V.metrics(r, None, IS_END) or {}, V.metrics(r, "2025-01-01") or {}
        t = m.get("trades") or {}
        ex = np.mean(list(r.expo.values())) if r.expo else None
        rows.append({"g": g, "name": nm, "sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "avg": t.get("avg"),
                     "win": t.get("win"), "n": t.get("n"), "hold": t.get("holdAvg"), "is": a.get("sharpe"), "oos": b.get("sharpe"),
                     "isAnn": V.annual(a), "oosAnn": V.annual(b), "expo": ex})
        print(f"{nm:34s} 夏普 {f1(m.get('sharpe'))} 年化 {f1(V.annual(m), 1)}% DD {f1(m.get('mdd'), 1)}% 筆 {t.get('n')} 每筆 {f1(t.get('avg'))}% "
              f"勝 {f1(t.get('win'), 0)}% 資金 {f1((ex or 0) * 100, 0)}% 內 {f1(a.get('sharpe'))}（{f1(V.annual(a), 1)}%） 外 {f1(b.get('sharpe'))}（{f1(V.annual(b), 1)}%）", flush=True)
    base = res[VARIANTS[0][1]]
    st0 = base.extra["stats"]
    why = defaultdict(list)
    for x in base.trades:
        why[x["why"]].append(x["ret"])
    for k, v in why.items():
        print(f"  出場 {k}：{len(v)} 筆、平均 {np.mean(v) * 100:+.2f}%", flush=True)
    curves = {"第四輪（FactSet）": base.eq, "近四季 EPS 版": res[VARIANTS[1][1]].eq, **({"0050（還原含息）": b50} if b50 else {}),
              "加權指數（不含息）": bc.get("加權指數（不含息）")}
    if b50:
        curves["0050 70%＋第四輪 30%"] = W._blend(base.eq, b50, 0.3)
    stt = {k: {"all": W._stats(v), "is": W._stats(v, None, IS_END), "oos": W._stats(v, "2025-01-01")} for k, v in curves.items() if v}
    for k, v in stt.items():
        print(f"  {k}: 年化 {v['all']['ann']:+.1f}% 夏普 {v['all']['sharpe'] or 0:.2f} DD {v['all']['mdd']:.1f}%", flush=True)
    yr = {}
    for k, v in curves.items():
        if not v:
            continue
        yy, prev, oy = {}, None, {}
        for d in sorted(v):
            yy.setdefault(d[:4], [v[d], v[d]])[1] = v[d]
        for y in sorted(yy):
            a0 = prev if prev is not None else yy[y][0]
            oy[y] = (yy[y][1] / a0 - 1) * 100
            prev = yy[y][1]
        yr[k] = oy
    print("逐年", json.dumps(yr, ensure_ascii=False, default=lambda x: round(x, 1)), flush=True)
    # 實務統計（十輪攻防用）
    v20 = np.array([x for x in st0["val20"] if np.isfinite(x)])
    gs = np.array(st0["gap_stop"]) if st0["gap_stop"] else np.array([])
    costs_ = __import__("bt.costs", fromlist=["cost"]).cost("stock_swing", 1.0)
    avg = np.mean([x["ret"] for x in base.trades]) if base.trades else float("nan")
    hold = np.mean([x["hold"] for x in base.trades]) if base.trades else float("nan")
    prac = {"val20_med": float(np.median(v20)) if len(v20) else None, "val20_p10": float(np.percentile(v20, 10)) if len(v20) else None,
            "pct_1m": float(1e6 * 0.2 / np.median(v20)) if len(v20) else None, "pct_10m": float(1e7 * 0.2 / np.median(v20)) if len(v20) else None,
            "pct_10m_p10": float(1e7 * 0.2 / np.percentile(v20, 10)) if len(v20) else None,
            "blk_buy": st0["blk_buy"], "delay_sell": st0["delay_sell"], "n_buy": len(st0["val20"]),
            "gap_n": int(np.sum(gs < -0.001)) if len(gs) else 0, "gap_stops": len(gs), "gap_avg": float(np.mean(gs[gs < -0.001])) if np.any(gs < -0.001) else 0.0,
            "gap_worst": float(gs.min()) if len(gs) else 0.0, "ind_max_avg": float(np.mean(st0["ind_max"])) if st0["ind_max"] else None,
            "ind_max_max": float(np.max(st0["ind_max"])) if st0["ind_max"] else None, "w_max": float(np.max(st0["w_max"])) if st0["w_max"] else None,
            "cost": costs_, "avg": float(avg), "hold": float(hold), "trades_per_month": len(base.trades) / max(1, len(X["me"])),
            "npool_med": float(np.median(npool))}
    print("實務", json.dumps(prac, ensure_ascii=False), flush=True)
    plt = RP.plt_setup()
    cmp_md = ""
    if plt is not None:
        import datetime as _dt
        fig, ax = plt.subplots(2, 1, figsize=(10, 7.5), gridspec_kw={"height_ratios": [3, 1.4]})
        for k, v in curves.items():
            if not v:
                continue
            xs = sorted(v)
            y = np.array([v[d] / v[xs[0]] for d in xs])
            Xd = [_dt.date.fromisoformat(d) for d in xs]
            lw = 2.0 if k in ("第四輪（FactSet）", "0050（還原含息）") else 1.1
            ax[0].plot(Xd, y, lw=lw, label=k)
            ax[1].plot(Xd, (y / np.maximum.accumulate(y) - 1) * 100, lw=lw, label=k)
        ax[0].set_title("贏勢股第四輪（FactSet 預估 EPS）vs 近四季 EPS 版、0050 含息（起點＝1）")
        ax[0].legend(fontsize=8, loc="upper left")
        ax[1].set_title("回撤（%）")
        for a_ in ax:
            a_.grid(alpha=0.3)
            a_.axvline(_dt.date.fromisoformat(IS_END), color="#d29922", ls="--", lw=1)
        fig.tight_layout()
        (RP.DOCS / "img").mkdir(parents=True, exist_ok=True)
        fig.savefig(RP.DOCS / "img" / "sw_winner_v4_compare.png", dpi=110)
        plt.close(fig)
        cmp_md = "\n\n![第四輪、近四季 EPS 版、0050 含息、核心＋衛星](img/sw_winner_v4_compare.png)"
    base.extra["curves"] = {k: v for k, v in curves.items() if k == "0050（還原含息）" and v}
    W.WDIR().mkdir(parents=True, exist_ok=True)
    (W.WDIR() / "v4.json").write_text(json.dumps({"rows": rows, "curves_stats": stt, "yearly": yr, "prac": prac,
                                                  "why": {k: [len(v), float(np.mean(v))] for k, v in why.items()},
                                                  "picks": st0["picks"], "open": base.extra["open"]},
                                                 ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    vt = "\n".join(f"| {r['g']} | {r['name']} | {f1(r['sharpe'])} | {f1(r['ann'], 1)}% | {f1(r['mdd'], 1)}% | {f1(r['avg'])}%／{f1(r['win'], 0)}% | "
                   f"{r['n']} | {f1(r['hold'], 0)} | {f1((r['expo'] or 0) * 100, 0)}% | {f1(r['is'])} | {f1(r['oos'])}（年化 {f1(r['oosAnn'], 1)}%） |" for r in rows)
    btbl = "\n".join(f"| {k} | {v['all']['cum']:+.0f}% | {v['all']['ann']:+.1f}% | {v['all']['sharpe'] or 0:.2f} | {v['all']['mdd']:.1f}% | "
                     f"{(v['is'] or {}).get('ann', float('nan')):+.1f}%／{(v['is'] or {}).get('sharpe') or 0:.2f} | "
                     f"{(v['oos'] or {}).get('ann', float('nan')):+.1f}%／{(v['oos'] or {}).get('sharpe') or 0:.2f} |" for k, v in stt.items() if v["all"])
    ytbl = "| 年 | " + " | ".join(yr) + " |\n|---|" + "---|" * len(yr) + "\n" + "\n".join(
        f"| {y} | " + " | ".join(f"{yr[k].get(y, float('nan')):+.0f}%" for k in yr) + " |" for y in sorted(yr["第四輪（FactSet）"]))
    why_md = "\n".join(f"| {k} | {len(v)} | {np.mean(v) * 100:+.2f}% | {np.mean(np.array(v) > 0) * 100:.0f}% |" for k, v in sorted(why.items(), key=lambda kv: -len(kv[1])))
    op = base.extra["open"]
    hold_md = ("\n\n## 目前持股（" + base.extra["last"] + " 收盤）\n\n| 代號 | 名稱 | 進場日 | 未實現（扣成本） | 占資金 | 目標價 | 停損價（還原） |\n|---|---|---|---|---|---|---|\n"
               + "\n".join(f"| {o['code']} | {o['name']} | {o['in']} | {o['ret'] * 100:+.1f}% | {o['w'] * 100:.1f}% | {o['tgt']:.1f} | {o['stop']:.1f} |"
                           for o in sorted(op, key=lambda o: -o["w"]))) if op else "\n\n## 目前持股\n\n（空手）"
    extra_md_path = ROOT / "docs" / "research" / "sw_winner_v4_debate.md"
    debate = extra_md_path.read_text(encoding="utf-8") if extra_md_path.exists() else ""
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {x['name']} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {x['name']} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%" for x in tr[:5]]
    cnt = Counter(x["code"] for x in base.trades)
    cases.append("最常買：" + "、".join(f"{c} {NAME.get(c, '')}（{n} 次）" for c, n in cnt.most_common(10)))
    ob = stt["第四輪（FactSet）"]["all"]
    o50 = (stt.get("0050（還原含息）") or {}).get("all") or {}
    ot = (stt.get("近四季 EPS 版") or {}).get("all") or {}
    concl = (f"第四輪（FactSet 預估 EPS 目標價）年化 {ob['ann']:+.1f}%、夏普 {ob['sharpe'] or 0:.2f}、DD {ob['mdd']:.1f}%；"
             f"同框架改用近四季 EPS：{ot.get('ann', float('nan')):+.1f}%、{ot.get('sharpe') or 0:.2f}；"
             f"0050 含息 {o50.get('ann', float('nan')):+.1f}%、{o50.get('sharpe') or 0:.2f}、{o50.get('mdd', float('nan')):.1f}%。")
    SPEC = Spec(
        id="sw_winner_v4", name="贏勢股第四輪：FactSet 預估 EPS 目標價＋近 30 天上修＋60 日線上", kind="rotation",
        idea="每月底在 FactSet 有涵蓋的股票裡，用分析師共識的當年度 EPS（打 9 折）× 同業本益比算目標價，"
             "只留近 30 天共識上修、股價在 60 日線上的；依書的期望值（報酬率×50% − 停損×50%）挑前 10 檔、依期望值配比重；"
             "滾動停損、到目標價就賣、月底不在名單就換。",
        economics="誰虧錢給你：還在用舊預估（定錨）的投資人，分析師上修是一個一個跟進；為什麼沒被套利掉：上修要股價確認才可信、"
                  "共識資料要付費、小額投資人不追蹤；什麼情況會失效：分析師追著股價改（已反映）、景氣高峰時共識最樂觀、"
                  "上修集中在同一族群（只是族群 beta）。",
        hypothesis="用預估 EPS（而不是歷史 EPS）算目標價，加上上修與趨勢確認，比第三輪更好，並和 0050 含息競爭",
        universe="鉅亨網 FactSet 有涵蓋的台股（約 150～180 檔，偏大型股）、收盤 ≥ 10 元、180 天內有 EPS 預估文章",
        entry="月底收盤算名單 → 隔天開盤買（開盤漲停買不到）",
        exit="收盤判斷、隔天開盤賣：滾動停損、收盤 ≥ 目標價、月底不在名單（開盤跌停賣不掉順延）",
        stop="滾動停損：持有後最高收盤回落「報酬率 ÷ 3」（5%～30%）；另測不停損",
        sizing="前 10 檔、比重＝期望值占比、單一檔 ≤ 20%（超過的留現金）；買進後不再平衡",
        execution="FactSet 文章 09:00 前發 → 前一個交易日收盤可用；之後發 → 當天收盤可用；季報用法定期限已過的季；成本 bt.costs stock_swing",
        data=["data/research/factset/news.json（鉅亨網 FactSet，2023-01 起，研究用、不上網站）",
              "data/research/winner/income＋data/fund/income（季報，算同業本益比）", "data/research/yahoo_adj（還原日線）"],
        start=START, is_end=IS_END, params=dict(BASE), grid={"N": [5, 10, 20], "hc": [0.8, 0.9, 1.0]},
        cost="stock_swing", capital_note="最多 10 檔、單一檔 ≤ 20%；100 萬本金每檔約 5～20 萬", script="scripts/research_winner4.py",
        oos_clean=False,
        notes=["打 9 折、60 日線條件是看過 sw_fcst_rev 全期（含 2025 後）結果才定的 → 樣本外不算乾淨",
               "資料只有 2023 年以後（鉅亨網更早沒有這類文章），約 3.8 年"])
    texts = {"conclusion": concl,
             "opt": [(r["name"] + "（已測）", f"夏普 {f1(r['sharpe'])}、年化 {f1(r['ann'], 1)}%、DD {f1(r['mdd'], 1)}%、樣本內 {f1(r['is'])}／樣本外 {f1(r['oos'])}")
                     for r in rows[1:]]
                    + [("技術面買點（第三輪的盤整下緣、跳空回補）", "未測：第三輪顯示技術買點讓資金閒置，先不加")],
             "app": "研究，沒上線、沒推播。資料只研究用。",
             "cases": cases,
             "extra_md": debate
                         + "\n\n## 每條規則換掉的結果（其他不變）\n\n| 群組 | 變體 | 夏普 | 年化 | DD | 每筆／勝率 | 筆數 | 平均持有 | 資金使用 | 樣本內夏普 | 樣本外夏普 |\n|---|---|---|---|---|---|---|---|---|---|---|\n" + vt
                         + f"\n\n每月符合條件：中位 {np.median(npool):.0f} 檔（最少 {min(npool)}、最多 {max(npool)}）。"
                         + "\n\n## 出場原因\n\n| 原因 | 筆數 | 平均報酬 | 勝率 |\n|---|---|---|---|\n" + why_md
                         + "\n\n## 和 0050 比較\n\n| 組合 | 全期累積 | 年化 | 夏普 | DD | 樣本內 年化／夏普 | 樣本外 年化／夏普 |\n|---|---|---|---|---|---|---|\n" + btbl
                         + "\n\n逐年報酬：\n\n" + ytbl + cmp_md + hold_md
                         + "\n\n每月名單與實務統計：`data/research/winner/v4.json`；逐筆進出：`data/research/reports/sw_winner_v4_trades.csv`"}
    N_.main_for(SPEC, run, texts, N_.data_check_px,
                "只有現在還掛牌的股票（FactSet 涵蓋的大型股很少下市）；產業別用現在的分類；FactSet 只在預估有變動時出文章", walk=True)


if __name__ == "__main__":
    main()
