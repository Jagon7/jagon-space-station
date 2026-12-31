"use client";

import { lowText, stageText } from "./previewRank";
import { useStaticJson } from "@/lib/static-json";

// 當沖明日預覽：營運 notify.py 每晚寫 data/strategy/dt_preview.json，順序跟 Telegram 推播一樣（策略照 strat_ev 預期報酬、策略內照因子分數）
type Row = { code: string; name?: string; score?: number | null; ev?: number | null; scoreWhy?: string; close?: number; stop?: number;
  openLo?: number; openHi?: number; gapMax?: number; group?: string; main?: string; top1?: number };
type Strat = { key: string; name: string; th: number | null; evAll: number | null; winAll: number | null; sharpe?: number | null; rows: Row[]; low?: string[] };
type Data = { ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; stage?: string | null; strats: Strat[] };

const sg = (v: number | null | undefined, n = 2) => (v == null ? "不知道" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const num = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: 2 }));

/** only：只顯示這幾個策略（各當沖頁用）；不給就全部照推播順序列出 */
export default function DtPreview({ only, title = "明日名單（跟 Telegram 推播同一順序）" }: { only?: string[]; title?: string }) {
  const { data, error } = useStaticJson<Data>("dt_preview.json");
  if (error) return <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">{title}：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const strats = only ? data.strats.filter((s) => only.includes(s.key)) : data.strats;
  const rank = (k: string) => data.strats.findIndex((s) => s.key === k) + 1;
  return (
    <section className="mb-6 rounded-xl border border-[#4f8cff]/40 bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-white">
          <span>{title}{data.next ? `：${data.next} 進場（依 ${data.asof ?? "—"} 收盤）` : ""}</span>
          {data.stage === "draft" ? <span className="rounded bg-[#f59e0b]/15 px-2 py-0.5 text-[11px] font-medium text-[#f59e0b]">初版</span>
            : data.stage === "final" ? <span className="rounded bg-[#22c55e]/15 px-2 py-0.5 text-[11px] font-medium text-[#4ade80]">定案</span> : null}
        </div>
        {data.stage ? <div className={`text-[11px] ${data.stage === "draft" ? "text-[#f59e0b]" : "text-[#8b97ab]"}`}>{stageText(data.stage, data.updatedAt)}</div> : null}
        <div className="text-[11px] text-[#8b97ab]">
          策略照策略總表的回測夏普高→低排（2026-12-30 起），策略內照因子分數高到低（同推播）。預期每筆＝研究回測同分數的平均（扣成本，data/research/strat_ev.json）。
          分數低於門檻的，推播和這裡都不列，只寫檔數。明早 08:30 正式版可能依美股和最新公告再調整。
        </div>
      </div>
      {!data.ready ? (
        <div className="px-4 pb-3 text-xs text-[#7c8aa0]">還沒有明日預覽資料：營運每晚推播時會寫出，第一份出來後這裡會自動顯示。</div>
      ) : !strats.length ? (
        <div className="px-4 pb-3 text-xs text-[#7c8aa0]">{only ? "這個策略明天 0 檔：推播當晚沒有候選。" : "明天沒有任何當沖候選。"}</div>
      ) : strats.map((s) => (
        <div key={s.key} className="border-t border-[#243247]">
          <div className="flex flex-wrap items-baseline gap-x-3 px-4 pt-2 text-xs">
            <span className="text-slate-200 font-semibold">推播第 {rank(s.key)} 順位・{s.name}</span>
            <span className="text-[#8b97ab]">{s.sharpe !== undefined && `夏普 ${s.sharpe == null ? "不知道" : s.sharpe.toFixed(2)}・`}整體每筆 {sg(s.evAll)}{s.winAll != null ? `、勝率 ${s.winAll}%` : ""}・門檻：{s.key === "g85" ? "進場分數在前一半（09:00 開盤後才定）" : s.th == null ? "沒有" : `分數 ≥ ${s.th}`}</span>
          </div>
          {s.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[620px] text-xs">
                <thead className="text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
                  {["順位", "股票", "分數", "預期每筆", "收盤", "停損"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                </tr></thead>
                <tbody>{s.rows.map((r, i) => (
                  <tr key={r.code} className="border-b border-[#1a2436]">
                    <td className="px-3 py-2 font-mono text-[#8b97ab]">{i + 1}</td>
                    <td className="px-3 py-2 text-slate-200">{r.name ?? r.code} <span className="font-mono text-[#8b97ab]">{r.code}</span>
                      {r.scoreWhy ? <div className="text-[10px] text-[#7c8aa0]">{r.scoreWhy}</div> : null}</td>
                    <td className="px-3 py-2 font-mono">{r.score == null ? "不知道" : `${r.score > 0 ? "+" : ""}${r.score}`}</td>
                    <td className={`px-3 py-2 font-mono ${tone(r.ev)}`}>{sg(r.ev)}</td>
                    <td className="px-3 py-2 font-mono">{num(r.close)}</td>
                    <td className="px-3 py-2 font-mono text-[#22c55e]">{num(r.stop)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔{s.low?.length ? "：候選的分數都低於門檻" : ""}</div>}
          {s.low?.length ? <div className="px-4 py-2 text-[11px] text-[#7c8aa0]">{lowText(s.low.length)}{s.key === "g85" ? "（不管怎麼開，進場分數都不到門檻）" : ""}</div> : null}
          {s.key === "g85" && s.rows.length ? <div className="px-4 pb-2 text-[11px] text-[#7c8aa0]">85g 的進場分數要用 09:00 的開盤價才算得完，這裡是候選；09:01 Telegram 推定案，不到門檻的會拿掉。表上的分數是舊的因子分數，只供排序參考。</div> : null}
        </div>
      ))}
    </section>
  );
}
