#!/usr/bin/env python3
"""股性黑K 重做，本機段 3：滾動重估的偏黑分數（每 20 個交易日用前 500 天重算權重），和現行照黑K幅度排比較。研究用
  先跑 research_blackk3_m1.py build、research_blackk3_bars.py build
  study → data/research/blackk3/study.json（所有變形、10 個優化點、10 題攻防的數字）"""
from __future__ import annotations

import bisect
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "blackk3"
SLIP, START, IS_END = 0.0010, "2021-06-10", "2023-12-31"
CST = costs.cost("stock_daytrade") + SLIP
FEAT = ["量比", "昨量比前量", "成交值", "T日實體", "T日漲跌", "收盤位置", "上影線", "5日漲幅", "20日漲幅", "當沖比", "融資5日變化", "券資比", "外資占量", "投信占量",
        "同族漲跌", "收黑比例60", "同向度60", "平均實體60", "黑K平均幅度60"]
OPEN5 = ["今天跳空", "預估量÷昨量", "預估量÷20日均量", "開盤到0905"]
DEF = {"win": 500, "ridge": 50, "step": 20, "top": 10}
CACHE: dict = {}


def jz(p):
    return json.loads(gzip.decompress(Path(p).read_bytes()))


def load():
    if "D" in CACHE:
        return CACHE["D"]
    z = jz(OUTD / "rows.json.gz")
    D = pd.DataFrame(z["rows"], columns=z["cols"])
    D["k"] = D.d + "|" + D.c
    for p in ("/tmp/bk3.json.gz", "/tmp/bk3_bars.json.gz"):
        m = jz(p)
        D = D.join(pd.DataFrame.from_dict(m["m"], orient="index", columns=m["cols"]), on="k")
    for c in D.columns:
        if c not in ("d", "t0", "c", "k"):
            D[c] = pd.to_numeric(D[c])
    D["oc"] = D.C / D.O - 1
    f = (D.v5 / D.vday).where(D.vday > 0).groupby(D.d).median().shift(1).rolling(20, min_periods=5).median().bfill()
    D["frac"] = D.d.map(f)      # 典型占比：前 20 天全部股票前 5 分鐘量 ÷ 全天量的中位數（不含當天）
    D["預估量÷昨量"] = D.v5 / D.frac / (D["昨量"] / 1000)
    D["預估量÷20日均量"] = D.v5 / D.frac / (D["量20"] / 1000)
    D["開盤到0905"] = D.r5
    D = D[D.d >= "2020-06-01"].reset_index(drop=True)
    CACHE["D"] = D
    return D


def cur():
    """現行股池：黑K平均幅度 Z > 1、昨天收紅"""
    if "x" not in CACHE:
        D = load()
        CACHE["x"] = D[D["股池"].values >> 5 & 1 == 1].reset_index(drop=True)
    return CACHE["x"]


def days():
    return sorted(load().d.unique())


def ranks(x, cols):
    return (x.groupby("d")[cols].rank(pct=True).fillna(.5) - .5).values


def score(x, cols=None, win=500, ridge=50, step=20, target="S", shuffle=None, **_):
    """每 step 天，只用前 win 天（都已經收盤）的資料重估；分數越高＝預期空單賺越多。回傳 (分數, [(日期, 權重)])"""
    cols = cols or FEAT
    A, dy = ranks(x, cols), days()
    y = (x[target] if target != "oc" else -x.oc).clip(-.075, .10)
    y = (y - y.groupby(x.d).transform("mean")).values.copy()
    if shuffle is not None:
        rng = np.random.default_rng(shuffle)
        A = A[rng.permutation(len(A))]
    di = x.d.map({d: i for i, d in enumerate(dy)}).values
    ok, out, W = ~np.isnan(y), np.full(len(x), np.nan), []
    for t in range(250, len(dy), step):
        tr, te = ok & (di < t) & (di >= t - win), (di >= t) & (di < t + step)
        b = np.linalg.solve(A[tr].T @ A[tr] + ridge * np.eye(len(cols)), A[tr].T @ y[tr])
        out[te] = A[te] @ b
        W.append((dy[t], b))
    return out, W


