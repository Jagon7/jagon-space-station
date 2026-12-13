#!/usr/bin/env python3
"""
第五輪研究（2026-12-13，使用者提問）：要用 yahoo_adj 日線＋intraday_1m，沙盒沒有日線 → 在 GitHub Actions 跑
  exhaust  早盤力竭：加量的條件（量縮、跌破那根放量…）、其他 K 棒週期（1／3／5／10 分）、連續創高根數 2／3 根、
           09:00～09:30 vs 09:30 後；候選股、進場時點（訊號 K 收完的下一分鐘）、停損、09:45 前進場都和線上一樣
  newhigh  創新高動能：突破「前 60／120／250 天最高」、持有 5／11／20 天
  theme    族群點火：持有 20／40／60／90／120 天；輪動版（點火過的族群裡只抱動能最強的 N 個，定期換）
挑變體一律只看樣本內（is_end 之前）的夏普，樣本外只拿來驗證；結果寫 data/research/round5/<part>.json
用法：python scripts/research_round5.py exhaust|newhigh|theme
"""
from __future__ import annotations

import copy
import json
import os
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result, run_pipeline  # noqa: E402
from bt.validate import metrics  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTDIR = DATA / "research" / "round5"


def _stat(xs):
    if not xs:
        return {"n": 0, "avg": None, "win": None}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100}


def _summ(res: Result, is_end: str) -> dict:
    full = metrics(res)
    ins, oos = metrics(res, None, is_end), metrics(res, _next(is_end), None)
    tr = [t["ret"] * 100 for t in res.trades]
    ds = sorted(res.eq or res.pnl or {})
    return {"full": full, "is": ins, "oos": oos, "r250": metrics(res, ds[-min(250, len(ds))]) if ds else None,
            "trades": _stat(tr), "tIS": _stat([t["ret"] * 100 for t in res.trades if t["in"] <= is_end]),
            "tOOS": _stat([t["ret"] * 100 for t in res.trades if t["in"] > is_end]),
            "yearly": {y: _stat([t["ret"] * 100 for t in res.trades if t["in"][:4] == y]) for y in sorted({t["in"][:4] for t in res.trades})}}


