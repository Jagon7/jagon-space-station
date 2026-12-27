#!/usr/bin/env python3
"""
營收搶跑（研究 sx_early_rev，原名「公布前先漲＋好營收＋不貴」）上線推播（只推播、不下單）：2026-12-27 使用者決定上線（網頁＋推播）
規則與紀錄照舊由 scripts/research_swing2_live.py 算（grouprb-paper.yml 21:10，Yahoo 還原日線），寫 data/strategy/swing2_paper.json；這支只讀它推 Telegram。
推播時點：
  - 規格是「營收截止日後第 1 個交易日收盤買」，但名單要用當天收盤後的 Yahoo 日線才算得出來，收盤前做不到 → 不假裝成收盤買。
    推的是「隔天開盤買」版（研究的 open 版，紙上評估也以這版為準；回測夏普 1.14、每筆 +2.69%、DD −27.1%）。
  - 晚上（21:10 之後）：營收截止日後第 1 個交易日 → 推明天開盤買的名單（0 檔也推、寫原因）；
    有部位明天到期 → 推「明天開盤賣」（出場前一天提醒）。其他日子不推（這個策略一個月只出一次名單）。
用法：python scripts/early_rev_live.py alert [--dry-run] [--today YYYY-MM-DD]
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
PAPER = DATA / "strategy" / "swing2_paper.json"
STATE = DATA / "notify" / "early-rev-sent.json"
KEY = "sx_early_rev"
NAME = "營收搶跑"
try:   # 名稱和網站對齊（scripts/site_names.py）
    from site_names import LIVE as _SN
    NAME = _SN[KEY][0]
except Exception:  # noqa: BLE001
    pass
COLOR = "#0D9488"
H, N = 20, 10
COND = ("✅ 進場條件（研究 sx_early_rev，參數不改）：每月營收截止日後第 1 個交易日選股——營收公布前 6 天股價就先漲、公布的營收好、本益比不貴、有現金獲利；"
        "照分數取前 10 檔、每檔本金 1/10（已有部位的格子先扣掉）；隔天開盤買（開盤漲停買不到就不做）；"
        "抱 20 個交易日、到期隔天開盤賣（持有中又出現在名單就從那天重算 20 天）；不設停損")
BT = ("回測（2014-05 起，扣成本）：規格版（訊號日收盤買）夏普 1.28、每筆 +3.24%、勝率 53%、DD −24.8%；"
      "推播用的隔天開盤買版：夏普 1.14、每筆 +2.69%、DD −27.1%。研究判定小量試行；2008～2011 沒看過的資料超額 −2.7%（t −0.38）")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def add_days(d: str, n: int, hol: set) -> str:
    for _ in range(n):
        d = next_trading_day(d, hol)
    return d


def alert(dry: bool, today: str | None) -> int:
    doc = _load(PAPER, {}) or {}
    x = (doc.get("strategies") or {}).get(KEY) or {}
    days = x.get("days") or {}
    hol = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    today = today or datetime.now(TPE).date().isoformat()
    if today not in days:
        print(f"{today} 還沒有紀錄（swing2_paper 沒記到今天），不發")
        return 0
    nxt = next_trading_day(today, hol)
    rec = days[today]
    revday = rec.get("why") != "不是營收截止日後第 1 個交易日"
    po = ((x.get("portfolio") or {}).get("open") or {})
    held = po.get("open") or []
    # 到期日：最後一次在名單上的訊號日 s（進場前一天以後）＋ H ＋ 1 個交易日開盤賣
    sig = {}
    for d, v in sorted(days.items()):
        for r in v.get("rows") or []:
            sig.setdefault(r["code"], []).append(d)
    sell, keep = [], []
    for p in held:
        ss = [d for d in sig.get(p["code"], []) if d >= add_days(p["in"], 0, hol) or next_trading_day(d, hol) == p["in"]]
        s = max(ss) if ss else None
        out = add_days(s, H + 1, hol) if s else None
        (sell if out == nxt else keep).append({**p, "out": out})
    if not revday and not sell:
        print(f"{today} 不是營收截止日後第 1 個交易日，明天也沒有到期的部位，不發")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if today in st["sent"] and not dry:
        print(f"{today} 已發過")
        return 0
    rows = rec.get("rows") or []
    hc = {p["code"] for p in keep}
    free = max(0, N - len(keep))
    buy = [r for r in rows if r["code"] not in hc][:free]
    ext = [r for r in rows if r["code"] in hc]
    from line_flex import Msg
    m = Msg(f"📊 {NAME}（波段）：明天" + "、".join(z for z in ([f"開盤買 {len(buy)} 檔"] if revday else []) + ([f"開盤賣 {len(sell)} 檔"] if sell else [])),
            f"{md(nxt)}・依 {md(today)} 收盤・只推播、不下單", accent=COLOR)
    if revday:
        m.section("明天開盤買", f"{len(buy)} 檔（空格 {free}）")
        m.line("⏰ 規格是今天收盤買，但名單要收盤後的日線才算得出來，收盤前做不到；這裡推的是隔天開盤買版（紙上評估也以這版為準）", color="#D97706", bold=True)
        if not rows:
            m.line(f"0 檔：{rec.get('why') or '沒有股票符合全部條件'}", color="#64748B")
        elif not buy:
            m.line(f"0 檔：名單 {len(rows)} 檔，但 10 格都有部位" if not free else "0 檔：名單上的都已持有（延長持有）", color="#64748B")
        out = add_days(today, H + 1, hol)
        for r in buy:
            m.plan(r["name"], r["code"], "做多 1 格（本金 1/10）", f"{md(nxt)} 開盤", "開盤市價（開盤漲停買不到就不做）",
                   f"{md(out)} 開盤（抱 20 個交易日）", "開盤市價", "不設停損（回測不設）",
                   why=f"分數 {r['score']:.3f}・今天收 {r['close']:g}" + ("・今天收漲停" if r.get("limitUp") else ""), color=COLOR)
        if ext:
            m.line("已持有、又在名單上（從今天重算 20 天，延到 " + md(out) + " 開盤賣）：" + "、".join(f"{r['name']}{r['code']}" for r in ext), color="#64748B")
        skip = [r for r in rows if r["code"] not in hc][free:]
        if skip:
            m.line("沒排入（格子滿）：" + "、".join(f"{r['name']}{r['code']}" for r in skip[:10]), color="#64748B")
        m.line(COND)
    if sell:
        m.section("明天開盤賣（到期）", f"{len(sell)} 檔")
        for p in sell:
            m.stock(p.get("name", ""), p["code"], f"{md(p['in'])} 開盤買", f"紙上 {p['ret']:+.1f}%", up=p["ret"] > 0, color=COLOR,
                    sub=f"抱滿 20 個交易日・{md(nxt)} 開盤市價賣（開盤跌停就順延）")
    if keep:
        m.line("持有中：" + "、".join(f"{p.get('name', '')}（{md(p['out'])} 開盤賣）" if p.get("out") else p.get("name", "") for p in keep), color="#64748B")
    s = ((x.get("summary") or {}).get("open") or {})
    if s.get("closed"):
        m.line(f"紙上累計（隔天開盤買版）：{s['closed']} 筆、每筆 {s.get('avg', 0):+.2f}%、勝率 {s.get('win', 0)}%", color="#64748B")
    m.note(BT)
    print(m.text())
    if dry:
        return 0
    import notify
    if notify.send_telegram(m):
        st["sent"] = sorted(set(st["sent"]) | {today})[-60:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["alert"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--today")
    a = ap.parse_args()
    return alert(a.dry_run, a.today)


if __name__ == "__main__":
    sys.exit(main())
