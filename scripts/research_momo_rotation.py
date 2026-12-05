#!/usr/bin/env python3
"""
台股動能輪動：買已經在漲、創新高、相對強度最強的股票，短抱賺一段，出現動能更好的就換過去，讓同一筆資金一直滾

想法（使用者附圖，Minervini《超級績效》：買高賣更高、買創新高與正相對強度的股票、永遠找當時最有績效潛力的、
      即使持股還會漲，另一檔更好就換）＋ 之前研究（research_new_high：一年新高突破後短抱 10 天年化約 21%；
      research_big_move：大漲前常見 60 日已漲 10～30%、站上均線）
規則（每天收盤算訊號，隔天開盤成交）：
  股池：普通股、股價 ≥ 10 元、20 日平均成交金額 ≥ LIQ（預設 1 億，資金要能進出）
  資格（動能）：
    nh   收盤創 250 日新高（最近 NHW 天內有創過，預設 5 天）且站上 MA50
    near 收盤離 250 日最高收盤 ≤ 5%、MA50 > MA200（Minervini 趨勢樣板簡化）
  分數（誰最強）：
    rs   相對強度：近 3／6／9／12 個月漲幅加權（2:1:1:1，IBD 式）在全股池的百分位
    r20  近 20 日漲幅
    r60  近 60 日漲幅
    ra   近 60 日漲幅 ÷ 60 日波動（漲得穩）
  持股 N 檔等權；每天檢查：
    出場：收盤跌破 MA（10 日／20 日；0＝不看）、持有滿 H 天、或排名掉出前 K 名（換股：有更強的就換，K＝N×緩衝倍數；0＝不因排名換）
    補進：資格內、分數最高、還沒持有的；隔天開盤漲停（≥ 昨收 +9.5%）買不到 → 換下一檔
  大盤濾網：加權指數 > MA60 才開新倉（另測不加）
  成本：手續費 0.1425% × 2 × 6 折＋證交稅 0.3% ≈ 0.47%（每次換股都扣）
比較：同規則但「資格內隨機挑」（不看分數）＝ 分數本身有沒有用；加權指數、0050 買進持有
三段：2012-18／2019-22／2023+；參數穩健度：三段都贏隨機挑的組數
⚠ 存活者偏差：Yahoo 只有現在還掛牌的股票，下市的（多半是跌爛的）不在裡面 → 做多報酬會偏高；跟「隨機挑」比的超額較可信
結果（2026/12，2012 起）：
  第一輪 864 組：每天依排名換股最差（手續費＋雜訊），均線出場也變差；新高資格明顯好過「離高點 5% 內」；大盤濾網有幫助
  第二輪 486 組：每週檢查一次、掉出前 4N～10N 才換 → 中位年化 +27/+36/+26%，好過不換股（+17/+26/+22%）與每天換（+14/+39/+13%）
  代表組合：新高資格＋20 日漲幅排名＋大盤 > MA60、5 檔、每週掉出前 20 就換、最多抱 20 天：
    年化 +43／+60／+63%（同池隨機挑 +8／+20／+14%），最大回撤 −42／−46／−50%，2020 年 +416% 拉高平均、2022 年 −33%；
    兩次各約 21 個月沒創新高（2018/9→2020/6、2021/8→2023/5）；每筆 +3.1%、勝率 43%（少數大賺撐起來）
資料：data/research/yahoo_adj（fetch_yahoo_adj.py）、data/research/yahoo/_TWII.json、0050.TW.json
輸出 data/research/momo_rotation.json；用法：python scripts/research_momo_rotation.py
"""
from __future__ import annotations

import glob
import itertools
import json
import os
import random
import statistics as st
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
COST = 0.0047
START = "2012-01-01"
PARTS = (("2012-18", "2012", "2019"), ("2019-22", "2019", "2023"), ("2023+", "2023", "2100"))

G: dict = {}


