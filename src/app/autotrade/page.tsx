import PageShell from "@/components/PageShell";
import LivePositions from "@/components/autotrade/LivePositions";

export default function Page() {
  return (
    <PageShell title="自動下單部位與每日結果" subtitle="當沖自動下單（漲停隔日黑K、隔夜強日內弱、85g 開高走低、股性黑K、早盤力竭反轉、空族群弱勢）的進場標的、均價、張數、未實現與已實現損益，以及每天收盤後的明細表和進出場圖。這一頁要密碼。" badge="Auto-trade · Live Positions">
      <LivePositions />
    </PageShell>
  );
}
