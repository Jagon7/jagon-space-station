#!/usr/bin/env python3
"""
每日深度研究 2026-12-26：族群齊跌隔天當沖做多（dt_grouprebound）

現象掃描（scripts/research_phenomena.py margin_redeem 1,302 格、group_drop 1,062 格、solo_drop 1,062 格，共 3,426 格）：
  margin_redeem 沒有現象；group_drop 隔天開→收 不加條件 樣本內 t +6.8，是全部格子裡最高的 → 直接用不加條件的事件，不挑分層
  （掃描表同時列出樣本外 +0.26%，挑的時候看得到 → 樣本外不乾淨；3 天以上樣本外已經歸零，所以不做波段）
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；own −4%、grp −3%、top 5，鄰近 own −3／−4／−6%、grp −2／−3／−4%、top 3／5／10
  同一天太多檔時 20 日均成交大的優先（好成交，不是看報酬挑的）；處置中不能當沖 → 不做；本體不設停損，停損當變體測
  最重要的對照：單獨大跌（同族群沒跌）、同族群沒跌的股票、用當時的股價相關性找同伴（避開「今天的族群分類」的前視偏差）
用法：python scripts/research_ideas_20261226.py
輸出：docs/research/dt_grouprebound.md、data/research/ideas/20261226_dt.json
"""
from __future__ import annotations

import bisect
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：處置、錯價過濾、事件統計、逐筆檢查
import research_ideas_20261225 as D25  # noqa: E402  共用：官方日線、1 分 K 比對
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b, sh = N.G, PH.b, PH._shift
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261226_dt.json"

DT = Spec(
    id="dt_grouprebound", name="族群齊跌隔天做多（個股跌 ≥ 4%、同族群平均跌 ≥ 3%，當沖多）", kind="daytrade",
    idea="大盤沒有大跌，但某個族群整群重挫，代表題材資金一起撤出，好壞一起賣。賣壓多半在當天和隔天開盤用完 → 隔天開盤買、收盤賣。",
    economics="誰虧錢給你：重倉同一題材、隔天開盤急著停損或被追繳的融資戶和短線客，不管價格都要賣。"
              "為什麼沒被套利掉：剛重挫的族群沒人敢接，可能是真的產業壞消息，隔天續跌會很痛；當沖成本 0.23% 吃掉一部分。"
              "什麼情況會失效：整群下跌是因為產業基本面真的變壞；太多人搶反彈，開盤價已經先反映。",
    hypothesis="族群一起跌是擁擠資金撤出（流動性），不是個別壞消息，隔天開盤的賣壓過頭、盤中彈回",
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；進場日不在處置中",
    entry="當天跌 ≥ own、同族群（MoneyDJ 細分類，至少 4 檔其他成員）其他股票平均跌 ≥ grp、加權當天跌幅 < 1%（收盤後知道）"
          "→ 隔天開盤買；開盤漲停買不到；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤賣（收跌停賣不掉 → 隔天開盤）", stop="本體不設停損（開盤價 −3%、−5% 當變體測）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天晚上決定、開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/industry/moneydj.json（MoneyDJ 細分類，2026-12-06 的版本 → 拿來回測過去有前視偏差）",
          "data/research/disposal_hist.json（處置公告，2012 起）"],
    start="2014-07-01", is_end=IS_END, params={"own": -0.04, "grp": -0.03, "top": 5},
    grid={"own": [-0.03, -0.04, -0.06], "grp": [-0.02, -0.03, -0.04], "top": [3, 5, 10]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；沒有訊號的日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261226.py",
    oos_clean=False, notes=["用樣本內 t 最高的格子（不加條件），但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,426 格"])


