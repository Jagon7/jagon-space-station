import PageShell from "@/components/PageShell";
import LivePositions from "@/components/autotrade/LivePositions";

export default function Page() {
  return (
    <PageShell title="自動下單即時部位" subtitle="當沖自動下單（股性黑K、空族群弱勢、散戶擁擠力竭）的進場標的、均價、張數、未實現與已實現損益；開著頁面每 3 秒更新。這一頁要密碼。" badge="Auto-trade · Live Positions">
      <LivePositions />
    </PageShell>
  );
}
