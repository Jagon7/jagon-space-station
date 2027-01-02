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
另外（不管 09:15 型態）：日內順勢 BO 狀態機（scripts/research_tx_momo.py LIVE）：向上／向下 BO 進場、順勢加碼、反向 BO 全平反手、
  移動停損出場；訊號在那根 K 棒收盤就推，加碼／出場也推；記在 scalp_journal 的 momo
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
import research_tx_momo as mo  # noqa: E402
import tx_rebound_live as rbl  # noqa: E402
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
# 試行（research_tx_regime_pick.py）：09:15 價格在開盤區間的位置 pos915 落在中間 → 方向不明，順勢單不做、改看 2:1；
#   靠近上下緣 → 順勢單照做（從 09:15 起算）。只推提醒＋記帳，不改現行訊號
POS_MID = (0.30, 0.73)
TRIAL_START = 30   # 09:15


def trial_pos(reg: dict):
    try:
        w = reg["orh"] - reg["orl"]
        return (reg["p915"] - reg["orl"]) / w if w > 0 else 0.5
    except (KeyError, TypeError):
        return None


def trial_mid(pos) -> bool:
    return pos is not None and POS_MID[0] <= pos < POS_MID[1]


def trial_push(reg: dict, pos, dry):
    """09:15 後推一次：今天試行規則怎麼做"""
    from line_flex import Msg
    import notify
    plan = reg.get("plan")
    mid = trial_mid(pos)
    s21 = {"BO": "2:1（BO 日）", "MR": "2:1（MR 日）"}.get(plan)
    side = "上" if pos >= POS_MID[1] else "下"
    if mid:
        title = "今天順勢單暫停 → " + (f"改做 {s21}" if s21 else "2:1 也不做 → 空手")
        acc, where = "#64748B", "在中間（方向不明）"
    else:
        title, acc, where = "今天順勢單照做（多空訊號都做）", "#2563EB", f"靠近{side}緣（方向明確）"
    m = Msg(("【測試】" if dry else "") + f"🧪 {title}", "09:15 盤勢判斷（試行）", accent=acc)
    m.kv("• 09:15 價", f"{reg['p915']:,.0f}，在開盤區間 {pos * 100:.0f}% 的位置・{where}")
    m.kv("• 開盤區間", f"{reg['orl']:,.0f}～{reg['orh']:,.0f}（08:45～09:15；0%＝最低、100%＝最高）")
    m.line(f"✅ 判斷條件：{POS_MID[0] * 100:.0f}%～{POS_MID[1] * 100:.0f}% 之間＝方向不明 → 順勢單（🚀／🔄）不做、改做 2:1；"
           "落在兩側＝順勢單照做（09:15 後的訊號）", bold=True)
    m.note("回測 2020/8～2026/12（大台、扣成本）：方向不明的日子順勢單在 7 年裡有 5 年虧；這條規則每年都比「09:15 起照做順勢」好，"
           "但切點是看過全部資料才挑的，可能高估 → 先試行：現行推播照舊，這張只是提醒，每天記帳累積樣本外結果。只查行情，不會下單")
    print(m.text())
    if not dry:
        notify.send_telegram(m)


