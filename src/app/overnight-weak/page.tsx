import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="隔夜強日內弱（當沖空）" subtitle="隔夜強、日內弱的股性：前一晚列名單，隔天 09:01 放空（最晚 09:03）、收盤回補，進場分數最差的三成不做，停損昨收 +7.5%。2026-12-28 起上線，舊版 09:05 照樣記錄。" badge="Overnight Strong · Intraday Weak">
      <PaperOne k="dt50_H1" />
    </PageShell>
  );
}
