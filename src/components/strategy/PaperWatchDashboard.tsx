"use client";

import { useState } from "react";
import Link from "next/link";
import { useStaticJson } from "@/lib/static-json";

// 測試觀察總頁：讀 public/data/paper_watch.json（build_dt_extra.build_paper_watch 把各策略 *_paper.json 整理成同一種表格，不重算）
type Table = { cols: string[]; rows: (string | number | boolean | null)[][] };
type Strat = {
  key: string; group: string; name: string; start?: string; firstList?: string; src: string; backtest?: string | null; note?: string; asof?: string | null;
  latest: (Table & { date?: string; label?: string; why?: string }) | null;
  lastDay?: { date: string; n: number | null; why?: string } | null;
  open: Table; trades: Table; summary: [string, string | number | null][];
  live?: boolean; href?: string; cond?: string; research?: { verdict?: string | null; doc?: string | null; weak?: string };
};
const REPO = "https://github.com/Jagon7/jagon-space-station/blob/main/";
type Data = { updatedAt: string; strategies: Strat[]; links: { name: string; href: string; note: string }[]; cancelled?: { name: string; href: string; note: string }[] };

const fmt = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : typeof v === "boolean" ? (v ? "是" : "否") : String(v));
const cls = (col: string, v: unknown) => (typeof v === "number" && /報酬|跌幅|漲跌|平均/.test(col) ? (v > 0 ? "text-[#f87171]" : v < 0 ? "text-[#4ade80]" : "") : "");

function T({ t, empty }: { t: Table; empty: string }) {
  if (!t.rows.length) return <div className="px-4 py-2 text-xs text-[#7c8aa0]">{empty}</div>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-[#8b97ab]"><tr className="border-y border-[#1a2436]">{t.cols.map((c) => <th key={c} className="px-3 py-1.5 text-left font-normal whitespace-nowrap">{c}</th>)}</tr></thead>
        <tbody>{t.rows.map((r, i) => (
          <tr key={i} className="border-b border-[#1a2436]">{r.map((v, j) => <td key={j} className={`px-3 py-1.5 whitespace-nowrap font-mono text-slate-200 ${cls(t.cols[j] ?? "", v)}`}>{fmt(v)}</td>)}</tr>))}</tbody>
      </table>
    </div>
  );
}

function Card({ s, today }: { s: Strat; today: string }) {
  const [more, setMore] = useState(false);
  const [allL, setAllL] = useState(false);
  const L = s.latest && !allL ? { ...s.latest, rows: s.latest.rows.slice(0, 10) } : s.latest;
  const started = !!s.start && s.start <= today;
  const hasRec = s.trades.rows.length > 0 || s.open.rows.length > 0;
  return (
    <section className="rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 pt-3">
        <span className="rounded bg-[#64748b]/25 px-1.5 py-px text-[11px] text-[#94a3b8]">{s.group}</span>
        <span className="text-sm font-semibold text-white">{s.name}</span>
        <span className="rounded bg-[#3b82f6]/15 px-1.5 py-px text-[11px] text-[#93b4ff]">{s.start ? `${s.start} 起記` : "開始日不知道"}{started ? "" : "（還沒開始）"}</span>
        {s.asof ? <span className="text-[11px] text-[#7c8aa0]">資料到 {s.asof}</span> : null}
      </div>
      {s.cond ? <p className="px-4 pt-1 text-xs text-slate-300">條件：{s.cond}</p> : null}
      <div className="mx-4 mt-2 rounded-lg border border-[#1a2436] bg-[#0a0f1b] px-3 py-2 text-xs">
        <div className="mb-0.5 text-[11px] text-[#7c8aa0]">回測（研究報告，不是紙上紀錄）</div>
        {s.research?.verdict ? <div className="text-slate-300">研究判定：<span className="text-[#fbbf24]">{s.research.verdict}</span>{s.research.doc ? <> ・<a href={REPO + s.research.doc} target="_blank" rel="noreferrer" className="text-[#93b4ff] hover:underline">完整報告 ↗</a></> : null}</div> : null}
        {s.backtest ? <div className="text-[#a3adbd]">{s.backtest}</div> : null}
        {s.research?.weak ? <div className="text-[#f59e0b]">弱點：{s.research.weak}</div> : null}
      </div>
      {s.firstList ? <p className="px-4 pt-1 text-xs text-[#fbbf24]">第一份名單預計 {s.firstList}</p> : null}
      <div className="px-4 pt-2 text-[11px] text-[#7c8aa0]">紙上紀錄（{s.start ? `${s.start} 起` : "開始日不知道"}，只記錄、不下單）</div>
      {s.summary.some(([, v]) => v !== null && v !== undefined) ? (
        <div className="flex flex-wrap gap-x-4 gap-y-1 px-4 pt-1 text-xs">
          {s.summary.filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => <span key={k}><span className="text-[#7c8aa0]">{k}</span> <span className="font-mono text-slate-200">{fmt(v)}</span></span>)}
        </div>) : null}
      <div className="mt-2 border-t border-[#1a2436]">
        <div className="px-4 pt-2 text-xs font-semibold text-slate-300">最新名單{s.latest?.label ? `：${s.latest.label}` : ""}</div>
        {s.latest ? (s.latest.rows.length ? <>
          {s.latest.why ? <div className="px-4 pt-1 text-[11px] text-[#8b97ab]">{s.latest.why}</div> : null}
          <T t={L!} empty="" />
          {s.latest.rows.length > 10 ? <button onClick={() => setAllL(!allL)} className="px-4 pt-1 text-xs text-[#93b4ff] hover:underline">{allL ? "只看前 10 檔" : `看全部 ${s.latest.rows.length} 檔`}</button> : null}
        </> : <div className="px-4 py-2 text-xs text-[#7c8aa0]">0 檔{s.latest.why ? `：${s.latest.why}` : ""}</div>)
          : <div className="px-4 py-2 text-xs text-[#7c8aa0]">還沒有名單{s.firstList ? `（預計 ${s.firstList}）` : s.start ? `（${s.start} 起記）` : ""}。</div>}
        {s.lastDay ? <div className="px-4 pb-1 text-[11px] text-[#7c8aa0]">{s.lastDay.date} 重播：記到 {fmt(s.lastDay.n)} 筆{s.lastDay.why ? `，${s.lastDay.why}` : ""}</div> : null}
        <div className="px-4 pt-2 text-xs font-semibold text-slate-300">持有中</div>
        <T t={s.open} empty={s.group === "當沖" ? "當沖不留倉。" : "沒有持有中的部位。"} />
        <button onClick={() => setMore(!more)} className="px-4 py-2 text-xs text-[#93b4ff] hover:underline">{more ? "收起逐筆紀錄" : `逐筆紀錄（${s.trades.rows.length} 筆）`}</button>
        {more ? <T t={s.trades} empty={hasRec ? "還沒有已出場的交易。" : "還沒有交易紀錄。"} /> : null}
      </div>
      <p className="px-4 pb-3 text-[11px] text-[#7c8aa0]">{s.note ? `${s.note}・` : ""}資料：{s.src}</p>
    </section>
  );
}

