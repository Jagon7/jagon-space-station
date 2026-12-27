import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="鎖漲停打開低接（隔日沖）" subtitle="鎖過漲停、打開後低接，隔天開盤出場；隔夜溢價開關打開才做。2026-12-28 起紙上記錄。" badge="Limit-up Unlock Dip · Overnight">
      <PaperOne k="sw_ovndip" />
    </PageShell>
  );
}
