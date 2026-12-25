#!/usr/bin/env python3
"""當沖第二輪多重檢定：第一輪全部規則＋第二輪 63 條一起做 Romano-Wolf（本機可跑）→ data/research/dt50/second/is_mt.json"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_mt as M  # noqa: E402

A = M.D
B = A / "second"


def load(p, q):
    s, d = json.loads(p.read_text(encoding="utf-8")), json.loads(gzip.decompress(q.read_bytes()))
    return s, d


def main():
    S, D = {}, {}
    for p, q in ((A / "is_scan.json", A / "is_daily.json.gz"), (A / "is_m1.json", A / "is_m1_daily.json.gz"), (B / "is_scan.json", B / "is_daily.json.gz"),
                 (B / "is_tx.json", B / "is_tx_daily.json.gz"), (B / "is_c.json", B / "is_c_daily.json.gz")):
        s, d = load(p, q)
        S.update({k: v for k, v in s.items() if k != "base"})
        D.update({k: v for k, v in d.items() if k != "base"})
    ok = {k: v for k, v in D.items() if S[k].get("n", 0) >= 20 and "net" in S[k]}
    r = M.rw(ok, {k: (S[k]["from"], S[k]["to"]) for k in ok})
    new = [k for k in S if k[0] == "B" and k[1] in "ATC"]
    out = {k: {**S[k], **({"t": r[k][0], "p": r[k][1], "p_adj": r[k][2]} if k in r else {})} for k in new}
    (B / "is_mt.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("一起檢定", len(ok), "條；第二輪", len(new))
    for k in sorted(new, key=lambda x: -out[x].get("t", -99)):
        v = out[k]
        if "net" in v:
            print(f"{k:5s} n {v['n']:5d} 淨 {v['net']:+.3f}% 夏普 {v['sharpe']:+.2f} t {v['t']:+.2f} 校正p {v['p_adj']:.3f} 超額 {v['excess']:+.3f}（t {v['t_ex']:+.1f}）", "✔" if v["p_adj"] <= .05 and v["t_ex"] >= 2 else "")


if __name__ == "__main__":
    main()
