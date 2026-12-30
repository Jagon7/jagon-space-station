"use client";

import { useStaticJson } from "@/lib/static-json";

// 2026-12-30：網站資料某一步建置失敗時（scripts/build_guard.py → public/data/build_status.json），其他頁照常更新，
// 失敗那一步的頁面顯示的是上一版資料；在每頁最上方標出來，不把錯藏起來。
type Status = { updatedAt: string; errors: { step: string; label: string; error: string; at: string; lastOk?: string | null }[] };

const t = (s?: string | null) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))} ${s.slice(11, 16)}` : "不知道");

export default function BuildStatusBanner() {
  const { data } = useStaticJson<Status>("build_status.json");
  if (!data?.errors?.length) return null;
  return (
    <div className="border-b border-[#f59e0b]/40 bg-[#f59e0b]/10 px-4 py-2 text-xs leading-relaxed text-[#fbbf24]">
      ⚠ {t(data.updatedAt)} 這次網站更新有 {data.errors.length} 項資料失敗，相關頁面顯示的是上一版資料（其他頁已正常更新）：
      {data.errors.map((e, i) => (
        <span key={e.step}>{i ? "、" : " "}<b>{e.label}</b>（資料停在 {t(e.lastOk)}）</span>
      ))}
    </div>
  );
}
