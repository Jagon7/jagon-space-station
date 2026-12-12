#!/usr/bin/env python3
"""
隔日沖（1 分 K）：追漲停隔日沖 —— 使用者 2026-12-12 提的想法（docs/BACKTEST_SOP.md）
  盤中第一次漲到「漲停價 −x%」就買（掛在那個價位）；當天跌破進場價 −s% 停損（沒鎖住或鎖後打開都算）；
  收盤鎖漲停 → 抱到隔天開盤賣；收盤沒鎖 → 收盤賣（當沖）
另外提供 trade_unlock（鎖住後打開回測才買）給 research_sw_luunlock.py 共用
資料：data/research/intraday_1m（intraday_need_px ④：2023 起「盤中最高到理論漲停 −3% 以內」的股池股票全抓，含沒碰到漲停的；
     2020-03～2022 只抓碰到漲停的）；當天＋隔天的 1 分 K
用法：python scripts/research_sw_luchase.py [--md]
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_m1 as M1  # noqa: E402
import research_newstrat_lib as N  # noqa: E402
import research_px as P  # noqa: E402
from bt import Result, Spec, costs  # noqa: E402

FROM_ALL = "2020-03-02"
EXITS = {"open": 0, "0905": 5, "0910": 10, "0920": 20, "0930": 30, "1000": 60, "close": None}
LAST = 264          # 13:24 以後不進場

SPEC = Spec(
    id="sw_luchase",
    name="追漲停隔日沖（接近漲停買、鎖住抱隔天開盤賣）",
    kind="swing",
    idea="強勢股盤中快要漲停時買進（漲到漲停價 −3% 就買），如果收盤鎖住漲停，抱到隔天早上開盤賣，賺隔天開高；"
         "沒鎖住就當天收盤賣，當天跌破進場價 −3% 就停損。",
    economics="想賺的是「鎖漲停的隔天開高」：收盤鎖漲停代表還有排隊沒買到的人，隔天開盤會追。誰虧錢給你：隔天開盤追價的人。"
              "為什麼可能被套利掉：大家都知道漲停隔天常開高，所以追漲停的人很多，進場價（漲停 −3%～−1%）已經把隔天的開高算進去了；"
              "而且沒鎖住的（約 2/3）當天就回落，被停損或收盤賣掉，把鎖住那 1/3 賺的錢吃掉。什麼情況會有效：大多頭、漲停家數多、"
              "隔天普遍開高的時期（實測只有 2025-08 起接近打平，其他時期都虧）。",
    hypothesis="接近漲停時買進，鎖住的隔天開高能cover沒鎖住的停損",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、沒開漲停、盤中最高到理論漲停 −3% 以內（有 1 分 K 的）",
    entry="盤中第一次漲到「漲停價 −x%」（x＝3%）→ 用那個價位買進（跳空穿過用那一分鐘開盤價；那一分鐘開在漲停買不到）；13:24 以後不進場",
    exit="收盤鎖漲停 → 隔天開盤賣；收盤沒鎖 → 當天收盤賣",
    stop="當天跌到進場價 −3%（s）就停損（沒鎖住、鎖住後打開都適用；用下一分鐘以後的低點判斷）",
    sizing="每筆 1 單位（例：10 萬），一天最多 10 檔（先觸發的先買）；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="1 分 K；觸價那一分鐘用觸發價成交；停損用停損價（跳空穿過用開盤價）；當天賣算當沖成本 0.23%、抱隔天算波段成本 0.47%",
    data=["data/research/intraday_1m（1 分 K，intraday_need_px ④）", "data/research/yahoo_adj（日線，算股池、收盤、隔天開盤）"],
    start="2023-01-03",
    is_end="2024-12-31",
    params={"x": 0.03, "s": 0.03, "ex": "open", "n": 10},
    grid={"x": [0.01, 0.02, 0.03], "s": [0.02, 0.03, 0.05]},
    cost="stock_swing",
    capital_note="每筆 1 單位（建議 5～10 萬），一天最多 10 檔",
    script="scripts/research_sw_luchase.py",
    live="未上線（研究）",
    oos_clean=False,
)

_D: dict | None = None


def data() -> dict:
    """候選股票日（2020-03 起，接近漲停 3% 以內）＋當天／隔天 1 分 K"""
    global _D
    if _D is not None:
        return _D
    G, F = N.G, N.feats()
    days, codes = G["days"], G["codes"]
    up, _ = P.limits(G["REF"], G["LIM"])
    UP = np.minimum(up, G["REF"] * (1 + G["LIM"]))
    t0 = G["di"][FROM_ALL]
    appr = N.liquid(True) & (G["O"] < F["lu"]) & ~G["BAD"] & (G["H"] >= UP * 0.97)
    ts, js = np.nonzero(appr[t0:-1])
    ts = ts + t0
    keys = {(days[t], codes[j]) for t, j in zip(ts, js)}
    nxt = {(days[t + 1], codes[j]) for t, j in zip(ts, js)}
    b0, b1 = M1.load(keys, G), M1.load(nxt, G)
    # 覆蓋率校正：1 分 K 是好幾次分批抓的，「收盤鎖漲停」的被抓過 3 次、「碰到沒鎖」2 次、「沒碰到漲停」只有 1 次，
    # 所以有資料的比例和結果有關（2023：碰漲停 66%、沒碰 18%）→ 不校正會高估。每個月、每組隨機抽掉一部分，
    # 讓各組有資料的比例一樣（取該月最低的那組），抽樣用固定亂數種子
    grp, cov = {}, defaultdict(lambda: [0, 0])
    for t, j in zip(ts, js):
        key = (days[t], codes[j])
        g = 2 if G["H"][t, j] < F["lu"][t, j] - 1e-9 else (0 if G["C"][t, j] >= F["lu"][t, j] - 1e-9 else 1)
        grp[key] = g
        cov[(days[t][:7], g)][0] += 1
        cov[(days[t][:7], g)][1] += key in b0
    rate = {k: v[1] / v[0] for k, v in cov.items() if v[0]}
    rng = np.random.default_rng(20261212)
    u = dict(zip(sorted(b0), rng.random(len(b0))))
    keep = {}
    for kind, gs in (("chase", (0, 1, 2)), ("unlock", (0, 1))):
        ok = set()
        for key in b0:
            g = grp.get(key)
            if g not in gs:
                continue
            m = key[0][:7]
            tgt = min(rate.get((m, x), 0.0) for x in gs if cov[(m, x)][0] >= 5) if any(cov[(m, x)][0] >= 5 for x in gs) else 0.0
            if rate.get((m, g), 0) > 0 and u[key] < tgt / rate[(m, g)]:
                ok.add(key)
        keep[kind] = ok
    byday = {kind: defaultdict(list) for kind in keep}
    for kind, ok in keep.items():
        for (d, c) in sorted(ok):
            byday[kind][d].append(c)
    _D = {"b0": b0, "b1": b1, "UP": UP, "n_keys": len(keys), "byday": byday, "keep": keep, "rate": rate, "cov": dict(cov)}
    return _D


def _exit_rets(t, j, c, e, cost_sw):
    """隔天各時間點賣的報酬（扣波段成本）"""
    G = N.G
    D = data()
    k1 = G["K"][t + 1, j] / G["K"][t, j]
    bb = D["b1"].get((G["days"][t + 1], c))
    out = {}
    for name, mm in EXITS.items():
        if name == "open":
            px = G["O"][t + 1, j] * k1
        elif name == "close":
            px = G["C"][t + 1, j] * k1
        else:
            px = M1.price_at(bb, mm) * k1 if bb is not None else np.nan
        out[name] = px / e - 1 - cost_sw
    return out


def trade_chase(b, t, j, c, x, s, cost_dt, cost_sw, last=LAST):
    """追漲停：回傳 (進場分鐘, 進場價, 原因, {出場時間: 報酬}) 或 None"""
    G, F, D = N.G, N.feats(), data()
    up, lu = D["UP"][t, j], F["lu"][t, j]
    m, o, h, lo = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
    thr = up * (1 - x)
    idx = np.flatnonzero((h >= thr) & (m <= last))
    if not len(idx):
        return None
    i = idx[0]
    if o[i] >= lu:
        return None                     # 那一分鐘一開就在漲停：買不到
    e = max(thr, o[i])
    if s is not None:
        sp = e * (1 - s)
        hit = np.flatnonzero(lo[i + 1:] <= sp)
        if len(hit):
            q = i + 1 + hit[0]
            r = min(sp, o[q]) / e - 1 - cost_dt
            return int(m[i]), e, "停損", {k: r for k in EXITS}
    close = G["C"][t, j]
    if close < lu - 1e-9:
        r = close / e - 1 - cost_dt
        return int(m[i]), e, "沒鎖收盤賣", {k: r for k in EXITS}
    return int(m[i]), e, "鎖住抱隔天", _exit_rets(t, j, c, e, cost_sw)


def trade_unlock(b, t, j, c, k, x, s, cost_dt, cost_sw, last=LAST):
    """鎖住 ≥ k 分鐘後打開、跌到漲停價 −x% → 下一分鐘開盤買；s＝當天停損（None 不停損）；不管有沒有再鎖都抱到隔天"""
    F = N.feats()
    m, o, h, lo = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
    lim = h.max()
    if lim < F["lu"][t, j] - 1e-9:
        return None
    locked = lo >= lim * (1 - 1e-4)
    cum = np.concatenate([[0], np.cumsum(locked)[:-1]])
    idx = np.flatnonzero((cum >= k) & (lo <= lim * (1 - x)) & (m <= last))
    if not len(idx) or idx[0] + 1 >= len(b):
        return None
    i = idx[0] + 1
    e = o[i]
    if e >= lim * (1 - 1e-4):
        return None
    if s is not None:
        sp = e * (1 - s)
        hit = np.flatnonzero(lo[i:] <= sp)
        if len(hit):
            q = i + hit[0]
            r = min(sp, o[q]) / e - 1 - cost_dt
            return int(m[i]), e, "停損", {kk: r for kk in EXITS}
    return int(m[i]), e, "抱隔天", _exit_rets(t, j, c, e, cost_sw)


def rand_trade(kind, b, t, j, c, params, rnd, cost_dt, cost_sw, last=LAST):
    """隨機對照的一筆：進場分鐘隨機（只用當下已知的資訊），出場規則和策略一樣"""
    G, F, D = N.G, N.feats(), data()
    lu = F["lu"][t, j]
    m, o, lo = b[:, 0], b[:, 1], b[:, 3]
    if kind == "chase":
        first = np.flatnonzero(b[:, 2] >= D["UP"][t, j] * 0.97)
    else:
        if b[:, 2].max() < lu - 1e-9:
            return None
        first = np.flatnonzero(lo >= b[:, 2].max() * (1 - 1e-4))
    if not len(first):
        return None
    # 先隨機決定「什麼時候想買」（第一次變成候選之後、13:24 以前的任一分鐘，不管那時候能不能買），
    # 再用那一分鐘起第一個買得到（開盤 < 漲停）的分鐘成交；之後都買不到就不成交。
    # 不能直接在「買得到的分鐘」裡隨機挑：那等於事先知道哪些股票整天幾乎都鎖住（強勢股只有少數分鐘買得到，會被高估）
    want = np.flatnonzero((np.arange(len(b)) > first[0]) & (m <= last))
    if not len(want):
        return None
    i0 = int(rnd.choice(want))
    ok = np.flatnonzero((np.arange(len(b)) >= i0) & (m <= last) & (o < lu - 1e-9))
    if not len(ok):
        return None
    i = int(ok[0])
    e = o[i]
    s = params.get("s")
    if s is not None:
        sp = e * (1 - s)
        hit = np.flatnonzero(lo[i + 1:] <= sp)
        if len(hit):
            q = i + 1 + hit[0]
            r = min(sp, o[q]) / e - 1 - cost_dt
            return int(m[i]), e, "停損", {k: r for k in EXITS}
    if kind == "chase" and G["C"][t, j] < lu - 1e-9:
        r = G["C"][t, j] / e - 1 - cost_dt
        return int(m[i]), e, "沒鎖收盤賣", {k: r for k in EXITS}
    return int(m[i]), e, "隨機", _exit_rets(t, j, c, e, cost_sw)


def simulate(kind: str, params: dict, start: str, cost_mult: float = 1.0, seed: int | None = None, end: str | None = None) -> Result:
    G = N.G
    D = data()
    di, ci = G["di"], {c: i for i, c in enumerate(G["codes"])}
    cd, cs = costs.cost("stock_daytrade", cost_mult), costs.cost("stock_swing", cost_mult)
    ex = params.get("ex", "open")
    rnd = np.random.default_rng(seed) if seed is not None else None
    pnl, trades = defaultdict(float), []
    alld = [d for d in G["days"] if d >= start and (end is None or d <= end)]
    for d in alld:
        cs_today = D["byday"][kind].get(d, [])
        if not cs_today or di[d] + 1 >= len(G["days"]):
            continue
        t = di[d]
        res = []
        for c in cs_today:
            j = ci[c]
            b = D["b0"][(d, c)]
            if kind == "chase":
                z = trade_chase(b, t, j, c, params["x"], params["s"], cd, cs)
            else:
                z = trade_unlock(b, t, j, c, params["k"], params["x"], params.get("s"), cd, cs)
            if z is not None and np.isfinite(z[3][ex]):
                res.append((c, z))
        res = sorted(res, key=lambda z: z[1][0])[: params.get("n", 10)]      # 一天最多 n 檔，先觸發的先買
        if rnd is not None and res:
            # 隨機對照（不偷看未來）：同一天、同樣筆數，從當天候選裡隨機挑股票，隨機時間下單，但只能在「當下已經知道它是候選」之後
            # （追漲停：第一次漲到漲停 −3% 之後；打開回測：第一次鎖漲停之後）；鎖在漲停買不到就等下一個買得到的分鐘；出場規則和策略一樣
            pool = []
            for c in cs_today:
                j = ci[c]
                b = D["b0"][(d, c)]
                z = rand_trade(kind, b, t, j, c, params, rnd, cd, cs)
                if z is not None and np.isfinite(z[3][ex]):
                    pool.append((c, z))
            if pool:
                pick = rnd.choice(len(pool), size=min(len(res), len(pool)), replace=False)
                res = [pool[p] for p in pick]
            else:
                res = []
        for c, (mi, e, why, rr) in res:
            r = rr[ex]
            hold = 0 if why in ("停損", "沒鎖收盤賣") else 1
            out = d if hold == 0 else G["days"][t + 1]
            pnl[out] += r
            trades.append({"in": d, "out": out, "ret": float(r), "hold": hold, "code": c, "why": why, "min": mi})
    full = {d: pnl.get(d, 0.0) for d in alld}
    cnt = defaultdict(int)
    for x in trades:
        cnt[x["in"]] += 1
    cap = float(np.percentile(list(cnt.values()), 90)) if cnt else 1.0
    return Result(pnl=full, capital=max(1.0, cap), trades=trades)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    return simulate("chase", params, SPEC.start, cost_mult, seed)


def data_check() -> str:
    D = data()
    yr = defaultdict(lambda: [0, 0])
    for (d, c) in D["b0"]:
        yr[d[:4]][1] += 1
    cy = defaultdict(lambda: [0, 0])
    for (mo, g), v in D["cov"].items():
        cy[(mo[:4], g)][0] += v[0]
        cy[(mo[:4], g)][1] += v[1]
    names = ("收盤鎖漲停", "碰到漲停沒鎖", "沒碰到漲停")
    covtxt = "；".join(f"{y}：" + "、".join(f"{names[g]} {cy[(y, g)][1] / cy[(y, g)][0] * 100:.0f}%" for g in range(3) if cy[(y, g)][0])
                      for y in sorted({k[0] for k in cy}))
    return (f"候選＝2020-03 起每天「盤中最高到理論漲停 −3% 以內、沒開漲停、股池內」的股票日 {D['n_keys']:,} 個；有當天 1 分 K 的 {len(D['b0']):,} 個、"
            f"有隔天 1 分 K 的 {len(D['b1']):,} 個（隔天開盤、收盤用日線，不受影響）。逐年有 1 分 K 的：" +
            "、".join(f"{y} {v[1]:,}" for y, v in sorted(yr.items())) +
            "。**選樣偏差（2026-12-12 發現並校正）**：1 分 K 是分好幾批抓的，收盤鎖漲停的被抓過 3 次、碰到漲停沒鎖的 2 次、"
            "沒碰到漲停的只有 ④ 這 1 次，所以「有資料」和結果有關（各組有 1 分 K 的比例 → " + covtxt + "）。"
            "不校正的話，追漲停會大幅高估（沒鎖住、虧錢的那些常沒資料）。校正方式：每個月、每組用固定亂數種子隨機抽掉一部分，"
            "讓各組有資料的比例一樣（取該月最低那組）；追漲停用 3 組一起校正（2023 年只剩約 2 成的樣本），"
            f"打開回測只用前 2 組（它只買碰到漲停的）。校正後可用的股票日：追漲停 {len(D['keep']['chase']):,}、打開回測 {len(D['keep']['unlock']):,}。"
            "同一組裡面，離漲停多近（97～98%、98～99%、99% 以上）有資料的比例差不多（2023：18%／20%／23%；2026：79%／81%／85%），"
            "看起來是隨機缺，不是依結果缺。1 分 K 換成 Yahoo 尺度後和 Yahoo 收盤差 > 1.5% 的丟掉。漲停價用參考價 × 1.1 照 tick 取整，判斷有 0.5% 容忍。")


TEXTS: dict = {
    "conclusion": "不建議（9 項門檻過 3 項）。使用者提的「追漲停隔日沖」：盤中第一次漲到漲停 −3% 就買、跌破進場 −3% 停損、收盤鎖住抱到隔天開盤賣、沒鎖就收盤賣。"
                  "校正 1 分 K 選樣偏差後（2023-01～2026-12，8,096 筆，一天最多 10 檔）每筆 −0.24%、勝率 36%、夏普 −2.56，每年都虧"
                  "（佔本金 10 單位：2023 −76%、2024 −102%、2025 −12%、2026 −8%）。拆開看：收盤鎖住抱隔天的 2,418 筆（30%）隔天開盤賣每筆 +5.04%，"
                  "但 4,181 筆（52%）被停損（每筆 −3.27%）、1,497 筆（18%）沒鎖收盤賣（−0.33%）→ 賺的被吃光。"
                  "進場價（漲停 −1%／−2%／−3%）× 停損（2%／3%／5%／不停損）12 種組合全部虧（最好 −0.17%：漲停 −3% 買、停損 2%）。"
                  "隔天出場時間（鎖住那些）：開盤 +5.04%、09:05 +5.14%、09:10 +4.97%、09:30 +4.78%、10:00 +4.72%、收盤 +4.23% → 開盤～09:05 最好，但救不了整體。"
                  "近一年（2025-08 起）接近打平（−0.01%）。⚠ 校正前會算出賺錢（每筆 +0.34%）：1 分 K 裡有碰到漲停的比較常有資料（2023 年 66%，沒碰到的只有 18%），"
                  "沒鎖住、虧錢的很多沒資料；已校正。要追強勢股，改用「漲停打開回測」（sw_luunlock）。",
    "app": "不使用。強勢股隔日沖改用 sw_luunlock（等鎖住 ≥ 30 分鐘後打開、跌到漲停 −2% 才買，抱到隔天開盤）。",
    "opt": [
        ("進場價 × 停損（已測，12 種）", "漲停 −1% 買：停損 2%／3%／5%／不停損 每筆 −0.23%／−0.20%／−0.26%／−0.36%；−2%：−0.19%／−0.21%／−0.33%／−0.46%；−3%：−0.17%／−0.24%／−0.40%／−0.56% → 全部虧；停損越緊越不虧（停損只是止血）"),
        ("收盤鎖住率（已測）", "漲停 −1% 買：37～55% 收盤鎖住（看停損）；−3% 買：25～35% → 離漲停越近買越容易鎖，但買得越貴"),
        ("隔天出場時間（已測，鎖住抱隔天的 2,311～2,418 筆）", "開盤 +5.04%、09:05 +5.14%、09:10 +4.97%、09:20 +4.87%、09:30 +4.78%、10:00 +4.72%、收盤 +4.23% → 開盤～09:05 最好"),
        ("組成拆解（已測）", "停損 4,181 筆每筆 −3.27%；沒鎖收盤賣 1,497 筆 −0.33%；鎖住抱隔天 2,418 筆 +5.04% → 7 成沒鎖住，虧的比鎖住賺的多"),
        ("觸發時間（已測）", "09:30 前觸發 −0.22%（2025 起 0.00%）；09:30～11:00 −0.33%；11:00 後 −0.43% → 越晚追越差"),
        ("大盤季線（已測）", "季線上 −0.24%、季線下 −0.27%，都虧"),
        ("連板（前一天也漲停）（已測）", "−0.75%、勝率 28% → 追第二根漲停最差"),
        ("分段（已測）", "2023-01～2024-04 每筆 −0.54%、2024-04～2025-08 −0.30%、2025-08 起 −0.01% → 近一年接近打平，但沒有賺"),
        ("隨機對照（已測）", "同一批股票、隨機時間下單（同樣停損、收盤規則）每筆 −0.32%～−0.38% → 觸價買進比亂買好一點，但都虧"),
        ("漲停 −5% 就買", "不能測：1 分 K 股池只抓「盤中最高到漲停 −3% 以內」的股票，用更低的價格進場等於事先知道它會漲到 −3%（偷看未來）"),
        ("改成鎖住後打開回測才買", "見 sw_luunlock：每筆 +0.64%（小量試行）"),
        ("委買排隊張數、鎖漲停的分點", "未測（排隊張數要逐筆委託資料，沒有）"),
    ],
    "cases": [
        "最好：2025-04-11（關稅崩盤後反彈）10 檔平均 +6.1%（天鉞電 +12.8%、哲固 +12.1%、萬海 +11.4%）；2023-12-26 旭軟 +6.8%",
        "最差：2026-06-05 10 檔平均 −5.3%（先進光、鈺創、泰金寶-DR 都 −3.2% 停損）；2023-08-02 4 檔平均 −3.9%",
        "最近：2026-12-01 10 檔平均 +4.8%（兆赫 +11.9%、富喬 +8.4%、華通 +8.3%）；2026-12-02 10 檔平均 −3.1%（盟立 −2.0%、廣寰科、華通 −3.2%）；2026-12-03 10 檔平均 +1.9%（禾伸堂 +11.7%、聯茂 +9.7%、大量 +6.3%）",
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, data_check,
               "Yahoo 日線只有現在還掛牌的股票（有存活者偏差，但只看隔天、影響小）；1 分 K 只抓了部分日期（見資料檢核）")
