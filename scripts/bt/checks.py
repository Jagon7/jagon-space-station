"""
資料檢核：回測前一定要跑，結果寫進報告「回測框架與資料檢核」
  series_check({代號: [[日期, 收盤], …]})  缺值、非正價、日期重複／倒序、單日跳價（可能是還原價錯誤或分割沒調整）
  survivorship(codes_now, codes_hist)      標的是不是只有「現在還掛牌」的（存活者偏差）
  calendar_gaps(dates, cal)                交易日缺漏
"""
from __future__ import annotations


def series_check(px: dict, jump: float = 0.25, max_show: int = 10) -> dict:
    """jump：單日漲跌超過這個比例就列出來（台股漲跌停 10%，超過 25% 幾乎都是資料問題或除權沒還原）"""
    bad_px, dup, jumps, short = [], [], [], []
    for c, s in px.items():
        if len(s) < 20:
            short.append(c)
        prev_d, prev_p = None, None
        for d, p in ((r[0], r[1]) for r in s):
            if p is None or p <= 0:
                bad_px.append((c, d, p))
                continue
            if prev_d is not None and d <= prev_d:
                dup.append((c, d))
            if prev_p and abs(p / prev_p - 1) > jump:
                jumps.append((c, d, round(p / prev_p - 1, 3)))
            prev_d, prev_p = d, p
    return {"n": len(px), "badPx": len(bad_px), "dupOrUnsorted": len(dup), "jumps": len(jumps), "short": len(short),
            "jumpSamples": sorted(jumps, key=lambda x: -abs(x[2]))[:max_show], "badSamples": bad_px[:max_show]}


def survivorship(codes_used: set, delisted_known: set | None = None) -> str:
    if delisted_known:
        hit = codes_used & delisted_known
        return f"含已下市 {len(hit)} 檔（{len(delisted_known)} 檔已知下市），存活者偏差較小"
    return "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差，實際會比回測差"


def calendar_gaps(dates: list[str], cal: list[str]) -> list[str]:
    s = set(dates)
    lo, hi = min(dates), max(dates)
    return [d for d in cal if lo <= d <= hi and d not in s]


def fmt(chk: dict) -> str:
    out = f"{chk['n']} 檔：價格缺或 ≤ 0（多半是停牌、上市前補的 0）{chk['badPx']} 筆、日期重複或倒序 {chk['dupOrUnsorted']}、單日跳價 > 25% {chk['jumps']} 次、資料太短 {chk['short']} 檔"
    if chk["jumpSamples"]:
        out += "；跳價例：" + "、".join(f"{c} {d} {r:+.0%}" for c, d, r in chk["jumpSamples"][:5])
    return out
