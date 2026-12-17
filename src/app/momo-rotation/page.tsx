import PageShell from "@/components/PageShell";
import MomoRotationDashboard from "@/components/strategy/MomoRotationDashboard";

export default function Page() {
  return (
    <PageShell title="動能輪動" subtitle="創新高、20 日漲幅最強的 5 檔等權持有，20 天到期或週二掉出前 20 名就換；大盤在季線下不買新股。紙上組合試行中。" badge="Momentum Rotation">
      <MomoRotationDashboard />
    </PageShell>
  );
}
