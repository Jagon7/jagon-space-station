#!/usr/bin/env python3
"""
贏勢股選股（《隱市致富地圖》股市隱者，第 61～65 頁 9 個面向＋「隱者說：贏勢股回測」）台股版
2026-12-20 使用者：「試著找找看台股中的贏勢股策略，並進行回測」

書中作法：依 9 個面向的條件給權重算分數 → 從 S&P 500 挑分數前 20 檔、各 5% 等權 → 持有一個月 → 每月重算
（2006-01～2017-05、137 個月，累積 +277% vs S&P 500 +146%）。書沒寫權重 → 這裡事前定「可量化的面向等權」。

9 個面向 → 台股公開資料的代理指標（看結果前寫死；只用當時已公布的資料）：
  1 公司發展歷程、2 領導者背景：質化，沒辦法量化 → 不納入
  3 股權結構（前 10 大股東 > 50%）：集保公開歷史只有約 1 年、前 10 大股東沒有歷史檔 → 不納入（報告列「未測」）
  4 產業成長性：產業近 12 個月營收年增、產業 3 年營收年複合成長（書：成長 > 10%、延續 5 年以上）
  5 產品組合：單季毛利率年增減、單季營益率年增減、近四季淨利成長 − 近四季營收成長（書：淨利成長 > 營收成長＝規模經濟）
  6 營運狀況：近 3 個月營收年增、近 3 個月年增 − 近 12 個月年增（書：在公司「慢慢變好的過程」買）
  7 競爭態勢：公司近 12 個月營收年增 − 產業年增（市占率變化）
  8 同業比較：同產業內排名：營收年增、近四季營益率、盈餘殖利率（EPS÷股價，本益比的倒數）（書：成長、獲利高於同業但本益比更低）
  9 未來機會：公司 3 年營收年複合成長（成長能延續多久）
  每個指標在股池內排百分位（同業比較在產業內排），面向分數＝指標平均，總分＝6 個面向等權平均（缺值當 0.5）

資料時點（避免前視）：
  月營收：每月 10 日前公布 → 月底只用到上個月
  季報：法定期限 Q1 5/15、Q2 8/14、Q3 11/14、Q4（年報）隔年 3/31 → 月底只用期限已過的季
  產業分類：用現在的產業別（歷史改分類沒有資料，有偏差）

用法：
  python scripts/research_winner.py fetch   → data/research/winner/income/<YYYY>Q<n>.json（公開資訊觀測站 t163sb04 綜合損益彙總，2013Q1 起，
                                               格式同 data/fund/income：{代號: [名稱, 市場, 營收, 毛利, 營業利益, 稅前, 母公司淨利, EPS]}，年初至該季累計、千元）
  python scripts/research_winner.py         → 8 步驗證、docs/research/sw_winner.md、data/research/winner/summary.json
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

DIMS = ("ind", "mix", "ops", "comp", "peer", "fut")
DIM_NAME = {"ind": "4 產業成長性", "mix": "5 產品組合", "ops": "6 營運狀況", "comp": "7 競爭態勢", "peer": "8 同業比較", "fut": "9 未來機會"}
DEADLINE = {1: (5, 15), 2: (8, 14), 3: (11, 14), 4: (3, 31)}   # 第 4 季是隔年


def _data_dir() -> Path:
    import os
    return Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))


def WDIR() -> Path:
    return _data_dir() / "research" / "winner"


# ---------------- 抓季報（Actions） ----------------

def fetch(minutes: float = 120):
    import fetch_fundamentals as FF
    out = WDIR() / "income"
    out.mkdir(parents=True, exist_ok=True)
    have = {p.stem for p in (_data_dir() / "fund" / "income").glob("*.json")}
    t_end = time.time() + minutes * 60
    for y in range(2013, 2027):
        for q in range(1, 5):
            key = f"{y}Q{q}"
            path = out / f"{key}.json"
            if key in have or path.exists() or (y, q) > (2026, 3):
                continue
            if time.time() > t_end:
                print("時間到，下次接著抓", flush=True)
                return
            doc = {}
            for mk, label in FF.MARKETS:
                try:
                    page = FF.ajax("ajax_t163sb04", {"TYPEK": mk, "year": str(y - 1911), "season": f"{q:02d}"})
                except RuntimeError as e:
                    print(f"✗ {key} {mk}：{e}", flush=True)
                    continue
                for t in re.findall(r"<table[^>]*hasBorder.*?</table>", page, re.S):
                    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                    if not rows:
                        continue
                    head = [h.replace(" ", "") for h in FF.cells(rows[0], "th")]
                    ic = FF._col(head, "公司代號")
                    if ic is None:
                        continue
                    irev = FF._col(head, "營業收入", "淨收益", "收益", "收入", exclude=("利息", "以外", "其他", "營業外"))
                    igp = FF._col(head, "營業毛利（毛損）淨額", "營業毛利（毛損）")
                    iop = FF._col(head, "營業利益")
                    ipre = FF._col(head, "稅前")
                    inet = FF._col(head, "歸屬於母公司業主", exclude=("綜合",))
                    if inet is None:
                        inet = FF._col(head, "本期淨利", "本期稅後淨利")
                    ieps = FF._col(head, "基本每股盈餘")
                    for tr in rows[1:]:
                        c = FF.cells(tr)
                        if len(c) < len(head) or not re.fullmatch(r"\d{4}[A-Z]?", c[ic]):
                            continue
                        g = lambda j: FF.num(c[j]) if j is not None else None  # noqa: E731
                        doc[c[ic]] = [c[ic + 1], label, g(irev), g(igp), g(iop), g(ipre), g(inet), g(ieps)]
            if len(doc) > 300:
                path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                print(f"  季報 {key}：{len(doc)} 家", flush=True)
            else:
                print(f"  季報 {key}：只有 {len(doc)} 家（沒存）", flush=True)


# ---------------- 基本面資料 ----------------

def _mi(ym: str) -> int:
    return int(ym[:4]) * 12 + int(ym[5:7]) - 1


def load_fund():
    """REV[code][月序]＝當月營收；INC[code][(y,q)]＝單季 [營收, 毛利, 營業利益, 淨利, EPS]、CUM＝累計；IND、NAME"""
    D = _data_dir()
    REV: dict = defaultdict(dict)
    try:
        hist = json.loads((D / "research" / "revenue_hist.json").read_text(encoding="utf-8"))
    except OSError:
        hist = {}
    for ym, rows in hist.items():
        m = _mi(ym)
        for c, v in rows.items():
            if v and v[0] is not None:
                REV[c][m] = float(v[0])
            if v and len(v) > 1 and v[1] is not None and (m - 12) not in REV[c]:
                REV[c].setdefault(m - 12, float(v[1]))
    IND, NAME = {}, {}
    for p in sorted((D / "fund" / "revenue").glob("*.json")):
        m = _mi(p.stem)
        for c, v in json.loads(p.read_text(encoding="utf-8")).items():
            if v[3] is not None:
                REV[c][m] = float(v[3])
            if v[4] is not None and (m - 12) not in REV[c]:
                REV[c][m - 12] = float(v[4])
            IND[c], NAME[c] = v[1], v[0]
    CUM: dict = defaultdict(dict)
    files = {}
    for p in sorted((D / "research" / "winner" / "income").glob("*.json")):
        files[p.stem] = p
    for p in sorted((D / "fund" / "income").glob("*.json")):
        files[p.stem] = p   # 營運每天抓的優先（最近幾季可能補申報）
    for key, p in sorted(files.items()):
        y, q = int(key[:4]), int(key[5])
        for c, v in json.loads(p.read_text(encoding="utf-8")).items():
            NAME.setdefault(c, v[0])
            CUM[c][(y, q)] = [v[2], v[3], v[4], v[6], v[7]]
    INC: dict = defaultdict(dict)
    for c, qs in CUM.items():
        for (y, q), v in qs.items():
            if q == 1:
                INC[c][(y, q)] = list(v)
            elif (y, q - 1) in qs:
                pv = qs[(y, q - 1)]
                INC[c][(y, q)] = [None if a is None or b is None else a - b for a, b in zip(v, pv)]
    return REV, INC, CUM, IND, NAME, sorted(files)


def _qprev(y, q, n=1):
    for _ in range(n):
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return y, q


def last_quarter(d: str):
    """日期 d（YYYY-MM-DD）時，法定期限已過的最新一季"""
    y = int(d[:4])
    md = (int(d[5:7]), int(d[8:10]))
    best = None
    for yy in (y - 1, y):
        for q in (1, 2, 3, 4):
            dl_y = yy + 1 if q == 4 else yy
            mm, dd = DEADLINE[q]
            if (dl_y, mm, dd) <= (y, *md):
                best = (yy, q) if best is None or (yy, q) > best else best
    return best


def _pct(x: np.ndarray) -> np.ndarray:
    """百分位（0～1），nan → 0.5"""
    out = np.full(len(x), 0.5)
    ok = np.isfinite(x)
    n = ok.sum()
    if n >= 2:
        r = np.argsort(np.argsort(x[ok], kind="stable"), kind="stable")
        out[ok] = r / (n - 1)
    return out


def _g(a, b):
    """成長率：b 是基期；基期 ≤ 0 → nan"""
    if a is None or b is None or not np.isfinite(a) or not np.isfinite(b) or b <= 0:
        return np.nan
    return a / b - 1


def _s(vals):
    if any(v is None for v in vals):
        return None
    return float(sum(vals))


_F: dict = {}


def factors(U: int):
    """{訊號日 t: (股池 js, 各面向分數 {dim: array}, 每檔細節)}；t＝每月最後一個交易日（收盤後算、隔天開盤買）"""
    if U in _F:
        return _F[U]
    import research_newstrat_lib as N
    G = N.G
    REV, INC, CUM, IND, NAME, _ = _fund()
    days = G["days"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    me = [t for t in range(len(days) - 1) if days[t][:7] != days[t + 1][:7]]
    out = {}
    for t in me:
        d = days[t]
        if d < "2014-12-01":
            continue
        M = _mi(d) - 1            # 上個月營收（10 日前已公布）
        LQ = last_quarter(d)
        cand = []
        for c, j in ci.items():
            if c.startswith("28") or "金融" in IND.get(c, "") or c not in IND:
                continue
            cl = G["C"][t, j]
            if not np.isfinite(cl) or cl < 10 or G["BAD"][t, j]:
                continue
            r = REV.get(c)
            inc = INC.get(c)
            if not r or not inc:
                continue
            rev12 = _s([r.get(m) for m in range(M - 11, M + 1)])
            rev12p = _s([r.get(m) for m in range(M - 23, M - 11)])
            if rev12 is None or rev12p is None or rev12 <= 0 or rev12p <= 0:
                continue
            qs = [_qprev(*LQ, k) for k in range(8)]
            if not all(q in inc for q in qs[:4]):
                continue
            # 股本 ≈ 母公司淨利 ÷ EPS（累計，千元 → 股）
            sh = None
            for k in range(8):
                cq = CUM.get(c, {}).get(qs[k])
                if cq and cq[3] is not None and cq[4] is not None and abs(cq[4]) >= 0.05:
                    sh = cq[3] * 1000 / cq[4]
                    break
            if not sh or sh <= 0:
                continue
            cand.append((c, j, cl * sh, rev12, rev12p, qs))
        cand.sort(key=lambda x: -x[2])
        cand = cand[:U]
        if len(cand) < 30:
            continue
        # 產業營收（全部公司，不只股池）
        ind12, ind12p, ind36 = defaultdict(float), defaultdict(float), defaultdict(float)
        for c, r in REV.items():
            k = IND.get(c)
            if not k or "金融" in k:
                continue
            a = _s([r.get(m) for m in range(M - 11, M + 1)])
            b = _s([r.get(m) for m in range(M - 23, M - 11)])
            if a is not None and b is not None and b > 0:
                ind12[k] += a
                ind12p[k] += b
            e = _s([r.get(m) for m in range(M - 47, M - 35)])
            if a is not None and e is not None and e > 0:
                ind36[k] += a
                ind36[k + "#base"] += e
        n = len(cand)
        X = {k: np.full(n, np.nan) for k in ("indg", "ind3", "dgm", "dopm", "nivr", "r3", "acc", "share", "rg", "opm", "ey", "cagr")}
        inds = []
        for i, (c, j, mc, rev12, rev12p, qs) in enumerate(cand):
            r, inc, k = REV[c], INC[c], IND[c]
            inds.append(k)
            rg = rev12 / rev12p - 1
            X["rg"][i] = rg
            ig = _g(ind12.get(k), ind12p.get(k))
            X["indg"][i] = ig
            if ind36.get(k + "#base"):
                X["ind3"][i] = (ind36[k] / ind36[k + "#base"]) ** (1 / 3) - 1
            X["share"][i] = rg - ig if np.isfinite(ig) else np.nan
            r3 = _s([r.get(m) for m in range(M - 2, M + 1)])
            r3p = _s([r.get(m) for m in range(M - 14, M - 11)])
            g3 = _g(r3, r3p)
            X["r3"][i] = g3
            X["acc"][i] = g3 - rg if np.isfinite(g3) else np.nan
            e = _s([r.get(m) for m in range(M - 47, M - 35)])
            if e and e > 0:
                X["cagr"][i] = (rev12 / e) ** (1 / 3) - 1
            q0, q4 = inc.get(qs[0]), inc.get(qs[4])
            if q0 and q4 and q0[0] and q4[0] and q0[0] > 0 and q4[0] > 0:
                if q0[1] is not None and q4[1] is not None:
                    X["dgm"][i] = q0[1] / q0[0] - q4[1] / q4[0]
                if q0[2] is not None and q4[2] is not None:
                    X["dopm"][i] = q0[2] / q0[0] - q4[2] / q4[0]
            t4 = [inc.get(q) for q in qs[:4]]
            p4 = [inc.get(q) for q in qs[4:8]]
            rv = _s([x[0] for x in t4])
            op = _s([x[2] for x in t4])
            ni = _s([x[3] for x in t4])
            eps = _s([x[4] for x in t4])
            if rv and rv > 0 and op is not None:
                X["opm"][i] = op / rv
            if eps is not None:
                X["ey"][i] = eps / G["C"][t, j]
            if all(p4):
                rvp = _s([x[0] for x in p4])
                nip = _s([x[3] for x in p4])
                if rv and rvp and rvp > 0 and ni is not None and nip is not None and abs(nip) > 0:
                    X["nivr"][i] = float(np.clip((ni - nip) / abs(nip), -2, 2) - np.clip(rv / rvp - 1, -2, 2))
        P = {k: _pct(v) for k, v in X.items()}
        # 同業比較：產業內排名（產業在股池裡 < 5 檔 → 用整個股池）
        peer = np.zeros(n)
        inds_a = np.array(inds)
        for k in set(inds):
            idx = np.flatnonzero(inds_a == k)
            for f in ("rg", "opm", "ey"):
                if len(idx) >= 5:
                    peer[idx] += _pct(X[f][idx]) / 3
                else:
                    peer[idx] += P[f][idx] / 3
        S = {"ind": (P["indg"] + P["ind3"]) / 2,
             "mix": (P["dgm"] + P["dopm"] + P["nivr"]) / 3,
             "ops": (P["r3"] + P["acc"]) / 2,
             "comp": P["share"],
             "peer": peer,
             "fut": P["cagr"]}
        js = np.array([x[1] for x in cand])
        detail = {"codes": [x[0] for x in cand], "X": {k: v.tolist() for k, v in X.items()}}
        out[t] = (js, S, detail)
    _F[U] = out
    return out


_FUND: list = []


def _fund():
    if not _FUND:
        _FUND.append(load_fund())
    return _FUND[0]


# ---------------- 模擬：每月換股 ----------------

_TURN: dict = {}


def _turnover(p: dict) -> float:
    """策略本身每月換掉幾成（給隨機對照用）"""
    k = (p["N"], p["U"], p["w"])
    if k not in _TURN:
        pk = run(p).extra["picks"]
        ks = sorted(pk)
        tv = [len(set(pk[b]) - set(pk[a])) / max(1, len(pk[b])) for a, b in zip(ks, ks[1:])]
        _TURN[k] = float(np.mean(tv)) if tv else 1.0
    return _TURN[k]


def score_of(S: dict, w: str) -> np.ndarray:
    if w == "equal":
        return sum(S[k] for k in DIMS) / len(DIMS)
    if w in DIMS:
        return S[w]
    if w == "rev":     # 只用月營收類面向（4、6、7、9）
        return (S["ind"] + S["ops"] + S["comp"] + S["fut"]) / 4
    if w == "fin":     # 只用財報類面向（5、8）
        return (S["mix"] + S["peer"]) / 2
    if w.startswith("drop_"):
        ks = [k for k in DIMS if k != w[5:]]
        return sum(S[k] for k in ks) / len(ks)
    raise ValueError(w)


def run(p: dict, cost_mult: float = 1.0, seed: int | None = None, stop: float | None = None, gate_ma: int | None = None,
        start: str = "2015-01-01", ind_cap: int | None = None):
    """月底收盤算分數 → 隔天開盤：賣掉不在新名單的、買進新進名單的（留下的不動、不再平衡）；N 格等權、複利
    開盤漲停買不到（那格放現金到下個月）；開盤跌停賣不掉（隔天開盤再賣）；stop：進場價 −x 停損（跳空用開盤），停損後放現金到下個月
    gate_ma：加權指數收盤 < N 日均線時，月底不換新股、全部出清（大盤濾網，另測）"""
    import research_newstrat_lib as N_
    from bt import Result, costs
    G = N_.G
    F = N_.feats()
    O, L, A, K, BAD = G["O"], G["L"], G["A"], G["K"], G["BAD"]
    with np.errstate(invalid="ignore"):
        Oa, La = O * K, L * K
    cst = costs.cost("stock_swing", cost_mult)
    FT = factors(p["U"])
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= start)
    rng = np.random.default_rng(seed) if seed is not None else None
    tw_ma = None
    if gate_ma:
        import research_px as P
        tw_ma = P.ma1(G["TW"], gate_ma)
    Nn = p["N"]
    cash, pos, eq, expo, trades = 1.0, {}, {}, {}, []
    target, pend_sell, picks = None, set(), {}

    def close_pos(j, t, px, why):
        nonlocal cash
        q = pos.pop(j)
        v = q["val"] * px / q["last"]
        cash += v * (1 - cst / 2)
        trades.append({"in": days[q["t"]], "out": days[t], "ret": float(v * (1 - cst / 2) / q["amt"] - 1),
                       "hold": t - q["t"] + 1, "code": G["codes"][j], "why": why})

    for t in range(t0, len(days)):
        # 1 開盤：先把持股估到開盤價
        for j, q in pos.items():
            if np.isfinite(Oa[t, j]) and not BAD[t, j]:
                q["val"] *= Oa[t, j] / q["last"]
                q["last"] = Oa[t, j]
        sells = set(pend_sell)
        if target is not None:
            sells |= {j for j in pos if j not in target}
        pend_sell = set()
        for j in list(sells):
            if j not in pos:
                continue
            if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] <= F["ld"][t, j] + 1e-9:
                pend_sell.add(j)   # 停牌／開盤跌停：明天再賣
                continue
            close_pos(j, t, Oa[t, j], "換股")
        if target is not None:
            nav = cash + sum(q["val"] for q in pos.values())
            for j in target:
                if j in pos or len(pos) >= Nn:
                    continue
                if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] >= F["lu"][t, j] - 1e-9:
                    continue   # 開盤漲停買不到
                amt = min(cash, nav / Nn)
                if amt <= nav * 0.002:
                    break
                cash -= amt
                pos[j] = {"t": t, "px": Oa[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j]}
            target = None
        # 2 盤中停損、收盤估值
        for j in list(pos):
            q = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            if stop is not None:
                sp = q["px"] * (1 - stop)
                if q["t"] < t and Oa[t, j] <= sp and O[t, j] > F["ld"][t, j] + 1e-9:
                    close_pos(j, t, Oa[t, j], "停損（跳空）")
                    continue
                if La[t, j] <= sp and G["C"][t, j] > F["ld"][t, j] + 1e-9:
                    close_pos(j, t, sp, "停損")
                    continue
            q["val"] *= A[t, j] / q["last"]
            q["last"] = A[t, j]
        nav = cash + sum(q["val"] for q in pos.values())
        eq[days[t]] = nav
        expo[days[t]] = (nav - cash) / nav if nav > 0 else 0.0
        # 3 月底收盤：算新名單
        if t in FT and t + 1 < len(days):
            js, S, _ = FT[t]
            if tw_ma is not None and np.isfinite(tw_ma[t]) and G["TW"][t] < tw_ma[t]:
                target = set()
            elif rng is not None:
                # 隨機對照：換手率和策略一樣（保留 1−τ 的現有持股，其餘從股池隨機補），不然隨機組會多付很多換股成本
                keep_n = int(round(Nn * (1 - _turnover(p))))
                cur = [j for j in pos if j in set(js.tolist())]
                keep = set(int(x) for x in rng.permutation(cur)[:keep_n]) if cur else set()
                rest = [int(x) for x in rng.permutation(js) if int(x) not in keep]
                target = keep | set(rest[:Nn - len(keep)])
            else:
                sc = score_of(S, p["w"])
                order = np.argsort(-sc, kind="stable")
                if ind_cap:
                    REV_, INC_, CUM_, IND_, *_ = _fund()
                    cnt, keep = Counter(), []
                    for i in order:
                        k = IND_.get(G["codes"][int(js[i])], "")
                        if cnt[k] < ind_cap:
                            keep.append(i)
                            cnt[k] += 1
                        if len(keep) >= Nn:
                            break
                    order = np.array(keep, dtype=int)
                order = order[:Nn]
                target = set(int(js[i]) for i in order)
                picks[days[t]] = [G["codes"][int(js[i])] for i in order]
    return Result(eq=eq, trades=trades, expo=expo, extra={"picks": picks})


# ---------------- 報告 ----------------

def bench_curves(start: str):
    """加權指數（價格指數，不含股息）、0050 還原（yahoo_adj 有就用）"""
    import research_newstrat_lib as N_
    G = N_.G
    days = [d for d in G["days"] if d >= start]
    i0 = G["days"].index(days[0])
    out = {"加權指數（不含息）": {d: float(G["TW"][i0 + k] / G["TW"][i0]) for k, d in enumerate(days)}}
    try:   # 0050 還原（含息）：Yahoo adjclose（Actions 抓得到；沙盒抓不到就略過）
        import fetch_dm_assets as DM
        rows = DM.one("0050.TW") or []
        a = {r[0]: r[2] for r in rows if r[0] >= start and r[2]}
        if a:
            ds = sorted(a)
            out["0050（還原含息）"] = {d: a[d] / a[ds[0]] for d in ds}
    except Exception as e:  # noqa: BLE001
        print(f"0050 還原抓不到：{e!r}", flush=True)
    return out


def _stats(eq: dict, a: str | None = None, b: str | None = None):
    ds = [d for d in sorted(eq) if (a is None or d >= a) and (b is None or d <= b)]
    if len(ds) < 30:
        return None
    v = np.array([eq[d] for d in ds])
    r = v[1:] / v[:-1] - 1
    yrs = len(ds) / 245
    peak = np.maximum.accumulate(v)
    return {"cum": (v[-1] / v[0] - 1) * 100, "ann": ((v[-1] / v[0]) ** (1 / yrs) - 1) * 100,
            "sharpe": float(r.mean() / r.std() * np.sqrt(245)) if r.std() > 0 else None, "mdd": float((v / peak - 1).min() * 100)}


def _conclusion(st: dict, base) -> str:
    a, b = st.get("策略") or {}, st.get("0050（還原含息）")
    if not b:
        return "0050 含息基準沒抓到，結論待補。"
    lose = a.get("ann", 0) < b["ann"] and (a.get("sharpe") or 0) < (b.get("sharpe") or 0)
    return (f"{'實務上不建議（門檻判定看第 5 節）' if lose else '可以小量試行'}：同期 0050 含息年化 {b['ann']:+.1f}%、夏普 {b['sharpe']:.2f}、最大回撤 {b['mdd']:.1f}%；"
            f"贏勢股前 20 檔年化 {a['ann']:+.1f}%、夏普 {a['sharpe']:.2f}、最大回撤 {a['mdd']:.1f}%。"
            + ("報酬、夏普、回撤都輸給直接買 0050，只贏同股池隨機挑 20 檔。名單只適合當研究清單，不要取代 0050。" if lose else ""))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        fetch(float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 120)
        return
    import research_newstrat_lib as N_
    from bt import Spec
    G = N_.G
    REV, INC, CUM, IND, NAME, qfiles = _fund()
    print(f"季報檔：{qfiles[0] if qfiles else '—'}～{qfiles[-1] if qfiles else '—'}（{len(qfiles)} 季）；月營收 {len(REV)} 家", flush=True)
    SPEC = Spec(
        id="sw_winner", name="贏勢股選股（隱市致富地圖 9 面向，市值前 200 大取 20 檔，月換股）", kind="rotation",
        idea="照《隱市致富地圖》的贏勢股 9 個面向替台股打分數：產業在成長、毛利率和營益率在改善、營收最近加速、成長比同業快（市占率提升）、"
             "同業中成長和獲利較好又比較便宜、營收成長能延續。每月底從市值前 200 大（不含金融）挑總分前 20 檔、各 5% 等權，隔天開盤買、抱一個月再換。",
        economics="誰虧錢給你：對基本面變化反應慢的投資人（營收、毛利率改善後股價要幾個月才完全反映，盈餘公告後漂移、營收動能）；"
                  "為什麼沒被套利掉：基本面資料一個月或一季才更新一次，大型法人換股慢、而且很多人只看股價不看財報；"
                  "什麼情況會失效：大家都用月營收選股（台股月營收動能很擁擠）、景氣反轉時去年的高成長股一起修正、財報落後股價時（股價早就漲完）。",
        hypothesis="9 面向（可量化 6 個）總分前 20 檔的市值前 200 大股票，下個月報酬高於同股池隨機 20 檔與大盤",
        universe="上市櫃普通股（不含金融 28xx）、收盤 ≥ 10 元、有月營收與近 4 季財報；依月底市值（收盤 × 股本，股本＝累計淨利÷EPS）取前 U 大",
        entry="每月最後一個交易日收盤後算分數，取前 N 名；隔天開盤買新進名單的（開盤漲停買不到，那格放現金）",
        exit="下次月底換股時不在名單就隔天開盤賣（開盤跌停隔天再賣）；留在名單的不動",
        stop="不設停損（書中原版；另測 −15%）",
        sizing="N 格等權（預設 20 格、各 5%），複利；留下的不再平衡",
        execution="月底收盤算分數（月營收只用到上個月、季報只用法定期限已過的季）→ 隔天開盤成交",
        data=["data/research/winner/income（公開資訊觀測站 t163sb04 綜合損益彙總，2013Q1～2023Q2）＋data/fund/income（2023Q3 起）",
              "data/research/revenue_hist.json（月營收 2011-01～2023-08）＋data/fund/revenue（2023-09 起）",
              "data/research/yahoo_adj（還原日線）；產業別用 data/fund/revenue 最新一期"],
        start="2015-01-01", is_end="2020-12-31",
        params={"N": 20, "U": 200, "w": "equal"},
        grid={"N": [10, 20, 30], "U": [100, 200, 300]},
        cost="stock_swing", capital_note="20 格等權（每格 5%）；100 萬本金每檔約 5 萬，200 萬以上比較好買整張",
        script="scripts/research_winner.py", oos_clean=True,
        notes=["書沒寫各面向權重，事前定可量化面向等權", "面向 1、2、3 無法量化或沒有公開歷史，未納入"])
    p = SPEC.params
    base = run(p)
    from bt import validate as V
    fmt = lambda m: (f"夏普 {m.get('sharpe') or 0:.2f}、年化 {V.annual(m) or 0:+.1f}%、DD {m.get('mdd') or 0:.1f}%、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、勝率 {(m.get('trades') or {}).get('win') or 0:.0f}%" if m else "不知道")  # noqa: E731
    # 各面向單獨、拿掉一個、營收類／財報類
    alt = {}
    for w in list(DIMS) + ["rev", "fin"] + [f"drop_{k}" for k in DIMS]:
        alt[w] = V.metrics(run({**p, "w": w}))
        print(w, fmt(alt[w]), flush=True)
    m_stop = V.metrics(run(p, stop=0.15))
    m_gate = V.metrics(run(p, gate_ma=200))
    m_univ = V.metrics(run({**p, "N": p["U"]}))   # 股池全部等權（＝同股池的被動組合）
    r_cap = run(p, ind_cap=4)
    m_cap = V.metrics(r_cap)
    print("同產業最多 4 檔", fmt(m_cap), flush=True)
    # 基準
    bc = bench_curves(SPEC.start)
    curves = {"策略": base.eq, "策略＋同產業最多 4 檔": r_cap.eq, "股池等權（市值前 200 全買）": run({**p, "N": p["U"]}).eq, **bc}
    st = {k: _stats(v) for k, v in curves.items()}
    st_is = {k: _stats(v, None, SPEC.is_end) for k, v in curves.items()}
    st_oos = {k: _stats(v, "2021-01-01") for k, v in curves.items()}
    yr = {}
    for k, v in curves.items():
        ds = sorted(v)
        yy = {}
        for d in ds:
            yy.setdefault(d[:4], [v[d], v[d]])[1] = v[d]
        prev_end = None
        out_y = {}
        for y in sorted(yy):
            a0 = prev_end if prev_end is not None else yy[y][0]
            out_y[y] = (yy[y][1] / a0 - 1) * 100
            prev_end = yy[y][1]
        yr[k] = out_y
    # 常被選中的股票、最近名單
    picks = base.extra["picks"]
    cnt = Counter(c for v in picks.values() for c in v)
    top_names = "、".join(f"{c} {NAME.get(c, '')}（{n} 個月）" for c, n in cnt.most_common(15))
    last_d = max(picks) if picks else None
    last = "、".join(f"{c} {NAME.get(c, '')}" for c in picks.get(last_d, []))
    # 歷史案例：每筆最好／最差
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%（{x['hold']} 天）" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%（{x['hold']} 天）" for x in tr[:5]]
    if last_d:
        cases.append(f"最近一次名單（{last_d} 收盤算、隔天開盤買）：{last}")
    cases.append(f"最常被選中：{top_names}")
    # 換手
    turn = []
    ks = sorted(picks)
    for a, b in zip(ks, ks[1:]):
        turn.append(len(set(picks[b]) - set(picks[a])) / max(1, len(picks[b])))
    texts = {
        "conclusion": _conclusion(st, base),
        "opt": [("檔數 N 10／20／30（已測，參數鄰近）", "見第 5 節"),
                ("股池 市值前 100／200／300（已測，參數鄰近）", "見第 5 節"),
                ("各面向單獨選前 20（已測）", "；".join(f"{DIM_NAME[k]} {fmt(alt[k])}" for k in DIMS)),
                ("拿掉一個面向（已測）", "；".join(f"拿掉{DIM_NAME[k]} {fmt(alt['drop_' + k])}" for k in DIMS)),
                ("只用月營收類（4、6、7、9）／只用財報類（5、8）（已測）", f"月營收類 {fmt(alt['rev'])}；財報類 {fmt(alt['fin'])}"),
                ("停損 −15%（已測）", fmt(m_stop)),
                ("大盤濾網：加權 < 200 日線時月底全部出清（已測）", fmt(m_gate)),
                ("同產業最多 4 檔（避免集中在同一個景氣循環，已測）", fmt(m_cap)),
                ("股池全部等權（對照，不是優化）", fmt(m_univ)),
                ("面向 3 股權結構（前 10 大股東 > 50%）", "未測：前 10 大股東沒有公開歷史檔，集保大戶只有約 1 年"),
                ("加上價格動能（52 週高點附近）或和「三因子合成前 30 檔」混合", "未測"),
                ("面向 1、2、9 的質化判斷（專注本業、領導者、新市場）", "未測：沒辦法量化，要人工"),
                ("權重改成依樣本內 IC 加權", "未測（容易過度配適）")],
        "app": f"每月最後一個交易日收盤後（月營收 10 日前已公布、季報看法定期限）重算，隔天開盤買新進名單、賣掉掉出名單的，留下的不動。"
               f"平均每月換手 {np.mean(turn) * 100:.0f}%（約 {np.mean(turn) * p['N']:.1f} 檔）。" if turn else "（無）",
        "cases": cases,
        "extra_md": "## 和大盤比較（書的做法：累積報酬對大盤）\n\n| 組合 | 全期累積 | 年化 | 夏普 | 最大回撤 | 樣本內年化 | 樣本外年化 |\n|---|---|---|---|---|---|---|\n"
                    + "\n".join(f"| {k} | {v['cum']:+.0f}% | {v['ann']:+.1f}% | {v['sharpe'] or 0:.2f} | {v['mdd']:.1f}% | "
                                f"{(st_is.get(k) or {}).get('ann', float('nan')):+.1f}% | {(st_oos.get(k) or {}).get('ann', float('nan')):+.1f}% |"
                                for k, v in st.items() if v)
                    + "\n\n逐年報酬：\n\n| 年 | " + " | ".join(yr) + " |\n|---|" + "---|" * len(yr) + "\n"
                    + "\n".join(f"| {y} | " + " | ".join(f"{yr[k].get(y, float('nan')):+.0f}%" for k in yr) + " |" for y in sorted(yr["策略"]))
                    + "\n\n資料涵蓋：季報 " + (f"{qfiles[0]}～{qfiles[-1]}（{len(qfiles)} 季）" if qfiles else "沒有") + "；面向 1、2、3 未納入。"}
    summary = {"stats": st, "is": st_is, "oos": st_oos, "alt": {k: V._short(v) for k, v in alt.items()},
               "stop15": V._short(m_stop), "indcap4": V._short(m_cap), "yearly": yr, "gate200": V._short(m_gate), "univ": V._short(m_univ),
               "top": cnt.most_common(30), "last": [last_d, picks.get(last_d)], "turnover": float(np.mean(turn)) if turn else None,
               "quarters": qfiles}
    WDIR().mkdir(parents=True, exist_ok=True)
    (WDIR() / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    print(json.dumps(st, ensure_ascii=False, default=float), flush=True)
    N_.main_for(SPEC, run, texts, N_.data_check_px,
                "只有現在還掛牌的股票（沒有下市股價格）→ 實際會比回測差；產業別用現在的分類；股本用累計淨利÷EPS 估（虧損接近 0 的季跳過）；"
                "季報用彙總表當時申報的數字（不含之後追溯重編）", walk=True)


if __name__ == "__main__":
    main()
