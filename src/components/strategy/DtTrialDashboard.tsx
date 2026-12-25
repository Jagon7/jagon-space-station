"use client";

import { useStaticJson } from "@/lib/static-json";
import DtPreview from "./DtPreview";

// 股性黑K（dt_blackbody）、弱勢股急漲（dt_weakpop）試行頁：public/data/dt_trial.json（build_dt_extra.build_dt_trial）
// 研究數字照抄 docs/research/<id>.md 的 09:05 放空版表格；紙上紀錄是營運寫的 data/strategy/dt_trial.json；候選讀 dt_preview.json。
type Trade = { date: string; code: string; name?: string; entry?: number | null; stop?: number | null; exit?: number | null; ret?: number | null; hitStop?: boolean; note?: string | null };
type Strat = {
  id: string; name: string | null; verdict: string | null; live: string | null; date: string | null;
  full: { sharpe: number | null; ann: number | null; mdd: number | null; n: number | null; oosSharpe: number | null };
  concl: string[]; period: string | null; t0905: [string, string][]; idea: string[]; apply: string[]; cases: string[];
  imgs: { alt: string; src: string }[]; btRecent: { date: string; code: string; name: string; ret: number | null; exit: string }[];
  trades: Trade[]; summary?: Record<string, number | string | null> | null;
};
type Data = { asof: string | null; updatedAt: string | null; ready: boolean; strats: Record<string, Strat> };

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const sg = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

export default function DtTrialDashboard({ k, warn }: { k: "blackbody" | "weakpop"; warn?: string }) {
  const { data, error } = useStaticJson<Data>("dt_trial.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const s = data.strats[k];
  if (!s) return <div className="py-16 text-center text-sm text-[#8b97ab]">找不到這個策略的資料（不知道）。</div>;
  const done = s.trades.filter((t) => t.ret != null);
  const avg = done.length ? done.reduce((a, t) => a + (t.ret ?? 0), 0) / done.length : null;
  const win = done.length ? done.filter((t) => (t.ret ?? 0) > 0).length / done.length : null;
  return (
    <div className="space-y-6">
      {warn && <div className="rounded-xl border border-[#f05252]/50 bg-[#f05252]/10 px-4 py-3 text-sm font-semibold text-[#fca5a5]">{warn}</div>}

      <section className={`${box} p-4`}>
        <div className="mb-2 text-sm font-semibold text-white">研究結論（{s.date ?? "—"}）：{s.verdict ?? "不知道"}</div>
        <ul className="list-disc space-y-1 pl-5 text-xs leading-relaxed text-[#a3adbd]">{s.concl.slice(1).map((x, i) => <li key={i}>{x}</li>)}</ul>
      </section>

      <DtPreview only={[k]} title="明日候選（跟 Telegram 推播同一順序）" />

      <section className={box}>
        <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">紙上試行紀錄</div>
        {!data.ready || !s.trades.length ? (
          <p className="px-4 pb-4 text-xs text-[#7c8aa0]">{data.ready ? "還沒有交易紀錄。" : "營運還沒產生紙上紀錄（data/strategy/dt_trial.json），第一份出來後這裡會自動顯示。"}</p>
        ) : (
          <>
            <p className="px-4 pb-2 text-xs text-[#8b97ab]">已出場 {done.length} 筆・平均每筆 <span className={tone(avg)}>{sg(avg)}</span>・勝率 {win == null ? "—" : `${Math.round(win * 100)}%`}（扣成本）{data.updatedAt ? `・更新 ${data.updatedAt.replace("T", " ")}` : ""}</p>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full min-w-[640px] text-xs">
                <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                  {["日期", "股票", "09:05 空", "停損", "出場", "報酬", "備註"].map((h) => <th key={h} className="px-2 py-2 text-left font-normal">{h}</th>)}
                </tr></thead>
                <tbody className="font-mono">
                  {[...s.trades].reverse().map((t, i) => (
                    <tr key={i} className="border-b border-[#1a2436]">
                      <td className="px-2 py-1.5 text-slate-300">{t.date}</td>
                      <td className="px-2 font-sans text-slate-200">{t.code} {t.name ?? ""}</td>
                      <td className="px-2 text-slate-300">{t.entry ?? "—"}</td><td className="px-2 text-slate-300">{t.stop ?? "—"}</td>
                      <td className="px-2 text-slate-300">{t.exit ?? "—"}{t.hitStop ? <span className="ml-1 font-sans text-[#f59e0b]">停損</span> : null}</td>
                      <td className={`px-2 ${tone(t.ret)}`}>{sg(t.ret)}</td>
                      <td className="px-2 font-sans text-[#8b97ab]">{t.note ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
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
        <p className="mt-2 text-[11px] text-[#7c8aa0]">
          開盤價成交的全期版（只當參考）：夏普 {s.full.sharpe ?? "不知道"}、樣本外夏普 {s.full.oosSharpe ?? "不知道"}、年化 {s.full.ann == null ? "不知道" : `${s.full.ann}%`}、最大回撤 {s.full.mdd == null ? "不知道" : `${s.full.mdd}%`}、{s.full.n ?? "—"} 筆。
        </p>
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
