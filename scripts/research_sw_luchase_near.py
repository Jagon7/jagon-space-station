#!/usr/bin/env python3
"""
隔日沖（1 分 K）：貼近漲停才追（追漲停修正版）—— 2026-12-12 使用者：「追漲停應該是真的臨近漲停了才追進去，不然賭太大、勝率太低」
  盤中第一次漲到「真實漲停價下 1 檔」就用那個價買（mode=t1；mode=lu＝掛漲停價排隊）；
  收盤鎖漲停 → 抱到隔天 09:05 賣；沒鎖 → 當天收盤賣（當沖）；不設停損（1%／2%／3% 停損都測過，都更差）
  再用「進場當下就知道」的分數挑（首板、10:00 後才觸發…），分數 ≥ th 才買
資料：同 research_sw_luchase.py（data/research/intraday_1m，2023 起「盤中最高到理論漲停 −3% 以內」的股池股票全抓，已校正選樣偏差）
真實漲停價：1 分 K 的原始價（Shioaji）對齊檔位；參考價（對齊檔位）× 1.1 向下取檔位。
  ⚠ 日線的 F["lu"] 是「漲停 −0.5%」的寬鬆判斷門檻（為了抓到 Yahoo 單精度價格的漲停），不能拿來當成交價（2026-12-12 第一版就是錯在這裡）
用法：python scripts/research_sw_luchase_near.py [--md]
"""
from __future__ import annotations

import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_m1 as M1  # noqa: E402
import research_newstrat_lib as N  # noqa: E402
import research_sw_luchase as LC  # noqa: E402
from bt import Result, Spec, checks, costs  # noqa: E402

LAST = LC.LAST   # 13:24 以後不進場

SPEC = Spec(
    id="sw_luchase_near",
    name="貼近漲停才追（追漲停修正版，隔日沖）",
    kind="swing",
    idea="使用者的修正：追漲停要「真的快漲停了」才追，不要在漲停 −3% 就買。做法：盤中第一次漲到漲停價下 1 檔就用那個價買；"
         "收盤鎖漲停 → 抱到隔天 09:05 賣（賺隔天開高）；沒鎖住 → 當天收盤賣。再用進場當下就知道的分數挑：首板（昨天沒漲停）、"
         "10:00 後才觸發、觸發前全市場已經有 ≥ 10 檔碰過漲停、同產業已經有 ≥ 3 檔先漲停、股價 < 50 元各 +1；"
         "跳空開高 ≥ 3%、融資買進佔成交 ≥ 15%、20 日已漲 ≥ 20% 各 −1；分數 ≥ 3 才買。",
    economics="誰虧錢給你：隔天開盤追價、排隊沒買到的人（收盤鎖漲停 → 隔天常開高）。原版（漲停 −3% 就買）虧在「沒鎖住的那一半」："
              "沒鎖的收盤平均 −3.3%，鎖住的隔天才 +2.8%，鎖住率要 64% 才打平。越貼近漲停買，鎖住率越高（50% → 70%），"
              "但隔天賺的也越少（+2.8% → +1.9%），因為價格已經更接近「鎖住後的公平價」——只靠「貼近」本身還是不賺。"
              "分數挑的是「題材擴散、慢慢推上去的首板」：族群一起漲（同產業先漲停）、市場熱（很多檔碰漲停）、不是一開盤就衝（散戶衝動單少）、"
              "低價股（散戶隔天追得動）；反過來，連板、跳空太高、融資追價多、20 日已經大漲的，隔天比較容易被倒貨。"
              "為什麼沒被套利掉：每筆利潤小（+0.3%），要 1 分 K 盯盤、排隊會買不到（樂觀／悲觀成交差 0.2～0.4%），大資金做不了。"
              "什麼情況會失效：空頭、漲停家數少的時期；排隊成交比假設差（悲觀成交時邊際很薄）。",
    hypothesis="貼近漲停買進後，鎖住率夠高、而且題材擴散的首板隔天開高 → 加上分數過濾後扣成本有正報酬",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、沒開漲停、盤中最高到理論漲停 −3% 以內（有 1 分 K 的，2023 起）",
    entry="盤中第一次漲到真實漲停價下 1 檔（mode=t1）→ 用那個價買（那一分鐘一開就在漲停買不到）；13:24 以後不進場；分數 ≥ th 才買；一天最多 10 檔（先觸發的先買）",
    exit="收盤鎖漲停 → 隔天 09:05 賣（1 分 K）；收盤沒鎖 → 當天收盤賣",
    stop="不設停損（1%／2%／3% 停損都測過，每筆都更差：停損後常又拉回漲停）",
    sizing="每筆 1 單位（例：10 萬），一天最多 10 檔；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="樂觀成交（fill=opt）：觸價那一分鐘用觸發價成交；悲觀成交（fill=pes）：那一分鐘結束才下單，下一分鐘開盤 < 漲停用開盤價、"
              "否則在漲停排隊等打開才成交（沒打開＝沒買到）；當天賣算當沖成本 0.23%、抱隔天算波段成本 0.47%",
    data=["data/research/intraday_1m（1 分 K 原始價，intraday_need_px ④）", "data/research/yahoo_adj（日線：股池、收盤、隔天價格）",
          "data/research/margin_stock.json.gz（融資買進，2021-11 起）", "data/industry/moneydj.json（產業分類，算同產業先漲停）"],
    start="2023-01-03",
    is_end="2024-12-31",
    params={"mode": "t1", "fill": "opt", "th": 3, "n": 10},
    grid={"th": [2, 3, 4]},
    cost="stock_swing",
    capital_note="每筆 1 單位（建議 5～10 萬），一天最多 10 檔；平均一天約 3～6 筆",
    script="scripts/research_sw_luchase_near.py",
    live="未上線（研究）",
    oos_clean=False,
)


