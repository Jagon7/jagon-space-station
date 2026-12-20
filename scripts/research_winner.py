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
# 景氣循環股（第二輪「排除循環股」用；名單是現在的認知，有後見之明，報告註明）
CYC_CODES = {"2408", "2344", "2337", "3006", "8299", "3260", "2451", "5289", "6770", "4967", "8271", "6531",   # 記憶體
             "2409", "3481", "6116"}                                                                          # 面板
CYC_IND = {"航運業", "鋼鐵工業", "塑膠工業"}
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
        X = {k: np.full(n, np.nan) for k in ("indg", "ind3", "dgm", "dopm", "nivr", "r3", "acc", "share", "rg", "opm", "ey", "cagr",
                                             "gmpos", "dgm_low", "gm2down")}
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
            # 毛利率在自己近 5 年（20 季）區間的位置、連 2 季下滑（第二輪：循環股處理、營運轉差出場）
            gms = []
            for k in range(20):
                x = inc.get(_qprev(*qs[0], k))
                gms.append(x[1] / x[0] if x and x[0] and x[0] > 0 and x[1] is not None else np.nan)
            gv = np.array(gms)
            if np.isfinite(gv[0]) and np.isfinite(gv).sum() >= 8:
                lo, hi = np.nanmin(gv), np.nanmax(gv)
                X["gmpos"][i] = (gv[0] - lo) / (hi - lo) if hi > lo else 0.5
                if np.isfinite(X["dgm"][i]):
                    X["dgm_low"][i] = X["dgm"][i] - (1.0 if X["gmpos"][i] > 0.5 else 0.0)
            if np.all(np.isfinite(gv[:3])):
                X["gm2down"][i] = 1.0 if gv[0] < gv[1] < gv[2] else 0.0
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
             "fut": P["cagr"],
             "mix_low": (P["dgm_low"] + P["dopm"] + P["nivr"]) / 3}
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
_BENCH: dict = {}   # 畫圖用的基準曲線（0050 含息），main／v2 抓到後放進來


def _turnover(p: dict) -> float:
    """策略本身每月換掉幾成（給隨機對照用）"""
    k = repr(sorted(p.items()))
    if k not in _TURN:
        pk = run(p).extra["picks"]
        ks = sorted(pk)
        tv = [len(set(pk[b]) - set(pk[a])) / max(1, len(pk[b])) for a, b in zip(ks, ks[1:])]
        _TURN[k] = float(np.mean(tv)) if tv else 1.0
    return _TURN[k]


_ICW: dict = {}   # 依重要性加權：樣本內（≤ 2020-12-31）各面向和下個月報酬的平均等級相關（IC），負的當 0


