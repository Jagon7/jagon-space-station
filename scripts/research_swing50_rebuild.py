#!/usr/bin/env python3
"""
波段 50 想法（swing50）：破壞與重建的版本。只看樣本內（≤ 2019-12-31）的拆解（layers）改；全部版本一起算多重檢定
  第 2 輪（R2xx）：攻擊後發現純價格版（殘差動能、連續驚喜）拿掉最好 5% 的交易就不賺、回撤 −40% 以上；基本面沒撐住的那一半是雜訊 → 每一個都要有「獲利或營收」撐著，抱法用攻擊時兩側都穩的天數
  第 1 輪（R1xx）：拆解後發現「只有股價位階高、基本面真的變好、本益比不貴」的那部分有報酬；毛超額大但換手太快的改抱久一點
每個版本先寫概念，再寫規則；沒過的也留在這裡，不刪
CANDS：凍結進樣本外的名單（research_swing50_final.R），凍結前是空的
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import research_swing50_ideas as X
import research_swing50_lib as L
from research_swing50_ideas import I, memo
from research_swing50_lib import G, Sig, div, pct, ret, rs, sh

RB: list = []


def rb(id_, name, group, idea_, econ, rule, start="2012-06-01"):
    def deco(fn):
        RB.append(I(id_, name, group, idea_, econ, rule, fn, start))
        return fn
    return deco


@memo
def ep():
    """近四季 EPS ÷ 股價（財報截止日後才更新，金融股空白）"""
    e = pd.DataFrame(L.income()["eps"]).rolling(4, min_periods=4).sum().to_numpy()
    x = div(pd.DataFrame(X._qsig(e)).ffill(limit=90).to_numpy(), G["C"])
    return np.where(x > 0, x, np.nan)


@memo
def surlv():
    """最近一次營收驚喜，沿用到下個月公布"""
    return pd.DataFrame(X.rev_spread(X.sur())).ffill(limit=25).to_numpy()


@memo
def near():
    return div(G["AF"], X.hi(250))


@memo
def mchg():
    b_ = L.margin()["bal"]
    return div(b_, sh(b_, 20)) - 1


# ================================================================== 第 1 輪
def frog(H=40, top=.8, up=2 / 3, sq=None, eq=None):
    r60 = ret(60)
    t = pct(r60) >= top
    u = rs((G["r1"] > 0) * 1.0, 60, "mean")
    S = t & (pct(u, t & G["U"]) >= up)
    if sq is not None:
        S = S & (pct(surlv()) >= sq)
    if eq is not None:
        S = S & (pct(ep()) >= eq)
    return Sig(S, u, H)


def surp(H=20, q=.9, r250=None, eq=None, mq=None, r20max=None, nh=None):
    x = X.rev_spread(X.sur())
    S = pct(x) >= q
    if r250 is not None:
        S = S & (pct(ret(250)) >= r250)
    if eq is not None:
        S = S & (pct(ep()) >= eq)
    if mq is not None:
        S = S & (pct(mchg()) <= mq)
    if r20max is not None:
        S = S & (pct(ret(20)) <= r20max)
    if nh is not None:
        S = S & (near() >= nh)
    return Sig(S, x, H)


def pre(H=6, q=.9, nh=None, eq=None):
    s = X.s50()
    x = s.score
    S = s.S if q == .9 else pct(np.where(x > -1e17, x, np.nan)) >= q
    if nh is not None:
        S = S & (near() >= nh)
    if eq is not None:
        S = S & (pct(ep()) >= eq)
    return Sig(S, x, H)


@rb("R101", "慢漲＋營收真的變好", "重建1", "S14 只留最近營收驚喜在前半的。", "沒人注意的慢漲要有真的好消息在後面，才叫反應不足；沒有就只是漂移。", "S14 且最近一次營收驚喜 ≥ 中位數；抱 40 天")
def r101():
    return frog(sq=.5)


@rb("R102", "慢漲＋不貴", "重建1", "S14 只留本益比便宜的 1/3。", "慢漲後仍便宜，代表獲利跟得上股價，還有空間。", "S14 且近四季 EPS÷股價 前 1/3；抱 40 天", "2014-05-01")
def r102():
    return frog(eq=2 / 3)


@rb("R103", "營收驚喜＋股價沒有反駁", "重建1", "S45 只留一年漲幅前 2/3 的，抱 40 天。", "股價長期在跌還有營收驚喜，多半是低基期的假加速；抱久讓一次成本攤在兩個月。", "S45 且 250 日漲幅不在後 1/3；抱 40 天")
def r103():
    return surp(40, r250=1 / 3)


@rb("R104", "營收驚喜＋不貴", "重建1", "驚喜前 20%、本益比便宜 1/3，抱 40 天。", "便宜代表市場原本不期待，驚喜的修正空間大。", "驚喜前 20%、EPS÷股價 前 1/3；抱 40 天", "2014-05-01")
def r104():
    return surp(40, .8, eq=2 / 3)


@rb("R105", "營收驚喜＋融資沒追", "重建1", "驚喜前 20%、融資 20 天增幅在後 1/3。", "散戶還沒用融資追，消息還沒反映完，上面也沒有短線籌碼。", "驚喜前 20%、融資 20 日變化後 1/3；抱 20 天", "2013-04-01")
def r105():
    return surp(20, .8, mq=1 / 3)


@rb("R106", "便宜又在漲＋營收驚喜", "重建1", "S47 只留營收驚喜在前半的。", "便宜又漲的股票分兩種：獲利高峰的循環股和真的變好的；營收驚喜把後者挑出來。", "S47 且最近營收驚喜 ≥ 中位數；抱 40 天", "2014-05-01")
def r106():
    s = X.s47()
    return Sig(s.S & (pct(surlv()) >= .5), s.score, 40)


@rb("R107", "殘差動能＋一年高附近", "重建1", "S07 只留股價離一年高 10% 內的。", "離高點近代表上面沒有套牢賣壓，投資人又因為『已經很高』不敢買（錨定），反應更慢。", "S07 且收盤 ≥ 250 日高 × 0.9；抱 20 天")
def r107():
    s = X.s07()
    return Sig(s.S & (near() >= .9), s.score, 20)


@rb("R108", "收在最高＋已在漲", "重建1", "S12 只留 60 日漲幅前 1/3，抱 20 天。", "法人尾盤買單要在上升趨勢中才是建倉；下跌股收高只是護盤。抱久一點降低換手成本。", "S12 且 60 日漲幅前 1/3；抱 20 天")
def r108():
    s = X.s12()
    return Sig(s.S & (pct(ret(60)) >= 2 / 3), s.score, 20)


@rb("R109", "營收連續驚喜、月初買抱整月", "重建1", "S50 加一年高 85% 內，抱 20 天，吃公布前卡位和公布後反應兩段。", "公布前後兩段都是同一個資訊的反應，只抱 6 天成本太重。", "S50 且收盤 ≥ 250 日高 × 0.85；抱 20 天")
def r109():
    return pre(20, nh=.85)


@rb("R110", "營收連續驚喜＋不貴的公布前卡位", "重建1", "S50 只留本益比便宜 1/3，抱 6 天。", "便宜股公布前沒人先卡位，驚喜還沒被買走。", "近 3 月驚喜平均前 20%、EPS÷股價 前 1/3；月初買、抱 6 天", "2014-05-01")
def r110():
    return pre(6, .8, eq=2 / 3)


@rb("R111", "弱勢股急漲空，挑真的弱、抱 10 天", "重建1", "S64 只留 20 日漲幅後 1/3、離一年高 20% 以上，抱 10 天。", "離高點遠才有一層層套牢的人等解套；離高點近的急漲是突破，不能空。", "S64 且 20 日漲幅（到前一天）後 1/3、收盤 ≤ 250 日高 × 0.8；隔天開盤空、第 10 天收盤補")
def r111():
    s = X.s64()
    return Sig(s.S & (sh(pct(ret(20))) <= 1 / 3) & (near() <= .8), s.score, 10, 0, -1)


@rb("R112", "營收驚喜沒反應＋不貴、抱久", "重建1", "S46 只留便宜的，抱 40 天。", "沒反應又便宜，是真的沒人注意；反應要比 20 天久。", "驚喜前 20%、20 日報酬後 40%、EPS÷股價 前 1/3；抱 40 天", "2014-05-01")
def r112():
    return surp(40, .8, eq=2 / 3, r20max=.4)


# ================================================================== 第 2 輪
def resmom(H=20, nh=.9, sq=None, eq=None, q=.9):
    x = X.s07().score
    x = np.where(x > -1e17, x, np.nan)
    S = (pct(x) >= q) & (near() >= nh)
    if sq is not None:
        S = S & (pct(surlv()) >= sq)
    if eq is not None:
        S = S & (pct(ep()) >= eq)
    return Sig(S, x, H)


def valmom(H=40, eq=.7, r120=.8, sq=.5):
    x = ret(120)
    return Sig((pct(ep()) >= eq) & (pct(x) >= r120) & (pct(surlv()) >= sq), x, H)


def closehigh(H=10, q=.9, sq=.5, nh=.9):
    x = rs(div(G["C"] - G["L"], G["H"] - G["L"]), 20, "mean")
    return Sig((pct(x) >= q) & (pct(surlv()) >= sq) & (near() >= nh), x, H)


@rb("R201", "慢漲＋營收好＋不貴一半", "重建2", "R101 再要求本益比不在貴的那一半。", "慢漲、消息真、價格還沒過頭，三個條件各擋掉一種假訊號。", "S14、營收驚喜 ≥ 中位、EPS÷股價 ≥ 中位；抱 40 天", "2014-05-01")
def r201():
    return frog(sq=.5, eq=.5)


@rb("R202", "殘差動能＋一年高＋營收真的好", "重建2", "R107 只留營收驚喜在前半的。", "拿掉最好 5% 交易就不賺，表示一半是題材；要求營收撐著，把題材股濾掉。", "R107 且營收驚喜 ≥ 中位；抱 20 天")
def r202():
    return resmom(sq=.5)


@rb("R203", "營收驚喜＋融資沒追，抱 30 天", "重建2", "R105 抱 30 天，並排除一年跌幅大的。", "營收公布後反應要一個多月；長期下跌股的融資減少是認賠，不是還沒追。", "驚喜前 20%、融資 20 日變化後 1/3、250 日漲幅不在後 1/3；抱 30 天", "2013-04-01")
def r203():
    return surp(30, .8, r250=1 / 3, mq=1 / 3)


@rb("R204", "營收連續驚喜＋不貴一半、抱 30 天", "重建2", "R109 加上本益比不在貴的那一半、抱 30 天。", "連續驚喜的公司如果已經很貴，大家都知道了；不貴才還有人沒反應。", "R109 且 EPS÷股價 ≥ 中位；抱 30 天", "2014-05-01")
def r204():
    return pre(30, nh=.85, eq=.5)


@rb("R205", "收在最高＋營收好＋一年高", "重建2", "S12 只留營收驚喜前半、離一年高 10% 內的，抱 10 天。", "尾盤連續買單加上營收變好，才是法人建倉。", "S12、營收驚喜 ≥ 中位、收盤 ≥ 250 日高 × 0.9；抱 10 天")
def r205():
    return closehigh()


@rb("R206", "營收驚喜沒反應＋不貴，抱 60 天", "重建2", "R112 抱 60 天。", "沒人注意的股票反應要一整季，等到財報公布才被看到。", "R112；抱 60 天", "2014-05-01")
def r206():
    return surp(60, .8, eq=2 / 3, r20max=.4)


@rb("R207", "營收驚喜＋不貴＋股價沒有反駁", "重建2", "R104 再排除一年跌幅最大的 1/3。", "便宜又一直跌的是價值陷阱。", "驚喜前 20%、EPS÷股價 前 1/3、250 日漲幅不在後 1/3；抱 40 天", "2014-05-01")
def r207():
    return surp(40, .8, r250=1 / 3, eq=2 / 3)


@rb("R208", "獲利成長的動能（便宜又在漲放寬）", "重建2", "R106 把漲幅放寬到前 30%、本益比前 40%，看是不是切點剛好。", "如果是真的，條件放寬一點也該成立，而且檔數變多回撤會小。", "EPS÷股價 前 40%、120 日漲幅前 30%、營收驚喜前 30%；抱 40 天", "2014-05-01")
def r208():
    return valmom(eq=.6, r120=.7, sq=.7)


CANDS: list = []
