#!/usr/bin/env python3
"""
抄底訊號成立時的「工具建議」（bottom_watch.py 呼叫；研究 scripts/research_dip_instruments.py、scripts/research_bottom_sf.py，2026-12-19 轉交營運）

  價平買權：距到期（第三個星期三）≥ 14 天的最近月份，履約價最接近加權收盤；價外 3%：加權 × 1.03 最近的履約價
            權利金用期交所當天（或最近一個交易日）日行情的收盤價，沒成交用結算價；損益兩平＝履約價＋權利金
  個股期：現有個股期名單（data/strategy/stockfutures.json）裡近 20 日均成交金額前 50 名，取近 60 日對加權 beta 最高 5 檔（同 research_bottom_sf.pick() 的 A 版）
  穩健版：9 檔固定權值股
只產生建議文字、不會下單；回測數字照研究結果（data/research/dip_instruments.json、data/research/bottom_sf.json）原樣寫，不重算
"""
from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
NINE = ["2330", "2454", "2317", "2308", "2382", "2303", "3711", "3008", "2603"]
BT_OPT = ("回測（23 次訊號、抱 20 天，用期交所結算價）：價平買權平均 +70%、中位 +51%、勝率 65%、最差 −100%；"
          "價外 3% 平均 +104%、中位 +2%、勝率 52%。最多虧掉全部權利金")
BT_SF = ("回測：深跌＋美股大漲 30 次，20 天平均 +10.5%（同期加權 +3.0%）、勝率 67%、期間平均最大跌幅 −12.3%；"
         "深跌＋VIX 回落 23 次 +8.3%（加權 +3.5%）。穩健版 9 檔固定權值股 20 天 +6.5～6.9%、勝率 80～81%、最差 −2.9%")
SF_WARN = "個股期保證金約 13.5%，跌 12% 左右就會被追繳，部位放小"


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def third_wed(y: int, m: int) -> date:
    d = date(y, m, 1)
    return d + timedelta(days=(2 - d.weekday()) % 7 + 14)


def _num(x):
    x = str(x).strip().replace(",", "")
    try:
        return float(x) if x not in ("", "-") else None
    except ValueError:
        return None


def txo_day(day: date) -> tuple[str | None, dict]:
    """最近一個交易日（≤ day）的月選日行情：(日期, {到期月份: {履約價: {"C": [開, 高, 低, 收, 量, 結算, …]}}})"""
    try:
        import fetch_txo_hist as F
        out: dict = {}
        F.parse(F.download(day - timedelta(days=7), day, tries=2), out)
        if out:
            d = max(out)
            return d, out[d]
        print(f"期交所選擇權行情：{day - timedelta(days=7)}～{day} 沒有月選資料")
    except Exception as e:  # noqa: BLE001
        print(f"期交所選擇權行情抓不到：{e}")
    for f in sorted((DATA / "research" / "txo_hist").glob("20*.json.gz"), reverse=True)[:2]:   # 退回每週補抓的歷史檔
        try:
            import gzip
            doc = json.loads(gzip.decompress(f.read_bytes()))
        except (OSError, ValueError):
            continue
        ds = [d for d in doc if d <= day.isoformat()]
        if ds:
            return max(ds), doc[max(ds)]
    return None, {}


def options(day: date, s0: float) -> dict | None:
    d, book = txo_day(day)
    if not book:
        return None
    exps = sorted(e for e in book if len(e) == 6 and e.isdigit())
    mon = next((e for e in exps if (third_wed(int(e[:4]), int(e[4:])) - day).days >= 14), None)
    if not mon:
        return None
    ks = sorted((int(k), v) for k, v in book[mon].items() if v.get("C"))
    out = {"asof": d, "month": mon, "expiry": third_wed(int(mon[:4]), int(mon[4:])).isoformat(), "rows": []}
    for lab, target in (("價平", s0), ("價外 3%", s0 * 1.03)):
        k, v = min(ks, key=lambda kv: abs(kv[0] - target))
        c = v["C"]
        px, src = (c[3], "收盤") if c[3] else (c[5], "結算")
        out["rows"].append({"lab": lab, "k": k, "px": px, "src": src, "be": k + px if px else None, "oi": c[6]})
    return out


