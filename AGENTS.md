<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

# 聊天室分工（2026-12-13 起，使用者規定；2026-12-15 補齊）

這個 repo 由三個聊天室分工。開工前先確認自己是哪一個，**只改自己負責的檔案**。要動別的聊天室的檔案，先在回報裡寫「交給〇〇：…」，讓使用者決定或交給負責的聊天室。

| 聊天室（標題） | 負責 | 主要檔案 |
|---|---|---|
| **營運** | 推播、排程、資料抓取與檢核、每週復盤、ETF 換股預估、上線策略的參數、推播會讀的資料產生程式 | `scripts/notify.py`、`scripts/*_live.py`、`scripts/fetch_*.py`、`scripts/freshness.py`、`scripts/weekly_review.py`、`scripts/daytrade_lab.py`、`scripts/rebalance/`、`scripts/*rebalance*.py`、`config/`、`.github/workflows/`（`deploy-pages.yml`、`research.yml` 除外）、`workers/scheduler/`，以及下一節歸營運的檔案 |
| **網站／Dashboard** | 頁面、只給網站顯示的資料轉換、建置與部署 | `src/`、`public/`、`scripts/build_views.py`、`scripts/build_scorecard.py`、`next.config.ts`、`package.json`、`package-lock.json`、`tsconfig.json`、`eslint.config.mjs`、`postcss.config.mjs`、`components.json`、`README.md`、`.github/workflows/deploy-pages.yml`，以及下一節歸網站的檔案 |
| **策略研究與回測** | 新策略研究、舊策略重測、評分模型、策略 SOP | `scripts/bt/`、`scripts/research_*.py`、`scripts/strat_score.py`、`scripts/strat_metrics.py`、`scripts/build_strategy_sop.py`、`scripts/build_strategy_doc.py`、`docs/BACKTEST_SOP.md`、`docs/STRATEGY_SOP.md`、`docs/research/`、`docs/strategies.md`、`docs/tx-strategy.md`、`data/research/`、`.github/workflows/research.yml` |

- 2026-12-15 起，營運由新開的「營運」聊天室負責。原本的「自動化日更 Dashboard 遷移」聊天室不再接這個 repo 的工作，不要再傳訊息給它。
- 聊天室之間傳話用 `send_message`，用上表的標題找對方。

## 表上沒寫到的檔案（2026-12-15 補齊）

規則：**推播或資料檢核會用到 → 營運；只給網站顯示 → 網站；研究、回測 → 研究**。新增的檔案照這個規則；分不清楚就問使用者。

- `build_views.py` 呼叫的資料產生程式（`scripts/build_*.py`）：
  - 營運（推播會讀它的輸出，或 `notify.py` 直接 import 它）：`build_85g`、`build_active_dd`、`build_chips`、`build_dual_momentum`、`build_exdiv`、`build_exhaust`、`build_fund`、`build_group_weak`、`build_home`、`build_intel`、`build_margin`、`build_market`、`build_risk`、`build_settlement`、`build_signals`、`build_strategy`、`build_theme_ignite`、`build_turnover`、`build_us_events`、`build_us_heat`。
  - 網站（只給網站顯示）：`build_bottom`、`build_daytrade_review`、`build_etf_views`、`build_fund_radar`、`build_margin_flow`、`build_tx_daytrade`、`build_weekly_review`，加上本來就是網站的 `build_scorecard`。
  - 網站要營運的程式多產生欄位或改格式，寫「交給營運：…」。
- `scripts/` 其他沒列到的程式和設定，都是排程會跑或推播會用的 → 營運。名稱像研究、但每天在排程裡跑的也算營運，例如 `backtest_85g.py`、`backtest_exdiv.py`、`tx_factor_scan.py`、`tx_regime_review.py`。
- `data/`：資料檔歸「寫出它的程式」的負責聊天室。
  - 每天抓的資料、推播狀態（`data/notify/`）、上線策略的候選與紀錄（`data/strategy/`）、ETF 換股（`data/rebalance/`）→ 營運。
  - `data/research/` 和 `docs/research/` 是研究的。例外：`data/research/weekly/`、`docs/research/weekly/` 是每週復盤（`weekly_review.py`）寫的 → 營運。
- 共用檔：`AGENTS.md`、`CLAUDE.md` 要使用者同意才改；`.gitignore` 誰都可以改，改了在回報寫明。

