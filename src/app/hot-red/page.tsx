import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="人氣王收紅（當沖空）" subtitle="成交值全市場前 10、漲 ≥ 3%、收紅K、沒收漲停、週轉率 ≥ 10%：隔天 09:05 放空、收盤回補，停損昨收 +7.5%。2026-12-28 起紙上記錄。" badge="Popular Red Candle · Day-trade Short">
      <PaperOne k="dt50_HOT" />
    </PageShell>
  );
}
