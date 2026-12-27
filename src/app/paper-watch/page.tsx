import PageShell from "@/components/PageShell";
import PaperWatchDashboard from "@/components/strategy/PaperWatchDashboard";

export default function Page() {
  return (
    <PageShell title="測試觀察（紙上追蹤）" subtitle="研究判定可以小量試行或建議先紙上追蹤的策略：每天照規則記錄名單、持有中和每筆結果，不推播、不下單；滿目標筆數後轉回研究檢討。" badge="Paper Trading · Watch List">
      <PaperWatchDashboard />
    </PageShell>
  );
}
