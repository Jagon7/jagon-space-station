import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="當沖比暴增（當沖空）" subtitle="當沖比突然暴增的候選：09:45 前出現早盤力竭才在下一分鐘放空、收盤回補，停損昨收 +7.5%。2026-12-28 起紙上記錄。" badge="Day-trade Ratio Surge · Short">
      <PaperOne k="dt50_V1X" />
    </PageShell>
  );
}
