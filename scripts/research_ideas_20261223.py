#!/usr/bin/env python3
"""
每日深度研究 2026-12-23：處置股出關前 3 天做多（最後處置日往前數第 3 天開盤買、最後處置日收盤賣）

現象掃描（scripts/research_phenomena.py disp_pre3，1,062 格）：不加條件，3 天超額樣本內 +3.50%（t 8.8）／樣本外 +2.73%（t 13.0）；
  出關後（disp_release）3 天 −1.64%／−0.99% → 有人先卡位、出關後賣給回來的當沖客。
事先寫死（跑八步驗證之前）：
  採用「不加條件」那一列（沒有挑格子）；lead 3、val 5000 萬（股池下限）、N 5 格；同時太多檔時成交值大的優先（好成交，不是看報酬挑的）
  樣本內 ≤ 2019-12-31；鄰近 lead 2／3／4、val 0.5／1／2 億、N 3／5／10；本體不設停損，停損當變體測
用法：python scripts/research_ideas_20261223.py
輸出：docs/research/sw_dispexit.md、data/research/ideas/20261223.json（變體、對照、成交壓力測試）、docs/research/img/sw_dispexit_profile.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec, report  # noqa: E402

G = N.G
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261223.json"
TEXTS = N.P.DATA / "research" / "ideas" / "20261223_texts.json"   # 看完結果才寫的結論、攻防（沒有就留標記）
STD_LEN = (5, 9, 10, 11, 12)

SPEC = Spec(
    id="sw_dispexit", name="處置股出關前 3 天做多（抱到最後處置日收盤）", kind="swing",
    idea="股票被處置時改成每 5～20 分鐘才撮合一次、要先收足款券、不能當沖，短線客進不來。處置哪一天結束是公開的，"
         "快結束時有人先買進卡位，等出關後當沖客回來再賣 → 最後處置日往前數第 3 天開盤買，最後處置日收盤賣，不抱過出關。",
    economics="誰虧錢給你：處置期間急著賣的人（分盤撮合沒人接、只好賣低），以及出關後才回來追的當沖客（掃描：出關後 3 天超額樣本內 −1.6%、樣本外 −1.0%）。"
              "為什麼沒被套利掉：分盤撮合、預收款券、成交量小，大資金進不去；法人多半不碰處置股。"
              "什麼情況會失效：處置規則改變（例：縮短天數、放寬撮合或當沖）、太多人提前卡位（漲幅往前移）、大盤急跌時分盤撮合逃不掉。",
    hypothesis="處置結束日是公開的，流動性恢復前 3 天有人先卡位，價格先漲、出關後回吐",
    universe="上市櫃普通股、處置中、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="最後處置日往前數第 3 個交易日開盤買（前一天收盤後就知道）；已經公布會接著再處置的不買；開盤漲停買不到；太多檔時 20 日均成交大的優先",
    exit="最後處置日收盤賣（持有 3 個交易日；跌停順延）", stop="本體不設停損（−7%、−10% 當變體測）",
    sizing="5 個等權格子、複利", execution="處置起迄日在處置開始前就公布；前一天收盤後決定、開盤集合競價成交；要預收款項，不能當沖",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/disposal_hist.json（證交所、櫃買處置公告，2012 起，2026-12-23 新抓）"],
    start="2012-01-02", is_end=IS_END, params={"lead": 3, "val": 5e7, "N": 5},
    grid={"lead": [2, 3, 4], "val": [5e7, 1e8, 2e8], "N": [3, 5, 10]}, cost="stock_swing",
    capital_note="5 格等權、每格 20%；沒有處置股快出關時資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261223.py",
    oos_clean=False,
    notes=["採用掃描的「不加條件」列，沒有挑格子；但寫 Spec 時已經看過掃描表的樣本外欄 → 標樣本外不乾淨",
           "現象掃描掃了 disp_enter、disp_pre3、disp_release 各 1,062 格（共 3,186 格，隨機約 8.6 格是運氣）"])


def signal(lead: int, std_len=False, not_known_again=True):
    """最後處置日 i1 往前 lead 天的收盤 → 隔天開盤買。回傳 (訊號, 撮合分鐘, 處置開始到當天的還原報酬)"""
    k = ("SIG", lead, std_len, not_known_again)
    if k in G:
        return G[k]
    A, days = G["A"], G["days"]
    S, M, R = np.zeros(A.shape, bool), np.full(A.shape, np.nan), np.full(A.shape, np.nan)
    by = {}
    for x in PH._disposals():
        by.setdefault(x[0], []).append(x)
    for j, xs in by.items():
        for _, ib, i0, i1, mins, ann in xs:
            t = i1 - lead
            if t < i0 or ann > days[t] or (std_len and i1 - i0 + 1 not in STD_LEN):
                continue
            if not_known_again and any(y[2] <= i1 + 1 <= y[3] and y[5] < days[t] for y in xs):
                continue
            S[t, j], M[t, j], R[t, j] = True, (np.nan if mins is None else mins), A[t, j] / A[ib, j] - 1
    G[k] = (S, M, R)
    return G[k]


def mask(name, lead):
    F = N.feats()
    _, M, R = signal(lead)
    with np.errstate(invalid="ignore"):
        if name == "gap3":      # 開盤比參考價高 3% 以上不追（限價單）
            x = np.vstack([G["O"][1:] / G["REF"][1:] - 1, np.full((1, M.shape[1]), np.nan)]) <= 0.03
        elif name == "up5":     # 前 5 天沒有漲
            x = F["r5"] <= 0
        else:
            x = {"fall": R <= 0, "rise": R > 0, "fast": M <= 10, "slow": M > 10, "r20": F["r20"] > 0,
                 "tw": (G["TW"] > F["tw_ma60"])[:, None] & np.ones(M.shape, bool)}[name]
    return PH.b(x)


def run(p, cost_mult=1.0, seed=None, flt=None, stop=None, std_len=False, entry="open", exit="close"):
    lead = p["lead"]
    F = N.feats()
    S = signal(lead, std_len)[0] & N.liquid(False) & PH.b(F["val20"] >= p["val"])
    if flt:
        S = S & mask(flt, lead)
    H = lead + (exit == "open")
    return N.sw_sim(S, np.nan_to_num(F["val20"], nan=0.0), H=H, N=p["N"], cost_mult=cost_mult, start=SPEC.start, seed=seed,
                    stop=stop, entry=entry, exit=exit)


# ------------------------------------------------------------------ 事件層級的檢查（不經過資金格子）
def dstat(ts, x):
    """同一天先平均再跨日算 t；ts＝日期索引"""
    ts, x = np.asarray(ts), np.asarray(x, float)
    k = np.isfinite(x)
    ts, x = ts[k], x[k]
    if len(x) < 10:
        return None
    m = np.array([x[ts == t].mean() for t in np.unique(ts)])
    return {"n": len(x), "days": len(m), "avg": x.mean() * 100, "med": float(np.median(x)) * 100, "win": float((x > 0).mean()) * 100,
            "dayavg": m.mean() * 100, "t": m.mean() / (m.std(ddof=1) / len(m) ** 0.5)}


def split(ts, x):
    ts = np.asarray(ts)
    d = np.array(G["days"])[ts]
    x = np.asarray(x, float)
    return {"IS": dstat(ts[d <= IS_END], x[d <= IS_END]), "OOS": dstat(ts[d > IS_END], x[d > IS_END])}


def events():
    F = N.feats()
    T = len(G["days"])
    t, j = np.nonzero(signal(3)[0] & N.liquid(False))
    k = t + 4 < T
    t, j = t[k], j[k]
    with np.errstate(invalid="ignore"):
        ok = ~G["BAD"][t + 1, j] & (G["O"][t + 1, j] < F["lu"][t + 1, j] - 1e-9)
    return t[ok], j[ok], int((~ok).sum())


def checks() -> dict:
    O, H, L, C, A, K, VAL = (G[k] for k in ("O", "H", "L", "C", "A", "K", "VAL"))
    F, U = N.feats(), N.liquid(False)
    t, j, nobuy = events()
    X = {"事件數": len(t), "開盤漲停或壞價買不到": nobuy}
    adj = lambda P, dt: P[t + dt, j] * K[t + dt, j]  # noqa: E731
    base = adj(C, 3) / adj(O, 1) - 1
    X["開盤買、最後處置日收盤賣（毛報酬）"] = split(t, base)
    typ = (H + L + C) / 3
    X["兩邊都用當天均價 (高+低+收)/3"] = split(t, adj(typ, 3) / adj(typ, 1) - 1)
    X["最差：買在當天最高、賣在當天最低"] = split(t, adj(L, 3) / adj(H, 1) - 1)
    X["進場日收盤才買"] = split(t, adj(C, 3) / adj(C, 1) - 1)
    # 配對對照：同一天、沒在處置中、20 天漲幅和成交值最像的 5 檔
    disp = np.zeros(A.shape, bool)
    for jj, ib, i0, i1, *_ in PH._disposals():
        disp[max(0, ib - 1):i1 + 5, jj] = True
    ctl = np.full(len(t), np.nan)
    lv, r20 = np.log(np.maximum(F["val20"], 1)), F["r20"]
    for tt in np.unique(t):
        with np.errstate(invalid="ignore", divide="ignore"):
            r = A[tt + 3] / (O[tt + 1] * K[tt + 1]) - 1
        pool = np.flatnonzero(U[tt] & ~disp[tt] & ~G["BAD"][tt + 1] & np.isfinite(r) & np.isfinite(r20[tt]))
        if len(pool) < 30:
            continue
        for i in np.flatnonzero(t == tt):
            if not np.isfinite(r20[tt, j[i]]):
                continue
            z = ((r20[tt, pool] - r20[tt, j[i]]) / 0.10) ** 2 + (lv[tt, pool] - lv[tt, j[i]]) ** 2
            ctl[i] = r[pool[np.argsort(z)[:5]]].mean()
    X["配對對照（同日 20 天漲幅、成交值最像的 5 檔）"] = split(t, ctl)
    X["減掉配對對照後"] = split(t, base - ctl)
    # 同一檔、處置剛開始的 3 天（只算處置期 ≥ 9 天的，兩段不重疊）
    e = [(i0, jj) for jj, ib, i0, i1, *_ in PH._disposals() if i1 - i0 + 1 >= 9 and U[ib, jj] and not G["BAD"][i0, jj]]
    a, bb = np.array([x[0] for x in e]), np.array([x[1] for x in e])
    X["對照：處置頭 3 天（開盤買、第 3 天收盤賣）"] = split(a - 1, C[a + 2, bb] * K[a + 2, bb] / (O[a, bb] * K[a, bb]) - 1)
    # 流動性
    v1, v3 = VAL[t + 1, j], VAL[t + 3, j]
    d = np.array(G["days"])[t]
    q = lambda x: {f"p{p}": float(np.nanpercentile(x, p)) / 1e4 for p in (5, 10, 25, 50, 75)}  # noqa: E731
    X["進場日成交金額（萬元）"] = {"全部": q(v1), "2023 起": q(v1[d >= "2023"])}
    X["出場日成交金額（萬元）"] = {"全部": q(v3), "2023 起": q(v3[d >= "2023"])}
    X["進場日成交金額 ÷ 20 日均量（中位）"] = float(np.nanmedian(v1 / F["val20"][t, j]))
    # 逐年
    X["逐年毛報酬"] = {y: {"n": int((np.char.startswith(d, y)).sum()), "avg": float(np.nanmean(base[np.char.startswith(d, y)])) * 100}
                  for y in sorted({x[:4] for x in d})}
    # 出關日前後每天的超額（還原收盤對收盤，扣同日股池平均）
    with np.errstate(invalid="ignore", divide="ignore"):
        r1 = np.vstack([np.full((1, A.shape[1]), np.nan), A[1:] / A[:-1] - 1])
    r1 = np.where(G["BAD"], np.nan, r1)
    ex = r1 - np.nanmean(np.where(U, r1, np.nan), axis=1)[:, None]
    is_ = d <= IS_END
    prof = {}
    for k in range(-9, 11):
        s = t + 3 + k
        ok = (s >= 0) & (s < len(A))
        v = np.full(len(t), np.nan)
        v[ok] = ex[s[ok], j[ok]]
        prof[k] = {"IS": float(np.nanmean(v[is_])) * 100, "OOS": float(np.nanmean(v[~is_])) * 100}
    X["出關日前後每天超額%"] = prof
    return X


def profile_chart(prof: dict):
    plt = report.plt_setup()
    if plt is None:
        return
    ks = sorted(prof)
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.bar([k - 0.2 for k in ks], [prof[k]["IS"] for k in ks], 0.4, color="#8b949e", label="樣本內（2019 以前）")
    ax.bar([k + 0.2 for k in ks], [prof[k]["OOS"] for k in ks], 0.4, color="#1f6feb", label="樣本外（2020 起）")
    ax.axvspan(-2.5, 0.5, color="#d29922", alpha=0.15)
    ax.axhline(0, color="#57606a", lw=0.8)
    ax.set_xticks(ks)
    ax.set_xlabel("離最後處置日幾個交易日（0＝最後處置日、1＝出關第一天；底色＝持有期間）")
    ax.set_ylabel("當天超額報酬 %")
    ax.set_title("處置股出關前後每天的超額報酬（扣同日股池平均）")
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    (report.DOCS / "img").mkdir(parents=True, exist_ok=True)
    fig.savefig(report.DOCS / "img" / "sw_dispexit_profile.png", dpi=110)
    plt.close(fig)


def cases(res) -> list:
    names = report._names()
    tr = sorted(res.trades, key=lambda x: x["ret"])
    m = len(tr) // 2
    f = lambda x: f"{x['in']}～{x['out']} {x['code']} {names.get(x['code'], '')} {x['ret'] * 100:+.2f}%（{x['why']}）"  # noqa: E731
    last = sorted(res.trades, key=lambda x: x["in"])[-8:]
    return (["最好：" + f(x) for x in tr[-3:][::-1]] + ["中間：" + f(x) for x in tr[m - 1:m + 1]] + ["最差：" + f(x) for x in tr[:4]]
            + ["最近：" + f(x) for x in last])


def main():
    from bt import validate as V
    p = SPEC.params
    X = checks()
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    profile_chart(X["出關日前後每天超額%"])
    slip = 1 + 0.006 / 0.00471     # 進出各多付 0.3%
    var = [("停損 −7%", {"stop": 0.07}), ("停損 −10%", {"stop": 0.10}), ("抱到出關第一天開盤賣", {"exit": "open"}),
           ("進場日收盤才買（晚一天）", {"p": {**p, "lead": 2}, "entry": "close"}), ("進出各多付 0.3% 滑價", {"cost_mult": slip}),
           ("開盤高於參考價 3% 以上不追", {"flt": "gap3"}), ("只做處置期間跌的", {"flt": "fall"}), ("反過來：處置期間漲的", {"flt": "rise"}),
           ("只做撮合 ≤ 10 分鐘", {"flt": "fast"}), ("只做撮合 > 10 分鐘", {"flt": "slow"}), ("只在加權季線上做", {"flt": "tw"}),
           ("只做 20 天漲的", {"flt": "r20"}), ("只做前 5 天沒漲的", {"flt": "up5"}), ("只算標準長度的處置（5、9～12 天）", {"std_len": True})]
    res = {}
    for label, kw in var:
        kw = dict(kw)
        r = run(kw.pop("p", p), **kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
    base = run(p)
    hold = [x["hold"] for x in base.trades]
    X["跌停賣不掉、順延的筆數"] = int(sum(h > p["lead"] for h in hold))
    X["單筆虧超過 10% 的筆數"] = int(sum(x["ret"] <= -0.10 for x in base.trades))
    ex = np.array(list(base.expo.values()))
    X["資金使用率"] = {"平均": float(ex.mean()) * 100, "有部位的日子占比": float((ex > 0).mean()) * 100, "滿倉日占比": float((ex > 0.9).mean()) * 100}
    cs = cases(base)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    for k in ("跌停賣不掉、順延的筆數", "單筆虧超過 10% 的筆數", "資金使用率"):
        print(k, X[k])
    g = lambda v: (f"夏普 {v['sharpe'] or 0:.2f}（樣本內 {v['is'] or 0:.2f}／樣本外 {v['oos'] or 0:.2f}）、每筆 {v['avg'] or 0:+.2f}%、"  # noqa: E731
                   f"勝率 {v['win'] or 0:.0f}%、最大回撤 {v['mdd'] or 0:.1f}%、{v['n'] or 0} 筆")
    tx = json.loads(TEXTS.read_text(encoding="utf-8")) if TEXTS.exists() else {}
    texts = {"conclusion": tx.get("conclusion", "@@結論@@"),
             "opt": [("提前天數 lead 2／3／4、成交值下限 0.5／1／2 億、格數 3／5／10", "已測，見第 5 節參數鄰近")] + [(k, g(v)) for k, v in res.items()],
             "app": tx.get("app", "@@應用@@"), "cases": cs, "extra_md": tx.get("extra_md", "@@攻防@@")}
    N.main_for(SPEC, run, texts, N.data_check_px,
               "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差；處置股多半是投機小型股，下市的比較多，回測可能偏樂觀（推測，影響多大不知道）")


if __name__ == "__main__":
    main()
