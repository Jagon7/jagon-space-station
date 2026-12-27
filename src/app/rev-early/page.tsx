import PageShell from "@/components/PageShell";
import { PaperOne } from "@/components/strategy/PaperWatchDashboard";

// 顯示名稱、條件在 scripts/site_names.py（改名只改那裡＋這裡的標題＋Navbar）
export default function Page() {
  return (
    <PageShell title="營收搶跑（波段多）" subtitle="營收公布前先漲＋好營收＋不貴：截止日隔天收盤買，抱 20 個交易日。2026-12-28 起紙上記錄，第一份名單預計 2027-01-12。" badge="Revenue Front-run · Swing Long">
      <PaperOne k="sx_early_rev" />
    </PageShell>
  );
}