## 交接一律透過 `main`

- 開工前先同步 `main`；改完 commit → PR → squash merge，別的聊天室拉 `main` 就看得到。
- 研究改了策略狀態（上線、試行、暫停、下架）或參數：
  1. 研究聊天室更新 `docs/research/<id>.md`、`data/research/registry.json`。
  2. 更新 `scripts/build_strategy_sop.py` 的 `STRATS`，重跑它產生 `docs/STRATEGY_SOP.md`。
  3. 推播程式要改的部分寫「交給營運：…」。
- 網站要顯示新資料：產生資料的聊天室負責資料檔（JSON／Excel），網站只負責顯示。
- 營運發現以下情況，寫「交給研究：…」：
  - 策略連續偏離回測；
  - 資料問題會影響回測結果。

# 共同規則（三個聊天室都要遵守）

## 回答方式

- 一律用**繁體中文**。結論先講，細節在後。
- 數據拿不到就寫「不知道」，不要猜、不要亂套數字；想不到就說想不到。使用者要的是實戰可用的東西，誠實最重要。
- 講原因時，每個原因都標「有數據支持」或「推測」。
- 下面這些事要使用者決定，先問，不要自己做：
  - 暫停或上線策略
  - 改參數
  - 刪東西
  - 對外發布

## 安全（不可違反）

- 任何 secret／token 都不能貼進聊天、commit、PR、排程任務的提示文字。
- **網站網址保密**：不寫進任何檔案、PR、聊天；log 裡要遮蔽。
- 使用者的 email 是私人資料。
- **Shioaji 只准在永豐模擬環境下單（`scripts/autotrade_sim.py`，`simulation=True`），正式環境絕不下單、只看報價**（2026-12-25 使用者同意）。log 裡的身分證字號要遮蔽：`sed -E 's/[A-Z][12][0-9]{8}/[已遮蔽]/g'`。
- 爬資料的限制：
  - 不爬付費牆內容。
  - 不要自動爬 TradingView。
  - 不用使用者 Notion 頁面上的 FTSE 帳密。
- 不繞過驗證碼或網站的安全阻擋。例：
  - 公開資訊觀測站
  - alphamemo 的 Vercel Security Checkpoint
- 沙盒裡抓不到的資料：
  - 證交所 MI_MARGN 從沙盒被擋：**不要想辦法繞**，用 GitHub Actions 或既有資料。
  - Yahoo 在沙盒回 429：證交所／櫃買／Yahoo 的資料都在 GitHub Actions 抓。

## 運算與 Git

- 同時最多跑 1～2 個重的 Python，曾經因為記憶體不足被中止。
- 指令用絕對路徑。
- 開工前先把工作分支重設到最新 `origin/main`。
- `git add` 只加相關檔案，不要 `git add -A`。
- 流程（使用者已同意）：
  1. commit
  2. 開 PR
  3. 等 `mergeable_state` 變 `clean`
  4. squash merge
- GitHub 只能用 `gh api` REST，GraphQL 不通，`gh pr` 之類的指令會失敗。
- PR 連結寫成 `[Jagon7/jagon-space-station#N](https://github.com/Jagon7/jagon-space-station/pull/N)`。

# 營運聊天室規則

## 推播

- 一律發 **Telegram**，不是 LINE。範圍：當沖、盤中訊號、策略推播、資料檢核。
- **進場前一天通知、出場前一天也通知**；盤中訊號要即時發。
- 每則策略推播的內容：
  - 必含：代號、名稱、做多／做空、進場時間＋限價、出場時間＋限價、停損價。
  - 條列式，動作放最前面（「做多／做空 N 口」）。
  - 每個策略都附「✅ 進場條件」。
  - 訊號晚到要標「⏰ 補發…不要追」。
- **當沖空單停損一律昨收 +7.5%。**
- 候選排序與門檻：
  - 候選用 `scripts/strat_score.py` 的因子分數排序，低於門檻當天不推，不要硬推。
  - 負分只是排比較後面，不是不能做。
- 事件（法說會、除權息等）要涵蓋完整，不能漏。曾經漏掉 6213 法說，使用者要求以後不要再出錯。
- 某個策略當天沒有標的，也要在推播寫「0 檔」和原因，不要整段不見（2026-12-14：漲停隔日黑K 連兩天 0 檔沒顯示，使用者以為不推了）。

