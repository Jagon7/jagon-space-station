#!/usr/bin/env python3
"""
波段第二輪（swing51）：60 個新想法的規則與經濟意涵。2026-12-26 寫死、commit 之後才第一次看任何結果。
和第一輪不同的地方：資料改用第一輪沒用過的（借券賣出餘額、融券強制回補日、鉅額交易、資產負債表、現金流量表、股價淨值比、海外同業股價、匯率、商品），
另加「一多一空」與「擇時」兩類；純價量的只留第一輪沒測過的現象
共同規定（避免偷偷調參數）：
  股池、買賣時點、成本同第一輪（research_swing50_lib）：20 日均成交 ≥ 5,000 萬、收盤 ≥ 10 元；連續型指標取股池前 10%，條件組合型才用前 20～30%；方向事先寫定
  放空：前一天融券餘額 > 0（代表平常借得到券）、20 日均成交 ≥ 2 億；持有期內會遇到融券最後回補日的不做；另外每年扣 3% 借券費
函式回傳 Sig（做多或放空）、LS（一多一空，兩邊各一份）、TS（0050 擇時，每天的部位）
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass

import numpy as np
import pandas as pd

import research_swing50_ideas as X
import research_swing50_lib as L
import research_swing50_rebuild as B
from research_swing50_ideas import I, memo
from research_swing50_lib import G, Sig, div, only_days, pct, ret, rs, sh, z

SW = L.D / "swing51"
ALL: list = []
BORROW = 0.03


@dataclass
class LS:
    long: Sig
    short: Sig


@dataclass
class TS:
    pos: np.ndarray            # t 收盤後決定、t+1 起的部位（0050 的倍數）
    alt: np.ndarray | None = None   # 沒放在 0050 的錢放這個（每日報酬）；None＝現金
    lev: np.ndarray | None = None   # 槓桿 ETF 的部位


def idea(id_, name, group, idea_, econ, rule, start="2013-07-01"):
    def deco(fn):
        ALL.append(I(id_, name, group, idea_, econ, rule, fn, start))
        return fn
    return deco


# ------------------------------------------------------------------ 新資料
def T():
    return len(G["days"])


@memo
def sbl():
    """借券賣出與融券（張）：sq 融券餘額、ss 借券賣出、sb 借券賣出餘額。當天晚上公布 → 訊號 lag=1；2013 年以前上櫃沒有＝NaN"""
    M = {k: np.full(G["C"].shape, np.nan) for k in ("sq", "ss", "sb")}
    files = sorted(SW.glob("sbl_*.json.gz")) + sorted((L.D / "lu_short").glob("sbl_*.json.gz"))
    otc = X_otc()
    for f in files:
        for d, v in L._gz(f).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            for k in M:
                M[k][t] = np.where(otc & (d < "2013"), np.nan, 0.0)
            for c, x in v.items():
                j = G["ci"].get(c)
                if j is not None:
                    M["sq"][t, j], M["ss"][t, j], M["sb"][t, j] = x[1], x[2], x[3]
    return M


@memo
def X_otc():
    import json
    f = sorted((L.P.DATA / "daily").glob("20*.json"))[-1]
    q = json.loads(f.read_text(encoding="utf-8"))["q"]
    return np.array([(q.get(c) or [0, 0])[1] == 1 for c in G["codes"]])


@memo
def dtc(k="sb"):
    """空單要幾天的成交量才補得完：餘額 ÷ 20 日均量"""
    return div(sbl()[k], G["v20"] / 1000)


@memo
def term():
    """融券最後回補日：[(日索引, 股, 停券迄日索引, 原因)]"""
    out = []
    for mk, c, a, z_, why in L._gz(SW / "term.json.gz"):
        j = G["ci"].get(c)
        t = bisect.bisect_left(G["days"], a)
        if j is not None and 0 < t < T():
            out.append((t, j, min(bisect.bisect_left(G["days"], z_ or a), T()), why))
    return out


@memo
def cover_ahead(H):
    """接下來 H 天內有融券最後回補日（股東會和除息都算；日期公司會提前公告）"""
    M = np.zeros(G["C"].shape, bool)
    for t, j, _, _ in term():
        M[max(0, t - H - 1):t + 1, j] = True
    return M


def shortable(H):
    return (sh(sbl()["sq"]) > 0) & (G["val20"] >= 2e8) & ~cover_ahead(H)


@memo
def pbx():
    """每月底的 [PB、殖利率]，下個月第一個交易日起用"""
    out = [np.full(G["C"].shape, np.nan) for _ in range(2)]
    ms = L.month_starts()
    for d, v in L._gz(SW / "pb.json.gz").items():
        t = G["di"].get(d)
        k = next((m for m in ms if t is not None and m > t), None)
        if k is None:
            continue
        for c, x in v.items():
            j = G["ci"].get(c)
            if j is not None and x[2] > 0:
                out[0][k, j], out[1][k, j] = x[2], x[1]
    return tuple(pd.DataFrame(q).ffill(limit=30).to_numpy() for q in out)


@memo
def bs():
    """資產負債、單季現金流 [季, 股]，季的順序和 income() 一致"""
    raw, qs = L._gz(SW / "bs.json.gz"), L.income()["qs"]
    out = {k: np.full((len(qs), len(G["codes"])), np.nan) for k in ("ca", "ta", "cl", "tl", "cap", "eq", "te", "bv", "ocf", "icf", "fcf")}
    for i, q in enumerate(qs):
        for c, v in (raw.get(q) or {}).items():
            j = G["ci"].get(c)
            if j is not None:
                for k, x in v.items():
                    if x is not None:
                        out[k][i, j] = x
    eq = out["eq"]
    out["eq"] = np.where(np.isfinite(eq), eq, out["te"])
    for k in ("ocf", "icf", "fcf"):                          # 年初累計 → 單季
        y = out[k].copy()
        for i, q in enumerate(qs):
            if q[-1] != "1":
                y[i] = out[k][i] - out[k][i - 1] if i and qs[i - 1] == f"{q[:4]}Q{int(q[-1]) - 1}" else np.nan
        out[k] = y
    return out


def s4(x):
    return pd.DataFrame(x).rolling(4, min_periods=4).sum().to_numpy()


def lag(x, n):
    y = np.full(x.shape, np.nan)
    y[n:] = x[:-n]
    return y


def F():
    """常用財報：近四季"""
    q, i = bs(), L.income()
    f = {"ta": q["ta"], "eq": q["eq"], "ocf4": s4(q["ocf"]), "icf4": s4(q["icf"]), "ni4": s4(i["ni"]), "gp4": s4(i["gp"]), "op4": s4(i["op"]), "rev4": s4(i["rev"]), "lev": div(q["tl"], q["ta"])}
    f["roe"] = div(f["ni4"], np.where(q["eq"] > 0, q["eq"], np.nan))
    f["ta1"] = (q["ta"] + lag(q["ta"], 4)) / 2
    return f


def qs_(x):
    """季指標 → 只在財報截止日後第一個交易日有值"""
    return X._qsig(x)


def qf(x):
    """季指標 → 沿用到下一次"""
    return pd.DataFrame(X._qsig(x)).ffill(limit=90).to_numpy()


QH = 62           # 季頻：抱到下一次財報
MH = 23           # 月頻：每月第一個交易日看一次，持續符合就續抱


def ms():
    return only_days(L.month_starts())


@memo
def yh(sym, how="ret"):
    """海外價格對齊到台股第 t 天收盤前已經知道的最後一個收盤（日期 < t）；回傳價位"""
    d = L._gz(SW / "yh.json.gz").get(sym) or []
    ds, px = [r[0] for r in d], [r[3] for r in d]
    out = np.full(T(), np.nan)
    for t, x in enumerate(G["days"]):
        k = bisect.bisect_left(ds, x) - 1
        if k >= 0 and k > 0:
            out[t] = px[k]
    return out


def mr(sym, n):
    """海外 n 天報酬（只用當天收盤前已知）"""
    p = yh(sym)
    y = np.full(T(), np.nan)
    y[n:] = p[n:] / p[:-n] - 1
    return y


PROXY = {"半導體": "SOXX", "航運": "DAC", "鋼鐵": "SLX", "塑膠": "XLB", "化學": "XLB", "油電": "XLE", "生技": "XBI", "紡織": "NKE", "汽車": "TM", "電腦及週邊": "DELL", "光電": "GLW",
         "通信網路": "CSCO", "電子零組件": "AAPL", "電機機械": "XLI", "金融": "XLF", "建材營造": "ITB", "貿易百貨": "XRT", "食品": "XLP", "其他電子": "AAPL", "電器電纜": "HG=F"}
MEM = {"2408", "2344", "2337", "3006", "8299", "3260", "2451", "5289", "4967", "8271"}


@memo
def proxy():
    ind = L.revenue()["ind"]
    return ["MU" if c in MEM else next((v for k, v in PROXY.items() if k in ind.get(c, "")), None) for c in G["codes"]]


def pmat(n):
    """每檔股票對應的海外同業 n 天報酬 − SPY"""
    syms = sorted({p for p in proxy() if p})
    R = {s: mr(s, n) - mr("SPY", n) for s in syms}
    M = np.full(G["C"].shape, np.nan)
    for j, p in enumerate(proxy()):
        if p:
            M[:, j] = R[p]
    return M


def mbeta(sym, n=250):
    """個股日超額報酬對海外報酬（前一晚）的 beta"""
    m = mr(sym, 1)
    m = np.where(np.isfinite(m), m, 0)[:, None] * np.ones((1, G["C"].shape[1]))
    y = X.excess()
    m = np.where(np.isfinite(y), m, np.nan)
    c = rs(y * m, n, "mean") - rs(y, n, "mean") * rs(m, n, "mean")
    v = rs(m * m, n, "mean") - rs(m, n, "mean") ** 2
    return div(c, v)


@memo
def indmom(n):
    """產業（股池內 ≥ 8 檔）n 天平均漲幅 → 每檔所屬產業的值、產業排名"""
    ind = L.revenue()["ind"]
    im = np.array([ind.get(c, "") for c in G["codes"]])
    r = np.where(G["U"], ret(n), np.nan)
    M, R = np.full(G["C"].shape, np.nan), {}
    for g in sorted(set(im) - {""}):
        k = im == g
        cnt = np.isfinite(r[:, k]).sum(1)
        with np.errstate(all="ignore"):
            R[g] = np.where(cnt >= 8, np.nansum(r[:, k], 1) / np.maximum(cnt, 1), np.nan)
    df = pd.DataFrame(R)
    rk = df.rank(axis=1, ascending=False).to_numpy()
    K = np.full(G["C"].shape, np.nan)
    for i, g in enumerate(df.columns):
        K[:, im == g] = rk[:, [i]]
        M[:, im == g] = df[g].to_numpy()[:, None]
    return M, K


@memo
def exgap():
    """除權息率（從參考價反推）"""
    y = 1 - div(G["REF"], sh(L.ff(G["C"])))
    return np.where((y > .001) & (y < .4), y, np.nan)


@memo
def qf_eps():
    return qf(s4(L.income()["eps"]))


def big():
    return G["val20"] >= 2e8


# ================================================================== A 借券：專業空頭在想什麼
@idea("T01", "空頭認輸", "借券", "借券賣出餘額一個月內大減、股價還在季線上，跟著空頭回補的方向做多，抱 20 天。",
      "借券賣出多半是避險基金和外資自營，回補要花好幾週（餘額相當於好幾天的量）。他們認輸代表看錯，而且回補本身就是買盤。單純因為除息或股東會召回而回補時失效。",
      "借券賣出餘額 20 天前 ≥ 3 天均量、20 天減少的張數 ÷ 20 日均量 前 10%、收盤 > 60 日線；隔天收盤買、抱 20 天")
def t01():
    s, v = sbl()["sb"], G["v20"] / 1000
    x = div(sh(s, 20) - s, v)
    return Sig((sh(dtc("sb"), 20) >= 3) & (pct(x) >= .9) & (x > 0) & (G["A"] > X.ma(60)), x, 20, 1)


@idea("T02", "空頭加碼，股價不跌", "借券", "借券賣出餘額一個月內大增，股價卻沒跌還貼近一年高，做多等空頭回補，抱 20 天。",
      "有人大量放空還壓不下去，代表另一邊的買家更積極；空頭被套後的停損回補會再推一段。空頭其實是對的、只是早到時失效。",
      "20 天增加的張數 ÷ 20 日均量 前 10%、20 日報酬 ≥ 0、收盤 ≥ 250 日高點 85%；隔天收盤買、抱 20 天")
def t02():
    s = sbl()["sb"]
    x = div(s - sh(s, 20), G["v20"] / 1000)
    return Sig((pct(x) >= .9) & (x > 0) & (ret(20) >= 0) & (B.near() >= .85), x, 20, 1)


@idea("T03", "空頭不敢碰的強勢股", "借券", "一季漲幅前段、借券賣出餘額卻幾乎沒有的股票，抱 40 天。",
      "強勢股通常會吸引專業空頭；沒有人願意放空，代表懂的人也找不到毛病。只是券源不足借不到時失效。",
      "60 日漲幅前 20%、借券賣出餘額 ÷ 20 日均量 在這群的最低 1/3、市場上可借（融券餘額 > 0）；隔天收盤買、抱 40 天")
def t03():
    t = (pct(ret(60)) >= .8) & G["U"]
    return Sig(t & (pct(dtc("sb"), t) <= 1 / 3) & (sbl()["sq"] > 0), ret(60), 40, 1)


@idea("T04", "跟著專業空頭放空", "借券", "借券賣出餘額高、還在增加、股價在季線下，放空 20 天。",
      "借券要付費用，敢長期付的人通常有研究；台灣散戶不看這個資料。軋空時失效。",
      "借券餘額 ÷ 20 日均量 前 10%、比 20 天前多、收盤 < 60 日線、可放空；隔天開盤空、第 20 天收盤補")
def t04():
    s = sbl()["sb"]
    x = dtc("sb")
    return Sig((pct(x) >= .9) & (s > sh(s, 20)) & (G["A"] < X.ma(60)) & shortable(20), x, 20, 1, -1)


@idea("T05", "借券賣出突然爆量", "借券", "五天內借券賣出占成交量的比例異常高，放空 10 天。",
      "短期集中放空常發生在壞消息公開之前。只是可轉債或權證避險時失效。",
      "5 日借券賣出 ÷ 5 日成交量 前 5%、而且是自己 60 日平均的 2 倍以上、可放空；隔天開盤空、第 10 天收盤補")
def t05():
    a = div(rs(sbl()["ss"], 5), rs(G["V"], 5) / 1000)
    return Sig((pct(a) >= .95) & (a >= 2 * rs(a, 60, "mean")) & shortable(10), a, 10, 1, -1)


@idea("T06", "空頭撤退後的底部", "借券", "跌深的股票，借券賣出餘額從高峰減掉一半以上、股價離開低點，做多 40 天。",
      "空頭獲利回補代表他們認為跌夠了；賣壓的來源變成買壓。公司真的不行、只是沒得賺了時失效。",
      "離 250 日高點 ≥ 25%、借券餘額 ≤ 120 日最高的 50%（最高時 ≥ 3 天均量）、收盤 ≥ 60 日低點的 1.08 倍；每月第一個交易日看、抱 40 天")
def t06():
    s = sbl()["sb"]
    hi = rs(s, 120, "max")
    lo = rs(G["A"], 60, "min")
    x = 1 - div(s, hi)
    return Sig(ms() & (B.near() <= .75) & (sh(x) >= .5) & (sh(div(hi, G["v20"] / 1000)) >= 3) & (G["A"] >= 1.08 * lo), sh(x), 40)


@idea("T07", "投信買、空頭空，跟誰", "借券", "投信大買同時借券賣出也大增的股票，跟投信，抱 20 天。",
      "兩邊都是專業，但投信資金會持續流入、空頭有回補期限；中小型股投信研究較深。投信追高時失效。",
      "10 日投信買超 ÷ 量 ≥ 5%、10 日借券餘額增加 ÷ 均量 前 20%；隔天收盤買、抱 20 天")
def t07():
    s = sbl()["sb"]
    x = div(s - sh(s, 10), G["v20"] / 1000)
    return Sig((X.is_("t", 10) >= .05) & (pct(x) >= .8) & (x > 0), X.is_("t", 10), 20, 1)


@idea("T08", "營收驚喜打臉空頭", "借券", "空單很多的公司公布好營收，做多 20 天。",
      "空頭的理由通常是基本面會變差，營收突然加速直接推翻它，回補加上新買盤。單月遞延認列時失效。",
      "營收截止日後第一天：借券加融券餘額 ÷ 均量 前 20%、營收驚喜前 30%；當天收盤買、抱 20 天")
def t08():
    x = sh(dtc("sb") + dtc("sq"))
    s = X.rev_spread(X.sur())
    return Sig((pct(x) >= .8) & (pct(s) >= .7), s, 20)


# ================================================================== B 制度：融券強制回補
@idea("T09", "股東會前的強制回補", "制度", "融券多的股票，股東會最後回補日前 10 個交易日買進，回補日早盤賣。",
      "規則規定股東會停止過戶前融券必須全部回補，日期早就公告，空頭不管價格都要買。大家都提前卡位、或借券取代融券時失效。",
      "停券原因是股東會、融券餘額 ÷ 均量 前 10%；最後回補日前 10 個交易日收盤買、最後回補日開盤賣")
def t09():
    x = sh(dtc("sq"))
    S = np.zeros(G["C"].shape, bool)
    for t, j, _, why in term():
        if "股東" in why and t >= 10:
            S[t - 10, j] = True
    return Sig(S & (pct(x) >= .9), x, 9)


@idea("T10", "回補完的真空", "制度", "因為強制回補被推高的股票，恢復融券後放空 10 天。",
      "回補買盤跟公司價值無關，結束後買盤消失，而且之前不能空的人可以重新放空。真的有利多時失效。",
      "最後回補日前融券 ÷ 均量 前 20%、從回補日前 10 天到停券迄日漲 ≥ 8%；停券迄日隔天開盤空、第 10 天收盤補")
def t10():
    x = sh(dtc("sq"))
    S = np.zeros(G["C"].shape, bool)
    p, r = pct(x), G["AF"]
    for t, j, e, _ in term():
        if t >= 10 and e < T() and e - t <= 12 and p[t - 1, j] >= .8 and r[e, j] / r[t - 10, j] >= 1.08:
            S[e, j] = True
    return Sig(S & big(), ret(10), 10, 0, -1)


# ================================================================== C 鉅額交易（上市）
@memo
def blk():
    """鉅額交易：每天每檔 [金額 ÷ 20 日均成交值, 成交價 ÷ 當天收盤 − 1（量加權）]"""
    A, P = np.zeros(G["C"].shape), np.full(G["C"].shape, np.nan)
    for f in sorted(SW.glob("block_*.json.gz")):
        for d, v in L._gz(f).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            amt, w = {}, {}
            for c, _, p, q in v:
                amt[c] = amt.get(c, 0) + p * q
                w[c] = w.get(c, 0) + q
            for c, a in amt.items():
                j = G["ci"].get(c)
                if j is not None and w[c] > 0:
                    r = a / w[c] / G["C"][t, j] - 1
                    A[t, j], P[t, j] = a, r if abs(r) < .16 else np.nan   # Yahoo 收盤會因配股、減資往回調整，差太多的不能比
    return div(A, G["val20"]), P


@idea("T11", "鉅額交易溢價接手", "鉅額", "有人用比市價高的價格一次買走一大筆，跟著買抱 40 天。",
      "願意付溢價的買方要的是控制權或長期持股，資訊比市場多。只是關係人之間調整持股時失效。",
      "鉅額成交金額 ≥ 0.3 倍 20 日均成交值、成交價 ≥ 當天收盤 +1%；隔天收盤買、抱 40 天")
def t11():
    a, p = blk()
    return Sig((a >= .3) & (p >= .01), a, 40, 1)


@idea("T12", "鉅額交易大折價，賣方急著走", "鉅額", "大股東用明顯低於市價的價格賣一大筆，放空 20 天。",
      "肯打折一次賣掉的人通常知道後面不好，而且接手的人會到市場上慢慢賣。接手的是策略投資人時失效。",
      "鉅額成交金額 ≥ 0.3 倍均成交值、成交價 ≤ 當天收盤 −4%、可放空；隔天開盤空、第 20 天收盤補")
def t12():
    a, p = blk()
    return Sig((a >= .3) & (p <= -.04) & shortable(20), a, 20, 1, -1)


@idea("T13", "鉅額折價賣完，股價不跌", "鉅額", "大筆折價交易之後五天股價沒跌破，做多 40 天。",
      "大股東賣壓是已知的懸念；賣完又跌不下去，代表籌碼換到不急著賣的人手上。後面還有第二批時失效。",
      "5 天前鉅額 ≥ 0.3 倍均成交值、價格 ≤ 當天收盤 −2%；5 天報酬 ≥ 0；當天收盤買、抱 40 天")
def t13():
    a, p = blk()
    return Sig(L.shb((a >= .3) & (p <= -.02), 5) & (ret(5) >= 0), sh(a, 5), 40)


# ================================================================== D 資產負債表與現金流量表
@idea("T14", "賺的是現金", "財報品質", "營業現金流相對資產最高的公司，抱到下一次財報。",
      "現金流很難美化，但散戶只看 EPS；市場低估現金獲利的持續性。景氣高點收款一次進來時失效。",
      "近四季營業現金流 ÷ 平均資產 前 10%；財報截止日後第一天收盤買、抱 62 天", "2014-05-01")
def t14():
    f = F()
    x = qs_(div(f["ocf4"], f["ta1"]))
    return Sig(pct(x) >= .9, x, QH)


@idea("T15", "低應計", "財報品質", "帳上獲利比現金流少的公司（應計最低），抱到下一次財報。",
      "應計高代表獲利是應收帳款和存貨堆出來的，之後常反轉（Sloan）。投資人只看 EPS，所以低應計被低估。大量折舊造成假低應計時失效。",
      "（近四季淨利 − 營業現金流）÷ 平均資產 最低 10%、淨利 > 0；抱 62 天", "2014-05-01")
def t15():
    f = F()
    x = qs_(np.where(f["ni4"] > 0, -div(f["ni4"] - f["ocf4"], f["ta1"]), np.nan))
    return Sig(pct(x) >= .9, x, QH)


@idea("T16", "不亂擴張", "財報品質", "一年來資產幾乎沒增加、但仍賺錢的公司，抱到下一次財報。",
      "經營者在景氣好的時候過度投資，之後報酬率下降；市場把擴張當成成長給高價（資產成長異常）。產業正要大多頭時失效。",
      "總資產年增率最低 20%、近四季 ROE 前 50%；抱 62 天", "2014-05-01")
def t16():
    f = F()
    x = qs_(-(div(f["ta"], lag(f["ta"], 4)) - 1))
    return Sig((pct(x) >= .8) & (pct(qs_(f["roe"])) >= .5), x, QH)


@idea("T17", "毛利相對資產高", "財報品質", "毛利 ÷ 總資產最高的公司，抱到下一次財報。",
      "毛利是最不受會計和行銷費用影響的獲利能力（Novy-Marx）；高毛利公司常因費用高、EPS 普通而被低估。競爭者進來毛利下滑時失效。",
      "近四季毛利 ÷ 平均資產 前 10%；抱 62 天", "2014-05-01")
def t17():
    f = F()
    x = qs_(div(f["gp4"], f["ta1"]))
    return Sig(pct(x) >= .9, x, QH)


def pbres():
    """每天股池內 log(PB) 對 ROE 的殘差：越負＝同樣賺錢能力下越便宜"""
    pb, roe = np.log(np.where(pbx()[0] > 0, pbx()[0], np.nan)), np.clip(qf(F()["roe"]), -.3, .6)
    out = np.full(pb.shape, np.nan)
    for t in L.month_starts():
        k = G["U"][t] & np.isfinite(pb[t]) & np.isfinite(roe[t])
        if k.sum() > 80:
            c = np.polyfit(roe[t, k], pb[t, k], 1)
            out[t, k] = pb[t, k] - np.polyval(c, roe[t, k])
    return out


@idea("T18", "同樣會賺，價格卻便宜", "估值", "用 ROE 推估合理股價淨值比，挑最便宜的一成，每月換。",
      "單看股價淨值比會買到爛公司；扣掉賺錢能力之後的便宜才是錯價。ROE 正要大幅下滑時失效。",
      "每月第一個交易日：log(PB) 對 ROE 回歸，殘差最低 10%、ROE > 0；抱 23 天、還符合就續抱", "2014-05-01")
def t18():
    x = -pbres()
    return Sig((pct(x) >= .9) & (qf(F()["roe"]) > 0), x, MH)


@idea("T19", "淨流動資產接近市值", "估值", "流動資產扣掉全部負債後，相對市值最高、又賺錢的公司，抱到下一次財報。",
      "等於用很低的價錢買現金和存貨（葛拉漢的淨流動資產法）；散戶嫌它無聊。經營者一直不分配、價值出不來時失效。",
      "（流動資產 − 總負債）÷ 市值 前 10%、近四季淨利 > 0；抱 62 天", "2014-05-01")
def t19():
    q = bs()
    x = div(qs_(np.where(F()["ni4"] > 0, q["ca"] - q["tl"], np.nan)), X.cap() / 1000)
    return Sig(pct(x) >= .9, x, QH)


def fscore():
    f, q, i = F(), bs(), L.income()
    roa, cr, gm, at = div(f["ni4"], f["ta1"]), div(q["ca"], q["cl"]), div(f["gp4"], f["rev4"]), div(f["rev4"], f["ta1"])
    sh_ = q["cap"]
    c = [roa > 0, f["ocf4"] > 0, roa > lag(roa, 4), f["ocf4"] > f["ni4"], f["lev"] < lag(f["lev"], 4), cr > lag(cr, 4), sh_ <= lag(sh_, 4) * 1.005, gm > lag(gm, 4), at > lag(at, 4)]
    ok = np.isfinite(lag(roa, 4)) & np.isfinite(gm) & np.isfinite(cr)
    return np.where(ok, np.sum(c, 0).astype(float), np.nan)


@idea("T20", "體質轉好的便宜股", "財報品質", "九項體質分數 8 分以上、股價淨值比在後半的公司，抱到下一次財報。",
      "便宜的股票多半有原因，體質分數把真的在變好的挑出來（Piotroski）；沒有法人追蹤的公司反應特別慢。分數來自一次性項目時失效。",
      "F 分數 ≥ 8、PB 在股池後 50%；抱 62 天", "2015-05-01")
def t20():
    x = qs_(fscore())
    return Sig((x >= 8) & (pct(pbx()[0]) <= .5), x + pct(ret(120)) / 10, QH)


@idea("T21", "ROE 跳升", "財報品質", "股東權益報酬率比一年前進步最多的公司，抱到下一次財報。",
      "投資人對獲利水準有定錨，進步的幅度要好幾季才完全反映。基期太低造成的跳升時失效。",
      "近四季 ROE − 一年前 前 10%、近四季營業現金流 > 0；抱 62 天", "2015-05-01")
def t21():
    f = F()
    x = qs_(np.where(f["ocf4"] > 0, f["roe"] - lag(f["roe"], 4), np.nan))
    return Sig(pct(x) >= .9, x, QH)


@idea("T22", "股本縮小的公司", "財報品質", "一年內股本減少（庫藏股註銷）又賺錢的公司，抱到下一次財報。",
      "公司用真金白銀買回自己的股票並註銷，代表經營者認為便宜，每股獲利也變多。減資彌補虧損的不算（要賺錢）。",
      "股本年減 ≥ 0.5% 且 ≤ 20%、近四季淨利 > 0、累積營業現金流 > 0；抱 62 天", "2014-05-01")
def t22():
    q, f = bs(), F()
    g = div(q["cap"], lag(q["cap"], 4)) - 1
    x = qs_(np.where((f["ni4"] > 0) & (f["ocf4"] > 0), -g, np.nan))
    return Sig((x >= .005) & (x <= .2), x, QH)


@idea("T23", "營益率先擴張、股價還沒動", "財報品質", "營業利益率明顯變好、但最近一季股價沒漲的公司，抱到下一次財報。",
      "費用攤提後的利潤彈性在財報裡看得到，但散戶只看營收。股價沒動代表還沒人發現。市場已經知道下一季會變差時失效。",
      "單季營益率年增 前 10%、營收年增 > 0、60 日漲幅在後 50%；抱 62 天", "2014-05-01")
def t23():
    i = L.income()
    om = div(i["op"], np.where(i["rev"] > 0, i["rev"], np.nan))
    x = qs_(np.where(i["rev"] > lag(i["rev"], 4), om - lag(om, 4), np.nan))
    return Sig((pct(x) >= .9) & (pct(ret(60)) <= .5), x, QH)


@idea("T24", "現金流由負轉正", "財報品質", "近四季營業現金流第一次由負轉正的公司，抱到下一次財報。",
      "過了燒錢期，現金流轉正常比獲利早；銀行和供應商先知道。只是砍存貨時失效。",
      "近四季營業現金流 > 0、上一季算的近四季 ≤ 0；抱 62 天；依現金流 ÷ 資產排序", "2014-05-01")
def t24():
    f = F()
    x = div(f["ocf4"], f["ta1"])
    y = qs_(np.where((f["ocf4"] > 0) & (lag(f["ocf4"], 1) <= 0), x, np.nan))
    return Sig(np.isfinite(y), y, QH)


@idea("T25", "投資高峰過了，開始收成", "財報品質", "資本支出比一年前明顯減少、營業現金流卻增加的公司，抱到下一次財報。",
      "蓋廠期間折舊和資金壓力壓低評價，蓋完之後自由現金流突然變大，分析師模型常用過去的支出外推。需求不好才停止投資時失效（所以要現金流增加）。",
      "近四季投資流出 ÷ 資產 比一年前少 ≥ 3 個百分點、營業現金流比一年前多、自由現金流 > 0；依自由現金流 ÷ 市值排序、抱 62 天", "2015-05-01")
def t25():
    f = F()
    iv = div(-f["icf4"], f["ta1"])
    fc = f["ocf4"] + f["icf4"]
    ok = (iv - lag(iv, 4) <= -.03) & (f["ocf4"] > lag(f["ocf4"], 4)) & (fc > 0)
    x = div(qs_(np.where(ok, fc, np.nan)), X.cap() / 1000)
    return Sig(np.isfinite(x), x, QH)


@idea("T26", "還債還出來的評價", "財報品質", "負債比一年內降 5 個百分點以上、ROE 還上升的公司，抱到下一次財報。",
      "去槓桿通常拖累 ROE；兩個一起變好代表本業真的賺現金，權益風險下降、評價應該提高。靠現金增資降負債時失效（股本不能增加）。",
      "負債比年減 ≥ 5 個百分點、ROE 年增 > 0、股本年增 ≤ 2%；依負債比減少幅度排序、抱 62 天", "2015-05-01")
def t26():
    f, q = F(), bs()
    d = lag(f["lev"], 4) - f["lev"]
    ok = (d >= .05) & (f["roe"] > lag(f["roe"], 4)) & (q["cap"] <= lag(q["cap"], 4) * 1.02)
    x = qs_(np.where(ok, d, np.nan))
    return Sig(np.isfinite(x), x, QH)


# ================================================================== E 海外同業、匯率、商品
@idea("T27", "美國同業先漲，台灣還沒跟", "海外", "美國同業一個月明顯贏過標普，台灣對應產業裡還落後的股票，抱 20 天。",
      "台廠是供應鏈的一環，美國客戶或同業的股價先反映需求；台灣散戶看的是台股題材。對應關係變了就失效。",
      "海外同業 20 日報酬 − SPY ≥ 5%、個股 20 日報酬低於股池中位、營收驚喜不在後 1/3；抱 20 天")
def t27():
    m = pmat(20)
    return Sig((m >= .05) & (pct(ret(20)) <= .5) & (pct(B.surlv()) >= 1 / 3), m, 20)


@idea("T28", "跟著美國同業的趨勢買最強的", "海外", "美國同業三個月最強的三個產業，買台灣對應產業裡最強的股票，每月換。",
      "全球產業景氣同步，美股資訊流動快、趨勢會延續；台股裡的強者是真正吃到訂單的。美股題材泡沫破掉時失效。",
      "每月第一個交易日：海外同業 60 日相對 SPY 前 3 名的產業，個股 60 日漲幅在該群前 1/3；抱 23 天、符合就續抱")
def t28():
    m = pmat(60)
    top = np.zeros(m.shape, bool)
    for t in L.month_starts():
        v = sorted({round(x, 10) for x in m[t] if np.isfinite(x)}, reverse=True)[:3]
        if v:
            top[t] = m[t] >= v[-1] - 1e-9
    k = top & G["U"]
    return Sig(ms() & k & (pct(ret(60), k) >= 2 / 3), ret(60), MH)


@idea("T29", "美國同業一週急漲", "海外", "美國同業一週贏標普 5% 以上，台灣同業一週還輸股池平均，抱 10 天。",
      "時差和注意力造成一兩週的落後反應。美國是個別公司消息時失效。",
      "海外同業 5 日報酬 − SPY ≥ 5%、個股 5 日報酬 < 股池平均；抱 10 天")
def t29():
    m = pmat(5)
    r = ret(5)
    a = np.nanmean(np.where(G["U"], r, np.nan), 1, keepdims=True)
    return Sig((m >= .05) & (r < a), m, 10)


@idea("T30", "費半漲了、它還沒補", "海外", "平常跟費半很緊的股票，費半兩週漲了它卻沒跟上，抱 10 天。",
      "敏感度是用過去一年算出來的，短期落後多半是台灣自己的賣壓。股票有自己的壞消息時失效。",
      "250 日對費半（前一晚）的 beta × 費半 10 日報酬 − 個股 10 日超額報酬 前 5%、費半 10 日 > 0；抱 10 天")
def t30():
    s = mr("^SOX", 10)[:, None]
    e = rs(X.excess(), 10)
    x = mbeta("^SOX") * s - e
    return Sig((pct(x) >= .95) & (s > 0) & (pct(mbeta("^SOX")) >= .7), x, 10)


@idea("T31", "台幣貶值受惠", "海外", "台幣趨勢貶值時，買過去跟台幣貶值同向的股票，抱 23 天；升值時買反向的。",
      "出口商的毛利受匯率影響，要到季報才看得到；股價對匯率趨勢反應慢。公司有完整避險時失效。",
      "美元兌台幣 60 日變動絕對值 ≥ 1.5%；個股 250 日匯率 beta × 變動 前 10%；每月第一個交易日看、抱 23 天")
def t31():
    m = mr("TWD=X", 60)[:, None]
    x = mbeta("TWD=X") * m
    return Sig(ms() & (np.abs(m) >= .015) & (pct(x) >= .9), x, MH)


@idea("T32", "商品趨勢受惠股", "海外", "銅和原油的三個月趨勢，買過去跟它同向的股票，每月換。",
      "原物料漲價先反映在期貨，庫存利益要一兩季後才進財報。政府限價或成本轉嫁不了時失效。",
      "個股對銅、原油的 250 日 beta（標準化）× 60 日漲跌幅，兩者相加前 10%；每月第一個交易日看、抱 23 天")
def t32():
    x = z(mbeta("HG=F")) * mr("HG=F", 60)[:, None] + z(mbeta("CL=F")) * mr("CL=F", 60)[:, None]
    return Sig(ms() & (pct(x) >= .9) & (x > 0), x, MH)


# ================================================================== F 估值與長期循環
@idea("T33", "評價在自己的谷底、營收開始變好", "估值", "股價淨值比在自己三年的最低兩成、最近營收驚喜在前段，抱 60 天。",
      "跟自己比的便宜不會只買到傳產；營收變好是評價回升的催化劑。產業永久衰退時失效。",
      "PB ≤ 自己過去 36 個月的 20 百分位、營收驚喜前 30%；每月第一個交易日看、抱 60 天")
def t33():
    pb = pbx()[0]
    k = L.month_starts()
    q = pd.DataFrame(pb[k]).rolling(36, min_periods=24).rank(pct=True).to_numpy()
    x = L.spread({t: q[i] for i, t in enumerate(k)})
    return Sig((x <= .2) & (pct(B.surlv()) >= .7), B.surlv(), 60)


@idea("T34", "股息付得出來的高殖利率", "估值", "殖利率高、而且營業現金流足夠付的公司，每月換。",
      "高殖利率常是陷阱（股價先跌）；現金流撐得住的才是真的。高股息 ETF 的規則只看殖利率，會漏掉或晚買。大家都擠進高股息時失效。",
      "殖利率前 20%、近四季營業現金流 ≥ 1.5 倍現金股利（殖利率 × 市值）、ROE 前 50%；每月第一個交易日看、抱 23 天", "2014-05-01")
def t34():
    y = pbx()[1]
    div_ = y / 100 * X.cap() / 1000
    c = div(qf(F()["ocf4"]), div_)
    return Sig(ms() & (pct(y) >= .8) & (c >= 1.5) & (pct(qf(F()["roe"])) >= .5), y, MH)


@idea("T35", "三年大跌後的翻身", "估值", "比三年高點跌掉一半以上、站回半年線、營收年增轉正的股票，抱 60 天。",
      "長期虧損的持有人只想解套，沒人推薦；基本面轉折時供給最少。跌一半的公司多半有原因，單次反彈後又破底時失效。",
      "收盤 ≤ 750 日高點 50%、收盤 > 120 日線、最近三個月營收年增平均 > 0 且比前三個月高；每月第一個交易日看、抱 60 天")
def t35():
    hi = rs(G["A"], 750, "max", 500)
    Y = pd.DataFrame(L.revenue()["yoy"])
    a = Y.rolling(3, min_periods=3).mean()
    m = np.where((a > 0) & (a > a.shift(3)), a, np.nan)
    x = pd.DataFrame(X.rev_spread(m)).ffill(limit=25).to_numpy()
    return Sig(ms() & (div(G["AF"], hi) <= .5) & (G["AF"] > X.ma(120)) & np.isfinite(x), x, 60)


@idea("T36", "盤越久、突破越真", "型態", "半年內波動區間很窄的股票，第一次收盤創半年新高，抱 40 天。",
      "長期盤整把不耐煩的人洗掉，上方沒有套牢賣壓；突破代表供需變了。沒有基本面支撐的假突破時失效。",
      "過去 120 天（不含最近 5 天）最高 ÷ 最低 − 1 在股池最低 20%、今天收盤創 120 日新高、成交量 ≥ 20 日均量 1.5 倍；當天收盤買、抱 40 天")
def t36():
    hi, lo = sh(rs(G["A"], 115, "max"), 5), sh(rs(G["A"], 115, "min"), 5)
    w = div(hi, lo) - 1
    new = G["A"] >= sh(X.hi(120))
    return Sig((pct(w) <= .2) & new & (G["V"] >= 1.5 * sh(G["v20"])), -w, 40)


# ================================================================== G 公布日反應、除息、產業、防守
@idea("T37", "市場自己投票的營收", "公布反應", "營收截止日後第一天，贏股池最多、而且營收真的好的股票，抱 40 天。",
      "公布後的第一天漲幅是所有人對這份營收的評分，比任何公式都完整；但大資金當天買不完，後面會繼續買。漲停買不到、或一日行情時失效。",
      "截止日前一天到後第一天的 2 日超額報酬 前 5%、營收驚喜前 50%；當天收盤買、抱 40 天")
def t37():
    x = np.where(only_days(L.rev_days().values()), rs(X.excess(), 2), np.nan)
    return Sig((pct(x) >= .95) & (pct(X.rev_spread(X.sur())) >= .5), x, 40)


@idea("T38", "市場自己投票的財報", "公布反應", "財報截止日後第一天贏股池最多、EPS 又成長的股票，抱到下一次財報。",
      "同上，用在季報；法人要等財報才能調整模型和部位，買盤會拖好幾週。",
      "截止日前一天到後第一天的 2 日超額報酬 前 10%、單季 EPS 比去年同季高；當天收盤買、抱 62 天", "2014-05-01")
def t38():
    e = L.income()["eps"]
    x = np.where(only_days(L.q_days().values()), rs(X.excess(), 2), np.nan)
    return Sig((pct(x) >= .9) & (qs_(e - lag(e, 4)) > 0), x, QH)


@idea("T39", "很快填息的股票", "除息", "除息後五天內就填息的股票，抱 40 天。",
      "除息後照理會有領完股利就賣的賣壓；能馬上填息代表買盤吃得下，而且配息資金會再投入。大盤剛好大漲時失效（所以比同日股池）。",
      "殖利率 ≥ 2% 的除息日之後 1～5 天內第一次收盤 ≥ 除息前收盤；當天收盤買、抱 40 天")
def t39():
    y = exgap()
    C = L.ff(G["C"])
    S, sc = np.zeros(C.shape, bool), np.full(C.shape, np.nan)
    for t, j in zip(*np.nonzero(L.b(y >= .02))):
        for k in range(t, min(t + 5, T())):
            if C[k, j] >= C[t - 1, j]:
                S[k, j], sc[k, j] = True, y[t, j]
                break
    return Sig(S, sc, 40)


@idea("T40", "貼息的股票繼續跌", "除息", "除息後兩週還跌破參考價 5% 以上的股票，放空 20 天。",
      "領息的人發現賺了股利賠了價差，會停損；沒有新買盤。跌深反彈或公司宣布庫藏股時失效。",
      "殖利率 ≥ 2%、除息後第 10 天收盤 ≤ 除息參考價 × 0.95、可放空；隔天開盤空、第 20 天收盤補")
def t40():
    y = sh(exgap(), 10)
    x = div(G["AF"], sh(G["AF"], 11)) - 1
    return Sig((y >= .02) & (x <= -.05) & shortable(20), -x, 20, 0, -1)


@idea("T41", "產業動能", "產業", "三個月平均漲幅前三名的產業，買裡面成交值大的，每月換。",
      "產業景氣和資金輪動一走就是好幾個月，個股研究員不看產業配置。產業反轉最快的時候失效。",
      "每月第一個交易日：產業（股池內 ≥ 8 檔）60 日平均漲幅前 3 名的全部股票；抱 23 天、符合就續抱；依成交值排序")
def t41():
    _, k = indmom(60)
    return Sig(ms() & (k <= 3), G["val20"], MH)


@idea("T42", "產業一起走強、它是龍頭", "產業", "前三名產業裡，營收驚喜也在前段的股票，每月換。",
      "產業順風加上自己營收加速，比單看其中一個可靠。產業補漲末期時失效。",
      "產業 60 日平均漲幅前 5 名、個股營收驚喜前 30%；每月第一個交易日看、抱 23 天")
def t42():
    _, k = indmom(60)
    return Sig(ms() & (k <= 5) & (pct(B.surlv()) >= .7), B.surlv(), MH)


@idea("T43", "穩定賺錢的低波動股", "防守", "跟大盤連動低、波動小、一直賺錢的股票，每月換。",
      "散戶喜歡刺激的股票，把低波動股丟在一邊；基金有相對績效壓力也不愛買，所以長期報酬相對風險偏高。大多頭時落後。",
      "120 日 beta 最低 30%、60 日波動最低 30%、近四季 EPS > 0、250 日報酬 > 0；每月第一個交易日看、抱 23 天", "2014-05-01")
def t43():
    b_, v = X.beta120(), rs(G["r1"], 60, "std")
    return Sig(ms() & (pct(b_) <= .3) & (pct(v) <= .3) & (qf_eps() > 0) & (ret(250) > 0), -v, MH)


@idea("T44", "外資持股創三年新高", "法人", "外資持股比率創三年新高、但股價一季沒怎麼漲的股票，抱 60 天。",
      "外資持股上升是好幾個月累積出來的長期資金，短線買賣超看不出來；股價沒漲代表是在低調吸收。指數權重調整造成時失效。",
      "每月第一個交易日：外資持股比率 ≥ 過去 36 個月最高、比 3 個月前多 ≥ 1 個百分點、60 日漲幅在股池後 60%；抱 60 天", "2014-07-01")
def t44():
    f = L.shares()[1]
    k = L.month_starts()
    v = pd.DataFrame(f[k])                                       # 每月最後交易日抓、隔天可用（shares 已延後一天）
    top = (v >= v.rolling(36, min_periods=24).max() - 1e-9) & (v - v.shift(3) >= 1)
    S = L.spread({t: top.to_numpy()[i] * 1.0 for i, t in enumerate(k)})
    x = L.spread({t: (v - v.shift(3)).to_numpy()[i] for i, t in enumerate(k)})
    return Sig((S == 1) & (pct(ret(60)) <= .6), x, 60)


@idea("T45", "融資減、股價漲", "散戶", "一個月內融資大減、股價卻上漲的股票，抱 20 天。",
      "融資戶賣給現股買家，籌碼從急的人換到不急的人；上漲又沒有槓桿，之後不會踩踏。融資減是因為停資時失效。",
      "融資餘額 20 日減 ≥ 15%（原本 ≥ 1 天均量）、20 日報酬 ≥ 5%、收盤 > 60 日線；隔天收盤買、抱 20 天")
def t45():
    b_ = L.margin()["bal"]
    c = div(b_, sh(b_, 20)) - 1
    return Sig((c <= -.15) & (sh(div(b_, G["v20"] / 1000), 20) >= 1) & (ret(20) >= .05) & (G["A"] > X.ma(60)), -c, 20, 1)


@idea("T46", "外資大撤退後獲利變好", "法人", "外資持股一年內減最多、但 ROE 在進步的公司，抱 60 天。",
      "外資賣完之後賣壓消失，而且他們常因為全球配置而不是公司好壞賣出。外資賣的理由是對的時失效（所以要 ROE 進步）。",
      "每月第一個交易日：外資持股比率一年減少 前 10%、近四季 ROE 比一年前高、收盤 > 60 日線；抱 60 天", "2015-05-01")
def t46():
    f = L.shares()[1]
    x = sh(f, 245) - f
    r = F()["roe"]
    return Sig(ms() & (pct(x) >= .9) & (x > 0) & (qf(r - lag(r, 4)) > 0) & (G["A"] > X.ma(60)), x, 60)


@idea("T47", "公布前就先漲的好營收", "公布反應", "營收截止日前五天已經先漲、公布出來也真的好的股票，抱 20 天。",
      "先漲代表有人先知道，公布後他們通常不會馬上賣，散戶才剛開始看到。利多出盡時失效。",
      "截止日後第一天：前 6 天（到截止日）的報酬前 20%、營收驚喜前 20%；當天收盤買、抱 20 天")
def t47():
    r = sh(ret(6))
    s = X.rev_spread(X.sur())
    return Sig((pct(r) >= .8) & (pct(s) >= .8), s, 20)


@idea("T48", "壞營收卻不跌", "公布反應", "營收大幅低於自己常態、公布後三天反而贏股池 2% 以上，抱 20 天。",
      "壞消息出來不跌，代表早就反映完，或市場知道下個月會好。只是跟著大盤反彈時失效（已扣股池）。",
      "營收驚喜後 20%；截止日後第 3 天，3 天超額 ≥ 2%；當天收盤買、抱 20 天")
def t48():
    s = sh(X.rev_spread(X.sur()), 2)
    e = rs(X.excess(), 3)
    return Sig((pct(s) <= .2) & (e >= .02), e, 20)


# ================================================================== H 一多一空（兩邊各一份，降低大盤影響）
def lsm(x, H=MH, q=.1, days=None, long=True, short=True):
    """每月第一個交易日：指標前 q 做多、後 q 做空"""
    d = ms() if days is None else days
    p = pct(x)
    return LS(Sig(d & (p >= 1 - q) & long, x, H), Sig(d & (p <= q) & short & shortable(H), -x, H, 0, -1))


@idea("T49", "營收加速多、營收惡化空", "一多一空", "做多營收連三月驚喜又接近一年高的，放空營收連三月失望又離高點遠的。",
      "兩邊都是投資人對營收反應太慢；一多一空把大盤漲跌抵掉。第一輪的專屬攻防看過這個組合 2020 年以後的數字，所以 2020 年以後不能當保留期，只有 2008～2011 是乾淨的。",
      "月初第一個交易日，用最近公布的營收：三個月平均驚喜前 10%＋收盤 ≥ 一年高 85% 做多；後 10%＋收盤 < 一年高 85%＋可放空做空；各抱 20 天")
def t49():
    import research_swing50_ask as Q
    s = Q.month(low=True, lo=0, hi=.85, side=-1)
    s.S &= shortable(20)
    return LS(Q.month(), s)


@idea("T50", "真獲利多、假獲利空", "一多一空", "做多現金獲利和毛利高、應計低的公司，放空反過來的。",
      "市場只看 EPS，獲利品質差的公司之後會補認損失。景氣急轉直上、垃圾股大漲時失效。",
      "三個排名平均（營業現金流 ÷ 資產、毛利 ÷ 資產、−應計）前 10% 做多、後 10% 做空；每月第一個交易日看、抱 23 天", "2014-05-01")
def t50():
    f = F()
    x = (pct(qf(div(f["ocf4"], f["ta1"]))) + pct(qf(div(f["gp4"], f["ta1"]))) + pct(-qf(div(f["ni4"] - f["ocf4"], f["ta1"])))) / 3
    return lsm(x)


@idea("T51", "沒人空的強股多、很多人空的弱股空", "一多一空", "做多漲勢強而且沒有借券賣壓的，放空弱勢而且借券餘額高的。",
      "專業空頭和趨勢站在同一邊時才跟。大盤急彈、空頭集體回補時失效。",
      "多：60 日漲幅前 30%、借券餘額 ÷ 均量 最低 1/3；空：60 日漲幅後 30%、借券餘額 ÷ 均量 前 10%、可放空；每月第一個交易日看、抱 23 天")
def t51():
    r, x = pct(ret(60)), sh(dtc("sb"))
    return LS(Sig(ms() & (r >= .7) & (pct(x) <= 1 / 3), ret(60), MH), Sig(ms() & (r <= .3) & (pct(x) >= .9) & shortable(MH), x, MH, 0, -1))


@idea("T52", "無聊股多、樂透股空", "一多一空", "做多最大單日漲幅小、一年來上漲的股票，放空最近暴漲過、一年來下跌的股票。",
      "散戶把暴漲過的弱勢股當樂透買，價格被買貴（MAX 效應）；無聊的股票沒人理。題材狂熱期失效。",
      "多：20 日最大單日漲幅最低 30% 且 250 日漲幅前 30%；空：20 日最大單日漲幅前 20% 且 250 日漲幅後 30%、可放空；每月第一個交易日看、抱 23 天")
def t52():
    m, r = pct(rs(G["r1"], 20, "max")), pct(ret(250))
    return LS(Sig(ms() & (m <= .3) & (r >= .7), ret(250), MH), Sig(ms() & (m >= .8) & (r <= .3) & shortable(MH), rs(G["r1"], 20, "max"), MH, 0, -1))


@idea("T53", "便宜的好公司多、貴的普通公司空", "一多一空", "同樣賺錢能力下，做多最便宜的、放空最貴的。",
      "扣掉 ROE 之後的評價差距會收斂；一多一空不怕大盤評價一起升降。成長股泡沫擴大時失效。",
      "PB 對 ROE 回歸的殘差：最低 10%（ROE > 0）做多、最高 10% 做空；每月第一個交易日看、抱 23 天", "2014-05-01")
def t53():
    return lsm(-pbres(), long=qf(F()["roe"]) > 0)


@idea("T54", "慢慢漲的多、靠噴出的空", "一多一空", "做多一季漲很多但每天漲一點的，放空同樣漲很多、但靠幾根大漲而且營收普通的。",
      "同樣的漲幅，慢慢漲的代表持續買盤，噴出的代表注意力；後者沒有營收撐會回吐。軋空行情時失效。",
      "60 日漲幅前 20% 裡：上漲天數比例前 1/3 做多；上漲天數比例後 1/3 而且營收驚喜在後 50% 做空、可放空；每月第一個交易日看、抱 23 天")
def t54():
    t = (pct(ret(60)) >= .8) & G["U"]
    u = rs((G["r1"] > 0) * 1.0, 60, "mean")
    p = pct(u, t)
    return LS(Sig(ms() & t & (p >= 2 / 3), u, MH), Sig(ms() & t & (p <= 1 / 3) & (pct(B.surlv()) <= .5) & shortable(MH), -u, MH, 0, -1))


@idea("T55", "殘差強的多、殘差弱的空", "一多一空", "扣掉大盤後一年最強的做多、最弱的做空。",
      "個股自己的好壞消息反應太慢，扣掉大盤後更純；第一輪單邊做多差一點過關，回撤來自大盤。動能崩盤（大跌後急彈）時失效。",
      "250 日（跳過最近 20 日）殘差報酬 ÷ 標準差：前 10% 做多、後 10% 做空、可放空；每月第一個交易日看、抱 23 天")
def t55():
    e = X.resid()
    x = div(sh(rs(e, 230), 20), sh(rs(e, 230, "std"), 20))
    return lsm(x)


@idea("T56", "縮股本的多、一直印股票的空", "一多一空", "做多股本沒增加的賺錢公司，放空股本一年增加最多的公司。",
      "公司在股價貴的時候發新股（現增、可轉債轉換），長期報酬最差；經營者比市場更清楚自己貴不貴。高成長產業籌資擴產成功時失效。",
      "股本年增率：≤ 0 且 ROE 前 30% 做多；前 10%（≥ 5%）做空、可放空；每月第一個交易日看、抱 23 天", "2014-05-01")
def t56():
    q = bs()
    g = qf(div(q["cap"], lag(q["cap"], 4)) - 1)
    return LS(Sig(ms() & (g <= 0) & (pct(qf(F()["roe"])) >= .7), qf(F()["roe"]), MH), Sig(ms() & (pct(g) >= .9) & (g >= .05) & shortable(MH), g, MH, 0, -1))


# ================================================================== I 0050 擇時（比「同樣平均部位一直抱著」好不好）
def syn(sym):
    """海外資產的台幣每日報酬（只用收盤前已知的價格，等於晚一天）"""
    p = yh(sym) * yh("TWD=X")
    y = np.zeros(T())
    y[1:] = np.nan_to_num(p[1:] / p[:-1] - 1)
    return y


def sma(x, n):
    return pd.Series(x).rolling(n, min_periods=int(n * .8)).mean().to_numpy()


@idea("T57", "多數股票還在漲才抱 0050", "擇時", "股池裡站上季線的股票超過四成才抱 0050，否則放現金。",
      "指數被少數權值股撐住時，內部先轉弱；廣度惡化常領先指數。只有台積電在漲的年份會賣太早。",
      "每天：股池中收盤 > 60 日線的比例（5 日平均）≥ 40% 抱 0050，否則現金")
def t57():
    U = G["U"]
    b_ = (U & (G["A"] > X.ma(60))).sum(1) / np.maximum(U.sum(1), 1)
    return TS((sma(b_, 5) >= .4) * 1.0)


@idea("T58", "台幣升值才抱 0050", "擇時", "台幣比季均線強才抱 0050，否則換成美國中期公債。",
      "外資買台股要先換台幣，匯率反映的是還沒進場完的資金；公債在外資撤退時上漲而且賺匯差。央行阻升時失效。",
      "每天：美元兌台幣 < 60 日均線 抱 0050，否則抱 IEF（台幣計價）")
def t58():
    f = yh("TWD=X")
    return TS((f < sma(f, 60)) * 1.0, syn("IEF"))


@idea("T59", "信用市場先說話", "擇時", "高收益債贏公債時抱 0050，輸的時候換成美國中期公債。",
      "信用市場的投資人多半是法人，風險變大時高收益債先跌。只是利率大幅波動時失效。",
      "每天：HYG ÷ IEF > 100 日均線 抱 0050，否則抱 IEF（台幣計價）")
def t59():
    r = yh("HYG") / yh("IEF")
    return TS((r > sma(r, 100)) * 1.0, syn("IEF"))


@idea("T60", "恐慌退潮加碼", "擇時", "VIX 衝過 30 又回落兩成之後，20 天內 0050 部位加倍。",
      "恐慌時被迫賣出的人（追繳、風控）給出折價；波動回落代表賣壓結束。長期空頭裡的第一波反彈時失效。",
      "VIX 20 日內最高 ≥ 30、目前 ≤ 最高的 80%：之後 20 天部位 2 倍（0050 正2），其他時間 1 倍")
def t60():
    v = yh("^VIX")
    h = pd.Series(v).rolling(20, min_periods=10).max().to_numpy()
    s = (h >= 30) & (v <= .8 * h)
    on = pd.Series(s * 1.0).rolling(20, min_periods=1).max().to_numpy() > 0
    return TS(np.where(on, 2.0, 1.0))
