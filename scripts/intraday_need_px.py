#!/usr/bin/env python3
"""
2026-12-12 新策略追蹤研究要補的個股 1 分 K 清單 → data/research/intraday_need_px.json [[日期, 代號, 前一天收盤(原始價)], ...]
依優先順序排（抓到一半流量用完，重要的先有）：
  ① 恐慌開盤（dt_panic）：股池 ≥ 25% 開低 ≥ 2% 的日子，開低 ≥ 3% 的股池股票（量化「開盤延遲進場」）
  ② 連跌後開低（dt_margincall）：前 3 天還原跌 ≥ 10%、開低 ≥ 3% 的股池股票
  ③ 強勢創高隔日沖（sw_overnight 的寬鬆版：不要求收最高）：訊號隔天（測 09:00～10:00 出場）
  ④ 追漲停隔日沖（新策略）：盤中最高到「理論漲停 −3%」以內的股池股票（含沒碰到漲停的，避免只看成功鎖住的選樣偏差），
     當天（何時接近漲停、鎖住、打開）＋隔天（早盤出場）；2026-12-12 修正：原本只抓碰到漲停的，而且漲停判斷有浮點誤差
     2023 起全抓，2020-03～2022 只抓碰到漲停的（流量有限）
期間：2020-03-02 起（永豐 1 分 K 歷史）；已經抓過的（data/research/intraday_1m）在 fetch_intraday_1m.py 會跳過
用法：python scripts/intraday_need_px.py → 給 research.yml job=intraday_px 用
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402

FROM = "2020-03-02"
OUT = N.P.DATA / "research" / "intraday_need_px.json"


def main():
    G, F = N.G, N.feats()
    days, codes = G["days"], G["codes"]
    t0 = next(i for i, d in enumerate(days) if d >= FROM)
    O, H, C, A, REF = G["O"], G["H"], G["C"], G["A"], G["REF"]
    liq = N.liquid(True)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = O / REF - 1
        r3 = np.full_like(A, np.nan)
        r3[3:] = A[3:] / A[:-3] - 1
        nh = A >= F["hi250"] * 0.9999
        nh5 = nh.copy()
        for k in range(1, 5):
            nh5[k:] |= nh[:-k]
        ovn = (F["r1"] >= 0.05) & (C < F["lu"] - 1e-9) & (G["V"] >= 2 * F["v20p"]) & nh5 & (F["val20p"] >= 5e7) & (C >= 10)
        base = (F["val20p"] >= 5e7) & (REF >= 10) & (O < F["lu"]) & ~G["BAD"]
        d2023 = (np.array(days) >= "2023-01-01")[:, None]
        touch = base & ((H >= F["lu"]) | ((H >= REF * (1 + G["LIM"]) * 0.97) & d2023))
    share = N.gap_down_share(0.02)
    seen, out = set(), []

    def add(t, j):
        if t0 <= t < len(days) and (days[t], codes[j]) not in seen and np.isfinite(C[t - 1, j]):
            seen.add((days[t], codes[j]))
            out.append([days[t], codes[j], round(float(C[t - 1, j]), 2)])

    groups = []
    for name, fn in (
        ("恐慌開盤", lambda t: [(t, j) for j in np.flatnonzero(liq[t] & (gap[t] <= -0.03))] if share[t] >= 0.25 else []),
        ("連跌後開低", lambda t: [(t, j) for j in np.flatnonzero(liq[t] & (gap[t] <= -0.03) & (r3[t - 1] <= -0.10))]),
        ("隔日沖隔天", lambda t: [(t + 1, j) for j in np.flatnonzero(ovn[t])]),
        ("追漲停", lambda t: [x for j in np.flatnonzero(touch[t]) for x in ((t, j), (t + 1, j))]),
    ):
        n0 = len(out)
        for t in range(len(days) - 1, t0 - 1, -1):   # 新到舊
            for tt, j in fn(t):
                add(tt, j)
        groups.append((name, len(out) - n0))
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print("清單", len(out), "；", "、".join(f"{a} {b}" for a, b in groups))


if __name__ == "__main__":
    main()