def _tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1.0 if p < 1000 else 5.0


def _snap(a: np.ndarray) -> np.ndarray:
    tk = np.vectorize(_tick)(a)
    return np.round(a / tk) * tk


def _true_lu(t: int, j: int, sc: float) -> float:
    """真實漲停價（原始價尺度）：參考價對齊檔位 × 1.1 向下取檔位"""
    r = N.G["REF"][t, j] * sc
    r = round(r / _tick(r)) * _tick(r)
    u = r * 1.1
    tu = _tick(u)
    return float(np.floor(u / tu + 1e-6) * tu)


def _industry() -> dict:
    d = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))
    out: dict = {}
    for k, v in d["industries"].items():
        for c in (v.get("leaves", {}).get(k, {}) or {}).get("codes", []) or []:
            out.setdefault(c, v["name"])
    for k, v in d["industries"].items():
        for lv in v.get("leaves", {}).values():
            for c in lv.get("codes", []):
                out.setdefault(c, v["name"])
    return out


def _margin_buy_share() -> np.ndarray:
    """融資買進佔成交量（2021-11 起；之前 NaN）"""
    G = N.G
    V = G["V"]
    T, J = V.shape
    di, ci = G["di"], {c: i for i, c in enumerate(G["codes"])}
    buy = np.full((T, J), np.nan)
    mg = json.load(gzip.open(N.P.DATA / "research" / "margin_stock.json.gz"))
    for c, rows in mg["codes"].items():
        j = ci.get(c)
        if j is None:
            continue
        for k, d in enumerate(mg["days"]):
            t = di.get(d)
            if t is not None and rows[k] and rows[k][1] is not None:
                buy[t, j] = rows[k][1]
    with np.errstate(invalid="ignore", divide="ignore"):
        return buy * 1000 / V


def _raw_bars(keys) -> dict:
    """{(日, 代號): [分鐘, 開, 高, 低, 收]（原始價、對齊檔位）}"""
    want = defaultdict(set)
    for d, c in keys:
        want[d[:7]].add(f"{d}|{c}")
    out = {}
    for ym, ks in sorted(want.items()):
        f = M1.DIR / f"{ym}.json.gz"
        if not f.exists():
            continue
        doc = json.loads(gzip.decompress(f.read_bytes()))
        for k in ks:
            v = doc.get(k)
            if not v or not v[1]:
                continue
            d, c = k.split("|")
            b = np.array(v[1], dtype=float)
            px = v[0] * (1 + b[:, 1:5] / 10000)
            out[(d, c)] = np.column_stack([b[:, 0], _snap(px[:, 0]), _snap(px[:, 1]), _snap(px[:, 2]), _snap(px[:, 3])])
        del doc
    return out


