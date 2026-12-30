#!/usr/bin/env python3
"""把各策略研究程式的逐筆結果匯出（只跑原參數，不改規則），給因子測試用：python scripts/research_factrades.py <名稱…>
輸出 data/research/round7/tr_<名稱>.json（暫存，不進 main）"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUT = Path(__file__).resolve().parent.parent / "data" / "research" / "round7"
MOD = {"nh_lowdt": "research_nh_lowdt", "momo": "research_momo_sop", "buyback": "research_sw_buyback", "luunlock": "research_sw_luunlock",
       "luchase": "research_sw_luchase_near", "exday": "research_dt_exday", "panic": "research_dt_panic"}


def get(name):
    if name in MOD:
        m = __import__(MOD[name])
        return m.run(m.SPEC.params)
    import research_live_sop as S
    spec, run, _ = S.JOBS[name]
    return run(spec.params)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for n in sys.argv[1:]:
        r, legs = get(n), None
        if n in ("exdiv", "theme", "newHigh", "bottom"):   # 每筆的逐日損益路徑（算回撤、夏普用）
            import research_live_sop as S
            legs = [{k: v for k, v in x.items() if not callable(v)} for x in S._legs(n)[0]]
        (OUT / f"tr_{n}.json").write_text(json.dumps({"trades": r.trades, "rets": r.rets(), "capital": r.capital, "legs": legs}, ensure_ascii=False, default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
        print(n, len(r.trades), "筆")
