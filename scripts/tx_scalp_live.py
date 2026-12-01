#!/usr/bin/env python3
"""
台指期 2:1 當沖即時訊號（永豐只查行情、不會下單）→ Telegram（盤中訊號不佔 LINE 額度）

規則（scripts/research_tx_scalp.py REGIME，2020/3～2026/11 每天平均 +6.6／+1.9／+21.9 點，三段都賺；扣 3 點）：
  09:15 型態（tx_regime_live.py 判斷，寫在 data/futures/regime_journal.json）：
    BO 日：1 分 K 收盤由下往上穿過開盤區間（08:45～09:15）高點 → 做多；由上往下穿過低點 → 做空（可重複）
    MR 日：1 分 K 碰到開盤區間高點（前一根收盤還在下面）→ 做空；碰到低點 → 做多（可重複）
    不做的日子不做
  停損 0.4 × ATR20（前 20 天日盤振幅平均），停利 2 × 停損；一次最多 1 口，出場後才能再進；12:30 後不進新單、13:30 平倉
  訊號在 1 分 K 收盤成立 → 下一分鐘開盤進場（推播時用收盤價當參考，實際以成交價算停損停利點數）
另外（不管 09:15 型態）：10:15 後急殺突破（scripts/research_tx_burst.py LIVE）→ 做空、移動停損 0.6 ATR、每再跌 0.1 ATR 加碼（最多 3 口），
  訊號／加碼／出場都推；記在 scalp_journal 的 burst
做法：每分鐘用今天已收完的 1 分 K 重跑一次回測同一套程式（signals／部位邏輯），有新的進場／出場就推（保證跟回測一致）
記錄：data/futures/scalp_journal.json（每天的進出）、data/notify/tx-scalp-sent.json（已推的事件）
用法：python scripts/tx_scalp_live.py [--dry-run] [--replay 2026-11-27]（--replay 用歷史資料重播檢查）
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_burst as rb  # noqa: E402
import research_tx_scalp as rs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
SL_ATR = 0.4
RR = rs.RR
OR_M, LAST_ENTRY, EXIT = rs.OR_M, rs.LAST_ENTRY, rs.EXIT
JOURNAL = DATA / "futures" / "scalp_journal.json"
STATE = DATA / "notify" / "tx-scalp-sent.json"
REGIME = DATA / "futures" / "regime_journal.json"


def log(*a):
    print(f"[{datetime.now(TPE):%H:%M:%S}]", *a, flush=True)


def hm(m: int) -> str:
    t = 8 * 60 + 45 + m
    return f"{t // 60:02d}:{t % 60:02d}"


def events(bars: dict, plan: str, sl: float, upto: int):
    """用第 0～upto 分鐘（已收完）的 K 棒跑回測邏輯；回傳事件 [{kind: signal/entry/exit, m, dir, px, ...}]（同 research_tx_scalp.run_day）"""
    b = {m: v for m, v in bars.items() if m <= upto}
    sig = rs.signals(b, "REGIME_BO" if plan == "BO" else "REGIME_MR", 0, plan, 0, None)
    tp = RR * sl
    ev, pos, pending = [], None, None
    for m in sorted(b):
        if m > EXIT:
            break
        o, h, lo, c = b[m][:4]
        if pos is None and pending is not None and m <= LAST_ENTRY + 1:
            pos = (pending[0], o, m)
            ev.append({"kind": "entry", "m": m, "dir": pending[0], "px": o, "sig": pending[1]})
            pending = None
        if pos is not None:
            d, e, _ = pos
            stop, take = e - d * sl, e + d * tp
            if (lo <= stop) if d > 0 else (h >= stop):
                ev.append({"kind": "exit", "m": m, "dir": d, "px": stop, "pts": -sl - rs.COST, "why": "停損"})
                pos = None
            elif (h >= take) if d > 0 else (lo <= take):
                ev.append({"kind": "exit", "m": m, "dir": d, "px": take, "pts": tp - rs.COST, "why": "停利"})
                pos = None
            elif m == EXIT:
                ev.append({"kind": "exit", "m": m, "dir": d, "px": c, "pts": (c - e) * d - rs.COST, "why": "13:30 平倉"})
                pos = None
        if pos is None and m in sig and m <= LAST_ENTRY:
            pending = (sig[m], m)
            ev.append({"kind": "signal", "m": m, "dir": sig[m], "px": c})
    if pos is not None and upto >= EXIT and b:
        last = max(k for k in b if k <= EXIT)   # 結算日 13:30 後沒有近月 K 棒／缺最後一根：用最後一根收盤平倉（同回測）
        c = b[last][3]
        ev.append({"kind": "exit", "m": last, "dir": pos[0], "px": c, "pts": (c - pos[1]) * pos[0] - rs.COST, "why": "收盤平倉"})
        pos = None
    return ev, pos


def push(e, plan, sl, orh, orl, dry):
    from line_flex import Msg
    import notify
    side = "做多" if e["dir"] > 0 else "做空"
    if e["kind"] == "signal":
        why = {("BO", 1): f"收盤突破開盤區間高點 {orh:,.0f}", ("BO", -1): f"收盤跌破開盤區間低點 {orl:,.0f}",
               ("MR", -1): f"碰到開盤區間高點 {orh:,.0f}（回歸）", ("MR", 1): f"碰到開盤區間低點 {orl:,.0f}（回歸）"}[(plan, e["dir"])]
        ref = e["px"]
        m = Msg(("【測試】" if dry else "") + f"🎯 台指期 2:1：{side} 1 口", f"{hm(e['m'] + 1)} 進場（{hm(e['m'])} 收盤訊號）・{plan} 日",
                accent="#DC2626" if e["dir"] > 0 else "#16A34A")
        m.line(why)
        m.kv("參考價", f"{ref:,.0f}（下一分鐘開盤進）")
        m.kv("停損", f"{sl:,.0f} 點（約 {ref - e['dir'] * sl:,.0f}）")
        m.kv("停利", f"{RR * sl:,.0f} 點（約 {ref + e['dir'] * RR * sl:,.0f}）")
        m.note("進場同時掛好停損／停利（依實際成交價 ± 點數）；一次 1 口，出場後才會有下一筆；12:30 後不進新單、13:30 平倉。只查行情，不會下單")
    else:
        icon = {"停利": "✅", "停損": "❌"}.get(e["why"], "⏱")
        m = Msg(("【測試】" if dry else "") + f"{icon} 台指期 2:1：{e['why']}（{side}）", f"{hm(e['m'])}・{e['pts']:+,.0f} 點（含成本 3 點）",
                accent="#64748B")
        m.kv("出場價（約）", f"{e['px']:,.0f}")
    print(m.text())
    if not dry:
        notify.send_telegram(m)   # 盤中即時訊號只發 Telegram（LINE 額度留給每日固定推播）


def burst_push(e, m0, atr, sig_px, dry):
    """10:15 後急殺突破（scripts/research_tx_burst.py LIVE）：訊號／加碼／出場都推 Telegram"""
    from line_flex import Msg
    import notify
    P = rb.LIVE
    step, trail = P["a"] * atr, P["s"] * atr
    t = "【測試】" if dry else ""
    if e["kind"] == "signal":
        m = Msg(t + "⚡ 台指期急殺突破：做空 1 口", f"{hm(m0)} 收盤成立・{hm(m0 + 1)} 開盤進場", accent="#16A34A")
        m.line(f"5 分鐘內從高點殺 {P['k']:.2f} ATR（≥ {P['k'] * atr:,.0f} 點）並創今天新低 → 判斷往下突破", bold=True)
        m.kv("參考價", f"{sig_px:,.0f}（下一分鐘開盤進）")
        m.kv("移動停損", f"{trail:,.0f} 點（{P['s']} ATR），跟著最低點往下移；初始約 {sig_px + trail:,.0f}")
        m.kv("順勢加碼", f"每再跌 {step:,.0f} 點加 1 口，最多 {P['maxlots']} 口：約 {sig_px - step:,.0f}、{sig_px - 2 * step:,.0f}")
        m.kv("出場", "碰到移動停損全部回補；不然 13:30 平倉")
        m.note("回測 2020/3 起（10:15～12:30 的第一次急殺，每天最多 1 次，約兩週一次）：每筆 +30／+9／+226 點（2020-22／2023-24／2025+，"
               f"3 口合計、扣成本），勝率約 4 成、賺的時候是大段。停損很寬：每口約大台 {trail * 200 / 1e4:,.0f} 萬、微台 {trail * 10 / 1e4:,.1f} 萬，"
               "建議用微台。只查行情，不會下單")
    elif e["kind"] == "add":
        m = Msg(t + f"➕ 急殺突破：加碼第 {e['lots']} 口（做空）", f"{hm(e['m'])}・加碼價約 {e['px']:,.0f}", accent="#16A34A")
        m.kv("目前部位", f"空 {e['lots']} 口")
        m.kv("移動停損（全部）", f"約 {e['stop']:,.0f}")
    elif e["kind"] == "exit":
        icon = "✅" if e["pts"] > 0 else "❌"
        m = Msg(t + f"{icon} 急殺突破：{e['why']}", f"{hm(e['m'])}・{e['lots']} 口合計 {e['pts']:+,.0f} 點（含成本）", accent="#64748B")
        m.kv("出場價（約）", f"{e['px']:,.0f}")
    else:
        return
    print(m.text())
    if not dry:
        notify.send_telegram(m)


def run_live(dry: bool):
    import shioaji as sj
    from tx_regime_live import bars_today
    now0 = datetime.now(TPE)
    today = now0.date().isoformat()
    if now0.hour * 60 + now0.minute > 13 * 60 + 35:
        log("已經收盤（排隊中的重複執行），不跑")
        return 0
    try:
        reg = json.loads(REGIME.read_text(encoding="utf-8")).get(today)
    except (OSError, ValueError):
        reg = None
    if not reg:
        log("今天沒有 09:15 型態判斷，不跑")
        return 0
    plan = reg.get("plan")
    scalp = plan in ("BO", "MR")
    sl = round(SL_ATR * reg["atr"])
    if scalp:
        log(f"今天 {plan} 日，ATR20 {reg['atr']:.0f}，停損 {sl} 點、停利 {RR * sl:.0f} 點")
    else:
        log(f"今天 09:15 判斷：{plan or '不做'}，2:1 當沖不做；只偵測 10:15 後急殺突破")
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    done = set(state.get(today, []))
    api = sj.Shioaji()
    api.login(api_key=os.environ["SHIOAJI_API_KEY"], secret_key=os.environ["SHIOAJI_SECRET_KEY"], subscribe_trade=False)
    for _ in range(120):
        try:
            if api.Contracts.Futures.TXF.TXFR1 is not None:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    c = api.Contracts.Futures.TXF.TXFR1
    ev = []
    while True:
        now = datetime.now(TPE)
        upto = (now.hour * 60 + now.minute) - (8 * 60 + 45) - 1   # 已收完的最後一根（K 棒時間已往前對齊 1 分）
        if now.second < 4:
            time.sleep(4 - now.second)
            continue
        try:
            bars = bars_today(api, c, 1, today)
        except Exception as e:  # noqa: BLE001
            log(f"抓 K 棒失敗：{e}")
            time.sleep(10)
            continue
        n_done = len(done)
        ev, pos = events(bars, plan, sl, min(upto, EXIT)) if scalp else ([], None)
        m0, bev = rb.live_events(bars, reg["atr"], min(upto, EXIT))
        if m0 is not None:
            for e in [{"kind": "signal", "m": m0}] + bev:
                key = f"burst:{e['kind']}:{e['m']}"
                if key in done or e["kind"] == "entry":
                    continue
                done.add(key)
                burst_push(e, m0, reg["atr"], bars[m0][3], dry)
        for e in ev:
            key = f"{e['kind']}:{e['m']}"
            if key in done or e["kind"] == "entry":
                continue
            done.add(key)
            push(e, plan, sl, reg["orh"], reg["orl"], dry)
        if len(done) != n_done:
            state[today] = sorted(done)
            if not dry:
                STATE.parent.mkdir(parents=True, exist_ok=True)
                STATE.write_text(json.dumps({k: v for k, v in state.items() if k >= today[:7]}, ensure_ascii=False, indent=0), encoding="utf-8")
        if upto >= EXIT:
            break
        time.sleep(max(5, 60 - datetime.now(TPE).second + 4))
    trades = [e for e in ev if e["kind"] == "exit"]
    log(f"收盤：{len(trades)} 筆，合計 {sum(e['pts'] for e in trades):+.0f} 點")
    if not dry:
        try:
            j = json.loads(JOURNAL.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            j = {}
        j[today] = {"plan": plan, "sl": sl, "events": ev, "pts": round(sum(e["pts"] for e in trades), 1)}
        m0, bev = rb.live_events(bars, reg["atr"], EXIT)
        if m0 is not None:
            j[today]["burst"] = {"m": m0, "events": bev}
        JOURNAL.write_text(json.dumps(j, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def replay(day: str):
    """歷史日重播：逐分鐘餵 K 棒，事件要和 research_tx_scalp.run_day 一致"""
    import research_tx_regime as rr
    import tx_regime_review as trv
    days = rr.load_dir(DATA / "futures" / "day")
    reg = {r["date"]: r for r in json.loads((DATA / "futures" / "regime_rows.json").read_text(encoding="utf-8"))}
    ds = sorted(d for d, b in days.items() if len(b) >= 250)
    i = ds.index(day)
    atr = st.mean(max(x[1] for x in days[d].values()) - min(x[2] for x in days[d].values()) for d in ds[i - 20:i])
    if day in reg:
        plan = trv.decide(reg[day], trv.params()["current"])[1]
    else:   # 型態因子表（regime_rows.json）每週才更新：當天先用即時判斷的紀錄
        plan = (json.loads(REGIME.read_text(encoding="utf-8")).get(day) or {}).get("plan")
    bars = days[day]
    sl = SL_ATR * atr
    seen, ev = set(), []
    for upto in range(OR_M, EXIT + 1):
        ev, _ = events(bars, plan, sl, upto)
        for e in ev:
            k = f"{e['kind']}:{e['m']}"
            if k not in seen:
                seen.add(k)
    live = [round(e["pts"], 6) for e in ev if e["kind"] == "exit"]
    sig = rs.signals(bars, "REGIME_BO" if plan == "BO" else "REGIME_MR", atr, plan, 0, None) if plan else {}
    bt = [round(x, 6) for x in rs.run_day(bars, sig, sl)] if plan else []
    return plan, live, bt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--replay")
    a = ap.parse_args()
    if a.replay:
        print(replay(a.replay))
        return 0
    return run_live(a.dry_run)


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