def past_atr(today: str):
    """ATR20：前 20 個交易日日盤振幅平均（同 tx_regime_live.py）"""
    hist = {}
    for f in sorted((DATA / "futures" / "day").glob("20*.json")):
        try:
            for k, v in json.loads(f.read_text(encoding="utf-8")).items():
                hist[k] = v["bars"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    past = sorted(d for d in hist if d < today)[-20:]
    if len(past) < 20:
        return None
    return st.mean(max(b[2] for b in hist[d]) - min(b[3] for b in hist[d]) for d in past)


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


def push(e, plan, sl, orh, orl, dry, vol=None, atr=None):
    from line_flex import Msg
    import notify
    side = "做多" if e["dir"] > 0 else "做空"
    t = "【測試】" if dry else ""
    if e["kind"] == "signal":
        why = {("BO", 1): f"收盤突破開盤區間高點 {orh:,.0f}", ("BO", -1): f"收盤跌破開盤區間低點 {orl:,.0f}",
               ("MR", -1): f"碰到開盤區間高點 {orh:,.0f}", ("MR", 1): f"碰到開盤區間低點 {orl:,.0f}"}[(plan, e["dir"])]
        ref, d = e["px"], e["dir"]
        m = Msg(t + f"🎯 {side} 1 口｜台指期 2:1", f"{hm(e['m'] + 1)} 開盤進場（{hm(e['m'])} 收盤訊號）",
                accent="#DC2626" if d > 0 else "#16A34A")
        late(m, e["m"])
        m.kv("• 參考價", f"{ref:,.0f}（下一分鐘開盤價進）")
        m.kv("• 停損", f"約 {ref - d * sl:,.0f}（{sl:,.0f} 點）")
        m.kv("• 停利", f"約 {ref + d * RR * sl:,.0f}（{RR * sl:,.0f} 點）")
        m.kv("• 出場", "碰停損／停利，或 13:30 平倉")
        m.line(f"✅ 進場條件：{'BO 日（突破）' if plan == 'BO' else 'MR 日（回歸）'}，{hm(e['m'])} {why}", bold=True)
        vol_line(m, vol, atr)
        m.note("停損／停利依實際成交價 ± 點數掛好；一次 1 口，出場後才會有下一筆；12:30 後不進新單。只查行情，不會下單")
    else:
        icon = {"停利": "✅", "停損": "❌"}.get(e["why"], "⏱")
        m = Msg(t + f"{icon} 平倉 {'多' if e['dir'] > 0 else '空'} 1 口：{e['pts']:+,.0f} 點｜台指期 2:1", f"{hm(e['m'])}・{e['why']}（含成本 3 點）",
                accent="#64748B")
        late(m, e["m"] - 1, act=False)
        m.kv("• 出場價", f"約 {e['px']:,.0f}")
    print(m.text())
    if not dry:
        notify.send_telegram(m)   # 盤中即時訊號只發 Telegram（LINE 額度留給每日固定推播）


def vol_line(msg, vol, atr):
    """推播加一行：今天盤中波動相對平常（ATR20）幾倍"""
    if not vol:
        return
    est, x = vol
    tag = "安靜盤，假突破多，小心" if x < 0.7 else "大行情盤" if x > 1.3 else "一般"
    msg.kv("• 今天波動", f"平常的 {x:.1f} 倍・{tag}（預估全天振幅 {est:,.0f} 點，ATR20 {atr:,.0f}）")


def late(msg, m: int, act: bool = True):
    """訊號那根 K 棒收完後超過 2 分鐘才推（程式延遲／重啟補推）→ 明講不要追"""
    now = datetime.now(TPE)
    lag = now.hour * 60 + now.minute - (8 * 60 + 45) - (m + 1)
    if lag <= 2:
        return
    if act:
        msg.line(f"⏰ 補發（{lag} 分鐘前的訊號）：不要追。還沒進場就跳過這筆，等下一個訊號；已經照做的照停損管理", color="#D97706", bold=True)
    else:
        msg.line(f"⏰ 補發：{lag} 分鐘前就已經出場；手上還有這筆部位的話，現在照現價平倉", color="#D97706", bold=True)


def momo_push(kind, sig_m, info, atr, dry):
    """日內順勢 BO 狀態機（scripts/research_tx_momo.py LIVE）：訊號（含反手）、加碼、出場都推 Telegram"""
    from line_flex import Msg
    import notify
    P = mo.LIVE
    step, trail = P["a"] * atr, P["s"] * atr
    t = "【測試】" if dry else ""
    side = lambda d: "多" if d > 0 else "空"  # noqa: E731
    if kind == "signal":
        d, pos, px = info["dir"], info["pos"], info["px"]
        rev = pos is not None and pos["d"] != d
        skip = {"mid": "（試行：今天建議不做）", "pre": "（試行：09:15 前不算）"}.get(info.get("trial"), "")
        title = (f"🔄 平{side(pos['d'])} {len(pos['lots'])} 口 → 做{side(d)} 1 口{skip}｜台指期反手" if rev
                 else f"🚀 做{side(d)} 1 口{skip}｜台指期{'向上' if d > 0 else '向下'} BO")
        m = Msg(t + title, f"{hm(sig_m + 1)} 開盤進場（{hm(sig_m)} 收盤訊號）", accent="#DC2626" if d > 0 else "#16A34A")
        late(m, sig_m)
        if rev:
            pts = sum((px - x) * pos["d"] for x in pos["lots"]) - 3 * len(pos["lots"])
            m.kv(f"• 平{side(pos['d'])}單", f"{len(pos['lots'])} 口，約 {pts:+,.0f} 點")
        m.kv("• 參考價", f"{px:,.0f}（下一分鐘開盤價進）")
        m.kv("• 移動停損", f"初始約 {px - d * trail:,.0f}（{trail:,.0f} 點，跟著最有利價移動）")
        m.kv("• 加碼", f"約 {px + d * step:,.0f}、{px + 2 * d * step:,.0f} 各加 1 口（每 {step:,.0f} 點，最多 {P['maxlots']} 口）")
        m.kv("• 出場", "碰移動停損全平；反向 BO 全平反手；13:30 平倉")
        m.line(f"✅ 進場條件：15 分鐘內{'拉' if d > 0 else '殺'} ≥ {P['k'] * atr:,.0f} 點（{P['k']} ATR）並創 30 分鐘新{'高' if d > 0 else '低'}", bold=True)
        vol_line(m, info.get("vol"), atr)
        if info.get("trial") == "mid":
            m.line("🧪 試行規則：今天 09:15 方向不明 → 這筆建議不做（記帳追蹤中）", color="#D97706")
        elif info.get("trial") == "pre":
            m.line("🧪 試行規則：09:15 前的訊號不算（試行版從 09:15 起）", color="#D97706")
        m.note("12:30 後不進新單。"
               f"回測 2020/3 起每天 +9.4／+7.3／+36.6 點（2020-22／2023-24／2025+，大台、扣成本），約每天 0.9 筆。"
               f"每口停損約大台 {trail * 200 / 1e4:,.0f} 萬、微台 {trail * 10 / 1e4:,.1f} 萬，建議用微台。只查行情，不會下單")
    elif kind == "add":
        m = Msg(t + f"➕ 再做{side(info['dir'])} 1 口（加碼，共{side(info['dir'])} {info['lots']} 口）｜順勢 BO", f"{hm(sig_m)}・加碼價約 {info['px']:,.0f}",
                accent="#DC2626" if info["dir"] > 0 else "#16A34A")
        late(m, sig_m - 1)
        m.kv("• 目前部位", f"{side(info['dir'])} {info['lots']} 口")
        m.kv("• 移動停損（全部）", f"約 {info['stop']:,.0f}")
    elif kind == "exit":
        icon = "✅" if info["pts"] > 0 else "❌"
        m = Msg(t + f"{icon} 全部平倉 {side(info['dir'])} {info['lots']} 口：{info['pts']:+,.0f} 點｜順勢 BO", f"{hm(sig_m)}・{info['why']}（含成本）", accent="#64748B")
        late(m, sig_m - 1, act=False)
        m.kv("• 出場價", f"約 {info['px']:,.0f}")
    print(m.text())
    if not dry:
        notify.send_telegram(m)


def rebound_push(e, atr, dry):
    """開盤下殺量縮反彈（tx_rebound_live.py）：訊號、出場推 Telegram"""
    from line_flex import Msg
    import notify
    t = "【測試】" if dry else ""
    if e["kind"] == "signal":
        m = Msg(t + "🔁 補充・做多 1 口｜台指期開盤下殺量縮反彈", f"{hm(e['m'] + 1)} 開盤進場（{hm(e['m'])} 5 分 K 收盤訊號）", accent="#DC2626")
        late(m, e["m"])
        m.kv("• 參考價", f"{e['px']:,.0f}（下一分鐘開盤價進）")
        m.kv("• 停損", f"約 {e['stop']:,.0f}（當天最低 −1 點，約 {e['px'] - e['stop']:,.0f} 點；超過 {rbl.MAX_RISK * atr:,.0f} 點就不做）")
        m.kv("• 出場", "碰停損，或 13:30 收盤平倉")
        m.line(f"✅ 進場條件：開盤後殺低 ≥ {rbl.RISE} ATR、最後連續 3 根以上創新低且加權指數量縮到 6 成以下，5 分 K 收盤站上前一根高點", bold=True)
        m.note("回測 2020/3～2026/12 共 58 筆（一年 3～12 筆），每筆 +35.5 點、勝率 47%，7 年 6 年賺（2025 年虧）；附近參數 48 組有 45 組三段都賺；不看量的版本全部虧。"
               "制式驗證（docs/research/live_tx_rebound.md）判定「不建議」：筆數太少、2023 年後樣本外夏普只有 0.47 → 只當補充，最多 1 口、不加碼。只查行情，不會下單")
    elif e["kind"] == "skip":
        m = Msg(t + "⏸ 不做｜開盤下殺量縮反彈", f"{hm(e['m'])}・{e['why']}", accent="#64748B")
    elif e["kind"] == "exit":
        m = Msg(t + f"{'✅' if e['pts'] > 0 else '❌'} 平倉 多 1 口：{e['pts']:+,.0f} 點｜開盤下殺量縮反彈", f"{hm(e['m'])}・{e['why']}出場（含成本）", accent="#64748B")
        late(m, e["m"] - 1, act=False)
        m.kv("• 出場價", f"約 {e['px']:,.0f}")
    print(m.text())
    if not dry:
        notify.send_telegram(m)


class TickBars:
    """永豐流量用完時 kbars 會回空值、逐筆訂閱照收（2026-12-29～31 三天都因此沒推出場）：
    訂閱台指期近月逐筆，自己組 1 分 K 當備援；分鐘編號和 bars_today(shift=1) 一致（08:45 那根＝0）"""

    def __init__(self):
        import threading
        self.bars: dict[int, list] = {}
        self.n = 0
        self.lock = threading.Lock()

    def on_tick(self, _exchange, t):
        try:
            tm, px, v = t.datetime, float(t.close), int(t.volume)
        except Exception:  # noqa: BLE001
            return
        m = tm.hour * 60 + tm.minute - (8 * 60 + 45)
        if not 0 <= m <= 300 or px <= 0:
            return
        with self.lock:
            b = self.bars.get(m)
            if b is None:
                self.bars[m] = [px, px, px, px, v]
            else:
                b[1], b[2], b[3], b[4] = max(b[1], px), min(b[2], px), px, b[4] + v
            self.n += 1

    def snap(self) -> dict:
        with self.lock:
            return {k: list(v) for k, v in self.bars.items()}


def merge_bars(kb: dict, good: dict, tb: dict, upto: int) -> tuple[dict, dict, bool]:
    """kb＝這次 kbars、good＝之前最完整的一份、tb＝逐筆自組。回 (用來判斷的 K 棒, 新的 good, 這次 kbars 是不是缺)。
    kbars 有的分鐘用 kbars（和回測同一份資料）；kbars 變少或沒跟上時，用之前那份＋逐筆補後面的分鐘"""
    short = len(kb) < len(good) or (upto >= 0 and max(kb, default=-1) < min(upto, 300) - 2)
    if len(kb) >= len(good):
        good = kb
    out = {**{k: v for k, v in tb.items() if k <= upto}, **good}
    return out, good, short


def run_live(dry: bool):
    import shioaji as sj
    from tx_regime_live import bars_today, is_holiday
    now0 = datetime.now(TPE)
    today = now0.date().isoformat()
    if is_holiday(today):
        log("今天休市，不跑")
        return 0
    if now0.hour * 60 + now0.minute > 13 * 60 + 35:
        log("已經收盤（排隊中的重複執行），不跑")
        return 0
    # 08:40 起跑（tx-regime.yml 和 09:15 型態判斷同時跑）：09:00 起的順勢 BO 即時推；09:15 判斷出來後才開始 2:1 和試行提醒
    reg, plan, scalp, sl, pos915 = None, None, False, 0, None
    atr = past_atr(today)
    if atr is None:
        log("歷史日盤資料不足，不跑")
        return 0
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    done = set(state.get(today, []))
    no_reg_logged = False

    def load_reg():
        nonlocal reg, plan, scalp, sl, pos915, atr
        try:
            r = json.loads(REGIME.read_text(encoding="utf-8")).get(today)
        except (OSError, ValueError):
            r = None
        if not r:
            return
        reg, plan = r, r.get("plan")
        atr = r.get("atr") or atr
        scalp = plan in ("BO", "MR")
        sl = round(SL_ATR * atr)
        log(f"09:15 型態：{plan or '不做'}，ATR20 {atr:.0f}" + (f"，2:1 停損 {sl} 點、停利 {RR * sl:.0f} 點" if scalp else "，2:1 今天不做"))
        pos915 = trial_pos(r)
        if pos915 is not None and "trial:card" not in done:
            done.add("trial:card")
            trial_push(r, pos915, dry)

    load_reg()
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
    tb = TickBars()
    try:   # 逐筆備援（流量用完時 kbars 回空值，逐筆照收）
        near = getattr(c, "target_code", None)
        cc = api.Contracts.Futures.TXF[near] if near else c
        api.set_on_tick_fop_v1_callback(tb.on_tick)
        api.subscribe(cc, quote_type=sj.QuoteType.Tick, version=sj.QuoteVersion.v1)
        log(f"訂閱台指期逐筆當備援：{getattr(cc, 'code', near)}")
    except Exception as e:  # noqa: BLE001
        log(f"台指期逐筆訂閱失敗（只靠 kbars）：{e}")
    good: dict = {}
    gap_warned = False
    tse = None
    try:   # 加權指數（開盤下殺量縮反彈要用現貨分鐘量）
        from fetch_index_vol_sj import pick
        tse = pick(api.Contracts.Indexs.TSE, ("發行量加權股價指數", "加權指數", "臺灣加權指數"), ("001", "TSE001"))[0]
    except Exception as e:  # noqa: BLE001
        log(f"加權指數合約找不到（開盤下殺量縮反彈不跑）：{e}")
    iv: dict = {}
    try:   # 盤中波動換算表（過去 120 天）：推播參考用
        import research_tx_regime as rr
        calib = mo.vol_calib(rr.load_dir(DATA / "futures" / "day"), today)
    except Exception as e:  # noqa: BLE001
        log(f"盤中波動換算表建不起來：{e}")
        calib = {}
    ev = []
    while True:
        now = datetime.now(TPE)
        upto = (now.hour * 60 + now.minute) - (8 * 60 + 45) - 1   # 已收完的最後一根（K 棒時間已往前對齊 1 分）
        if now.second < 4:
            time.sleep(4 - now.second)
            continue
        try:
            kb = bars_today(api, c, 1, today)
        except Exception as e:  # noqa: BLE001
            log(f"抓 K 棒失敗：{e}")
            kb = {}
        bars, good, short = merge_bars(kb, good, tb.snap(), upto)
        if not bars:
            time.sleep(10)
            continue
        if short and upto >= 15 and not gap_warned:
            gap_warned = True
            msg = (f"⚠️ 台指期 1 分 K 抓不到了（{now:%H:%M}，永豐行情流量可能用完）：改用逐筆自組 K 棒判斷停損／停利／13:30 平倉"
                   f"（目前逐筆 {tb.n} 筆）。出場推播以實際報價為準，請自己看一下部位")
            log(msg)
            if not dry:
                try:
                    notify.send_telegram(msg)
                except Exception as e:  # noqa: BLE001
                    log(f"警告推播失敗：{e}")
        n_done = len(done)
        if reg is None:
            load_reg()
            if reg is None and upto >= OR_M + 10 and not no_reg_logged:
                no_reg_logged = True
                log("09:25 還沒有 09:15 型態判斷：2:1 和試行提醒今天不做，順勢 BO 照跑")
        if tse is not None and upto <= rbl.WINDOW * 5 + 5:   # 指數量只需要 09:45 前
            try:
                k = api.kbars(contract=tse, start=today, end=today)
                raw = [((datetime.fromtimestamp(ts / 1e9, timezone.utc).hour - 9) * 60 + datetime.fromtimestamp(ts / 1e9, timezone.utc).minute, float(v))
                       for ts, v in zip(k.ts, k.Volume)]
                sh = 1 if raw and min(m_ for m_, _ in raw) == 1 else 0   # 永豐 K 棒時間是結束時間 → 往前移 1 分（同 fetch_index_vol_sj）
                iv = {m_ - sh + 15: v for m_, v in raw if 0 <= m_ - sh <= 271}
            except Exception as e:  # noqa: BLE001
                log(f"加權指數量抓取失敗：{e}")
        if iv:
            for e in rbl.live_events(bars, iv, atr, min(upto, EXIT)):
                key = f"reb:{e['kind']}:{e['m']}"
                if key in done or e["kind"] == "entry":
                    continue
                done.add(key)
                rebound_push(e, atr, dry)
        ev, pos = events(bars, plan, sl, min(upto, EXIT)) if scalp else ([], None)
        info = {}
        vol = mo.vol_now(bars, min(upto, EXIT), calib, atr) if calib else None
        mev = mo.sim(bars, atr, mo.LIVE, min(upto, EXIT), out=info)
        for e in mev:
            key = f"momo:{e['kind']}:{e['m']}:{e['lots']}"   # 同一分鐘可能連加 2 口
            # 進場、反向 BO 出場在訊號那根收盤就推過（signal）；只推盤中加碼、移動停損、13:30 平倉
            if key in done or e["kind"] == "entry" or e.get("why") == "反向 BO":
                continue
            done.add(key)
            momo_push(e["kind"], e["m"], e, atr, dry)
        pend = info.get("pend")
        if pend and pend[0] == "sig" and f"momo:signal:{pend[2]}" not in done:
            done.add(f"momo:signal:{pend[2]}")
            momo_push("signal", pend[2], {"dir": pend[1], "pos": info.get("pos"), "px": bars[pend[2]][3], "vol": vol,
                                          "trial": "mid" if trial_mid(pos915) else "pre" if pend[2] < TRIAL_START else None}, atr, dry)
        for e in ev:
            key = f"{e['kind']}:{e['m']}"
            if key in done or e["kind"] == "entry":
                continue
            done.add(key)
            push(e, plan, sl, reg["orh"], reg["orl"], dry, vol, atr)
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
        entries = [e for e in ev if e["kind"] == "entry"]
        last = max(bars, default=-1)
        gap = last < EXIT - 2     # 最後一根沒到 13:28：資料不完整
        j[today] = {"plan": plan, "sl": sl, "events": ev, "pts": round(sum(e["pts"] for e in trades), 1)}
        if gap_warned or gap:
            j[today]["dataGap"] = {"kbarsShort": gap_warned, "lastBar": last, "ticks": tb.n}
        if len(entries) > len(trades) or (gap and entries):   # 有進場沒出場：缺資料，不要記 0
            j[today]["pts"] = None
            j[today]["missing"] = "有進場但沒有出場（K 棒資料不完整），損益不知道"
        mev = mo.sim(bars, atr, mo.LIVE, EXIT)
        j[today]["momo"] = {"events": mev, "pts": round(sum(e["pts"] for e in mev if e["kind"] == "exit"), 1)}
        m30 = mo.sim(bars, atr, {**mo.LIVE, "start": TRIAL_START}, EXIT)
        m30p = round(sum(e["pts"] for e in m30 if e["kind"] == "exit"), 1)
        mid = trial_mid(pos915)
        j[today]["trial"] = {"pos915": None if pos915 is None else round(pos915, 3), "mid": mid, "momo915": m30p,
                             "pts": j[today]["pts"] if mid else m30p, "rule": "pos915 中間做 2:1、兩側做順勢（09:15 起）"}
        if iv:
            rev = rbl.live_events(bars, iv, atr, EXIT)
            j[today]["rebound"] = {"events": rev, "pts": round(sum(e["pts"] for e in rev if e["kind"] == "exit"), 1)}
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
