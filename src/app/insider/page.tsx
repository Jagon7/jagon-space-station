import { Suspense } from "react";
import PageShell from "@/components/PageShell";
import InsiderDashboard from "@/components/insider/InsiderDashboard";

export default function InsiderPage() {
  return (
    <PageShell
      title="公司事件"
      subtitle="內部人持股異動與公司宣告庫藏股：董監事、經理人、大股東在什麼價位買賣，公司何時買回自家股票，全部疊在同一條股價時間序列上。"
      badge="Corporate Events"
    >
      <Suspense fallback={<div className="py-16 text-center text-sm text-[#8b97ab] font-mono">載入中…</div>}>
        <InsiderDashboard />
      </Suspense>
      <p className="mt-10 text-[11px] leading-relaxed text-[#7c8aa0]">
        資料來源：公開資訊觀測站「內部人持股異動事後申報表」、「董事、監察人、經理人及百分之十以上大股東股權異動彙總表」與「上市（櫃）公司買回自己公司股份彙總統計表」；股價為 Yahoo Finance 日收盤價。
        金額為股數乘以當月平均收盤價的估算值，並非實際成交金額。本頁資訊僅供參考，不構成任何投資建議。
      </p>
    </PageShell>
  );
}
