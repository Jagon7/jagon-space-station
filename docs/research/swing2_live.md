# 兩個波段策略紙上追蹤規格（2026-12-25 使用者選「兩個都紙上追蹤」）

**只記錄，不推播、不下單、不調參數。** 2026-12-28 起記，不回填。

| | 營收連三月驚喜、月初卡位（`sw_month_start`） | 慢漲＋營收好＋不貴（`sw_slow_climb`） |
|---|---|---|
| 回測判定 | 小量試行 | 小量試行 |
| 夏普（全期／同訊號隨機挑中位） | 1.16／1.02 | 1.09／1.06 |
| 平均損益率（每筆，扣成本） | +3.79% | +7.96% |
| 勝率 | 47% | 51% |
| DD | −40.6% | −50.7% |
| 使用資金 | 10 檔、每檔 10% | 10 檔、每檔 10% |
| 持倉天數（平均） | 25 個交易日 | 58 個交易日 |
| 停損 | 不設 | 不設 |

規則、優化點、十輪攻防見 [sw_month_start.md](sw_month_start.md)、[sw_slow_climb.md](sw_slow_climb.md)。

## 記什麼

程式 `scripts/research_swing2_live.py`，規則和回測是同一份（`research_swing50_rebuild.py` 的 `CANDS`）。輸出 `data/strategy/swing2_paper.json`。

- 每個策略每天的完整名單、分數、收盤價、有沒有收漲停、寫下的時間；0 檔要寫原因。
- 兩版紙上部位：
  - `close`：訊號當天收盤買。這是規格版，但名單收盤後才寫下，買價是事後記的。
  - `open`：隔天開盤買。這是事前紀錄，**評估以這版為準**。隔天 09:00 以後才寫下的標 `late`，不算進 `open` 版。回測裡隔天開盤買的夏普：營收 1.12、慢漲 1.03。
- 寫下的名單不再改，之後 Yahoo 或營收修正也不動。
- 最後一天的日線不到前一天 95% 的檔數就先不記，下次補。

## 每天怎麼跑

1. 平日收盤後、Yahoo 日線到齊之後（和 `grouprb-paper.yml` 同一個時間，21:10）。
2. 需要近 3 年 Yahoo 還原日線（`fetch_yahoo_adj.py`，`YAHOO_MAX_AGE=0`）。`grouprb-paper.yml` 每天已經抓同一份，建議接在它後面多一步，不要再抓一次。
3. `TZ=Asia/Taipei python3 -u scripts/research_swing2_live.py run`，只 commit `data/strategy/swing2_paper.json`。這一步失敗不能影響 grouprb 的紀錄。

`check` 和回測逐筆核對，不存檔。`run --dry-run --start 日期` 試跑，不存檔。

## 什麼時候檢討

- `summary.closed`（`open` 版已出場）任一策略滿 30 筆，轉回研究 thread。照回測筆數推估，營收約 5 個月、慢漲約 9～11 個月。
- 月初卡位只有每月第一個交易日有名單，第一次是 2027 年 1 月的第一個交易日。
- 要不要推播或上線由使用者決定。
