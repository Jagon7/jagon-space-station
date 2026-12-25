#!/usr/bin/env python3
"""
當沖第二輪 B 組：台指期當沖 15 個想法（規則登記在 research_dt50b_ideas.py；研究用、只算不下單）。本機可跑
日線型 BT1～BT7：樣本內 0050 開盤→收盤（2010～2019，和台指期 09:00→13:30 相關 0.93）；樣本外 台指期 09:00→13:30（2020-03 起）
盤中型 BT8～BT15：台指期 1 分 K；樣本內 2020-03～2023-12、樣本外 2024 起
成本：台指期來回 3 點（bt/costs.py）；報酬＝損益 ÷ 進場時契約價值（不開槓桿）；訊號那一分鐘收盤判斷、下一分鐘開盤成交
用法：python scripts/research_dt50b_tx.py is｜oos 代號…
"""
from __future__ import annotations

import bisect
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime as TX  # noqa: E402
import research_dt50b_ideas as S  # noqa: E402
from bt import costs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "research" / "dt50" / "second"
PT = costs.TX_POINTS["TX"]
CUT_D, CUT_M = "2019-12-31", "2023-12-31"
DAILY = [k for k in S.ORDER if S.I.IDEAS[k].get("daily")]
INTRA = [k for k in S.ORDER if k.startswith("BT") and k not in DAILY]


def yh(sym):
    return [r for r in json.loads((ROOT / "data" / "research" / "yahoo" / f"{sym}.json").read_text(encoding="utf-8"))["d"] if r[1] and r[4]]


def us_chg(days, sym):
    """每個台股交易日開盤前、上一個台股交易日之後新收盤的美股漲跌"""
    j = yh(sym)
    ds, c = [r[0] for r in j], [r[4] for r in j]
    out = {}
    for p, d in zip(days, days[1:]):
        i, q = bisect.bisect_left(ds, d) - 1, bisect.bisect_left(ds, p) - 1
        out[d] = c[i] / c[q] - 1 if i > q > 0 else None
    return out


