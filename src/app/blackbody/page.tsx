import PageShell from "@/components/PageShell";
import DtTrialDashboard from "@/components/strategy/DtTrialDashboard";

export default function Page() {
  return (
    <PageShell title="股性黑K隔日放空" subtitle="收黑時跌得特別深的股票，今天收紅K，隔天 09:05 放空、收盤回補。照偏黑分數由高到低排，扣掉隔天開盤不能做的，取前 10 檔；停損昨收 +7.5%，開盤已到停損價不空。" badge="Black-K Habit · Day-trade Short">
      <DtTrialDashboard k="blackbody" warn="2026-12-30 進場起改用偏黑分數排名單（原本照黑K幅度排），舊排法繼續記錄當對照。只推播、記錄，不下正式單；永豐模擬單用同一份名單。研究判定是小量試行。" />
    </PageShell>
  );
}
