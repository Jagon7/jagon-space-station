#!/usr/bin/env python3
"""
策略回報的共用數值（所有策略同一套口徑，見 AGENTS.md「策略研究與回測回報規則」）

兩種輸入：
  report(eq, trades)              複利資金曲線 {日期: 淨值}（波段、輪動類）
  from_daily_pnl(pnl, capital)    每天損益 {日期: 金額或點數}，固定本金不複利（當沖、期貨類）
trades：[{"in": 進場日, "out": 出場日, "ret": 每筆報酬率（扣成本，佔該筆投入）, "hold": 持有交易日數（可省）}]

夏普＝每日報酬（對總資金）平均 ÷ 標準差 × √245；最大回撤用每日資金曲線；最長回撤天數＝交易日數
"""
from __future__ import annotations

import math
import statistics as st

YEAR = 245


def _dd(v: list[float]) -> tuple[float, int, int]:
    """(最大回撤 %, 最長回撤交易日數, 最大回撤結束位置)"""
    pk, mdd, cur, longest, at = -math.inf, 0.0, 0, 0, 0
    for i, x in enumerate(v):
        if x >= pk:
            pk, cur = x, 0
        else:
            cur += 1
            longest = max(longest, cur)
        d = x / pk - 1 if pk > 0 else 0.0
        if d < mdd:
            mdd, at = d, i
    return mdd * 100, longest, at


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    r = [t["ret"] for t in trades]
    w = [x for x in r if x > 0]
    lo = [x for x in r if x <= 0]
    out = {"n": len(r), "avg": st.mean(r) * 100, "med": st.median(r) * 100, "win": len(w) / len(r) * 100,
           "avgWin": st.mean(w) * 100 if w else 0.0, "avgLoss": st.mean(lo) * 100 if lo else 0.0,
           "best": max(r) * 100, "worst": min(r) * 100}
    out["payoff"] = out["avgWin"] / -out["avgLoss"] if out["avgLoss"] < 0 else math.inf
    streak = run = 0
    for x in r:
        run = run + 1 if x <= 0 else 0
        streak = max(streak, run)
    out["lossStreak"] = streak
    h = [t["hold"] for t in trades if t.get("hold") is not None]
    if h:
        out.update({"holdAvg": st.mean(h), "holdMed": st.median(h), "holdMax": max(h)})
    return out


def report(eq: dict, trades: list[dict] | None = None, expo: dict | None = None) -> dict:
    """eq：{日期: 淨值}（複利）；expo：{日期: 資金使用率 0～1}（可省）"""
    ds = sorted(eq)
    v = [eq[d] for d in ds]
    dr = [v[i] / v[i - 1] - 1 for i in range(1, len(v)) if v[i - 1] > 0]
    yrs = len(ds) / YEAR
    sd = st.pstdev(dr) if len(dr) > 1 else 0.0
    mdd, longest, at = _dd(v)
    out = {"from": ds[0], "to": ds[-1], "years": round(yrs, 1),
           "cagr": ((v[-1] / v[0]) ** (1 / yrs) - 1) * 100 if yrs > 0 and v[0] > 0 and v[-1] > 0 else None,
           "total": (v[-1] / v[0] - 1) * 100, "sharpe": st.mean(dr) / sd * math.sqrt(YEAR) if sd > 0 else None,
           "mdd": mdd, "mddDays": longest, "mddAt": ds[at]}
    yr = {}
    for y in sorted({d[:4] for d in ds}):
        ix = [i for i, d in enumerate(ds) if d[:4] == y]
        yr[y] = (v[ix[-1]] / v[max(ix[0] - 1, 0)] - 1) * 100
    out["yearly"] = yr
    if trades is not None:
        out["trades"] = trade_stats(trades)
        out["perYear"] = len(trades) / yrs if yrs else None
    if expo:
        e = [expo[d] for d in ds if d in expo]
        out["expo"] = st.mean(e) * 100 if e else None
        out["inMarket"] = sum(x > 0 for x in e) / len(e) * 100 if e else None
    return out


