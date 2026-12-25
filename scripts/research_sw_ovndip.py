#!/usr/bin/env python3
"""
隔日沖：鎖漲停打開低接＋隔夜溢價開關（sw_ovndip）八步驗證；登記見 docs/research/ovndip/prereg.md 第 3 輪；只算、不下單
  資料：research_ovndip_export.py touch（碰到漲停的股票日）＋ data/research/intraday_1m；全部本機可跑
用法：python scripts/research_sw_ovndip.py（八步驗證＋報告＋圖，約 2 分鐘）
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ovndip as R  # noqa: E402
from bt import Result, Spec, report, run_pipeline  # noqa: E402

SPEC = Spec(
    id="sw_ovndip",
    name="鎖漲停打開低接隔日沖（隔夜溢價開關）",
    kind="swing",
    idea="強勢股鎖漲停 30 分鐘以上又被打開、跌到漲停價 −2% 時低接，留倉到隔天開盤賣。"
         "只在「最近 20 個晚上強勢股平均隔夜報酬 > 0.33%」的時期做，隔夜溢價不夠付成本就停手。",
    economics="誰虧錢給你：漲停打開時急著賣的人（可能是當天要出場的當沖客，但實測沒有得到數據支持，只是推測）；隔天開盤再由看到漲停排行才追價的人接手。"
              "為什麼沒被套利掉：要盤中即時盯、要承擔一晚風險、一天只有幾檔，金額做不大。"
              "什麼情況會失效：資金退潮、強勢股隔天不再開高（2022～2024 就是）；溢價開關就是用來避開這種時期，但會慢半拍。",
    hypothesis="鎖漲停打開的急跌是急著賣造成的，隔夜會修正；強勢股隔夜溢價高於成本時才有賺頭",
    universe="普通股、前 20 天平均成交值 ≥ 5,000 萬、前一天收盤 ≥ 10 元、不在處置中、沒開漲停、當天碰到漲停",
    entry="鎖漲停累積 ≥ 30 分鐘後第一次跌到漲停價 −2% → 下一分鐘開盤價買；13:24 後不進場；最近 20 晚強勢股平均隔夜報酬 > 0.33% 才做",
    exit="隔天開盤賣（開盤跌停賣不掉 → 收盤 → 再隔天開盤）",
    stop="不設盤中停損，固定隔天開盤出場當時間停損（測過 −3%、−4%、−6% 停損都變差）",
    sizing="每筆 1 單位，一天最多 10 檔（先觸發先買）；本金＝每天筆數第 90 百分位 × 1 單位，不複利",
    execution="1 分 K：觸發那一分鐘走完、下一分鐘開盤價成交（延遲 1 分鐘）；隔天開盤集合競價賣；成本 0.471%＋滑價 0.10%",
    data=["data/research/ovndip/ev_touch.npz（Yahoo 日線整理）", "data/research/intraday_1m（永豐 1 分 K，這次補抓 4,914 個股票日）"],
    start="2020-03-02",
    is_end="2023-12-31",
    params={"k": 30, "x": 0.02, "gate": 0.0033, "delay": 1},
    grid={"k": [15, 30, 45], "x": [0.01, 0.02, 0.03], "gate": [0.002, 0.0033, 0.0045], "delay": [1, 2, 3]},
    cost="stock_swing",
    capital_note="每筆建議 5～10 萬；年化以 5 筆的錢（25～50 萬）當本金，最多同時 10 檔要 2 倍",
    script="scripts/research_sw_ovndip.py",
    live="紙上追蹤（使用者 2026-12-25 決定；只記錄、不下單、不推播；新資料驗證沒過）",
    oos_clean=False,
)


@lru_cache(1)
def ctx():
    E = R.load("touch")
    B, bad = R.bars_of(E)
    PR = R.premium()
    pr = np.array([PR.get(a, np.nan) for a in E["d"]])
    days = [str(x) for x in E["days"] if x >= SPEC.start]
    nd = dict(zip(days[:-1], days[1:]))
    return E, B, bad, pr, days, nd


def to_result(T, keep=None) -> Result:
    E, _, _, _, days, nd = ctx()
    pnl, tr = dict.fromkeys(days, 0.0), []
    for i, mi, e, r, why in T:
        a = str(E["d"][i])
        out = nd.get(a) if why == "隔天開盤" else a
        if out is None:
            continue
        pnl[out] += r
        tr.append({"in": a, "out": out, "ret": float(r), "hold": int(why == "隔天開盤"), "code": str(E["codes"][E["j"][i]]),
                   "why": f"{9 + mi // 60:02d}:{mi % 60:02d} 進・{why}"})
    c = Counter(t["in"] for t in tr)
    return Result(pnl=pnl, capital=max(1.0, float(np.percentile(list(c.values()), 90))) if c else 1.0, trades=tr)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    E, B, _, pr, _, _ = ctx()
    b = B if params["gate"] is None else {i: v for i, v in B.items() if pr[i] > params["gate"]}
    T = R.u_trades(E, b, k=params["k"], x=params["x"], delay=params["delay"], mult=cost_mult)
    if seed is None:
        return to_result(T)
    Z = R.u_trades(E, b, mult=cost_mult, seed=seed, top=10 ** 6)          # 同一天、同樣筆數，隨機股票、隨機時間
    need, out = Counter(E["d"][v[0]] for v in T), []
    for v in Z:
        if need[E["d"][v[0]]] > 0:
            need[E["d"][v[0]]] -= 1
            out.append(v)
    return to_result(out)


def panic():
    """既有的恐慌開盤當沖（dt_panic）同期每日損益，佔本金"""
    P, days = json.loads((R.D / "panic.json").read_text(encoding="utf-8")), ctx()[4]
    return np.array([P["pnl"].get(d, 0) for d in days]) / P["capital"]


def fig_combo():
    """隔日沖、恐慌當沖、各半本金的累積損益（單利）"""
    from datetime import date
    plt = report.plt_setup()
    days, r = ctx()[4], run(SPEC.params)
    a, b = np.array([r.pnl[d] for d in days]) / r.capital, panic()
    x = [date.fromisoformat(d) for d in days]
    fig, ax = plt.subplots(2, 1, figsize=(10, 7), dpi=160, sharex=True, gridspec_kw={"height_ratios": [2.4, 1], "hspace": .22})
    for nm, v, c in (("隔日沖", a, "#257de0"), ("恐慌當沖", b, "#f47230"), ("兩個各半", (a + b) / 2, "#00b894")):
        e = np.cumsum(v) * 100
        ax[0].plot(x, e, color=c, lw=2, label=nm)
        ax[0].annotate(f"{nm} {e[-1]:+.0f}%", (x[-1], e[-1]), xytext=(6, {"隔日沖": -9, "恐慌當沖": 9}.get(nm, 0)), textcoords="offset points", va="center", fontsize=10, color="#191919")
        ax[1].plot(x, e - np.maximum.accumulate(np.r_[0, e])[1:], color=c, lw=1.5)
    ax[0].set_title("累積損益（佔本金 %，不複利，已扣成本；恐慌當沖用開盤價成交、偏樂觀）", loc="left", fontsize=11, color="#191919")
    ax[1].set_title("回撤（佔本金 %）", loc="left", fontsize=11, color="#191919")
    ax[0].legend(frameon=False, loc="upper left")
    for q in ax:
        q.grid(axis="y", color="#e6e6e6", lw=.8)
        q.set_axisbelow(True)
        q.tick_params(colors="#666666", length=0)
        for s in ("top", "right", "left"):
            q.spines[s].set_visible(False)
    fig.subplots_adjust(left=.06, right=.86, top=.95, bottom=.06)
    fig.savefig(report.DOCS / "img" / "sw_ovndip_combo.png")


def main():
    import research_sw_ovndip_texts as X
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=True, train_years=2)
    md = report.build(out, X.CONCLUSION, X.OPTS, X.APPLY, X.CASES, X.DATA, X.BIAS, X.LIVE)
    report.save(out, md + "\n" + X.EXTRA)
    fig_combo()


if __name__ == "__main__":
    main()
