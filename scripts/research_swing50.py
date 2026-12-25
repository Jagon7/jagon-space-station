#!/usr/bin/env python3
"""
波段 50 想法（swing50）主程式。流程事先寫死：
  is     樣本內（≤ 2019-12-31，資料實體截斷）跑全部想法 → data/research/swing50/is.json、docs/research/swing50/is.md
  rb     樣本內的重建版（research_swing50_rebuild.py；只能用樣本內資料改）→ is_rb.json
  oos    只對 frozen.json（樣本內過關、寫死的名單）跑一次 2020 年以後 → oos.json
過關標準（看結果之前寫死）：
  樣本內  主檢定＝日曆時間組合扣成本後的每日超額（對同日股池等權）單尾 Newey-West t；全部想法（含重建版）一起做 Benjamini-Hochberg，錯誤發現率 10%
          另外要：前後兩半超額都 > 0、不重複的進場 ≥ 100 筆
  樣本外  只看一次：扣成本超額 > 0，單尾 p 用 Holm 校正（只校正進到樣本外的檔數）；再跑 SOP 八步門檻、同樣訊號隨機挑 20 次、對 0050 含息的 alpha
"""
from __future__ import annotations

import json
import math
import sys
import time
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_lib as L  # noqa: E402

OUT = L.SW
DOC = Path(__file__).resolve().parent.parent / "docs" / "research" / "swing50"
Q = 0.10


OUT.mkdir(parents=True, exist_ok=True)


def pval(t):
    return 1.0 if t is None or not math.isfinite(t) else 0.5 * math.erfc(t / math.sqrt(2))


def bh(ps: dict, q=Q) -> set:
    xs = sorted(ps.items(), key=lambda kv: kv[1])
    k = max([i for i, (_, p) in enumerate(xs, 1) if p <= q * i / len(xs)], default=0)
    return {n for n, _ in xs[:k]}


def ev(sig, start, a=None, b=None) -> dict:
    """日曆時間組合的統計；a～b 切期間"""
    r = L.calendar(sig, start)
    ds = np.array(L.G["days"])
    m = r["act"].copy()
    if a:
        m &= ds >= a
    if b:
        m &= ds <= b
    net, gro, n = r["net"][m], r["gross"][m], r["n"][m]
    new = int(r["new"][(ds >= (a or "0")) & (ds <= (b or "9"))].sum())
    if len(net) < 60:
        return {"days": int(len(net)), "new": new, "t": None}
    h = len(net) // 2
    return {"days": int(len(net)), "new": new, "avgN": float(n.mean()), "net": float(net.mean() * 245 * 100), "gross": float(gro.mean() * 245 * 100),
            "t": float(L.tstat(net)), "tg": float(L.tstat(gro)), "h1": float(net[:h].mean() * 24500), "h2": float(net[h:].mean() * 24500),
            "per": float((net * n).sum() / max(new, 1) * 100), "perg": float((gro * n).sum() / max(new, 1) * 100)}


def slot(sig, start, end=None, **k) -> dict:
    from bt import validate as V
    r = L.slots(sig, start=start, end=end, **k)
    m = V.metrics(r) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": m.get("cagr"), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
            "hold": t.get("holdAvg"), "expo": m.get("expo")}


def f(x, n=2, s="+"):
    return "—" if x is None or not math.isfinite(x) else f"{x:{s}.{n}f}"


