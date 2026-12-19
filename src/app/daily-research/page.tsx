import PageShell from "@/components/PageShell";
import DailyResearch from "@/components/strategy/DailyResearch";

export default function Page() {
  return (
    <PageShell title="每日研究" subtitle="研究每天凌晨自動跑：先做現象掃描找出站得住的現象，再把有效的寫成策略跑八步驗證。依日期列出每個想法的判定和一句話結果，下面是已經掃過的現象。" badge="Daily Research">
      <DailyResearch />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        判定照研究報告原文顯示，網站沒有重算。只是研究，不會自動上線；要上線一律等使用者確認。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