def _sim(m, o, h, lo, thr, lu, fill):
    """回傳 (觸發分鐘, 成交分鐘, 成交價) 或 ('miss', 觸發分鐘) 或 None（沒觸發）"""
    idx = np.flatnonzero((h >= thr - 1e-9) & (m <= LAST))
    if not len(idx):
        return None
    i = idx[0]
    if fill == "opt":
        if o[i] >= lu - 1e-9 and thr < lu - 1e-9:
            return ("miss", int(m[i]))
        return int(m[i]), int(m[i]), (lu if thr >= lu - 1e-9 else max(thr, o[i]))
    q = i + 1
    if q >= len(m) or m[q] > LAST + 5:
        return ("miss", int(m[i]))
    if o[q] < lu - 1e-9:
        return int(m[i]), int(m[q]), o[q]
    later = np.flatnonzero(lo[q:] < lu - 1e-9)
    if not len(later) or m[q + later[0]] > LAST:
        return ("miss", int(m[i]))
    return int(m[i]), int(m[q + later[0]]), lu


def events() -> list[dict]:
    """所有「貼近漲停」事件（每檔每天、每種 mode／fill 一筆），含毛報酬與進場當下的因子；同一個程式只算一次"""
    if "lcn_ev" in N.G:
        return N.G["lcn_ev"]
    G, F, D = N.G, N.feats(), LC.data()
    di, ci, days = G["di"], {c: i for i, c in enumerate(G["codes"])}, G["days"]
    C, O, REF, K = G["C"], G["O"], G["REF"], G["K"]
    MB = _margin_buy_share()
    IND = _industry()
    allkeys = [k for k in D["b0"] if k[0] >= SPEC.start]
    raw = _raw_bars(allkeys)
    first = defaultdict(dict)     # 當天每檔第一次碰到真實漲停的分鐘（有 1 分 K 的候選；算市場熱度、同產業先漲停）
    for (d, c), b in raw.items():
        t, j = di[d], ci[c]
        lu = _true_lu(t, j, b[0, 1] / O[t, j])
        hh = np.flatnonzero(b[:, 2] >= lu - 1e-9)
        if len(hh):
            first[d][c] = int(b[hh[0], 0])
    out, bad = [], 0
    for d in sorted(D["byday"]["chase"]):
        if d < SPEC.start:
            continue
        t = di[d]
        if t + 1 >= len(days):
            continue
        for c in D["byday"]["chase"][d]:
            j = ci[c]
            rb = raw.get((d, c))
            if rb is None:
                bad += 1
                continue
            m, o, h, lo = rb[:, 0], rb[:, 1], rb[:, 2], rb[:, 3]
            sc = o[0] / O[t, j]                       # 原始價 ÷ 研究用價格（配股還原造成的比例）
            lu = _true_lu(t, j, sc)
            if h.max() > lu * 1.0005:                 # 原始價超過算出來的漲停：參考價對不上，跳過
                bad += 1
                continue
            closep = C[t, j] * sc
            closep = round(closep / _tick(closep)) * _tick(closep)
            locked = closep >= lu - 1e-9
            k1 = K[t + 1, j] / K[t, j]
            bb = D["b1"].get((days[t + 1], c))
            p5 = M1.price_at(bb, 5) * k1 if bb is not None else np.nan      # 隔天 09:05（研究用價格尺度）
            for mode in ("t1", "lu"):
                thr = lu - _tick(lu - 1e-6) if mode == "t1" else lu
                thr = float(np.ceil(thr / _tick(thr) - 1e-6) * _tick(thr))
                for fill in ("opt", "pes"):
                    z = _sim(m, o, h, lo, thr, lu, fill)
                    if z is None:
                        continue
                    if z[0] == "miss":
                        out.append({"d": d, "c": c, "mode": mode, "fill": fill, "miss": 1, "tmin": z[1]})
                        continue
                    tmin, kmin, e = z
                    if locked:
                        gross, hold = (p5 / (e / sc) - 1) if np.isfinite(p5) else np.nan, 1
                    else:
                        gross, hold = closep / e - 1, 0
                    ind = IND.get(c)
                    out.append({"d": d, "c": c, "mode": mode, "fill": fill, "miss": 0, "tmin": tmin, "kmin": kmin, "e": e, "lu": lu,
                                "locked": int(locked), "hold": hold, "gross": gross,
                                "board2": int(C[t - 1, j] >= F["lu"][t - 1, j] - 1e-9), "gap": O[t, j] / REF[t, j] - 1,
                                "r20": F["r20"][t - 1, j], "mb": MB[t - 1, j],
                                "peers": sum(1 for cc, mm in first[d].items() if cc != c and mm < tmin and ind and IND.get(cc) == ind),
                                "nlu": sum(1 for mm in first[d].values() if mm < tmin), "px": lu})
    for x in out:
        if not x["miss"]:
            x["score"] = score(x)
    N.G["lcn_ev"] = out
    N.G["lcn_bad"] = bad
    return out


