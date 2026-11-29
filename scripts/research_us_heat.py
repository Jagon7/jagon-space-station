#!/usr/bin/env python3
"""
驗證：美股族群熱度（build_us_heat 的 z 值）能不能預告台股對應族群隔天的表現
資料：data/intel/us_themes.json（約 2 年）、data/research/yahoo_adj（台股還原日線）、config/us_themes.json、MoneyDJ 族群
對每個美股交易日 d、每個主題：台股「d 之後第一個交易日」對應族群成員（近 20 日均成交 ≥ 1 億）的等權：
  跳空（開盤 ÷ 昨收）、開→收、昨收→收
依 z 分組（≤ −1.5、−1.5～−0.5、−0.5～0.5、0.5～1.5、≥ 1.5）；另看「跳空之後還會不會續強」（開→收）
輸出 data/research/us_heat.json；用法：python scripts/research_us_heat.py
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_us_heat as bh  # noqa: E402
import theme_groups as tg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))


def main():
    cfg = json.loads((ROOT / "config" / "us_themes.json").read_text(encoding="utf-8"))
    us = json.loads((DATA / "intel" / "us_themes.json").read_text(encoding="utf-8"))
    G = tg.groups()
    need = {c for th in cfg["themes"] for g in th["tw"] for c in G.get(g, [])}
    tw = {}
    for c in need:
        f = DATA / "research" / "yahoo_adj" / f"{c}.json"
        if f.exists():
            rows = [r for r in json.loads(f.read_text(encoding="utf-8"))["d"] if all(r[1:5])]
            tw[c] = rows
    tdays = sorted({r[0] for rows in tw.values() for r in rows})
    idx = {c: {r[0]: k for k, r in enumerate(rows)} for c, rows in tw.items()}
    buckets = [(-99, -1.5), (-1.5, -0.5), (-0.5, 0.5), (0.5, 1.5), (1.5, 99)]
    res = defaultdict(lambda: defaultdict(list))
    for th in cfg["themes"]:
        if not th["tw"]:
            continue
        s = bh.theme_series(us, th["tickers"])
        ds = sorted(s)
        mem = sorted({c for g in th["tw"] for c in G.get(g, []) if c in tw})
        for k in range(60, len(ds)):
            d = ds[k]
            hist = [s[x][0] for x in ds[k - 60:k]]
            sd = st.pstdev(hist)
            if not sd:
                continue
            z = s[d][0] / sd
            nxt = next((x for x in tdays if x > d), None)
            if not nxt:
                continue
            gaps, o2c, c2c = [], [], []
            for c in mem:
                i = idx[c].get(nxt)
                if i is None or i < 20:
                    continue
                rows = tw[c]
                if sum(r[4] * r[5] for r in rows[i - 20:i]) / 20 < 1e8:
                    continue
                pc = rows[i - 1][4]
                o, cl = rows[i][1], rows[i][4]
                if abs(cl / pc - 1) > 0.105:
                    continue
                gaps.append((o / pc - 1) * 100)
                o2c.append((cl / o - 1) * 100)
                c2c.append((cl / pc - 1) * 100)
            if len(gaps) < 2:
                continue
            b = next(j for j, (a, bb) in enumerate(buckets) if a <= z < bb)
            res["all"][b].append((st.mean(gaps), st.mean(o2c), st.mean(c2c)))
            res[th["id"]][b].append((st.mean(gaps), st.mean(o2c), st.mean(c2c)))
    out = {}
    print("美股主題 z 值 → 台股對應族群隔天（等權，%）：跳空／開→收／昨收→收（筆數）")
    for key, bs in res.items():
        row = {}
        for b, xs in sorted(bs.items()):
            lab = f"{buckets[b][0]}～{buckets[b][1]}"
            row[lab] = [round(st.mean(x[0] for x in xs), 2), round(st.mean(x[1] for x in xs), 2), round(st.mean(x[2] for x in xs), 2), len(xs)]
        out[key] = row
        if key == "all" or any(abs(v[2]) >= 1 for v in row.values()):
            print(f"  {key}：" + "｜".join(f"z {k} {v[0]:+.2f}/{v[1]:+.2f}/{v[2]:+.2f}（{v[3]}）" for k, v in row.items()))
    (DATA / "research" / "us_heat.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
