#!/usr/bin/env python3
"""
所有策略的操作 SOP（一頁）→ docs/STRATEGY_SOP.md；加 --html 路徑另外輸出網頁版

資料來源（數字一律讀檔，不手抄）：
  關鍵數值、交易想法／經濟意涵、框架與資料檢核、優化點：docs/research/<id>.md（bt.report 產生）
  判定、名稱：data/research/registry.json
  分數規則與門檻：scripts/strat_score.py STRATS
  最新每週復盤狀態：data/research/weekly/<最新>.json
手寫（本檔 SOP 表）：怎麼用、操作步驟（推播時間、進出場、停損、部位）、沒效原因。規則改了要一起改這裡。
排列順序照 AGENTS.md：結論＋數值表 → 交易想法／經濟意涵 → 操作 → 框架／資料 → 優化點 → 沒效原因
用法：python scripts/build_strategy_sop.py [--html /path/sop.html]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import strat_score as SS  # noqa: E402

REG = ROOT / "data" / "research" / "registry.json"
WEEKLY = ROOT / "data" / "research" / "weekly"
LEVELS = ROOT / "data" / "research" / "strat_score_levels.json"   # 2026-12-12 第三輪因子研究：每個分數的逐筆回測（全期、扣成本）
OUT = ROOT / "docs" / "STRATEGY_SOP.md"

D, P = "有數據支持", "推測"

COMMON = [
    "推播一律 Telegram（當沖、盤中、策略）；進出場前一天通知。系統只推播、不下單（永豐只查行情）。",
    "當沖空單停損一律昨收 +7.5%（盤中碰到就出場）；開盤已經跳到停損以上（≥ +7.5%）或開跌停（≤ −9.5%）不做；處置股、暫停先賣後買的不列。",
    "候選照 strat_score.py 的因子分數排序：好的因子 +1、差的 −1、中間 0，加總。分數 ≥ 門檻就推，負分只是排比較後面、不是不能做；低於門檻的那幾檔不列（回測扣成本後幾乎不賺）。有些策略只排序、不設門檻。",
    "部位：每筆 1 單位（建議 5～10 萬），不加碼、不複利；本金＝每天筆數 p90 × 1 單位。台指期每次 1 口大台，保證金要準備（最大回撤＋1）倍以上。",
    "成本（bt/costs.py）：現股當沖來回 0.23%（當沖證交稅減半；到期會變約 0.38%）、波段 0.47%、ETF 0.27%、台指期每口來回 3 點。",
    "08:30 盤前快報的「大小型股預測」如果是小型股偏強日（大型股贏的機率在最低 1/3），當沖空建議暫停或減半。",
    "每週六 13:43 推每週復盤（Telegram＋網頁「復盤檢討」）。近 60 天每筆比全期低超過 2 個標準誤＝偏離（族群點火以「進場月份」為一個樣本算標準誤，2026-12-14 起） → 部位減半；連續 2 週偏離就暫停、重做研究。",
    "大部分規則是看過全期資料才定的，回測的樣本外不乾淨；實盤紀錄才是真正的樣本外。",
]

# 時間表：(時間, [(策略 id, 做什麼)])
TIMELINE = [
    ("前一晚 21:00", [("live_g85", "當沖預覽：85g"), ("live_gweak", "族群弱勢"), ("live_dtfade", "高當沖比"), ("live_exhaust", "力竭候選"),
                     ("live_lulock", "漲停隔日黑K"), ("dt_margincall_pre", "連跌開低掛單名單"), ("live_theme", "族群點火")]),
    ("前一晚資料到齊", [("dt_blackbody", "股性黑K 名單前 20 檔"), ("dt_weakpop", "弱勢股急漲名單前 20 檔（不建議・只記錄）"), ("live_exdiv", "明天除息的放空名單、要回補的部位"), ("dt_covernext", "融券最後回補日隔天放空名單（0 檔也推）"), ("dt_exday", "除息日當沖空名單"), ("live_newhigh", "明天進場／到期出場")]),
    ("平日 20:50", [("momo_rotation", "動能輪動：到期賣、補股；週二週檢查")]),
    ("07:40", [("live_bottom", "底部訊號 A（美股收盤後就確定）")]),
    ("08:30", [("live_g85", "85g 正式版＋大小型股預測"), ("live_lulock", "漲停隔日黑K 名單"), ("live_exhaust", "今天要盯的力竭候選")]),
    ("08:45", [("live_tx_trial", "台指期開盤，開盤區間 08:45～09:15")]),
    ("08:58:40", [("dt_panic", "恐慌開盤（試撮）"), ("dt_margincall_pre", "掛單的試撮狀態：開跌停的刪單")]),
    ("09:00", [("live_dtfade", "開盤空"), ("dt_panic", "開盤價買"), ("dt_margincall_pre", "限價單成交"),
               ("live_exdiv", "除息日開盤空"), ("dt_exday", "個股期開盤空"), ("dt_covernext", "個股期開盤空，推定案和期貨買賣價")]),
    ("09:01～09:05", [("live_lulock", "推今日標的（開高 2～5% 才空），09:01～09:05 放空"), ("live_g85", "09:01～09:05 放空"),
                       ("dt_blackbody", "定案 10 檔，09:05 放空（紙上）"), ("dt_weakpop", "定案 10 檔，09:05 放空（紙上・不建議）")]),
    ("09:20", [("live_gweak", "09:20 放空")]),
    ("09:00～09:45", [("live_exhaust", "盤中偵測力竭，有訊號才推，下一分鐘空")]),
    ("09:15", [("live_tx_trial", "09:15 位置決定 2:1 或順勢"), ("live_tx_regime", "判斷 BO／MR"), ("dt_panic", "加權比開盤低 ≥ 0.5% 全賣")]),
    ("13:20／13:40", [("live_bottom", "底部訊號 B 預告／收盤確認")]),
    ("13:25", [("live_g85", "當沖單全部回補（停損另外算）")]),
    ("13:30", [("live_tx_trial", "台指期日盤平倉")]),
    ("21:30／22:30～05:00", [("live_tx_night", "夜盤：美股開盤後 20 分鐘區間，突破做、05:00 前平倉")]),
    ("週六 13:43", [("weekly", "每週復盤")]),
]

GROUPS = [
    ("dtshort", "當沖空：前一天推名單，隔天放空（85g、黑K 09:01～09:05；空族群弱勢 09:20；高當沖比開高走低開盤）、收盤前回補"),
    ("dtlong", "當沖多：開盤前掛單或開盤買，收盤賣（試行推播）"),
    ("swing", "波段"),
    ("rotation", "輪動"),
    ("tx", "台指期"),
    ("research", "研究完成、還沒上線（要做的話先小量）"),
]

# 手寫 SOP：use＝怎麼用（結論）；steps＝操作；why＝沒效／要注意的原因（文字, 有數據支持／推測）
SOP = [
    # ───────────── 當沖空
    dict(id="live_lulock", key="luLock", score="luLock", group="dtshort", side="空", status="上線（2026-12-02 起）", when="隔天 09:01～09:05 空 → 13:25 前補",
         use="可用。收盤鎖漲停、買超集中在單一分點的股票，隔天開高 2～5% 才在 09:01～09:05 放空、收盤前補；分數只排序，融資追價重的排後面。",
         steps=[
             "前一天 21:00 當沖預覽、隔天 08:30 盤前快報列候選（limitup_lock.py）：收盤鎖漲停（收＝高＝漲停價）、成交 ≥ 1 億、合併同一人後主鎖佔買超 ≥ 0.6、主鎖不是外資。",
             "09:01 Telegram 推今日標的（limitup_live.py）：開盤在昨收 +2～+5% 才空；開太低、開太高都不做；分 A／B／C 級。",
             "09:01～09:05 放空（2026-12-19 起；回測這段每筆最好，見 docs/research/dt_besttime.md），不追低；進場前已碰到昨收 +7.5% 就不空。",
             "停損昨收 +7.5%（約 4 成會停損，這是正常的）；沒停損就 13:25 前回補。",
             "部位：每筆 1 單位；每天平均 1.7 檔、9 成的日子 ≤ 3 檔 → 本金準備 3 單位。",
         ]),
    dict(id="live_g85", key="g85", score="g85", group="dtshort", side="空", status="上線・偏離中、部位減半（12-16 使用者決定先不停，週六復盤再看）", when="隔天 09:01～09:05 空 → 收盤補",
         use="可用，但每筆只有 +0.31%、很怕成本，2024-25 只賺 +5%／+10%。分數 ≥ −1 才做；小型股偏強日暫停或減半；前一天加權大漲 ≥ 1% 後減半。",
         steps=[
             "前一天 21:00 推預覽，隔天 08:30 推正式版（含分數、大小型股預測）。名單：前一天漲停或 5 日漲 ≥ 8%、成交金額前 30 名、離 20 日線 < 15%（2026-12-19 起，原 < 20%；回撤較小，見 docs/research/g85_best.md）。",
             "隔天開盤在昨收 0～+3%（開平到開高 3%）才做；開低、開太高都不做。",
             "09:01～09:05 放空（2026-12-19 起；見 docs/research/dt_besttime.md）；進場前已碰到昨收 +7.5% 就不空。",
             "停損昨收 +7.5%；沒停損就 13:25 前回補。",
             "部位：每筆 1 單位；每天平均 3.8 筆、最多 24 筆 → 本金＝每天筆數 p90 × 1 單位。",
             "減量：08:30 顯示小型股偏強日 → 暫停或減半；前一天加權漲 ≥ 1% → 減半（那種日子每筆只有 +0.07%）。",
         ]),
    dict(id="live_gweak", key="gWeak", score="gWeak", group="dtshort", side="空", status="上線", when="隔天 09:20 空 → 收盤補",
         use="可用。族群龍頭漲停那天跟著小漲的二線股，隔天開平～開高 3% 就在 09:20 放空；分數 ≥ −1 就推（負分只是排後面）。",
         steps=[
             "前一天 21:00 當沖預覽推名單（build_group_weak.py）：族群龍頭漲停、同族群成員漲 2%～9%、和龍頭 60 日相關 ≥ 0.4（2026-12-13 使用者同意從 0.5 改，第四輪驗證）、成交前 10 名；族群＝MoneyDJ 多族群、排除本業不符成員（2026-12-25 試換一檔一個主要業務後夏普 1.98 → 1.80，使用者決定換回）。",
             "隔天開盤在昨收 0～+3% 才做。",
             "09:20 放空（2026-12-19 起；回測 09:18～09:21 最穩，見 docs/research/dt_besttime.md）；進場前已碰到昨收 +7.5% 就不空；停損昨收 +7.5%；沒停損就 13:25 前回補。",
             "部位：每筆 1 單位；每天平均 4.1 筆、最多 10 筆。",
             "前一天加權漲 ≥ 1% 後的隔天少做（每筆只有 +0.16%；跌 ≥ 1% 後 +1.03%）。",
         ]),
    dict(id="live_dtfade", key="dtFade", score="dtFade", group="dtshort", side="空", status="上線（部位放小）", when="隔天開盤空 → 收盤補",
         use="可用，但部位放小：2023-24 幾乎不賺、最大回撤 −30%、最長回撤 798 天。分數 ≥ 0 才推；融資追價多的（融資買進佔成交 ≥ 7%）扣分。",
         steps=[
             "前一天 21:00 當沖預覽推名單：當沖比 ≥ 70%、收黑 K、漲幅 ≥ −2%、成交 ≥ 1 億。",
             "隔天開盤在昨收 0～+3% 才做。",
             "09:00 開盤價放空；停損昨收 +7.5%；沒停損就 13:25 前回補。",
             "部位：每筆 1 單位、放小；每天平均 2.3 筆、最多 21 筆。",
             "小型股偏強日暫停（這種日子回測平均 −0.2～−0.6%）。",
         ],
         why=[("2023-24 每筆只有 +0.06%，2025 起才變好（+0.63%）", D), ("很怕成本：總成本 0.46% 時每筆只剩 +0.10%", D)]),
    dict(id="live_exhaust", key="exhaust", score="exhaust", group="dtshort", side="空", status="上線（盤中推播）", when="盤中 09:45 前訊號空 → 13:25 前補",
         use="可用。散戶擁擠股早盤急拉後量能衰竭就盤中放空；只做 09:45 前進場的訊號、開高 ≥ 3% 的不做；分數 ≥ −1 才盯。",
         steps=[
             "前一天 21:00 推候選（build_exhaust.py）：散戶擁擠（週轉前 50、當沖比 ≥ 60%、收漲沒漲停、紅 K；2026-12-20 起只做這組，高週轉不做）；08:30 再列今天要盯的。",
             "盤中用 09:00～09:40 的 5 分 K 偵測（exhaust_live.py）：盤中最高比開盤高 ≥ 2%（昨收的 2%）、最高漲幅 +3%～+9%（還沒漲停）、最後一段連續創高的 5 分 K ≥ 2 根，之後第一根收盤跌破前一根最低 → 推 Telegram。",
             "訊號下一分鐘放空；最晚 09:45 進場；開高 ≥ 3% 的不做。",
             "停損昨收 +7.5%；沒停損就 13:25 前回補。",
             "部位：每筆 1 單位；每天平均 2.3 筆、最多 9 筆。",
         ],
         why=[("報酬集中在 2026（2024 每筆 +0.17%、2025 +0.31%）", D), ("回測只有 1 分 K 抓得到的熱門股（2020-03 起），有選樣偏差", D)]),
    dict(id="dt_blackbody", key="blackbody", liveFirst=True, score=None, group="dtshort", side="空", status="小量試行（2026-12-25 使用者決定；只記錄不下單，推播交給營運）", when="隔天 09:05 空 → 收盤補",
         use="小量試行：2020-06 起 09:05 放空夏普 2.55、每筆 +0.35%、DD −22.4%；2025 起夏普 1.70，多付 0.2% 滑價每筆剩 +0.15%。",
         steps=[
             "前一晚選股：成交金額 > 5000 萬的普通股裡，近 60 日「收黑那幾天的平均黑K幅度」Z > 1，而且當天收紅K；Z 由大到小推前 20 檔。",
             "09:00 扣掉不能先賣後買、開盤漲跌停、開盤已 ≥ 停損價的，取前 10 檔。",
             "09:05 放空（最晚 09:07），不追低；之前已碰到昨收 +7.5% 就不空，也不遞補。",
             "停損昨收 +7.5%；沒停損就收盤回補。每檔本金 1/10。",
             "完整規格和要記的欄位：docs/research/blackk2_live.md。",
         ],
         why=[("樣本外變弱：2020-22 夏普 3.79，2023-24 1.77，2025 起 1.70", D), ("大盤單日漲 ≥ 1% 那天平均賠本金 0.31%", D),
              ("歷史券源不知道，急漲股借不到券會讓實際成績變差", P)]),
    dict(id="dt_covernext", key="covernext", score=None, group="dtshort", side="空", status="上線（2026-12-27 使用者決定；只推播、記錄，不下單）", when="最後回補日隔天 09:00 個股期空 → 13:30 收盤後補",
         use="用股票價格回測夏普 1.84、每筆 +0.36%、DD −11.8%；個股期能不能賺到一樣多還不知道，正在記期貨買賣價。",
         steps=[
             "前一晚選股：今天是停券預告的最後回補日、有個股期、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；減資的不算；成交大的優先，最多 10 檔。0 檔也推並寫原因。",
             "隔天 09:00 開盤空個股期；股票開盤漲停、跌停或已超過停損價的不空。程式推定案並附個股期買價。",
             "停損：股票碰到昨收 +7.5%；沒停損就 13:30 收盤後補。",
             "每筆同時記股票價和個股期買賣價；滿 30 筆比較，期貨平均每筆少賺超過 0.36% 就不能做。",
             "完整規格：docs/research/dt_covernext_live.md。",
         ],
         why=[("進出各多付 0.1% 滑價夏普剩 0.85，各多付 0.2% 就虧", D), ("個股期可能一開盤就先跌（逆價差），這段賺不到", P),
              ("最長回撤 515 個交易日", D)]),
    dict(id="dt_weakpop", key="weakpop", liveFirst=True, score=None, group="dtshort", side="空", status="不建議・只記錄（2026-12-25 使用者決定試行；不下單，推播交給營運）", when="隔天 09:05 空 → 收盤補",
         use="不建議，只記錄：2020-06 起 09:05 放空夏普 0.98、每筆 +0.12%、DD −63.1%、最長回撤 1,027 個交易日；多付 0.1% 滑價幾乎沒賺。",
         steps=[
             "前一晚選股：成交金額 > 5000 萬的普通股裡，前 20 日平均報酬輸股池平均、當天漲幅 Z > 1；Z 由大到小推前 20 檔。",
             "09:00 扣掉不能先賣後買、開盤漲跌停、開盤位階不在 −3%～+7% 的，取前 10 檔。",
             "09:05 放空（最晚 09:07），不追低；之前已碰到昨收 +7.5% 就不空，也不遞補。",
             "停損昨收 +7.5%；沒停損就收盤回補。只記紙上成績。",
             "完整規格和要記的欄位：docs/research/blackk2_live.md。",
         ],
         why=[("每筆毛利約 0.35%，扣 0.23% 成本後剩太少", D), ("2022～2024 連三年沒賺到錢（−32%、−7%、+1%）", D),
              ("前一天漲停的股票後面常續漲，開盤空沒有優勢", D)]),
    # ───────────── 當沖多
    dict(id="dt_panic", key=None, score="panic", group="dtlong", side="多", status="試行推播（2026-12-14 起）", when="09:00 開盤買 → 09:15 檢查 → 13:25 前賣",
         use="可用，但要在開盤前用試撮判斷、09:00 前掛限價單；晚 1 分鐘反彈就少一大半。一年約 8 天有訊號，分數只排序。",
         steps=[
             "前一天晚上不推（夜盤台指 ≤ −1.5% 的晚上，隔天真的恐慌開盤只有 6 成）。",
             "08:58:40 Telegram「恐慌開盤（試撮）」：成交金額前 200 大試撮跌 ≥ 2% 的比例 ≥ 30% → 列試撮跌最多、跌 ≥ 4%、沒在跌停的 5 檔與限價（參考價 −4%）。",
             "09:00 前掛限價買：開盤價 ≤ 限價才成交；沒成交就刪單，不追。",
             "09:00:45 推實際開盤與成交狀況。",
             "09:15 盤中檢查：加權比開盤低 ≥ 0.5% → 全部賣；否則 13:25 前賣。收盤跌停賣不掉 → 隔天開盤賣。",
             "不設停損（測過開盤價 −4% 停損沒有幫助）。部位：每筆 1 單位（5～10 萬），一天最多 5～10 檔。",
         ],
         why=[("可執行版（只用前 200 大、一天 5 檔）每筆 +1.85%，比回測 +2.37% 少", D), ("試撮價和實際開盤價差多少沒有歷史資料（不知道），2026-12-14 起才記錄", D)]),
    dict(id="dt_margincall_pre", key=None, score="mcpre", group="dtlong", side="多", status="試行推播（2026-12-13 晚起）", when="開盤前掛限價 → 13:25 前賣",
         use="可用，建議小量試行。前一晚列近 3 天跌最多的 5 檔，開盤前掛參考價 −4% 的限價買，開得夠低才成交、收盤賣；分數 ≥ 0 才推。",
         steps=[
             "前一天 21:00 Telegram 推明天名單（margincall_pre.py）：近 3 個交易日還原跌 ≥ 12%、跌最多的 5 檔，限價＝參考價 × 0.96；處置股剔除；標 🅰＝融資 3 日減 ≥ 15%。",
             "隔天 09:00 前掛限價買。",
             "08:58:40 推試撮狀態：試撮在跌停價 → 刪單；試撮 ≤ 限價 → 大概會成交。",
             "09:00:45 推成交確認；09:15 檢查加權（比開盤低 ≥ 0.5% 就賣，樣本小）。",
             "13:25 前賣；收盤跌停賣不掉 → 隔天開盤賣。不設停損。",
             "部位：每筆 1 單位（5～10 萬）；名單 5 檔、實際成交平均一天 1～2 檔，一年約 30 筆。",
         ],
         why=[("2017 −9.5%、2023 −3.7% 虧損年", D), ("連跌 3 天／12%／開低 4% 是看完結果才選的；但附近的參數幾乎都賺", D)]),
    # ───────────── 波段
    dict(id="live_exdiv", key="exdiv", score="exdiv", group="swing", side="空", status="上線（除息前一天推播）", when="除息日開盤空 → 第 4 天收盤補",
         use="可用，夏普 1.85、回撤只有 −7%。一定要用個股期放空（成本 0.10%）；沒有個股期只能融券（0.60%）就少做。分數 ≥ −1 才推。",
         steps=[
             "除息前一天晚上資料到齊後推名單（notify --exdiv-alert）：殖利率 ≥ 4%、除息前 20 日均成交 ≥ 5000 萬、除息前 30 天總公司淨買超 ≥ 2%。",
             "除息日 09:00 開盤用個股期放空（沒有個股期才用融券）。",
             "抱 4 個交易日，第 4 天收盤回補；出場前一天會再提醒。",
             "不設停損。部位：每筆 1 單位；本金＝同時持有 p90 × 1 單位。",
             "除息前一天加權跌 ≥ 1% → 不做（2026-12-13 使用者同意從「少做」改「不做」；第六輪：夏普 1.85 → 2.22、回撤 −7.2% → −5.1%）。",
         ]),
    dict(id="live_newhigh", key="newHigh", score="newHigh", group="swing", side="多", status="上線（2026-12-23 使用者改買賣時點；推播交給營運）", when="13:15 判斷、當天收盤買 → 第 13 天開盤賣",
         use="夏普 1.24、每筆 +2.8%，但波動大（回撤 −26%、單筆最差 −54%），9 成的日子同時約 12 檔以內，資金需求高。進場前一天加權要在季線上。2020-03 起只用真實 1 分 K 重驗：同一批股票當天收盤買每筆 +3.09%，隔天開盤買 +2.67%（t 5.1）。",
         steps=[
             "前一天晚上推觀察名單（scan_new_high.py）：族群龍頭放量長紅突破一年新高後的 1～3 天；加權要在 60 日線上。",
             "隔天 13:15 看現價：≥ 前高、> 最近 4 天收盤平均、≤ 開盤價 × 1.003、還沒漲停，全部成立才買。",
             "進場前一天再看一次：加權在季線下就不做（季線下的 50 筆每筆 −0.44%）。",
             "13:25～13:30 收盤集合競價買；訊號日 +12 個交易日的 09:00 開盤賣（買進那天算第 1 天，是第 13 天；前一晚推提醒）。",
             "不設停損。部位：每筆 1 單位；本金＝同時持有 p90 × 1 單位。分數只排序（20 日、5 日漲幅大的排前面）。",
         ],
         why=[("參數鄰近不穩：持有 5 天夏普掉 66%，報酬集中在特定持有期", D), ("單筆最差 −50%（2020-07 4743），報酬靠少數大漲（中位數 −0.02%）", D)]),
    dict(id="live_theme", key="theme", score=None, group="swing", side="多", status="上線・偏離中、部位減半（12-16 使用者決定先不停，週六復盤再看）", when="隔天收盤買 → 第 121 天開盤賣",
         use="2026-12-13 起改成每個點火族群只買最強 3 檔、抱 120 天；2026-12-25 起族群改成一檔只歸一個主要業務（使用者決定；夏普 1.07 → 1.13、回撤 −32.3% → −36.4%）；回撤仍深、要抱很久，部位放小。輪動版（只抱最強 3～5 個族群）研究完成、待使用者決定是否紙上試行。",
         steps=[
             "前一天 21:00 和當沖預覽一起推「族群點火」：族群相對強度（RS）第一次創 250 日新高，而且量比 ≥ 1.5 或族群 8 成成員站上 50 日線。",
             "照做的話：隔天 13:25～13:30 收盤集合競價買族群裡點火日前 60 天漲最多的 3 檔（等權），抱 120 個交易日、第 121 天開盤賣（2026-12-23 使用者決定；原本寫訊號日收盤買，但 21:00 才推播，買不到）；不設停損（2026-12-13 使用者同意從「買族群等權」改；第六輪：夏普 0.95 → 1.05、樣本內外都變好）。",
             "建議用法：當選股範圍，從裡面挑龍頭配合「創新高動能」或「動能輪動」。",
         ],
         why=[("族群成分用現在的名單，有後見偏差", D), ("持有 120 天、波動大：最大回撤 −36%、最長回撤 412 天，2018、2022 虧", D),
              ("炒作型短命題材點火後很快熄火，120 天抱不住", P)]),
    dict(id="live_bottom", key="bottom", score=None, group="swing", side="多", status="上線（bottom_watch 推播）", when="訊號日收盤買 → 抱 20 天",
         use="只當加碼時機：一年約 2 次、勝率 71%、每次 +3.3%；全期夏普 0.56，不是主策略。",
         steps=[
             "07:40 推訊號 A（美股收盤後就確定）：加權深跌＋美股大漲。",
             "13:20 推訊號 B 預告、13:40 收盤確認：深跌＋VIX 回落＋台股止跌。",
             "訊號日收盤買 0050 或台指期；抱 20 個交易日。",
             "不設停損。部位：1 單位（加碼用）。",
         ],
         why=[("全期夏普 0.56（門檻 0.8）", D), ("訊號太少（38 次／21 年）；真正的大空頭第一次訊號會買太早（2008-09 −17%）", D)]),
    dict(id="sw_volsurge_focus", key=None, score=None, group="swing", side="多", status="小量試行（2026-12-21 使用者改選 10 檔版；推播交給營運）", when="T 日收盤前買 → 第 11 天開盤後賣",
         use="小量試行：十日波段・出量做多 10 檔版（放量Z ≥ 2＋大盤濾網）。全期夏普 1.08、年化 +19.9%、DD −25.9%（0050 含息 0.99、+18.9%、−33.8%），每筆 +1.18%、勝率 48%；樣本內 0.70、樣本外 1.39。大盤濾網用 T-1 收盤；條件是看過單項結果才組合的，試行紀錄才是真正的樣本外。",
         steps=[
             "現行出量做多名單中，只留放量Z ≥ 2；加權指數昨收（T-1）在 60 日線下 → 當天不買。",
             "依昨日成交金額由大到小補滿 10 格（每格＝本金 ÷ 10）；格子滿了不買，收盤漲停買不到換下一名。",
             "T 日收盤前半小時限價買；抱 10 個交易日，第 11 天開盤後半小時賣；出場前一天推提醒。",
             "不設停損（−8% 停損回測變差，−12% 差不多）。",
         ],
         why=[("條件是看過單項結果才組合（事後組合），樣本外不乾淨", D), ("2026-06 起 96 筆每筆平均 −0.56%，近期偏弱", D),
              ("樣本內（≤ 2019）夏普只有 0.70，2020 後才變強", D)]),
    dict(id="sw_climb_hybrid", key="climb", score=None, group="swing", side="多", status="上線（2026-12-23 使用者決定；推播交給營運）", when="盤中漲停前追，或 13:15 確認後收盤買 → 跌破 20 日線隔天開盤賣",
         use="上線、部位放小：2020-03 起夏普 1.56、年化 +60.3%、DD −32.8%；隨機拿掉 20% 訊號重做 12 次，中位 1.45／+53.4%／−36.7%，最差 DD −52.6%。每筆 +4.48%、勝率 38%。",
         steps=[
             "前一晚列觀察名單：當天收漲而且量比前一天大、當天還沒成立訊號、明天漲停以內碰得到一年新高、股價 ≥ 10 元。",
             "盤中觸發：累積量 > max(昨天全天量, 起漲前 20 日均量 × 3)，而且價格過一年新高、累積成交 ≥ 5000 萬。觸發後先不買。",
             "觸發後漲到 +8.5%、還沒鎖漲停（13:20 以前）→ 馬上追，先到先買。",
             "其他的 13:15 條件仍成立、還沒漲停 → 掛收盤集合競價買；同時太多檔時，當下累積成交金額大的優先。",
             "最多 10 檔，每檔本金 1/10，滿了不買。不設固定停損；收盤跌破 20 日線，隔天開盤賣；最多抱 60 個交易日；跌停順延。",
         ],
         why=[("+8.5% 門檻是看過結果才選的，沒有另外的樣本可驗證；混合版沒有單獨跑八步驗證（原版隔天開盤買是 8 過 1 沒過）", D),
              ("2026 年一年的報酬把全期年化拉高很多", D), ("勝率不到四成，靠少數大贏家，漏買幾檔成績就會差很多", D)]),
    dict(id="sw_nh_lowdt", key=None, score=None, group="swing", side="多", status="小量試行（2026-12-17 使用者同意；推播交給營運，還沒推）", when="隔天開盤買 → 第 21 天開盤賣",
         use="小量試行：2026-12-23 起改第 21 天開盤賣，夏普 1.08、年化 +19.2%、DD −31.7%、每筆 +3.02%（含 −12% 停損；原本收盤賣 0.96、+17.0%、−33.3%）；規則是現象掃描 654 格挑出來的，樣本外不乾淨，試行紀錄才是真正的樣本外。",
         steps=[
             "t 晚上當沖資料公布後推名單：還原收盤 ≥ 60 日最高、20 日均成交 ≥ 10 億、收盤 ≥ 10 元、當天當沖比 < 20%；當沖比低的優先。",
             "t+1 開盤買（開盤漲停買不到就跳過）；最多同時 10 檔等權，滿了就不買新的。",
             "抱 20 個交易日，第 21 天 09:00 開盤賣（跌停順延）；第 20 天晚上推提醒。",
             "停損：進場價 −12%（盤中碰到就出，跳空跌破用開盤價）。",
         ],
         why=[("規則從 654 格掃描挑出、看過全期，樣本外不乾淨", D), ("2014～2018 每筆只有 +1.11%、2015、2016 小虧，2020 年後才明顯變強", D),
              ("跟新高法、動能輪動可能選到同一批股票，實測 786 筆有 100 筆（13%）和創新高動能重疊；和動能輪動的重疊沒有算", P)]),
    # ───────────── 輪動
    dict(id="momo_rotation", key="momoRotation", score=None, group="rotation", side="多", status="試行中（紙上組合，40% 波動控制）", when="隔天開盤買 → 20 天到期或週二掉出前 20 名",
         use="可用（試行中）：年化 +43.7%、夏普 1.19，但最大回撤 −54% 太深；2026-12-12 起加 40% 目標波動控制（回撤降到約 −39%）。加權、櫃買都在季線上才買新股。",
         steps=[
             "平日 20:50 收盤後 Telegram（momo_rotation_live.py）：到期賣出、空位補股才推；週二做週檢查。",
             "資格：近 5 天內收盤創 250 日新高、在 50 日線上、收盤 ≥ 10 元、20 日均成交 ≥ 1 億。",
             "有空位而且加權、櫃買都在季線上 → 買 20 日漲幅排名最高、還沒持有的；隔天開盤買，開盤漲停買不到就換下一檔。",
             "出場：持有滿 20 個交易日，或週二收盤檢查掉出前 20 名 → 隔天開盤賣。跌破季線不強制出清。",
             "部位：5 檔等權。每週最後一個交易日算近 63 日年化波動，股票比例＝min(100%, 40% ÷ 波動)，差 ≥ 5 個百分點才等比例加減碼。",
             "不設停損（固定 −7%～−20%、移動 −10%～−20% 都測過，都變差）。",
         ],
         why=[("「週二檢查」是挑過的：5 個檢查日分倉的夏普 1.14、回撤 −41.7% 才是比較真實的期望", D)]),
    # ───────────── 台指期
    dict(id="live_tx_trial", key="txTrial", score=None, group="tx", side="多空", status="試行（tx_scalp_live 盤中推播）", when="09:15 起 → 13:30 平倉",
         use="可用，但保證金要準備 3 倍以上：最大回撤是 1 口保證金的 2.1 倍（2024-07-19）。09:15 價格在開盤區間中間做 2:1，偏一邊做順勢。",
         steps=[
             "08:45～09:15 是開盤區間；09:15 看價格在區間的位置。",
             "位置在 30%～73%（中間、方向不明）→ 做 2:1：依 09:15 型態，BO 日 1 分 K 收盤穿過區間高點做多、穿過低點做空；MR 日碰區間高點做空、碰低點做多。停損 0.4 × ATR20、停利 2 倍停損，一次最多 1 口，出場後才能再進。",
             "位置靠上下緣 → 09:15 起做順勢（日內 BO 狀態機：突破進場、順勢加碼、反向突破全平反手、移動停損出場）。",
             "12:30 後不進新單，13:30 平倉。盤中每個進出場都推 Telegram，訊號 K 棒收盤成立、下一分鐘進場。",
             "部位：大台 1 口；資金＝期交所原始保證金 ×（最大回撤＋1）倍以上。",
             "每月結算日（第 3 個星期三）表現最好（每天 +88.6 點）、星期五最差（−7.6 點）。",
         ],
         why=[("2020 −28%；報酬波動很大（年化 +269% 佔保證金、回撤 −208%）", D)]),
    dict(id="live_tx_regime", key="txRegime", score=None, group="tx", side="多空", status="小量（regime 推播）", when="09:15 一筆 → 收盤前平倉",
         use="小量試行：夏普 1.16，但 2022 −78%、2024 −13%（佔保證金）。09:15 判斷今天做突破（BO）還是均值回歸（MR），一天一筆。",
         steps=[
             "09:15 依開盤區間（08:45～09:15）判斷（tx_regime_live.py）：A 30 分鐘內回補跳空 → MR；B 沒回補、區間 ≤ narrow × 平均振幅 → MR；C 開高 > cGap × 平均振幅且沒回補 → BO；D 其他 → dPlan。",
             "MR：碰區間高點空、碰低點多，停損 0.5 倍區間，目標區間中點。",
             "BO：突破區間做順勢，停損另一端，抱到 13:30。",
             "一天一筆；narrow／cGap／dPlan 每週六用近 500 天自動調參。部位：大台 1 口。",
         ],
         why=[("子期間沒過：2022 −78%、2024 −13%", D), ("分類有雜訊、消息面主導或盤中反轉多的時期分類錯誤率高", P)]),
    dict(id="live_tx_night", key="txNight", score=None, group="tx", side="多空", status="降部位（夜盤推播）", when="美股開盤後 20 分鐘 → 05:00 前平倉",
         use="小量試行、降部位：開盤區間 2026-12-13 起改 20 分鐘（30 分鐘夏普 0.91 → 20 分鐘 1.18，2026 +97%），滾動前進仍沒過門檻；結算日晚上（2024 起每天 −47.5 點）不做或減量。",
         steps=[
             "區間＝美股開盤後 20 分鐘（夏令 21:30～21:50、冬令 22:30～22:50；2026-12-13 使用者同意從 30 分鐘改，第四輪驗證），區間結束後推 Telegram（tx_night_live.py）。",
             "先突破哪邊做哪邊，停損放區間另一側；一筆。被停損後反手是選擇性的。",
             "05:00 前平倉（02:00 平倉少賺約 15%）。美股休市不做。",
             "部位：大台 1 口。隔天 17:40 夜盤資料進來後自動復盤。",
         ],
         why=[("滾動前進樣本外夏普沒過門檻；2025 起夏普 0.53", D), ("美股盤中反轉（假突破）多的時期會失效", P)]),
    dict(id="live_tx_rebound", key="txRebound", score=None, group="tx", side="多", status="補充推播（不建議當主策略）", when="開盤下殺後反彈做多 → 收盤平倉",
         use="不建議當主策略：一年只有約 9 次、樣本 58 筆，2025 −15%。推播只當參考。",
         steps=[
             "開盤後下殺，之後反彈 ≥ 0.15 × ATR 而且量縮 → 盤中推（tx_rebound_live.py），做多。",
             "停損在低點（風險 ≤ 0.5 × ATR 才做）；收盤平倉。部位：大台 1 口。",
         ],
         why=[("全期夏普 0.71、樣本外夏普與筆數都沒過門檻", D), ("樣本太少（58 筆）、條件組合多，可能是過度配適", P)]),
    # ───────────── 研究完成、還沒上線
    dict(id="dt_exday", key=None, score=None, group="dtshort", side="空", status="試行推播（和除權息黑K 一起推）", when="除息日 09:00 個股期空 → 13:25 前補",
         use="可用、小量試行（每天 1～2 口）：除息日殖利率 ≥ 3%、有個股期的股票，09:00 用個股期放空、收盤前回補。現股做不了（除息日幾乎都暫停先賣後買）。",
         steps=[
             "除息前一天晚上和「除權息黑K」一起推名單：明天除息、現金殖利率 3～20%、有個股期、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元，殖利率高的前 10 檔；已經是除權息黑K 候選的照那邊抱 4 天。",
             "除息日 09:00 股票開盤時用個股期空 1 口；開盤漲停／跌停不做。",
             "停損：股票碰除息參考價 ×1.075 就買回期貨；否則 13:25 前買回。",
             "部位：每筆 1 口個股期（2000 股），一天最多 10 檔；集中在 6～9 月除息旺季。",
         ],
         why=[("看到「除息日開盤買」大虧之後反過來測的，屬於資料啟發，樣本外不乾淨", D), ("2020 年以前大致打平、獲利集中在 2020 年後", D),
              ("個股期流動性差時，實際成交會比回測差（回測用股票價格、沒算基差）", P)]),
    dict(id="dt_bigfade", key=None, score="bigfade", group="research", side="空", status="研究（未上線）", when="隔天開盤空 → 收盤補",
         use="小量試行：熱門股前一天漲 ≥ 3%、隔天只開平～+2%，開盤空、收盤補。建議用優化版（排除前一天收漲停、前一天加權漲 ≥ 1%）：每筆 +0.45%、夏普 2.84。",
         steps=[
             "前一天收盤後列候選：20 日均成交金額前 100 名、今天漲 ≥ 3%、今天沒收漲停、今天加權沒漲 ≥ 1%。",
             "隔天開盤在平盤～+2% → 09:00 開盤價放空；一天最多 10 檔，前一天漲最多的優先。",
             "停損昨收 +7.5%；沒停損就收盤回補。",
             "部位：每筆 5～10 萬，先試行 1～2 個月、紀錄實際成交價。當沖證交稅減半到期（成本 0.23% → 約 0.38%）要重新評估。",
         ],
         why=[("報酬在衰退：2014-20 每筆 +0.50%、2021 起 +0.17%（樣本外／樣本內只有 0.31）", D),
              ("2017 年當沖降稅後放空熱門股的當沖客變多、擁擠了", P), ("融資買進佔成交量 ≥ 35% 的放空每筆 −0.8%（散戶追價重的白天會續漲）", D)]),
    dict(id="dt_euphoria", key=None, score="euphoria", group="dtshort", side="空", status="上線（2026-12-17 使用者同意；推播程式交給營運，還沒推）", when="09:00 開盤空 → 收盤補",
         use="可用但很少出現（一年約 6 天）、勝率只有 35%：全市場狂歡開盤而且市場分數 ≥ 0 時，放空開最高的 10 檔。適合和其他當沖共用資金。",
         steps=[
             "前一晚費半漲 ≥ 1%、夜盤台指大漲 → 預告明天可能狂歡開盤（前一天通知）。",
             "08:58:40 試撮：前 200 大試撮開高 ≥ 2% 的比例 ≥ 30%，而且市場分數 ≥ 0（前一天加權跌 ≥ 1% +1；開高比例 ≥ 50% 的全面狂熱 −1）→ 列開高 4%～7.5% 的 10 檔。",
             "09:00 開盤價放空開最高的 10 檔。",
             "停損昨收 +7.5%（離進場只有 0～3.5%，常常被停損是正常的）；沒停損就收盤回補。",
             "部位：每筆 5～10 萬、一天最多 10 檔。",
         ],
         why=[("勝率 35%、中位數 −0.57%：大部分被停損，少數大跌的賺很多", D), ("市場分數是看過全期資料才加的，樣本外不乾淨", D),
              ("真正的趨勢起漲日（2020-11、2023 AI 行情初期）白天續漲到收盤", D)]),
    dict(id="sw_luunlock", key=None, score=None, group="research", side="多", status="研究（未上線，要盤中程式）", when="盤中買 → 隔天開盤賣",
         use="小量試行：鎖漲停 ≥ 30 分鐘後被打開、跌到漲停 −2% 時買，抱到隔天開盤賣。加權在季線下減半。要盤中程式，還沒寫。",
         steps=[
             "盤中 1 分 K 偵測：當天鎖漲停累積 ≥ 30 分鐘的股票被打開、第一次跌到漲停價 −2% → 下一分鐘買；13:24 後不進場；一天最多 10 檔，先觸發的先買。",
             "不管收盤有沒有鎖回，都抱到隔天開盤賣（09:00～09:05 賣完）；收盤後推「明天開盤賣」。",
             "不設停損（跌破進場價 −3% 停損，每筆從 +0.64% 掉到 +0.29%）。",
             "部位：每筆 5～10 萬；加權在季線下減半。",
         ],
         why=[("2022-06～2024-09 每筆 −0.09%（最長回撤 662 天）", D), ("那段是空頭到 AI 行情初期，題材股漲停打開後續弱", P),
              ("參數 x 改 4% 夏普掉 32%（不穩）", D)]),
    dict(id="sw_buyback", key=None, score=None, group="research", side="多", status="研究（只有「新宣告庫藏股」推播）", when="公告隔天開盤買 → 第 10 天收盤賣",
         use="不建議單獨當策略：資料只有 2 年，報酬大多來自「大跌後宣告、跟著大盤反彈」。可以當大跌後要買什麼的參考名單。",
         steps=[
             "每天的「最新宣告庫藏股」推播（notify --buyback-alert）就是名單。",
             "公告日收盤後確認 → 隔天開盤買，第 10 個交易日收盤賣。",
             "10 個等權格子、同時最多 10 檔，20 日跌最多的先買；不設停損。",
         ],
         why=[("中位數每筆只有 +0.10%，靠少數大漲；只做 5 檔時夏普掉一半", D), ("隨機對照（同一天隨機買）年化 +12.3%、策略 +18.5%：選股只多約 6%／年", D),
              ("2025-06～2026-03 虧損；資料只有 2024-10 起", D)]),
    dict(id="sw_luchase_near", key=None, score=None, group="research", side="多", status="研究（未上線）", when="盤中買 → 鎖住抱隔天 09:05／沒鎖當天收盤賣",
         use="邊際很薄，建議先只用推播記錄實際成交價再決定：盤中第一次漲到漲停下 1 檔、分數 ≥ 3 才買。實盤成交只要比回測差 0.3% 就不賺。",
         steps=[
             "盤中第一次漲到漲停價下 1 檔 → 算分數：首板、10:00 後才觸發、全市場已有 ≥ 10 檔碰過漲停、同產業已有 ≥ 3 檔先漲停、股價 < 50 元各 +1；跳空開高 ≥ 3%、融資買進佔成交 ≥ 15%、20 日已漲 ≥ 20% 各 −1。",
             "分數 ≥ 3 → 用漲停下 1 檔的價格買（掛漲停排隊約 2 成買不到）；13:24 後不進場；一天最多 10 檔。",
             "收盤鎖漲停 → 隔天 09:05 前賣；沒鎖 → 13:25 前賣。不設停損（停損後常又拉回漲停）。",
         ],
         why=[("成本加倍就虧（年化 −4.8%），中位數每筆 −0.47%", D), ("不過濾分數每筆約 0%；分數因子是看全期資料挑的，樣本外不乾淨", D),
              ("排隊會買不到：樂觀／悲觀成交差 0.2～0.4%", D)]),
]

PAUSED = [
    ("dt_weakgap", "弱勢股開高放空", "暫停（2026-12-12）", "勝率只有 32%，測了 15 種濾網都在 26～38%", "停損離進場太近：停損固定昨收 +7.5%，開高 5～7.5% 進場時只剩 0～2.5%，一點反彈就被洗掉", D),
    ("dual_momentum_vol", "雙動能・波動控制（台股動能前 10）", "試行取消（2026-12-12 使用者取消）", "夏普 0.91、回撤 −40%", "參數鄰近不穩：持有檔數改 5 檔夏普掉 66%", D),
    ("dt_margincall", "連跌後開低搶反彈（開盤後才進）", "不上線（改用掛單版）", "夏普 0.83", "晚 1 分鐘就沒利潤：開盤價進 −0.23%、09:01 −0.39%、09:10 −2.16%（1 分 K 59 筆）→ 改成前一晚掛單的 dt_margincall_pre", D),
]

REJECTED = [
    ("dt_panic_pre", "恐慌開盤・前一晚預判", "夏普 0.53", "前一晚預測只準 6 成；限價單有逆選擇（成交的是條件比較差的）；名單固定", D),
    ("dt_gapdown", "強勢股開低急殺搶反彈", "夏普 −0.26、13 年裡 9 年虧", "個股自己開低多半是有消息（重新定價），不是被迫賣，所以不會彈回；全市場恐慌那種被迫賣才會彈（→ 恐慌開盤、連跌開低）", D),
    ("sw_overnight", "強勢創高股隔日沖", "每筆 −0.12%", "收盤買得到本身就是壞訊號（真正收漲停的買不到）；隔夜漲幅不到 0.47% 的波段成本", D),
    ("sw_gapbo", "跳空突破續強", "夏普 0.64，成本加倍就虧", "中位數 −0.47%、大部分是大盤 beta（突破當天加權漲 ≥ 1% 的 +0.80%、跌 ≥ 1% 的 −1.16%）", D),
    ("sw_momo5", "創新高動能週持有", "夏普 0.61、回撤 −58%", "一週太短（持有 3 天夏普掉 77%）；沒有大盤濾網吃下整個空頭 → 改用動能輪動", D),
    ("dt_orbshort", "開高爆量跌破開盤區間", "夏普 0.55、樣本外翻負", "篩選時的 +0.38% 是偷看未來，真實 +0.10%；樣本只有 2025 起", D),
    ("sw_luchase", "追漲停隔日沖（漲停 −3% 就買）", "每筆 −0.24%", "鎖住率不夠：要 64% 才打平，實際約 50% → 改成貼近漲停才追", D),
    ("sw_txtom", "台指期月初效應", "夏普 0.60", "效應存在但抱 5 天要承擔整個指數的波動，22 年裡 7 年虧", D),
    ("sw_txrsi2", "台指期多頭回檔 RSI2", "夏普 0.38", "沒贏隨機進場（差距不到 1 個標準差），賺的主要是大盤上漲", D),
    ("dm_dual_stocks", "雙動能・台股個股 12 個月動能", "夏普 0.33、輸隨機", "台股個股 12 個月相對動能這段期間沒有溢酬（隨機挑股 +11.3%、策略 +5.4%）", D),
    ("dm_abs_*", "絕對動能（0050、60/40、平價投組）", "夏普 0.44～0.77", "全期夏普沒過門檻、多數沒贏隨機；只有長空頭（2000、2008、2022）有保護效果 → 只當「長空頭保險」：0050 的 12 個月報酬轉負時減碼", D),
]


# ───────────────────────────────────────────── 讀報告
def sections(text: str) -> dict:
    out, cur, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^## (.+)$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), []
        else:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def sec(s: dict, *prefixes) -> str:
    for h, body in s.items():
        if any(h.startswith(p) for p in prefixes):
            return body
    return ""


def doc_info(rid: str, reg: dict) -> dict:
    v = reg[rid]
    s = sections((ROOT / v["doc"]).read_text(encoding="utf-8"))
    # 判定
    verdict = v["verdict"]
    head = sec(s, "1.")
    m = re.search(r"判定：([^*]+)\*\*（([^）]*)）", head)
    gate = m.group(2) if m else ""
    # 關鍵數值
    rows = []
    for line in sec(s, "2.").splitlines():
        if line.startswith("| ") and not line.startswith("| 項目") and not line.startswith("|---"):
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) >= 2:
                rows.append((c[0], " | ".join(c[1:])))
    # 交易想法／經濟意涵
    idea = econ = ""
    for line in sec(s, "3. 交易想").splitlines():
        if line.startswith("- **交易想法**："):
            idea = line.split("：", 1)[1].strip()
        elif line.startswith("- **經濟意涵**："):
            econ = line.split("：", 1)[1].strip()
    # 框架（不含「進場」那行：參數名稱沒代換，操作步驟已經寫了）
    frame = [ln[2:].strip() for ln in sec(s, "4. 交易策", "3. 回測框").splitlines()
             if ln.startswith("- ") and not ln.startswith("- 進場") and not ln.startswith("- 參數鄰近")]
    # 參數表（第 5 節），給「見第 5 節參數表」的優化點用
    ptab = {}
    for ln in sec(s, "5. 驗證", "4. 驗證").splitlines():
        mm = re.match(r"^- 參數 `([^`]+)`：(.+)$", ln)
        if mm:
            ptab[mm.group(1)] = mm.group(2).replace("**", "")
    opts = []
    for ln in sec(s, "6. 優化", "6. 10 個", "5. 10 個").splitlines():
        mm = re.match(r"^\d+\.\s+(.+)$", ln)
        if mm:
            t = mm.group(1).strip()
            pm = re.match(r"^參數 (\S+)：見第 5 節參數表$", t)
            if pm and pm.group(1) in ptab:
                t = f"參數 {pm.group(1)}（已測）：{ptab[pm.group(1)]}"
            opts.append(t.replace("**", ""))
    return {"name": v["name"], "verdict": verdict, "gate": gate, "rows": rows, "idea": idea, "econ": econ, "frame": frame, "opts": opts, "doc": v["doc"]}


def metric(rows: list, *keys) -> str:
    for k, val in rows:
        if any(k.startswith(x) for x in keys):
            return val
    return "不知道"


def live_first(rows: list) -> list:
    """報告第 2 節有兩張表（開盤價口徑、09:05 口徑）的策略：09:05 那張放前面當主要數字，開盤價那張標「參考」"""
    i = [j for j, r in enumerate(rows) if r[0].startswith("夏普")]
    if len(i) < 2:
        raise SystemExit("第 2 節找不到 09:05 那張表")
    keep = [r for r in rows[:i[1]] if r[0].startswith("預計使用資金")]
    return rows[i[1]:] + keep + [(f"開盤價口徑（參考）・{k}", v) for k, v in rows[:i[1]] if not k.startswith("預計使用資金")]


def brief(val: str) -> str:
    """總表用：去掉括號裡的中位數／日期"""
    return re.sub(r"（[^）]*）", "", val).strip()


def ddann(x: dict) -> tuple[str, str]:
    """總表的最大回撤、年化。台指期的資金是 1 口原始保證金：−208% 其實是「虧掉 2.1 倍保證金」，換成倍數寫"""
    dd = brief(metric(x["rows"], "最大回撤").split("／")[0])
    ann = metric(x["rows"], "年化報酬", "每年損益")
    if "保證金" in metric(x["rows"], "預計使用資金") and x["group"] == "tx":
        m = re.match(r"[-−](\d+(?:\.\d+)?)%$", dd)
        if m:
            v = float(m.group(1))
            dd = f"−{v:.1f}%（＝{v / 100:.1f} 倍保證金）" if v >= 100 else f"−{v:.1f}%（對 1 口保證金）"
        if re.match(r"[+-−]?\d+(?:\.\d+)?%$", ann):
            ann = f"{ann}（對 1 口保證金）"
    return dd, ann


def weekly() -> tuple[str, dict]:
    """最新一份週復盤：{策略: (狀態, 前兩句)}；上一週（5～9 天前那份）也偏離的標成「連續 2 週偏離」"""
    fs = sorted(WEEKLY.glob("20*.json"))
    if not fs:
        return "", {}
    j = json.loads(fs[-1].read_text(encoding="utf-8"))
    prev = {}
    if len(fs) >= 2 and 5 <= (date.fromisoformat(fs[-1].stem) - date.fromisoformat(fs[-2].stem)).days <= 9:
        prev = {r.get("key"): r.get("status") or "" for r in json.loads(fs[-2].read_text(encoding="utf-8")).get("reports") or []}
    out = {}
    for r in j.get("reports") or []:
        imp = r.get("improveShort") or r.get("improve") or []
        st = r.get("status") or ""
        if "偏離" in st and "連續" not in st and "偏離" in (prev.get(r["key"]) or ""):
            st = st.replace("⚠ 偏離", "⚠ 連續 2 週偏離（照規則要暫停、重做研究）")
        out[r["key"]] = (st, "；".join(imp[:2]))
    return f"{j['from']}～{j['to']}", out


def level_rows(key: str | None) -> list[tuple[str, str, str, str, str]]:
    """各分數的回測（全期、扣成本）：(分數, 每筆, 勝率, 筆數, 推不推)；讓人知道 −1 分實際是多少"""
    if not key:
        return []
    try:
        lv = json.loads(LEVELS.read_text(encoding="utf-8"))[key]["levels"]
    except (OSError, ValueError, KeyError):
        return []
    th = SS.STRATS[key]["th"]
    out = []
    for k in sorted(lv, key=int):
        x = lv[k]
        avg = "0.00%" if abs(x["avg"]) < 0.005 else f"{x['avg']:+.2f}%".replace("-", "−")
        out.append((f"{SS._sg(int(k))} 分", avg, f"{x['win']:.0f}%", f"{x['n']:,}", "不推" if th is not None and int(k) < th else "推"))
    return out


def score_lines(key: str | None) -> tuple[list[str], str, str]:
    """(規則, 門檻說明, 回測)"""
    if not key:
        return [], "沒有因子評分（候選少或是指數／組合策略）", ""
    S = SS.STRATS[key]
    op = {"le": "≤", "ge": "≥", "eq": "＝"}
    lines = []
    for _k, good, bad, lab, kind in S["rules"]:
        if kind == "wd":
            g = "" if not good else f"週{SS.WD[int(good[1])]} +1"
            b = "" if not bad else f"週{SS.WD[int(bad[1])]} −1"
        else:
            g = f"{op[good[0]]} {SS._fmt(kind, good[1])} +1" if good else ""
            b = f"{op[bad[0]]} {SS._fmt(kind, bad[1])} −1" if bad else ""
        lines.append(f"{lab}：" + "、".join(x for x in (g, b) if x))
    th = S["th"]
    tht = (f"分數 ≥ {SS._sg(th)} 就推（負分只是排比較後面）；低於 {SS._sg(th)} 分的不列（回測扣成本後幾乎不賺，全期每筆 ≤ +0.1%）" if th is not None
           else "只排序、不設門檻（負分也照推，只是排比較後面）")
    return lines, tht, S["bt"]


# ───────────────────────────────────────────── 組資料
def build() -> dict:
    reg = json.loads(REG.read_text(encoding="utf-8"))["items"]
    wk_range, wk = weekly()
    items = []
    for e in SOP:
        info = doc_info(e["id"], reg)
        if e.get("liveFirst"):
            info["rows"] = live_first(info["rows"])
        rules, tht, bt = score_lines(e.get("score"))
        w = wk.get(e.get("key") or "", ("", ""))
        items.append({**e, **info, "rules": rules, "threshold": tht, "scorebt": bt, "levels": level_rows(e.get("score")), "wk": w, "why": e.get("why") or []})
    return {"items": items, "wkRange": wk_range, "today": date.today().isoformat()}


# ───────────────────────────────────────────── Markdown
def md(B: dict) -> str:
    it = B["items"]
    L = ["# 所有策略的操作 SOP", "",
         f"> `scripts/build_strategy_sop.py` 產生（{B['today']}）。數字讀 docs/research/<id>.md 與 registry.json；分數規則讀 strat_score.py；"
         f"週復盤讀 data/research/weekly（{B['wkRange'] or '不知道'}）。操作步驟是手寫的，規則改了要一起改。", ""]
    n_live = sum(1 for x in it if x["group"] != "research")
    L += [f"**結論**：上線或試行推播中 {n_live} 個、研究完成還沒上線 {sum(1 for x in it if x['group'] == 'research')} 個、"
          f"暫停／取消 {len(PAUSED)} 個、不建議 {len(REJECTED)} 個。可用且推播中的主力是當沖空 5 個＋除權息黑K；除息日個股期當沖空、恐慌開盤、連跌開低在試行；"
          "台指期以試行規則為主、夜盤降部位；動能輪動在紙上試行。", ""]
    L += ["## 共同規則", ""] + [f"{i}. {x}" for i, x in enumerate(COMMON, 1)] + [""]
    L += ["## 總表", "", "| 策略 | 方向 | 狀態 | 判定 | 進出場 | 夏普 | 每筆／勝率 | 最大回撤 | 年化 | 分數門檻 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for g, gname in GROUPS:
        for x in [y for y in it if y["group"] == g]:
            th = (SS.STRATS[x["score"]]["th"] if x.get("score") else None)
            ths = "—" if not x.get("score") else ("只排序" if th is None else f"≥ {SS._sg(th)}")
            dd, ann = ddann(x)
            flag = "（⚠ 連續 2 週偏離）" if "連續 2 週偏離" in x["wk"][0] else ""
            L.append(f"| [{x['name']}](#{x['id']}) | {x['side']} | {x['status']} | {x['verdict']}{flag} | {x['when']} | {metric(x['rows'], '夏普')} | "
                     f"{brief(metric(x['rows'], '平均損益率'))} | {dd} | {ann} | {ths} |")
    L.append("")
    L += ["## 每天的時間表", ""]
    nm = {x["id"]: x["name"] for x in it}
    nm["weekly"] = "每週復盤"
    for t, xs in TIMELINE:
        L.append(f"- **{t}**：" + "；".join(f"{nm.get(i, i)}－{w}" for i, w in xs))
    L.append("")
    for g, gname in GROUPS:
        L += [f"## {gname}", ""]
        for x in [y for y in it if y["group"] == g]:
            L += [f'<a id="{x["id"]}"></a>', f"### {x['name']}（{x['id']}）", "",
                  f"- **結論**：{x['use']}",
                  f"- 判定：{x['verdict']}（{x['gate']}）・狀態：{x['status']}・方向：{x['side']}・{x['when']}"]
            if x["wk"][0]:
                L.append(f"- 最新週復盤（{B['wkRange']}）：{x['wk'][0]}" + (f"；{x['wk'][1]}" if x["wk"][1] else ""))
            L += ["", "| 項目 | 數值 |", "|---|---|"] + [f"| {k} | {v} |" for k, v in x["rows"]] + [""]
            if x["idea"]:
                L += [f"- **交易想法**：{x['idea']}", f"- **經濟意涵**：{x['econ']}", ""]
            L += ["**操作步驟**", ""] + [f"{i}. {s}" for i, s in enumerate(x["steps"], 1)] + [""]
            if x["rules"]:
                L += [f"**因子分數**：{x['threshold']}", ""] + [f"- {r}" for r in x["rules"]] + [f"- 回測：{x['scorebt']}", ""]
                if x["levels"]:
                    L += ["各分數的回測（全期、扣成本）：", "", "| 分數 | 每筆 | 勝率 | 筆數 | 推不推 |", "|---|---|---|---|---|"]
                    L += [f"| {a} | {b} | {c} | {d} | {f} |" for a, b, c, d, f in x["levels"]] + [""]
            if x["why"]:
                L += ["**沒效／要注意的原因**", ""] + [f"- {t}（{tag}）" for t, tag in x["why"]] + [""]
            L += ["**框架、資料時長與資料檢核**", ""] + [f"- {f}" for f in x["frame"]] + [""]
            L += [f"**優化點（{len(x['opts'])} 個；沒測的標「未測」）**", ""] + [f"{i}. {o}" for i, o in enumerate(x["opts"], 1)] + [""]
            L += [f"完整報告：`{x['doc']}`", ""]
    L += ["## 暫停／取消", "", "| 策略 | 狀態 | 結果 | 原因 |", "|---|---|---|---|"]
    L += [f"| {n}（{i}） | {st} | {r} | {why}（{tag}） |" for i, n, st, r, why, tag in PAUSED] + [""]
    L += ["## 不建議（測過沒效）", "", "| 策略 | 結果 | 原因 |", "|---|---|---|"]
    L += [f"| {n}（{i}） | {r} | {why}（{tag}） |" for i, n, r, why, tag in REJECTED] + [""]
    return "\n".join(L)


# ───────────────────────────────────────────── HTML
CSS = """/* VOICE work: an operations manual traders keep open on the desk
   IDEA a ruled trading-desk procedures binder: one master table, then a tabbed sheet per strategy
   PICTURE the master table of every strategy with verdict marks in the margin, plus the hanging-time daily schedule
   COLOUR stone ground, black ink, brick accent for shorts and warnings, green for longs, white sheets; night #171513
   TYPE Schibsted Grotesk 700 + Schibsted Grotesk
   LAYOUT title and conclusion across the top, master table full width, schedule beside the rules; sheets one per strategy */
