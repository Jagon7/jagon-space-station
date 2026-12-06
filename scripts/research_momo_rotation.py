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
第三輪（--v3，4 組基準設定各測一遍）：
  大盤：季線（MA60）比 MA20／MA120 好；「跌破季線全出清」和「只擋新倉」平均年化差不多（約 43% vs 45%），回撤小一點（約 −52% vs −56%），空手約 32% 的時間
  星期：每週最低收盤常在週一、最高在週五 → 是上漲漂移造成的假象（任何連續 5 天都是第 1 天最低、第 5 天最高的機率最大）；
        每天報酬週三最強（三段都是），但換股檢查日選週幾，在 4 組設定裡結果互相矛盾 → 不採用
  隔夜／盤中：動能股隔夜平均 +41bp、盤中 −5～−36bp（每個星期都一樣）→ 收盤買、隔天開盤賣，8 組比較有 6 組變好、平均年化 +3 個百分點
  不追過熱（離 20 日線 > 30% 不買）明顯變差；同產業上限沒幫助
第四輪（--v4，大盤濾網用哪個指數；夏普＝每日報酬年化）：
  只用櫃買指數比只用加權差（季線、只擋新倉：4 組平均夏普 0.95 vs 1.11）；「加權且櫃買都在季線上」最好（1.20，4 組基準都比只看加權好）；
  兩個都要＋跌破全出清：夏普 1.14、平均最大回撤 −42%（只看加權 −52%～−56%）
⚠ 檢查日相位（cfg "off"）：以上各輪都用相位 0（第 0 天起每 5 天檢查），事後發現剛好是運氣好的一天；
  換成其他相位（不同的週檢查日），加權＋櫃買都在季線上：年化 +29%～+52%（中位約 +37%）、夏普中位約 1.04、最大回撤 −38%～−57%（中位約 −46%）
  → 實際期望值看中位數；試行版（momo_rotation_live.py）用週二收盤檢查：年化 +44%、回撤 −54%、夏普 1.19
第五輪（加權＋櫃買季線、只擋新倉、每天到期／補股；cfg "wd"＝每週固定星期幾檢查、"stop"＝收盤跌破進場價 X% 隔天賣）：
  檢查日 週一 +29%/−45%/0.88、週二 +44%/−54%/1.19、週三 +39%/−42%/1.09、週四 +44%/−38%/1.18、週五 +31%/−42%/0.94（年化／回撤／夏普）
  停損（5 個檢查日中位夏普，不停損 1.09）：固定 −7% 0.89、−10% 0.93、−15% 0.98、−20% 1.01；移動 −10% 0.80、−15% 0.95、−20% 1.01 → 都變差，不設停損
  週二版：每年約 79 筆、平均抱 10 天、91% 是週檢查掉出前 20 賣、9% 抱滿 20 天；買進 75% 在週三開盤；有交易的週一週多半只下單 1 天
