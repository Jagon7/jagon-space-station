#!/usr/bin/env python3
"""
換成「一檔一個主要業務」分類後，族群弱勢、族群點火的優化點重測（2026-12-25；只測，不改上線規則）
  gWeak：research_dt_sop.py 的項目（停損、開高區間、大盤濾網、成本、前幾檔、分段、相關係數、最低漲幅；開盤空口徑）
  theme：research_entry_timing.py 的 10 項（追價、開低買、停損、持有天數、季線濾網、延後進場、成本加倍…；隔天收盤買、到期隔天開盤賣）
輸出 data/research/round7/main_opt.json。用法（Actions study，要 yahoo_adj）：python scripts/research_main_opt.py [gWeak theme]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUT = Path(__file__).resolve().parent.parent / "data" / "research" / "round7" / "main_opt.json"


def gweak() -> dict:
    import research_dt_sop as D
    r = D.run_gweak()
    r.pop("_trades", None)
    return r


def theme() -> dict:
    import research_entry_timing as E
    E.keep_curve = E.save_trades = E.pairs = lambda *a, **k: None   # 不覆蓋 entry_timing 的報告檔
    ev = E.theme_events()
    E.study("theme", lambda e, x, H, seed=None, **k: E.theme_mk(ev, e, x, H, seed, **k),
            lambda o, cost_mult=1.0, stop=None, keep=None: E.unit(o, 41, cost_mult, stop), 120, None, {}, rnd=1, by="month")
    return E.RES["theme"]


def main():
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for k in sys.argv[1:] or ["gWeak", "theme"]:
        res[k] = {"gWeak": gweak, "theme": theme}[k]()
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        print(k, "完成", flush=True)


if __name__ == "__main__":
    main()