def load(liq: float = 1e8):
    last = sorted(Path(x).stem for x in glob.glob(str(DATA / "daily" / "20*.json")))[-1]
    raw = {}
    for f in glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")):
        j = json.loads(Path(f).read_text(encoding="utf-8"))
        rows = [r for r in j["d"] if r[0] <= last and all(r[1:5]) and r[6]]
        if len(rows) > 300:
            raw[j["code"]] = rows
    days = sorted({r[0] for rows in raw.values() for r in rows if r[0] >= "2010-06-01"})
    di = {d: i for i, d in enumerate(days)}
    codes = sorted(raw)
    T, S = len(days), len(codes)
    O, C, A, V = (np.full((T, S), np.nan) for _ in range(4))
    for s, c in enumerate(codes):
        for d, o, h, lo, cl, v, a in raw[c]:
            if d in di:
                t = di[d]
                k = a / cl
                O[t, s], C[t, s], A[t, s], V[t, s] = o * k, a, cl, cl * (v or 0)
    # 壞價：單日還原漲跌 > 11% → 那天與隔天不能交易、不算分數
    with np.errstate(invalid="ignore", divide="ignore"):
        r1 = C / np.roll(C, 1, axis=0) - 1
    r1[0] = np.nan
    bad = np.abs(r1) > 0.11
    # 乾淨價格：壞價那天的報酬當 0（Yahoo 偶有沒還原的分割、錯價，避免持股淨值憑空跳 ±75%）
    r = np.where(np.isnan(r1) | bad, 0.0, r1)
    first = pd.DataFrame(C).bfill().to_numpy()[0]
    Cc = first * np.cumprod(1 + r, axis=0)
    Cc[np.isnan(C)] = np.nan
    with np.errstate(invalid="ignore", divide="ignore"):
        O = O * Cc / C
    C = Cc
    bad = bad | np.roll(bad, 1, axis=0)
    Cf = pd.DataFrame(C).ffill().to_numpy()      # 停牌時用最後收盤估值
    G.update(days=days, codes=codes, O=O, C=C, Cf=Cf, raw=A, V=V, bad=bad, liq=liq)
    feats()
    return G


def roll_mean(x, n):
    """沿時間的 n 日平均（含今天）；不足 n 天 NaN"""
    return pd.DataFrame(x).rolling(n, min_periods=n).mean().to_numpy()


def roll_max(x, n):
    """前 n 天最高（不含今天）；至少要有 n×0.9 天資料"""
    return pd.DataFrame(x).rolling(n, min_periods=int(n * 0.9)).max().shift(1).to_numpy()


def feats():
    C, V, raw = G["C"], G["V"], G["raw"]
    G["ma10"], G["ma20"], G["ma50"], G["ma200"] = (roll_mean(C, n) for n in (10, 20, 50, 200))
    G["val20"] = roll_mean(V, 20)
    hi250 = roll_max(C, 250)
    G["nh"] = C > hi250
    G["near"] = C >= hi250 * 0.95
    nh = G["nh"]
    recent = np.zeros_like(nh)
    for k in range(5):
        recent |= np.roll(nh, k, axis=0)
    G["nh5"] = recent

    def ret(n):
        out = np.full_like(C, np.nan)
        out[n:] = C[n:] / C[:-n] - 1
        return out
    G["r20"], G["r60"] = ret(20), ret(60)
    r63, r126, r189, r252 = ret(63), ret(126), ret(189), ret(252)
    G["rsraw"] = 2 * r63 + r126 + r189 + r252
    with np.errstate(invalid="ignore", divide="ignore"):
        lr = np.log(C / np.roll(C, 1, axis=0))
    lr[0] = np.nan
    sd = np.sqrt(np.maximum(roll_mean(lr ** 2, 60) - roll_mean(lr, 60) ** 2, 0))
    with np.errstate(invalid="ignore", divide="ignore"):
        G["ra"] = G["r60"] / (sd * np.sqrt(60))
    G["univ"] = (G["val20"] >= G["liq"]) & (raw >= 10) & ~G["bad"]
    tw = json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"]
    twc = {r[0]: r[4] for r in tw if r[4]}
    tws = [twc.get(d) for d in G["days"]]
    last = None
    for i, v in enumerate(tws):
        tws[i] = v if v else last
        last = tws[i]
    tws = np.array(tws, dtype=float)
    G["tw"] = tws
    ma60 = np.full_like(tws, np.nan)
    for i in range(60, len(tws)):
        ma60[i] = tws[i - 59:i + 1].mean()
    G["mkt"] = tws > ma60


def score_of(kind, t):
    if kind == "rs":
        return G["rsraw"][t]
    return G[kind][t]


def ranked(cfg, t, rnd=None):
    """第 t 天收盤後，資格內依分數排序的股票 index（最強在前）；rnd 不是 None → 隨機排序"""
    elig = G["univ"][t] & (G["nh5"][t] & (G["C"][t] > G["ma50"][t]) if cfg["elig"] == "nh" else
                           G["near"][t] & (G["ma50"][t] > G["ma200"][t]))
    idx = np.where(elig)[0]
    if not len(idx):
        return []
    sc = score_of(cfg["score"], t)[idx]
    ok = ~np.isnan(sc)
    idx, sc = idx[ok], sc[ok]
    if rnd is not None:
        idx = idx.copy()
        rnd.shuffle(idx)
        return list(idx)
    return list(idx[np.argsort(-sc)])


