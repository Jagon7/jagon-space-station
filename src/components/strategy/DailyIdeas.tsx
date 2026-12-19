"use client";

import { useState } from "react";
import Link from "next/link";
import { useStaticJson } from "@/lib/static-json";

// 每日策略想法（研究每天凌晨 3 當沖＋3 波段，八步驗證）。資料由 build_scorecard.py 從 data/research/ideas/*.json 整理進 scorecard.json。
type Idea = {
  date: string; key: string; id: string | null; name: string; kind: string; verdict: string; pass: number; checks: number; fails: string[];
  sharpe: number | null; oos: number | null; avg: number | null; win: number | null; mdd: number | null; ann: number | null;
  perYear: number | null; n: number | null; hold: string; from: string | null; to: string | null; one: string | null; doc: string;
};

const pct = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const VC: Record<string, string> = { 可用: "bg-[#16a34a]/20 text-[#4ade80]", 小量試行: "bg-[#f59e0b]/15 text-[#f59e0b]", 不建議: "bg-[#64748b]/25 text-[#94a3b8]" };

/** days：只顯示最近幾天（以最新一份報告的日期往回算）；不給就顯示最近 3 份，可展開全部。 */
export default function DailyIdeas({ days, title = "每日策略想法" }: { days?: number; title?: string }) {
  const { data, error } = useStaticJson<{ ideas?: Idea[] }>("scorecard.json");
  const [all, setAll] = useState(false);
  if (error) return <section className="rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">{title}：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const ideas = data.ideas ?? [];
  const dates = [...new Set(ideas.map((x) => x.date))].sort().reverse();
  let show = dates;
  if (days != null && dates.length) {
    const cut = new Date(new Date(dates[0]).getTime() - (days - 1) * 86400000).toISOString().slice(0, 10);
    show = dates.filter((d) => d >= cut);
  } else if (!all) show = dates.slice(0, 3);
  const scope = days != null ? ideas.filter((x) => show.includes(x.date)) : ideas;  // 標題的數字跟顯示範圍一致
  const nDays = days != null ? show.length : dates.length;
  const usable = scope.filter((x) => x.verdict !== "不建議").length;

  return (
    <section className="rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="text-sm font-semibold text-white">{title}（{nDays} 天、{scope.length} 個想法，可用或小量試行 {usable} 個）</div>
        <div className="text-[11px] text-[#8b97ab]">
          研究每天凌晨想 3 個當沖＋3 個波段，照同一套八步驗證回測（多重測試，挑出來的會偏樂觀）。只是研究，不會自動上線；要上線一律等使用者確認。
          「過幾項」是八步驗證的門檻過了幾項；當沖的回撤、年化是固定本金下的累計損益佔本金。
          12-18 起改成「先做現象掃描、再做策略」，現象掃描的結果和完整清單在 <Link href="/daily-research" className="text-[#93b4ff] hover:underline">每日研究</Link> 頁。
        </div>
      </div>
      {!show.length ? <div className="px-4 pb-3 text-xs text-[#7c8aa0]">{days != null ? `近 ${days} 天沒有每日想法報告` : "還沒有每日想法報告"}</div> : show.map((d) => {
        const rows = ideas.filter((x) => x.date === d);
        const best = rows.reduce((a, b) => (b.pass > a.pass ? b : a), rows[0]);
        return (
          <div key={d} className="border-t border-[#243247]">
            <div className="flex flex-wrap items-baseline gap-x-3 px-4 pt-2 text-xs">
              <span className="font-mono text-slate-200">{d}</span>
              <span className="text-[#8b97ab]">{rows.filter((x) => x.verdict !== "不建議").length ? `可用或試行：${rows.filter((x) => x.verdict !== "不建議").map((x) => x.key).join("、")}` : `${rows.length} 個都不建議，最接近 ${best.key}（過 ${best.pass}／${best.checks}）`}</span>
              <span className="font-mono text-[10px] text-[#7c8aa0]">{rows[0].doc}</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[980px] text-xs">
                <thead className="text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
                  {["想法", "判定", "夏普", "樣本外", "每筆／勝率", "最大回撤", "年化", "每年筆數", "持倉", "一句話結果"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                </tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.key} className="border-b border-[#1a2436] align-top">
                    <td className="px-3 py-2 text-slate-200 min-w-[200px] max-w-[260px]"><span className="font-mono text-[#8b97ab]">{r.key}</span> {r.name}<div className="text-[10px] text-[#7c8aa0]">{r.kind}・{r.from ?? "—"}～{r.to ?? "—"}・{r.n ?? "—"} 筆</div></td>
                    <td className="px-3 py-2 whitespace-nowrap"><span className={`rounded px-1.5 py-px ${VC[r.verdict] ?? "bg-[#4f8cff]/15 text-[#93b4ff]"}`}>{r.verdict}</span>
                      <div className="mt-0.5 text-[10px] text-[#7c8aa0]" title={r.fails.length ? `沒過：${r.fails.join("、")}` : undefined}>過 {r.pass}／{r.checks}</div></td>
                    <td className="px-3 py-2 font-mono text-slate-200">{r.sharpe?.toFixed(2) ?? "—"}</td>
                    <td className="px-3 py-2 font-mono">{r.oos?.toFixed(2) ?? "—"}</td>
                    <td className="px-3 py-2 font-mono whitespace-nowrap"><span className={tone(r.avg)}>{pct(r.avg)}</span>／{r.win == null ? "—" : `${r.win}%`}</td>
                    <td className="px-3 py-2 font-mono text-[#22c55e]">{r.mdd == null ? "—" : `${r.mdd.toFixed(1)}%`}</td>
                    <td className={`px-3 py-2 font-mono ${tone(r.ann)}`}>{pct(r.ann, 1)}</td>
                    <td className="px-3 py-2 font-mono">{r.perYear ?? "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.hold}</td>
                    <td className="px-3 py-2 text-[#a3adbd] min-w-[240px]">{r.one ?? "—"}{r.fails.length ? <div className="text-[10px] text-[#7c8aa0]">沒過：{r.fails.join("、")}</div> : null}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </div>
        );
      })}
      {days == null && dates.length > 3 ? (
        <button onClick={() => setAll(!all)} className="w-full border-t border-[#243247] py-2 text-xs text-[#93b4ff] hover:bg-[#141c2e]">{all ? "只看最近 3 天" : `顯示全部 ${dates.length} 天`}</button>
      ) : null}
    </section>
  );
}
