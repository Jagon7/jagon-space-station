#!/usr/bin/env python3
"""
台指期日盤：10:00 看小那斯達克（NQ=F）方向，順勢做到 13:30（docs/BACKTEST_SOP.md 八步驗證）
來源：research_tx_overseas.py 的探索（2026-12-15）——10:00 小那斯達克是唯一樣本內也接近有效的特徵（樣本內每筆 +27 點 t 1.83）。
注意：這個規則是看過探索的樣本外（2026-04 起）才挑的 → oos_clean=False，真正的樣本外要靠紙上試行。

資料：data/research/tx_overseas/NQ_F.json（Yahoo 60 分 K，research_tx_overseas.py 在 Actions 抓）＋ data/futures/day（台指期 1 分 K）
用法：python scripts/research_tx_nq10.py
"""
from __future__ import annotations

import random
import statistics as st
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result, Spec, report, run_pipeline  # noqa: E402
from bt.costs import TX_POINTS  # noqa: E402
import research_scorecard as SC  # noqa: E402
import research_tx_overseas as OV  # noqa: E402

SIG_M = 75          # 10:00（台指 1 分 K 序號，0＝08:45）：用收在 10:00 的那根 NQ 60 分 K
ENTRY_M = 76        # 決策延遲：10:00 拿到訊號，用 10:01 那根收盤進場（約 1～2 分鐘）
EXIT_M = 284        # 13:29 那根收盤＝13:30 平倉
COST = TX_POINTS["TX"]

SPEC = Spec(
    id="tx_nq10",
    name="台指期 10:00 跟小那斯達克方向（做到 13:30）",
    kind="futures",
    idea="早上 10:00 看小那斯達克期貨從前一晚美股收盤到現在漲跌多少；漲跌超過門檻，就在台指期順著同方向做 1 口，13:30 平倉。",
    economics=("誰虧錢給你：早盤照台股自己節奏做、沒看美股期貨的當沖客，以及 10:00 後才慢慢跟進的現貨資金。"
               "為什麼沒被套利掉：亞洲時段小那斯達克的變化反映隔夜消息被重新定價，台股權值股（台積電等）跟美科技股高度連動，但台指期要等現貨換手才完全反映；"
               "台指期日內波動大（2026 年 ATR 約 1,400 點），單筆風險高，大資金不一定願意做。"
               "什麼情況會失效：台股和美股脫鉤（台股自身消息主導、外資轉向）、或大家都盯小那斯達克讓台指期 10:00 前就反映完。"),
    hypothesis="10:00 小那斯達克的方向，台指期 10:00 後還沒完全反映，順勢做到收盤有正期望值",
    universe="台指期大台日盤",
    entry="10:00 小那斯達克（最新收完的 60 分 K）÷ 前一晚紐約 16:00 收盤 − 1，絕對值 > thr% → 10:01 收盤順勢進場 1 口",
    exit="13:30 平倉",
    stop="不設停損（研究的是方向延續到收盤；停損列優化點）",
    sizing="大台 1 口",
    execution="1 分 K；10:00 訊號、10:01 收盤成交（決策延遲 1～2 分鐘）；每口來回 3 點（bt/costs.py TX）",
    data=["data/research/tx_overseas/NQ_F.json（Yahoo 60 分 K；實際可用 2024-07-26 起，Yahoo 60 分 K 只給約 2 年）", "data/futures/day（台指期 1 分 K）"],
    start="2023-12-15",
    is_end="2026-03-31",
    params={"thr": 0.3},
    grid={"thr": [0.15, 0.3, 0.5]},
    cost="TX",
    capital_note="1 口原始保證金（依當時加權指數等比例換算）",
    live="未上線（研究）",
    script="scripts/research_tx_nq10.py",
    oos_clean=False,
    notes=["規則是在 research_tx_overseas.py 探索看過 2026-04 起的結果之後才挑的；樣本外不乾淨，要紙上試行才算真正樣本外",
           "同時探索了 12 個特徵，這是其中最好的一個（多重比較）"],
)

_ROWS = None


def rows() -> list:
    """[(日期, NQ 漲跌%, 進場價, 出場價)]"""
    global _ROWS
    if _ROWS is not None:
        return _ROWS
    raw = OV.load_raw(False)
    nqb = raw["NQ=F"]
    out = []
    for d, b in sorted(OV.tx_days().items()):
        if d < SPEC.start:
            continue
        bym = {x[0]: x for x in b}
        ent = next((bym[m][4] for m in range(ENTRY_M, ENTRY_M + 5) if m in bym), None)
        ex = next((bym[m][4] for m in range(EXIT_M, EXIT_M - 15, -1) if m in bym), None)
        if ent is None or ex is None:
            continue
        tdec = datetime.fromisoformat(d).replace(hour=10, minute=0, tzinfo=OV.TPE).timestamp()
        uc, last = OV.us_close(nqb, d), OV.asof(nqb, tdec)
        if not uc or not last or tdec - (last[0] + 3600) > 3 * 3600:
            continue
        out.append((d, (last[4] / uc - 1) * 100, ent, ex))
    _ROWS = out
    return out


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    mg = SC_margin()
    rnd = random.Random(seed) if seed is not None else None
    pnl, trades = {}, []
    for d, nq, ent, ex in rows():
        if abs(nq) <= params["thr"]:
            pnl[d] = 0.0
            continue
        side = 1 if nq > 0 else -1
        if rnd:
            side = rnd.choice((1, -1))
        pts = side * (ex - ent) - COST * cost_mult
        r = pts * SC.TX_PV / mg(d)
        pnl[d] = r * 100
        trades.append({"in": d, "out": d, "ret": r, "hold": 0, "pts": pts, "nq": nq, "side": side})
    return Result(pnl=pnl, capital=100.0, trades=trades)


