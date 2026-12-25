"""
當沖 50 想法的登記表（research_dt50.py 用）。每個想法只有一組規則、一個方向；2026-12-25 看結果之前寫死
X：共用陣列（T×檔），r1 當天漲跌、on 隔夜跳空、intr 開→收、us／ls 上下影線、rng 振幅、red／black、vr20 量比（÷ 前 20 日均量）、pool 股池、zs 橫斷面 Z
fn() 回傳 (T+1 要不要做, 分數)；分數大的優先。算的時候只能用 T 日收盤（或當晚公布）的資料＋T+1 開盤價
"""
from __future__ import annotations

import bisect
import json
from datetime import date

import numpy as np
import pandas as pd

X: dict = {}
IDEAS: dict = {}


def idea(k, side, cat, name, rule, econ, **kw):
    def deco(f):
        IDEAS[k] = {"side": side, "cat": cat, "name": name, "rule": rule, "econ": econ, "fn": f, **kw}
        return f
    return deco


def TH(default, i=0):
    """門檻；正式規則＝default。參數鄰近測試（research_dt50.py sop）才會用 X["th"]＝{第幾個門檻: 值} 換掉"""
    return X.get("th", {}).get(i, default)


def cond(*ms):
    m = ms[0]
    for q in ms[1:]:
        m = m & q
    return X["b"](m)


def lag(sig, score):
    """T 日算好 → 移到 T+1"""
    return X["b"](X["prev"](X["b"](sig))), X["prev"](np.asarray(score, float))


def rm(x, n, mp=None):
    return X["P"].rmean(x, n, mp or int(n * 0.9))


def E(f):
    """忽略 nan 比較警告"""
    def g():
        with np.errstate(invalid="ignore", divide="ignore"):
            return f()
    return g


H, V_, R_, F_, X_, C_, I_ = ("一、股性（近 60 日習慣，跨股票標準化）", "二、量能與參與者", "三、制度與被迫交易", "四、籌碼", "五、跨市場與開盤定價", "六、日曆", "七、盤中（1 分 K，股池＝前一晚黑K公式選出的股票，沒有當天爆量偏差）")


# ------------------------------------------------------------------ 一、股性
@idea("H1", -1, H, "隔夜強、日內弱的股性", "近 60 日平均隔夜報酬 − 平均日內報酬的 Z > 1，T 日收紅K",
      "隔夜追價的散戶（開盤市價買）和白天出貨的大戶是兩群固定的人；拉鋸是習慣，散戶每天早上重複付溢價。失效：散戶不再集中開盤買")
@E
def _h1():
    z = X["zs"](rm(X["on"], TH(60, 1)) - rm(X["intr"], TH(60, 1)))
    return lag(cond(z > TH(1), X["red"]), z)


@idea("H2", 1, H, "日內強、隔夜弱的股性", "近 60 日平均日內報酬 − 平均隔夜報酬的 Z > 1，T 日收黑K",
      "有人固定在白天慢慢吸貨、開盤被散戶停損壓低；收黑後隔天便宜開，買盤照樣進來。失效：吸貨的人買完了")
@E
def _h2():
    z = X["zs"](rm(X["intr"], 60) - rm(X["on"], 60))
    return lag(cond(z > 1, X["black"]), z)


@idea("H3", -1, H, "上影線股性", "近 60 日平均上影線（(高 − max(開,收)) ÷ 參考價）的 Z > 1，T 日收紅K",
      "上影線＝盤中追高的人被倒貨；同一批主力反覆用同樣手法。隔天追紅K的人再付一次。失效：主力換手")
@E
def _h3():
    z = X["zs"](rm(X["us"], 60))
    return lag(cond(z > 1, X["red"]), z)


@idea("H4", 1, H, "下影線股性", "近 60 日平均下影線的 Z > 1，T 日收黑K",
      "下影線＝殺低有人接；停損市價單虧錢給掛低接的人。失效：接的人不接了（利空）")
@E
def _h4():
    z = X["zs"](rm(X["ls"], 60))
    return lag(cond(z > 1, X["black"]), z)


@idea("H5", -1, H, "開高就走低的機率股性", "近 120 日開高 ≥ 1% 的日子 ≥ 10 天，其中收盤低於開盤的比率 ≥ 65%；T+1 又開高 ≥ 1%", ctl="gap",
      econ="有些股票一開高就有人調節（大股東、套牢區、隔日沖），開高買進的人固定虧。失效：真正的利多跳空")
@E
def _h5():
    g = X["b"](X["on"] >= 0.01).astype(float)
    n = rm(g, 120, 100) * 120
    p = rm(g * X["black"], 120, 100) * 120 / np.maximum(n, 1)
    p, n = X["prev"](p), X["prev"](n)
    return cond(n >= 10, p >= 0.65, X["on"] >= 0.01), p


def _wday():
    wd = np.array([date.fromisoformat(d).weekday() for d in X["G"]["days"]])
    out = np.full(X["intr"].shape, np.nan)
    for w in range(5):
        i = np.flatnonzero(wd == w)
        q = pd.DataFrame(X["intr"][i]).rolling(12, min_periods=10).mean().shift(1).to_numpy()
        out[i] = q
    pl = X["b"](X["prev"](X["pool"]))
    return X["B"].zs(out, pl)[0]


@idea("H6", -1, H, "同星期幾的日內弱勢", "過去 12 個同一星期幾的平均日內報酬 Z < −1",
      "法人、定期定額、隔日沖的下單有固定的星期節奏（國外研究的同時段動能）；流動性提供者逆著固定的單賺。失效：下單節奏改變")
@E
def _h6():
    z = _wday()
    return cond(z < -1), -z


@idea("H7", 1, H, "同星期幾的日內強勢", "過去 12 個同一星期幾的平均日內報酬 Z > 1", "同 H6，反方向的固定買單")
@E
def _h7():
    z = _wday()
    return cond(z > 1), z


@idea("H8", -1, H, "樂透股（近期最大單日漲幅）", "近 20 日最大單日漲幅的 Z > 1，T 日收紅K",
      "散戶喜歡買有機會暴漲的股票，出價過高；虧的是買樂透的人。放空受券源限制所以沒被套利完。失效：題材主升段")
@E
def _h8():
    z = X["zs"](pd.DataFrame(X["r1"]).rolling(TH(20, 1), min_periods=int(TH(20, 1) * 0.75)).max().to_numpy())
    return lag(cond(z > TH(1), X["red"]), z)


@idea("H9", -1, H, "漲完隔天就回吐的股性", "近 60 日 corr(當天漲跌, 隔天日內報酬) 的 Z < −1，T 日漲幅 Z > 0.5",
      "這檔股票的追漲買盤只有一天壽命（隔日沖為主的籌碼）；追漲的人虧給前一天就進場的人。失效：換成波段買盤")
@E
def _h9():
    a, y = X["prev"](X["r1"]), X["intr"]
    ok = np.isfinite(a) & np.isfinite(y)
    a, y = np.where(ok, a, np.nan), np.where(ok, y, np.nan)
    m = lambda v: rm(v, 60)  # noqa: E731
    ma, my = m(a), m(y)
    c = (m(a * y) - ma * my) / np.sqrt((m(a * a) - ma ** 2) * (m(y * y) - my ** 2))
    z = X["zs"](c)
    return lag(cond(z < -1, X["zs"](X["r1"]) > 0.5), -z)


