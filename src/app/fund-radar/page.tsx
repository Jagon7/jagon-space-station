import PageShell from "@/components/PageShell";
import FundRadar from "@/components/intel/FundRadar";

export default function Page() {
  return (
    <PageShell title="公告雷達" subtitle="月營收、自結、法說會整併在同一頁：每一筆都判讀好或差，並列出依據（年增、月增、加速、創新高、法說樂觀程度與上次比較）。" badge="Fundamental Radar">
      <FundRadar />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：公開資訊觀測站月營收、自結損益、法人說明會；鉅亨網法說會報導與 AI 摘要。法說判讀是關鍵字計分，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
