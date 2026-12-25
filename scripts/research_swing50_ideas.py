#!/usr/bin/env python3
"""
波段 50 想法（swing50）：62 個想法的規則與經濟意涵。2026-12-25 寫死、commit 之後才第一次看任何結果。
共同規定（避免偷偷調參數）：
  股池＝普通股、20 日均成交 ≥ 5,000 萬、收盤 ≥ 10 元、價格可信；連續型指標一律取股池前 10%（條件組合型才用前 20～30%）
  買賣時點見 research_swing50_lib；方向事先寫定，做反了就算失敗，不會事後翻過來
每個想法＝I(代號, 名稱, 類別, 交易想法, 經濟意涵, 規則, 函式)；函式回傳 Sig
"""
from __future__ import annotations

import bisect
import json
from collections import namedtuple
from datetime import date

import numpy as np
import pandas as pd

import research_swing50_lib as L
from research_swing50_lib import G, Sig, b, div, only_days, pct, ret, rs, sh, shb, z

I = namedtuple("I", "id name group idea econ rule fn start")
ALL: list = []


def idea(id_, name, group, idea_, econ, rule, start="2012-06-01"):
    def deco(fn):
        ALL.append(I(id_, name, group, idea_, econ, rule, fn, start))
        return fn
    return deco


_M: dict = {}


def memo(fn):
    def w(*a):
        k = (fn.__name__, a)
        if k not in _M:
            _M[k] = fn(*a)
        return _M[k]
    return w


# ------------------------------------------------------------------ 共用特徵
@memo
def body():
    return div(G["C"], G["O"]) - 1


@memo
def black60():
    """使用者公式 1：60 日收黑日的平均收黑幅度"""
    x = body()
    bk = np.where(np.isfinite(x), np.where(x < 0, -x, 0), np.nan)
    return div(rs(bk, 60), rs(np.where(np.isfinite(x), (x < 0) * 1.0, np.nan), 60))


@memo
def red60():
    x = body()
    rd = np.where(np.isfinite(x), np.where(x > 0, x, 0), np.nan)
    return div(rs(rd, 60), rs(np.where(np.isfinite(x), (x > 0) * 1.0, np.nan), 60))


@memo
def ma(n):
    return rs(G["A"], n, "mean")


@memo
def hi(n):
    return rs(G["A"], n, "max")


@memo
def excess():
    return G["r1"] - G["mkt"][:, None]


@memo
def beta120():
    m = np.repeat(G["mkt"][:, None], G["C"].shape[1], 1)
    m = np.where(np.isfinite(G["r1"]), m, np.nan)
    c = rs(G["r1"] * m, 120, "mean") - rs(G["r1"], 120, "mean") * rs(m, 120, "mean")
    return div(c, rs(m * m, 120, "mean") - rs(m, 120, "mean") ** 2)


@memo
def resid():
    return G["r1"] - sh(beta120()) * G["mkt"][:, None]


@memo
def is_(k, n):
    """法人 n 日買賣超 ÷ n 日成交量"""
    M = L.insti()
    return div(rs(M[k], n, "sum", n if n < 10 else n - 2), rs(M["vol"], n))   # 長窗容許缺 2 天（少數日子抓不到）


@memo
def cap():
    return L.shares()[0] * 1000 * G["C"]


@memo
def sur():
    """營收驚喜（月×股）：年增率 − 前 3 個月平均年增率，除以自己過去 12 個月年增率的標準差"""
    Y = L.revenue()["yoy"]
    p3 = pd.DataFrame(Y).shift(1).rolling(3, min_periods=3).mean().to_numpy()
    sd = pd.DataFrame(Y).shift(1).rolling(12, min_periods=8).std().to_numpy()
    return div(Y - p3, np.maximum(sd, 0.03))


@memo
def tw_ma(n):
    return pd.Series(G["TW"]).rolling(n).mean().to_numpy()


def rev_spread(M, width=1):
    return L.spread({t: M[i] for i, t in L.rev_days().items()}, width)


def third_wed(y, m):
    d = date(y, m, 1)
    return date(y, m, 1 + (2 - d.weekday()) % 7 + 14).isoformat()


def third_fri(y, m):
    d = date(y, m, 1)
    return date(y, m, 1 + (4 - d.weekday()) % 7 + 14).isoformat()


def on_or_before(d):
    """d 當天或之前最近的交易日；d 還沒到（超過資料最後一天）回 −1"""
    return bisect.bisect_right(G["days"], d) - 1 if d <= G["days"][-1] else -1


def ym():
    y0, y1 = int(G["days"][0][:4]), int(G["days"][-1][:4])
    return [(y, m) for y in range(y0, y1 + 1) for m in range(1, 13)]


# ================================================================== A 股性／橫斷面（使用者兩個黑K 的那種想法）
@idea("S01", "隔夜強股性", "股性", "有些股票長期都是晚上漲、白天不漲。買這種股性最強的一成，抱 20 天。",
      "買方是隔天開盤才下單的散戶與海外資金，客群固定，所以隔夜漲的股票會繼續隔夜漲（Lou-Polk-Skouras 的拔河現象）。當沖客不留倉、法人不追開盤，沒人去套利。客群換人就失效。",
      "過去 60 日隔夜超額報酬合計，股池前 10%；收盤買、抱 20 天、早盤賣")
def s01():
    x = rs(G["on"] - np.nanmean(np.where(G["U"], G["on"], np.nan), 1, keepdims=True), 60)
    return Sig(pct(x) >= .9, x, 20)


@idea("S02", "白天有人吸貨、晚上被倒", "股性", "日內一直漲、但隔夜不漲的股票，白天有人慢慢買。跟著買，抱 20 天。",
      "大資金要分批買，只能在盤中慢慢吃；散戶用隔夜消息把它開低，等於便宜賣給法人。拆單需要好幾週，所以會延續。買完就失效。",
      "60 日日內超額報酬合計前 10%，且隔夜合計在後 50%；抱 20 天")
def s02():
    idx = rs(G["id"] - np.nanmean(np.where(G["U"], G["id"], np.nan), 1, keepdims=True), 60)
    onx = rs(G["on"], 60)
    return Sig((pct(idx) >= .9) & (pct(onx) <= .5), idx, 20)


@idea("S03", "股性紅K（公式 1 的鏡像）", "股性", "公式 1 是『收黑幅度大的股票收紅後隔天回吐』。鏡像：收紅幅度大的股票收黑後，買進抱 5 天。",
      "波動大的股票短線過度反應，收黑那天是當沖客、停損單倒貨，提供流動性的人之後賺回來。大盤持續下跌時失效。",
      "60 日收紅日平均收紅幅度的組內 Z > 1，且當天收黑；抱 5 天")
