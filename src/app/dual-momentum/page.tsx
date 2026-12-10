import PageShell from "@/components/PageShell";
import DualMomentumDashboard from "@/components/strategy/DualMomentumDashboard";

export default function Page() {
  return (
    <PageShell title="雙動能" subtitle="Antonacci《雙動能投資》搬到台股＋波動控制：股票買個股動能前 10 檔，股票比例依波動每週調整（目標 25%），空出的錢依資產雙動能（0050／美股 00646／國庫券的 12 個月報酬）放 00646、00679B 或現金。每天收盤更新訊號、推薦標的與紙上投組，Telegram 推播。" badge="Dual Momentum">
      <DualMomentumDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：證交所／櫃買中心每日行情、Yahoo Finance 還原日線（0050、00646、00679B、個股）、美國 13 週國庫券殖利率（^IRX）。回測有存活者偏差，紙上試行不會下單，僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