def screen(items, tag: str, prev: dict | None = None):
    L.load(L.IS_END)
    assert L.G["days"][-1] <= L.IS_END
    print("天數", len(L.G["days"]), "檔數", len(L.G["codes"]), "整列拿掉", L.G["dropped"], flush=True)
    res = {}
    for it in items:
        t0 = time.time()
        try:
            sig = it.fn()
            x = ev(sig, it.start)
            x["slot"] = slot(sig, it.start)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            x = {"error": repr(e)[:200], "t": None}
        x.update(name=it.name, group=it.group)
        res[it.id] = x
        s = x.get("slot") or {}
        print(f"{it.id} {it.name[:16]:18s} 進場 {x.get('new')} 日均 {f(x.get('avgN'), 1, '')} 毛 {f(x.get('gross'), 1)}% 淨 {f(x.get('net'), 1)}% t {f(x.get('t'))} "
              f"(毛 t {f(x.get('tg'))}) 半 {f(x.get('h1'), 1)}/{f(x.get('h2'), 1)} 每筆 {f(x.get('per'))} | 10 格 夏普 {f(s.get('sharpe'))} 年化 {f(s.get('ann'), 1)} "
              f"DD {f(s.get('mdd'), 0)} 每筆 {f(s.get('avg'))} {time.time() - t0:.0f}s", flush=True)
    allr = {**(prev or {}), **res}
    ok = bh({k: pval(v.get("t")) for k, v in allr.items()})
    for k, v in allr.items():
        v["bh"] = k in ok
        v["pass"] = bool(k in ok and (v.get("h1") or 0) > 0 and (v.get("h2") or 0) > 0 and (v.get("new") or 0) >= 100)
    (OUT / f"{tag}.json").write_text(json.dumps(allr, ensure_ascii=False, indent=1), encoding="utf-8")
    DOC.mkdir(parents=True, exist_ok=True)
    md = [f"# 波段 50 想法：樣本內初篩（{tag}，共 {len(allr)} 個）", "",
          "超額＝扣成本後對同日股池等權的年化超額；t 是 Newey-West 單尾；過關＝BH 10%＋前後半都正＋進場 ≥ 100 筆。全部 ≤ 2019-12-31。", "",
          "| 代號 | 想法 | 進場筆數 | 毛超額 | 淨超額 | t | 前半／後半 | 每筆淨超額 | 10 格夏普／年化／DD | 過關 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(allr.items(), key=lambda kv: -(kv[1].get("t") or -99)):
        s = v.get("slot") or {}
        md.append(f"| {k} | {v['name']} | {v.get('new')} | {f(v.get('gross'), 1)}% | {f(v.get('net'), 1)}% | {f(v.get('t'))} | {f(v.get('h1'), 1)}／{f(v.get('h2'), 1)} | "
                  f"{f(v.get('per'))}% | {f(s.get('sharpe'))}／{f(s.get('ann'), 1)}%／{f(s.get('mdd'), 0)}% | {'✅' if v['pass'] else ''} |")
    (DOC / f"{tag}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("過關", [k for k, v in allr.items() if v["pass"]], flush=True)


def layers(ids: list):
    """拆解（只用樣本內）：把訊號依 12 個條件各切三組，看報酬從哪裡來 → 重建的依據；切了幾格全部列出來"""
    import research_swing50_ideas as X
    from research_swing50_lib import div, pct, ret, rs
    L.load(L.IS_END)
    G = L.G
    e4 = lambda: div(L.pd.DataFrame(L.pd.DataFrame(L.income()["eps"]).rolling(4, min_periods=4).sum().to_numpy()).pipe(  # noqa: E731
        lambda d: L.pd.DataFrame(X._qsig(d.to_numpy())).ffill(limit=90)).to_numpy(), G["C"])
    tw = (G["TW"] > X.tw_ma(60))[:, None] * np.ones((1, len(G["codes"])))
    mk = {"成交值": lambda: G["val20"], "市值": X.cap, "當沖比20日": lambda: rs(L.dtr(), 20, "mean", 10), "60日漲幅": lambda: ret(60), "20日漲幅": lambda: ret(20),
          "250日漲幅": lambda: ret(250), "波動60日": lambda: rs(G["r1"], 60, "std"), "離一年高": lambda: G["AF"] / X.hi(250), "融資20日變化": lambda: div(L.margin()["bal"], L.sh(L.margin()["bal"], 20)),
          "益本比": e4, "投信20日": lambda: X.is_("t", 20), "外資20日": lambda: X.is_("f", 20),
          "營收驚喜": lambda: L.pd.DataFrame(X.rev_spread(X.sur())).ffill(limit=25).to_numpy()}
    F = {k: pct(f()) for k, f in mk.items()}
    by = {i.id: i for i in X.ALL}
    out = {}
    for i in ids:
        it = by[i]
        base = it.fn()
        S0 = base.S.copy()
        out[i] = {"全部": ev(base, it.start)}
        cells = [(k, nm, (f > a) & (f <= c)) for k, f in F.items() for nm, a, c in (("低", -1, 1 / 3), ("中", 1 / 3, 2 / 3), ("高", 2 / 3, 1))]
        cells += [("大盤", "季線上", tw > 0), ("大盤", "季線下", tw <= 0)]
        for k, nm, m in cells:
            base.S = S0 & m
            out[i][f"{k}{nm}"] = ev(base, it.start)
        base.S = S0
        g = lambda v: f"{f(v.get('gross'), 1)}/{f(v.get('tg'), 1)}"  # noqa: E731
        print(i, it.name, "全部", g(out[i]["全部"]), flush=True)
        for k in list(F) + ["大盤"]:
            print("   ", k, " ".join(f"{q[len(k):]} {g(v)}({v.get('new')})" for q, v in out[i].items() if q.startswith(k)), flush=True)
    (OUT / "layers.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


def attack(ids: list):
    """攻破（只用樣本內）：晚一天、成本加倍、只做大型、抱長抱短、拿掉最好 5% 交易、季線上下、運氣；再看候選彼此是不是同一件事 → attack.json"""
    import research_swing50_ideas as X
    from research_swing50_rebuild import RB
    L.load(L.IS_END)
    G = L.G
    by = {i.id: i for i in X.ALL + RB}
    up = np.nan_to_num(G["TW"] > X.tw_ma(60)).astype(bool)[:, None]
    out, ser, hold = {}, {}, {}
    for i in ids:
        it = by[i]
        s = it.fn()
        S0, H0, lag0, sc0 = s.S.copy(), s.H, s.lag, s.score
        r = L.calendar(s, it.start)
        ser[i] = np.where(r["act"], r["net"], np.nan)
        x = {"原版": ev(s, it.start)}
        s.lag = lag0 + 1
        x["晚一天買"] = ev(s, it.start)
        s.lag = lag0
        for k, m in (("成交 ≥2 億", G["val20"] >= 2e8), ("成交 <2 億", G["val20"] < 2e8), ("季線上", up), ("季線下", ~up), ("股價前半（單價高）", L.pct(G["C"]) >= .5)):
            s.S = S0 & m
            x[k] = ev(s, it.start)
        s.S = S0
        for h in sorted({max(3, H0 // 2), int(H0 * 1.5), H0 * 2}):
            s.H = h
            x[f"抱 {h} 天"] = ev(s, it.start)
        s.H = H0
        base = L.slots(s, start=it.start)
        rs_ = np.sort([t["ret"] for t in base.trades])
        k5 = max(1, len(rs_) // 20)
        lk = [slot(s, it.start, rnd=q) for q in range(10)]
        pm = [slot(L.permuted(s, q), it.start) for q in range(5)]
        x["格子"] = {"原版": slot(s, it.start), "隔天開盤買": slot(s, it.start, entry="open"), "拿掉最好5%每筆": float(rs_[:-k5].mean() * 100), "中位每筆": float(np.median(rs_) * 100),
                   "同訊號隨機夏普中位": float(np.median([q["sharpe"] for q in lk])), "隨機DD中位": float(np.median([q["mdd"] for q in lk])), "隨機選股夏普": [round(q["sharpe"], 2) for q in pm]}
        out[i] = x
        H = np.zeros(G["C"].shape, bool)
        for t in base.trades:
            H[G["di"][t["in"]]:G["di"][t["out"]], G["ci"][t["code"]]] = True
        hold[i] = H
        g = lambda v: f"{f(v.get('net'), 1)}/{f(v.get('t'), 1)}"  # noqa: E731
        print(i, it.name, "｜".join(f"{k} {g(v)}" for k, v in x.items() if k != "格子"), flush=True)
        print("    格子", {k: ({a: round(c, 2) for a, c in v.items() if c is not None} if isinstance(v, dict) else v) for k, v in x["格子"].items()}, flush=True)
    print("扣成本超額的日相關／持股重疊（左邊的持股有幾 % 也在上面那個裡）")
    print("      " + " ".join(f"{b:>9s}" for b in ids))
    for a in ids:
        row = []
        for b in ids:
            ok = np.isfinite(ser[a]) & np.isfinite(ser[b])
            row.append(f"{np.corrcoef(ser[a][ok], ser[b][ok])[0, 1]:.2f}/{(hold[a] & hold[b]).sum() / max(hold[a].sum(), 1) * 100:3.0f}%")
        print(a, " ".join(f"{q:>9s}" for q in row), flush=True)
    (OUT / "attack.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")


def ablate():
    """第 3 輪攻擊（只用樣本內）：把每個候選最特別的那個條件拿掉，差額還是正的嗎？差額不顯著＝那個條件只是裝飾 → ablate.json"""
    import research_swing50_rebuild as B
    from research_swing50_lib import pct, ret, rs, sh
    L.load(L.IS_END)
    G = L.G

    def plain_mom(H=20):
        x = sh(ret(230), 20)
        return L.Sig((pct(x) >= .9) & (B.near() >= .9) & (pct(B.surlv()) >= .5), x, H)

    def fast(H=40):                                    # 同樣漲幅、但靠少數大漲
        s = B.frog(H, up=0, sq=.5, eq=.5)
        u = rs((G["r1"] > 0) * 1.0, 60, "mean")
        t = pct(ret(60)) >= .8
        s.S &= pct(u, t & G["U"]) <= 1 / 3
        return s

    def monthstart(H=20):                              # 月初買、只看最近一個月驚喜，不要求連續三個月
        q = pct(B.surlv()) >= .9
        return L.Sig(q & L.only_days(L.month_starts()) & (B.near() >= .85), B.surlv(), H)
    T = {
        "慢漲 R201": (lambda: B.frog(sq=.5, eq=.5), {"不看漲法": lambda: B.frog(up=0, sq=.5, eq=.5), "反過來：靠大漲": fast, "不看營收": lambda: B.frog(eq=.5), "不看本益比": lambda: B.frog(sq=.5)}),
        "獲利動能 R208": (lambda: B.valmom(eq=.6, r120=.7, sq=.7), {"不看本益比": lambda: B.valmom(eq=0, r120=.7, sq=.7), "不看漲幅": lambda: B.valmom(eq=.6, r120=0, sq=.7), "不看營收": lambda: B.valmom(eq=.6, r120=.7, sq=0)}),
        "驚喜不貴 R207": (lambda: B.surp(40, .8, r250=1 / 3, eq=2 / 3), {"不看本益比": lambda: B.surp(40, .8, r250=1 / 3), "不看驚喜": lambda: B.surp(40, 0, r250=1 / 3, eq=2 / 3), "不看漲跌": lambda: B.surp(40, .8, eq=2 / 3)}),
        "融資沒追 R203": (lambda: B.surp(30, .8, r250=1 / 3, mq=1 / 3), {"不看融資": lambda: B.surp(30, .8, r250=1 / 3), "不看驚喜": lambda: B.surp(30, 0, r250=1 / 3, mq=1 / 3)}),
        "殘差動能 R202": (lambda: B.resmom(sq=.5), {"換成一般動能": plain_mom, "不看營收": lambda: B.resmom(), "不看一年高": lambda: B.resmom(nh=0, sq=.5)}),
        "連續驚喜 R109": (lambda: B.pre(20, nh=.85), {"只看最近一個月": monthstart, "不看一年高": lambda: B.pre(20)}),
    }
    out = {}
    for nm, (base, ctl) in T.items():
        r = L.calendar(base(), "2014-05-01")
        a = np.where(r["act"], r["net"], np.nan)
        ds = np.array(L.G["days"]) >= "2014-05-01"
        g = lambda v: f"{f(np.nanmean(v[ds]) * 24500, 1)}%/t{f(L.tstat(v[ds]), 1)}"  # noqa: E731
        out[nm] = {"原版": g(a)}
        for k, fn in ctl.items():
            q = L.calendar(fn(), "2014-05-01")
            b = np.where(q["act"], q["net"], np.nan)
            out[nm][k] = f"{g(b)}（原版多 {g(a - b)}）"
        print(nm, out[nm], flush=True)
    (OUT / "ablate.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "layers":
        layers(sys.argv[2:])
    if cmd == "is":
        from research_swing50_ideas import ALL
        only = set(sys.argv[2:])
        screen([i for i in ALL if not only or i.id in only], "is" if not only else "is_test")
    if cmd == "ablate":
        ablate()
    if cmd == "attack":
        attack(sys.argv[2:])
    if cmd == "rb":                                   # 重建版；和 is.json（沒有就用 is_test.json）全部想法一起做多重檢定
        from research_swing50_rebuild import RB
        only = set(sys.argv[2:])
        prev = {}
        for nm in ("is_test", "is", "is_rb"):
            p_ = OUT / f"{nm}.json"
            if p_.exists():
                prev.update(json.loads(p_.read_text(encoding="utf-8")))
        screen([i for i in RB if not only or i.id in only], "is_rb", prev)