@idea("H10", -1, H, "常漲停的股票今天沒漲停", "近 60 日收漲停 ≥ 3 次，T 日收紅K但沒漲停",
      "漲停基因吸引追漲停的短線客；沒鎖住的紅K代表推升的人停手，短線客隔天早盤認賠。失效：第二波主升")
@E
def _h10():
    n = rm(X["islu"].astype(float), 60) * 60
    return lag(cond(n >= 2.99, X["red"], ~X["islu"]), n)


@idea("H11", -1, H, "天天大振幅卻沒走遠", "近 20 日平均振幅 Z > 1 而且 20 日漲跌在 ±5% 以內，T 日收紅K",
      "多空來回洗、沒有資訊推動；紅K只是區間上緣，隔天回到中間。追突破的人虧。失效：真突破")
@E
def _h11():
    z = X["zs"](rm(X["rng"], 20))
    return lag(cond(z > TH(1), np.abs(X["F"]["r20"]) < TH(0.05, 1), X["red"]), z)


# ------------------------------------------------------------------ 二、量能與參與者
@idea("V1", -1, V_, "當沖比突然暴增", "T 日當沖比 − 自己前 20 日平均 ≥ 15 個百分點，T 日收紅K",
      "平常沒人當沖的股票突然擠滿當沖客＝注意力高峰；注意力退潮後沒有接手的人。失效：注意力持續（題材第一天）")
@E
def _v1():
    d = X["PH"].dt_ratio()
    x = d - X["prev"](rm(d, 20, 10))
    return lag(cond(x >= TH(0.15), X["red"]), x)


@idea("V2", -1, V_, "量能是 60 日均量 4 倍以上的紅K", "T 日量 ≥ 前 60 日均量 4 倍、收紅K、沒收漲停",
      "一天把好幾天的買盤用完；隔天新增買盤變少，前一天進場的短線客獲利了結。失效：大型重新定價")
@E
def _v2():
    q = X["G"]["V"] / X["prev"](rm(X["G"]["V"], 60))
    return lag(cond(q >= 4, X["red"], ~X["islu"]), q)


@idea("V3", -1, V_, "價漲量縮", "5 日漲 ≥ 5%、5 日均量 ÷ 20 日均量 < 0.7，T 日收紅K",
      "上漲靠的是賣的人惜售，不是新買盤；一有人想賣就沒有承接。失效：籌碼鎖死的軋空")
@E
def _v3():
    q = X["P"].rmean(X["G"]["V"], 5, 5) / X["F"]["v20"]
    return lag(cond(X["F"]["r5"] >= TH(0.05, 1), q < TH(0.7), X["red"]), X["F"]["r5"])


@idea("V4", -1, V_, "低價股單日急漲", "收盤 < 20 元、T 日漲幅 Z > 1、收紅K",
      "低價股被當成便宜的樂透，散戶買張數不看市值；一檔價差占比大，造市的人賺價差。失效：併購、轉機消息")
@E
def _v4():
    z = X["zs"](X["r1"])
    return lag(cond(X["G"]["C"] < 20, z > 1, X["red"]), z)


@idea("V5", -1, V_, "漲多後爆量十字線", "20 日漲 ≥ 10%、量 ≥ 3 倍、|開→收| < 0.5%、振幅 ≥ 4%",
      "爆量卻沒漲＝大戶把貨換給散戶；買在當天的人隔天沒賺就跑。失效：高檔換手成功")
@E
def _v5():
    return lag(cond(X["F"]["r20"] >= 0.1, X["vr20"] >= 3, np.abs(X["intr"]) < 0.005, X["rng"] >= 0.04), X["vr20"])


@idea("V6", -1, V_, "連五紅", "連續收紅K ≥ 5 天", "連漲讓散戶外推趨勢，追進來的是最後一批；分數用 5 日漲幅。失效：強趨勢")
@E
def _v6():
    n = rm(X["red"].astype(float), 5, 5)
    return lag(cond(n > 0.99), X["F"]["r5"])


@idea("V7", 1, V_, "連五黑但沒大跌", "連續收黑K ≥ 5 天、5 日跌幅小於 8%",
      "散戶連續認賠，賣單逐漸耗盡；沒大跌代表沒有壞消息。失效：慢性利空")
@E
def _v7():
    n = rm(X["black"].astype(float), 5, 5)
    return lag(cond(n > 0.99, X["F"]["r5"] > -0.08), -X["F"]["r5"])


@idea("V8", -1, V_, "創 20 日高卻收在當天低檔", "T 日最高 > 前 20 日最高、收盤落在當天高低區間下方 30%、當天仍上漲",
      "突破追價的人當天就套牢，隔天早盤解套賣壓。失效：洗盤後再攻")
@E
def _v8():
    A, G = X["G"]["A"], X["G"]
    hh = G["H"] * G["K"]
    pos = (G["C"] - G["L"]) / (G["H"] - G["L"])
    return lag(cond(hh > X["P"].rmax(hh, 20), pos < 0.3, X["r1"] > 0, np.isfinite(A)), X["us"])


@idea("V9", -1, V_, "炸板隔天", "T 日盤中碰到漲停、收盤比漲停低 2% 以上",
      "排漲停買到的人最尷尬：買在最高、隔天沒有溢價，一早停損。失效：隔天重新鎖漲停")
@E
def _v9():
    G, F = X["G"], X["F"]
    return lag(cond(G["H"] >= F["lu"] - 1e-9, G["C"] < F["lu"] * 0.98), X["us"])


@idea("V10", 1, V_, "跌停撬開隔天", "T 日盤中碰到跌停、收盤比跌停高 3% 以上",
      "跌停價賣出的是被迫的人（追繳、停損），撬開代表賣單一次倒完、有大買盤接手。失效：接手的人隔天就倒")
@E
def _v10():
    G, F = X["G"], X["F"]
    return lag(cond(G["L"] <= F["ld"] + 1e-9, G["C"] > F["ld"] * 1.03), X["ls"])


@idea("V11", -1, V_, "一年新高第一天的隔日白天", "T 日收盤創一年新高、前 20 天沒創過、收紅K、沒漲停",
      "新高新聞吸引早盤追價，動能獲利在隔夜、白天回吐（專案 entry_timing 的結論），賺早盤追價的人。失效：連續創高主升段")
@E
def _v11():
    A, F = X["G"]["A"], X["F"]
    h = X["b"](A >= F["hi250"] - 1e-9)
    pr = X["prev"](rm(h.astype(float), 20)) > 0
    return lag(cond(h, ~X["b"](pr), X["red"], ~X["islu"]), X["r1"])


@idea("V12", -1, V_, "跳空大漲沒補缺口的隔天", "T 日開高 ≥ 3%、最低價高於前一天最高、收紅K、沒漲停",
      "缺口讓沒買到的人焦慮，隔天早盤一次補買；買完就沒有買盤。失效：法人連續追價的重新定價")
@E
def _v12():
    G = X["G"]
    ph = X["prev"](G["H"] * G["K"])
    return lag(cond(X["on"] >= 0.03, G["L"] * G["K"] > ph, X["red"], ~X["islu"]), X["on"])


