#!/usr/bin/env python3
"""
個股錘子線（Hammer）：下跌趨勢後出現長下影、實體在上方、幾乎沒有上影線 → 之後會不會反彈？（2026-12-17 使用者給的技術分析筆記）

事先寫死（看結果前）：
  下跌趨勢：近 20 天還原報酬 ≤ −10%，且還原收盤 < 20 日線
  錘子線（用當天原始開高低收）：振幅 rng＝高 − 低 ≥ 參考價 2%；下影 ≥ 2 × 實體；實體下緣 ≥ 低 + 0.6 × rng（實體在上方 40%）；上影 ≤ 0.1 × rng
  範圍：research_newstrat_lib.liquid（20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元）
  對照：同一天也在下跌趨勢、但不是錘子線的股票
  報酬：t+1 開盤買（還原價），持有到 t+h 收盤（h＝1、3、5、10、20）；每天先平均再跨日算 t（同一天的股票會一起漲跌）
  分層：紅 K／黑 K、量 ≥ 1.5 倍、大盤在季線上／下、20 天跌 ≥ 20%、下影 ≥ 3 倍實體
  樣本內 ≤ 2019-12-31、之後樣本外
  策略（八步驗證）：錘子線隔天開盤買、抱 H 天、最多 10 檔等權（sw_sim），下影長的優先
用法：python scripts/research_hammer.py [scan|sop|deep]（不給＝全部跑）
"""
from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Spec  # noqa: E402

G = N.G
IS_END = "2019-12-31"
HS = (1, 3, 5, 10, 20)
OUT = N.P.DATA / "research" / "hammer.json"
DOC = Path(__file__).resolve().parent.parent / "docs" / "research" / "hammer_scan.md"


def masks():
    F = N.feats()
    O, H, L, C, A = G["O"], G["H"], G["L"], G["C"], G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        rng = H - L
        body = np.abs(C - O)
        lo_b, hi_b = np.minimum(O, C), np.maximum(O, C)
        lower, upper = lo_b - L, H - hi_b
        down = (F["r20"] <= -0.10) & (A < F["ma20"])
        ok = N.liquid(False) & ~G["BAD"] & (rng >= 0.02 * G["REF"])
        ham = (lower >= 2 * body) & (lo_b >= L + 0.6 * rng) & (upper <= 0.1 * rng)
        layers = {"紅 K（收 > 開）": C > O, "黑 K 或平盤": C <= O, "量 ≥ 1.5 倍": G["V"] >= 1.5 * F["v20p"],
                  "量 < 1.5 倍": G["V"] < 1.5 * F["v20p"], "大盤季線上": (G["TW"] > F["tw_ma60"])[:, None] & np.ones_like(C, bool),
                  "大盤季線下": (G["TW"] <= F["tw_ma60"])[:, None] & np.ones_like(C, bool), "20 天跌 ≥ 20%": F["r20"] <= -0.20,
                  "20 天跌 10～20%": F["r20"] > -0.20, "下影 ≥ 3 倍實體": lower >= 3 * body, "下影 2～3 倍實體": lower < 3 * body}
        # 抄底參考（bottom_watch 的大盤回檔區）：加權距 60 日高點的跌幅
        tw = G["TW"]
        hi60 = np.array([np.nanmax(tw[max(0, i - 59):i + 1]) for i in range(len(tw))])
        dd = (tw / hi60 - 1)[:, None] * np.ones_like(C)
        layers.update({"抄底：大盤沒回檔（< 8%）": dd > -0.08, "抄底：大盤回檔 8～12%": (dd <= -0.08) & (dd > -0.12),
                       "抄底：大盤深跌 ≥ 12%": dd <= -0.12})
    base = np.nan_to_num(down & ok, nan=False).astype(bool)
    return base & np.nan_to_num(ham, nan=False).astype(bool), base, {k: np.nan_to_num(v, nan=False).astype(bool) for k, v in layers.items()}


def fwd(h):
    """t+1 開盤買、t+h 收盤賣的還原報酬（%），index＝訊號日 t"""
    A, O, K = G["A"], G["O"], G["K"]
    with np.errstate(invalid="ignore", divide="ignore"):
        Oa = O * K
        r = np.full_like(A, np.nan)
        r[:-h] = (A[h:] / Oa[1:len(A) - h + 1] - 1) * 100
    return r


def daily_stats(mask, R, lo, hi):
    days = G["days"]
    per = []
    n = 0
    for t, d in enumerate(days):
        if not (lo <= d <= hi):
            continue
        x = R[t][mask[t]]
        x = x[np.isfinite(x)]
        if len(x):
            per.append(float(x.mean()))
            n += len(x)
    if len(per) < 5:
        return None
    m, s = st.mean(per), st.stdev(per)
    return {"n": n, "days": len(per), "avg": m, "t": m / (s / len(per) ** 0.5) if s else 0}