def s03():
    x = z(red60())
    return Sig((x > 1) & (body() < 0), x, 5)


@idea("S04", "不愛收黑的股票難得收黑", "股性", "平常收黑幅度很小的穩定股，難得明顯收黑，買進抱 5 天。",
      "這類股票的持有人是長線資金，偶爾的賣壓多半是流動性需求，不是壞消息。真的有壞消息時失效。",
      "60 日平均收黑幅度的組內 Z < −0.8，且當天收黑幅度 ≥ 自己平均的 2 倍；抱 5 天")
def s04():
    k = black60()
    return Sig((z(k) < -.8) & (-body() >= 2 * k), -body() / k, 5)


@idea("S05", "強勢股單日急跌（公式 2 的鏡像）", "股性", "公式 2 是『弱勢股單日急漲隔天空』。鏡像：強勢股單日急跌，買進抱 5 天。",
      "20 日強勢代表有持續買盤，單日急跌多半是短線獲利了結或停損踩踏。趨勢真的反轉時失效。",
      "前 20 日平均報酬高於組內平均、當天報酬組內 Z < −1 且下跌；抱 5 天")
def s05():
    al = sh(rs(G["r1"], 20, "mean"))
    al = al - np.nanmean(np.where(G["U"], al, np.nan), 1, keepdims=True)
    q = z(G["r1"])
    return Sig((al > 0) & (q < -1) & (G["r1"] < 0), al, 5)


@idea("S06", "同月份季節性", "股性", "每年同一個月都比大盤強的股票，在那個月之前買進，抱一個月。",
      "營收淡旺季、股利與作帳時程每年重複，但投資人每年都低估（Heston-Sadka）。產業淡旺季改變就失效。",
      "過去 3～5 年『下個月』的平均超額報酬前 10%；月底買、抱 20 天", "2014-01-01")
def s06():
    me = L.month_ends()
    mk = [G["days"][i][:7] for i in me]
    AFm = G["AF"][me]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = AFm[1:] / AFm[:-1] - 1
    r = r - np.nanmean(np.where(G["U"][me][1:], r, np.nan), 1, keepdims=True)
    by = {m: r[i] for i, m in enumerate(mk[1:])}
    rows = {}
    for i in me:
        y, m = int(G["days"][i][:4]), int(G["days"][i][5:7]) + 1
        y, m = (y + 1, 1) if m == 13 else (y, m)
        h = [by[k] for k in (f"{y - q}-{m:02d}" for q in range(1, 6)) if k in by]
        if len(h) >= 3:
            h = np.array(h)
            rows[i] = np.where(np.isfinite(h).sum(0) >= 3, np.nanmean(h, 0), np.nan)
    x = L.spread(rows)
    return Sig(pct(x) >= .9, x, 20)


@idea("S07", "殘差動能", "股性", "把大盤漲跌扣掉之後，過去一年仍穩定上漲的股票，抱 20 天。",
      "一般動能的報酬有一半是賭大盤 beta，反轉時會崩。扣掉 beta 之後剩下公司自己的好消息，投資人反應太慢。個股題材退燒時失效。",
      "250 日（跳過最近 20 日）殘差報酬合計 ÷ 殘差標準差，前 10%；抱 20 天")
def s07():
    e = resid()
    x = sh(div(rs(e, 230), rs(e, 230, "std")), 20)
    return Sig(pct(x) >= .9, x, 20)


@idea("S08", "會補跳空缺口的股性", "股性", "有些股票開低之後常常補回來。這種股票今天開低又沒補，買進抱 5 天。",
      "開低是隔夜恐慌單，固定有人在低接（長線買盤）。今天沒補，買盤還會來。真的利空時失效。",
      "250 日內跳空 ≤ −1.5% 至少 8 次、當天補回比例前 20%；今天開低 ≤ −2% 且收盤沒補回；抱 5 天")
def s08():
    gd = b(G["on"] <= -.015)
    fill = gd & b(G["C"] >= G["REF"])
    n = sh(rs(gd * 1.0, 250))
    x = np.where(n >= 8, div(sh(rs(fill * 1.0, 250)), n), np.nan)
    return Sig((pct(x) >= .8) & (G["on"] <= -.02) & (G["C"] < G["REF"]), x, 5)


@idea("S09", "漲跟得多、跌跟得少", "股性", "大盤漲時跟漲多、大盤跌時跟跌少的股票，抱 20 天。",
      "下跌日有人護盤，代表籌碼在不急著賣的人手上；投資人只看總漲幅，沒注意到上下不對稱。大盤崩跌一起倒時失效。",
      "120 日上漲日 beta − 下跌日 beta，前 10%；抱 20 天")
def s09():
    m = np.where(np.isfinite(G["r1"]), G["mkt"][:, None], np.nan)

    def bt(sel):
        a, c = np.where(sel, G["r1"], np.nan), np.where(sel, m, np.nan)
        f = lambda q: rs(q, 120, "mean", 30)  # noqa: E731
        return div(f(a * c) - f(a) * f(c), f(c * c) - f(c) ** 2)
    x = bt(m > 0) - bt(m < 0)
    return Sig(pct(x) >= .9, x, 20)


@idea("S10", "量價背離", "股性", "價漲量縮、價跌量增（價和量負相關）的股票，抱 10 天。",
      "上漲不需要量，代表賣方少；下跌爆量，代表有人接。追量的散戶不會買這種。主力出貨末期的無量上漲時失效。",
      "20 日收盤與成交量的相關係數最低 10%；抱 10 天")
def s10():
    p, v = np.log(G["A"]), np.log(np.where(G["V"] > 0, G["V"], np.nan))
    v = np.where(np.isfinite(p), v, np.nan)
    c = rs(p * v, 20, "mean") - rs(p, 20, "mean") * rs(v, 20, "mean")
    x = div(c, rs(p, 20, "std") * rs(v, 20, "std"))
    return Sig(pct(x) <= .1, -x, 10)


@idea("S12", "常常收在最高附近", "股性", "過去 20 天平均收盤位置最靠近當天高點的股票，抱 10 天。",
      "法人用收盤價當績效基準，尾盤集中買，買盤會連續好幾天。法人買完就失效。",
      "20 日平均（收−低）÷（高−低）前 10%；抱 10 天")
def s12():
    x = rs(div(G["C"] - G["L"], G["H"] - G["L"]), 20, "mean")
    return Sig(pct(x) >= .9, x, 10)


@idea("S13", "上影線短的股性", "股性", "上影線（相對振幅）最短的股票，上面沒有人在倒貨，抱 20 天。",
      "長上影線是高檔有大單賣出的痕跡。上影線短，代表沒有大戶趁高賣。整理期沒成交時失效。",
      "20 日上影線合計 ÷ 20 日振幅合計，最低 10%；抱 20 天")
