#!/usr/bin/env python3
"""
波段第二輪：破壞與重建的版本（只看樣本內 ≤ 2019-12-31 的拆解改；沒過的也留著；全部版本一起算多重檢定）與凍結名單 CANDS
  拆解後看到兩個報酬來源：
  （甲）財報品質、法人持股、產業這些「慢資訊」單獨不夠，要最近的營收加速、而且股價在一年高附近（市場沒有反駁）才有報酬
  （乙）放空現金獲利差、毛利低、應計高的公司，樣本內毛超額 +25%（t 3.8），第一輪完全沒有的來源；同一套分數做多那邊幾乎沒有報酬
"""
from __future__ import annotations

import numpy as np

import research_swing50_ideas as X
import research_swing50_lib as L
import research_swing50_rebuild as B
import research_swing51_ideas as Y
from research_swing50_ideas import I, memo
from research_swing50_lib import G, Sig, div, only_days, pct, ret
from research_swing51_ideas import LS, MH, QH, ms, qf

RB: list = []


def rb(id_, name, idea_, econ, rule, start="2014-05-01"):
    def deco(fn):
        RB.append(I(id_, name, "重建", idea_, econ, rule, fn, start))
        return fn
    return deco


def rd():
    return only_days(L.rev_days().values())


@memo
def cash():
    f = Y.F()
    return pct(qf(div(f["ocf4"], f["ta1"])))


@memo
def lowacc():
    f = Y.F()
    return pct(qf(np.where(f["ni4"] > 0, -div(f["ni4"] - f["ocf4"], f["ta1"]), np.nan)))


@memo
def qual():
    """獲利品質分數：營業現金流 ÷ 資產、毛利 ÷ 資產、−應計 三個百分位平均"""
    f = Y.F()
    return (pct(qf(div(f["ocf4"], f["ta1"]))) + pct(qf(div(f["gp4"], f["ta1"]))) + pct(-qf(div(f["ni4"] - f["ocf4"], f["ta1"])))) / 3


@memo
def sq():
    return pct(B.surlv())


def good(s=.5, nh=.85):
    return (sq() >= s) & (B.near() >= nh)


# ------------------------------------------------------------------ 甲：慢資訊＋營收加速＋股價沒有反駁
def lowaccr(H=40, q=.8, s=.5, nh=.85):
    return Sig(rd() & (lowacc() >= q) & good(s, nh), B.surlv(), H)


@rb("V01", "低應計＋營收加速", "獲利是現金撐的、營收又加速、股價在一年高附近，營收截止日後買、抱 40 天。", "拆解：低應計的超額全在營收驚喜中上段（+10～16%）和離一年高近的（+10～12%），其餘是 0。", "應計最低 20%（淨利 > 0）、營收驚喜前 50%、收盤 ≥ 一年高 85%")
def v01():
    return lowaccr()


def cashrev(H=40, q=.8, s=2 / 3, nh=.85):
    return Sig(rd() & (cash() >= q) & good(s, nh), B.surlv(), H)


@rb("V02", "現金牛＋營收加速", "現金獲利高的公司營收突然加速，抱 40 天。", "拆解：T14 在營收驚喜前 1/3 時 +15.7%（t 2.7），後 1/3 是 −4.7%。", "營業現金流 ÷ 資產 前 20%、營收驚喜前 1/3、收盤 ≥ 一年高 85%")
def v02():
    return cashrev()


@rb("V03", "投資收成＋營收加速", "資本支出降、現金流升、營收也加速，抱到下一次財報。", "拆解：T25 在營收驚喜前 1/3 時 +18.8%（t 3.3），其餘是負的：新產能真的賣得出去才算收成。", "T25 且營收驚喜前 1/3；抱 62 天", "2015-05-01")
def v03():
    s = Y.t25()
    return Sig(s.S & (sq() >= 2 / 3), s.score, QH)


def yieldrev(H=40, y=.7, c=1.0, s=2 / 3, nh=.8):
    q = Y.pbx()[1]
    k = div(qf(Y.F()["ocf4"]), q / 100 * X.cap() / 1000)
    return Sig(rd() & (pct(q) >= y) & (k >= c) & good(s, nh), B.surlv(), H)


@rb("V04", "高殖利率＋營收加速", "殖利率高、現金流付得出來、營收加速的公司，抱 40 天。", "拆解：T34 在營收驚喜前 1/3 時 +20.2%（t 3.3），後 2/3 是負的：高殖利率陷阱來自營收在衰退。", "殖利率前 30%、營業現金流 ≥ 現金股利、營收驚喜前 1/3、收盤 ≥ 一年高 80%")
def v04():
    return yieldrev()


