"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Note } from "@/components/data-ui";

type Stat = { n: number; avg: number | null; win: number | null; sum: number };
type Trade = { date: string; in?: string; code?: string; name?: string; ret: number | null; stopped?: boolean; hold?: number; note?: string; skip?: boolean; basis?: string };
type Live = { unit?: string; week?: Stat; d60?: Stat; trades?: Trade[]; weekRet?: number | null; navStart?: number | null; navEnd?: number | null };
type Replay = {
  week: Stat; d60: Stat; full: Stat; weekPnl: number | null; sharpe60: number | null; sharpe250: number | null; sharpeFull: number | null;
  dd60: number | null; dd250: number | null; ddFull: number | null; stopWeek: number | null; stopFull: number | null; weekTrades: Trade[]; entryAt?: string | null; noM1Week?: number; last: string; lastTrade?: string | null;
  grid?: { param: string; value: number; sharpeFull: number | null; sharpe250: number | null }[];
};
type Report = { key: string; name: string; kind?: string; status: string; params?: Record<string, number>; stop?: string; live: Live; replay: Replay | null; improve: string[]; optimize: string[] };
type Week = { from: string; to: string; createdAt?: string; reports: Report[] };
type Data = { updatedAt: string; weeks: Week[]; alerts?: Record<string, { alert: string; live?: string | null }> };

const f2 = (x: number | null | undefined, u = "%") => (x == null ? "不知道" : `${x >= 0 ? "+" : ""}${x.toFixed(2)}${u}`);
const sh = (x: number | null | undefined) => (x == null ? "—" : x.toFixed(2));
const dd = (x: number | null | undefined) => (x == null ? "—" : `${x.toFixed(1)}%`);
const pc = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const tone = (x: number | null | undefined) => (x == null ? "text-slate-300" : x > 0 ? "text-[#ef4444]" : x < 0 ? "text-[#22c55e]" : "text-slate-300");
const badge = (s: string) =>
  s.includes("偏離") || s.includes("虧") || s.includes("失敗") ? "text-[#f59e0b] border-[#f59e0b]/40 bg-[#f59e0b]/10" : "text-[#60a5fa] border-[#60a5fa]/40 bg-[#60a5fa]/10";

