<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

# 策略研究與回測回報規則（使用者規定，所有策略、包含舊策略重新回報時都適用）

**流程一律照 `docs/BACKTEST_SOP.md`**：用 `scripts/bt/` 框架（Spec 先寫死假設與樣本內外切點 → run() → `bt.run_pipeline` 八步驗證 → `bt.report` 產生 `docs/research/<id>.md` 並登記 `data/research/registry.json`）。新研究從 `scripts/research_template.py` 複製；成本一律用 `bt/costs.py`、上線門檻一律用 `bt/validate.py` 的 GATE，不要各自寫數字。

一律用繁體中文回答。數據拿不到就寫「不知道」，不要猜、不要套數字。

每個策略回報時，**最前面先給結論和下面這張數值表**，然後才是細節：

1. **結論**：能不能用、怎麼用（一兩句）
2. **關鍵數值**（用 `scripts/strat_metrics.py` 計算，口徑一致）：
   - 夏普（每日損益 ÷ 投入資金，年化 √245）
   - 平均損益率（每筆，扣成本）、勝率
   - 最大回撤 DD（資金曲線）、最長回撤天數
   - 預計使用資金（每筆、最多同時幾筆、平均資金使用率）
   - 預計持倉天數（平均、中位、最長；當沖寫「當天」）
   - 停損機制（規則；回測過哪些停損、結果）
   - 年化報酬、每年筆數、逐年報酬
3. **交易想法與經濟意涵**（Spec.idea／Spec.economics，2026-12-12 起必填）：交易想法＝白話的現象與做法；經濟意涵＝誰虧錢給你、為什麼沒被套利掉、什麼情況會失效
4. **交易策略框架、資料時長與資料檢核**：期間、樣本內外切法、成本、成交假設（開盤／收盤／滑價／漲跌停買不到）、資料來源、缺漏與偏差（存活者偏差、還原價錯誤等）、與實盤紀錄或重播的比對結果
5. **10 個優化點**：已測過的寫結果，沒測過的標「未測」
6. 怎麼應用在交易、回測流程、歷史案例（實際日期、股票／點數）
7. **回測沒效（不建議／小量試行）一定要寫可能原因**（2026-12-12 使用者規定）：資訊性還是流動性、停損離進場太近、成本、擁擠、逆選擇（買得到本身就是壞訊號）、只是大盤 beta、樣本外結構改變…；每個原因標明「有數據支持」或「推測」
8. 上線策略的候選一律用 `scripts/strat_score.py` 的因子分數排序；低於門檻當天不推薦，不要硬推

推播：當沖、盤中訊號、策略推播發 Telegram（不是 LINE）；進出場要前一天通知。
