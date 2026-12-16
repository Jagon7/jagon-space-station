import PageShell from "@/components/PageShell";
import ReviewHub from "@/components/strategy/ReviewHub";
import DailyIdeas from "@/components/strategy/DailyIdeas";

export default function Page() {
  return (
    <PageShell title="復盤檢討" subtitle="每週策略檢討（所有上線策略）＋當沖每日復盤：打了什麼標的、績效、回撤、夏普、怎麼改善、優化點。" badge="Review">
      <ReviewHub initial="weekly" />
      <div className="mt-8"><DailyIdeas days={7} title="近 7 天每日策略想法" /></div>
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        實盤＝推播後的實際結果；重播＝用同一套規則重算（含沒推播、波段策略）。參數建議不會自動換，要使用者確認。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
