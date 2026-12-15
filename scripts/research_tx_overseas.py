#!/usr/bin/env python3
"""
台指期日盤：日股、韓股、小那斯達克的盤中走勢，能不能預測台指「判斷時間之後到 13:30」的方向、或開盤後走勢會不會延續？
（2026-12-15 使用者要求重測；前一次只有 38 個恐慌日，docs/research/followup_2026-12-12.md 第 9 點）

資料（在 GitHub Actions 跑；沙盒抓 Yahoo 會 429）：
  Yahoo chart API 60 分 K，range=730d：^N225（日經）、^KS11（韓股）、NQ=F（小那斯達克期貨）→ data/research/tx_overseas/<代號>.json
  台指期日盤 1 分 K：data/futures/day/*.json（[分鐘, 開, 高, 低, 收, 量]，0＝08:45）
事先寫死（看結果前）：
  判斷時間：09:15（用 09:00 前收完的 60 分 K）、10:00（用 10:00 前收完的；另加 09:00→10:00 這一小時的變化）
  特徵：日經、韓股＝最新價 ÷ 前一個交易日最後一根收盤 − 1；小那斯達克＝最新價 ÷ 前一晚美股收盤（紐約 16:00）那根收盤 − 1；
        綜合＝三者各自除以樣本內標準差後平均
  目標：台指 判斷時間 → 13:30 的點數（ret）；開盤方向延續（follow＝開盤→判斷時間的方向 × ret）
  規則：|特徵| 超過樣本內 60 分位才做，順著特徵方向做到 13:30，扣來回 3 點（bt/costs.py TX）
  樣本內＝2026-04-01 前、樣本外＝之後；一律日盤一筆、不加碼
輸出：data/research/tx_overseas.json、docs/research/tx_overseas.md
用法：python scripts/research_tx_overseas.py [--no-fetch]
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt.costs import TX_POINTS  # noqa: E402

RAW = DATA / "research" / "tx_overseas"
OUT = DATA / "research" / "tx_overseas.json"
DOC = ROOT / "docs" / "research" / "tx_overseas.md"
SYMS = {"^N225": "日經", "^KS11": "韓股", "NQ=F": "小那斯達克"}
SPLIT = "2026-04-01"
DECIDE = {"09:15": 30, "10:00": 75}          # 台指 1 分 K 的分鐘序號（0＝08:45）
EXIT_M = 285                                 # 13:30
COST = TX_POINTS["TX"]
TPE, NY = ZoneInfo("Asia/Taipei"), ZoneInfo("America/New_York")


def fetch(sym: str) -> list:
    import requests
    for k in range(4):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}",
                             params={"range": "730d", "interval": "60m"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            if r.status_code == 200:
                res = r.json()["chart"]["result"][0]
                q = res["indicators"]["quote"][0]
                return [[t, o, h, lo, c] for t, o, h, lo, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]) if c and o]
            print(sym, "HTTP", r.status_code, flush=True)
        except Exception as e:  # noqa: BLE001
            print(sym, repr(e)[:120], flush=True)
        time.sleep(5 * (k + 1))
    return []


def load_raw(do_fetch: bool) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    out = {}
    for s in SYMS:
        f = RAW / f"{s.replace('^', '').replace('=', '_')}.json"
        old = {r[0]: r for r in (json.loads(f.read_text()) if f.exists() else [])}
        if do_fetch:
            for r in fetch(s):
                old[r[0]] = r
            f.write_text(json.dumps(sorted(old.values()), separators=(",", ":")))
        out[s] = sorted(old.values())
        print(s, len(out[s]), "根", flush=True)
    return out


def tx_days() -> dict:
    days = {}
    for f in sorted((DATA / "futures" / "day").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            b = v.get("bars") if isinstance(v, dict) else None
            if b and len(b) > 250:
                days[d] = b
    return days


def asof(bars: list, t_end: float):
    """收盤時間 ≤ t_end 的最後一根（Yahoo 時間戳是 K 棒開始，60 分 K 收在 +3600）"""
    lo, hi = 0, len(bars)
    while lo < hi:
        m = (lo + hi) // 2
        if bars[m][0] + 3600 <= t_end:
            lo = m + 1
        else:
            hi = m
    return bars[lo - 1] if lo else None


def prev_session_close(bars: list, d: str, tz: ZoneInfo):
    """d（當地日期）之前最後一個交易日的最後一根收盤"""
    t0 = datetime.fromisoformat(d).replace(tzinfo=tz).timestamp()
    b = asof(bars, t0)
    return b[4] if b else None


def us_close(bars: list, d: str):
    """台灣日期 d 之前一晚的紐約 16:00 收盤（找收盤時間 ≤ 紐約 16:00 的最後一根）"""
    dd = date.fromisoformat(d) - timedelta(days=1)
    while dd.weekday() >= 5:
        dd -= timedelta(days=1)
    t = datetime(dd.year, dd.month, dd.day, 16, 0, tzinfo=NY).timestamp()
    b = asof(bars, t)
    return b[4] if b and t - (b[0] + 3600) < 3 * 86400 else None


def build_rows(raw: dict, days: dict) -> list:
    rows = []
    for d in sorted(days):
        b = days[d]
        bymin = {x[0]: x for x in b}
        op = b[0][1]
        ex = next((bymin[m][4] for m in range(EXIT_M - 1, EXIT_M - 15, -1) if m in bymin), None)
        if ex is None:
            continue
        r = {"date": d}
        ok = True
        for lab, M in DECIDE.items():
            cT = next((bymin[m][4] for m in range(M - 1, M - 10, -1) if m in bymin), None)
            if cT is None:
                ok = False
                break
            hh, mm = (9, 0) if lab == "09:15" else (10, 0)
            tdec = datetime.fromisoformat(d).replace(hour=hh, minute=mm, tzinfo=TPE).timestamp()
            t9 = datetime.fromisoformat(d).replace(hour=9, minute=0, tzinfo=TPE).timestamp()
            f = {}
            for s, tz in (("^N225", ZoneInfo("Asia/Tokyo")), ("^KS11", ZoneInfo("Asia/Seoul"))):
                bars = raw[s]
                pc = prev_session_close(bars, d, tz)
                last = asof(bars, tdec)
                if pc and last and datetime.fromtimestamp(last[0], tz).date().isoformat() == d:
                    f[s] = last[4] / pc - 1
                    if lab == "10:00":
                        a9 = asof(bars, t9)
                        if a9 and datetime.fromtimestamp(a9[0], tz).date().isoformat() == d:
                            f[s + "_1h"] = last[4] / a9[4] - 1
            nqb = raw["NQ=F"]
            uc = us_close(nqb, d)
            last = asof(nqb, tdec)
            if uc and last and tdec - (last[0] + 3600) < 3 * 3600:
                f["NQ=F"] = last[4] / uc - 1
                if lab == "10:00":
                    a9 = asof(nqb, t9)
                    if a9:
                        f["NQ=F_1h"] = last[4] / a9[4] - 1
            r[lab] = {"feat": f, "ret": ex - cT, "dirOpen": 1 if cT >= op else -1}
        if ok:
            rows.append(r)
    return rows


def _t(x):
    return st.mean(x) / (st.stdev(x) / len(x) ** 0.5) if len(x) > 2 and st.stdev(x) else 0.0


def _auc(x, y):
    x, y = np.asarray(x, float), np.asarray(y, bool)
    p, n = x[y], x[~y]
    if not len(p) or not len(n):
        return None
    rk = np.argsort(np.argsort(np.r_[p, n])) + 1
    return float((rk[:len(p)].sum() - len(p) * (len(p) + 1) / 2) / (len(p) * len(n)))


def evaluate(rows: list) -> dict:
    res = {}
    for lab in DECIDE:
        keys = ["^N225", "^KS11", "NQ=F"] + (["^N225_1h", "^KS11_1h", "NQ=F_1h"] if lab == "10:00" else [])
        IS = [r for r in rows if r["date"] < SPLIT]
        sd = {k: st.pstdev([r[lab]["feat"][k] for r in IS if k in r[lab]["feat"]] or [1]) or 1 for k in keys}
        base = [k for k in keys if not k.endswith("_1h")]

        def comp(r, ks):
            v = [r[lab]["feat"][k] / sd[k] for k in ks if k in r[lab]["feat"]]
            return st.mean(v) if len(v) == len(ks) else None
        feats = {k: (lambda r, k=k: r[lab]["feat"].get(k)) for k in keys}
        feats["綜合"] = lambda r: comp(r, base)
        if lab == "10:00":
            feats["綜合_1h"] = lambda r: comp(r, [k + "_1h" for k in base])
        out = {}
        for name, fn in feats.items():
            per = {}
            thr = None
            for p, R in (("IS", IS), ("OOS", [r for r in rows if r["date"] >= SPLIT])):
                xs = [(fn(r), r[lab]["ret"], r[lab]["dirOpen"]) for r in R]
                xs = [x for x in xs if x[0] is not None]
                if len(xs) < 20:
                    continue
                f, y, do = np.array([x[0] for x in xs]), np.array([x[1] for x in xs]), np.array([x[2] for x in xs])
                if p == "IS":
                    thr = float(np.quantile(np.abs(f), 0.6))
                pick = np.abs(f) > thr
                pnl = (np.sign(f[pick]) * y[pick] - COST).tolist()
                follow = do * y
                per[p] = {"n": len(xs), "corr": float(np.corrcoef(f, y)[0, 1]),
                          "hit": float((np.sign(f) == np.sign(y)).mean() * 100),
                          "rule": {"n": len(pnl), "avg": st.mean(pnl) if pnl else None, "t": _t(pnl),
                                   "win": float(np.mean(np.array(pnl) > 0) * 100) if pnl else None},
                          # 開盤方向和海外同向時，延續（follow > 0）的 AUC
                          "followAUC": _auc(do * f, follow > 0)}
            out[name] = {"thr": thr, **per}
        res[lab] = out
    return res


def label(k: str) -> str:
    base = k.replace("_1h", "")
    return SYMS.get(base, base) + ("（09:00→10:00）" if k.endswith("_1h") else "")


def write_doc(res: dict, rows: list):
    def f2(v, fmt="{:+.2f}"):
        return "—" if v is None else fmt.format(v)
    L = ["# 海外盤中（日經、韓股、小那斯達克）能不能預測台指期日盤", "",
         f"> `scripts/research_tx_overseas.py` 產生・{date.today().isoformat()}・Yahoo 60 分 K（約 2 年）＋台指期 1 分 K・"
         f"{rows[0]['date']}～{rows[-1]['date']}、{len(rows)} 天・樣本內 < {SPLIT} ≤ 樣本外・成本每口來回 {COST:g} 點", "",
         "- 目標：判斷時間 → 13:30 台指點數。規則＝|特徵| 超過樣本內 60 分位才做，順海外方向，扣成本。",
         "- 延續 AUC：開盤方向 × 海外方向，預測「開盤後方向延續到 13:30」；0.5＝猜。", ""]
    for lab, out in res.items():
        L += [f"## 判斷時間 {lab}", "",
              "| 特徵 | 樣本內相關／方向命中 | 樣本外相關／方向命中 | 規則 樣本內（筆、每筆點、t） | 規則 樣本外（筆、每筆點、t、勝率） | 延續 AUC 內／外 |",
              "|---|---|---|---|---|---|"]
        for k, v in out.items():
            a, b = v.get("IS") or {}, v.get("OOS") or {}
            ra, rb = a.get("rule") or {}, b.get("rule") or {}
            L.append(f"| {label(k)} | {f2(a.get('corr'))}／{f2(a.get('hit'), '{:.0f}%')} | {f2(b.get('corr'))}／{f2(b.get('hit'), '{:.0f}%')} | "
                     f"{ra.get('n', '—')}、{f2(ra.get('avg'), '{:+.1f}')}、{f2(ra.get('t'))} | "
                     f"{rb.get('n', '—')}、{f2(rb.get('avg'), '{:+.1f}')}、{f2(rb.get('t'))}、{f2(rb.get('win'), '{:.0f}%')} | "
                     f"{f2(a.get('followAUC'), '{:.2f}')}／{f2(b.get('followAUC'), '{:.2f}')} |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")


def main():
    raw = load_raw("--no-fetch" not in sys.argv)
    if not all(raw.values()):
        print("海外資料不完整，停止", {s: len(v) for s, v in raw.items()})
        return
    rows = build_rows(raw, tx_days())
    rows = [r for r in rows if r["date"] >= datetime.fromtimestamp(raw["^N225"][0][0], timezone.utc).date().isoformat()]
    print("台指與海外重疊", len(rows), "天", rows[0]["date"] if rows else None, rows[-1]["date"] if rows else None, flush=True)
    if len(rows) < 100:
        print("天數太少，停止")
        return
    res = evaluate(rows)
    OUT.write_text(json.dumps({"asOf": date.today().isoformat(), "split": SPLIT, "days": len(rows), "res": res,
                               "rows": rows}, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
    write_doc(res, rows)
    print(DOC.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
