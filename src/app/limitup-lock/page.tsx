import PageShell from "@/components/PageShell";
import DtPreview from "@/components/strategy/DtPreview";
import LimitupLockDashboard from "@/components/strategy/LimitupLockDashboard";

export default function Page() {
  return (
    <PageShell title="漲停隔日黑K" subtitle="收盤鎖漲停、買超集中在單一分點的股票，隔天開高 2～5% 時 09:01 市價空（最晚 09:03）、收盤前補。每天收盤後列出隔天的放空候選。" badge="Limit-up Lock Short">
      <DtPreview only={["luLock"]} />
      <LimitupLockDashboard />
    </PageShell>
  );
}
