#!/usr/bin/env python3
"""
三個當沖空「新進場規則 vs 舊版」每日並排紙上紀錄（2026-12-27 使用者：三個都換、舊版照樣記錄；只記錄，不下單）
  漲停隔日黑K：新 09:01、舊 09:05（同一批股票）
  隔夜強日內弱：新 09:01＋進場分數（盤中 dtentry_fills.json 定案的）、舊 09:05（dt50_paper.json 照舊記的）
  85g         ：新 09:05＋進場分數、最多 7 檔；舊 09:05、早上名單前 8 檔（dt_morning.json 的 g85）
  被分數擋掉的（cut）也算損益，看分數有沒有用
進場價＝那一分鐘 1 分 K 的開盤；停損昨收 +7.5%；扣成本 0.23%＋滑價 0.10%（和 dt50_paper 同一套 replay）；live＝盤中程式實際看到的成交價
用法（dt50-paper.yml 23:10）：need 清單檔（併進去）｜run 1分K資料夾
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_live as R  # noqa: E402

ST = R.DATA / "strategy"
OUT = ST / "dtentry_paper.json"
KEYS = {"luLock": ("漲停隔日黑K", 1, 5), "H1": ("隔夜強日內弱", 1, 5), "g85New": ("85g", 5, 5)}   # 名稱、新版第幾分、舊版第幾分
_j = R.V._json


def today_lists() -> tuple[str | None, dict]:
    """→ (日期, {k: {"new": [代號], "cut": [代號], "old": [代號]或 None（H1 看 dt50_paper）}})"""
    f, mo = _j(ST / "dtentry_fills.json", {}), _j(ST / "dt_morning.json", {})
    d, s, out = f.get("date"), f.get("strats") or {}, {}
    for k in KEYS:
        rows = s.get(k) or {}
        new = [c for c, r in rows.items() if r.get("picked")]
        out[k] = {"new": new, "cut": [c for c, r in rows.items() if str(r.get("skip") or "").startswith("進場分數")], "ran": k in s}
        out[k]["old"] = new if k == "luLock" else None if k == "H1" else [x["code"] for x in mo.get("g85") or []] if mo.get("date") == d else []
    return d, out


def need(p: Path):
    d, L = today_lists()
    M = R.load()
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    if d in M["days"]:
        t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
        cs = {c for v in L.values() for x in (v["new"], v["cut"], v["old"] or []) for c in x if c in ci} - {x[1] for x in old if x[0] == d}
        old += [[d, c, round(float(M["C"][t - 1, ci[c]]), 4)] for c in sorted(cs) if np.isfinite(M["C"][t - 1, ci[c]])]
        p.write_text(json.dumps(old), encoding="utf-8")
        print(f"新舊版並排：{d} 多抓 {len(cs)} 個股票日")
    else:
        print(f"新舊版並排：盤中紀錄是 {d} 的，收盤行情沒有那一天")


def stat(r: list) -> dict:
    x = [a["ret"] for a in r]
    return {"n": len(x), "avg": round(float(np.mean(x)), 3) if x else None, "win": round(float(np.mean([v > 0 for v in x])) * 100, 1) if x else None}


def run(bd: Path):
    doc = _j(OUT, {}) or {}
    days = doc.setdefault("days", {})
    d, L = today_lists()
    M, B = R.load(), R.V.bars_dir(bd)
    if d in M["days"]:
        t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
        fills, mo = _j(ST / "dtentry_fills.json", {})["strats"], {x["code"]: x for x in _j(ST / "dt_morning.json", {}).get("g85") or []}
        rec = {"missing": []}

        def one(k, c, m):
            j = ci.get(c)
            r = None if j is None else R.replay(M, t, j, B.get(f"{d}|{c}"), entry=m)
            if r is None:
                rec["missing"].append(f"{c} 1 分 K")
                return None
            if "skip" in r:
                return None
            f = (fills.get(k) or {}).get(c) or {}
            return {"code": c, "name": M["names"].get(c, ""), "score": f.get("score"), "live": f.get("entry"), **{x: r[x] for x in ("at", "px", "outPx", "why", "ret", "stop")}}
        for k, (_, mn, mo_) in KEYS.items():
            v = L[k]
            go = lambda cs, m: [r for r in (one(k, c, m) for c in cs) if r]  # noqa: E731, B023
            if k == "H1":
                old = [{x: r.get(x) for x in ("code", "name", "at", "px", "outPx", "why", "ret", "stop")} for r in (_j(R.OUT, {}).get("trades") or []) if r["d"] == d and r["k"] == "H1"]
            else:
                cs = v["old"]
                if k == "g85New":
                    cs = [c for c in cs if c in ci and mo[c]["lo"] - 1e-6 <= M["O"][t, ci[c]] <= mo[c]["hi"] + 1e-6]
                old = go(cs, mo_)
            rec[k] = {"ran": v["ran"], "new": go(v["new"], mn), "cut": go(v["cut"], mn), "old": old}
        rec["missing"] = sorted(set(rec["missing"]))
        if d not in days or not rec["missing"] or len(rec["missing"]) <= len(days[d]["missing"]):
            days[d] = rec
    doc["summary"] = {k: {"name": n, **{w: stat([r for x in days.values() for r in x[k][w]]) for w in ("new", "old", "cut")}} for k, (n, _, _) in KEYS.items()}
    doc["note"] = "ret＝每筆淨報酬 %（扣成本 0.23%＋滑價 0.10%）；new 新版、old 舊版、cut 被進場分數擋掉的（沒做）。只記錄、不下單"
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps(doc["summary"], ensure_ascii=False), (days.get(d) or {}).get("missing"))


if __name__ == "__main__":
    {"need": need, "run": run}[sys.argv[1]](Path(sys.argv[2]))