def score_of(S: dict, w: str, gm: str = "chg") -> np.ndarray:
    if gm == "low":
        S = {**S, "mix": S["mix_low"]}
    if w == "ic":
        tot = sum(_ICW.values()) or 1.0
        return sum(S[k] * _ICW.get(k, 0.0) / tot for k in DIMS)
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
    """第二輪選項（都放在 p，沒有就是原版）：
      w="ic" 依重要性加權；wt="score" 依分數配資金（不是每格 5%）；gm="low" 毛利率在自己 5 年區間下半段才算改善
      excl="cyc" 排除記憶體／面板／航運／鋼鐵／塑化；px="ma200"／"hi52" 進場價格確認；q=1 品質門檻（營益率 > 0、營收年增 > 0）
      stop=x 固定停損；trail=x 從持有後最高點回落 x 出場；mom="ma20"／"ma60" 收盤跌破均線隔天開盤賣（到下個月底前不買回）
      biz=1 營運轉差（近 3 個月營收年增 < 0 或毛利率連 2 季下滑）就不留、不買"""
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
    stop = p.get("stop", stop)
    trail, mom = p.get("trail"), p.get("mom")
    mom_ma = F[mom] if mom else None
    hi52 = F["hi250"] if p.get("px") == "hi52" else None
    ma200 = None
    if p.get("px") == "ma200":
        import research_px as P2
        ma200 = P2.rmean(A, 200)
    REVx, INCx, CUMx, INDx, *_ = _fund()
    wts: dict = {}
    mom_out: set = set()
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
        why_sell = {j: f"跌破 {mom[2:]} 日線" for j in mom_out}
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
            close_pos(j, t, Oa[t, j], why_sell.get(j, "換股（掉出名單）"))
        if target is not None:
            nav = cash + sum(q["val"] for q in pos.values())
            for j in target:
                if j in pos or len(pos) >= Nn or j in mom_out:
                    continue
                if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] >= F["lu"][t, j] - 1e-9:
                    continue   # 開盤漲停買不到
                amt = min(cash, nav * wts.get(j, 1.0 / Nn))
                if amt <= nav * 0.002:
                    continue
                cash -= amt
                pos[j] = {"t": t, "px": Oa[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j], "hi": Oa[t, j]}
            target = None
        mom_out = {j for j in mom_out if j in pos}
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
            if trail is not None:
                tp = q["hi"] * (1 - trail)
                if q["t"] < t and Oa[t, j] <= tp and O[t, j] > F["ld"][t, j] + 1e-9:
                    close_pos(j, t, Oa[t, j], "移動停損（跳空）")
                    continue
                if La[t, j] <= tp and G["C"][t, j] > F["ld"][t, j] + 1e-9:
                    close_pos(j, t, tp, "移動停損")
                    continue
            q["val"] *= A[t, j] / q["last"]
            q["last"] = A[t, j]
            q["hi"] = max(q["hi"], A[t, j])
            if mom_ma is not None and np.isfinite(mom_ma[t, j]) and A[t, j] < mom_ma[t, j]:
                pend_sell.add(j)   # 動能轉弱：收盤跌破均線，隔天開盤賣
                mom_out.add(j)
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
                sc = score_of(S, p["w"], p.get("gm", "chg")).astype(float).copy()
                X = FT[t][2]["X"]
                codes_u = FT[t][2]["codes"]
                for i, j in enumerate(js):
                    c = codes_u[i]
                    if p.get("excl") == "cyc" and (c in CYC_CODES or INDx.get(c, "") in CYC_IND):
                        sc[i] = -np.inf
                    if p.get("q") and not (X["opm"][i] is not None and X["opm"][i] > 0 and X["rg"][i] is not None and X["rg"][i] > 0):
                        sc[i] = -np.inf
                    if p.get("biz") and ((X["r3"][i] is not None and np.isfinite(X["r3"][i]) and X["r3"][i] < 0) or X["gm2down"][i] == 1.0):
                        sc[i] = -np.inf
                    if ma200 is not None and not (np.isfinite(ma200[t, j]) and A[t, j] > ma200[t, j]):
                        sc[i] = -np.inf
                    if hi52 is not None and not (np.isfinite(hi52[t, j]) and A[t, j] >= hi52[t, j] * 0.85):
                        sc[i] = -np.inf
                order = np.argsort(-sc, kind="stable")
                order = np.array([i for i in order if np.isfinite(sc[i])], dtype=int)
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
                if p.get("wt") == "score" and len(order):
                    v = np.maximum(sc[order], 0) + 1e-9
                    wts = {int(js[i]): float(x) for i, x in zip(order, v / v.sum() * len(order) / Nn)}
                else:
                    wts = {}
                picks[days[t]] = [G["codes"][int(js[i])] for i in order]
    tl = len(days) - 1
    names = _fund()[4]
    open_ = [{"code": G["codes"][j], "name": names.get(G["codes"][j], ""), "in": days[q["t"]],
              "ret": float(q["val"] * (1 - cst / 2) / q["amt"] - 1), "w": float(q["val"] / nav) if nav > 0 else None}
             for j, q in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"picks": picks, "open": open_, "curves": dict(_BENCH), "last": days[tl]})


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
    if "0050（還原含息）" in bc:
        _BENCH["0050（還原含息）"] = bc["0050（還原含息）"]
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


# ---------------- 第二輪（2026-12-20 使用者：重要性加權、停損／動能轉弱出場，加上 5 個改法） ----------------

def ic_weights(U: int, is_end: str) -> dict:
    """樣本內每個月底：各面向分數和「下個月底報酬」的等級相關，取平均（樣本外不用）"""
    import research_newstrat_lib as N_
    G = N_.G
    FT = factors(U)
    ts = sorted(FT)
    acc = defaultdict(list)
    for a, b in zip(ts, ts[1:]):
        if G["days"][a] > is_end or G["days"][b] > is_end:
            break
        js, S, _ = FT[a]
        with np.errstate(invalid="ignore", divide="ignore"):
            r = G["A"][b, js] / G["A"][a, js] - 1
        ok = np.isfinite(r)
        if ok.sum() < 30:
            continue
        rr = _pct(r[ok])
        for k in DIMS:
            x = _pct(S[k][ok])
            acc[k].append(float(np.corrcoef(x, rr)[0, 1]))
    return {k: float(np.mean(v)) for k, v in acc.items()}