export function PaperOne({ k }: { k: string }) {
  const { data, error } = useStaticJson<Data>("paper_watch.json");
  if (error) return <div className="py-16 text-center text-sm text-[#8b97ab]">資料讀取失敗（不知道）</div>;
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">載入中…</div>;
  const s = data.strategies.find((x) => x.key === k);
  if (!s) return <div className="py-16 text-center text-sm text-[#8b97ab]">沒有這個策略的資料（不知道）</div>;
  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-[#f59e0b]/30 bg-[#f59e0b]/10 px-3 py-2 text-xs text-[#fbbf24]">紙上紀錄：照規則每天記名單和結果，不下單。成績要等滿目標筆數才有意義。<Link href="/paper-watch" className="ml-1 text-[#93b4ff] hover:underline">看全部測試觀察 →</Link></p>
      <Card s={s} today={data.updatedAt.slice(0, 10)} />
    </div>
  );
}

export default function PaperWatchDashboard() {
  const { data, error } = useStaticJson<Data>("paper_watch.json");
  if (error) return <div className="py-16 text-center text-sm text-[#8b97ab]">資料讀取失敗（不知道）</div>;
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">載入中…</div>;
  const groups = ["當沖", "隔日沖", "波段"];
  return (
    <div className="space-y-6">
      <p className="rounded-lg border border-[#f59e0b]/30 bg-[#f59e0b]/10 px-3 py-2 text-xs text-[#fbbf24]">這些都還沒上線：只紙上記錄、不推播、不下單。成績要等滿目標筆數才有意義，前幾週的數字只看執行有沒有問題。</p>
      <section className="rounded-xl border border-[#243247] bg-[#0d1220] px-4 py-3 text-xs">
        <div className="mb-1 font-semibold text-slate-300">已上線、有自己的專頁</div>
        <ul className="space-y-1">
          {data.links.map((l) => <li key={l.href}><Link href={l.href} className="text-[#93b4ff] hover:underline">{l.name}</Link> <span className="text-[#7c8aa0]">{l.note}</span></li>)}
          {data.strategies.filter((x) => x.live && x.href).map((x) => <li key={x.key}><span className="mr-1 text-[#7c8aa0]">{x.group}</span><Link href={x.href!} className="text-[#93b4ff] hover:underline">{x.name}</Link> <span className="text-[#7c8aa0]">{x.start ? `${x.start} 起記` : ""}</span></li>)}
        </ul>
        {(data.cancelled ?? []).length > 0 && (
          <>
            <div className="mb-1 mt-3 font-semibold text-slate-400">已取消</div>
            <ul className="space-y-1">
              {data.cancelled!.map((l) => <li key={l.href}><Link href={l.href} className="text-[#7c8aa0] line-through hover:underline">{l.name}</Link> <span className="text-[#7c8aa0]">{l.note}</span></li>)}
            </ul>
          </>
        )}
      </section>
      {groups.map((g) => {
        const xs = data.strategies.filter((s) => s.group === g && !s.live);
        return xs.length ? (
          <div key={g} className="space-y-3">
            <h2 className="text-sm font-semibold text-white">{g}：還在測試觀察（{xs.length} 個）</h2>
            {xs.map((s) => <Card key={s.key} s={s} today={data.updatedAt.slice(0, 10)} />)}
          </div>) : null;
      })}
      <p className="text-[11px] text-[#7c8aa0]">更新：{data.updatedAt}</p>
    </div>
  );
}
