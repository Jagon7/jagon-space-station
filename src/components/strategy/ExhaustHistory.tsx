"use client";

import { useStaticJson } from "@/lib/static-json";
import type { RvDoc } from "./DtReview";

// 散戶擁擠＋力竭反轉：策略開始以來每一筆。
// 2026-12-30 起讀每日復盤 dt-review.json（每晚 23:10 照現行藍燈規則重播）；之前讀每週復盤 weekly-review.json 的重播 weekTrades。
// 12-20 起只做藍燈（散戶擁擠），12-19（週六）以前產生的每週重播含白燈（高週轉），統計分開算、不混在一起。
// 盤中實際推播的訊號目前沒有存檔，所以這裡是重播，不是實盤成交
type T = { date: string; code: string; name?: string; ret: number | null; stopped?: boolean; src?: "週" | "日"; why?: string };
type Rep = { key: string; replay: { weekTrades?: T[] } | null };
type Data = { weeks: { from: string; to: string; reports: Rep[] }[] };

const BLUE_FROM = "2026-12-21";   // 只做藍燈後的第一個交易日
const DAILY_FROM = "2026-12-30";  // 每日復盤開始

const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

function stat(rows: T[]) {
  const done = rows.filter((t) => t.ret != null) as (T & { ret: number })[];
  const sum = done.reduce((s, t) => s + t.ret, 0);
  return { n: done.length, days: new Set(rows.map((t) => t.date)).size, win: done.filter((t) => t.ret > 0).length, sum, stop: rows.filter((t) => t.stopped).length };
}

function Kpis({ title, rows }: { title: string; rows: T[] }) {
  const s = stat(rows);
  const avg = s.n ? s.sum / s.n : null;
  return (
    <div className="border-t border-[#243247] px-4 py-3">
      <div className="mb-2 text-xs text-[#a3adbd]">{title}</div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {([
          ["筆數", `${s.n} 筆（${s.days} 天）`, null],
          ["勝率", s.n ? `${Math.round((s.win / s.n) * 100)}%` : "—", null],
          ["每筆平均", sg(avg), avg],
          ["合計（每筆 1 單位）", s.n ? sg(s.sum, 1) : "—", s.n ? s.sum : null],
          ["停損", `${s.stop} 筆`, null],
        ] as [string, string, number | null][]).map(([k, v, t]) => (
          <div key={k} className="rounded-lg bg-[#141c2e] px-3 py-2">
            <div className="text-[10px] text-[#8b97ab]">{k}</div>
            <div className={`font-mono text-sm ${t != null ? tone(t) : "text-slate-100"}`}>{v}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function ExhaustHistory() {
  const { data, error } = useStaticJson<Data>("weekly-review.json");
  const { data: dr } = useStaticJson<RvDoc>("dt-review.json");
  if (error) return <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">力竭反轉歷史明細：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const seen = new Set<string>();
  const rows: T[] = [];
  const dailyDays = Object.keys(dr?.days ?? {}).filter((d) => d >= DAILY_FROM).sort();
  for (const d of dailyDays) {
    for (const r of dr!.days[d].strats?.exhaust?.rows ?? []) {
      if (r.status !== "進場" && r.status !== "缺資料") continue;
      seen.add(`${d}-${r.code}`);
      rows.push({ date: d, code: r.code, name: r.name, ret: r.ret ?? null, stopped: !!r.stopped, src: "日", why: r.status === "缺資料" ? "缺 1 分 K" : undefined });
    }
  }
  for (const w of data.weeks) {
    const r = w.reports.find((x) => x.key === "exhaust");
    for (const t of r?.replay?.weekTrades ?? []) {
      if (dailyDays.includes(t.date)) continue;   // 有每日復盤的日子以每日為準
      const k = `${t.date}-${t.code}`;
      if (!seen.has(k)) { seen.add(k); rows.push({ ...t, src: "週" }); }
    }
  }
  rows.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : a.code.localeCompare(b.code)));
  const blue = rows.filter((t) => t.date >= BLUE_FROM), old = rows.filter((t) => t.date < BLUE_FROM);
  const first = data.weeks.at(-1)?.from;
  const lastWeek = data.weeks[0]?.to ?? "";
  const latest = rows[0]?.date;
  const gapFrom = lastWeek, gapTo = dailyDays[0];
  return (
    <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="text-sm font-semibold text-white">力竭反轉：策略開始以來的明細與賺賠</div>
        <div className="text-[11px] text-[#8b97ab]">
          照同一套規則重播的每一筆（每筆 1 單位、扣成本，停損昨收 +7.5%、沒停損就收盤前回補）。{DAILY_FROM.slice(5).replace("-", "/")} 起每個交易日晚上 23:10 更新（每日復盤），之前的資料來自每週六的復盤。最新到 {latest ?? "不知道"}。
          盤中實際推播的訊號和成交沒有完整存檔，所以這不是實盤成交紀錄，實際成交價可能不同。
        </div>
        {gapTo && gapFrom && gapFrom < gapTo ? <div className="mt-1 text-[11px] text-[#f59e0b]">{gapFrom.slice(5).replace("-", "/")} 之後到 {gapTo.slice(5).replace("-", "/")} 之前的交易日，每日復盤還沒開始、每週復盤還沒跑，要等下一次週六復盤才補上。</div> : null}
      </div>
      <Kpis title={`現行規則（只做藍燈・散戶擁擠，${BLUE_FROM} 起）`} rows={blue} />
      <Kpis title={`舊口徑（含白燈・高週轉，${first ?? "不知道"} 起～2026-12-19）：12-20 起不再做白燈，只供參考，數字不和上面合併`} rows={old} />
      {rows.length ? (
        <div className="max-h-[420px] overflow-auto border-t border-[#243247]">
          <table className="w-full min-w-[480px] text-xs">
            <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
              {["日期", "股票", "報酬（扣成本）", "結果", "口徑"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
            </tr></thead>
            <tbody>{rows.map((t) => (
              <tr key={`${t.date}-${t.code}`} className="border-b border-[#1a2436]">
                <td className="px-3 py-1.5 font-mono text-[#8b97ab]">{t.date}</td>
                <td className="px-3 py-1.5 text-slate-200">{t.name ?? t.code} <span className="font-mono text-[#8b97ab]">{t.code}</span></td>
                <td className={`px-3 py-1.5 font-mono ${tone(t.ret)}`}>{sg(t.ret)}</td>
                <td className="px-3 py-1.5 text-[#a3adbd]">{t.ret == null ? (t.why ?? "不知道") : t.stopped ? "停損" : "收盤前回補"}</td>
                <td className={`px-3 py-1.5 ${t.date >= BLUE_FROM ? "text-[#4f8cff]" : "text-[#8b97ab]"}`}>{t.date >= BLUE_FROM ? "藍燈" : "舊・含白燈"}{t.src === "日" ? "・每日" : "・每週"}</td>
              </tr>))}</tbody>
          </table>
        </div>
      ) : <div className="border-t border-[#243247] px-4 py-3 text-xs text-[#7c8aa0]">每週復盤裡還沒有力竭反轉的交易。</div>}
    </section>
  );
}