def _next(d: str) -> str:
    import datetime as dt
    return (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()


def _sh(m):
    return (m or {}).get("sharpe") or -99


def _save(part, obj):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / f"{part}.json"
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", p)


def _gate(spec, run, label):
    o = run_pipeline(spec, run, n_random=5, walk_forward=bool(spec.grid), log=lambda *a: None,
                     train_years=3 if spec.start >= "2014" else 5)
    g = o["gate"]
    print(label, g["verdict"], flush=True)
    return {"verdict": g["verdict"], "checks": [(c["name"], c["ok"], c["detail"]) for c in g["checks"]],
            "untested": o.get("untested"), "grid": o["steps"].get("grid"), "walk": (o["steps"].get("walk") or {}).get("oos"),
            "parts": o["steps"].get("parts"), "cost2": o["steps"].get("cost2")}


# ================================================================== 早盤力竭
def _bars(m, k, upto=270):
    out = []
    for j in range(upto // k):
        bs = [m[t] for t in range(j * k, j * k + k) if t in m]
        out.append([bs[0][0], max(b[1] for b in bs), min(b[2] for b in bs), bs[-1][3], sum(b[4] for b in bs), j * k + k - 1] if bs else None)
    return out


def exhaust_v(m, pc, k=5, vol="none", minrun=2, window=60):
    """線上規則（research_intraday2.exhaust）推廣到 k 分 K：前 window 分鐘內，最高比開盤高 ≥ 2%、最高 +3%～（漲停前）、
    最後一段連續創高的 k 分 K ≥ minrun 根，之後第一根收盤跌破前一根最低 → 回傳（進場分鐘＝那根收完的下一分鐘, 停損）
    vol：none 不看量；mono 創高那段量一根比一根小；r06／r08 最後一根創高量 ≤ 前面最大量 × 0.6／0.8；
         brk 跌破那根量 ≥ 創高那段平均（放量跌破）；brklo 跌破那根量 < 平均（量縮跌破）；fade 最後一根創高量 < 第一根"""
    import research_intraday2 as r2
    f = _bars(m, k)
    if not f or not f[0]:
        return None
    op = f[0][0]
    lim = r2.lim_bp(pc)
    ext = ext_i = None
    run, best = [], []
    for i in range(window // k):
        b = f[i]
        if not b:
            continue
        if ext is None or b[1] > ext:
            run = run + [i] if (ext_i is not None and ext_i == i - 1 and run) else [i]
            ext, ext_i, best = b[1], i, list(run)
            continue
        if i == 0 or not f[i - 1] or not (b[3] < f[i - 1][2]):
            continue
        if ext - op < 200 or not (300 <= ext < min(900, lim - 10)) or len(best) < minrun:
            continue
        vols = [f[j][4] for j in best]
        mv = st.mean(vols) if vols else 0
        if vol == "mono" and not all(vols[j] < vols[j - 1] for j in range(1, len(vols))):
            continue
        if vol == "r06" and not vols[-1] <= max(vols[:-1]) * 0.6:
            continue
        if vol == "r08" and not vols[-1] <= max(vols[:-1]) * 0.8:
            continue
        if vol == "brk" and not b[4] >= mv:
            continue
        if vol == "brklo" and not b[4] < mv:
            continue
        if vol == "fade" and not vols[-1] < vols[0]:
            continue
        return b[5] + 1, min(ext + 10, 750)
    return None


_EXC: dict = {}


def _ex_base():
    """候選股（和 research_scorecard.exhaust_trades 一樣）＋1 分 K"""
    if _EXC:
        return _EXC["cand"], _EXC["bars"]
    import research_crowd_short as cs
    import research_intraday as ri
    import research_scorecard as SC
    byd = defaultdict(list)
    for r in cs.rows_all():
        if r["d"] >= SC.EX_FROM and r["turn"] and r["dt"] is not None:
            byd[r["d"]].append(r)
    cand = set()
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            if (k <= 50 and r["dt"] >= 60 and 0 < r["ret"] < 9.5 and not r["black"]) or (k <= 20 and r["dt"] >= 30):
                cand.add((r["n"], r["code"]))
    _EXC.update(cand=cand, bars=ri.load_bars())
    return _EXC["cand"], _EXC["bars"]


def ex_trades(k=5, vol="none", minrun=2, last=45, win=None):
    import research_intraday2 as r2
    cand, bars = _ex_base()
    out = []
    for d, stocks in bars.items():
        for c, s in stocks.items():
            if (d, c) not in cand:
                continue
            m = s["m"]
            if not m or m[min(m)][0] >= 300:
                continue
            x = exhaust_v(m, s["pc"], k, vol, minrun)
            if not x or x[0] >= last:
                continue
            if win == "early" and x[0] > 30:
                continue
            if win == "late" and x[0] <= 30:
                continue
            r = r2.short_from(m, x[0], stop_bp=750)
            if r is not None:
                out.append({"in": d, "out": d, "ret": r[0] / 100, "hold": 0, "code": c, "stopped": r[1], "t": x[0]})
    return out


def ex_result(trades, cost_mult=1.0):
    from bt import costs
    extra = costs.cost("stock_daytrade", cost_mult) - costs.cost("stock_daytrade")
    byd = defaultdict(float)
    cnt = defaultdict(int)
    tr = []
    for t in trades:
        r = t["ret"] - extra
        tr.append({**t, "ret": r})
        byd[t["in"]] += r * 100
        cnt[t["in"]] += 1
    _, bars = _ex_base()
    days = sorted(d for d in bars if d >= "2020-03-01")
    per = sorted(v for v in cnt.values())
    cap = per[int(len(per) * 0.9)] if per else 1
    return Result(pnl={d: byd.get(d, 0.0) for d in days}, capital=100.0 * cap, trades=sorted(tr, key=lambda t: t["in"]))


def exhaust():
    import research_live_sop as L
    spec0 = L.JOBS["exhaust"][0]
    is_end = spec0.is_end
    combos = [(5, "none", 2)]   # 現行
    combos += [(5, v, 2) for v in ("mono", "r06", "r08", "brk", "brklo", "fade")]
    combos += [(k, "none", 2) for k in (1, 3, 10)] + [(k, "none", 3) for k in (1, 3, 5)]
    combos += [(3, v, 2) for v in ("mono", "r06", "brk", "brklo")]
    out = {"variants": {}}
    for k, vol, mr in combos:
        tr = ex_trades(k, vol, mr)
        res = ex_result(tr)
        key = f"k{k}_{vol}_run{mr}"
        out["variants"][key] = {**_summ(res, is_end), "cost2": metrics(ex_result(tr, 2.0)),
                                "stopRate": sum(t["stopped"] for t in tr) / max(1, len(tr)) * 100}
        print(key, len(tr), flush=True)
    # 現行規則：09:00～09:30 vs 09:30～09:45 進場（優化點 13）
    for w in ("early", "late"):
        tr = ex_trades(win=w)
        out[f"window_{w}"] = _summ(ex_result(tr), is_end)
    # 只用樣本內夏普挑 2 個變體（不含現行）→ 跑完整八步驗證（參數鄰近用同一族變體）
    ranked = sorted(((v["is"] or {}).get("sharpe") or -99, k) for k, v in out["variants"].items() if k != "k5_none_run2")
    out["pickedByIS"] = [k for _, k in ranked[::-1][:2]]
    gates = {}
    for key in ["k5_none_run2"] + out["pickedByIS"]:
        k, vol, mr = key.split("_")
        p = {"k": int(k[1:]), "vol": vol, "minrun": int(mr[3:])}
        s = copy.deepcopy(spec0)
        s.id, s.params = f"exhaust_{key}", p
        s.grid = {"k": sorted({3, 5, p["k"]}), "minrun": [2, 3]}

        def run(params, cost_mult=1.0, seed=None, _p=p):
            if seed is not None:
                raise NotImplementedError("要 1 分 K 的隨機進場，還沒做")
            q = {**_p, **params}
            return ex_result(ex_trades(q["k"], q["vol"], q["minrun"]), cost_mult)
        gates[key] = _gate(s, run, key)
    out["gates"] = gates
    _save("exhaust", out)


# ================================================================== 創新高動能
_NH: dict = {}


def nh_trades(L_: int, hold_max: int = 20):
    """research_scorecard.newhigh_trades 一樣的規則，只把「前 250 天最高」換成前 L_ 天；路徑存到第 hold_max 天（不扣成本）"""
    if L_ in _NH:
        return _NH[L_]
    import research_new_high as nh
    import research_scorecard as SC
    px_, _ = nh.load()
    sec = nh.sector_map()
    feats, top = nh.build(px_)
    mkt = nh.twii()
    rev = {}
    try:
        rev.update(json.loads((DATA / "research" / "revenue_hist.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for fp in sorted((DATA / "fund" / "revenue").glob("20*.json")):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        rev[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
    months = sorted(rev)

    def accel(c, day):
        y, m = int(day[:4]), int(day[5:7])
        last = (y, m - 1) if int(day[8:10]) > 10 else (y, m - 2)
        while last[1] < 1:
            last = (last[0] - 1, last[1] + 12)
        lm = f"{last[0]}-{last[1]:02d}"
        ks = [k for k in months if k <= lm][-4:]
        if not ks or ks[-1] != lm:
            return None
        ser = [rev[k].get(c) for k in ks]
        yo = [(x[0] / x[1] - 1) * 100 if x and x[0] is not None and x[1] else None for x in ser]
        if yo[-1] is None:
            return None
        prev = [x for x in yo[:-1] if x is not None]
        return yo[-1] - st.mean(prev) if prev else None

    peers = defaultdict(list)
    for c, f in feats.items():
        s_ = sec.get(c)
        if s_:
            for i in range(250, len(f["d"])):
                if c in top.get(f["d"][i], ()):
                    peers[(f["d"][i], s_)].append((f["c"][i] / f["c"][i - 20] - 1, c))
    legs, seen = [], set()
    for c, f in feats.items():
        d, o, cl, v = f["d"], f["o"], f["c"], f["v"]
        for i in range(250, len(d) - 2):
            if d[i] < SC.FROM or i in f["bad"] or c not in top.get(d[i], ()) or not mkt.get(d[i]):
                continue
            prior = max(cl[i - L_:i])
            if cl[i] <= prior or cl[i] <= nh.ma(cl, i, 120):
                continue
            av20 = nh.ma(v, i - 1, 20)
            if not ((cl[i] / cl[i - 1] - 1) * 100 >= 4 and av20 and v[i] >= 2 * av20):
                continue
            ps = peers.get((d[i], sec.get(c)))
            if not ps or max(ps)[1] != c:
                continue
            for k in (1, 2, 3):
                b = i + k
                if b + hold_max >= len(cl) or b in f["bad"] or cl[b] < prior:
                    break
                m5 = nh.ma(cl, b, 5)
                if (cl[b] <= o[b] or abs(cl[b] / o[b] - 1) <= 0.003) and m5 and cl[b] > m5:
                    if (c, b) in seen:
                        break
                    seen.add((c, b))
                    a = accel(c, d[b])
                    if a is not None and a < -3.1:
                        break
                    E = o[b + 1]
                    raw = [(d[j], (cl[j] / E - 1) * 100) for j in range(b + 1, b + 1 + hold_max)]
                    legs.append({"code": c, "side": 1, "cost": 0.47, "lead": 0, "raw": raw})
                    break
    _NH[L_] = legs
    return legs


def newhigh():
    import research_live_sop as L
    spec0 = L.JOBS["newHigh"][0]
    out = {"variants": {}}
    for L_ in (60, 120, 250):
        name = f"nhL{L_}"
        L._SW[name] = (nh_trades(L_), None)
        run = L.sw_run(name)
        for h in (5, 11, 20):
            res = run({"hold": h})
            out["variants"][f"L{L_}_hold{h}"] = _summ(res, spec0.is_end)
            print(name, h, len(res.trades), flush=True)
    # 重疊：60／120 天新高的訊號裡，有多少本來就是 250 天新高
    base = {(x["code"], x["raw"][0][0]) for x in nh_trades(250)}
    out["overlapWith250"] = {L_: sum((x["code"], x["raw"][0][0]) in base for x in nh_trades(L_)) / max(1, len(nh_trades(L_))) * 100 for L_ in (60, 120)}
    ranked = sorted(((v["is"] or {}).get("sharpe") or -99, k) for k, v in out["variants"].items() if k != "L250_hold11")
    out["pickedByIS"] = [k for _, k in ranked[::-1][:2]]
    gates = {}
    for key in ["L250_hold11"] + out["pickedByIS"]:
        L_, h = int(key.split("_")[0][1:]), int(key.split("hold")[1])
        s = copy.deepcopy(spec0)
        s.id, s.params, s.grid = f"newhigh_{key}", {"hold": h}, {"hold": sorted({5, 11, 20, h})}
        gates[key] = _gate(s, L.sw_run(f"nhL{L_}"), key)
    out["gates"] = gates
    _save("newhigh", out)


# ================================================================== 族群點火
_TH: dict = {}


def _theme_frames():
    """每個族群的等權指數、全市場等權指數、點火日（和 research_scorecard.theme_trades 同一套規則）"""
    if _TH:
        return _TH
    import numpy as np
    import research_scorecard as SC
    import research_theme_start as ts
    import theme_groups as tg
    tw = SC._twii()
    days = [d for d in sorted(tw) if d >= "2011-06"]
    G = tg.groups()
    px_ = ts.load_px(sorted({c for cs in G.values() for c in cs}))
    T = ts.group_frame(sorted(px_), px_, days, {})["idx"]
    idx, ign = {}, defaultdict(list)
    for g, cs in G.items():
        fr = ts.group_frame(cs, px_, days, {})
        if not fr:
            continue
        x, tv = fr["idx"], fr["tv"]
        idx[g] = np.asarray(x, dtype=float)
        rs = x / T
        last = -999
        for i in range(260, len(days) - 1):
            if days[i] < SC.FROM:
                continue
            if not (rs[i] >= rs[i - 250:i].max()):
                continue
            if i - last <= 120 or any(rs[k] >= rs[k - 250:k].max() for k in range(max(260, i - 120), i)):
                continue
            last = i
            vol = tv[i - 19:i + 1].mean() / tv[i - 119:i + 1].mean() if tv[i - 119:i + 1].mean() else np.nan
            if vol >= 1.5 or fr["ab50"][i] >= 0.8:
                ign[g].append(i)
    _TH.update(days=days, T=np.asarray(T, dtype=float), idx=idx, ign=ign)
    return _TH


def theme_rot(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    """輪動版：每 R 天（收盤）在「近 life 天內點火過」的族群裡，挑近 W 天相對大盤最強的 N 個，隔天收盤換過去（決策延遲 1 天）；
    等權、複利；換掉的那一格扣來回成本 0.47%（bt.costs stock_swing）；seed：改從所有族群隨機挑 N 個（隨機對照）"""
    from bt import costs
    F = _theme_frames()
    days, T, idx, ign = F["days"], F["T"], F["idx"], F["ign"]
    N, R, W, life = params["N"], params["R"], params["W"], params.get("life", 120)
    cst = costs.cost("stock_swing", cost_mult)
    rnd = random.Random(seed) if seed is not None else None
    sig_at = defaultdict(list)
    for g, xs in ign.items():
        for i in xs:
            sig_at[i].append(g)
    t0 = next(i for i, d in enumerate(days) if d >= "2012-01-01")
    hold: dict = {}            # 族群 → 進場 index
    nav, eq, trades, expo = 1.0, {}, [], {}
    pend = None
    active: dict = {}          # 族群 → 點火 index（還在 life 天內）
    for t in range(t0, len(days)):
        # 1 今天的報酬（昨天收盤的持股）
        if hold:
            r = st.mean(idx[g][t] / idx[g][t - 1] - 1 for g in hold)
            nav *= 1 + r
        # 2 昨天決定的換股，今天收盤執行
        if pend is not None:
            new = set(pend)
            out_ = [g for g in hold if g not in new]
            in_ = [g for g in new if g not in hold]
            for g in out_:
                trades.append({"in": days[hold[g]], "out": days[t], "ret": idx[g][t] / idx[g][hold[g]] - 1 - cst, "hold": t - hold[g], "code": g})
                del hold[g]
            for g in in_:
                hold[g] = t
            if out_ or in_:
                nav *= 1 - cst / 2 * (len(out_) + len(in_)) / max(N, 1)
            pend = None
        eq[days[t]] = nav
        expo[days[t]] = min(1.0, len(hold) / N)
        # 3 收盤後：更新點火名單，換股日決定明天要抱誰
        for g in sig_at.get(t, []):
            active[g] = t
        for g in [g for g, s in active.items() if t - s >= life]:
            del active[g]
        if (t - t0) % R == 0 and t + 1 < len(days) and t >= W:
            pool = list(active) if rnd is None else list(idx)
            if rnd is not None:
                pick = rnd.sample(pool, min(N, len(active), len(pool)))
            else:
                sc = sorted(((idx[g][t] / idx[g][t - W]) / (T[t] / T[t - W]), g) for g in pool)
                pick = [g for _, g in sc[::-1][:N]]
            if set(pick) != set(hold):
                pend = pick
    for g, s in hold.items():
        trades.append({"in": days[s], "out": days[-1], "ret": idx[g][-1] / idx[g][s] - 1, "hold": len(days) - 1 - s, "code": g, "open": True})
    return Result(eq=eq, trades=sorted(trades, key=lambda x: x["in"]), expo=expo)


def theme():
    import research_live_sop as L
    spec0, run0, _ = L.JOBS["theme"]
    out = {"hold": {}, "rot": {}}
    for h in (20, 40, 60, 90, 120):
        out["hold"][h] = _summ(run0({"hold": h}), spec0.is_end)
        print("hold", h, flush=True)
    for N in (3, 5, 10):
        for R in (5, 20):
            for W in (20, 60):
                key = f"N{N}_R{R}_W{W}"
                out["rot"][key] = _summ(theme_rot({"N": N, "R": R, "W": W}), spec0.is_end)
                print(key, flush=True)
    ranked = sorted(((v["is"] or {}).get("sharpe") or -99, k) for k, v in out["rot"].items())
    out["pickedByIS"] = [k for _, k in ranked[::-1][:2]]
    gates = {}
    for key in out["pickedByIS"]:
        N, R, W = (int(x[1:]) for x in key.split("_"))
        s = copy.deepcopy(spec0)
        s.id, s.kind = f"theme_rot_{key}", "rotation"
        s.params, s.grid = {"N": N, "R": R, "W": W}, {"N": [3, 5, 10], "R": [5, 20], "W": [20, 60]}
        gates[key] = _gate(s, theme_rot, key)
    out["gates"] = gates
    _save("theme", out)


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    {"exhaust": exhaust, "newhigh": newhigh, "theme": theme}[part]()
