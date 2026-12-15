#!/usr/bin/env python3
"""
每日策略想法 2026-12-15（研究聊天室，凌晨排程）：3 個當沖＋3 個波段，照 docs/BACKTEST_SOP.md 跑八步驗證
  dt1  季底最後一個交易日：強勢股開盤買、收盤賣（基金季底作帳）
  dt2  族群大漲、個股落後 → 隔天開盤買、收盤賣（族群補漲）
  dt3  除權息前「融券最後回補日」：高券資比股票開盤買、收盤賣（強制回補買盤）
  sw1  除權息前融券強制回補：高券資比股票在除權息前 pre 天買、最後回補日收盤賣
  sw2  月營收年增由負轉正（連 2 個月衰退後，這個月年增 ≥ yoy）：10 日後買、抱 H 天
  sw3  融資大減、股價大漲（籌碼從散戶換到強手）：隔天開盤買、抱 H 天
用法：python scripts/research_ideas_20261215.py dt1|dt2|dt3|sw1|sw2|sw3
結果：data/research/ideas/20261215.json（每個想法一個鍵；八步驗證、變體、案例、bt.report 產生的報告文字）
個股日線 yahoo_adj 只在 Actions 快取裡；沙盒只能用假資料試跑（假資料結果不能用）
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Spec, report, run_pipeline  # noqa: E402
from bt.validate import annual, metrics  # noqa: E402

G = N.G
DATE = "20261215"
OUT = N.P.DATA / "research" / "ideas" / f"{DATE}.json"
SCRIPT = f"scripts/research_ideas_{DATE}.py"
SHORT_END = "2021-11-12"   # 個股融券餘額只到這天（margin_stock_hist；2021-11 起的 margin_stock 沒有融券欄）


# ------------------------------------------------------------------ 共用資料
def _shift(x: np.ndarray, k: int) -> np.ndarray:
    """第 t 列放 t−k 的值"""
    y = np.full_like(x, np.nan, dtype=float)
    if k < len(x):
        y[k:] = x[:-k] if k else x
    return y


def margin(idx: int) -> np.ndarray:
    """個股融資融券（張）對齊 G：idx 0＝融資餘額、4＝融券餘額（融券只有 2013-01～2021-11）"""
    key = f"MG{idx}"
    if key in G:
        return G[key]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        p = N.P.DATA / "research" / f
        if not p.exists():
            continue
        z = json.load(gzip.open(p))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and len(x) > idx and x[idx] is not None:
                    M[t, j] = x[idx]
    G[key] = M
    return M


def ex_days() -> np.ndarray:
    """除權息交易日：還原因子 K（還原價÷原始價）當天比前一天大 0.3%～50%（配息或配股；> 50% 多半是減資、分割，不算）
    除權息日期在公告時就知道（通常提前一個月以上），所以拿它往前推 N 天當訊號不算偷看"""
    if "EXD" in G:
        return G["EXD"]
    K = G["K"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = K / _shift(K, 1)
        x = (r > 1.003) & (r < 1.5) & ~G["BAD"]
    G["EXD"] = np.nan_to_num(x, nan=False).astype(bool)
    return G["EXD"]


def short_ratio():
    """券資比＝融券餘額÷融資餘額（第 t 天收盤後公布）"""
    S, M = margin(4), margin(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return S / M, S


def _summ(res) -> dict:
    m = metrics(res) or {}
    t = m.get("trades") or {}
    a = metrics(res, None, "2019-12-31") or {}
    b = metrics(res, "2020-01-01") or {}
    return {"sharpe": m.get("sharpe"), "ann": annual(m) if m else None, "mdd": m.get("mdd"), "n": t.get("n"),
            "avg": t.get("avg"), "win": t.get("win"), "sh_le2019": a.get("sharpe"), "sh_2020": b.get("sharpe")}


def _cases(res, k=3) -> dict:
    tr = sorted(res.trades, key=lambda x: x["ret"])
    f = lambda x: {"in": x["in"], "out": x["out"], "code": x["code"], "ret": round(x["ret"] * 100, 2), "why": x.get("why")}  # noqa: E731
    return {"best": [f(x) for x in tr[-k:][::-1]], "worst": [f(x) for x in tr[:k]],
            "recent": [f(x) for x in sorted(res.trades, key=lambda x: x["in"])[-k:]]}


def _save(key: str, obj: dict):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    doc[key] = obj
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", OUT, key)


def go(key: str, spec: Spec, run, variants: dict, surv: str):
    out = run_pipeline(spec, run, n_random=5, walk_forward=True)
    base = run(spec.params)
    var = {}
    for lab, fn in variants.items():
        try:
            var[lab] = _summ(fn())
        except Exception as e:  # noqa: BLE001
            var[lab] = {"error": str(e)}
        print("  變體", lab, var[lab], flush=True)
    md = report.build(out, conclusion="（見 docs/research/ideas/20261215.md）", optimizations=[], application="未上線（每日想法，只是研究）",
                      cases=None, data_check=N.data_check_px(), survivorship=surv)
    g = out["gate"]
    print(key, g["verdict"], f"pass {g['pass']} fail {g['fail']}")
    for c in g["checks"]:
        print("  ", "✅" if c["ok"] else "❌" if c["ok"] is False else "—", c["name"], c["detail"])
    _save(key, {"spec": spec.__dict__, "steps": out["steps"], "gate": g, "untested": out.get("untested"),
                "variants": var, "cases": _cases(base), "md": md})


SURV = "只有現在還掛牌的股票（Yahoo 還原日線）：期間內下市、被併購的不在樣本 → 實際會比回測差"
COMMON = dict(data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/px_cache.npz"],
              script=SCRIPT, live="未上線（每日想法研究）", oos_clean=True)


# ================================================================== dt1 季底作帳
def quarter_last(months=("03", "06", "09", "12"), offset=0) -> np.ndarray:
    days = G["days"]
    x = np.zeros(len(days), bool)
    for t in range(len(days) - 1):
        if days[t][5:7] in months and days[t + 1][5:7] != days[t][5:7]:
            if 0 <= t - offset:
                x[t - offset] = True
    return x


DT1 = Spec(
    id="idea_dt_qend", name="季底最後一個交易日強勢股當沖做多（基金作帳）", kind="daytrade",
    idea="每季最後一個交易日（3、6、9、12 月底），投信、基金經理人要讓季報上的持股好看，常在當天（尤其尾盤）拉抬手上的強勢股。"
         "做法：前一天收盤先選出近 20 天漲最多的熱門股，季底那天開盤買、收盤賣。",
    economics="誰虧錢給你：季底在收盤附近賣給作帳買盤的人、以及基金的受益人（作帳買在高點）。"
              "為什麼沒被套利掉：作帳的是持有人自己，為了季報排名願意付價格；拉高的幅度小、只有一天，規模做不大。"
              "什麼情況會失效：主管機關查作帳、基金不再看季底排名、太多人提前卡位（效果移到前幾天）；作帳的股票不一定是我們選的「近 20 天強勢」。",
    hypothesis="季底最後一天，基金作帳讓近期強勢股白天上漲",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元",
    entry="季底最後一個交易日（日曆就知道）；前一天收盤的近 20 天還原漲幅 ≥ mom，取漲最多的前 5 檔；09:00 開盤價買（開盤漲停買不到）",
    exit="當天收盤賣（收盤跌停賣不掉 → 隔天開盤）", stop="不設停損（停損未測）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="前一天收盤決定名單；09:00 開盤價買、13:30 收盤價賣",
    start="2014-01-06", is_end="2020-12-31",
    params={"mom": 0.15, "top": 5}, grid={"mom": [0.05, 0.10, 0.15, 0.25], "top": [3, 5, 10]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一年 4 天 × 最多 5 檔", **COMMON)


def dt1_sig(p, qmask=None):
    F = N.feats()
    q = quarter_last() if qmask is None else qmask
    with np.errstate(invalid="ignore"):
        r20p = N.prev(F["r20"])
        sig = N.liquid(True) & (r20p >= p["mom"]) & q[:, None]
    return np.nan_to_num(sig, nan=False).astype(bool), np.nan_to_num(r20p)


def dt1_run(p, cost_mult=1.0, seed=None, qmask=None):
    s, sc = dt1_sig(p, qmask)
    return N.dt_sim(s, sc, "long", cost_mult=cost_mult, top=p["top"], start=DT1.start, seed=seed)


def dt1():
    p = DT1.params
    allm = quarter_last(months=tuple(f"{m:02d}" for m in range(1, 13)))
    v = {"每個月最後一天（不只季底）": lambda: dt1_run(p, qmask=allm),
         "只有非季底的月底": lambda: dt1_run(p, qmask=allm & ~quarter_last()),
         "安慰劑：季底前一天": lambda: dt1_run(p, qmask=quarter_last(offset=1)),
         "安慰劑：季底後第一天（作帳後回吐？做多）": lambda: dt1_run(p, qmask=np.roll(quarter_last(), 1)),
         "不限強勢（mom ≥ −100%，隨便 5 檔熱門股＝取 20 日漲最多）": lambda: dt1_run({**p, "mom": -1.0})}
    go("dt1", DT1, dt1_run, v, SURV)


# ================================================================== dt2 族群補漲
def group_ret():
    """每天每個產業（官方產業別，現在的分類）股池內等權漲跌；回傳 (每檔所屬產業的平均, 產業成員數)"""
    if "GRP" in G:
        return G["GRP"]
    import research_new_high as nh
    sec = nh.sector_map()
    names = sorted({v for v in sec.values() if v})
    gi = {n: i for i, n in enumerate(names)}
    gid = np.array([gi.get(sec.get(c), -1) for c in G["codes"]])
    F = N.feats()
    u = N.liquid(False)
    r = np.where(u & np.isfinite(F["r1"]), F["r1"], np.nan)
    T, S = r.shape
    gm = np.full((T, S), np.nan)
    gn = np.zeros((T, S))
    for g in range(len(names)):
        js = np.flatnonzero(gid == g)
        if len(js) < 3:
            continue
        sub = r[:, js]
        cnt = np.sum(np.isfinite(sub), axis=1)
        with np.errstate(invalid="ignore"):
            tot = np.nansum(sub, axis=1)
            # 不含自己的族群平均（避免自己拉低族群）
            for k, j in enumerate(js):
                own = np.nan_to_num(sub[:, k])
                n_ = cnt - np.isfinite(sub[:, k])
                gm[:, j] = np.where(n_ > 0, (tot - own) / np.maximum(n_, 1), np.nan)
                gn[:, j] = n_
    G["GRP"] = (gm, gn)
    return G["GRP"]


DT2 = Spec(
    id="idea_dt_laggard", name="族群大漲、個股落後隔天補漲（當沖做多）", kind="daytrade",
    idea="同一個產業前一天大漲（其他成員平均漲 ≥ grp），但這檔自己沒跟上（漲 ≤ lag、跌不超過 3%）。"
         "散戶和題材資金隔天會找「還沒漲的同族群股」補漲 → 隔天開盤買、收盤賣。",
    economics="誰虧錢給你：前一天在族群大漲時賣掉落後股的人、以及隔天開高後追不上的賣方。"
              "為什麼沒被套利掉：資訊在族群內擴散需要時間（大型股先動、小型股慢），每檔量小、規模做不大。"
              "什麼情況會失效：落後是因為自己有利空（那就是「強勢族群裡的弱勢股」，線上 gWeak 是放空這種股票、而且有效 → 這個想法可能剛好相反）；"
              "族群大漲是一次性消息、隔天就退燒。",
    hypothesis="族群大漲日沒跟上的成員，隔天白天補漲",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；族群＝官方產業別（現在的分類），前一天股池內其他成員 ≥ 4 檔",
    entry="前一天：族群其他成員平均漲 ≥ grp、自己漲 ≤ lag 且 ≥ −3%；今天 09:00 開盤價買（開盤漲停不買）；一天最多 5 檔，族群漲幅減自己漲幅最大的優先",
    exit="當天收盤賣（收盤跌停 → 隔天開盤）", stop="不設停損（停損未測）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="前一天收盤決定名單；09:00 開盤價買、收盤價賣",
    start="2014-01-06", is_end="2020-12-31",
    params={"grp": 0.03, "lag": 0.0}, grid={"grp": [0.02, 0.03, 0.04, 0.05], "lag": [-0.01, 0.0, 0.01]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一天最多 5 檔", **COMMON)


def dt2_sig(p):
    F = N.feats()
    gm, gn = group_ret()
    with np.errstate(invalid="ignore"):
        c = (gm >= p["grp"]) & (gn >= 4) & (F["r1"] <= p["lag"]) & (F["r1"] >= p.get("lo", -0.03)) & N.liquid(False)
        sc = gm - F["r1"]
    return np.nan_to_num(N.prev(c), nan=False).astype(bool), np.nan_to_num(N.prev(sc))


def dt2_run(p, cost_mult=1.0, seed=None, side="long", stop=None):
    s, sc = dt2_sig(p)
    return N.dt_sim(s, sc, side, cost_mult=cost_mult, top=5, start=DT2.start, seed=seed, stop=stop)


def dt2():
    p = DT2.params
    v = {"反過來放空（gWeak 的隔天版，昨收 +7.5% 停損）": lambda: dt2_run(p, side="short", stop=("prev", 0.075)),
         "停損 開盤價 −3%": lambda: dt2_run(p, stop=("open", 0.03)),
         "族群漲 ≥ 3% 但個股也漲 ≥ 3%（跟漲的，對照）": lambda: dt2_run({"grp": 0.03, "lag": 9.0, "lo": 0.03})}
    go("dt2", DT2, dt2_run, v, SURV + "；族群用現在的產業分類（過去換過產業的股票會分錯，影響小）")


# ================================================================== dt3 融券最後回補日
def cover_day_mask(off_before_ex: int) -> np.ndarray:
    """mask[t,j]＝t 是 j 的除權息交易日往前 off 個交易日"""
    E = ex_days()
    m = np.zeros_like(E)
    if off_before_ex > 0:
        m[:-off_before_ex] = E[off_before_ex:]
    else:
        m = E.copy()
    return m


DT3 = Spec(
    id="idea_dt_lastcover", name="融券最後回補日高券資比股當沖做多", kind="daytrade",
    idea="除權息前，融券一定要在「最後回補日」（停止過戶前第 6 個營業日，約除權息交易日往前 4 個交易日）以前買回來還，"
         "很多融券戶拖到最後一天才回補。券資比高的股票，那天開盤買、收盤賣，吃強制回補的買盤。",
    economics="誰虧錢給你：被制度強迫在固定日期買回的融券戶（不看價格，只要還券）。"
              "為什麼沒被套利掉：日期公開但每檔規模小；借券（SBL）賣出不用強制回補，大戶多用借券，剩下的融券多是散戶；"
              "很多融券戶早就提前回補，最後一天的買盤不一定大。什麼情況會失效：融券戶都提前回補（效果移到前幾天，見 sw1）；"
              "券資比低的股票沒有回補壓力；回補日推算錯（這裡用除權息日往前 4 個交易日推定，沒有官方回補日資料）。",
    hypothesis="融券最後回補日的強制買盤讓高券資比股票白天上漲",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；前一天融券餘額 ≥ 300 張、券資比 ≥ sr",
    entry="除權息交易日往前 off 個交易日（推定最後回補日）09:00 開盤價買；一天最多 5 檔，券資比高的優先",
    exit="當天收盤賣", stop="不設停損（停損未測）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="除權息日期公告就知道；券資比用前一天收盤後公布的；09:00 開盤價買、收盤價賣",
    start="2013-03-01", is_end="2018-12-31",
    params={"sr": 0.15, "off": 4}, grid={"sr": [0.05, 0.10, 0.15, 0.25], "off": [3, 4, 5]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬）；除權息旺季 6～8 月集中",
    parts=[("2013-2015", "2013-01-01", "2015-12-31"), ("2016-2018", "2016-01-01", "2018-12-31"), ("2019-2021", "2019-01-01", "2021-12-31")],
    **COMMON)


def dt3_sig(p):
    sr, sb = short_ratio()
    with np.errstate(invalid="ignore"):
        c = N.prev((sr >= p["sr"]) & (sb >= 300)) & N.liquid(True) & cover_day_mask(p["off"])
    return np.nan_to_num(c, nan=False).astype(bool), np.nan_to_num(N.prev(sr))


def dt3_run(p, cost_mult=1.0, seed=None):
    s, sc = dt3_sig(p)
    return N.dt_sim(s, sc, "long", cost_mult=cost_mult, top=5, start=DT3.start, seed=seed, end=SHORT_END)


def dt3():
    p = DT3.params
    v = {"不看券資比（所有除權息股，對照）": lambda: dt3_run({**p, "sr": -1.0}),
         "除權息當天（off 0）": lambda: dt3_run({**p, "off": 0}),
         "停止融券賣出前一天（off 6）": lambda: dt3_run({**p, "off": 6})}
    go("dt3", DT3, dt3_run, v, SURV + "；融券資料只到 2021-11-12，之後不知道")


# ================================================================== sw1 除權息前融券回補（波段）
SW1 = Spec(
    id="idea_sw_shortcover", name="除權息前融券強制回補（高券資比，波段）", kind="swing",
    idea="除權息前融券要強制回補、而且停止融券賣出（約除權息前 5 個交易日起），券資比高的股票在這段期間只有回補買盤、沒有新空單。"
         "做法：除權息交易日往前 pre 個交易日開盤買，推定的最後回補日（除權息前 4 個交易日）收盤賣，不參加除權息。",
    economics="誰虧錢給你：被制度強迫回補的融券戶（散戶居多）。為什麼沒被套利掉：每檔規模小、日期分散；"
              "知道的人提前卡位會讓效果提前（所以 pre 要測）。什麼情況會失效：融券戶改用借券（不用強制回補）；"
              "券資比高常常代表有壞消息（空方是對的），回補完就繼續跌；第三輪測過「除息前 7 天卡位（不看券資比）」每筆 −0.76%。",
    hypothesis="高券資比股票在除權息前的強制回補期間有超額報酬",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；訊號日收盤融券餘額 ≥ 500 張、券資比 ≥ sr",
    entry="除權息交易日往前 pre+1 個交易日收盤決定、隔天開盤買（開盤漲停買不到）；同一天多檔券資比高的優先；最多同時 10 檔",
    exit="推定最後回補日（除權息前 4 個交易日）收盤賣（跌停賣不掉順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利", execution="收盤決定、隔天開盤成交",
    start="2013-03-01", is_end="2018-12-31",
    params={"sr": 0.15, "pre": 8}, grid={"sr": [0.10, 0.15, 0.25], "pre": [6, 8, 10]},
    cost="stock_swing", capital_note="10 格等權，除權息旺季（6～8 月）才有部位，其他時間空手",
    parts=[("2013-2015", "2013-01-01", "2015-12-31"), ("2016-2018", "2016-01-01", "2018-12-31"), ("2019-2021", "2019-01-01", "2021-12-31")],
    **COMMON)


def sw1_sig(p):
    sr, sb = short_ratio()
    m = cover_day_mask(p["pre"] + 1)
    with np.errstate(invalid="ignore"):
        c = (sr >= p["sr"]) & (sb >= 500) & N.liquid(False) & m
    return np.nan_to_num(c, nan=False).astype(bool), np.nan_to_num(sr)


def sw1_run(p, cost_mult=1.0, seed=None):
    s, sc = sw1_sig(p)
    return N.sw_sim(s, sc, H=p["pre"] - 3, N=10, cost_mult=cost_mult, start=SW1.start, seed=seed, end=SHORT_END)


def sw1():
    p = SW1.params
    v = {"不看券資比（除權息前卡位，對照）": lambda: sw1_run({**p, "sr": -1.0}),
         "券資比 ≥ 30%": lambda: sw1_run({**p, "sr": 0.30})}
    go("sw1", SW1, sw1_run, v, SURV + "；融券資料只到 2021-11-12，之後不知道")


# ================================================================== sw2 營收年增由負轉正
def revenue_yoy():
    """{月份: {代號: 年增率}}；revenue_hist（2011-01～2023-08）＋ data/fund/revenue（2023-09 起）"""
    if "YOY" in G:
        return G["YOY"]
    rev = {}
    p = N.P.DATA / "research" / "revenue_hist.json"
    if p.exists():
        rev.update(json.loads(p.read_text(encoding="utf-8")))
    for fp in sorted((N.P.DATA / "fund" / "revenue").glob("20*.json")):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        rev[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
    yoy = {}
    for m, d in rev.items():
        yoy[m] = {c: v[0] / v[1] - 1 for c, v in d.items() if v and v[0] and v[1] and v[1] > 0}
    G["YOY"] = yoy
    return yoy


def _mprev(m: str, k: int) -> str:
    y, mm = int(m[:4]), int(m[5:7]) - k
    while mm < 1:
        y, mm = y - 1, mm + 12
    return f"{y}-{mm:02d}"


SW2 = Spec(
    id="idea_sw_revturn", name="月營收年增由負轉正（連 2 個月衰退後轉正，波段）", kind="swing",
    idea="一家公司營收連續 2 個月比去年同期衰退，這個月突然轉成年增 ≥ yoy，代表景氣或接單出現拐點。"
         "市場（尤其看趨勢的法人）調整預期比較慢 → 公布截止日（每月 10 日）收盤後決定，隔天開盤買，抱 H 個交易日。",
    economics="誰虧錢給你：還在用「營收衰退」印象賣出的投資人、以及低估拐點持續性的賣方（營收公布後的價格漂移）。"
              "為什麼沒被套利掉：單月營收雜訊大（一次性出貨、匯率），很多拐點是假的，大資金不願只看一個月；中小型股研究覆蓋少。"
              "什麼情況會失效：轉正只是去年基期低（去年同月特別差）；市場早就從訂單、同業看到拐點、公布前股價就漲完"
              "（第三輪「營收創新高＋年增 30%」就是這樣失敗的：−0.54%／10 天）。",
    hypothesis="營收年增由負轉正的拐點，公布後股價會持續反應",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；有月營收資料",
    entry="營收月份 m 的前兩個月年增 < 0、m 月年增 ≥ yoy；m+1 月 10 日（含）以後第一個交易日收盤決定，隔天開盤買（開盤漲停買不到）；"
          "同一天多檔年增高的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停賣不掉順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利",
    execution="月營收最晚 10 日公布 → 10 日（含）後第一個交易日收盤才確定全部公布，隔天開盤買；很多公司更早公布，所以這樣算是偏晚、偏保守",
    start="2012-01-02", is_end="2019-12-31",
    params={"yoy": 0.10, "H": 20}, grid={"yoy": [0.05, 0.10, 0.20, 0.30], "H": [10, 20, 40]},
    cost="stock_swing", capital_note="10 格等權、複利；每月一批訊號", **COMMON)


def sw2_sig(p, need_neg=2):
    days = G["days"]
    yoy = revenue_yoy()
    ci = {c: j for j, c in enumerate(G["codes"])}
    sig = np.zeros(G["C"].shape, bool)
    sc = np.zeros(G["C"].shape)
    for m in sorted(yoy):
        y, mm = int(m[:4]), int(m[5:7]) + 1
        if mm > 12:
            y, mm = y + 1, 1
        d0 = f"{y}-{mm:02d}-10"
        t = next((i for i, d in enumerate(days) if d >= d0), None)
        if t is None or days[t][:7] != d0[:7]:
            continue
        cur = yoy[m]
        prevs = [yoy.get(_mprev(m, k), {}) for k in range(1, need_neg + 1)]
        for c, v in cur.items():
            j = ci.get(c)
            if j is None or v < p["yoy"] or v > 5:
                continue
            if all(c in pv and pv[c] < 0 for pv in prevs):
                sig[t, j] = True
                sc[t, j] = v
    u = N.liquid(False)
    return sig & u, sc


def sw2_run(p, cost_mult=1.0, seed=None, need_neg=2):
    s, sc = sw2_sig(p, need_neg)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW2.start, seed=seed)


def sw2():
    p = SW2.params
    v = {"不要求前 2 個月衰退（只要年增 ≥ 10%，對照）": lambda: sw2_run(p, need_neg=0),
         "要求前 3 個月衰退": lambda: sw2_run(p, need_neg=3)}
    go("sw2", SW2, sw2_run, v, SURV)


# ================================================================== sw3 融資退場、股價上漲
SW3 = Spec(
    id="idea_sw_margout", name="融資大減、股價大漲（籌碼換手到強手，波段）", kind="swing",
    idea="近 20 天股價漲 ≥ pr，但融資餘額同期減少 ≥ mc：散戶（融資）一路賣，價格卻往上，代表買的是法人、大戶等強手，"
         "籌碼越來越乾淨 → 收盤確認，隔天開盤買，抱 H 個交易日。",
    economics="誰虧錢給你：賣太早的融資散戶（處分效應：漲了就想賣），以及之後追價買在更高的人。"
              "為什麼沒被套利掉：融資資料是收盤後才公布的雜訊資料，大資金很少用；條件同時成立的股票不多。"
              "什麼情況會失效：融資減少是因為「停資」（處置、全額交割、現增停資）或券商調降成數，不是散戶自願賣；"
              "股價上漲是一次性消息、之後回吐；2021 年後散戶結構改變。",
    hypothesis="融資退場而價格上漲的股票，籌碼乾淨、後續續漲",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；20 天前融資餘額 ≥ 1000 張",
    entry="收盤：近 20 天還原漲幅 ≥ pr、融資餘額 20 天減少 ≥ mc、收盤在 20 日線上 → 隔天開盤買（開盤漲停買不到）；融資減最多的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停賣不掉順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利", execution="收盤後融資公布 → 隔天開盤成交",
    start="2013-03-01", is_end="2019-12-31",
    params={"pr": 0.10, "mc": 0.15, "H": 10}, grid={"pr": [0.05, 0.10, 0.20], "mc": [0.10, 0.15, 0.25], "H": [5, 10, 20]},
    cost="stock_swing", capital_note="10 格等權、複利", **COMMON)


def sw3_sig(p, sign=-1):
    F = N.feats()
    M = margin(0)
    M20 = _shift(M, 20)
    with np.errstate(invalid="ignore", divide="ignore"):
        mchg = M / M20 - 1
        mc = (mchg <= -p["mc"]) if sign < 0 else (mchg >= p["mc"])
        c = (F["r20"] >= p["pr"]) & mc & (M20 >= 1000) & (G["A"] >= F["ma20"]) & N.liquid(False)
    return np.nan_to_num(c, nan=False).astype(bool), np.nan_to_num(-sign * mchg)


def sw3_run(p, cost_mult=1.0, seed=None, sign=-1, stop=None):
    s, sc = sw3_sig(p, sign)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW3.start, seed=seed, stop=stop)


def sw3():
    p = SW3.params
    v = {"相反：融資大增、股價大漲（散戶追價，對照）": lambda: sw3_run(p, sign=1),
         "停損 進場價 −10%": lambda: sw3_run(p, stop=0.10),
         "只有股價漲（不看融資，對照）": lambda: sw3_run({**p, "mc": -9.0})}
    go("sw3", SW3, sw3_run, v, SURV)


# ================================================================== chk 除權息日偵測檢核（dt3／sw1 用）
def chk():
    """還原因子跳動偵測的除權息日 vs data/strategy/exdiv_hq_hist.json（2022 起的實際除息日）；各條件逐層剩幾個"""
    E = ex_days()
    days = G["days"]
    yrs = sorted({d[:4] for d in days})
    per_year = {y: int(E[[i for i, d in enumerate(days) if d[:4] == y]].sum()) for y in yrs}
    u1 = N.liquid(True)
    sr, sb = short_ratio()
    with np.errstate(invalid="ignore"):
        c_sr = N.prev((sr >= 0.15) & (sb >= 300))
        has_sr = N.prev(np.isfinite(sr))
    layers = {}
    for off in (0, 4):
        m = cover_day_mask(off)
        t_end = G["di"].get(SHORT_END, len(days))
        mm = m.copy()
        mm[t_end:] = False
        layers[off] = {"事件": int(mm.sum()), "＆前一天股池": int((mm & u1).sum()), "＆有融券資料": int((mm & u1 & has_sr).sum()),
                       "＆券資比≥15%且≥300張": int((mm & u1 & c_sr).sum()), "＆當天價格可信": int((mm & u1 & c_sr & ~G["BAD"]).sum())}
    hist = json.loads((N.P.DATA / "strategy" / "exdiv_hq_hist.json").read_text(encoding="utf-8"))
    ci = {c: j for j, c in enumerate(G["codes"])}
    hit = {"同一天": 0, "前一天": 0, "後一天": 0, "沒抓到": 0, "沒有價格": 0}
    for k in hist:
        c, d = k.split("_")
        j, t = ci.get(c), G["di"].get(d)
        if j is None or t is None:
            hit["沒有價格"] += 1
            continue
        if E[t, j]:
            hit["同一天"] += 1
        elif t > 0 and E[t - 1, j]:
            hit["前一天"] += 1
        elif t + 1 < len(days) and E[t + 1, j]:
            hit["後一天"] += 1
        else:
            hit["沒抓到"] += 1
    K = G["K"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = K / _shift(K, 1)
    raw_jump = int(np.nansum((r > 1.003) & (r < 1.5)))
    bad_on_jump = int(np.nansum((r > 1.003) & (r < 1.5) & G["BAD"]))
    out = {"per_year": per_year, "layers": layers, "vs_exdiv_hq_hist_2022+": hit, "raw_jump": raw_jump, "bad_on_jump": bad_on_jump}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    _save("chk", out)


if __name__ == "__main__":
    fn = {"chk": chk, "dt1": dt1, "dt2": dt2, "dt3": dt3, "sw1": sw1, "sw2": sw2, "sw3": sw3}
    keys = [a for a in sys.argv[1:] if a in fn] or [k for k in fn if k != "chk"]
    for k in keys:
        print("=" * 20, k, flush=True)
        fn[k]()
