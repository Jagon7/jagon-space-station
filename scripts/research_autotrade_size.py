#!/usr/bin/env python3
"""
自動下單六個策略：策略內「大小注」和「等額」比較（2026-12-29 使用者：可以按照預估 edge/risk 做大小注）
先跑 research_dtentry.py cache、sim（約 1 分鐘）；股性黑K 用 research_blackk3 的偏黑分數名單（新名次 1～10）
每策略每天 1 份本金（實際 500 萬）；權重只用進場前知道的東西，同一天加總一樣大才比；切點看樣本內（2023 以前），結論看樣本外（2024 起）
用法：python3 scripts/research_autotrade_size.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dtentry as R  # noqa: E402

BK3 = Path("/mnt/project-files/research/blackk3/scores.csv.gz")
NAME = {"L": "漲停隔日黑K", "H": "隔夜強日內弱", "G": "85g 開高走低", "A": "股性黑K", "X": "早盤力竭反轉", "W": "空族群弱勢"}
WIN = {"樣本內": R.IS, "樣本外": R.OOS}
CAP = 5e6          # 只用來算佔成交值，和線上設定無關


def conc(q):
    """漲停當天的集中分（和 limitup_lock.py 同一套）：前 5 大 ≥ 90%、主要買超 ≤ 5 家、週轉 < 5%、成交 < 10 億"""
    days = sorted(R._W["days"])
    pv = dict(zip(days[1:], days[:-1]))
    sh = json.loads((R.ROOT / "data/strategy/shares.json").read_text(encoding="utf-8"))["shares"]
    B = {}
    for f in sorted((R.ROOT / "data/research/limitup_brokers").glob("*.json")):
        B.update({k: sorted((x[4] for x in v.get("b", []) if x[4] > 0), reverse=True) for k, v in json.loads(f.read_text(encoding="utf-8")).items() if not v.get("none")})
    out = []
    for o in q[["d", "c", "REF", "成交值"]].itertuples(index=False):
        b = B.get(f"{pv.get(o.d)}|{o.c}")
        if not b:
            out.append(np.nan)
            continue
        val = o[3]
        lots = val * 1e8 / o.REF / 1000
        out.append((sum(b[:5]) / sum(b) >= .9) + (sum(x >= max(lots * .01, 20) for x in b) <= 5) + bool(sh.get(o.c) and lots * 1000 / sh[o.c] < .05) + (val < 10))
    return out


def trades():
    SC, CO = R.scores()
    out = {}
    for k in NAME:
        q = R.load(k).merge(SC, on=["d", "c"], how="left")
        col = {"L": "m1", "H": "m1", "G": "m5", "A": "m5", "X": "ex45", "W": "m20"}[k]
        q["r"], q["e"], q["s"] = q[col] - R.COST, q["e_" + col], q.s1
        q["t"] = q["t_" + col]
        if k == "H":
            q = q[q.s1 >= CO["s1_切點"][30]]
        if k == "G":
            q = q[q.s1 >= CO["s1_切點"][50]].sort_values(["d", "s1"], ascending=[True, False]).groupby("d").head(7)
        if k == "A":
            b = pd.read_csv(BK3, dtype={"代號": str}, encoding="utf-8-sig")       # 完整名單（dtentry 的股池少很多檔），淨報酬直接用；波動、停損距離只有部分有
            b = b[(b["新名次"] <= 10) & b["淨報酬"].notna()].rename(columns={"交易日": "d", "代號": "c", "偏黑分數": "sb", "淨報酬": "r2"})
            q = b[["d", "c", "sb", "r2"]].merge(q, on=["d", "c"], how="left")
            q["s"], q["r"] = q.sb, q.r2
        if k == "L":
            q["conc"] = conc(q)
        q = q[q.r.notna()].copy()
        q["risk"] = ((1 + R.STOP) / (1 + q.e) - 1).clip(lower=.01)     # 進場到停損還有多少 %
        q["risk"] = q.risk.fillna(q.risk.median())
        out[k] = q.reset_index(drop=True)
    return out


def weights(k, q):
    """{做法: 每筆原始權重}；之後同一天除以總和"""
    rk = q.groupby("d").s.rank(pct=True).fillna(.5)
    vol = q["波動"].astype(float).clip(lower=.01)
    vol = vol.fillna(vol.median())
    W = {"等額": pd.Series(1.0, q.index), "停損近的放大（每檔碰停損賠一樣多）": 1 / q.risk, "波動小的放大": 1 / vol, "停損遠的放大": q.risk, "波動大的放大": vol,
         "分數高的放大（最高：最低約 3:1）": .5 + rk, "分數 ÷ 停損距離": (.5 + rk) / q.risk, "分數 ÷ 波動": (.5 + rk) / vol, "開高多的放大": (.5 + q.groupby("d").e.rank(pct=True))}
    if k == "L":
        W["集中分高的放大"] = 1 + q.conc.fillna(q.conc.median())
        W["A／B／C 級 3：2：1"] = pd.Series(np.select([(q.conc >= 3) & (q["今開跳空"] < .04), (q.conc >= 3) | ((q.conc >= 2) & (q["今開跳空"] < .04))], [3., 2.], 1.), q.index)
    return W


def curve(q, w, lo, hi, alloc="full", slots=5):
    """每日損益 ÷ 策略額度。full＝當天全部檔數分完 1 份；slot＝每檔最多 1/slots"""
    g = (q.d >= lo) & (q.d <= hi)
    q, w = q[g], w[g]
    f = w / w.groupby(q.d).transform("sum")
    if alloc == "slot":
        n = q.groupby("d").d.transform("size")
        f = f * np.minimum(1, n / slots)
    days = [d for d in R._W["days"] if max(lo, q.d.min()) <= d <= hi]
    p = (f * q.r).groupby(q.d).sum().reindex(days, fill_value=0.0)
    return p, f


def stat(p, f=None, r=None):
    e = np.r_[0, p.cumsum()]
    o = {"sh": p.mean() / p.std(ddof=1) * 245 ** .5, "dd": (e - np.maximum.accumulate(e)).min() * 100, "ann": p.mean() * 24500, "worst": p.min() * 100}
    if f is not None:
        o |= {"n": len(f), "avg": (f * r.reindex(f.index)).sum() / f.sum() * 100, "use": f.sum() / len(p) * 100}
    return o


def final(k, q, lo, hi, extra=0., score=True):
    """線上的分法（autotrade_sim.Engine._alloc，沒算整張的尾數）：等額、股性黑K 照分數；單檔最多半份（力竭 1/3）、不超過前一天成交值 1%"""
    q = q[(q.d >= lo) & (q.d <= hi)]
    w = .5 + q.groupby("d").s.rank(pct=True) if k == "A" and score else pd.Series(1., q.index)
    if k == "X":
        q = q.sort_values(["d", "t"])
        f = pd.Series(np.where(q.groupby("d").cumcount() < 3, 1 / 3, 0), q.index)
    else:
        f = (w / w.groupby(q.d).transform("sum")).clip(upper=.5)
    f = np.minimum(f, (q["成交值"].astype(float) * 1e6 / CAP).fillna(9))
    days = [d for d in R._W["days"] if lo <= d <= hi]
    g = lambda x: x.groupby(q.d).sum().reindex(days, fill_value=0.0)  # noqa: E731
    return g(f * (q.r - extra)), g(f), g((f > 0).astype(int))


def main():
    T = trades()
    out = {}
    for k, q in T.items():
        n = q.groupby("d").size()
        big = CAP / q.groupby("d").d.transform("size") / (q["成交值"].astype(float) * 1e8) * 100
        print(f"\n===== {NAME[k]}　{len(q)} 筆、{len(n)} 天有單；每天檔數 中位 {n.median():.0f}、90% {n.quantile(.9):.0f}、最多 {n.max()}；每天 1～2 檔的日子 {(n <= 2).mean() * 100:.0f}%；"
              f"滿額分完時單檔佔前一天成交值 中位 {big.median():.2f}%、95% {big.quantile(.95):.2f}%、最大 {big.max():.1f}%")
        out[NAME[k]] = {}
        for lab, w in weights(k, q).items():
            row = []
            for wn, (lo, hi) in WIN.items():
                p, f = curve(q, w, lo, hi)
                s = stat(p, f, q.r)
                row.append(s)
            b = out[NAME[k]].setdefault(lab, dict(zip(WIN, row)))
            print(f"  {lab:<24s}" + "｜".join(f"{wn} 夏普 {s['sh']:.2f} 每筆 {s['avg']:+.2f}% DD {s['dd']:.1f}% 最差日 {s['worst']:.1f}%" for wn, s in b.items()))
        for sl in (1, 2, 3, 4, 5, 7, 10):
            print(f"  等額・每檔最多 1/{sl:<2d}　　　", "｜".join(f"{wn} 夏普 {s['sh']:.2f} DD {s['dd']:.1f}% 年 {s['ann']:.0f}% 用 {s['use']:.0f}%" for wn, s in ((wn, stat(*(lambda z: (z[0], z[1], q.r))(curve(q, pd.Series(1.0, q.index), lo, hi, 'slot', sl)))) for wn, (lo, hi) in WIN.items())))
    a = T["A"]
    for wn, (lo, hi) in {"2022～2023": ("2022-01-01", R.IS[1]), "2024 起": R.OOS}.items():
        g = final("A", a, lo, hi)[0] - final("A", a, lo, hi, score=False)[0]
        print(f"\n股性黑K 照分數 − 等額 {wn}：t {g.mean() / g.std() * len(g) ** .5:.2f}、每年 {g.mean() * 24500:+.1f}%")
        for extra in (0, .001):
            Z = {k: final(k, q, lo, hi, extra) for k, q in T.items()}
            p, u, n = (sum(z[i] for z in Z.values()) for i in range(3))
            s = stat(p / 6)
            print(f"六策略合計（多付滑價 {extra * 100:.1f}%）：夏普 {s['sh']:.2f}、年 {s['ann']:.1f}%、DD {s['dd']:.1f}%、最差日 {s['worst']:.2f}%、每筆 {p.sum() / u.sum() * 100:+.2f}%、額度平均用 {u.mean() / 6 * 100:.0f}%（90% 的日子 ≤ {u.quantile(.9) / 6 * 100:.0f}%）、每天 {n.mean():.1f} 筆")
            for k, z in Z.items():
                s = stat(z[0])
                print(f"    {NAME[k]:<8s} 夏普 {s['sh']:.2f}、每筆 {z[0].sum() / z[1].sum() * 100:+.2f}%、DD {s['dd']:.1f}%、最差日 {s['worst']:.1f}%、額度平均用 {z[1].mean() * 100:.0f}%")


if __name__ == "__main__":
    main()
