"use client";

import { Sparkles } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";

// 首頁「交易推薦」（2026-12-25 使用者要求）：public/data/trade_picks.json（照抄 data/strategy/trade_picks.json；計算在另一個 thread）
// 某塊沒資料就是 null，顯示「還沒有資料」，不放假數字。
type DtRow = { code: string; name: string; strats?: string[]; winRate?: number | null; winN?: number | null; payoff?: number | null; sharpe?: number | null;
  ev?: number | null; score?: number | null; close?: number | null; stop?: number | null; cond?: string | null; why?: string | null };
type GrRow = { group: string; code: string; name: string; role?: string | null; ret?: number | null; winRate?: number | null; winN?: number | null; ev?: number | null;
  close?: number | null; score?: number | null; why?: string | null };
type Tx = { dir: "up" | "down" | "flat"; label?: string | null; why?: string[] | null; winRate?: number | null; winN?: number | null; winNote?: string | null; valid?: string | null; asof?: string | null };
type Data = { ready: boolean; asof?: string | null; for?: string | null; updatedAt?: string | null;
  dt?: { note?: string | null; valid?: string | null; poolN?: number | null; stage?: string | null; rows: DtRow[] } | null;
  groups?: { note?: string | null; valid?: string | null; horizon?: string | null; rows: GrRow[] } | null; tx?: Tx | null };

