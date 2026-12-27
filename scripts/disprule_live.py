#!/usr/bin/env python3
"""
處置股下跌（出關前 3 天做多）上線推播（只推播、不下單）：2026-12-27 使用者決定上線（網頁＋推播）
規則與紀錄照舊由 scripts/disprule_paper.py 算（momo-rotation.yml 20:50、22:25 備援），寫 data/strategy/disprule_paper.json；這支只讀它推 Telegram，不改規則。
每個交易日晚上（disprule_paper 記完當天之後）一則：
  ① 明天開盤買（訊號日＝今天：再過 3 個交易日是最後處置日、處置中下跌…）；最多同時 5 格，沒排進格子的列「沒排入」
  ② 明天收盤賣（持有中、明天是最後處置日或跌停順延日）＝出場前一天提醒
  ③ 今天出場的成績、持有中的部位
  沒有標的也發，寫 0 檔和原因
用法：python scripts/disprule_live.py alert [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import next_trading_day  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
PAPER = DATA / "strategy" / "disprule_paper.json"
STATE = DATA / "notify" / "disprule-sent.json"
NAME = "處置股下跌"      # 顯示名稱；改名只改這裡
try:   # 名稱和網站對齊（scripts/site_names.py）
    from site_names import LIVE as _SN
    NAME = "" + _SN["sw_disprule"][0]
except Exception:  # noqa: BLE001
    pass
COLOR = "#B45309"
START = "2026-12-27"
COND = ("✅ 進場條件：再過 3 個交易日就是最後處置日的處置股（2026-08-10 新制、約每 2 分鐘撮合、上市櫃普通股），處置以來還原股價下跌或持平、"
        "20 日平均成交 ≥ 5,000 萬、收盤 ≥ 10 元、還沒公布出關隔天接著再處置；隔天開盤買（開盤漲停買不到就不做）；"
        "最多同時 5 檔，超過時 20 日均成交大的優先；最後處置日收盤賣（收盤跌停順延到不跌停那天）；不設停損")
BT = ("回測（研究 sw_disprule）：新制 2026-08-10～12-18 只做處置中下跌的：每筆 +3.31%、勝率 62%、夏普 2.77、最大回撤 −17.6%，"
      "但只有 4 個月、89 筆，是事後挑的條件；研究判定「小量試行」。新制大盤跌超過 1% 的持有期每筆平均 −3.65%")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _holidays() -> set:
    return set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))


def md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def alert(dry: bool) -> int:
    doc = _load(PAPER, {}) or {}
    days = doc.get("days") or []
    if not days:
        print("還沒有紀錄")
        return 0
    t = days[-1]["date"]
    today = datetime.now(TPE).date().isoformat()
    if t != today and not dry:
        print(f"最新紀錄是 {t}，不是今天（{today}），不發")
        return 0
    if t < START and not dry:
        print(f"{START} 起")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if t in st["sent"] and not dry:
        print(f"{t} 已發過")
        return 0
    nxt = next_trading_day(t, _holidays())
    tr = doc.get("trades") or []
    buy = [x for x in tr if x.get("signalDate") == t and x.get("status") == "待進場"]
    skip = [x for x in tr if x.get("signalDate") == t and x.get("status") == "未排入"]
    sell = [x for x in tr if x.get("status") == "持有" and (x.get("rollTo") or x.get("end")) == nxt]
    out = [x for x in tr if x.get("slot") and x.get("status") == "出場" and x.get("exitDate") == t]
    hold = [x for x in tr if x.get("status") == "持有" and x not in sell]
    from line_flex import Msg
    m = Msg(f"🔒 {NAME}：明天買 {len(buy)} 檔、賣 {len(sell)} 檔", f"{md(nxt)}・依 {md(t)} 收盤・只推播、不下單", accent=COLOR)
    m.section("明天開盤買", f"{len(buy)} 檔")
    if buy:
        m.line(COND, bold=True)
        for x in buy:
            m.plan(x["name"], x["code"], "做多 1 格（本金 1/5）", f"{md(nxt)} 開盤", "開盤市價（開盤漲停買不到就不做）",
                   f"{md(x['end'])} 收盤（最後處置日）", "收盤市價（收盤跌停順延）", "不設停損（回測不設）",
                   why=f"{x.get('market', '')}・處置 {md(x['start'])}～{md(x['end'])}・處置以來 {x['inDisp']:+.1f}%・收 {x['close']:g}・20 日均成交 {x['val20'] / 1e8:.1f} 億"
                       + ("・⚠️ 今天剛公布出關後再處置" if x.get("reAnnounced") else ""), color=COLOR)
    else:
        why = days[-1].get("why") or ("5 格都滿" if not days[-1].get("free") else "沒有符合條件的處置股")
        m.line(f"0 檔：{why}", color="#64748B")
        m.line(COND, color="#64748B")
    if skip:
        m.line("沒排入（5 格已滿，20 日均成交小的排後面）：" + "、".join(f"{x['name']}{x['code']}" for x in skip), color="#64748B")
    m.section("明天收盤賣（出場提醒）", f"{len(sell)} 檔")
    for x in sell:
        m.stock(x["name"], x["code"], f"{md(x['entryDate'])} 開盤買 {x['p0']:g}", f"{md(nxt)} 收盤賣", color=COLOR,
                sub="最後處置日" + ("（上次收盤跌停順延）" if x.get("rollTo") else "") + "・收盤市價賣；收盤跌停就順延到隔天")
    if not sell:
        m.line("0 檔：明天沒有到最後處置日的持股", color="#64748B")
    if out:
        m.section("今天出場", f"{len(out)} 筆")
        for x in out:
            m.stock(x["name"], x["code"], f"{x['p0']:g} → {x['px']:g}", f"{x['net']:+.2f}%", up=x["net"] > 0,
                    sub=f"{md(x['entryDate'])} 買、{md(x['exitDate'])} 賣・扣成本" + (f"・同期加權 {x['twii']:+.2f}%" if x.get("twii") is not None else ""))
    if hold:
        m.line("持有中：" + "、".join(f"{x['name']}（{md(x['entryDate'])} 買 {x['p0']:g}，{md(x.get('rollTo') or x['end'])} 收盤賣）" for x in hold), color="#64748B")
    s = doc.get("summary") or {}
    if s.get("closed"):
        m.line(f"紙上累計（2026-12-23 起）：{s['closed']} 筆、每筆 {s.get('avgNet', 0):+.2f}%、勝率 {s.get('win', 0):g}%", color="#64748B")
    m.note(BT)
    m.note("成本來回約 0.47%（研究 stock_swing）；處置中約每 2 分鐘撮合一次（部分處置要先收款券），實際成交價可能和開盤／收盤價不同")
    print(m.text())
    if dry:
        return 0
    import notify
    if notify.send_telegram(m):
        st["sent"] = sorted(set(st["sent"]) | {t})[-60:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["alert"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    return alert(a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