def SC_margin():
    tw = SC._twii()
    tws = sorted(tw)
    last = tw[tws[-1]]

    def mg(d):
        k = tw.get(d) or tw[max(x for x in tws if x <= d)]
        return SC.TX_MARGIN * k / last
    return mg


def data_check() -> tuple[str, str]:
    R = rows()
    days = [r[0] for r in R]
    nq_days = len(days)
    return (f"台指與小那斯達克都有資料的交易日 {nq_days} 天（{days[0]}～{days[-1]}）；"
            f"小那斯達克漲跌 |x| 中位數 {st.median(abs(r[1]) for r in R):.2f}%；Yahoo 60 分 K 沒有還原問題（期貨連續合約，換月跳動只影響跨日，不影響同一天 10:00 前後）",
            "不適用存活者偏差（台指期）。資金口徑：每口用期交所現在的原始保證金，依當時加權指數等比例換算（近似）")


def pts_stats(trades, a="0000", b="9999"):
    x = [t["pts"] for t in trades if a <= t["in"] <= b]
    if not x:
        return None
    return {"n": len(x), "avg": st.mean(x), "win": sum(v > 0 for v in x) / len(x) * 100,
            "t": st.mean(x) / (st.stdev(x) / len(x) ** 0.5) if len(x) > 2 and st.stdev(x) else 0}


def main():
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=True, train_years=1)
    base = run(SPEC.params)
    T = base.trades
    seg = {nm: pts_stats(T, a, b) for nm, a, b in (("全期", "0000", "9999"), ("樣本內", SPEC.start, SPEC.is_end), ("樣本外", "2026-04-01", "9999"))}
    for nm, s in seg.items():
        print(nm, s)
    seg_txt = "；".join(f"{nm} {s['n']} 筆、每筆 {s['avg']:+.1f} 點、勝率 {s['win']:.0f}%、t {s['t']:+.2f}" for nm, s in seg.items() if s)
    alt = {}
    for k, p in (("thr=0（每天都做）", {"thr": 0.0}), ("thr=1.0", {"thr": 1.0})):
        alt[k] = pts_stats(run(p).trades)
    big = sorted(T, key=lambda t: -abs(t["pts"]))[:6]
    recent = T[-6:]
    cases = [f"{t['in']}：小那斯達克 {t['nq']:+.2f}% → {'做多' if t['side'] > 0 else '做空'} 1 口，{t['pts']:+.0f} 點" for t in recent + big]
    dc, sv = data_check()
    g = out["gate"]
    md = report.build(
        out,
        conclusion=(f"判定「{g['verdict']}」。點數（扣 3 點）：{seg_txt}。"
                    "樣本外是探索時看過才挑的（oos_clean=False），而且是 12 個特徵裡最好的一個，真正的樣本外要靠紙上試行；"
                    "就算過門檻也只建議紙上試行，不建議直接上線。"),
        optimizations=[
            ("門檻 thr（已測）", "鄰近 0.15／0.3／0.5 見第 5 步；" + "；".join(f"{k}：{v['n']} 筆、每筆 {v['avg']:+.1f} 點、t {v['t']:+.2f}" for k, v in alt.items() if v)),
            ("決策延遲（已算）", "10:00 訊號、10:01 收盤進場"),
            ("停損（1×ATR、區間另一端）", "未測"),
            ("改成 09:15 判斷（日經／小那斯達克開盤前變化）", "探索已測：09:15 小那斯達克樣本內每筆 +15.6 點 t 0.90，比 10:00 弱"),
            ("加入韓股／日經同向才做", "未測（探索：10:00 韓股樣本內 +14.8 點 t 1.29）"),
            ("和 txRegime 的 BO／MR 方向衝突時不做或減碼", "未測"),
            ("用 ATR 標準化點數、依 ATR 調口數", "未測"),
            ("出場改 11:30／12:30", "未測"),
            ("只在美股大跌（NQ < −1%）時做空", "未測"),
            ("結算日排除", "未測"),
        ],
        application="不上線。若使用者同意，先紙上試行：每天 10:00 計算小那斯達克漲跌，超過 0.3% 推一則「順勢 1 口、13:30 平倉」參考訊號（推播程式要交給營運）。",
        cases=cases, data_check=dc, survivorship=sv)
    print(report.save(out, md))


if __name__ == "__main__":
    main()
