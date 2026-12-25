#!/usr/bin/env python3
"""
族群換成「每檔只歸一個主要業務」（config/main_business.json）會怎樣（2026-12-25 使用者要求檢查分類）
  preview：用新分類算首頁族群五檔的今天名單 → data/research/trade_picks/main_preview.json（和 data/strategy/main_groups.json 同格式）
  gWeak／theme：上線策略「族群最弱勢」「族群點火」只換族群成員，其他規則、成本、切點照 research_live_sop.py → data/research/round7/main_groups.json
  結果給使用者看後，2026-12-25 使用者先選兩個都換，看到 09:20 口徑後把族群弱勢換回舊分類。用法（Actions study，要 yahoo_adj）：python scripts/research_main_groups.py preview gWeak theme
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import theme_groups as tg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
_main = tg.main_groups


def preview():
    import build_theme_ignite as b
    doc = b.compute(DATA)
    out = {"updatedAt": doc["updatedAt"], "asof": doc["asof"], "groups": doc["groups"]}
    (DATA / "research" / "trade_picks" / "main_preview.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("PREVIEW", doc["asof"], [(g["group"], g["n"], g["gap"]) for g in doc["groups"][:12]])


def compare(names):
    import research_live_sop as L
    import research_scorecard as SC
    KEYS = ("sharpe", "cagr", "perYearPct", "mdd", "mddDays")
    fp = DATA / "research" / "round7" / "main_groups.json"
    res = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    from bt import run_pipeline
    for name in names:
        spec, run, _ = L.JOBS[name]
        r = {}
        for lab, fn in (("現在的分類", lambda: tg.groups(filter_only=True)), ("一檔一個主要業務", _main)):   # 「現在的分類」＝2026-12-25 換之前
            tg.main_groups = tg.weak_groups = fn   # research_scorecard：theme_trades 讀 main_groups、sig_gweak 讀 weak_groups
            L._SIG.clear()
            L._SW.clear()          # 不清會拿到前一種分類的交易（第一次跑族群點火兩邊一模一樣就是這樣）
            out = run_pipeline(spec, run, n_random=2, walk_forward=False)
            s = out["steps"]
            f = s["full"]
            t = f.get("trades") or {}
            r[lab] = {**{k: f.get(k) for k in KEYS}, "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (s.get("is") or {}).get("sharpe"), "oos": (s.get("oos") or {}).get("sharpe"), "verdict": out["gate"]["verdict"]}
            if name == "gWeak":
                r[lab]["sig"] = {(d, c) for d, c, *_ in L._sigs(name, spec.params)[0] if d >= "2024"}
            print(name, lab, {k: v for k, v in r[lab].items() if k != "sig"}, flush=True)
        if name == "gWeak":
            a, b = (x.pop("sig") for x in r.values())
            r["2024起訊號"] = {"現在": len(a), "新": len(b), "相同": len(a & b)}
            print(r["2024起訊號"])
        res[name] = r
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    assert SC


def delay0920():
    """上線口徑（09:20 進場，有 1 分 K 的用 1 分 K）新舊分類同一份資料比；without1m＝2020-03 起缺 1 分 K、退回開盤價的筆數"""
    import research_scorecard as SC
    fp = DATA / "research" / "round7" / "main_groups.json"
    res = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    r, P = {}, SC.params()
    for lab, fn in (("現在的分類", lambda: tg.groups(filter_only=True)), ("一檔一個主要業務", _main)):
        tg.weak_groups = fn
        x = SC.daytrade_report_delay(SC.sig_gweak(P), "空族群弱勢（09:20 空）", 20)
        late = sum(1 for _, c, i, lo, hi in SC.sig_gweak(P) if i + 1 < len(SC.px()[c]) and SC.px()[c][i + 1][0] >= "2020-03" and SC.short(SC.px()[c], i, lo, hi) is not None)
        r[lab] = {k: x[k] for k in ("sharpe", "perYearPct", "mdd", "mddDays", "stopRate", "entry", "yearly", "parts")} | {
            "n": x["trades"]["n"], "avg": x["trades"]["avg"], "win": x["trades"]["win"], "since2020": late,
            "without1m": late - x["entry"]["with1m"] - x["entry"]["skippedRan"]}
        print("0920", lab, {k: v for k, v in r[lab].items() if k not in ("yearly", "parts")}, flush=True)
    res["gWeak0920"] = r
    fp.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    a = sys.argv[1:] or ["preview", "gWeak", "theme"]
    if "0920" in a:
        delay0920()
    if "preview" in a:
        preview()
    compare([x for x in a if x in ("gWeak", "theme")])