# ------------------------------------------------------------------ 三、制度與被迫交易
def _disp_release():
    m = np.zeros(X["intr"].shape, bool)
    for j, _, i0, i1, _, _ in X["PH"]._disposals():
        m[i1, j] = True
    return m


@idea("R1", -1, R_, "處置出關第一天", "T 日是處置最後一天、T+1 恢復正常交易和當沖；分數＝處置期間後段（5 日）漲幅",
      "處置期間買進的人等出關賣給回來的當沖客；當沖客第一天集中追價，流動性恢復也讓被關住的賣單能出場。失效：出關後續漲題材")
@E
def _r1():
    return lag(_disp_release(), np.nan_to_num(X["F"]["r5"]))


@idea("R2", -1, R_, "剛被列注意股", "T 日收盤後被公布注意、前 10 天沒有，T 日收紅K；分數＝5 日漲幅",
      "注意股是處置的前一步，融資、當沖客怕被關而先走；券商也會調高融資成數限制。失效：注意公告反而是免費廣告")
@E
def _r2():
    n = X["notice"]()
    pr = X["prev"](rm(n.astype(float), 10)) > 0
    return lag(cond(n, ~X["b"](pr), X["red"]), np.nan_to_num(X["F"]["r5"]))


@idea("R3", -1, R_, "連兩天注意股（快被處置）", "T 日、T−1 日都被公布注意、還沒處置；分數＝5 日漲幅",
      "再一天就可能處置（分盤、不能當沖），短線客必須在 T+1 先離場＝制度造成的被迫賣。失效：主力刻意拉到處置")
@E
def _r3():
    n = X["notice"]()
    return lag(cond(n, X["prev"](n)), np.nan_to_num(X["F"]["r5"]))


def _bfif():
    if "BF" not in X:
        import gzip
        M = np.full(X["intr"].shape, np.nan)
        z = json.loads(gzip.decompress((X["P"].DATA / "research" / "lu_short" / "bfif8u.json.gz").read_bytes()))
        for d, v in z.items():
            t = X["G"]["di"].get(d)
            if t is None:
                continue
            M[t] = 0
            for c, r in v.items():
                j = X["ci"].get(c)
                if j is not None:
                    M[t, j] = r[0]
        X["BF"] = M
    return X["BF"]


@idea("R4", -1, R_, "券差大但沒漲停", "T 日當沖券差股數 ÷ 成交量 ≥ 0.1%（證交所 BFIF8U，只有上市、2015-05 起）、沒收漲停；分數＝券差比",
      "先賣沒補回的當沖空單，隔天開盤必須買回還券＝不看價格的買單；買單結束後開盤溢價回吐。失效：券差是因為續漲消息",)
@E
def _r4():
    q = _bfif() / X["G"]["V"]
    return lag(cond(q >= 0.001, ~X["islu"]), q)


@idea("R5", -1, R_, "收在整數關卡下方", "T 日收盤在 50、100、500、1000 元下方 1.5% 以內、收紅K；分數＝離關卡的距離（越近越大）",
      "散戶的停利單掛在整數價；價格靠近時賣單密集，早盤搶突破的人撞上去。失效：突破後停損回補")
@E
def _r5():
    c = X["G"]["C"]
    q = np.full(c.shape, np.nan)
    for k in (50, 100, 500, 1000):
        g = c / k - 1
        q = np.where((g >= -0.015) & (g < 0), g, q)
    return lag(cond(np.isfinite(q), X["red"]), q)


@idea("R6", -1, R_, "減資恢復交易隔天", "T 日是減資後恢復買賣第一天（證交所、櫃買公告名單；第一輪用還原因子抓不到，2026-12-25 改成官方名單，規則沒變）；T+1 放空",
      "停牌期間賣不掉的股東恢復交易後陸續賣；每股價格變高造成看起來變好的錯覺。失效：減資搭配轉機")
@E
def _r6():
    import re
    z = X["side_file"]("redu.json.gz")
    if not z:
        raise RuntimeError("還沒有減資資料")
    m = np.zeros(X["intr"].shape, bool)
    for gs in z.values():
        for g in gs:
            for r in g["rows"]:
                c = next((str(v).strip() for v in r[:4] if re.match(r"^[1-9]\d{3}$", str(v).strip())), None)
                q = re.search(r"(\d{2,3})[/.年](\d{1,2})[/.月](\d{1,2})", str(r[0]))
                q = date(int(q[1]) + 1911, int(q[2]), int(q[3])).isoformat() if q else (lambda w: f"{int(w[:-4]) + (1911 if int(w[:-4]) < 1911 else 0)}-{w[-4:-2]}-{w[-2:]}" if w.isdigit() and len(w) >= 7 else None)(str(r[0]).strip())
                t, j = X["G"]["di"].get(q), X["ci"].get(c)
                if t is not None and j is not None:
                    m[t, j] = True
    print("減資恢復買賣", int(m.sum()), "筆", flush=True)
    return lag(m, np.nan_to_num(X["r1"]))


@idea("R7", -1, R_, "融券最後回補日隔天", "T+1 是除息日前第 3 個交易日（最後回補日約在前第 4 個交易日）；5 天前券資比 ≥ 10%、融券 ≥ 300 張",
      "除權息前融券一定要回補，買單有最後期限；期限一過，被迫的買盤消失。失效：期限前早就補完")
@E
def _r7():
    G = X["G"]
    k = np.abs(G["K"] / X["prev"](G["K"]) - 1) > 0.003      # 除權息日（還原因子變動）；除息日開會後早就公告，不算偷看
    ex = np.zeros(k.shape, bool)
    ex[:-3] = X["b"](k)[3:]
    S, M = X["PH"].short_bal(), X["PH"].margin_bal()
    q = S / M
    sh = lambda a: X["PH"]._shift(a, 6)  # noqa: E731
    return cond(ex, sh(q) >= 0.1, sh(S) >= 300), np.nan_to_num(sh(q))


# ------------------------------------------------------------------ 四、籌碼
def _dm():
    M = X["PH"].margin_bal()
    return (M - X["prev"](M)) * 1000 / X["G"]["V"]


@idea("F1", -1, F_, "融資單日暴增追價", "融資餘額單日增加 ÷ 成交量 ≥ 8%、當天漲 ≥ 2%、收紅K",
      "融資買的是隔夜追高的散戶，成本高、停損近，隔天沒續漲就賣。失效：散戶行情（2021 後融資擁擠股會續漲）")
@E
def _f1():
    q = _dm()
    return lag(cond(q >= TH(0.08), X["r1"] >= TH(0.02, 1), X["red"]), q)


@idea("F2", 1, F_, "融資單日大減", "融資餘額單日減少 ÷ 成交量 ≥ 8%、當天跌 ≥ 2%、收黑K",
      "追繳、斷頭是不看價格的賣單，當天已經賣掉；隔天賣壓少一塊。失效：追繳還有下一批")
@E
def _f2():
    q = _dm()
    return lag(cond(q <= -0.08, X["r1"] <= -0.02, X["black"]), -q)