def score(x: dict) -> int:
    """進場當下就知道的分數（2026-12-12 因子研究：樣本內外都同方向的才採用）"""
    mb = x.get("mb")
    r20 = x.get("r20")
    return (int(x["board2"] == 0) + int(x["tmin"] >= 15) + int(x["nlu"] >= 10) + int(x["peers"] >= 3) + int(x["px"] < 50)
            - int(x["gap"] >= 0.03) - int(mb is not None and np.isfinite(mb) and mb >= 0.15) - int(r20 is not None and np.isfinite(r20) and r20 >= 0.2))


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None, start: str | None = None, end: str | None = None) -> Result:
    G = N.G
    ev = [x for x in events() if not x["miss"] and x["mode"] == params["mode"] and x["fill"] == params["fill"] and np.isfinite(x["gross"])]
    cd, cs = costs.cost("stock_daytrade", cost_mult), costs.cost("stock_swing", cost_mult)
    rnd = np.random.default_rng(seed) if seed is not None else None
    byday = defaultdict(list)
    for x in ev:
        byday[x["d"]].append(x)
    s0 = start or SPEC.start
    alld = [d for d in G["days"] if d >= s0 and (end is None or d <= end)]
    di = G["di"]
    pnl, trades = defaultdict(float), []
    for d in alld:
        pool = byday.get(d)
        if not pool:
            continue
        pick = sorted((x for x in pool if x["score"] >= params["th"]), key=lambda x: x["tmin"])[: params.get("n", 10)]
        if rnd is not None and pick:
            # 隨機對照：同一天、同樣筆數，從當天所有「貼近漲停」事件（不看分數）隨機挑 → 檢驗分數有沒有用
            idx = rnd.choice(len(pool), size=min(len(pick), len(pool)), replace=False)
            pick = [pool[i] for i in idx]
        for x in pick:
            r = x["gross"] - (cs if x["hold"] else cd)
            out = d if not x["hold"] else G["days"][di[d] + 1]
            pnl[out] += r
            trades.append({"in": d, "out": out, "ret": float(r), "hold": x["hold"], "code": x["c"], "score": x["score"], "min": x["tmin"],
                           "why": "鎖住抱隔天" if x["hold"] else "沒鎖收盤賣"})
    full = {d: pnl.get(d, 0.0) for d in alld}
    cnt = defaultdict(int)
    for x in trades:
        cnt[x["in"]] += 1
    cap = float(np.percentile(list(cnt.values()), 90)) if cnt else 1.0
    return Result(pnl=full, capital=max(1.0, cap), trades=trades)


def by_score() -> list[str]:
    """各分數、各成交假設的每筆平均（樣本內／樣本外），寫進報告"""
    ev = [x for x in events() if not x["miss"] and np.isfinite(x["gross"])]
    cd, cs = costs.cost("stock_daytrade"), costs.cost("stock_swing")
    out = []
    for mode, fill in (("t1", "opt"), ("t1", "pes"), ("lu", "opt"), ("lu", "pes")):
        xs = [x for x in ev if x["mode"] == mode and x["fill"] == fill]
        miss = sum(1 for x in events() if x["miss"] and x["mode"] == mode and x["fill"] == fill)
        def avg(z):
            r = [x["gross"] - (cs if x["hold"] else cd) for x in z]
            return f"{np.mean(r) * 100:+.2f}%（{len(r)}）" if r else "—"
        a = [x for x in xs if x["d"] <= SPEC.is_end]
        b = [x for x in xs if x["d"] > SPEC.is_end]
        line = f"{mode}／{fill}：全部 樣本內 {avg(a)}、樣本外 {avg(b)}；鎖住率 {np.mean([x['locked'] for x in xs]) * 100:.0f}%、買不到 {miss} 次"
        for th in (3, 4, 5):
            line += f"；分數 ≥ {th} {avg([x for x in a if x['score'] >= th])}／{avg([x for x in b if x['score'] >= th])}"
        out.append(line)
    return out


def data_check() -> str:
    events()
    return LC.data_check() + f" 真實漲停價對不上（原始價最高超過算出來的漲停）跳過 {N.G.get('lcn_bad', 0)} 個股票日。"


