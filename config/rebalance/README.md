# 換股預估：只用公開資料

2026-12-15 使用者規定：ETF 策略（`scripts/build_rebalance_pred.py`、`scripts/rebalance/`）**全用公開資料**，
不讀任何使用者試算表、範本或授權資料（TEJ、FTSE IW、LSEG IBES），也不產生任何 xlsx 檔。

- 金融股 EPS 和其他股票一樣，用公開財報（追溯重編後的單季數）。
- 0056 預估股利：近四季現金股利 ×(1+累積 EPS 成長率)；公眾流通量：0050／0051 實際持股反推、新納入用 1 − 董監持股。
- 結果只輸出 `data/rebalance/pred/*.json`，網站「換股預估」頁顯示。