def sim(cfg, seed=None):
    """回傳 (每日權益 dict, 交易 list)"""
    days, O, C, Cf = G["days"], G["O"], G["C"], G["Cf"]
    rnd = random.Random(seed) if seed is not None else None
    N, H, K, MA = cfg["N"], cfg["H"], cfg["K"], cfg["ma"]
    chk, stall, trail = cfg.get("chk", 1), cfg.get("stall", False), cfg.get("trail", 0)
    t0 = next(i for i, d in enumerate(days) if d >= START)
    cash, pos = 1.0, {}     # pos: s → [股數(以還原價計), 進場 t, 進場價]
    eq, trades = {}, []
    pend_buy, pend_sell = [], []
    for t in range(t0, len(days)):
        # 1 開盤：先賣後買
        for s in pend_sell:
            if s in pos:
                px = O[t, s] if not np.isnan(O[t, s]) else Cf[t - 1, s]
                sh, t_in, p_in, _ = pos.pop(s)
                cash += sh * px * (1 - COST)
                trades.append((days[t_in], days[t], G["codes"][s], px / p_in * (1 - COST) - 1, t - t_in))
        if pend_buy:
            slots = N - len(pos)
            total = cash + sum(sh * Cf[t - 1, s] for s, (sh, *_) in pos.items())
            for s in pend_buy:
                if slots <= 0:
                    break
                o, pc = O[t, s], C[t - 1, s]
                if np.isnan(o) or np.isnan(pc) or s in pos or o >= pc * 1.095:   # 開盤漲停買不到
                    continue
                amt = min(cash, total / N)
                if amt <= 0:
                    break
                pos[s] = [amt / o, t, o, o]
                cash -= amt
                slots -= 1
        pend_buy, pend_sell = [], []
        # 2 收盤：權益
        eq[days[t]] = cash + sum(sh * Cf[t, s] for s, (sh, *_) in pos.items())
        if t == len(days) - 1:
            break
        # 3 收盤後決定明天
        order = ranked(cfg, t, rnd)
        top = set(order[:K]) if K and rnd is None and (t - t0) % chk == 0 else None   # 隨機版只比「挑股」，不做排名換股
        for s, p in pos.items():
            sh, t_in = p[0], p[1]
            c = C[t, s]
            if np.isnan(c):
                continue
            p[3] = max(p[3], c)
            swap = top is not None and s not in top and (not stall or (t >= 5 and c < C[t - 5, s]))   # stall：還要近 5 天沒漲才換
            out = (H and t - t_in >= H) or (MA and c < G[f"ma{MA}"][t, s]) or swap or (trail and c < p[3] * (1 - trail))
            if out:
                pend_sell.append(s)
        free = N - len(pos) + len(pend_sell)
        if free > 0 and (not cfg["mkt"] or G["mkt"][t]):
            pend_buy = [s for s in order if s not in pos][:free + 5]
    return eq, trades


def stats(eq, trades=None):
    ds = sorted(eq)
    v = np.array([eq[d] for d in ds])
    out = {}
    for name, a, b in PARTS + (("all", "2000", "2100"),):
        ix = [i for i, d in enumerate(ds) if a <= d < b]
        if len(ix) < 20:
            continue
        seg = v[ix[0] - 1 if ix[0] else 0:ix[-1] + 1]
        yrs = len(ix) / 245
        cagr = (seg[-1] / seg[0]) ** (1 / yrs) - 1
        pk = np.maximum.accumulate(seg)
        out[name] = {"cagr": round(cagr * 100, 1), "mdd": round(((seg / pk) - 1).min() * 100, 1)}
    yr = {}
    for y in sorted({d[:4] for d in ds}):
        ix = [i for i, d in enumerate(ds) if d[:4] == y]
        yr[y] = round((v[ix[-1]] / v[ix[0] - 1 if ix[0] else 0] - 1) * 100, 1)
    out["years"] = yr
    if trades is not None:
        out["trades"] = len(trades)
        out["hold"] = round(st.mean(x[4] for x in trades), 1) if trades else 0
        out["win"] = round(sum(x[3] > 0 for x in trades) / len(trades) * 100) if trades else 0
        out["avg"] = round(st.mean(x[3] for x in trades) * 100, 2) if trades else 0
    return out


