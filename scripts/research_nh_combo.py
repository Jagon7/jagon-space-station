#!/usr/bin/env python3
"""
大型低當沖比新高（sw_nh_lowdt，小量試行中）＋第二種進場點「量縮貼近高點」（2026-12-19 使用者同意測；只測試，不改上線規則）

來源：現象掃描 quiet_near_high（docs/research/phenomena/quiet_near_high.md）：
  量 ≤ 0.5 倍 20 日均量、收盤在 60 日新高 5% 內但今天沒創高 × 成交值 ≥ 10 億 × 當沖比 < 20% → 20 天超額 +1.84%（樣本內 t 3.9）／+2.21%（樣本外 t 4.0）
比較（同一套 sw_sim：10 格等權、複利、t+1 開盤買、抱 20 天、成本 stock_swing）：
  ① 現行 sw_nh_lowdt（只有新高）② 只有量縮貼近高點 ③ 合併（任一個成立就買；同時有訊號時當沖比低的優先）
  各自再看停損 −12%（試行規則）；重疊率：② 的訊號裡，同一檔前 20 個交易日內已經有 ① 訊號（試行中多半已經持有）的比例；
  兩邊實際成交筆數（代號＋進場日）重疊
③ 跑八步驗證（id＝sw_nh_combo）；規則是看過現象掃描（654 格）才定的 → oos_clean=False
輸出：docs/research/sw_nh_combo.md、data/research/reports/sw_nh_combo.json、data/research/nh_combo.json
用法：python scripts/research_nh_combo.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_nh_lowdt as NL  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402

G = N.G

SPEC = Spec(
    id="sw_nh_combo", name="大型低當沖比：新高＋量縮貼近高點（抱 20 天）", kind="swing",
    idea="在試行中的「大型低當沖比股創 60 日新高」之外，加第二種進場點：大型股（20 日均成交 ≥ 10 億）在 60 日高點 5% 內量縮到 20 日均量一半以下、"
         "當沖比 < 20%（賣壓耗盡、籌碼在留倉的人手上）→ 隔天開盤買、抱 20 天。",
    economics="誰虧錢給你：在高點附近量縮時以為「漲不動」先賣掉的人，以及放空等回檔的人。為什麼沒被套利掉：量縮看起來像沒人氣，"
              "當沖比要盤後逐檔比；法人建倉慢。什麼情況會失效：大盤轉空、量縮其實是沒人要（之後跌破）。",
    hypothesis="低當沖比的大型股在高點附近量縮＝賣壓耗盡，之後 20 天延續強勢（和新高版同一個現象）",
    universe="普通股、20 日均成交 ≥ 10 億、收盤 ≥ 10 元",
    entry="t 收盤：當天當沖比 < dtr、20 日均成交 ≥ val，而且（還原收盤 ≥ 60 日最高）或（量 ≤ 0.5 倍 20 日均量、收盤在 60 日最高 5% 內）→ t+1 開盤買；當沖比低的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="本體不設停損（停損 −12% 當變體測，試行規則用 −12%）",
    sizing="10 個等權格子、複利", execution="收盤確認（當沖比當天晚上公布）、隔天開盤成交",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/dt_hist（個股當沖，2014 起）"],
    start="2014-01-06", is_end="2019-12-31",
    params={"H": 20, "dtr": 0.2, "val": 1e9}, grid={"H": [10, 20, 40], "dtr": [0.1, 0.2, 0.3], "val": [5e8, 1e9, 2e9]},
    cost="stock_swing", capital_note="10 格等權、複利", live="未上線（研究：sw_nh_lowdt 的擴充候選）", script="scripts/research_nh_combo.py",
    oos_clean=False, notes=["量縮貼近高點來自現象掃描 quiet_near_high（654 格，多重比較）；新高版來自 new_high60 掃描"])


def masks(p):
    F = N.feats()
    R = PH.dt_ratio()
    with np.errstate(invalid="ignore"):
        base = (F["val20"] >= p["val"]) & N.liquid(False) & (R < p["dtr"])
        nh = G["A"] >= F["hi60"] - 1e-9
        quiet = (G["V"] <= 0.5 * F["v20p"]) & (G["A"] >= F["hi60"] * 0.95) & ~nh
        return np.nan_to_num(base & nh, nan=False).astype(bool), np.nan_to_num(base & quiet, nan=False).astype(bool), -np.nan_to_num(R, nan=1.0)


def run(p, cost_mult=1.0, seed=None, stop=None, mode="combo"):
    a, b, sc = masks(p)
    s = {"nh": a, "quiet": b, "combo": a | b}[mode]
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SPEC.start, seed=seed, stop=stop)


def overlap(p) -> dict:
    a, b, _ = masks(p)
    t0 = min((i for d, i in G["di"].items() if d >= SPEC.start), default=0)
    a, b = a[t0:], b[t0:]
    # ② 的訊號裡，同一檔前 20 個交易日內有 ① 訊號
    ca = np.cumsum(a, axis=0)
    prev20 = ca - np.vstack([np.zeros((20, a.shape[1])), ca[:-20]])
    prev20 = prev20 - a     # 不含當天（當天兩者互斥）
    nb = int(b.sum())
    return {"nhSignals": int(a.sum()), "quietSignals": nb,
            "quietWithNhPrev20": int((b & (prev20 > 0)).sum()), "quietWithNhPrev20Pct": float((b & (prev20 > 0)).sum() / nb * 100) if nb else None}


def tradeset(res):
    return {(t.get("code"), t.get("in")) for t in res.trades}


def main():
    p = SPEC.params
    f = lambda m: f"夏普 {m.get('sharpe') or 0:.2f}、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、DD {m.get('mdd') or 0:.1f}%、{(m.get('trades') or {}).get('n') or 0} 筆"  # noqa: E731
    r_nh, r_q, r_c = run(p, mode="nh"), run(p, mode="quiet"), run(p, mode="combo")
    m_nh, m_q, m_c = N.quick(r_nh, "① 現行：只有新高"), N.quick(r_q, "② 只有量縮貼近高點"), N.quick(r_c, "③ 合併")
    m_nh12 = N.quick(run(p, mode="nh", stop=0.12), "① 停損 −12%（試行規則）")
    m_q12 = N.quick(run(p, mode="quiet", stop=0.12), "② 停損 −12%")
    m_c12 = N.quick(run(p, mode="combo", stop=0.12), "③ 停損 −12%")
    ov = overlap(p)
    A, B, C = tradeset(r_nh), tradeset(r_q), tradeset(r_c)
    ov.update({"tradesNh": len(A), "tradesQuiet": len(B), "tradesCombo": len(C), "comboFromNh": len(C & A), "comboFromQuiet": len(C & B)})
    print(json.dumps(ov, ensure_ascii=False))
    (N.P.DATA / "research" / "nh_combo.json").write_text(json.dumps({"overlap": ov, "metrics": {
        "nh": m_nh, "quiet": m_q, "combo": m_c, "nh_stop12": m_nh12, "quiet_stop12": m_q12, "combo_stop12": m_c12}}, ensure_ascii=False, default=float), encoding="utf-8")
    texts = {"conclusion": "（見下方驗證；和現行 sw_nh_lowdt 的比較見優化點 1～6）",
             "opt": [("① 現行：只有新高（已測）", f(m_nh)), ("② 只有量縮貼近高點（已測）", f(m_q)), ("③ 合併（本策略，已測）", f(m_c)),
                     ("停損 −12%：①／②／③（已測）", f"{f(m_nh12)}｜{f(m_q12)}｜{f(m_c12)}"),
                     ("重疊（已測）", f"② 的訊號 {ov['quietSignals']} 個，其中 {ov['quietWithNhPrev20']} 個（{ov['quietWithNhPrev20Pct'] or 0:.0f}%）同一檔前 20 天已經有 ① 訊號；"
                                    f"合併版實際成交 {ov['tradesCombo']} 筆，和 ① 相同的 {ov['comboFromNh']} 筆、和 ② 相同的 {ov['comboFromQuiet']} 筆"),
                     ("持有天數、當沖比、成交值門檻（已測）", "見第 5 步"),
                     ("量縮門檻 0.3／0.5／0.7 倍", "未測"), ("離高點 3%／5%／10%", "未測"), ("大盤季線濾網", "未測"), ("加法人買超", "未測")],
             "app": "研究中，不上線；要不要把試行規則改成合併版，等使用者確認。"}
    N.main_for(SPEC, run, texts, N.data_check_px,
               "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差；大型股下市較少，影響比小型股小（推測）")


if __name__ == "__main__":
    main()