const md = (d?: string | null) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const nk = (v: number | null | undefined, d = 2, suf = "") => (v == null ? "不知道" : `${v.toFixed(d)}${suf}`);
const sgp = (v: number | null | undefined) => (v == null ? "不知道" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const today = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Taipei" });
const box = "rounded-lg border border-[#243247] bg-[#0b111d] p-3 min-w-0";
const empty = (t: string) => <p className="text-xs text-[#7c8aa0]">{t}</p>;
const prob = (w?: number | null, n?: number | null) => (w == null ? "不知道" : `${w.toFixed(0)}%${n != null ? `（${n.toLocaleString()} 筆）` : ""}`);

export default function TradePicks() {
  const { data, error } = useStaticJson<Data>("trade_picks.json");
  if (!data && !error) return null;
  const stale = !!data?.for && data.for < today();
  const tx = data?.tx;
  return (
    <div className="rounded-xl border border-[#4f8cff]/30 bg-[#4f8cff]/[0.04] p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Sparkles className="h-4 w-4 text-[#4f8cff]" />
        <h2 className="text-sm font-semibold text-white">交易推薦{data?.for ? `：${md(data.for)} 交易日` : ""}</h2>
        <span className="text-[11px] text-[#8b97ab]">{data?.asof ? `依 ${md(data.asof)} 資料` : ""}{data?.updatedAt ? `・更新 ${data.updatedAt.replace("T", " ").replace("+08:00", "").slice(5)}` : ""}</span>
        {stale && <span className="rounded bg-[#f59e0b]/15 px-2 py-0.5 text-[11px] text-[#f59e0b]">資料未更新</span>}
        <span className="ml-auto text-[10px] text-[#7c8aa0]">只供參考，不下單</span>
      </div>
      {!data?.ready ? empty("還沒有資料：計算程式還在做，第一份出來後這裡會自動顯示。") : (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,0.7fr)]">
          <section className={box}>
            <div className="mb-1 text-[13px] font-semibold text-white">黑K當沖：最有機會的 5 檔{data.dt?.poolN != null ? <span className="ml-1 text-[11px] font-normal text-[#8b97ab]">（候選 {data.dt.poolN} 檔）</span> : null}
              {data.dt?.stage === "draft" ? <span className="ml-1 rounded bg-[#f59e0b]/15 px-1.5 py-0.5 text-[10px] font-normal text-[#f59e0b]">初版</span>
                : data.dt?.stage === "final" ? <span className="ml-1 rounded bg-[#22c55e]/15 px-1.5 py-0.5 text-[10px] font-normal text-[#4ade80]">定案</span> : null}</div>
            {data.dt?.valid && <p className="mb-2 text-[11px] leading-relaxed text-[#f59e0b]">{data.dt.valid}</p>}
            {!data.dt ? empty("還沒有資料。") : !data.dt.rows.length ? empty(data.dt.note || "今天 0 檔。") : (
              <>
              <ul className="space-y-2 sm:hidden">{data.dt.rows.map((r) => (
                <li key={r.code} className="border-t border-[#243247]/60 pt-1.5 text-xs" title={r.why ?? ""}>
                  <div className="text-slate-200">{r.name} <span className="font-mono text-[10px] text-[#7c8aa0]">{r.code}</span></div>
                  <div className="text-[10px] text-[#8b97ab]">{(r.strats ?? []).join("、")}{r.cond ? `・${r.cond}` : ""}</div>
                  <div className="font-mono text-[11px] text-slate-300">收黑 {prob(r.winRate, r.winN)}・賺賠比 {nk(r.payoff)}・夏普 {nk(r.sharpe)}・每筆 <span className={tone(r.ev)}>{sgp(r.ev)}</span>・停損 {r.stop ?? "—"}</div>
                </li>))}</ul>
              <div className="hidden overflow-x-auto sm:block">
                <table className="w-full min-w-[460px] text-xs [&_td]:pl-2 [&_th]:pl-2 [&_td]:whitespace-nowrap">
                  <thead className="text-[10px] text-[#7c8aa0]"><tr className="text-right">
                    <th className="py-1 text-left font-normal">股票</th><th className="font-normal">收黑機率</th><th className="font-normal">賺賠比</th><th className="font-normal">夏普</th><th className="font-normal">每筆</th><th className="font-normal">停損</th>
                  </tr></thead>
                  <tbody className="font-mono">{data.dt.rows.map((r) => (
                    <tr key={r.code} className="border-t border-[#243247]/60 text-right align-top" title={r.why ?? ""}>
                      <td className="py-1 text-left font-sans !whitespace-normal">
                        <div className="text-slate-200">{r.name} <span className="font-mono text-[10px] text-[#7c8aa0]">{r.code}</span></div>
                        <div className="text-[10px] text-[#8b97ab]">{(r.strats ?? []).join("、")}{r.cond ? `・${r.cond}` : ""}</div>
                      </td>
                      <td className="text-slate-200">{r.winRate == null ? "不知道" : `${r.winRate.toFixed(0)}%`}{r.winN != null && <div className="text-[10px] text-[#7c8aa0]">{r.winN.toLocaleString()} 筆</div>}</td>
                      <td className="text-slate-300">{nk(r.payoff)}</td>
                      <td className="text-slate-300">{nk(r.sharpe)}</td>
                      <td className={tone(r.ev)}>{sgp(r.ev)}</td>
                      <td className="text-slate-400">{r.stop ?? "—"}</td>
                    </tr>))}</tbody>
                </table>
              </div>
              </>
            )}
            {data.dt?.note && !!data.dt.rows.length && <p className="mt-1 text-[11px] leading-relaxed text-[#8b97ab]">{data.dt.note}</p>}
          </section>

          <section className={box}>
            <div className="mb-1 text-[13px] font-semibold text-white">最有機會往上噴的族群龍頭{data.groups?.horizon ? <span className="ml-1 text-[11px] font-normal text-[#8b97ab]">（看 {data.groups.horizon}）</span> : null}</div>
            {data.groups?.valid && <p className="mb-2 text-[11px] leading-relaxed text-[#f59e0b]">{data.groups.valid}</p>}
            {!data.groups ? empty("還沒有資料。") : !data.groups.rows.length ? empty(data.groups.note || "今天沒有。") : (
              <ul className="space-y-1.5">{data.groups.rows.map((r) => (
                <li key={r.code} className="text-xs" title={r.why ?? ""}>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="truncate text-slate-200"><span className="text-[#8b97ab]">{r.group}</span>・{r.name} <span className="font-mono text-[10px] text-[#7c8aa0]">{r.code}</span>{r.role ? <span className="ml-1 text-[10px] text-[#4f8cff]">{r.role}</span> : null}</span>
                    <span className={`shrink-0 font-mono ${tone(r.ret)}`}>{sgp(r.ret)}</span>
                  </div>
                  <div className="text-[10px] text-[#8b97ab]">上漲機率 {prob(r.winRate, r.winN)}・每筆 <span className={tone(r.ev)}>{sgp(r.ev)}</span>{r.why ? `・${r.why}` : ""}</div>
                </li>))}</ul>
            )}
            {data.groups?.note && !!data.groups.rows.length && <p className="mt-2 text-[11px] leading-relaxed text-[#8b97ab]">{data.groups.note}</p>}
          </section>

          <section className={box}>
            <div className="mb-1 text-[13px] font-semibold text-white">台指趨勢</div>
            {!tx ? empty("還沒有資料。") : (
              <>
                <div className={`text-2xl font-bold ${tx.dir === "up" ? "text-[#f05252]" : tx.dir === "down" ? "text-[#22c55e]" : "text-[#8b97ab]"}`}>
                  {tx.dir === "up" ? "向上" : tx.dir === "down" ? "向下" : "不明"}{tx.label ? <span className="ml-2 text-sm font-normal text-slate-300">{tx.label}</span> : null}
                </div>
                <div className="mt-1 text-[11px] text-[#8b97ab]">{tx.winNote ?? "歷史勝率"}：{prob(tx.winRate, tx.winN)}{tx.asof ? `・依 ${md(tx.asof)}` : ""}</div>
                {tx.valid && <p className="mt-1 text-[11px] text-[#f59e0b]">{tx.valid}</p>}
                {!!tx.why?.length && <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-slate-300">{tx.why.map((w, i) => <li key={i}>{w}</li>)}</ul>}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
