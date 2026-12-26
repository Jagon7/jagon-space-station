#!/usr/bin/env python3
"""
Qullamaggie 三種交易：每種 10 題專屬攻防＋實務攻防數字（BACKTEST_SOP 6.5）→ data/research/qulla/ask_<kind>.json；只算、不下單、不改規則
每列都是「單筆」口徑（不受資金格子影響）：樣本內／樣本外並列，t 用月份分群
用法：python scripts/research_qulla_ask.py bo｜ep｜ps
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_qulla as M  # noqa: E402
import research_qulla_lib as Q  # noqa: E402

G, sh, b = Q.G, Q.sh, Q.b
OUT: dict = {}


def put(q, k, v):
    OUT.setdefault(q, {})[k] = v
    a = v.get("all", v) if isinstance(v, dict) else v
    f = lambda x: None if not isinstance(x, (float, np.floating)) else round(float(x), 2)  # noqa: E731
    if isinstance(a, dict) and "avg" in a:
        print(f"{q}｜{k}：n{a['n']} 每筆 {f(a['avg'])} t {f(a['t'])} 勝 {f(a['win'])} 內 {f((v.get('IS') or {}).get('avg'))} 外 {f((v.get('OOS') or {}).get('avg'))}", flush=True)
    else:
        print(f"{q}｜{k}：{a}", flush=True)


class Set:
    """一組事件＋主規則出場，可以切組、換出場、延後進場"""

    def __init__(self, p, mode):
        self.p, self.mode = p, mode
        self.E = M.events(p, mode)
        self.P = Q.paths(self.E, p)
        self.t, self.j = self.E["t"], self.E["j"]
        self.tag = {"close": "收盤版", "min": "盤中版"}[mode]

    def cut(self, q, k, mask=None, P=None):
        put(q, f"{self.tag}・{k}", Q.split(self.E, P or self.P, self.p, M.CUT[self.mode], mask=None if mask is None else Q.b(mask)))

    def bins(self, q, nm, x, edges, fmt="{:.0%}"):
        for a, z in zip(edges[:-1], edges[1:]):
            with np.errstate(invalid="ignore"):
                self.cut(q, f"{nm} {fmt.format(a)}～{fmt.format(z)}", (x >= a) & (x < z))

    def at(self, X, lag=0):
        return X[self.t - lag, self.j]

    def other(self, q, k, ch):
        E = {**self.E, "day": [None] * len(self.t)} if ch.get("stop") is False else self.E       # 不停損：進場當天的停損也要拿掉
        self.cut(q, k, P=Q.paths(E, {**self.p, **ch}))

    def later(self, q, k, n, keep=True, opening=False, mask=None):
        """晚 n 天才進（收盤價；opening＝開盤價），停損價不變；keep：這段期間沒碰過停損才做"""
        s, A = self.p["side"], G["A"]
        E = {**self.E, "intraday": False}
        t2 = self.t + n
        ok = t2 < len(G["days"]) - 1
        t2 = np.minimum(t2, len(G["days"]) - 1)
        px = (Q._F["Oa"] if opening else A)[t2, self.j]
        lk = G["O" if opening else "C"][t2, self.j]
        with np.errstate(invalid="ignore"):
            ok &= np.isfinite(px) & ~G["BAD"][t2, self.j] & (lk < G["lu"][t2, self.j] if s > 0 else lk > G["ld"][t2, self.j]) & (s * (px / self.E["stop"] - 1) > 0)
            if keep:
                for i in range(1, n + 1 - int(opening)):
                    u = np.minimum(self.t + i, len(A) - 1)
                    ok &= (Q._F["La"][u, self.j] > self.E["stop"]) if s > 0 else (Q._F["Ha"][u, self.j] < self.E["stop"])
        if mask is not None:
            ok &= mask
        i = np.flatnonzero(ok)
        E = {"t": t2[i], "j": self.j[i], "px": px[i], "stop": self.E["stop"][i], "side": s, "min": np.full(len(i), -1 if opening else 999), "day": [None] * len(i), "intraday": False}
        P = Q.paths(E, self.p, slip=Q.SLIP if self.mode == "min" else 0)
        put(q, f"{self.tag}・{k}", Q.split(E, P, self.p, M.CUT[self.mode]))
        old = np.zeros(len(self.t), bool)
        old[i] = True
        self.cut(q, f"{k}（同一批照原規則）", old)


def common(S, q9="9 集中度"):
    """獲利集中、近 20 天被處置、逐年、類股、價位；十輪實務攻防要的流動性與停損跳空"""
    F, x = Q.feats(), np.array([h["ret"] for h in S.P])
    gate = np.array([F["light"][t] >= S.p["gate"] for t in S.t], bool)
    y = np.sort(x[gate])[::-1]
    n = len(y)
    if n > 10:
        put(q9, f"{S.tag}・賺錢集中度", {"筆數": n, "總和%": y.sum() * 100, "最好 1% 筆數貢獻%": y[:max(1, n // 100)].sum() * 100, "最好 5%": y[:max(1, n // 20)].sum() * 100,
                                         "拿掉最好 5% 每筆": y[max(1, n // 20):].mean() * 100, "拿掉最好 1 筆每筆": y[1:].mean() * 100, "最好一筆": y[0] * 100, "最差一筆": y[-1] * 100})
        cs = np.array(G["codes"])[S.j[gate]]
        u, c = np.unique(cs, return_counts=True)
        s = {k: x[gate][cs == k].sum() for k in u}
        top = sorted(s, key=s.get, reverse=True)[:5]
        put(q9, f"{S.tag}・貢獻最大的 5 檔", {k: [int(c[u == k][0]), round(float(s[k] * 100), 1)] for k in top})
        put(q9, f"{S.tag}・拿掉這 5 檔", {"每筆": float(x[gate][~np.isin(cs, top)].mean() * 100)})
    D = F["disp"]
    rec = np.array([D[max(0, t - 20):t, j].any() for t, j in zip(S.t, S.j)], bool)
    fut = np.array([D[t:t + 11, j].any() for t, j in zip(S.t, S.j)], bool)
    S.cut(q9, "近 20 天被處置過", rec)
    S.cut(q9, "近 20 天沒被處置", ~rec)
    S.cut(q9, "進場後 10 天內被處置（事後才知道）", fut)
    v = S.at(G["val20"], 1)
    S.bins(q9, "20 日均成交值（億）", v / 1e8, [0.5, 2, 5, 20, 9999], "{:g}")
    ind = Q.L.revenue()["ind"]
    im = np.array([ind.get(G["codes"][j], "?") for j in S.j])
    k, c = np.unique(im[gate], return_counts=True)
    for a in k[np.argsort(-c)][:5]:
        S.cut(q9, f"類股 {a}", im == a)
    yr = np.array([G["days"][t][:4] for t in S.t])
    put("10 逐年", f"{S.tag}・逐年（筆數、每筆%、勝率）", {z: [int((gate & (yr == z)).sum()), round(float(x[gate & (yr == z)].mean() * 100), 2), round(float((x[gate & (yr == z)] > 0).mean() * 100))]
                                             for z in np.unique(yr) if (gate & (yr == z)).sum() >= 3})
    why = np.array([h["why"] for h in S.P])
    k, c = np.unique(why[gate], return_counts=True)
    put("B 實務", f"{S.tag}・出場原因", {a: [int(z), round(float(x[gate][why[gate] == a].mean() * 100), 2)] for a, z in sorted(zip(k, c), key=lambda q: -q[1])[:12]})
    lose = np.array([h["r"] for h in S.P])
    put("B 實務", f"{S.tag}・停損執行", {"虧超過 1.5 倍預定風險的比例%": float((lose[gate] < -1.5).mean() * 100), "虧超過 3 倍%": float((lose[gate] < -3).mean() * 100),
                                   "預定停損寬度中位%": float(np.median(np.abs(S.E["px"] / S.E["stop"] - 1)[gate]) * 100), "平均風險倍數": float(np.clip(lose[gate], -20, 50).mean()),
                                   "賠的平均倍數": float(np.clip(lose[gate][lose[gate] < 0], -20, 0).mean()), "賺的平均倍數": float(np.clip(lose[gate][lose[gate] > 0], 0, 50).mean())})
    put("B 實務", f"{S.tag}・流動性", {"20日均成交值中位（億）": float(np.nanmedian(v[gate]) / 1e8), "最低十分位（億）": float(np.nanpercentile(v[gate], 10) / 1e8),
                                "本金1000萬單檔200萬占均量中位%": float(np.nanmedian(2e6 / v[gate]) * 100), "同，最差十分位%": float(np.nanpercentile(2e6 / v[gate], 90) * 100)})
    n1 = np.bincount(S.t[gate])
    put("B 實務", f"{S.tag}・同一天訊號", {"最多": int(n1.max()) if len(n1) else 0, "有訊號的天數": int((n1 > 0).sum()), "平均": float(n1[n1 > 0].mean()) if (n1 > 0).any() else 0})


def split_day(S, q):
    """進場之後：當天剩下的、隔天跳空、隔天盤中、2～5 天、6～20 天（毛報酬，做空已反號）"""
    A, Oa, T = G["AF"], Q._F["Oa"], len(G["days"])
    s = S.p["side"]
    ok = S.t < T - 21
    if ok.sum() < 5:
        return
    t, j, px = S.t[ok], S.j[ok], S.E["px"][ok]
    with np.errstate(invalid="ignore"):
        d = {"進場到當天收盤": A[t, j] / px - 1, "隔天跳空": Oa[t + 1, j] / A[t, j] - 1, "隔天開盤到收盤": A[t + 1, j] / Oa[t + 1, j] - 1, "第 2～5 天": A[t + 5, j] / A[t + 1, j] - 1, "第 6～20 天": A[t + 20, j] / A[t + 5, j] - 1}
    day = np.array([G["days"][x] for x in t])
    put(q, f"{S.tag}・賺賠落在哪一段（毛）", {k: [round(float(np.nanmean(v[day <= M.CUT[S.mode]]) * s * 100), 2), round(float(np.nanmean(v[day > M.CUT[S.mode]]) * s * 100), 2)] for k, v in d.items()})


def hold(S, q, ns=(1, 5, 10, 20, 60)):
    for n in ns:
        S.other(q, f"不停損、固定抱 {n} 天", {"stop": False, "part": 0, "ma": None, "maxd": n, "cover": "x"} if n > 1 or S.p["side"] < 0 else {"stop": False, "part": 0, "ma": None, "maxd": 2, "exit_at": "open"})


def modes(p):
    return [Set(p, "close"), Set(p, "min")]


def bo():
    F = Q.feats()
    B = Q.BO
    TW = G["TW"]
    # 1 橫盤到底有沒有用
    q = "1 橫盤有沒有用"
    for nm, ch in {"主版本": {}, "沒橫盤：前高在 4～9 天內": {"age": 4}, "都不看型態、均線": {"hl": False, "contr": False, "trend": False}}.items():
        for mode in ("close", "min"):
            S = Set({**B, **ch}, mode)
            S.cut(q, nm, S.at(F["age40"]) < 10 if "沒橫盤" in nm else None)
    ss = modes(B)
    for S in ss:
        S.bins(q, "橫盤天數", S.at(F["age40"]), [10, 15, 20, 30, 41], "{:g}")
        S.bins("2 越收斂越好嗎", "停損寬度 ÷ ADR", (S.E["px"] / S.E["stop"] - 1) / S.at(F["adr"]), [0, .33, .67, 1.01], "{:g}")
        S.bins("2 越收斂越好嗎", "起漲幅度", S.at(F["run40"]), [.3, .5, .8, 1.2, 99])
    for mode in ("close", "min"):
        S = Set({**B, "contr": False, "hl": False}, mode)
        S.cut("2 越收斂越好嗎", "波動反而變大的（條件反過來）", ~S.at(F["contr40"]))
        S.cut("2 越收斂越好嗎", "低點沒墊高的（條件反過來）", ~S.at(F["hl40"]))
    # 3 假突破
    S = ss[1]
    lv = S.at(F["top40_"])
    fail = S.at(G["A"]) <= lv
    put("3 假突破", "盤中版・收盤跌回上沿下的比例%", {"比例": float(fail.mean() * 100)})
    S.cut("3 假突破", "收盤跌回上沿下（假突破）", fail)
    S.cut("3 假突破", "收盤站上", ~fail)
    lk = S.at(G["C"]) >= S.at(G["lu"])
    S.cut("3 假突破", "收盤鎖漲停", lk)
    put("3 假突破", "盤中版・鎖漲停比例%", {"比例": float(lk.mean() * 100)})
    for S in ss:                                       # 4 突破量
        S.bins("4 突破要不要帶量", "當天量 ÷ 20 日均量（收盤才知道）", S.at(G["V"]) / S.at(F["v20p"]), [0, 1, 2, 4, 999], "{:g}")
        q = "5 要不要等確認"
        S.later(q, "隔天開盤才買", 1, opening=True)
        S.later(q, "隔天收盤才買", 1)
        S.later(q, "隔 2 天收盤才買", 2)
        S.later(q, "回測上沿再買（3 天內收盤回到上沿 ±2%）", 3, mask=np.abs(G["AF"][np.minimum(S.t + 3, len(G["days"]) - 1), S.j] / S.at(F["top40_"]) - 1) <= .02)
        q = "6 停損會不會太近"                          # 停損後 20 天內又漲回來
        st = np.array(["停損" in h["why"] and h["why"][0] in "停當" for h in S.P], bool)
        t2 = np.array([h["d"][-1] for h in S.P])
        T = len(G["days"])
        up = np.array([np.nanmax(G["AF"][a:min(a + 21, T), j]) / x - 1 if a < T - 5 else np.nan for a, j, x in zip(t2, S.j, S.E["px"])])
        put(q, f"{S.tag}・被停損的比例%", {"比例": float(st.mean() * 100), "停損後 20 天內收盤又高過買價 10% 的比例%": float((up[st] >= .1).mean() * 100)})
        E2 = M.restop(S.E, .10)
        put(q, f"{S.tag}・停損放寬到 −10%", Q.split(E2, Q.paths(E2, S.p), S.p, M.CUT[S.mode]))
        for w in (1.5, 2.0, 3.0):
            E2 = Q.daystop({**S.E, "stop": S.E["px"] / (1 + w * S.at(F["adr"]))})
            put(q, f"{S.tag}・停損改 {w:g} 倍 ADR", Q.split(E2, Q.paths(E2, S.p), S.p, M.CUT[S.mode]))
        hold(S, q)
    for mode in ("close", "min"):                      # 7 寬度限制把強的排掉？
        S = Set({**B, "width": None}, mode)
        w = (S.E["px"] / S.E["stop"] - 1) / S.at(F["adr"])
        S.bins("7 停損寬度上限排掉了誰", "寬度 ÷ ADR", w, [0, .5, 1, 1.5, 9], "{:g}")
    for S in ss:                                       # 8 先賣一半
        h5 = np.array([len(h["d"]) >= 5 for h in S.P])
        t5 = np.minimum(S.t + 4, len(G["days"]) - 1)
        g5 = G["AF"][t5, S.j] / S.E["px"] - 1
        f = np.where(S.t + 24 < len(G["days"]), G["AF"][np.minimum(S.t + 24, len(G["days"]) - 1), S.j] / G["AF"][t5, S.j] - 1, np.nan)
        for nm, m in (("第 5 天賺 > 10%", g5 > .1), ("第 5 天賺 0～10%", (g5 > 0) & (g5 <= .1)), ("第 5 天賠", g5 <= 0)):
            m = m & np.isfinite(f)
            put("8 第 5 天該不該先賣一半", f"{S.tag}・{nm}：之後 20 天再走", {"n": int(m.sum()), "平均%": float(f[m].mean() * 100) if m.any() else None, "中位%": float(np.median(f[m]) * 100) if m.any() else None})
        split_day(S, "8 第 5 天該不該先賣一半")
        common(S)
        # 10 紅綠燈
    for mode in ("close", "min"):
        S = Set({**B, "gate": 0}, mode)
        lt = F["light"][S.t]
        for i, c in enumerate("紅黃綠"):
            S.cut("10 紅綠燈是真的嗎", f"{c}燈", lt == i)
        x = G["OTC"] if "OTC" in G else Q.L.P.load()["OTC"][np.isin(Q.L.P.load()["days"], G["days"])]
        a, z = Q.L.P.ma1(x, 10), Q.L.P.ma1(x, 20)
        r = np.r_[False, (a < z)[:-1]]
        S.cut("10 紅綠燈是真的嗎", "櫃買 10 日線在 20 日線下", r[S.t])
        S.cut("10 紅綠燈是真的嗎", "櫃買 10 日線在 20 日線上", ~r[S.t])
        a, z = Q.L.P.ma1(TW, 60), TW
        r = np.r_[False, (z < a)[:-1]]
        S.cut("10 紅綠燈是真的嗎", "加權在 60 日線下", r[S.t])
        S.cut("10 紅綠燈是真的嗎", "加權在 60 日線上", ~r[S.t])


def ep():
    F, B = Q.feats(), Q.EP
    gap = G["O"] / G["REF"] - 1
    mg = np.nanmedian(np.where(F["U"], gap, np.nan), 1)
    for mode in ("close", "min"):
        S = Set({**B, "gap": .04}, mode)
        S.bins("1 跳越多越好嗎", "跳空", S.at(gap), [.04, .05, .06, .07, .11])
    ss = modes(B)
    for S in ss:
        split_day(S, "2 跳空後是續漲還是回吐")
    fade = Q.setup({**B, "rev": None}) & b(G["O"] < G["lu"])
    for nm, m in {"跳空 ≥5% 全部": fade, "＋營收年增 ≥25%": fade & b(F["yoy"] >= .25), "＋營收＋全天量 ≥3 倍（事後）": fade & b(F["yoy"] >= .25) & b(G["V"] >= 3 * F["v20p"])}.items():
        t, j = np.nonzero(m)
        k = np.array([G["days"][x] >= Q.START for x in t]) & (t < len(G["days"]) - 1)
        t, j = t[k], j[k]
        d = np.array([G["days"][x] for x in t])
        v = {"開盤到收盤": G["C"][t, j] / G["O"][t, j] - 1, "收盤到隔天開盤": F["Oa"][t + 1, j] / G["A"][t, j] - 1}
        put("2 跳空後是續漲還是回吐", nm, {"n": len(t)} | {f"{a}（2019 前, 2020 後）%": [round(float(np.nanmean(x[d < "2020"]) * 100), 2), round(float(np.nanmean(x[d >= "2020"]) * 100), 2)] for a, x in v.items()})
    for mode in ("close", "min"):                      # 3 量反過來
        S = Set({**B, "vol": 0, "pace": 0.0}, mode)
        S.bins("3 巨量真的最重要嗎", "全天量 ÷ 均量（收盤才知道）", S.at(G["V"]) / S.at(F["v20p"]), [0, 1, 2, 3, 5, 999], "{:g}")
        S = Set({**B, "rev": None}, mode)              # 4 營收
        y = S.at(F["yoy"])
        S.bins("4 財報夠硬有差嗎", "營收年增", y, [-1, 0, .25, .5, 1, 9])
        dom = np.array([int(G["days"][t][8:]) for t in S.t])
        S.cut("4 財報夠硬有差嗎", "每月 5～12 日（營收公布期）", (dom >= 5) & (dom <= 12))
        S.cut("4 財報夠硬有差嗎", "其他日子", ~((dom >= 5) & (dom <= 12)))
        Y = F["yoy"]
        S.cut("4 財報夠硬有差嗎", "營收比 20 天前那期加速", Y[S.t, S.j] > Y[S.t - 21, S.j])
    for S in ss:
        S.bins("5 之前沒漲過比較好嗎", "前半年漲幅", S.at(F["r120"]), [-1, 0, .2, .5, 1, 99])
        q = "6 要不要等"
        S.later(q, "隔天開盤才買", 1, opening=True)
        S.later(q, "隔天收盤才買", 1)
        S.later(q, "第 5 天收盤還沒破跳空日低點才買", 5)
        hold(S, "7 真的會漲好幾個月嗎", (1, 5, 20, 60, 120))
    S = ss[1]
    lk = S.at(G["C"]) >= S.at(G["lu"])
    S.cut("8 買得到的是不是比較差", "當天收盤鎖漲停", lk)
    S.cut("8 買得到的是不是比較差", "沒鎖住", ~lk)
    put("8 買得到的是不是比較差", "盤中版・鎖漲停比例%", {"比例": float(lk.mean() * 100)})
    S = Set({**Q.LIT["ep"], "rev": None, "eps": None}, "min")
    S.cut("8 買得到的是不是比較差", "開盤就漲停、打開後買到（原文 10% 跳空，不看財報）")
    for S in ss:
        x = S.at(gap) - mg[S.t]
        S.cut("9 是個股消息還是大盤一起跳", "扣掉全市場中位跳空後 ≥ 5%", x >= .05)
        S.cut("9 是個股消息還是大盤一起跳", "大盤也一起跳（中位 ≥ 1%）", mg[S.t] >= .01)
        S.cut("9 是個股消息還是大盤一起跳", "大盤沒跳（中位 < 0.3%）", mg[S.t] < .003)
        common(S, "9b 集中度")
        lt = F["light"][S.t]
        for i, c in enumerate("紅黃綠"):
            S.cut("9c 紅綠燈", f"{c}燈", lt == i)
    for mode in ("close",):                            # 10 反過來：同樣條件但收黑（跳空後走弱）放空當沖的反面 → 只看報酬
        m = fade & b(F["yoy"] >= .25) & b(G["C"] < G["O"])
        t, j = np.nonzero(m)
        k = np.array([G["days"][x] >= Q.START for x in t]) & (t < len(G["days"]) - 1)
        put("10b 反面", "跳空 ≥5%＋營收好但收黑的比例%", {"比例": float(k.sum() / max(1, (fade & b(F["yoy"] >= .25))[Q.bisect.bisect_left(G["days"], Q.START):].sum()) * 100)})


def rs5(x):
    return Q.rs(sh(np.asarray(x, float)), 5, "max", 1)


def ps():
    F, B = Q.feats(), Q.PS
    ss = modes(B)
    q = "1 反過來做多呢"
    for S in ss:
        T = len(G["days"])
        for n in (1, 5, 10, 20):
            ok = S.t < T - n
            x = np.where(ok, G["AF"][np.minimum(S.t + n, T - 1), S.j] / S.E["px"] - 1, np.nan)
            d = np.array([G["days"][t] for t in S.t])
            c = M.CUT[S.mode]
            put(q, f"{S.tag}・同一時間買進、{n} 天後收盤賣（扣成本）", Q_stat(x - Q.CS - (Q.SLIP if S.mode == 'min' else 0), d, c))
        split_day(S, "2 虧在白天還是晚上")
        S.other("2 虧在白天還是晚上", "當天收盤就補", {"cover": "day"})
        S.bins("3 漲越兇越好空嗎", "最近 5 天內最大的 15 天漲幅", S.at(rs5(np.where(np.isfinite(F["para"]), F["para"], np.nan))), [0, .5, .6, .8, 1.2, 99])
        S.bins("3 漲越兇越好空嗎", "最近 5 天內最長連漲天數", S.at(rs5(F["cons"])), [0, 4, 5, 6, 8, 99], "{:g}")
        q4 = "4 要不要等更弱"
        S.later(q4, "隔天開盤才空", 1, opening=True)
        S.later(q4, "隔天收盤才空", 1)
        S.later(q4, "3 天後還沒過高才空", 3)
        w = G["AF"][np.minimum(S.t + 3, T - 1), S.j] < Q.ma(10)[np.minimum(S.t + 3, T - 1), S.j]
        S.later(q4, "3 天內跌破 10 日線才空", 3, mask=w)
        q5 = "5 真的會跌回均線嗎"
        for n, m in ((10, Q.ma(10)), (20, Q.ma(20))):
            for h in (5, 10, 20):
                ok = S.t < T - h
                hit = np.zeros(len(S.t), bool)
                win = np.zeros(len(S.t), bool)
                for i in range(1, h + 1):
                    u = np.minimum(S.t + i, T - 1)
                    f = (F["La"][u, S.j] <= m[u - 1, S.j]) & ~hit
                    win |= f & (np.minimum(F["Oa"][u, S.j], m[u - 1, S.j]) < S.E["px"])
                    hit |= f
                put(q5, f"{S.tag}・{h} 天內碰到 {n} 日線", {"比例%": float(hit[ok].mean() * 100), "碰到時空單有賺的比例%": float(win[ok].mean() * 100)})
        lk = b(G["C"] >= G["lu"])
        k5 = np.array([lk[max(0, t - 5):t, j].sum() for t, j in zip(S.t, S.j)])
        S.bins("6 鎖過漲停的能不能空", "前 5 天鎖漲停次數", k5, [0, 1, 2, 3, 9], "{:g}")
        q7 = "7 停損放最高點夠嗎"
        why = np.array([h["why"] for h in S.P])
        st = np.array(["停損" in w for w in why])
        r = np.array([h["r"] for h in S.P])
        put(q7, f"{S.tag}・停損", {"停損比例%": float(st.mean() * 100), "跳空或漲停鎖住、虧超過 1.5 倍%": float((r[st] < -1.5).mean() * 100), "停損筆平均倍數": float(np.clip(r[st], -20, 9).mean())})
        for w in (.05, .10, .20):
            E2 = Q.daystop({**S.E, "stop": S.E["stop"] * (1 + w)})
            put(q7, f"{S.tag}・停損再高 {w:.0%}", Q.split(E2, Q.paths(E2, S.p), S.p, M.CUT[S.mode]))
        hold(S, q7, (5, 10, 20))
        ref = S.at(G["REF"]) * S.at(G["K"])
        S.cut("8 新規定只准平盤上空", "進場價在平盤上", S.E["px"] >= ref)
        S.cut("8 新規定只准平盤上空", "進場價在平盤下", S.E["px"] < ref)
        common(S)
        lt = F["light"][S.t]
        for i, c in enumerate("紅黃綠"):
            S.cut("9c 紅綠燈", f"{c}燈", lt == i)
    S = Set({**B, "short": False}, "close")
    S.cut("8b 有券沒券", "前一天沒有融券餘額（多半空不到）", ~S.at(F["short"]))
    S.cut("8b 有券沒券", "處置中", S.at(F["disp"]))


def Q_stat(x, d, c):
    out = {}
    for nm, m in (("all", np.isfinite(x)), ("IS", np.isfinite(x) & (d <= c)), ("OOS", np.isfinite(x) & (d > c))):
        out[nm] = Q.stat(x[m], np.zeros(m.sum()), np.ones(m.sum()), np.array([z[:7] for z in d[m]]))
    return out


if __name__ == "__main__":
    a = time.time()
    Q.L.load()
    kd = sys.argv[1]
    F = Q.feats()
    m = np.zeros(G["C"].shape, bool)
    for nm, p in M.WIDE.items():
        if nm in M.FETCH and nm[:2] == kd:
            m |= Q.need_mask(p)
    print(Q.load_bars(m))
    {"bo": bo, "ep": ep, "ps": ps}[kd]()
    M.dump(f"ask_{kd}", OUT)
    print("秒", round(time.time() - a))
