import PageShell from "@/components/PageShell";
import GroupWeakDashboard from "@/components/strategy/GroupWeakDashboard";

export default function Page() {
  return (
    <PageShell title="空族群弱勢" subtitle="族群裡的強勢股漲停、把走勢相似的弱勢股一起帶上去——弱勢股隔天容易開高走低。每天收盤後列出隔天的放空候選。" badge="Group Weak Short">
      <GroupWeakDashboard />
    </PageShell>
  );
}
