import PageShell from "@/components/PageShell";
import BriefDashboard from "@/components/intel/BriefDashboard";

export default function Page() {
  return (
    <PageShell title="每日重要資訊" subtitle="國際大廠合作案、資本支出上修下修、各國政府政策、財測展望、券商目標價調整，每天自動整理。" badge="Daily Brief">
      <BriefDashboard />
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：Google 新聞（經濟日報、工商時報、鉅亨網、MoneyDJ、中央社等媒體標題）、鉅亨網新聞列表；目標價取自「券商報告」頁同一份資料。
        分類依標題關鍵字自動判斷，可能有誤判或漏網；內容以原文為準，僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
