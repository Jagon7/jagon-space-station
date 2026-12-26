import PageShell from "@/components/PageShell";
import ExpoCalendar from "@/components/intel/ExpoCalendar";

export default function Page() {
  return (
    <PageShell title="概念股展會行事曆" subtitle="2027 年會帶動台股題材的國內外展會：日期、題材、概念股，每場附日期來源。" badge="Expo Calendar">
      <ExpoCalendar />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        日期以主辦單位官網為準，查不到官網的用新聞或第三方網站並標明。海外展為當地日期，台股多半隔天才反應。展會是題材時間表，不是買賣訊號，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
