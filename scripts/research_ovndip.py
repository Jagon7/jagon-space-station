#!/usr/bin/env python3
"""
強勢股低接＋留強汰弱（隔日沖＋當沖，ovndip）；規格 docs/research/ovndip/prereg.md；研究用、只算不下單
  讀 scripts/research_ovndip_export.py 產生的事件表，本機就能跑
  trade()：限價低接（當天最低要低於限價才成交）→ 進場價 −s 盤中停損 → 收盤照留倉條件決定留或出 → 留的隔天開盤賣
用法：python scripts/research_ovndip.py scan（只讀樣本內）
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402

D = Path(__file__).resolve().parent.parent / "data" / "research" / "ovndip"
CD, CS, SLIP = costs.cost("stock_daytrade"), costs.cost("stock_swing"), 0.001


def load(which: str) -> dict:
    z = np.load(D / f"ev_{which}.npz")
    E = {k: z[k] for k in z.files}
    E["d"] = E["days"][E["t"]]
    return E


def nxt(E):
    """留倉隔天開盤賣的倍數（相對當天收盤）；開盤跌停賣不掉 → 收盤 → 再隔天開盤"""
    no, nc, nld = E["no"], E["nc"], E["nld"]
    x = np.where(no > nld, no, np.where(nc > nld, nc, nc * E["n2o"]))
    return x


KEEP = {"全部留": lambda E, px: np.ones(len(px), bool), "收盤>成本": lambda E, px: E["c"] > px,
        "收盤>成本+3%": lambda E, px: E["c"] > px * 1.03, "收盤>昨收": lambda E, px: E["c"] > 1,
        "只留漲停": lambda E, px: E["c"] >= E["lu"], "全部不留": lambda E, px: np.zeros(len(px), bool)}


def trade(E, x=0.03, stop=0.04, keep="收盤>成本", mult=1.0, slip=SLIP, exit_=None):
    """回傳 dict：fill 有沒有成交、r 淨報酬、leg 當沖段毛報酬、ovn 隔夜段毛報酬、why 0 當天收盤 1 停損 2 留倉"""
    o, l, c, ld, lu = (E[k] for k in ("o", "l", "c", "ld", "lu"))
    with np.errstate(invalid="ignore"):
        if x is None:                                 # 收盤買（追價）
            px, fill = c.copy(), (c < lu) & (c > ld)
        elif x == 0:
            px, fill = o.copy(), (o < lu)
        else:
            lim = 1 - x
            px, fill = np.minimum(o, lim), (o <= lim) | (l < lim - 1e-6)
        hit = np.zeros(len(px), bool) if (stop is None or x is None) else l <= px * (1 - stop)
        k = KEEP[keep](E, px) if x is not None else np.ones(len(px), bool)
        k = (k | (c <= ld)) & ~hit                    # 收跌停賣不掉，被迫留
        n = nxt(E) if exit_ is None else exit_(E)
        leg = np.where(hit, 1 - (stop or 0), c / px) - 1
        ovn = np.where(k, n - 1, 0.0)
        r = (1 + leg) * (1 + ovn) - 1 - np.where(k, CS, CD) * mult - slip
    ok = fill & np.isfinite(r)
    return {"fill": ok, "r": r, "leg": leg, "ovn": ovn, "why": np.where(hit, 1, np.where(k, 2, 0)), "px": px}


def stat(r, d, w=None):
    """每筆平均 %、按天分群的 t、筆數、勝率"""
    if len(r) < 30:
        return (np.nan, np.nan, len(r), np.nan)
    w = np.ones(len(r)) if w is None else w
    m = np.average(r, weights=w)
    _, i = np.unique(d, return_inverse=True)
    s = np.bincount(i, (r - m) * w)
    return m * 100, m / (np.sqrt((s ** 2).sum()) / w.sum()), len(r), (r > 0).mean() * 100


def pools(E):
    b = ~E["disp"]
    p20 = E["p_pct20"]
    return {"全部（隨機抽樣）": b & E["rnd"], "弱勢（後 80%，隨機抽樣）": b & E["rnd"] & (p20 < 0.8), "20 天漲幅前 10%": b & (p20 >= 0.9),
            "前 5%": b & (p20 >= 0.95), "前 5%＋10 天 ≥2 次漲停": b & (p20 >= 0.95) & (E["p_lu10"] >= 2)}


def line(nm, T, m, d):
    s = T["fill"] & m
    a = stat(T["r"][s], d[s])
    lg, ov = T["leg"][s].mean() * 100, T["ovn"][s].mean() * 100
    w = np.bincount(T["why"][s], minlength=3) / max(s.sum(), 1) * 100
    h = s & (T["why"] == 2)
    return f"{nm:28s} n={a[2]:6d} 成交率{s.sum() / m.sum() * 100:4.0f}% 每筆{a[0]:+6.2f}% t{a[1]:+6.1f} 勝{a[3]:3.0f}% │當天{lg:+.2f} 隔夜{ov:+.2f}│停損{w[1]:3.0f}% 留{w[2]:3.0f}% 留的隔夜{T['ovn'][h].mean() * 100:+.2f}"


def scan(which="is"):
    E = load(which)
    d = E["t"]
    P = pools(E)
    print(which, E["d"][0], E["d"][-1], len(d))
    print("\n[A1] 低接深度 × 股池（停損 4%、收盤>成本才留）")
    for pn, m in P.items():
        for x in (0, .02, .03, .04, .05, .06, .07):
            print(line(f"{pn} x={x:.0%}", trade(E, x), m, d))
    for pn in ("20 天漲幅前 10%", "前 5%＋10 天 ≥2 次漲停"):
        print(f"\n[A2] 停損、留倉（{pn}，x=4%）")
        for s in (None, .03, .04, .06):
            print(line(f"停損 {s}", trade(E, .04, s), P[pn], d))
        for k in KEEP:
            print(line(f"留倉 {k}", trade(E, .04, .04, k), P[pn], d))
            print(line(f"留倉 {k}（不停損）", trade(E, .04, None, k), P[pn], d))
    print("\n[B] 破底翻：盤中破前 20 天最低、收盤站回；收盤買隔天開盤賣")
    TC = trade(E, None)
    b = ~E["disp"] & (E["l"] < E["p_lo20"])
    rec = b & (E["c"] > E["p_lo20"])
    br = np.bincount(E["t"], (E["rnd"] & (E["c"] < 0.98)).astype(float), len(E["days"])) / np.maximum(np.bincount(E["t"], E["rnd"].astype(float), len(E["days"])), 1)
    pan = br[E["t"]] >= 0.3
    for nm, m in {"破底沒收回": b & ~rec, "破底收回": rec, "破底收回・60 天漲 ≥20%": rec & (E["p_r60"] >= .2), "破底收回・60 天跌 ≥20%": rec & (E["p_r60"] <= -.2),
                  "破底收回・恐慌日": rec & pan, "破底收回・盤中曾到跌停": rec & (E["l"] <= E["ld"]), "跌停打開（任何股票）": ~E["disp"] & (E["l"] <= E["ld"]) & (E["c"] > E["ld"]),
                  "跌停打開・強勢前 20%": ~E["disp"] & (E["l"] <= E["ld"]) & (E["c"] > E["ld"]) & (E["p_pct20"] >= .8)}.items():
        print(line(nm, TC, m, d))
    print("\n[C] 追價：當天漲幅區間、沒鎖漲停，收盤買隔天開盤賣")
    for pn in ("全部（隨機抽樣）", "20 天漲幅前 10%", "前 5%＋10 天 ≥2 次漲停"):
        for a, z in ((-.1, -.05), (-.05, 0), (0, .05), (.05, .08), (.08, .11)):
            m = P[pn] & (E["c"] > 1 + a) & (E["c"] <= 1 + z)
            if m.sum() > 50:
                print(line(f"{pn} {a:+.0%}~{z:+.0%}", TC, m, d))


# ------------------------------------------------------------------ 重建版：只抱強勢股的夜，不抱白天
def load_all() -> dict:
    """樣本內＋樣本外接起來（日期索引用樣本外檔的完整日曆）；定案前不能呼叫"""
    a, z = load("is"), load("oos")
    di = {x: i for i, x in enumerate(z["days"])}
    assert list(a["codes"]) == list(z["codes"])
    n = len(a["t"])
    E = {k: np.concatenate([a[k], z[k]]) for k in a if len(a[k]) == n}
    E["t"] = np.array([di.get(x, -1) for x in E["d"]])
    ok = E["t"] >= 0
    E = {k: v[ok] for k, v in E.items()}
    E.update(days=z["days"], codes=z["codes"], tw=z["tw"])
    return E


PARAMS = {"pct": 0.8, "N": 10, "buf": 20, "gate": 0.0033, "gwin": 20}


def rank(x, m, d):
    return np.nan_to_num(pd.Series(np.where(m, x, np.nan)).groupby(d).rank(pct=True).to_numpy(), nan=0.5)


def night(E, P=PARAMS, mult=1.0, slip=SLIP, seed=None, score=None, extra=None, pair=True, ov=None, start="2014-07-01", detail=False):
    """每天收盤買名單前 N 檔、隔天開盤全賣；隔天還在名單的，收盤再買回（同一天賣＋買＝當沖稅率）
    名單只用前一天晚上知道的資料；收漲停買不到；gate：強勢股最近 gwin 個晚上的平均隔夜報酬 > 門檻才做"""
    d, c, T = E["t"], E["c"], len(E["days"])
    ov = nxt(E) - 1 if ov is None else ov
    m = ~E["disp"] & (E["p_pct20"] >= P["pct"])
    if score is None:
        score = rank(E["p_on20"], m, d) + rank(E["p_dtr"], m, d)
    if seed is not None:                              # 隨機對照：同一個股池，每檔每季給一個隨機分數（換手率接近）
        u = np.random.default_rng(seed).random((len(E["codes"]), T // 60 + 2))
        score = u[E["j"], (d + 7 * E["j"]) // 60 % u.shape[1]]
    m = m & (extra if extra is not None else True)
    buyok = (c < E["lu"]) & np.isfinite(ov)
    h = ~E["disp"] & (E["p_pct20"] >= 0.8) & buyok
    hv = np.bincount(d[h], (nxt(E) - 1)[h], T) / np.maximum(np.bincount(d[h], minlength=T), 1)
    hv = pd.Series(np.where(np.bincount(d[h], minlength=T) > 0, hv, np.nan))
    gate = (hv.shift(1).rolling(P["gwin"]).mean() > P["gate"]).to_numpy() if P["gate"] is not None else np.ones(T, bool)
    s = np.where(m, score, -9.0)
    od = np.lexsort((-s, d))
    st = np.searchsorted(d[od], np.arange(T + 1))
    t0 = max(int(np.searchsorted(E["days"], start)), int(d.min()))
    N, buf, sell, buy = P["N"], P["buf"], (0.003 + costs.FEE * costs.DISC_SWING), costs.FEE * costs.DISC_SWING
    H, pnl, tr, cnt = {}, np.zeros(T), [], np.zeros(T)
    for t in range(t0, T):
        ix = od[st[t]:st[t + 1]]
        ix = ix[s[ix] > -9]
        new = []
        if gate[t]:
            keep = [i for k, i in enumerate(ix[:buf]) if int(E["j"][i]) in H and buyok[i]][:N]
            ks = set(keep)
            new = keep + [i for i in ix[:max(3 * N, buf)] if i not in ks and buyok[i]][:N - len(keep)]
        nj = {int(E["j"][i]): i for i in new}
        for j, i in H.items():                        # 今天開盤賣掉昨天買的；收盤又買回 → 這一對用當沖成本
            p = pair and j in nj
            r = ov[i] - (buy + sell - (CS - CD) * p) * mult - slip
            pnl[t] += r / N
            tr.append((i, t, r, p))
        H, cnt[t] = nj, len(new)
    out = {"pnl": pnl[t0:], "days": E["days"][t0:], "cnt": cnt[t0:], "tr": tr, "gate": gate[t0:], "open": H}
    return out


def summ(R, a=None, z=None):
    ds = R["days"]
    k = np.ones(len(ds), bool) if a is None else ds >= a
    if z:
        k = k & (ds <= z)
    x = R["pnl"][k]
    eq = np.cumsum(x)
    dd = (eq - np.maximum.accumulate(np.r_[0, eq])[1:]).min()
    dt = R["days"][0]
    tr = [q for q in R["tr"] if (a is None or R["_d"][q[1]] >= a) and (not z or R["_d"][q[1]] <= z)] if "_d" in R else R["tr"]
    r = np.array([q[2] for q in tr])
    yr = np.array([v[2:4] for v in ds[k]])
    return {"sharpe": x.mean() / x.std() * 245 ** .5, "ann": x.mean() * 24500, "dd": dd * 100, "avg": r.mean() * 100, "win": (r > 0).mean() * 100,
            "n": len(r), "pair": np.mean([q[3] for q in tr]), "use": R["cnt"][k].mean(), "yr": {str(y): int(round(x[yr == y].sum() * 100)) for y in np.unique(yr)}, "from": dt}


def show(nm, R, a=None, z=None):
    s = summ(R, a, z)
    print(f"{nm:26s} 夏普{s['sharpe']:+.2f} 年{s['ann']:+.0f}% DD{s['dd']:.0f}% 每筆{s['avg']:+.3f}% 勝{s['win']:.0f}% n{s['n']} 買回{s['pair']:.0%} 平均{s['use']:.1f}檔 {s['yr']}")


def base(which="is"):
    E = load(which) if which == "is" else load_all()
    segs = [(None, None)] if which == "is" else [(None, "2019-12-31"), ("2020-01-01", None)]
    for a, z in segs:
        print("==", a or "起", "~", z or "迄")
        for nm, kw in {"定案": {}, "不設溢價門檻": {"P": {**PARAMS, "gate": None}}, "不買回（純隔日沖）": {"pair": False}, "滑價 0": {"slip": 0}, "滑價 0.2%": {"slip": .002},
                       "成本加倍": {"mult": 2.0}, **{f"隨機 {i}": {"seed": i} for i in range(5)}}.items():
            R = night(E, **kw)
            R["_d"] = E["days"]
            show(nm, R, a, z)
        for k, vs in {"pct": (.8, .85, .9), "N": (5, 10, 20), "buf": (10, 20, 40), "gate": (.002, .0033, .0045), "gwin": (10, 20, 40)}.items():
            for v in vs:
                R = night(E, {**PARAMS, k: v})
                R["_d"] = E["days"]
                show(f"{k}={v}", R, a, z)


# ------------------------------------------------------------------ 規則 U：鎖漲停打開低接
LAST = 264                                            # 13:24 以後不進場


def bars_of(E):
    """碰到漲停的股票日 1 分 K，換成「相對當天參考價」：{事件列: (n,6) 分、開、高、低、收、量(張)}；收盤對不上 1.5% 的丟掉"""
    want = {}
    for i, (a, j) in enumerate(zip(E["d"], E["j"])):
        want.setdefault(str(a)[:7], []).append((i, f"{a}|{E['codes'][j]}"))
    out, bad = {}, 0
    for m, ks in want.items():
        f = D.parent / "intraday_1m" / f"{m}.json.gz"
        doc = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
        for i, k in ks:
            v = doc.get(k)
            if not v or not v[1]:
                continue
            b = np.array(v[1], float)
            q = 1 + b[:, 1:5] / 1e4
            if q[0, 0] <= 0:
                continue
            q = q * (E["o"][i] / q[0, 0])
            if b[-1, 0] >= 265 and abs(q[-1, 3] / E["c"][i] - 1) > 0.015:
                bad += 1
                continue
            out[i] = np.column_stack([b[:, 0], q, b[:, 5]])
    return out, bad


def unlock(b, lu, k=30, x=0.02, delay=1, last=LAST):
    """鎖住累積 ≥ k 分鐘後第一次跌到漲停 −x → 之後第 delay 根開盤買；回傳 (列, 進場價) 或 None"""
    lim = b[:, 2].max()
    if lim < lu - 1e-6:
        return None
    lk = b[:, 3] >= lim * (1 - 1e-4)
    cum = np.r_[0, np.cumsum(lk)[:-1]]
    ix = np.flatnonzero((cum >= k) & (b[:, 3] <= lim * (1 - x)) & (b[:, 0] <= last))
    if not len(ix) or ix[0] + delay >= len(b):
        return None
    i = ix[0] + delay
    e = b[i, 1]
    return None if e >= lim * (1 - 1e-4) else (i, e)


def u_trades(E, B, k=30, x=0.02, delay=1, stop=None, mult=1.0, slip=SLIP, keep=None, seed=None, top=10, exit_="open"):
    """逐筆：[事件列, 進場分鐘, 進場價, 淨報酬, 原因]；一天最多 top 檔、先觸發先買"""
    n1 = nxt(E)
    rng = np.random.default_rng(seed) if seed is not None else None
    rows = []
    for i, b in B.items():
        if E["disp"][i]:
            continue
        z = unlock(b, E["lu"][i], k, x, delay)
        if rng is not None:                           # 隨機對照：同樣第一次鎖住之後，隨機時間想買、等到買得到才成交
            lim = b[:, 2].max()
            f = np.flatnonzero(b[:, 3] >= lim * (1 - 1e-4))
            if lim < E["lu"][i] - 1e-6 or not len(f):
                continue
            w = np.flatnonzero((np.arange(len(b)) > f[0]) & (b[:, 0] <= LAST))
            if not len(w):
                continue
            ok = np.flatnonzero((np.arange(len(b)) >= rng.choice(w)) & (b[:, 0] <= LAST) & (b[:, 1] < lim * (1 - 1e-4)))
            z = (int(ok[0]), b[ok[0], 1]) if len(ok) else None
        if z is None:
            continue
        q, e = z
        c, r, why = E["c"][i], None, "隔天開盤"
        if stop:
            h = np.flatnonzero(b[q:, 3] <= e * (1 - stop))
            if len(h):
                p = min(e * (1 - stop), b[q + h[0], 1]) if h[0] else e * (1 - stop)
                r, why = p / e - 1 - CD * mult - slip, "停損"
        if r is None and keep is not None and not keep(E, i, e) and c > E["ld"][i]:
            r, why = c / e - 1 - CD * mult - slip, "收盤賣"
        if r is None:
            f = n1[i] if exit_ == "open" else E["nc"][i]
            r = c / e * f - 1 - CS * mult - slip
        if np.isfinite(r):
            rows.append((i, int(b[q, 0]), e, r, why))
    rows.sort(key=lambda v: (E["d"][v[0]], v[1], v[0]))
    if rng is not None:
        rows = [rows[a] for a in rng.permutation(len(rows))]
        rows.sort(key=lambda v: E["d"][v[0]])
    out, cnt = [], {}
    for v in rows:
        a = E["d"][v[0]]
        cnt[a] = cnt.get(a, 0) + 1
        if cnt[a] <= top:
            out.append(v)
    return out


def premium(gwin=20):
    """{日期: 最近 gwin 晚強勢股平均隔夜毛報酬}（當天早上開盤後就知道，收盤前可用）；全市場事件表太大不進 repo，沒有時讀存好的每日值"""
    f = D / "premium.json"
    if not (D / "ev_oos.npz").exists():
        return {k: np.nan if v is None else v for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
    A = load_all()
    d, T = A["t"], len(A["days"])
    ov = A["no"] - 1                                  # 只用開盤價；nxt() 開盤跌停時會用到當天收盤，盤中還不知道
    h = ~A["disp"] & (A["p_pct20"] >= 0.8) & (A["c"] < A["lu"]) & np.isfinite(ov)
    n = np.bincount(d[h], minlength=T)
    v = pd.Series(np.where(n > 0, np.bincount(d[h], ov[h], T) / np.maximum(n, 1), np.nan))
    P = {str(k): float(x) for k, x in zip(A["days"], v.shift(1).rolling(gwin).mean())}
    f.write_text(json.dumps({k: None if np.isnan(x) else round(x, 8) for k, x in P.items()}, separators=(",", ":")), encoding="utf-8")
    return P


if __name__ == "__main__":
    {"scan": scan, "base": base}[sys.argv[1]](*sys.argv[2:])
