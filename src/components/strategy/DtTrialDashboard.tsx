"use client";

import { useStaticJson } from "@/lib/static-json";

// 股性黑K（dt_blackk3，2026-12-30 起用偏黑分數）、弱勢股急漲（dt_weakpop）試行頁：public/data/dt_trial.json（build_dt_extra.build_dt_trial）
// 研究數字照抄 docs/research/<id>.md 的 09:05 放空版表格；紙上紀錄是營運寫的 data/strategy/dt_trial.json；候選讀 dt_preview.json。
type Trade = { date: string; code: string; name?: string; z?: number | null; score?: number | null; rank?: number | null; close0?: number | null; stop?: number | null; open?: number | null; gap?: number | null;
  picked?: boolean; entry?: number | null; entryAt?: string | null; slipEst?: number | null; stopAt?: string | null; close?: number | null; exit?: number | null; exitWhy?: string | null;
  ret?: number | null; ret01?: number | null; ret02?: number | null; hitStop?: boolean; note?: string | null };
type Cand = { code: string; name?: string; rank?: number; z?: number | null; score?: number | null; why?: string; close?: number | null; stop?: number | null; valYi?: number | null; limitUpT?: boolean; block?: string; dup?: boolean; belowThreshold?: boolean };
type Sum = { n?: number; days?: number; avg?: number | null; win?: number | null; cumPerSlot?: number | null; stopRate?: number | null; slipEstAvg?: number | null; since?: string; backtest?: string; review?: string; prev?: Sum & { until?: string; rule?: string } };
type Strat = {
  id: string; name: string | null; verdict: string | null; live: string | null; date: string | null;
  full: { sharpe: number | null; ann: number | null; mdd: number | null; n: number | null; oosSharpe: number | null };
  concl: string[]; period: string | null; t0905: [string, string][]; idea: string[]; apply: string[]; cases: string[];
  imgs: { alt: string; src: string }[]; btRecent: { date: string; code: string; name: string; ret: number | null; exit: string }[];
  trades: Trade[]; summary?: Sum | null; cand: Cand[]; candN?: number | null;
};
type Data = { asof: string | null; updatedAt: string | null; ready: boolean; strats: Record<string, Strat>;
  list: { ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; dtReady?: boolean | null; top?: number | null; note?: string | null; mode?: string | null; missing?: string[] } };

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const sg = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

