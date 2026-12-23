import PageShell from "@/components/PageShell";
import BrokerPriceDashboard from "@/components/broker-price/BrokerPriceDashboard";

export default function Page() {
  return (
    <PageShell title="分點分價明細（上傳 CSV）" subtitle="上傳某檔股票當天的券商買賣日報表 CSV，列出每個分點的買賣超、均價，點分點看它在各價位買賣多少張。" badge="Broker × Price">
      <BrokerPriceDashboard />
    </PageShell>
  );
}
