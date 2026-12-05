#!/usr/bin/env python3
"""
台指期日內「順勢 BO 狀態機」：向上 BO 做多＋順勢加碼 → 反向 BO 全平並反手 → 力道衰退平倉空手（例：2026/12/1）

訊號（第 m 分鐘收盤成立，下一分鐘開盤動作；start～LAST_ENTRY 之間）：
  向上 BO：收盤 − 最近 W 分鐘最低 ≥ k × ATR20，且這根最高價創「最近 L 分鐘」新高（L＝day 表示今天新高）
  向下 BO：鏡像
部位：
  空手＋訊號 → 進場 1 口
  持有＋反向訊號 → 全部平倉並反手（flip=True；False 則只平倉）
  同向持有：每再往有利方向走 a × ATR 加 1 口（最多 maxlots 口，加碼價成交）
  移動停損：最有利價回 s × ATR → 全部平倉（盤中觸價，保守先檢查停損）
  力道衰退：T 分鐘沒有再創有利新價 → 下一根開盤全部平倉（T＝None 不用）
  13:30 全部平倉；成本 3 點／口
同一份 sim() 給回測與即時（tx_scalp_live.py）用：只看到第 upto 分鐘
分段：2020-22（挑參數）／2023-24／2025+；輸出 data/research/tx_momo.json
用法：python scripts/research_tx_momo.py
"""
from __future__ import annotations

import itertools
import json
import os
import statistics as st
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime as rr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
LAST_ENTRY, EXIT = 225, 285   # 12:30、13:30
COST = 3.0
# 上線參數（2026/12 研究）：09:00 起，15 分鐘內走 0.4 ATR 且創 30 分鐘新高／新低 → BO；移動停損 0.6 ATR、每走 0.1 ATR 加碼（最多 3 口）、
# 反向 BO 全平反手、13:30 平倉。2020-22／2023-24／2025+ 每天 +9.4／+7.3／+36.6 點（大台、扣成本），7 年 6 年賺，跟 2:1 相關 0.24；
# k 0.4～0.5、W 15～30 鄰近參數三段也大多賺；「N 分鐘沒創新價就出場」三段都變差，不用
LIVE: dict = {"start": 15, "W": 15, "k": 0.4, "L": 30, "s": 0.6, "a": 0.1, "T": None, "maxlots": 3, "flip": True}


def part_of(d: str) -> str:
    return "2020-22" if d < "2023" else "2023-24" if d < "2025" else "2025+"


def unit_at(atr, m: int) -> float:
    """波動單位：固定數字（ATR20）或每分鐘不同的 {分鐘: 值}（動態，只用到該分鐘為止的資料）"""
    if isinstance(atr, dict):
        return atr.get(m) or atr[max(k for k in atr if k <= m)] if any(k <= m for k in atr) else atr[min(atr)]
    return atr


def sigs(bars: dict, atr, start: int, W: int, k: float, L, upto: int = EXIT) -> dict:
    """{分鐘: +1／−1}：該分鐘收盤成立的 BO 訊號"""
    ms = [m for m in sorted(bars) if m <= min(upto, LAST_ENTRY)]
    out = {}
    hs, ls = [], []
    for i, m in enumerate(ms):
        o, h, lo, c = bars[m][:4]
        if m >= start and hs:
            win = [bars[x] for x in range(m - W + 1, m + 1) if x in bars]
            prior_h = hs if L == "day" else hs[-L:]
            prior_l = ls if L == "day" else ls[-L:]
            A = unit_at(atr, m)
            if c - min(x[2] for x in win) >= k * A and h > max(prior_h):
                out[m] = 1
            elif max(x[1] for x in win) - c >= k * A and lo < min(prior_l):
                out[m] = -1
        hs.append(h)
        ls.append(lo)
    return out


def aggn(bars: dict, n: int, upto: int = EXIT) -> dict:
    """1 分 K → n 分 K（key＝第幾根 n 分 K；只收已完整收完的）"""
    out = {}
    for m in sorted(bars):
        if m > upto:
            break
        k = m // n
        o, h, lo, c, v = bars[m][:5]
        if k not in out:
            out[k] = [o, h, lo, c, v, m]
        else:
            x = out[k]
            x[1], x[2], x[3], x[4], x[5] = max(x[1], h), min(x[2], lo), c, x[4] + v, m
    return {k: x for k, x in out.items() if k * n + n - 1 <= upto}


