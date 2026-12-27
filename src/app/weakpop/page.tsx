import PageShell from "@/components/PageShell";
import DtTrialDashboard from "@/components/strategy/DtTrialDashboard";

export default function Page() {
  return (
    <PageShell title="弱勢股急漲隔日放空（已取消）" subtitle="過去 20 天跑輸大家的弱勢股，今天漲得比同日其他股票多 1 個標準差以上；隔天開盤在 −3%～+7% 之間才 09:05 放空、收盤回補；停損昨收 +7.5%，最多 10 檔。" badge="Weak-stock Pop · Day-trade Short">
      <DtTrialDashboard k="weakpop" warn="2026-12-27 使用者取消：不再推播、不列入策略總表和當沖選單，這頁只留研究數字和已有的紀錄。回測判定「不建議（只記錄）」：09:05 版夏普 0.98、每筆 +0.12%，每筆多付 0.2% 滑價就變虧損；2022～2024 連三年沒賺錢。" />
    </PageShell>
  );
}
