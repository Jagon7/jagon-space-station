#!/usr/bin/env python3
"""當沖第二輪：過樣本內之後的步驟，沿用第一輪 research_dt50_final.py 的程式，只換登記表和輸出資料夾（研究用、只算不下單）
  overlap／need／oos／mkt 代號…  Actions    m1 本機    sop 代號… Actions    combo、figs 本機"""
from __future__ import annotations

import sys
from pathlib import Path

ARGV = sys.argv[1:]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_final as F  # noqa: E402

ROOT = F.ROOT
OUTD = ROOT / "data" / "research" / "dt50" / "second"
F.OUTD = OUTD
F.TH_GRID.update({"BA7": [-.1, -.2, -.3], "BA10": [.02, .03, .05], "BA11": [.7, .8, .9], "BA15": [.08, .10, .12], "BA23": [.05, .10, .15], "BA24": [5, 10, 20], "BA27": [.75, 1, 1.25], "BA29": [.15, .2, .3]})
OLD7 = ("H1+", "R2+", "S3", "V3+", "X7+", "V1+", "H8+")
F.OVERVIEW = "dt50b_overview.png"
F.sid = lambda k: "dt50b_" + k[1:].lower()


def heavy():
    """要日線的步驟才載入第二輪登記表（會載入整份日線）"""
    import research_dt50b as W
    F.Q, F.I = W.Q, W.I
    return W


def spec(k, _f=F.spec):
    x = _f(k)
    x.script, x.notes = "scripts/research_dt50b_final.py sop", ["第二輪 63 個想法，連第一輪一共 174 條規則一起做多重檢定；過關標準見 docs/research/dt50/second/gate.md"]
    return x


F.spec = spec


def overlap(only):
    import json
    W = heavy()
    Q = W.Q
    Q.setup()
    d, S = Q.G["days"], {}
    for k in [*only, *[x for x in OLD7 if x in W.I.IDEAS]]:
        S[k] = {(t, j) for t, j, _ in Q.picks(k)[0] if Q.START <= d[t] <= Q.IS_END}
    out = {a: {b: round(100 * len(S[a] & S[b]) / max(1, len(S[a])), 1) for b in S if b != a} for a in only}
    for a, x in out.items():
        print(a, len(S[a]), x, flush=True)
    (OUTD / "is_overlap.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    c, *a = ARGV
    if c == "overlap":
        overlap(a)
    elif c in ("m1", "combo"):
        getattr(F, c)(a)
    else:
        heavy()
        getattr(F, c)(a)
