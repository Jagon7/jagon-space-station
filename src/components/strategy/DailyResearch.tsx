"use client";

import { useState } from "react";
import { useStaticJson } from "@/lib/static-json";

// 研究 scripts/research_ideas_index.py → data/research/ideas/index.json（建置時複製成 public/data/ideas_index.json）
type Item = { kind: string; idea: string; verdict: string; summary: string; doc: string };
type Data = { updatedAt: string | null; days: { date: string; items: Item[] }[]; phenomena: { event: string; title: string; doc: string }[] };

const REPO = "https://github.com/Jagon7/jagon-space-station/blob/main/";
// 判定字串原樣顯示；含「可用／小量試行／有現象」（不限開頭，例：「sw 不建議；dt 小量試行」）就用顯眼顏色
const isOk = (v: string) => /可用/.test(v) && !/不可用/.test(v);
const isTrial = (v: string) => /小量試行/.test(v);
const isPhen = (v: string) => /(?<!沒)有現象/.test(v);
const vcls = (v: string) =>
  isOk(v) ? "bg-[#16a34a]/20 text-[#4ade80] ring-1 ring-[#4ade80]/40"
    : isTrial(v) ? "bg-[#f59e0b]/15 text-[#fbbf24] ring-1 ring-[#fbbf24]/40"
      : isPhen(v) ? "bg-[#4f8cff]/15 text-[#93b4ff] ring-1 ring-[#93b4ff]/40"
        : "bg-[#64748b]/25 text-[#94a3b8]";
const hot = (v: string) => isOk(v) || isTrial(v) || isPhen(v);

type PItem = Item & { track?: boolean; live?: string };
type Project = { date: string; title: string; doc: string; concl: string; status?: string; items: PItem[] };