def stock_futures() -> tuple[list, list]:
    """(beta 最高 5 檔, 9 檔穩健版)；每檔 (代號, 名稱, beta, 20 日均成交億)"""
    codes = set((_load(DATA / "strategy" / "stockfutures.json", {}) or {}).get("codes") or [])
    files = sorted((DATA / "daily").glob("20*.json"))[-61:]
    days = [(_load(f, {}) or {}) for f in files]
    days = [j for j in days if j.get("q") and isinstance(j.get("ix"), list) and j["ix"] and j["ix"][0]]
    if len(days) < 40:
        return [], []
    tw = [j["ix"][0] for j in days]
    rt = [math.log(tw[i] / tw[i - 1]) for i in range(1, len(tw))]
    mt = st.mean(rt)
    vt = sum((x - mt) ** 2 for x in rt) / (len(rt) - 1)
    rows = []
    for c in codes:
        if not (len(c) == 4 and c.isdigit() and c[0] != "0"):
            continue
        rs, vals, ok = [], [], True
        for i, j in enumerate(days):
            v = j["q"].get(c)
            if not v or not v[5]:
                ok = False
                break
            if i:
                prev = v[5] - (v[6] or 0)
                rs.append(math.log(v[5] / prev) if prev > 0 else 0.0)
            vals.append(v[8] or 0)
        if not ok or len(rs) != len(rt):
            continue
        ms = st.mean(rs)
        beta = sum((a - ms) * (b - mt) for a, b in zip(rs, rt)) / (len(rt) - 1) / vt if vt else 0
        rows.append((c, days[-1]["q"][c][0], round(beta, 2), round(st.mean(vals[-20:]) / 1e8, 1)))
    top50 = sorted(rows, key=lambda x: -x[3])[:50]
    hi = sorted(top50, key=lambda x: -x[2])[:5]
    q = days[-1]["q"]
    nine = [(c, (q.get(c) or [c])[0], next((r[2] for r in rows if r[0] == c), None), next((r[3] for r in rows if r[0] == c), None)) for c in NINE]
    return hi, nine


OUT = DATA / "strategy" / "bottom_tools_today.json"


def save(day: date, s0: float, signal: str, o, hi, nine, intraday: bool):
    """網站用：當天的工具建議 → data/strategy/bottom_tools_today.json（每次算就覆蓋）"""
    from datetime import datetime, timezone
    doc = {"updatedAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes"), "date": day.isoformat(),
           "signal": signal, "index": round(s0, 2), "intraday": intraday,
           "options": o, "sfBeta": [{"code": c, "name": nm, "beta": b, "valueYi": v} for c, nm, b, v in hi],
           "sfNine": [{"code": c, "name": nm, "beta": b, "valueYi": v} for c, nm, b, v in nine],
           "backtest": {"options": BT_OPT, "sf": BT_SF, "sfWarn": SF_WARN},
           "note": "抄底訊號成立時的工具建議（scripts/bottom_tools.py）。options.rows：lab 價平／價外 3%、k 履約價、px 權利金（點）、src 收盤或結算、be 損益兩平、oi 未平倉；"
                   "options.asof＝權利金是哪一天的價格。sfBeta＝個股期量大前 50 名裡近 60 日 beta 最高 5 檔；sfNine＝9 檔穩健版。只供參考、不會下單"}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def add_section(m, day: date, s0: float, intraday: bool = False, signal: str = ""):
    """在抄底推播加「工具建議」：價平／價外 3% 買權、個股期；同時存檔給網站"""
    m.section("🧰 工具建議（只供參考，不會下單）")
    try:
        o = options(day, s0)
    except Exception as e:  # noqa: BLE001
        o = None
        print(f"買權建議失敗：{e}")
    if o:
        md = o["asof"][5:].replace("-", "/")
        m.line(f"台指買權 {o['month'][:4]}/{o['month'][4:]} 月（{o['expiry'][5:].replace('-', '/')} 到期，距到期 ≥ 14 天的最近月份）；"
               f"權利金是 {md} 的價格" + ('（盤中請看即時報價）' if intraday else ''), bold=True)
        for r in o["rows"]:
            if r["px"]:
                m.kv(f"{r['lab']}買權 {r['k']:,}", f"權利金 {r['px']:g} 點（一口約 {r['px'] * 50:,.0f} 元，{r['src']}價）・損益兩平 {r['be']:,.0f}")
            else:
                m.kv(f"{r['lab']}買權 {r['k']:,}", "沒有價格（不知道）")
        m.note(BT_OPT)
    else:
        m.line("買權：期交所選擇權行情抓不到，今天沒有權利金資料（不知道）", color="#64748B")
    try:
        hi, nine = stock_futures()
    except Exception as e:  # noqa: BLE001
        hi, nine = [], []
        print(f"個股期建議失敗：{e}")
    if hi:
        m.line("個股期（量大前 50 名裡 beta 最高 5 檔，買進抱 20 天）", bold=True)
        for c, nm, b, v in hi:
            m.stock(nm, c, f"beta {b:.2f}", f"日均 {v:g} 億")
        m.line("穩健版（9 檔固定權值股）：" + "、".join(f"{nm} {c}" for c, nm, _b, _v in nine), color="#0F172A")
        m.note(BT_SF + "。" + SF_WARN)
    else:
        m.line("個股期：資料不足，今天算不出 beta（不知道）", color="#64748B")
    try:
        save(day, s0, signal, o, hi, nine, intraday)
    except Exception as e:  # noqa: BLE001
        print(f"工具建議存檔失敗：{e}")


if __name__ == "__main__":
    from line_flex import Msg
    m = Msg("【測試】抄底工具建議", "")
    tw = (_load(sorted((DATA / "daily").glob("20*.json"))[-1], {}) or {}).get("ix") or [0]
    add_section(m, date.today(), tw[0])
    print(m.text())
