import PageShell from "@/components/PageShell";
import ScorecardDashboard from "@/components/strategy/ScorecardDashboard";

export default function Page() {
  return (
    <PageShell title="策略總表" subtitle="所有策略用同一套口徑回測：結論、夏普、每筆平均、最大回撤、資金、持倉、停損、回測檢核、優化點實測、實盤紀錄；可下載 Excel 持續追蹤。" badge="Strategy Scorecard">
      <ScorecardDashboard />
    </PageShell>
  );
}
