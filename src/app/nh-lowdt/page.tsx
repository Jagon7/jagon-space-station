import PageShell from "@/components/PageShell";
import NhLowdtDashboard from "@/components/strategy/NhLowdtDashboard";

export default function Page() {
  return (
    <PageShell title="大型低當沖比新高（小量試行）" subtitle="20 日均成交 ≥ 10 億、當沖比 < 20% 的股票創 60 日新高，隔天開盤買、抱 20 個交易日；停損進場價 −12%。" badge="New High · Low Day-trade">
      <NhLowdtDashboard />
    </PageShell>
  );
}
