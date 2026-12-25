#!/usr/bin/env python3
"""
首頁「交易推薦」的驗證（2026-12-25 使用者要求）：照排序取前 5 檔，過去有沒有比較好

跑之前寫死（2026-12-25）：
  dt：候選＝前一晚名單（股性黑K、弱勢股急漲各前 20 檔；漲停隔日黑K、85g、空族群弱勢、高當沖比全部），散戶擁擠力竭盤中才知道、不進排序
      每年用「那年以前」的資料算每格（策略 × 波動）的收黑機率、賺賠比、夏普，等權排名取前 5（使用者指定的三個條件，不另外挑權重）
      隔天條件沒過的那格空著、不遞補；09:05 放空、收盤補、停損昨收 +7.5%、成本 0.23%；沒有 1 分 K 的用開盤價口徑代替
      測試期 2023 起（漲停分點 2022 才有）；對照＝同一批候選隨機抽 5 檔 200 次、全部候選等權
  groups：族群＝theme_groups.main_groups（每檔只歸一個主要業務，2026-12-25 改；現在的成分，有後見偏差）；收盤後排名 → 隔天收盤買 → 第 20 天之後的開盤賣（使用者的「收盤買、早盤賣」）
      樣本內 ≤ 2019 挑方法、2020 起只驗證；對照＝同股池隨機 5 檔、同一個選股因子但不看族群
  tx：加權在 20／60／200 日均線全部之上＝向上、全部之下＝向下，其他不明；看之後 1／5／20 天
用法：python scripts/research_trade_picks.py dt（本機，要 overlap_signals.json.gz）｜groups（Actions，要 yahoo_adj）｜tx
輸出：data/research/trade_picks/{stats,dt,groups,tx}.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trade_picks as TP  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "research" / "trade_picks"
K, COST, N5 = "ABLGWF", 0.0023, 5
USE = "".join(TP.RANK)      # 進排序的策略：弱勢股急漲研究判定不建議 → 只當標籤，不單獨進前 5（營運提醒後改；第一版六個都放，夏普 2.12，結果在 opt 5）


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    o = o.item() if hasattr(o, "item") else o
    return None if isinstance(o, float) and not np.isfinite(o) else o


def dump(name, o):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(clean(o), ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")


def met(x, days):
    """每日損益（佔本金，不複利）"""
    x = np.asarray(x, float)
    e = np.r_[0, x.cumsum()]
    dd = e - np.maximum.accumulate(e)
    run_ = mx = 0
    for v in dd:
        run_ = run_ + 1 if v < -1e-12 else 0
        mx = max(mx, run_)
    y = pd.Series(x, index=[d[:4] for d in days]).groupby(level=0).sum() * 100
    return {"sharpe": x.mean() / x.std(ddof=1) * 245 ** .5 if x.std() else 0.0, "ann": x.mean() * 24500, "mdd": dd.min() * 100, "mddDays": int(mx), "years": y.round(2).to_dict()}


# ------------------------------------------------------------------ 黑K 五檔
def dt_load():
    import gzip

    import research_blackk_overlap as O
    X, D, B = O.load()
    i = X["cols"].index("r20")      # O.load 會把 r20（20 日漲幅）蓋成 09:20 放空報酬 → 從原始列拿回來，不然會偷看到當天
    raw = {(r[0], r[1]): r[i] for r in json.loads(gzip.decompress(O.SIG.read_bytes()))["rows"]}
    D["m20"] = pd.to_numeric(pd.Series([raw.get(k) for k in zip(D.d, D.c)], index=D.index))
    for k in K:
        D["s" + k] = (D[k] >= (2 if k in "AB" else 1)).astype(int)
    P = D[D[["s" + k for k in K]].sum(axis=1) > 0].copy()
    P["fin"] = ((P[["A", "B"]].max(axis=1) >= 3) | (P[list("LGWF")].max(axis=1) >= 4)) & P.ok
    P["g"] = P.r5.where(P.r5.notna(), P.R).where(P.fin)
    P["net"], P["netO"], P["net5"] = P.g - COST, (P.R - COST).where(P.fin), (P.r5 - COST).where(P.fin)
    P["bk"] = (P.C < P.O).astype(float)
    P["strats"] = ["".join(k for k in K if r["s" + k]) for r in P.to_dict("records")]
    P["q"] = [TP.vq(v) for v in P.vol]
    P["Y"] = P.d.str[:4].astype(int)
    P["rnd"] = np.random.default_rng(0).random(len(P))
    return P.sort_values(["d", "c"]).reset_index(drop=True), B, O


def dt_stats(T, shrink=TP.SHRINK):
    """每格的原始值（顯示用）＋往回收縮的值 s_*（排序用）"""
    def raw(g):
        r = g.net.dropna()
        w, l = r[r > 0], r[r < 0]
        return {"n": len(g), "nTrade": len(r), "bk": g.bk.mean() * 100 if len(g) else None, "win": (r > 0).mean() * 100 if len(r) else None, "ev": r.mean() * 100 if len(r) else None,
                "pay": w.mean() / -l.mean() if len(w) and len(l) else None, "shp": r.mean() / r.std() * 245 ** .5 if len(r) > 5 else None}

    def shr(x, base):
        return {"s_" + m: base["s_" + m] if x[m] is None else ((x["n"] if m == "bk" else x["nTrade"]) * x[m] + shrink * base["s_" + m]) / ((x["n"] if m == "bk" else x["nTrade"]) + shrink)
                for m in ("bk", "pay", "shp", "ev")}
    a = raw(T)
    out = {"all": a | {"s_" + m: a[m] for m in ("bk", "pay", "shp", "ev")}}
    for k in K:
        g = T[T["s" + k] == 1]
        x = raw(g)
        out[k] = x | shr(x, out["all"])
        for q in range(3):
            y = raw(g[g.q == q])
            out[f"{k}|{q}"] = y | shr(y, out[k])
    return out


def dt_score(P, metrics=TP.METRICS, shrink=TP.SHRINK, years=range(2023, 2027), use=USE, usevol=True, tie="mean"):
    """滾動：每年只用之前的資料算分數 → 加 s1（分數）、s2（同分用）、b（用哪一格）"""
    S = []
    for y in years:
        q = P[P.Y == y].copy()
        st = dt_stats(P[P.Y < y], shrink)
        if not usevol:
            for k in K:
                for v in range(3):
                    st[f"{k}|{v}"] = st[k]
        sc = TP.bucket_scores({k: v for k, v in st.items() if k[0] in use or k == "all"}, metrics)
        r = [TP.pick_bucket([k for k in s if k in use], v, sc) if any(k in use for k in s) else (-1, -1, None) for s, v in zip(q.strats, q.q)]
        q["s1"], q["s2"], q["b"] = [x[0] for x in r], [x[1] for x in r], [x[2] for x in r]
        q = q[q.s1 >= 0].copy()
        for m in ("bk", "pay", "shp", "ev"):
            q["p_" + m] = [st[x][m] for x in q.b]
        S.append(q)
    return pd.concat(S)


TIE = {"mean": ["s2", "rnd"], "rnd": ["rnd"], "vol": ["vol", "rnd"], "val": ["val", "rnd"], "rT": ["rT", "rnd"], "m20": ["m20", "rnd"]}


def top(Q, n=N5, tie="mean", cap=None, by="s1"):
    o = [by] + TIE[tie]
    t = Q.sort_values(["d"] + o, ascending=[True] + [False] * len(o))
    if cap:                                  # 同一格最多 cap 檔
        t = t[t.groupby(["d", "b"]).cumcount() < cap]
    return t.groupby("d").head(n)


def dt_met(t, days, n=N5, col="net"):
    r = t[col].dropna()
    x = (t.groupby("d")[col].sum() / n).reindex(days, fill_value=0.0).to_numpy()
    return met(x, days) | {"n": len(r), "perday": len(r) / len(days), "avg": r.mean() * 100, "win": (r > 0).mean() * 100, "bk": t.bk.mean() * 100, "pay": r[r > 0].mean() / -r[r < 0].mean(),
                           "avgO": t.netO.mean() * 100, "avg5": t.net5.mean() * 100, "n5": int(t.net5.notna().sum())}, x


def dt():
    P, B, O = dt_load()
    Q = dt_score(P)
    days = sorted(Q.d.unique())
    out = {"period": [days[0], days[-1], len(days)], "poolPerDay": len(Q) / len(days), "fill": float(P.net5[P.fin].notna().mean())}
    base = (Q.groupby("d").net.mean()).reindex(days).fillna(0).to_numpy()
    r = Q.net.dropna()
    out["pool"] = met(base, days) | {"n": len(r), "avg": r.mean() * 100, "win": (r > 0).mean() * 100, "bk": Q.bk.mean() * 100, "pay": r[r > 0].mean() / -r[r < 0].mean()}
    rng, R = np.random.default_rng(1), []
    for _ in range(200):
        m, _x = dt_met(top(Q.assign(rr=rng.random(len(Q))), by="rr"), days)
        R.append([m["sharpe"], m["avg"], m["bk"], m["pay"], m["mdd"]])
    R = np.array(R)
    out["random"] = {k: [float(R[:, i].mean()), float(np.quantile(R[:, i], .05)), float(np.quantile(R[:, i], .95)), float(R[:, i].max())] for i, k in enumerate(("sharpe", "avg", "bk", "pay", "mdd"))}
    t0 = top(Q)
    m0, x0 = dt_met(t0, days)
    d = x0 - base
    out["main"] = m0 | {"tVsPool": d.mean() / d.std() * len(d) ** .5, "mix": t0.strats.value_counts().head(12).to_dict(), "bmix": t0.b.value_counts().head(12).to_dict()}
    out["rank"] = {i + 1: dt_met(g, days, 1)[0] for i, g in t0.assign(k=t0.groupby("d").cumcount()).groupby("k")}
    out["calib"] = [[float(a.p_bk.mean()), float(a.bk.mean() * 100), len(a)] for _, a in Q.groupby(pd.qcut(Q.p_bk, 5, duplicates="drop"), observed=True)]
    half = {n: dt_met(t0[(t0.d >= a) & (t0.d <= z)], [d for d in days if a <= d <= z])[0] for n, a, z in (("2023-24", "2023", "2024-12-31"), ("2025+", "2025", "2099"))}
    out["halves"] = half
    v = {}
    add = lambda n, t, nn=N5, col="net": v.__setitem__(n, dt_met(t, days, nn, col)[0])  # noqa: E731
    # 1 檔數 2 指標 3 收縮 4 波動分組 5 去掉弱勢股急漲／其他 6 同分 7 同格上限 8 進場 9 停損 10 出場＋大盤＋滑價＋家數
    for n in (1, 3, 8, 10):
        add(f"1 檔數：前 {n} 檔", top(Q, n), n)
    for ms, l in ((("bk",), "只看收黑機率"), (("pay",), "只看賺賠比"), (("shp",), "只看夏普"), (("ev",), "只看每筆期望值")):
        add(f"2 指標：{l}", top(dt_score(P, ms)))
    for s in (0, 100, 1000):
        add(f"3 小樣本拉回：等效 {s} 筆", top(dt_score(P, shrink=s)))
    add("4 不分波動", top(dt_score(P, usevol=False)))
    add("5 加回弱勢股急漲", top(dt_score(P, use=K)))
    for k in USE:
        add(f"5 拿掉{TP.DT[k]}", top(dt_score(P, use=USE.replace(k, ""))))
    for z, l in (("rnd", "隨機"), ("vol", "波動大的先"), ("val", "成交金額大的先"), ("rT", "前一天漲多的先"), ("m20", "20 日漲多的先")):
        add(f"6 同分：{l}", top(Q, tie=z))
    for c in (1, 2, 3):
        add(f"7 同一格最多 {c} 檔", top(Q, cap=c))
    rows = t0[t0.fin].to_dict("records")

    def var(l, sl=0.0, **kw):                # 只有 1 分 K 的那些；對照＝「09:05 有 1 分 K 的」
        y = []
        for z in rows:
            a = B.get(z["d"] + "|" + z["c"])
            g = None if a is None else O.short_at(z, a, **({"m": 5} | kw))
            y.append(np.nan if g is None else g - COST - sl)
        add(l, t0[t0.fin].assign(y=y), col="y")
    var("8 進場：09:05（只算有 1 分 K 的，下面都跟這列比）")
    for m in (1, 10, 20, 30, 60):
        var(f"8 進場：09:{m:02d}" if m < 60 else "8 進場：10:00", m=m)
    for s in (.03, .05):
        var(f"9 停損：進場價 +{s:.0%}", entry_stop=s)
    var("9 不停損", stop=9.0)
    for z, l in ((180, "12:00"), (240, "13:00")):
        var(f"10 出場：{l}", exit_m=z)
    for s in (.001, .002, .003):
        var(f"滑價多付 {s:.1%}", sl=s)
    var("成本加倍", sl=COST)
    add("對照：照幾個策略選到排序", top(Q.assign(c=Q.strats.str.len()), by="c", tie="rnd"))
    # 開盤條件沒過就往下遞補（09:01 才知道）
    add("遞補：隔天條件沒過就換下一檔", top(Q[Q.fin]))
    tw = {r[0]: r[4] for r in json.loads((ROOT / "data/research/yahoo/_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    s = pd.Series(tw).sort_index()
    up = ((s > s.rolling(60).mean())).shift(1)
    for l, w in (("加權在季線上", True), ("加權在季線下", False)):
        g = t0[t0.d.map(up) == w]
        v[f"大盤：{l}"] = dt_met(g, [d for d in days if up.get(d) == w])[0]
    out["opt"] = v
    a = t0.net.dropna()
    out["val"] = {"p10": float(t0.val.quantile(.1)), "p50": float(t0.val.quantile(.5))}
    out["stopHit"] = int((t0.fin & (t0.H >= t0.REF * 1.075)).sum()), int((t0.fin & (t0.C >= t0.REF * 1.095)).sum()), len(a)
    out["skip"] = float(1 - t0.fin.mean())
    nm = O.names()
    t0["name"] = t0.c.map(nm)
    ex = lambda g: [[r.d, r.c, r["name"], "＋".join(TP.DT[k] for k in r.strats), round(r.net * 100, 2)] for _, r in g.iterrows()]  # noqa: E731
    out["cases"] = {"best": ex(t0.nlargest(5, "net")), "worst": ex(t0.nsmallest(5, "net")), "last": ex(t0[t0.fin].tail(10))}
    out["pnl"] = {"days": days, "main": x0.round(6).tolist(), "pool": base.round(6).tolist()}
    dump("dt", out)
    st = dt_stats(P)
    dump("stats", {"asof": days[-1], "from": P.d.min(), "cells": {k: {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v_.items()} for k, v_ in st.items()}})
    T = t0[t0.fin & t0.net.notna()]
    T.assign(策略=["＋".join(TP.DT[k] for k in s) for s in T.strats], 報酬=(T.net * 100).round(2), 收黑=np.where(T.bk > 0, "是", "否"), 進場=np.where(T.net5.notna(), "09:05", "開盤價口徑"),
             機率=T.p_bk.round(1))[["d", "c", "name", "策略", "機率", "收黑", "進場", "報酬"]].rename(columns={"d": "日期", "c": "代號", "name": "名稱", "機率": "事前收黑機率%", "報酬": "報酬%（扣成本）"}
             ).to_csv(ROOT / "data/research/reports/trade_picks_dt_trades.csv", index=False, encoding="utf-8-sig")
    p = lambda n, m: print(f"{n:34s} 夏普 {m['sharpe']:5.2f} 每筆 {m['avg']:+.2f}% 勝 {m['win']:.0f}% 收黑 {m['bk']:.1f}% 賺賠 {m['pay']:.2f} DD {m['mdd']:.1f}% 年化 {m['ann']:+.0f}%", {k: round(v) for k, v in m["years"].items()})  # noqa: E731
    print(out["period"], "有1分K", round(out["fill"], 2)), print("隨機 5 檔", out["random"]), p("全部候選等權", out["pool"]), p("主版", out["main"]), print("比全池 t", out["main"]["tVsPool"], out["main"]["mix"], out["main"]["bmix"])
    print("校準", out["calib"], "沒成交", out["skip"], "停損", out["stopHit"], out["val"])
    for k_, m in half.items():
        p(k_, m)
    for k_, m in out["rank"].items():
        p(f"第 {k_} 名", m)
    for k_, m in v.items():
        p(k_, m)
    print("1分K的主版 每筆", m0["avg5"], m0["n5"], "開盤口徑", m0["avgO"])


# ------------------------------------------------------------------ 往上噴的族群
H, GAPX = 20, 0


def grp_data():
    import research_newstrat_lib as N
    import theme_groups as tg
    G, PX = N.G, N.P
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    gs = {g: [ci[c] for c in cs if c in ci] for g, cs in tg.main_groups().items()}
    gs = {g: js for g, js in gs.items() if len(js) >= 3}
    return G, PX, F, gs


def groups():
    G, PX, F, gs = grp_data()
    A, C, O, VAL, REF = G["A"], G["C"], G["O"], G["VAL"], G["REF"]
    days, T, S = G["days"], *A.shape
    with np.errstate(invalid="ignore", divide="ignore"):
        r1 = np.vstack([np.full((1, S), np.nan), A[1:] / A[:-1] - 1])
        r1[np.abs(r1) > G["LIM"] + .02] = np.nan
        ov = np.vstack([np.full((1, S), np.nan), O[1:] * G["K"][1:] / A[:-1] - 1])     # 隔夜（收盤 → 隔天開盤）
        ov[np.abs(ov) > G["LIM"] + .02] = np.nan
    ok = PX.rmean(VAL, 20, 15) >= 5e7
    ok &= C >= 10
    names, mem = list(gs), [np.array(v) for v in gs.values()]
    ng = len(names)
    mk = np.nancumprod(1 + np.nan_to_num(np.nanmean(np.where(np.isfinite(A), r1, np.nan), axis=1)))
    ma50, new60 = PX.rmean(A, 50), A >= PX.rmax(A, 60) - 1e-9
    gi = np.column_stack([np.nan_to_num(np.nanmean(r1[:, js], axis=1)) for js in mem])
    gi = np.cumprod(1 + gi, axis=0)
    gv = np.column_stack([np.nansum(VAL[:, js], axis=1) for js in mem])
    has = np.column_stack([np.isfinite(A[:, js]).sum(axis=1) >= 3 for js in mem])
    lag = lambda x, n: np.vstack([np.full((n, x.shape[1]), np.nan), x[:-n]])  # noqa: E731
    rs = gi / mk[:, None]
    rhi = PX.rmax(rs, 250)
    with np.errstate(invalid="ignore", divide="ignore"):
        g = {"族群20日漲幅": gi / lag(gi, 20) - 1, "族群60日漲幅": gi / lag(gi, 60) - 1, "相對強度離一年高": rs / rhi, "族群量比20/120": PX.rmean(gv, 20) / PX.rmean(gv, 120),
             "站上50日線比例": np.column_stack([np.nanmean(np.where(np.isfinite(ma50[:, js]), A[:, js] >= ma50[:, js], np.nan), axis=1) for js in mem]),
             "創60日高比例": np.column_stack([np.nanmean(np.where(np.isfinite(A[:, js]), new60[:, js], np.nan), axis=1) for js in mem])}
        nh = np.nan_to_num(rs >= rhi - 1e-12).astype(float)
        nh[~np.isfinite(rhi)] = 0
        prev = PX.rmean(np.vstack([np.zeros((1, ng)), nh[:-1]]), 120) > 0
        ig = (nh > 0) & ~prev & np.isfinite(rhi) & ((g["族群量比20/120"] >= 1.5) | (g["站上50日線比例"] >= .8))
    rk = lambda x: pd.DataFrame(np.where(has, x, np.nan)).rank(axis=1, pct=True).to_numpy()  # noqa: E731
    g["綜合（60日漲幅＋離高＋量比＋站上50日線）"] = rk(g["族群60日漲幅"]) + rk(g["相對強度離一年高"]) + rk(g["族群量比20/120"]) + rk(g["站上50日線比例"])
    rec = np.full((T, ng), np.nan)            # 最近 20 天有強點火的族群，越近越前面
    for t in range(1, T):
        a = np.where(np.isfinite(rec[t - 1]) & (rec[t - 1] > -19), rec[t - 1] - 1, np.nan)
        rec[t] = np.where(ig[t], 0, a)
    g["最近20天強點火"] = rec
    lift = lambda x, b, v: np.where(np.isfinite(x), np.array(v)[np.clip(np.digitize(x, b), 0, len(v) - 1)], 1.0)  # noqa: E731
    import build_theme_ignite as BT
    with np.errstate(invalid="ignore", divide="ignore"):
        hi = A / PX.rmax(A, 250)
        hic = np.round(np.minimum(hi, 1.0), 3)
        sf = {"離一年高（封頂，同分看60日漲幅）": np.where(np.isfinite(hic), hic + np.nan_to_num(np.clip(F["r60"], -1, 5)) * 1e-5, np.nan), "個股60日漲幅": F["r60"], "個股20日漲幅": F["r20"], "成交金額最大（龍頭）": F["val20"], "離一年高": hi,
              "噴出分數": lift(F["r60"] * 100, BT.LIFT["r60"][0][1:-1], BT.LIFT["r60"][1]) * lift(hi, BT.LIFT["hi250"][0][1:-1], BT.LIFT["hi250"][1])
              * lift(VAL / PX.rmean(VAL, 50), BT.LIFT["vol50"][0][1:-1], BT.LIFT["vol50"][1]) * np.where(new60, 1.62, .94) + np.nan_to_num(F["r60"]) * 1e-3}
    lu_next = np.vstack([C[1:] >= F["lu"][1:] - 1e-9, np.zeros((1, S), bool)])       # 隔天收盤鎖漲停買不到
    # 每檔 t 日訊號的報酬：隔天收盤買、第 20 個交易日之後的開盤賣（t+1+20 開盤）
    cs = np.cumsum(np.log1p(np.nan_to_num(r1)), axis=0)
    has1 = np.isfinite(np.vstack([A[1:], np.full((1, S), np.nan)]))

    def fwd(h, entry="close", exit_="open", cost=.00471):
        """entry：close 隔天收盤、open 隔天開盤；exit_：open 進場後第 h 天的開盤、close 第 h 天收盤"""
        x, e_ = np.full((T, S), np.nan), h + 1
        with np.errstate(invalid="ignore"):
            a = cs[e_ - 1:T - 1] + np.log1p(np.nan_to_num(ov[e_:])) if exit_ == "open" else cs[e_:T]
            b_ = cs[1:T - e_ + 1] if entry == "close" else cs[:T - e_] + np.log1p(np.nan_to_num(ov[1:T - e_ + 1]))
            x[:T - e_] = np.exp(a - b_) - 1
        x[~has1] = np.nan
        return x - cost
    e = H + 1
    fw = fwd(H)
    uni = np.zeros(S, bool)
    uni[np.unique(np.concatenate(mem))] = True
    pool = ok & uni & np.isfinite(F["r60"]) & np.isfinite(hi) & ~lu_next
    t0, t1 = next(i for i, d in enumerate(days) if d >= "2012-01-01"), T - e
    pm = np.array([np.nanmean(np.where(pool[t], fw[t], np.nan)) if pool[t].any() else np.nan for t in range(T)])
    tw = G["TW"]
    twf = np.full(T, np.nan)
    twf[:T - e] = tw[e:] / tw[1:T - e + 1] - 1
    ma60, ma200 = PX.ma1(tw, 60), PX.ma1(tw, 200)

    def sel(gn, sn, ngp, per, gate=None):
        """每天：族群前 ngp 名、每族群選股因子前 per 檔 → {t: [j]}"""
        X, Y, out_ = g[gn] if gn else None, sf[sn], {}
        for t in range(t0, t1):
            if gate is not None and not gate[t]:
                continue
            if gn is None:
                js = np.flatnonzero(pool[t])
                out_[t] = list(js[np.argsort(-Y[t, js], kind="stable")[:ngp * per]])
                continue
            x = np.where(has[t], X[t], np.nan)
            pick, used = [], 0
            for i in np.argsort(-np.nan_to_num(x, nan=-1e18), kind="stable"):
                if not np.isfinite(x[i]) or used >= ngp:
                    break
                js = mem[i][pool[t, mem[i]]]
                js = [j for j in js[np.argsort(-Y[t, js], kind="stable")] if j not in pick][:per]
                if js:
                    pick += js
                    used += 1
            if pick:
                out_[t] = pick
        return out_

    def ev(s, a="2012", z="2099", fw=fw, pm=pm, H=H):
        """每天一組、每組 1/20 本金（重疊持有）；每筆、對加權與股池超額；t 用不重疊的 20 天一塊"""
        ts = [t for t in s if a <= days[t] <= z]
        if len(ts) < 60:
            return None
        r = [fw[t, s[t]] for t in ts]
        f_ = np.concatenate(r)
        f_ = f_[np.isfinite(f_)]
        m = pd.Series([np.nanmean(x) for x in r], index=ts)
        ex, ep = m - twf[ts], m - pm[ts]
        bl = lambda x: (lambda q: float(q.mean() / q.std(ddof=1) * len(q) ** .5))(x.groupby([t // H for t in x.index]).mean().dropna())  # noqa: E731
        q = m.groupby([t // H for t in m.index]).mean()
        e_ = np.r_[0, q.cumsum()]
        return {"n": len(f_), "avg": f_.mean() * 100, "med": float(np.median(f_)) * 100, "win": (f_ > 0).mean() * 100, "p20": (f_ >= .2).mean() * 100, "pm20": (f_ <= -.2).mean() * 100,
                "pay": f_[f_ > 0].mean() / -f_[f_ < 0].mean(), "exTW": ex.mean() * 100, "tTW": bl(ex), "exPool": ep.mean() * 100, "tPool": bl(ep), "sharpe": q.mean() / q.std(ddof=1) * (245 / H) ** .5,
                "mdd": float((e_ - np.maximum.accumulate(e_)).min()) * 100, "years": {y: round(v * 100, 2) for y, v in m.groupby([days[t][:4] for t in m.index]).mean().items()}}
    P3 = (("is", "2012", "2019-12-31"), ("oos", "2020", "2099"), ("2020-22", "2020", "2022-12-31"), ("2023+", "2023", "2099"))
    evs = lambda s: {n: ev(s, a, z) for n, a, z in P3}  # noqa: E731
    out, SEL = {"period": [days[t0], days[t1 - 1]], "last": days[-1], "groupsN": ng, "H": H, "tab": {}}, {}
    rng = np.random.default_rng(0)
    out["poolAvg"] = {n: {"avg": np.nanmean([pm[t] for t in range(t0, t1) if a <= days[t] <= z]) * 100, "win": np.nanmean([np.nanmean(fw[t, pool[t]] > 0) for t in range(t0, t1) if a <= days[t] <= z]) * 100,
                          "p20": np.nanmean([np.nanmean(fw[t, pool[t]] >= .2) for t in range(t0, t1) if a <= days[t] <= z]) * 100, "tw": np.nanmean([twf[t] for t in range(t0, t1) if a <= days[t] <= z]) * 100} for n, a, z in P3}
    out["random"] = evs({t: list(rng.choice(np.flatnonzero(pool[t]), 5, replace=False)) for t in range(t0, t1) if pool[t].sum() > 50})
    for sn in sf:
        SEL["不看族群", sn, 5, 1] = sel(None, sn, 5, 1)
    for gn in g:
        for sn in sf:
            for ngp, per in ((5, 1), (2, 3), (1, 5)):
                SEL[gn, sn, ngp, per] = sel(gn, sn, ngp, per)
    for k_, s in SEL.items():
        out["tab"]["|".join(map(str, k_))] = evs(s)
    # 樣本內挑：5 檔、樣本內對股池超額 t 最大
    best = max((k_ for k_ in SEL if k_[0] != "不看族群" and out["tab"]["|".join(map(str, k_))]["is"]), key=lambda k_: out["tab"]["|".join(map(str, k_))]["is"]["tPool"])
    out["best"] = "|".join(map(str, best))
    # 大盤狀態
    gates = {"加權在季線上": tw > ma60, "加權在季線下": tw <= ma60, "三均線之上": (tw > PX.ma1(tw, 20)) & (tw > ma60) & (tw > ma200), "三均線之下": (tw < PX.ma1(tw, 20)) & (tw < ma60) & (tw < ma200)}
    ref = {out["best"]: SEL[best]} | {"|".join(map(str, k_)): SEL[k_] for k_ in (("不看族群", best[1], 5, 1), ("綜合（60日漲幅＋離高＋量比＋站上50日線）", "個股60日漲幅", 5, 1))}
    out["gate"] = {n: {l: {"all": ev({t: v for t, v in s.items() if w[t]})} | evs({t: v for t, v in s.items() if w[t]}) for l, w in gates.items()} for n, s in ref.items()}
    # 上線版：族群相對強度離一年高前 5 名，每族群拿離一年高最近的 1 檔
    LG, LS = "相對強度離一年高", "離一年高（封頂，同分看60日漲幅）"
    keep = pool.copy()          # 20 日已漲超過 30% 的不追：樣本內就比較好（t 4.4 → 5.0、夏普 1.19 → 1.37），樣本外也是（1.41 → 1.58）→ 2026-12-25 採用
    with np.errstate(invalid="ignore"):
        cool = np.nan_to_num(F["r20"], nan=9) < .3
    pool[:] = keep & cool
    L = sel(LG, LS, 5, 1)
    pool[:] = keep
    out["live"] = {"key": f"{LG}|{LS}|5|1", "all": ev(L), **evs(L)}
    # 每天一組、本金 1/20、重疊持有 → 每日損益（佔本金）
    pnl, use = np.zeros(T), np.zeros(T)
    for t, js in L.items():
        w = 1 / H / 5
        for j in js:
            if not np.isfinite(fw[t, j]):
                continue
            p, prev = 1.0, 1.0
            for u in range(t + 2, t + H + 1):
                p *= 1 + np.nan_to_num(r1[u, j])
                pnl[u] += w * (p - prev)
                prev = p
            pnl[t + H + 1] += w * (prev * np.nan_to_num(ov[t + H + 1, j]) - .00471)
            use[t + 1:t + H + 1] += w
    d1 = [days[t] for t in range(t0, T)]
    out["live"]["daily"] = {n: met(pnl[[t for t in range(t0, T) if a <= days[t] <= z]], [d for d in d1 if a <= d <= z]) for n, a, z in (("all", "2012", "2099"),) + P3}
    out["live"]["use"] = float(use[t0 + 30:t1].mean() * 100)
    out["live"]["pnl"] = {"days": d1, "x": pnl[t0:].round(6).tolist(), "tw": [round(float(v), 2) for v in tw[t0:]]}
    v = {}

    def var(n, s=L, h=H, **kw):
        x = fwd(h, **kw)
        m_ = np.array([np.nanmean(np.where(pool[t], x[t], np.nan)) if pool[t].any() else np.nan for t in range(T)])
        v[n] = {q: ev(s, a, z, fw=x, pm=m_, H=h) for q, a, z in P3}
        for q in v[n].values():
            if q:
                q["exTW"] = q["tTW"] = None        # 大盤比較只對主版持有天數成立
    var("主版")
    for h in (5, 10, 40, 60):
        var(f"1 持有 {h} 天", h=h)
    var("2 隔天開盤買", entry="open"), var("2 第 20 天收盤賣", exit_="close")
    val20 = F["val20"]

    def sub(n, m_=True, gn=LG, sn=LS, a_=5, b_=1):       # 其他條件同主版，只改一項
        pool[:] = keep & cool & m_
        q_ = sel(gn, sn, a_, b_)
        pool[:] = keep
        var(n, q_)
    for a_, b_ in ((3, 1), (10, 1), (1, 5)):
        sub(f"3 前 {a_} 個族群各 {b_} 檔", a_=a_, b_=b_)
    sub("4 選成交金額最大的龍頭", sn="成交金額最大（龍頭）"), sub("4 選 60 日漲最多的", sn="個股60日漲幅")
    sub("5 族群改用 60 日漲幅", gn="族群60日漲幅"), sub("5 族群改用綜合分數", gn="綜合（60日漲幅＋離高＋量比＋站上50日線）")
    sub("6 不看族群、全市場離一年高前 5", gn=None)
    for x_, n in ((2e8, "2 億"), (1e9, "10 億")):
        sub(f"7 日均成交 ≥ {n}", val20 >= x_)
    var("8 不排除 20 日漲超過 30% 的（第一版）", SEL[LG, LS, 5, 1])
    sub("8 當天漲停的也不買", C < F["lu"] - 1e-9)
    for l, w in gates.items():
        v[f"9 {l}才做"] = evs({t: x for t, x in L.items() if w[t]}) | {"all": ev({t: x for t, x in L.items() if w[t]})}
    var("10 成本加倍", cost=.00942), var("10 多付 0.3% 滑價", cost=.00771)
    # 停損：收盤跌破進場價 −10%／−15% → 隔天開盤賣
    for st_ in (.10, .15):
        x = np.full((T, S), np.nan)
        for t, js in L.items():
            for j in js:
                if not np.isfinite(fw[t, j]):
                    continue
                x[t, j] = fw[t, j]
                p = np.cumprod(1 + np.nan_to_num(r1[t + 2:t + H + 1, j]))
                k_ = np.flatnonzero(p <= 1 - st_)
                if len(k_) and k_[0] < H - 1:
                    x[t, j] = p[k_[0]] * (1 + np.nan_to_num(ov[t + 3 + k_[0], j])) - 1 - .00471
        v[f"停損 −{st_:.0%}（收盤判斷、隔天開盤賣）"] = {q: ev(L, a, z, fw=x) for q, a, z in P3}
    out["live"]["opt"] = v
    lu_n = [(t, j) for t, js in L.items() for j in js if days[t] >= "2020"]
    out["live"]["val20"] = [float(np.nanquantile([val20[t, j] / 1e8 for t, j in lu_n], q)) for q in (.1, .5)]
    nmj = json.loads(sorted((ROOT / "data/daily").glob("20*.json"))[-1].read_text(encoding="utf-8"))["q"]
    inv = {j: [names[i] for i in range(ng) if j in mem[i]] for j in {j for _, j in lu_n}}
    tr = []
    for t in list(L)[-250:] + list(L)[-250 * 6:-250:5]:
        for j in L[t]:
            c = G["codes"][j]
            if np.isfinite(fw[t, j]):
                tr.append([days[t], days[t + 1], days[t + H + 1], c, (nmj.get(c) or [""])[0], "／".join(inv.get(j, [])[:3]), round(fw[t, j] * 100, 2)])
    tr.sort()
    pd.DataFrame(tr, columns=["訊號日", "買進日（收盤）", "賣出日（開盤）", "代號", "名稱", "所屬族群", "報酬%（扣成本）"]).to_csv(ROOT / "data/research/reports/trade_picks_groups_trades.csv", index=False, encoding="utf-8-sig")
    dump("groups", out)
    print("LIVE", json.dumps({k_: x for k_, x in out["live"].items() if k_ not in ("pnl", "opt")}, ensure_ascii=False, default=float))
    f = lambda m: "—" if not m else f"n{m['n']} 每筆{m['avg']:+.2f} 勝{m['win']:.0f} ≥20%:{m['p20']:.0f} 超額股池{m['exPool']:+.2f}(t{m['tPool']:.1f}) 夏普{m['sharpe']:.2f}"  # noqa: E731
    print(out["period"], "族群", ng, "股池", json.dumps(out["poolAvg"], ensure_ascii=False)), print("隨機", {k_: f(v) for k_, v in out["random"].items()})
    for k_, v in sorted(out["tab"].items(), key=lambda x: -(x[1]["is"] or {"tPool": -99})["tPool"]):
        print(k_, "|| IS", f(v["is"]), "|| OOS", f(v["oos"]), "|| 23+", f(v["2023+"]))
    for k_, x in out["live"]["opt"].items():
        print("OPT", k_, "|| IS", f(x["is"]), "|| OOS", f(x["oos"]), "|| 23+", f(x["2023+"]), "|| all", f(x.get("all")))
    for n, v in out["gate"].items():
        for l, w in v.items():
            print("大盤", n, l, f(w["all"]), "|| OOS", f(w["oos"]))


# ------------------------------------------------------------------ 台指方向
def tx():
    s = pd.Series({r[0]: r[4] for r in json.loads((ROOT / "data/research/yahoo/_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}).sort_index()
    ab = sum((s > s.rolling(n).mean()).astype(int) for n in (20, 60, 200))
    v = pd.Series(np.where(ab == 3, "up", np.where(ab == 0, "down", "flat")), index=s.index)[s.rolling(200).mean().notna()]
    out = {"period": [v.index[0], v.index[-1]], "parts": {}}
    for nm, a, z in (("全期", "2005", "2099"), ("2005-11", "2005", "2011-12-31"), ("2012-19", "2012", "2019-12-31"), ("2020+", "2020", "2099")):
        o = {}
        for k_ in ("all", "up", "flat", "down"):
            g = v.index[((v == k_) | (k_ == "all")) & (v.index >= a) & (v.index <= z)]
            x = v[(v.index >= a) & (v.index <= z)]
            o[k_] = {"n": len(g), "runs": int(((x == k_) & (x.shift(1) != k_)).sum()) if k_ != "all" else None}
            for h in (1, 5, 20):
                f = (s.shift(-h) / s - 1).reindex(g).dropna()
                o[k_][str(h)] = {"up": (f > 0).mean() * 100, "avg": f.mean() * 100, "n": len(f)}
        out["parts"][nm] = o
    dump("tx", out)
    print(json.dumps(out, ensure_ascii=False, default=float))


def fig():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    have = {f.name for f in fm.fontManager.ttflist}
    plt.rcParams.update({"font.family": [f for f in ("Noto Sans CJK TC", "Noto Sans CJK JP", "WenQuanYi Zen Hei") if f in have] or "sans-serif", "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#e8e7e1", "grid.linewidth": .6, "axes.axisbelow": True,
                         "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb", "axes.edgecolor": "#c3c2b7", "xtick.color": "#52514e", "ytick.color": "#52514e"})
    a, g = (json.loads((OUT / f"{n}.json").read_text(encoding="utf-8")) for n in ("dt", "groups"))
    tw = pd.Series({r[0]: r[4] for r in json.loads((ROOT / "data/research/yahoo/_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}).sort_index().pct_change()
    P = [("黑K 前五檔（當沖空）", a["pnl"]["days"], [("照排序取 5 檔", a["pnl"]["main"], "#257de0"), ("全部候選等權", a["pnl"]["pool"], "#f47230")]),
         ("強勢族群五檔（抱 20 天）", g["live"]["pnl"]["days"], [("照排序取 5 檔", g["live"]["pnl"]["x"], "#257de0")])]
    f, ax = plt.subplots(3, 2, figsize=(15, 10), gridspec_kw={"height_ratios": [2, 1, 1.2]})
    for c, (t, days, ls) in enumerate(P):
        x = [np.datetime64(d) for d in days]
        ls = ls + [("加權指數（不含息）", tw.reindex(days).fillna(0).tolist(), "#898781")]
        ys = sorted({d[:4] for d in days})
        for i, (n, v, col) in enumerate(ls):
            v = np.array(v, float) * 100
            e = v.cumsum()
            ax[0, c].plot(x, e, color=col, lw=2 if i == 0 else 1.4, label=n)
            if i < len(ls) - 1:
                ax[1, c].plot(x, e - np.maximum(np.maximum.accumulate(e), 0), color=col, lw=1.3)
            w = .8 / len(ls)
            b = ax[2, c].bar(np.arange(len(ys)) + (i - (len(ls) - 1) / 2) * w, [v[[d[:4] == y for d in days]].sum() for y in ys], width=w * .9, color=col)
            if i == 0:
                ax[2, c].bar_label(b, fmt="%.0f", fontsize=8, padding=2)
        if c:
            ax[0, c].axvline(np.datetime64("2020-01-01"), color="#52514e", lw=1, ls=":")
            ax[0, c].text(np.datetime64("2020-01-20"), ax[0, c].get_ylim()[0] * .75, "虛線右邊是樣本外", fontsize=9, color="#52514e")
        ax[0, c].set_title(t + "：累積損益（% 佔本金，不複利、已扣成本）", loc="left", fontsize=12), ax[0, c].legend(frameon=False, loc="upper left")
        ax[1, c].set_title("回撤（% 佔本金）", loc="left", fontsize=11), ax[2, c].set_title("逐年報酬（%）", loc="left", fontsize=11)
        ax[2, c].set_xticks(range(len(ys)), ys, fontsize=8 if c else 10), ax[2, c].grid(axis="x", visible=False), ax[2, c].axhline(0, color="#898781", lw=1)
    f.tight_layout(), f.savefig(ROOT / "docs/research/img/trade_picks.png", dpi=120), plt.close(f)


if __name__ == "__main__":
    for a_ in sys.argv[1:] or ["dt"]:
        globals()[a_]()
