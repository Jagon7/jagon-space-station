// 準時排程：GitHub Actions 的 schedule 常延後數小時甚至不跑，改由 Cloudflare Cron Trigger 每 5 分鐘醒來一次，
// 到了下表的時間（台灣時間）就呼叫 GitHub API 觸發對應 workflow（workflow_dispatch 會立即執行）。
// 原本 workflow 裡的 cron 留著當備援；各推播都有「已發送」紀錄，不會重複發。
const REPO = "Jagon7/jagon-space-station";
const WD = [1, 2, 3, 4, 5];          // 週一到週五
const TUE_SAT = [2, 3, 4, 5, 6];     // 美股收盤後的隔天早上
const ALL = [0, 1, 2, 3, 4, 5, 6];

// [台灣時間 HH:MM（5 分鐘的倍數）, 星期, workflow 檔名, inputs]
const PLAN = [
  // 美股收盤（冬令 05:00、夏令 04:00）後連抓幾次：使用者要 07:30 前網站看得到前晚美股（2026-12-22）；GitHub 排隊曾 42 分鐘，最後一次正規觸發留 06:30
  ["04:15", TUE_SAT, "fetch-intel.yml"],
  ["05:15", TUE_SAT, "fetch-intel.yml"],
  ["05:45", TUE_SAT, "fetch-intel.yml"],
  ["06:15", TUE_SAT, "fetch-intel.yml"],
  ["06:30", TUE_SAT, "fetch-intel.yml"],
  ["07:10", TUE_SAT, "fetch-intel.yml"],
  ["07:40", WD, "bottom-watch.yml", { mode: "morning" }],   // 抄底訊號 A（美股收盤後就確定）
  ["07:55", WD, "morning.yml"],          // 盤前快報，程式等到 08:00 才發
  ["08:00", ALL, "ideas-notify.yml", { daily: "true" }],  // 🔬 每日研究結果（凌晨 02:17 研究排程的產出；沒產出也發原因）
  ["08:05", TUE_SAT, "fetch-etf.yml"],
  ["08:45", TUE_SAT, "active-cost.yml"],   // 晚公布的投信持股早上補到後，再重算一次建倉成本
  ["08:15", WD, "autotrade-sim.yml", { check: "false" }],   // 永豐模擬環境自動下單（2026-12-28 GitHub 08:17 排程沒觸發，改由這裡準時觸發）；休市日程式自己結束
  ["08:45", WD, "autotrade-guard.yml"],   // 模擬單備援：主程式不在了就接手停損和回補（2026-12-30 使用者：收盤前一定出場）
  ["11:00", WD, "autotrade-guard.yml"],   // 前一個還在跑就排隊；已經掛掉就換這個
  ["13:15", WD, "autotrade-guard.yml"],
  ["08:25", WD, "g85-morning.yml"],      // 85g 當沖標的，等到 08:30 才發
  ["08:35", TUE_SAT, "fetch-intel.yml"],
  ["08:40", WD, "flow-live.yml"],
  ["08:40", WD, "tx-regime.yml"],
  ["09:05", WD, "flow-watch.yml"],       // 盤中監控看門狗：flow-live 沒在跑就發 Telegram（只通知、不重啟；休市日程式自己跳過）
  ["10:30", WD, "flow-watch.yml"],
  ["12:00", WD, "flow-watch.yml"],
  ["13:10", WD, "flow-watch.yml"],        // 台指期盤中訊號 08:45 起即時推；型態等到 09:15 判斷後推 Telegram        // 即時資金流，跑到 13:35
  ["10:10", [6], "fetch.yml", { weekly: "true" }],  // 週六：補週五、月營收／季報、回測
  ["13:45", [6], "weekly-review.yml"],   // 週六：每週策略復盤（GitHub 13:43 排程 2026-12-19 沒觸發，改由這裡準時觸發）
  ["11:20", ALL, "fetch-intel.yml"],
  ["11:30", [6], "margin-backfill.yml"],  // 週六：補融資成本（推估融資維持率）
  ["11:35", TUE_SAT, "fetch-etf.yml"],
  ["13:20", WD, "bottom-watch.yml", { mode: "preclose" }],  // 抄底訊號 B 盤中預告（收盤前可進場）
  ["13:40", WD, "bottom-watch.yml", { mode: "close" }],     // 抄底訊號 B 收盤確認
  ["14:20", ALL, "fetch-intel.yml"],
  ["14:30", ALL, "orderflow-ticks.yml"],   // 訂單流：補當天逐筆＋用每天的永豐流量繼續回補（週末也跑）
  ["15:05", WD, "research.yml", { job: "intraday" }],   // 研究用個股 1 分 K＋加權／櫃買分鐘量：用當天剩下的永豐流量續抓（抓完清單就自動跳過）
  ["00:20", [6, 0], "research.yml", { job: "intraday" }],  // 週六、週日凌晨（流量 00:00 重置）
  ["15:45", WD, "fetch.yml"],            // 收盤行情
  ["16:00", [3, 6], "gooaye.yml"],       // 股癌新的一集（週三、週六下午上架）
  ["17:20", ALL, "fetch-intel.yml"],
  ["17:30", [3, 6], "gooaye.yml"],
  ["17:40", ALL, "tx-night.yml"],        // 台指期夜盤：存期交所逐筆（30 天後就刪了）＋永豐回補；隔天晚上有美國重大事件就推 LINE
  ["18:15", WD, "fetch.yml"],            // 三大法人、期貨
  ["19:40", WD, "etf-evening.yml"],      // ETF 持股變化，等到 20:00 才發
  ["19:45", WD, "broker-evening.yml"],   // 重點分點大額進出，等到 20:00 才發
  ["20:25", WD, "broker-evening.yml"],   // 分點資料晚出來時的備援
  ["20:20", ALL, "fetch-intel.yml"],
  ["19:00", ALL, "dt-evening.yml"],      // 當沖清單前一晚預覽（明天是交易日才發，含週日晚上）：19:00 初版（還沒剔除暫停先賣後買）
  ["19:30", WD, "dt-evening.yml"],       // 19:30～22:00 每 30 分鐘：探當沖量（記公布時間）、補漲停隔日黑K、到了就發定案
  ["20:00", WD, "dt-evening.yml"],
  ["20:30", WD, "dt-evening.yml"],
  ["21:00", ALL, "dt-evening.yml"],
  ["21:30", WD, "dt-evening.yml"],
  ["22:00", WD, "dt-evening.yml"],
  ["22:20", ALL, "dt-evening.yml"],      // 備援：當沖資料晚到
  ["21:10", WD, "grouprb-paper.yml"],     // 類股反彈紙上追蹤（只記錄，2026-12-24 起）
  ["21:20", WD, "ovndip-paper.yml"],      // 鎖漲停打開低接隔日沖紙上追蹤（只記錄，2026-12-28 起；缺的 5 個交易日內自動補）
  ["23:10", WD, "dt50-paper.yml"],        // 兩個當沖策略（H1+、R2+）紙上追蹤（只記錄，2026-12-28 起；在暫停先賣後買名單更新、台指夜盤判斷之後）
  ["23:30", WD, "qmep-paper.yml"],       // 改良版 EP 跳空紙上追蹤（只記錄，2026-12-28 起；缺的 5 個交易日內自動補）
  ["19:05", WD, "momo-rotation.yml", { early: "true" }],   // 早版：量價齊揚＋創新高動能（收盤行情到齊才跑；20:50 不重發）
  ["20:50", WD, "momo-rotation.yml"],    // 動能輪動（試行）：週二週檢查＋到期／補股才推 Telegram
  ["22:25", WD, "momo-rotation.yml"],    // 備援：收盤資料晚到
  ["19:55", [0], "week-events.yml"],     // 週日：本週／下週重點大事
  ["20:40", ALL, "orderflow-ticks.yml"],   // 備援：14:30 沒跑成或流量還有剩
  ["21:00", [3, 6], "gooaye.yml"],
  ["21:20", WD, "fetch-etf.yml"],
  ["21:35", WD, "fetch.yml"],            // 融資融券（資料到齊後自動發每日戰報）
  ["21:40", WD, "settlement.yml"],       // 結算策略：期交所＋自營＋當天當沖＋折溢價 → 部署（晚上 10 點前要是當天的）
  ["21:45", WD, "tx-night-live.yml"],    // 台指期夜盤：美股開盤後 20 分鐘區間突破，等到 21:50（冬令 22:50）判斷後推 Telegram（2026-12-13 區間 30→20 分鐘，提早 5 分鐘啟動）
  ["21:50", WD, "freshness.yml", { only: "結算", quiet: "true" }],  // 網站結算表不是當天（含當沖）→ 再跑一次結算更新
  ["22:00", WD, "active-cost.yml"],      // 主動式 ETF 建倉成本（停損監控）
  ["22:05", WD, "freshness.yml", { only: "結算" }],  // 還不是當天 → 再跑一次＋LINE 通知
  ["22:30", ALL, "gooaye.yml"],          // 特別集
  ["23:10", ALL, "freshness.yml"],       // 資料新鮮度檢查：有落後就發 LINE
  ["23:20", ALL, "fetch-intel.yml"],
  ["23:40", WD, "fetch.yml"],
  ["23:50", WD, "fetch-etf.yml"],
];

async function dispatch(env, file, inputs) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${file}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.DISPATCH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "jss-scheduler",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main", ...(inputs ? { inputs } : {}) }),
  });
  console.log(file, r.status, r.status === 204 ? "" : await r.text());
}

export default {
  async scheduled(event, env, ctx) {
    const t = new Date(event.scheduledTime + 8 * 3600 * 1000);  // 台灣時間
    const hm = `${String(t.getUTCHours()).padStart(2, "0")}:${String(Math.floor(t.getUTCMinutes() / 5) * 5).padStart(2, "0")}`;
    const day = t.getUTCDay();
    const due = PLAN.filter(([at, days]) => at === hm && days.includes(day));
    ctx.waitUntil(Promise.all(due.map(([, , file, inputs]) => dispatch(env, file, inputs))));
  },
};