def scan():
    ham, base, layers = masks()
    ctrl = base & ~ham
    res = {"is_end": IS_END, "rows": []}
    periods = (("樣本內", "2012-01-01", IS_END), ("樣本外", "2020-01-01", "2099-12-31"))
    for h in HS:
        R = fwd(h)
        row = {"h": h}
        for pn, lo, hi in periods:
            row[pn] = {"錘子線": daily_stats(ham, R, lo, hi), "對照（下跌、非錘子）": daily_stats(ctrl, R, lo, hi),
                       **{k: daily_stats(ham & m, R, lo, hi) for k, m in layers.items()},
                       **{"對照｜" + k: daily_stats(ctrl & m, R, lo, hi) for k, m in layers.items() if k.startswith("抄底")}}
        res["rows"].append(row)
        print(h, {pn: (row[pn]["錘子線"] or {}).get("avg") for pn, *_ in periods}, flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    f = lambda c: "—" if not c else f"{c['avg']:+.2f}%（t {c['t']:+.1f}、{c['n']} 筆）"  # noqa: E731
    L = ["# 錘子線現象掃描（個股、下跌趨勢後）", "",
         f"> `scripts/research_hammer.py scan`・Yahoo 還原日線・樣本內 ≤ {IS_END}・隔天開盤買到第 h 天收盤，不扣成本（波段來回成本約 0.47%）・每天先平均再算 t", ""]
    keys = ["錘子線", "對照（下跌、非錘子）"] + list(layers) + ["對照｜" + k for k in layers if k.startswith("抄底")]
    for row in res["rows"]:
        L += [f"## 持有 {row['h']} 天", "", "| 組別 | 樣本內 | 樣本外 |", "|---|---|---|"]
        L += [f"| {k} | {f(row['樣本內'].get(k))} | {f(row['樣本外'].get(k))} |" for k in keys]
        L.append("")
    try:   # 抄底研究（research_bottom.py）裡「大盤長下影線」的結果，當參考
        tl = json.loads((N.P.DATA / "research" / "bottom.json").read_text(encoding="utf-8"))["signals"]["TAIL"]
        L += ["## 參考：大盤長下影線（抄底研究 research_bottom.py，下影佔全天振幅 ≥ 60%）", "",
              "| 期間 | 次數 | 5 天 | 20 天 | 20 天勝率 | 20 天內再破底 |", "|---|---|---|---|---|---|"]
        for k, nm in (("train", "樣本內"), ("test", "樣本外")):
            x = tl[k]
            L.append(f"| {nm} | {x['n']} | {x['r5']:+.2f}% | {x['r20']:+.2f}% | {x['win20']}% | {x['newLow']}% |")
        L.append("")
    except (OSError, KeyError, ValueError):
        pass
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


SPEC = Spec(
    id="sw_hammer", name="個股錘子線（下跌後長下影）隔天買進", kind="swing",
    idea="股票跌了一段（20 天跌 ≥ 10%、在 20 日線下），某天出現錘子線：盤中殺很深、尾盤被買回來，收在當天高檔、幾乎沒有上影線。隔天開盤買、抱 H 天。",
    economics="誰虧錢給你：盤中恐慌殺低、停損在低點的賣方，以及看到下跌就放空、隔天被軋的空方。"
              "為什麼沒被套利掉：型態人人看得到，但錘子線在弱勢股裡很常出現，大部分其實是下跌中繼；能不能賺要看分層。"
              "什麼情況會失效：大盤空頭延續（買盤只是短暫撐盤）、公司基本面出事（下影線是解套賣壓暫歇）。",
    hypothesis="下跌後的錘子線代表賣壓被吸收，短期會反彈",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="t 收盤：下跌趨勢＋錘子線（四條件）→ t+1 開盤買（開盤漲停買不到）；下影 ÷ 實體大的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損 −8% 當變體測；錘子線低點停損因模擬器限制未測）",
    sizing="10 個等權格子、複利", execution="收盤確認、隔天開盤成交",
    start="2012-01-02", is_end=IS_END, params={"H": 5}, grid={"H": [3, 5, 10]}, cost="stock_swing",
    capital_note="10 格等權、複利",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/px_cache.npz"],
    script="scripts/research_hammer.py", live="未上線（研究）", oos_clean=True)


SPEC_DEEP = Spec(
    id="sw_hammer_deep", name="大盤深跌時的個股錘子線（抄底，抱 20 天）", kind="swing",
    idea="加權指數距 60 日高點跌 ≥ dd（大盤深跌、bottom_watch 的抄底區）時，個股出現錘子線（下跌後長下影、實體在上、幾乎沒上影）→ 隔天開盤買、抱 H 天。",
    economics="誰虧錢給你：大盤恐慌時被迫賣出的人（融資斷頭、停損、贖回），錘子線代表當天低檔有人承接、賣壓被吸收。"
              "為什麼沒被套利掉：深跌時大家不敢接、資金有限；訊號一年只集中在幾波大跌，報酬不平均。"
              "什麼情況會失效：空頭還沒走完（再破底）；只是大盤 beta（跟沒錘子線的股票一樣漲）。",
    hypothesis="大盤深跌時個股錘子線＝恐慌賣壓被承接，之後反彈比一般下跌股強",
    universe=SPEC.universe, entry="t 收盤：加權距 60 日高點跌 ≥ dd、個股下跌趨勢＋錘子線 → t+1 開盤買；下影長的優先；最多 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣", stop="不設停損（−8% 當變體）", sizing="10 個等權格子、複利",
    execution="收盤確認、隔天開盤成交", start="2012-01-02", is_end=IS_END, params={"H": 20, "dd": 0.12},
    grid={"H": [10, 20, 40], "dd": [0.10, 0.12, 0.15]}, cost="stock_swing", capital_note="10 格等權、複利",
    data=SPEC.data, script="scripts/research_hammer.py", live="未上線（研究）",
    oos_clean=False, notes=["分層（大盤深跌 ≥ 12%）是看過現象掃描全期結果才選的，樣本外不乾淨"])


def tw_dd():
    tw = G["TW"]
    hi60 = np.array([np.nanmax(tw[max(0, i - 59):i + 1]) for i in range(len(tw))])
    return tw / hi60 - 1


def run_deep(p, cost_mult=1.0, seed=None, stop=None, ctrl=False):
    ham, base, _ = masks()
    gate = tw_dd() <= -p["dd"]
    sig = (base & ~ham) if ctrl else ham
    with np.errstate(invalid="ignore", divide="ignore"):
        body = np.abs(G["C"] - G["O"])
        score = np.nan_to_num((np.minimum(G["O"], G["C"]) - G["L"]) / np.maximum(body, 0.01 * G["C"]))
    return N.sw_sim(sig & gate[:, None], score, H=p["H"], N=10, cost_mult=cost_mult, start=SPEC_DEEP.start, seed=seed, stop=stop)


def sop_deep():
    p = SPEC_DEEP.params
    mc = N.quick(run_deep(p, ctrl=True), "對照：深跌時下跌非錘子")
    m8 = N.quick(run_deep(p, stop=0.08), "停損 −8%")
    f = lambda m: f"夏普 {m.get('sharpe') or 0:.2f}、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、DD {m.get('mdd') or 0:.1f}%"  # noqa: E731
    texts = {"conclusion": "（見 docs/research/hammer_scan.md 抄底分層與下方驗證）",
             "opt": [("持有天數 H、深跌門檻 dd（已測）", "見第 5 步"), ("對照：同樣深跌時、下跌但沒錘子線的股票（已測）", f(mc)),
                     ("停損 −8%（已測）", f(m8)), ("錘子線低點停損", "未測"), ("量 ≥ 1.5 倍、黑 K 分層", "見 hammer_scan.md")],
             "app": "研究中，不上線。若有效可接在 bottom_watch 的抄底區推播（交給營運）。"}
    N.main_for(SPEC_DEEP, run_deep, texts, N.data_check_px,
               "只有現在還掛牌的股票（沒有下市股資料）→ 深跌時弱勢股下市的會被漏掉，存活者偏差在抄底策略特別嚴重，實際會比回測差")


def run(p, cost_mult=1.0, seed=None, stop=None):
    ham, _, _ = masks()
    with np.errstate(invalid="ignore", divide="ignore"):
        body = np.abs(G["C"] - G["O"])
        score = np.nan_to_num((np.minimum(G["O"], G["C"]) - G["L"]) / np.maximum(body, 0.01 * G["C"]))
    return N.sw_sim(ham, score, H=p["H"], N=10, cost_mult=cost_mult, start=SPEC.start, seed=seed, stop=stop)


def sop():
    p = SPEC.params
    m8 = N.quick(run(p, stop=0.08), "停損 −8%")
    t8 = m8.get("trades") or {}
    r8 = f"夏普 {m8.get('sharpe') or 0:.2f}、每筆 {t8.get('avg') or 0:+.2f}%、勝率 {t8.get('win') or 0:.0f}%、DD {m8.get('mdd') or 0:.1f}%"
    texts = {"conclusion": "（見現象掃描 docs/research/hammer_scan.md 與下方驗證）",
             "opt": [("持有天數 H（已測）", "見第 5 步"), ("停損 −8%（已測）", r8),
                     ("錘子線低點停損", "未測（模擬器只支援進場價 −x%）"), ("紅 K／黑 K、量、大盤、跌深分層", "見 hammer_scan.md")],
             "app": "研究中，不上線。"}
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差，弱勢股下市的會被漏掉，實際會比回測差")


if __name__ == "__main__":
    a = set(sys.argv[1:])
    if not a or "scan" in a:
        scan()
    if not a or "sop" in a:
        sop()
    if not a or "deep" in a:
        sop_deep()
