import PageShell from "@/components/PageShell";
import ThemeIgniteDashboard from "@/components/strategy/ThemeIgniteDashboard";

export default function Page() {
  return (
    <PageShell title="族群點火" subtitle="捕捉下一個題材的起漲點：族群（每檔只歸一個主要業務）相對全市場的強弱第一次創一年新高，搭配量能與廣度判斷強弱；每天收盤後更新，有點火時跟當沖明日預覽一起推播；隔天收盤買 60 日漲幅前 3 名，第 121 天開盤賣。" badge="Theme Ignition">
      <ThemeIgniteDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：證交所、櫃買中心每日收盤行情、Yahoo Finance 還原日線；產業分類為本站逐檔整理的主要業務。回測有存活者偏差（只含現在還掛牌的股票），僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
