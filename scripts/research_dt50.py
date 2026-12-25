#!/usr/bin/env python3
"""
當沖 50 想法（2026-12-25 使用者要求）：先登記、再篩選；研究用、只算不下單

流程（跑之前寫死，docs/research/dt50/prereg.md）
  1 登記 IDEAS：每個想法一組規則、一個方向、一組參數，看結果前 commit
  2 樣本內 2014-07-01～2019-12-31（資料比較晚開始的想法：樣本內＝該資料前 60% 的日子，目前只有 F3 借券）
  3 樣本外只看一次；`scan` 只會算、只會印樣本內
共同規則
  股池：T 日成交金額 > 5000 萬、收盤 ≥ 10 元、T+1 不在處置中、沒暫停融券（2022 起上市）；T 日收跌停的隔天不空（平盤以下不得放空）
  T+1 開盤位階在 −5%～+5% 才做；每天分數最高 10 檔、每檔 1/10 本金；收盤出場
  停損：空單 昨收 +7.5%（使用者規定）、多單 昨收 −7.5%；收在漲（跌）停出不掉 → 隔天開盤出
  成本：當沖來回 0.23%＋滑價 0.10%（篩選用開盤價成交；留下的再用 1 分 K 驗證 09:05 成交）
對照：同一天、同波動（近 60 日平均 |K 棒| 五等分）× 同前一天漲幅（五等分）的股票平均；跟開盤跳空有關的想法改用 波動 × 跳空
用法：python scripts/research_dt50.py prereg｜scan [代號…]｜attack 代號…｜need 代號…
"""
from __future__ import annotations

import bisect
import glob
import gzip
import io
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_ideas as I  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTD, DOCD = ROOT / "data" / "research" / "dt50", ROOT / "docs" / "research" / "dt50"
START, IS_END, STOP, SLIP, TOP = "2014-07-01", "2019-12-31", 0.075, 0.001, 10


# 重建版（第二輪攻防後、看樣本外前登記）：第一輪放空想法裡扣成本後 t > 0 的，加上同一個修正，不逐一調參數
for _k in ("H1", "H3", "H6", "H8", "H9", "H10", "H11", "V1", "V2", "V3", "V4", "V8", "F1", "F4", "F5", "F7", "F10", "F11", "X7", "R1", "R2", "R3", "R4", "R5", "R6"):
    I.IDEAS[_k + "+"] = {**I.IDEAS[_k], "reb": True, "cat": "九、重建版（同一個修正：開平高、排除漲停）", "rule": f"{_k} 原規則＋T+1 開盤 ≥ 平盤＋T 日沒收漲停", "name": I.IDEAS[_k]["name"] + "（重建）"}


