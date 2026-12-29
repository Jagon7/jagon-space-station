import PageShell from "@/components/PageShell";
import DtPreview from "@/components/strategy/DtPreview";
import EuphoriaSection from "@/components/strategy/EuphoriaSection";

export default function Page() {
  return (
    <PageShell title="明日當沖名單" subtitle="所有當沖策略的明日候選，順序跟每晚 Telegram 推播一樣：策略照策略總表的回測夏普高→低排，策略內照因子分數排，附分數與預期報酬。" badge="Day-trade Preview">
      <DtPreview title="明日當沖名單（推播順序）" />
      <EuphoriaSection />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">本頁資訊僅供參考，不構成任何投資建議。</p>
    </PageShell>
  );
}