// 專題研究（大規模發想）：public/data/research_projects.json（build_views.build_research_projects 照抄研究報告）
function Projects() {
  const { data } = useStaticJson<{ projects: Project[] }>("research_projects.json");
  if (!data?.projects?.length) return null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h2 className="text-sm font-semibold text-white">專題研究：大規模策略發想</h2>
        <span className="rounded bg-[#f59e0b]/15 px-2 py-0.5 text-[11px] text-[#f59e0b]">都還沒上線、沒有推播、沒有下單</span>
      </div>
      {data.projects.map((p) => (
        <section key={p.doc} className="rounded-xl border border-[#243247] bg-[#0d1220]">
          <div className="flex flex-wrap items-baseline gap-x-3 px-4 pt-3 pb-1">
            <span className="font-mono text-sm font-semibold text-white">{p.date}</span>
            <span className="text-sm text-slate-200">{p.title}</span>
            {p.status && <span className={`rounded px-2 py-0.5 text-[11px] ${p.status !== "沒有追蹤" ? "bg-[#3b82f6]/15 text-[#93b4ff]" : "bg-[#64748b]/15 text-[#a3adbd]"}`}>{p.status}</span>}
            <a href={REPO + p.doc} target="_blank" rel="noreferrer" className="ml-auto text-xs text-[#93b4ff] hover:underline">完整報告 ↗</a>
          </div>
          {p.concl && <p className="px-4 pb-2 text-xs leading-relaxed text-[#a3adbd]">{p.concl}</p>}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-xs">
              <thead className="text-[#8b97ab]"><tr className="border-y border-[#1a2436]">
                {["類型", "想法", "判定", "關鍵數值"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
              </tr></thead>
              <tbody>{p.items.map((x, i) => (
                <tr key={i} className={`border-b border-[#1a2436] align-top ${hot(x.verdict) ? "bg-[#141c2e]" : ""}`}>
                  <td className="px-3 py-2 whitespace-nowrap text-[#8b97ab]">{x.kind}</td>
                  <td className="px-3 py-2 text-slate-200 min-w-[180px] max-w-[260px]"><a href={REPO + x.doc} target="_blank" rel="noreferrer" className="hover:underline">{x.idea}</a></td>
                  <td className="px-3 py-2 min-w-[110px]"><span className={`inline-block rounded px-1.5 py-px ${vcls(x.verdict)}`}>{x.verdict}</span>{x.live ? <a href={x.live} className="mt-1 block w-fit whitespace-nowrap rounded bg-[#16a34a]/20 px-1.5 py-px text-[#4ade80] hover:underline">上線・紙上紀錄 →</a> : x.track && <span className="mt-1 block w-fit whitespace-nowrap rounded bg-[#3b82f6]/15 px-1.5 py-px text-[#93b4ff]">紙上追蹤（12-28 起）</span>}</td>
                  <td className="px-3 py-2 text-[#a3adbd] min-w-[300px]">{x.summary || "—"}</td>
                </tr>))}</tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

export default function DailyResearch() {
  const { data, error } = useStaticJson<Data>("ideas_index.json");
  const [all, setAll] = useState(false);
  if (error) return <div className="py-16 text-center text-sm text-[#8b97ab]">資料讀取失敗（不知道）</div>;
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">載入中…</div>;
  const items = data.days.flatMap((d) => d.items);
  const nHot = items.filter((x) => hot(x.verdict)).length;
  const days = all ? data.days : data.days.slice(0, 7);
  return (
    <div className="space-y-6">
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["研究天數", `${data.days.length} 天`],
          ["想法／現象", `${items.length} 個`],
          ["可用、試行或有現象", `${nHot} 個`],
          ["已掃過的現象", `${data.phenomena.length} 個`],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
            <div className="text-[11px] text-[#7c8aa0]">{k}</div>
            <div className="font-mono text-sm text-slate-200">{v}</div>
          </div>
        ))}
      </section>
      <p className="text-[11px] text-[#8b97ab]">更新：{data.updatedAt ?? "不知道"}。判定括號裡是八步驗證過幾項／沒過幾項，或掃描找到幾格現象。</p>

      <h2 className="text-sm font-semibold text-white">每日研究（每天凌晨自動跑，最新在最上面）</h2>
      {!data.days.length ? <section className="rounded-xl border border-[#243247] bg-[#0d1220] p-6 text-center text-sm text-[#8b97ab]">還沒有每日研究紀錄。</section> : days.map((d) => (
        <section key={d.date} className="rounded-xl border border-[#243247] bg-[#0d1220]">
          <div className="flex flex-wrap items-baseline gap-x-3 px-4 pt-3 pb-2">
            <span className="font-mono text-sm font-semibold text-white">{d.date}</span>
            <span className="text-xs text-[#8b97ab]">{d.items.length} 個・{d.items.some((x) => hot(x.verdict)) ? `值得注意 ${d.items.filter((x) => hot(x.verdict)).length} 個` : "都不建議"}</span>
            {d.items[0]?.doc ? <a href={REPO + d.items[0].doc} target="_blank" rel="noreferrer" className="ml-auto text-xs text-[#93b4ff] hover:underline">當天報告 ↗</a> : null}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-xs">
              <thead className="text-[#8b97ab]"><tr className="border-y border-[#1a2436]">
                {["類型", "想法", "判定", "一句話結果"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
              </tr></thead>
              <tbody>{d.items.map((x, i) => (
                <tr key={i} className={`border-b border-[#1a2436] align-top ${hot(x.verdict) ? "bg-[#141c2e]" : ""}`}>
                  <td className="px-3 py-2 whitespace-nowrap text-[#8b97ab]">{x.kind}</td>
                  <td className="px-3 py-2 text-slate-200 min-w-[200px] max-w-[300px]"><a href={REPO + x.doc} target="_blank" rel="noreferrer" className="hover:underline">{x.idea}</a></td>
                  <td className="px-3 py-2"><span className={`inline-block rounded px-1.5 py-px ${vcls(x.verdict)}`}>{x.verdict}</span></td>
                  <td className="px-3 py-2 text-[#a3adbd] min-w-[260px]">{x.summary || "—"}</td>
                </tr>))}</tbody>
            </table>
          </div>
        </section>
      ))}
      {data.days.length > 7 ? (
        <button onClick={() => setAll(!all)} className="w-full rounded-xl border border-[#243247] py-2 text-xs text-[#93b4ff] hover:bg-[#141c2e]">{all ? "只看最近 7 天" : `顯示全部 ${data.days.length} 天`}</button>
      ) : null}

      <Projects />

      <section className="rounded-xl border border-[#243247] bg-[#0d1220]">
        <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">已掃過的現象（{data.phenomena.length} 個）</div>
        {data.phenomena.length ? (
          <ul className="divide-y divide-[#1a2436] border-t border-[#243247] text-xs">
            {data.phenomena.map((p) => (
              <li key={p.event} className="flex flex-wrap items-baseline gap-x-3 px-4 py-2">
                <span className="font-mono text-[#8b97ab]">{p.event}</span>
                <a href={REPO + p.doc} target="_blank" rel="noreferrer" className="text-slate-200 hover:underline">{p.title.replace(/^現象掃描：/, "")}</a>
              </li>))}
          </ul>
        ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">還沒有掃過的現象。</div>}
      </section>
    </div>
  );
}
