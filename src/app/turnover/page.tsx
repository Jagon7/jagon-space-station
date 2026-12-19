import PageShell from "@/components/PageShell";
import DtPreview from "@/components/strategy/DtPreview";
import ExhaustSection from "@/components/strategy/ExhaustSection";
import ExhaustHistory from "@/components/strategy/ExhaustHistory";
import TurnoverDashboard from "@/components/strategy/TurnoverDashboard";

export default function Page() {
  return (
    <PageShell title="散戶擁擠力竭反轉" subtitle="週轉率高、當沖比高（散戶擁擠）的股票，隔天早盤拉高後力竭轉弱就放空；下面附全市場週轉率排行、高當沖比開高走低名單與「週轉率越高、隔天越容易開高走低」的歷史回測。" badge="Crowd Exhaustion">
      <DtPreview only={["exhaust", "dtFade"]} />
      <ExhaustSection />
      <ExhaustHistory />
      <TurnoverDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：證交所／櫃買中心每日行情、現股當沖成交量、上市櫃公司基本資料（已發行普通股數）、處置股公告；永豐 1 分 K（回測）。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
