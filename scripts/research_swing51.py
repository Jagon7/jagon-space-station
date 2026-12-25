#!/usr/bin/env python3
"""
波段第二輪（swing51）主程式。流程看結果之前寫死：
  is      樣本內（≤ 2019-12-31，資料實體截斷）跑 60 個新想法 → data/research/swing51/is.json、docs/research/swing51/is.md
  rb      樣本內重建版（research_swing51_rebuild.py，只能用樣本內資料改）→ is_rb.json
  attack／split  攻破與拆解（只用樣本內）
  oos     凍結名單：2020 年以後只跑一次 → oos.json
過關標準：
  樣本內  主檢定＝扣成本後的每日超額，單尾 Newey-West t
            Sig 做多／放空：日曆組合減同日股池等權；LS：兩邊超額相加、再扣放空邊每年 3% 借券費；TS：減「同樣平均部位一直抱 0050」
          第一輪 89 個版本＋第二輪全部版本一起做 Benjamini-Hochberg，錯誤發現率 10%；前後兩半都 > 0；不重複進場 ≥ 100 筆（TS 改成換部位 ≥ 10 次）
  保留期  ① 2020 年以後只看一次：淨超額 > 0，單尾 p 和第一輪 9 個候選合在一起做 Holm，≤ 0.10 才算過
          ② 2008-07～2011（第一輪、這輪都沒看過；資料夠的才能測）：淨超額 > 0 才給「可信度高」
          ③ 2020～2022、2023 起兩段都要 > 0
          ④ 和第一輪留下的 2 個、彼此：每日超額相關 ≤ 0.7，否則算同一個策略只留一個
          ⑤ SOP 八步門檻
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50 as M  # noqa: E402
import research_swing50_lib as L  # noqa: E402
import research_swing51_ideas as Y  # noqa: E402
from bt import Result, costs  # noqa: E402
from research_swing51_ideas import LS, TS  # noqa: E402

f, OUT = M.f, L.D / "swing51"
DOC = Path(__file__).resolve().parent.parent / "docs" / "research" / "swing51"
OUT.mkdir(parents=True, exist_ok=True)


def b50():
    """0050 含息每日報酬"""
    if "R50" not in L.G:
        v = np.array(list(L.bench_0050().values()))
        L.G["R50"] = np.r_[0, v[1:] / v[:-1] - 1]
    return L.G["R50"]


def ts_ret(o: TS, cost_mult=1.0):
    """部位 t 收盤後決定 → t+1 收盤換（晚一天，等於隔天收盤成交）、t+2 起算報酬；換部位付 ETF 單邊成本，槓桿部分每年 2% 資金成本"""
    p = np.nan_to_num(np.r_[0, 0, o.pos[:-2]])
    r = p * b50() - np.maximum(p - 1, 0) * .02 / 245
    if o.alt is not None:
        r = r + np.maximum(1 - p, 0) * o.alt
    turn = np.abs(np.diff(p, prepend=p[0])) * (2 if o.alt is not None else 1)
    return p, r - turn * costs.cost("etf", cost_mult) / 2, turn > 0


def daily(o, start, cost_mult=1.0) -> dict:
    """→ {act, net, gross, n, new}（長度＝交易日）"""
    if isinstance(o, LS):
        a, c = L.calendar(o.long, start, cost_mult), L.calendar(o.short, start, cost_mult)
        fee = Y.BORROW / 245 * (c["n"] > 0)
        return {"act": a["act"] | c["act"], "net": a["net"] + c["net"] - fee, "gross": a["gross"] + c["gross"], "n": a["n"] + c["n"], "new": a["new"] + c["new"], "legs": (a["net"], c["net"] - fee)}
    if isinstance(o, TS):
        p, r, sw = ts_ret(o, cost_mult)
        act = np.array(L.G["days"]) >= start
        return {"act": act, "net": r, "gross": r, "n": p, "new": sw * 1, "ts": True}
    r = L.calendar(o, start, cost_mult)
    if o.side < 0:
        r["net"] = r["net"] - Y.BORROW / 245 * r["act"]
    return r


def ev(o, start, a=None, b=None, cost_mult=1.0, raw=None) -> dict:
    r = raw or daily(o, start, cost_mult)
    ds = np.array(L.G["days"])
    m = r["act"] & (ds >= (a or "0")) & (ds <= (b or "9"))
    net, gro, n = r["net"][m], r["gross"][m], r["n"][m]
    new = int(r["new"][m if r.get("ts") else (ds >= (a or "0")) & (ds <= (b or "9"))].sum())
    if len(net) < 60:
        return {"days": int(len(net)), "new": new, "t": None}
    if r.get("ts"):
        net = net - n.mean() * b50()[m]
        gro = net
    h = len(net) // 2
    x = {"days": int(len(net)), "new": new, "avgN": float(n.mean()), "net": float(net.mean() * 24500), "gross": float(gro.mean() * 24500), "t": float(L.tstat(net)), "tg": float(L.tstat(gro)),
         "h1": float(net[:h].mean() * 24500), "h2": float(net[h:].mean() * 24500), "ir": float(net.mean() / net.std() * 245 ** .5) if net.std() else None}
    if r.get("legs"):
        x["legs"] = [float(q[m].mean() * 24500) for q in r["legs"]]
    return x


def run(o, start, N=10, end=None, cost_mult=1.0, **k) -> Result:
    """實際可操作版：10 格；一多一空＝兩邊各用一半資金、每天再平衡（近似）"""
    if isinstance(o, TS):
        ds = np.array(L.G["days"])
        p, r, sw = ts_ret(o, cost_mult)
        m = (ds >= start) & (ds <= (end or "9"))
        eq = dict(zip(ds[m].tolist(), np.cumprod(1 + r[m]).tolist()))
        i = np.flatnonzero(m & sw).tolist() + [int(np.flatnonzero(m)[-1])]
        cum = np.cumsum(np.log1p(r))
        tr = [{"in": ds[a], "out": ds[c], "ret": float(np.expm1(cum[c] - cum[a])), "hold": c - a, "code": "0050", "why": "換部位", "side": f"部位 {p[a]:.0f}"} for a, c in zip(i, i[1:]) if c > a]
        return Result(eq=eq, trades=tr, expo=dict(zip(ds[m].tolist(), np.minimum(p[m], 1).tolist())))
    if isinstance(o, LS):
        a, c = (L.slots(s, N=N, start=start, end=end, cost_mult=cost_mult, **k) for s in (o.long, o.short))
        ra, rc = a.rets(), c.rets()
        ds = sorted(a.eq)
        v, eq = 1.0, {}
        for d in ds:
            v *= 1 + .5 * ra.get(d, 0) + .5 * (rc.get(d, 0) - Y.BORROW / 245 * c.expo.get(d, 0))
            eq[d] = v
        return Result(eq=eq, trades=sorted(a.trades + c.trades, key=lambda t: t["out"]), expo={d: .5 * a.expo[d] + .5 * c.expo.get(d, 0) for d in ds}, extra={"open": a.extra["open"] + c.extra["open"]})
    return L.slots(o, N=N, start=start, end=end, cost_mult=cost_mult, **k)


def slot(o, start, end=None, a=None, **k):
    from bt import validate as V
    m = V.metrics(run(o, start, end=end, **k), a) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": m.get("cagr"), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"), "hold": t.get("holdAvg"), "expo": m.get("expo")}


def prev1() -> dict:
    x = {}
    for nm in ("is", "is_rb"):
        x.update(json.loads((L.SW / f"{nm}.json").read_text(encoding="utf-8")))
    return x


def passed(allr: dict):
    ok = M.bh({**{f"1:{k}": M.pval(v.get("t")) for k, v in prev1().items()}, **{k: M.pval(v.get("t")) for k, v in allr.items()}})
    for k, v in allr.items():
        v["bh"] = k in ok
        v["pass"] = bool(v["bh"] and (v.get("h1") or 0) > 0 and (v.get("h2") or 0) > 0 and (v.get("new") or 0) >= (10 if v.get("kind") == "TS" else 100))


def screen(items, tag: str, prev: dict | None = None):
    L.load(L.IS_END)
    assert L.G["days"][-1] <= L.IS_END
    res = {}
    for it in items:
        t0 = time.time()
        try:
            o = it.fn()
            x = ev(o, it.start)
            x["slot"] = slot(o, it.start)
            x["kind"] = type(o).__name__ + ("空" if isinstance(o, L.Sig) and o.side < 0 else "")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            x = {"error": repr(e)[:200], "t": None}
        x.update(name=it.name, group=it.group)
        res[it.id] = x
        s = x.get("slot") or {}
        print(f"{it.id} {it.name[:14]:16s} {x.get('kind')} 進場 {x.get('new')} 日均 {f(x.get('avgN'), 1, '')} 毛 {f(x.get('gross'), 1)}% 淨 {f(x.get('net'), 1)}% t {f(x.get('t'))} 半 {f(x.get('h1'), 1)}/{f(x.get('h2'), 1)} "
              f"{'多空 ' + '/'.join(f(q, 1) for q in x['legs']) if x.get('legs') else ''} | 10 格 夏普 {f(s.get('sharpe'))} 年化 {f(s.get('ann'), 1)} DD {f(s.get('mdd'), 0)} 每筆 {f(s.get('avg'))} {time.time() - t0:.0f}s", flush=True)
    allr = {**(prev or {}), **res}
    passed(allr)
    (OUT / f"{tag}.json").write_text(json.dumps(allr, ensure_ascii=False, indent=1), encoding="utf-8")
    DOC.mkdir(parents=True, exist_ok=True)
    md = [f"# 波段第二輪：樣本內（{tag}，共 {len(allr)} 個；多重檢定連第一輪 89 個一起算）", "", "| 代號 | 想法 | 類別 | 進場 | 毛超額 | 淨超額 | t | 前半／後半 | 10 格夏普／年化／DD | 過關 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(allr.items(), key=lambda kv: -(kv[1].get("t") or -99)):
        s = v.get("slot") or {}
        md.append(f"| {k} | {v['name']} | {v['group']} | {v.get('new')} | {f(v.get('gross'), 1)}% | {f(v.get('net'), 1)}% | {f(v.get('t'))} | {f(v.get('h1'), 1)}／{f(v.get('h2'), 1)} | "
                  f"{f(s.get('sharpe'))}／{f(s.get('ann'), 1)}%／{f(s.get('mdd'), 0)}% | {'✅' if v['pass'] else ''} |")
    (DOC / f"{tag}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("過關", [k for k, v in allr.items() if v["pass"]], flush=True)


def look(cuts=("2016-06-30", "2018-09-28")):
    """偷看檢查：資料截斷在不同日期重算，最後 40 天的訊號要和完整資料一樣"""
    from research_swing51_rebuild import RB
    items = Y.ALL + RB
    L.load(L.IS_END)
    keep = {}

    def parts(o):
        return {"多": o.long, "空": o.short} if isinstance(o, LS) else {"部位": o} if isinstance(o, TS) else {"": o}
    days, codes = list(L.G["days"]), list(L.G["codes"])
    for it in items:
        for k, p in parts(it.fn()).items():
            keep[it.id + k] = p.pos if isinstance(p, TS) else p.S
    bad = 0
    for c in cuts:
        L.G.clear()
        for m in (M_X()):
            m._M.clear()
        L.load(c)
        n = len(L.G["days"])
        assert L.G["codes"] == codes and L.G["days"] == days[:n]
        for it in items:
            for k, p in parts(it.fn()).items():
                a, q = keep[it.id + k][n - 40:n], (p.pos if isinstance(p, TS) else p.S)[-40:]
                # 最後一天之後才公告的回補日、T-n 才知道的事件：訊號本來就要到那天才成立，所以逐日比
                d = int((np.nan_to_num(a) != np.nan_to_num(q)).sum())
                if d:
                    bad += 1
                    print("不同", c, it.id, it.name, k, d, "（訊號數", int(np.nan_to_num(a).sum()), int(np.nan_to_num(q).sum()), "）", flush=True)
    print("偷看檢查：", "全部一致" if not bad else f"{bad} 處不同")


def layers(ids: list):
    """攻破第 1 步（只用樣本內）：訊號依 14 個條件各切三組，看報酬從哪裡來 → 重建的依據；切了幾格全部列出來"""
    import research_swing50_ideas as X
    import research_swing50_rebuild as B
    from research_swing50_lib import div, pct, ret, rs
    from research_swing51_rebuild import RB
    L.load(L.IS_END)
    G, fs = L.G, Y.F()
    fac = {"成交值": G["val20"], "當沖比20日": rs(L.dtr(), 20, "mean", 10), "60日漲幅": ret(60), "20日漲幅": ret(20), "250日漲幅": ret(250), "波動60日": rs(G["r1"], 60, "std"), "離一年高": B.near(), "益本比": B.ep(),
           "營收驚喜": B.surlv(), "融資20日變化": B.mchg(), "投信20日": X.is_("t", 20), "外資20日": X.is_("f", 20), "現金獲利": Y.qf(div(fs["ocf4"], fs["ta1"])), "低應計": Y.qf(-div(fs["ni4"] - fs["ocf4"], fs["ta1"])),
           "股價淨值比": Y.pbx()[0], "借券回補天數": Y.sh(Y.dtc("sb"))}
    fac = {k: pct(v) for k, v in fac.items()}
    by, out = {i.id: i for i in Y.ALL + RB}, {}
    for i in ids:
        it = by[i]
        o = it.fn()
        for leg, s in ({"多": o.long, "空": o.short} if isinstance(o, LS) else {"": o}).items():
            S0, k0 = s.S.copy(), i + leg
            out[k0] = {"全部": ev(s, it.start)}
            print(k0, it.name, "毛/t", f(out[k0]["全部"].get("gross"), 1), f(out[k0]["全部"].get("tg"), 1), flush=True)
            for k, v in fac.items():
                row = []
                for nm, a, c in (("低", -1, 1 / 3), ("中", 1 / 3, 2 / 3), ("高", 2 / 3, 1)):
                    s.S = S0 & (v > a) & (v <= c)
                    x = out[k0][k + nm] = ev(s, it.start)
                    row.append(f"{nm} {f(x.get('gross'), 1)}/{f(x.get('tg'), 1)}({x.get('new')})")
                print("   ", k, " ".join(row), flush=True)
            s.S = S0
    p = OUT / "layers.json"
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    p.write_text(json.dumps({**old, **out}, ensure_ascii=False), encoding="utf-8")


def legs(o):
    return [o.long, o.short] if isinstance(o, LS) else [o]


def attack(ids: list):
    """攻破第 2 步（只用樣本內）：晚一天、成本加倍、只做大型、抱長抱短、季線上下、拿掉最好 5%、同訊號隨機挑、隨機選股；再看彼此和第一輪留下的是不是同一件事 → attack.json"""
    import research_swing50_ideas as X
    import research_swing50_rebuild as B
    from research_swing51_rebuild import RB
    L.load(L.IS_END)
    G = L.G
    by = {i.id: (i.name, i.fn, i.start) for i in Y.ALL + RB}
    for c in B.CANDS:
        if c.id in ("sw_month_start", "sw_slow_climb"):
            by[c.id] = (c.name, lambda c=c: c.fn(**{k: v for k, v in c.params.items() if k != "N"}), c.start)
    up = np.nan_to_num(G["TW"] > X.tw_ma(60)).astype(bool)[:, None]
    out, ser = {}, {}
    for i in list(ids) + ["sw_month_start", "sw_slow_climb"]:
        nm, fn, st = by[i]
        o = fn()
        r = daily(o, st)
        ser[i] = np.where(r["act"], r["net"], np.nan)
        x = {"原版": ev(o, st, raw=r), "成本加倍": ev(o, st, cost_mult=2.0)}
        keep = [(s.S.copy(), s.H, s.lag) for s in legs(o)]

        def back():
            for s, (a, h, g_) in zip(legs(o), keep):
                s.S, s.H, s.lag = a, h, g_
        for s in legs(o):
            s.S = L.shb(s.S, 1)
        x["晚一天"] = ev(o, st)
        for k, m in (("成交≥2億", G["val20"] >= 2e8), ("季線上", up), ("季線下", ~up)):
            back()
            for s in legs(o):
                s.S = s.S & m
            x[k] = ev(o, st)
        for q in (.5, 1.5, 2):
            back()
            for s in legs(o):
                s.H = max(3, int(s.H * q))
            x[f"抱{q}倍"] = ev(o, st)
        back()
        base = run(o, st)
        rs_ = np.sort([t["ret"] for t in base.trades])
        k5 = max(1, len(rs_) // 20)
        lk = [slot(o, st, rnd=q) for q in range(10)]

        def perm(q):
            return LS(L.permuted(o.long, q), L.permuted(o.short, q)) if isinstance(o, LS) else L.permuted(o, q)
        pm = [slot(perm(q), st)["sharpe"] for q in range(5)]
        x["格子"] = {"原版": slot(o, st), "拿掉最好5%每筆": float(rs_[:-k5].mean() * 100), "中位每筆": float(np.median(rs_) * 100), "同訊號隨機夏普中位": float(np.median([q["sharpe"] for q in lk])),
                   "隨機DD中位": float(np.median([q["mdd"] for q in lk])), "隨機選股夏普": [round(q, 2) for q in pm]}
        out[i] = x
        g = lambda v: f"{f(v.get('net'), 1)}/{f(v.get('t'), 1)}"  # noqa: E731
        print(i, nm, "｜".join(f"{k} {g(v)}" for k, v in x.items() if k != "格子"), flush=True)
        q = x["格子"]
        print("    格子 夏普", f(q["原版"]["sharpe"]), "隨機挑中位", f(q["同訊號隨機夏普中位"]), "隨機選股", q["隨機選股夏普"], "去最好5%每筆", f(q["拿掉最好5%每筆"]), "中位每筆", f(q["中位每筆"]), "隨機DD", f(q["隨機DD中位"], 0), flush=True)
    ks = list(ser)
    print("淨超額日相關\n" + " " * 15 + " ".join(f"{b[:6]:>6s}" for b in ks))
    out["corr"] = {}
    for a in ks:
        out["corr"][a] = {}
        for b in ks:
            ok = np.isfinite(ser[a]) & np.isfinite(ser[b])
            out["corr"][a][b] = float(np.corrcoef(ser[a][ok], ser[b][ok])[0, 1]) if ok.sum() > 100 else None
        print(f"{a:15s}" + " ".join(f"{f(v):>6s}" for v in out["corr"][a].values()), flush=True)
    (OUT / "attack.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")


def ablate():
    """攻破第 3 步（只用樣本內）：每次拿掉一個條件，每日淨超額差多少（t 是差額的 t）→ 條件是核心還是裝飾"""
    import research_swing51_rebuild as R
    L.load(L.IS_END)
    big = 9.0
    T = {
        "V01 低應計": (R.lowaccr, {"不看應計": {"q": 0}, "不看營收": {"s": -1}, "不看一年高": {"nh": 0}}),
        "V02 現金牛": (R.cashrev, {"不看現金": {"q": 0}, "不看營收": {"s": -1}, "不看一年高": {"nh": 0}}),
        "V04 高殖利率": (R.yieldrev, {"不看殖利率": {"y": -1}, "不看現金覆蓋": {"c": -big}, "不看營收": {"s": -1}, "不看一年高": {"nh": 0}}),
        "V05 平靜": (R.calm, {"不看波動": {"v": 1}, "不看漲幅": {"r": -1}, "不看營收": {"s": -1}}),
        "V06 產業": (R.indlead, {"不看產業": {"k": 99}, "不看營收": {"s": -1}, "不看一年高": {"nh": 0}, "不看現金": {"a": -1}}),
        "V07 外資": (R.foreign, {"不看營收": {"s": -1}, "不看一年高": {"nh": 0}}),
        "V08 先漲": (R.early, {"不看先漲": {"r": -1}, "不看營收": {"s": -1}, "不看現金": {"c": -1}, "不看本益比": {"e": -1}}),
        "V09 突破": (R.box, {"不看窄幅": {"w": 1}, "不看營收": {"s": -1}, "不看本益比": {"e": -1}}),
        "V10 沒人空": (R.noshort, {"不看投信": {"tq": -1}, "不看借券": {"m": 1}, "不看一年高": {"nh": 0}}),
        "V11 回補": (R.agm, {"不看融券": {"q": 0}, "不看漲跌": {"r": -1}}),
        "V12 假獲利": (R.junk, {"最差兩成": {"q": .2}, "只做5億以上": {"liq": 5e8}}),
    }
    out = {}
    for nm, (fn, ctl) in T.items():
        r = daily(fn(), "2014-05-01")
        a = np.where(r["act"], r["net"], np.nan)
        ds = np.array(L.G["days"]) >= "2014-05-01"
        g = lambda v: f"{f(np.nanmean(v[ds]) * 24500, 1)}%/t{f(L.tstat(v[ds]), 1)}"  # noqa: E731
        out[nm] = {"原版": g(a)}
        for k, kw in ctl.items():
            q = daily(fn(**kw), "2014-05-01")
            b = np.where(q["act"], q["net"], np.nan)
            out[nm][k] = f"{g(b)}（原版多 {g(a - b)}）"
        print(nm, out[nm], flush=True)
    (OUT / "ablate.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def M_X():
    import research_swing50_ideas as X
    return [X]


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "is":
        only = set(sys.argv[2:])
        screen([i for i in Y.ALL if not only or i.id in only], "is" if not only else "is_test")
    if cmd == "layers":
        layers(sys.argv[2:])
    if cmd == "attack":
        attack(sys.argv[2:])
    if cmd == "ablate":
        ablate()
    if cmd == "look":
        look()
    if cmd == "rb":
        from research_swing51_rebuild import RB
        screen(RB, "is_rb", json.loads((OUT / "is.json").read_text(encoding="utf-8")))
