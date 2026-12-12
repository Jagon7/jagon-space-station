#!/usr/bin/env python3
"""
盤中當沖（放空）：開高爆量跌破開盤區間 —— 2026-12-12 第二輪新策略（docs/BACKTEST_SOP.md）
  每天成交前 120 名（開盤前就知道），開高 ≥ 1%、09:00～09:14 成交量 ≥ 前 20 天同時段平均 3 倍，
  09:15 以後第一根 1 分 K 收盤跌破 09:00～09:14 最低價 → 下一分鐘開盤價放空，收盤回補（停損昨收 +7.5%）
資料：data/research/intraday_1m（1 分 K；2025-01 起每天成交前 120 名都有抓，是不偏的股池）
用法：python scripts/research_dt_orbshort.py [--md]
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_m1 as M1  # noqa: E402
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, costs  # noqa: E402

FROM = "2025-01-02"
TOPN = 120
LAST = 210          # 12:30 以後的突破不做
WINDOWS = (10, 15, 30)
N_RAND = 5          # 隨機對照：每個股票日先抽 5 個隨機進場分鐘

SPEC = Spec(
    id="dt_orbshort",
    name="開高爆量跌破開盤區間（盤中當沖放空）",
    kind="daytrade",
    idea="熱門股開高、開盤 15 分鐘就爆出平常 3 倍以上的量，之後股價跌破開盤 15 分鐘的最低點，代表開盤追價的買盤已經用完、"
         "上面套了一堆人。做法：09:15 以後第一根 1 分 K 收盤跌破 09:00～09:14 最低價，下一分鐘放空，收盤回補，碰昨收 +7.5% 停損。",
    economics="誰虧錢給你：開盤追高的買盤（前一晚看新聞、開盤市價追），他們在開盤 15 分鐘爆量買進；跌破開盤區間後這些人開始停損，"
              "賣壓接著出來。台股大型熱門股本來就是「晚上漲、白天跌」（2025 起每天成交前 120 名 09:30 買到收盤平均 −0.26%），"
              "爆量開高後轉弱的更明顯。為什麼沒被套利掉：要盤中即時看 1 分 K、要有券源和當沖資格，每筆只有 0.3～0.4%，"
              "大資金做不了；跌破後常常再拉回測區間（停損放在昨收 +7.5% 才不會被洗掉）。"
              "什麼情況會失效：開低的股票沒效果（實測開低再跌破區間放空每筆 +0.1%）；量沒放大的沒效果（全部跌破每筆 +0.02%）；"
              "只有 2025 年起不到 2 年的資料，多頭格局不同時可能不一樣。",
    hypothesis="開高爆量的熱門股，跌破開盤區間＝開盤追價買盤耗盡，白天回吐（隔夜追價、白天修正的盤中版）",
    universe="普通股、每天前一天 20 日均成交金額前 120 名（開盤前就知道）；有 1 分 K 的股票日（2025-01 起 93%）",
    entry="開盤 ≥ +1%（對昨收）；09:00～09:14 成交量 ≥ 前 20 天同時段平均 3 倍；09:15～12:30 第一根 1 分 K 收盤 < 09:00～09:14 最低價 "
          "→ 下一分鐘開盤價放空；一天最多 10 檔，量比大的優先",
    exit="當天收盤回補（收盤漲停補不回 → 隔天開盤回補）",
    stop="昨收 +7.5% 停損（使用者規定，所有當沖空單一律）；回測過「回到開盤區間最高價停損」",
    sizing="每筆 1 單位（例：10 萬），一天最多 10 檔；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="1 分 K：訊號那根收盤確認、下一根開盤價成交（延遲 1 分鐘）；停損碰到就用停損價（跳空穿過用該分鐘開盤價）；收盤價回補",
    data=["data/research/intraday_1m（永豐 1 分 K；2025-01 起每天前 20 日均成交前 120 名）", "data/research/yahoo_adj（日線，算股池與參考價）"],
    start=FROM,
    is_end="2025-09-30",
    params={"w": 15, "rv": 3.0, "gap": 0.01, "n": 10, "stop": "prev"},
    grid={"w": [10, 15, 30], "rv": [2.0, 3.0, 4.0], "gap": [0.0, 0.01, 0.02]},
    cost="stock_daytrade",
    capital_note="每筆 1 單位（建議 5～10 萬），一天最多 10 檔；約 4 成交易日有訊號",
    script="scripts/research_dt_orbshort.py",
    live="未上線（研究）",
    oos_clean=False,
)

_EV: dict | None = None


def _top_keys():
    G, F = N.G, N.feats()
    days, codes = G["days"], G["codes"]
    t0 = next(i for i, d in enumerate(days) if d >= FROM)
    pool = defaultdict(list)
    for t in range(t0, len(days)):
        x = np.nan_to_num(F["val20p"][t], nan=-1)
        x[G["BAD"][t]] = -1
        for j in np.argsort(-x)[:TOPN]:
            if x[j] > 0:
                pool[days[t]].append(codes[j])
    return pool


def _path_exit(b, i0, entry, sp, close, lu_close, nxt):
    """空單：第 i0 根開盤進場後，碰 sp 停損（跳空穿過用開盤價），否則收盤；收盤漲停 → 隔天開盤"""
    hit = np.flatnonzero(b[i0:, 2] >= sp)
    if len(hit):
        k = i0 + hit[0]
        return (max(sp, b[k, 1]) if k > i0 else max(sp, entry)), "停損"
    if lu_close and np.isfinite(nxt):
        return nxt, "漲停補不回→隔天開盤"
    return close, "收盤"


def events() -> dict:
    """每個股票日：開高幅度、各區間長度的量、跌破進場點、兩種停損的出場價；另外先抽好隨機對照的進場"""
    global _EV
    if _EV is not None:
        return _EV
    G, F = N.G, N.feats()
    di, ci = G["di"], {c: i for i, c in enumerate(G["codes"])}
    pool = _top_keys()
    keys = {(d, c) for d, cs in pool.items() for c in cs}
    bars = M1.load(keys, G)
    rng = np.random.default_rng(12)
    rows, volw = [], defaultdict(dict)
    for (d, c), b in sorted(bars.items()):
        t, j = di[d], ci[c]
        ref, close = G["REF"][t, j], G["C"][t, j]
        if not (np.isfinite(ref) and np.isfinite(close)) or b[-1, 0] < 265:
            continue
        lu_close = close >= F["lu"][t, j] - 1e-9
        nxt = G["O"][t + 1, j] * G["K"][t + 1, j] / G["K"][t, j] if t + 1 < len(G["days"]) else np.nan
        sp_prev = ref * 1.075
        rec = {"d": d, "c": c, "gap": float(b[0, 1] / ref - 1), "w": {}, "rand": []}
        for w in WINDOWS:
            m = b[:, 0]
            rg = b[m < w]
            if not len(rg):
                continue
            volw[(c, w)][d] = float(rg[:, 5].sum())
            rh, rl = rg[:, 2].max(), rg[:, 3].min()
            idx = np.flatnonzero((m >= w) & (m <= LAST) & (b[:, 4] < rl))
            if not len(idx) or idx[0] + 1 >= len(b):
                continue
            i0 = idx[0] + 1
            e = b[i0, 1]
            if e <= F["ld"][t, j] + 1e-9 or e >= sp_prev:
                continue
            xp, why_p = _path_exit(b, i0, e, sp_prev, close, lu_close, nxt)
            xr, why_r = _path_exit(b, i0, e, min(rh, sp_prev), close, lu_close, nxt)
            rec["w"][w] = (int(b[i0, 0]), float(e), float(xp), why_p, float(xr), why_r)
        ok = np.flatnonzero((b[:, 0] >= 15) & (b[:, 0] <= LAST))
        for i0 in rng.choice(ok, size=min(N_RAND, len(ok)), replace=False) if len(ok) else []:
            e = b[i0, 1]
            if F["ld"][t, j] + 1e-9 < e < sp_prev:
                xp, why = _path_exit(b, i0, e, sp_prev, close, lu_close, nxt)
                rec["rand"].append((float(e), float(xp), why))
        rows.append(rec)
    # 量比：同一檔前 20 個「有 1 分 K 的日子」同區間量的平均（至少 10 天）
    for rec in rows:
        rec["rv"] = {}
        for w in WINDOWS:
            hist = volw.get((rec["c"], w), {})
            ds = sorted(x for x in hist if x < rec["d"])[-20:]
            if len(ds) >= 10 and rec["d"] in hist:
                avg = float(np.mean([hist[x] for x in ds]))
                rec["rv"][w] = hist[rec["d"]] / avg if avg > 0 else np.nan
    _EV = {"rows": rows, "pool": pool, "n_keys": len(keys), "n_bars": len(bars)}
    return _EV


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    ev = events()
    cst = costs.cost("stock_daytrade", cost_mult)
    w, use_rng = params["w"], params.get("stop", "prev") == "range"
    byday = defaultdict(list)
    for rec in ev["rows"]:
        x = rec["w"].get(w)
        rv = rec["rv"].get(w, np.nan)
        if x is None or not np.isfinite(rv) or rv < params["rv"] or rec["gap"] < params["gap"]:
            continue
        byday[rec["d"]].append((rv, rec, x))
    by_d_all = defaultdict(list)
    if seed is not None:
        for rec in ev["rows"]:
            if rec["rand"]:
                by_d_all[rec["d"]].append(rec)
    rnd = np.random.default_rng(seed) if seed is not None else None
    days = sorted(ev["pool"])
    pnl, trades = {d: 0.0 for d in days}, []
    for d in days:
        sel = sorted(byday.get(d, []), key=lambda z: -z[0])[: params["n"]]
        if rnd is not None and sel:
            cand = by_d_all.get(d, [])
            picks = rnd.choice(len(cand), size=min(len(sel), len(cand)), replace=False) if cand else []
            day = []
            for k in picks:
                rec = cand[k]
                e, xp, why = rec["rand"][int(rnd.integers(len(rec["rand"])))]
                r = -(xp / e - 1) - cst
                day.append(r)
                trades.append({"in": d, "out": d, "ret": float(r), "hold": 0, "code": rec["c"], "why": why})
            pnl[d] = float(sum(day))
            continue
        day = []
        for rv, rec, x in sel:
            mi, e, xp, why_p, xr, why_r = x
            xx, why = (xr, why_r) if use_rng else (xp, why_p)
            r = -(xx / e - 1) - cst
            day.append(r)
            trades.append({"in": d, "out": d, "ret": float(r), "hold": 0, "code": rec["c"], "why": why,
                           "min": mi, "rv": round(float(rv), 2), "gap": round(rec["gap"], 4), "open": e, "exit": xx})
        pnl[d] = float(sum(day))
    cnt = defaultdict(int)
    for x in trades:
        cnt[x["in"]] += 1
    cap = float(np.percentile(list(cnt.values()), 90)) if cnt else 1.0
    return Result(pnl=pnl, capital=max(1.0, cap), trades=trades)


def data_check() -> str:
    ev = events()
    n_day = len(ev["pool"])
    return (f"股池：{FROM} 起 {n_day} 個交易日、每天前一天 20 日均成交金額前 {TOPN} 名，共 {ev['n_keys']:,} 個股票日；"
            f"有 1 分 K 而且和 Yahoo 收盤差 ≤ 1.5% 的 {ev['n_bars']:,} 個（{ev['n_bars'] / max(1, ev['n_keys']):.0%}），其他不算；"
            f"1 分 K 用「第一根開盤＝Yahoo 開盤價」換成 Yahoo 尺度（research_m1.load）。量比需要同一檔前 20 個有資料的日子裡至少 10 天，"
            f"剛擠進前 120 名的股票前幾天沒有量比、不做。收盤價用 Yahoo 日線收盤（＝13:30 集合競價）。")


TEXTS: dict = {
    "conclusion": "不建議（9 項門檻只過 3 項）。照規定的昨收 +7.5% 停損，每筆只有 +0.10%、夏普 0.55，2025 年是虧的（−3%），只有 2026-04 以後賺；"
                  "成本加倍就虧錢。改用「回到開盤區間最高價停損」也只有 +0.11%。"
                  "教訓：篩選時看到每筆 +0.38%、夏普約 2，是篩選程式算量比時同一檔的日子沒有先照日期排序，平均量混進了未來的日子（偷看）；"
                  "正式程式只用過去 20 天後，效果幾乎消失。所以這個想法不做。",
    "app": "不上線。開高爆量轉弱的情況，現有的「早盤力竭反轉」（散戶擁擠股、09:30 前的 5 分 K 力竭）已經在處理。",
    "opt": [
        ("停損：回到開盤區間最高價（已測）", "每筆 +0.11%、夏普 0.60（規定的昨收 +7.5%：+0.10%、0.55）→ 差不多"),
        ("量比門檻 2×／3×／4×（已測，區間高點停損）", "每筆 +0.06%／+0.11%／+0.19%；4× 只有 310 筆、樣本內 −0.03%"),
        ("開盤區間 10／15／30 分鐘（已測）", "夏普 0.58／0.55／−0.43"),
        ("開高門檻 0%／1%／2%（已測）", "夏普 0.25／0.55／0.40"),
        ("進場時間（已測，區間高點停損）", "09:15～09:30 跌破每筆 +0.30%（285 筆）、09:30～10:00 +0.02%、10:00～11:00 −0.28%、11:00 以後 +0.18% → 只有開盤後很快跌破的有一點效果"),
        ("篩選版的量比（偷看未來）", "每筆 +0.38% → 修正後 +0.11%：這次最大的教訓，往後所有用「前 N 天平均」的研究都要先照日期排序"),
        ("只做 09:15～09:30 跌破的", "未測（看過結果才挑的時段，樣本太少）"),
        ("加大盤 09:15 走勢（加權同時翻黑）", "未測"),
        ("散戶擁擠股池（當沖比高）", "未測（就是早盤力竭反轉的股池）"),
        ("出場時間（10:00／11:00 提早回補）", "未測"),
    ],
    "cases": [
        "最好：2026-05-14 強茂 +10.6%；2026-07-22 漢翔 +8.5%",
        "最差：2026-02-25 聯茂 −9.8%；2026-05-11 新應材 −8.2%",
        "最近：2026-11-27 敬鵬 −1.9%；2026-12-02 3 檔平均 +5.1%（事欣科 +7.4%、全新 +5.2%、定穎投控 +2.8%）；2026-12-04 華星光 −3.6%",
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, data_check,
               "1 分 K 只有 2025 起；股池是「每天前一天成交前 120 名」，選股時不知道結果，沒有選樣偏差；"
               "但 Yahoo 日線只有現在還掛牌的股票（這兩年下市的少，影響小）")
