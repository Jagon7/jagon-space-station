"""
投信買賣盤拆解（2026-12-16 使用者要求）：某天投信個股買賣超（證交所 T86／櫃買，data/insti）
扣掉當天有公布持股的主動式、被動式 ETF 的持股增減（data/etf/holdings），剩下的算「其他投信資金」。

  投信合計 = 主動式 ETF + 被動式 ETF + 其他
  其他 = 一般共同基金、全權委託、閉鎖型基金，以及沒追蹤或當天還沒公布持股的 ETF（拆不出來，只能合在一起）

對齊方式：ETF 持股快照日期 D 對 D 當天的 T86（2026-12 抽 12 天驗證，同一天的相關係數大多 0.9 以上，隔一天明顯較低）。
注意：ETF 持股增減也會包含配股、減資等非交易變動；張數單位＝張（1000 股）；金額用當天收盤價估。
推播讀 compute() 的結果（notify.py --trust-flow-alert）。
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def compute(data_dir: Path, day: str | None = None, top: int = 10, min_amt: float = 0.5) -> dict | None:
    """回傳 {date, nEtf, nEtfTotal, lateEtfs, sells, buys, totals}；sells／buys 依投信買賣超金額（億）排序，
    每筆：code, name, close, trust（投信合計張）, active, passive, other（張）, amt（億）, otherAmt（億）, who[[ETF 代號, 名稱, 張]]（依 |張| 排）"""
    insti_dir = data_dir / "insti"
    days = sorted(p.stem for p in insti_dir.glob("20*.json"))
    if not days:
        return None
    day = day or days[-1]
    ins = _load(insti_dir / f"{day}.json", {}) or {}
    q = (_load(data_dir / "daily" / f"{day}.json", {}) or {}).get("q") or {}
    if not ins:
        return None
    etf_chg: dict[str, dict[str, float]] = defaultdict(dict)   # 股票 → {ETF 代號: 張}
    meta, late, n_total = {}, [], 0
    for f in sorted((data_dir / "etf" / "holdings").glob("*.json")):
        d = _load(f, {}) or {}
        snaps = d.get("snapshots") or []
        if not snaps:
            continue
        n_total += 1
        ds = [s["date"] for s in snaps]
        if day not in ds:
            late.append(d.get("code") or f.stem)
            continue
        i = ds.index(day)
        if i == 0:
            late.append(d.get("code") or f.stem)
            continue
        code = d.get("code") or f.stem
        meta[code] = (d.get("name") or code, d.get("kind") or "passive")
        h0 = {r[0]: r[2] or 0 for r in snaps[i - 1]["h"] if " " not in r[0]}
        h1 = {r[0]: r[2] or 0 for r in snaps[i]["h"] if " " not in r[0]}
        for c in set(h0) | set(h1):
            x = (h1.get(c, 0) - h0.get(c, 0)) / 1000
            if abs(x) >= 1:
                etf_chg[c][code] = x
    rows = []
    for c, v in ins.items():
        if c.startswith("_") or not isinstance(v, list) or len(v) < 6 or len(c) != 4 or not c.isdigit():
            continue   # 只看普通股（ETF、權證、特別股不算）
        trust = v[3] or 0
        e = etf_chg.get(c, {})
        act = sum(x for k, x in e.items() if meta[k][1] == "active")
        pas = sum(x for k, x in e.items() if meta[k][1] != "active")
        close = (q.get(c) or [None] * 6)[5]
        if not close:
            continue
        other = trust - act - pas
        amt = trust * 1000 * close / 1e8
        who = sorted(([k, meta[k][0], round(x)] for k, x in e.items()), key=lambda w: -abs(w[2]))
        rows.append({"code": c, "name": v[0], "close": close, "trust": round(trust), "active": round(act), "passive": round(pas),
                     "other": round(other), "amt": round(amt, 2), "otherAmt": round(other * 1000 * close / 1e8, 2), "who": who})
    sells = sorted((r for r in rows if r["amt"] <= -min_amt), key=lambda r: r["amt"])[:top]
    buys = sorted((r for r in rows if r["amt"] >= min_amt), key=lambda r: -r["amt"])[:top]
    tot = lambda k: round(sum(r[k] * 1000 * r["close"] / 1e8 for r in rows), 1)  # noqa: E731
    return {"date": day, "nEtf": len(meta), "nEtfTotal": n_total, "lateEtfs": sorted(late), "sells": sells, "buys": buys,
            "totals": {"trust": tot("trust"), "active": tot("active"), "passive": tot("passive"), "other": tot("other")}}


if __name__ == "__main__":
    import sys
    out = compute(Path(__file__).resolve().parent.parent / "data", sys.argv[1] if len(sys.argv) > 1 else None)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:6000])