def s13():
    x = div(rs(G["H"] - np.maximum(G["O"], G["C"]), 20), rs(G["H"] - G["L"], 20))
    return Sig(pct(x) <= .1, -x, 20)


@idea("S14", "溫水煮青蛙的漲法", "股性", "60 天漲很多、但靠很多個小漲累積而不是幾根大漲的股票，抱 40 天。",
      "一次大漲大家都看到，馬上反映；每天漲一點沒人注意，反應不足（Frog in the Pan）。題材被媒體報導後失效。",
      "60 日漲幅前 20%，其中上漲天數比例再取前 1/3；抱 40 天")
def s14():
    r60 = ret(60)
    top = pct(r60) >= .8
    up = rs((G["r1"] > 0) * 1.0, 60, "mean")
    return Sig(top & (pct(up, top & G["U"]) >= 2 / 3), up, 40)


@idea("S16", "走自己的路", "股性", "跟大盤相關性最低、但在上漲的股票，抱 20 天。",
      "獨立上漲代表有自己的消息或買盤，不是資金行情；ETF 與程式交易不會去買。消息出完就失效。",
      "20 日與股池平均報酬的相關係數最低 10%，且 20 日上漲；抱 20 天")
def s16():
    m = np.where(np.isfinite(G["r1"]), G["mkt"][:, None], np.nan)
    c = rs(G["r1"] * m, 20, "mean") - rs(G["r1"], 20, "mean") * rs(m, 20, "mean")
    x = div(c, rs(G["r1"], 20, "std") * rs(m, 20, "std"))
    return Sig((pct(x) <= .1) & (ret(20) > 0), ret(20), 20)


# ================================================================== B 法人
@idea("S17", "投信第一天買", "法人", "投信 20 天沒碰過的股票，今天第一次明顯買進，跟著買抱 20 天。",
      "投信建倉要好幾週、還有同業跟進，第一天只買一小部分。中小型股胃納小，後面的買單會推價。投信買完或基金被贖回時失效。",
      "投信當天買超 ≥ 成交量 2%、前 20 日買賣超都是 0；隔天收盤買、抱 20 天")
def s17():
    t = L.insti()["t"]
    q = is_("t", 1)
    return Sig((q >= .02) & (sh(rs(np.abs(t), 20, "sum", 18)) == 0), q, 20, 1)


@idea("S18", "投信連續大買", "法人", "投信 5 天吃掉 10% 以上成交量，跟著抱 10 天。",
      "投信有持股比重目標，會一路買到滿；它的買單對價格不敏感。季底結帳時失效。",
      "投信 5 日買超 ÷ 5 日成交量 ≥ 10%；隔天收盤買、抱 10 天")
def s18():
    x = is_("t", 5)
    return Sig(x >= .10, x, 10, 1)


@idea("S19", "季底投信作帳", "法人", "季底前 15 個交易日，買這一季投信買最多的股票，抱到季底隔天早盤。",
      "投信按季排名，季底有動機推升自己重倉的股票。賣方是不知道時程的人。大家都提前卡位、或監理變嚴就失效。",
      "每季倒數第 15 個交易日：本季投信買超 ÷ 成交量 前 10%；抱到季底，下一季第一天開盤賣")
def s19():
    ends = [i for i in L.month_ends() if G["days"][i][5:7] in ("03", "06", "09", "12")]
    x = is_("t", 45)
    return Sig((pct(x) >= .9) & (x > 0) & only_days([e - 14 for e in ends]), x, 13, 1)


@idea("S20", "投信倒完貨", "法人", "投信連續大賣後停手、股價也止穩，買進抱 20 天。",
      "投信賣出常是換股或基金被贖回，不管價格。賣壓一停，被壓低的價格會回來。基本面真的變差時失效。",
      "投信 20 日賣超 ≥ 成交量 5%、最近 3 天不再賣超、3 天報酬 ≥ 0；抱 20 天")
def s20():
    x = is_("t", 20)
    return Sig((x <= -.05) & (is_("t", 3) >= 0) & (ret(3) >= 0), -x, 20, 1)


@idea("S21", "外資一直賣、股價不跌", "法人", "外資 10 天大賣但股價沒跌，代表有人全部接走，買進抱 20 天。",
      "外資賣多半是全球配置調整；能吸收而不跌，表示另一邊有更積極的買家。外資賣壓還沒完就失效。",
      "外資 10 日賣超 ≥ 成交量 10%、10 日報酬 ≥ 0；抱 20 天")
def s21():
    x = is_("f", 10)
    return Sig((x <= -.10) & (ret(10) >= 0), -x, 20, 1)


@idea("S22", "外資由賣轉買", "法人", "外資前 20 天還在賣，最近 5 天突然大買，抱 10 天。",
      "外資方向轉變會持續（大單拆很多天），轉折點最便宜。被動指數調整造成的一次性買單時失效。",
      "外資 5 日買超比率前 5%，且之前 20 日合計 ≤ 0；抱 10 天")
def s22():
    x = is_("f", 5)
    return Sig((pct(x) >= .95) & (sh(is_("f", 20), 5) <= 0), x, 10, 1)


@idea("S23", "外資投信第一次同買", "法人", "外資與投信同一天都明顯買超，而且前 5 天沒發生過，抱 10 天。",
      "兩群人研究流程獨立，同時看好比單一法人可靠；散戶看到隔天才跟。只是同一個指數調整時失效。",
      "當天外資、投信買超各 ≥ 成交量 3%，前 5 日沒有同時成立；抱 10 天")
def s23():
    x = (is_("f", 1) >= .03) & (is_("t", 1) >= .03)
    return Sig(x & ~b(sh(rs(x * 1.0, 5)) > 0), is_("f", 1) + is_("t", 1), 10, 1)


@idea("S24", "土洋對作跟投信", "法人", "投信大買、外資大賣的股票，跟投信，抱 20 天。",
      "中小型股投信研究比外資深；外資賣多半是調部位，等於便宜供貨給投信。大型股由外資定價時失效。",
      "10 日投信買超 ≥ 5%、外資賣超 ≥ 5% 成交量；抱 20 天")
def s24():
    a, c = is_("t", 10), is_("f", 10)
    return Sig((a >= .05) & (c <= -.05), a - c, 20, 1)


@idea("S25", "權證避險部位被倒光", "法人", "自營商避險部位大量賣出、股價也跌，買進抱 5 天。",
      "權證到期或散戶停損，券商必須賣掉避險股票，跟股價貴不貴無關，是機械式賣壓。賣完就回來。權證持續退場時失效。",
      "自營避險 3 日賣超 ≥ 成交量 5%、5 日報酬 < 0；抱 5 天", "2015-01-05")