def from_daily_pnl(pnl: dict, capital: float, trades: list[dict] | None = None) -> dict:
    """每天損益（金額或點數，跟 capital 同單位），固定本金不複利；沒交易的日子要給 0 才算得到真實波動；最大回撤＝回撤金額 ÷ 本金"""
    ds = sorted(pnl)
    p = [pnl[d] for d in ds]
    cum, v = 0.0, []
    for x in p:
        cum += x
        v.append(capital + cum)
    r = [x / capital for x in p]
    sd = st.pstdev(r) if len(r) > 1 else 0.0
    yrs = len(ds) / YEAR
    pk, mdd_amt, at_amt = -math.inf, 0.0, 0
    for i, x in enumerate(v):
        pk = max(pk, x)
        if x - pk < mdd_amt:
            mdd_amt, at_amt = x - pk, i
    _, longest, at = _dd(v)
    mdd = mdd_amt / capital * 100   # 固定本金：回撤金額 ÷ 本金（不複利，用「離高點 %」會隨累積獲利越變越小）
    out = {"from": ds[0], "to": ds[-1], "years": round(yrs, 1), "capital": capital, "sum": cum,
           "perYearPct": cum / capital / yrs * 100 if yrs else None,
           "sharpe": st.mean(r) / sd * math.sqrt(YEAR) if sd > 0 else None,
           "mdd": mdd, "mddAmt": mdd_amt, "mddDays": longest, "mddAt": ds[at_amt],
           "tradeDays": sum(1 for x in p if x != 0)}
    yr = {}
    for d, x in zip(ds, p):
        yr[d[:4]] = yr.get(d[:4], 0.0) + x / capital * 100   # 逐年：佔本金 %
    out["yearly"] = yr
    if trades is not None:
        out["trades"] = trade_stats(trades)
        out["perYear"] = len(trades) / yrs if yrs else None
    return out


def fmt(r: dict, unit: str = "%") -> str:
    """中文摘要（給回報用）"""
    f = lambda x, n=1: "不知道" if x is None else f"{x:+.{n}f}"  # noqa: E731
    lines = [f"期間 {r['from']}～{r['to']}（{r['years']} 年）"]
    if "cagr" in r:
        lines.append(f"年化 {f(r['cagr'])}%、總報酬 {f(r['total'], 0)}%")
    else:
        lines.append(f"總損益 {r['sum']:,.0f}{unit}（本金 {r['capital']:,.0f}），每年約 {f(r['perYearPct'])}% 本金")
    lines.append(f"夏普 {'不知道' if r['sharpe'] is None else format(r['sharpe'], '.2f')}、最大回撤 {r['mdd']:.1f}%"
                 + (f"（{r['mddAmt']:,.0f}{unit}）" if "mddAmt" in r else "") + f"（{r['mddAt']}）、最長回撤 {r['mddDays']} 個交易日")
    t = r.get("trades")
    if t and t.get("n"):
        lines.append(f"{t['n']} 筆（每年約 {r['perYear']:.0f} 筆）、每筆平均 {t['avg']:+.2f}%（中位 {t['med']:+.2f}%）、勝率 {t['win']:.0f}%、"
                     f"賺賠比 {t['payoff']:.2f}、最多連虧 {t['lossStreak']} 筆、最好 {t['best']:+.1f}%／最差 {t['worst']:+.1f}%")
        if "holdAvg" in t:
            lines.append(f"持有 平均 {t['holdAvg']:.1f}／中位 {t['holdMed']:.0f}／最長 {t['holdMax']} 個交易日")
    if r.get("expo") is not None:
        lines.append(f"平均資金使用率 {r['expo']:.0f}%、有持股的天數 {r['inMarket']:.0f}%")
    lines.append("逐年 " + "、".join(f"{y} {x:+.0f}%" for y, x in r["yearly"].items()))
    return "\n".join(lines)
