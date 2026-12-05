#!/usr/bin/env python3
"""
訂單流觀察名單（試行）：每天收盤後用 1 分 K 推估主動買賣（Bulk Volume Classification，同 research_of_swing.py），
近 5 天主動買超比例最高的一組列成波段觀察名單 → Telegram

研究（research_of_swing.py，2025 起、每天成交金額前 120 名）：近 5 天 OI 最高的 1/5，之後 10 天比最低的 1/5 多 +1.51%（每 10 天取一次、共 44 期，68% 的期間最高組贏最低組，t 3.1）；
  只看大單（量 ≥ 當天分鐘量中位數 3 倍）+1.35%（t 3.0）。只有約 1 年半資料、還沒樣本外驗證 → 先當觀察名單，不當進場訊號
流程（flow-live.yml 盤中程式 13:35 結束後跑；永豐只查行情、不下單）：
  universe＝前一天為止 20 個交易日平均成交金額前 120 名；抓這些股票最近 5 個交易日裡還沒算過的 1 分 K（第一次會補 5 天）
  每檔每天：OI＝(主動買−主動賣)÷(買＋賣)、大單 OI、量 → data/strategy/of_daily.json（留 30 天）
  OI5＝近 5 天量加權 OI（至少 4 天有資料）；名單＝OI5 前 1/5，依 OI5 排序；大單 OI5 也在前 1/5 標 ★
輸出 data/strategy/of_watch.json；用法：python scripts/build_of_watch.py [--no-push]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import STOCK, TPE, _load  # noqa: E402
from research_of_swing import day_flow  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STORE = DATA / "strategy" / "of_daily.json"
OUT = DATA / "strategy" / "of_watch.json"
TOP, N = 120, 5


def log(*a):
    print(f"[{datetime.now(TPE):%H:%M:%S}]", *a, flush=True)


def trading_days(today: str) -> list[str]:
    """最近 N 個交易日（含今天；今天的日線還沒進來時用行事曆判斷）"""
    have = sorted(p.stem for p in (DATA / "daily").glob("20*.json"))
    hol = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    days = [d for d in have if d < today][-(N - 1):]
    wd = datetime.fromisoformat(today).weekday()
    if wd < 5 and today not in hol:
        days.append(today)
    return days[-N:]


def universe() -> tuple[list[str], dict, dict]:
    files = sorted((DATA / "daily").glob("20*.json"))[-20:]
    val, names = {}, {}
    for f in files:
        for c, r in ((_load(f, {}) or {}).get("q") or {}).items():
            if STOCK.fullmatch(c) and len(r) > 8:
                val[c] = val.get(c, 0) + (r[8] or 0)
                names[c] = r[0]
    top = sorted(val, key=lambda c: -val[c])[:TOP]
    return top, names, {c: round(val[c] / len(files) / 1e8, 1) for c in top}


def prev_close(d: str) -> dict:
    prev = [p for p in sorted((DATA / "daily").glob("20*.json")) if p.stem < d]
    q = (_load(prev[-1], {}) or {}).get("q") or {} if prev else {}
    return {c: r[5] for c, r in q.items() if len(r) > 5 and r[5]}


def fetch(api, codes: list[str], days: list[str], store: dict):
    shift = None
    for d in days:
        pcs = prev_close(d)
        got = store.setdefault(d, {})
        todo = [c for c in codes if c not in got and c in pcs]
        if not todo:
            continue
        log(f"{d}：抓 {len(todo)} 檔 1 分 K")
        for c in todo:
            try:
                k = api.kbars(contract=api.Contracts.Stocks[c], start=d, end=d)
            except Exception as e:  # noqa: BLE001
                log(f"{d} {c} 失敗：{e}")
                continue
            mins = {}
            for ts, o, h, lo, cl, v in zip(k.ts, k.Open, k.High, k.Low, k.Close, k.Volume):
                tm = datetime.fromtimestamp(ts / 1e9, timezone.utc)   # 永豐的 ts 是台灣時間當成 UTC
                if tm.date().isoformat() == d:
                    m = (tm.hour - 9) * 60 + tm.minute
                    if 0 <= m <= 271:
                        mins[m] = (float(o), float(h), float(lo), float(cl), int(v))
            if len(mins) < 100:
                continue
            if shift is None:
                shift = 1 if min(mins) == 1 else 0
            pc = pcs[c]
            bp = lambda p: (p / pc - 1) * 10000  # noqa: E731
            f = day_flow({m - shift: [bp(o), bp(h), bp(lo), bp(cl), v] for m, (o, h, lo, cl, v) in mins.items()})
            if f:
                got[c] = [round(f["oi"], 4), round(f["big"], 4), round(f["vol"])]
            time.sleep(0.05)


def build(push: bool):
    today = datetime.now(TPE).date().isoformat()
    days = trading_days(today)
    codes, names, val = universe()
    store = _load(STORE, {}) or {}
    if os.environ.get("SHIOAJI_API_KEY"):
        from fetch_tx_night import sj_login
        api = sj_login()
        fetch(api, codes, days, store)
    keep = sorted(store)[-30:]
    store = {d: store[d] for d in keep}
    STORE.write_text(json.dumps(store, separators=(",", ":")), encoding="utf-8")
    rows = []
    for c in codes:
        have = [store[d][c] for d in days if c in store.get(d, {})]
        if len(have) < N - 1:
            continue
        tv = sum(x[2] for x in have) or 1
        rows.append({"code": c, "name": names.get(c, ""), "valYi": val.get(c), "oi5": round(sum(x[0] * x[2] for x in have) / tv, 4),
                     "big5": round(sum(x[1] * x[2] for x in have) / tv, 4), "days": len(have)})
    if len(rows) < 25:
        log(f"資料不足（{len(rows)} 檔有 ≥ {N - 1} 天），不產生名單")
        return 0
    q = len(rows) // 5
    big_cut = sorted((r["big5"] for r in rows), reverse=True)[q - 1]
    watch = sorted(rows, key=lambda r: -r["oi5"])[:q]
    for r in watch:
        r["star"] = r["big5"] >= big_cut
    doc = {"asof": days[-1], "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "universe": len(rows), "watch": watch,
           "research": "2025 起：近 5 天 OI 最高 1/5 之後 10 天比最低 1/5 多 +1.51%（44 期、68% 的期間贏、t 3.1）；大單 +1.35%（t 3.0）；未扣成本、尚未樣本外驗證"}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"{days[-1]} 訂單流觀察名單 {len(watch)} 檔（universe {len(rows)}）：" + "、".join(r["name"] for r in watch[:10]))
    if push:
        from line_flex import Msg
        import notify
        m = Msg("📈 訂單流觀察名單（試行）", f"{days[-1][5:].replace('-', '/')} 收盤・近 5 天主動買超比例最高的 1/5", accent="#2563EB")
        m.line("✅ 用法：波段觀察，不是進場訊號。研究：這一組之後 10 天比最低 1/5 平均多 +1.5%（2025 起 44 期、68% 的期間贏、未扣成本）；★＝大單也在前 1/5", bold=True)
        m.cols("近 5 天主動買超", "大單")
        for r in watch[:15]:
            m.stock(r["name"], r["code"], f"{r['oi5'] * 100:+.1f}%", f"{r['big5'] * 100:+.1f}%", color="#2563EB", star=bool(r.get("star")),
                    sub=f"日均成交 {r['valYi']:g} 億")
        if len(watch) > 15:
            m.note("其他：" + "、".join(r["name"] for r in watch[15:]))
        m.note("主動買賣是用 1 分 K 漲跌推估（Bulk Volume Classification），不是逐筆內外盤；資料只有約 1 年半，先觀察、累積樣本外再決定要不要做成策略")
        notify.send_telegram(m)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    return build(not a.no_push)


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
