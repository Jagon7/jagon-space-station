#!/usr/bin/env python3
"""
模擬單的三條檢討線（2027-01-01 使用者同意）：碰到任一條就發 Telegram，由使用者決定要不要停；程式不自動停單
  1. 2026-12-29 起累計虧損超過每日總額度的 7.2%（六策略回測 2024 起的最大回撤）
  2. 滿 60 個交易日後，最近 60 個交易日每筆平均低於 −0.06%（回測任一段 60 天最差 5% 的水準）
  3. 同一天、同策略、同一檔，模擬單每筆平均比照規則重播差超過 0.2%；用最近 20 個交易日、至少 100 筆才判斷（單日幾筆的差多半是雜訊）
每日結果（autotrade_sim.py daily）最後跑；照規則重播 23:10 才寫，所以第 3 條看到前一個交易日。金額只進 Telegram，不印在公開的 log
"""
from __future__ import annotations

START = "2026-12-29"
LOSS, DAYS, AVG = 0.072, 60, -0.06
PAIR_DAYS, PAIRS, GAP = 20, 100, -0.2


def mean(x):
    return sum(x) / len(x)


def check(pnl, sim, rule, cap):
    """pnl＝{日期: 損益元}；sim＝autotrade_sim.json 的 days；rule＝dt_review.json 的 days；cap＝每日總額 → [(碰到 True／沒碰到 False／還不能判斷 None, 說明)]"""
    sim = sorted((x for x in sim if x["date"] >= START), key=lambda x: x["date"])
    got = {x["date"]: [r for r in x["rows"] if r.get("ret") is not None] for x in sim}
    out = []
    # 1 累計損益：有成交的日子缺金額就明講；已經超過線的照樣算碰到
    miss, tot, line = [d for d, r in got.items() if r and pnl.get(d) is None], sum(v for d, v in pnl.items() if d >= START and v is not None), -LOSS * cap
    gone = f"；缺 {'、'.join(d[5:] for d in miss)} 的金額，沒算進去" if miss else ""
    out.append((True if tot < line else None if miss else False, f"累計損益 {tot / 1e4:+,.1f} 萬（線：{line / 1e4:,.0f} 萬）{gone}"))
    # 2 最近 60 個交易日每筆平均
    last = list(got)[-DAYS:]
    r = [x["ret"] for d in last for x in got[d]]
    a = mean(r) if r else None
    txt = "還沒有成交" if a is None else f"{'最近 ' if len(got) >= DAYS else ''}{len(last)} 個交易日 {len(r)} 筆，每筆平均 {a:+.2f}%"
    out.append((None if len(got) < DAYS or a is None else a < AVG, f"{txt}（線：{AVG:+.2f}%，滿 {DAYS} 個交易日才判斷）"))
    # 3 模擬 − 照規則，只比兩邊都有做、都有報酬的
    diff, n = [], 0
    for d in list(got)[-PAIR_DAYS:]:
        R = {(k, x["code"]): x["ret"] for k, v in (rule.get(d) or {}).get("strats", {}).items() for x in v["rows"] if x.get("status") == "進場" and x.get("ret") is not None}
        p = [x["ret"] - R[x["strat"], x["code"]] for x in got[d] if (x["strat"], x["code"]) in R]
        diff += p
        n += bool(p)
    b = mean(diff) if diff else None
    txt = "還沒有可以比的" if b is None else f"{n} 天 {len(diff)} 筆可比，每筆差 {b:+.2f}%"
    out.append((None if len(diff) < PAIRS else b < GAP, f"模擬比照規則：{txt}（線：{GAP:+.1f}%，最近 {PAIR_DAYS} 個交易日滿 {PAIRS} 筆才判斷）"))
    return out


def text(res):
    hit = [i for i, (h, _) in enumerate(res, 1) if h]
    head = f"🚨 碰到檢討線第 {'、'.join(map(str, hit))} 條，請決定模擬單要不要先停（程式不會自己停）" if hit else "📏 檢討線：都沒碰到"
    return "\n".join([head] + [f"{'🚨' if h else '✅' if h is False else '⏳'} {i}. {t}" for i, (h, t) in enumerate(res, 1)])