## 參數

- 使用者固定、**不自動調**的參數：

  | 策略 | 固定參數 |
  |---|---|
  | gWeak | 跳空 0～3% |
  | 85g | 前 30 名、跳空 0～3% |
  | dtFade | 跳空 0～3% |
  | luLock | 主鎖 0.6、跳空 2～5% |
  | 早盤力竭 | 09:45 |

- 其他參數由 `scripts/daytrade_lab.py tune` 每週用近 120 天自動調。
- 參數改動建議都要使用者確認才上。

## 資料檢核

- 由 `freshness.yml` 執行：資料落後或數值錯誤 → 自動重跑 → 再檢查一次。
- 結果發 Telegram：修好了發「恢復正常」，還有問題也要發。

## 每週復盤

- 每週六 13:43 跑 `weekly-review.yml`（`scripts/weekly_review.py`）：
  - 用當週實盤。
  - 用同一套規則重播當週。
  - 提出參數優化建議。
  - 結果放到網站「復盤檢討」頁，並發 Telegram。
- 連續 2 週偏離回測：照規則要暫停推播、重做研究，但**要使用者確認才停**。
- 偏離＝近 60 天每筆比全期低 2 個標準誤以上。族群點火以「進場月份」為一個樣本算標準誤，因為同一個月進場的交易會一起漲跌（2026-12-14 使用者同意）。
- 85g 照舊推播、不暫停（2026-12-27 使用者決定）：12/19 復盤亮「連續 2 週偏離」（近 60 天每筆 −0.28% vs 全期 +0.31%），12/26 降為「近 60 天虧」。之後再亮偏離，照樣整理數字問使用者，不自己停。

## ETF 換股預估

- 資料截止日照指數編製規則。
- 計算日之後，只用到計算日為止的資料。
- 調整結束一個月後，才開始用最新資料做下一次預估。
- **全用公開資料，沒有任何 xlsx 檔**（2026-12-15 使用者規定）：不讀使用者的試算表、範本或授權資料（TEJ、FTSE、IBES），也不產生 xlsx；金融股（28xx）EPS 用各季財報的原始公告數、不用追溯重編數（2026-12-16 使用者決定：00919 12 月定審官方結果與原始公告數一致）；其他股票用追溯重編後的單季數。
- 半年配算有配息。

## 回報格式

依序：

1. 結論
2. 原因（標「有數據支持」或「推測」）
3. 修法
4. 驗證
5. 未完成

# 網站／Dashboard 聊天室規則

- Next.js 16 靜態輸出到 `out/`，不支援 middleware 或伺服器端執行。寫程式前先讀 `node_modules/next/dist/docs/`（見最上面）。
- `npm run build` 的順序：
  1. prebuild 跑 `scripts/build_views.py`，產生 `public/data/`。
  2. 再跑 `next build`。
- 部署由 `deploy-pages.yml` 負責：有 Cloudflare secrets 就部署到 Cloudflare Pages，沒有就部署到 GitHub Pages。
- 網址保密（見「安全」）。
- 改完要截圖檢查三種畫面：
  - 桌機
  - 手機（寬 390）
  - 深色模式
- 三種畫面都不能水平溢出，console 要 0 錯誤。
- 合併後確認部署 workflow 成功。
- 頁面上的策略名稱要和實際篩選條件一致，例如「熱門股」和「大型股」不能混用。
- 數字照資料呈現；拿不到就標「不知道」或留空並註明，不要放假資料。
- 回報格式，依序：
  1. 改了什麼
  2. 截圖
  3. 資料來源／更新時間
  4. 部署狀態
  5. 未完成

# 策略研究與回測回報規則（使用者規定，所有策略、包含舊策略重新回報時都適用）

**流程一律照 `docs/BACKTEST_SOP.md`**，用 `scripts/bt/` 框架：

1. 寫 Spec：先寫死假設與樣本內外切點。
2. 跑 `run()`。
3. 跑 `bt.run_pipeline` 的八步驗證。
4. 用 `bt.report` 產生 `docs/research/<id>.md`，並登記到 `data/research/registry.json`。

