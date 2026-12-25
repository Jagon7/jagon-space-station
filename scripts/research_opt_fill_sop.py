#!/usr/bin/env python3
"""
補測策略 SOP 裡其他報告標「未測」的優化點（2026-12-26；只測，不改上線規則；只用現有資料，不抓永豐）
  exday 除息日開盤放空、euphoria 狂歡開盤、mcpre 連跌開低掛單、nhlow 低當沖比新高、momo 動能輪動、
  bigfade 熱門股回吐、luunlock 漲停打開回測、buyback 庫藏股、lunear 貼近漲停才追
樣本內外切點照各策略自己的 Spec；缺 1 分 K 的項目都附逐年涵蓋率。產業＝官方產業別（現在的分類）
輸出 data/research/round7/opt_fill_sop.json；用法（Actions study，要 yahoo_adj）：python scripts/research_opt_fill_sop.py [策略…]
"""
from __future__ import annotations

import gzip
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_opt_fill as OF  # noqa: E402
from bt import costs, validate as V  # noqa: E402
from bt.spec import Result  # noqa: E402

D = N.P.DATA
OUT = D / "research" / "round7" / "opt_fill_sop.json"
G = N.G


def m(res, is_end, start=None):
    """全期／樣本內／樣本外：夏普、每筆、勝率、DD、年化、筆數"""
    out = {}
    for lab, a, b in (("全期", start, None), ("樣本內", start, is_end), ("樣本外", V._next_day(is_end), None)):
        x = V.metrics(res, a, b)
        t = (x or {}).get("trades") or {}
        out[lab] = {"n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"), "sharpe": x.get("sharpe"), "mdd": x.get("mdd"), "ann": V.annual(x)} if x else None
    return out


def grp(trades, f, is_end):
    """逐筆分組的每筆平均 %：{組: {全期, 樣本內, 樣本外: [筆數, 平均, 勝率]}}；f 回 None 的歸「不知道」"""
    d = defaultdict(list)
    for t in trades:
        k = f(t)
        d["不知道" if k is None else k].append(t)
    s = lambda xs: [len(xs), st.mean(x["ret"] for x in xs) * 100, sum(x["ret"] > 0 for x in xs) / len(xs) * 100] if xs else [0]  # noqa: E731
    return {str(k): {"全期": s(v), "樣本內": s([x for x in v if x["in"] <= is_end]), "樣本外": s([x for x in v if x["in"] > is_end])} for k, v in sorted(d.items(), key=lambda z: str(z[0]))}


def dt_res(trades, days):
    """逐筆當沖 → Result（本金＝每天筆數 p90）"""
    pnl, cnt = {d: 0.0 for d in days}, defaultdict(int)
    for t in trades:
        pnl[t["in"]] = pnl.get(t["in"], 0.0) + t["ret"]
        cnt[t["in"]] += 1
    return Result(pnl=pnl, capital=max(1.0, float(np.percentile(list(cnt.values()), 90))), trades=trades)


def jt(x):
    return G["di"][x["in"]], CI[x["code"]]


CI = {c: i for i, c in enumerate(G["codes"])}


def tw_ret():
    tw = G["TW"]
    with np.errstate(invalid="ignore"):
        return np.r_[np.nan, tw[1:] / tw[:-1] - 1]


def bull60():
    F = N.feats()
    with np.errstate(invalid="ignore"):
        return G["TW"] > F["tw_ma60"]


def sox_before():
    """每個台股交易日開盤前最後一個已收盤的費半漲跌（美股日期 < 台股日期）"""
    rows = [(r[0], r[4]) for r in json.loads((D / "research" / "yahoo" / "_SOX.json").read_text(encoding="utf-8"))["d"] if r[4]]
    ds = [r[0] for r in rows]
    import bisect
    out = np.full(len(G["days"]), np.nan)
    for t, d in enumerate(G["days"]):
        k = bisect.bisect_left(ds, d) - 1
        if k >= 1 and (t == 0 or ds[k] >= G["days"][t - 1]):   # 美股休市（沒有新的一晚）→ 不知道
            out[t] = rows[k][1] / rows[k - 1][1] - 1
    return out


