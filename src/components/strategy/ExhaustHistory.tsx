"use client";

import { useStaticJson } from "@/lib/static-json";

// 散戶擁擠＋力竭反轉：策略開始以來每一筆（每週復盤 weekly-review.json 的同規則重播 weekTrades）。
// 盤中實際推播的訊號目前沒有存檔，所以這裡是重播，不是實盤成交
type T = { date: string; code: string; name?: string; ret: number | null; stopped?: boolean };
type Rep = { key: string; replay: { weekTrades?: T[] } | null; live?: { trades?: (T & { skip?: boolean })[] } };
type Data = { weeks: { from: string; to: string; reports: Rep[] }[] };

const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

export default function ExhaustHistory() {
  const { data, error } = useStaticJson<Data>("weekly-review.json");
  if (error) return <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">力竭反轉歷史明細：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const seen = new Set<string>();
  const rows: T[] = [];
  for (const w of data.weeks) {
    const r = w.reports.find((x) => x.key === "exhaust");
    for (const t of r?.replay?.weekTrades ?? []) {
      const k = `${t.date}-${t.code}`;
      if (!seen.has(k)) { seen.add(k); rows.push(t); }
    }
  }
  rows.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : a.code.localeCompare(b.code)));
  const done = rows.filter((t) => t.ret != null) as (T & { ret: number })[];
  const sum = done.reduce((s, t) => s + t.ret, 0);
  const win = done.filter((t) => t.ret > 0).length;
  const days = new Set(rows.map((t) => t.date)).size;
  const first = data.weeks.at(-1)?.from;
  return (
    <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="text-sm font-semibold text-white">力竭反轉：策略開始以來的明細與賺賠</div>
        <div className="text-[11px] text-[#8b97ab]">
          從每週復盤最早一週（{first ?? "不知道"}）起，用同一套規則重播的每一筆（每筆 1 單位、扣成本，停損昨收 +7.5%、13:25 前回補）。
          盤中實際推播的訊號和成交目前沒有存檔，所以這不是實盤成交紀錄，實際成交價可能不同。重播目前仍含高週轉（白燈），研究改成只重播散戶擁擠之前，這裡的數字會和 2026-12-20 起的實際推播不同。
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 border-t border-[#243247] px-4 py-3 sm:grid-cols-5">
        {[
          ["筆數", `${done.length} 筆（${days} 天）`],
          ["勝率", done.length ? `${Math.round((win / done.length) * 100)}%` : "—"],
          ["每筆平均", done.length ? sg(sum / done.length) : "—"],
          ["合計（每筆 1 單位）", done.length ? sg(sum, 1) : "—"],
          ["停損", `${rows.filter((t) => t.stopped).length} 筆`],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg bg-[#141c2e] px-3 py-2">
            <div className="text-[10px] text-[#8b97ab]">{k}</div>
            <div className={`font-mono text-sm ${k === "每筆平均" || k.startsWith("合計") ? tone(done.length ? (k === "每筆平均" ? sum / done.length : sum) : null) : "text-slate-100"}`}>{v}</div>
          </div>
        ))}
      </div>
      {rows.length ? (
        <div className="max-h-[420px] overflow-auto border-t border-[#243247]">
          <table className="w-full min-w-[480px] text-xs">
            <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
              {["日期", "股票", "報酬（扣成本）", "結果"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
            </tr></thead>
            <tbody>{rows.map((t) => (
              <tr key={`${t.date}-${t.code}`} className="border-b border-[#1a2436]">
                <td className="px-3 py-1.5 font-mono text-[#8b97ab]">{t.date}</td>
                <td className="px-3 py-1.5 text-slate-200">{t.name ?? t.code} <span className="font-mono text-[#8b97ab]">{t.code}</span></td>
                <td className={`px-3 py-1.5 font-mono ${tone(t.ret)}`}>{sg(t.ret)}</td>
                <td className="px-3 py-1.5 text-[#a3adbd]">{t.ret == null ? "不知道" : t.stopped ? "停損" : "13:25 前回補"}</td>
              </tr>))}</tbody>
          </table>
        </div>
      ) : <div className="border-t border-[#243247] px-4 py-3 text-xs text-[#7c8aa0]">每週復盤裡還沒有力竭反轉的交易。</div>}
    </section>
  );
}
