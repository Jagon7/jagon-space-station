import PageShell from "@/components/PageShell";
import DtTrialDashboard from "@/components/strategy/DtTrialDashboard";

export default function Page() {
  return (
    <PageShell title="股性黑K隔日放空" subtitle="一收黑就跌很深的股票（近 60 日黑K幅度比同日其他股票大 1 個標準差以上）今天收紅，隔天 09:05 放空、收盤回補；停損昨收 +7.5%，開盤已到停損價不空；Z 由大到小、扣掉隔天開盤不能做的再取 10 檔。" badge="Black-K Habit · Day-trade Short">
      <DtTrialDashboard k="blackbody" warn="2026-12-27 上線：只推播、記錄，不下單。研究判定是小量試行。主要數字看 09:05 放空版（2020-06 起）。" />
    </PageShell>
  );
}