# ------------------------------------------------------------------ 訊號
def corr_peer(k: int = 10, n: int = 120) -> np.ndarray:
    """同伴改用「當時」的資料：每月第一個交易日，用前 n 天報酬（扣掉當天股池平均）相關最高的 k 檔，套用到整個月"""
    if "CP" in G:
        return G["CP"]
    F, U = N.feats(), N.liquid(False)
    r = np.where(np.isfinite(F["r1"]) & ~G["BAD"], F["r1"], np.nan)
    with np.errstate(invalid="ignore"):
        x = r - np.nanmean(np.where(U, r, np.nan), axis=1, keepdims=True)
    mon = np.array([d[:7] for d in G["days"]])
    st = np.r_[0, np.flatnonzero(mon[1:] != mon[:-1]) + 1, len(mon)]
    out = np.full(r.shape, np.nan)
    for a, z in zip(st[:-1], st[1:]):
        if a < n + 1:
            continue
        w = x[a - n:a]
        js = np.flatnonzero(U[a - 1] & (np.isfinite(w).sum(0) >= n * 0.9))
        if len(js) < 50:
            continue
        w = np.nan_to_num(w[:, js])
        w = (w - w.mean(0)) / np.maximum(w.std(0), 1e-9)
        c = w.T @ w / n
        np.fill_diagonal(c, -9)
        top = np.argpartition(-c, k, axis=1)[:, :k]
        with np.errstate(invalid="ignore"):
            out[a:z][:, js] = np.nanmean(np.nan_to_num(r[a:z][:, js])[:, top], axis=2)
    G["CP"] = out
    return out


def ev(own=-0.04, grp=-0.03, mode="group", calm=-0.01, peer="mdj") -> np.ndarray:
    """mode：group 齊跌（本體）；solo 同族群平均跌幅 < 1%；any 不看族群；stay 同族群跌 ≥ grp、自己跌幅 < 1%（沒跟著跌的）"""
    r, p = N.feats()["r1"], PH.peer_ret() if peer == "mdj" else corr_peer()
    with np.errstate(invalid="ignore"):
        m = {"group": (r <= own) & (p <= grp), "solo": (r <= own) & (p > -0.01), "any": r <= own, "stay": (r > -0.01) & (p <= grp)}[mode]
        if calm is not None:
            m = m & ~PH._crash_day(calm)[:, None]
    return b(m) & N.liquid(False) & D24.clean(1)


def cond(name: str) -> np.ndarray:
    F, O, C = N.feats(), G["O"], G["C"]
    one = np.ones(C.shape, bool)
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        if name in ("gapup", "gapdn", "gapdn3"):
            g = np.vstack([O[1:] / G["REF"][1:] - 1, np.full((1, C.shape[1]), np.nan)])
            return b({"gapup": g > 0, "gapdn": g <= 0, "gapdn3": g <= -0.03}[name])
        if name in ("first", "again"):
            q = ev()
            seen = np.zeros(q.shape, bool)
            for d in range(1, 6):
                seen[d:] |= q[:-d]
            return ~seen if name == "first" else seen
        if name in ("mgcut", "mgup"):
            M = np.where(np.isfinite(PH.margin_flow()[0]), PH.margin_flow()[0], np.nan)     # 前一天餘額，比較保守
            ch = M / sh(M, 5) - 1
            return b(ch <= -0.05 if name == "mgcut" else ch >= 0.05)
        return b({"nodisp": ~D24.next_disposal(), "up": (tw > F["tw_ma60"])[:, None] & one, "down": (tw <= F["tw_ma60"])[:, None] & one,
                  "twup": (tw >= sh(tw[:, None])[:, 0])[:, None] & one, "ld": C <= F["ld"], "nold": C > F["ld"], "val10": F["val20"] >= 1e9,
                  "val2": F["val20"] < 2e8, "r20up": F["r20"] > 0, "r20dn": F["r20"] <= 0, "vol2": G["V"] >= 2 * F["v20p"],
                  "disp20": recent_disp()}[name])


def recent_disp() -> np.ndarray:
    """近 20 天內處置過"""
    D = D24.in_disposal()
    x = np.zeros(D.shape, bool)
    for d in range(0, 21):
        x[d:] |= D[:len(D) - d]
    return x


