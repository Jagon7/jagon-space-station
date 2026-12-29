#!/usr/bin/env python3
"""股性黑K 重做，本機段 3：滾動重估的偏黑分數（每 20 個交易日用前 500 天重算權重），和現行照黑K幅度排比較。研究用
  rows.json.gz（30 MB）不進 main：Actions 跑 research_blackk3.py rows 重產，或用 /mnt/project-files/research/blackk3/data/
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


def run(p, cost_mult=1.0, seed=None):
    from bt import Result
    x = cur()
    key = "rnd" if seed is not None else f"s{p['win']}_{p['ridge']}_{p['step']}"
    if seed is not None:
        x[key] = np.random.default_rng(seed).random(len(x))
    elif key not in x:
        x[key], _ = score(x, **p)
    day, u, _ = port(x, key, top=p["top"], cst=costs.cost("stock_daytrade", cost_mult) + SLIP * cost_mult)
    tr = [{"in": d, "out": d, "ret": float(r), "hold": 0, "code": c, "side": "空", "why": "停損" if z == 1 else "收盤"} for d, c, r, z in zip(u.d, u.c, u.net, u.Sx)]
    n = u.groupby("d").size()
    return Result(pnl={d: float(v) for d, v in day.items()}, capital=1.0, trades=tr, expo={d: float(n.get(d, 0)) / p["top"] for d in day.index})


def fig(path):
    from bt.report import _bench_tw, plt_setup
    plt = plt_setup()
    x = cur()
    x["s"], _ = score(x)
    a, b = port(x, "s")[0].cumsum() * 100, port(x, "黑K平均幅度60")[0].cumsum() * 100
    tw = _bench_tw()
    ds = [d for d in a.index if d in tw]
    t = pd.Series([tw[d] / tw[ds[0]] * 100 - 100 for d in ds], index=ds)
    dt = lambda i: pd.to_datetime(i)  # noqa: E731
    f, ax = plt.subplots(2, 1, figsize=(10, 7), sharex=True, height_ratios=[2, 1], constrained_layout=True)
    for v, l, c in ((a, "新偏黑分數前 10 檔", "#c0392b"), (b, "現行：照黑K幅度前 10 檔", "#2c6fbb"), (t, "加權指數", "#999999")):
        ax[0].plot(dt(v.index), v.values, label=l, color=c, lw=1.6)
        if l != "加權指數":
            ax[1].plot(dt(v.index), (v - v.cummax().clip(lower=0)).values, color=c, lw=1.2)
    ax[0].legend(frameon=False)
    ax[0].set_ylabel("累積損益（本金 %，不複利）")
    ax[1].set_ylabel("回撤（%）")
    ax[0].set_title("09:05 放空、收盤回補（扣成本 0.33%）")
    for q in ax:
        q.grid(alpha=.25)
        q.spines[["top", "right"]].set_visible(False)
    f.savefig(path, dpi=130)


def sop():
    from bt import Spec, report, run_pipeline
    S = json.loads((OUTD / "study.json").read_text(encoding="utf-8"))
    g = lambda k: (lambda v: f"夏普 {v['夏普']:.2f}（2023 前 {v['內']:.2f}／2024 起 {v['外']:.2f}）、每筆 {v['每筆']:+.2f}%、回撤 {v['DD']:.0f}%")(S[k])  # noqa: E731
    j = lambda q: "；".join(f"{lab} {g(k)}" for lab, k in q)  # noqa: E731
    base = ("採用", "新分數前10")
    F = [("60 日黑K平均幅度比其他股票高一個標準差以上（股池條件），分數裡也愈大愈偏黑", "收黑時跌得深，隔天一樣容易深跌；扣掉波動後仍有用", "【有幫助】股池改用同向性，夏普 1.84 掉到 0.07 以下；分數裡拿掉它 " + g("拿掉 黑K平均幅度60") + "，因為股池已經用它篩過"),
         ("昨天收紅K（股池條件）", "短線追漲的人隔天賣出（推測）", "【有幫助】開盤到收盤：昨天收紅 −0.54%／−0.56%，收黑 −0.29%／−0.33%（2020～2023／2024 起）"),
         ("量比（昨天量 ÷ 20 日均量），愈大愈偏紅", "原本以為量大是散戶追價、隔天會黑；實測相反", "【方向穩定、幫助小】拿掉 " + g("拿掉 量比")),
         ("昨天量 ÷ 前天量", "量突然放大代表有人搶進", "【沒差】拿掉 " + g("拿掉 昨量比前量")),
         ("昨天成交值，愈大愈偏黑", "熱門股短線資金多（推測）", "【小幫助】拿掉 " + g("拿掉 成交值")),
         ("昨天漲幅、昨天紅K實體、上影線、同向度", "漲多回吐、上檔賣壓", "【沒差】方向約一半時間會變號；拿掉漲幅 " + g("拿掉 T日漲跌") + "；拿掉同向度 " + g("拿掉 同向度60")),
         ("收盤位置，收在當天高點附近偏黑", "收最高容易隔天開高走低", "【小幫助】拿掉 " + g("拿掉 收盤位置")),
         ("近 5 日、20 日漲幅，愈多愈偏黑", "短線獲利了結", "【沒差】拿掉 5 日 " + g("拿掉 5日漲幅") + "；拿掉 20 日 " + g("拿掉 20日漲幅")),
         ("當沖比、券資比，愈高愈偏黑", "短線客多，隔天沒人接", "【沒差】拿掉當沖比 " + g("拿掉 當沖比") + "；拿掉券資比 " + g("拿掉 券資比")),
         ("融資 5 日增加，偏紅", "融資買盤還在（推測）", "【小幫助】拿掉 " + g("拿掉 融資5日變化")),
         ("投信、外資買超占量，愈多愈偏紅", "法人有接手，不容易收黑", "【投信小幫助、外資沒差】拿掉投信 " + g("拿掉 投信占量") + "；拿掉外資 " + g("拿掉 外資占量")),
         ("同族群昨天漲幅，愈多愈偏紅", "整個族群在漲，不是單一股票噴出", "【小幫助】拿掉 " + g("拿掉 同族漲跌")),
         ("60 日收黑比例、平均實體", "本來就偏黑、波動大", "【沒差】拿掉收黑比例 " + g("拿掉 收黑比例60") + "；拿掉平均實體 " + g("拿掉 平均實體60")),
         ("當日預估量（09:05 前）", "使用者的想法：量大有人追", "【沒差，沒採用】加入預估量÷昨量 " + g("加 預估量÷昨量")),
         ("分點籌碼", "使用者的想法：高手買的不要空", "【合起來沒差、過去戰績好的分點有小幫助，沒採用】見第 10 節"),
         ("每天前 10 檔、09:05 進場", "股票不要太多；早盤先看 5 分鐘", "檔數、時間見第 6 節")]
    sp = Spec(id="dt_blackk3", name="股性黑K 偏黑分數版（當沖空）", kind="daytrade",
              idea="先挑收黑時跌得深、昨天又收紅的股票，再用 19 個前一晚就知道的因子打「偏黑分數」，09:05 放空分數最高的 10 檔，收盤回補。",
              economics="誰虧錢給你：昨天追進高波動紅K 的短線買盤（推測）。為什麼沒被套利掉：每檔放不了大錢、會遇到漲停軋空，扣掉滑價後利潤薄。什麼情況會失效：大盤強漲、滑價超過 0.2%、當沖稅減半取消。",
              hypothesis="高波動、偏黑體質的股票收紅後，隔天回吐；法人和融資還在買的比較不會", universe="上市櫃普通股；昨天成交金額 > 5000 萬、收盤 ≥ 10 元；今天可以先賣後買（排除處置、暫停融券、除權息前後）",
              entry="昨天收紅、60 日黑K平均幅度比其他股票高一個標準差以上 → 依偏黑分數取前 10 檔 → 09:05 放空。權重每 20 個交易日用前 500 個交易日重算", exit="當天收盤回補",
              stop="昨收 +7.5%；09:05 前已經碰到就不空。其他停損測過：進場 +5% 夏普 2.90、進場 +3% 2.69、不停損 3.60（鎖漲停補不回，不能當真）", sizing="每檔本金的 1/10、固定本金不複利",
              execution="09:05 那根 1 分 K 開盤價；另扣滑價 0.10%", data=["Yahoo 日線（還原）", "永豐 1 分 K，2020-03 起（只查行情）", "融資券、三大法人、當沖比（證交所、櫃買）", "富邦 MoneyDJ 個股分點前 15 名，2021-12 起"],
              start=START, is_end=IS_END, params=dict(DEF), grid={"win": [250, 500, 750, 1500], "ridge": [5, 50, 500], "step": [5, 20, 60], "top": [5, 7, 10, 15]}, cost="stock_daytrade",
              capital_note="每檔 1/10、最多 10 檔；每檔 100 萬＝1,000 萬", live="上線（2026-12-29 使用者決定改用，12-30 進場起；推播、網頁、永豐模擬單共用；只在模擬環境，不下正式單），舊版每天並排記錄當對照（規格 docs/research/blackk3_live.md）", script="scripts/research_blackk3_model.py sop", oos_clean=False, factors=F)
    opts = [("進場時間", j([base] + [(k[:5], k) for k in ("09:01 進場", "09:03 進場", "09:10 進場", "09:30 進場", "10:00 進場")])),
            ("出場時間", j([("收盤（採用）", "新分數前10")] + [(k[:5], k) for k in ("11:00 出場", "12:00 出場", "13:00 出場", "13:20 出場")])),
            ("停損", j([("昨收 +7.5%（規定）", "新分數前10"), ("昨收 +5%", "停損 昨收+5%"), ("昨收 +9%", "停損 昨收+9%"), ("進場 +3%", "停損 進場+3%"), ("進場 +5%", "停損 進場+5%")])),
            ("每天檔數", j([("10 檔（採用）", "新分數前10")] + [(f"{n} 檔", f"前{n}檔") for n in (3, 5, 7, 15, 20)])),
            ("重算權重用多少天", j([("500 天（採用）", "新分數前10"), ("250 天", "重估 {'win': 250}"), ("750 天", "重估 {'win': 750}"), ("1500 天", "重估 {'win': 1500}")])),
            ("分數低的不做", j([("最低 30% 不做", "分數最低30%不做、照分數"), ("最低 50% 不做", "分數最低50%不做、照分數"), ("預期每筆比股池平均多 0.2% 以上才做", "分數 > 0.002")])),
            ("加入 09:05 前看得到的資料", j([("四項全加", "加 09:05 前四項"), ("今天跳空", "加 今天跳空"), ("預估量÷昨量", "加 預估量÷昨量"), ("開盤到 09:05 漲跌", "加 開盤到0905")])),
            ("昨天大盤", j([("跌才空", "昨天加權跌才空"), ("漲才空", "昨天加權漲才空"), ("季線上", "加權在季線上"), ("季線下", "加權在季線下")])),
            ("排除特定股票", j([("排除昨天漲停", "排除昨天漲停"), ("排除近 20 天出處置", "排除近20天出處置"), ("只做開高 0～3%", "開高 +0%～+3%")])),
            ("成交值門檻", j([("> 1 億", "成交 > 1 億"), ("> 5 億", "成交 > 5 億"), ("> 20 億", "成交 > 20 億")])),
            ("分點過濾（只比有分點資料的現行前 10 檔，2021-12 起）", "現行 夏普 1.16、每筆 +0.16%；買超分點過去戰績最好的三分之一不空 1.42、+0.22%；再加分數較低一半不做 1.54、+0.30%")]
    out = run_pipeline(sp, run, n_random=5, walk_forward=False)
    n, c = S["新分數前10"], S["現行：照黑K幅度前10"]
    fig(ROOT / "docs/research/img/dt_blackk3_vs.png")
    con = (f"- **2026-12-29 使用者決定直接換上線（12-30 進場起），舊版繼續每天記錄當對照。** 研究原本建議先並排記錄 60 個交易日再換，因為證據還不夠。\n- 同期間夏普 {n['夏普']:.2f}（舊版 {c['夏普']:.2f}）、每筆 {n['每筆']:+.2f}%（舊版 {c['每筆']:+.2f}%）、最大回撤 {n['DD']:.0f}%（舊版 {c['DD']:.0f}%）。\n"
           f"- 差距的 t 值 {S['差的t']['全']:.1f}，2024 年起只有 {S['差的t']['外']:.1f}；而且這個做法是事前登記的版本失敗後才改的，要新資料驗證。\n"
           "- 利潤薄：成本和滑價都加倍（來回 0.66%）會變成每年虧 11%；滑價到 0.3% 每筆只剩 +0.07%。\n"
           "- 你的第二步方向是對的：很多因子合起來，能把收黑機率從約 58% 拉到 63～64%。第一步的「同向性」沒用，有用的是「黑K幅度大、偏黑」。沒有值得做多的偏紅股。\n\n"
           "![新分數和現行比較](img/dt_blackk3_vs.png)")
    df = cur()
    day, u, _ = port(df.assign(q=df["s500_50_20"]), "q")
    z = u.sort_values("net")
    cs = [f"{t}：{r.d} {r.c} 09:05 空，{r.net * 100:+.2f}%{'（停損）' if r.Sx == 1 else ''}" for t, q in (("最好", z.tail(3)[::-1]), ("最差", z.head(3)), ("最近", u.sort_values("d").tail(5))) for r in q.itertuples()]
    md = report.build(out, conclusion=con, optimizations=opts, cases=cs,
                      application="前一晚算好分數和名單 → 09:05 放空前 10 檔 → 停損掛昨收 +7.5% → 收盤前回補。2026-12-30 進場起線上照這個規則；文中「現行」指換之前照黑K幅度排的舊版。",
                      data_check="名單先選好才看有沒有 1 分 K：前 10 檔有 85% 有（現行版 89%），沒有的當沒交易；沒有 1 分 K 的那些，開盤到收盤平均 −0.63%，和有的 −0.72% 接近。1 分 K 第一根開盤對齊日線開盤。權重從 2020-06 起累積 250 天後才開始用，所以從 2021-06-10 起算",
                      survivorship="沒有價格資料的下市股不知道；重估方法是看過失敗結果後才改的", live_check="12-30 起才有；最近 14 個交易日重算，晚上名單的前 10 檔和收盤後對照紀錄每天都相同。舊版從 2026-12-28 才開始記錄，筆數太少")
    print(report.save(out, md + "\n" + (ROOT / "docs/research/blackk3/debate.md").read_text(encoding="utf-8")), out["gate"]["verdict"])
    for q in out["gate"]["checks"]:
        print("  ", q["ok"], q["name"], q["detail"])


if __name__ == "__main__":
    {"study": study, "sop": sop}[sys.argv[1]]()