function Trades({ rows, unit }: { rows: Trade[]; unit: string }) {
  if (!rows.length) return <div className="text-[12px] text-[#8b97ab]">當週沒有交易</div>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead>
          <tr className="text-[#8b97ab] text-left"><th className="py-1 pr-3 font-normal">日期</th><th className="pr-3 font-normal">標的</th><th className="pr-3 font-normal text-right">損益</th><th className="font-normal">備註</th></tr>
        </thead>
        <tbody>
          {rows.map((t, i) => (
            <tr key={i} className="border-t border-[#1c2738]">
              <td className="py-1 pr-3 font-mono text-slate-400">{t.in && t.in !== t.date ? `${md(t.in)}→${md(t.date)}` : md(t.date)}</td>
              <td className="pr-3 text-slate-200">{t.name} <span className="font-mono text-[#8b97ab]">{t.code}</span></td>
              <td className={`pr-3 text-right font-mono ${tone(t.ret)}`}>{t.ret == null ? "—" : f2(t.ret, unit)}</td>
              <td className="text-[#8b97ab]">{t.skip ? t.note : [t.stopped ? "停損" : "", t.basis === "open" ? "無 1 分 K、用開盤價" : "", t.note && !t.skip ? t.note : ""].filter(Boolean).join("・")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Card({ r, alert }: { r: Report; alert?: { alert: string; live?: string | null } }) {
  const [open, setOpen] = useState(false);
  const lv = r.live || {};
  const rp = r.replay;
  const lw = lv.week;
  const headRet = lw && lw.n ? f2(lw.sum, lv.unit) : lv.weekRet != null ? f2(lv.weekRet) : rp && rp.week.n ? `重播 ${f2(rp.week.avg)}／筆` : "沒有交易";
  const headVal = lw && lw.n ? lw.sum : lv.weekRet ?? rp?.week.avg ?? null;
  const liveTrades = (lv.trades || []).filter((t) => t.ret != null && !t.skip);
  const skipped = (lv.trades || []).filter((t) => t.skip).length;
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220]">
      <button onClick={() => setOpen(!open)} className="w-full flex flex-wrap items-center gap-2 p-4 text-left">
        {open ? <ChevronDown className="w-4 h-4 text-[#8b97ab]" /> : <ChevronRight className="w-4 h-4 text-[#8b97ab]" />}
        <span className="text-white font-semibold">{r.name}</span>
        <span className={`text-[11px] px-1.5 py-px rounded border ${badge(r.status)}`}>{r.status}</span>
        {alert && <span className="text-[11px] px-1.5 py-px rounded border border-[#f59e0b]/40 bg-[#f59e0b]/10 text-[#fbbf24]" title={alert.alert}>決定：{alert.alert.split("（")[0]}</span>}
        <span className="ml-auto flex items-center gap-4 text-[12px]">
          {lw && lw.n > 0 && <span className="text-[#8b97ab]">實盤 {lw.n} 筆・勝率 {pc(lw.win)}</span>}
          {rp && <span className="text-[#8b97ab]">近 60 天夏普 {sh(rp.sharpe60)}</span>}
          <span className={`font-mono ${tone(headVal)}`}>{headRet}</span>
        </span>
      </button>
      {open && (
        <div className="border-t border-[#243247] p-4 space-y-4">
          {alert && <div className="rounded-md border border-[#f59e0b]/40 bg-[#f59e0b]/10 px-3 py-1.5 text-xs text-[#fbbf24]">⚠ {alert.alert}{alert.live ? <span className="text-[#c9a227]">・目前：{alert.live}</span> : null}</div>}
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-[12.5px]">
            <div className="rounded-lg bg-[#0a0f1a] p-3">
              <div className="text-[#8b97ab] mb-1">當週實盤</div>
              {lw ? <div className="text-slate-200">{lw.n} 筆・每筆 {f2(lw.avg, lv.unit)}・勝率 {pc(lw.win)}<br />合計 <b className={tone(lw.sum)}>{f2(lw.sum, lv.unit)}</b></div>
                : lv.weekRet != null ? <div className="text-slate-200">淨值 <b className={tone(lv.weekRet)}>{f2(lv.weekRet)}</b></div> : <div className="text-[#8b97ab]">沒有實盤紀錄</div>}
            </div>
            <div className="rounded-lg bg-[#0a0f1a] p-3">
              <div className="text-[#8b97ab] mb-1">同規則重播（當週{rp?.entryAt ? `，${rp.entryAt} 進場` : ""}）</div>
              {rp ? <div className="text-slate-200">{rp.week.n} 筆・每筆 {f2(rp.week.avg)}・勝率 {pc(rp.week.win)}<br />停損比例 {pc(rp.stopWeek)}（全期 {pc(rp.stopFull)}）{rp.noM1Week ? <><br /><span className="text-[#f59e0b]">{rp.noM1Week} 筆沒有 1 分 K，用開盤價代替</span></> : null}</div> : <div className="text-[#8b97ab]">—</div>}
            </div>
            <div className="rounded-lg bg-[#0a0f1a] p-3">
              <div className="text-[#8b97ab] mb-1">夏普（近 60／近 250／全期）</div>
              {rp ? <div className="font-mono text-slate-200">{sh(rp.sharpe60)}／{sh(rp.sharpe250)}／{sh(rp.sharpeFull)}</div> : <div className="text-[#8b97ab]">—</div>}
            </div>
            <div className="rounded-lg bg-[#0a0f1a] p-3">
              <div className="text-[#8b97ab] mb-1">最大回撤 DD（近 60／近 250／全期）</div>
              {rp ? <div className="font-mono text-slate-200">{dd(rp.dd60)}／{dd(rp.dd250)}／{dd(rp.ddFull)}</div> : <div className="text-[#8b97ab]">—</div>}
            </div>
          </div>
          <div>
            <div className="text-[13px] text-white font-semibold mb-1.5">🔧 怎麼改善</div>
            <ul className="space-y-1">{r.improve.map((x, i) => <li key={i} className="text-[12.5px] leading-relaxed text-slate-300">・{x}</li>)}</ul>
          </div>
          <div>
            <div className="text-[13px] text-white font-semibold mb-1.5">🎯 優化點</div>
            <ul className="space-y-1">{r.optimize.map((x, i) => <li key={i} className="text-[12.5px] leading-relaxed text-slate-300">・{x}</li>)}</ul>
            {rp?.grid && rp.grid.length > 0 && (
              <div className="mt-2 text-[11.5px] text-[#8b97ab]">
                參數鄰近（全期／近 250 天夏普）：目前 {sh(rp.sharpeFull)}／{sh(rp.sharpe250)}；{rp.grid.map((g) => `${g.param}=${g.value} ${sh(g.sharpeFull)}／${sh(g.sharpe250)}`).join("、")}
              </div>
            )}
            {r.params && <div className="mt-1 text-[11.5px] text-[#8b97ab]">目前參數：{JSON.stringify(r.params)}{r.stop ? `；停損：${r.stop}` : ""}</div>}
          </div>
          {liveTrades.length > 0 && (
            <div>
              <div className="text-[13px] text-white font-semibold mb-1.5">實盤標的（推播後實際結果）</div>
              <Trades rows={liveTrades} unit={lv.unit || "%"} />
              {skipped > 0 && <div className="mt-1 text-[11px] text-[#7c8aa0]">另有 {skipped} 檔有推播但沒觸發進場（不列）</div>}
            </div>
          )}
          {rp && (
            <div>
              <div className="text-[13px] text-white font-semibold mb-1.5">同規則重播的當週交易</div>
              <Trades rows={rp.weekTrades} unit="%" />
              <div className="mt-1 text-[11px] text-[#7c8aa0]">重播資料到 {rp.last}{rp.lastTrade ? `，最後一筆交易 ${rp.lastTrade}` : ""}{r.key.startsWith("tx") ? "；台指期的報酬、DD 都以保證金計" : ""}</div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function WeeklyReviewDashboard() {
  const { data, error } = useStaticJson<Data>("weekly-review.json");
  const [wi, setWi] = useState(0);
  if (error) return <Empty>資料讀取失敗</Empty>;
  if (!data) return <Empty>載入中…</Empty>;
  if (!data.weeks.length) return <Empty>還沒有每週檢討（每週六 13:43 產生）</Empty>;
  const w = data.weeks[Math.min(wi, data.weeks.length - 1)];
  const warn = w.reports.filter((r) => r.status !== "正常" && r.status !== "試行").length;
  return (
    <div>
      <Note>每個策略點開看：當週打了什麼標的、績效、最大回撤、夏普、怎麼改善、優化點。同樣的內容每週六也會推 Telegram。</Note>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <span className="text-[12px] text-[#8b97ab]">週次</span>
        <select value={wi} onChange={(e) => setWi(Number(e.target.value))} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-1.5 text-sm text-white">
          {data.weeks.map((x, i) => <option key={x.to} value={i}>{x.from}～{x.to}</option>)}
        </select>
        <span className="text-[12px] text-[#8b97ab]">{w.reports.length} 個策略・需要注意 {warn} 個</span>
      </div>
      <div className="space-y-2">{w.reports.map((r) => <Card key={r.key} r={r} alert={data.alerts?.[r.key]} />)}</div>
    </div>
  );
}