def bench():
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= START)
    tw = {days[t]: G["tw"][t] / G["tw"][t0 - 1] for t in range(t0, len(days))}
    out = {"TWII（不含息）": stats(tw)}
    try:
        e = json.loads((DATA / "research" / "size_etf.json").read_text(encoding="utf-8"))   # research_size_rotation 的 0050 還原日線快取
        adj = {r[0]: r[2] * (9.272772789001465 / 37.18612289428711 if r[0] < "2014-01-01" else 1) for r in e}   # Yahoo 2014/1/2 前少還原一次分割
        base = next(adj[d] for d in days[t0 - 1::-1] if d in adj)
        out["0050（還原）"] = stats({d: adj[d] / base for d in days[t0:] if d in adj})
    except (OSError, KeyError, StopIteration):
        pass
    return out


def _job(cfg):
    eq, tr = sim(cfg)
    s = stats(eq, tr)
    rnd = [stats(sim(cfg, seed=k)[0]) for k in range(3)]
    s["rand"] = {p: round(st.mean(r[p]["cagr"] for r in rnd), 1) for p, _, _ in PARTS + (("all", 0, 0),) if p in rnd[0]}
    return cfg, s


def main():
    load()
    for k in ("ma10", "ma20", "ma50", "ma200", "val20", "r20", "r60", "rsraw", "ra"):
        G[k] = G[k].astype(np.float32)
    print(f"股池：{len(G['codes'])} 檔、{G['days'][0]}～{G['days'][-1]}；回測 {START} 起；成本每次換股 {COST * 100:.2f}%")
    b = bench()
    for k, v in b.items():
        print(f"  {k}：" + "｜".join(f"{p} 年化 {v[p]['cagr']:+.1f}% 回撤 {v[p]['mdd']:.0f}%" for p, _, _ in PARTS + (("all", 0, 0),) if p in v))
    grid = [dict(zip(("elig", "score", "N", "H", "K", "ma", "mkt"), x)) for x in itertools.product(
        ("nh", "near"), ("rs", "r20", "r60", "ra"), (1, 3, 5), (5, 10, 20), (0, 2, 4), (0, 10), (True, False))]
    for g in grid:
        g["K"] = g["K"] * g["N"]
    with Pool(os.cpu_count() or 2) as pool:   # fork：子程序共用已載入的 G
        res = pool.map(_job, grid, chunksize=4)
    rows = []
    for cfg, s in res:
        win = sum(s[p]["cagr"] > s["rand"][p] for p, _, _ in PARTS)
        rows.append({**cfg, **s, "beatRand": win})
    print(f"■ 參數 {len(rows)} 組：三段都贏「資格內隨機挑」{sum(r['beatRand'] == 3 for r in rows)} 組；三段年化都 > 0：{sum(all(r[p]['cagr'] > 0 for p, _, _ in PARTS) for r in rows)} 組")
    for key, name in (("score", "分數"), ("elig", "資格"), ("N", "持股檔數"), ("H", "最長持有天"), ("K", "排名換股"), ("ma", "均線出場"), ("mkt", "大盤濾網")):
        vals = sorted({r[key] for r in rows}, key=str)
        print(f"  依{name}：" + "｜".join(f"{v}：中位年化 " + "/".join(f"{st.median(r[p]['cagr'] for r in rows if r[key] == v):+.0f}" for p, _, _ in PARTS)
                                         + f"、贏隨機 {sum(r['beatRand'] == 3 for r in rows if r[key] == v)}/{sum(1 for r in rows if r[key] == v)}" for v in vals))
    good = sorted([r for r in rows if r["beatRand"] == 3], key=lambda r: -min(r[p]["cagr"] for p, _, _ in PARTS))
    print("■ 三段都贏隨機、且最差一段最好的前 15 組（年化%／最大回撤%；隨機挑年化）")
    for r in good[:15]:
        print(f"  資格{r['elig']} 分數{r['score']} N{r['N']} H{r['H']} 排名前{r['K'] or '—'} MA{r['ma'] or '—'} 濾網{'有' if r['mkt'] else '無'}："
              + "｜".join(f"{p} {r[p]['cagr']:+.0f}%/{r[p]['mdd']:.0f}%（隨機 {r['rand'][p]:+.0f}%）" for p, _, _ in PARTS)
              + f"｜{r['trades']} 筆、平均抱 {r['hold']} 天、勝率 {r['win']}%、每筆 {r['avg']:+.2f}%")
    return b, rows


