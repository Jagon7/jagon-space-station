import PageShell from "@/components/PageShell";
import TxDaytradeDashboard from "@/components/strategy/TxDaytradeDashboard";

export default function Page() {
  return (
    <PageShell title="台指期當沖" subtitle="09:15 用前 30 分鐘判斷今天做突破還是均值回歸；當天再依型態做 2:1 當沖（停損 0.4 倍平均振幅、停利 2 倍，可重複進場）；晚上做美股開盤區間突破。" badge="TX Day Trade">
      <TxDaytradeDashboard />
    </PageShell>
  );
}
