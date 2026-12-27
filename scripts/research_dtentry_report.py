#!/usr/bin/env python3
"""
當沖進場優化的報告素材：各策略新舊版數值、10 題專屬攻防、合併組合、案例、圖、逐筆明細
先跑 research_dtentry.py 的 cache → sim → scan → judge，再跑這支（約 1 分鐘）
輸出 docs/research/dtentry.md 的表格、docs/research/dtentry/questions.md、docs/research/img/dtentry_*.png、data/research/reports/dtentry_trades.csv、data/research/dtentry/{report,score}.json
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

import research_dtentry as R

warnings.filterwarnings("ignore")
ROOT = R.ROOT
ORDER = "LGHTAWVXCDE"
NEW = {"L": "09:01 進場（原本 09:05）", "G": "09:05 進場，分數在前 50% 才空", "H": "09:01 進場，分數在前 70% 才空", "T": "拉高 1% 後轉弱才空，停損改高點上方 0.5%", "A": "分數在前 50% 才空",
       "W": "開高幅度不在最低三分之一才空", "V": "分數在前 70% 才空", "X": "力竭條件放寬、等到 10:30，停損改高點上方 0.5%", "C": "開盤漲幅比類股高的才空", "D": "09:05 進場（原本 09:00）", "E": "前一天加權沒有大漲才空"}
SC, CO = R.scores()


def third(q, col, hi=False):
    """拿掉樣本內最低（hi＝最高）三分之一；缺值保留"""
    x = q[col][(q.d <= R.IS[1]) & q.base.notna()].astype(float)
    return ~(q[col] > x.quantile(2 / 3)) if hi else ~(q[col] <= x.quantile(1 / 3))


def pick(k, q):
    """→ (新版每筆毛報酬, 進場分鐘, 對應進場價欄位)"""
    s5, s1 = CO["s5_切點"], CO["s1_切點"]
    c = {"L": "m1", "G": "m5", "H": "m1", "T": "lo90_s", "A": "m5", "W": "m20", "V": "ev45", "X": "ev90_s", "C": "m0", "D": "m5", "E": "m0"}[k]
    keep = {"G": lambda: q.s5 >= s5[50], "H": lambda: q.s1 >= s1[30], "A": lambda: q.s5 >= s5[50], "W": lambda: third(q, "今開跳空"), "V": lambda: q.s5 >= s5[30],
            "C": lambda: third(q, "今開減類股"), "E": lambda: third(q, "加權1日", True)}.get(k, lambda: q.d > "")()
    return q[c].where(keep), q["t_" + c], c


Q = {k: R.load(k).merge(SC, on=["d", "c"], how="left") for k in ORDER}
CAP = {k: R.cap_of(Q[k]) for k in ORDER}


def m2(k, r, t=None, cost=R.COST, full=False):
    q = Q[k]
    cap = R.ncap(q, r, CAP[k])
    if t is not None:
        r, cost = r - R.pd_series(R.real_cost(t), q), 0
    return [R.met(q, r, cap, *w, cost=cost, full=full) for w in (R.IS, R.OOS, (R.IS[0], R.OOS[1]))]


def f(o):
    return f"{o['sh']:.2f}／{o['avg']:+.2f}%" if "sh" in o else f"只有 {o['n']} 筆"


def longest(p):
    e = np.r_[0, p.cumsum()]
    pk, best, n = np.maximum.accumulate(e), 0, 0
    for a, b in zip(e, pk):
        n = 0 if a >= b - 1e-12 else n + 1
        best = max(best, n)
    return best


def table(k):
    """數值表：現行、新版 × 樣本內、樣本外"""
    q, out = Q[k], []
    r, t, c = pick(k, q)
    for lab, x, tt, col in (("現行", q.base, q.t_base, R.BASE[k]), ("新版", r, t, c)):
        ms, rs, cap = m2(k, x, full=True), m2(k, x, tt), R.ncap(q, x, CAP[k])
        ok, yr = x.notna(), {}
        full = ms[2]
        y = pd.Series(full["p"]).groupby([d[:4] for d in full["days"]]).sum() * 100
        yr = {a: round(float(b), 1) for a, b in y.items()}
        out.append({"ver": lab, "rule": "現行規則" if lab == "現行" else NEW[k], "cap": cap, "is": {a: b for a, b in ms[0].items() if a not in ("p", "days")}, "oos": {a: b for a, b in ms[1].items() if a not in ("p", "days")},
                    "all": {a: b for a, b in full.items() if a not in ("p", "days")}, "real": [z["sh"] for z in rs], "realavg": [z["avg"] for z in rs], "ddd": longest(full["p"]), "ny": full["n"] / len(full["p"]) * 245,
                    "use": float(q[ok].groupby("d").size().clip(upper=cap).sum() / len(full["p"]) / cap * 100), "dayshare": q.d[ok].nunique() / len(full["p"]) * 100,
                    "stop": float(q["s_" + col][ok].mean() * 100), "year": yr, "p": full["p"], "days": full["days"], "amt": float(q["成交值"][ok].median()), "z1325": f(m2(k, q["z_" + col].where(ok))[1]) if "z_" + col in q else ""})
    return out


T = {k: table(k) for k in ORDER}

# ---------- 十題專屬攻防：（質疑, [(標籤, 報酬)], 結論） ----------


def qa():
    s5, s1 = CO["s5_切點"], CO["s1_切點"]
    o = {}
    q = Q["L"]
    n, g, r, b = q.groupby("d").c.transform("count"), q["今開跳空"], q.m1, q.m1.notna() & q.m5.notna()
    o["L"] = [
        ("既然是漲停隔天的追價，為什麼不等散戶追價力竭再空？", [("09:01 直接空", r), ("等拉高 1% 後轉弱", q.lo90), ("同上，停損改高點", q.lo90_s)], "守住：等轉弱停損會變少，但空到的價格更低、漏掉一開盤就跌的，樣本外每筆少一半以上"),
        ("早 4 分鐘進場，不是更容易被停損嗎？", [("現行 09:05", q.base), ("09:01", r)], f"守住：停損率確實從 {q.s_m5.mean() * 100:.1f}% 升到 {q.s_m1.mean() * 100:.1f}%，多做的 {int((q.m1.notna() & q.m5.isna()).sum())} 筆（09:05 前就碰停損）每筆平均 {(q.m1[q.m1.notna() & q.m5.isna()].mean() - R.COST) * 100:+.2f}%，但其他筆的價格改善蓋過它"),
        ("會不會只是多做或少做了幾檔，不是真的價格比較好？", [("兩種都做得到的，09:05 進", q.m5.where(b)), ("同一批，09:01 進", q.m1.where(b))], "守住：同一批股票早進場每筆就多賺，有數據支持（這一批已排除 09:05 前停損的，所以兩個數字都偏高，只看差距）"),
        ("09:01 是不是剛好挑到的一分鐘？", [("09:00 開盤", q.m0), ("09:02", q.m2), ("09:03", q.m3), ("09:10", q.m10)], "守住：09:01～09:03 都比 09:05 好；09:00 開盤反而差，代表開盤後第一分鐘還會再衝一下"),
        ("開高 2～5% 都一樣好嗎？", [("開高 2～3%", r.where(g < .03)), ("開高 3～4%", r.where((g >= .03) & (g < .04))), ("開高 4～5%", r.where(g >= .04))], "證據不夠：三段都賺，但哪一段最好，樣本內外相反，不能再縮範圍"),
        ("大盤前一天漲的時候也該空嗎？", [("前一天加權漲", r.where(q["加權1日"] >= 0)), ("前一天加權跌", r.where(q["加權1日"] < 0))], "守住：兩種都賺，所以這個策略不需要大盤條件"),
        ("類股昨天很強，會不會把它繼續往上帶？", [("類股昨天漲超過 1%", r.where(q["K類股1日"] > .01)), ("類股昨天沒那麼強", r.where(q["K類股1日"] <= .01))], "守住：類股強也賺，不需要類股條件"),
        ("已經漲很多的才會跌？", [("20 天漲超過 30%", r.where(q["個股20日"] > .3)), ("20 天漲 30% 以下", r.where(q["個股20日"] <= .3))], "守住：沒漲很多的也賺，賺的是漲停隔天的追價，不是漲多"),
        ("會不會只靠漲停很多檔的那幾天？", [("當天 1～2 檔", r.where(n <= 2)), ("當天 3 檔以上", r.where(n >= 3))], "守住：兩種日子都賺"),
        ("不確定哪個時間好，分兩批不是更穩？", [("09:01、09:05 各一半", (q.m1 + q.m5.fillna(R.COST)) / 2)], "守住：分兩批落在兩者中間，沒有比較好")]
    q, sc, ct = Q["H"], Q["H"].s1, s1[30]
    r, g = q.m1.where(sc >= ct), q["今開跳空"]
    o["H"] = [
        ("會不會是提早到 09:01 的功勞，分數根本沒用？", [("只提早到 09:01、不看分數", q.m1), ("09:01＋分數", r), ("09:05＋分數", q.m5.where(sc >= ct))], "守住：兩個都有貢獻；只看分數、不改時間，樣本外也比現行好"),
        ("分數低的真的比較差？", [("被砍掉的那三成", q.m1.where(sc < ct))], "守住：被砍掉的樣本外是虧的"),
        ("分數是不是只等於「前一天加權收跌」？", [("前一天加權跌就做", q.m1.where(q["加權1日"] < 0)), ("加權漲但分數過關", q.m1.where((q["加權1日"] >= 0) & (sc >= ct)))], "攻破一半：單一條件的夏普就跟分數差不多、每筆還更高；分數的好處是加權漲的日子也能挑出會賺的，總獲利多約 16%（樣本內）、33%（樣本外）"),
        ("類股條件有幫助嗎？", [("只用大盤條件重算分數", alt("H", "mk")), ("只用類股和個股條件", alt("H", "st"))], "攻破：主要靠大盤條件，類股和個股條件單獨用比較弱、加進去也沒有更好"),
        ("分數的權重會不會是湊出來的？", [("最重要的 8 個條件每個都 1 分", alt("H", "eq")), ("權重壓得更平", alt("H", 3000)), ("權重放得更開", alt("H", 100))], "守住：換算法結果差不多"),
        ("晚一分鐘下單怎麼辦？", [("09:02", q.m2.where(sc >= ct)), ("09:03", q.m3.where(sc >= ct)), ("09:10", q.m10.where(sc >= ct))], "證據不夠：晚一分鐘每筆就少約 0.06～0.09%，但仍贏現行；手動下單應以 09:02～09:03 的數字估計"),
        ("開高越多，跌得越多？", [("開高 0～1%", r.where(g < .01)), ("開高 1～3%", r.where((g >= .01) & (g < .03))), ("開高 3% 以上", r.where(g >= .03))], "攻破：開高 3% 以上樣本外沒賺；這是看過樣本外才發現的，先不改"),
        ("為什麼不等追價力竭？", [("分數＋拉高 1% 後轉弱", q.lo90.where(sc >= ct)), ("分數＋跌回均價以下", q.vw.where(sc >= ct))], "守住（不等）：約一半的股票開盤後根本不拉高，這些才是賺最多的，等力竭會全部漏掉"),
        ("昨天已經漲很多的強勢股會不會續強把我軋掉？", [("20 天漲幅高的一半", half(q, r, "個股20日", 1)), ("20 天漲幅低的一半", half(q, r, "個股20日", 0))], "證據不夠：樣本內強勢股好、樣本外弱勢股好，方向相反"),
        ("最近變差了，新版救得回來嗎？", [("2024", yr(q, r, "2024")), ("2025", yr(q, r, "2025")), ("2026", yr(q, r, "2026"))], "證據不夠：2025 年新版每筆只剩 +0.06%（現行 −0.07%），扣掉真實滑價等於沒賺")]
    q, sc, ct = Q["G"], Q["G"].s5, s5[50]
    r, g = q.m5.where(sc >= ct), q["今開跳空"]
    o["G"] = [
        ("砍掉一半，是不是只是少做、碰巧避開？", [("留下的一半", r), ("砍掉的一半", q.m5.where(sc < ct))], "守住：砍掉的一半樣本外每筆 −0.13%；隨機砍一半 1,000 次，只有 3% 比它好"),
        ("只看「前一天加權跌」不就好了？", [("前一天加權跌就做", q.m5.where(q["加權1日"] < 0))], "守住：樣本外比分數差"),
        ("加權漲的日子，分數還挑得出來嗎？", [("加權漲、分數過關", q.m5.where((q["加權1日"] >= 0) & (sc >= ct))), ("加權跌、分數不過", q.m5.where((q["加權1日"] < 0) & (sc < ct)))], "守住：加權漲但分數過關仍賺；加權跌但分數不過，樣本外是虧的（只有 73 筆）"),
        ("大盤和類股，哪一個在出力？", [("只用大盤條件", alt("G", "mk")), ("只用類股和個股條件", alt("G", "st"))], "守住：兩組各自都有用，樣本外大盤比較重要"),
        ("權重是不是湊的？", [("最重要的 8 個條件每個都 1 分", alt("G", "eq")), ("權重壓得更平", alt("G", 3000)), ("權重放得更開", alt("G", 100))], "守住：都比現行好；最簡化的版本樣本外比較弱"),
        ("為什麼不一起提早到 09:01？", [("09:01＋分數", q.m1.where(sc >= ct)), ("09:02＋分數", q.m2.where(sc >= ct)), ("09:10＋分數", q.m10.where(sc >= ct))], "守住（留 09:05）：樣本外 09:01、09:02 都比 09:05 差，而且滑價較大；這裡的分數要 09:05 才算得出來，09:01、09:02 兩欄只是對照，實際做不到"),
        ("沒有法人撐的股票，等反彈力竭再空會更好？", [("分數＋拉高 1% 後轉弱", q.lo90.where(sc >= ct)), ("分數＋跌回均價以下", q.vw.where(sc >= ct))], "守住（不等）：樣本外差不多，樣本內少一半"),
        ("開高 0～3% 的範圍要不要縮？", [("開高 0～1%", r.where(g < .01)), ("開高 1～3%", r.where(g >= .01))], "證據不夠：開高 1～3% 兩段都比較好，但開高少的也賺，先不縮"),
        ("這幾天漲很多的才值得空？", [("20 天漲幅高的一半", half(q, r, "個股20日", 1)), ("20 天漲幅低的一半", half(q, r, "個股20日", 0))], "守住：兩邊差不多，不需要再加漲幅條件"),
        ("85g 近三年幾乎沒賺，新版是真的好還是只是少虧？", [("2024", yr(q, r, "2024")), ("2025", yr(q, r, "2025")), ("2026", yr(q, r, "2026"))], "證據不夠：三年都是正的，但 2025 年每筆只有 +0.12%；扣真實滑價後樣本外夏普 0.72，回撤沒有改善")]
    q, ct = Q["T"], None
    r, tr = q.lo90_s, q.lo90.notna()
    o["T"] = [
        ("等不到轉弱就放棄，會不會漏掉最好的？", [("沒等到的，原本 09:05 空", q.m5.where(~tr)), ("等得到的，原本 09:05 空", q.m5.where(tr))], "證據不夠：樣本內漏掉的其實會賺，樣本外才是虧的，前後相反"),
        ("好處來自「等」還是「停損改近」？", [("只等、停損不改", q.lo90), ("等＋停損改高點上方 0.5%", r)], "攻破一半：樣本內只等是變差的，好處主要來自停損改近"),
        ("拉高 1% 會不會太寬鬆？", [("拉高 2% 後轉弱", q.lo90b_s), ("現行早盤力竭條件", q.ex90)], "守住：拉高 2% 每筆更高、但筆數少一半；照早盤力竭的嚴格條件反而變差"),
        ("等到 10:30 會不會太久？", [("最晚 09:45", q.lo45_s)], "守住：最晚 09:45 也差不多"),
        ("換一種轉弱的定義還有效嗎？", [("跌回均價以下", q.vw_s), ("從高點回落 1.5%", q.pb_s), ("跌破開盤價", q.op_s)], "攻破：換定義後樣本內三種都比現行差，結果要看用哪一種定義"),
        ("直接提早到 09:01 不是更好？", [("09:01", q.m1), ("09:02", q.m2)], "證據不夠：09:01 兩段都比現行好，但 09:02 就沒了，太依賴那一分鐘"),
        ("人氣王前一天大盤漲還要空嗎？", [("前一天加權漲", r.where(q["加權1日"] >= 0)), ("前一天加權跌", r.where(q["加權1日"] < 0))], "守住：兩種都賺，不需要大盤條件"),
        ("會不會只賺飆股？", [("20 天漲超過 30%", r.where(q["個股20日"] > .3)), ("20 天漲 30% 以下", r.where(q["個股20日"] <= .3))], "守住：兩種都賺，飆股比較多"),
        ("開高多的比較好空？", [("開高超過 1%", r.where(q["今開跳空"] > .01)), ("開高 0～1%", r.where(q["今開跳空"] <= .01))], "攻破：開高少的反而比較好，和「開高才有追價」的說法不合"),
        ("每年都比較好嗎？", [("2022", yr(q, r, "2022")), ("2022 現行", yr(q, q.base, "2022")), ("2025", yr(q, r, "2025")), ("2025 現行", yr(q, q.base, "2025"))], "攻破：2022、2023、2026 比現行差，好處集中在 2020、2021、2024、2025；每天損益差距的 t 值 −0.7，等於沒證明")]
    q, sc, ct = Q["A"], Q["A"].s5, s5[50]
    r = q.m5.where(sc >= ct)
    o["A"] = [
        ("砍掉的一半是虧的嗎？", [("留下", r), ("砍掉", q.m5.where(sc < ct))], "攻破一半：砍掉的還是小賺，所以總獲利會少 28%（樣本內）、17%（樣本外），換來回撤減半"),
        ("只看前一天加權跌就好？", [("前一天加權跌就做", q.m5.where(q["加權1日"] < 0))], "攻破：一個條件就和分數一樣好，每筆還更高"),
        ("加權漲的日子，分數挑得出來嗎？", [("加權漲、分數過關", q.m5.where((q["加權1日"] >= 0) & (sc >= ct)))], "攻破：樣本內幾乎沒賺，分數在加權漲的日子沒什麼用"),
        ("50% 這個門檻是不是剛好？", [("砍 30%", q.m5.where(sc >= s5[30])), ("砍 40%", q.m5.where(sc >= s5[40])), ("砍 60%", q.m5.where(sc >= s5[60]))], "守住：砍 30%～60% 都差不多"),
        ("黑 K 策略應該等散戶早盤追價力竭？", [("等拉高 1% 後轉弱、停損改高點", q.lo90_s), ("只等、停損不改", q.lo90)], "證據不夠：樣本外夏普和回撤都改善，樣本內夏普變差、總獲利少一半；沒拉高就直接跌的那 36% 占了現行獲利的 89%（樣本內）、117%（樣本外）"),
        ("開低的也該空嗎？", [("開高超過 1%", r.where(q["今開跳空"] > .01)), ("開低", r.where(q["今開跳空"] < 0))], "守住：都賺，開低的比較弱"),
        ("類股今天開低，是不是已經跌完了？", [("類股開高", r.where(q["今開K類股跳空"] > 0)), ("類股開低", r.where(q["今開K類股跳空"] <= 0))], "守住：類股開低時比較弱但仍賺，分數裡已經有這個條件"),
        ("小型股才有用？", [("成交值 10 億以上", r.where(q["成交值"] >= 10)), ("成交值 10 億以下", r.where(q["成交值"] < 10))], "守住：大小都賺"),
        ("飆股會不會被軋？", [("20 天漲超過 30%", r.where(q["個股20日"] > .3)), ("20 天漲 30% 以下", r.where(q["個股20日"] <= .3))], "守住：飆股每筆更高"),
        ("最近三年有改善嗎？", [("2024", yr(q, r, "2024")), ("2025", yr(q, r, "2025")), ("2026", yr(q, r, "2026")), ("2026 現行", yr(q, q.base, "2026"))], "證據不夠：2024、2025 改善，2026 沒有；隨機砍一半有 7% 會比它好，沒過 5% 標準")]
    q, sc = Q["W"], Q["W"].s5
    keep = third(q, "今開跳空")
    r, g = q.base.where(keep), q["今開跳空"]
    o["W"] = [
        ("開高少的真的比較差？", [("被砍掉的三分之一", q.base.where(~keep))], "守住：被砍掉的樣本內沒賺、樣本外每筆只有一半左右"),
        ("那開高越多越好嗎？", [("開高 1% 以下、沒被砍的", r.where(g <= .01)), ("開高超過 1%", r.where(g > .01))], "攻破：不是越高越好，只是開平附近的比較差"),
        ("族群弱勢，大盤前一天跌會更好？", [("前一天加權跌", q.base.where(q["加權1日"] < 0)), ("前一天加權漲", q.base.where(q["加權1日"] >= 0))], "證據不夠：樣本內跌比較好，樣本外夏普反而是漲比較好"),
        ("用綜合分數挑呢？", [("砍 30%", q.base.where(sc >= s5[30])), ("砍 50%", q.base.where(sc >= s5[50]))], "證據不夠：樣本內變好、樣本外沒有"),
        ("為什麼等到 09:20，不早一點？", [("09:01", q.m1), ("09:05", q.m5), ("09:10", q.m10)], "守住（留 09:20）：早進場樣本內好，但樣本外回撤從 −11% 變成 −27%"),
        ("等反彈力竭再空？", [("拉高 1% 後轉弱", q.lo90), ("跌回均價以下", q.vw)], "守住（不等）：樣本外明顯變差"),
        ("今天類股已經開低，再空會不會太晚？", [("類股開高", q.base.where(q["今開K類股跳空"] > 0)), ("類股開低", q.base.where(q["今開K類股跳空"] <= 0))], "證據不夠：類股開低時比較弱，但只有約一成的筆數"),
        ("漲多的弱勢族群才會跌？", [("20 天漲超過 30%", r.where(q["個股20日"] > .3)), ("20 天漲 30% 以下", r.where(q["個股20日"] <= .3))], "守住：兩種都賺"),
        ("便宜滑價才撐得住？", [("每筆再多付 0.1%", r - .001), ("每筆再多付 0.2%", r - .002)], "攻破：每筆只賺 0.2% 出頭，多付 0.2% 樣本內就沒了"),
        ("每年都改善嗎？", [("2024", yr(q, r, "2024")), ("2025", yr(q, r, "2025")), ("2026", yr(q, r, "2026")), ("2026 現行", yr(q, q.base, "2026"))], "證據不夠：2020～2025 每年都稍好，2026 稍差；隨機砍有 12% 會比它好")]
    q, sc, ct = Q["V"], Q["V"].s5, s5[30]
    r = q.base.where(sc >= ct)
    o["V"] = [
        ("被砍掉的真的差？", [("被砍掉的", q.base.where(sc < ct))], "守住：樣本內是虧的，樣本外只剩小賺"),
        ("換門檻還有效嗎？", [("砍 20%", q.base.where(sc >= s5[20])), ("砍 40%", q.base.where(sc >= s5[40])), ("砍 50%", q.base.where(sc >= s5[50]))], "攻破：砍 40% 樣本外就輸給現行"),
        ("只看前一天加權跌？", [("前一天加權跌就做", q.base.where(q["加權1日"] < 0))], "證據不夠：每筆更高但樣本外夏普比現行低，筆數少一半"),
        ("名稱是當沖比暴增，已經有等力竭，還需要等嗎？", [("不等，09:05 直接空", q.m5), ("不等，09:01 直接空", q.m1)], "守住：等力竭每筆高一倍；不等的筆數多 5 倍、每筆只剩 0.2～0.3%"),
        ("力竭條件放寬呢？", [("拉高 1% 就算、等到 10:30", q.lo90), ("同上、停損改高點", q.lo90_s)], "守住：放寬後樣本外變差"),
        ("小型股也有效？", [("成交值 10 億以上", r.where(q["成交值"] >= 10)), ("成交值 10 億以下", r.where(q["成交值"] < 10))], "攻破：成交值 10 億以下兩段都沒賺，這是最值得另外登記驗證的條件"),
        ("開高多寡有差嗎？", [("開高超過 1%", r.where(q["今開跳空"] > .01)), ("開高 0～1%", r.where(q["今開跳空"] <= .01))], "攻破：開高 1% 以下樣本內沒賺，賺的都來自開高超過 1%"),
        ("類股今天開低還要空？", [("類股開高", r.where(q["今開K類股跳空"] > 0)), ("類股開低", r.where(q["今開K類股跳空"] <= 0))], "證據不夠：類股開低只有約 50～60 筆"),
        ("飆股會不會軋？", [("20 天漲超過 30%", r.where(q["個股20日"] > .3)), ("20 天漲 30% 以下", r.where(q["個股20日"] <= .3))], "守住：兩種都賺"),
        ("2022、2023 是虧的，新版救得回來嗎？", [("2022", yr(q, r, "2022")), ("2023", yr(q, r, "2023")), ("2023 現行", yr(q, q.base, "2023"))], "攻破：兩年都還是虧，只是少虧一點")]
    q, sc = Q["X"], Q["X"].s5
    r = q.ev90_s
    o["X"] = [
        ("放寬條件會不會只是多做很多爛的？", [("現行", q.base), ("放寬後", r)], "攻破：每筆從 +0.76／+0.45% 降到 +0.48／+0.36%，靠多做 2.6 倍的筆數撐總獲利"),
        ("好處來自放寬、等更久，還是停損改近？", [("只放寬、最晚 09:45", q.ev45), ("放寬、最晚 09:45、停損改高點", q.ev45_s), ("現行、只改停損", q.ex45_s)], "攻破：等到 10:30 沒有幫助，最晚 09:45＋停損改高點樣本外反而更好；這是事後看到的，另外登記驗證"),
        ("連續創高這個條件需要嗎？", [("現行條件等到 10:30", q.ex90), ("不限連續創高等到 10:30", q.ev90)], "證據不夠：差距不大"),
        ("早盤力竭真的比不等好？", [("同一批候選 09:05 直接空", q.m5), ("09:01 直接空", q.m1)], "攻破一半：直接空的夏普差不多，但每筆只有一半、筆數約 10 倍；等力竭的價值是每筆賺多，不是夏普高"),
        ("拉高 1% 就算力竭呢？", [("拉高 1%、最晚 09:45", q.lo45), ("拉高 1%、最晚 10:30", q.lo90)], "證據不夠：夏普更高但每筆只剩 0.26%，扣真實滑價後優勢變小"),
        ("加上大盤類股分數？", [("現行＋砍 30%", q.base.where(sc >= s5[30])), ("現行＋砍 50%", q.base.where(sc >= s5[50]))], "攻破：樣本內更好、樣本外沒有"),
        ("小型股也有效？", [("成交值 10 億以上", r.where(q["成交值"] >= 10)), ("成交值 10 億以下", r.where(q["成交值"] < 10))], "守住：大的明顯較好，小的也沒虧"),
        ("開低再拉高的也算追價？", [("開低", r.where(q["今開跳空"] < 0)), ("開高超過 1%", r.where(q["今開跳空"] > .01))], "守住：都賺，開高的比較好"),
        ("前一天加權漲也做？", [("前一天加權漲", q.base.where(q["加權1日"] >= 0)), ("前一天加權跌", q.base.where(q["加權1日"] < 0))], "證據不夠：樣本內跌好很多，樣本外沒有"),
        ("每年都比較好嗎？", [("2023", yr(q, r, "2023")), ("2023 現行", yr(q, q.base, "2023")), ("2025", yr(q, r, "2025")), ("2025 現行", yr(q, q.base, "2025"))], "攻破：7 年裡只有 2024 年每筆比現行高")]
    q = Q["C"]
    keep, g = third(q, "今開減類股"), q["今開跳空"]
    r = q.base.where(keep)
    o["C"] = [
        ("融券回補完沒有買盤了，為什麼反而要空開得比類股高的？", [("被砍掉：開得比類股低", q.base.where(~keep))], "守住：開得比類股低的樣本內是虧的，代表弱的已經先反映"),
        ("一定要跟類股比？自己不開低就好？", [("自己開平或開高", q.base.where(g >= 0)), ("自己開低", q.base.where(g < 0))], "攻破：只看自己不開低就幾乎一樣好，類股不是必要"),
        ("改跟全市場比？", [("比全市場平均開盤高", q.base.where(third(q.assign(x=g - q["今開股池跳空"]), "x")))], "攻破：跟全市場比一樣好，重點是「今天開盤相對強」"),
        ("類股的定義換掉還有效？", [("改用主要業務分類", q.base.where(third(q.assign(x=g - q["今開M類股跳空"]), "x")))], "守住：有效但弱一點"),
        ("三分之一是剛好挑到的？", [("砍兩成", cut(q, "今開減類股", .2)), ("砍一半", cut(q, "今開減類股", .5)), ("砍三分之二", cut(q, "今開減類股", 2 / 3))], "守住：砍多砍少都比現行好"),
        ("開盤價是 09:00 才知道，怎麼還能空在 09:00？", [("09:01 才進", q.m1.where(keep)), ("09:02 才進", q.m2.where(keep)), ("09:05 才進", q.m5.where(keep))], "攻破：09:01 進場再扣真實滑價，夏普只剩 0.89／1.44，輸給現行 1.09／1.59。只能用 08:59 試撮價先判斷，但沒有歷史試撮資料可以驗證"),
        ("等反彈力竭呢？", [("拉高 1% 後轉弱", q.lo90.where(keep)), ("現行早盤力竭條件", q.ex90.where(keep))], "守住（不等）：只有三成會拉高，等的話漏掉大部分獲利"),
        ("是自己強，還是整個類股都強？", [("自己開高、類股也開高", r.where((g > 0) & (q["今開K類股跳空"] > 0))), ("自己開高、類股沒跟", r.where((g > 0) & (q["今開K類股跳空"] <= 0)))], "證據不夠：類股沒跟的樣本外只有 62 筆"),
        ("這策略要用個股期做，期貨價差扣掉還有嗎？", [("新版再多付 0.18%", r - .0018), ("新版再多付 0.36%", r - .0036), ("現行再多付 0.36%", q.base - .0036)], "攻破：多付 0.36% 樣本內就沒了；新版比現行耐得住，但還是要等期貨實測價差"),
        ("會不會只有某幾年有？", [("2021", yr(q, r, "2021")), ("2022", yr(q, r, "2022")), ("2025", yr(q, r, "2025")), ("2026", yr(q, r, "2026"))], "證據不夠：七年都是正的，但大部分來自 2022、2026")]
    return o


def cut(q, col, p):
    x = q[col][(q.d <= R.IS[1]) & q.base.notna()].astype(float)
    return q.base.where(~(q[col] <= x.quantile(p)))


def half(q, r, col, hi):
    v = q[col][q.d <= R.IS[1]].median()
    return r.where(q[col] > v) if hi else r.where(q[col] <= v)


def yr(q, r, y):
    return r.where(q.d.str[:4] == y)


_P: dict = {}


def alt(k, how):
    """換一種算分數的方法（只用大盤／只用類股個股／前 8 大等權／不同壓縮強度），砍一樣多"""
    q = Q[k]
    ent, cols, p = ("m1", R.OPENF, 30) if k == "H" else ("m5", R.FACT, 50)
    if ent not in _P:
        P = R.pool()
        _P[ent] = P[P[ent].notna() & (P.d <= R.IS[1])]
    T_ = _P[ent]
    y, mk = (T_[ent] - R.COST).to_numpy() * 100, [c for c in cols if c in R.G_PRE + R.G_OPEN + R.G_IN]
    cc = {"mk": mk, "st": [c for c in cols if c not in mk]}.get(how, cols)
    Z = R.ranks(T_, cc, T_)
    b = R.ridge(Z, y, how if isinstance(how, int) else R.LAM)[1:]
    if how == "eq":
        t = np.argsort(-abs(b))[:8]
        w = np.zeros(len(b))
        w[t] = np.sign(b[t])
        b = w
    return q[ent].where(R.ranks(q, cc, T_) @ b >= np.quantile(Z @ b, p / 100))


def qa_md():
    L = []
    for k, rows in qa().items():
        L += [f"### {R.NAME[k]}（新版：{NEW[k]}）", "", "| # | 質疑 | 實測：樣本內 → 樣本外（夏普／每筆淨賺） | 結論 |", "|---|---|---|---|"]
        for i, (a, v, c) in enumerate(rows, 1):
            cells = []
            for lab, x in v:
                if lab[:3] == "202":
                    cells.append(f"{lab}：每筆 {yearmet(k, x, lab[:4])}")
                    continue
                m = m2(k, x)
                cells.append(f"{lab}：{f(m[0])} → {f(m[1])}")
            L.append(f"| {i} | {a} | {'<br>'.join(cells)} | {c} |")
        L.append("")
    return "\n".join(L)


def yearmet(k, x, y):
    """單一年度：每筆平均"""
    r = x[x.notna() & (Q[k].d.str[:4] == y)] - R.COST
    return f"{r.mean() * 100:+.2f}%（{len(r)} 筆）"


def wait_md():
    L = ["| 策略 | 會拉高再轉弱的比例 | 這些股票：直接空 → 等轉弱才空（每筆） | 停損率 | 沒拉高就跌的：直接空每筆 | 沒拉高的占總獲利 |", "|---|---|---|---|---|---|"]
    for k in "LGHAWXTVCDE":
        q = Q[k]
        t0 = "m5" if k in "VX" else ("m1" if k in "CDE" else R.BASE[k])
        c = [[] for _ in range(5)]
        for w in (R.IS, R.OOS):
            z = q[(q.d >= w[0]) & (q.d <= w[1]) & q[t0].notna()]
            h, C, m = z.lo90.notna(), R.COST, z[t0]
            c[0].append(f"{h.mean() * 100:.0f}%")
            c[1].append(f"{(m[h].mean() - C) * 100:+.2f}% → {(z.lo90[h].mean() - C) * 100:+.2f}%")
            c[2].append(f"{z['s_' + t0][h].mean() * 100:.0f}% → {z.s_lo90[h].mean() * 100:.0f}%")
            c[3].append(f"{(m[~h].mean() - C) * 100:+.2f}%")
            tot = (m - C).sum()
            c[4].append(f"{(m[~h] - C).sum() / tot * 100:.0f}%" if tot > 0 else "原本就虧")
        L.append(f"| {R.NAME[k]} | " + " | ".join("；".join(x) for x in c) + " |")
    return "\n".join(L)


def num_md():
    L = ["| 策略 | 版本 | 夏普（內→外） | 每筆（內→外） | 勝率 | 最大回撤 | 真實滑價後夏普 | 最長回撤 | 停損率 | 一年筆數 | 年化（單利） |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in ORDER:
        for o in T[k]:
            a, b = o["is"], o["oos"]
            L.append(f"| {R.NAME[k]} | {o['rule']} | {a['sh']:.2f} → {b['sh']:.2f} | {a['avg']:+.2f}% → {b['avg']:+.2f}% | {a['win']:.0f}% → {b['win']:.0f}% | {a['dd']:.0f}% → {b['dd']:.0f}% | {o['real'][0]:.2f} → {o['real'][1]:.2f} | {o['ddd']} 天 | {o['stop']:.0f}% | {o['ny']:.0f} | {o['all']['ann']:+.0f}% |")
    L += ["", "資金與部位（每檔 100 萬為例）", "", "| 策略 | 版本 | 準備幾份資金（同一天最多幾檔） | 平均資金使用率 | 有交易的日子 | 標的 20 日均成交值中位 |", "|---|---|---|---|---|---|"]
    for k in ORDER:
        for o in T[k]:
            L.append(f"| {R.NAME[k]} | {o['ver']} | {o['cap']} 份＝{o['cap'] * 100} 萬 | {o['use']:.0f}% | {o['dayshare']:.0f}% | {o['amt']:.1f} 億 |")
    ys = [str(y) for y in range(2020, 2027)]
    L += ["", "逐年報酬（單利，對準備的資金；2020 從 6 月起）", "", "| 策略 | 版本 | " + " | ".join(ys) + " |", "|---|---|" + "---|" * 7]
    for k in ORDER:
        for o in T[k]:
            L.append(f"| {R.NAME[k]} | {o['ver']} | " + " | ".join(f"{o['year'][y]:+.0f}%" if y in o["year"] else "—" for y in ys) + " |")
    return "\n".join(L)


def combo():
    """每個策略分一樣多的錢，合起來：全部現行 / 只換通過的三個"""
    s = {(k, o["ver"]): pd.Series(o["p"], index=o["days"]) for k in ORDER for o in T[k]}
    out = {}
    for lab, ks in (("三個建議換的", "LGH"), ("九個空單主力（不含除息、狂歡）", "LGHTAWVXC")):
        for v in ("現行", "新版"):
            x = pd.concat([s[(k, "新版" if v == "新版" and k in "LGH" else "現行")] for k in ks], axis=1).reindex(R._W["days"]).mean(axis=1)
            for w, (lo, hi) in (("內", R.IS), ("外", R.OOS)):
                z = x[(x.index >= lo) & (x.index <= hi)].to_numpy()
                e = np.r_[0, z.cumsum()]
                out[f"{lab}|{v}|{w}"] = [z.mean() / z.std(ddof=1) * 245 ** .5, z.mean() * 24500, (e - np.maximum.accumulate(e)).min() * 100]
    return out


def charts():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    fm.fontManager.addfont("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")
    plt.rcParams.update({"font.family": "WenQuanYi Zen Hei", "axes.unicode_minus": False, "text.color": "#191919", "axes.labelcolor": "#666666", "xtick.color": "#666666", "ytick.color": "#666666", "axes.edgecolor": "#d9d9d9",
                         "axes.spines.top": False, "axes.spines.right": False, "font.size": 9})
    OLD, NW, IDX = "#257de0", "#f47230", "#9c9c9c"
    D = R._W["D"].groupby("d")["加權收"].first()     # 這一欄是「前一天收盤」，往前移一天
    D = D.shift(-1).dropna()
    for name, ks in (("change", "LGH"), ("track", "TAWVXC")):
        fig, ax = plt.subplots(len(ks), 3, figsize=(12, 2.7 * len(ks)), gridspec_kw={"width_ratios": [2, 1.4, 1.3]}, squeeze=False)
        for i, k in enumerate(ks):
            a, b, c = ax[i]
            d0 = pd.to_datetime(T[k][0]["days"])
            tw = D.reindex(T[k][0]["days"]).ffill().bfill()
            a.plot(d0, (tw / tw.iloc[0] - 1) * 100, color=IDX, lw=1.2, label="加權指數")
            for j, (o, col) in enumerate(zip(T[k], (OLD, NW))):
                e = o["p"].cumsum() * 100
                a.plot(d0, e, color=col, lw=2, label=o["ver"])
                b.plot(d0, e - np.maximum.accumulate(np.r_[0, e])[1:], color=col, lw=1.3)
                y = list(o["year"])
                c.bar(np.arange(len(y)) + (j - .5) * .4, list(o["year"].values()), .36, color=col)
            c.set_xticks(range(len(y)), [z[2:] for z in y])
            a.axvline(pd.Timestamp(R.OOS[0]), color="#666666", lw=.8, ls=":")
            a.set_title(f"{R.NAME[k]}：累積損益 %（虛線右邊＝樣本外）", loc="left", fontsize=10)
            b.set_title("回撤 %", loc="left", fontsize=10)
            c.set_title("逐年 %", loc="left", fontsize=10)
            for z in (a, b, c):
                z.grid(axis="y", color="#eeeeee", lw=.8)
                z.set_axisbelow(True)
                z.axhline(0, color="#bbbbbb", lw=.8)
            for z in (a, b):
                z.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%y"))
        ax[0][0].legend(frameon=False, loc="upper left", ncols=3)
        fig.tight_layout()
        fig.savefig(ROOT / f"docs/research/img/dtentry_{name}.png", dpi=130, facecolor="white")


def trades():
    """逐筆明細（建議換的三個：現行、新版都列）、案例"""
    nm = {a: v[0] for a, v in json.loads((ROOT / "data/daily/2026-12-24.json").read_text())["q"].items()}
    L, cases = ["策略,日期,代號,名稱,昨收(還原),現行進場,現行進場價,現行淨損益%,新版進場,新版進場價,新版淨損益%,新版停損"], {}
    hm = lambda t: "" if not np.isfinite(t) else f"{9 + int(t) // 60:02d}:{int(t) % 60:02d}"  # noqa: E731
    for k in ORDER:
        q = Q[k]
        r, t, c = pick(k, q)
        ok = q.base.notna() | r.notna()
        z = pd.DataFrame({"d": q.d, "c": q.c, "n": q.c.map(nm).fillna(""), "ref": q.REF, "t0": q.t_base.where(q.base.notna()), "e0": (q.REF * (1 + q["e_" + R.BASE[k]])).where(q.base.notna()), "r0": (q.base - R.COST) * 100,
                          "t1": t.where(r.notna()), "e1": (q.REF * (1 + q["e_" + c])).where(r.notna()) if "e_" + c in q else np.nan, "r1": (r - R.COST) * 100, "s": q["s_" + c].where(r.notna())})[ok]
        fm_ = lambda v, p=2: "" if not np.isfinite(v) else f"{v:.{p}f}"  # noqa: E731
        for o in z.itertuples():
            L.append(",".join([R.NAME[k], o.d, o.c, o.n, fm_(o.ref), hm(o.t0), fm_(o.e0), fm_(o.r0), hm(o.t1), fm_(o.e1), fm_(o.r1), "停損" if o.s == 1 else ""]))
        if k in "LGH":
            z["g"] = z.r1.fillna(0) - z.r0.fillna(0)
            z = z[z.d >= "2026-06"].sort_values("g")
            v = lambda o: f"{o.d}　{o.n or '名稱不知道'}（{o.c}）：現行 {hm(o.t0) + '　' + fm_(o.r0) + '%' if np.isfinite(o.r0) else '沒做'} → 新版 {hm(o.t1) + '　' + fm_(o.r1) + '%' if np.isfinite(o.r1) else '不做'}"  # noqa: E731
            cases[k] = {"新版比較好": [v(o) for o in z.iloc[::-1].head(3).itertuples()], "新版比較差": [v(o) for o in z.head(3).itertuples()]}
    (ROOT / "data/research/reports/dtentry_trades.csv").write_text("\ufeff" + "\n".join(L), encoding="utf-8")
    return cases, len(L) - 1


def score_file():
    """分數的完整算法（係數、每個條件的樣本內百分位對照表、門檻），營運照這份就能重算"""
    out = {"說明": "每個條件先換成樣本內百分位減 0.5（缺值 0），乘係數加總再加常數＝預估每筆淨報酬 %；分數 ≥ 切點才空。s5＝09:05 才算得出來，s1＝09:00 開盤後就能算"}
    for lab, cols, ent in (("s5", R.FACT, "m5"), ("s1", R.OPENF, "m1")):
        P = R.pool()
        A = P[P[ent].notna() & (P.d <= R.IS[1])]
        out[lab] = {"係數": {a: round(float(b), 4) for a, b in CO[lab].items()}, "切點": {str(a): round(float(b), 4) for a, b in CO[lab + "_切點"].items()}, "條件中文": {c: R.LAB.get(c, c) for c in cols},
                    "百分位": {c: [round(float(v), 5) for v in np.nanquantile(A[c].astype(float), np.linspace(0, 1, 101))] for c in cols}}
    (R.OUTD / "score.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {lab: sorted(((R.LAB.get(a, a), round(float(b), 2)) for a, b in CO[lab].items() if a != "常數"), key=lambda t: -abs(t[1])) for lab in ("s5", "s1")}


def main():
    cs, n = trades()
    cb = combo()
    charts()
    w = score_file()
    rep = {k: [{a: b for a, b in o.items() if a not in ("p", "days")} for o in T[k]] for k in ORDER}
    (R.OUTD / "report.json").write_text(json.dumps({"tables": rep, "combo": cb, "cases": cs, "trades": n, "weights": w}, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
    head = "# 當沖進場優化：每個策略 10 題專屬攻防\n\n報告見 [dtentry.md](../dtentry.md)。數字是扣 0.33% 成本後的「夏普／每筆淨賺」，箭頭左邊樣本內（2020-06～2023）、右邊樣本外（2024～2026-12-18）。「10 題」只針對各自的機制，不重複通用的實務十輪。\n\n"
    (ROOT / "docs/research/dtentry/questions.md").write_text(head + qa_md(), encoding="utf-8")
    doc = ROOT / "docs/research/dtentry.md"
    if doc.exists():                       # 報告裡兩個標記之間的表格自動換新，文字手寫
        t = doc.read_text(encoding="utf-8")
        for tag, x in (("數值表", num_md()), ("等轉弱", wait_md())):
            i, j = t.index(f"<!-- {tag} -->"), t.index(f"<!-- /{tag} -->")
            t = t[:i] + f"<!-- {tag} -->\n" + x + "\n" + t[j:]
        doc.write_text(t, encoding="utf-8")
    print(json.dumps(cb, ensure_ascii=False, default=float), json.dumps(cs, ensure_ascii=False, indent=1), n, w, sep="\n")


if __name__ == "__main__":
    main()
