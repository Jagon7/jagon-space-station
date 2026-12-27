#!/usr/bin/env python3
"""
處置中下跌・出關前 3 天做多：紙上追蹤（只記錄、不下單；2026-12-27 起使用者決定上線，推播由 disprule_live.py 讀這份紀錄另外發）
  使用者 2026-12-23 在研究的決策卡選「只紙上追蹤下跌版」；規則照 scripts/research_disprule.py 的候選（sw_disprule），不調參數：
  1. 每天收盤後找「再過 3 個交易日就是最後處置日」的股票（訊號日 t＝最後處置日往前 3 個交易日；5 天處置＝第 2 天收盤後）
  2. 留下：處置起日 ≥ 2026-08-10、約每 2 分鐘撮合、上市櫃普通股（4 碼、非 0／91 開頭）、t 日還原收盤 ≤ 處置前一個交易日還原收盤、
     20 日均成交 ≥ 5,000 萬、收盤 ≥ 10 元、沒有 t 日以前已公布「出關隔天接著再處置」（t 日當天才公布的照留、標 reAnnounced）
  3. t+1 開盤買；開盤漲停記「買不到」、不算一筆。最多同時 5 檔，超過時 20 日均成交大的優先；沒排進格子的也記（status 未排入）
  4. 最後處置日收盤賣；收盤跌停順延到不跌停那天收盤。不設停損。成本 bt/costs.py stock_swing（來回約 0.47%）
  5. 訊號在進場前寫進檔案（signalAt）；處理時已過進場日的標「漏記」。當天沒標的也記 0 檔
資料：data/daily（證交所／櫃買官方日線；還原用「收盤 ÷（收盤−漲跌）」連乘）、處置公告（證交所 punish、櫃買 disposal，近 45 天，
     抓不到就用 data/research/disposal_hist.json）、data/calendar.json（休市日）
輸出：data/strategy/disprule_paper.json
用法：python scripts/disprule_paper.py [--dry-run] [--from 2026-12-23]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from bt.costs import cost  # noqa: E402

DATA = ROOT / "data"
OUT = DATA / "strategy" / "disprule_paper.json"
TPE = timezone(timedelta(hours=8))
NEW_REG = "2026-08-10"
LEAD, VAL_MIN, PX_MIN, SLOTS = 3, 5e7, 10.0, 5
COST = cost("stock_swing")
START = "2026-12-23"      # 開始追蹤的第一個訊號日


def load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1.0 if p < 1000 else 5.0


def limits(ref: float) -> tuple[float, float]:
    import math
    up, dn = ref * 1.1, ref * 0.9
    return math.floor(up / tick(up) + 1e-6) * tick(up), math.ceil(dn / tick(dn) - 1e-6) * tick(dn)


def disposals(today: date) -> list[list]:
    """[[市場, 代號, 公布日, 起日, 迄日, 分鐘, 次數]]：近 45 天官方公告＋研究的歷史檔（去重）"""
    rows = {tuple(r[1:5]): r for r in (load(DATA / "research" / "disposal_hist.json", {}) or {}).get("rows", []) if r[3] >= "2026-07-01"}
    try:
        import fetch_strategy as FS
        import research_disposal_hist as RH
        a = today - timedelta(days=45)
        for mk in ("tw", "tp"):
            raw = RH.query(mk, a, today)
            if raw is None:
                print(f"處置公告 {mk} 抓不到，用歷史檔")
                continue
            for r in raw:
                c, p = FS.code_of(r), FS.period_of(r)
                if c and p:
                    rows[(c, RH.announce_of(r), *p)] = [mk, c, RH.announce_of(r), *p, RH.minutes_of(r), RH.count_of(r)]
    except Exception as e:  # noqa: BLE001  沙盒抓不到證交所時退回歷史檔
        print(f"處置公告抓取失敗（{type(e).__name__}），用歷史檔")
    return sorted(rows.values(), key=lambda r: (r[3], r[1]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--from", dest="start", default=START)
    a = ap.parse_args()
    now = datetime.now(TPE)

    files = sorted((DATA / "daily").glob("20*.json"))[-70:]
    D = [load(f, {}) for f in files]
    D = [d for d in D if d.get("q") and not d.get("partial")]
    days = [d["date"] for d in D]
    di = {d: i for i, d in enumerate(days)}
    q = [d["q"] for d in D]
    ix = [(d.get("ix") or [None])[0] for d in D]
    hol = set((load(DATA / "calendar.json", {}) or {}).get("holidays", []))

    def nxt(d: str, n: int = 1) -> str:
        x = date.fromisoformat(d)
        for _ in range(n):
            x += timedelta(days=1)
            while x.weekday() >= 5 or x.isoformat() in hol:
                x += timedelta(days=1)
        return x.isoformat()

    def prev_td(d: str) -> str | None:
        k = max((x for x in days if x < d), default=None)
        return k

    def px(i: int, c: str, k: int):   # q 欄位：[名稱, 上櫃, 開, 高, 低, 收, 漲跌, 張, 金額]
        v = q[i].get(c)
        return v[k] if v and v[k] else None

    def ref(i: int, c: str):
        v = q[i].get(c)
        return v[5] - v[6] if v and v[5] and v[6] is not None else None

    def adj_ret(c: str, i0: int, i1: int):
        """還原報酬：i0 收盤 → i1 收盤，用每日 收盤 ÷ 參考價 連乘（除權息日的參考價已扣息）"""
        f = 1.0
        for i in range(i0 + 1, i1 + 1):
            cl, r = px(i, c, 5), ref(i, c)
            if not cl or not r:
                return None
            f *= cl / r
        return f - 1

    def val20(c: str, i: int):
        xs = [px(k, c, 8) for k in range(max(0, i - 19), i + 1)]
        xs = [x for x in xs if x]
        return sum(xs) / 20 if len(xs) >= 15 else None

    st = load(OUT, None) or {"rule": {"lead": LEAD, "valMin": VAL_MIN, "pxMin": PX_MIN, "slots": SLOTS, "cost": round(COST, 5),
                                      "regime": f"處置起日 ≥ {NEW_REG}、約每 2 分鐘撮合", "source": "scripts/research_disprule.py（sw_disprule）"},
                             "days": [], "trades": []}
    done = {x["date"] for x in st["days"]}
    disp = disposals(now.date())
    latest = days[-1]

    # 1) 訊號：每個還沒處理的交易日 t（≥ 起始日、已有收盤資料）
    for t in [d for d in days if d >= a.start and d not in done]:
        i = di[t]
        late = latest > t or now.isoformat() >= f"{nxt(t)}T09:00"   # 處理時已經過了進場日開盤 → 漏記
        hits = []
        for mk, c, ann, s, z, mins, cnt in disp:
            if s < NEW_REG or mins != 2 or len(c) != 4 or not c.isdigit() or c[0] == "0" or c.startswith("91"):
                continue
            if nxt(t, LEAD) != z or s > nxt(t) or (ann and ann > t):
                continue          # 不是「再 3 個交易日就最後處置日」，或還沒公布
            again = [r for r in disp if r[1] == c and r[3] <= nxt(z) <= r[4]]
            if any((r[2] or "") < t for r in again):
                continue          # t 以前已公布出關隔天接著再處置
            cl, v20 = px(i, c, 5), val20(c, i)
            b = prev_td(s)
            if not cl or b not in di:
                continue
            rin = adj_ret(c, di[b], i)
            if rin is None or rin > 0 or cl < PX_MIN or not v20 or v20 < VAL_MIN:
                continue
            hits.append({"code": c, "name": q[i][c][0], "market": "上櫃" if mk == "tp" else "上市", "start": s, "end": z, "announced": ann,
                         "inDisp": round(rin * 100, 2), "close": cl, "val20": round(v20), "reAnnounced": bool(again)})
        hits.sort(key=lambda h: -h["val20"])
        e = nxt(t)
        held = sum(1 for x in st["trades"] if x["status"] in ("待進場", "持有") and x["end"] >= e)
        free = max(0, SLOTS - held)
        for k, h in enumerate(hits):
            st["trades"].append({**h, "signalDate": t, "signalAt": now.isoformat(timespec="minutes"), "entryDate": e,
                                 "status": "待進場" if k < free else "未排入", "slot": k < free, "missed": late,
                                 "note": "漏記：處理時已過進場日" if late else ""})
        st["days"].append({"date": t, "n": len(hits), "codes": [h["code"] for h in hits], "free": free,
                           "why": "" if hits else "沒有符合條件的處置股（再 3 個交易日最後處置、新制 2 分鐘、處置中下跌、20 日均量 ≥ 5,000 萬、收盤 ≥ 10）",
                           "at": now.isoformat(timespec="minutes"), "missed": late})
        print(f"{t} 訊號 {len(hits)} 檔（空格 {free}）：{', '.join(h['code'] + h['name'] for h in hits) or '0 檔'}{'（漏記）' if late else ''}")

    # 2) 進出場（只用已收盤的日線）；未排入的也照算，方便看全部事件（slot=false 不算紙上績效）
    for x in st["trades"]:
        c = x["code"]
        if x["status"] in ("待進場", "未排入") and "p0" not in x and x["entryDate"] in di:
            i = di[x["entryDate"]]
            o, r = px(i, c, 2), ref(i, c)
            if not o or not r:
                x["note"] = (x.get("note") or "") + " 進場日沒有開盤價"
                continue
            if o >= limits(r)[0] - 1e-9:
                x.update(status="買不到" if x["slot"] else "未排入（開盤漲停）", p0=None)
                continue
            x.update(p0=o, status="持有" if x["slot"] else "未排入", twii0=ix[di[x["signalDate"]]] if x["signalDate"] in di else None)
        if x.get("p0") and "px" not in x:
            d = x.get("rollTo") or x["end"]
            while d in di:
                i = di[d]
                cl, r = px(i, c, 5), ref(i, c)
                if cl and r and cl > limits(r)[1] + 1e-9:
                    ret = adj_ret(c, di[x["entryDate"]], i)
                    gross = ((1 + ret) * px(di[x["entryDate"]], c, 5) / x["p0"] - 1) if ret is not None else cl / x["p0"] - 1
                    x.update(exitDate=d, px=cl, rolled=d != x["end"], gross=round(gross * 100, 2), net=round((gross - COST) * 100, 2),
                             twii=round((ix[i] / x["twii0"] - 1) * 100, 2) if x.get("twii0") and ix[i] else None)
                    if x["slot"]:
                        x["status"] = "出場"
                    break
                x["rollTo"] = d = nxt(d)
    closed = [x for x in st["trades"] if x["slot"] and x["status"] == "出場"]
    st["summary"] = {"closed": len(closed), "target": 30, "avgNet": round(sum(x["net"] for x in closed) / len(closed), 2) if closed else None,
                     "win": round(sum(x["net"] > 0 for x in closed) / len(closed) * 100, 1) if closed else None,
                     "open": sum(1 for x in st["trades"] if x["status"] in ("待進場", "持有")), "asOf": latest}
    st["updatedAt"] = now.isoformat(timespec="minutes")
    print("紙上追蹤：", json.dumps(st["summary"], ensure_ascii=False))
    if not a.dry_run:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