class Data:
    def __init__(self):
        self.day, self.night = TX.load_dir(ROOT / "data" / "futures" / "day"), TX.load_dir(ROOT / "data" / "futures" / "night")
        self.day = {d: b for d, b in self.day.items() if len(b) >= 250}
        self.last = TX.LAST_CLOSE
        z = [r for r in yh("0050.TW") if r[5] and r[2] > r[3]]
        self.etf = {}
        for a, b in zip(z, z[1:]):
            if abs(b[1] / a[4] - 1) < 0.08 and "2009-12-01" <= b[0] <= CUT_D:
                self.etf[b[0]] = (b[1], b[4], a[4])                       # 開、收、昨收
        tw = yh("_TWII")
        self.tw = [(r[0], r[4]) for r in tw]
        self.twd = [r[0] for r in tw]
        self.spx, self.vix = us_chg(self.twd, "_GSPC"), us_chg(self.twd, "_VIX")
        # 每天的開→收（訊號用）：0050 到 2019、台指期 09:00→13:30 之後
        self.oc = {d: v[1] / v[0] - 1 for d, v in self.etf.items()}
        self.gap = {d: v[0] / v[2] - 1 for d, v in self.etf.items()}
        ds = sorted(self.day)
        self.pc = {}
        for p, d in zip(ds, ds[1:]):
            b = self.day[d]
            self.pc[d] = self.last[p]
            if 15 in b:
                e = max(m for m in b if m <= 284)
                self.oc[d] = b[e][3] / b[15][0] - 1
                self.gap[d] = b[15][0] / self.last[p] - 1

    def sig_daily(self, k, d):
        """開盤前（或 09:00 開盤價）已知的資訊 → +1／−1／0"""
        i = bisect.bisect_left(self.twd, d)
        c = [x[1] for x in self.tw[max(0, i - 252):i]]                    # 到昨天為止的加權收盤
        g, u = self.gap.get(d), self.spx.get(d)
        if len(c) < 251 or g is None:
            return 0
        pd_ = self.twd[i - 1]
        if k == "BT1":
            return 0 if u is None else (-1 if u >= .015 else 1 if u <= -.015 else 0)
        if k == "BT2":
            return 0 if u is None or abs(u) > .003 or abs(g) < .005 else (-1 if g > 0 else 1)
        if k == "BT3":
            q = self.oc.get(pd_)
            return 0 if q is None or abs(q) < .01 else (1 if q > 0 else -1)
        if k == "BT4":
            return int(sum(x[:7] == d[:7] for x in self.twd[max(0, i - 3):i]) < 3)
        if k == "BT5":
            return int(c[-1] < c[-2] < c[-3] < c[-4] and g < 0)
        if k == "BT6":
            return -int(c[-1] >= max(c[-250:]) and g > 0)
        v = self.vix.get(d)
        return int(v is not None and v >= .15)

    def trade_daily(self, k, d, era, side=None):
        s = self.sig_daily(k, d) if side is None else side
        if not s:
            return []
        if era == "is":
            o, c, _ = self.etf[d]
            lv = self.tw[bisect.bisect_left(self.twd, d) - 1][1]
            return [(s, s * (c / o - 1), PT / lv, 15, 284)]
        return self.leg(d, s, 15, 285)

    def leg(self, d, s, i, z):
        """第 i 分鐘開盤進、第 z 分鐘開盤出（沒有那一分鐘就用之前最後一根收盤）→ [(方向, 毛報酬, 成本, 進, 出)]"""
        b = self.day[d]
        if i not in b:
            return []
        m = max(x for x in b if x <= z)
        x = b[z][0] if z in b else b[m][3]
        e = b[i][0]
        return [(s, s * (x / e - 1), PT / e, i, m)]

    def trade_intra(self, k, d, side=None):
        b, pc = self.day[d], self.pc.get(d)
        cl = lambda m: b[max(x for x in b if x <= m)][3]  # noqa: E731
        if pc is None or 0 not in b or 15 not in b:
            return []
        sgn = lambda x, th: 0 if abs(x) < th else (1 if x > 0 else -1)  # noqa: E731
        st = d in TX.SETTLE                                               # 月結算日近月 13:30 到期
        end = 299 if not st else 284
        if k == "BT8":
            s, i, z = sgn(cl(254) / pc - 1, .01), 255, end
        elif k == "BT9":
            s, i, z = sgn(cl(29) / pc - 1, .003), 270, end
        elif k == "BT11":
            s, i, z = -sgn(cl(224) / cl(164) - 1, .0025), 225, 285
        elif k == "BT12":
            s, i, z = -sgn(b[15][0] / b[0][0] - 1, .002), 15, 75
        elif k == "BT13":
            if st:
                return []
            s, i, z = -sgn(cl(285) / cl(274) - 1, .001), 286, 299
        elif k == "BT14":
            if S.date.fromisoformat(d).weekday() != 2:
                return []
            s, i, z = sgn(cl(194) / b[15][0] - 1, .003), 195, 279
        elif k == "BT15":
            n = self.night.get(self.prevd.get(d)) or {}
            if not n or max(n) < 820:
                return []
            s, i, z = -sgn(b[0][0] / n[max(n)][3] - 1, .002), 1, 45
        else:
            return self.noise(d, b, pc)
        s = s if side is None else side
        return self.leg(d, s, i, z) if s else []

    def noise(self, d, b, pc):
        ds = self.dl[max(0, self.dl.index(d) - 14):self.dl.index(d)]
        if len(ds) < 14:
            return []
        o, out, pos = b[0][0], [], None
        vw = TX.vwap_path(b, 285)
        for m in range(29, 270, 30):
            c = b[max(x for x in b if x <= m)][3]
            q = np.mean([abs(self.day[x][max(y for y in self.day[x] if y <= m)][3] / self.day[x][min(self.day[x])][0] - 1) for x in ds])
            up, dn = max(o, pc) * (1 + q), min(o, pc) * (1 - q)
            if pos and (c < max(up, vw[m]) if pos[0] > 0 else c > min(dn, vw[m])):
                out += self.leg(d, pos[0], pos[1], m + 1)
                pos = None
            if pos is None and (c > up or c < dn):
                pos = (1 if c > up else -1, m + 1)
        if pos:
            out += self.leg(d, pos[0], pos[1], 285)
        return out


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / len(x) ** .5)) if len(x) > 5 and x.std() > 0 else 0.0


