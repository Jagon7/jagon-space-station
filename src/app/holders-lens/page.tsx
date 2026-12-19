import PageShell from "@/components/PageShell";
import LensDashboard from "@/components/chips/LensDashboard";

export default function Page() {
  return (
    <PageShell
      title="籌碼透視鏡"
      subtitle="集保股權分散表每週變化：大戶週增／週減榜、大戶換手（續買・回頭車・下車・續賣）、大戶買組隔週成績單、個股籌碼特寫。"
      badge="Holders Lens"
    >
      <LensDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：臺灣集中保管結算所集保戶股權分散表（每週）、證交所／櫃買中心日收盤價。每週集保資料抓到後 Telegram 推播一次。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
