#!/usr/bin/env python3
"""
現象掃描（多層交錯、先找現象再做策略；2026-12-17 使用者同意的新研究流程）

一次算一個「事件」之後多個時間點的報酬，再用第二、三層條件切開，找出樣本內穩定、夠大的格子。
只有通過的格子才值得寫 Spec 跑八步驗證（docs/BACKTEST_SOP.md）。

流程（寫死）：
  1 事件 EVENTS[名稱]：第 t 天收盤後才知道的條件（只用當時已知的資料）
  2 報酬（還原價）：隔天跳空（t 收→t+1 開；收在漲跌停的不算，因為收盤成交不到）、隔天開→收（＝持有 1 天）、t+1 開買到 t+h 收（h＝3、5、10、20）
  3 對照：同一天整個股池（20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元）的平均 → 超額＝事件 − 股池（扣掉大盤 beta，錘子線的教訓）
     每天先平均再跨日算 t（同一天的股票會一起漲跌）
  4 分層：單層每一組＋任兩層交叉；每層各組互補，所以「反過來」自動一起比；「不加條件」＝第 0 列
  5 現象門檻（只看樣本內 ≤ IS_END）：樣本內 ≥ 30 筆、超額 |t| ≥ 3、樣本內前後兩半同方向、超額 ≥ 成本門檻
     （隔天跳空／開→收：0.5%；3 天以上：1.5%）；樣本外只列出來驗證，不拿來挑
     2026-12-26 起多列「月 t」（按月分群）：10、20 天的持有期重疊，每天算的 t 太樂觀；只供判讀，不是門檻
  6 報告列出總共掃了幾格（多重比較），通過的格子依樣本內 t 排序
資料：research_px（yahoo_adj 還原日線，只有 Actions 有）；當沖比 dt_hist（2014 起）；融資 margin_stock(_hist)（2013 起）；融券 margin_stock_hist／recent（2013 起，short_* 事件用）；處置 disposal_hist（2012 起，disp_* 事件用）；除權 swing50/exright（2012 起，rights_*、stockdiv_ex 用）；融資買進 margin_stock_hist／recent（2013 起，mgate_* 事件反推融資資格）；三大法人 swing50/insti_*（2012-05 起，foreign_*、trust_*、frun_* 用）；發行股數 swing50/qfii（月底，2012 起，mcrowd_*、tcrowd_* 用）；注意股 swing50/notice（2012 起，lead_notice 用）；spill_* 用處置、融資、發行股數
輸出：data/research/phenomena/<事件>.json、docs/research/phenomena/<事件>.md
用法：python scripts/research_phenomena.py <事件> [<事件> ...]｜all｜list
"""
from __future__ import annotations

import glob
import gzip
import itertools
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402

G = N.G
IS_END = "2019-12-31"
OUTD = N.P.DATA / "research" / "phenomena"
DOCD = Path(__file__).resolve().parent.parent / "docs" / "research" / "phenomena"
HORIZONS = ["隔天跳空", "隔天開→收", "3 天", "5 天", "10 天", "20 天"]   # 「1 天」＝隔天開→收，不重複
COST_TH = {"隔天跳空": 0.5, "隔天開→收": 0.5, "3 天": 1.5, "5 天": 1.5, "10 天": 1.5, "20 天": 1.5}
T_MIN = 3.0
N_MIN = 30          # 樣本內至少幾筆才算
R20L = 0.20         # 龍頭 20 天漲幅門檻（lead_* 事件）


# ------------------------------------------------------------------ 資料
def _shift(x, k=1):
    y = np.full_like(x, np.nan)
    y[k:] = x[:-k]
    return y