def agg5(bars: dict, upto: int = EXIT) -> dict:
    return aggn(bars, 5, upto)


def sigs_tf(bars: dict, atr, n: int, start: int, W: int, k: float, L, upto: int = EXIT) -> dict:
    """n 分 K 版本：W、L 是 n 分 K 根數；訊號掛在該 n 分 K 最後一分鐘（下一分鐘開盤動作）"""
    bn = aggn(bars, n, min(upto, LAST_ENTRY + n - 1))
    sn = sigs({kk: v[:5] for kk, v in bn.items()}, atr, start // n, W, k, L, 10 ** 9) if bn else {}
    out = {}
    for kk, d in sn.items():
        m = kk * n + n - 1
        if m <= LAST_ENTRY and m <= upto:
            out[m] = d
    return out


def sigs5(bars: dict, atr, start: int, W: int, k: float, L, upto: int = EXIT) -> dict:
    return sigs_tf(bars, atr, 5, start, W, k, L, upto)


def sim(bars: dict, atr: float, P: dict, upto: int = EXIT, sig: dict | None = None, out: dict | None = None) -> list[dict]:
    """事件 [{kind: entry/add/exit, m, dir, px, lots, why?, pts?, stop?}]；只用到第 upto 分鐘。
    out（即時用）：回填 {"pend": 最後一根收盤決定、下一根開盤要做的動作 (act, dir, m) 或 None, "pos": 目前部位}"""
    if sig is None:
        tf = P.get("tf") or 1
        sig = sigs(bars, atr, P["start"], P["W"], P["k"], P["L"], upto) if tf == 1 else sigs_tf(bars, atr, tf, P["start"], P["W"], P["k"], P["L"], upto)
    stop5 = P.get("stop5", False)   # True：移動停損只看 5 分 K 收盤（盤中刺破不算），收盤破了下一分鐘開盤出
    T, maxlots, flip = P.get("T"), P.get("maxlots", 3), P.get("flip", True)
    s = a = 0.0   # 停損、加碼距離：進場時用訊號那根的波動單位鎖定
    ms = [m for m in sorted(bars) if m <= min(upto, EXIT)]
    last = max(x for x in bars if x <= EXIT) if bars else None
    ev, pos, pend = [], None, None   # pos: {d, lots, best, mbest, stop, nxt}

    def close(m, px, why):
        nonlocal pos
        pts = sum((px - x) * pos["d"] for x in pos["lots"]) - COST * len(pos["lots"])
        ev.append({"kind": "exit", "m": m, "dir": pos["d"], "px": px, "lots": len(pos["lots"]), "why": why, "pts": pts})
        pos = None

    def enter(m, d, px):
        nonlocal pos, s, a
        A = unit_at(atr, m - 1)
        s, a = P["s"] * A, P["a"] * A
        pos = {"d": d, "lots": [px], "best": px, "mbest": m, "stop": px - d * s, "nxt": px + d * a if a else None}
        ev.append({"kind": "entry", "m": m, "dir": d, "px": px, "lots": 1, "stop": pos["stop"]})

    for m in ms:
        o, h, lo, c = bars[m][:4]
        # ① 上一根收盤決定的動作：下一根開盤執行
        if pend is not None:
            act, d = pend
            pend = None
            if act == "stall" and pos is not None:
                close(m, o, "力道衰退")
            elif act == "stop5" and pos is not None:
                close(m, o, "移動停損")
            elif act == "sig":
                if pos is not None and pos["d"] != d:
                    close(m, o, "反向 BO")
                    if flip:
                        enter(m, d, o)
                elif pos is None:
                    enter(m, d, o)
        # ② 盤中：停損 → 加碼 → 更新最有利價
        if pos is not None:
            d = pos["d"]
            adv, bad = (h, lo) if d > 0 else (lo, h)
            if not stop5 and (bad - pos["stop"]) * d <= 0:
                close(m, o if (o - pos["stop"]) * d <= 0 else pos["stop"], "移動停損")
            else:
                while pos["nxt"] is not None and len(pos["lots"]) < maxlots and (adv - pos["nxt"]) * d >= 0:
                    pos["lots"].append(pos["nxt"])
                    ev.append({"kind": "add", "m": m, "dir": d, "px": pos["nxt"], "lots": len(pos["lots"]), "stop": pos["stop"]})
                    pos["nxt"] += d * a
                if (adv - pos["best"]) * d > 0:
                    pos["best"], pos["mbest"] = adv, m
                    ns = adv - d * s
                    if (ns - pos["stop"]) * d > 0:
                        pos["stop"] = ns
        # ③ 收盤：13:30 平倉；否則看訊號／力道衰退（下一根執行）
        if m >= EXIT or (upto >= EXIT and m == last):
            if pos is not None:
                close(m, c, "13:30 平倉")
            break
        if stop5 and pos is not None and m % 5 == 4 and (c - pos["stop"]) * pos["d"] <= 0:
            pend = ("stop5", 0)
        elif m in sig and m <= LAST_ENTRY and (pos is None or pos["d"] != sig[m]):
            pend = ("sig", sig[m])
        elif pos is not None and T and m - pos["mbest"] >= T:
            pend = ("stall", 0)
        if out is not None:
            out["pend"] = (pend[0], pend[1], m) if pend else None
    if out is not None:
        out["pos"] = None if pos is None else {"d": pos["d"], "lots": list(pos["lots"]), "stop": pos["stop"], "nxt": pos["nxt"]}
    return ev


# ---------- 盤中波動（推播參考用，不進策略：研究顯示拿來當門檻會在安靜盤一直被洗）----------
def rv60(bars: dict, upto: int = EXIT) -> dict:
    """{分鐘: 最近 60 分鐘 1 分 K 收盤絕對變動平均}（開盤後不足 60 根就用已有的，至少 10 根）"""
    ms = [m for m in sorted(bars) if m <= upto]
    out, acc, q = {}, 0.0, []
    for j in range(1, len(ms)):
        x = abs(bars[ms[j]][3] - bars[ms[j - 1]][3])
        q.append(x)
        acc += x
        if len(q) > 60:
            acc -= q.pop(0)
        if len(q) >= 10:
            out[ms[j]] = acc / len(q)
    return out


def vol_calib(days: dict, before: str, n: int = 120) -> dict:
    """{分鐘: 過去 n 個交易日「當天日盤振幅 ÷ 該分鐘 rv60」中位數}：把盤中波動換算成全天振幅（已校正早盤本來就比較波動）"""
    ds = [d for d in sorted(days) if d < before and len(days[d]) >= 250][-n:]
    hist = defaultdict(list)
    for d in ds:
        b = days[d]
        rng = max(x[1] for x in b.values()) - min(x[2] for x in b.values())
        for m, v in rv60(b).items():
            if v > 0:
                hist[m].append(rng / v)
    return {m: st.median(v) for m, v in hist.items() if len(v) >= n // 2}


def vol_now(bars: dict, m: int, calib: dict, atr: float) -> tuple[float, float] | None:
    """第 m 分鐘：(預估今天全天振幅, 相對 ATR20 倍數)；資料不夠回傳 None。2020 起 10:00 時預估誤差中位數約 22%（ATR20 約 27%）"""
    r = rv60(bars, m).get(m)
    if not r or m not in calib or not atr:
        return None
    est = calib[m] * r
    return est, est / atr


# ---------- 研究 ----------
DAY, ATR, DATES = {}, {}, []


def _init():
    global DAY, ATR, DATES
    DAY = rr.load_dir(DATA / "futures" / "day")
    ds = sorted(d for d, b in DAY.items() if len(b) >= 250)
    hist = []
    for d in ds:
        b = DAY[d]
        if len(hist) >= 20:
            ATR[d] = st.mean(hist[-20:])
        hist.append(max(x[1] for x in b.values()) - min(x[2] for x in b.values()))
    DATES = [d for d in ds if d in ATR]


def _sig_cache(key):
    start, W, k, L = key[:4]
    tf = key[4] if len(key) > 4 else 1
    if tf == 1:
        return key, {d: sigs(DAY[d], ATR[d], start, W, k, L) for d in DATES}
    return key, {d: sigs_tf(DAY[d], ATR[d], tf, start, W, k, L) for d in DATES}


def _run(args):
    P, sig = args
    per, ntr = defaultdict(list), defaultdict(int)
    for d in DATES:
        ev = sim(DAY[d], ATR[d], P, sig=sig[d])
        ex = [e["pts"] for e in ev if e["kind"] == "exit"]
        per[part_of(d)].append(sum(ex))
        ntr[part_of(d)] += len(ex)
    return {**P, "parts": {p: {"perDay": round(st.mean(v), 2), "trades": round(ntr[p] / len(v), 2), "winDays": round(sum(x > 0 for x in v) / len(v) * 100)}
                           for p, v in sorted(per.items())}}


def fmt(r):
    return "｜".join(f"{p} {v['perDay']:+.1f}點/天（{v['trades']}筆/天 賺日{v['winDays']}%）" for p, v in r["parts"].items())


def main():
    _init()
    print(f"{DATES[0]}～{DATES[-1]}，{len(DATES)} 天")
    keys = list(itertools.product((15, 30, 60, 90), (5, 10, 15), (0.2, 0.25, 0.3, 0.4), ("day", 30, 60)))
    with Pool(4, initializer=_init) as pool:
        cache = dict(pool.map(_sig_cache, keys))
        # 第一階段：訊號參數（出場固定 停損 0.6、加碼 0.1、無衰退、反手）
        base = {"s": 0.6, "a": 0.1, "T": None, "maxlots": 3, "flip": True}
        jobs = [({"start": st_, "W": W, "k": k, "L": L, **base}, cache[(st_, W, k, L)]) for st_, W, k, L in keys]
        r1 = pool.map(_run, jobs)
        r1.sort(key=lambda r: -r["parts"]["2020-22"]["perDay"])
        ok1 = [r for r in r1 if all(v["perDay"] > 0 for v in r["parts"].values())]
        print(f"■ 第一階段（訊號）：三段都賺 {len(ok1)}／{len(r1)}；依三段最小值排序前 15")
        for r in sorted(ok1, key=lambda r: -min(v["perDay"] for v in r["parts"].values()))[:15]:
            print(f"  起{r['start']} W{r['W']} k{r['k']} L{r['L']}：" + fmt(r))
        # 第二階段：出場／加碼／反手（取三段最小值前 6 組訊號）
        top = sorted(ok1 or r1, key=lambda r: -min(v["perDay"] for v in r["parts"].values()))[:6]
        jobs = []
        for r in top:
            for s, a, T, flip in itertools.product((0.4, 0.6, 0.8), (0, 0.1, 0.15), (None, 30, 60), (True, False)):
                P = {"start": r["start"], "W": r["W"], "k": r["k"], "L": r["L"], "s": s, "a": a, "T": T, "maxlots": 3 if a else 1, "flip": flip}
                jobs.append((P, cache[(r["start"], r["W"], r["k"], r["L"])]))
        r2 = pool.map(_run, jobs)
    ok2 = [r for r in r2 if all(v["perDay"] > 0 for v in r["parts"].values())]
    print(f"■ 第二階段（出場）：三段都賺 {len(ok2)}／{len(r2)}；依三段最小值排序前 20")
    for r in sorted(ok2, key=lambda r: -min(v["perDay"] for v in r["parts"].values()))[:20]:
        print(f"  起{r['start']} W{r['W']} k{r['k']} L{r['L']} 停{r['s']} 加{r['a']} 衰退{r['T']} 反手{'是' if r['flip'] else '否'}：" + fmt(r))
    print("■ 單項效果（以第二階段最佳為基準）")
    if ok2:
        b = max(ok2, key=lambda r: min(v["perDay"] for v in r["parts"].values()))
        for key, vals in (("s", (0.4, 0.6, 0.8)), ("a", (0, 0.1, 0.15)), ("T", (None, 30, 60)), ("flip", (True, False))):
            for v in vals:
                r = next((x for x in r2 if all(x[k_] == (v if k_ == key else b[k_]) for k_ in ("start", "W", "k", "L", "s", "a", "T", "flip"))), None)
                if r:
                    print(f"  {key}={v}：" + fmt(r))
    (DATA / "research" / "tx_momo.json").write_text(json.dumps({"stage1": r1, "stage2": r2}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