def prereg():
    DOCD.mkdir(parents=True, exist_ok=True)
    L = ["# 當沖想法登記表（看結果之前寫死）", "", __doc__.split("用法")[0].strip(), "",
         f"共 **{len(I.IDEAS)}** 個想法。方向：空＝先賣後買，多＝先買後賣。T＝訊號日，T+1＝交易日。", ""]
    cat = None
    for k, v in I.IDEAS.items():
        if v["cat"] != cat:
            cat = v["cat"]
            L += [f"## {cat}", "", "| 代號 | 方向 | 名稱 | 規則 | 誰虧錢給你、為什麼還在、何時失效 |", "|---|---|---|---|---|"]
        L.append(f"| {k} | {'空' if v['side'] < 0 else '多'} | {v['name']} | {v['rule']} | {v['econ']} |")
        nxt = list(I.IDEAS)[list(I.IDEAS).index(k) + 1:][:1]
        if not nxt or I.IDEAS[nxt[0]]["cat"] != cat:
            L.append("")
    (DOCD / "prereg.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(len(I.IDEAS), "→", DOCD / "prereg.md")


# ------------------------------------------------------------------ 以下要日線（只有 Actions 有）
def setup():
    global B, N, P, PH, G, F
    import research_blackk2 as B
    N, P, PH, G = B.N, B.P, B.PH, B.G
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    X = I.X
    X.update(G=G, F=F, N=N, P=P, PH=PH, B=B, ci=ci, prev=N.prev, b=B.b, T=len(G["days"]), S=len(G["codes"]))
    with np.errstate(invalid="ignore", divide="ignore"):
        X["on"] = np.where(G["BAD"], np.nan, G["O"] / G["REF"] - 1)
        X["intr"] = np.where(G["BAD"], np.nan, B.body())
        X["r1"] = np.where(G["BAD"], np.nan, F["r1"])
        X["us"] = np.where(G["BAD"], np.nan, (G["H"] - np.fmax(G["O"], G["C"])) / G["REF"])
        X["ls"] = np.where(G["BAD"], np.nan, (np.fmin(G["O"], G["C"]) - G["L"]) / G["REF"])
        X["rng"] = np.where(G["BAD"], np.nan, (G["H"] - G["L"]) / G["REF"])
        X["red"], X["black"] = B.b(G["C"] > G["O"]), B.b(G["C"] < G["O"])
        X["vr20"], X["pool"] = G["V"] / F["v20p"], B.pool(5e7) & B.b(G["C"] >= 10)
        X["islu"], X["isld"] = B.b(G["C"] >= F["lu"] - 1e-9), B.b(G["C"] <= F["ld"] + 1e-9)
    X["zs"] = lambda x: B.zs(x, X["pool"])[0]
    tw = G["TW"]
    X["mkt"] = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    X["insti"], X["notice"], X["side_file"] = insti, notice, side_file


def side_file(name):
    """波段研究分支（swing50）抓的公開資料：本地沒有就從那個分支讀"""
    p = ROOT / "data" / "research" / "swing50" / name
    if p.exists():
        raw = p.read_bytes()
    else:
        br = "claude/project-thread-s4m2eq"
        if "fetched" not in I.X:
            subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", br], cwd=ROOT, check=True)
            I.X["fetched"] = subprocess.run(["git", "rev-parse", "FETCH_HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
            print("swing50 資料版本", I.X["fetched"], flush=True)
        r = subprocess.run(["git", "show", f"{I.X['fetched']}:data/research/swing50/{name}"], cwd=ROOT, capture_output=True)
        if r.returncode:
            return None
        raw = r.stdout
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def insti():
    """外資、投信、自營避險、自營自行 買賣超（股）；沒資料的日子 nan"""
    if "INS" in I.X:
        return I.X["INS"]
    A = [np.full(G["C"].shape, np.nan) for _ in range(4)]
    n = 0
    for y in range(2014, 2027):
        z = side_file(f"insti_{y}.json.gz")
        for d, v in (z or {}).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            n += 1
            for a in A:
                a[t] = 0
            for c, q in v.items():
                j = I.X["ci"].get(c)
                if j is not None:
                    for a, x in zip(A, q):
                        a[t, j] = x * 1000
    print("法人資料天數", n, flush=True)
    if n < 1000:
        raise RuntimeError(f"法人資料只有 {n} 天，還沒抓完")
    I.X["INS"] = A
    return A


def notice():
    if "NOT" in I.X:
        return I.X["NOT"]
    z = side_file("notice.json.gz")
    if not z:
        raise RuntimeError("還沒有注意股資料")
    M = np.zeros(G["C"].shape, bool)
    for r in z:
        t, j = G["di"].get(r[2]), I.X["ci"].get(str(r[1]))
        if t is not None and j is not None:
            M[t, j] = True
    print("注意股筆數", int(M.sum()), flush=True)
    I.X["NOT"] = M
    return M


def gross():
    """(空單毛報酬, 多單毛報酬)：T+1 開盤進、停損或收盤出；做不了＝nan"""
    if "GR" in I.X:
        return I.X["GR"]
    O, H, L, C, REF, K = (G[k] for k in ("O", "H", "L", "C", "REF", "K"))
    with np.errstate(invalid="ignore", divide="ignore"):
        nx = np.vstack([O[1:] * K[1:] / K[:-1], np.full((1, C.shape[1]), np.nan)])
        nx = np.where(np.abs(nx / C - 1) < 0.12, nx, np.nan)
        ok = ~G["BAD"] & (O > F["ld"]) & (O < F["lu"]) & (np.abs(O / REF - 1) <= 0.05)
        su, sd = REF * (1 + STOP), REF * (1 - STOP)
        lim = I.X["islu"], I.X["isld"]
        es = np.where(B.b(H >= su), su, np.where(lim[0] & np.isfinite(nx), nx, C))
        el = np.where(B.b(L <= sd), sd, np.where(lim[1] & np.isfinite(nx), nx, C))
        s, l_ = np.where(ok & ~N.prev(lim[1]), 1 - es / O, np.nan), np.where(ok, el / O - 1, np.nan)
    I.X["GR"] = s, l_
    return I.X["GR"]


def no_short():
    """不能先賣後買的日子（2026-12-25 第一輪後更正，看樣本外之前）：停止過戶日前五個營業日起暫停先賣後買
    （https://www.twse.com.tw/zh/products/system/day-trading.html）；除息日＝停止過戶開始前 2 個營業日 → 除息日前 3 天～後 1 天；
    融券另從前 4 天起停 → 一起排除前 4 天～後 1 天。除權息日用還原因子變動抓；股東會停止過戶 2022 起上市看 TWT92U，其他抓不到
    另外要能融資券（融資餘額表有這檔）才能當沖的代理"""
    if "NS" not in I.X:
        k = B.b(np.abs(G["K"] / N.prev(G["K"]) - 1) > 0.0005)
        m = np.zeros(k.shape, bool)
        for d in range(-1, 5):                      # d=4：除息日前 4 天；d=-1：後 1 天
            m |= np.roll(k, -d, axis=0)
        M = PH.margin_bal()
        el = pd.DataFrame(np.isfinite(M).astype(float)).rolling(10, min_periods=1).max().to_numpy() > 0
        I.X["NS"] = m | ~N.prev(el)
    return I.X["NS"]


def base_mask(side=-1):
    k = "BM" if side < 0 else "BML"
    if k not in I.X:
        m = N.prev(I.X["pool"]) & B.tradable()
        m[:bisect.bisect_left(G["days"], START)] = False
        I.X[k] = m & ~no_short() if side < 0 else m
    return I.X[k]


def control(side, how):
    """同日對照組平均毛報酬：波動 5 × （前一天漲幅｜開盤跳空）5"""
    k = ("CT", side, how)
    if k in I.X:
        return I.X[k]
    R = gross()[0 if side < 0 else 1]
    m = base_mask(side) & np.isfinite(R)
    v, q = N.prev(B.amp("abs", 60)), (I.X["on"] if how == "gap" else N.prev(I.X["r1"]))
    out = np.full(R.shape, np.nan)
    red = N.prev(I.X["red"])
    for t in range(len(R)):
        js = np.flatnonzero(m[t] & np.isfinite(v[t]) & np.isfinite(q[t]))
        if len(js) < 100:
            continue
        if how == "strict":         # 波動 10 等分 × T 日紅黑 × 前一天漲幅 3 等分
            a = np.argsort(np.argsort(v[t, js])) * 10 // len(js)
            cell = np.zeros(len(js), int)
            for g in range(10):
                for c in (0, 1):
                    w = np.flatnonzero((a == g) & (red[t, js] == bool(c)))
                    if len(w):
                        cell[w] = (g * 2 + c) * 3 + np.argsort(np.argsort(q[t, js[w]])) * 3 // len(w)
            s, n = np.bincount(cell, R[t, js], 60), np.bincount(cell, minlength=60)
            out[t, js] = np.where(n[cell] >= 2, (s / np.maximum(n, 1))[cell], np.nan)
            continue
        a = np.argsort(np.argsort(v[t, js])) * 5 // len(js)
        cell = np.zeros(len(js), int)
        for g in range(5):
            w = np.flatnonzero(a == g)
            cell[w] = g * 5 + np.argsort(np.argsort(q[t, js[w]])) * 5 // len(w)
        s, n = np.bincount(cell, R[t, js], 25), np.bincount(cell, minlength=25)
        out[t, js] = (s / np.maximum(n, 1))[cell]
    I.X[k] = out
    return out


def picks(k, top=TOP, sig=None):
    """[(t, j, 分數)]：交易日 t、每天分數最高 top 檔。代號加 + ＝第三輪重建版：T+1 開盤 ≥ 平盤、T 日沒收漲停"""
    v = I.IDEAS[k]
    m, sc = sig or v["fn"]()
    if v.get("reb"):
        with np.errstate(invalid="ignore"):
            m = m & (I.X["on"] >= 0) & ~N.prev(I.X["islu"])
    R = gross()[0 if v["side"] < 0 else 1]
    m = m & base_mask(v["side"]) & np.isfinite(R) & np.isfinite(sc)
    out = []
    for t in np.flatnonzero(m.any(1)):
        js = np.flatnonzero(m[t])
        if len(js) > top:
            js = js[np.argsort(-sc[t, js], kind="stable")[:top]]
        out += [(int(t), int(j), float(sc[t, j])) for j in js]
    return out, m


def window(k, m):
    """(樣本內第一天, 樣本內最後一天)：預設 START～IS_END；資料較晚開始的（late）＝該資料有訊號期間的前 60%"""
    d = G["days"]
    if not I.IDEAS[k].get("late"):
        return START, IS_END
    t = np.flatnonzero(m.any(1))
    i0 = bisect.bisect_left(d, I.IDEAS[k]["late"])
    return d[max(i0, t[0])], d[i0 + int((len(d) - i0) * 0.6)]


def live_sets():
    """現行放空策略的 (交易日索引, 股票索引)"""
    if "LIVE" not in I.X:
        import research_scorecard as S
        Pm, ci, di = S.params(), I.X["ci"], G["di"]
        out = {}
        for nm, f in (("85g", lambda: S.sig_g85(Pm)), ("族群弱勢", lambda: S.sig_gweak(Pm)), ("高當沖比", lambda: S.sig_dtfade(Pm)[0]), ("漲停隔日黑K", lambda: S.sig_lulock(Pm)[0])):
            on = I.X["on"]
            out[nm] = {(di[x[0]] + 1, ci[x[1]]) for x in f() if x[0] in di and x[1] in ci and di[x[0]] + 1 < len(on)
                       and x[3] <= on[di[x[0]] + 1, ci[x[1]]] * 100 <= x[4]}
        for nm, k in (("股性黑K", "A"), ("弱勢股急漲", "B")):
            s, z = B.trade_mask(k, B.DEF[k])
            R = gross()[0]
            st = set()
            for t in np.flatnonzero(s.any(1)):
                js = np.flatnonzero(s[t] & np.isfinite(R[t]) & base_mask()[t])
                st |= {(int(t), int(j)) for j in js[np.argsort(-z[t, js], kind="stable")[:TOP]]}
            out[nm] = st
        I.X["LIVE"] = out
        print("現行策略訊號數", {k: len(v) for k, v in out.items()}, flush=True)
    return I.X["LIVE"]


def row(rows, cst):
    """[(t, 毛報酬, 對照)] → 短摘要（樣本內攻防用）"""
    if len(rows) < 30:
        return {"n": len(rows)}
    df = pd.DataFrame(rows, columns=["t", "g", "c"])
    by = df.groupby("t")["g"]
    p = by.sum() / TOP - by.count() * cst / TOP
    ex = (df["g"] - df["c"]).groupby(df["t"]).mean().dropna()
    return {"n": len(df), "net": round(float(df["g"].mean() - cst) * 100, 3), "t": round(tstat(p), 2), "ex": round(float(ex.mean()) * 100, 3), "t_ex": round(tstat(ex), 2)}


def attack(only):
    """第二輪：只用樣本內，拆掉每個過第一輪的想法"""
    setup()
    d, cst0 = G["days"], B.costs.cost("stock_daytrade") + SLIP
    live, res, sets = live_sets(), {}, {}
    val, lu = N.prev(G["VAL"]), N.prev(I.X["islu"])
    for k in only:
        v = I.IDEAS[k]
        pk, m = picks(k)
        d0, d1 = window(k, m)
        R = gross()[0 if v["side"] < 0 else 1]
        C1, C2 = control(v["side"], v.get("ctl", "r1")), control(v["side"], "strict")
        pk = [(t, j) for t, j, _ in pk if d0 <= d[t] <= d1]
        sets[k] = set(pk)
        mid = pk[len(pk) // 2][0] if pk else 0
        f = lambda c, q, x=0.0: row([(t, R[t, j], c[t, j]) for t, j in pk if q(t, j)], cst0 + x)  # noqa: E731,B023
        old = set().union(*live.values())
        o = {"全部": f(C1, lambda t, j: True), "嚴格對照（波動10×紅黑×漲幅3）": f(C2, lambda t, j: True), "前半": f(C2, lambda t, j: t < mid), "後半": f(C2, lambda t, j: t >= mid),  # noqa: B023
             "成交 ≥ 3 億": f(C2, lambda t, j: val[t, j] >= 3e8), "成交 < 3 億": f(C2, lambda t, j: val[t, j] < 3e8), "T 日沒漲停": f(C2, lambda t, j: not lu[t, j]),
             "開平高 ≥ 0": f(C2, lambda t, j: I.X["on"][t, j] >= 0), "開低 < 0": f(C2, lambda t, j: I.X["on"][t, j] < 0), "滑價再多 0.2%": f(C2, lambda t, j: True, 0.002),
             "拿掉現行 6 個放空策略選到的": f(C2, lambda t, j: (t, j) not in old),
             "和現行重疊%": {q: round(100 * len(sets[k] & s) / max(1, len(sets[k])), 1) for q, s in live.items()}}
        res[k] = o
        g = lambda x: f"{x['net']:+.2f}({x['t']:+.1f})/{x['ex']:+.2f}({x['t_ex']:+.1f})n{x['n']}" if "net" in x else f"n{x.get('n')}"  # noqa: E731
        print(k, v["name"], "淨(t)/超額(t)", " | ".join(f"{q[:8]} {g(x)}" for q, x in o.items() if q != "和現行重疊%"), o["和現行重疊%"], flush=True)
    ov = {a: {z: round(100 * len(sets[a] & sets[z]) / max(1, len(sets[a])), 0) for z in only if z != a} for a in only}
    print("彼此重疊 ≥ 25%：", {f"{a}→{z}": x for a, v in ov.items() for z, x in v.items() if x >= 25}, flush=True)
    # 現行策略與全股池同口徑每日損益（當去重複的迴歸因子）
    R, base = gross()[0], {}
    for nm, s in live.items():
        q = {}
        for t, j in s:
            if START <= d[t] <= IS_END and np.isfinite(R[t, j]):
                q.setdefault(d[t], []).append(R[t, j] - cst0)
        base[nm] = {x: round(float(sum(y) / max(TOP, len(y))), 6) for x, y in sorted(q.items())}
    mm = base_mask() & np.isfinite(R)
    base["全股池"] = {d[t]: round(float(R[t, mm[t]].mean()), 6) for t in range(len(d)) if START <= d[t] <= IS_END and mm[t].any()}
    (OUTD / "is_attack.json").write_text(json.dumps({"res": res, "overlap": ov}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (OUTD / "is_base_daily.json.gz").write_bytes(gzip.compress(json.dumps(base, ensure_ascii=False).encode(), 9, mtime=0))


def need(only):
    """過關想法 2020-06 起的訊號（每天前 10 檔），給 1 分 K 驗證 09:05 成交；這一步不印任何樣本外績效"""
    setup()
    have = set()
    for f in glob.glob(str(ROOT / "data" / "research" / "intraday_1m" / "*.json.gz")):
        have |= {k for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items() if v}
    live, d = live_sets(), G["days"]
    old = {}
    for n, s in live.items():
        for q in s:
            old.setdefault(q, []).append(n)
    twr, am, dtr = I.X["prev"](I.X["mkt"][:, None])[:, 0], N.prev(B.amp("abs", 60)), N.prev(PH.dt_ratio())
    val, r1, r20 = N.prev(G["VAL"]), N.prev(I.X["r1"]), N.prev(F["r20"])
    f = lambda x, n=4: None if not np.isfinite(x) else round(float(x), n)  # noqa: E731
    sg, nd = {}, {}
    for k in only:
        rows = []
        for t, j, sc in picks(k)[0]:
            if d[t] < "2020-06-01":
                continue
            rows.append([d[t], G["codes"][j]] + [f(G[q][t, j], 3) for q in ("REF", "O", "H", "L", "C")]
                        + [f(sc), f(val[t, j] / 1e8, 2), f(r1[t, j]), f(r20[t, j]), f(dtr[t, j], 3), f(am[t, j]), f(twr[t]), int(I.X["islu"][t, j]), "、".join(old.get((t, j), []))])
            nd[(d[t], G["codes"][j])] = f(G["C"][t - 1, j], 3)
        sg[k] = rows
        print(k, "訊號", len(rows), "已有 1 分 K", sum(f"{r[0]}|{r[1]}" in have for r in rows), flush=True)
    (OUTD / "signals.json.gz").write_bytes(gzip.compress(json.dumps(sg, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    todo = [[a, c, p] for (a, c), p in nd.items() if f"{a}|{c}" not in have and p]
    rng = np.random.default_rng(20261225)            # 日子先隨機排：流量不夠抓完時，抓到的是隨機的日子，不會偏向某段行情
    ds = sorted({x[0] for x in todo})
    od = dict(zip(ds, rng.permutation(len(ds))))
    todo.sort(key=lambda x: (od[x[0]], x[1]))
    (OUTD / "need_1m.json").write_text(json.dumps(todo, separators=(",", ":")), encoding="utf-8")
    print("合計", len(nd), "還要抓", len(todo), "天數", len(ds), flush=True)


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / len(x) ** 0.5)) if len(x) > 5 and x.std() > 0 else 0.0


def summarize(k, pk, d0, d1):
    v = I.IDEAS[k]
    R, C_ = gross()[0 if v["side"] < 0 else 1], control(v["side"], v.get("ctl", "r1"))
    cst = B.costs.cost("stock_daytrade") + SLIP
    d = G["days"]
    rows = [(t, R[t, j], C_[t, j]) for t, j, _ in pk if d0 <= d[t] <= d1]
    nd = bisect.bisect_right(d, d1) - bisect.bisect_left(d, d0)
    if len(rows) < 30:
        return {"n": len(rows)}, {}
    a = np.array(rows, float)
    df = pd.DataFrame(a, columns=["t", "g", "c"])
    by = df.groupby("t")
    port = by["g"].apply(lambda x: float((x - cst).sum() / TOP))
    day, ex = by["g"].mean() - cst, (df["g"] - df["c"]).groupby(df["t"]).mean().dropna()
    pn = np.zeros(nd)
    pn[:len(port)] = port.to_numpy()                       # 夏普跟順序無關
    yr = {}
    for t, x in port.items():
        yr[d[int(t)][:4]] = yr.get(d[int(t)][:4], 0) + x * 100
    cum = np.cumsum(port.to_numpy())
    return {"n": len(a), "days": len(day), "from": d0, "to": d1, "gross": a[:, 1].mean() * 100, "net": (a[:, 1].mean() - cst) * 100, "win": float((a[:, 1] > cst).mean() * 100),
            "t_net": tstat(port), "t_gross": tstat(by["g"].mean()), "excess": float(ex.mean() * 100), "t_ex": tstat(ex), "sharpe": float(pn.mean() / pn.std(ddof=1) * 245 ** 0.5),
            "mdd": float((cum - np.maximum.accumulate(np.maximum(cum, 0))).min() * 100), "ann": float(pn.mean() * 24500), "perday": len(a) / len(day),
            "yearly": {y: round(x, 1) for y, x in yr.items()}}, {d[int(t)]: round(float(x), 6) for t, x in port.items()}


def scan(only=()):
    setup()
    OUTD.mkdir(parents=True, exist_ok=True)
    fp = OUTD / "is_scan.json"
    out = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    pp = OUTD / "is_daily.json.gz"
    daily = json.loads(gzip.decompress(pp.read_bytes())) if pp.exists() else {}
    for k, v in list(I.IDEAS.items()):
        if v.get("m1") or (only and k not in only):
            continue
        try:
            pk, m = picks(k)
            d0, d1 = window(k, m)
            s, day = summarize(k, pk, d0, d1)
        except Exception as e:  # noqa: BLE001
            print(k, "失敗", repr(e)[:300], flush=True)
            out[k] = {"err": repr(e)[:300]}
            continue
        out[k], daily[k] = s, day
        if s["n"] < 30:
            print(k, v["name"], "筆數", s["n"], flush=True)
            continue
        print(f"{k:4s}{'空' if v['side'] < 0 else '多'} {v['name'][:22]:24s} n {s['n']:6d} 天 {s['days']:5d} 毛 {s['gross']:+.3f}% 淨 {s['net']:+.3f}% 勝 {s['win']:.0f}% t淨 {s['t_net']:+.1f} "
              f"超額 {s['excess']:+.3f}%（t {s['t_ex']:+.1f}）夏普 {s['sharpe']:+.2f} DD {s['mdd']:.0f}% {s['from']}～{s['to']}", flush=True)
        fp.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    fp.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    pp.write_bytes(gzip.compress(json.dumps(daily, separators=(",", ":")).encode(), 9, mtime=0))


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"prereg": prereg, "scan": lambda: scan(a), "attack": lambda: attack(a), "need": lambda: need(a)}[c]()
