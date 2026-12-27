import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="處置股下跌（波段多）" subtitle="處置中下跌的股票，出關前 3 天做多、最後處置日收盤賣。2026-12-23 起紙上記錄。" badge="Disposition Drop · Swing Long">
      <PaperOne k="sw_disprule" />
    </PageShell>
  );
}
