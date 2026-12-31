#!/usr/bin/env python3
"""
每日深度研究 2026-12-31：龍頭被處置，買漲幅跟得上的同伴，抱 10 天（sw_peerheir）

現象掃描（scripts/research_phenomena.py lead_enter、lead_free、lead_notice，各 1,302 格、共 3,906 格）：
  通過 3＋5＋3＝11 格，隨機約 10.5 格 → 整體和運氣差不多
  只有一格方向符合事前假設（資金換到同伴）：lead_enter 10 天 × 加權季線上 × 跟上龍頭，樣本內 +3.45%（t 3.0、月 t 2.5）、樣本外 +0.91%（t 1.7）
  對照組（龍頭只被列注意、沒被處置）同一格 +0.32%／+0.39%
格子用樣本內 t 挑，但掃描表同時列出樣本外 → 標樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；gap 0.20、cmin 0.4、H 10、10 格；鄰近 gap 0.1／0.2／0.3、cmin 0.3／0.4／0.5、H 5／10／15
  太多檔時 20 日均成交大的優先；本體不設停損（停損當變體）
  最重要的反問：是不是只是買 20 天漲很多的股票（動能）？→ 比同一天、當天漲跌、20 天漲幅、成交值最像、但不是同伴的 5 檔
用法：python scripts/research_ideas_20261231.py
輸出：docs/research/sw_peerheir.md、data/research/ideas/20261231_sw.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：錯價過濾、事件統計、逐筆檢查
import research_ideas_20261229 as D29  # noqa: E402  共用：事件報酬、配對
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261231_sw.json"

SW = Spec(
    id="sw_peerheir", name="龍頭被處置，買漲幅跟得上的同伴（加權季線上，抱 10 天）", kind="swing",
    idea="20 天漲兩成以上的龍頭明天開始被處置，短線資金進不去。買和它走勢最像、漲幅也跟得上的股票，抱 10 個交易日（大約是一次處置的長度）。",
    economics="誰虧錢給你：晚幾天才發現題材換人、用更高價追進來的短線客。"
              "為什麼沒被套利掉：同伴沒有官方名單，要自己算走勢相關；多半是中小型股，大資金進不去。"
              "什麼情況會失效：大家都學會在處置公告當晚買同伴；處置讓整個題材退燒；大盤在季線下，沒有熱錢可以換股。",
    hypothesis="處置把錢趕出龍頭，錢會去最像、又一樣強的同伴，10 天內同伴贏過其他股票",
    factors=[("龍頭 20 天漲 ≥ 20%、隔天開始被處置", "有一群短線資金突然進不去，要找地方去（推測）", "@@F1@@"),
             ("和龍頭 60 天走勢相關 ≥ 0.4，取最像的 5 檔", "同一個題材，換過去最自然（推測）", "@@F2@@"),
             ("同伴 20 天漲幅落後龍頭不到 20 個百分點", "市場已經認同它也是主角，不是只沾邊（推測）", "@@F3@@"),
             ("加權指數在季線上", "大盤好時才有熱錢願意換一檔繼續追（推測）", "@@F4@@"),
             ("同一天太多檔時，20 日均成交大的優先", "只是比較好成交，不是選股因子", "@@F5@@")],
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；同伴自己明天在處置中的不買",
    entry="龍頭處置公告當晚，算同伴名單，漲幅落後龍頭 < gap、相關 ≥ cmin、加權在季線上 → 隔天開盤買；開盤漲停買不到",
    exit="持有 H 個交易日、收盤賣（跌停順延）", stop="本體不設停損（−7%、−10%、−15% 當變體測）", sizing="10 個等權格子、複利",
    execution="處置當天傍晚公告，晚上決定、隔天開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/disposal_hist.json（證交所、櫃買歷史處置公告，2012 起）"],
    start="2012-06-01", is_end=IS_END, params={"gap": 0.20, "cmin": 0.4, "H": 10},
    grid={"gap": [0.10, 0.20, 0.30], "cmin": [0.3, 0.4, 0.5], "H": [5, 10, 15]}, cost="stock_swing",
    capital_note="10 格等權、每格 10%；沒有訊號時資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261231.py",
    oos_clean=False, notes=["格子用樣本內 t 挑，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,906 格（隨機約 10.5 格是運氣），通過 11 格"])


# ------------------------------------------------------------------ 龍頭分組（只換龍頭名單，同伴算法一樣）
def leaders(name: str) -> str:
    """m5 分盤 ≤ 10 分｜m20 分盤 > 10 分｜hot40 龍頭 20 天漲 ≥ 40%｜cold 龍頭 20 天沒漲（對照：跌的時候被處置）"""
    if ("LEAD", name) in G:
        return name
    r20, days = N.feats()["r20"], G["days"]
    D = [(ib, j, m, r20[ib, j]) for j, ib, i0, i1, m, ann in PH._disposals() if ann <= days[ib]]
    f = {"m5": lambda m, r: r >= 0.2 and m is not None and m <= 10, "m20": lambda m, r: r >= 0.2 and m is not None and m > 10,
         "hot40": lambda m, r: r >= 0.4, "cold": lambda m, r: r <= 0}[name]
    G[("LEAD", name)] = sorted({(t, j) for t, j, m, r in D if f(m, r)})
    return name


def ev(gap=0.20, cmin=0.4, H=10, kind="enter", k=5, up=True, lag_side="keep") -> np.ndarray:
    """lag_side：keep 跟得上龍頭（本體）｜behind 落後 ≥ gap（反過來）｜any；up：True 季線上｜False 季線下｜None 不看"""
    if kind not in ("enter", "free", "notice"):
        leaders(kind)
    E, _, LR = PH.peer_mark(kind, k=k, cmin=cmin)
    with np.errstate(invalid="ignore"):
        d = N.feats()["r20"] - LR
        S = E & {"keep": b(d > -gap), "behind": b(d <= -gap), "any": np.isfinite(d)}[lag_side]
    if up is not None:
        m = b(G["TW"] > N.feats()["tw_ma60"])[:, None]
        S = S & (m if up else ~m)
    return S & N.liquid(False) & D24.clean(H)


def cond(name: str) -> np.ndarray:
    F = N.feats()
    if name == "nodisp20":                                          # 近 20 天自己沒被處置過
        D = D24.in_disposal().astype(float)
        return b(N.P.rmax(D, 21, 1) == 0) & (D == 0)
    with np.errstate(invalid="ignore"):
        return b({"val10": F["val20"] >= 1e9, "val2": F["val20"] < 2e8, "red": G["C"] > G["O"], "black": G["C"] <= G["O"],
                  "nolu": G["C"] < F["lu"], "r20hi": F["r20"] >= 0.20}[name])


def score(rank="val"):
    F = N.feats()
    x = {"val": F["val20"], "small": -F["val20"], "strong": F["r20"]}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=(), stop=None, rank="val", lag=0, **kw):
    S, sc = ev(p["gap"], p["cmin"], p["H"], **kw), score(rank)
    for f in flt:
        S = S & cond(f)
    for _ in range(lag):
        S, sc = N.prev(S), N.prev(sc)
    return N.sw_sim(S, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW.start, seed=seed, stop=stop)


# ------------------------------------------------------------------ 事件層級的檢查（每個事件等權，減同日股池；沒扣成本）
def event_checks() -> dict:
    X, U, days = {}, N.liquid(False), np.array(G["days"])

    def ex(h):
        r = D29.rets(h)
        return r, r - np.nanmean(np.where(U, r, np.nan), axis=1)[:, None]

    r, e = ex(10)
    S = ev()
    t, j = D29.pick(S, r)
    d = days[t]
    X["事件數"], X["每年"], X["不同日期／月份"] = int(len(t)), dict(Counter(a[:4] for a in d)), [len(set(d)), len({a[:7] for a in d})]
    X["10 天毛報酬"], X["10 天減股池"] = D24.stat(t, r[t, j]), D24.stat(t, e[t, j])
    allpeer = PH.peer_mark("enter", cmin=0.3)[0] | PH.peer_mark("notice", cmin=0.3)[0]
    pool = U & D24.clean(10) & ~allpeer
    X["減配對（同日、20 天漲幅／成交值最像、不是同伴）"] = D24.stat(t, r[t, j] - D29.matched(t, j, r, pool))
    for lab, kw in (("龍頭只被列注意（沒被處置）", {"kind": "notice"}), ("龍頭出關那天", {"kind": "free"}), ("龍頭 20 天沒漲就被處置", {"kind": "cold", "lag_side": "any"}),
                    ("落後龍頭 ≥ 20%（補漲）", {"lag_side": "behind"}), ("不看有沒有跟上", {"lag_side": "any"}), ("加權季線下", {"up": False}),
                    ("龍頭 20 天漲 ≥ 40%", {"kind": "hot40"}), ("分盤 ≤ 10 分", {"kind": "m5"}), ("分盤 > 10 分", {"kind": "m20"}),
                    ("相關 ≥ 0.3", {"cmin": 0.3}), ("相關 ≥ 0.5", {"cmin": 0.5}), ("相關 ≥ 0.6", {"cmin": 0.6}),
                    ("只取最像的 1 檔", {"k": 1}), ("取最像的 10 檔", {"k": 10}), ("落後 < 10%", {"gap": 0.1}), ("落後 < 30%", {"gap": 0.3})):
        a, c = D29.pick(ev(**kw), r)
        X["條件：" + lab] = D24.stat(a, e[a, c])
    for h in (1, 3, 5, 8, 15, 20):
        _, eh = ex(h)
        a, c = D29.pick(ev(H=max(h, 10)), eh)
        X[f"抱 {h} 天減股池"] = D24.stat(a, eh[a, c])
    for c in ("val10", "val2", "red", "black", "nolu", "r20hi", "nodisp20"):
        s = cond(c)[t, j]
        X["分組：" + c] = D24.stat(t[s], e[t, j][s])
    for lab, s in (("2012～2015", d < "2016"), ("2016～2019", (d >= "2016") & (d < "2020")), ("2020～2022", (d >= "2020") & (d < "2023")), ("2023 起", d >= "2023")):
        y = e[t, j][s] * 100
        if len(y) >= 10:
            X["分段：" + lab] = {"n": int(s.sum()), "avg": float(y.mean()), "med": float(np.median(y)), "t日": D24.cl_t(d[s], y), "t月": D24.cl_t([a[:7] for a in d[s]], y)}
    # 之後 10 天內自己也被處置的（事後才知道，只看報酬從哪來）
    D = D24.in_disposal()
    later = np.array([D[a + 1:a + 11, c].any() for a, c in zip(t, j)], bool)
    X["之後 10 天自己也進處置（事後）"] = {"比例%": float(later.mean() * 100), **D24.stat(t[later], e[t, j][later])}
    X["之後 10 天沒進處置（事後）"] = D24.stat(t[~later], e[t, j][~later])
    cnt = Counter()
    for a, c in zip(t, j):
        cnt[G["codes"][c]] += e[a, c]
    top = [k for k, _ in cnt.most_common(10)]
    s = np.array([G["codes"][c] not in top for c in j], bool)
    X["拿掉貢獻最多的 10 檔"] = {"名單": top, **D24.stat(t[s], e[t, j][s])}
    t1 = np.minimum(t + 1, len(days) - 1)
    X["進場日成交金額（萬元）p10／p50"] = [float(np.nanpercentile(G["VAL"][t1, j], z)) / 1e4 for z in (10, 50)]
    X["隔天開盤漲停買不到"] = int((S[:-1] & b(G["O"][1:] >= N.feats()["lu"][1:] - 1e-9)).sum())
    X["隔天開盤跳空%"] = D24.stat(t, G["O"][t1, j] * G["K"][t1, j] / G["A"][t, j] - 1)
    # 同期加權指數（不含息）
    i0 = next(i for i, a in enumerate(days) if a >= SW.start)
    for lab, s in (("全期", days >= SW.start), ("樣本內", (days >= SW.start) & (days <= IS_END)), ("樣本外", days > IS_END)):
        w = G["TW"][s]
        q = w[1:] / w[:-1] - 1
        X["加權指數：" + lab] = {"年化%": float(((w[-1] / w[0]) ** (245 / len(q)) - 1) * 100), "夏普": float(q.mean() / q.std() * 245 ** 0.5),
                            "最大回撤%": float((w / np.maximum.accumulate(w) - 1).min() * 100)}
    X["季線上的日子%"] = float(np.mean((G["TW"] > N.feats()["tw_ma60"])[i0:]) * 100)
    # 抽查：最近 12 個事件，列同一天的龍頭
    F20 = N.feats()["r20"]
    X["抽查最近事件"] = [f"{days[a]} {G['codes'][c]}（20 天 {F20[a, c] * 100:+.0f}%）龍頭 "
                   + "／".join(f"{G['codes'][q]}({F20[a, q] * 100:+.0f}%)" for tt, q in PH._leaders("enter") if tt == a) for a, c in list(zip(t, j))[-12:]]
    return X


VAR = [("對照：龍頭只被列注意、沒被處置", {"kind": "notice"}), ("龍頭出關那天才買同伴", {"kind": "free"}), ("落後龍頭 ≥ 20% 的（反過來，補漲）", {"lag_side": "behind"}),
       ("不看有沒有跟上龍頭", {"lag_side": "any"}), ("不看大盤", {"up": None}), ("只在加權季線下（反過來）", {"up": False}), ("只取最像的 1 檔", {"k": 1}),
       ("取最像的 10 檔", {"k": 10}), ("龍頭 20 天漲 ≥ 40%", {"kind": "hot40"}), ("龍頭分盤 ≤ 10 分", {"kind": "m5"}), ("龍頭分盤 > 10 分", {"kind": "m20"}),
       ("晚一天進場", {"lag": 1}), ("晚三天進場", {"lag": 3}), ("停損 −7%", {"stop": 0.07}), ("停損 −10%", {"stop": 0.10}), ("停損 −15%", {"stop": 0.15}),
       ("只做 20 日均成交 ≥ 10 億", {"flt": ("val10",)}), ("近 20 天自己沒被處置過", {"flt": ("nodisp20",)}), ("成交值小的優先", {"rank": "small"}),
       ("20 天漲最多的優先", {"rank": "strong"}), ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.00471})]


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
    i0 = next(i for i, d in enumerate(G["days"]) if d >= SW.start)
    X["被放棄的訊號比例%"] = float(100 * (1 - len(base.trades) / max(1, int(ev()[i0:].sum()))))
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "@@結論@@", "opt": [("漲幅落後上限 10／20／30%、相關 0.3／0.4／0.5、抱 5／10／15 天", "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "@@應用@@", "cases": cs, "extra_md": "@@攻防@@"}
    N.main_for(SW, run, texts, N.data_check_px, D29.SURV, live_check="沒有和實盤比對（沒有上線過）")


if __name__ == "__main__":
    main()
