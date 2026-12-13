#!/usr/bin/env python3
"""
第七輪研究（2026-12-13）：SOP 優化點裡「未測」、現有資料能測的項目（批次二）
  buyback    庫藏股：預定買回張數佔股本大／小、價格上限 ÷ 公告日收盤、大盤季線下才做、公告後第 3 天才買
  exday      除息日當沖空：除息後第 2、3 天繼續當沖空
  overlap    高當沖比 × 85g：同一天同一檔重疊多少、重疊的那幾筆表現、重疊只做一次
  momo       動能輪動（含現行 40% 波動控制）：排除前一天融資買進佔成交 ≥ 15%
  luchase    貼近漲停才追：加權在季線上才做
  exhaust    早盤力竭：5 分 K 和 10 分 K 都出現訊號（雙確認）vs 只有 5 分 K
  themerot3  族群輪動版：每個族群改買「當下最強 3 檔」，而不是族群等權
和現行規則用同一套逐筆交易與 strat_metrics 口徑；結果寫 data/research/round7/<part>.json
用法：python scripts/research_round7.py buyback|exday|overlap|momo|luchase|exhaust|themerot3
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result  # noqa: E402
from bt.validate import metrics  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTDIR = DATA / "research" / "round7"


def _stat(xs):
    if not xs:
        return {"n": 0, "avg": None, "win": None}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100}


def _next(d):
    import datetime as dt
    return (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()


def _summ(res: Result, is_end: str) -> dict:
    ds = sorted(res.eq or res.pnl or {})
    return {"full": metrics(res), "is": metrics(res, None, is_end), "oos": metrics(res, _next(is_end), None),
            "r250": metrics(res, ds[-min(250, len(ds))]) if ds else None,
            "trades": _stat([t["ret"] * 100 for t in res.trades]),
            "tIS": _stat([t["ret"] * 100 for t in res.trades if t["in"] <= is_end]),
            "tOOS": _stat([t["ret"] * 100 for t in res.trades if t["in"] > is_end])}


def _save(part, obj):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / f"{part}.json"
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", p)


def _daily(trades: list[dict], days: list[str], unit: float = 100.0) -> Result:
    """當沖／隔日沖逐筆 → 固定每筆 1 單位的每日損益（ret 是小數）；本金＝每天筆數 p90"""
    pnl, cnt = defaultdict(float), defaultdict(int)
    for t in trades:
        pnl[t["out"]] += t["ret"] * unit
        cnt[t["in"]] += 1
    if not trades:
        return Result(pnl={}, capital=unit, trades=[])
    first = min(t["in"] for t in trades)
    per = sorted(cnt.values())
    cap = per[int(len(per) * 0.9)] if per else 1
    return Result(pnl={d: pnl.get(d, 0.0) for d in days if d >= first}, capital=unit * cap, trades=sorted(trades, key=lambda t: t["in"]))


# ================================================================== 庫藏股
def buyback():
    import numpy as np
    import research_newstrat_lib as N
    import research_sw_buyback as B
    G, F = N.G, N.feats()
    days, ci = G["days"], {c: i for i, c in enumerate(G["codes"])}
    rows = json.loads((DATA / "fund" / "buyback.json").read_text(encoding="utf-8"))
    try:
        sh = json.loads((DATA / "strategy" / "shares.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sh = {}
    base = B.signal()
    ratio = np.full(G["C"].shape, np.nan)     # 預定買回股數 ÷ 股本（股本用現在的，有偏差）
    capx = np.full(G["C"].shape, np.nan)      # 價格上限 ÷ 公告日收盤
    for x in rows:
        try:
            y, m, d = x[3].split("/")
            ad = f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"
        except (ValueError, AttributeError, IndexError):
            continue
        j = ci.get(x[0])
        t = next((k for k, dd in enumerate(days) if dd >= ad), None)
        if j is None or t is None:
            continue
        s = (sh.get("shares") or {}).get(x[0]) if isinstance(sh, dict) else None
        if x[5] and s:
            ratio[t, j] = float(x[5]) / float(s)
        if x[7] and G["C"][t, j] > 0:
            capx[t, j] = float(x[7]) / G["C"][t, j]
    sc = np.nan_to_num(-F["r20"])
    IS = B.SPEC.is_end

    def go(sig):
        return _summ(N.sw_sim(sig, sc, H=10, N=10, start=B.SPEC.start), IS)
    v = {"現行": go(base)}
    rv = ratio[base & np.isfinite(ratio)]
    if len(rv):
        med = float(np.median(rv))
        v[f"買回佔股本 ≥ 中位數（{med:.2%}）"] = go(base & (ratio >= med))
        v[f"買回佔股本 < 中位數（{med:.2%}）"] = go(base & (ratio < med))
    cv = capx[base & np.isfinite(capx)]
    if len(cv):
        med2 = float(np.median(cv))
        v[f"價格上限 ÷ 現價 ≥ 中位數（{med2:.2f} 倍）"] = go(base & (capx >= med2))
        v[f"價格上限 ÷ 現價 < 中位數（{med2:.2f} 倍）"] = go(base & (capx < med2))
    tw, ma60 = G["TW"], F["tw_ma60"]
    v["加權在季線下才做"] = go(base & (tw < ma60)[:, None])
    v["加權在季線上才做"] = go(base & (tw >= ma60)[:, None])
    late = np.zeros_like(base)
    late[2:] = base[:-2]
    v["公告後第 3 天收盤才決定（晚 2 天買）"] = go(late & N.liquid(False))
    _save("buyback", {"isEnd": IS, "variants": v, "note": "股本用現在的（有偏差）；公司過去執行率、董監增持、公告時間：沒有資料，未測"})


# ================================================================== 除息日當沖空
def exday():
    import numpy as np
    import research_dt_exday as X
    import research_newstrat_lib as N
    p = X.SPEC.params
    sig, sc = X.signal(p)
    IS = X.SPEC.is_end
    v = {"現行（除息日）": _summ(X.run(p), IS)}
    for k in (1, 2):
        s2 = np.zeros_like(sig)
        s2[k:] = sig[:-k]
        sc2 = np.zeros_like(sc)
        sc2[k:] = sc[:-k]
        v[f"除息後第 {k + 1} 天"] = _summ(N.dt_sim(s2 & N.liquid(True), sc2, "short", stop=("prev", 0.075), top=p["top"], start=X.SPEC.start), IS)
    _save("exday", {"isEnd": IS, "variants": v})


# ================================================================== 高當沖比 × 85g
def overlap():
    import research_live_sop as L
    import research_scorecard as SC
    out = {}
    tr = {}
    for k in ("g85", "dtFade"):
        spec, run, _ = L.JOBS[k]
        tr[k] = run(spec.params).trades
    a = {(t["in"], t["code"]) for t in tr["g85"]}
    both = [t for t in tr["dtFade"] if (t["in"], t["code"]) in a]
    only = [t for t in tr["dtFade"] if (t["in"], t["code"]) not in a]
    days = SC.all_days()
    out["dtFade 全部"] = _summ(_daily(tr["dtFade"], days), "2020-06-30")
    out["dtFade 和 85g 重疊的"] = {"trades": _stat([t["ret"] * 100 for t in both]), "share": len(both) / max(1, len(tr["dtFade"])) * 100}
    out["dtFade 扣掉和 85g 重疊的"] = _summ(_daily(only, days), "2020-06-30")
    comb = {(t["in"], t["code"]): t for t in tr["g85"] + tr["dtFade"]}
    out["85g＋dtFade 合併、重疊只做一次"] = _summ(_daily(list(comb.values()), days), "2019-12-31")
    out["85g＋dtFade 合併、重疊做兩次"] = _summ(_daily(tr["g85"] + tr["dtFade"], days), "2019-12-31")
    _save("overlap", out)


# ================================================================== 動能輪動（含 40% 波動控制）
def momo():
    import gzip

    import numpy as np
    import research_momo_rotation as R
    import research_momo_sop as MS
    MS._prep()
    G = R.G
    base = {**MS.SPEC.params, "vol": 0.4}
    IS = MS.SPEC.is_end
    out = {"現行（40% 波動控制）": _summ(MS.run(base), IS)}
    di, ci = {d: i for i, d in enumerate(G["days"])}, {c: j for j, c in enumerate(G["codes"])}
    buy = np.full(G["C"].shape, np.nan, dtype=np.float32)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        z = json.load(gzip.open(DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, vv in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, vv):
                if t is not None and x and x[1] is not None:
                    buy[t, j] = x[1]
    with np.errstate(invalid="ignore", divide="ignore"):
        mb = buy * 1000 / (G["V"] / G["raw"])
    orig = R.ranked
    for th in (0.10, 0.15, 0.20):
        R.ranked = lambda cfg, t, rnd=None, _th=th: [s for s in orig(cfg, t, rnd) if not (mb[t, s] >= _th)]
        out[f"排除融資買進佔成交 ≥ {th:.0%}（40% 波動控制）"] = _summ(MS.run(base), IS)
        print(th, flush=True)
    R.ranked = orig
    _save("momo", out)


# ================================================================== 貼近漲停才追：大盤濾網
def luchase():
    import research_newstrat_lib as N
    import research_sw_luchase_near as LC
    G, F = N.G, N.feats()
    res = LC.run(LC.SPEC.params)
    di = G["di"]
    bull = {d: G["TW"][i] >= F["tw_ma60"][i] for d, i in di.items()}
    IS = LC.SPEC.is_end

    def rebuild(trs):
        pnl, cnt = defaultdict(float), defaultdict(int)
        for t in trs:
            pnl[t["out"]] += t["ret"]
            cnt[t["in"]] += 1
        days = sorted(res.pnl)
        cap = float(sorted(cnt.values())[int(len(cnt) * 0.9)]) if cnt else 1.0
        return Result(pnl={d: pnl.get(d, 0.0) for d in days}, capital=max(1.0, cap), trades=trs)
    out = {"現行": _summ(res, IS),
           "加權在季線上才做": _summ(rebuild([t for t in res.trades if bull.get(t["in"])]), IS),
           "加權在季線下（對照）": _summ(rebuild([t for t in res.trades if not bull.get(t["in"])]), IS)}
    _save("luchase", out)


# ================================================================== 早盤力竭雙確認
def exhaust():
    import research_live_sop as L
    import research_round5 as R5
    is_end = L.JOBS["exhaust"][0].is_end
    t5 = R5.ex_trades(5)
    t10 = {(t["in"], t["code"]) for t in R5.ex_trades(10)}
    t3 = {(t["in"], t["code"]) for t in R5.ex_trades(3)}
    out = {"5 分 K（現行）": _summ(R5.ex_result(t5), is_end),
           "5 分 K 而且 10 分 K 也有訊號": _summ(R5.ex_result([t for t in t5 if (t["in"], t["code"]) in t10]), is_end),
           "5 分 K、10 分 K 沒有訊號": _summ(R5.ex_result([t for t in t5 if (t["in"], t["code"]) not in t10]), is_end),
           "5 分 K 而且 3 分 K 也有訊號": _summ(R5.ex_result([t for t in t5 if (t["in"], t["code"]) in t3]), is_end),
           "5 分 K、3 分 K 沒有訊號": _summ(R5.ex_result([t for t in t5 if (t["in"], t["code"]) not in t3]), is_end)}
    _save("exhaust", out)


# ================================================================== 族群輪動＋族群內最強 3 檔
def themerot3():
    import random

    import research_live_sop as L
    import research_round5 as R5
    import research_theme_start as ts
    import theme_groups as tg
    from bt import costs
    Fm = R5._theme_frames()
    days, T, idx, ign = Fm["days"], Fm["T"], Fm["idx"], Fm["ign"]
    G = tg.groups()
    px_ = ts.load_px(sorted({c for cs in G.values() for c in cs}))
    is_end = L.JOBS["theme"][0].is_end

    def basket(g, t):
        """族群 g 在第 t 天收盤，近 60 天漲最多的 3 檔"""
        sc = []
        for c in G.get(g, []):
            s = px_.get(c)
            if s and days[t] in s and days[t - 60] in s:
                sc.append((s[days[t]][0] / s[days[t - 60]][0] - 1, c))
        return [c for _, c in sorted(sc)[::-1][:3]]

    def run(params, cost_mult=1.0, seed=None):
        N, R, W, life = params["N"], params["R"], params["W"], 120
        cst = costs.cost("stock_swing", cost_mult)
        rnd = random.Random(seed) if seed is not None else None
        sig_at = defaultdict(list)
        for g, xs in ign.items():
            for i in xs:
                sig_at[i].append(g)
        t0 = next(i for i, d in enumerate(days) if d >= "2012-01-01")
        hold, active = {}, {}          # 族群 → (進場 t, [股票])
        nav, eq, trades, pend = 1.0, {}, [], None
        for t in range(t0, len(days)):
            if hold:
                rs = []
                for g, (s, cs_) in hold.items():
                    xs = [px_[c][days[t]][0] / px_[c][days[t - 1]][0] - 1 for c in cs_ if days[t] in px_[c] and days[t - 1] in px_[c]]
                    rs.append(st.mean(xs) if xs else 0.0)
                nav *= 1 + st.mean(rs)
            if pend is not None:
                new = set(pend)
                out_ = [g for g in hold if g not in new]
                in_ = [g for g in new if g not in hold]
                for g in out_:
                    s, cs_ = hold.pop(g)
                    xs = [px_[c][days[t]][0] / px_[c][days[s]][0] for c in cs_ if days[t] in px_[c] and days[s] in px_[c]]
                    trades.append({"in": days[s], "out": days[t], "ret": (st.mean(xs) - 1 if xs else 0) - cst, "hold": t - s, "code": g})
                for g in in_:
                    b = basket(g, t)
                    if b:
                        hold[g] = (t, b)
                if out_ or in_:
                    nav *= 1 - cst / 2 * (len(out_) + len(in_)) / N
                pend = None
            eq[days[t]] = nav
            for g in sig_at.get(t, []):
                active[g] = t
            for g in [g for g, s in active.items() if t - s >= life]:
                del active[g]
            if (t - t0) % R == 0 and t + 1 < len(days) and t >= W:
                pool = list(active)
                if rnd is not None:
                    pick = rnd.sample(list(idx), min(N, len(pool), len(idx)))
                else:
                    sc = sorted(((idx[g][t] / idx[g][t - W]) / (T[t] / T[t - W]), g) for g in pool)
                    pick = [g for _, g in sc[::-1][:N]]
                if set(pick) != set(hold):
                    pend = pick
        return Result(eq=eq, trades=sorted(trades, key=lambda x: x["in"]))
    out = {}
    for N in (3, 5):
        out[f"N{N}_R5_W20 族群等權（第五輪）"] = _summ(R5.theme_rot({"N": N, "R": 5, "W": 20}), is_end)
        out[f"N{N}_R5_W20 族群內最強 3 檔"] = _summ(run({"N": N, "R": 5, "W": 20}), is_end)
        print(N, flush=True)
    _save("themerot3", out)


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    {"buyback": buyback, "exday": exday, "overlap": overlap, "momo": momo, "luchase": luchase, "exhaust": exhaust,
     "themerot3": themerot3}[part]()
