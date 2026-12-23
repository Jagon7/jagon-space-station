import PageShell from "@/components/PageShell";
import ClimbDashboard from "@/components/strategy/ClimbDashboard";

export default function Page() {
  return (
    <PageShell title="量價齊揚（上線，部位放小）" subtitle="連漲連量、量 ≥ 3 倍、過一年新高的起漲股：盤中漲到 +8.5% 還沒鎖漲停就追，其他 13:15 仍符合就掛收盤集合競價買；收盤跌破 20 日線，隔天開盤賣。" badge="Price-Volume Climb">
      <ClimbDashboard />
    </PageShell>
  );
}