def s25():
    x = is_("h", 3)
    return Sig((x <= -.05) & (ret(5) < 0), -x, 5, 1)


@idea("S26", "外資開始發現的冷門股", "法人", "外資持股低於 10%、但一個月內增加 1.5 個百分點，抱 40 天。",
      "外資從低持股開始建倉，要好幾個月；研究報告跟流動性改善在後面。一次性大股東移轉時失效。",
      "月底：外資持股 < 10%、比上月增加 ≥ 1.5 個百分點；隔天收盤買、抱 40 天")
def s26():
    f = L.shares()[1]                 # 已經往後移一天：t 看到的是前一個交易日為止公布的
    st = only_days([i + 1 for i in L.month_ends()])
    d = f - sh(f, 21)
    return Sig(st & (sh(f, 21) < 10) & (d >= 1.5), d, 40, 0)


@idea("S27", "大盤急殺日投信逆勢買", "法人", "加權當天跌 1.5% 以上時，投信還大買的股票，抱 10 天。",
      "急殺日大家一起賣，投信敢買代表研究員有把握；流動性折價加上資訊。大盤續崩時失效。",
      "加權當天 ≤ −1.5%、投信買超 ≥ 成交量 3%；抱 10 天")
def s27():
    tw = np.r_[0, G["TW"][1:] / G["TW"][:-1] - 1]
    x = is_("t", 1)
    return Sig((x >= .03) & (tw <= -.015)[:, None], x, 10, 1)


# ================================================================== C 融資 D 當沖比
@idea("S28", "漲很多卻沒人用融資", "散戶", "60 天漲幅前段、融資使用率卻最低的股票，抱 20 天。",
      "融資是散戶追高的燃料。漲了還沒人用融資，代表散戶還沒上車，也沒有斷頭賣壓。變熱門後失效。",
      "60 日漲幅前 20%，融資餘額 ÷ 股本 在股池後 20%；抱 20 天", "2013-04-01")
def s28():
    u = div(L.margin()["bal"], L.shares()[0])
    return Sig((pct(ret(60)) >= .8) & (pct(u) <= .2), ret(60), 20, 1)


@memo
def mcost():
    """估計融資平均成本：每天用（融資買進張數 × 當天收盤）更新"""
    M, A = L.margin(), G["AF"]
    c = np.full(A.shape, np.nan)
    cur = np.full(A.shape[1], np.nan)
    for t in range(len(A)):
        bal, buy = M["bal"][t], M["buy"][t]
        ok = np.isfinite(bal) & (bal > 0) & np.isfinite(A[t])
        w = np.where(ok, np.clip(np.nan_to_num(buy) / np.maximum(bal, 1), 0, 1), 0)
        cur = np.where(ok & ~np.isfinite(cur), A[t], cur * (1 - w) + np.where(ok, A[t], 0) * w)
        c[t] = cur
    return c


@idea("S29", "跌破估計追繳線後止跌", "散戶", "股價跌到估計融資成本的 78% 附近（整戶維持率約 130%），強制賣出後收紅，買進抱 10 天。",
      "維持率低於 130% 券商要追繳，隔兩天沒補就強制賣，賣方完全不看價格。賣完就沒賣壓。基本面崩壞時失效。",
      "收盤 ÷ 估計融資成本 5 日內跌破 0.80、融資 3 日減 ≥ 5%、當天收紅；抱 10 天", "2013-07-01")
def s29():
    q = div(G["AF"], mcost())
    bal = L.margin()["bal"]
    x = (rs(q, 5, "min") < .80) & (sh(q, 5) >= .80) & (div(bal, sh(bal, 3)) <= .95) & (G["r1"] > 0) & (bal >= 300)
    return Sig(x, -q, 10, 1)


@idea("S30", "短線客離場、股價沒掉", "散戶", "當沖比從五成掉到兩成五以下、股價還在高點附近，抱 20 天。",
      "短線客走了股價卻不跌，代表真正的持有人不賣，之後的浮額變少。只是沒人要的冷卻時失效。",
      "5 日平均當沖比 ≤ 25%、20 天前 ≥ 45%、收盤 ≥ 60 日高點的 90%；抱 20 天", "2014-06-01")
def s30():
    d5 = rs(L.dtr(), 5, "mean", 3)
    return Sig((d5 <= .25) & (sh(d5, 20) >= .45) & (G["A"] >= .9 * hi(60)), sh(d5, 20) - d5, 20, 1)


@idea("S31", "沒有短線客的回檔", "散戶", "低當沖比的上升股，5 天回檔 5% 以上，買進抱 10 天。",
      "當沖客少，回檔就不是短線停損踩踏造成，而是長線資金調節，價格比較快回到趨勢。趨勢結束時失效。",
      "20 日平均當沖比 < 20%、60 日漲幅前 30%、5 日報酬 ≤ −5%；抱 10 天", "2014-06-01")
def s31():
    return Sig((rs(L.dtr(), 20, "mean", 10) < .2) & (pct(ret(60)) >= .7) & (ret(5) <= -.05), -ret(5), 10, 1)


# ================================================================== E 制度與規則
@idea("S32", "減資恢復買賣", "制度", "減資後恢復買賣，隔天買進抱 20 天。",
      "停牌期間沒辦法賣，恢復當天積壓的賣單一次倒出；股數變少、每股淨值變高，之後賣壓消失。減資後繼續虧損時失效。",
      "恢復買賣日的下一個交易日收盤買；抱 20 天")
def s32():
    E = np.zeros(G["C"].shape, bool)
    doc = L._gz(L.SW / "redu.json.gz")
    import re
    for gs in doc.values():
        for g in gs:
            for r in g["rows"]:
                m = re.search(r"(\d{2,3})/?(\d{2})/?(\d{2})$", str(r[0]).strip())
                j = G["ci"].get(str(r[1]).strip())
                if m and j is not None:
                    t = bisect.bisect_left(G["days"], f"{int(m[1]) + 1911}-{m[2]}-{m[3]}") + 1
                    if t < len(E):
                        E[t, j] = True
    return Sig(E, -ret(1), 20)


@idea("S33", "除息前卡位、不參加除息", "制度", "殖利率 4% 以上的股票，除息前 9 個交易日買，除息前一天早盤賣。",
      "想領股利的人和高股息資金在除息前買進；除息日期依規定要提前公告，買盤可以預期。棄息賣壓提早出現時失效。",
      "除權息率 ≥ 4%；除息日前 9 個交易日收盤買、除息前一天開盤賣")
def s33():
    y = 1 - div(G["REF"], sh(L.ff(G["C"])))
    y = np.where((y > .001) & (y < .4), y, np.nan)
    return Sig(sh(y, -9) >= .04, sh(y, -9), 7)


