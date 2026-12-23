#!/usr/bin/env python3
"""
量價齊揚（sw_climb_hybrid，2026-12-23 使用者決定上線；只推播、放網頁，不下單）：盤後部分
規格：docs/research/sw_climb_live.md；算法照 scripts/research_climb.py 的 need_mask／watch／live_entries（用官方每日行情重寫）

每個交易日晚上（momo-rotation.yml，Cloudflare 20:50、22:25 備援）：
  1. 今天開盤賣出：昨晚標「明天賣」的持股用今天開盤價出場（開盤跌停賣不掉 → 順延）
  2. 今天的紙上買進：盤中 flow_live.py（climb_intraday.ClimbWatch）記在 data/strategy/climb_today.json 的
     追價（推播當下的價格成交）、13:15 收盤前確認（今天收盤價成交；收盤漲停＝沒買到）
  3. 每檔持股：進場隔天起，還原收盤 < 20 日線（含當天）→ 明天開盤賣；進場日算第 1 天，第 60 天收盤還在 → 明天開盤賣
  4. 明天的觀察名單（規格第 1 節）：今天收漲且量 > 昨天、今天完整條件沒成立、收盤 ≥ 10、一年新高門檻 < 明天漲停價；
     價格門檻＝max(到今天為止 250 日最高還原收盤（換回今天的價格基準）, 明天參考價)；量門檻＝max(今天量, 3 × 階梯開始前一天的 20 日均量)
  5. Telegram：明天要賣的（出場前一天通知）、今天紙上成交、明天觀察名單（離價格門檻最近 20 檔）；0 檔也寫原因
資料：data/daily（官方日線，量、金額、漲跌）；一年新高用 momo_rotation_live.series()（Yahoo 還原打底＋官方漲跌接上，Actions 快取）
狀態：data/strategy/climb_live.json（網站 /climb 讀：watch、intraday、cand、pos、trades、nav）
用法：python scripts/climb_live.py [--dry-run] [--no-push] [--check]（--check：和 data/research/climb/live_check.json 的近 15 天觀察名單逐檔核對）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402
import momo_rotation_live as M  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "climb_live.json"
TODAY_FILE = DATA / "strategy" / "climb_today.json"
TPE = timezone(timedelta(hours=8))
VOL_ADJ = 1.014
K_STEPS, VOL_X, BO, VMIN, PMIN, SLOTS, CHASE, MAXH, MA = 2, 3.0, 250, 5e7, 10.0, 10, 0.085, 60, 20
LIMIT_TOL = 0.005
CST = costs.cost("stock_swing")
SHOW = 20
PARAMS = {"steps": K_STEPS, "volX": VOL_X, "high": BO, "valMin": VMIN, "pxMin": PMIN, "slots": SLOTS, "chase": CHASE * 100,
          "confirmAt": "13:15", "chaseUntil": "13:20", "maxHold": MAXH, "exit": "收盤跌破 20 日線 → 隔天開盤賣", "cost": round(CST, 5)}
BT = ("回測（2020-03～2026-12，研究 sw_climb_hybrid、13:15 確認版）：夏普 1.56、年化 +60.3%、最大回撤 −32.8%、每筆 +4.48%（中位 −3.50%）、"
      "勝率 38%、平均持有 18.8 天；隨機拿掉 20% 訊號：夏普中位 1.45、DD 中位 −36.7%、最差 −52.6%。+8.5% 是看過結果才選的、"
      "沒有下市股 → 以實盤紀錄為準。只推播、不會下單")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1.0 if p < 1000 else 5.0


def limit_up(ref: float) -> float:
    up = ref * 1.1
    return round(math.floor(up / _tick(up) + 1e-6) * _tick(up), 2)


def limit_down(ref: float) -> float:
    dn = ref * 0.9
    return round(math.ceil(dn / _tick(dn) - 1e-6) * _tick(dn), 2)


def is_stock(c: str) -> bool:
    return len(c) == 4 and c.isdigit() and c[0] != "0" and not c.startswith("91")


def watch_at(days: list, ti: int, adj: dict, why: dict | None = None) -> list[dict]:
    """days[ti] 收盤後算「下一個交易日」的觀察名單（只用 days[..ti]）；why＝{代號: 沒列入的原因}（核對用）"""
    d, q = days[ti]
    out = []
    why = {} if why is None else why
    for c, v in q["q"].items():
        if not is_stock(c) or not v or not v[5] or v[6] is None:
            why[c] = "今天沒有收盤／漲跌"
            continue
        # 每天：收盤、參考價、量（股）、金額
        rows = []
        for k in range(max(0, ti - 80), ti + 1):
            x = days[k][1]["q"].get(c)
            rows.append((x[5], x[5] - x[6], (x[7] or 0) * 1000, x[8] or 0) if x and x[5] and x[6] is not None else None)
        if rows[-1] is None or rows[-2] is None:
            why[c] = "今天或昨天沒有日線"
            continue
        n = len(rows) - 1
        step = [False] * len(rows)
        for k in range(1, len(rows)):
            a, b = rows[k], rows[k - 1]
            step[k] = bool(a and b and a[0] > a[1] and a[2] > b[2])
        L = 0
        while L < n and step[n - L]:
            L += 1
        if L < K_STEPS - 1:
            why[c] = "今天沒有收漲且量增"
            continue                       # 今天要收漲而且量 > 昨天
        cl, rf, vol, val = rows[n]
        if cl < PMIN:
            why[c] = "股價 < 10"
            continue
        s0 = n - L                         # 階梯開始前最後一天
        win = [r[2] for r in rows[max(0, s0 - 19):s0 + 1] if r]
        if s0 < 19 or len(win) < 15:
            why[c] = f"階梯前 20 日量不足（s0={s0}、{len(win)} 天）"
            continue
        v20 = sum(win) / 20                # 沒成交的日子當 0、仍除以 20（和研究的 Yahoo 口徑一樣，研究 12-23 指定）
        s = adj.get(c)
        if s and s[-1][0] > d:              # 核對過去的日子：只用到那天
            s = [x for x in s if x[0] <= d]
        if not s or s[-1][0] != d or len(s) < int(BO * 0.9) + 1:
            why[c] = f"還原價不足（{len(s) if s else 0} 天、最後 {s[-1][0] if s else None}）"
            continue
        lvl = s[-1][1]
        prior = [x[1] for x in s[-BO - 1:-1]]
        hi_prev = max(prior)                     # 到昨天為止 250 日最高還原收盤
        sig_today = L >= K_STEPS and vol / v20 >= VOL_X and val >= VMIN and lvl > hi_prev
        if sig_today:
            why[c] = "今天已成立訊號"
            continue                       # 今天完整條件已成立（今天已經是訊號，不算明天的新訊號）
        hi_inc = max(x[1] for x in s[-BO:])      # 到今天為止 250 日最高（含今天，和研究 rmax(250) 一樣 250 天）
        f = cl / lvl                             # 還原 → 今天價格基準
        pthr = max(hi_inc * f, cl)
        lu = limit_up(cl)
        if pthr >= lu:
            why[c] = f"新高門檻 {pthr:.2f} ≥ 漲停 {lu}"
            continue
        vthr = max(vol, VOL_X * v20) / VOL_ADJ   # 證交所量比 Yahoo 略大 → 除以 1.014 對齊回測（研究 12-23，sw_climb_live.md 第 6 節）
        out.append({"code": c, "name": v[0], "close": cl, "ref": cl, "pxThr": round(pthr, 2), "volThr": int(vthr), "limitUp": lu,
                    "hi250": round(hi_inc * f, 2), "dist": round((pthr / cl - 1) * 100, 2), "volX": round(vol / v20, 2), "steps": L,
                    "base20": int(v20), "valueYi": round(val / 1e8, 2)})
    out.sort(key=lambda x: (x["dist"], -x["valueYi"]))
    return out


def ma20_exit(s: list, entry_date: str) -> tuple[bool, float | None, int]:
    """(明天要不要賣, 今天的 20 日線（今天價格基準）, 進場起第幾天)；s＝[(日期, 還原收盤, 金額)]"""
    i = next((k for k, x in enumerate(s) if x[0] == entry_date), None)
    if i is None or len(s) < MA:
        return False, None, 0
    day = len(s) - i
    ma = sum(x[1] for x in s[-MA:]) / MA
    return (day >= 2 and s[-1][1] < ma) or day >= MAXH, ma, day


def check(days: list, adj: dict) -> int:
    ref = (_load(DATA / "research" / "climb" / "live_check.json", {}) or {}).get("近15天對照") or {}
    di = {d: i for i, (d, _) in enumerate(days)}
    bad, ratios = 0, []
    for d, ans in sorted(ref.items()):
        i = di.get(d)
        if i is None or i < 1:
            print(f"{d}：沒有日線，略過")
            continue
        why: dict = {}
        mine = {w["code"]: w for w in watch_at(days, i - 1, adj, why)}
        want = {r[0]: r for r in ans.get("觀察名單", [])}
        miss, extra = sorted(set(want) - set(mine)), sorted(set(mine) - set(want))
        diff = []
        for c in sorted(set(want) & set(mine)):
            r, w = want[c], mine[c]
            if r[3] * r[1] * 1000 >= 5e7:
                ratios.append(w["volThr"] / 1000 / max(r[3], 1))
            if abs(w["pxThr"] - r[2]) > max(0.011, r[2] * 0.002) or abs(w["volThr"] // 1000 - r[3]) > max(1, r[3] * 0.02):
                diff.append(f"{c}（價 {w['pxThr']} vs {r[2]}、量 {w['volThr'] // 1000} vs {r[3]} 張）")
        bad += len(miss) + len(extra) + len(diff)
        print(f"{d}：研究 {len(want)} 檔、我 {len(mine)} 檔；少 {len(miss)}；多 {len(extra)} {extra[:12]}；門檻不同 {len(diff)} {diff[:6]}")
        for c in miss:
            print(f"   少 {c}：{why.get(c, '不在當天行情')}；研究 {want[c]}")
    if ratios:
        ratios.sort()
        print(f"量門檻 營運÷研究（門檻金額 ≥ 5,000 萬，{len(ratios)} 筆）：中位 {ratios[len(ratios) // 2]:.3f}、"
              f"一成 {ratios[len(ratios) // 10]:.3f}、九成 {ratios[len(ratios) * 9 // 10]:.3f}")
    return bad


def fmt(d: str) -> str:
    return f"{d[5:].replace('-', '/')}（{'一二三四五六日'[date.fromisoformat(d).weekday()]}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    days = M.dailies()
    adj = M.series(days)
    if a.check:
        n = check(days, adj)
        print(f"核對完成：不一致 {n} 項")
        if a.dry_run:
            return 0
    d, q = days[-1]
    nxt = M.next_td(d)
    st = _load(STATE, None) or {"params": PARAMS, "pos": [], "trades": [], "nav": [], "cash": 1.0, "log": []}
    if st.get("asof") == d and not a.dry_run:
        print(f"{d} 已處理過")
        return 0
    qq = q["q"]
    ev = {"sold": [], "rolled": [], "bought": [], "missed": []}

    def px(c, k):
        v = qq.get(c)
        return v[k] if v and v[k] else None

    # 1) 今天開盤賣（昨晚標明天賣的）
    keep = []
    for p in st["pos"]:
        if p.get("exitTomorrow") and p.get("exitOn", d) <= d:
            o, v = px(p["code"], 2), qq.get(p["code"])
            if not o or not v or o <= limit_down(v[5] - v[6]) * (1 + LIMIT_TOL):
                p["exitOn"] = nxt
                ev["rolled"].append(p)
                keep.append(p)
                continue
            g = o / (v[5] - v[6])                 # 對今天參考價（除權息已調）
            r = p["cum"] * g - 1 - CST
            t = {k: p[k] for k in ("code", "name", "entryDate", "entry", "kind")}
            t.update(exitDate=d, exit=o, ret=round(r * 100, 2), why=p.get("exitWhy", "跌破 20 日線"), day=p.get("day"))
            st["trades"].append(t)
            st["cash"] += p["w"] * g * (1 - CST / 2)
            ev["sold"].append(t)
        else:
            keep.append(p)
    st["pos"] = keep

    # 2) 今天的紙上買進（盤中紀錄）
    td = _load(TODAY_FILE, {}) or {}
    intraday = td.get("events", []) if td.get("date") == d else []
    cand = td.get("confirm", []) if td.get("date") == d else []
    held = {p["code"] for p in st["pos"]}
    nav0 = st["cash"] + sum(p["w"] for p in st["pos"])
    for e in [x for x in intraday if x.get("action") == "buy"]:
        c = e["code"]
        if c in held or len(st["pos"]) >= SLOTS:
            continue
        v = qq.get(c)
        if e["kind"] == "close":
            cl = px(c, 5)
            if not cl or not v or cl >= limit_up(v[5] - v[6]) * (1 - LIMIT_TOL):
                ev["missed"].append({**e, "why": "收盤漲停，沒買到"})
                continue
            fill = cl
        else:
            fill = e["px"]
        w = min(st["cash"], nav0 / SLOTS)
        st["cash"] -= w
        st["pos"].append({"code": c, "name": e.get("name") or (v[0] if v else ""), "entryDate": d, "entry": fill, "kind": e["kind"],
                          "w": w * (1 - CST / 2), "cum": 1.0, "last": fill, "day": 1, "late": e.get("late", False)})
        held.add(c)
        ev["bought"].append(st["pos"][-1])

    # 3) 每檔持股：市值、20 日線、明天要不要賣
    for p in st["pos"]:
        c, s = p["code"], adj.get(p["code"]) or []
        cl = px(c, 5)
        if cl:
            v = qq[c]
            g = cl / p["entry"] if p["entryDate"] == d else cl / (v[5] - v[6])   # 每日還原報酬（參考價已扣除權息）
            p["cum"] *= g
            p["w"] *= g
            p["last"] = cl
        ex, ma, day = ma20_exit(s, p["entryDate"]) if s and s[-1][0] == d else (False, None, p.get("day", 1))
        p["day"] = day or p.get("day", 1)
        if ma and s:
            p["ma20"] = round(ma * (cl or s[-1][1]) / s[-1][1], 2)
        p["ret"] = round((p["cum"] - 1) * 100, 2)
        if ex and not p.get("exitTomorrow"):
            p.update(exitTomorrow=True, exitOn=nxt, exitWhy="持有滿 60 天" if p["day"] >= MAXH else "收盤跌破 20 日線")
    nav = st["cash"] + sum(p["w"] for p in st["pos"])
    st["nav"] = [x for x in st["nav"] if x[0] != d] + [[d, round(nav, 5)]]

    # 4) 明天觀察名單
    wl = watch_at(days, len(days) - 1, adj)
    exiting = [p for p in st["pos"] if p.get("exitTomorrow")]
    free = SLOTS - len(st["pos"]) + len(exiting)
    st.update(updatedAt=datetime.now(TPE).isoformat(timespec="minutes"), asof=d, next=nxt, params=PARAMS, watch=wl,
              watchN=len(wl), free=free, intraday=intraday, cand=cand)
    st["log"] = (st.get("log") or [])[-60:] + [{"date": d, "sold": len(ev["sold"]), "bought": len(ev["bought"]), "watch": len(wl)}]

    # 5) 推播
    from line_flex import Msg
    m = Msg("📈 量價齊揚（試行）", f"{fmt(d)} 收盤・明天 {fmt(nxt)}", accent="#DC2626")
    m.section("明天開盤賣出", f"{len(exiting)} 檔")
    for p in exiting:
        m.plan(p["name"], p["code"], "賣出（多單出場）", f"{fmt(nxt)} 09:00～09:30", "開盤市價（開盤跌停賣不掉順延）", "—", "—",
               "—", why=f"{p['exitWhy']}；進場 {p['entryDate'][5:]} {p['entry']:g}、今天 {p['last']:g}（{p['ret']:+.1f}%）")
    if not exiting:
        m.line("0 檔：持股都還在 20 日線上", color="#64748B")
    if ev["sold"] or ev["bought"] or ev["missed"] or ev["rolled"]:
        m.section("今天紙上成交", f"買 {len(ev['bought'])}・賣 {len(ev['sold'])}")
        for t in ev["sold"]:
            m.stock(t["name"], t["code"], f"賣 {t['exit']:g}", f"{t['ret']:+.1f}%", up=t["ret"] > 0, sub=f"{t['why']}，持有 {t.get('day') or '—'} 天")
        for p in ev["bought"]:
            m.stock(p["name"], p["code"], f"買 {p['entry']:g}", "追價" if p["kind"] == "chase" else "收盤確認", up=True)
        for e in ev["missed"]:
            m.stock(e.get("name", ""), e["code"], "沒買到", e["why"], up=None)
        for p in ev["rolled"]:
            m.stock(p["name"], p["code"], "賣不掉", "開盤跌停，明天再賣", up=False)
    m.section(f"明天觀察名單（盤中才決定買哪檔）", f"{len(wl)} 檔・空格 {free}")
    m.line("✅ 進場條件：盤中累積量 > 量門檻、現價 > 一年新高門檻、累積成交 ≥ 5,000 萬 → 觸發；觸發後第一次漲 ≥ 8.5% 而且沒鎖漲停 → 即時推追價（13:20 前）；"
           "其他的 13:15 仍符合、沒漲停 → 推收盤前確認（13:25～13:30 收盤集合競價，限價掛漲停價）；10 格，滿了不買", bold=True)
    m.line("出場：收盤跌破 20 日線 → 隔天開盤賣（前一晚推）；持有滿 60 天也賣。不設固定停損", color="#64748B")
    if wl:
        m.cols("新高門檻・量門檻", "離門檻")
        for w in wl[:SHOW]:
            m.stock(w["name"], w["code"], f"{w['pxThr']:g}・{w['volThr'] // 1000:,} 張", f"{w['dist']:+.1f}%", up=None,
                    sub=f"今收 {w['close']:g}、連 {w['steps']} 天價漲量增、量 {w['volX']:.1f} 倍")
        if len(wl) > SHOW:
            m.note(f"另有 {len(wl) - SHOW} 檔（共 {len(wl)} 檔），網站列全部")
    else:
        m.line("0 檔：今天沒有收漲而且量增、明天漲停以內碰得到一年新高的股票", color="#64748B")
    if free <= 0:
        m.line("⚠️ 10 格都滿了：明天盤中有觸發也不列入", color="#D97706")
    m.note("前一天只能給觀察名單；真正買哪一檔要盤中才知道（追價即時推、13:15 推收盤前確認）。" + BT)
    print(m.text())
    if not a.dry_run:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        if not a.no_push:
            import notify
            notify.send_telegram(m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
