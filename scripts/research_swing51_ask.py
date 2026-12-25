#!/usr/bin/env python3
"""
第二輪 4 個策略：每個 10 題專屬攻防的實測（不拿來改規則：2020 年以後已經看過，新版本不能當樣本外證據）
  research_swing51_ask.py early|accr|cash|high → data/research/swing51/ask_<id>.json
每一列：2019 前／2020 起「扣成本、對同日股池」的年化超額與 t，以及 10 格版的夏普、年化、DD、每筆；luck＝同訊號隨機挑 10 次的夏普中位（避免排序影響比較）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_ask as Q  # noqa: E402
import research_swing50_final as F  # noqa: E402
import research_swing50_ideas as X  # noqa: E402
import research_swing50_lib as L  # noqa: E402
import research_swing50_rebuild as B  # noqa: E402
import research_swing51 as S  # noqa: E402
import research_swing51_ideas as Y  # noqa: E402
import research_swing51_rebuild as R  # noqa: E402
from research_swing50_lib import G, Sig, div, pct, ret, rs, sh  # noqa: E402

ST = "2014-05-01"


def row(q, label, s, base=False, **k):
    r = Q.row(q, label, s, ST, base, **k)
    z = [F.brief(L.slots(s, start=ST, rnd=i, **k)) for i in range(10)]
    if all(v["sharpe"] is not None for v in z):
        Q.OUT[q][-1]["luck"] = float(np.median([v["sharpe"] for v in z]))
        Q.OUT[q][-1]["luckdd"] = float(np.median([v["mdd"] for v in z]))
        print("     隨機挑中位夏普", S.f(Q.OUT[q][-1]["luck"]), "DD", S.f(Q.OUT[q][-1]["luckdd"], 0), flush=True)
    return r


def cut(s, m):
    return Sig(s.S & m, np.where(s.score > -1e17, s.score, np.nan), s.H, s.lag)


def same(fn, id_):
    c = next(c for c in R.CANDS if c.id == id_)
    s = fn()
    assert (s.S == F.mk(c, c.params).S).all(), "和回測規則不一致"
    return s


def el_mask():
    ind = L.revenue()["ind"]
    return np.array([any(w in ind.get(c, "") for w in ("半導體", "電腦", "光電", "通信", "電子", "資訊")) for c in G["codes"]])[None, :]


def groups(q, s):
    el, pc = el_mask(), pct(X.cap())
    for nm, m in (("只做電子類", el), ("只做非電子類", ~el), ("市值後 1/2", pc < .5), ("市值前 1/2", pc >= .5)):
        row(q, nm, cut(s, m))


def regime(q, s, r0):
    tw = pd.Series(G["TW"], index=G["days"])
    Q.hedge(q, r0, {}, tw.pct_change())
    for n in (60, 200):
        row(q, f"加權在 {n} 日線上才開新倉", s, gate=(tw > tw.rolling(n).mean()).to_numpy())


def yoy_now():
    return pd.DataFrame(X.rev_spread(L.revenue()["yoy"])).ffill(limit=25).to_numpy()


def early():
    s = same(R.early, "sx_early_rev")
    z0, rdm = X.rev_spread(X.sur()), R.rd()
    core = rdm & (pct(z0) >= .7) & (R.cash() >= 1 / 3) & (pct(B.ep()) >= 1 / 3)
    r0 = row("1", "前 6 天（採用）", s, True)
    for n in (3, 10, 15, 20):
        row("1", f"前 {n} 天", Sig(core & (pct(sh(ret(n))) >= .7), z0, 20))
    p6 = pct(sh(ret(6)))
    for nm, a, b in (("先跌的（後 30%）", 0, .3), ("中間 30～70%", .3, .7), ("先漲 70～90%", .7, .9), ("先漲最多的 10%", .9, 1.01)):
        row("2", nm, Sig(core & (p6 >= a) & (p6 < b), z0, 20))
    row("3", "等公布後才買（採用）", s, True)
    bt = np.zeros(rdm.shape, bool)
    bt[:-1] = rdm[1:]                                                       # 截止日當天收盤：只知道先漲、還不知道最後一批營收
    row("3", "截止日當天就買，不看營收", Sig(bt & (pct(ret(6)) >= .7) & (R.cash() >= 1 / 3) & (pct(B.ep()) >= 1 / 3), ret(6), 20))
    row("4", "緊接公布的那一天看（採用）", s, True)
    for k in (5, 10):
        m = L.shb(np.repeat(rdm, len(G["codes"]), 1), k)
        row("4", f"晚 {k} 天才看：同樣 6 天漲幅＋同一份營收", Sig(m & (p6 >= .7) & (R.sq() >= .7) & (R.cash() >= 1 / 3) & (pct(B.ep()) >= 1 / 3), B.surlv(), 20))
    e = X.excess()
    for nm, m in (("公布後第一天贏股池", e > 0), ("公布後第一天輸股池", e <= 0), ("公布後第一天贏 3% 以上", e >= .03)):
        row("5", nm, cut(s, m))
    e3, zz = pct(B.ep()), rdm & (pct(z0) >= .7) & (p6 >= .7) & (R.cash() >= 1 / 3)
    for nm, a, b in (("最貴的 1/3（含虧損以外）", -1, 1 / 3), ("中間 1/3", 1 / 3, 2 / 3), ("最便宜 1/3", 2 / 3, 1.01)):
        row("6", nm, Sig(zz & (e3 > a) & (e3 <= b), z0, 20))
    nc = rdm & (pct(z0) >= .7) & (p6 >= .7) & (e3 >= 1 / 3)
    row("7", "不看現金獲利", Sig(nc, z0, 20))
    row("7", "只買現金獲利後 1/3", Sig(nc & (R.cash() < 1 / 3), z0, 20))
    y = yoy_now()
    for q in (.5, .8, .9):
        row("8", f"營收驚喜 ≥ {q:.0%}", R.early(s=q))
    row("8", "採用，而且年增率 > 0", cut(s, y > 0))
    row("8", "採用，但年增率 ≤ 0", cut(s, y <= 0))
    for h in (10, 15, 20, 25, 30, 40):
        row("9", f"抱 {h} 天" + ("（採用）" if h == 20 else ""), R.early(H=h), h == 20)
    regime("10", s, r0)
    groups("10", s)


def accr():
    s = same(R.lowaccr, "sx_low_accrual")
    r0 = row("1", "採用", s, True)
    row("1", "拿掉應計條件", R.lowaccr(q=0))
    ac, good = R.lowacc(), R.rd() & R.good(.5, .85)
    for nm, a, b in (("應計最高 1/3", 0, 1 / 3), ("中間 1/3", 1 / 3, 2 / 3), ("最低 1/3", 2 / 3, 1.01), ("最低 10%", .9, 1.01)):
        row("2", nm, Sig(good & (ac >= a) & (ac < b), B.surlv(), 40))
    ind = L.revenue()["ind"]
    hv = np.array([any(w in ind.get(c, "") for w in ("半導體", "光電", "航運", "鋼鐵", "塑膠", "水泥", "造紙", "玻璃", "油電")) for c in G["codes"]])[None, :]
    row("3", "不做折舊大的產業", cut(s, ~hv))
    row("3", "只做折舊大的產業", cut(s, hv))
    f, q = Y.F(), Y.bs()
    row("4", "換成現金獲利前 20%", R.cashrev(H=40, q=.8, s=.5))
    row("4", "採用，但現金獲利不在前 20%", cut(s, R.cash() < .8))
    one = pct(Y.qf(np.where(L.income()["ni"] > 0, -div(L.income()["ni"] - q["ocf"], q["ta"]), np.nan)))
    row("5", "改看最近一季的應計", Sig(good & (one >= .8), B.surlv(), 40))
    row("5", "近四季（採用）", s, True)
    for x in (0, .3, .5, .7, .9):
        row("6", f"營收驚喜 ≥ {x:.0%}" + ("（採用）" if x == .5 else ""), R.lowaccr(s=x), x == .5)
    nh, base = B.near(), R.rd() & (ac >= .8) & (R.sq() >= .5)
    for nm, a, b in (("離高點 30% 以上", 0, .7), ("15～30%", .7, .85), ("15% 以內（採用）", .85, 9), ("5% 以內", .95, 9)):
        row("7", nm, Sig(base & (nh >= a) & (nh < b), B.surlv(), 40), "採用" in nm)
    qd = L.only_days(L.q_days().values())
    row("8", "只在財報剛公布時買、抱到下次財報", Sig(qd & (ac >= .8) & R.good(.5, .85), B.surlv(), 62))
    row("8", "每個月營收公布後買（採用）", s, True)
    for nm, sc in (("照營收驚喜排（採用）", None), ("照應計排", ac), ("照成交值排", G["val20"]), ("照現金獲利排", R.cash())):
        row("9", nm, s, sc is None, score=sc)
    groups("10", s)
    regime("10", s, r0)
    del f


def cash():
    fn = lambda **k: R.indlead(**{"k": 99, **k})  # noqa: E731
    s = same(fn, "sx_rev_cash")
    r0 = row("1", "現金獲利前 50%（採用）", s, True)
    nc, c = R.rd() & R.good(.7, .85), R.cash()
    for nm, m in (("不看現金獲利", c >= 0), ("現金獲利後 50%", c < .5), ("前 20%", c >= .8)):
        row("1", nm, Sig(nc & m, B.surlv(), 23))
    f = Y.F()
    row("2", "換成 ROE 前 50%", Sig(nc & (pct(Y.qf(f["roe"])) >= .5), B.surlv(), 23))
    row("2", "換成毛利÷資產前 50%", Sig(nc & (pct(Y.qf(div(f["gp4"], f["ta1"]))) >= .5), B.surlv(), 23))
    row("2", "ROE 高、但現金獲利低", Sig(nc & (pct(Y.qf(f["roe"])) >= .5) & (c < .5), B.surlv(), 23))
    fcf = pct(Y.qf(div(f["ocf4"] + f["icf4"], f["ta1"])))
    row("3", "改看自由現金流（扣掉投資）前 50%", Sig(nc & (fcf >= .5), B.surlv(), 23))
    row("3", "改看現金流÷市值前 50%", Sig(nc & (pct(div(Y.qf(f["ocf4"]), X.cap())) >= .5), B.surlv(), 23))
    nh, bb = B.near(), R.rd() & (c >= .5) & (R.sq() >= .7)
    for nm, a, b in (("離高點 30% 以上", 0, .7), ("15～30%", .7, .85), ("15% 以內（採用）", .85, 9), ("5% 以內", .95, 9)):
        row("4", nm, Sig(bb & (nh >= a) & (nh < b), B.surlv(), 23), "採用" in nm)
    y, ok = yoy_now(), R.rd() & (c >= .5) & (nh >= .85)
    row("5", "不看驚喜，只看年增率最高 30%", Sig(ok & (pct(y) >= .7), y, 23))
    row("5", "採用，年增率 > 0", cut(s, y > 0))
    row("5", "採用，年增率 ≤ 0（衰退變少）", cut(s, y <= 0))
    for h in (10, 15, 23, 30, 40):
        row("6", f"抱 {h} 天" + ("（採用）" if h == 23 else ""), fn(H=h), h == 23)
    for nm, sc in (("照營收驚喜排（採用）", None), ("照現金獲利排", c), ("照成交值排", G["val20"]), ("照離高點近排", nh)):
        row("7", nm, s, sc is None, score=sc)
    row("8", "10 檔（採用）", s, True)
    for n in (15, 20, 30):
        row("8", f"{n} 檔", s, N=n)
    la = same(R.lowaccr, "sx_low_accrual")
    row("9", "拿掉同一天也符合「低應計」的", cut(s, ~la.S))
    ms3 = pct(X.rev_spread(pd.DataFrame(X.sur()).rolling(3, min_periods=3).mean().to_numpy()))
    row("9", "拿掉也符合「連三月驚喜」前 10% 的", cut(s, ~(ms3 >= .9)))
    regime("10", s, r0)
    groups("10", s)


def high():
    fn = lambda **k: R.box(**{"w": 1, **k})  # noqa: E731
    s = same(fn, "sx_newhigh_value")
    r0 = row("1", "120 日新高（採用）", s, True)
    v1 = G["V"] >= 1.5 * sh(G["v20"])
    fund = R.good(1 / 3, .9) & (pct(B.ep()) >= 1 / 3)
    for n in (20, 60, 250):
        row("1", f"{n} 日新高", Sig((G["A"] >= sh(X.hi(n))) & v1 & fund, B.surlv(), 40))
    new = G["A"] >= sh(X.hi(120))
    for k in (0, 1, 2, 3):
        row("2", f"量 ≥ {k} 倍均量" if k else "不看量", Sig(new & (G["V"] >= k * sh(G["v20"])) & fund, B.surlv(), 40))
    e, b0 = pct(B.ep()), new & v1 & R.good(1 / 3, .9)
    for nm, a, b in (("最貴 1/3", -1, 1 / 3), ("中間 1/3", 1 / 3, 2 / 3), ("最便宜 1/3", 2 / 3, 1.01)):
        row("3", nm, Sig(b0 & (e > a) & (e <= b), B.surlv(), 40))
    row("3", "虧損或沒有資料的", Sig(b0 & ~np.isfinite(e), B.surlv(), 40))
    first = ~(rs(np.nan_to_num(sh(new * 1.0)), 20) > 0)
    row("4", "20 天內第一次創高", cut(s, first))
    row("4", "20 天內已經創高過", cut(s, ~first))
    was = rs(s.S * 1.0, 10) > 0
    for nm, m in (("10 天內創高過，回檔 5% 才買", G["AF"] <= .95 * X.hi(20)), ("10 天內創高過，跌到 10 日線以下才買", G["AF"] < X.ma(10))):
        row("5", nm, Sig(was & m, B.surlv(), 40))
    r1 = G["r1"]
    for nm, m in (("當天漲不到 5%", r1 < .05), ("當天漲 5% 以上", r1 >= .05)):
        row("6", nm, cut(s, m))
    for x in (0, 1 / 3, .5, .7):
        row("7", f"營收驚喜 ≥ {x:.0%}" + ("（採用）" if .3 < x < .4 else ""), fn(s=x), .3 < x < .4)
    row("8", "抱滿時間（採用）", s, True)
    row("8", "收盤跌破 20 日線隔天賣", s, cut=G["AF"] < X.ma(20))
    row("8", "收盤跌破 60 日線隔天賣", s, cut=G["AF"] < X.ma(60))
    row("8", "跌回突破前高點隔天賣", s, cut=G["AF"] < .93 * X.hi(20))
    row("8", "固定抱 40 天", s, extend=False)
    r60 = pct(ret(60))
    for nm, m in (("60 日漲幅前 20%", r60 >= .8), ("60 日漲幅 80% 以下", r60 < .8)):
        row("9", nm, cut(s, m))
    regime("10", s, r0)
    groups("10", s)


if __name__ == "__main__":
    L.load()
    F.BENCH.update(L.bench_0050())
    ID = {"early": "sx_early_rev", "accr": "sx_low_accrual", "cash": "sx_rev_cash", "high": "sx_newhigh_value"}
    for a in sys.argv[1:]:
        Q.OUT.clear()
        {"early": early, "accr": accr, "cash": cash, "high": high}[a]()
        (S.OUT / f"ask_{ID[a]}.json").write_text(json.dumps(Q.OUT, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