@idea("S34", "注意股警報解除", "制度", "10 天內被列注意 3 次以上、之後 10 天都沒再被列也沒被處置，股價還在高檔，買進抱 10 天。",
      "投資人怕被處置（分盤撮合、不能當沖）先賣或不敢買；警報解除後買盤回來。題材已過時失效。",
      "前 11～20 日列注意 ≥ 3 次、近 10 日 0 次、近 20 日沒處置、收盤 ≥ 20 日高點的 85%；抱 10 天")
def s34():
    N_, DP = np.zeros(G["C"].shape), np.zeros(G["C"].shape)
    for mk, c, d in L._gz(L.SW / "notice.json.gz"):
        t, j = G["di"].get(d), G["ci"].get(c)
        if t is not None and j is not None:
            N_[t, j] = 1
    for r in json.loads((L.D / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]:
        j = G["ci"].get(r[1])
        if j is not None and r[3] <= G["days"][-1]:
            a, e = bisect.bisect_left(G["days"], r[3]), bisect.bisect_right(G["days"], r[4])
            DP[a:e, j] = 1
    n10 = rs(N_, 10)
    x = (sh(n10, 10) >= 3) & (n10 == 0) & (rs(DP, 20) == 0) & (G["A"] >= .85 * rs(G["A"], 20, "max"))
    return Sig(x & ~shb(x), sh(n10, 10), 10)


@idea("S35", "指數調整日尾盤被倒", "制度", "MSCI、富時指數調整生效日，爆量收低的股票，收盤買、抱 5 天。",
      "指數基金必須在生效日收盤前賣完，只求貼近收盤價，不在乎賣多低。這是純價格壓力，幾天內回補。基本面同時轉壞時失效。",
      "MSCI（2、5、8、11 月最後交易日）與富時（3、6、9、12 月第三個星期五）：成交值 ≥ 2.5 倍均量、跌 ≥ 2%、收在當日區間下 30%；抱 5 天")
def s35():
    ev = [i for i in L.month_ends() if G["days"][i][5:7] in ("02", "05", "08", "11")]
    ev += [on_or_before(third_fri(y, m)) for y, m in ym() if m in (3, 6, 9, 12)]
    v = div(G["VAL"], sh(G["val20"]))
    clv = div(G["C"] - G["L"], G["H"] - G["L"])
    return Sig(only_days(ev) & (v >= 2.5) & (G["r1"] <= -.02) & (clv <= .3), v, 5)


@idea("S36", "市值衝進指數門檻", "制度", "市值排名剛衝進前 50 或前 150，買在季度審核前，抱到生效日。",
      "0050、0051 依市值排名換股，納入後指數基金必須買。排名事先算得出來，買在被動買盤之前。大家都先買時失效。",
      "2、5、8、11 月底：市值排名 ≤ 50（或 ≤ 150），前 3 個月底都在門檻外；抱 14 天")
def s36():
    c = cap()
    rk = pd.DataFrame(-np.where(np.isfinite(c), c, np.nan)).rank(axis=1).to_numpy()
    me = L.month_ends()
    X, sc = np.zeros(c.shape, bool), np.full(c.shape, np.nan)
    for k in range(3, len(me)):
        t = me[k]
        if G["days"][t][5:7] not in ("02", "05", "08", "11"):
            continue
        for th in (50, 150):
            x = (rk[t] <= th) & np.all([rk[me[k - q]] > th for q in (1, 2, 3)], 0)
            X[t] |= x
            sc[t] = np.where(x, th - rk[t], sc[t])
    return Sig(X, sc, 14)


@idea("S37", "結算日權值股被壓", "制度", "台指期結算日，跌得比大盤多 1% 以上的權值股，收盤買、抱 5 天。",
      "期貨結算用最後 30 分鐘均價，有部位的人有動機壓權值股；結算後壓力消失。真的有利空時失效。",
      "每月第三個星期三：市值前 50、當天跌 ≥ 1.5% 且比加權多跌 ≥ 1 個百分點；抱 5 天")
def s37():
    ev = [on_or_before(third_wed(y, m)) for y, m in ym()]
    rk = pd.DataFrame(-cap()).rank(axis=1).to_numpy()
    tw = np.r_[0, G["TW"][1:] / G["TW"][:-1] - 1][:, None]
    return Sig(only_days(ev) & (rk <= 50) & (G["r1"] <= -.015) & (G["r1"] - tw <= -.01), -G["r1"], 5)


@idea("S38", "長假前融資先跑", "制度", "連假前最後一天，融資重、前 5 天跌最多的股票，收盤買、抱 5 天。",
      "融資戶怕長假期間出事又要付利息，假期前被迫降部位；假期後沒事就買回來。假期間真的出事時失效。",
      "休市 ≥ 4 天前的最後交易日；融資使用率前 30%、5 日報酬後 10%；抱 5 天", "2013-04-01")
def s38():
    ds = [date.fromisoformat(x) for x in G["days"]]
    ev = [i for i in range(len(ds) - 1) if (ds[i + 1] - ds[i]).days >= 5]
    u = sh(div(L.margin()["bal"], L.shares()[0]))
    return Sig(only_days(ev) & (pct(u) >= .7) & (pct(ret(5)) <= .1), -ret(5), 5)


@memo
def age():
    """上市櫃後第幾個交易日（資料一開始就有的不算）"""
    f = np.isfinite(G["C"])
    a = np.where(f, np.cumsum(f, 0), 0).astype(float)
    return np.where(f[:20].any(0)[None, :], np.nan, a)


@idea("S39", "上市滿一年解禁後", "制度", "新上市股滿一年、大股東集保全部解禁兩週後，買進抱 40 天。",
      "強制集保的股票滿一年可以全部賣，市場會提前壓低；賣壓出清後回升。大股東持續賣時失效。",
      "上市櫃第 260 個交易日收盤買；抱 40 天")
def s39():
    return Sig(age() == 260, -ret(60), 40)


@idea("S40", "新股開放融資", "制度", "上市滿 6 個月第一天可以融資，跟著買抱 20 天。",
      "開放信用交易等於多了一群可以用槓桿的買家。但同時也開放放空，若股價已高估，反而會跌。",
      "第一次出現融資餘額的那天（已上市 ≥ 100 個交易日）；隔天收盤買、抱 20 天", "2013-07-01")
def s40():
    has = L.margin()["bal"] > 0
    first = has & (np.cumsum(has, 0) == 1)
    return Sig(first & (age() >= 100), ret(20), 20, 1)


# ================================================================== F 基本面
def _qsig(x, width=1):
    return L.spread({t: np.where(L.fin_mask()[0], np.nan, x[i]) for i, t in L.q_days().items()}, width)


@idea("S41", "財報驚喜漂移", "基本面", "單季 EPS 比去年同季增加最多（除以股價）的一成，財報截止日後買，抱 40 天。",
      "散戶只看新聞標題，法人調整預估要好幾週，股價反應不足（盈餘公告後漂移）。景氣高峰、獲利是一次性時失效。",
      "（單季 EPS − 去年同季）÷ 股價 前 10%；截止日後第一個交易日收盤買、抱 40 天", "2014-05-01")
def s41():
    e = L.income()["eps"]
    d = np.vstack([np.full((4, e.shape[1]), np.nan), e[4:] - e[:-4]])
    x = div(_qsig(d), G["C"])
    return Sig(pct(x) >= .9, x, 40)


@idea("S42", "毛利率帶頭的成長", "基本面", "營收成長 10% 以上、毛利率年增最多、營益率也上升的公司，抱 40 天。",
      "毛利率上升代表有定價權或產品組合改善，比營收成長更持久，但要看財報才知道，散戶只看營收。原料跌價的一次性好處時失效。",
      "單季營收年增 ≥ 10%、營益率年增 > 0、毛利率年增前 20%；抱 40 天", "2014-05-01")
def s42():
    q = L.income()
    lag = lambda x: np.vstack([np.full((4, x.shape[1]), np.nan), x[:-4]])  # noqa: E731
    gm, om = div(q["gp"], q["rev"]), div(q["op"], q["rev"])
    dg, do, rg = gm - lag(gm), om - lag(om), div(q["rev"], lag(q["rev"])) - 1
    x = _qsig(np.where((rg >= .1) & (do > 0), dg, np.nan))
    base = _qsig(dg)
    return Sig((pct(base) >= .8) & np.isfinite(x), x, 40)


@idea("S43", "轉虧為盈", "基本面", "連兩季虧損後第一季賺錢，財報截止日後買，抱 40 天。",
      "很多法人規定不能買虧損公司，轉盈後才進得了股池；散戶也還記得它是爛公司。業外一次性獲利時失效。",
      "前兩季單季 EPS < 0、最新季 > 0 且營業利益 > 0；抱 40 天", "2014-05-01")
def s43():
    q = L.income()
    e = q["eps"]
    p1, p2 = (np.vstack([np.full((k, e.shape[1]), np.nan), e[:-k]]) for k in (1, 2))
    x = _qsig(np.where((e > 0) & (q["op"] > 0) & (p1 < 0) & (p2 < 0), e, np.nan))
    return Sig(np.isfinite(x), div(x, G["C"]), 40)


@idea("S44", "營收第一次創三年新高", "基本面", "單月營收創 36 個月新高、而且過去 11 個月都沒創過，抱 20 天。",
      "跳出過去的營運區間，代表新產品或新產能；投資人還用舊的營收水準估價。一次性認列（營建、專案）時失效。",
      "單月營收 > 前 36 個月最高，且前 11 個月沒有任何一個月創高；截止日後買、抱 20 天", "2014-02-01")
def s44():
    R = L.revenue()["rev"]
    df = pd.DataFrame(R)
    rec = R > df.shift(1).rolling(36, min_periods=30).max().to_numpy()
    old = pd.DataFrame(rec * 1.0).shift(1).rolling(11, min_periods=1).sum().to_numpy()
    x = rev_spread(np.where(rec & (old == 0), np.nan_to_num(sur()), np.nan))
    return Sig(np.isfinite(x), x, 20)


@idea("S45", "營收驚喜", "基本面", "營收年增率比自己前三個月突然加速最多的一成，抱 20 天。",
      "台灣每月公布營收，是全世界少見的高頻基本面資料；散戶只看年增率高低，不看『比預期多多少』。基期造成的假加速時失效。",
      "（本月年增 − 前 3 月平均年增）÷ 自己 12 個月年增標準差，前 10%；截止日後買、抱 20 天")
def s45():
    x = rev_spread(sur())
    return Sig(pct(x) >= .9, x, 20)


@idea("S46", "營收驚喜但股價沒反應", "基本面", "營收驚喜前 20%，但過去 20 天股價表現在後 40%，抱 20 天。",
      "好消息出來了股價沒動，是投資人沒注意到，不是已經反映。股價不動其實是知道更壞的消息時失效。",
      "營收驚喜前 20%、20 日報酬後 40%；截止日後買、抱 20 天")
def s46():
    x = rev_spread(sur())
    return Sig((pct(x) >= .8) & (pct(ret(20)) <= .4), x, 20)


@idea("S47", "便宜又在漲", "基本面", "近四季本益比便宜、半年漲幅也在前段的股票，抱 40 天。",
      "便宜股單獨買會踩到價值陷阱；股價開始漲代表有人確認過。價值與動能互補。景氣循環股在獲利高峰看起來最便宜時失效。",
      "近四季 EPS ÷ 股價 前 30%、120 日漲幅前 20%；抱 40 天", "2014-05-01")
def s47():
    e = pd.DataFrame(L.income()["eps"]).rolling(4, min_periods=4).sum().to_numpy()
    x = div(pd.DataFrame(_qsig(e)).ffill(limit=90).to_numpy(), G["C"])
    return Sig((pct(x) >= .7) & (x > 0) & (pct(ret(120)) >= .8), ret(120), 40)


@idea("S48", "財報公布前卡位", "基本面", "這一季三個月營收加起來成長加速最多的公司，財報截止日前 11 天買，截止日後賣。",
      "月營收早就公布，季獲利大致算得出來，但很多人等到財報出來才買。毛利率意外下滑時失效。",
      "單季營收年增率 − 上一季年增率 前 10%；截止日前 11 個交易日買、抱 10 天")
def s48():
    rv = L.revenue()
    ms, R, Y = rv["months"], rv["rev"], rv["yoy"]
    base = div(R, 1 + Y)
    ix, ds, rows = {m: i for i, m in enumerate(ms)}, G["days"], {}

    def qy(y, q):
        k = [ix.get(f"{y}-{m:02d}") for m in range(q * 3 - 2, q * 3 + 1)]
        return None if None in k else div(R[k].sum(0), base[k].sum(0)) - 1
    for y in range(int(ds[0][:4]), int(ds[-1][:4]) + 1):
        for q, dl in ((1, f"{y}-05-15"), (2, f"{y}-08-14"), (3, f"{y}-11-14"), (4, f"{y + 1}-03-31")):
            a, c = qy(y, q), qy(y, q - 1) if q > 1 else qy(y - 1, 4)
            t = bisect.bisect_left(ds, dl) - 11
            if a is None or c is None or t < 0 or t + 11 >= len(ds) and dl > ds[-1]:
                continue
            rows[t] = a - c
    x = L.spread(rows)
    return Sig(pct(x) >= .9, x, 10)


@idea("S49", "高殖利率", "基本面", "過去一年配息 ÷ 股價最高的一成，每月底換，抱 20 天。",
      "存股族與高股息資金長期買；高配息公司現金流真實。獲利衰退、配息要砍時失效。",
      "近 250 日除權息率合計前 10%（月底選）；抱 20 天")
def s49():
    y = 1 - div(G["REF"], sh(L.ff(G["C"])))
    y = np.where((y > .001) & (y < .4), y, 0)
    x = np.where(rs(y, 250) > 0, rs(y, 250), np.nan)
    return Sig((pct(x) >= .9) & only_days(L.month_ends()), x, 20)


@idea("S50", "營收公布前卡位", "基本面", "過去三個月營收都驚喜的公司，月初第一天買，抱到公布截止日前。",
      "營收成長有慣性，連續驚喜的公司下個月常常又驚喜；消息靈通的人會在 10 日前先買。基期轉高時失效。",
      "近 3 個月營收驚喜平均前 10%；每月第一個交易日收盤買、抱 6 天")
def s50():
    m3 = pd.DataFrame(sur()).rolling(3, min_periods=3).mean().to_numpy()
    rd, rows = L.rev_days(), {}
    eff = sorted((t, i) for i, t in rd.items())
    for s in L.month_starts():
        k = [i for t, i in eff if t <= s]
        if k:
            rows[s] = m3[k[-1]]
    x = L.spread(rows)
    return Sig(pct(x) >= .9, x, 6)


@idea("S51", "同業營收外溢", "基本面", "同產業其他公司營收普遍驚喜、自己股價卻落後同業，抱 20 天。",
      "同業的好營收是需求變好的訊號，但市場只反應公布的那一家。落後是因為公司自己有問題時失效。",
      "同產業其他公司平均營收驚喜前 20%、自己 20 日報酬低於同業平均；截止日後買、抱 20 天")
def s51():
    rv, x = L.revenue(), sur()
    ind = np.array([rv["ind"].get(c, "") for c in G["codes"]])
    P_, R20 = np.full(x.shape, np.nan), ret(20)
    peer = np.full(R20.shape, np.nan)
    for g in set(ind) - {""}:
        k = np.flatnonzero(ind == g)
        if len(k) < 8:
            continue
        s, n = np.nansum(x[:, k], 1, keepdims=True), np.isfinite(x[:, k]).sum(1, keepdims=True)
        own = np.isfinite(x[:, k])
        P_[:, k] = div(s - np.nan_to_num(x[:, k]), n - own)
        peer[:, k] = np.nanmean(np.where(G["U"][:, k], R20[:, k], np.nan), 1, keepdims=True)
    q = rev_spread(P_)
    return Sig((pct(q) >= .8) & (R20 < peer), q - 0, 20)


# ================================================================== G 價量型態、網絡、心理
@idea("S52", "縮量超跌的大型股", "價量", "成交值 3 億以上、5 天跌最多但量縮的股票，抱 5 天。",
      "量縮下跌代表沒有新消息、只是買方缺席，提供流動性的人賺補償。無量陰跌其實是慢性利空時失效。",
      "5 日報酬後 10%、5 日均量 < 60 日均量的 80%、20 日均成交 ≥ 3 億；抱 5 天")
def s52():
    return Sig((pct(ret(5)) <= .1) & (div(rs(G["V"], 5, "mean"), rs(G["V"], 60, "mean")) < .8) & (G["val20"] >= 3e8), -ret(5), 5)


@idea("S53", "剛開始被注意", "價量", "成交值排名從 300 名外衝進前 100、但 5 天漲跌不到 10%，抱 10 天。",
      "資金先進場、價格還沒動，代表有人在換手吸貨；散戶看漲幅排行，還沒看到它。出貨換手時失效。",
      "5 日成交值排名 ≤ 100、60 日平均排名 ≥ 300、|5 日報酬| < 10%；抱 10 天")
def s53():
    rk = pd.DataFrame(-rs(G["VAL"], 5, "mean")).rank(axis=1).to_numpy()
    r60 = sh(rs(rk, 60, "mean"), 5)
    return Sig((rk <= 100) & (r60 >= 300) & (np.abs(ret(5)) < .1), r60 - rk, 10)


@idea("S54", "大跌後的抗跌領頭羊", "價量", "加權從高點跌 7% 以上後重新站上月線那天，買離半年高點 5% 內的股票，抱 40 天。",
      "大盤修正時還撐在高點，代表有人不計成本承接；大盤止穩後這些買家會繼續買。假反彈時失效。",
      "近 20 日加權曾比 60 日高點低 7% 以上、今天收盤由下往上穿過 20 日線；個股離 120 日高 5% 內；抱 40 天")
def s54():
    tw = G["TW"]
    dd = tw / pd.Series(tw).rolling(60, min_periods=40).max().to_numpy() - 1
    m = tw_ma(20)
    c = (pd.Series(dd).rolling(20, min_periods=5).min().to_numpy() <= -.07) & (tw > m) & (np.r_[np.nan, tw[:-1]] <= np.r_[np.nan, m[:-1]])
    return Sig(b(c)[:, None] & (G["A"] >= .95 * hi(120)), ret(60), 40)


@idea("S55", "跳空三天不補", "價量", "帶量跳空 3% 以上、三天都沒回補缺口，買進抱 20 天。",
      "缺口是新消息重新定價；三天沒補代表獲利了結的賣單都被吃掉，沒趕上的人之後要追。消息被推翻時失效。",
      "三天前開盤跳空 ≥ 3%、當天量 ≥ 2 倍均量，之後最低價都高於缺口下緣；抱 20 天")
def s55():
    g = b(G["on"] >= .03) & b(G["V"] >= 2 * sh(G["v20"]))
    LA, base = G["L"] * G["K"], sh(G["AF"])
    lo = rs(LA, 4, "min", 3)
    return Sig(shb(g, 3) & (lo > sh(base, 3)), sh(G["on"], 3), 20)


@idea("S56", "漲停後三天縮量整理", "價量", "漲停後三天量縮、不跌破漲停那天的中間價，買進抱 10 天。",
      "漲停那天買的人三天都不賣，浮額沉澱；沒買到的人還在等。題材一日行情時失效。",
      "三天前收漲停；之後每天量 < 漲停日的 60%、最低價 ≥ 漲停日實體中點、今天收盤 ≤ 漲停收盤 +3%；抱 10 天")
def s56():
    lu = b(G["C"] >= G["lu"])
    mid = sh((G["O"] + G["C"]) / 2 * G["K"], 3)
    x = shb(lu, 3) & (rs(G["L"] * G["K"], 3, "min", 3) >= mid) & (rs(G["V"], 3, "max", 3) < .6 * sh(G["V"], 3)) & (G["AF"] <= 1.03 * sh(G["AF"], 3))
    return Sig(x, -div(rs(G["V"], 3, "mean", 3), sh(G["V"], 3)), 10)


@idea("S57", "漲了卻沒人理", "價量", "半年漲 10% 以上，但最近成交量降到一年均量的最低一成，抱 40 天。",
      "沒人注意的上漲還沒被追價；流動性折價加上反應不足。流動性一直枯竭、出不掉時失效。",
      "20 日均量 ÷ 250 日均量 最低 10%、120 日漲幅 > 10%；抱 40 天")
def s57():
    x = div(G["v20"], rs(G["V"], 250, "mean"))
    return Sig((pct(x) <= .1) & (ret(120) > .1), -x, 40)


@idea("S58", "跌破年線的假跌破", "價量", "長期在年線上的股票跌破年線、5 天內又站回來，買進抱 20 天。",
      "年線是很多人的停損點，跌破時停損單一次出清；站回來代表賣完了，停損的人還得追回。真的轉空時失效。",
      "前 60 日 ≥ 90% 的日子在 250 日線上；最近 1～5 天收在線下、今天站回；抱 20 天")
def s58():
    ab = np.where(np.isfinite(ma(250)), (G["A"] > ma(250)) * 1.0, np.nan)
    n5 = rs(1 - sh(ab), 5, "sum", 4)
    x = (ab == 1) & (sh(ab) == 0) & (n5 >= 1) & (n5 <= 5) & (sh(rs(ab, 60, "mean"), 6) >= .9)
    return Sig(x, ret(120), 20)


@idea("S59", "落單的同伴", "價量", "跟平常走勢最像的 10 檔比，10 天內落後最多、而且沒有爆量，抱 10 天。",
      "同伴沒跌、自己沒消息卻落後，多半是單一大戶賣出的流動性衝擊，之後收斂。落後是因為有自己的壞消息時失效。",
      "10 日報酬 − 同伴（120 日相關最高的 10 檔，每月重算）平均，除以自己殘差波動，後 5%；同伴 ≥ 0、量 < 1.5 倍；抱 10 天")
def s59():
    X = np.nan_to_num(resid())
    X = np.clip(X, -.1, .1)
    R10, peer = ret(10), np.full(G["C"].shape, np.nan)
    me = [i for i in L.month_ends() if i >= 200]
    for a, e in zip(me, me[1:] + [len(X) - 1]):
        u = np.flatnonzero(G["U"][a] & (np.isfinite(G["C"][a - 119:a + 1]).mean(0) > .9))
        W = X[a - 119:a + 1][:, u]
        W = (W - W.mean(0)) / np.maximum(W.std(0), 1e-9)
        C_ = W.T @ W / 120
        np.fill_diagonal(C_, -9)
        k = np.argpartition(-C_, 10, 1)[:, :10]
        Q = R10[a + 1:e + 1][:, u]
        if not len(Q):
            continue
        pr = np.full((e - a, G["C"].shape[1]), np.nan)
        pr[:, u] = np.nanmean(Q[:, k], 2)
        peer[a + 1:e + 1] = pr
    x = div(R10 - peer, rs(resid(), 60, "std"))
    vr = div(rs(G["V"], 10, "mean"), rs(G["V"], 60, "mean"))
    return Sig((pct(x) <= .05) & (peer >= 0) & (vr < 1.5), -x, 10)


@idea("S60", "第一次站上整數大關", "價量", "股價一年來第一次站上 50、100、500、1000 元，抱 20 天。",
      "整數是散戶的心理關卡，也是升降單位改變的地方；關卡前掛滿賣單，站上去代表賣單吃完。法人不看整數，所以沒人套利。",
      "原始收盤第一次（250 日內）站上 50／100／500／1000 元；抱 20 天")
def s60():
    mx = sh(rs(G["C"], 250, "max", 200))
    x = np.zeros(mx.shape, bool)
    for lv in (50, 100, 500, 1000):
        x |= (G["C"] >= lv) & (mx < lv)
    return Sig(x, ret(60), 20)


# ================================================================== K 放空（隔天開盤空、第 H 天收盤補；股池 20 日均成交 ≥ 2 億，比較可能有股期或券）
def big():
    return G["val20"] >= 2e8


@idea("S61", "季初投信結帳空", "放空", "上一季投信買最多的股票，新一季第一天之後放空 10 天。",
      "季底作帳結束，投信換股結帳，最擁擠的重倉股賣壓最大。投信持續被申購、繼續加碼時失效。",
      "每季第一個交易日：前 45 日投信買超比率前 10%；隔天開盤空、第 10 天收盤補")
def s61():
    st = [i for i in L.month_starts() if G["days"][i][5:7] in ("01", "04", "07", "10")]
    x = is_("t", 45)
    return Sig(only_days(st) & (pct(x) >= .9) & (x > 0) & big(), x, 10, 1, -1)


@idea("S62", "權證避險買盤退場空", "放空", "權證避險買盤推升的急漲股，放空 5 天。",
      "散戶買權證，券商要買現股避險，把股價推高；散戶賣權證時券商反過來賣。這種買盤一定會反轉。真的有利多時失效。",
      "自營避險 3 日買超 ≥ 成交量 5%、5 日漲 ≥ 10%；隔天開盤空、第 5 天收盤補", "2015-01-05")
def s62():
    x = is_("h", 3)
    return Sig((x >= .05) & (ret(5) >= .1) & big(), x, 5, 1, -1)


@idea("S63", "股性黑K 波段空（公式 1 抱 5 天）", "放空", "使用者公式 1 的訊號，不當沖，改成抱 5 天。",
      "如果回吐是追高的人慢慢認賠，跌勢會延續好幾天；如果只是當天流動性，抱久沒有用。這個測試分得出來。",
      "60 日收黑幅度組內 Z > 1 且當天收紅；隔天開盤空、第 5 天收盤補")
def s63():
    x = z(black60())
    return Sig((x > 1) & (body() > 0) & big(), x, 5, 0, -1)


@idea("S64", "弱勢股急漲波段空（公式 2 抱 5 天）", "放空", "使用者公式 2 的訊號，不當沖，改成抱 5 天。",
      "弱勢股反彈是套牢的人等著解套賣出的地方，賣壓會持續幾天。真的轉強時失效。",
      "前 20 日平均報酬低於組內平均、當天報酬組內 Z > 1；隔天開盤空、第 5 天收盤補")
def s64():
    al = sh(rs(G["r1"], 20, "mean"))
    al = al - np.nanmean(np.where(G["U"], al, np.nan), 1, keepdims=True)
    q = z(G["r1"])
    return Sig((al < 0) & (q > 1) & (G["r1"] > 0) & big(), q, 5, 0, -1)