def score(rank="val"):
    F = N.feats()
    x = {"val": F["val20"], "small": -F["val20"], "drop": -F["r1"], "peer": -PH.peer_ret(), "r20": F["r20"]}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=("nodisp",), stop=None, rank="val", lag=0, side="long", **kw):
    S = ev(p["own"], p["grp"], **kw)
    for f in flt:
        S = S & cond(f)
    sg, sc = N.prev(S), N.prev(score(rank))
    for _ in range(lag):
        sg, sc = N.prev(sg), N.prev(sc)
    r = N.dt_sim(sg, sc, side, cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "多" if side == "long" else "空"
    return r


# ------------------------------------------------------------------ 事件層級的檢查（全部事件，不經過最多 5 檔的限制）
def event_checks() -> dict:
    O, H, L, C, K, A, VAL, BAD = (G[k] for k in ("O", "H", "L", "C", "K", "A", "VAL", "BAD"))
    F, T, X = N.feats(), len(G["C"]), {}
    t0 = bisect.bisect_left(G["days"], DT.start)
    with np.errstate(invalid="ignore", divide="ignore"):
        oc = C / O - 1
    u = N.prev(N.liquid(False)) & ~BAD
    with np.errstate(invalid="ignore"):
        pool = np.nanmean(np.where(u & np.isfinite(oc), oc, np.nan), axis=1)

    def pick(m, lag=1):
        m = m & cond("nodisp")
        m[:t0] = False
        t, j = np.nonzero(m)
        k = t + lag < T
        t, j = t[k], j[k]
        with np.errstate(invalid="ignore"):
            lu = b(O[t + lag, j] >= F["lu"][t + lag, j] - 1e-9)
        ok = ~BAD[t + lag, j] & ~lu
        return t[ok], j[ok], int(lu.sum()), len(t)

    def put(lab, m, lag=1):
        t, j, nlu, n0 = pick(m.copy(), lag)
        r = oc[t + lag, j]
        X[lab] = {"毛報酬": D24.stat(t, r), "減同日股池": D24.stat(t, r - pool[t + lag])}
        return t, j, nlu, n0

    E = ev()
    t, j, nlu, n0 = put("採用版（全部事件）", E)
    X["事件數"] = {"全部": n0, "開盤漲停買不到": nlu, "有事件的天數": int(len(np.unique(t))), "一天最多幾檔": int(np.bincount(t).max())}
    r = oc[t + 1, j]
    d = np.array(G["days"])[t]
    X["逐年毛報酬"] = {y: {"n": int(np.char.startswith(d, y).sum()), "天數": int(len(np.unique(t[np.char.startswith(d, y)]))),
                      "avg": float(np.nanmean(r[np.char.startswith(d, y)])) * 100} for y in sorted({x[:4] for x in d})}
    with np.errstate(invalid="ignore"):
        gap = O[t + 1, j] / G["REF"][t + 1, j] - 1
        typ = (H + L + C) / 3
        X["隔天開盤跳空"] = D24.stat(t, gap)
        X["用當天均價進場"] = D24.stat(t, C[t + 1, j] / typ[t + 1, j] - 1)
        X["從前一天收盤抱到隔天收盤"] = D24.stat(t, A[t + 1, j] / A[t, j] - 1)
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
    X["進場日成交金額（萬元）"] = {"全部": q(VAL[t + 1, j]), "2023 起": q(VAL[t + 1, j][d >= "2023"])}
    for lab, m in (("單獨大跌（同族群沒跌）", ev(mode="solo")), ("同族群齊跌、自己沒跌", ev(mode="stay")), ("不看族群，只看自己跌", ev(mode="any")),
                   ("同伴改用當時的股價相關性", ev(peer="corr")), ("大盤急殺日也算", ev(calm=None))):
        put("對照：" + lab, m)
    put("晚一天才進場（第 2 天開→收）", E, 2)
    put("晚兩天才進場（第 3 天開→收）", E, 3)
    for n in ("gapup", "gapdn", "gapdn3", "first", "again", "mgcut", "mgup", "up", "down", "ld", "nold", "val10", "val2", "r20up", "r20dn", "vol2", "disp20"):
        put("分組：" + n, E & cond(n))
    # 一多一空：做多齊跌、做空同一天單獨大跌的（兩邊每天各自先平均；沒算成本）
    ts, js, *_ = pick(ev(mode="solo"))
    a = {x: np.nanmean(r[t == x]) for x in np.unique(t)}
    z = {x: np.nanmean(oc[ts + 1, js][ts == x]) for x in np.unique(ts)}
    k = sorted(set(a) & set(z))
    X["一多一空（齊跌 − 同日單獨大跌）"] = D24.stat(np.array(k), np.array([a[x] - z[x] for x in k]))
    # 集中在哪些日子、哪些族群
    ind = D24.industries()
    names = np.array([ind.get(G["codes"][x], "不知道") for x in j])
    X["產業分組（≥ 100 筆）"] = {g: D24.stat(t[names == g], r[names == g]) for g in sorted(set(names)) if (names == g).sum() >= 100}
    s = np.array(sorted(a.values()))
    X["每天先平均"] = {"天數": len(s), "平均%": float(s.mean() * 100), "拿掉最好 5% 的天後%": float(s[:-max(1, len(s) // 20)].mean() * 100)}
    return X


VAR = [("對照：單獨大跌（同族群平均跌幅 < 1%）", {"mode": "solo"}), ("對照：不看族群", {"mode": "any"}), ("對照：同族群齊跌、自己跌幅 < 1%", {"mode": "stay"}),
       ("同伴改用當時的股價相關性（沒有前視偏差）", {"peer": "corr"}), ("大盤急殺日也做", {"calm": None}), ("只在加權收紅那天做", {"flt": ("nodisp", "twup")}),
       ("晚一天才進場", {"lag": 1}), ("只做開低或平", {"flt": ("nodisp", "gapdn")}), ("只做開高", {"flt": ("nodisp", "gapup")}),
       ("開低 ≥ 3% 才做", {"flt": ("nodisp", "gapdn3")}), ("只做收跌停的", {"flt": ("nodisp", "ld")}), ("只做沒收跌停的", {"flt": ("nodisp", "nold")}),
       ("只在加權季線上", {"flt": ("nodisp", "up")}), ("只在加權季線下", {"flt": ("nodisp", "down")}), ("只做融資 5 天減 ≥ 5%", {"flt": ("nodisp", "mgcut")}),
       ("5 天內第一次齊跌", {"flt": ("nodisp", "first")}), ("5 天內不是第一次", {"flt": ("nodisp", "again")}), ("只做 20 日均成交 ≥ 10 億", {"flt": ("nodisp", "val10")}),
       ("停損：開盤價 −3%", {"stop": ("open", 0.03)}), ("停損：開盤價 −5%", {"stop": ("open", 0.05)}), ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}),
       ("改成跌最多的優先", {"rank": "drop"}), ("改成族群跌最多的優先", {"rank": "peer"}), ("改成成交值小的優先", {"rank": "small"}),
       ("反過來：隔天開盤放空（停損昨收 +7.5%）", {"side": "short", "stop": ("prev", 0.075)})]


def main():
    X, res = event_checks(), {}
    for label, kw in VAR:
        r = run(DT.params, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(DT.params)
    X["組合逐筆"] = D24.trade_checks(base, 1)
    X["官方日線比對"] = D25.official(base)
    X["1 分 K 比對（09:01 價格比開盤高＝買得比較貴）"] = D25.m1_check(base)
    mine = {(x["code"], x["in"]) for x in base.trades}
    for f in sorted((N.P.DATA / "research" / "reports").glob("dt_*_trades.csv")):        # 和其他當沖研究同日同檔的比例
        if DT.id in f.name:
            continue
        o = {tuple(r.split(",")[i] for i in (0, 3)) for r in f.read_text(encoding="utf-8-sig").splitlines()[1:] if r.count(",") > 3}
        X.setdefault("同日同檔的比例", {})[f.name[:-11]] = len(mine & o) / max(1, len(mine))
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "（判讀中，數字見下表）", "opt": [("、".join(f"{k} {'／'.join(map(str, v))}" for k, v in DT.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "（判讀中）", "cases": cs}
    oc = X["官方日線比對"]
    N.main_for(DT, run, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    main()
