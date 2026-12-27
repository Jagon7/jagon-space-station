#!/usr/bin/env python3
"""
鎖漲停打開低接（隔日沖）上線推播（只推播、不下單）：2026-12-27 使用者決定上線（網頁＋推播）
規則照研究 docs/research/sw_ovndip_live.md（股池、溢價開關直接用 scripts/research_ovndip_live.py 的 load()／premium()，不改規則）；
紙上紀錄照舊由 ovndip-paper.yml（21:20，1 分 K 重播）記在 data/strategy/ovndip_paper.json。
  build（晚上 dt-evening）：明天的股池（前一天為止 20 日均成交 ≥ 5,000 萬、收盤 ≥ 10、明天不在處置中）、強勢股（算開關用）、近 19 晚溢價
                           → data/strategy/ovndip_today.json（給 flow_live 的 ovndip_intraday.OvnWatch）
  alert（晚上）：一則：明天開關要明早開盤才知道；明早強勢股平均隔夜要 ≥ 多少才會開；今天盤中推過的買點「明天開盤賣」提醒
盤中（flow_live → ovndip_intraday.OvnWatch）：09:01 算開關；關著推「今天不進場」；開著每分鐘看股池快照，鎖漲停累積 ≥ 30 分鐘後第一次跌到漲停 −2% → 即時推「下一分鐘買」
用法：python scripts/ovndip_live.py build [--dry-run]｜alert [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import next_trading_day  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
TODAY = DATA / "strategy" / "ovndip_today.json"
FILLS = DATA / "strategy" / "ovndip_fills.json"
STATE = DATA / "notify" / "ovndip-sent.json"
NAME = "鎖漲停打開低接"   # 顯示名稱；改名只改這裡
try:   # 名稱和網站對齊（scripts/site_names.py）
    from site_names import LIVE as _SN
    NAME = "" + _SN["sw_ovndip"][0]
except Exception:  # noqa: BLE001
    pass
COLOR = "#16A34A"
GATE, GWIN = 0.0033, 20
START = "2026-12-28"
COND = ("✅ 進場條件：①溢價開關開著（最近 20 個晚上，強勢股收盤買、隔天開盤賣平均 > 0.33%，含今天早上）；"
        "②股票：前一天為止 20 日均成交 ≥ 5,000 萬、昨收 ≥ 10 元、不在處置中、沒開漲停、今天碰到漲停（除權息當天不做）；"
        "③鎖漲停累積 ≥ 30 分鐘後，第一次跌到漲停價 −2% → 下一分鐘買（13:24 後不買；一天最多 10 檔，先觸發先買）；"
        "出場：隔天開盤賣（開盤跌停等收盤，整天跌停再隔天開盤）；不設停損")
BT = ("回測 2020-03 起（扣成本 0.471%＋滑價 0.10%）：夏普 1.42、年化 +20.9%（不複利）、每筆 +0.71%、勝率 59%、最大回撤 −12.5%；"
      "新資料驗證沒過（92 筆、每筆 +0.30%、t 0.9）")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _holidays() -> set:
    return set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))


def md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def build(dry: bool) -> int:
    import numpy as np
    import research_ovndip_live as L
    M = L.load()
    T = len(M["days"]) - 1
    d = M["days"][T]
    nxt = next_trading_day(d, _holidays())
    g = L.premium(M)
    # premium() 的 v[t]＝t−1 收盤 → t 開盤；這裡重算最近 19 晚（v[T−18..T]），明早再加上當天的
    v = []
    for t in range(T - GWIN + 2, T + 1):
        u = M["U"][t - 2] & np.isfinite(M["r20"][t - 2])
        x = np.where(u, M["r20"][t - 2], np.nan)
        rk = np.full(x.shape, np.nan)
        rk[u] = (np.argsort(np.argsort(x[u])) + 1) / u.sum()
        with np.errstate(invalid="ignore"):
            on = M["O"][t] / M["REF"][t] - 1
            h = (rk >= 0.8) & ~M["DIS"][t - 1] & (M["C"][t - 1] < M["lu"][t - 1]) & np.isfinite(on) & (np.abs(on) < 0.106)
        v.append(float(on[h].mean()) if h.any() else None)
    # 明天（t＝T+1）的強勢股：U[T−1] 裡 20 日漲幅前 20%、今天（T）不在處置、今天收盤沒鎖漲停
    u = M["U"][T - 1] & np.isfinite(M["r20"][T - 1])
    x = np.where(u, M["r20"][T - 1], np.nan)
    rk = np.full(x.shape, np.nan)
    rk[u] = (np.argsort(np.argsort(x[u])) + 1) / u.sum()
    with np.errstate(invalid="ignore"):
        hs = np.flatnonzero((rk >= 0.8) & ~M["DIS"][T] & (M["C"][T] < M["lu"][T]) & np.isfinite(M["C"][T]))
    # 明天不在處置中（明天的處置名單晚上就知道）
    disp = set()
    for r in (_load(DATA / "strategy" / "disposition.json", {}) or {}).get("items", []):
        if r[1] <= nxt <= r[2]:
            disp.add(r[0])
    pool = [j for j in np.flatnonzero(M["U"][T]) if M["codes"][j] not in disp]
    doc = {"date": nxt, "asof": d, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "gate": GATE, "win": GWIN,
           "hist": [None if z is None else round(z, 6) for z in v], "gateAsof": None if not math.isfinite(g[T]) else round(float(g[T]), 6),
           "strong": [[M["codes"][j], round(float(M["C"][T, j]), 2)] for j in hs],
           "pool": [{"code": M["codes"][j], "name": M["names"].get(M["codes"][j], ""), "close": round(float(M["C"][T, j]), 2),
                     "val20Yi": round(float(M["val20"][T, j]) / 1e8, 2)} for j in pool],
           "excludedDisp": sorted(disp & {M["codes"][j] for j in np.flatnonzero(M["U"][T])}), "names": {"ovndip": NAME}, "cond": COND, "backtest": BT}
    ok = [z for z in v if z is not None]
    need = GATE * GWIN - sum(ok) if len(ok) == GWIN - 1 else None
    doc["needToday"] = None if need is None else round(need, 6)
    print(f"{d} → {nxt}：股池 {len(pool)} 檔（處置排除 {len(doc['excludedDisp'])}）、強勢股 {len(hs)} 檔；近 19 晚平均 {np.mean(ok) * 100:.3f}%，"
          f"今天開關 {g[T] * 100:.3f}%；明早強勢股平均隔夜要 > {need * 100 if need is not None else float('nan'):.2f}% 才開")
    if not dry:
        TODAY.parent.mkdir(parents=True, exist_ok=True)
        TODAY.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


def alert(dry: bool) -> int:
    """晚上一則（明天是交易日、名單是明天的才發）：開關要明早開盤才知道＋門檻；今天盤中推過的買點明天開盤賣"""
    doc = _load(TODAY, {}) or {}
    nxt = doc.get("date")
    now = datetime.now(TPE)
    if not nxt or nxt != (now.date() + timedelta(days=1)).isoformat() and not dry:
        print(f"名單是 {nxt} 的，明天不是那一天，不發")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if nxt in st["sent"] and not dry:
        print("今天已發過")
        return 0
    fills = _load(FILLS, {}) or {}
    buys = [dict(code=c, **x) for c, x in ((fills.get("buys") or {}).items()) if fills.get("date") == doc.get("asof") and x.get("pushed")]
    from line_flex import Msg
    m = Msg(f"🟩 {NAME}（隔日沖）：明天" + (f"開盤賣 {len(buys)} 檔" if buys else "盤中盯盤"), f"{md(nxt)}・依 {md(doc['asof'])} 收盤・只推播、不下單", accent=COLOR)
    if buys:
        m.section(f"明天開盤賣（{md(doc['asof'])} 盤中推過的買點）", f"{len(buys)} 檔")
        for x in buys:
            m.plan(x["name"], x["code"], "賣出（做多出場）", f"{md(doc['asof'])} {x['signal']} 推買", f"{x['px']:g}（推播當下成交價，僅供參考）", f"{md(nxt)} 開盤",
                   "開盤市價（開盤跌停就等收盤，整天跌停再隔天開盤）", "不設停損", color=COLOR)
        m.line("實際買價以你自己的成交為準；紙上紀錄晚上 21:20 用 1 分 K 重播（下一分鐘開盤價）", color="#64748B")
    m.section("明天盤中", f"股池 {len(doc.get('pool') or [])} 檔")
    hist = [z for z in doc.get("hist") or [] if z is not None]
    if doc.get("needToday") is not None and hist:
        avg19 = sum(hist) / len(hist) * 100
        m.line(f"溢價開關要明早 09:01 才知道：近 19 晚強勢股隔夜平均 {avg19:+.3f}%（今天的 20 晚開關值 {(doc.get('gateAsof') or 0) * 100:+.3f}%，門檻 0.33%）；"
               f"明早 {len(doc.get('strong') or [])} 檔強勢股平均開盤要 > {doc['needToday'] * 100:+.2f}% 才會開", bold=True)
    else:
        m.line("溢價開關的歷史資料不完整，明早算不出來就不進場", color="#D97706", bold=True)
    m.line("明早 09:01 推開關結果：關著＝今天不進場；開著＝之後鎖漲停打開、跌到漲停 −2% 的股票即時推「下一分鐘買」", color="#64748B")
    m.line(COND)
    m.note(BT)
    m.note("盤中是每分鐘看一次股池快照（不是逐筆），訊號約晚 0～1 分鐘；研究測過晚 1 分鐘再買，夏普 1.42 → 1.41")
    print(m.text())
    if dry:
        return 0
    import notify
    if notify.send_telegram(m):
        st["sent"] = sorted(set(st["sent"]) | {nxt})[-60:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "alert"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    return build(a.dry_run) if a.cmd == "build" else alert(a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
