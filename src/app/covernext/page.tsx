import PageShell from "@/components/PageShell";
import CovernextDashboard from "@/components/strategy/CovernextDashboard";

export default function Page() {
  return (
    <PageShell title="融券最後回補日隔天放空" subtitle="除息、股東會、現金增資之前，融券都有最後回補日。期限一過，被迫回補的買盤消失，隔天 09:00 開盤用個股期放空、收盤後回補；停損是股票碰到昨收 +7.5%；成交大的優先，最多 10 檔。" badge="Short-cover Deadline · Day-trade Short">
      <CovernextDashboard />
    </PageShell>
  );
}