TEXTS: dict = {
    "conclusion": "（由 main 填）",
    "app": "未上線。要做的話：① 盤中盯 Telegram（需要即時逐筆，flow_live 已有漲停偵測）；② 第一次漲到漲停下 1 檔、分數 ≥ 3 → 用那個價買（掛漲停價排隊也可以，"
           "但會買不到 2 成）；③ 收盤鎖住 → 隔天 09:05 前賣；沒鎖 → 13:25 前賣；④ 一天最多 10 檔、先觸發的先買。",
    "opt": [
        ("進場位置（已測）", "漲停 −1%：每筆 −0.32%（樂觀）／−0.28%（悲觀）；−0.5%：−0.11%／−0.15%；下 1 檔：−0.03%／−0.13%；漲停排隊："
                          "+0.13%／−0.08%（2 成買不到）→ 越貼近越好，但不過濾都不賺"),
        ("為什麼不過濾不賺（已測）", "樂觀成交漲停 −1%：鎖住 50%、隔天 09:05 +2.77%；沒鎖 50%、收盤 −3.31%；漲停排隊：鎖住 70%、+1.87%，沒鎖 30%、−3.69% "
                                 "→ 鎖住率要約 64% 才打平，越貼近鎖住率越高但隔天賺得越少"),
        ("停損 1%／2%／3%（已測）", "都更差或差不多：停損後常又拉回漲停"),
        ("出場時間（已測）", "隔天開盤、09:05、09:30：09:05 最好（開盤後 5 分鐘還有追價）"),
        ("分數因子（已測）", "首板、10:00～11:30 觸發、觸發前市場已有 ≥ 10 檔碰漲停、同產業 ≥ 3 檔先漲停、股價 < 50 好；"
                          "09:15 前觸發、連板、跳空 ≥ 3%、融資買進 ≥ 15%、20 日漲 ≥ 20% 差（兩段樣本都同方向）"),
        ("成交假設（已測）", "見下方「各分數」表：悲觀成交（下一分鐘、排隊）比樂觀少 0.1～0.4%"),
        ("2020～2022 碰漲停樣本（已測）", "只抓碰到漲停的那段（2020-03 起）：分數 ≥ 3 悲觀成交 +0.21%／+0.39%（兩段）"),
        ("分數門檻 th（已測）", "見參數表"),
        ("大盤濾網（加權在 60 日線上）（已測）", "季線上才做：夏普 1.88→1.83、DD −33.6%→−22.9%、年化 +28.9%→+24.3%；樣本內季線下反而較好（+0.59% 對 +0.52%）、樣本外較差（+0.10% 對 +0.33%）→ 不穩，不加"),
        ("隔天看前一晚費半決定開盤賣或 09:05 賣（已測）", "費半跌 ≥ 1% 那天開盤賣 +0.41%、09:05 賣 +0.97%（483 筆）；全部改開盤賣夏普 1.88→1.33，只在費半跌時改 1.40 → 不管費半如何都等 09:05"),
    ],
}


def main():
    TEXTS["cases"] = by_score()
    res = run(SPEC.params)
    tr = res.trades
    r = np.array([x["ret"] for x in tr]) if tr else np.array([0.0])
    a = [x["ret"] for x in tr if x["in"] <= SPEC.is_end]
    b = [x["ret"] for x in tr if x["in"] > SPEC.is_end]
    pes = run(dict(SPEC.params, fill="pes"))
    rp = np.array([x["ret"] for x in pes.trades]) if pes.trades else np.array([0.0])
    TEXTS["conclusion"] = (f"貼近漲停（下 1 檔）才追、分數 ≥ {SPEC.params['th']}：樂觀成交每筆 {r.mean() * 100:+.2f}%、勝率 {(r > 0).mean() * 100:.0f}%、"
                           f"{len(tr)} 筆（樣本內 {np.mean(a) * 100 if a else 0:+.2f}%、樣本外 {np.mean(b) * 100 if b else 0:+.2f}%）；"
                           f"悲觀成交（下一分鐘／排隊）每筆 {rp.mean() * 100:+.2f}%、{len(pes.trades)} 筆。不過濾分數的話每筆約 0%、甚至虧"
                           "（越貼近漲停鎖住率越高，但隔天賺的越少）；分數因子是看全期資料挑的，樣本外不乾淨。"
                           "門檻：成本加倍就虧（年化 −4.8%）、分數門檻改 4 夏普掉 32%（超過 30%）、中位數每筆 −0.47%、最大回撤 −30%（本金＝每天筆數 p90）"
                           "→ 邊際很薄，判定小量試行；實盤成交只要比回測差 0.3% 就不賺，又要即時盯盤，建議先用盤中推播紀錄實際成交價再決定要不要做。")
    N.main_for(SPEC, run, TEXTS, data_check, checks.survivorship(set(N.G["codes"])))


if __name__ == "__main__":
    main()