def margin_buy(days, codes):
    """個股融資買進（股）；2013 起（hist ＋ recent）"""
    di, ci = {d: i for i, d in enumerate(days)}, {c: i for i, c in enumerate(codes)}
    buy = np.full((len(days), len(codes)), np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        doc = json.loads(gzip.decompress((D / "research" / f).read_bytes()))
        ts = [di.get(d) for d in doc["days"]]
        for c, v in doc["codes"].items():
            j = ci.get(c)
            if j is not None:
                for t, x in zip(ts, v):
                    if t is not None and x and x[1] is not None:
                        buy[t, j] = x[1] * 1000
    return buy


def insti():
    """外資 f、投信 t 買賣超（張）；沒資料的日子 NaN、有資料但沒列到＝0"""
    M = {k: np.full(G["C"].shape, np.nan) for k in "ft"}
    for f in sorted((D / "research" / "swing50").glob("insti_*.json.gz")):
        for d, v in json.loads(gzip.decompress(f.read_bytes())).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            M["f"][t] = M["t"][t] = 0.0
            for c, x in v.items():
                if c in CI:
                    M["f"][t, CI[c]], M["t"][t, CI[c]] = x[0], x[1]
    return M


def rsum(x, n):
    c = np.cumsum(np.nan_to_num(x), 0)
    y = c.copy()
    y[n:] = c[n:] - c[:-n]
    y[np.isnan(x)] = np.nan
    y[:n] = np.nan
    return y


def sectors():
    import research_new_high as nh
    s = nh.sector_map()
    return np.array([s.get(c) or "" for c in G["codes"]])


def peer_mean(x):
    """同產業其他股票（股池內）的平均 x；不含自己、同業少於 3 檔 → NaN"""
    S = sectors()
    U = N.liquid(False) & np.isfinite(x)
    out = np.full(x.shape, np.nan)
    v = np.where(U, x, 0.0)
    for s in set(S) - {""}:
        js = np.flatnonzero(S == s)
        n = U[:, js].sum(1, keepdims=True) - U[:, js]
        with np.errstate(invalid="ignore", divide="ignore"):
            out[:, js] = np.where(n >= 3, (v[:, js].sum(1, keepdims=True) - v[:, js]) / n, np.nan)
    return out


def bars_of(trades):
    import research_m1 as M1
    return M1.load({(t["in"], t["code"]) for t in trades}, G)


def cover(trades, B):
    c = defaultdict(lambda: [0, 0])
    for t in trades:
        c[t["in"][:4]][0] += 1
        c[t["in"][:4]][1] += (t["in"], t["code"]) in B
    return {y: [v[0], round(v[1] / v[0] * 100)] for y, v in sorted(c.items())}


def short_1m(t, b, m_in, m_out=None, stop=0.075):
    """1 分 K 空單：m_in 分鐘那根開盤進、碰昨收 +stop 停損、m_out 分鐘那根開盤出（None＝收盤）；進場前已碰停損 → None"""
    i, j = jt(t)
    sp = G["REF"][i, j] * (1 + stop)
    a = np.flatnonzero(b[:, 0] >= m_in)
    if not len(a) or (b[:a[0], 2] >= sp).any() or b[a[0], 1] >= sp:
        return None
    a = a[0]
    e, z = b[a, 1], (np.flatnonzero(b[:, 0] >= m_out) if m_out is not None else [])
    end = z[0] if len(z) else len(b)
    hit = (b[a:end, 2] >= sp).any()
    x = sp if hit else b[end, 1] if end < len(b) else G["C"][i, j]
    return -(x / e - 1) - costs.cost("stock_daytrade", 1.0)


# ------------------------------------------------------------------ 各策略
def exday():
    import research_dt_exday as X
    sp, p = X.SPEC, X.SPEC.params
    sig, sc = X.signal(p)
    base = X.run(p)
    out = {"現行": m(base, sp.is_end)}
    s, c = sig, sc
    for k in (2, 3, 4):
        s, c = N.prev(s), N.prev(c)
        out[f"除息後第 {k} 天當沖空"] = m(N.dt_sim(s & N.liquid(True), np.nan_to_num(c), "short", stop=("prev", 0.075), top=p["top"], start=sp.start), sp.is_end)
    tr, sox, mb = tw_ret(), sox_before(), margin_buy(G["days"], G["codes"])
    with np.errstate(invalid="ignore", divide="ignore"):
        ms = mb / G["V"]
    f_tw = lambda t: (lambda r: "跌 ≥ 1%" if r <= -0.01 else "漲 ≥ 1%" if r >= 0.01 else "其他")(tr[jt(t)[0] - 1])  # noqa: E731
    f_sx = lambda t: (lambda r: None if np.isnan(r) else "跌 ≥ 1%" if r <= -0.01 else "漲 ≥ 1%" if r >= 0.01 else "其他")(sox[jt(t)[0]])  # noqa: E731
    f_mg = lambda t: (lambda r: None if np.isnan(r) else "< 5%" if r < .05 else "5～15%" if r < .15 else "≥ 15%")(ms[jt(t)[0] - 1, jt(t)[1]])  # noqa: E731
    out["前一天加權"], out["前一晚費半"], out["前一天融資買進佔成交"] = (grp(base.trades, f, sp.is_end) for f in (f_tw, f_sx, f_mg))
    pts = lambda t: (f_tw(t) != "跌 ≥ 1%") + (f_sx(t) != "跌 ≥ 1%") + (f_mg(t) == "< 5%")  # noqa: E731
    out["三個因子加總（各 1 分）"] = grp(base.trades, pts, sp.is_end)
    alld = [d for d in G["days"] if d >= sp.start]
    out["只做 3 分"] = m(dt_res([t for t in base.trades if pts(t) == 3], alld), sp.is_end)
    return out


def euphoria():
    import research_dt_euphoria as X
    import research_dt_panic as PN
    import research_tx_regime as rr
    sp = X.SPEC
    base = X.run(sp.params)
    out = {"現行": m(base, sp.is_end)}
    B = bars_of(base.trades)
    out["1 分 K 涵蓋率（年：[筆數, %]）"] = cover(base.trades, B)
    tx = rr.load_dir(D / "futures" / "day")
    have = [t for t in base.trades if (t["in"], t["code"]) in B]

    def alt(f):
        xs = []
        for t in have:
            r = f(t, B[(t["in"], t["code"])])
            if r is not None:
                xs.append({**t, "ret": float(r)})
        return grp(xs, lambda t: "有 1 分 K", sp.is_end)["有 1 分 K"] if xs else None

    def up915(d):   # 09:00 → 09:15 台指期（日盤第 0 分鐘＝08:45）
        b = tx.get(d) or {}
        return None if 15 not in b or 29 not in b else b[29][3] > b[15][0]
    out["同樣這些有 1 分 K 的筆數：日線口徑"] = grp(have, lambda t: "有 1 分 K", sp.is_end)
    out["沒有 1 分 K 的筆數（2020 起）：日線口徑"] = grp([t for t in base.trades if t["in"] >= "2020" and (t["in"], t["code"]) not in B], lambda t: "沒有 1 分 K", sp.is_end)
    out["1 分 K 口徑：抱到收盤"] = alt(lambda t, b: short_1m(t, b, 0))
    for lab, k in (("09:30", 30), ("10:00", 60), ("11:00", 120), ("12:00", 180)):
        out[f"1 分 K 口徑：{lab} 回補"] = alt(lambda t, b, k=k: short_1m(t, b, 0, k))
    out["1 分 K 口徑：09:15 台指期比 09:00 高就回補"] = alt(lambda t, b: short_1m(t, b, 0, 15 if up915(t["in"]) else None))
    out["09:15 台指期續漲／沒續漲（全部筆數，2020 起有台指 1 分 K）"] = grp(base.trades, lambda t: {None: None, True: "續漲", False: "沒續漲"}[up915(t["in"])], sp.is_end)
    pn = PN.run(PN.SPEC.params)
    d1, d2 = {t["in"] for t in base.trades}, {t["in"] for t in pn.trades}
    out["恐慌開盤"] = m(pn, sp.is_end)
    out["兩個都做"] = m(dt_res(base.trades + pn.trades, [d for d in G["days"] if d >= sp.start]), sp.is_end)
    out["訊號日"] = {"狂歡": len(d1), "恐慌": len(d2), "同一天": len(d1 & d2)}
    return out


def mcpre():
    import research_dt_margincall_pre as X
    sp = X.SPEC
    base = X.run(sp.params)
    M = insti()
    with np.errstate(invalid="ignore", divide="ignore"):
        s3 = {k: rsum(M[k], 3) * 1000 / rsum(np.where(np.isnan(G["V"]), 0, G["V"]), 3) for k in "ft"}
    at = lambda a, t: a[jt(t)[0] - 1, jt(t)[1]]  # noqa: E731
    b = lambda x: None if np.isnan(x) else "賣超 ≥ 3%" if x <= -.03 else "買超" if x > 0 else "0 或小賣"  # noqa: E731
    out = {"現行": m(base, sp.is_end), "投信近 3 天買賣超佔成交": grp(base.trades, lambda t: b(at(s3["t"], t)), sp.is_end),
           "外資近 3 天買賣超佔成交": grp(base.trades, lambda t: b(at(s3["f"], t)), sp.is_end)}
    hold = sorted((D / "research" / "holders_hist").glob("20*.json.gz"))
    out["散戶持股比例資料"] = {"從": hold[0].name[:10], "到": hold[-1].name[:10], "這段期間的交易筆數": sum(t["in"] > hold[0].name[:10] for t in base.trades)}
    with np.errstate(invalid="ignore"):
        vol20 = np.sqrt(np.maximum(0, N.P.rmean(N.feats()["r1"] ** 2, 20)))
    vv = [at(vol20, t) for t in base.trades if t["in"] <= sp.is_end]
    md = float(np.nanmedian(vv))
    out["20 日波動（樣本內中位數切）"] = {"切點 %": md * 100, **grp(base.trades, lambda t: None if np.isnan(at(vol20, t)) else "高" if at(vol20, t) >= md else "低", sp.is_end)}
    return out


def nhlow():
    import research_nh_lowdt as X
    import research_scorecard as S
    sp, p = X.SPEC, X.SPEC.params
    s, sc = X.signal(p)
    go = lambda sig, **k: N.sw_sim(sig, sc, H=p["H"], N=10, start=sp.start, **k)  # noqa: E731
    base = go(s)
    out = {"現行（研究版：隔天開盤買、20 天、不停損）": m(base, sp.is_end)}
    out["加權在季線上才開新倉"] = m(go(s, gate=bull60()), sp.is_end)
    M = insti()
    with np.errstate(invalid="ignore"):
        f5, t5 = rsum(M["f"], 5), rsum(M["t"], 5)
        out["外資近 5 天買超才買"] = m(go(s & (f5 > 0)), sp.is_end)
        out["投信近 5 天買超才買"] = m(go(s & (t5 > 0)), sp.is_end)
        out["外資＋投信近 5 天合計買超才買"] = m(go(s & (f5 + t5 > 0)), sp.is_end)
        pr = peer_mean(N.feats()["r20"])
        med = np.nanmedian(np.where(N.liquid(False), N.feats()["r20"], np.nan), axis=1)[:, None]
        out["同產業其他股票 20 日漲幅 > 全市場中位才買"] = m(go(s & (pr > med)), sp.is_end)
        out["同產業 20 日漲幅 ≤ 全市場中位才買"] = m(go(s & (pr <= med)), sp.is_end)
    mon = np.array([d[:7] for d in G["days"]])
    last = np.r_[mon[1:] != mon[:-1], False]
    out["改月頻：只在每月最後一個交易日選股"] = m(go(s & last[:, None]), sp.is_end)
    r20 = np.array([s[max(0, t - 19):t + 1].any(0) for t in range(len(s))]) & last[:, None] & N.liquid(False)
    out["改月頻：月底買近 20 天出現過訊號的"] = m(go(r20), sp.is_end)
    nh = [(t["code"], t["path"][0][0], t["path"][-1][0]) for t in S.newhigh_trades()]
    held = defaultdict(list)
    for c, a, b in nh:
        held[c].append((a, b))
    f = lambda t: "創新高動能同時持有" if any(a <= t["out"] and t["in"] <= b for a, b in held[t["code"]]) else "沒重疊"  # noqa: E731
    out["和創新高動能重疊"] = grp(base.trades, f, sp.is_end)
    return out


def momo():
    import research_momo_rotation as R
    import research_momo_sop as X
    sp = X.SPEC
    X._prep()
    p, IS = {**sp.params, "vol": 0.4}, sp.is_end
    out = {"現行（週二、40% 波動控制）": m(X.run(p), IS)}
    RG = R.G
    cfg0 = {**X.LIVE}

    def go(vol=0.4, **k):
        eq, tr = R.sim({**cfg0, **k})
        tr = [{"in": a, "out": b, "code": c, "ret": r, "hold": h} for a, b, c, r, h in tr]
        ws = None
        if vol:
            eq, ws = X.volscale(eq, vol, 1.0)
        return Result(eq=eq, trades=tr, expo=ws)
    tw = np.array([np.nan if x is None else x for x in RG["tw"]], float)
    r1 = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    b0, rk0 = R.bull, R.ranked
    R.bull = lambda cfg, t: b0(cfg, t) and not r1[t] <= -0.01
    out["當天加權跌 ≥ 1%、隔天不買新股"] = m(go(), IS)
    R.bull = b0
    for n in (1, 2, 3):
        out[f"同產業最多 {n} 檔"] = m(go(seccap=n), IS)
    mb = margin_buy(RG["days"], RG["codes"])
    with np.errstate(invalid="ignore", divide="ignore"):
        ms = mb * RG["raw"] / RG["V"]   # V 是成交金額
    out["融資資料涵蓋（入選股票日 %）"] = float(np.isfinite(ms[RG["nh5"] & RG["univ"]]).mean() * 100)
    R.ranked = lambda cfg, t, rnd=None: [x for x in rk0(cfg, t, rnd) if not ms[t, x] >= 0.15]
    out["排除融資買進佔成交 ≥ 15%"] = m(go(), IS)
    R.ranked = lambda cfg, t, rnd=None: [x for x in rk0(cfg, t, rnd) if not ms[t, x] >= 0.05]
    out["排除融資買進佔成交 ≥ 5%"] = m(go(), IS)
    R.ranked = rk0
    base = X.run(p)
    out["現行逐筆：進場前一天融資買進佔成交"] = grp(base.trades, lambda t: (lambda x: None if np.isnan(x) else "< 5%" if x < .05 else "5～15%" if x < .15 else "≥ 15%")(
        ms[RG["di"][t["in"]] - 1 if "di" in RG else RG["days"].index(t["in"]) - 1, list(RG["codes"]).index(t["code"])]), IS)
    # 台指期避險：股票不動，放空 (1−w) 的台指期；w 同 volscale；台指期換口成本 0.02%（單邊，近似）
    raw = X.run({**p, "vol": 0})
    _, ws = X.volscale(raw.eq, 0.4, 1.0)
    ds, tv, v, eq, pw = sorted(raw.eq), dict(zip(RG["days"], tw)), 1.0, {}, 1.0
    for a, b in zip(ds, ds[1:]):
        w = ws[a]
        v *= 1 + raw.eq[b] / raw.eq[a] - 1 - (1 - w) * (tv[b] / tv[a] - 1) - abs(w - pw) * 0.0002
        pw, eq[b] = w, v
    out["不減碼、改放空台指期避險"] = m(Result(eq={ds[0]: 1.0, **eq}, trades=raw.trades), IS)
    out["不控制波動（對照）"] = m(raw, IS)
    out["平均避險比例 %"] = (1 - st.mean(ws.values())) * 100
    # 13:25 名單沒有歷史（1 分 K 不是全市場），用收盤價排名近似
    out["收盤價排名、當天收盤買賣（近似 13:25）"] = m(go(px="close"), IS)
    out["收盤價排名、收盤買、隔天開盤賣（近似 13:25）"] = m(go(px="mix"), IS)
    return out


def bigfade():
    import research_dt_bigfade as X
    sp = X.SPEC
    base = X.run(sp.params)
    B = bars_of(base.trades)
    out = {"現行": m(base, sp.is_end), "1 分 K 涵蓋率（年：[筆數, %]）": cover(base.trades, B)}
    have = [t for t in base.trades if (t["in"], t["code"]) in B]
    alld = [d for d in G["days"] if d >= "2020-03-02"]
    out["有 1 分 K 的：日線開盤價口徑"] = m(dt_res(have, alld), "2023-12-31")
    for k in (0, 1, 5, 20):
        xs = [(t, short_1m(t, B[(t["in"], t["code"])], k)) for t in have]
        out[f"有 1 分 K 的：09:{k:02d} 空"] = m(dt_res([{**t, "ret": float(r)} for t, r in xs if r is not None], alld), "2023-12-31")
    pm = peer_mean(N.feats()["r1"])

    def f(t):
        x = pm[jt(t)[0] - 1, jt(t)[1]]
        return None if np.isnan(x) else "同業平均漲 ≥ 2%" if x >= .02 else "同業漲 0～2%" if x >= 0 else "同業平均跌（個股獨漲）"
    out["前一天同產業其他股票平均漲跌"] = grp(base.trades, f, sp.is_end)
    alld = [d for d in G["days"] if d >= sp.start]
    out["不做同業漲 ≥ 2% 的"] = m(dt_res([t for t in base.trades if f(t) != "同業平均漲 ≥ 2%"], alld), sp.is_end)
    return out


def luunlock():
    import limitup_lock as LL
    import research_sw_luchase as L
    import research_sw_luunlock as X
    sp = X.SPEC
    base = X.run(sp.params)
    D0, F = L.data(), N.feats()
    out = {"現行": m(base, sp.is_end)}
    info = {}
    for t in base.trades:
        i, j = jt(t)
        b = D0["b0"].get((t["in"], t["code"]))
        z = L.trade_unlock(b, i, j, t["code"], sp.params["k"], sp.params["x"], None, 0, 0)
        if z is None:
            continue
        k = int(np.searchsorted(b[:, 0], z[0]))
        lk = b[:k, 3] >= b[:, 2].max() * (1 - 1e-4)
        info[(t["in"], t["code"])] = (int((lk[:-1] & ~lk[1:]).sum()), float(b[:k, 5].sum()) if b.shape[1] > 5 else None)
    q = lambda t: info.get((t["in"], t["code"]), (None, None))  # noqa: E731
    out["進場前打開過幾次"] = grp(base.trades, lambda t: None if q(t)[0] is None else "1 次" if q(t)[0] <= 1 else "2～3 次" if q(t)[0] <= 3 else "4 次以上", sp.is_end)
    recs = {}
    for f in sorted((D / "research" / "limitup_brokers").glob("20*.json")):
        recs.update(json.loads(f.read_text(encoding="utf-8")))

    def br(day, c):
        r = recs.get(f"{day}|{c}")
        x = LL.features(r) if r else None
        return None if not x else "隔日沖大戶占買超 ≥ 30%" if x["big"] >= .3 else "< 30%"
    out["前一天也漲停的：前一天隔日沖分點"] = grp([t for t in base.trades if G["C"][jt(t)[0] - 1, jt(t)[1]] >= F["lu"][jt(t)[0] - 1, jt(t)[1]] - 1e-9],
                                    lambda t: br(G["days"][jt(t)[0] - 1], t["code"]), sp.is_end)
    out["當天鎖回的：當天隔日沖分點（盤後才知道）"] = grp([t for t in base.trades if G["C"][jt(t)] >= F["lu"][jt(t)] - 1e-9], lambda t: br(t["in"], t["code"]), sp.is_end)
    return out


def buyback():
    import research_sw_buyback as X
    sp, p = X.SPEC, X.SPEC.params
    F = N.feats()
    sig = X.signal()
    sc = np.nan_to_num(-F["r20"])
    go = lambda s, **k: N.sw_sim(s, sc, H=p["H"], N=p["N"], start=sp.start, **k)  # noqa: E731
    base = go(sig)
    out = {"現行": m(base, sp.is_end)}
    sh = json.loads((D / "strategy" / "shares.json").read_text(encoding="utf-8"))["shares"]
    irb = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((D / "insider" / "irb").glob("20*.json"))}
    rows = json.loads((D / "fund" / "buyback.json").read_text(encoding="utf-8"))
    iso = lambda s: (lambda y, mo, d: f"{int(y) + 1911:04d}-{int(mo):02d}-{int(d):02d}")(*s.split("/"))  # noqa: E731
    pct, cap, exe, ins = (np.full(sig.shape, np.nan) for _ in range(4))
    for x in rows:
        try:
            ad = iso(x[3])
        except (ValueError, AttributeError):
            continue
        t = next((k for k, dd in enumerate(G["days"]) if dd >= ad), None)
        j = CI.get(x[0])
        if t is None or j is None:
            continue
        if x[5] and sh.get(x[0]):
            pct[t, j] = x[5] / sh[x[0]] * 100
        if x[7]:
            cap[t, j] = x[7] / G["C"][t, j]
        old = [(iso(y[9]), y) for y in rows if y[0] == x[0] and y[9] and y[5] and y[11] is not None]
        old = [y for d, y in sorted(old, key=lambda z: z[0]) if d < ad]
        if old:
            exe[t, j] = old[-1][11] / old[-1][5] * 100
        # 內部人月申報次月 15 日前公布：15 日後用上個月，之前用上上個月
        y_, mo = int(ad[:4]), int(ad[5:7]) - (1 if int(ad[8:]) > 15 else 2)
        k = f"{y_ - (mo <= 0):04d}-{mo + 12 * (mo <= 0):02d}"
        if k in irb:
            v = irb[k].get(x[0])
            ins[t, j] = (v[2] or 0) - (v[3] or 0) if v else 0.0
    at = lambda a: (lambda t: a[jt(t)[0] - 1, jt(t)[1]])  # noqa: E731

    def cut(a, cuts, unit=""):
        def f(t):
            v = at(a)(t)
            if np.isnan(v):
                return None
            for k, c in enumerate(cuts):
                if v < c:
                    return f"{k}：< {c}{unit}"
            return f"{len(cuts)}：≥ {cuts[-1]}{unit}"
        return grp(base.trades, f, sp.is_end)
    out["預定買回佔股本"], out["價格上限 ÷ 公告日收盤"] = cut(pct, (0.5, 1, 2), "%"), cut(cap, (1.2, 1.4, 1.6), " 倍")
    out["上次宣告的執行率（買回 ÷ 預定）"] = cut(exe, (50, 90), "%")
    out["董監事上次申報月淨買賣"] = grp(base.trades, lambda t: (lambda v: None if np.isnan(v) else "淨買" if v > 0 else "淨賣" if v < 0 else "沒動")(at(ins)(t)), sp.is_end)
    with np.errstate(invalid="ignore"):
        out["只做佔股本 ≥ 1%"] = m(go(sig & (pct >= 1)), sp.is_end)
        out["只做價格上限 ≥ 1.4 倍"] = m(go(sig & (cap >= 1.4)), sp.is_end)
        out["只做董監事淨買的"] = m(go(sig & (ins > 0)), sp.is_end)
    bl = bull60()
    out["加權在季線下才做"], out["加權在季線上才做"] = m(go(sig & ~bl[:, None]), sp.is_end), m(go(sig & bl[:, None]), sp.is_end)
    out["公告當天收盤就買（假設盤中就知道，偏樂觀）"] = m(go(sig, entry="close"), sp.is_end)
    out["公告隔天收盤買"] = m(go(N.prev(sig), entry="close"), sp.is_end)
    s = sig
    for k in range(2, 6):   # 現行＝公告隔天（第 1 天）開盤買
        s = N.prev(s)
        out[f"公告後第 {k} 天開盤買"] = m(go(s & N.liquid(False)), sp.is_end)
    return out