def calm(H=40, v=.3, r=.5, s=2 / 3):
    x = L.rs(G["r1"], 60, "std")
    return Sig(rd() & (pct(x) <= v) & (pct(ret(60)) >= r) & (sq() >= s) & (Y.qf_eps() > 0), B.surlv(), H)


@rb("V05", "平靜的股票開始動＋營收加速", "波動小的賺錢公司，最近一季漲贏一半股票、營收加速，抱 40 天。", "拆解：T43 的報酬集中在 60 日漲幅前 1/3（+22.7%，t 3.0）和營收驚喜前 1/3（+9.7%）。", "60 日波動最低 30%、60 日漲幅前 50%、營收驚喜前 1/3、近四季 EPS > 0")
def v05():
    return calm()


def indlead(H=23, k=5, s=.7, nh=.85, a=.5):
    _, r = Y.indmom(60)
    return Sig(rd() & (r <= k) & good(s, nh) & (cash() >= a), B.surlv(), H)


@rb("V06", "強產業裡營收加速、現金流好的", "三個月最強的五個產業裡，營收加速、賺現金、股價在高檔的，抱到下個月。", "拆解：T42 在現金獲利中高段 +13～14%、離一年高近 +12%，其餘接近 0。", "產業 60 日前 5 名、營收驚喜前 30%、現金獲利前 50%、收盤 ≥ 一年高 85%")
def v06():
    return indlead()


def foreign(H=60, s=1 / 3, nh=.9):
    f = L.shares()[1]
    k = L.month_starts()
    v = L.pd.DataFrame(f[k])
    d3 = v - v.shift(3)
    top = (v >= v.rolling(36, min_periods=24).max() - 1e-9) & (d3 >= 1)
    S = L.spread({t: top.to_numpy()[i] * 1.0 for i, t in enumerate(k)}) == 1
    return Sig(S & good(s, nh), L.spread({t: d3.to_numpy()[i] for i, t in enumerate(k)}), H)


@rb("V07", "外資持股創高、股價也創高", "外資持股比率三年新高，股價離一年高 10% 內，抱 60 天。", "拆解：T44「股價沒漲」的條件是錯的，離一年高近的 +12.6%（t 2.8），離得遠的 −4%；市場也認同才是真的。", "每月第一個交易日：外資持股比率 36 個月最高、3 個月增 ≥ 1 個百分點、收盤 ≥ 一年高 90%、營收驚喜不在後 1/3", "2014-07-01")
def v07():
    return foreign()


def early(H=20, r=.7, s=.7, c=1 / 3, e=1 / 3):
    x = L.sh(ret(6))
    z = X.rev_spread(X.sur())
    return Sig((pct(x) >= r) & (pct(z) >= s) & (cash() >= c) & (pct(B.ep()) >= e), z, H)


@rb("V08", "公布前先漲＋好營收＋不貴", "營收截止日前六天已經先漲、公布也真的好、有現金獲利、本益比不貴，抱 20 天。", "拆解：T47 在益本比中高段 +27～32%（t 3.3～3.5）、現金獲利中高段 +20～25%；沒賺錢又貴的是 0，那是炒作。", "截止日前 6 天漲幅前 30%、營收驚喜前 30%、現金獲利與益本比都不在後 1/3")
def v08():
    return early()


def box(H=40, w=.3, s=1 / 3, e=1 / 3, nh=.9):
    hi, lo = L.sh(L.rs(G["A"], 115, "max"), 5), L.sh(L.rs(G["A"], 115, "min"), 5)
    x = div(hi, lo) - 1
    return Sig((pct(x) <= w) & (G["A"] >= L.sh(X.hi(120))) & (G["V"] >= 1.5 * L.sh(G["v20"])) & good(s, nh) & (pct(B.ep()) >= e), B.surlv(), H)


@rb("V09", "盤整半年後突破＋有獲利", "半年窄幅整理後帶量創新高，而且本益比不貴、營收沒有變差，抱 40 天。", "拆解：T36 在益本比中高段 +10～12%（t 2.3～2.6），最貴的 1/3 是負的：沒有獲利的突破是假的。", "120 日區間最窄 30%、收盤創 120 日新高、量 ≥ 1.5 倍、離一年高 10% 內、益本比與營收驚喜都不在後 1/3")
def v09():
    return box()


def noshort(H=40, tq=2 / 3, nh=.9, m=1 / 3):
    t = (pct(ret(60)) >= .8) & G["U"]
    return Sig(t & (pct(Y.dtc("sb"), t) <= m) & (Y.sbl()["sq"] > 0) & (pct(X.is_("t", 20)) >= tq) & (B.near() >= nh), ret(60), H, 1)