export default function DtTrialDashboard({ k, warn }: { k: "blackbody" | "weakpop"; warn?: string }) {
  const { data, error } = useStaticJson<Data>("dt_trial.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const s = data.strats[k];
  if (!s) return <div className="py-16 text-center text-sm text-[#8b97ab]">找不到這個策略的資料（不知道）。</div>;
  const sm = s.summary ?? {};
  const L = data.list;
  const byScore = k === "blackbody" && L.mode === "score";
  return (
    <div className="space-y-6">
      {warn && <div className={`rounded-xl border px-4 py-3 text-sm font-semibold ${k === "weakpop" ? "border-[#f05252]/50 bg-[#f05252]/10 text-[#fca5a5]" : "border-[#f59e0b]/50 bg-[#f59e0b]/10 text-[#fbbf24]"}`}>{warn}</div>}

      <section className={`${box} p-4`}>
        <div className="mb-2 text-sm font-semibold text-white">研究結論（{s.date ?? "—"}）：{s.verdict ?? "不知道"}</div>
        <ul className="list-disc space-y-1 pl-5 text-xs leading-relaxed text-[#a3adbd]">{s.concl.slice(1).filter((x) => !x.includes("第 2 節")).map((x, i) => <li key={i}>{x}</li>)}</ul>
      </section>

      <section className={box}>
        <div className="px-4 pt-3 pb-1 text-sm font-semibold text-white">
          前一晚名單{L.next ? `：${L.next} 交易（依 ${L.asof ?? "—"} 收盤）` : ""}
        </div>
        <p className="px-4 pb-2 text-[11px] leading-relaxed text-[#8b97ab]">
          {byScore ? "偏黑分數由高到低" : "Z 由大到小"}{s.candN != null ? `，共 ${s.candN} 檔、列前 ${s.cand.length} 檔` : ""}。隔天 09:01 照名次往下，扣掉不能先賣後買、開盤漲跌停、開盤已到停損價{k === "weakpop" ? "、開盤位階不在 −3%～+7%" : ""}的，取前 {L.top ?? 10} 檔，09:05 放空。
          {byScore ? " 分數＝19 個前一晚資料合起來，估計每筆比名單平均多賺幾 %，只用來排先後，不是保證。" : ""}
          {k === "blackbody" && L.mode === "z" ? " ⚠️ 偏黑分數算不出來，這份暫時照舊排法。" : ""}
          {byScore && L.missing?.length ? ` ⚠️ ${L.missing.join("、")}還沒公布，那幾項沒計分，公布後會重排。` : ""}
          {L.dtReady === false ? " 暫停先賣後買名單還沒公布，「先賣後買」欄可能不完整。" : ""}券源不知道。{L.updatedAt ? `更新 ${L.updatedAt.replace("T", " ").replace("+08:00", "")}` : ""}
        </p>
        {!L.ready ? <p className="px-4 pb-4 text-xs text-[#7c8aa0]">營運還沒產生名單（data/strategy/blackk2_live.json）。</p>
          : !s.cand.length ? <p className="px-4 pb-4 text-xs text-[#7c8aa0]">這個交易日 0 檔：沒有符合條件的股票。</p> : (
          <div className="max-h-[520px] overflow-auto">
            <table className="w-full min-w-[640px] text-xs">
              <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                {["名次", "股票", byScore ? "偏黑分數" : "Z", "昨收", "停損價（+7.5%）", "成交金額（億）", "先賣後買", "備註"].map((h) => <th key={h} className="whitespace-nowrap px-2 py-2 text-left font-normal">{h}</th>)}
              </tr></thead>
              <tbody className="font-mono">{s.cand.map((c) => (
                <tr key={c.code} className={`border-b border-[#1a2436] ${c.block ? "opacity-60" : ""}`}>
                  <td className="px-2 py-1.5 text-slate-400">{c.rank ?? "—"}</td>
                  <td className="whitespace-nowrap px-2 font-sans text-slate-200">{c.code} {c.name ?? ""}</td>
                  <td className="px-2 text-[#f59e0b]">{(byScore ? c.score : c.z) ?? "—"}</td>
                  <td className="px-2 text-slate-300">{c.close ?? "—"}</td>
                  <td className="px-2 text-slate-300">{c.stop ?? "—"}</td>
                  <td className="px-2 text-slate-300">{c.valYi ?? "—"}</td>
                  <td className={`whitespace-nowrap px-2 font-sans ${c.block ? "text-[#f05252]" : "text-[#8b97ab]"}`}>{c.block ? `不行：${c.block}` : "可以"}</td>
                  <td className="whitespace-nowrap px-2 font-sans text-[#8b97ab]">{[byScore ? c.why : "", c.limitUpT ? "T 日漲停" : "", c.dup ? "兩策略重複" : ""].filter(Boolean).join("・")}</td>
                </tr>))}</tbody>
            </table>
          </div>)}
      </section>

      <section className={box}>
        <div className="px-4 pt-3 pb-1 text-sm font-semibold text-white">紙上試行紀錄（只記錄、不下單）</div>
        <p className="px-4 pb-2 text-xs text-[#8b97ab]">
          {sm.n ? <>已出場 {sm.n} 筆（{sm.days ?? "—"} 天）・每筆平均 <span className={tone(sm.avg)}>{sg(sm.avg)}</span>・勝率 {sm.win == null ? "—" : `${Math.round(sm.win <= 1 ? sm.win * 100 : sm.win)}%`}・累計（每格）<span className={tone(sm.cumPerSlot)}>{sg(sm.cumPerSlot)}</span>・碰停損 {sm.stopRate == null ? "—" : `${Math.round(sm.stopRate <= 1 ? sm.stopRate * 100 : sm.stopRate)}%`}・估計滑價 {sm.slipEstAvg == null ? "—" : `${(sm.slipEstAvg * 100).toFixed(2)}%`}（扣成本 0.23%）</>
            : data.ready ? `還沒有交易紀錄${sm.since ? `，${sm.since} 收盤後會有第一筆` : ""}。` : "營運還沒產生紙上紀錄（data/strategy/dt_trial.json）。"}
        </p>
        {sm.prev?.n ? <p className="px-4 pb-2 text-[11px] text-[#7c8aa0]">{sm.prev.rule}（{sm.prev.since}～{sm.prev.until} 前）：{sm.prev.n} 筆・每筆 {sg(sm.prev.avg)}・累計（每格）{sg(sm.prev.cumPerSlot)}，不算進上面的數字。</p> : null}
        {sm.review && <p className="px-4 pb-2 text-[11px] text-[#7c8aa0]">檢討：{sm.review}</p>}
        {s.trades.length > 0 && (
          <div className="max-h-[460px] overflow-auto">
            <table className="w-full min-w-[820px] text-xs">
              <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                {["日期", "股票", k === "blackbody" ? "名次／分數（12-30 前是 Z）" : "名次／Z", "開盤", "09:05 空", "停損", "出場", "報酬", "多付 0.2% 滑價", "備註"].map((h) => <th key={h} className="whitespace-nowrap px-2 py-2 text-left font-normal">{h}</th>)}
              </tr></thead>
              <tbody className="font-mono">
                {[...s.trades].reverse().map((t, i) => (
                  <tr key={i} className={`border-b border-[#1a2436] ${t.picked === false ? "opacity-60" : ""}`}>
                    <td className="whitespace-nowrap px-2 py-1.5 text-slate-300">{t.date}</td>
                    <td className="whitespace-nowrap px-2 font-sans text-slate-200">{t.code} {t.name ?? ""}</td>
                    <td className="px-2 text-slate-400">{t.rank ?? "—"}／{t.score ?? t.z ?? "—"}</td>
                    <td className="px-2 text-slate-300">{t.open ?? "—"}{t.gap != null ? <span className="text-[#7c8aa0]">（{sg(t.gap)}）</span> : null}</td>
                    <td className="px-2 text-slate-300">{t.picked === false ? "沒做" : t.entry ?? "—"}</td>
                    <td className="px-2 text-slate-300">{t.stop ?? "—"}</td>
                    <td className="whitespace-nowrap px-2 text-slate-300">{t.exit ?? "—"}{t.exitWhy ? <span className={`ml-1 font-sans ${t.hitStop ? "text-[#f59e0b]" : "text-[#8b97ab]"}`}>{t.exitWhy}{t.stopAt ? ` ${t.stopAt}` : ""}</span> : null}</td>
                    <td className={`px-2 ${tone(t.ret)}`}>{sg(t.ret)}</td>
                    <td className={`px-2 ${tone(t.ret02)}`}>{sg(t.ret02)}</td>
                    <td className="px-2 font-sans text-[#8b97ab]">{t.note ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={`${box} p-4`}>
        <div className="mb-1 text-sm font-semibold text-white">09:05 放空版回測（能不能用看這張）</div>
        <p className="mb-2 text-[11px] text-[#7c8aa0]">期間 {s.period ?? "不知道"}；數字照抄研究報告 docs/research/{s.id}.md，沒有重算。</p>
        <table className="w-full text-xs">
          <tbody>{s.t0905.map(([a, b]) => (
            <tr key={a} className="border-b border-[#1a2436]"><td className="w-[38%] py-1.5 pr-2 align-top text-[#8b97ab]">{a}</td><td className="py-1.5 text-slate-200">{b}</td></tr>
          ))}</tbody>
        </table>
        {k === "weakpop" && <p className="mt-2 text-[11px] text-[#7c8aa0]">
          開盤價成交的全期版（只當參考）：夏普 {s.full.sharpe ?? "不知道"}、樣本外夏普 {s.full.oosSharpe ?? "不知道"}、年化 {s.full.ann == null ? "不知道" : `${s.full.ann}%`}、最大回撤 {s.full.mdd == null ? "不知道" : `${s.full.mdd}%`}、{s.full.n ?? "—"} 筆。
        </p>}
      </section>

      <section className={`${box} p-4`}>
        <div className="mb-2 text-sm font-semibold text-white">怎麼做</div>
        <ul className="list-disc space-y-1 pl-5 text-xs leading-relaxed text-[#a3adbd]">
          {s.apply.map((x, i) => <li key={i}>{x}</li>)}
          {s.idea.map((x, i) => <li key={`i${i}`}>{x}</li>)}
        </ul>
      </section>

      {s.imgs.length > 0 && (
        <section className={`${box} space-y-3 p-4`}>
          {s.imgs.map((m) => (
            <figure key={m.src}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={`${BASE}/data/${m.src}`} alt={m.alt} className="w-full rounded-md bg-white" loading="lazy" />
              <figcaption className="mt-1 text-[11px] text-[#7c8aa0]">{m.alt}</figcaption>
            </figure>
          ))}
        </section>
      )}

      <section className={box}>
        <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">回測最近 {s.btRecent.length} 筆（09:05 版）與歷史案例</div>
        <div className="max-h-[360px] overflow-auto">
          <table className="w-full min-w-[480px] text-xs">
            <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
              {["日期", "股票", "報酬（扣成本）", "出場"].map((h) => <th key={h} className="px-2 py-2 text-left font-normal">{h}</th>)}
            </tr></thead>
            <tbody className="font-mono">{s.btRecent.map((t, i) => (
              <tr key={i} className="border-b border-[#1a2436]">
                <td className="px-2 py-1.5 text-slate-300">{t.date}</td><td className="px-2 font-sans text-slate-200">{t.code} {t.name}</td>
                <td className={`px-2 ${tone(t.ret)}`}>{sg(t.ret)}</td><td className="px-2 font-sans text-[#8b97ab]">{t.exit}</td>
              </tr>))}</tbody>
          </table>
        </div>
        <ul className="list-disc space-y-0.5 px-4 py-3 pl-8 text-[11px] text-[#8b97ab]">{s.cases.filter((c) => !c.startsWith("最近")).map((c, i) => <li key={i}>{c}</li>)}</ul>
      </section>
      <p className="text-[11px] text-[#7c8aa0]">只發推播和放網頁，不下單。狀態：{s.live ?? "不知道"}。</p>
    </div>
  );
}