- 新研究從 `scripts/research_template.py` 複製。
- 成本一律用 `bt/costs.py`，上線門檻一律用 `bt/validate.py` 的 GATE，不要各自寫數字。
- 現有所有策略的操作方式、分數門檻、最新兩週復盤，看 `docs/STRATEGY_SOP.md`。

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
3. **交易想法與經濟意涵**（Spec.idea／Spec.economics，2026-12-12 起必填）：
   - 交易想法：白話的現象與做法。
   - 經濟意涵：誰虧錢給你、為什麼沒被套利掉、什麼情況會失效。
   - **進場因子與看它的原因（2026-12-28 使用者規定）**：條列每個進場條件「看什麼、門檻 → 為什麼看 → 實測」，白話、寫實際數值；沒有數據支持的標「推測」，沒拆開測的寫「沒拆測」。每日策略發想、額外發想和研究都要附，回報訊息裡也要有。做法見 `docs/BACKTEST_SOP.md` 第 0.6 節；現有策略的整理在 `docs/ENTRY_FACTORS.md`，規則有改要一起更新。
4. **交易策略框架、資料時長與資料檢核**：
   - 期間、樣本內外切法、成本。
   - 成交假設：開盤／收盤、滑價、漲跌停買不到。
   - 資料來源。
   - 缺漏與偏差：存活者偏差、還原價錯誤等。
   - 與實盤紀錄或重播的比對結果。
5. **10 個優化點**：已測過的寫結果，沒測過的標「未測」
   - **視覺化（2026-12-20 使用者規定）**：附權益曲線（對加權指數或 0050 含息）、回撤圖、逐年報酬圖，以及持股明細（每筆進出場、報酬）和目前持股；`bt.report` 自動產生，細節見 `docs/BACKTEST_SOP.md` 第 6 節。
6. 怎麼應用在交易、回測流程、歷史案例（實際日期、股票／點數）
   - **破壞與重建＋十輪交易實務攻防（2026-12-20 使用者規定）**：所有策略發想和回測都先立概念、至少 3 輪攻破與重建找出核心；再做十輪實務攻防（滑價、流動性與容量、漲跌停、資料延遲、成本、跳空停損、集中度、存活者偏差、市場狀態、執行紀律），十輪答辯連同 SOP 一起附在回報裡；題目與格式見 `docs/BACKTEST_SOP.md` 第 6.5 節。
   - **十題專屬攻防（2026-12-25 使用者規定）**：上面十輪每個策略都一樣，所以每個策略另外再加 10 題只針對它的反問，質疑機制、條件、假設（例：為什麼是漲多的跌、不是漲少的補漲？條件會不會太寬？為什麼不等反轉再進場？），用資料回答，寫「質疑 → 實測 → 結論」；做法見 `docs/BACKTEST_SOP.md` 第 6.5 節 C。
7. **回測沒效（不建議／小量試行）一定要寫可能原因**（2026-12-12 使用者規定）。每個原因標明「有數據支持」或「推測」。可能原因例如：
   - 資訊性還是流動性
   - 停損離進場太近
   - 成本
   - 擁擠
   - 逆選擇（買得到本身就是壞訊號）
   - 只是大盤 beta
   - 樣本外結構改變
8. 上線策略的候選一律用 `scripts/strat_score.py` 的因子分數排序；低於門檻當天不推薦，不要硬推

其他研究規則（使用者規定）：

- 策略想法的目標：提升勝率、過濾雜訊、減少虧損、擴大獲利。
- 盤中策略的回測一定要算決策延遲，也就是從訊號出現到實際能下單的時間；上線後推播要即時。
- 策略名稱要和實際篩選條件一致，例如「熱門股」和「大型股」不能混用。
- 所有回測都附歷史案例，寫實際日期、股票／點數。
- 參數建議要使用者確認才上線。
- 想不到就說想不到。不要為了交差亂回測或亂用數據。
- 重測、改參數、改族群或改判定後，**一定要同步網頁「策略總表」**：`research_scorecard.py` 參數跟上線一致 → Actions 跑 `research.yml`（args=`research_scorecard.py`）更新 `data/research/scorecard.json` → 跑 `build_strategy_doc.py`、`build_strategy_sop.py`；回報要寫總表更新了沒（2026-12-15 使用者規定，步驟見 `docs/BACKTEST_SOP.md` 第 9 節）。

推播：當沖、盤中訊號、策略推播發 Telegram（不是 LINE）；進出場要前一天通知。
