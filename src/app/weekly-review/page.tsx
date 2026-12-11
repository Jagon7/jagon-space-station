import PageShell from "@/components/PageShell";
import WeeklyReviewDashboard from "@/components/strategy/WeeklyReviewDashboard";

export default function Page() {
  return (
    <PageShell title="復盤檢討" subtitle="每週六自動產生：上線中的每個策略這一週打了什麼標的、績效、回撤、夏普、怎麼改善、優化點。" badge="Weekly Review">
      <WeeklyReviewDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        實盤＝推播後的實際結果（當沖、台指期紀錄、雙動能淨值）；重播＝用同一套規則重算（含沒推播、波段策略）。參數建議不會自動換，要使用者確認。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
