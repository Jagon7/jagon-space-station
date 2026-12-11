import PageShell from "@/components/PageShell";
import ReviewHub from "@/components/strategy/ReviewHub";

// 舊網址：和「復盤檢討」同一頁，預設打開當沖每日復盤
export default function Page() {
  return (
    <PageShell title="復盤檢討" subtitle="每週策略檢討（所有上線策略）＋當沖每日復盤：打了什麼標的、績效、回撤、夏普、怎麼改善、優化點。" badge="Review">
      <ReviewHub initial="daily" />
    </PageShell>
  );
}
