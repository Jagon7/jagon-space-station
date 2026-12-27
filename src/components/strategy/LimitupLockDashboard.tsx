"use client";

import { useStaticJson } from "@/lib/static-json";
import { byPreview, ScoreCell, scoreNote, usePreviewRank } from "./previewRank";

type Cand = { code: string; name: string; close: number; valueYi: number; limitNext: number; stop: number; openLo: number; openHi: number;
  main: string; top1: number; foreign: boolean; weak: boolean; top3: [string, number][]; nMajor: number; turn: number;
  score: number; scoreWhy: string; squeeze: boolean };
type Locked = { code: string; name: string; close: number; valueYi: number; main: string; top1: number; foreign: boolean };
type Stats = { from: string; to: string; sharpe: number; mdd: number; mddDays: number; perYearPct: number; n: number; avg: number; win: number;
  stopRate: number; perDay: number; yearly: Record<string, number> };
type Data = { asof: string; next: string; updatedAt: string; ready: boolean; params: { top1: number; gapMin: number; gapMax: number };
  nLocked: number; missing: string[]; cand: Cand[]; locked: Locked[]; stats: Stats | null;
  backtest: { n: number; net: number; win: number; perDay: number; years: string; note: string } | null };

const md = (d?: string) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const pct = (v: number | null | undefined, n = 1) => (v == null ? "不知道" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);

export default function LimitupLockDashboard() {
  const { data, error } = useStaticJson<Data>("limitup_lock.json");
  const rank = usePreviewRank("luLock", data?.next);
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const p = data.params;
  const s = data.stats;
  const notCand = data.locked.filter((l) => !data.cand.some((c) => c.code === l.code));
  return (
    <div>
      <section className="mb-6 rounded-xl border border-[#f05252]/40 bg-[#0d1220] p-4">
        <div className="mb-1 text-sm font-semibold text-white">{md(data.next)} 放空候選（{md(data.asof)} 收盤，{data.cand.length} 檔）</div>
        <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">
          看開盤：開在昨收 +{p.gapMin}%～+{p.gapMax}%（下表「開盤區間」）才空，<b className="text-white">09:01 市價放空、最晚 09:03</b>（2026-12-28 起，原本 09:05；不掛開盤單；放空前已碰到停損價就不做），開太低、開太高都不做；漲到停損價就回補，沒停損 13:25 前回補。
          {!data.ready && <span className="text-[#d4a72c]"> 今天的分點資料還沒齊，名單可能不完整。</span>}
          {data.missing?.length > 0 && <span className="text-[#d4a72c]"> 缺分點資料：{data.missing.join("、")}。</span>}
        </p>
        {data.cand.length ? (
          <div className="overflow-x-auto">
            <p className="mb-1 text-[11px] text-[#7c8aa0]">{scoreNote(rank)}</p>
            <table className="w-full text-xs [&_td]:px-2 [&_th]:px-2 [&_td]:whitespace-nowrap [&_th]:whitespace-nowrap [&_td:first-child]:pl-0 [&_th:first-child]:pl-0">
              <thead className="text-[#7c8aa0]">
                <tr className="border-b border-[#243247]">
                  <th className="py-1.5 text-left font-normal">股票</th>
                  <th className="text-right font-normal">分數</th>
                  <th className="text-right font-normal">昨收</th>
                  <th className="text-right font-normal whitespace-nowrap">開盤區間（才空）</th>
                  <th className="text-right font-normal">停損</th>
                  <th className="text-right font-normal whitespace-nowrap">主鎖佔比</th>
                  <th className="text-left font-normal pl-3">主鎖分點</th>
                  <th className="text-right font-normal whitespace-nowrap">集中度分</th>
                  <th className="text-right font-normal whitespace-nowrap">成交（億）</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                {byPreview(data.cand, rank).map((c) => (
                  <tr key={c.code} className="border-b border-[#1a2336] align-top">
                    <td className="py-1.5 font-sans whitespace-nowrap"><span className="text-slate-200">{c.name}</span><span className="ml-1.5 text-[#8b97ab]">{c.code}</span></td>
                    <ScoreCell code={c.code} rank={rank} />
                    <td className="text-right text-slate-300">{c.close}</td>
                    <td className="text-right text-slate-300 whitespace-nowrap">{c.openLo}～{c.openHi}</td>
                    <td className="text-right text-[#f05252]">{c.stop}</td>
                    <td className="text-right text-slate-300">{Math.round(c.top1 * 100)}%</td>
                    <td className="pl-3 font-sans text-[#8b97ab] whitespace-nowrap">{c.top3?.[0]?.[0] ?? "—"}（{c.main}）</td>
                    <td className="text-right text-slate-300" title={c.scoreWhy}>{c.score}</td>
                    <td className="text-right text-[#8b97ab]">{c.valueYi}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <span className="text-xs text-[#7c8aa0]">明天 0 檔：沒有股票同時符合收盤鎖漲停、主鎖 ≥ {p.top1}、主鎖不是外資。</span>}
        <p className="mt-2 text-[11px] leading-relaxed text-[#7c8aa0]">
          「集中度分」是名單產生時看買超集中度給的分（前 5 大佔比、主要買超家數、週轉、成交），和推播用的因子分數（融資買進佔量、20 日漲幅）不同；
          推播的因子分數與預期報酬目前沒有存檔，頁面暫時無法顯示（不知道）。
        </p>
      </section>

      {s && (
        <section className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            ["夏普", s.sharpe?.toFixed(2)],
            ["每筆（扣成本）", pct(s.avg, 2)],
            ["勝率", `${s.win}%`],
            ["最大回撤", `${s.mdd}%（${s.mddDays} 天）`],
            ["年化", pct(s.perYearPct)],
            ["每天平均", `${s.perDay} 檔`],
            ["停損率", `${s.stopRate}%`],
            ["筆數", `${s.n?.toLocaleString()} 筆`],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
              <div className="text-[11px] text-[#7c8aa0]">{k}</div>
              <div className="font-mono text-sm text-slate-200">{v ?? "不知道"}</div>
            </div>
          ))}
          <div className="col-span-2 sm:col-span-4 text-[11px] text-[#7c8aa0]">
            回測 {s.from}～{s.to}，逐年：{Object.entries(s.yearly).map(([y, v]) => `${y} ${pct(v)}`).join("、")}
          </div>
        </section>
      )}

      {notCand.length > 0 && (
        <details className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4">
          <summary className="cursor-pointer text-sm text-slate-300">其他收盤鎖漲停、不符合條件的（{notCand.length} 檔）</summary>
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
            {notCand.map((l) => (
              <span key={l.code}>{l.name} {l.code}・主鎖 {Math.round(l.top1 * 100)}%{l.foreign ? "・外資" : ""}</span>
            ))}
          </div>
        </details>
      )}

      <p className="text-xs leading-relaxed text-[#8b97ab] max-w-4xl">
        規則：收盤鎖漲停（收＝高＝漲停價）、合併同一人後主鎖分點佔買超 ≥ {p.top1}、主鎖不是外資；隔天開在昨收 +{p.gapMin}%～+{p.gapMax}% 才空（2026-12-28 起 09:01 市價空、最晚 09:03）、收盤前補，停損昨收 +7.5%。
        {data.backtest && <> {data.backtest.years}。</>}
        資料更新：{data.updatedAt?.replace("T", " ").slice(0, 16)}。
      </p>
    </div>
  );
}
