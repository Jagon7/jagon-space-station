#!/usr/bin/env python3
"""
當沖（做多）：恐慌開盤搶反彈・開盤前掛單版 —— 2026-12-12 dt_panic 的可執行版本（docs/BACKTEST_SOP.md）
  為什麼要改：1 分 K 顯示反彈幾乎都在開盤第 1 分鐘內發生（開盤價進 +2.28%、09:01 進 +0.96%、09:05 +0.28%、09:10 −0.17%），
            等開盤後算「≥ 30% 開低」再推播、手動下單，利潤大部分不見 → 改成開盤前就決定、掛單進開盤集合競價
  規則：清晨 05:00 台指期夜盤收盤比前一天日盤收盤跌 ≥ 1.5%（預判明天恐慌開盤）
        → 08:30～08:59 對「前一天 60 日 beta 最高的 20 檔股池股票」各掛一張限價買單＝參考價 × (1 − 5%)
        → 開盤集合競價開在 −5% 以下的就用開盤價成交；09:00 開盤後沒成交的單全部刪掉（不在盤中追價）
        → 當天收盤賣（收盤跌停賣不掉 → 隔天開盤賣）
用法：python scripts/research_dt_panic_pre.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="dt_panic_pre",
    name="恐慌開盤搶反彈・開盤前掛單版（當沖做多）",
    kind="daytrade",
    idea="美股大跌的隔天，台指期夜盤會先反映（清晨 5 點收盤）。夜盤跌 ≥ 1.5% 的早上，台股很可能恐慌開盤。"
         "恐慌開盤的反彈幾乎都在開盤第 1 分鐘內完成，所以不能等開盤後才判斷：開盤前就對平常跟大盤連動最大的 20 檔"
         "掛「低於平盤 5%」的限價買單，開得夠低才會在開盤集合競價用開盤價成交，收盤賣掉。",
    economics="誰虧錢給你：開盤前掛市價（或跌停價）賣單的人——被追繳斷頭的融資戶（券商在開盤時用市價賣）、"
              "看到美股大跌恐慌掛賣的散戶、要降槓桿的程式。開盤集合競價一次把這些賣單撮完，價格被壓到比合理價更低，"
              "開盤後連續交易一恢復就彈回來。為什麼沒被套利掉：要在開盤前、還沒看到開盤價時就決定承接，等於在恐慌最大的時候"
              "冒「還會繼續殺」的風險；大部分資金那個早上在降風險，能接的人少；一年只有約 7 天，規模做不大。"
              "什麼情況會失效：真正的系統性崩盤（連續好幾天殺，例 2020-03、2015-08-24）開盤後會繼續殺到收盤；"
              "夜盤大跌但台股開盤沒恐慌時，限價單多半不會成交（不成交就不虧）。",
    hypothesis="恐慌開盤時，開盤集合競價吸收大量強迫性市價賣單，使個股開盤價超跌；開盤前用限價單承接可以拿到這個開盤價",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元；名單＝前一天 60 日 beta（對加權指數）最高的 20 檔",
    entry="05:00 夜盤收盤（對前一天日盤收盤）≤ −1.5% → 開盤前掛限價買＝參考價 × 0.95；開盤價 ≤ 限價才成交（用開盤價），沒成交就刪單",
    exit="當天收盤賣（收盤跌停 → 隔天開盤賣）",
    stop="不設停損（盤中停損、加權指數／日韓股破底出場見優化表）",
    sizing="每筆 1 單位（例：5～10 萬），名單 20 檔、平均一天成交約 5 檔；本金＝每天成交筆數 p90 × 1 單位",
    execution="開盤集合競價成交（限價單在開盤前送出，開盤價 ≤ 限價就用開盤價成交）；收盤價賣出",
    data=["data/research/yahoo_adj（Yahoo 日線，2011 起，只有現在還掛牌的普通股）",
          "data/futures/night、data/futures/day（台指期近月 1 分 K，2020-03 起；夜盤收盤＝05:00）"],
    start="2020-03-02",
    is_end="2022-12-31",
    params={"night": -1.5, "n": 20, "lim": 0.05},
    grid={"night": [-1.0, -1.5, -2.0], "n": [10, 20, 50], "lim": [0.04, 0.05, 0.06]},
    cost="stock_daytrade",
    capital_note="每筆 1 單位（建議 5～10 萬），名單 20 檔、一天平均成交約 5 檔（最多 20 檔）；一年約 7 天有訊號",
    script="scripts/research_dt_panic_pre.py",
    live="不上線",
    oos_clean=False,
)


def night_ret() -> np.ndarray:
    """每個交易日 t：前一晚夜盤收盤（05:00）÷ 前一個交易日日盤收盤 − 1（%）；沒資料 nan"""
    if "night_ret" in N.G:
        return N.G["night_ret"]
    import research_tx_preopen as TP
    day, night = TP.load_bars("day"), TP.load_bars("night")
    dk, nk = sorted(d for d in day if len(day[d]) >= 250), sorted(night)
    out = np.full(len(N.G["days"]), np.nan)
    for i, d in enumerate(N.G["days"]):
        p = TP.prev_key(dk, d)
        k = TP.prev_key(nk, d)
        if not p or not k or k < p or not night.get(k):
            continue
        pb, n = day[p], night[k]
        out[i] = (n[max(n)][3] / pb[max(pb)][3] - 1) * 100
    N.G["night_ret"] = out
    return out


def beta60() -> np.ndarray:
    """第 t 天開盤前已知的 60 日 beta（t−60～t−1 的日報酬對加權指數）"""
    if "beta60" in N.G:
        return N.G["beta60"]
    A, tw = N.G["A"], N.G["TW"]
    r = pd.DataFrame(A).pct_change(fill_method=None)
    m = pd.Series(tw).pct_change(fill_method=None)
    cov = r.rolling(60, min_periods=40).cov(m)
    var = m.rolling(60, min_periods=40).var()
    b = cov.div(var, axis=0).to_numpy()
    N.G["beta60"] = N.prev(b)
    return N.G["beta60"]


def signal(p: dict):
    G = N.G
    nr = night_ret()
    b = beta60()
    liq = N.liquid(True) & np.isfinite(b)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
        rank = np.full(b.shape, np.inf)
        for t in np.flatnonzero(nr <= p["night"]):
            js = np.flatnonzero(liq[t])
            rank[t, js[np.argsort(-b[t, js], kind="stable")]] = np.arange(len(js))
        sig = (rank < p["n"]) & (gap <= -p["lim"]) & (nr <= p["night"])[:, None]
    return sig, np.nan_to_num(b)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    # 隨機對照（seed）：同一批日子、同樣筆數，改從股池隨機挑（看「beta 名單＋開得夠低」有沒有用，還是那天買什麼都賺）
    return N.dt_sim(sig, sc, "long", cost_mult=cost_mult, top=params["n"], start=SPEC.start, seed=seed)


def data_check() -> str:
    nr = night_ret()
    d = N.G["days"]
    ok = np.isfinite(nr)
    i0 = next(i for i, x in enumerate(d) if x >= SPEC.start)
    miss = int(np.sum(~ok[i0:]))
    return (N.data_check_px() + f"；台指期夜盤：{SPEC.start} 起 {len(d) - i0} 個交易日有 {len(d) - i0 - miss} 天算得出夜盤報酬"
            f"（缺 {miss} 天：期貨資料缺漏或夜盤休市，那天當作沒訊號）")


TEXTS: dict = {
    'conclusion': '不建議（9 項過 3 項）。前一晚夜盤台指跌 ≥ 1.5% 就對高 β 的 20 檔掛「參考價 −5%」限價買：夏普 0.53、樣本外 0.19、2022-06～2024-09 虧損、滾動前進 −0.09。夜盤 ≤ −1.5% 的 72 天只有 60% 隔天真的恐慌開盤（抓到 65 天裡的 43 天）；加上日經開低 ≥ 1% 準確率 90% 但只抓到 19 天。恐慌開盤還是要等試撮（見 dt_panic）。這次（2026-12-12）一共測了約 35 個當沖、25 個短波段想法；挑出來的會偏樂觀（多重測試），以試行結果為準。',
    'app': '不使用。',
    'opt': [
        ('夜盤門檻 −1%／−1.5%／−2%', '夏普 0.45／0.53／0.34'),
        ('名單 10／20／50 檔', '0.48／0.53／0.35'),
        ('限價 −4%／−5%／−6%', '0.51／0.53／0.38'),
        ('夜盤 ≤ −2% 且日經開低 ≥ 1%', '準確率 90%、只抓到 19／65 天'),
        ('台指 08:45 開低 ≥ 1.5%', '準確率 62%、48／65 天'),
        ('全部流動股開低 ≥ 4% 都買（夜盤 ≤ −1.5% 的日子）', '每天 +1.25%、勝率 70%，但沒有開盤前可以掛的名單'),
        ('β 排名改成融資維持率排名', '未測'),
        ('加上費半、VIX 條件', '未測'),
        ('隔夜美股期貨盤中', '未測'),
        ('試撮版', '改在 dt_panic 做'),
    ],
    'cases': [
        '2026-11-23：17 檔平均 +11.0%（金像電 +18.8%、新唐 +17.8%）',
        '2025-04-07：20 檔平均 −9.9%（關稅，限價全部成交後繼續跌）',
        '2024-08-02：3 檔平均 −6.9%（金麗科 −13.9%）',
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, data_check, checks.survivorship(set(N.G["codes"])))
