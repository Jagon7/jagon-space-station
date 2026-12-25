#!/usr/bin/env python3
"""
兩個通過的波段策略：每個策略 10 題專屬攻防的實測（使用者 2026-12-25 規定：十輪通用攻防之外，再加 10 題只針對該策略的）
  python scripts/research_swing50_ask.py month   營收連三月驚喜、月初卡位 → data/research/swing50/ask_sw_month_start.json
  python scripts/research_swing50_ask.py timing  月初卡位的進場時點（使用者 2026-12-25 問：下個月第一天真的最好嗎）→ ask_timing.json
  python scripts/research_swing50_ask.py climb   慢漲＋營收好＋不貴       → ask_sw_slow_climb.json
全部只是解釋現有規則，不拿來改規則：2020 年以後的資料已經看過，新版本不能當樣本外證據
每一列：樣本內／2020 起「扣成本、對同日股池」的年化超額與 t（日曆組合），以及 10 格版的夏普、年化、DD、每筆
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50 as M  # noqa: E402
import research_swing50_final as F  # noqa: E402
import research_swing50_ideas as X  # noqa: E402
import research_swing50_lib as L  # noqa: E402
import research_swing50_rebuild as B  # noqa: E402
from research_swing50_lib import G, Sig, div, pct, ret, rs, sh  # noqa: E402

OOS0 = "2020-01-01"
OUT: dict = {}


def shp(r):
    r = np.asarray(r)
    return float(r.mean() / r.std() * 245 ** .5) if len(r) > 60 and r.std() > 0 else None


def row(q, label, s, start, base=False, **k):
    a, o = M.ev(s, start, None, L.IS_END), M.ev(s, start, OOS0)
    res = L.slots(s, start=start, **k)
    f, i, u = F.brief(res), F.brief(res, None, L.IS_END), F.brief(res, OOS0)
    x = {"label": label, "base": base, "is": a.get("net"), "ist": a.get("t"), "oos": o.get("net"), "oost": o.get("t"), "new": (a.get("new") or 0) + (o.get("new") or 0),
         "sharpe": f["sharpe"], "sis": i["sharpe"], "soos": u["sharpe"], "ann": f["ann"], "mdd": f["mdd"], "avg": f["avg"], "n": f["n"], "hold": f["hold"]}
    OUT.setdefault(q, []).append(x)
    g = M.f
    print(f"{q} {label}：超額 內 {g(x['is'], 1)}%(t{g(x['ist'], 1)}) 後 {g(x['oos'], 1)}%(t{g(x['oost'], 1)})｜夏普 {g(x['sharpe'])}（{g(x['sis'])}／{g(x['soos'])}）年化 {g(x['ann'], 0)} DD {g(x['mdd'], 0)} 每筆 {g(x['avg'])} n {x['n']}", flush=True)
    return res


def note(q, **k):
    OUT.setdefault(q, []).append(k)
    print(q, k, flush=True)


# ------------------------------------------------------------------ 營收連三月驚喜、月初卡位
def surprise(n=3):
    Y = L.revenue()["yoy"]
    p_ = pd.DataFrame(Y).shift(1).rolling(n, min_periods=n).mean().to_numpy()
    sd = pd.DataFrame(Y).shift(1).rolling(12, min_periods=8).std().to_numpy()
    return div(Y - p_, np.maximum(sd, 0.03))


def month(src=None, win=3, off=0, H=20, q=.9, lo=.85, hi=9, publish=False, low=False, side=1):
    """off：月初第 1 個交易日之後第幾天買（資訊仍是月初那份）；publish：改在公布截止後第一天買、用最新營收"""
    m = pd.DataFrame(X.sur() if src is None else src).rolling(win, min_periods=win).mean().to_numpy()
    eff, rows, T = sorted((t, i) for i, t in L.rev_days().items()), {}, len(G["days"])
    if publish:
        rows = {t: m[i] for t, i in eff}
    else:
        for s in L.month_starts():
            k = [i for t, i in eff if t <= s]
            if k and s + off < T:
                rows[s + off] = m[k[-1]]
    x = L.spread(rows)
    near = B.near()
    S = (pct(x) <= 1 - q) if low else (pct(x) >= q)
    return Sig(S & (near >= lo) & (near < hi), -x if low else x, H, 0, side)


def do_month():
    st = "2013-07-01"
    base = month()
    c = next(c for c in B.CANDS if c.id == "sw_month_start")
    ref = F.mk(c, c.params)
    assert (base.S == ref.S).all(), "和回測規則不一致"
    r0 = row("1", "連續 3 個月平均（採用）", base, st, True)
    for w in (1, 2, 6):
        row("1", f"{w} 個月平均", month(win=w), st)
    row("2", "跟前 3 個月比（採用）", base, st, True)
    for n in (1, 6, 12):
        row("2", f"跟前 {n} 個月比", month(surprise(n)), st)
    row("2", "不看驚喜，只看年增率最高", month(L.revenue()["yoy"]), st)
    row("3", "月初第 1 個交易日買（採用）", base, st, True)
    for o in (3, 5, 10):
        row("3", f"同一份名單晚 {o} 天買", month(off=o), st)
    row("3", "等新營收公布截止後才買", month(publish=True), st)
    # 4 春節錯位
    mon = np.array([int(d[5:7]) for d in G["days"]])
    for nm, ms in (("3、4 月初買（看的是 1、2 月營收，受春節影響）", (3, 4)), ("其他月份買", (1, 2, 5, 6, 7, 8, 9, 10, 11, 12))):
        s = month()
        s.S &= np.isin(mon, ms)[:, None]
        row("4", nm, s, st)
    y3 = pd.DataFrame(L.revenue()["yoy"]).rolling(3, min_periods=3).mean().to_numpy()
    lv = month(y3, win=1, q=0, lo=0).score
    lv = np.where(lv > -1e17, lv, np.nan)
    for nm, m in (("近 3 月平均年增 > 0", lv > 0), ("近 3 月平均年增 ≤ 0（只是衰退變少）", lv <= 0)):
        s = month()
        s.S &= m
        row("4", nm, s, st)
    for nm, a, b_ in (("離高點 30% 以上", 0, .7), ("離高點 15～30%", .7, .85), ("15% 以內（採用）", .85, 9), ("5% 以內", .95, 9)):
        row("5", nm, month(lo=a, hi=b_), st, "採用" in nm)
    p60 = pct(ret(60))
    for nm, a, b_ in (("60 日漲幅在股池後半", 0, .5), ("50～80%", .5, .8), ("前 20%（已經大漲）", .8, 1.01)):
        s = month()
        s.S &= (p60 >= a) & (p60 < b_)
        row("6", nm, s, st)
    # 7 抱的期間裡哪一段賺（每個月初當一個樣本）
    ex = np.nan_to_num(G["r1"] - G["mkt"][:, None])
    E = base.entries()
    ds = np.array(G["days"])
    for nm, a, b_ in (("第 1～6 天（公布截止前）", 1, 6), ("第 7～12 天（公布截止後）", 7, 12), ("第 13～20 天", 13, 20)):
        rr = {"is": [], "oos": []}
        for t in np.flatnonzero(E.any(1)):
            if ds[t] >= st and t + b_ < len(ds):
                rr["oos" if ds[t] >= OOS0 else "is"].append(ex[t + a:t + b_ + 1][:, E[t]].sum(0).mean() * 100)
        z = {k: (float(np.mean(v)), float(np.mean(v) / np.std(v, ddof=1) * len(v) ** .5), len(v)) for k, v in rr.items()}
        note("7", label=nm, seg=z)
    for h in (12, 15, 17, 18, 19, 20, 21, 22, 25):
        row("8", f"抱 {h} 天" + ("（採用）" if h == 20 else ""), month(H=h), st, h == 20)
    # 9 是不是只靠 2020 年、一檔恆大、小型股、電子股
    rets = r0.rets()
    note("9", label="整年拿掉 2020", sharpe=shp([v for d, v in rets.items() if d[:4] != "2020"]), soos=shp([v for d, v in rets.items() if d >= "2021"]),
         bench=shp([v for d, v in pd.Series(F.BENCH).pct_change().dropna().items() if d >= "2021"]))
    s = month()
    s.S &= np.array([x != "1325" for x in G["codes"]])[None, :]
    row("9", "拿掉恆大（1325）", s, st)
    ind = L.revenue()["ind"]
    el = np.array([any(w in ind.get(c, "") for w in ("半導體", "電腦", "光電", "通信", "電子", "資訊")) for c in G["codes"]])
    print("電子類檔數", int(el.sum()), "／", len(el), flush=True)
    for nm, m in (("只做電子類", el), ("只做非電子類", ~el)):
        s = month()
        s.S &= m[None, :]
        row("9", nm, s, st)
    pc = pct(X.cap())
    for nm, m in (("市值後 1/2", pc < .5), ("市值前 1/2", pc >= .5)):
        s = month()
        s.S &= m
        row("9", nm, s, st)
    # 10 一多一空
    lo_ = month(low=True, lo=0, side=-1)
    r1 = row("10", "放空驚喜最差的 10%", lo_, st)
    lo2 = month(low=True, lo=0, hi=.85, side=-1)
    r2 = row("10", "放空驚喜最差、又離高點遠的", lo2, st)
    tw = pd.Series(G["TW"], index=G["days"]).pct_change()
    hedge("10", r0, {"多＋空驚喜最差": r1.rets(), "多＋空驚喜最差且離高點遠": r2.rets()}, tw)


# ------------------------------------------------------------------ 進場時點
def pick(rows, day, win=3, q=.9, lo=.85, hi=9, band=None):
    """在 rows 指定的日子 t 用第 i 月（含）以前的營收挑股；band＝改挑驚喜排名在中間的（對照組）"""
    m = pd.DataFrame(X.sur()).rolling(win, min_periods=win).mean().to_numpy()
    x = L.spread({t: m[i] for t, i in rows.items()})
    p_, near = pct(x), B.near()
    S = ((p_ >= band[0]) & (p_ < band[1])) if band else (p_ >= q)
    return Sig(S & (near >= lo) & (near < hi), x, day)


def do_timing():
    st = "2013-07-01"
    days, T = G["days"], len(G["days"])
    eff = sorted((t, i) for i, t in L.rev_days().items())
    ms = [s for s in L.month_starts() if s < T]
    nx = {i: next((s for s in ms if s > t), None) for t, i in eff}          # 該月營收截止後的下一個月初
    use = [(t, i, nx[i]) for t, i in eff if nx[i]]
    gap = [(pd.Timestamp(days[s]) - pd.Timestamp(days[t - 1])).days for t, i, s in use if days[s] >= st]
    note("age", label="月初買的時候，營收截止日已經過了幾天（日曆天）", median=float(np.median(gap)), lo=int(min(gap)), hi=int(max(gap)), example=[[L.revenue()["months"][i], days[t - 1], days[t], days[s]] for t, i, s in use[-3:]])
    plan = {"截止日後第 1 個交易日收盤": {t: i for t, i, s in use}, "截止日後第 4 個交易日": {t + 3: i for t, i, s in use if t + 3 < T}, "截止日後第 6 個交易日（約 20 日前後）": {t + 5: i for t, i, s in use if t + 5 < T},
            "截止日後第 11 個交易日": {t + 10: i for t, i, s in use if t + 10 < T}, "月底最後一個交易日": {s - 1: i for t, i, s in use},
            "下月第 1 個交易日（採用）": {s: i for t, i, s in use}, "下月第 4 個交易日": {s + 3: i for t, i, s in use if s + 3 < T}}
    early = {t - 1: i for t, i, s in use}
    keep = {}
    for H in (20, 21):
        for nm, r in plan.items():
            keep[nm, H] = row(f"entry{H}", nm, pick(r, H), st, "採用" in nm)
        row(f"entry{H}", "截止日後第 1 個交易日開盤", pick(early, H), st, entry="open")   # 截止日當晚選股、隔天開盤買
    a, c = "截止日後第 1 個交易日收盤", "下月第 1 個交易日（採用）"
    for nm in (a, "截止日後第 6 個交易日（約 20 日前後）", "月底最後一個交易日", c):
        z = [F.brief(L.slots(pick(plan[nm], 20), start=st, rnd=k)) for k in range(20)]
        note("luck", label=nm, **{k: [float(v) for v in np.percentile([b_[k] for b_ in z], [5, 50, 95])] for k in ("sharpe", "ann", "mdd", "avg")})
    A_, C_ = pd.Series(keep[a, 20].rets()), pd.Series(keep[c, 20].rets())
    for nm, m in (("全期", A_.index >= st), ("2019 前", A_.index < OOS0), ("2020 起", A_.index >= OOS0)):
        d = (A_ - C_.reindex(A_.index).fillna(0))[m]
        note("diff", label=nm, ann=float(d.mean() * 24500), t=float(d.mean() / d.std() * len(d) ** .5))
    note("years", label="逐年報酬 %", a={y: float(((1 + v).prod() - 1) * 100) for y, v in A_.groupby(A_.index.str[:4])}, c={y: float(((1 + v).prod() - 1) * 100) for y, v in C_.groupby(C_.index.str[:4])})
    # 截止日後第 1 天選好的名單，超額在哪一段賺到；對照組＝一樣離高點 15% 內、但驚喜排名在中間 30～70%
    ex = np.nan_to_num(G["r1"] - G["mkt"][:, None])
    nxt = {i: t for t, i in eff}
    for nm, band in (("驚喜最高 10%", None), ("對照組：驚喜普通", (.3, .7))):
        E = pick(plan[a], 20, band=band).entries()
        seg = {k: {"is": [], "oos": []} for k in ("截止後第 2～6 天", "第 7 天到月底", "下月初到下次截止日", "下次截止後 1～5 天")}
        for t, i, s in use:
            e = nxt.get(i + 1)
            if days[t] < st or e is None or e + 5 > T or not E[t].any():
                continue
            for k, (x0, x1) in zip(seg, ((t + 1, t + 6), (t + 6, s), (s, e), (e, e + 5))):
                if x1 > x0:
                    seg[k]["oos" if days[t] >= OOS0 else "is"].append(ex[x0:x1][:, E[t]].mean(1).mean() * 100)
        for k, v in seg.items():
            note("path", label=nm, seg=k, **{w: [float(np.mean(u)), float(np.mean(u) / np.std(u, ddof=1) * len(u) ** .5), len(u)] for w, u in v.items()})


def hedge(q, r0, legs, tw):
    d0 = r0.rets()
    ds = sorted(d0)
    a = np.array([d0[d] for d in ds])
    S = {"只做多（採用）": a, "多＋空加權指數（同金額，沒算期貨成本與逆價差）": a - np.nan_to_num(tw.reindex(ds).to_numpy())}
    S.update({k: a + np.array([v.get(d, 0.0) for d in ds]) for k, v in legs.items()})
    o = np.array(ds) >= OOS0
    for k, v in S.items():
        e = np.cumprod(1 + v)
        note(q, label=k, combo=True, sharpe=shp(v), sis=shp(v[~o]), soos=shp(v[o]), ann=float((e[-1] ** (245 / len(v)) - 1) * 100), mdd=float((e / np.maximum.accumulate(e) - 1).min() * 100))


# ------------------------------------------------------------------ 慢漲＋營收好＋不貴
def climb(n=60, lo=.8, hi=1.01, up=2 / 3, sq=.5, eq=.5, H=40, by=None, ep=None):
    r = ret(n)
    p_ = pct(r)
    t = (p_ >= lo) & (p_ < hi)
    u = rs((G["r1"] > 0) * 1.0, n, "mean") if by is None else by
    return Sig(t & (pct(u, t & G["U"]) >= up) & (pct(B.surlv()) >= sq) & (pct(B.ep() if ep is None else ep) >= eq), u, H)


def do_climb():
    st = "2014-05-01"
    base = climb()
    c = next(c for c in B.CANDS if c.id == "sw_slow_climb")
    assert (base.S == F.mk(c, c.params).S).all(), "和回測規則不一致"
    r0 = row("1", "看 60 天（採用）", base, st, True)
    for n in (20, 40, 90, 120):
        row("1", f"看 {n} 天", climb(n), st)
    for nm, a, b_ in (("漲幅排名 60～80%", .6, .8), ("80～90%", .8, .9), ("90～95%", .9, .95), ("最前面 5%", .95, 1.01)):
        row("2", nm, climb(lo=a, hi=b_), st)
    vol = rs(G["r1"], 60, "std")
    row("3", "用上漲天數比例挑（採用）", base, st, True)
    row("3", "改用波動最小挑", climb(by=-vol), st)
    v3 = pct(vol)
    for nm, m in (("慢漲股裡波動較低的一半", v3 < .5), ("慢漲股裡波動較高的一半", v3 >= .5)):
        s = climb()
        s.S &= m
        row("3", nm, s, st)
    row("4", "上漲天數比例前 1/3（採用）", base, st, True)
    row("4", "不看漲法", climb(up=0), st)
    f_ = climb(up=0)
    t = pct(ret(60)) >= .8
    f_.S &= pct(rs((G["r1"] > 0) * 1.0, 60, "mean"), t & G["U"]) <= 1 / 3
    row("4", "反過來：上漲天數最少（靠大漲）", f_, st)
    mx = rs(G["r1"], 60, "max")
    s = climb(up=0)
    s.S &= mx < .09
    row("4", "60 天內沒有單日漲 9% 以上", s, st)
    row("5", "再符合就重新算 40 天（採用）", base, st, True)
    row("5", "買進後固定 40 天就賣", climb(), st, extend=False)
    row("5", "買進後固定 60 天就賣", climb(H=60), st, extend=False)
    inc = L.income()
    r4 = lambda k: pd.DataFrame(inc[k]).rolling(4, min_periods=4).sum().to_numpy()  # noqa: E731
    share = np.clip(div(r4("op"), r4("ni")), 0, 1)                    # 本業占獲利的比例，超過 1 當 1；業外賺的不算
    core = B.ep() * pd.DataFrame(X._qsig(share)).ffill(limit=90).to_numpy()
    row("6", "近四季 EPS（採用）", base, st, True)
    row("6", "只算本業獲利", climb(ep=np.where(core > 0, core, np.nan)), st)
    ind = L.revenue()["ind"]
    cy = np.array([any(w in ind.get(c, "") for w in ("航運", "鋼鐵", "塑膠", "水泥", "橡膠", "造紙", "玻璃", "油電")) for c in G["codes"]])
    print("循環類檔數", int(cy.sum()), sorted({ind.get(c, "") for c, m in zip(G["codes"], cy) if m}), flush=True)
    for nm, m in (("不做循環類（航運、鋼鐵、塑膠、水泥、橡膠、造紙、玻璃、油電）", ~cy), ("只做循環類", cy)):
        s = climb()
        s.S &= m[None, :]
        row("6", nm, s, st)
    for q in (0, .3, .5, .7, .9):
        row("7", f"營收驚喜排名 ≥ {q:.0%}" + ("（採用）" if q == .5 else "（等於不看）" if q == 0 else ""), climb(sq=q), st, q == .5)
    row("8", "符合當天就買（採用）", base, st, True)
    was = rs(base.S * 1.0, 10) > 0
    for nm, m in (("10 天內符合過，回檔到 10 日線以下才買", G["AF"] < X.ma(10)), ("10 天內符合過，5 天跌 3% 以上才買", ret(5) <= -.03), ("符合當天而且 5 天漲幅 < 10%", None)):
        s = climb()
        s.S = (was & m & G["U"]) if m is not None else s.S & (ret(5) < .1)
        s.score = np.nan_to_num(s.score, neginf=-1e18)
        row("8", nm, s, st)
    row("9", "抱滿時間（採用）", base, st, True)
    row("9", "收盤跌破 20 日線、隔天開盤賣", climb(), st, cut=G["AF"] < X.ma(20))
    row("9", "收盤跌破 60 日線、隔天開盤賣", climb(), st, cut=G["AF"] < X.ma(60))
    sl = B.surlv()
    row("9", "營收驚喜掉到後 1/3、隔天開盤賣", climb(), st, cut=L.b(pct(sl) < 1 / 3))
    tw = pd.Series(G["TW"], index=G["days"])
    hedge("10", r0, {}, tw.pct_change())
    ma = lambda n: (tw > tw.rolling(n).mean()).to_numpy()  # noqa: E731
    row("10", "加權在 60 日線上才開新倉", climb(), st, gate=ma(60))
    row("10", "加權在 200 日線上才開新倉", climb(), st, gate=ma(200))
    row("10", "加權跌破 200 日線全部出清", climb(), st, gate=ma(200), cut=np.repeat(~ma(200)[:, None], len(G["codes"]), 1))


if __name__ == "__main__":
    which = sys.argv[1]
    L.load()
    F.BENCH.update(L.bench_0050())
    {"month": do_month, "climb": do_climb, "timing": do_timing}[which]()
    p = L.SW / f"ask_{dict(month='sw_month_start', climb='sw_slow_climb').get(which, which)}.json"
    p.write_text(json.dumps(OUT, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("→", p)
