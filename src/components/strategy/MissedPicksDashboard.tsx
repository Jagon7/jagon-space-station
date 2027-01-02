"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Note } from "@/components/data-ui";

// 漏掉的更好標的（scripts/weekly_missed.py，每週六）：同型態股票照同一套做法算損益，逐檔列出沒打到的原因
type Item = { code: string; name: string; ret: number | null; gap?: number | null; go: boolean; status?: string; hard?: string; timed?: { ret?: number; at?: string; why?: string } };
type Day = { date: string; pool: number; can: number; nGo: number; poolAvg: number | null; goAvg: number | null; top: Item[]; go: Item[]; miss: number; hardN: number };
type Filter = { filter: string; n: number; avg: number | null; week: { n: number; up: number; avg: number | null }; verified?: [string, string] | null };
type Strat = { key: string; name: string; poolDef: string; entry: string | null; histDays: number; sum: { week: string; why: string; act: string[] }; days: Day[]; filters: Filter[] };
type Data = { updatedAt: string; weeks: { from: string; to: string; createdAt?: string; strats: Strat[] }[] };

const f2 = (x: number | null | undefined) => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(2)}%`);
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const tone = (x: number | null | undefined) => (x == null ? "text-slate-300" : x > 0 ? "text-[#ef4444]" : x < 0 ? "text-[#22c55e]" : "text-slate-300");

function Row({ x }: { x: Item }) {
  return (
    <li className="border-t border-[#1c2738] py-1.5 text-[12.5px] leading-relaxed">
      <div className="flex items-baseline gap-2">
        <span className="text-slate-200">{x.name} <span className="font-mono text-[#8b97ab]">{x.code}</span></span>
        <span className={`ml-auto font-mono ${tone(x.ret)}`}>{f2(x.ret)}</span>
      </div>
      <div className="text-[#8b97ab]">
        {x.status}
        {x.timed?.ret != null && <>・照規則時間 {x.timed.at} 進場 <span className={`font-mono ${tone(x.timed.ret)}`}>{f2(x.timed.ret)}</span></>}
      </div>
    </li>
  );
}

function Card({ s }: { s: Strat }) {
  const [open, setOpen] = useState(false);
  const missed = s.days.flatMap((d) => d.top.filter((x) => !x.go && (x.ret ?? 0) > 0).map((x) => ({ d: d.date, x }))).sort((a, b) => (b.x.ret ?? 0) - (a.x.ret ?? 0));
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-white font-semibold">{s.name}</h3>
        <span className="text-[12px] text-[#8b97ab]">同型態＝{s.poolDef}</span>
      </div>
      <p className="mt-2 text-[13px] leading-relaxed text-slate-200">{s.sum.week}</p>
      <p className="mt-1 text-[12.5px] leading-relaxed text-slate-300">{s.sum.why}</p>
      {missed.length > 0 && (
        <div className="mt-3">
          <div className="text-[13px] text-white font-semibold">沒打到、賺最多的 3 檔</div>
          <ul className="mt-1">{missed.slice(0, 3).map(({ d, x }) => <Row key={d + x.code} x={{ ...x, name: `${md(d)} ${x.name}`, status: `沒打到：${x.status ?? ""}` }} />)}</ul>
        </div>
      )}
      <div className="mt-3">
        <div className="text-[13px] text-white font-semibold">要不要改</div>
        {s.sum.act.length ? <ul className="mt-1 space-y-1">{s.sum.act.map((a, i) => <li key={i} className="text-[12.5px] leading-relaxed text-slate-300">・{a}</li>)}</ul>
          : <p className="mt-1 text-[12.5px] text-slate-300">這週漏掉的都同時不符合兩個以上條件，沒有哪一條值得單獨檢討。</p>}
      </div>
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="mt-3 flex items-center gap-1 text-[12.5px] text-[#60a5fa] hover:text-white">
        {open ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}逐日名單和每個條件
      </button>
      {open && (
        <div className="mt-3 space-y-4 border-t border-[#243247] pt-3">
          <div className="grid gap-3 lg:grid-cols-2">
            {s.days.map((d) => (
              <div key={d.date} className="rounded-lg bg-[#0a0f1a] p-3 min-w-0">
                <div className="text-[13px] text-white font-semibold">{md(d.date)}</div>
                <div className="text-[12px] text-[#8b97ab]">
                  同型態 {d.pool} 檔，能放空 {d.can} 檔，全部空平均 <span className={`font-mono ${tone(d.poolAvg)}`}>{f2(d.poolAvg)}</span>
                  {d.miss > 0 && <span className="text-[#f59e0b]">・{d.miss} 檔缺資料，沒辦法判斷</span>}
                </div>
                <div className="mt-2 text-[12px] text-[#8b97ab]">賺最多的 3 檔</div>
                <ul>{d.top.map((x) => <Row key={x.code} x={x} />)}</ul>
                <div className="mt-2 text-[12px] text-[#8b97ab]">{s.entry ? "照規則的名單" : "照規則的候選"} {d.nGo} 檔{d.goAvg != null && <>，用開盤價比平均 <span className={`font-mono ${tone(d.goAvg)}`}>{f2(d.goAvg)}</span></>}</div>
                <ul>{d.go.map((x) => <Row key={x.code} x={x} />)}</ul>
              </div>
            ))}
          </div>
          <div>
            <div className="text-[13px] text-white font-semibold">只被這一條擋掉的股票，後來怎麼樣</div>
            <ul className="mt-1">
              {s.filters.map((x) => (
                <li key={x.filter} className="border-t border-[#1c2738] py-1.5 text-[12.5px] leading-relaxed text-slate-300">
                  <span className="text-slate-200">{x.filter}</span>：這週 {x.week.n} 檔{x.week.n > 0 && <>（{x.week.up} 檔賺）平均 {f2(x.week.avg)}</>}，近 {s.histDays} 天 {x.n} 檔平均 {f2(x.avg)}
                  {x.verified && <div className="text-[#8b97ab]">{x.verified[0]}：{x.verified[1]}</div>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

export default function MissedPicksDashboard() {
  const { data, error } = useStaticJson<Data>("weekly-missed.json");
  const [wi, setWi] = useState(0);
  if (error) return <Empty>資料讀取失敗</Empty>;
  if (!data) return <Empty>載入中…</Empty>;
  if (!data.weeks.length) return <Empty>還沒有資料（每週六產生）</Empty>;
  const w = data.weeks[Math.min(wi, data.weeks.length - 1)];
  return (
    <div>
      <Note>損益都用同一把尺：開盤放空、漲到昨收 +7.5% 停損、收盤回補，扣掉成本和滑價 0.33%。賺最多的股票要收盤後才知道，同一個條件也擋掉很多輸家，所以要不要改看的是「被它擋掉的全部股票」的平均，並用 2020 年起的歷史驗證。</Note>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <label htmlFor="missed-week" className="text-[12px] text-[#8b97ab]">週次</label>
        <select id="missed-week" value={wi} onChange={(e) => setWi(Number(e.target.value))} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-1.5 text-sm text-white">
          {data.weeks.map((x, i) => <option key={x.to} value={i}>{x.from}～{x.to}</option>)}
        </select>
      </div>
      <div className="space-y-3">{w.strats.map((s) => <Card key={s.key} s={s} />)}</div>
    </div>
  );
}