def port(x, key, top=10, asc=False, ret="S", cst=None, slots=None, weight=None):
    """先選好前 top 檔（不管有沒有 1 分 K），再拿有 1 分 K 的算；每檔 1/top、固定本金"""
    cst = CST if cst is None else cst
    v = x[(x.d >= START) & np.isfinite(x[key])].sort_values(["d", key, "c"], ascending=[True, asc, True])
    t = v.groupby("d").head(top)
    u = t.dropna(subset=[ret])
    r = u[ret] - cst
    day = (r * (1 if weight is None else u[weight])).groupby(u.d).sum() / (slots or top)
    day = day.reindex([d for d in days() if d >= START]).fillna(0)
    return day, u.assign(net=r), len(u) / max(len(t), 1)


def sh(v):
    return float(v.mean() / v.std() * 245 ** .5) if v.std() > 0 else None


def summ(p, lab, quiet=False):
    day, u, cov = p
    e = day.cumsum()
    a, b = u[u.d <= IS_END], u[u.d > IS_END]
    o = {"夏普": sh(day), "內": sh(day[day.index <= IS_END]), "外": sh(day[day.index > IS_END]), "每筆": u.net.mean() * 100, "每筆內": a.net.mean() * 100,
         "每筆外": b.net.mean() * 100, "勝率": (u.net > 0).mean() * 100, "DD": float((e - e.cummax().clip(lower=0)).min() * 100), "n": len(u), "1分K": cov * 100,
         "逐年": {y: round(float(g.sum() * 100), 1) for y, g in day.groupby(day.index.str[:4])}}
    o = {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else v) for k, v in o.items()}
    if not quiet:
        print(f"{lab:30s} 夏普 {o['夏普']:5.2f}（{o['內']:.2f}／{o['外']:.2f}） 每筆 {o['每筆']:+.3f}（{o['每筆內']:+.3f}／{o['每筆外']:+.3f}） 勝 {o['勝率']:.1f} DD {o['DD']:.0f} n{o['n']} 1分K {o['1分K']:.0f}%", flush=True)
    return o


def twii():
    from bt.report import _bench_tw
    b = _bench_tw()
    k = sorted(b)
    return {k[i]: b[k[i]] / b[k[i - 1]] - 1 for i in range(1, len(k))}, b


