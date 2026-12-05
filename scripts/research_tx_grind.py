#!/usr/bin/env python3
"""
台指期「緩步趨勢」偵測（12/1 型：慢慢爬 2 小時漲 1,380 點，但任何 15 分鐘都不到 0.3 ATR，急拉急殺偵測器抓不到）

訊號（第 m 分鐘收盤，09:00～12:30）：過去 N 分鐘
  效率 ER＝|收盤淨變動| ÷ Σ|每分鐘收盤變動| ≥ e（走得順、很少回頭）
  淨變動 ≥ k × ATR20（朝同一方向）
  這根創最近 L 分鐘新高（做多）／新低（做空）
→ 下一分鐘開盤進場；出場／加碼／反手同 research_tx_momo.sim（移動停損 s ATR、每 a ATR 加碼最多 3 口、反向訊號反手、13:30 平倉）
比較：只用急拉急殺（現行 LIVE）／只用緩步／兩種訊號合併（同一分鐘衝突以急拉急殺為準）
分段：2020-22／2023-24／2025+；輸出 data/research/tx_grind.json；用法：python scripts/research_tx_grind.py
"""
from __future__ import annotations

import itertools
import json
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_momo as M  # noqa: E402

START, LAST_ENTRY = 15, 225


def grind_sigs(bars: dict, atr: float, N: int, e: float, k: float, L: int, upto: int = 999) -> dict:
    ms = [m for m in sorted(bars) if m <= min(upto, LAST_ENTRY)]
    c = {m: bars[m][3] for m in ms}
    out = {}
    for i, m in enumerate(ms):
        if m < START or i < N:
            continue
        seg = ms[i - N:i + 1]
        net = c[m] - c[seg[0]]
        path = sum(abs(c[seg[j]] - c[seg[j - 1]]) for j in range(1, len(seg)))
        if not path or abs(net) < k * atr or abs(net) / path < e:
            continue
        prior = ms[max(0, i - L):i]
        if not prior:
            continue
        if net > 0 and bars[m][1] > max(bars[x][1] for x in prior):
            out[m] = 1
        elif net < 0 and bars[m][2] < min(bars[x][2] for x in prior):
            out[m] = -1
    return out


def _run(args):
    mode, G = args
    P = M.LIVE
    per = {}
    for d in M.DATES:
        b, atr = M.DAY[d], M.ATR[d]
        sig = {}
        if mode in ("grind", "both"):
            sig.update(grind_sigs(b, atr, G["N"], G["e"], G["k"], G["L"]))
        if mode in ("burst", "both"):
            sig.update(M.sigs(b, atr, P["start"], P["W"], P["k"], P["L"]))
        ev = M.sim(b, atr, P, sig=sig)
        per.setdefault(M.part_of(d), []).append((sum(x["pts"] for x in ev if x["kind"] == "exit"), sum(x["kind"] == "exit" for x in ev)))
    out = {p: {"perDay": round(sum(a for a, _ in v) / len(v), 1), "trades": round(sum(n for _, n in v) / len(v), 2)} for p, v in sorted(per.items())}
    return mode, G, out


def main():
    M._init()
    grid = [dict(zip(("N", "e", "k", "L"), x)) for x in itertools.product((45, 60, 90), (0.25, 0.35, 0.45), (0.2, 0.3, 0.4), (30, 60))]
    jobs = [("burst", {})] + [("grind", g) for g in grid] + [("both", g) for g in grid]
    with Pool(4, initializer=M._init) as pool:
        res = pool.map(_run, jobs)
    base = res[0][2]
    fmt = lambda o: "｜".join(f"{p} {v['perDay']:+.1f}點/天（{v['trades']}筆）" for p, v in o.items())  # noqa: E731
    print("現行（只用急拉急殺）：" + fmt(base))
    for mode in ("grind", "both"):
        rs = [r for r in res if r[0] == mode]
        ok = [r for r in rs if all(v["perDay"] > 0 for v in r[2].values())]
        better = [r for r in rs if all(r[2][p]["perDay"] > base[p]["perDay"] for p in base)]
        print(f"■ {'只用緩步' if mode == 'grind' else '急拉急殺＋緩步'}：三段都賺 {len(ok)}/{len(rs)}、三段都比現行好 {len(better)}/{len(rs)}")
        for _, G, o in sorted(rs, key=lambda r: -min(v["perDay"] for v in r[2].values()))[:8]:
            print(f"  N{G['N']} 效率≥{G['e']} 淨≥{G['k']}ATR L{G['L']}：" + fmt(o))
    (M.DATA / "research" / "tx_grind.json").write_text(json.dumps([{"mode": m, **g, "parts": o} for m, g, o in res], ensure_ascii=False), encoding="utf-8")
    # 12/1 重播：最好的「兩種合併」設定
    best = max((r for r in res if r[0] == "both"), key=lambda r: min(v["perDay"] for v in r[2].values()))
    G = best[1]
    for d in ("2026-12-01", "2026-11-03"):
        if d in M.DAY and d in M.ATR:
            b, atr = M.DAY[d], M.ATR[d]
            sig = {**grind_sigs(b, atr, G["N"], G["e"], G["k"], G["L"]), **M.sigs(b, atr, M.LIVE["start"], M.LIVE["W"], M.LIVE["k"], M.LIVE["L"])}
            ev = M.sim(b, atr, M.LIVE, sig=sig)
            hm = lambda m: f"{(8 * 60 + 45 + m) // 60:02d}:{(8 * 60 + 45 + m) % 60:02d}"  # noqa: E731
            print(f"■ {d} 重播（{G}）：" + "；".join(f"{hm(x['m'])} {x['kind']}{'多' if x['dir'] > 0 else '空'} {x['px']:.0f}" + (f" {x['why']} {x['pts']:+.0f}" if x['kind'] == 'exit' else '') for x in ev if x["kind"] != "add")
                  + f"（加碼 {sum(x['kind'] == 'add' for x in ev)} 次）")


if __name__ == "__main__":
    main()
