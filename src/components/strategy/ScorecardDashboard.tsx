"use client";

import { useRef, useState } from "react";
import { Download } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Note } from "@/components/data-ui";
import DailyIdeas from "@/components/strategy/DailyIdeas";
import { byPreview, usePreviewRank } from "@/components/strategy/previewRank";

type Sum = { n: number; avg: number; med: number; win: number; sharpe: number | null; mdd: number; perYearPct: number };
type Row = {
  key: string; alert?: string | null; status?: string | null; name: string; kind: "dt" | "sw" | "tx"; verdict: string; conclusion: string; stop?: string; frame?: string; opts?: string[]; use?: string; entry?: { since: string; text: string } | null;
  from: string; to: string; years: number; sharpe: number | null; avg: number | null; med: number | null; win: number | null; payoff: number | null;
  lossStreak: number | null; mdd: number | null; mddAt: string | null; mddDays: number | null; perYearPct: number | null; perYear: number | null; n: number | null;
  hold: string; capUnits: number | null; concAvg: number | null; concMax: number | null; activePct: number | null; stopRate: number | null;
  yearly: Record<string, number | null>; unit: string; params?: Record<string, number> | null;
  history: { date: string; from: Record<string, number>; to: Record<string, number>; reason: string }[];
  sop: { base?: Sum; stopDetail?: { n: number; avgStopped: number | null; avgOther: number }; tests?: Record<string, Record<string, string>>;
    journal?: { n?: number; from?: string; to?: string; journal?: number; backtest?: number; both?: number; avgJournal?: number; avgBacktest?: number | null; diff03?: number; note?: string } } | null;
  annText?: string; annNote?: string; note?: string; ref?: string[];
  live: Record<string, { n: number; avg: number | null; win: number | null; sum: number | null }> | null;
  trades: { date: string; code: string; name: string; gap: number | null; net: number | null; status: string; sim: boolean }[];
};
type Data = {
  updatedAt: string; rows: Row[]; removed: { name: string; date: string; why: string }[];
  research?: { id: string; name: string; verdict: string; status: string; sharpe: number | null; oos: number | null; ann: number | null; mdd: number | null; n: number | null; date: string | null; doc: string | null }[];
  luLock: { next: string | null; asof: string | null; params: Record<string, number> | null; cand: { code: string; name: string; close: number; openLo: number; openHi: number; main: string; top1: number; score: number; stop: number }[] };
};

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const pct = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const VC: Record<string, string> = { 可用: "bg-[#16a34a]/20 text-[#4ade80]", 小量: "bg-[#f59e0b]/15 text-[#f59e0b]", 不建議: "bg-[#64748b]/25 text-[#94a3b8]" };
const vcls = (v: string) => VC[v] ?? (v.startsWith("可用") ? VC["可用"] : "bg-[#4f8cff]/15 text-[#93b4ff]");
const md = (d: string | null | undefined) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");

function Metric({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="rounded-lg bg-[#141c2e] px-3 py-2">
      <div className="text-[10px] text-[#8b97ab]">{label}</div>
      <div className="font-mono text-sm text-slate-100">{value}</div>
      {sub && <div className="text-[10px] text-[#7c8aa0]">{sub}</div>}
    </div>
  );
}

