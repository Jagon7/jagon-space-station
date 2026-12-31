"use client";

import { useState } from "react";
import WeeklyReviewDashboard from "@/components/strategy/WeeklyReviewDashboard";
import MissedPicksDashboard from "@/components/strategy/MissedPicksDashboard";
import DaytradeReviewDashboard from "@/components/strategy/DaytradeReviewDashboard";

const TABS = [
  { key: "weekly", label: "每週策略檢討", sub: "所有上線策略：當週標的、績效、DD、夏普、怎麼改善、優化點（每週六產生）" },
  { key: "missed", label: "漏掉的更好標的", sub: "8 個當沖放空策略：每天同型態股票裡賺最多的是哪幾檔、我們為什麼沒打到、條件要不要改（每週六產生，只檢討、不改規則）" },
  { key: "daily", label: "當沖每日復盤", sub: "當沖推薦標的收盤後逐檔檢討、近期實績、參數調整紀錄" },
] as const;
type Tab = (typeof TABS)[number]["key"];

/** 復盤檢討：每週策略檢討＋漏掉的更好標的＋當沖每日復盤合成一頁（/weekly-review 預設每週、/daytrade-review 預設每日，舊連結照樣能開） */
export default function ReviewHub({ initial = "weekly" }: { initial?: Tab }) {
  const [tab, setTab] = useState<Tab>(initial);
  const cur = TABS.find((t) => t.key === tab)!;
  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-2">
        {TABS.map((t) => (
          <button key={t.key} onClick={() => setTab(t.key)}
            className={`rounded-lg border px-3 py-1.5 text-sm ${tab === t.key ? "border-[#4f8cff] bg-[#4f8cff]/15 text-white" : "border-[#243247] bg-[#0d1220] text-slate-400 hover:text-white"}`}>
            {t.label}
          </button>
        ))}
      </div>
      <div className="mb-5 text-[12px] text-[#8b97ab]">{cur.sub}</div>
      {tab === "weekly" ? <WeeklyReviewDashboard /> : tab === "missed" ? <MissedPicksDashboard /> : <DaytradeReviewDashboard />}
    </div>
  );
}
