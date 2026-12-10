import Redirect from "@/components/Redirect";

// 庫藏股併入「公司事件」頁（/insider 的庫藏股分頁）
export default function Page() {
  return <Redirect to="/insider/?tab=buyback" />;
}
