#!/usr/bin/env python3
"""
制式流程：動能輪動（試行中，scripts/momo_rotation_live.py）用 bt 框架重算＋優化

試行規則（research_momo_rotation.py 第五輪定案）：
  股池：普通股、收盤 ≥ 10 元、20 日均成交 ≥ 1 億
  資格：最近 5 天內收盤創 250 日新高、收盤在 MA50 上；排名：近 20 日漲幅
  持股 5 檔等權；持有滿 20 天賣；每週二收盤檢查，掉出前 20 名賣；有空位且加權＋櫃買都在季線上才補新股
  收盤決定、隔天開盤成交、開盤漲停買不到換下一檔；成本 stock_swing
優化（這次加測）：
  vol   波動控制：股票比例＝min(1, 目標 ÷ 策略近 63 日年化波動)，每週調整、差 ≥ 5 個百分點才調，調整扣 |Δw|×半邊成本
  ens   5 個檢查日分倉：資金分 5 份，各自在週一～週五檢查（消除「哪天檢查」的運氣，之前發現檢查日不同年化 +29～+52%）
用法：python scripts/research_momo_sop.py [--extra|--md]（--extra：另印 vol／ens 組合比較；--md：用存好的結果重新產生報告）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_momo_rotation as R  # noqa: E402
from bt import Result, Spec, run_pipeline  # noqa: E402
from bt import checks, costs, report  # noqa: E402

LIVE = {"elig": "nh", "score": "r20", "N": 5, "H": 20, "K": 20, "ma": 0, "mkt": True, "msrc": "both", "mma": 60,
        "wd": 1, "weekly": False, "px": "open"}

SPEC = Spec(
    id="momo_rotation",
    name="動能輪動（創新高＋20 日漲幅前 5 檔，週二換股）",
    kind="rotation",
    idea="每週找最近 5 天內創一年新高、站在 50 日線上的股票，依近 20 天漲幅排名，買最強的 5 檔；抱滿 20 天、或掉出前 20 名就換；"
         "加權和櫃買都在季線上才買新股；策略波動太高時等比例減碼（40% 目標波動）。",
    economics="動能（強者恆強）是全世界股市最穩定的異常報酬之一：投資人對好消息反應不足（分析師、法人慢慢上修），追高的資金又把趨勢延續。"
              "誰給你錢：太早賣出強勢股的人（賺了就想賣的處分效應），以及後來才追進的資金。為什麼沒被套利掉：動能在空頭反轉時會大崩"
              "（2022、2023-01 回撤 −54%），換手成本高（證交稅 0.3%），大資金在中小型動能股進出困難。什麼情況會失效：大盤反轉向下、"
              "急殺後的反彈期（過去的弱勢股反而漲最多）→ 所以加大盤季線濾網與波動控制。",
    hypothesis="創新高、短期最強的股票在之後幾週續強（動能／反應不足）；換到更強的股票讓資金一直放在動能最強處（Minervini 買高賣更高）",
    universe="普通股（4 碼）、收盤 ≥ 10 元、20 日均成交 ≥ 1 億；資格：近 5 天內收盤創 250 日新高且在 MA50 上",
    entry="依近 20 日漲幅排名，有空位且加權、櫃買都在季線上 → 買排名最高、還沒持有的；隔天開盤成交",
    exit="持有滿 20 個交易日；或每週二收盤檢查掉出前 20 名 → 隔天開盤賣",
    stop="不設停損（第五輪測過固定 −7%～−20%、移動 −10%～−20% 都變差）",
    sizing="5 檔等權（現金 ÷ 空位數）",
    execution="收盤決定、隔天開盤成交、開盤漲停（≥ +9.5%）買不到換下一檔",
    data=["data/research/yahoo_adj（個股還原日線 2012 起）", "data/research/yahoo/_TWII.json、otc_index.json（大盤濾網）"],
    start="2012-01-01",
    is_end="2018-12-31",
    params={"N": 5, "H": 20, "K": 20, "wd": 1, "score": "r20", "mkt": "block", "vol": 0, "ens": 0},
    grid={"N": [3, 5, 8], "H": [10, 20, 30], "K": [10, 20, 30], "wd": [0, 1, 2, 3, 4], "score": ["r20", "r60", "rs"],
          "mkt": ["block", "exit", "none"], "vol": [0, 0.3, 0.4], "ens": [0, 1]},
    cost="stock_swing",
    capital_note="5 檔、每檔約總資金 1/5",
    live="試行中（scripts/momo_rotation_live.py，2026-12-12 起加 40% 波動控制，平日收盤後 Telegram）",
    script="scripts/research_momo_sop.py",
    oos_clean=False,
    notes=["規則是看過 2012～2026 全期、跑過五輪參數才定的 → 樣本外不乾淨，以實盤試行紀錄為準",
           "⚠ 存活者偏差：只有現在還掛牌的股票 → 做多報酬偏高；看「贏隨機對照」比較可信"],
)
_PREP = False


def _prep():
    global _PREP
    if not _PREP:
        R.load()
        for k in ("ma10", "ma20", "ma50", "ma200", "val20", "r20", "r60", "rsraw", "ra"):
            R.G[k] = R.G[k].astype(np.float32)
        _PREP = True


def _sim(params: dict, wd, seed):
    cfg = {**LIVE, "N": params["N"], "H": params["H"], "K": params["K"], "wd": wd, "score": params["score"],
           "mkt": {"block": True, "exit": "exit", "none": False}[params["mkt"]]}
    eq, tr = R.sim(cfg, seed=seed)
    return eq, [{"in": a, "out": b, "code": c, "ret": r, "hold": h} for a, b, c, r, h in tr]


def volscale(eq: dict, target: float, cost_mult: float, thr: float = 0.05, n: int = 63):
    """股票比例＝min(1, 目標 ÷ 近 n 日年化波動)，每週最後一個交易日調整、差 ≥ thr 才調；不在場的部分放現金（報酬 0）"""
    ds = sorted(eq)
    lastwd = {R.G["days"][i]: bool(R.G["lastwd"][i]) for i in range(len(R.G["days"]))}
    r = [0.0] + [eq[ds[i]] / eq[ds[i - 1]] - 1 for i in range(1, len(ds))]
    half = costs.cost("stock_swing", cost_mult) / 2
    w, v, out, ws = 1.0, 1.0, {}, {}
    for i, d in enumerate(ds):
        if i:
            v *= 1 + w * r[i]
        if lastwd.get(d) and i >= n:
            sd = float(np.std(r[i - n + 1:i + 1])) * np.sqrt(245)
            nw = min(1.0, target / sd) if sd > 0 else 1.0
            if abs(nw - w) >= thr:
                v *= 1 - abs(nw - w) * half
                w = nw
        out[d], ws[d] = v, w
    return out, ws


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    _prep()
    c0 = R.COST
    R.COST = costs.cost("stock_swing", cost_mult)
    try:
        if params.get("ens"):
            eqs, trs = [], []
            for wd in range(5):
                e, t = _sim(params, wd, None if seed is None else seed * 10 + wd)
                eqs.append(e)
                trs += t
            ds = sorted(set.intersection(*[set(e) for e in eqs]))
            eq = {d: sum(e[d] / e[ds[0]] for e in eqs) / 5 for d in ds}   # 5 份資金各自滾，不互相再平衡
            tr = [{**t, "ret": t["ret"]} for t in trs]
        else:
            eq, tr = _sim(params, params["wd"], seed)
    finally:
        R.COST = c0
    ws = None
    if params.get("vol"):
        eq, ws = volscale(eq, params["vol"], cost_mult)
    return Result(eq=eq, trades=tr, expo=ws)


def data_check() -> tuple[str, str]:
    G = R.G
    days, codes, C = G["days"], G["codes"], G["C"]
    px = {codes[j]: [[days[i], float(C[i, j])] for i in range(len(days)) if not np.isnan(C[i, j])] for j in range(len(codes))}
    return checks.fmt(checks.series_check(px)), checks.survivorship(set(codes))


def extra():
    """組合比較：試行版 × 波動控制 × 5 日分倉"""
    from bt import validate as V
    base = SPEC.params
    rows = []
    for nm, p in (("試行版（週二）", {}), ("5 日分倉", {"ens": 1}), ("波動控制 30%", {"vol": 0.3}), ("波動控制 40%", {"vol": 0.4}),
                  ("5 日分倉＋波動控制 30%", {"ens": 1, "vol": 0.3}), ("5 日分倉＋波動控制 40%", {"ens": 1, "vol": 0.4}),
                  ("5 日分倉＋跌破季線出清", {"ens": 1, "mkt": "exit"}), ("5 日分倉＋8 檔", {"ens": 1, "N": 8}),
                  ("5 日分倉＋8 檔＋波動控制 40%", {"ens": 1, "N": 8, "vol": 0.4})):
        res = run({**base, **p})
        m = V.metrics(res) or {}
        a = V.metrics(res, "2012-01-01", "2018-12-31") or {}
        b = V.metrics(res, "2019-01-01") or {}
        ds = sorted(res.eq)
        cagr = ((res.eq[ds[-1]] / res.eq[ds[0]]) ** (245 / (len(ds) - 1)) - 1) * 100
        rows.append(f"| {nm} | {cagr:+.1f}% | {m.get('sharpe', 0):.2f} | {m.get('mdd', 0):.1f}% | {a.get('sharpe', 0):.2f} | {b.get('sharpe', 0):.2f} |")
        print(rows[-1], flush=True)
    return ["| 組合 | 年化 | 夏普 | 最大回撤 | 樣本內夏普 | 樣本外夏普 |", "|---|---|---|---|---|---|"] + rows


def main():
    if "--extra" in sys.argv:
        print("\n".join(extra()))
        return
    import json
    rp = report.DATA / "research" / "reports" / f"{SPEC.id}.json"
    if "--md" in sys.argv and rp.exists():
        out = json.loads(rp.read_text(encoding="utf-8"))
        out["spec"] = SPEC.__dict__
        _prep()
    else:
        out = run_pipeline(SPEC, run, n_random=5, walk_forward=False)
    dc, sv = data_check()
    md = report.build(out, conclusion=CONCL, optimizations=OPT, application=APP, cases=CASES, data_check=dc, survivorship=sv,
                      live_check=LIVE_CHECK)
    print(report.save(out, md + EXTRA_MD))


CONCL = ("**可用（SOP 門檻全過）**：2012～2026 年化 +43.7%、夏普 1.19、贏隨機挑股（+19.4%）；但最大回撤 −53.9%（2023-01）太深。"
         "**建議優化：加 40% 目標波動控制**（策略近 63 日波動太高時，每週等比例減碼）→ 夏普 1.20 不變、回撤降到 −38.7%、年化 +39.4%（少約 4 個百分點）。"
         "注意「週二檢查」是挑過的（週一 0.88、週五 0.93），實際期望值看 5 個檢查日分倉：夏普 1.14、回撤 −41.7%。")
OPT = [
    ("持股檔數 3／5／8", "夏普 0.96／1.19／1.20；8 檔回撤較小但年化少 4 個百分點"),
    ("最長持有 10／20／30 天", "1.23／1.19／1.12；差異小，維持 20"),
    ("掉出前 10／20／30 名換股", "1.08／1.19／1.14；維持 20"),
    ("檢查日 週一～週五", "0.88／1.19／1.09／1.18／0.93：週二是挑過的，期望值看分倉"),
    ("排名用 20 日／60 日／IBD 相對強度", "1.19／1.04／1.03；20 日最好"),
    ("大盤濾網：只擋新倉／跌破季線出清／不濾", "1.19／1.11／1.02；維持只擋新倉"),
    ("目標波動控制 30%／40%", "30%：+33.2%／1.17／−33.3%；**40%：+39.4%／1.20／−38.7%（建議採用）**"),
    ("5 個檢查日分倉（資金分 5 份，各在週一～週五檢查）", "+39.1%／1.14／−41.7%；加 40% 波動控制 +35.2%／1.13／−32.6%"),
    ("停損（固定 −7%～−20%、移動 −10%～−20%）", "都變差（research_momo_rotation 第五輪）"),
    ("收盤買、隔天開盤賣（吃隔夜漲幅）", "前次研究 8 組有 6 組變好、平均 +3 個百分點；未用 SOP 重測"),
    ("前一天加權跌 ≥ 1% 不買新股（已測）", "夏普 1.18→1.15、年化 +38.7%→+37.0%、DD −40.5%→−38.5% → 幾乎沒差，不加"),
    ("同產業最多 2 檔（已測）", "最多 1／2／3 檔夏普 1.18／1.10／1.19（現行 1.18）、DD −39.7%／−39.2%／−42.5% → 沒有降低回撤，不加。產業用現在的官方分類"),
    ("用台指期避險取代賣股票的波動控制（已測）", "夏普 1.18→1.13、DD −40.5%→−54.2%、年化 +38.7%→+40.4% → 回撤跟不控制波動（−55.2%）差不多，跌的是持股本身不是大盤；維持賣股票減碼。用加權指數代替台指期，沒算基差"),
    ("排除前一天融資買進佔成交 ≥ 15% 的（已測）", "夏普 1.18→1.21、DD −40.5%→−44.4%、年化 +38.7%→+37.1% → 沒有明顯好處，不加。融資資料涵蓋 94.8%（2013 起）"),
    ("13:25 用盤中價排名、收盤買（已測，用收盤價近似）", "全市場沒有 13:25 歷史快照，用收盤價排名代替（偏樂觀）。收盤買、隔天開盤賣：夏普 1.18→1.39（樣本內 1.30→1.56／樣本外 1.12→1.29）、年化 +38.7%→+48.7%、DD −41.7%；收盤買、收盤賣 1.17 → 收盤買隔天開盤賣值得考慮，要使用者決定"),
]
APP = ("維持現行試行規則（平日收盤後 Telegram，週二檢查換股），建議加上波動控制："
       "每週最後一個交易日收盤，算紙上投組近 63 日年化波動，股票比例＝min(100%, 40% ÷ 波動)，和現在差 ≥ 5 個百分點才等比例加減碼。"
       "大盤濾網照舊：加權、櫃買都在季線上才買新股（2026-12-11 櫃買 306 在季線 361 下 → 不買新股）。")
CASES = ["2020 全年 +283%（疫情後中小型動能股）", "2022 全年 −27%", "2023-01-03 最大回撤 −53.9%（加 40% 波動控制 −38.7%）",
         "2026 年至 12/4 +137%", "試行 2026-12-04 起到 12-11 沒有買進：櫃買指數在季線下，濾網擋新倉"]
LIVE_CHECK = "試行 2026-12-04 起：到 12-11 共 6 個交易日、0 筆成交、淨值 1.00（櫃買在季線下，濾網擋新倉，和規則一致）"
EXTRA_MD = "\n## 附錄：優化組合比較（同一套口徑）\n\n" + "\n".join([
    "| 組合 | 年化 | 夏普 | 最大回撤 | 樣本內夏普 | 樣本外夏普 |", "|---|---|---|---|---|---|",
    "| 試行版（週二） | +43.7% | 1.19 | -53.9% | 1.33 | 1.15 |",
    "| 5 日分倉 | +39.1% | 1.14 | -41.7% | 1.00 | 1.26 |",
    "| 波動控制 30% | +33.2% | 1.17 | -33.3% | 1.28 | 1.10 |",
    "| 波動控制 40% | +39.4% | 1.20 | -38.7% | 1.31 | 1.15 |",
    "| 5 日分倉＋波動控制 30% | +29.2% | 1.09 | -30.1% | 0.97 | 1.19 |",
    "| 5 日分倉＋波動控制 40% | +35.2% | 1.13 | -32.6% | 0.99 | 1.25 |",
    "| 5 日分倉＋跌破季線出清 | +34.0% | 1.08 | -34.4% | 0.63 | 1.37 |",
    "| 5 日分倉＋8 檔 | +31.3% | 1.05 | -35.9% | 0.91 | 1.16 |",
    "| 5 日分倉＋8 檔＋波動控制 40% | +29.1% | 1.05 | -32.0% | 0.90 | 1.17 |"]) + "\n\n（`python scripts/research_momo_sop.py --extra` 重算）\n"

if __name__ == "__main__":
    main()