資料：data/research/yahoo_adj（fetch_yahoo_adj.py）、data/research/yahoo/_TWII.json、otc_index.json（fetch_otc_index.py）、size_etf.json（0050）
輸出 data/research/momo_rotation.json；用法：python scripts/research_momo_rotation.py
"""
from __future__ import annotations

import glob
import itertools
import json
import os
import random
import statistics as st
import sys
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
    # 櫃買指數（fetch_otc_index.py）、全股池等權指數（還原、乾淨價格）
    try:
        otc = {r[0]: r[4] for r in json.loads((DATA / "research" / "otc_index.json").read_text(encoding="utf-8"))}
        ots = pd.Series([otc.get(d) for d in G["days"]], dtype=float).ffill().to_numpy()
    except OSError:
        ots = np.full(len(G["days"]), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        rr = C / np.roll(C, 1, axis=0) - 1
    rr[0] = np.nan
    rr[G["bad"]] = np.nan
    ewr = np.nan_to_num(np.nanmean(np.where(G["val20"] >= 2e7, rr, np.nan), axis=1))   # 20 日均成交 ≥ 2 千萬的普通股等權
    ew = np.cumprod(1 + ewr)
    G["otc"], G["ew"] = ots, ew
    for src, ser in (("tw", tws), ("otc", ots), ("ew", ew)):
        for n in (20, 60, 120):
            m = pd.Series(ser).rolling(n).mean().to_numpy()
            G[f"bull_{src}{n}"] = ser > m
    for n in (20, 60, 120):
        G[f"bull{n}"] = G[f"bull_tw{n}"]
        G[f"bull_both{n}"] = G[f"bull_tw{n}"] & G[f"bull_otc{n}"]
        G[f"bull_either{n}"] = G[f"bull_tw{n}"] | G[f"bull_otc{n}"]
    import datetime as _dt
    G["wday"] = np.array([_dt.date.fromisoformat(d).weekday() for d in G["days"]])
    wk = [tuple(_dt.date.fromisoformat(d).isocalendar()[:2]) for d in G["days"]]
    G["week"] = wk
    G["lastwd"] = np.array([i == len(wk) - 1 or wk[i + 1] != wk[i] for i in range(len(wk))])
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from research_new_high import sector_map
        sm = sector_map()
        sec = {v: i for i, v in enumerate(sorted(set(sm.values())))}
        G["sec"] = np.array([sec.get(sm.get(c), -1 - i) for i, c in enumerate(G["codes"])])   # 沒產業的各自一類
    except Exception:  # noqa: BLE001
        G["sec"] = -1 - np.arange(len(G["codes"]))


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


def is_check(cfg, t, t0):
    """這天收盤要不要做每週檢查（排名換股／限定日進出）"""
    wd = cfg.get("wd")
    if wd is None:
        return (t - t0 + cfg.get("off", 0)) % cfg.get("chk", 1) == 0   # off：起點相位（每 5 個交易日檢查，起點不同結果差很多）
    if wd == "last":
        return bool(G["lastwd"][t])
    return G["wday"][t] == wd


def bull(cfg, t):
    m = cfg.get("mkt")
    if not m:
        return True
    return bool(G[f"bull_{cfg.get('msrc', 'tw')}{cfg.get('mma', 60)}"][t])


def sim(cfg, seed=None):
    """回傳 (每日權益 dict, 交易 list)
    cfg：elig score N H K ma mkt（False／True＝只擋新倉／"exit"＝跌破就全部出清）mma（大盤均線天數）
         chk（每幾天檢查排名）或 wd（每週星期幾收盤檢查：0～4、"last"＝每週最後一個交易日）
         weekly（True＝所有進出都只在檢查日；False＝持有滿 H 天當天就賣、有空位隔天就補）
         px（"open"＝隔天開盤成交、"close"＝當天收盤成交）stall trail stop seccap（同產業最多幾檔）ext（離 20 日線超過就不買）"""
    days, O, C, Cf = G["days"], G["O"], G["C"], G["Cf"]
    rnd = random.Random(seed) if seed is not None else None
    N, H, K, MA = cfg["N"], cfg["H"], cfg["K"], cfg["ma"]
    stall, trail, stop = cfg.get("stall", False), cfg.get("trail", 0), cfg.get("stop", 0)   # stop：收盤跌破進場價 ×(1−stop) 隔天賣
    weekly, at_close = cfg.get("weekly", False), cfg.get("px", "open") == "close"
    mix = cfg.get("px") == "mix"   # 收盤買、隔天開盤賣（台股隔夜漲、盤中跌：買在收盤吃隔夜，賣在開盤避開盤中）
    seccap, ext = cfg.get("seccap", 0), cfg.get("ext", 0)
    t0 = next(i for i, d in enumerate(days) if d >= START)
    cash, pos = 1.0, {}     # pos: s → [股數(以還原價計), 進場 t, 進場價, 持有期間最高收盤]
    eq, trades = {}, []
    pend_buy, pend_sell = [], []

    def execute(t, sells, buys, price):
        nonlocal cash
        for s in sells:
            if s in pos:
                px = price(t, s)
                if np.isnan(px):
                    px = Cf[t - 1, s]
                sh, t_in, p_in, _ = pos.pop(s)
                cash += sh * px * (1 - COST)
                trades.append((days[t_in], days[t], G["codes"][s], px / p_in * (1 - COST) - 1, t - t_in))
        if buys:
            slots = N - len(pos) + (len(pend_sell) if mix else 0)
            ref = t if (at_close or mix) else t - 1
            total = cash + sum(sh * Cf[ref, s] for s, (sh, *_) in pos.items())
            secs = [G["sec"][s] for s in pos]
            for s in buys:
                if slots <= 0:
                    break
                o, pc = price(t, s), C[t - 1, s]
                if np.isnan(o) or np.isnan(pc) or s in pos or o >= pc * 1.095:   # 漲停買不到
                    continue
                if seccap and secs.count(G["sec"][s]) >= seccap:
                    continue
                amt = total / N if mix else min(cash, total / N)   # mix：賣單隔天開盤才成交，先用交割前的資金
                if amt <= 0:
                    break
                pos[s] = [amt / o, t, o, o]
                secs.append(G["sec"][s])
                cash -= amt
                slots -= 1

    for t in range(t0, len(days)):
        if not at_close and (pend_sell or pend_buy):   # mix 時這裡只剩賣單
            execute(t, pend_sell, pend_buy, lambda tt, s: O[tt, s])
        pend_buy, pend_sell = [], []
        if t == len(days) - 1:
            eq[days[t]] = cash + sum(sh * Cf[t, s] for s, (sh, *_) in pos.items())
            break
        # 收盤後（或收盤前一刻）決定
        check = is_check(cfg, t, t0)
        order = ranked(cfg, t, rnd)
        top = set(order[:K]) if K and rnd is None and check else None   # 隨機版只比「挑股」，不做排名換股
        is_bull = bull(cfg, t)
        for s, p in pos.items():
            c = C[t, s]
            if np.isnan(c):
                continue
            p[3] = max(p[3], c)
            if cfg.get("mkt") == "exit" and not is_bull:
                pend_sell.append(s)
                continue
            if weekly and not check:
                continue
            swap = top is not None and s not in top and (not stall or (t >= 5 and c < C[t - 5, s]))
            out = (H and t - p[1] >= H) or (MA and c < G[f"ma{MA}"][t, s]) or swap or (trail and c < p[3] * (1 - trail)) or (stop and c < p[2] * (1 - stop))
            if out:
                pend_sell.append(s)
        free = N - len(pos) + len(pend_sell)
        if free > 0 and is_bull and (check or not weekly):
            cand = [s for s in order if s not in pos]
            if ext:
                cand = [s for s in cand if C[t, s] <= G["ma20"][t, s] * (1 + ext)]
            pend_buy = cand[:free + 10]
        if at_close:
            execute(t, pend_sell, pend_buy, lambda tt, s: C[tt, s])
            pend_buy, pend_sell = [], []
        elif mix and pend_buy:
            execute(t, [], [s for s in pend_buy if s not in pend_sell], lambda tt, s: C[tt, s])
            pend_buy = []
        eq[days[t]] = cash + sum(sh * Cf[t, s] for s, (sh, *_) in pos.items())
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
        dr = seg[1:] / seg[:-1] - 1
        sh = dr.mean() / dr.std() * np.sqrt(245) if dr.std() > 0 else 0.0
        out[name] = {"cagr": round(cagr * 100, 1), "mdd": round(((seg / pk) - 1).min() * 100, 1), "sharpe": round(float(sh), 2)}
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


WDN = {0: "一", 1: "二", 2: "三", 3: "四", 4: "五", "last": "每週最後交易日"}


def weekday_study():
    """星期效應：動能股池（前一天收盤符合資格：一年新高 5 天內、站上 MA50、成交金額 ≥ 1 億）、全股池、加權指數
    隔夜（昨收→今開）、盤中（今開→今收）、全天的平均報酬（bp），依「今天」星期幾分組；以及每週最高／最低收盤落在星期幾"""
    days, O, C = G["days"], G["O"], G["C"]
    tw = {r[0]: r for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    t0 = next(i for i, d in enumerate(days) if d >= START)
    rec = {k: [] for k in ("momo", "all", "twii")}
    for t in range(t0, len(days)):
        for name, pool in (("momo", G["univ"][t - 1] & G["nh5"][t - 1] & (C[t - 1] > G["ma50"][t - 1])), ("all", G["univ"][t - 1])):
            ix = np.where(pool & ~G["bad"][t])[0]
            if len(ix) < 3:
                continue
            on = np.nanmean(O[t, ix] / C[t - 1, ix] - 1)
            intra = np.nanmean(C[t, ix] / O[t, ix] - 1)
            full = np.nanmean(C[t, ix] / C[t - 1, ix] - 1)
            rec[name].append((t, on, intra, full))
        a, b = tw.get(days[t - 1]), tw.get(days[t])
        if a and b and b[1]:
            rec["twii"].append((t, b[1] / a[4] - 1, b[4] / b[1] - 1, b[4] / a[4] - 1))
    out = {}
    for name, label in (("momo", "動能股池（等權）"), ("all", "全股池（等權）"), ("twii", "加權指數")):
        out[name] = {}
        print(f"■ {label}：每天平均報酬（bp），依星期分組；括號＝t 值；三段＝2012-18／2019-22／2023+ 的全天平均")
        for wd in range(5):
            xs = [r for r in rec[name] if G["wday"][r[0]] == wd]
            if not xs:
                continue
            row = {}
            for k, lab in ((1, "隔夜"), (2, "盤中"), (3, "全天")):
                v = np.array([r[k] for r in xs]) * 1e4
                row[lab] = (round(v.mean(), 1), round(v.mean() / (v.std() / np.sqrt(len(v))), 1))
            parts = []
            for p, a, b in PARTS:
                v = [r[3] * 1e4 for r in xs if a <= days[r[0]] < b]
                parts.append(round(float(np.mean(v)), 1))
            out[name][wd] = {**row, "parts": parts, "n": len(xs)}
            print(f"  週{WDN[wd]}（{len(xs)} 天）：" + "｜".join(f"{k} {m:+.1f}（{tt:+.1f}）" for k, (m, tt) in row.items()) + "｜三段全天 " + "/".join(f"{x:+.1f}" for x in parts))
        # 每週最高／最低收盤在星期幾（只看 5 個交易日都有的週）
        idx = 1.0
        lvl = {}
        for t, _, _, full in rec[name]:
            idx *= 1 + full
            lvl[t] = idx
        weeks = {}
        for t in lvl:
            weeks.setdefault(G["week"][t], []).append(t)
        hi, lo = [0] * 5, [0] * 5
        n = 0
        for ts in weeks.values():
            if len(ts) != 5:
                continue
            n += 1
            hi[G["wday"][max(ts, key=lambda t: lvl[t])]] += 1
            lo[G["wday"][min(ts, key=lambda t: lvl[t])]] += 1
        out[name]["weekHigh"], out[name]["weekLow"] = hi, lo
        print("  每週收盤最高在：" + "、".join(f"週{WDN[i]} {hi[i] / n * 100:.0f}%" for i in range(5)) + "｜最低在：" + "、".join(f"週{WDN[i]} {lo[i] / n * 100:.0f}%" for i in range(5)) + f"（{n} 週；平均 20%）")
    return out


def v3():
    """第三輪：大盤多頭才做（加權在季線上）、每週哪一天進出、同產業上限、過熱不追"""
    bases = [{"elig": "nh", "score": "r20", "N": 5, "H": 20, "K": 20, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "r20", "N": 5, "H": 10, "K": 20, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "r20", "N": 3, "H": 10, "K": 12, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "rs", "N": 3, "H": 20, "K": 12, "ma": 0, "chk": 5}]
    tests = {"A 大盤": [], "B 星期": [], "C 產業上限／過熱": []}
    for i, b0 in enumerate(bases):
        for mkt, mma in [(False, 60)] + [(m, n) for m in (True, "exit") for n in (20, 60, 120)]:
            tests["A 大盤"].append({**b0, "base": i, "mkt": mkt, "mma": mma})
        for wd, weekly, px in itertools.product((0, 1, 2, 3, 4, "last"), (False, True), ("open", "close")):
            tests["B 星期"].append({**b0, "base": i, "mkt": True, "mma": 60, "wd": wd, "weekly": weekly, "px": px})
        for sc, ex in itertools.product((0, 1, 2), (0, 0.3, 0.5)):
            tests["C 產業上限／過熱"].append({**b0, "base": i, "mkt": True, "mma": 60, "seccap": sc, "ext": ex})
    allcfg = [c for v in tests.values() for c in v]
    with Pool(os.cpu_count() or 2) as pool:
        res = pool.map(_job, allcfg, chunksize=2)
    rows = [{**c, **s} for c, s in res]
    k = 0
    out = {}
    for name, cfgs in tests.items():
        rs = rows[k:k + len(cfgs)]
        k += len(cfgs)
        out[name] = rs
        print(f"■ {name}（4 組基準設定各測一遍；年化％／最大回撤％，三段；隨機挑年化）")
        for r in rs:
            tag = {"A 大盤": lambda r: f"{'不濾' if not r['mkt'] else ('只擋新倉' if r['mkt'] is True else '跌破全出清')}{'' if not r['mkt'] else ' MA' + str(r['mma'])}",
                   "B 星期": lambda r: f"週{WDN[r['wd']]}收盤檢查{'、只在這天進出' if r['weekly'] else ''}、{'當天收盤成交' if r['px'] == 'close' else '隔天開盤成交'}",
                   "C 產業上限／過熱": lambda r: f"同產業最多 {r['seccap'] or '不限'}、離 20 日線 > {int(r['ext'] * 100) or '—'}% 不買"}[name](r)
            print(f"  基準{r['base'] + 1} {tag}：" + "｜".join(f"{r[p]['cagr']:+.0f}/{r[p]['mdd']:.0f}" for p, _, _ in PARTS)
                  + f"｜全期 {r['all']['cagr']:+.0f}/{r['all']['mdd']:.0f}｜隨機 " + "/".join(f"{r['rand'][p]:+.0f}" for p, _, _ in PARTS) + f"｜{r['trades']} 筆")
    return out


def v4():
    """第四輪：大盤濾網改用櫃買指數？（加權／櫃買／兩個都在均線上／任一個／全股池等權指數）× MA20／60／120"""
    bases = [{"elig": "nh", "score": "r20", "N": 5, "H": 20, "K": 20, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "r20", "N": 5, "H": 10, "K": 20, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "r20", "N": 3, "H": 10, "K": 12, "ma": 0, "chk": 5},
             {"elig": "nh", "score": "rs", "N": 3, "H": 20, "K": 12, "ma": 0, "chk": 5}]
    t0 = next(i for i, d in enumerate(G["days"]) if d >= START)
    sl = slice(t0, None)
    tw, ot = G["bull_tw60"][sl], G["bull_otc60"][sl]
    print(f"■ 季線多頭的天數比例（{START} 起）：加權 {tw.mean() * 100:.0f}%、櫃買 {ot.mean() * 100:.0f}%、全股池等權 {G['bull_ew60'][sl].mean() * 100:.0f}%；"
          f"加權多頭但櫃買空頭 {(tw & ~ot).mean() * 100:.0f}%、櫃買多頭但加權空頭 {(~tw & ot).mean() * 100:.0f}%")
    cfgs = []
    for i, b in enumerate(bases):
        cfgs.append({**b, "base": i, "mkt": False, "mma": 60, "msrc": "tw", "px": "open"})
        for mkt, src, n, px in itertools.product((True, "exit"), ("tw", "otc", "both", "either", "ew"), (20, 60, 120), ("open", "mix")):
            if px == "mix" and (mkt is True or n != 60):
                continue
            cfgs.append({**b, "base": i, "mkt": mkt, "mma": n, "msrc": src, "px": px})
    with Pool(os.cpu_count() or 2) as pool:
        res = pool.map(_job, cfgs, chunksize=2)
    rows = [{**c, **s} for c, s in res]
    SRC = {"tw": "加權", "otc": "櫃買", "both": "加權且櫃買", "either": "加權或櫃買", "ew": "全股池等權"}
    print("■ 每組：三段 年化%／最大回撤%／夏普｜全期；最後是 4 組基準的平均")
    keyf = lambda r: (r["mkt"], r["msrc"], r["mma"], r["px"])  # noqa: E731
    groups = {}
    for r in rows:
        groups.setdefault(keyf(r), []).append(r)
    summ = []
    for k, rs in groups.items():
        mkt, src, n, px = k
        tag = "不濾" if not mkt else f"{SRC[src]} MA{n} {'只擋新倉' if mkt is True else '跌破全出清'}{'、收盤買開盤賣' if px == 'mix' else ''}"
        avg = lambda f: st.mean(f(r) for r in rs)  # noqa: E731
        line = (f"  {tag}：平均全期年化 {avg(lambda r: r['all']['cagr']):+.0f}%、回撤 {avg(lambda r: r['all']['mdd']):.0f}%、夏普 {avg(lambda r: r['all']['sharpe']):.2f}"
                f"｜三段夏普 " + "/".join(f"{avg(lambda r, p=p: r[p]['sharpe']):.2f}" for p, _, _ in PARTS)
                + "｜各基準夏普 " + "/".join(f"{r['all']['sharpe']:.2f}" for r in sorted(rs, key=lambda r: r["base"])))
        summ.append((avg(lambda r: r["all"]["sharpe"]), line))
    for _, line in sorted(summ, key=lambda x: -x[0]):
        print(line)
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
    if "--v4" in sys.argv:
        load()
        r4 = v4()
        (DATA / "research" / "momo_rotation_v4.json").write_text(json.dumps(_clean({"v4": r4}), ensure_ascii=False), encoding="utf-8")
    elif "--v3" in sys.argv:   # 第三輪（星期效應、大盤、產業上限）；結果另存
        load()
        wk = weekday_study()
        r3 = v3()
        (DATA / "research" / "momo_rotation_v3.json").write_text(json.dumps(_clean({"weekday": wk, "v3": r3}), ensure_ascii=False), encoding="utf-8")
    else:
        b, rows = main()
        rows2 = v2()
        (DATA / "research" / "momo_rotation.json").write_text(json.dumps(_clean({"bench": b, "rows": rows, "v2": rows2}), ensure_ascii=False), encoding="utf-8")