def v2():
    """第二輪：只看第一輪較好的方向（新高資格、大盤濾網、不看均線），細測「換股」怎麼換才不會被手續費和雜訊吃掉"""
    rows = []
    grid = []
    for score, N, H in itertools.product(("rs", "r20", "r60"), (3, 5), (10, 15, 20)):
        base = {"elig": "nh", "score": score, "N": N, "H": H, "ma": 0, "mkt": True}
        for K, chk, stall, trail in itertools.product((0, 4, 10), (1, 5), (False, True), (0, 0.1, 0.15)):
            if K == 0 and (chk != 1 or stall):
                continue
            grid.append({**base, "K": K * N, "chk": chk, "stall": stall, "trail": trail})
    with Pool(os.cpu_count() or 2) as pool:
        res = pool.map(_job, grid, chunksize=4)
    for cfg, s in res:
        rows.append({**cfg, **s, "beatRand": sum(s[p]["cagr"] > s["rand"][p] for p, _, _ in PARTS)})
    print(f"■ 第二輪 {len(rows)} 組（新高資格＋大盤濾網）：三段都贏隨機 {sum(r['beatRand'] == 3 for r in rows)} 組")
    def med(xs, p, k="cagr"):
        return st.median(r[p][k] for r in xs)
    for name, f in (("不換股（只靠持有天數／停損出場）", lambda r: r["K"] == 0),
                    ("每天檢查、掉出前 4N 就換", lambda r: r["K"] == 4 * r["N"] and r["chk"] == 1 and not r["stall"]),
                    ("每天檢查、掉出前 10N 就換", lambda r: r["K"] == 10 * r["N"] and r["chk"] == 1 and not r["stall"]),
                    ("每週檢查、掉出前 4N 就換", lambda r: r["K"] == 4 * r["N"] and r["chk"] == 5 and not r["stall"]),
                    ("每週檢查、掉出前 10N 就換", lambda r: r["K"] == 10 * r["N"] and r["chk"] == 5 and not r["stall"]),
                    ("掉出前 4N 且近 5 天沒漲才換", lambda r: r["K"] == 4 * r["N"] and r["stall"]),
                    ("掉出前 10N 且近 5 天沒漲才換", lambda r: r["K"] == 10 * r["N"] and r["stall"]),
                    ("不設移動停損", lambda r: r["trail"] == 0), ("移動停損 10%", lambda r: r["trail"] == 0.1), ("移動停損 15%", lambda r: r["trail"] == 0.15),
                    ("抱 10 天", lambda r: r["H"] == 10), ("抱 15 天", lambda r: r["H"] == 15), ("抱 20 天", lambda r: r["H"] == 20),
                    ("3 檔", lambda r: r["N"] == 3), ("5 檔", lambda r: r["N"] == 5),
                    ("分數 rs", lambda r: r["score"] == "rs"), ("分數 r20", lambda r: r["score"] == "r20"), ("分數 r60", lambda r: r["score"] == "r60")):
        xs = [r for r in rows if f(r)]
        print(f"  {name}（{len(xs)} 組）：中位年化 " + "/".join(f"{med(xs, p):+.0f}%" for p, _, _ in PARTS) + "、中位最大回撤 "
              + "/".join(f"{med(xs, p, 'mdd'):.0f}%" for p, _, _ in PARTS) + f"、三段贏隨機 {sum(r['beatRand'] == 3 for r in xs)}")
    good = sorted([r for r in rows if r["beatRand"] == 3], key=lambda r: -min(r[p]["cagr"] / -r[p]["mdd"] for p, _, _ in PARTS))
    print("■ 第二輪：三段都贏隨機、「年化÷回撤」最差一段最好的前 12 組")
    for r in good[:12]:
        print(f"  分數{r['score']} N{r['N']} H{r['H']} 換股{('掉出前' + str(r['K'])) if r['K'] else '不換'}{'（每週）' if r['chk'] == 5 else ''}{'＋沒漲' if r['stall'] else ''} 停損{int(r['trail'] * 100) or '—'}："
              + "｜".join(f"{p} {r[p]['cagr']:+.0f}%/{r[p]['mdd']:.0f}%（隨機 {r['rand'][p]:+.0f}%）" for p, _, _ in PARTS)
              + f"｜{r['trades']} 筆、抱 {r['hold']} 天、勝率 {r['win']}%、每筆 {r['avg']:+.2f}%")
    return rows


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


if __name__ == "__main__":
    b, rows = main()
    rows2 = v2()
    (DATA / "research" / "momo_rotation.json").write_text(json.dumps(_clean({"bench": b, "rows": rows, "v2": rows2}), ensure_ascii=False), encoding="utf-8")