def _sbl():
    if "SBL" not in X:
        import glob
        import gzip
        M = np.full(X["intr"].shape, np.nan)
        for f in sorted(glob.glob(str(X["P"].DATA / "research" / "lu_short" / "sbl_*.json.gz"))):
            for d, v in json.loads(gzip.decompress(open(f, "rb").read())).items():
                t = X["G"]["di"].get(d)
                if t is None or not v:
                    continue
                for c, r in v.items():
                    j = X["ci"].get(c)
                    if j is not None:
                        M[t, j] = r[3] * 1000        # 借券賣出餘額（張 → 股）
        X["SBL"] = M
    return X["SBL"]


@idea("F3", -1, F_, "借券賣出大增、股價還在漲", "借券賣出餘額單日增加 ÷ 成交量 ≥ 5%、當天上漲（2022 起）",
      "借券要付利息、多半是法人，在上漲時加碼放空＝有判斷；虧的是同時買進的散戶。失效：可轉債或權證避險的借券，不是看空", late="2022-01-03")
@E
def _f3():
    s = _sbl()
    q = (s - X["prev"](s)) / X["G"]["V"]
    return lag(cond(q >= 0.05, X["r1"] > 0), q)


@idea("F4", -1, F_, "外資倒貨、融資接手", "外資賣超 ≥ 成交量 10%、融資餘額增加、當天上漲",
      "上漲日外資賣給融資戶＝籌碼從有資訊的人換到槓桿散戶。失效：外資只是指數調整")
@E
def _f4():
    f = X["insti"]()[0] / X["G"]["V"]
    return lag(cond(f <= -TH(0.1), _dm() > 0, X["r1"] > 0), -f)


@idea("F5", -1, F_, "權證避險買超大（自營商避險）", "自營商避險買超 ≥ 成交量 5%、收紅K（2014-12 起）",
      "散戶買認購權證 → 券商被迫買現股避險，把股價推過頭；權證戶多半隔天就賣，券商跟著賣現股。失效：權證戶續抱")
@E
def _f5():
    h = X["insti"]()[2] / X["G"]["V"]
    return lag(cond(h >= TH(0.05), X["red"]), h)


@idea("F6", 1, F_, "權證避險賣超大（自營商避險）", "自營商避險賣超 ≥ 成交量 5%、收黑K",
      "權證戶停損 → 券商被迫賣現股；賣完就沒了，隔天彈回。失效：權證戶停損是對的")
@E
def _f6():
    h = X["insti"]()[2] / X["G"]["V"]
    return lag(cond(h <= -0.05, X["black"]), -h)


@idea("F7", -1, F_, "投信連買後第一天賣", "投信前 5 天都買超、T 日賣超；分數＝賣超 ÷ 成交量",
      "投信買賣會連續好幾天（單子大要分批），第一天轉賣後面還有單；跟單的散戶還沒發現。失效：只是小額調整")
@E
def _f7():
    t = X["insti"]()[1]
    up = X["prev"](rm(np.where(np.isfinite(t), (t > 0).astype(float), np.nan), 5, 5)) > 0.99
    return lag(cond(up, t < 0), -t / X["G"]["V"])


@idea("F8", 1, F_, "投信大買隔天續買", "投信買超 ≥ 成交量 8%、收紅K、沒漲停",
      "投信單子大、分好幾天買，隔天白天還有買盤；賺的是投信付的衝擊成本。失效：跟單的人已經先在開盤墊高")
@E
def _f8():
    t = X["insti"]()[1] / X["G"]["V"]
    return lag(cond(t >= 0.08, X["red"], ~X["islu"]), t)


@idea("F9", 1, F_, "外資逢低大買", "外資買超 ≥ 成交量 20%、T 日收黑K",
      "收黑還大買＝外資用掛單接散戶的停損，隔天單子還沒買完。失效：外資是被動指數單")
@E
def _f9():
    f = X["insti"]()[0] / X["G"]["V"]
    return lag(cond(f >= 0.2, X["black"]), f)


@idea("F10", -1, F_, "外資突然一日大買（隔日沖型外資）", "外資買超 ≥ 成交量 15%、當天漲 ≥ 4%、沒漲停、前 10 日外資合計沒有買超",
      "平常不買的外資券商突然追價，多半是短線帳戶，隔天就倒貨；跟單散戶接。失效：真的長線外資建倉")
@E
def _f10():
    f = X["insti"]()[0]
    pr = X["prev"](rm(f, 10))
    return lag(cond(f / X["G"]["V"] >= TH(0.15), X["r1"] >= TH(0.04, 1), ~X["islu"], pr <= 0), f / X["G"]["V"])


@idea("F11", -1, F_, "自營商自行買超大", "自營商自行買超 ≥ 成交量 3%、收紅K",
      "自營商自有部位多半短進短出，隔天沖銷；買超公布後跟單的人剛好接到。失效：自營商波段部位")
@E
def _f11():
    q = X["insti"]()[3] / X["G"]["V"]
    return lag(cond(q >= TH(0.03), X["red"]), q)


# ------------------------------------------------------------------ 五、跨市場與開盤定價
def _beta():
    if "BETA" not in X:
        m = X["mkt"][:, None] * np.ones((1, X["S"]))
        r = X["r1"]
        m = np.where(np.isfinite(r), m, np.nan)
        cv = rm(m * r, 60) - rm(m, 60) * rm(r, 60)
        X["BETA"] = cv / (rm(m * m, 60) - rm(m, 60) ** 2)
    return X["BETA"]


def _gmkt():
    if "GMKT" not in X:
        pl = X["b"](X["prev"](X["pool"]))
        X["GMKT"] = np.nanmedian(np.where(pl, X["on"], np.nan), axis=1)
    return X["GMKT"]


def _resgap():
    e = X["on"] - np.clip(X["prev"](_beta()), 0, 3) * _gmkt()[:, None]
    return X["B"].zs(e, X["b"](X["prev"](X["pool"])))[0]


@idea("X1", -1, X_, "開盤跳空超過大盤該帶的幅度（過高）", "T+1 跳空 − beta × 全市場跳空中位數 的 Z > 2",
      "開盤集合競價只有隔夜累積的市價單，沒有對手盤；個股自己的跳空多半是散戶搶單，開盤後供給出現。失效：盤前有重大公告", ctl="gap")
@E
def _x1():
    z = _resgap()
    return cond(z > 2, X["on"] > 0), z


@idea("X2", 1, X_, "開盤跳空超過大盤該帶的幅度（過低）", "同上 Z < −2", "X1 的鏡像：隔夜恐慌的市價賣單在開盤一次成交。失效：真正的利空", ctl="gap")
@E
def _x2():
    z = _resgap()
    return cond(z < -2, X["on"] < 0), -z


def _sox():
    j = json.loads((X["P"].DATA / "research" / "yahoo" / "_SOX.json").read_text(encoding="utf-8"))["d"]
    ds = [r[0] for r in j]
    out = np.full(X["T"], np.nan)
    days = X["G"]["days"]
    for t in range(1, X["T"]):
        a, z = bisect.bisect_left(ds, days[t]) - 1, bisect.bisect_left(ds, days[t - 1]) - 1     # 台股 t 開盤前最後一個美股日、前一次的
        if a > z >= 0:
            out[t] = j[a][4] / j[z][4] - 1
    return out