def summ(days, tr, base, extra=0.0):
    """tr {日: [(方向, 毛, 成本, 進, 出)]}；base {日: 同時段多方毛報酬}（算超額：扣掉「這個時段平常就會漲跌多少」）"""
    p = np.array([sum(x[1] - x[2] - extra for x in tr.get(d, [])) for d in days])
    act = [d for d in days if tr.get(d)]
    r = [x[1] - x[2] - extra for d in act for x in tr[d]]
    if len(r) < 20:
        return {"n": len(r)}
    mu = np.mean([v for v in base.values()]) if base else 0.0
    ex = [np.mean([x[1] - x[0] * mu for x in tr[d]]) for d in act]
    c = np.cumsum(p)
    dd = c - np.maximum.accumulate(np.maximum(c, 0))
    run = best = 0
    for z in dd:
        run = run + 1 if z < 0 else 0
        best = max(best, run)
    h = len(act) // 2
    yr = {y: round(float(sum(v for d, v in zip(days, p) if d[:4] == y)) * 100, 1) for y in sorted({d[:4] for d in days})}
    return {"n": len(r), "days": len(act), "from": days[0], "to": days[-1], "gross": float(np.mean([x[1] for d in act for x in tr[d]])) * 100, "net": float(np.mean(r)) * 100, "win": float(np.mean(np.array(r) > 0)) * 100,
            "t_net": tstat([sum(x[1] - x[2] for x in tr[d]) for d in act]), "excess": float(np.mean(ex)) * 100, "t_ex": tstat(ex), "ex1": float(np.mean(ex[:h])) * 100, "ex2": float(np.mean(ex[h:])) * 100,
            "sharpe": float(p.mean() / p.std(ddof=1) * 245 ** .5), "mdd": float(dd.min()) * 100, "mddDays": best, "ann": float(p.mean()) * 24500, "yearly": yr}


def go(ks, era):
    D = Data()
    D.dl = sorted(D.day)
    D.prevd = dict(zip(D.dl[1:], D.dl))
    res, daily, trades = {}, {}, {}
    for k in ks:
        dly = k in DAILY
        if dly:
            days = [d for d in sorted(D.etf) if d >= "2010-01-01"] if era == "is" else [d for d in D.dl if d > CUT_D]
            tr = {d: D.trade_daily(k, d, era) for d in days}
            base = {d: x[0][1] for d in days if (x := D.trade_daily(k, d, era, 1))}
        else:
            days = [d for d in D.dl if (d <= CUT_M) == (era == "is")]
            tr = {d: D.trade_intra(k, d) for d in days}
            base = {d: x[0][1] for d in days if (x := D.trade_intra(k, d, 1))} if k != "BT10" else {}
        s = summ(days, tr, base)
        if "net" in s:
            s["net2x"] = summ(days, tr, base, float(np.mean([x[2] for v in tr.values() for x in v])))["net"]      # 成本加倍
        res[k], trades[k] = s, tr
        daily[k] = {d: round(sum(x[1] - x[2] for x in v), 7) for d, v in tr.items() if v}
        print(k, S.I.IDEAS[k]["name"], {a: round(b, 3) if isinstance(b, float) else b for a, b in s.items()}, flush=True)
    return res, daily, trades


if __name__ == "__main__":
    era, *a = sys.argv[1:]
    R, P, _ = go(a or DAILY + INTRA, era)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{era}_tx.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / f"{era}_tx_daily.json.gz").write_bytes(gzip.compress(json.dumps(P).encode(), 9, mtime=0))