def lunear():
    import research_m1 as M1
    import research_sw_luchase as LC
    import research_sw_luchase_near as X
    sp = X.SPEC
    base = X.run(sp.params)
    bl, sox = bull60(), sox_before()
    out = {"現行": m(base, sp.is_end)}
    f = lambda t: "季線上" if bl[jt(t)[0] - 1] else "季線下"  # noqa: E731
    out["前一天加權"] = grp(base.trades, f, sp.is_end)
    alld = [d for d in G["days"] if d >= sp.start]

    def res(tr):
        pnl, cnt = {d: 0.0 for d in alld}, defaultdict(int)
        for t in tr:
            pnl[t["out"]] = pnl.get(t["out"], 0.0) + t["ret"]
            cnt[t["in"]] += 1
        return Result(pnl=pnl, capital=max(1.0, float(np.percentile(list(cnt.values()), 90))), trades=tr)
    out["季線上才做"] = m(res([t for t in base.trades if f(t) == "季線上"]), sp.is_end)
    b1, K = LC.data()["b1"], G["K"]
    P1 = {}
    for t in base.trades:
        if t["hold"]:
            i, j = jt(t)
            b = b1.get((G["days"][i + 1], t["code"]))
            p5 = M1.price_at(b, 5) if b is not None else np.nan
            o = G["O"][i + 1, j]
            if np.isfinite(p5) and np.isfinite(o):
                P1[id(t)] = (1 + t["ret"] + costs.cost("stock_swing", 1.0)) * o / p5 - 1 - costs.cost("stock_swing", 1.0)
    held = [t for t in base.trades if id(t) in P1]
    g = lambda t: (lambda r: None if np.isnan(r) else "費半跌 ≥ 1%" if r <= -.01 else "費半漲 ≥ 1%" if r >= .01 else "其他")(sox[jt(t)[0] + 1])  # noqa: E731
    out["抱隔天：09:05 賣"] = grp(held, g, sp.is_end)
    out["抱隔天：開盤就賣"] = grp([{**t, "ret": P1[id(t)]} for t in held], g, sp.is_end)
    sw = lambda c: res([{**t, "ret": P1[id(t)]} if id(t) in P1 and c(t) else t for t in base.trades])  # noqa: E731
    out["全部改開盤賣"], out["費半跌 ≥ 1% 才改開盤賣"] = m(sw(lambda t: True), sp.is_end), m(sw(lambda t: g(t) == "費半跌 ≥ 1%"), sp.is_end)
    out["費半沒漲 ≥ 1% 就開盤賣"] = m(sw(lambda t: g(t) != "費半漲 ≥ 1%"), sp.is_end)
    return out


def main():
    fns = {"exday": exday, "euphoria": euphoria, "mcpre": mcpre, "nhlow": nhlow, "momo": momo, "bigfade": bigfade, "luunlock": luunlock,
           "buyback": buyback, "lunear": lunear}
    for k in sys.argv[1:] or fns:
        r = OF.rnd4(fns[k]())
        res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        res[k] = r
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(k, json.dumps(r, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
