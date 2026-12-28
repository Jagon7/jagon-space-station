#!/usr/bin/env python3
"""
每日深度研究 2026-12-29：外資急賣、投信同一天在買，隔天開盤買抱 20 天（sw_fdumptrust）

現象掃描（scripts/research_phenomena.py foreign_dump、foreign_grab、trust_dump，各 1,062 格、共 3,186 格）：
  事前假設「外資整體大賣日＝被迫撤資會彈回、單獨倒一檔＝有消息會續弱」不成立（兩邊 20 天超額 +0.87%／+0.65%，同方向）
  外資急賣通過 14 格，7 格有「投信同一天買超」；單層只有它通過：20 天超額樣本內 +1.52%（t 4.3、月 t 3.5）、樣本外 +0.41%（t 1.5）
格子只用樣本內 t 挑（單層、不加大盤條件），但掃描表同時列出樣本外 → 標樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；share 20%、tr 0（投信買超 > 0）、H 20、10 格；鄰近 share 15／20／30%、tr 0／1／3%、H 10／20／30
  太多檔時 20 日均成交大的優先；本體不設停損（停損當變體）
  最重要的反問：是不是只是「跌 3% 的股票本來就會彈」？→ 比同一天、跌幅、20 天走勢、成交值最像、但外資沒有急賣的 5 檔
用法：python scripts/research_ideas_20261229.py
輸出：docs/research/sw_fdumptrust.md、data/research/ideas/20261229_sw.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：錯價過濾、事件統計、逐筆檢查
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261229_sw.json"
SURV = "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差，做多的回測可能偏樂觀（推測，影響多大不知道）"

SW = Spec(
    id="sw_fdumptrust", name="外資急賣、投信同一天買超（跌 3% 以上，抱 20 天）", kind="swing",
    idea="外資一天賣掉成交量兩成以上、把股價壓低 3% 以上，但同一天投信在買 → 隔天開盤買，抱 20 個交易日收盤賣。",
    economics="誰虧錢給你：急著賣、不計價格的外資，付出衝擊成本。"
              "為什麼沒被套利掉：接手要扛好幾天的續賣，投信有持股上限、一般人不敢在外資大賣時進場。"
              "什麼情況會失效：外資真的有壞消息；投信的買盤變成 ETF 被動買進，不再代表看法；盤後公布後大家都跟單，隔天開盤就反映完。",
    hypothesis="外資急賣是要流動性，有熟悉基本面的投信願意接，代表不是壞消息，20 天內會補回來",
    factors=[("外資賣超 ≥ 當天成交量 20%", "急著賣的人會把價格壓過頭（推測）", "@@F1@@"),
             ("當天跌 ≥ 3%", "真的有把股價壓下來，不是悄悄換手（推測）", "@@F2@@"),
             ("投信同一天買超", "有研究基本面的人願意接，比較不像壞消息（推測）", "@@F3@@"),
             ("同一天太多檔時，20 日均成交大的優先", "只是比較好成交，不是選股因子", "@@F4@@")],
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="外資賣超 ≥ 成交量 × share（≤ 100%）、當天跌 ≥ 3%、投信買超 > 成交量 × tr（收盤後公布）→ 隔天開盤買；開盤漲停買不到；20 日均成交大的優先",
    exit="持有 H 個交易日、收盤賣（跌停順延）", stop="本體不設停損（−7%、−10%、−15% 當變體測）", sizing="10 個等權格子、複利",
    execution="法人買賣超當天傍晚公布，晚上決定、隔天開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/swing50/insti_*（證交所 T86、櫃買三大法人買賣超，2012-05-02 起，含盤後鉅額）"],
    start="2012-06-01", is_end=IS_END, params={"share": 0.20, "tr": 0.0, "H": 20},
    grid={"share": [0.15, 0.20, 0.30], "tr": [0.0, 0.01, 0.03], "H": [10, 20, 30]}, cost="stock_swing",
    capital_note="10 格等權、每格 10%；沒有訊號時資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261229.py",
    oos_clean=False, notes=["格子只用樣本內 t 挑，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,186 格（隨機約 9 格是運氣），通過 20 格"])


# ------------------------------------------------------------------ 訊號
def ev(share=0.20, tr=0.0, H=20, foreign="dump", trust="buy", drop="dn3") -> np.ndarray:
    """foreign：dump 急賣｜no 沒有急賣｜any；trust：buy 買超 > tr｜nobuy 沒有買超｜any；drop：dn3 跌 ≥ 3%｜mild 跌不到 3% 或上漲｜dn5 跌 ≥ 5%｜any"""
    f, q, r1 = PH.insti_share(0), PH.insti_share(1), N.feats()["r1"]
    one = np.ones(r1.shape, bool)
    with np.errstate(invalid="ignore"):
        S = {"dump": f <= -share, "no": f > -share, "any": np.isfinite(f)}[foreign]
        S = S & {"buy": q > tr, "nobuy": q <= 0, "any": one}[trust]
        S = S & {"dn3": r1 <= -0.03, "mild": r1 > -0.03, "dn5": r1 <= -0.05, "any": one}[drop]
    return b(S) & N.liquid(False) & D24.clean(H)


def cond(name: str) -> np.ndarray:
    F, one = N.feats(), np.ones(G["C"].shape, bool)
    up = (G["TW"] > F["tw_ma60"])[:, None] & one
    m = np.array([d[5:7] for d in G["days"]])
    last = np.array([i + 1 < len(m) and m[i] != m[i + 1] for i in range(len(m))])
    with np.errstate(invalid="ignore"):
        return b({"up": up, "down": ~up, "r20up": F["r20"] > 0, "r20dn": F["r20"] <= 0, "val10": F["val20"] >= 1e9, "val2": F["val20"] < 2e8,
                  "bigday": PH.insti_day(0, -1)[:, None] & one, "nobigday": ~PH.insti_day(0, -1)[:, None] & one, "nold": G["C"] > F["ld"],
                  "noidx": ~(last & np.isin(m, ["02", "05", "08", "11"]))[:, None] & one}[name])


def score(rank="val"):
    x = {"val": N.feats()["val20"], "small": -N.feats()["val20"], "dump": -PH.insti_share(0), "trust": PH.insti_share(1)}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=(), stop=None, rank="val", lag=0, **kw):
    S, sc = ev(p["share"], p["tr"], p["H"], **kw), score(rank)
    for f in flt:
        S = S & cond(f)
    for _ in range(lag):
        S, sc = N.prev(S), N.prev(sc)
    return N.sw_sim(S, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW.start, seed=seed, stop=stop)


# ------------------------------------------------------------------ 事件層級的檢查
def rets(h: int) -> np.ndarray:
    """t+1 開盤買、t+h 收盤賣的毛報酬；壞價或開盤漲停買不到 → 缺"""
    A, O, K, F = G["A"], G["O"], G["K"], N.feats()
    r = np.full(A.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[:-h] = A[h:] / (O * K)[1:len(A) - h + 1] - 1
        bad = G["BAD"] | b(O >= F["lu"] - 1e-9)
    r[:-1][bad[1:]] = np.nan
    return r


def pick(m, r):
    t, j = np.nonzero(m & np.isfinite(r))
    return t, j


def matched(t, j, r, pool) -> np.ndarray:
    """同一天、當天跌幅、20 天走勢、成交值最像的 5 檔（pool：可以拿來比的股票）"""
    F = N.feats()
    lv = np.log(np.maximum(np.nan_to_num(F["val20"], nan=1), 1))
    out = np.full(len(t), np.nan)
    for tt in np.unique(t):
        ps = np.flatnonzero(pool[tt] & np.isfinite(r[tt]) & np.isfinite(F["r20"][tt]))
        if len(ps) < 10:
            continue
        for i in np.flatnonzero(t == tt):
            z = (((F["r1"][tt, ps] - F["r1"][tt, j[i]]) / 0.01) ** 2 + ((F["r20"][tt, ps] - F["r20"][tt, j[i]]) / 0.10) ** 2 + (lv[tt, ps] - lv[tt, j[i]]) ** 2)
            out[i] = r[tt, ps[np.argsort(z)[:5]]].mean()
    return out


def event_checks() -> dict:
    X, U = {}, N.liquid(False)
    days = np.array(G["days"])
    f, q = PH.insti_share(0), PH.insti_share(1)
    r = rets(20)
    pool = np.nanmean(np.where(U, r, np.nan), axis=1)
    ex = r - pool[:, None]
    S = ev()
    t, j = pick(S, r)
    X["事件數"], X["每年"] = int(len(t)), dict(Counter(d[:4] for d in days[t]))
    X["20 天毛報酬"], X["20 天減股池"] = D24.stat(t, r[t, j]), D24.stat(t, ex[t, j])
    # 反問 1：是不是只是大跌反彈 —— 同一天跌幅一樣、外資沒有急賣的股票
    clean = U & D24.clean(20)
    with np.errstate(invalid="ignore"):
        X["減配對（同日同跌幅、外資沒急賣）"] = D24.stat(t, r[t, j] - matched(t, j, r, clean & b(f > -0.20)))
        X["減配對（同日同跌幅、外資沒急賣、投信也在買）"] = D24.stat(t, r[t, j] - matched(t, j, r, clean & b(f > -0.20) & b(q > 0)))
        X["減配對（同日同跌幅、外資一樣急賣、投信沒買）"] = D24.stat(t, r[t, j] - matched(t, j, r, clean & b(f <= -0.20) & b(q <= 0)))
    # 反問 2：三個條件各拿掉一個（減股池）
    for lab, kw in (("外資急賣、投信沒買", {"trust": "nobuy"}), ("外資沒急賣、投信買、跌 ≥ 3%", {"foreign": "no"}), ("外資急賣、投信買、沒跌 3%", {"drop": "mild"}),
                    ("投信買 ≥ 1%", {"tr": 0.01}), ("投信買 ≥ 3%", {"tr": 0.03}), ("投信買 ≥ 10%", {"tr": 0.10}),
                    ("外資賣 ≥ 40%", {"share": 0.40}), ("跌 ≥ 5%", {"drop": "dn5"})):
        a, c = pick(ev(**kw), r)
        X["條件：" + lab] = D24.stat(a, ex[a, c])
    # 反問 3：之後 5 天兩邊還在不在（買賣超 ÷ 當天成交量的平均，%）
    IT = {}
    for lab, x in (("外資", f), ("投信", q)):
        for nm, s in (("IS", days[t] <= IS_END), ("OOS", days[t] > IS_END)):
            v = [float(np.nanmean(x[t[s & (t + k < len(days))] + k, j[s & (t + k < len(days))]]) * 100) for k in range(-3, 11)]
            IT[f"{lab} {nm} −3～+10 天"] = [round(a, 2) for a in v]
    X["前後每天買賣超占成交量%"] = IT
    # 反問 4：報酬在哪幾天出現
    for h in (1, 3, 5, 10, 30, 40):
        rh = rets(h)
        px = rh - np.nanmean(np.where(U, rh, np.nan), axis=1)[:, None]
        a, c = pick(ev(H=max(h, 20)), rh)
        X[f"抱 {h} 天減股池"] = D24.stat(a, px[a, c])
    # 反問 5：最後的樣本外為什麼縮水 —— 分段
    d = days[t]
    for lab, s in (("2012～2015", d < "2016"), ("2016～2019", (d >= "2016") & (d < "2020")), ("2020～2022", (d >= "2020") & (d < "2023")), ("2023 起", d >= "2023")):
        y = ex[t, j][s] * 100
        X["分段：" + lab] = {"n": int(s.sum()), "avg": float(y.mean()), "t日": D24.cl_t(d[s], y), "t月": D24.cl_t([a[:7] for a in d[s]], y)}
    for c in ("up", "down", "r20up", "r20dn", "val10", "val2", "bigday", "nobigday", "nold", "noidx"):
        s = cond(c)[t, j]
        X["分組：" + c] = D24.stat(t[s], ex[t, j][s])
    # 反問 6：掃描 t 最高的當沖格（季線下、投信買、隔天開→收），扣成本前的原始報酬
    r1 = rets(1)
    a, c = pick(ev(H=1) & cond("down"), r1)
    X["當沖版（季線下）開→收毛報酬"] = D24.stat(a, r1[a, c])
    # 反問 7：靠少數股票？
    cnt = Counter()
    for a, c in zip(t, j):
        cnt[G["codes"][c]] += ex[a, c]
    top = [k for k, _ in cnt.most_common(10)]
    s = np.array([G["codes"][c] not in top for c in j])
    X["拿掉貢獻最多的 10 檔"] = {"名單": top, **D24.stat(t[s], ex[t, j][s])}
    v = G["VAL"][np.minimum(t + 1, len(days) - 1), j]
    X["進場日成交金額（萬元）p10／p50"] = [float(np.nanpercentile(v, z)) / 1e4 for z in (10, 50)]
    # 上漲日的鏡像：外資急買、投信同一天在賣
    with np.errstate(invalid="ignore"):
        a, c = pick(PH._ev_insti(0, 1, 0.20) & b(q < 0) & clean, r)
    X["鏡像：外資急買漲 ≥ 3%、投信在賣"] = D24.stat(a, ex[a, c])
    return X


VAR = [("投信沒買（反過來）", {"trust": "nobuy"}), ("不看投信", {"trust": "any"}), ("外資沒有急賣（反過來）", {"foreign": "no"}), ("不看外資", {"foreign": "any"}),
       ("當天沒跌 3%（反過來）", {"drop": "mild"}), ("當天跌 ≥ 5%", {"drop": "dn5"}), ("晚一天進場", {"lag": 1}), ("晚三天進場", {"lag": 3}),
       ("停損 −7%", {"stop": 0.07}), ("停損 −10%", {"stop": 0.10}), ("停損 −15%", {"stop": 0.15}), ("只在加權季線上", {"flt": ("up",)}),
       ("只在加權季線下", {"flt": ("down",)}), ("只做外資整體大賣日", {"flt": ("bigday",)}), ("只做外資整體沒有大賣", {"flt": ("nobigday",)}),
       ("只做 20 天漲", {"flt": ("r20up",)}), ("只做 20 天跌", {"flt": ("r20dn",)}), ("只做 20 日均成交 ≥ 10 億", {"flt": ("val10",)}),
       ("不做收跌停的", {"flt": ("nold",)}), ("不做指數調整日（2、5、8、11 月底）", {"flt": ("noidx",)}), ("外資賣最兇的優先", {"rank": "dump"}),
       ("投信買最多的優先", {"rank": "trust"}), ("成交值小的優先", {"rank": "small"}), ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.00471})]


def main():
    X, res = event_checks(), {}
    for label, kw in VAR:
        r = run(SW.params, **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(SW.params)
    X["組合逐筆"] = D24.trade_checks(base, SW.params["H"])
    di, S = G["di"], ev()
    X["被放棄的訊號（格子滿）比例%"] = float(100 * (1 - len(base.trades) / max(1, int(S[di.get(SW.start, 0):].sum()))))
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "@@結論@@", "opt": [("、".join(f"{k} {'／'.join(f'{x:g}' for x in v)}" for k, v in SW.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "@@應用@@", "cases": cs, "extra_md": "@@攻防@@"}
    N.main_for(SW, run, texts, N.data_check_px, SURV, live_check="沒有和實盤比對（沒有上線過）")


if __name__ == "__main__":
    main()