function Detail({ r }: { r: Row }) {
  const tx = r.kind === "tx";
  const j = r.sop?.journal;
  const l20 = r.live?.["20"];
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4 space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-2 mb-1">
          <h3 className="text-base font-semibold text-white">{r.name}</h3>
          <span className={`rounded px-1.5 py-px text-[11px] ${vcls(r.verdict)}`}>{r.verdict}</span>
          <span className="text-[11px] text-[#7c8aa0]">{r.from}～{r.to}（{r.years} 年）</span>
        </div>
        {r.alert && <div className="mb-2 rounded-md border border-[#f59e0b]/40 bg-[#f59e0b]/10 px-3 py-1.5 text-xs text-[#fbbf24]">⚠ {r.alert}{r.status ? <span className="text-[#c9a227]">・目前：{r.status}</span> : null}</div>}
        <p className="text-sm text-slate-200 leading-relaxed"><b>結論：</b>{r.conclusion}</p>
        {(r.note || r.ref) && <ul className="mt-2 space-y-0.5 text-xs text-[#8b97ab]">{r.note && <li>⚠ {r.note}</li>}{(r.ref ?? []).map((x) => <li key={x}>・{x}</li>)}</ul>}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2">
        <Metric label="夏普" value={r.sharpe?.toFixed(2) ?? "不知道"} />
        <Metric label={tx ? "每天平均（佔保證金）" : "每筆平均（扣成本）"} value={<span className={tone(r.avg)}>{pct(r.avg)}</span>} sub={r.med != null ? `中位 ${pct(r.med)}` : undefined} />
        <Metric label="勝率／賺賠比" value={`${r.win ?? "—"}%／${r.payoff?.toFixed(2) ?? "—"}`} sub={r.lossStreak != null ? `最多連虧 ${r.lossStreak} 筆` : undefined} />
        <Metric label={`最大回撤（佔${r.unit}）`} value={<span className="text-[#22c55e]">{r.mdd?.toFixed(1)}%</span>} sub={`${r.mddAt ?? ""}・最長 ${r.mddDays ?? "—"} 交易日`} />
        <Metric label={`每年報酬（佔${r.unit}${r.annNote ? `，${r.annNote}` : ""}）`} value={r.perYearPct == null && r.annText ? <span className="text-sm text-slate-300">{r.annText}</span> : <span className={tone(r.perYearPct)}>{pct(r.perYearPct, 1)}</span>} sub={`每年 ${r.perYear ?? "—"} 筆`} />
        <Metric label="預計資金／持倉" value={tx ? "1 口" : `${r.capUnits ?? "—"} 單位`} sub={tx ? r.hold : `${r.hold}・平均 ${r.concAvg ?? "—"}、最多 ${r.concMax ?? "—"} 筆・${r.activePct ?? "—"}% 天有${r.kind === "dt" ? "訊號" : "持倉"}`} />
      </div>

      <div className="text-xs text-[#8b97ab]">
        <b className="text-slate-300">逐年：</b>
        {Object.entries(r.yearly).map(([y, v]) => <span key={y} className="mr-2 font-mono">{y} <span className={tone(v)}>{pct(v, 0)}</span></span>)}
      </div>

      {r.stop && <p className="text-xs text-[#c7d0dd] leading-relaxed"><b>停損機制：</b>{r.stop}{r.stopRate != null && `（回測停損比例 ${r.stopRate}%）`}
        {r.sop?.stopDetail && `；停損那筆平均 ${pct(r.sop.stopDetail.avgStopped)}、其他平均 ${pct(r.sop.stopDetail.avgOther)}`}</p>}
      {r.frame && <p className="text-xs text-[#c7d0dd] leading-relaxed"><b>回測框架與資料檢核：</b>{r.frame}</p>}
      {r.params && <div className="flex flex-wrap gap-1.5 text-xs"><b className="text-slate-300">目前參數：</b>{Object.entries(r.params).map(([k, v]) => <span key={k} className="rounded bg-[#141c2e] px-1.5 font-mono text-slate-200">{k}={v}</span>)}</div>}

      {(j || l20) && (
        <div className="rounded-lg border border-[#243247] p-3 text-xs text-[#c7d0dd]">
          <b>回測 vs 實盤紀錄：</b>
          {j?.journal ? <> {j.from}～{j.to} 紀錄 {j.journal} 筆（平均 <span className={tone(j.avgJournal)}>{pct(j.avgJournal)}</span>）、同期回測 {j.backtest} 筆（<span className={tone(j.avgBacktest)}>{pct(j.avgBacktest)}</span>）、兩邊都有 {j.both} 筆、同一筆差超過 0.3% 的 {j.diff03} 筆</> : <> {j?.note ?? "沒有逐筆紀錄"}</>}
          {l20?.n ? <div className="mt-1">近 20 個交易日實績：{l20.n} 筆、平均 <span className={tone(l20.avg)}>{pct(l20.avg)}</span>、勝率 {l20.win?.toFixed(0)}%</div> : null}
        </div>
      )}

      {r.sop?.tests && (
        <div>
          <div className="text-sm font-semibold text-white mb-2">優化點實測</div>
          <div className="grid gap-3 lg:grid-cols-2">
            {Object.entries(r.sop.tests).map(([g, vs]) => (
              <div key={g} className="rounded-lg bg-[#141c2e] p-3">
                <div className="text-xs font-semibold text-slate-200 mb-1">{g}</div>
                {Object.entries(vs).map(([k, v]) => (
                  <div key={k} className={`text-[11px] leading-relaxed ${k.includes("現行") ? "text-[#93b4ff]" : "text-[#a3adbd]"}`}><span className="font-semibold">{k}</span>：{v}</div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}

      {!!r.opts?.length && (
        <div>
          <div className="text-sm font-semibold text-white mb-1">10 個優化點</div>
          <ol className="list-decimal pl-5 text-xs text-[#c7d0dd] space-y-0.5">{r.opts.map((o, i) => <li key={i} className={o.includes("未測") ? "text-[#7c8aa0]" : ""}>{o}</li>)}</ol>
        </div>
      )}
      {r.entry && <p className="text-xs text-[#f59e0b]"><b>進出場時間（{r.entry.since} 起）：</b>{r.entry.text}</p>}
      {r.use && <p className="text-xs text-[#c7d0dd]"><b>怎麼應用：</b>{r.use}</p>}

      {!!r.history.length && (
        <div className="text-xs">
          <div className="text-sm font-semibold text-white mb-1">參數調整紀錄</div>
          {r.history.map((h, i) => <div key={i} className="text-[#a3adbd]"><span className="font-mono text-[#8b97ab]">{h.date}</span> {h.reason}</div>)}
        </div>
      )}

      {!!r.trades.length && (
        <div className="text-xs">
          <div className="text-sm font-semibold text-white mb-1">最近紀錄（{r.trades.length} 筆）</div>
          <div className="flex flex-wrap gap-1.5">{[...r.trades].reverse().slice(0, 30).map((t, i) => (
            <span key={i} className="rounded bg-[#141c2e] px-2 py-0.5"><span className="font-mono text-[#7c8aa0]">{md(t.date)}</span> {t.name}
              <span className={`ml-1 font-mono ${tone(t.net)}`}>{pct(t.net)}</span>{t.sim && <span className="ml-1 text-[10px] text-[#7c8aa0]">模擬</span>}</span>))}</div>
        </div>
      )}
    </div>
  );
}

export default function ScorecardDashboard() {
  const { data, error } = useStaticJson<Data>("scorecard.json");
  const prank = usePreviewRank("luLock", data?.luLock?.next);
  const [sel, setSel] = useState<string>("luLock");
  const detailRef = useRef<HTMLDivElement>(null);
  const pick = (k: string) => {   // 點策略 → 換內容並自動捲到下面的詳細資訊
    setSel(k);
    requestAnimationFrame(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
  };
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const cur = data.rows.find((r) => r.key === sel) ?? data.rows[0];
  const lu = data.luLock;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3 text-xs text-[#8b97ab]">
        <span>更新 {data.updatedAt.replace("T", " ")}</span>
        <a href={`${BASE}/data/strategies.xlsx`} download className="inline-flex items-center gap-1 rounded-md border border-[#243247] bg-[#141c2e] px-2.5 py-1 text-slate-200 hover:border-[#4f8cff]">
          <Download size={13} />下載 Excel（總覽、逐年、優化追蹤、參數紀錄、實盤紀錄）
        </a>
      </div>

      <section className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
        <div className="text-sm font-semibold text-white mb-1">漲停隔日黑K：{md(lu.next)} 候選（依 {md(lu.asof)} 收盤）</div>
        <div className="text-[11px] text-[#8b97ab] mb-2">
          條件：主鎖佔買超 ≥ {((lu.params?.top1 ?? 0) * 100).toFixed(0)}%、隔天開高 {lu.params?.gapMin}～{lu.params?.gapMax}% 才空，09:01 市價空（最晚 09:03）；停損昨收 +7.5%、13:25 前回補（09:00:45 Telegram 推今日標的）
        </div>
        {lu.cand.length ? <div className="flex flex-wrap gap-2">{byPreview(lu.cand, prank).map((c) => (
          <span key={c.code} className="rounded-md bg-[#141c2e] px-2.5 py-1 text-xs"><span className="text-slate-200">{c.name}</span><span className="ml-1 font-mono text-[#8b97ab]">{c.code}</span>
            <span className="ml-2 font-mono text-[#f59e0b]">開 {c.openLo}～{c.openHi}</span><span className="ml-1.5 text-[#8b97ab]">{c.main} {(c.top1 * 100).toFixed(0)}%・集中分 {c.score}</span>
            {(() => { const x = prank?.get(c.code); return x ? <span className="ml-1.5 font-mono text-[#f59e0b]" title={x.why}>分數 {x.score == null ? "不知道" : `${x.score > 0 ? "+" : ""}${x.score}`}{x.below ? "（低於門檻）" : ""}</span> : null; })()}</span>))}</div>
          : <span className="text-xs text-[#7c8aa0]">沒有候選</span>}
      </section>

      <section className="overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
        <table className="w-full min-w-[820px] text-xs">
          <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
            {["策略", "結論", "夏普", "每筆平均", "勝率", "最大回撤", "每年報酬", "每年筆數", "持倉", "資金"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
          </tr></thead>
          <tbody>{data.rows.map((r) => (
            <tr key={r.key} onClick={() => pick(r.key)} className={`cursor-pointer border-b border-[#1a2436] hover:bg-[#141c2e] ${r.key === cur.key ? "bg-[#141c2e]" : ""}`}>
              <td className="px-3 py-2 text-slate-200">{r.name}{r.alert && <div className="text-[10px] text-[#fbbf24]" title={r.alert}>⚠ {r.alert.split("（")[0]}</div>}</td>
              <td className="px-3 py-2"><span className={`rounded px-1.5 py-px ${vcls(r.verdict)}`}>{r.verdict}</span></td>
              <td className="px-3 py-2 font-mono text-slate-200">{r.sharpe?.toFixed(2) ?? "—"}</td>
              <td className={`px-3 py-2 font-mono ${tone(r.avg)}`}>{pct(r.avg)}{r.kind === "tx" && <span className="text-[10px] text-[#7c8aa0]">保證金</span>}</td>
              <td className="px-3 py-2 font-mono">{r.win ?? "—"}%</td>
              <td className="px-3 py-2 font-mono text-[#22c55e]">{r.mdd?.toFixed(1)}%</td>
              <td className={`px-3 py-2 font-mono ${tone(r.perYearPct)}`}>{r.perYearPct == null && r.annText ? <span className="font-sans text-[10px] text-slate-300">{r.annText}</span> : pct(r.perYearPct, 1)}{r.annNote && <span className="ml-1 font-sans text-[10px] text-[#7c8aa0]">{r.annNote}</span>}</td>
              <td className="px-3 py-2 font-mono">{r.perYear ?? "—"}</td>
              <td className="px-3 py-2">{r.hold}</td>
              <td className="px-3 py-2 font-mono">{r.kind === "tx" ? "1 口" : `${r.capUnits ?? "—"} 單位`}</td>
            </tr>))}</tbody>
        </table>
      </section>

      <div ref={detailRef} className="scroll-mt-20"><Detail r={cur} /></div>

      {data.research?.length ? (
        <section className="rounded-xl border border-[#243247] bg-[#0d1220]">
          <div className="px-4 pt-3 pb-2">
            <div className="text-sm font-semibold text-white">其他研究（{data.research.length} 個，沒列在上面總表）</div>
            <div className="text-[11px] text-[#8b97ab]">未上線、試行中、暫停或取消的研究；同一套八步驗證。上線要使用者確認。</div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-xs">
              <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
                {["研究", "判定", "狀態", "夏普", "樣本外", "年化", "最大回撤", "筆數", "日期"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
              </tr></thead>
              <tbody>{data.research.map((r) => (
                <tr key={r.id} className="border-b border-[#1a2436]">
                  <td className="px-3 py-2 text-slate-200">{r.name}<div className="font-mono text-[10px] text-[#7c8aa0]">{r.id}</div></td>
                  <td className="px-3 py-2"><span className={`rounded px-1.5 py-px whitespace-nowrap ${vcls(r.verdict)}`}>{r.verdict}</span></td>
                  <td className="px-3 py-2 text-[#a3adbd] max-w-[260px]">{r.status}</td>
                  <td className="px-3 py-2 font-mono text-slate-200">{r.sharpe?.toFixed(2) ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{r.oos?.toFixed(2) ?? "—"}</td>
                  <td className={`px-3 py-2 font-mono ${tone(r.ann)}`}>{pct(r.ann, 1)}</td>
                  <td className="px-3 py-2 font-mono text-[#22c55e]">{r.mdd == null ? "—" : `${r.mdd.toFixed(1)}%`}</td>
                  <td className="px-3 py-2 font-mono">{r.n ?? "—"}</td>
                  <td className="px-3 py-2 font-mono text-[#8b97ab] whitespace-nowrap">{r.date ?? "—"}</td>
                </tr>))}</tbody>
            </table>
          </div>
        </section>
      ) : null}

      <DailyIdeas />

      <Note>
        口徑：當沖類每筆固定 1 單位、本金＝「9 成的日子夠用」的筆數、不複利，扣成本 0.23%，停損昨收 +7.5%；波段類本金＝同時持股的 p90；
        台指期報酬與回撤都換算成當時保證金的 %。夏普＝每日報酬平均 ÷ 標準差 × √245。
        已刪除：{data.removed.map((x) => `${x.name}（${x.date}，${x.why}）`).join("；")}。結算策略沒有回測（不知道）；動能輪動（試行）已用本口徑重算：夏普 1.19、回撤 −53.9%（docs/research/momo_rotation.md）。
      </Note>
    </div>
  );
}
