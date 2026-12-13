#!/usr/bin/env python3
"""
波段（做多）：融資斷頭後收盤買、抱 5 天開盤賣 —— 2026-12-13 第四輪（使用者提的條件，docs/BACKTEST_SOP.md）
  個股融資餘額 5 日減 ≥ 25%、股價 5 日跌 ≥ 20% → 當天收盤買，第 5 天開盤賣
  第三輪測過另一組（3 天融資減 ≥ 15%、股價跌 ≥ 10%、加權跌 ≥ 3%，隔天開盤買、抱 5 天收盤賣）→ 樣本外翻負淘汰；
  這次照使用者的條件重測，並用 2013 起的全期融資資料
用法：python scripts/research_sw_margincut5.py [--md]
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec  # noqa: E402

SPEC = Spec(
    id="sw_margincut5",
    name="融資斷頭收盤買（抱 5 天開盤賣）",
    kind="swing",
    idea="一檔股票 5 天內股價跌 20% 以上、融資餘額同時少了 25% 以上，代表融資戶被追繳、斷頭砍出來。"
         "被迫賣的賣壓砍完之後，價格常常低於合理價 → 當天收盤買，抱 5 個交易日，第 5 天開盤賣。",
    economics="誰虧錢給你：融資維持率跌破 130% 被券商強制賣出的散戶（不管價格、只要賣掉），以及恐慌跟著砍的人。"
              "為什麼沒被套利掉：接刀子風險大（有些是真的有壞消息、會繼續跌），法人有持股與風控限制不能大量接；"
              "斷頭通常集中在小型股、流動性差，規模做不大。"
              "什麼情況會失效：①下跌是基本面壞掉（財報、掏空、產業反轉）而不是籌碼面，斷頭完還會續跌；"
              "②整個市場進入空頭（2015、2018、2022），5 天內大盤繼續跌；③第三輪已經看到：抱比較久會吃到後續下跌趨勢。",
    hypothesis="融資斷頭是流動性賣壓（被迫賣、不是資訊），砍完之後短期會反彈 → 收盤買、抱 5 天有正報酬",
    universe="普通股、收盤 ≥ 10 元、20 日均成交 ≥ 5000 萬、5 天前融資餘額 ≥ 500 張（太少的融資變化沒有意義）",
    entry="第 t 天：融資餘額（到 t−1 為止，t 當天的融資要晚上才公布）比 5 天前少 ≥ mcut，而且還原收盤比 5 天前跌 ≥ pdrop → "
          "t 收盤集合競價買（13:25 前用試撮價判斷；收盤漲停排不到不買）；同一天多檔時融資減最多的優先",
    exit="第 H 天開盤賣（買進後第 H 個交易日的開盤；開盤跌停賣不掉就順延）",
    stop="不設停損（測的是被迫賣後的反彈，停損會在最低點被洗掉；第 6 節另外看最差的幾筆）",
    sizing="10 格等權、複利；同一檔不重複買",
    execution="訊號用 t 收盤價（實際用 13:25 試撮價近似）＋ t−1 的融資餘額；t 收盤買、第 H 天開盤賣；收盤漲停買不到、開盤跌停賣不掉",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，2011 起，只有現在還掛牌的普通股）",
          "data/research/margin_stock_hist.json.gz（個股融資 2013-01～2021-11）",
          "data/research/margin_stock.json.gz（個股融資 2021-11 起）"],
    start="2013-02-01",
    is_end="2019-12-31",
    params={"mcut": 0.25, "pdrop": 0.20, "H": 5},
    grid={"mcut": [0.15, 0.25, 0.35], "pdrop": [0.15, 0.20, 0.25], "H": [3, 5, 10]},
    cost="stock_swing",
    capital_note="10 格等權（每格＝總資金 1/10），一天可能買好幾檔；沒訊號時資金閒置",
    script="scripts/research_sw_margincut5.py",
    live="未上線（研究）",
    oos_clean=True,
)


def margin_matrix() -> np.ndarray:
    """融資餘額（張）對齊 N.G 的 days×codes；兩個檔案前 4 欄一樣（餘額、買進、賣出、現償）"""
    if "MBAL" in N.G:
        return N.G["MBAL"]
    G = N.G
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        z = json.load(gzip.open(N.P.DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None:
                    M[t, j] = x[0]
    N.G["MBAL"] = M
    return M


def signal(p: dict):
    G, F = N.G, N.feats()
    M = margin_matrix()
    A = G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        m1 = N.prev(M)                         # 到 t−1 的融資餘額
        m6 = np.vstack([np.full((6, M.shape[1]), np.nan), M[:-6]])   # t−6（＝t−1 的 5 天前）
        mchg = m1 / m6 - 1
        p5 = np.full_like(A, np.nan)
        p5[5:] = A[5:] / A[:-5] - 1
        sig = N.liquid(False) & (m6 >= 500) & (mchg <= -p["mcut"]) & (p5 <= -p["pdrop"])
    return np.nan_to_num(sig, nan=False).astype(bool), np.nan_to_num(-mchg)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.sw_sim(sig, sc, H=params["H"], N=10, cost_mult=cost_mult, start=SPEC.start, seed=seed, entry="close", exit="open")


TEXTS: dict = {
    "conclusion": "（跑完後補）",
    "opt": [],
    "app": "未上線。",
}


if __name__ == "__main__":
    import research_round4 as R4
    TEXTS.update(R4.margincut_texts(SPEC, run))
    N.main_for(SPEC, run, TEXTS, N.data_check_px, "只有現在還掛牌的股票：斷頭後下市、全額交割的股票不在樣本裡 → 實際會比回測差（偏差方向對這個策略不利，影響可能不小）",
               walk=True)