def _semi():
    d = json.loads((X["P"].DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    m = np.zeros(X["S"], bool)
    for v in d.values():
        if any(q in v["name"] for q in ("半導體", "IC", "晶圓")):
            for lf in v["leaves"].values():
                for c in lf["codes"]:
                    if c in X["ci"]:
                        m[X["ci"][c]] = True
    return m


@idea("X3", -1, X_, "費半大漲夜，半導體股開高", "前一晚費半 ≥ +2%、半導體股、T+1 開高 ≥ 1.5%；分數＝開高幅度",
      "美股漲幅在開盤一次反映，散戶看新聞追價往往多付；外資和自營在開盤賣給他們。失效：台股獨立利多", ctl="gap")
@E
def _x3():
    return cond((_sox() >= 0.02)[:, None], _semi()[None, :], X["on"] >= 0.015), X["on"]


@idea("X4", 1, X_, "費半大跌夜，半導體股開低", "前一晚費半 ≤ −2%、半導體股、T+1 開低 ≤ −1.5%", "X3 的鏡像：開盤恐慌賣單過頭。失效：崩盤第一天", ctl="gap")
@E
def _x4():
    return cond((_sox() <= -0.02)[:, None], _semi()[None, :], X["on"] <= -0.015), -X["on"]


@idea("X5", -1, X_, "大跌隔天開高的高 beta 股", "T 日加權跌 ≥ 1%、T+1 全市場跳空中位數 ≥ +0.3%；空 beta 最高的 10 檔",
      "大跌後的反彈開盤是空單回補和搶反彈，套牢的人趁開高賣；高 beta 股反應最大。失效：V 型反轉", ctl="gap")
@E
def _x5():
    be = X["prev"](_beta())
    d = (np.r_[np.nan, X["mkt"][:-1]] <= -0.01) & (_gmkt() >= 0.003)
    return cond(d[:, None], X["B"].zs(be, X["b"](X["prev"](X["pool"])))[0] > 1), be


@idea("X6", -1, X_, "大盤 5 天急漲後的高 beta 股", "加權 5 日漲 ≥ 3%；空 beta Z > 1 的最高 10 檔",
      "借不到錢的投資人用高 beta 股代替槓桿，漲多後出價過高（低 beta 異常）。失效：大多頭主升段")
@E
def _x6():
    tw = X["G"]["TW"]
    r5 = np.r_[np.full(5, np.nan), tw[5:] / tw[:-5] - 1]
    z = X["zs"](_beta())
    return lag(cond((r5 >= 0.03)[:, None], z > 1), z)


def _peer():
    """T 日報酬 − 走勢最像的 10 檔平均（用到 T−1 為止 120 日扣大盤報酬的相關，每 20 個交易日重算）"""
    if "PEER" not in X:
        r = X["r1"] - np.nanmean(np.where(X["pool"], X["r1"], np.nan), axis=1, keepdims=True)
        out, avg = np.full(r.shape, np.nan), np.full(r.shape, np.nan)
        for s in range(140, X["T"], 20):
            js = np.flatnonzero(X["pool"][s - 1] & (np.isfinite(r[s - 120:s]).sum(0) >= 110))
            if len(js) < 100:
                continue
            c = np.corrcoef(np.nan_to_num(r[s - 120:s, js]).T)
            np.fill_diagonal(c, -9)
            top = np.argsort(-c, axis=1)[:, :10]
            for t in range(s, min(s + 20, X["T"])):
                x = r[t, js]
                out[t, js] = x - np.nanmean(x[top], axis=1)
                avg[t, js] = np.nanmean(X["r1"][t, js][top], axis=1)
        X["PAVG"], X["PEER"] = avg, X["zs"](out)
    return X["PEER"]


@idea("X7", -1, X_, "比同類股多漲太多", "T 日漲幅 − 走勢最像的 10 檔平均漲幅 的 Z > 2、收紅K、沒漲停",
      "同一件事對同類股影響差不多，單獨多漲的部分多半是資金湧入不是資訊。失效：公司自己的利多")
@E
def _x7():
    z = _peer()
    return lag(cond(z > TH(2), X["red"], ~X["islu"]), z)


@idea("X8", 1, X_, "比同類股多跌太多", "同上 Z < −2、收黑K、沒跌停", "X7 的鏡像：單獨被賣是資金流出。失效：公司自己的利空")
@E
def _x8():
    z = _peer()
    return lag(cond(z < -2, X["black"], ~X["isld"]), -z)


# ------------------------------------------------------------------ 六、日曆
def _revday(f):
    import research_revtime as RT
    G = X["G"]
    dl = RT.deadlines(G["days"])
    m, sc = np.zeros(X["intr"].shape, bool), np.full(X["intr"].shape, np.nan)
    for mo, v in X["PH"]._rev_yoy().items():
        t = G["di"].get(RT.effective_day(mo, G["days"], dl))
        if t is None:
            continue
        for c, y in v.items():
            j = X["ci"].get(c)
            if j is not None and f(y):
                m[t, j], sc[t, j] = True, y
    return m, sc


@idea("C1", -1, C_, "營收大好、截止日隔天開高", "上月營收年增 ≥ 30%、T+1 是營收公布截止日後第一個交易日、開高 ≥ 1.5%；分數＝開高幅度",
      "營收新聞晚上出、散戶早上追；懂的人早從前兩個月推得到，趁開高賣。失效：營收真的大超預期", ctl="gap")
@E
def _c1():
    m, _ = _revday(lambda y: y >= 0.3)
    return cond(m, X["on"] >= 0.015), X["on"]


@idea("C2", 1, C_, "營收大差、截止日隔天開低", "年增 ≤ −20%、同一天、開低 ≤ −1.5%", "C1 的鏡像：壞新聞的恐慌賣單在開盤出清。失效：產業反轉", ctl="gap")
@E
def _c2():
    m, _ = _revday(lambda y: y <= -0.2)
    return cond(m, X["on"] <= -0.015), -X["on"]


@idea("C3", -1, C_, "季底作帳後第一天", "T+1 是每季第一個交易日；空 60 日漲幅最大的 10 檔",
      "基金季底拉抬持股美化績效，隔天沒有理由再買；跟著買的人接到。失效：季初新資金進場")
@E
def _c3():
    d = X["G"]["days"]
    q = np.array([False] + [d[i][:7] != d[i - 1][:7] and d[i][5:7] in ("01", "04", "07", "10") for i in range(1, len(d))])
    s = X["prev"](X["F"]["r60"])
    return cond(q[:, None], s > 0), s


def _msci():
    d = X["G"]["days"]
    q = np.zeros(X["T"], bool)
    for i in range(len(d) - 1):
        q[i] = d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("02", "05", "08", "11")
    return q


@idea("C4", -1, C_, "MSCI 生效日爆量上漲的隔天", "T 日是 2、5、8、11 月最後一個交易日、成交值 ≥ 20 日均值 2 倍、上漲",
      "指數基金必須在收盤集合競價買完，不管價格；隔天沒有這筆買單，價格回吐。失效：套利者已經提前卡位出清")
@E
def _c4():
    q = X["G"]["VAL"] / X["F"]["val20p"]
    return lag(cond(_msci()[:, None], q >= 2, X["r1"] > 0), q)


@idea("C5", 1, C_, "MSCI 生效日爆量下跌的隔天", "同一天、成交值 ≥ 2 倍、下跌", "C4 的鏡像：被迫在收盤賣完，隔天彈回")
@E
def _c5():
    q = X["G"]["VAL"] / X["F"]["val20p"]
    return lag(cond(_msci()[:, None], q >= 2, X["r1"] < 0), q)


def _gapd():
    d = [date.fromisoformat(x) for x in X["G"]["days"]]
    return np.array([(d[i + 1] - d[i]).days for i in range(len(d) - 1)] + [1])


@idea("C6", -1, C_, "長假前最後一天", "T+1 之後休市 ≥ 4 天（日曆天差 ≥ 5）；空 beta 最高的 10 檔",
      "融資戶付利息又怕假期風險，長假前先賣，高 beta 股賣最多；付代價的是不得不減碼的人。失效：政策作多行情")
@E
def _c6():
    q = _gapd() >= 5
    be = X["prev"](_beta())
    return cond(q[:, None], X["B"].zs(be, X["b"](X["prev"](X["pool"])))[0] > 1), be


@idea("C7", -1, C_, "長假後第一天開高", "休市 ≥ 4 天後第一個交易日、個股開高 ≥ 1%；分數＝開高幅度",
      "累積好幾天的新聞和買單擠在開盤，價格一次衝過頭。失效：假期間國際大利多", ctl="gap")
@E
def _c7():
    q = np.r_[False, _gapd()[:-1] >= 5]
    return cond(q[:, None], X["on"] >= 0.01), X["on"]


# ------------------------------------------------------------------ 八、第二批（2026-12-25 第一輪之後登記；還沒看這些的結果，也還沒看任何樣本外）
# 第一輪的教訓（樣本內）：放空只在 T+1 開平高時有用、T 日收漲停的要排除、做多當沖幾乎全虧 → 第二批一律放空，而且內建「開盤 ≥ 平盤、T 日沒收漲停」（reb）
W_ = "八、第二批（第一輪之後登記，內建開平高、排除漲停）"


def _shares():
    """發行股數（股）：每月底公布值，用上一個月底的"""
    if "SHR" not in X:
        z = X["side_file"]("qfii.json.gz")
        if not z:
            raise RuntimeError("還沒有發行股數資料")
        M = np.full(X["intr"].shape, np.nan)
        for d, v in sorted(z.items()):
            t = X["G"]["di"].get(d)
            if t is None:
                continue
            for c, r in v.items():
                j = X["ci"].get(c)
                if j is not None and r[0]:
                    M[t, j] = r[0] * 1000
        X["SHR"] = X["prev"](pd.DataFrame(M).ffill(limit=70).to_numpy())
    return X["SHR"]


def _wap(n):
    G = X["G"]
    v = np.nan_to_num(G["V"])
    a = np.nan_to_num(G["A"]) * v
    return rm(a, n) / rm(v, n)


@idea("S1", -1, W_, "近 5 天都在開盤漲、盤中跌", "近 5 日隔夜報酬合計 ≥ 4%、日內報酬合計 ≤ 0；分數＝兩者差", reb=True,
      econ="短期版的拉鋸：每天早上有人搶買、白天有人固定倒貨，倒貨的單子還沒倒完；早盤追價的人天天付錢。失效：倒貨結束")
@E
def _s1():
    a, z = X["P"].rmean(X["on"], 5, 5) * 5, X["P"].rmean(X["intr"], 5, 5) * 5
    return lag(cond(a >= 0.04, z <= 0), a - z)


@idea("S2", -1, W_, "週轉率特別高的股票收紅", "近 20 日平均週轉率（量 ÷ 發行股數）Z > 1、T 日收紅K", reb=True,
      econ="週轉率高＝看多看空意見分歧大，放空受限時價格由最樂觀的人決定（意見分歧理論）；樂觀的人隔天早上繼續付高價。失效：券源充足、分歧消失")
@E
def _s2():
    z = X["zs"](np.log(np.maximum(rm(X["G"]["V"], TH(20, 1), int(TH(20, 1) * 0.75)) / _shares(), 1e-6)))
    return lag(cond(z > TH(1), X["red"]), z)


@idea("S3", -1, W_, "超高當沖比收紅", "T 日當沖比 ≥ 60%、收紅K", reb=True,
      econ="成交有六成當天就沖掉，真正留下的買盤很少；紅K是短線對做出來的。失效：當沖客隔天再推一次")
@E
def _s3():
    d = X["PH"].dt_ratio()
    return lag(cond(d >= TH(0.6), X["red"]), d)


@idea("S4", -1, W_, "融資占股本比高又收紅", "融資餘額 ÷ 發行股數 Z > 1.5、T 日收紅K", reb=True,
      econ="籌碼被槓桿散戶占滿，後面沒有散戶可以再買；一反彈就有融資解套賣壓。失效：軋空或轉為法人買")
@E
def _s4():
    z = X["zs"](X["PH"].margin_bal() * 1000 / _shares())
    return lag(cond(z > TH(1.5), X["red"]), z)


@idea("S5", -1, W_, "離近 20 日平均成本太遠", "收盤 ÷ 近 20 日成交均價 − 1 的 Z > 2、T 日收紅K", reb=True,
      econ="近一個月買進的人平均都賺很多，散戶愛先賣賺錢的（處分效果），隔天開高就賣。失效：主升段籌碼鎖定")
@E
def _s5():
    z = X["zs"](X["G"]["A"] / _wap(20) - 1)
    return lag(cond(z > 2, X["red"]), z)


@idea("S6", -1, W_, "反彈到套牢區", "60 日跌 ≥ 15%、收盤反彈到近 60 日成交均價下方 3% 以內、T 日收紅K；分數＝T 日漲幅", reb=True,
      econ="均價附近＝大家的成本，套牢的人等到回本就賣；早盤追反彈的人撞上解套賣壓。失效：基本面反轉")
@E
def _s6():
    q = X["G"]["A"] / _wap(60) - 1
    return lag(cond(X["F"]["r60"] <= -0.15, q >= -0.03, q <= 0, X["red"]), X["r1"])


@idea("S7", -1, W_, "借券費率很高的股票", "前一日當沖券差借券費率 ≥ 3%（證交所，2015-10 起）", reb=True,
      econ="借券費貴＝想放空的人多而券少，價格偏高（借券費率高的股票之後報酬低，國外研究一致）；早盤買的人付偏高的價格。失效：借不到券就空不到")
@E
def _s7():
    if "FEE" not in X:
        import gzip
        M = np.full(X["intr"].shape, np.nan)
        for d, v in json.loads(gzip.decompress((X["P"].DATA / "research" / "lu_short" / "bfif8u.json.gz").read_bytes())).items():
            t = X["G"]["di"].get(d)
            if t is not None:
                for c, r in v.items():
                    j = X["ci"].get(c)
                    if j is not None:
                        M[t, j] = r[1]
        X["FEE"] = M
    return lag(cond(X["FEE"] >= 3), X["FEE"])


@idea("S8", -1, W_, "連三天開高走低", "連續 3 天都開高又收黑K，第 4 天再開高", reb=True,
      econ="有人連續幾天趁開高倒貨，單子大要分批；第 4 天早上還在追的人再接一次。失效：倒完貨")
@E
def _s8():
    q = X["P"].rmean((X["b"](X["on"] > 0) & X["black"]).astype(float), 3, 3)
    return lag(cond(q > 0.99), -X["P"].rmean(X["intr"], 3, 3))


@idea("S9", -1, W_, "爬回爆量套牢區", "近 60 日最大量那天的最高價，收盤在它下方 5% 以內、那天是 5 天以前、T 日收紅K；分數＝T 日漲幅", reb=True,
      econ="最大量那天買的人最多，套牢後最想解套；價格回到那裡賣單最密集。失效：帶量突破")
@E
def _s9():
    G = X["G"]
    V, HH, T, n = np.nan_to_num(G["V"]), G["H"] * G["K"], X["T"], 60
    out = np.full(V.shape, np.nan)
    c = np.arange(X["S"])
    for t in range(n, T):
        w = V[t - n + 1:t + 1]
        i = w.argmax(0)
        out[t] = np.where(i <= n - 6, G["A"][t] / HH[t - n + 1 + i, c] - 1, np.nan)
    return lag(cond(out >= -0.05, out <= 0, X["red"]), X["r1"])


@idea("S10", -1, W_, "突然衝上成交值排行", "T 日成交值排名前 50、前 20 天平均成交值排名在 200 名以後、T 日收紅K", reb=True,
      econ="看盤軟體的成交值排行榜只有前幾十名，新上榜＝一大批本來不看它的散戶看到了；注意力買盤隔天早上用完。失效：基本面重估")
@E
def _s10():
    G = X["G"]
    rk = lambda x: pd.DataFrame(np.where(np.isfinite(x), -x, np.nan)).rank(axis=1).to_numpy()  # noqa: E731
    a, z = rk(G["VAL"]), rk(X["F"]["val20p"])
    return lag(cond(a <= 50, z > 200, X["red"]), z - a)


@idea("S11", -1, W_, "三大法人同步買超又大漲", "外資、投信、自營商（自行）都買超、合計 ≥ 成交量 10%、T 日漲幅 Z > 1", reb=True,
      econ="「三大法人同步買超」是每天晚上新聞和選股軟體的標準榜單，跟單散戶隔天早上一起買；法人的單已經買完。失效：法人連續買")
@E
def _s11():
    f, t, h, p = X["insti"]()
    q = (f + t + p) / X["G"]["V"]
    return lag(cond(f > 0, t > 0, p > 0, q >= 0.1, X["zs"](X["r1"]) > 1), q)


@idea("S12", -1, W_, "投信認養股漲多", "投信近 20 日合計買超 ÷ 成交量 Z > 2、20 日漲 ≥ 20%、T 日收紅K", reb=True,
      econ="投信推升的中小型股，散戶看投信買超排行追；投信買力有上限（單一基金持股 10%），漲多後白天調節。失效：季底作帳")
@E
def _s12():
    t = X["insti"]()[1]
    z = X["zs"](rm(np.nan_to_num(t), 20) / X["F"]["v20"])
    return lag(cond(z > 2, X["F"]["r20"] >= 0.2, X["red"]), z)


# ------------------------------------------------------------------ 第三批（2026-12-25 前 10 個看過樣本外之後登記；規則只用樣本內挑、門檻不調，過關標準不變）
Z_ = "十、第三批（前 10 個看過樣本外之後才想的，內建開平高、排除漲停）"


@idea("T1", -1, Z_, "大跌日逆勢上漲的股票", "T 日加權跌 ≥ 1%、個股漲 ≥ 2% 收紅K；分數＝T 日漲幅", reb=True,
      econ="大跌日錢擠到少數還在漲的股票避風頭；隔天恐慌緩和，錢流回跌深的股票，避風港沒有人接。失效：連續大跌")
@E
def _t1():
    return lag(cond((X["mkt"] <= -0.01)[:, None], X["r1"] >= TH(0.02), X["red"]), X["r1"])


@idea("T2", -1, Z_, "同類股大漲、自己沒漲，隔天補漲開高", "走勢最像的 10 檔 T 日平均漲 ≥ 3%、自己漲 < 1%、T+1 開高 ≥ 1%；分數＝開高幅度", reb=True, ctl="gap",
      econ="散戶買不到領頭羊就買「還沒漲的」；沒跟上通常有原因，補漲買盤集中在開盤，盤中沒有後續。失效：類股全面重估")
@E
def _t2():
    _peer()
    return cond(X["prev"](X["PAVG"]) >= 0.03, X["prev"](X["r1"]) < 0.01, X["on"] >= 0.01), X["on"]


@idea("T3", -1, Z_, "貼息股的反彈", "除權息後第 2～10 天、還原後收盤比除權息前低 ≥ 2%、T 日收紅K；分數＝T 日漲幅", reb=True,
      econ="為了領息進場的人套牢在除息前的價格，一反彈就解套；填息行情沒來，新的買盤也不進場。失效：遲到的填息")
@E
def _t3():
    G = X["G"]
    ex = X["b"](np.abs(G["K"] / X["prev"](G["K"]) - 1) > 0.0005)
    m = np.zeros(ex.shape, bool)
    for t, j in zip(*np.nonzero(ex)):
        if t < 1:
            continue
        for q in range(t + 1, min(t + 10, X["T"])):
            m[q, j] = G["A"][q, j] / G["A"][t - 1, j] - 1 <= -0.02
    return lag(cond(m, X["red"]), X["r1"])


@idea("T4", -1, Z_, "小型股大漲", "市值 < 30 億、T 日漲 ≥ 4% 收紅K；分數＝T 日漲幅", reb=True,
      econ="小型股一點錢就能推高，跟進的是看漲幅排行的散戶；推升的人要靠隔天早上的買盤出貨。失效：主力連拉")
@E
def _t4():
    cap = _shares() * X["G"]["C"]
    return lag(cond(cap < 3e9, X["r1"] >= 0.04, X["red"]), X["r1"])


@idea("T5", -1, Z_, "外資幾乎沒有持股的散戶股大漲", "上月底外資持股 < 2%、T 日漲 ≥ 3% 收紅K；分數＝T 日漲幅", reb=True,
      econ="沒有法人定價的股票，漲跌是散戶互相搶；沒有長線買盤承接，隔天回吐。失效：法人開始建倉")
@E
def _t5():
    if "FH" not in X:
        z, M = X["side_file"]("qfii.json.gz"), np.full(X["intr"].shape, np.nan)
        for d, v in z.items():
            t = X["G"]["di"].get(d)
            if t is not None:
                for c, r in v.items():
                    j = X["ci"].get(c)
                    if j is not None and r[1] is not None:
                        M[t, j] = r[1]
        X["FH"] = X["prev"](pd.DataFrame(M).ffill(limit=70).to_numpy())
    return lag(cond(X["FH"] < 2, X["r1"] >= 0.03, X["red"]), X["r1"])


@idea("T6", -1, Z_, "盤中深跌後拉到大漲", "T 日最低比昨收低 ≥ 3%、收盤漲 ≥ 2%；分數＝收盤 − 最低的幅度", reb=True,
      econ="盤中反轉有一大段是當沖空單被迫回補，回補完買盤就沒了；隔天看到長紅K追進去的人接手。失效：真的有大買盤")
@E
def _t6():
    G = X["G"]
    return lag(cond(G["L"] / G["REF"] - 1 <= -0.03, X["r1"] >= 0.02, X["red"]), X["r1"] - (G["L"] / G["REF"] - 1))


@idea("T7", -1, Z_, "週末前大漲、週一早盤", "T 是當週最後一個交易日（隔 3～4 天才開盤）、T 日漲幅 Z > 1 收紅K；分數＝Z", reb=True,
      econ="散戶週末才有空看盤後資料選股，週一早上集中下單；買單在開盤用完。失效：週末有真正的利多")
@E
def _t7():
    d = [date.fromisoformat(x) for x in X["G"]["days"]]
    g = np.array([(b - a).days for a, b in zip(d, d[1:])] + [0])
    z = X["zs"](X["r1"])
    return lag(cond(((g >= 3) & (g <= 4))[:, None], z > 1, X["red"]), z)


@idea("T8", -1, Z_, "剛站上整數關卡", "T 日收盤第一次站上 50、100、500、1000 元（前一天在下面）、收紅K；分數＝T 日漲幅", reb=True,
      econ="站上整數關會上新聞、觸發追突破的買單；停利單也掛在整數上方，隔天開高正好出貨。失效：突破後軋空")
@E
def _t8():
    c, r = X["G"]["C"], X["G"]["REF"]
    m = np.zeros(c.shape, bool)
    for k in (50, 100, 500, 1000):
        m |= X["b"]((r < k) & (c >= k))
    return lag(cond(m, X["red"]), X["r1"])


@idea("T9", -1, Z_, "量縮創 60 日新高", "還原收盤創 60 日新高、T 日量 < 前 20 日均量 0.7 倍、收紅K；分數＝T 日漲幅", reb=True,
      econ="創高沒有量＝沒有新資金認同，只是沒人賣；隔天早上突破買盤用完就回落。失效：籌碼鎖定的主升段")
@E
def _t9():
    A = X["G"]["A"]
    return lag(cond(A > X["P"].rmax(A, 60), X["vr20"] < 0.7, X["red"]), X["r1"])


@idea("T10", -1, Z_, "全市場漲停很多時的強勢股", "T 日股池漲停家數占比是近 250 天最高的 20%、個股漲 ≥ 4% 收紅K；分數＝T 日漲幅", reb=True,
      econ="漲停一多散戶情緒最熱，隔天早上買不到漲停股的人去追次強的；情緒高點隔天最容易退。失效：多頭第一波")
@E
def _t10():
    q = pd.Series(np.nansum(X["islu"] & X["pool"], axis=1) / np.maximum(X["pool"].sum(1), 1))
    hot = (q.rolling(250, min_periods=200).rank(pct=True) >= 0.8).to_numpy()
    return lag(cond(hot[:, None], X["r1"] >= 0.04, X["red"]), X["r1"])


@idea("T11", -1, Z_, "開高走低但還是上漲", "T 日開高 ≥ 3%、收黑K、收盤仍上漲；分數＝開盤到收盤的跌幅", reb=True,
      econ="早盤追進的人當天就套牢，但漲跌幅看起來還是紅的，隔天又有新的人追；套牢的人趁開高賣。失效：洗盤")
@E
def _t11():
    return lag(cond(X["on"] >= 0.03, X["black"], X["r1"] > 0), -X["intr"])


@idea("T12", -1, Z_, "注意股退燒後的第一根紅K", "T 日前 2～10 天內被公布過注意、最近 2 天沒有，T 日漲 ≥ 2% 收紅K；分數＝T 日漲幅", reb=True,
      econ="熱度過了、短線客都還套在裡面；反彈一根紅K，套牢的人隔天開高就賣。失效：第二波")
@E
def _t12():
    n = X["notice"]().astype(float)
    old = X["b"](X["prev"](X["prev"](rm(n, 9, 9))) > 0)
    new = X["b"](X["P"].rmean(n, 2, 2) > 0)
    return lag(cond(old, ~new, X["r1"] >= 0.02, X["red"]), X["r1"])


@idea("T13", -1, Z_, "一年低點附近的急彈", "還原收盤離一年最低 ≤ 10%、T 日漲幅 Z > 1 收紅K；分數＝Z", reb=True,
      econ="空頭回補和搶反彈推出來的一天行情，基本面沒變；套牢一整年的人逢高就賣。失效：真正落底")
@E
def _t13():
    A = X["G"]["A"]
    lo = np.fmin(-X["P"].rmax(-A, 250), A)
    z = X["zs"](X["r1"])
    return lag(cond(A / lo - 1 <= 0.10, z > 1, X["red"]), z)


@idea("T14", -1, Z_, "第二根長紅量縮", "T−1、T 日都漲 ≥ 3%、T 日量 < T−1 日 0.8 倍、收紅K；分數＝兩天漲幅", reb=True,
      econ="第二天漲靠的是前一天的人惜售，追的人變少；第三天早上沒有新買盤。失效：鎖碼")
@E
def _t14():
    v, r = X["G"]["V"], X["r1"]
    return lag(cond(X["prev"](r) >= 0.03, r >= 0.03, v < 0.8 * X["prev"](v), X["red"]), r + X["prev"](r))


# ------------------------------------------------------------------ 七、盤中（research_dt50_m1.py 算；樣本內 2020-06～2023-12、樣本外 2024 起）
for _k, _s, _n, _r, _e in (
    ("I1", -1, "09:30 跌破開盤價又在均價線下", "09:30 價格 < 開盤價、< 當天成交均價（VWAP）→ 09:30 空、收盤補", "早盤買進的人到 09:30 平均都虧錢，接下來的反彈都是解套賣壓。失效：10 點後法人進場"),
    ("I2", -1, "早盤創高失敗", "09:15～10:30 創當天新高後跌破均價線 → 跌破那分鐘的下一分鐘空、收盤補", "追突破的人停損都放在均價線附近，跌破時一起賣。失效：洗盤"),
    ("I3", 1, "12:30 空單回補", "12:30 比開盤跌 ≥ 3%、沒跌停 → 12:30 買、13:20 賣", "當沖空單尾盤一定要買回（不然要付借券費、違約），是不看價格的買單。失效：多單也要平倉，賣壓更大"),
    ("I4", -1, "12:30 多單平倉", "12:30 比開盤漲 ≥ 3%、離漲停 ≥ 2% → 12:30 空、13:20 補", "當沖多單尾盤要賣（沒錢交割），賣單集中在最後一小時。失效：鎖漲停"),
    ("I5", -1, "開盤 5 分鐘爆量拉高", "09:00～09:04 漲 ≥ 2%、量 ≥ 前一天全日量 10% → 09:05 空、收盤補", "開盤衝動買單在前 5 分鐘用完，後面沒人接。失效：真正的搶進"),
    ("I6", 1, "開盤 5 分鐘急殺", "09:00～09:04 跌 ≥ 3% → 09:05 買、10:00 賣", "停損市價單在前 5 分鐘打穿掛單，掛單補回來後彈回。失效：利空")):
    IDEAS[_k] = {"side": _s, "cat": I_, "name": _n, "rule": _r, "econ": _e, "m1": True, "fn": None}