def dt_ratio() -> np.ndarray:
    """當沖股數 ÷ 成交股數（同 research_ideas_20261217.dt_ratio；dt_hist 只存當沖買進 ≥ 3,000 萬的股票）"""
    if "DTR" in G:
        return G["DTR"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    V, VAL = G["V"], G["VAL"]
    R = np.full(G["C"].shape, np.nan)
    for f in sorted(glob.glob(str(N.P.DATA / "research" / "dt_hist" / "20*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            t = di.get(d)
            if t is None or not (v.get("tw") or v.get("tp")):
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                ub = 3e7 / VAL[t]
            R[t] = np.where(ub <= 0.05, 0.0, np.nan)
            for c, x in {**(v.get("tw") or {}), **(v.get("tp") or {})}.items():
                j = ci.get(c)
                if j is not None and V[t, j] > 0:
                    R[t, j] = min(1.0, x / V[t, j])
    G["DTR"] = R
    return R


def margin_bal() -> np.ndarray:
    """融資餘額（張）（同 research_ideas_20261215.margin(0)）"""
    if "MG0" in G:
        return G["MG0"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        p = N.P.DATA / "research" / f
        if not p.exists():
            continue
        z = json.load(gzip.open(p))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None:
                    M[t, j] = x[0]
    G["MG0"] = M
    return M


def short_bal() -> np.ndarray:
    """融券餘額（張）：margin_stock_hist（2013～2021-11-12）＋ margin_stock_recent（2021-11-15 起，每週六補）的第 5 欄。
    當天晚上才公布 → 最快 t+1 開盤能用，「隔天跳空」要在 t 收盤成交，做不到"""
    if "SH0" in G:
        return G["SH0"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        z = json.load(gzip.open(N.P.DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and len(x) > 4 and x[4] is not None:
                    M[t, j] = x[4]
    G["SH0"] = M
    return M


def margin_flow() -> tuple:
    """(前一天融資餘額, 當天現金償還)（張）：margin_stock_hist（2013～2021-11-12）＋ margin_stock_recent（2021-11-15 起），當天晚上才公布"""
    if "MFLOW" in G:
        return G["MFLOW"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M, R = np.full(G["C"].shape, np.nan), np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        z = json.load(gzip.open(N.P.DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None and x[3] is not None:
                    M[t, j], R[t, j] = x[0], x[3]
    G["MFLOW"] = (_shift(M), R)
    return G["MFLOW"]


def peer_ret() -> np.ndarray:
    """同族群「其他」股票當天平均漲跌（MoneyDJ 細分類；至少 4 檔其他成員、只算當天流動性夠的）；
    一檔屬於好幾個細分類時，取跌最多的那一個。⚠ 分類是 2026-12 的版本，拿來回測過去有前視偏差"""
    if "PEER" in G:
        return G["PEER"]
    z = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    U = N.liquid(False) & np.isfinite(N.feats()["r1"])
    r = np.where(U, N.feats()["r1"], 0.0)
    out = np.full(G["C"].shape, np.nan)
    groups = {tuple(sorted({ci[c] for c in lf["codes"] if c in ci})) for v in z.values() for lf in v["leaves"].values()}
    for g in sorted(groups):
        if len(g) < 5:
            continue
        js = list(g)
        n = U[:, js].sum(1)[:, None] - U[:, js]
        with np.errstate(invalid="ignore", divide="ignore"):
            m = np.where(n >= 4, (r[:, js].sum(1)[:, None] - r[:, js]) / n, np.nan)
        out[:, js] = np.fmin(out[:, js], m)
    G["PEER"] = out
    return out


def b(x) -> np.ndarray:
    return np.nan_to_num(x, nan=False).astype(bool)


# ------------------------------------------------------------------ 事件（第 t 天收盤後知道）
def _ev_hammer():
    O, H, L, C = G["O"], G["H"], G["L"], G["C"]
    F = N.feats()
    with np.errstate(invalid="ignore"):
        rng, body = H - L, np.abs(C - O)
        lo_b, hi_b = np.minimum(O, C), np.maximum(O, C)
        return ((lo_b - L >= 2 * body) & (lo_b >= L + 0.6 * rng) & (H - hi_b <= 0.1 * rng) & (rng >= 0.02 * G["REF"])
                & (F["r20"] <= -0.10) & (G["A"] < F["ma20"]))


def _crash_day(th: float = -0.015) -> np.ndarray:
    """加權指數當天跌幅 ≤ th（第 t 天收盤就知道）"""
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        twr = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    return np.nan_to_num(twr <= th, nan=False).astype(bool)


def _rally_day(th: float = 0.015) -> np.ndarray:
    """加權指數當天漲幅 ≥ th（第 t 天收盤就知道）"""
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        twr = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    return np.nan_to_num(twr >= th, nan=False).astype(bool)


def _rev_yoy() -> dict:
    """{營收月份: {代號: 年增率}}；revenue_hist（2011-01～2023-08）＋ data/fund/revenue（2023-09 起）（同 research_ideas_20261215.revenue_yoy）"""
    if "YOY" in G:
        return G["YOY"]
    rev = {}
    p = N.P.DATA / "research" / "revenue_hist.json"
    if p.exists():
        rev.update(json.loads(p.read_text(encoding="utf-8")))
    for fp in sorted((N.P.DATA / "fund" / "revenue").glob("20*.json")):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        rev[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
    G["YOY"] = {m: {c: v[0] / v[1] - 1 for c, v in d.items() if v and v[0] and v[1] and v[1] > 0} for m, d in rev.items()}
    return G["YOY"]


def _ev_rev_collapse(th: float = -0.20) -> np.ndarray:
    """營收月份 m 年增 ≤ th、前一個月年增 > 0（由正轉大幅衰退）。
    事件日＝m+1 月 10 日（含）以後第一個交易日（法定公布截止日，收盤時全部公司都已公布；很多公司更早公布 → 偏晚、偏保守）"""
    days, ci = G["days"], {c: j for j, c in enumerate(G["codes"])}
    yoy = _rev_yoy()
    E = np.zeros(G["C"].shape, bool)
    for m in sorted(yoy):
        y, mm = int(m[:4]), int(m[5:7])
        py, pm = (y, mm - 1) if mm > 1 else (y - 1, 12)
        ny, nm = (y, mm + 1) if mm < 12 else (y + 1, 1)
        d0 = f"{ny}-{nm:02d}-10"
        t = next((i for i, d in enumerate(days) if d >= d0), None)
        if t is None or days[t][:7] != d0[:7]:
            continue
        prev = yoy.get(f"{py}-{pm:02d}", {})
        for c, x in yoy[m].items():
            j = ci.get(c)
            if j is not None and x <= th and prev.get(c, -1) > 0:
                E[t, j] = True
    return E


def _ev_margin_call() -> np.ndarray:
    """融資斷頭：融資餘額 3 天減 ≥ 10%、還原價 3 天跌 ≥ 10%、3 天前融資 ≥ 500 張（融資餘額 t 晚上公布 → 最快 t+1 開盤）"""
    M, A = margin_bal(), G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        m3 = _shift(M, 3)
        return (M / m3 - 1 <= -0.10) & (A / _shift(A, 3) - 1 <= -0.10) & (m3 >= 500)


def _ev_short(kind: str) -> np.ndarray:
    """squeeze＝軋空回補：融券 3 天減 ≥ 30%、還原價 3 天漲 ≥ 10%、3 天前融券 ≥ 500 張
    trapped＝空單被套：融券 5 天增 ≥ 50%、還原價 5 天漲 ≥ 10%、今天融券 ≥ 500 張（5 天前可以是 0）"""
    S, A = short_bal(), G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        if kind == "squeeze":
            s3 = _shift(S, 3)
            return (S <= 0.7 * s3) & (A / _shift(A, 3) - 1 >= 0.10) & (s3 >= 500)
        return (S >= 1.5 * _shift(S, 5)) & (A / _shift(A, 5) - 1 >= 0.10) & (S >= 500)


def _ev_margin_redeem() -> np.ndarray:
    """融資大額現金償還：當天現償 ≥ 300 張、而且 ≥ 前一天融資餘額的 5%"""
    M0, R = margin_flow()
    with np.errstate(invalid="ignore"):
        return (R >= 300) & (R >= 0.05 * M0)


def margin_gate(idle: int = 40) -> dict:
    """融資資格的開關，從每天的融資買進張數反推（沒有官方名單歷史）；當天晚上才公布 → 最快 t+1 開盤
      reopen 恢復：以前可以融資，之後連續 ≥ idle（40）個有資料的交易日沒有任何融資買進，今天第一次又有（多半是淨值回到票面以上，集中在財報截止日後）
      first  初次：資料裡第一次有融資買進（新上市滿 6 個月才開放），而且那之前至少有 100 個交易日價格、60 天融資資料（避開資料起點）
      halt   取消：之前 20 天平均融資買進 ≥ 30 張、最近 10 天每天都有，接著連續 5 天有成交卻 0 張融資買進（第 5 天才算事件）
             ⚠ 5 天是為了避開停止過戶前的短暫停資（2013～2014 很多只停 3 天）；真正停資日比事件早 5 天，股價可能先反應過了"""
    if ("MGATE", idle) in G:
        return G[("MGATE", idle)]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    T, S = G["C"].shape
    B, has = np.zeros((T, S)), np.zeros(T, bool)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        z = json.load(gzip.open(N.P.DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        has[[t for t in rows if t is not None]] = True
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[1]:
                    B[t, j] = x[1]
    out = {k: np.zeros((T, S), bool) for k in ("first", "reopen", "halt")}
    ts = np.flatnonzero(has)                                        # 只在有融資資料的日子上數天數
    px = np.cumsum(np.isfinite(G["C"]), axis=0)
    for j in range(S):
        x, vol = B[ts, j], np.nan_to_num(G["V"][ts, j]) > 0
        on = np.flatnonzero(x > 0)
        if not len(on):
            continue
        if on[0] >= 60 and px[ts[on[0]], j] >= 100:
            out["first"][ts[on[0]], j] = True
        gap = np.diff(on)
        out["reopen"][ts[on[1:][gap > idle]], j] = True
        for i in on[:-1][gap > 5].tolist() + [int(on[-1])]:         # i＝最後一個有融資買進的日子
            if i >= 19 and i + 5 < len(ts) and x[i - 19:i + 1].mean() >= 30 and (x[i - 9:i + 1] > 0).all() and vol[i + 1:i + 6].all():
                out["halt"][ts[i + 5], j] = True
    with np.errstate(invalid="ignore"):                             # 平常就沒量的股票，40 天沒人融資買不代表被取消 → 到昨天為止的 20 日均成交也要 ≥ 5000 萬
        out["reopen"] &= N.feats()["val20p"] >= 5e7
    U = N.liquid(False)
    print("融資開關：", {k: (int(v.sum()), "股池內", int((v & U).sum()), "樣本內", int((v & U)[np.array(G["days"]) <= IS_END].sum())) for k, v in out.items()}, flush=True)
    G[("MGATE", idle)] = out
    return out


def shares_out() -> np.ndarray:
    """發行股數（千股）：前一個月底以前最新的一筆（swing50/qfii，每月最後交易日，2012 起）"""
    if "SHOUT" in G:
        return G["SHOUT"]
    import bisect
    ci = {c: j for j, c in enumerate(G["codes"])}
    S = np.full(G["C"].shape, np.nan)
    q = json.load(gzip.open(N.P.DATA / "research" / "swing50" / "qfii.json.gz"))
    qd = sorted(q)
    cur = np.full(len(ci), np.nan)
    k = 0
    for t, d in enumerate(G["days"]):
        k1 = bisect.bisect_left(qd, d)                              # 只用 < 今天的月底
        for m in qd[k:k1]:
            for c, x in q[m].items():
                if c in ci and x and x[0]:
                    cur[ci[c]] = x[0]
        k = k1
        S[t] = cur
    G["SHOUT"] = S
    return S


def _halted() -> np.ndarray:
    """近 40 天有 ≥ 3 天沒成交（停牌、減資換股票 → 股數對不上）"""
    off = np.cumsum(~(np.nan_to_num(G["V"]) > 0), axis=0)
    h = np.zeros(G["C"].shape, bool)
    h[40:] = (off[40:] - off[:-40]) >= 3
    return h


def margin_share() -> np.ndarray:
    """融資餘額 ÷ 發行股數（張 ÷ 千股）：融資 margin_stock_hist（2013～2021-11-12）＋ margin_stock_recent（2021-11-15 起）；
    發行股數用「前一個月底以前」最新的一筆（swing50/qfii，每月最後交易日）。融資當天晚上才公布 → 最快 t+1 開盤能用
    近 40 天有 ≥ 3 天沒成交（停牌、減資換股票，股數對不上）的日子不算"""
    if "MSHARE" in G:
        return G["MSHARE"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        z = json.load(gzip.open(N.P.DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, v in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None:
                    M[t, j] = x[0]
    S, halted = shares_out(), _halted()
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(halted, np.nan, M / S)
    G["MSHARE"] = np.where(R <= 0.5, R, np.nan)                     # > 50% 不可能，當成股數錯
    return G["MSHARE"]


def _ev_mcrowd(kind: str, th: float = 0.15) -> np.ndarray:
    """full＝融資擠滿：融資占股本今天第一次 ≥ th，前 60 天都沒有到過（那 60 天至少 55 天有資料）
    empty＝融資退潮：近 120 天最高曾 ≥ th，今天第一次降到那個最高點的一半以下（前 20 天都還沒低於一半）"""
    R = margin_share()
    hi60, n60 = N.P.rmax(R, 60, 1), N.P.rmean(np.isfinite(R).astype(float), 60, 60) * 60      # rmax 不含今天；n60 含今天
    with np.errstate(invalid="ignore"):
        if kind == "full":
            return b(R >= th) & b(hi60 < th) & b(n60 >= 56)
        pk = N.P.rmax(R, 120, 60)
        low = b(pk >= th) & b(R <= 0.5 * pk)
        was = N.P.rmax(low.astype(float), 20, 20)
        return low & b(was == 0)


def trust_hold() -> tuple:
    """投信近 60 天、近 5 天合計買賣超 ÷ 發行股數（張 ÷ 千股）；沒有法人資料的日子當 0，60 天要有 ≥ 55 天資料。收盤後公布 → 最快 t+1 開盤能用"""
    if "THOLD" in G:
        return G["THOLD"]
    X, S = insti_net(1), shares_out()
    n = N.P.rmean(np.isfinite(X).astype(float), 60, 60) * 60
    c = np.cumsum(np.nan_to_num(X), axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = (n >= 54.5) & ~_halted()
        G["THOLD"] = tuple(np.where(ok, (c - np.nan_to_num(_shift(c, k))) / S, np.nan) for k in (60, 5))
    return G["THOLD"]


def _ev_tcrowd(kind: str, th: float = 0.05, out: float = 0.005) -> np.ndarray:
    """full＝投信擠滿：近 60 天合計買超第一次 ≥ 股本 th（前 60 天都沒到過）
    exit＝投信撤退：近 40 天內曾 ≥ th，今天第一次出現「近 5 天合計賣超 ≥ 股本 out」（前 20 天都沒有這個狀態）"""
    q60, q5 = trust_hold()
    hi = N.P.rmax(q60, 60, 40)                                      # 不含今天
    with np.errstate(invalid="ignore"):
        if kind == "full":
            return b(q60 >= th) & b(hi < th)
        s = b(N.P.rmax(q60, 40, 30) >= th) & b(q5 <= -out)
        return s & b(N.P.rmax(s.astype(float), 20, 20) == 0)


def insti_net(k: int) -> np.ndarray:
    """法人當天買賣超（張）：k＝0 外資、1 投信。swing50/insti_*（2012-05-02 起；檔案省略全部是 0 的股票 → 有資料的日子補 0）；收盤後公布 → 最快 t+1 開盤能用"""
    if ("INSTI", k) in G:
        return G[("INSTI", k)]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    X = [np.full(G["C"].shape, np.nan) for _ in range(2)]
    for f in sorted((N.P.DATA / "research" / "swing50").glob("insti_*.json.gz")):
        for d, v in json.load(gzip.open(f)).items():
            t = di.get(d)
            if t is None or not v:
                continue
            for q in (0, 1):
                X[q][t] = 0.0
            for c, x in v.items():
                j = ci.get(c)
                if j is not None:
                    X[0][t, j], X[1][t, j] = x[0], x[1]
    G[("INSTI", 0)], G[("INSTI", 1)] = X
    return G[("INSTI", k)]


def insti_share(k: int) -> np.ndarray:
    """法人買賣超 ÷ 當天成交量；絕對值 > 100% 的多半是盤後鉅額轉讓，不是在市場上倒貨 → 不算"""
    with np.errstate(invalid="ignore", divide="ignore"):
        x = insti_net(k) * 1000 / G["V"]
        return np.where(np.abs(x) <= 1, x, np.nan)


def insti_day(k: int, side: int) -> np.ndarray:
    """法人「整體」大賣（side −1）／大買（+1）的日子：股池合計買賣超金額 ÷ 股池成交值，落在自己前 250 天（不含今天）的最低／最高 20%"""
    U, X = N.liquid(False), insti_net(k) * 1000 * G["C"]
    ok = np.isfinite(X).any(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        s = np.where(ok, np.nansum(np.where(U, X, 0), axis=1) / np.nansum(np.where(U, G["VAL"], 0), axis=1), np.nan) * side
    out = np.zeros(len(s), bool)
    for t in range(1, len(s)):
        h = s[max(0, t - 250):t]
        h = h[np.isfinite(h)]
        out[t] = len(h) >= 120 and np.isfinite(s[t]) and s[t] >= np.quantile(h, 0.8)
    return out


def _ev_insti(k: int, side: int, share: float) -> np.ndarray:
    """法人單日急著賣（side −1）／急著買（+1）：買賣超占成交量 ≥ share、股價同方向 ≥ 3%"""
    with np.errstate(invalid="ignore"):
        return (insti_share(k) * side >= share) & (N.feats()["r1"] * side >= 0.03)


def _ev_drop(kind: str) -> np.ndarray:
    """個股當天跌 ≥ 4%、加權當天跌幅 < 1%（不是大盤急殺）；group＝同族群其他股票平均也跌 ≥ 3%；solo＝同族群平均跌幅 < 1%"""
    calm = ~_crash_day(-0.01)[:, None]
    p = peer_ret()
    with np.errstate(invalid="ignore"):
        return calm & (N.feats()["r1"] <= -0.04) & ((p <= -0.03) if kind == "group" else (p > -0.01))


def _disposals() -> list:
    """歷史處置（data/research/disposal_hist.json，scripts/research_disposal_hist.py 抓的）
    → [(j, 處置前最後一個交易日, 第一個處置交易日, 最後一個處置交易日, 撮合分鐘, 公布日)]；迄日超過資料最後一天的不算"""
    if "DISP" in G:
        return G["DISP"]
    import bisect
    days, ci = G["days"], {c: j for j, c in enumerate(G["codes"])}
    p = N.P.DATA / "research" / "disposal_hist.json"
    out = []
    for mk, c, ann, a, z, mins, cnt in json.loads(p.read_text(encoding="utf-8"))["rows"]:
        j = ci.get(c)
        i0, i1 = bisect.bisect_left(days, a), bisect.bisect_right(days, z) - 1
        if j is None or i0 < 1 or i1 < i0 or z > days[-1]:
            continue
        out.append((j, i0 - 1, i0, i1, mins, ann or days[i0 - 1]))
    G["DISP"] = out
    return out


def _disp_mark(kind: str) -> tuple:
    """kind：enter＝處置前最後一個交易日（當晚公布，隔天開始處置）；pre3＝最後處置日往前 3 個交易日；release＝最後一個處置日（隔天恢復正常交易）
    pre3／release 排除「當天收盤已經知道會接著處置」的（公布日 < 當天、期間蓋到出關後第一天）；當天晚上才公布再處置的留著（收盤時還不知道）
    回傳 (事件, 處置開始到當天的還原報酬, 撮合分鐘)"""
    if ("DM", kind) in G:
        return G[("DM", kind)]
    days, A = G["days"], G["A"]
    E, R, M = np.zeros(A.shape, bool), np.full(A.shape, np.nan), np.full(A.shape, np.nan)
    by = {}
    for x in _disposals():
        by.setdefault(x[0], []).append(x)
    again = 0
    for j, xs in by.items():
        for _, ib, i0, i1, mins, ann in xs:
            t = {"enter": ib, "pre3": i1 - 3, "release": i1}[kind]
            if kind != "enter":
                if t < i0:
                    continue
                cover = [y for y in xs if y[2] <= i1 + 1 <= y[3]]
                if any(y[5] < days[t] for y in cover):
                    continue
                again += bool(cover)
            E[t, j] = True
            M[t, j] = np.nan if mins is None else mins
            R[t, j] = (A[t, j] / A[ib, j] - 1) if kind != "enter" else (A[t, j] / A[t - 5, j] - 1 if t >= 5 else np.nan)
    print(kind, "事件", int(E.sum()), "其中當天收盤後才公布再處置（留著）", again, flush=True)
    G[("DM", kind)] = (E, R, M)
    return G[("DM", kind)]


def _leaders(kind: str) -> list:
    """龍頭事件 [(t, j)]，都要求龍頭到 t 為止 20 天漲 ≥ 20%（漲上來才被關）：
    enter＝處置前最後一個交易日（公布日 ≤ t 才算，t 當晚前就知道）；free＝最後一個處置日（沿用 _disp_mark 的規則，r20 用處置前最後一天的）；
    notice＝對照：t 當晚被列注意、近 10 天沒列過、當時沒在處置中、t+1 起 5 天內也沒開始處置
           ⚠ 「之後 5 天沒被處置」是事後才知道的，只能當對照組、不能拿來交易"""
    if ("LEAD", kind) in G:
        return G[("LEAD", kind)]
    r20, days, D = N.feats()["r20"], G["days"], _disposals()
    if kind == "notice":
        T, S = G["C"].shape
        dis = np.zeros((T, S), bool)
        for j, ib, i0, i1, _, _ in D:
            dis[max(0, ib - 5):i1 + 1, j] = True
        ci, last, out = {c: j for j, c in enumerate(G["codes"])}, {}, []
        for _, c, d in sorted(json.load(gzip.open(N.P.DATA / "research" / "swing50" / "notice.json.gz")), key=lambda x: x[2]):
            t, j = G["di"].get(d), ci.get(c)
            if t is None or j is None:
                continue
            if t - last.get(j, -99) > 10 and not dis[t, j] and r20[t, j] >= R20L:
                out.append((t, j))
            last[j] = t
    else:
        free = _disp_mark("release")[0]
        out = sorted({(ib if kind == "enter" else i1, j) for j, ib, i0, i1, _, ann in D
                      if r20[ib, j] >= R20L and (ann <= days[ib] if kind == "enter" else free[i1, j])})
    print("龍頭", kind, len(out), "樣本內", sum(days[t] <= IS_END for t, _ in out), flush=True)
    G[("LEAD", kind)] = out
    return out


def _in_disposal() -> np.ndarray:
    """第 t 天收盤後已知「明天在處置中」的股票（含當晚剛公布的）"""
    D = np.zeros(G["C"].shape, bool)
    days = G["days"]
    for j, ib, i0, i1, _, ann in _disposals():
        for t in range(ib, i1):
            if ann <= days[t]:
                D[t, j] = True
    return D


def peer_mark(kind: str, k: int = 5, n: int = 60, cmin: float = 0.4) -> tuple:
    """龍頭的同伴：到 t 為止 n 天「扣掉當天股池平均」的漲跌，和龍頭相關最高的 k 檔、相關 ≥ cmin（只用當時的資料，沒有現在的族群分類）；
    同伴自己明天在處置中的不算。回傳 (事件, 龍頭 20 日均成交值, 龍頭 20 天漲幅)；一檔是好幾個龍頭的同伴時取成交值最大的龍頭"""
    key = ("PEERM", kind, k, n, cmin)
    if key in G:
        return G[key]
    F, U = N.feats(), N.liquid(False)
    r = np.where(np.isfinite(F["r1"]) & ~G["BAD"], F["r1"], np.nan)
    with np.errstate(invalid="ignore"):
        ub = U & np.isfinite(r)
        x = r - (np.where(ub, r, 0).sum(1) / np.maximum(ub.sum(1), 1))[:, None]
    disp = _in_disposal()
    E, LV, LR = np.zeros(r.shape, bool), np.full(r.shape, np.nan), np.full(r.shape, np.nan)
    by, cs, npeer = {}, [], []
    for t, j in _leaders(kind):
        by.setdefault(t, []).append(j)
    for t, js in by.items():
        if t < n:
            continue
        w = x[t - n + 1:t + 1]
        good = np.isfinite(w).sum(0) >= 0.9 * n
        z = np.nan_to_num(w)
        z = (z - z.mean(0)) / np.maximum(z.std(0), 1e-9)
        pool = U[t] & good & ~disp[t]
        pool[js] = False
        for j in js:
            if not good[j]:
                continue
            c = np.where(pool, z.T @ z[:, j] / n, -9)
            top = [q for q in np.argsort(-c, kind="stable")[:k] if c[q] >= cmin]
            npeer.append(len(top))
            for q in top:
                cs.append(c[q])
                if not E[t, q] or F["val20"][t, j] > LV[t, q]:
                    LV[t, q], LR[t, q] = F["val20"][t, j], F["r20"][t, j]
                E[t, q] = True
    print("同伴", kind, "事件", int(E.sum()), "每個龍頭平均", float(np.mean(npeer or [0])), "檔，相關中位", float(np.median(cs or [0])), flush=True)
    G[key] = (E, LV, LR)
    return G[key]


def _limit_chain(up: bool) -> tuple:
    """連續收漲停（up）／收跌停的天數；回傳 (到前一天為止的連鎖天數, 連鎖 ≥ 2 天且今天沒有再收在同一邊＝打開)
    價格不可信（BAD）的日子連鎖歸零，打開那天也不算（剛上市沒有漲跌幅、減資恢復交易）"""
    k = ("CHAIN", up)
    if k in G:
        return G[k]
    F, C = N.feats(), G["C"]
    with np.errstate(invalid="ignore"):
        hit = b(C >= F["lu"]) if up else b(C <= F["ld"])
    hit &= ~G["BAD"]
    n = np.zeros(C.shape)
    for t in range(1, len(C)):
        n[t] = np.where(hit[t], n[t - 1] + 1, 0)
    p = np.nan_to_num(_shift(n), nan=0.0)
    G[k] = (p, (p >= 2) & ~hit & ~G["BAD"])
    return G[k]


# ---- 2027-01-02：賣不掉／買不到的錢溢出到同伴
def limit_peers(up: bool, k: int = 5, n: int = 60, cmin: float = 0.4) -> dict:
    """當天收漲停（up）／收跌停的股票，和它到 t 為止 n 天走勢（扣掉當天股池平均）最像的 k 檔、相關 ≥ cmin（同 peer_mark 的算法）；
    同伴自己當天收漲跌停、或明天在處置中的不算。來源股要在股池內、明天不在處置中。
    回傳 E＝事件、LOCK＝來源裡至少一檔量縮鎖死（量 < 20 日均量，想交易的人多半沒成交）、MG＝來源融資占股本的最大值、N＝來源檔數"""
    key = ("LPEER", up, k, n, cmin)
    if key in G:
        return G[key]
    F, U, C = N.feats(), N.liquid(False), G["C"]
    r = np.where(np.isfinite(F["r1"]) & ~G["BAD"], F["r1"], np.nan)
    with np.errstate(invalid="ignore"):
        ub = U & np.isfinite(r)
        x = r - (np.where(ub, r, 0).sum(1) / np.maximum(ub.sum(1), 1))[:, None]
        hu, hd = b(C >= F["lu"]), b(C <= F["ld"])
        thin = b(G["V"] < F["v20p"])
    disp, MS = _in_disposal(), np.nan_to_num(margin_share())
    src = (hu if up else hd) & U & ~disp
    out = {"E": np.zeros(r.shape, bool), "LOCK": np.zeros(r.shape, bool), "MG": np.zeros(r.shape), "N": np.zeros(r.shape, int)}
    ns, cs = 0, []
    for t in np.flatnonzero(src.any(1)):
        if t < n:
            continue
        w = x[t - n + 1:t + 1]
        good = np.isfinite(w).sum(0) >= 0.9 * n
        z = np.nan_to_num(w)
        z = (z - z.mean(0)) / np.maximum(z.std(0), 1e-9)
        js = np.flatnonzero(src[t] & good)
        pool = np.flatnonzero(U[t] & good & ~disp[t] & ~hu[t] & ~hd[t])
        if not len(js) or not len(pool):
            continue
        Q = z[:, js].T @ z[:, pool] / n
        ns += len(js)
        for j, c in zip(js, Q):
            for q in np.argsort(-c, kind="stable")[:k]:
                if c[q] < cmin:
                    break
                p = pool[q]
                cs.append(c[q])
                out["E"][t, p] = True
                out["LOCK"][t, p] |= thin[t, j]
                out["MG"][t, p] = max(out["MG"][t, p], MS[t, j])
                out["N"][t, p] += 1
    print("漲停" if up else "跌停", "來源", ns, "同伴事件", int(out["E"].sum()), "相關中位", float(np.median(cs or [0])), flush=True)
    G[key] = out
    return out


def _rights() -> dict:
    """除權事件（data/research/swing50/exright.json.gz：證交所 TWT49U、櫃買 exDailyQ，2012 起）→ {"rights": [(除權日索引, j, 認股權價值 ÷ 前收)], "stock": [(除權日索引, j, 配股率)]}
    現金增資（原股東要付錢認購）：櫃買有現增股數欄位直接用；證交所沒有欄位 → 用「開盤競價基準不等於除權參考價（差 > 1 個 tick）」判斷
    （現增除權時交易所不調開盤基準；拿櫃買有欄位的資料驗證：抓到的 526 筆全對、漏 77 筆，漏的多半是 2018～2019 櫃買沒給價格）
    無償配股（不用付錢，對照組）：只算純除權、沒有現增、配股率 ≥ 5%。Yahoo 還原價不含認股權價值 → 持有期跨過除權日的報酬會少算這一塊"""
    if "RIGHTS" in G:
        return G["RIGHTS"]
    import re
    num = lambda x: float(str(x).strip().replace(",", "")) if re.match(r"^\s*-?[\d,.]+\s*$", str(x)) else 0.0  # noqa: E731
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    z = json.load(gzip.open(N.P.DATA / "research" / "swing50" / "exright.json.gz"))
    out, seen = {"rights": [], "stock": []}, set()
    for mk in ("tw", "tp"):
        for blk in z[mk]:
            for r in blk["rows"]:
                d = dict(zip(blk["fields"], r))
                c = d.get("代號") or d.get("股票代號")
                y, m, dd = re.findall(r"\d+", d.get("除權息日期") or d.get("資料日期"))[:3]
                t, j = di.get(f"{int(y) + 1911}-{int(m):02d}-{int(dd):02d}"), ci.get(c)
                if t is None or j is None or t < 1 or (t, j) in seen:
                    continue
                seen.add((t, j))
                base, ref = num(d.get("開始交易基準價") or d.get("開盤競價基準")), num(d["除權息參考價"])
                pc = num(d["除權息前收盤價"]) or G["C"][t - 1, j]
                if mk == "tp":
                    k = num(d["按持股比例仟股認購"]) / 1000
                    pay = num(d["現金增資股數"]) > 0 and num(d["原股東認購股數"]) > 0
                    val = (pc - num(d["現金增資認購價"])) * k / (1 + k) / pc if pay else 0.0
                else:
                    tick = 0.01 if base < 10 else 0.05 if base < 50 else 0.1 if base < 100 else 0.5 if base < 500 else 1 if base < 1000 else 5
                    pay = abs(base - ref) > 1.01 * tick
                    val = (base - ref) / pc if pay else 0.0
                if pay:
                    out["rights"].append((t, j, val))
                elif d["權/息"] in ("權", "除權") and ref > 0 and pc / ref - 1 >= 0.05:
                    out["stock"].append((t, j, pc / ref - 1))
    G["RIGHTS"] = out
    return out


def _ev_rights(kind: str, lag: int = 0) -> np.ndarray:
    """除權日往後 lag 個交易日（負數＝往前）"""
    E = np.zeros(G["C"].shape, bool)
    for t, j, _ in _rights()[kind]:
        if 0 <= t + lag < len(E):
            E[t + lag, j] = True
    return E


def _mom(q: float = 0.05, top: float = 0.10, tw: float = -0.015) -> dict:
    """強勢股（弱勢股）集體反轉日：
    強勢股 W＝到昨天為止 60 天漲幅在股池前 10%、弱勢股 Z＝後 10%（都只用昨天以前的資料，今天的漲跌不影響名單）
    ws＝W 今天平均漲跌 − 股池今天平均漲跌；平倉日＝ws 落在自己前 250 天（不含今天）最低 5%、加權當天跌幅 < 1.5%（排除大盤急殺，已經測過）
    平常日＝ws ≥ 前 250 天中位數；全部收盤就算得出來 → 最快 t+1 開盤能做
    q、top、tw：最低幾 %、強弱勢各取幾 %、加權跌幅上限（掃描用預設值，換值只給策略的鄰近參數用）"""
    key = ("MOM", q, top, tw)
    if key in G:
        return G[key]
    F = N.feats()
    Up, r60p, r1 = N.prev(N.liquid(False)), _shift(F["r60"]), F["r1"]
    ok = Up & np.isfinite(r60p) & np.isfinite(r1) & ~G["BAD"]
    T = len(G["days"])
    W, Z, ws = np.zeros(ok.shape, bool), np.zeros(ok.shape, bool), np.full(T, np.nan)
    for t in range(T):
        js = np.flatnonzero(ok[t])
        if len(js) < 100:
            continue
        lo, hi = np.quantile(r60p[t, js], [top, 1 - top])
        W[t, js[r60p[t, js] >= hi]] = True
        Z[t, js[r60p[t, js] <= lo]] = True
        ws[t] = r1[t, W[t]].mean() - r1[t, js].mean()
    un, calm = np.zeros(T, bool), np.zeros(T, bool)
    for t in range(1, T):
        h = ws[max(0, t - 250):t]
        h = h[np.isfinite(h)]
        if len(h) >= 120 and np.isfinite(ws[t]):
            un[t], calm[t] = ws[t] <= np.quantile(h, q), ws[t] >= np.median(h)
    un &= ~_crash_day(tw)
    d = np.array(G["days"])
    print("強勢股平倉日", int(un.sum()), "樣本內", int((un & (d <= IS_END)).sum()), "樣本外", int((un & (d > IS_END)).sum()),
          "當天強勢股減股池平均%", float(np.nanmean(ws[un]) * 100), "最近", d[un][-5:].tolist(), flush=True)
    G[key] = {"W": W, "Z": Z, "ws": ws, "unwind": un, "calm": calm}
    return G[key]


def _ev_mom(kind: str) -> np.ndarray:
    """win＝平倉日跌 ≥ 3% 的強勢股；solo＝對照：平常日跌 ≥ 3% 的強勢股；lose＝平倉日漲 ≥ 3% 的弱勢股"""
    M, r1 = _mom(), N.feats()["r1"]
    with np.errstate(invalid="ignore"):
        if kind == "lose":
            return M["unwind"][:, None] & M["Z"] & (r1 >= 0.03)
        return M["calm" if kind == "solo" else "unwind"][:, None] & M["W"] & (r1 <= -0.03)


# ---- 2027-01-03：法人的大單分很多天下，什麼時候下完
def insti_run(k: int, side: int, days: int = 8, cum: float = 1.0) -> dict:
    """法人（k＝0 外資、1 投信）連續同方向買賣超（side −1 賣、+1 買）；當天傍晚公布 → 最快 t+1 開盤能用
      n、q＝到今天為止連續幾天、合計幾張（占這一串開始前一天的 20 日均量幾倍）；px＝這一串期間的還原漲跌（從開始前一天收盤算到 t）
      on ＝還在下單：今天第一次同時滿足「連續 ≥ days 天、合計 ≥ cum 倍均量」
      end＝下完了：到昨天為止滿足上面兩項，今天第一次反方向（買賣超剛好 0、或缺資料，不算反方向，也不算結束事件，這一串作廢）
    買賣超占當天成交量 > 100%（盤後鉅額轉讓）的那天也作廢"""
    key = ("IRUN", k, side, days, cum)
    if key in G:
        return G[key]
    X, A, v20 = insti_net(k) * side, G["A"], N.feats()["v20"] / 1000
    good = np.isfinite(X) & np.isfinite(insti_share(k)) & ~G["BAD"]
    T, S = X.shape
    n, q, base, vb = np.zeros(S), np.zeros(S), np.full(S, np.nan), np.full(S, np.nan)
    done = np.zeros(S, bool)                                        # 這一串已經滿足過（on 只算第一天）
    out = {"on": np.zeros((T, S), bool), "end": np.zeros((T, S), bool), "px": np.full((T, S), np.nan), "len": np.zeros((T, S)), "size": np.full((T, S), np.nan)}
    for t in range(1, T):
        same, opp = good[t] & (X[t] > 0), good[t] & (X[t] < 0)
        with np.errstate(invalid="ignore", divide="ignore"):
            out["end"][t] = opp & done
            px = A[t] / base - 1
            out["px"][t] = np.where(out["end"][t], px, np.nan)
            out["len"][t], out["size"][t] = n, q / vb
            new = same & (n == 0)
            base, vb = np.where(new, A[t - 1], base), np.where(new, v20[t - 1], vb)
            n, q = np.where(same, n + 1, 0), np.where(same, q + np.nan_to_num(X[t]), 0)
            hit = same & (n >= days) & (q >= cum * vb)
            on = hit & ~done
            out["on"][t] = on
            out["px"][t] = np.where(on, A[t] / base - 1, out["px"][t])
            out["len"][t], out["size"][t] = np.where(on, n, out["len"][t]), np.where(on, q / vb, out["size"][t])
            done = same & (done | hit)
    U, d = N.liquid(False), np.array(G["days"])
    for w in ("on", "end"):
        e = out[w] & U
        print("法人連續", ("外資", "投信")[k], "賣" if side < 0 else "買", w, "股池內", int(e.sum()), "樣本內", int(e[d <= IS_END].sum()),
              "天數中位", float(np.median(out["len"][e])) if e.any() else None, "合計占均量中位", float(np.nanmedian(out["size"][e])) if e.any() else None,
              "期間漲跌中位%", float(np.nanmedian(out["px"][e]) * 100) if e.any() else None, flush=True)
    G[key] = out
    return out


def _extra_layers(name: str) -> dict:
    """只有某些事件才有的分層（處置：撮合間隔、處置期間漲跌；連續漲跌停打開：連鎖天數、打開當天紅黑、當天量）"""
    if name.startswith("lock_"):
        p = _limit_chain(name == "lock_up_open")[0]
        with np.errstate(invalid="ignore"):
            vr = G["V"] / N.feats()["v20p"]
            return {"連鎖天數": {"剛好 2 天": p == 2, "≥ 3 天": p >= 3},
                    "打開當天": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])},
                    "打開當天量": {"≥ 3 倍均量": b(vr >= 3), "< 3 倍均量": b(vr < 3)}}
    if name.startswith("short_"):
        S, M = short_bal(), margin_bal()
        k = 3 if name == "short_squeeze" else 5
        with np.errstate(invalid="ignore", divide="ignore"):
            pk = np.fmax(S, _shift(S, k))                  # 事件前後較高的那個（軋空看回補前、被套看今天）
            q = pk / M
            out = {"券資比": {"≥ 20%": b(q >= 0.2), "< 20%": b(q < 0.2)},
                   "當天 K 棒": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])}}
            if name == "short_squeeze":                    # 融券幾乎歸零＝多半是股東會／除權息前規定要還；還剩很多＝自己認賠
                r = S / _shift(S, 3)
                out["回補後融券剩"] = {"≤ 10%（多半是強制回補）": b(r <= 0.1), "> 10%（自願認賠）": b(r > 0.1)}
        return out
    if name.startswith("mom_"):
        r1, v = N.feats()["r1"], G["V"] / np.where(N.feats()["v20p"] > 0, N.feats()["v20p"], np.nan)
        c = np.cumsum(_mom()["unwind"])
        again = (c - np.r_[np.zeros(11), c[:-11]]) - _mom()["unwind"] > 0      # 前 10 天（不含今天）已經有過平倉日
        again = again[:, None] & np.ones(r1.shape, bool)
        with np.errstate(invalid="ignore"):
            return {"當天幅度": {"≥ 6%": b(np.abs(r1) >= 0.06), "3～6%": b(np.abs(r1) < 0.06)},
                    "當天量": {"≥ 1.5 倍均量": b(v >= 1.5), "< 1.5 倍均量": b(v < 1.5)},
                    "前 10 天": {"已經有過平倉日": again, "第一次": ~again}}
    if name == "margin_redeem":
        M0, R = margin_flow()
        q = _ev_margin_redeem() & N.liquid(False)
        seen = np.zeros(q.shape, bool)
        for d in range(1, 21):
            seen[d:] |= q[:-d]
        with np.errstate(invalid="ignore", divide="ignore"):
            return {"還款占融資": {"5～10%": b((R / M0 >= 0.05) & (R / M0 < 0.10)), "≥ 10%": b(R / M0 >= 0.10)},
                    "近 20 天": {"第一次大額還款": ~seen, "20 天內還過": seen},
                    "當天 K 棒": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])}}
    if name.startswith("lead_"):
        _, LV, LR = peer_mark(name[5:])
        with np.errstate(invalid="ignore"):
            gap = N.feats()["r20"] - LR
            return {"龍頭成交值": {"龍頭 ≥ 10 億": b(LV >= 1e9), "龍頭 < 10 億": b(LV < 1e9)},
                    "比龍頭": {"落後龍頭 ≥ 20%": b(gap <= -0.20), "跟上龍頭": b(gap > -0.20)},
                    "同伴當天": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])}}
    if name in ("spill_dn", "spill_up"):
        up = name == "spill_up"
        X, r1, tw = limit_peers(up), N.feats()["r1"], G["TW"]
        with np.errstate(invalid="ignore"):
            same = b(r1 >= 0.02) if up else b(r1 <= -0.02)
            d = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
            big = (b(d >= 0.015) if up else b(d <= -0.015))[:, None] & np.ones(r1.shape, bool)
        w, a = ("漲停", "漲") if up else ("跌停", "跌")
        return {f"{w}股的量": {"量縮鎖死（< 均量）": X["LOCK"], "有量（≥ 均量）": ~X["LOCK"]},
                f"{w}股融資占股本": {"≥ 5%": X["MG"] >= 0.05, "< 5%": X["MG"] < 0.05},
                "同伴當天": {f"已經跟{a} ≥ 2%": same, f"還沒跟{a}": ~same},
                "大盤當天": {f"急{a} ≥ 1.5%": big, f"沒有急{a}": ~big}}
    if name.startswith("frun_"):
        side = -1 if "sell" in name else 1
        R, q, o = insti_run(0, side), insti_share(0) * -side, insti_net(1)
        with np.errstate(invalid="ignore"):
            px = R["px"] * side                                     # 順著外資方向走了多少
            out = {"連續期間股價": {"順著外資走 ≥ 10%": b(px >= 0.10), "沒有 10%": b(px < 0.10)},
                   "合計占均量": {"≥ 2 倍": b(R["size"] >= 2), "1～2 倍": b(R["size"] < 2)},
                   "投信同一天": {"投信買超": b(o > 0), "投信賣超或沒動": b(o <= 0)}}
            if name.endswith("_end"):
                out["今天反手"] = {"≥ 成交量 5%": b(q >= 0.05), "< 成交量 5%": b(q < 0.05)}
        return out
    if name.startswith("mgate_"):
        with np.errstate(invalid="ignore"):
            out = {"前 5 天": {"前 5 天漲": b(N.feats()["r5"] > 0), "前 5 天跌": b(N.feats()["r5"] <= 0)}}
        if name == "mgate_open":
            out["開放原因"] = {"初次開放（新上市）": margin_gate()["first"], "恢復（曾被取消）": margin_gate()["reopen"]}
        return out
    if name in ("tcrowd_full", "tcrowd_exit"):
        dd, o = G["A"] / N.P.rmax(G["A"], 60, 40) - 1, insti_net(0)
        with np.errstate(invalid="ignore"):
            return {"離 60 天高點": {"≤ 5%": b(dd > -0.05), "跌超過 5%": b(dd <= -0.05)},
                    "外資同一天": {"外資買超": b(o > 0), "外資賣超或沒動": b(o <= 0)}}
    if name in ("mcrowd_full", "mcrowd_empty"):
        R = margin_share()
        with np.errstate(invalid="ignore", divide="ignore"):
            if name == "mcrowd_full":
                up = R - _shift(R, 20)
                return {"融資 20 天增加": {"≥ 股本 5%（急）": b(up >= 0.05), "< 股本 5%（慢）": b(up < 0.05)},
                        "當天 K 棒": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])}}
            dd = G["A"] / N.P.rmax(G["A"], 120, 60) - 1
            return {"離 120 天高點": {"跌 ≥ 30%": b(dd <= -0.30), "跌 < 30%": b(dd > -0.30)},
                    "當天 K 棒": {"收紅（收 > 開）": b(G["C"] > G["O"]), "收黑或平": b(G["C"] <= G["O"])}}
    if name in ("group_drop", "solo_drop"):
        with np.errstate(invalid="ignore"):
            v = G["V"] / N.feats()["v20p"]
            return {"當天量": {"≥ 2 倍均量": b(v >= 2), "< 2 倍均量": b(v < 2)},
                    "收盤": {"收跌停": b(G["C"] <= N.feats()["ld"]), "沒收跌停": b(G["C"] > N.feats()["ld"])}}
    if name in ("foreign_dump", "foreign_grab", "trust_dump"):
        k, side = (1 if name == "trust_dump" else 0), (1 if name == "foreign_grab" else -1)
        me, other, act = ("投信", "外資", "賣") if k else ("外資", "投信", "買" if side > 0 else "賣")
        d, o = insti_day(k, side)[:, None] & np.ones(G["C"].shape, bool), insti_net(1 - k)
        with np.errstate(invalid="ignore"):
            return {f"{me}整體": {f"{me}整體大{act}日": d, f"{me}整體沒有大{act}": ~d},
                    f"{other}同一天": {f"{other}買超": b(o > 0), f"{other}賣超或沒動": b(o <= 0)}}
    if name.startswith("rights_"):
        X = np.full(G["C"].shape, np.nan)
        lag = {"rights_pre": -6, "rights_ex": 0, "rights_late": 20}[name]
        for t, j, v in _rights()["rights"]:
            if 0 <= t + lag < len(X):
                X[t + lag, j] = v
        with np.errstate(invalid="ignore"):
            return {"認股權價值": {"≥ 前收 2%": b(X >= 0.02), "< 前收 2%": b(X < 0.02)}}
    if not name.startswith("disp_"):
        return {}
    _, R, M = _disp_mark(name[5:])
    g = "前 5 天" if name == "disp_enter" else "處置期間"
    with np.errstate(invalid="ignore"):
        return {g: {f"{g}漲": b(R > 0), f"{g}跌": b(R <= 0)},
                "撮合間隔": {"≤ 10 分": b(M <= 10), "> 10 分": b(M > 10)}}


def _events() -> dict:
    F = N.feats()
    O, C, V, REF = G["O"], G["C"], G["V"], G["REF"]
    with np.errstate(invalid="ignore", divide="ignore"):
        lu, ld = C >= F["lu"], C <= F["ld"]
        return {
            "big_black": ("大量收黑：量 ≥ 2 倍 20 日均量、收黑、跌 ≥ 3%", lambda: (V >= 2 * F["v20p"]) & (C < O) & (F["r1"] <= -0.03)),
            "big_red": ("大量長紅：量 ≥ 2 倍 20 日均量、收紅、漲 ≥ 3%", lambda: (V >= 2 * F["v20p"]) & (C > O) & (F["r1"] >= 0.03)),
            "limit_up": ("收漲停", lambda: lu),
            "limit_up_first": ("首次漲停（前一天沒漲停）", lambda: lu & ~b(_shift(lu.astype(float)))),
            "limit_down": ("收跌停", lambda: ld),
            "new_high60": ("收盤創 60 日新高（還原價）", lambda: G["A"] >= F["hi60"] - 1e-9),
            "gap_up_fade": ("開高 ≥ 3% 但收黑（開高走低）", lambda: (O >= REF * 1.03) & (C < O)),
            "gap_down_rebound": ("開低 ≤ −3% 但收紅（開低走高）", lambda: (O <= REF * 0.97) & (C > O)),
            "deep_drop5": ("5 天跌 ≥ 15%", lambda: F["r5"] <= -0.15),
            "hammer": ("錘子線（下跌趨勢後；同 research_hammer.py）", _ev_hammer),
            # 2026-12-19（排程沒跑，研究 thread 補跑）：被迫賣出／沒人賣
            "new_low60": ("收盤創 60 日新低（還原價）：停損、融資追繳被迫賣出的地方", lambda: G["A"] <= N.P.rmin(G["A"], 60) + 1e-9),
            "quiet_near_high": ("量縮貼近高點：量 ≤ 0.5 倍 20 日均量、收盤在 60 日新高 5% 內但今天沒創高（賣壓耗盡）",
                                lambda: (V <= 0.5 * F["v20p"]) & (G["A"] >= F["hi60"] * 0.95) & (G["A"] < F["hi60"] - 1e-9)),
            # 2026-12-20：大盤急殺日（加權當天跌 ≥ 1.5%）—— 融資追繳、外資提款、ETF 贖回是「不分好壞一起賣」
            # 抗跌（收紅）＝有買盤在接（可能有資訊）；跟跌（跌 ≥ 5%）＝被迫賣最重（流動性，可能彈回）；兩邊一起掃當互相對照
            "crash_resilient": ("大盤急殺日抗跌：加權當天跌 ≥ 1.5%、個股收紅（漲幅 > 0）", lambda: _crash_day()[:, None] & (F["r1"] > 0)),
            "crash_loser": ("大盤急殺日重跌：加權當天跌 ≥ 1.5%、個股跌 ≥ 5%", lambda: _crash_day()[:, None] & (F["r1"] <= -0.05)),
            # 2026-12-21：大盤急漲日（加權當天漲 ≥ 1.5%）—— 空單回補、外資／ETF 一起買，好壞一起漲
            # 逆勢收黑＝有人趁大家買時一直賣（內部人、基金出貨：可能有資訊）；領漲（漲 ≥ 5%、沒漲停）＝追價、軋空最重（可能過頭）
            # 和 12-20 急殺日一起看：若結果只是鏡像，就是 beta 不是資訊
            "rally_laggard": ("大盤急漲日逆勢收黑：加權當天漲 ≥ 1.5%、個股當天下跌（漲幅 < 0）", lambda: _rally_day()[:, None] & (F["r1"] < 0)),
            "rally_leader": ("大盤急漲日領漲：加權當天漲 ≥ 1.5%、個股漲 ≥ 5% 但沒收漲停", lambda: _rally_day()[:, None] & (F["r1"] >= 0.05) & ~lu),
            # 2026-12-21 第二個：量縮貼近 60 日低點（賣壓耗盡？）—— 和 new_low60（創低後續弱）對照：
            # 停損、追繳的人已經賣完、量縮到一半以下＝沒人再賣 → 之後會不會止跌；若仍續弱，就是資訊性下跌不是流動性
            "quiet_near_low": ("量縮貼近低點：量 ≤ 0.5 倍 20 日均量、收盤在 60 日新低 5% 內但今天沒創低（賣壓耗盡）",
                               lambda: (V <= 0.5 * F["v20p"]) & (G["A"] <= N.P.rmin(G["A"], 60) * 1.05) & (G["A"] > N.P.rmin(G["A"], 60) + 1e-9)),
            # 2026-12-22：被迫賣（融資斷頭＝流動性，應該彈回）vs 有資訊的賣（營收由正轉大幅衰退＝重新定價，應該續弱）
            "margin_call": ("融資斷頭：融資餘額 3 天減 ≥ 10%、股價 3 天跌 ≥ 10%、3 天前融資 ≥ 500 張", _ev_margin_call),
            "rev_collapse": ("營收由正轉大幅衰退：單月年增 ≤ −20%、前一個月年增 > 0（公布截止日 10 日收盤後）", _ev_rev_collapse),
            # 2026-12-23：處置股 —— 處置＝主管機關強制抽走流動性（分盤撮合、預收款券、不能當沖），出關＝流動性還回來
            # 事前假設：進處置後短線客被迫離場 → 續弱；出關前 3 天有人先卡位、出關後當沖客回來 → 先強後弱（賣給回來追的人）
            "disp_enter": ("進處置：處置前最後一個交易日（當晚公布、隔天開始分盤撮合）", lambda: _disp_mark("enter")[0]),
            "disp_pre3": ("出關前 3 天：最後處置日往前 3 個交易日（3 天＝抱到最後處置日收盤，5 天以上＝抱過出關）", lambda: _disp_mark("pre3")[0]),
            "disp_release": ("處置出關：最後一個處置日（隔天恢復正常交易）", lambda: _disp_mark("release")[0]),
            # 2026-12-24：連續漲跌停鎖死後打開 —— 漲跌停把想交易的人關在門外，打開那天才第一次成交得了
            # 事前假設：跌停打開＝融資追繳、停損的賣單一次倒完 → 之後彈回（流動性）；漲停打開＝排不到的散戶一次買進、
            # 早就有貨的人倒給他們 → 之後走弱（擁擠）。若跌停打開後續弱、漲停打開後續強，就是漲跌停只是延遲了消息（資訊）
            "lock_dn_open": ("連續跌停打開：前面連續收跌停 ≥ 2 天、今天沒收跌停", lambda: _limit_chain(False)[1]),
            "lock_up_open": ("連續漲停打開：前面連續收漲停 ≥ 2 天、今天沒收漲停", lambda: _limit_chain(True)[1]),
            # 2026-12-25：融券戶被迫買 —— 空單虧損沒有上限，追繳或股東會／除權息前一定要買回來，不管價格
            # 事前假設（跑之前寫死）：軋空回補＝被迫的買單用完了 → 之後走弱（流動性）；
            # 空單被套＝還有一批人之後得買回 → 之後續強。若相反，就是融券戶有資訊、或只是動能
            "short_squeeze": ("軋空回補：融券餘額 3 天減 ≥ 30%、股價 3 天漲 ≥ 10%、3 天前融券 ≥ 500 張", lambda: _ev_short("squeeze")),
            "short_trapped": ("空單被套：融券餘額 5 天增 ≥ 50%、股價 5 天漲 ≥ 10%、融券 ≥ 500 張", lambda: _ev_short("trapped")),
            # 2026-12-26（跑之前寫死）：誰有資訊 —— 融資大戶拿現金把借款還掉、把股票領回來（不是賣掉），要付出真的現金
            # 事前假設：借錢短抱變成自有資金長抱，之後不會被追繳、籌碼被鎖住 → 10～20 天續強；
            # 若相反（續弱），就是還款是為了把股票轉出去賣、出借，或被追繳
            "margin_redeem": ("融資大額現金償還：當天現償 ≥ 300 張、≥ 前一天融資餘額的 5%", _ev_margin_redeem),
            # 誰被迫賣 vs 誰有資訊：同族群一起跌＝題材資金一起撤（擁擠、流動性）→ 事前假設 3～5 天彈回；
            # 只有自己跌＝公司自己有壞消息（資訊）→ 續弱。兩邊條件互相對照；都排除大盤急殺日（加權跌 ≥ 1%）
            "group_drop": ("族群齊跌：個股跌 ≥ 4%、同族群其他股票平均跌 ≥ 3%、加權當天跌幅 < 1%", lambda: _ev_drop("group")),
            "solo_drop": ("單獨大跌：個股跌 ≥ 4%、同族群其他股票平均跌幅 < 1%、加權當天跌幅 < 1%", lambda: _ev_drop("solo")),
            # 2026-12-27（跑之前寫死）：現金增資 —— 公司逼原股東掏錢，不想掏錢的只能賣；認購價打折，拿到認股權的人賣舊股、認新股鎖價差
            # 事前假設：除權前 5 天弱（不想參加的先賣）；除權後 10～20 天續弱（賣舊認新、籌錢繳款）；
            # 除權後 20 天起再弱一次（新股陸續上市，承銷商和公司不用再顧股價）。若相反（除權後強），就是公司在繳款前顧股價
            # 對照：無償配股也是除權，但不用掏錢、沒有價差可鎖 → 應該沒有這個現象
            # 除權日要先公告才能停止過戶，所以除權前 6 天應該已經知道（確切公告日不在資料裡）
            "rights_pre": ("現增除權前：現金增資除權日往前 6 個交易日（抱 5 天＝到除權前一天收盤；抱更久會跨過除權日、少算認股權價值）", lambda: _ev_rights("rights", -6)),
            "rights_ex": ("現增除權日：現金增資除權日當天收盤", lambda: _ev_rights("rights", 0)),
            "rights_late": ("現增除權後 20 個交易日（繳款大致結束、新股陸續上市；確切日期沒有資料）", lambda: _ev_rights("rights", 20)),
            # 2026-12-28（跑之前寫死）：誰突然能借錢買、誰突然不能 —— 交易所開放或取消融資資格（新上市滿半年；淨值高於或低於票面；股價波動過大）
            # 事前假設：開放＝多了一群能用槓桿的買家 → 3～10 天續強；但融券也同時開放，新上市的若已高估，看壞的人終於能空 → 初次開放反而弱；
            # 取消＝不能再借錢買、舊融資到期不能展延，只剩賣方 → 10～20 天續弱。開放和取消互為對照；若兩邊同方向，就不是槓桿資格造成的
            "mgate_open": ("開放融資：初次可融資（新上市），或停 ≥ 40 個交易日後恢復融資的第一天", lambda: margin_gate()["first"] | margin_gate()["reopen"]),
            "mgate_halt": ("取消融資：原本天天有融資買進（20 日均 ≥ 30 張），連續 5 天有成交但融資買進為 0", lambda: margin_gate()["halt"]),
            # 2026-12-29（跑之前寫死）：法人急著賣，是被迫還是有消息 —— 一天賣掉成交量的一大塊、把股價壓下來，不計價格的賣方要付衝擊成本
            # 事前假設：法人「整體」大賣的日子＝國外客戶贖回、降風險，什麼都賣（流動性）→ 3～10 天彈回；
            # 整體沒有大賣、單獨倒這一檔＝對這家公司有看法（資訊）→ 10～20 天續弱。兩邊同方向 → 分不出來，假設不成立
            # foreign_grab（急著買）是鏡像對照：若只是單日漲跌反轉，兩邊會對稱
            "foreign_dump": ("外資急賣：外資賣超 ≥ 成交量 20%、個股當天跌 ≥ 3%", lambda: _ev_insti(0, -1, 0.20)),
            "foreign_grab": ("外資急買（對照）：外資買超 ≥ 成交量 20%、個股當天漲 ≥ 3%", lambda: _ev_insti(0, 1, 0.20)),
            "trust_dump": ("投信急賣：投信賣超 ≥ 成交量 10%、個股當天跌 ≥ 3%", lambda: _ev_insti(1, -1, 0.10)),
            # 2026-12-30（跑之前寫死）：誰在擁擠 —— 一家公司有 15% 的股票是散戶借錢買的，能再借錢買的人越來越少，手上的人又最怕跌
            # 事前假設：擠滿＝後面沒有新買盤、下跌就被追繳 → 10～20 天續弱；退潮（融資從高峰少一半）＝被迫賣的人賣完 → 10～20 天止跌回升
            # 兩邊互為對照：若兩邊都弱，就是「融資多的股票本來就差」，不是擁擠；若擠滿後反而強，就是融資戶在追動能
            # 門檻 15% 約是全部股票每日數字的前 1～2%，只看事件多寡訂的，沒有看報酬
            "mcrowd_full": ("融資擠滿：融資餘額占發行股數第一次 ≥ 15%（前 60 天都沒到）", lambda: _ev_mcrowd("full")),
            "mcrowd_empty": ("融資退潮：融資占股本 120 天內曾 ≥ 15%，今天第一次降到最高點的一半以下", lambda: _ev_mcrowd("empty")),
            # 2026-12-30 第二題（跑之前寫死）：另一種擁擠 —— 投信 60 天買走 5% 的股本，好幾檔基金擠在同一檔中小型股，出場的門很窄
            # 事前假設：撤退＝一檔基金先賣，別檔怕淨值被拖累跟著賣，要賣很多天 → 10～20 天續弱；
            # 擠滿那天＝買盤還在，之後 5～10 天續強、20 天轉弱。若撤退後反而彈回，就是 5 天已經賣完；兩邊都沒有差 → 投信籌碼沒有資訊
            # 門檻 5%、0.5% 只看事件多寡訂的，沒有看報酬
            "tcrowd_full": ("投信擠滿：投信近 60 天合計買超第一次 ≥ 股本 5%（前 60 天都沒到）", lambda: _ev_tcrowd("full")),
            "tcrowd_exit": ("投信撤退：近 40 天內曾買到股本 5% 以上，第一次出現 5 天合計賣超 ≥ 股本 0.5%", lambda: _ev_tcrowd("exit")),
            # 2026-12-31（跑之前寫死）：誰被迫換地方 —— 漲最兇的龍頭被處置（分盤撮合、不能當沖、預收款券），短線資金進不去
            # 事前假設：被關在外面的錢去買最像的同伴 → 同伴 1～5 天比股池強（接棒）；出關時錢回到龍頭 → 同伴 3～10 天轉弱。
            # 對照 lead_notice：一樣熱、只被列注意、沒有被處置的龍頭，資金沒被趕走 → 同伴不該有接棒。
            # 若對照組一樣強，就是族群本來就熱（動能），不是處置趕錢；若被處置的同伴反而弱，就是主管機關降溫、整個題材退燒
            # 門檻（20 天漲 20%、5 檔、相關 0.4、60 天）憑常識訂，沒有看報酬
            "lead_enter": ("龍頭被處置的同伴：20 天漲 ≥ 20% 的股票隔天開始處置，和它走勢最像的 5 檔（60 天超額報酬相關 ≥ 0.4）", lambda: peer_mark("enter")[0]),
            "lead_free": ("龍頭出關的同伴：上面那些龍頭的最後一個處置日，和它走勢最像的 5 檔", lambda: peer_mark("free")[0]),
            "lead_notice": ("對照：20 天漲 ≥ 20% 的股票第一次被列注意、之後 5 天沒被處置，和它走勢最像的 5 檔", lambda: peer_mark("notice")[0]),
            # 2027-01-01（跑之前寫死）：誰在擁擠 —— 很多人同時抱同一批強勢股（融資戶、投信、隔日沖、追動能的資金），有人開始砍，其他人跟著減碼，
            # 不管公司好壞一起賣。加權沒有大跌，只有強勢股集體輸股池 → 是部位平倉，不是大盤風險
            # 事前假設：平倉日跌 ≥ 3% 的強勢股是被連累（流動性）→ 3～10 天彈回；平常日自己跌 ≥ 3% 的強勢股是自己有問題（資訊）→ 續弱；
            # 同一天被回補上漲的弱勢股沒有基本面支持 → 3～10 天跌回去。
            # 若平倉日的強勢股繼續弱，就是擠在裡面的人要賣好多天（題材結束）；若和平常日一樣，就是短線反轉或動能，和擁擠無關
            # 門檻（60 天、前 10%、最低 5%、3%）憑常識訂，沒有看報酬
            "mom_unwind": ("強勢股集體回檔日，跌 ≥ 3% 的強勢股：60 天漲幅前 10% 的股票當天平均輸股池的幅度是近一年最大的 5%、加權跌幅 < 1.5%", lambda: _ev_mom("win")),
            "mom_solo": ("對照：強勢股整體正常的日子，自己跌 ≥ 3% 的強勢股", lambda: _ev_mom("solo")),
            "mom_loser": ("強勢股集體回檔日，漲 ≥ 3% 的弱勢股（60 天漲幅後 10%）", lambda: _ev_mom("lose")),
            # 2027-01-02（跑之前寫死）：門關著，想進出的人去哪裡 —— 跌停賣不掉的人（融資戶要補錢、基金要降部位）只好賣還賣得掉的；
            # 漲停買不到的人只好買最像的。關著的門是漲跌停制度造成的，和同伴自己的消息無關
            # 事前假設：spill_dn 同伴隔天到 3 天續弱（被迫賣還沒賣完）、10～20 天彈回（流動性），鎖死＋融資重的更明顯；
            # spill_up 同伴隔天開高走低（退而求其次的追價，沒有消息支撐）。
            # 對照：漲跌停但有量（想走的走得掉、想買的買得到）不該有溢出；若兩組一樣，就只是同一題材的消息或動能，不是溢出
            # 5 檔、60 天、相關 0.4 沿用 12-31；均量、融資 5%、2%、1.5% 憑常識訂，沒有看報酬
            "spill_dn": ("跌停溢出：今天有股票收跌停，和它走勢最像的 5 檔（60 天超額報酬相關 ≥ 0.4、自己沒收漲跌停）", lambda: limit_peers(False)["E"]),
            "spill_up": ("漲停溢出：今天有股票收漲停，和它走勢最像的 5 檔（60 天超額報酬相關 ≥ 0.4、自己沒收漲跌停）", lambda: limit_peers(True)["E"]),
            # 2027-01-03（跑之前寫死）：誰被迫買賣 —— 外資的大單一天下不完，拆成很多天賣（買），每天都壓著（推著）價格；單子什麼時候下完，外面的人看不到
            # 事前假設：frun_sell_end 連賣很多天、今天第一次轉買＝單子下完、壓力消失 → 3～10 天彈回（流動性），期間跌越多彈越多；
            # frun_sell_on 還在賣 → 3～10 天續弱；買的那邊是鏡像（買完 → 回吐、還在買 → 續強）。
            # 若「還在賣」和「賣完」之後一樣，就是外資的買賣沒有壓力效果；若賣完之後繼續弱，就是外資賣對了（資訊）；
            # 若賣完會彈、買完不會回吐，就不是單純的價格壓力
            # 門檻（連續 8 天、合計 1 倍均量、10%、2 倍、5%）憑常識訂，沒有看報酬
            "frun_sell_end": ("外資連賣結束：外資連續賣超 ≥ 8 天、合計 ≥ 1 倍 20 日均量，今天第一次轉買超", lambda: insti_run(0, -1)["end"]),
            "frun_sell_on": ("對照：外資還在連賣：今天第一次滿足連續賣超 ≥ 8 天、合計 ≥ 1 倍 20 日均量", lambda: insti_run(0, -1)["on"]),
            "frun_buy_end": ("外資連買結束：外資連續買超 ≥ 8 天、合計 ≥ 1 倍 20 日均量，今天第一次轉賣超", lambda: insti_run(0, 1)["end"]),
            "frun_buy_on": ("對照：外資還在連買：今天第一次滿足連續買超 ≥ 8 天、合計 ≥ 1 倍 20 日均量", lambda: insti_run(0, 1)["on"]),
            "stockdiv_ex": ("無償配股除權日（對照）：純除權、配股率 ≥ 5%、沒有現增", lambda: _ev_rights("stock", 0)),
        }


# ------------------------------------------------------------------ 分層（每層各組互補）
def _layers() -> dict:
    F = N.feats()
    T, Nn = G["C"].shape
    one = np.ones((T, Nn), bool)
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        twr = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
        vol20 = np.array([np.nanstd(twr[max(0, i - 19):i + 1]) for i in range(T)])
    days = np.array(G["days"])
    med = np.nanmedian(vol20[days <= IS_END])                      # 門檻只用樣本內
    L = {
        "大盤": {"季線上": (tw > F["tw_ma60"])[:, None] & one, "季線下": (tw <= F["tw_ma60"])[:, None] & one},
        "大盤波動": {"波動高": (vol20 > med)[:, None] & one, "波動低": (vol20 <= med)[:, None] & one},
        "成交值": {"≥ 10 億": F["val20"] >= 1e9, "2～10 億": (F["val20"] >= 2e8) & (F["val20"] < 1e9), "< 2 億": F["val20"] < 2e8},
        "20 天走勢": {"20 天漲": F["r20"] > 0, "20 天跌": F["r20"] <= 0},
    }
    try:
        R = dt_ratio()
        if np.isfinite(R).sum() > 1e5:
            L["當沖比"] = {"< 20%": R < 0.2, "20～40%": (R >= 0.2) & (R < 0.4), "≥ 40%": R >= 0.4}
    except Exception as e:  # noqa: BLE001
        print("當沖比讀不到：", repr(e)[:120])
    try:
        M = margin_bal()
        if np.isfinite(M).sum() > 1e5:
            with np.errstate(invalid="ignore", divide="ignore"):
                ch = M / _shift(M, 5) - 1
            L["融資 5 天"] = {"增 ≥ 5%": ch >= 0.05, "減 ≥ 5%": ch <= -0.05, "持平": (ch > -0.05) & (ch < 0.05)}
    except Exception as e:  # noqa: BLE001
        print("融資讀不到：", repr(e)[:120])
    return {g: {k: b(v) for k, v in cells.items()} for g, cells in L.items()}


# ------------------------------------------------------------------ 報酬（還原價，%）
def _returns() -> dict:
    A, O, C, K = G["A"], G["O"], G["C"], G["K"]
    with np.errstate(invalid="ignore", divide="ignore"):
        Oa = O * K
        out = {"隔天跳空": np.r_[Oa[1:], np.full((1, A.shape[1]), np.nan)] / A - 1,
               "隔天開→收": np.r_[(C[1:] / O[1:]), np.full((1, A.shape[1]), np.nan)] - 1}
        for h in (3, 5, 10, 20):
            r = np.full_like(A, np.nan)
            r[:-h] = A[h:] / Oa[1:len(A) - h + 1] - 1
            out[f"{h} 天"] = r
    bad = G["BAD"]
    out = {k: np.where(bad, np.nan, v * 100) for k, v in out.items()}
    # 隔天跳空要在 t 收盤成交：收漲停買不到、收跌停空不到 → 這些股票不算（2026-12-17：漲跌停事件的跳空 t 25～46 是做不到的假訊號）
    F = N.feats()
    with np.errstate(invalid="ignore"):
        at_limit = b((C >= F["lu"]) | (C <= F["ld"]))
    out["隔天跳空"] = np.where(at_limit, np.nan, out["隔天跳空"])
    return out


def _per_date(mask, R, U):
    """每天：事件平均、股池平均 → 超額；回傳 (日期索引, 超額, 事件平均, 筆數)"""
    m = mask & np.isfinite(R)
    n = m.sum(1)
    s = np.where(m, R, 0).sum(1)
    u = U & np.isfinite(R)
    nu = u.sum(1)
    su = np.where(u, R, 0).sum(1)
    ok = (n > 0) & (nu > 20)
    ev = np.where(ok, s / np.maximum(n, 1), np.nan)
    ex = ev - np.where(ok, su / np.maximum(nu, 1), np.nan)
    return ok, ex, ev, n


def _month_t(x, mon):
    """同一個月先平均再算 t：持有期重疊時，每天算的 t 會太樂觀（2026-12-25 發現）；只列出來看，不是門檻"""
    m = np.array([x[mon == k].mean() for k in np.unique(mon)])
    return float(m.mean() / (m.std(ddof=1) / len(m) ** 0.5)) if len(m) > 5 and m.std() > 0 else None


def _stat(ok, ex, ev, n, sel):
    k = ok & sel
    x = ex[k]
    if len(x) < 10:
        return None
    sd = x.std(ddof=1)
    return {"days": int(k.sum()), "n": int(n[k].sum()), "ex": float(x.mean()), "raw": float(ev[k].mean()), "tm": _month_t(x, G["MON"][k]),
            "t": float(x.mean() / (sd / len(x) ** 0.5)) if sd else 0.0}


def scan(name: str) -> dict:
    ev_def = _events()[name]
    E = b(ev_def[1]())
    U = N.liquid(False)
    E = E & U
    LY = {**_layers(), **_extra_layers(name)}
    RET = _returns()
    days = np.array(G["days"])
    G["MON"] = np.array([d[:7] for d in G["days"]])
    is_ = days <= IS_END
    is_days = np.where(is_)[0]
    half = days[is_days[len(is_days) // 2]] if len(is_days) else IS_END
    periods = {"IS": is_, "IS1": days <= half, "IS2": (days > half) & is_, "OOS": ~is_}
    cells = [("（不加條件）", np.ones_like(E))]
    for g, cs in LY.items():
        cells += [(f"{g}｜{k}", m) for k, m in cs.items()]
    for (g1, c1), (g2, c2) in itertools.combinations(LY.items(), 2):
        for (k1, m1), (k2, m2) in itertools.product(c1.items(), c2.items()):
            cells.append((f"{g1}｜{k1} × {g2}｜{k2}", m1 & m2))
    rows, passed = [], []
    for h in HORIZONS:
        R = RET[h]
        for label, m in cells:
            ok, ex, ev, n = _per_date(E & m, R, U)
            st = {p: _stat(ok, ex, ev, n, sel) for p, sel in periods.items()}
            a, a1, a2 = st["IS"], st["IS1"], st["IS2"]
            row = {"h": h, "cell": label, **st}
            if a and a1 and a2:
                good = (a["n"] >= N_MIN and abs(a["t"]) >= T_MIN and np.sign(a1["ex"]) == np.sign(a2["ex"]) == np.sign(a["ex"])
                        and abs(a["ex"]) >= COST_TH[h])
                row["pass"] = bool(good)
                if good:
                    passed.append(row)
            rows.append(row)
    passed.sort(key=lambda r: -abs(r["IS"]["t"]))
    res = {"event": name, "desc": ev_def[0], "asOf": date.today().isoformat(), "is_end": IS_END, "half": str(half),
           "cells": len(cells), "horizons": len(HORIZONS), "scanned": len(rows), "passed": len(passed),
           "layers": {g: list(cs) for g, cs in LY.items()}, "rows": rows}
    OUTD.mkdir(parents=True, exist_ok=True)
    DOCD.mkdir(parents=True, exist_ok=True)
    (OUTD / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
    mt = lambda s: "" if s["tm"] is None else f"、月 t {s['tm']:+.1f}"  # noqa: E731
    f = lambda s: "—" if not s else f"{s['ex']:+.2f}%（t {s['t']:+.1f}{mt(s)}、{s['n']} 筆）"  # noqa: E731
    base = [r for r in rows if r["cell"] == "（不加條件）"]
    L = [f"# 現象掃描：{ev_def[0]}（{name}）", "",
         f"> `scripts/research_phenomena.py {name}`・{res['asOf']}・樣本內 ≤ {IS_END}（前後半以 {half} 切）・"
         f"報酬＝事件 − 同日股池平均（超額，扣掉大盤 beta）・每天先平均再算 t；月 t＝同一個月再平均一次（持有期重疊時比較可信，只供參考、不是門檻）", "",
         f"- 掃了 **{res['scanned']} 格**（{res['cells']} 種條件 × {res['horizons']} 個時間點）→ 通過 **{res['passed']} 格**"
         f"（樣本內 ≥ {N_MIN} 筆、|t| ≥ {T_MIN:g}、前後半同方向、超額 ≥ 成本門檻：當沖類 0.5%、波段 1.5%）",
         "- 多重比較：隨機情況下 |t| ≥ 3 約 0.27%，掃這麼多格會有約 " + f"{res['scanned'] * 0.0027:.1f} 格是運氣；通過的還要看樣本外和八步驗證", "",
         "## 不加條件（事件本身）", "", "| 時間點 | 樣本內超額 | 樣本內原始 | 樣本外超額 |", "|---|---|---|---|"]
    L += [f"| {r['h']} | {f(r['IS'])} | " + ("—" if not r["IS"] else f"{r['IS']['raw']:+.2f}%") + f" | {f(r['OOS'])} |" for r in base]
    L += ["", "## 通過的格子（依樣本內 t 排序，最多 40 格）", "",
          "| 時間點 | 條件 | 樣本內超額 | 前半／後半 | 樣本外超額 |", "|---|---|---|---|---|"]
    for r in passed[:40]:
        L.append(f"| {r['h']} | {r['cell']} | {f(r['IS'])} | {r['IS1']['ex']:+.2f}%／{r['IS2']['ex']:+.2f}% | {f(r['OOS'])} |")
    if not passed:
        L.append("| — | 沒有格子通過 | | | |")
    (DOCD / f"{name}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:20 + len(base) + min(40, len(passed))]), flush=True)
    return res


def main():
    ev = _events()
    a = [x for x in sys.argv[1:] if not x.startswith("-")]
    if not a or a == ["list"]:
        for k, v in ev.items():
            print(k, "：", v[0])
        return
    names = list(ev) if a == ["all"] else a
    for n in names:
        if n not in ev:
            print("沒有這個事件：", n)
            continue
        print("=" * 20, n, flush=True)
        scan(n)


if __name__ == "__main__":
    main()
