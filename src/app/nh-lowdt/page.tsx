import PageShell from "@/components/PageShell";
import NhLowdtDashboard from "@/components/strategy/NhLowdtDashboard";

export default function Page() {
  return (
    <PageShell title="大型低當沖比新高（小量試行）" subtitle="20 日均成交 ≥ 10 億、當沖比 < 20% 的股票創 60 日新高，隔天開盤買、抱滿 20 個交易日，第 21 天 09:00 開盤賣（2026-12-23 起，原本第 20 天收盤賣）；停損進場價 −12%，到第 20 天收盤都有效。" badge="New High · Low Day-trade">
      <NhLowdtDashboard />
    </PageShell>
  );
}