:root{color-scheme:light dark;--bg:light-dark(#e7e4df,#171513);--sheet:light-dark(#ffffff,#211f1c);--ink:light-dark(#141210,#efebe5);--mute:light-dark(#5b5650,#a9a39b);--rule:light-dark(#cfcac2,#3a3631);--brick:light-dark(#c8371e,#ff7a5c);--green:light-dark(#1f7a43,#5fd08e);--amber:light-dark(#9a5b00,#f0b54a);--tint:light-dark(#f4f1ec,#2a2724)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 "Schibsted Grotesk",system-ui,"PingFang TC","Noto Sans TC",sans-serif;overflow-x:clip}
.band{padding-block:clamp(24px,4vw,56px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1240px;margin:0 auto}
h1{font-weight:700;font-size:clamp(32px,4.6vw,50px);line-height:1.08;letter-spacing:-.02em;margin:0 0 12px}
h2{font-size:24px;line-height:1.2;margin:40px 0 12px;letter-spacing:-.01em}
h3{font-size:21px;line-height:1.25;margin:0}
p{margin:0 0 10px}
.lede{font-size:18px;max-width:62em}
.meta{color:var(--mute);font-size:14px}
.cols{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:28px;margin-top:22px}
.rules ol{margin:0;padding-left:1.3em}.rules li{margin-bottom:6px}
.sched{list-style:none;margin:0;padding:0;border-top:2px solid var(--ink)}
.sched li{display:grid;grid-template-columns:7.2em minmax(0,1fr);gap:12px;padding:8px 0;border-bottom:1px solid var(--rule)}
.sched b{font-variant-numeric:tabular-nums;white-space:nowrap}
.chip{display:inline-block;margin:2px 6px 2px 0;font-size:14px}
.chip a{color:inherit;text-decoration:none;border-bottom:1px solid var(--rule)}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14.5px}
th,td{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--rule)}
thead th{border-bottom:2px solid var(--ink);font-weight:700;white-space:nowrap}
.master{background:var(--sheet)}
.master td.n{white-space:nowrap;font-variant-numeric:tabular-nums}
.master td.n .sub{display:block;font-size:12.5px;color:var(--mute)}
.master .flag{display:block;margin-top:4px;color:var(--brick);font-size:12.5px;font-weight:700;white-space:nowrap}
.lv{width:auto;font-size:13.5px;margin:4px 0 12px;font-variant-numeric:tabular-nums}
.lv caption{text-align:left;font-size:13.5px;color:var(--mute);padding-bottom:2px}
.lv th,.lv td{padding:3px 12px 3px 0;border-bottom:1px solid var(--rule)}
.lv thead th{border-bottom:1.5px solid var(--ink);font-weight:600}
.lv tr.off td{color:var(--mute);text-decoration:line-through;text-decoration-color:var(--rule)}
.lv tr.off td:last-child{text-decoration:none;color:var(--brick)}
.master td:first-child{min-width:12em}
.master tr.grp td{background:var(--tint);font-weight:700;font-size:14px;border-bottom:1px solid var(--rule)}
.master a{color:inherit;font-weight:600;text-decoration:none}
.v{display:inline-block;padding:1px 8px;border-radius:3px;font-size:13px;font-weight:700;white-space:nowrap;border:1.5px solid currentColor}
.v-ok{color:var(--green)}.v-try{color:var(--amber)}.v-no{color:var(--brick)}
.side-空{color:var(--brick);font-weight:700}.side-多{color:var(--green);font-weight:700}.side-多空{font-weight:700}
.sheet{background:var(--sheet);border:1px solid var(--rule);border-top:4px solid var(--ink);padding:20px clamp(16px,2.6vw,28px);margin:0 0 22px;scroll-margin-top:12px}
.sheet .top{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:baseline;margin-bottom:8px}
.sheet .use{font-size:17px;font-weight:600;margin:6px 0 10px}
.wk{background:var(--tint);padding:8px 12px;font-size:14.5px;margin:0 0 12px;border-left:3px solid var(--amber)}
.grid2{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:24px}
.steps{margin:0;padding-left:1.4em}.steps li{margin-bottom:6px}
.kv td:first-child{color:var(--mute);width:9.5em}
h4{font-size:15px;margin:16px 0 6px}
.why li{margin-bottom:4px}
.tag{font-size:12.5px;font-weight:700;padding:0 6px;border-radius:3px;margin-left:4px;white-space:nowrap}
.tag-d{background:color-mix(in srgb,var(--green) 16%,transparent);color:var(--green)}.tag-p{background:color-mix(in srgb,var(--amber) 18%,transparent);color:var(--amber)}
details{margin-top:10px;border-top:1px solid var(--rule);padding-top:8px}
summary{cursor:pointer;font-weight:700;font-size:15px}
details ol,details ul{font-size:14.5px;padding-left:1.4em}
.econ p{font-size:15.5px}
.foot{color:var(--mute);font-size:13.5px;margin-top:30px}
@media(max-width:860px){.cols,.grid2{grid-template-columns:minmax(0,1fr)}}
@media(max-width:600px){table{font-size:13px}th,td{padding:6px 5px}.sched li{grid-template-columns:6em minmax(0,1fr)}.stack thead{display:none}.stack tr{display:grid;padding-block:8px;border-bottom:1px solid var(--rule)}.stack td{display:flex;justify-content:space-between;gap:12px;border:0;padding:3px 4px}.stack td::before{content:attr(data-l);color:var(--mute);flex:none}.stack tr.grp{display:block}.stack tr.grp td{display:block}.stack tr.grp td::before{content:none}.ph{display:none!important}.master td:first-child{min-width:0}}
"""


def e(x) -> str:
    return html.escape(str(x), quote=True)


def subcell(v: str) -> str:
    """「−207.7%（＝2.1 倍保證金）」→ 括號換到下一行小字"""
    m = re.match(r"(.*?)（(.*)）$", v)
    return f'{e(m.group(1))}<span class="sub">{e(m.group(2))}</span>' if m else e(v)


def vclass(v: str) -> str:
    return "v-ok" if v == "可用" else "v-no" if v == "不建議" else "v-try"


def page(B: dict) -> str:
    it = B["items"]
    nm = {x["id"]: x["name"] for x in it}
    nm["weekly"] = "每週復盤"
    H = ["<title>策略 SOP 總表</title>",
         '<meta name="claude:search" content="台股與台指期交易策略的操作手冊：一張總表列出每個策略的方向、狀態、判定、進出場時間、夏普與分數門檻，'
         '下面是每天的時間表和每個策略的操作步驟、關鍵數值、交易想法、因子分數與沒效原因。像交易部門的 SOP 手冊或策略說明書。">',
         '<meta name="claude:viewport-fit-sides" content="cover">',
         '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>',
         '<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@400;600;700&display=swap" rel="stylesheet">',
         f"<style>{CSS}</style>"]
    n_live = sum(1 for x in it if x["group"] != "research")
    n_res = sum(1 for x in it if x["group"] == "research")
    H.append('<header class="band"><div class="wrap">')
    H.append("<h1>策略 SOP 總表</h1>")
    H.append(f'<p class="lede">上線或試行推播中 <b>{n_live}</b> 個、研究完成還沒上線 <b>{n_res}</b> 個、暫停／取消 {len(PAUSED)} 個、不建議 {len(REJECTED)} 個。'
             "主力是 5 個當沖空和除權息黑K；除息日個股期當沖空、恐慌開盤、連跌開低在試行；台指期以試行規則為主、夜盤降部位；動能輪動在紙上試行。</p>")
    H.append(f'<p class="meta">{e(B["today"])} 產生・數字讀各策略回測報告（docs/research）與因子評分設定，週復盤為 {e(B["wkRange"] or "不知道")}・只推播、不下單</p>')
    # 總表
    H.append('<div class="scroll" style="margin-top:18px"><table class="master stack"><thead><tr><th>策略</th><th>方向</th><th>判定</th><th class="ph">狀態</th><th>進出場</th>'
             "<th>夏普</th><th>每筆／勝率</th><th class=\"ph\">最大回撤</th><th class=\"ph\">年化</th><th class=\"ph\">分數門檻</th></tr></thead><tbody>")
    for g, gname in GROUPS:
        H.append(f'<tr class="grp"><td colspan="10">{e(gname)}</td></tr>')
        for x in [y for y in it if y["group"] == g]:
            th = SS.STRATS[x["score"]]["th"] if x.get("score") else None
            ths = "—" if not x.get("score") else ("只排序" if th is None else f"≥ {SS._sg(th)}")
            dd, ann = ddann(x)
            H.append(f'<tr><td data-l="策略"><a href="#{e(x["id"])}">{e(x["name"])}</a></td><td data-l="方向" class="side-{e(x["side"])}">{e(x["side"])}</td>'
                     f'<td data-l="判定"><span class="v {vclass(x["verdict"])}">{e(x["verdict"])}</span>'
                     + ('<span class="flag">⚠ 連續 2 週偏離</span>' if "連續 2 週偏離" in x["wk"][0] else "")
                     + f'</td><td data-l="狀態" class="ph">{e(x["status"])}</td>'
                     f'<td data-l="進出場">{e(x["when"])}</td><td data-l="夏普" class="n">{e(metric(x["rows"], "夏普"))}</td>'
                     f'<td data-l="每筆／勝率" class="n">{e(brief(metric(x["rows"], "平均損益率")))}</td>'
                     f'<td data-l="最大回撤" class="n ph">{subcell(dd)}</td>'
                     f'<td data-l="年化" class="n ph">{subcell(ann)}</td><td data-l="分數門檻" class="n ph">{e(ths)}</td></tr>')
    H.append("</tbody></table></div>")
    # 共同規則＋時間表
    H.append('<div class="cols"><section class="rules"><h2 style="margin-top:8px">共同規則</h2><ol>' + "".join(f"<li>{e(x)}</li>" for x in COMMON) + "</ol></section>")
    H.append('<section><h2 style="margin-top:8px">每天的時間表</h2><ul class="sched">')
    for t, xs in TIMELINE:
        H.append(f"<li><b>{e(t)}</b><span>" + "".join(
            f'<span class="chip"><a href="#{e(i)}">{e(nm.get(i, i))}</a>：{e(w)}</span>' if i in nm and i != "weekly" else f'<span class="chip">{e(nm.get(i, i))}：{e(w)}</span>'
            for i, w in xs) + "</span></li>")
    H.append("</ul></section></div></div></header>")
    # 各策略
    H.append('<main class="band" style="padding-top:0"><div class="wrap">')
    for g, gname in GROUPS:
        H.append(f"<h2>{e(gname)}</h2>")
        for x in [y for y in it if y["group"] == g]:
            H.append(f'<article class="sheet" id="{e(x["id"])}"><div class="top"><h3>{e(x["name"])}</h3>'
                     f'<span class="v {vclass(x["verdict"])}">{e(x["verdict"])}</span><span class="meta">{e(x["gate"])}・{e(x["status"])}・'
                     f'<span class="side-{e(x["side"])}">{e(x["side"])}</span>・{e(x["when"])}</span></div>')
            H.append(f'<p class="use">{e(x["use"])}</p>')
            if x["wk"][0]:
                H.append(f'<p class="wk">最新週復盤（{e(B["wkRange"])}）：<b>{e(x["wk"][0])}</b>' + (f"；{e(x['wk'][1])}" if x["wk"][1] else "") + "</p>")
            H.append('<div class="grid2"><div><h4 style="margin-top:4px">操作步驟</h4><ol class="steps">' + "".join(f"<li>{e(s)}</li>" for s in x["steps"]) + "</ol>")
            if x["rules"]:
                H.append(f'<h4>因子分數</h4><p style="font-size:15px">{e(x["threshold"])}</p><ul style="font-size:15px;padding-left:1.3em;margin:0 0 6px">'
                         + "".join(f"<li>{e(r)}</li>" for r in x["rules"]) + f'</ul><p class="meta">回測：{e(x["scorebt"])}</p>')
                if x["levels"]:
                    H.append('<table class="lv"><caption>各分數的回測（全期、扣成本）</caption><thead><tr><th>分數</th><th>每筆</th><th>勝率</th><th>筆數</th><th></th></tr></thead><tbody>'
                             + "".join(f'<tr class="{"off" if f == "不推" else ""}"><td>{e(a)}</td><td>{e(b)}</td><td>{e(c)}</td><td>{e(d)}</td><td>{e(f)}</td></tr>'
                                       for a, b, c, d, f in x["levels"]) + "</tbody></table>")
            if x["why"]:
                H.append('<h4>沒效／要注意的原因</h4><ul class="why" style="padding-left:1.3em;margin:0">' + "".join(
                    f'<li>{e(t)}<span class="tag {"tag-d" if tag == D else "tag-p"}">{e(tag)}</span></li>' for t, tag in x["why"]) + "</ul>")
            H.append('</div><div><h4 style="margin-top:4px">關鍵數值</h4><div class="scroll"><table class="kv">'
                     + "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in x["rows"]) + "</table></div></div></div>")
            if x["idea"]:
                H.append(f'<div class="econ"><h4>交易想法</h4><p>{e(x["idea"])}</p><h4>經濟意涵</h4><p>{e(x["econ"])}</p></div>')
            H.append("<details><summary>框架、資料時長與資料檢核</summary><ul>" + "".join(f"<li>{e(f)}</li>" for f in x["frame"]) + "</ul></details>")
            H.append(f'<details><summary>優化點（{len(x["opts"])} 個；沒測的標「未測」）</summary><ol>' + "".join(f"<li>{e(o)}</li>" for o in x["opts"]) + "</ol></details>")
            H.append(f'<p class="meta" style="margin-top:10px">完整報告：{e(x["doc"])}</p></article>')
    H.append("<h2>暫停／取消</h2>")
    H.append('<div class="scroll"><table class="master stack"><thead><tr><th>策略</th><th>狀態</th><th>結果</th><th>原因</th></tr></thead><tbody>'
             + "".join(f'<tr><td data-l="策略">{e(n)}</td><td data-l="狀態">{e(st)}</td><td data-l="結果">{e(r)}</td><td data-l="原因">{e(w)}'
                       f'<span class="tag {"tag-d" if tag == D else "tag-p"}">{e(tag)}</span></td></tr>' for _i, n, st, r, w, tag in PAUSED)
             + "</tbody></table></div>")
    H.append("<h2>不建議（測過沒效）</h2>")
    H.append('<div class="scroll"><table class="master stack"><thead><tr><th>策略</th><th>結果</th><th>原因</th></tr></thead><tbody>'
             + "".join(f'<tr><td data-l="策略">{e(n)}</td><td data-l="結果">{e(r)}</td><td data-l="原因">{e(w)}'
                       f'<span class="tag {"tag-d" if tag == D else "tag-p"}">{e(tag)}</span></td></tr>' for _i, n, r, w, tag in REJECTED)
             + "</tbody></table></div>")
    H.append('<p class="foot">數字口徑：當沖類每筆固定 1 單位、本金＝每天筆數 p90 × 1 單位、不複利；波段本金＝同時持有 p90 × 1 單位；台指期報酬＝點數 × 200 ÷ 當時原始保證金。'
             "夏普＝每日報酬平均 ÷ 標準差 × √245。回測規則多數看過全期資料才定，實盤紀錄才是真正的樣本外。</p>")
    H.append("</div></main>")
    return "\n".join(H)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", help="另外輸出網頁版到這個路徑")
    x = ap.parse_args()
    B = build()
    OUT.write_text(md(B), encoding="utf-8")
    print(f"→ {OUT.relative_to(ROOT)}（{len(B['items'])} 個策略）")
    if x.html:
        Path(x.html).write_text(page(B), encoding="utf-8")
        print(f"→ {x.html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
