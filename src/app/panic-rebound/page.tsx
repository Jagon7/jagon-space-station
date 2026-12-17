import PageShell from "@/components/PageShell";
import DtPreview from "@/components/strategy/DtPreview";
import EuphoriaSection from "@/components/strategy/EuphoriaSection";
import PanicReboundDashboard from "@/components/strategy/PanicReboundDashboard";

export default function Page() {
  return (
    <PageShell title="恐慌開盤／連跌開低搶反彈" subtitle="開盤前用試撮判斷：大盤恐慌開低、或連跌 3 天的股票再開低時，09:00 前掛限價買、收盤前賣。反彈幾乎都在開盤第 1 分鐘，晚了就不追。" badge="Panic Open Rebound">
      <DtPreview only={["mcpre"]} title="連跌開低明日名單（跟推播同一順序）" />
      <PanicReboundDashboard />
      <div className="mt-8"><EuphoriaSection /></div>
    </PageShell>
  );
}
