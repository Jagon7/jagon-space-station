"""
台指期「開盤下殺量縮反彈」即時判斷（tx_scalp_live.py 每分鐘呼叫；永豐只查行情、不下單）

規則（research_tx_exhaust.py 底部反轉、加權指數分鐘量版；2020/3～2026/12 共 58 筆、每筆 +35.5 點、勝率 47%，7 年 6 年賺（2025 虧）；
  附近參數 48 組有 45 組三段都賺；不看量的版本全部虧）：
  開盤後 60 分鐘內（08:45～09:45 的 5 分 K），台指期從開盤殺低 ≥ 0.15 × ATR20，最後一段連續創新低的 5 分 K ≥ 3 根，
  而且那段最後一根的加權指數成交量 ≤ 前面最大量 × 0.6（量縮）；之後第一根 5 分 K 收盤站上前一根最高 → 下一分鐘開盤做多
  停損：當天最低 − 1 點；停損距離 > 0.5 ATR 不做；出場：13:30（結算日 13:29）收盤
  回測進場時間都在 09:20～09:45，所以 09:15 型態判斷後才啟動的 tx_scalp_live 來得及
"""
from __future__ import annotations

import research_tx_exhaust as ex

WINDOW, RISE, VOL_RULE, MIN_UP, MAX_RISK = 12, 0.15, "ratio", 3, 0.5


def live_events(bars: dict, iv: dict, atr: float, upto: int) -> list[dict]:
    """只用到第 upto 分鐘（已收完）的 1 分 K；iv＝{台指期分鐘: 加權指數成交量}。回傳 [{kind: signal/entry/exit, m, px, ...}]"""
    done5 = (upto + 1) // 5 * 5 - 1          # 最後一根完整的 5 分 K 結束在這分鐘
    b = {m: v for m, v in bars.items() if m <= done5}
    s = ex.find(b, atr, 1, WINDOW, RISE, VOL_RULE, MIN_UP, iv)
    if not s:
        return []
    ent_m, stop = s
    ev = [{"kind": "signal", "m": ent_m - 1, "px": b[ent_m - 1][3], "stop": stop}]
    after = {m: v for m, v in bars.items() if m <= upto}
    if ent_m not in after:
        return ev
    e = after[ent_m][0]
    if e - stop <= 0 or e - stop > MAX_RISK * atr:
        ev.append({"kind": "skip", "m": ent_m, "px": e, "why": "停損距離太大" if e - stop > 0 else "開在停損價下"})
        return ev
    ev.append({"kind": "entry", "m": ent_m, "px": e, "stop": stop})
    for m in sorted(k for k in after if k >= ent_m):
        if m > ex.EXIT:
            break
        o, h, lo, c = after[m][:4]
        if lo <= stop:
            ev.append({"kind": "exit", "m": m, "px": stop, "why": "停損", "pts": stop - e - ex.COST})
            return ev
        if m == ex.EXIT:
            ev.append({"kind": "exit", "m": m, "px": c, "why": "收盤", "pts": c - e - ex.COST})
            return ev
    return ev
