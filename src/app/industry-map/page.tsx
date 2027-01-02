import PageShell from "@/components/PageShell";

// 產業鏈地圖：頁面本體 public/maps/industry.html（含轉場），資料 public/data/industry_map.json（build_industry_map.py 從 data/industry_map/map.json 複製）
export default function IndustryMapPage() {
  const base = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
  return (
    <PageShell
      title="產業鏈地圖"
      badge="Supply Chain Map"
      subtitle="各題材供應鏈的路線圖與全市場族群方塊。點公司看供應商、客戶、出貨階段和營收比重，每一項都附來源和日期。"
    >
      <div className="mb-3 rounded-lg border border-[#3b2f14] bg-[#1a1408] px-3 py-2 text-xs leading-relaxed text-[#e5c07b]">
        出貨階段和營收比重多半來自第三方整理（法說會整理、媒體報導），沒有逐一和公司原始簡報核對。標「未證實」的關係是傳聞；標「較舊，待複查」的來源超過 150 天；查不到的寫「不知道」。
      </div>
      <iframe
        src={`${base}/maps/industry.html`}
        title="產業鏈地圖"
        className="block w-full rounded-xl border border-[#243247] bg-[#0e1116]"
        style={{ height: "calc(100dvh - 140px)", minHeight: 620 }}
      />
    </PageShell>
  );
}
