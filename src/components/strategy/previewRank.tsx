"use client";

import { useMemo } from "react";
import { useStaticJson } from "@/lib/static-json";

// 各當沖頁候選表照 Telegram 推播的順序（dt_preview.json：策略內依因子分數高到低，同分照推播次序）排，並帶出分數。
// 只有預覽的進場日和候選表的進場日相同時才套用；推播沒列到的候選排在後面、分數標「—」。
type Row = { code: string; score?: number | null; belowThreshold?: boolean; scoreWhy?: string };
type Data = { next: string | null; updatedAt?: string | null; stage?: string | null; strats: { key: string; rows: Row[] }[] };
export type Rank = Map<string, { i: number; score: number | null; below: boolean; why?: string }> & { stage?: string | null; updatedAt?: string | null };

// 營運 PR 615：19:00 起先發初版（draft），當沖量到齊再發定案（final）
export function stageText(stage?: string | null, updatedAt?: string | null): string {
  const at = updatedAt ? `（${updatedAt.replace("T", " ").replace(/\+08:00$/, "")} 更新）` : "";
  if (stage === "draft") return `目前是初版${at}：還沒剔除暫停先賣後買，也還沒有高當沖比與散戶擁擠；當沖量公布後會換成定案版。`;
  if (stage === "final") return `目前是定案版${at}。`;
  return "";
}

export function usePreviewRank(strat: string, next?: string | null): Rank | null {
  const { data } = useStaticJson<Data>("dt_preview.json");
  return useMemo(() => {
    if (!data?.next || (next && data.next !== next)) return null;
    const s = data.strats.find((x) => x.key === strat);
    if (!s) return null;
    const m: Rank = new Map(s.rows.map((r, i) => [r.code, { i, score: r.score ?? null, below: !!r.belowThreshold, why: r.scoreWhy }]));
    m.stage = data.stage;
    m.updatedAt = data.updatedAt;
    return m;
  }, [data, strat, next]);
}

export function byPreview<T extends { code: string }>(rows: T[], rank: Rank | null): T[] {
  if (!rank) return rows;
  return rows.map((r, j) => ({ r, j })).sort((a, b) => (rank.get(a.r.code)?.i ?? 1e6 + a.j) - (rank.get(b.r.code)?.i ?? 1e6 + b.j)).map((x) => x.r);
}

export function ScoreCell({ code, rank }: { code: string; rank: Rank | null }) {
  const x = rank?.get(code);
  if (!x) return <td className="text-right text-[#475569]">—</td>;
  return (
    <td className={`text-right whitespace-nowrap ${x.below ? "text-[#7c8aa0]" : x.score != null && x.score > 0 ? "text-[#f59e0b]" : "text-slate-300"}`} title={x.why}>
      {x.score == null ? "不知道" : `${x.score > 0 ? "+" : ""}${x.score}`}{x.below ? "（低於門檻）" : ""}
    </td>
  );
}

export const scoreNote = (rank: Rank | null) =>
  rank ? `依推播分數高到低排（同 Telegram；滑到分數可看原因），推播沒列的排在後面。${stageText(rank.stage, rank.updatedAt)}` : "明日推播預覽還沒出來，暫時照原本順序。";