@rb("V10", "投信在買、沒有人放空的強勢股", "一季漲幅前段、投信一個月買超、專業空頭幾乎沒有部位，抱 40 天。", "拆解：T03 在投信 20 日買超前 1/3 時 +18.9%（t 3.9），其餘 0～7%；買方有資金、賣方沒有反對意見。", "60 日漲幅前 20%、借券餘額 ÷ 均量 在這群最低 1/3、投信 20 日買超前 1/3、收盤 ≥ 一年高 90%", "2013-07-01")
def v10():
    return noshort()


def agm(days=10, q=.8, r=.5):
    x = L.sh(Y.dtc("sq"))
    S = np.zeros(G["C"].shape, bool)
    for t, j, _, why in Y.term():
        if "股東" in why and t >= days:
            S[t - days, j] = True
    return Sig(S & (pct(x) >= q) & (pct(ret(60)) >= r), x, days - 1)


@rb("V11", "股東會前的強制回補（只做在漲的）", "融券多、又在上漲的股票，股東會最後回補日前 10 個交易日買，回補日早盤賣。", "拆解：T09 在 60 日漲幅前 1/3 時最強（t 3.2），下跌的股票空頭在賺錢、早就分批補完；被套的才會擠到最後。", "融券餘額 ÷ 均量 前 20%、60 日漲幅前 50%；其他同 T09")
def v11():
    return agm()


# ------------------------------------------------------------------ 乙：放空假獲利
def junk(H=MH, q=.1, s=1.0, liq=2e8):
    x = qual()
    p = pct(x)
    return Sig(ms() & (p <= q) & (sq() <= s) & (G["val20"] >= liq) & Y.shortable(H), -x, H, 0, -1)


@rb("V12", "放空假獲利", "現金流差、毛利低、應計高的公司，每月放空最差的一成。", "拆解：T50 的報酬幾乎全部來自放空那邊（毛超額 +25%，t 3.8），做多那邊只有 +2%。", "T50 的放空那邊單獨做")
def v12():
    return junk()


@rb("V13", "放空假獲利＋營收沒有加速", "同 V12，但營收正在加速的不空。", "營收突然變好的爛公司最容易軋空。", "品質分數最低 15%、營收驚喜不在前 1/3")
def v13():
    return junk(q=.15, s=2 / 3)


@rb("V14", "營收連三月驚喜多、假獲利空", "做多第一輪留下的「營收連三月驚喜」，放空假獲利。", "兩邊的資訊來源不同（營收、現金流量表），而且大盤抵掉。", "多：T49 的多方；空：V12")
def v14():
    return LS(Y.t49().long, junk())


@rb("V15", "現金牛營收加速多、假獲利空", "做多 V02，放空 V12。", "多方要有現金撐又在加速，空方兩個都沒有。", "多：V02；空：V12")
def v15():
    return LS(cashrev(), junk())


@rb("V16", "慢漲有營收的多、假獲利空", "做多慢慢漲又有營收支持的，放空假獲利。", "拆解：T54 做多那邊在營收驚喜前 1/3 時 +21.7%（t 3.2）。", "多：60 日漲幅前 20%、上漲天數比例前 1/3、營收驚喜前 1/3；空：V12")
def v16():
    s = Y.t54().long
    return LS(Sig(s.S & (sq() >= 2 / 3), s.score, MH), junk())


@rb("V17", "低波動有營收的多、假獲利空", "做多 V05，放空 V12。", "兩邊都不靠大盤：低波動的 beta 低，放空的再抵掉剩下的。", "多：V05；空：V12")
def v17():
    return LS(calm(), junk())


@rb("V18", "投信買又沒人空的多、假獲利空", "做多 V10，放空 V12。", "多方看買賣雙方的部位，空方看財報，來源完全不同。", "多：V10；空：V12")
def v18():
    return LS(noshort(), junk())


# ------------------------------------------------------------------ 第 3 輪：消融後拿掉裝飾條件
@rb("W01", "營收加速＋賺現金＋近一年高", "V06 拿掉「強產業」：營收加速、賺現金、股價在高檔，抱到下個月公布。", "消融：拿掉產業條件後淨超額從 +12.7% 變 +16.0%（t 3.5），產業是裝飾；營收拿掉就剩 +1%，營收才是核心。", "營收驚喜前 30%、現金獲利前 50%、收盤 ≥ 一年高 85%；抱 23 天")
def w01():
    return indlead(k=99)


@rb("W02", "帶量創半年新高＋不貴", "V09 拿掉「窄幅整理」：帶量創 120 日新高、本益比不貴、營收沒變差，抱 40 天。", "消融：拿掉窄幅後從 +6.9% 變 +11.7%（t 3.9），盤整多久不重要；有獲利撐著的新高才重要。", "收盤創 120 日新高、量 ≥ 1.5 倍、離一年高 10% 內、益本比與營收驚喜都不在後 1/3；抱 40 天")
def w02():
    return box(w=1)


CANDS: list = []