def _blend(a: dict, b: dict, wa: float) -> dict:
    """兩條資金曲線每天照固定比例混合（每天再平衡的近似）"""
    ds = [d for d in sorted(a) if d in b]
    eq, v = {}, 1.0
    for x, y in zip(ds, ds[1:]):
        v *= 1 + wa * (a[y] / a[x] - 1) + (1 - wa) * (b[y] / b[x] - 1)
        eq[y] = v
    return eq


def v2():
    import research_newstrat_lib as N_
    from bt import Spec
    from bt import validate as V
    IS_END = "2020-12-31"
    base = {"N": 20, "U": 200, "w": "equal"}
    _ICW.update({k: max(0.0, v) for k, v in ic_weights(200, IS_END).items()})
    ic_raw = ic_weights(200, IS_END)
    print("樣本內 IC：", {k: round(v, 4) for k, v in ic_raw.items()}, flush=True)
    V_ = [  # (群組, 名稱, 參數)
        ("原版", "原版（6 面向等權、每格 5%、不停損）", {}),
        ("權重", "依重要性加權（樣本內 IC）", {"w": "ic"}),
        ("權重", "依分數配資金", {"wt": "score"}),
        ("權重", "重要性加權＋依分數配資金", {"w": "ic", "wt": "score"}),
        ("出場", "停損 −10%", {"stop": 0.10}),
        ("出場", "停損 −15%", {"stop": 0.15}),
        ("出場", "停損 −20%", {"stop": 0.20}),
        ("出場", "移動停損：最高點回落 20%", {"trail": 0.20}),
        ("出場", "動能轉弱：跌破 20 日線", {"mom": "ma20"}),
        ("出場", "動能轉弱：跌破 60 日線", {"mom": "ma60"}),
        ("出場", "營運轉差（3 個月營收年增 < 0 或毛利率連 2 季降）", {"biz": 1}),
        ("進場", "股價在 200 日線上", {"px": "ma200"}),
        ("進場", "離 52 週高點 15% 內", {"px": "hi52"}),
        ("循環", "排除記憶體／面板／航運／鋼鐵／塑化", {"excl": "cyc"}),
        ("循環", "毛利率在自己 5 年區間下半段才算改善", {"gm": "low"}),
        ("單面向", "只用營運狀況＋品質門檻", {"w": "ops", "q": 1}),
    ]
    rows, res = [], {}
    for g, nm, o in V_:
        q = {**base, **o}
        r = run(q)
        res[nm] = r
        m, a, b = V.metrics(r) or {}, V.metrics(r, None, IS_END) or {}, V.metrics(r, "2021-01-01") or {}
        t = m.get("trades") or {}
        rows.append({"g": g, "name": nm, "p": o, "sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"),
                     "avg": t.get("avg"), "med": t.get("med"), "win": t.get("win"), "n": t.get("n"), "hold": t.get("holdAvg"),
                     "is": a.get("sharpe"), "oos": b.get("sharpe"), "oosAnn": V.annual(b)})
        print(f"{nm:40s} 夏普 {m.get('sharpe') or 0:.2f} 年化 {V.annual(m) or 0:+.1f}% DD {m.get('mdd') or 0:.1f}% "
              f"樣本內 {a.get('sharpe') or 0:.2f} 樣本外 {b.get('sharpe') or 0:.2f}", flush=True)
    # 組合：每一群挑樣本內夏普最高、而且比原版樣本內好的（只看樣本內）
    is0 = rows[0]["is"] or 0
    combo, chosen = {}, []
    for g in ("權重", "出場", "進場", "循環"):
        cand = [r for r in rows if r["g"] == g and (r["is"] or -9) > is0]
        if cand:
            best = max(cand, key=lambda r: r["is"])
            combo.update(best["p"])
            chosen.append(best["name"])
    print("組合（樣本內挑）：", chosen, combo, flush=True)
    bc = bench_curves("2015-01-01")
    b50 = bc.get("0050（還原含息）")
    if b50:
        _BENCH["0050（還原含息）"] = b50
    combo_p = {**base, **combo}
    r_combo = run(combo_p)
    blends = {}
    if b50:
        for nm, r in (("原版", res[rows[0]["name"]]), ("組合", r_combo)):
            for wa in (0.3, 0.5):
                blends[f"0050 {int((1 - wa) * 100)}%＋{nm} {int(wa * 100)}%"] = _blend(r.eq, b50, wa)
    curves = {"0050（還原含息）": b50, "原版": res[rows[0]["name"]].eq, "組合": r_combo.eq, **blends}
    st = {k: {"all": _stats(v), "is": _stats(v, None, IS_END), "oos": _stats(v, "2021-01-01")} for k, v in curves.items() if v}
    f1 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    tbl = "\n".join(f"| {r['g']} | {r['name']} | {f1(r['sharpe'])} | {f1(r['ann'], 1)}% | {f1(r['mdd'], 1)}% | {f1(r['avg'])}%（中位 {f1(r['med'])}%）／{f1(r['win'], 0)}% | "
                     f"{r['n']} | {f1(r['hold'], 0)} | {f1(r['is'])} | {f1(r['oos'])}（年化 {f1(r['oosAnn'], 1)}%） |" for r in rows)
    btbl = "\n".join(f"| {k} | {v['all']['cum']:+.0f}% | {v['all']['ann']:+.1f}% | {v['all']['sharpe'] or 0:.2f} | {v['all']['mdd']:.1f}% | "
                      f"{(v['is'] or {}).get('ann', float('nan')):+.1f}%／{(v['is'] or {}).get('sharpe') or 0:.2f} | {(v['oos'] or {}).get('ann', float('nan')):+.1f}%／{(v['oos'] or {}).get('sharpe') or 0:.2f} |"
                      for k, v in st.items() if v["all"])
    WDIR().mkdir(parents=True, exist_ok=True)
    # 持股明細：每月名單、目前持股（權重、進場日、未實現報酬）
    (WDIR() / "v2_holdings.json").write_text(json.dumps({"picks": r_combo.extra["picks"], "open": r_combo.extra["open"],
                                                          "asof": r_combo.extra["last"], "params": combo_p},
                                                         ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    cmp_md = ""
    from bt import report as RP
    plt = RP.plt_setup()
    if plt is not None:
        import datetime as _dt
        fig, ax = plt.subplots(2, 1, figsize=(10, 7.5), gridspec_kw={"height_ratios": [3, 1.4]})
        for k, v in curves.items():
            if not v:
                continue
            xs = sorted(v)
            b0 = v[xs[0]]
            y = np.array([v[d] / b0 for d in xs])
            X = [_dt.date.fromisoformat(d) for d in xs]
            lw = 2.0 if k in ("組合", "0050（還原含息）") else 1.1
            ax[0].plot(X, y, lw=lw, label=k)
            ax[1].plot(X, (y / np.maximum.accumulate(y) - 1) * 100, lw=lw, label=k)
        ax[0].set_yscale("log")
        RP.logfmt(ax[0])
        ax[0].set_title("贏勢股：原版、第二輪組合、0050 含息、核心＋衛星（起點＝1，對數刻度）")
        ax[0].legend(fontsize=8, loc="upper left")
        ax[1].set_title("回撤（%）")
        for a in ax:
            a.grid(alpha=0.3)
            a.axvline(_dt.date.fromisoformat(IS_END), color="#d29922", ls="--", lw=1)
        fig.tight_layout()
        (RP.DOCS / "img").mkdir(parents=True, exist_ok=True)
        fig.savefig(RP.DOCS / "img" / "sw_winner_v2_compare.png", dpi=110)
        plt.close(fig)
        cmp_md = "\n\n![原版、組合、0050、核心＋衛星的權益曲線與回撤](img/sw_winner_v2_compare.png)"
    op = r_combo.extra["open"]
    hold_md = ("\n\n## 目前持股（" + r_combo.extra["last"] + " 收盤）\n\n| 代號 | 名稱 | 進場日 | 未實現（扣成本） | 占資金 |\n|---|---|---|---|---|\n"
               + "\n".join(f"| {o['code']} | {o['name']} | {o['in']} | {o['ret'] * 100:+.1f}% | {(o['w'] or 0) * 100:.1f}% |" for o in sorted(op, key=lambda o: -(o['w'] or 0)))
               + "\n\n每月名單：`data/research/winner/v2_holdings.json`；逐筆進出：`data/research/reports/sw_winner_v2_trades.csv`") if op else ""
    (WDIR() / "v2.json").write_text(json.dumps({"ic": ic_raw, "rows": rows, "combo": combo, "chosen": chosen, "curves_stats": st},
                                               ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    nm_combo = "＋".join(chosen) or "原版（沒有比原版好的）"
    SPEC = Spec(
        id="sw_winner_v2", name=f"贏勢股第二輪組合（{nm_combo}）", kind="rotation",
        idea="第一輪贏勢股（隱市致富地圖 9 面向）輸 0050，使用者要求測：重要性加權、停損與動能轉弱出場，以及排除循環股、股價確認、營運轉差出場。"
             "每一群改法只用樣本內（2015～2020）挑最好的，再組合起來。",
        economics="同第一輪：吃市場對基本面改善的反應不足；第二輪想砍掉「景氣高峰才買進、跌很久才賣」的大虧。失效：基本面落後股價、循環反轉太快。",
        hypothesis="第二輪組合在樣本外贏原版、而且接近或贏 0050 含息",
        universe="同第一輪：市值前 200 大（不含金融）、收盤 ≥ 10 元",
        entry="月底收盤算分數（組合規則見參數），隔天開盤買", exit="掉出名單、或組合裡的出場規則觸發，隔天開盤賣",
        stop=("固定停損 " + str(combo.get("stop")) if combo.get("stop") else "") + ("移動停損 " + str(combo.get("trail")) if combo.get("trail") else "")
             + ("跌破 " + combo.get("mom", "") if combo.get("mom") else "") + ("營運轉差出場" if combo.get("biz") else "") or "不設停損",
        sizing="20 格" + ("、依分數配資金" if combo.get("wt") == "score" else "等權（各 5%）") + "、複利",
        execution="同第一輪：月營收只用到上個月、季報只用法定期限已過的季 → 隔天開盤成交；停損碰到就出（跳空用開盤）",
        data=["同第一輪（data/research/winner/income、revenue_hist、fund/revenue、yahoo_adj）"],
        start="2015-01-01", is_end=IS_END, params=combo_p,
        grid={"N": [10, 20, 30], "U": [100, 200, 300]},
        cost="stock_swing", capital_note="20 格（每格約 5%）", script="scripts/research_winner.py v2", oos_clean=False,
        notes=["改法是看過第一輪全期結果才想的 → 樣本外不乾淨", "排除循環股的名單是現在的認知（後見之明）"])
    o50 = (st.get("0050（還原含息）") or {}).get("all") or {}
    oc = st["組合"]["all"]
    concl = (f"組合（{nm_combo}）全期年化 {oc['ann']:+.1f}%、夏普 {oc['sharpe'] or 0:.2f}、最大回撤 {oc['mdd']:.1f}%；"
             f"0050 含息 {o50.get('ann', float('nan')):+.1f}%、{o50.get('sharpe') or 0:.2f}、{o50.get('mdd', float('nan')):.1f}%。"
             + ("仍然輸 0050。" if oc["ann"] < o50.get("ann", 0) and (oc["sharpe"] or 0) < (o50.get("sharpe") or 0) else "報酬或夏普贏 0050，但樣本外不乾淨，要先紙上試行。"))
    texts = {"conclusion": concl,
             "opt": [(r["name"] + "（已測）", f"夏普 {f1(r['sharpe'])}、年化 {f1(r['ann'], 1)}%、DD {f1(r['mdd'], 1)}%、樣本內 {f1(r['is'])}／樣本外 {f1(r['oos'])}") for r in rows[1:]]
                    + [("券商報告／共識預估（未來展望）", "未測：歷史資料要付費（TEJ、IBES），專案規定不用"),
                       ("法說會營收／毛利率指引", "未測：只有 PDF 文字，沒有結構化歷史，不知道能不能可靠量化")],
             "app": "見回報；第二輪是研究，沒上線、沒推播。",
             "extra_md": "## 第二輪所有變體（同一股池、市值前 200、前 20 檔；樣本內 2015～2020、樣本外 2021～）\n\n"
                         "| 群組 | 變體 | 夏普 | 年化 | DD | 每筆／勝率 | 筆數 | 平均持有 | 樣本內夏普 | 樣本外夏普 |\n|---|---|---|---|---|---|---|---|---|---|\n" + tbl
                         + "\n\n樣本內各面向 IC（月）：" + "、".join(f"{DIM_NAME[k]} {v:+.3f}" for k, v in ic_raw.items())
                         + "\n\n組合（每群取樣本內夏普最高且優於原版的）：" + nm_combo
                         + "\n\n## 和 0050 比較、核心＋衛星\n\n| 組合 | 全期累積 | 年化 | 夏普 | DD | 樣本內 年化／夏普 | 樣本外 年化／夏普 |\n|---|---|---|---|---|---|---|\n" + btbl
                         + "\n\n核心＋衛星是每天照比例混合兩條資金曲線（每天再平衡的近似，實際每月再平衡會略有差異）。" + cmp_md + hold_md}
    N_.main_for(SPEC, run, texts, N_.data_check_px,
                "同第一輪：只有現在還掛牌的股票（存活者偏差）；產業別用現在的分類；排除循環股名單有後見之明；改法看過第一輪結果才定（樣本外不乾淨）", walk=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "v2":
        v2()
    else:
        main()
