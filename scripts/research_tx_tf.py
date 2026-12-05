#!/usr/bin/env python3
"""台指期順勢狀態機：1／3／5 分 K 參數網格比較（同樣用 30 分鐘等長視窗）；用法：python scripts/research_tx_tf.py"""
import itertools, json, statistics as st, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from multiprocessing import Pool
import research_tx_momo as M
GRID = {1: ((9, 15, 21, 30), (21, 30, 45)), 3: ((3, 5, 7, 10), (7, 10, 15)), 5: ((2, 3, 4, 6), (4, 6, 9))}
if __name__ == "__main__":
    M._init()
    keys = [(s, W, k, L, tf) for tf, (Ws, Ls) in GRID.items() for s, W, k, L in itertools.product((15, 30), Ws, (0.3, 0.4, 0.5, 0.6), Ls)]
    with Pool(4, initializer=M._init) as p:
        cache = dict(p.map(M._sig_cache, keys))
        r = p.map(M._run, [({**M.LIVE, "start": s, "W": W, "k": k, "L": L, "tf": tf}, cache[(s, W, k, L, tf)]) for s, W, k, L, tf in keys])
    json.dump(r, open(M.DATA / "research" / "tx_tf.json", "w"))
    for tf in (1, 3, 5):
        rs = [x for x in r if x["tf"] == tf]
        ok = [x for x in rs if all(v["perDay"] > 0 for v in x["parts"].values())]
        avg = {p: st.mean(x["parts"][p]["perDay"] for x in rs) for p in ("2020-22", "2023-24", "2025+")}
        med = {p: st.median(x["parts"][p]["perDay"] for x in rs) for p in ("2020-22", "2023-24", "2025+")}
        print(f"■ {tf} 分 K：三段都賺 {len(ok)}/{len(rs)}；全部參數平均 " + "／".join(f"{v:+.1f}" for v in avg.values()) + "；中位數 " + "／".join(f"{v:+.1f}" for v in med.values()))
        for x in sorted(ok, key=lambda x: -min(v["perDay"] for v in x["parts"].values()))[:5]:
            print(f"   起{x['start']} W{x['W']}根({x['W'] * tf}分) k{x['k']} L{x['L']}根({x['L'] * tf}分)：" + "｜".join(f"{p} {v['perDay']:+.1f}（{v['trades']}筆）" for p, v in x["parts"].items()))