def study():
    x = cur()
    R: dict = {}

    def add(k, p):
        R[k] = summ(p, k)
        return p
    x["s"], W = score(x)
    base, new = add("現行：照黑K幅度前10", port(x, "黑K平均幅度60")), add("新分數前10", port(x, "s"))
    d = new[0] - base[0]
    tt = lambda v: float(v.mean() / v.std() * len(v) ** .5)  # noqa: E731
    R["差的t"] = {"全": tt(d), "內": tt(d[d.index <= IS_END]), "外": tt(d[d.index > IS_END])}
    print(R["差的t"])
    R["權重"] = {f: [round(float(np.mean([w[i] for _, w in W])) * 100, 2), round(float(np.mean([np.sign(w[i]) == np.sign(np.mean([q[i] for _, q in W])) for _, w in W])), 2)] for i, f in enumerate(FEAT)}
    print(R["權重"])
    k1 = set(base[1].k)
    R["兩份名單重疊"] = float(np.mean([k in k1 for k in new[1].k]))
    print("重疊", R["兩份名單重疊"])
    # 對照：隨機、打亂
    for sd in range(5):
        x["rnd"] = np.random.default_rng(sd).random(len(x))
        add(f"股池內隨機10檔 {sd}", port(x, "rnd"))
    for sd in range(3):
        x["q"], _ = score(x, shuffle=sd)
        add(f"特徵打亂再學 {sd}", port(x, "q"))
    print("--- 1 進場時間")
    for m in (0, 1, 2, 3, 5, 10, 20, 30, 60):
        add(f"09:{m:02d} 進場" if m < 60 else "10:00 進場", port(x, "s", ret=f"進{m}"))
    print("--- 2 出場時間")
    for m, l in ((120, "11:00"), (180, "12:00"), (240, "13:00"), (260, "13:20")):
        add(f"{l} 出場", port(x, "s", ret=f"出{m}"))
    print("--- 3 停損")
    for s in ("進場+3%", "進場+5%", "昨收+5%", "昨收+9%", "不停損", "停損最差價"):
        add(f"停損 {s}", port(x, "s", ret=s))
    print("--- 4 檔數")
    for n in (3, 5, 7, 15, 20):
        add(f"前{n}檔", port(x, "s", top=n))
    print("--- 5 學習視窗／收縮／重估頻率")
    for kw in ({"win": 250}, {"win": 750}, {"win": 1500}, {"ridge": 5}, {"ridge": 500}, {"step": 5}, {"step": 60}, {"target": "oc"}):
        x["q"], _ = score(x, **{**DEF, **kw})
        add("重估 " + str(kw), port(x, "q"))
    print("--- 6 分數太低不做")
    q = x.groupby("d").s.rank(pct=True)
    for c in (.3, .5, .7):
        add(f"分數最低{c:.0%}不做、照黑K幅度", port(x[q > c], "黑K平均幅度60"))
        add(f"分數最低{c:.0%}不做、照分數", port(x[q > c], "s"))
    for v in (0, .002, .004):
        add(f"分數 > {v}", port(x[x.s > v], "s"))
    print("--- 7 09:05 前資料")
    x["q"], _ = score(x, cols=FEAT + OPEN5)
    add("加 09:05 前四項", port(x, "q"))
    for f in OPEN5:
        x["q"], _ = score(x, cols=FEAT + [f])
        add(f"加 {f}", port(x, "q"))
    print("--- 8 大盤")
    tw, px = twii()
    x["tw"] = x.t0.map(tw)
    add("昨天加權跌才空", port(x[x.tw < 0], "s"))
    add("昨天加權漲才空", port(x[x.tw >= 0], "s"))
    ks = sorted(px)
    ma = {k: px[k] > np.mean([px[q] for q in ks[i - 60:i]]) for i, k in enumerate(ks) if i >= 60}
    add("加權在季線上", port(x[x.t0.map(ma) == True], "s"))  # noqa: E712
    add("加權在季線下", port(x[x.t0.map(ma) == False], "s"))  # noqa: E712
    print("--- 9 排除")
    add("排除昨天漲停", port(x[x["T日漲跌"] < .095], "s"))
    add("只做昨天漲停", port(x[x["T日漲跌"] >= .095], "s"))
    for a, b in ((-.1, 0), (0, .03), (.03, .075)):
        add(f"開高 {a:+.0%}～{b:+.0%}", port(x[(x["今天跳空"] >= a) & (x["今天跳空"] < b)], "s"))
    disp = {}
    for r in json.loads((ROOT / "data/research/disposal_hist.json").read_text())["rows"]:
        disp.setdefault(r[1], []).append(r[4])
    dy = days()
    ix = {d: i for i, d in enumerate(dy)}
    x["disp20"] = [any(0 < ix[d] - bisect.bisect_left(dy, e) <= 20 for e in disp.get(c, [])) for d, c in zip(x.d, x.c)]
    add("排除近20天出處置", port(x[~x.disp20], "s"))
    add("只做近20天出處置", port(x[x.disp20], "s"))
    print("--- 10 容量")
    for v in (1e8, 5e8, 2e9):
        add(f"成交 > {v / 1e8:.0f} 億", port(x[x["成交值"] > v], "s"))
    print("--- 等轉弱")
    for s in ("破開盤", "破低點"):
        add(f"等{s}再空", port(x, "s", ret=s))
    x["r5n"] = x.r5
    add("09:05 前跌才空", port(x[x.r5 < 0], "s"))
    add("09:05 前漲才空", port(x[x.r5 > 0], "s"))
    print("--- 偏紅做多")
    add("股池內分數最低10檔做多", port(x, "s", asc=True, ret="Lg"))
    ls = port(x, "s", cst=CST)[0] + port(x, "s", asc=True, ret="Lg")[0]
    R["一多一空夏普"] = sh(ls)
    print("一多一空", sh(ls))
    for sl in (0, .001, .002, .003, .004):
        add(f"滑價 {sl:.1%}", port(x, "s", cst=costs.cost("stock_daytrade") + sl))
    # 每個因子拿掉
    print("--- 拿掉一個因子")
    for f in FEAT:
        x["q"], _ = score(x, cols=[g for g in FEAT if g != f])
        add("拿掉 " + f, port(x, "q"))
    (OUTD / "study.json").write_text(json.dumps(R, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    {"study": study}[sys.argv[1]]()
