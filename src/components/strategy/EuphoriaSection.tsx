"use client";

import { useStaticJson } from "@/lib/static-json";

// 狂歡開盤放空（dt_euphoria，2026-12-17 上線）：營運 preopen_live.py 的 data/strategy/preopen_journal.json，strat＝euphoria
type Row = { code: string; name?: string; score?: number | null; ev?: number | null; simGap?: number | null; stop?: number | null; open?: number | null;
  openGap?: number | null; filled?: boolean; exit?: number | null; exitRule?: string | null; retPct?: number | null };
type Day = { date: string; triggered: boolean; why?: string | null; late?: boolean | null; share?: number | null; mktScore?: number | null; rows: Row[] };
type Data = { ready: boolean; days: Day[]; bt: { sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null; live: string | null } | null };

const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const num = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: 2 }));

export default function EuphoriaSection() {
  const { data, error } = useStaticJson<Data>("euphoria.json");
  if (error) return <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">狂歡開盤放空：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const last = data.days[0];
  const b = data.bt;
  return (
    <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="text-sm font-semibold text-white">狂歡開盤放空（09:00 開盤空、收盤補）</div>
        <div className="text-[11px] text-[#8b97ab]">
          08:58:40 前 200 大試撮開高 ≥ 2% 的比例 ≥ 30%、市場分數 ≥ 0 才觸發；名單是開高 4%～7.5% 的股票，最多 10 檔，停損昨收 +7.5%。一年約 6 天有訊號。
          回測夏普 {b?.sharpe?.toFixed(2) ?? "不知道"}、樣本外 {b?.oosSharpe?.toFixed(2) ?? "不知道"}、最大回撤 {b?.mdd == null ? "不知道" : `${b.mdd.toFixed(1)}%`}。
        </div>
      </div>
      {!data.ready || !last ? (
        <div className="px-4 pb-3 text-xs text-[#7c8aa0]">還沒有試撮紀錄：營運每天收盤後寫入，第一筆出來後這裡會自動顯示。</div>
      ) : (
        <>
          <div className="border-t border-[#243247] px-4 py-2 text-xs">
            <span className="font-mono text-slate-200">{last.date}</span>{" "}
            {last.triggered ? <span className="rounded bg-[#f05252]/15 px-1.5 py-px text-[#f87171]">觸發</span> : <span className="rounded bg-[#64748b]/25 px-1.5 py-px text-[#94a3b8]">沒觸發</span>}
            {last.late ? <span className="ml-1 text-[#fbbf24]">⏰ 訊號晚到</span> : null}
            <span className="ml-2 text-[#8b97ab]">{last.why ?? (last.share != null ? `開高比例 ${(last.share * 100).toFixed(0)}%` : "")}{last.mktScore != null ? `・市場分數 ${last.mktScore}` : ""}</span>
          </div>
          {last.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-xs">
                <thead className="text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
                  {["股票", "分數", "預期每筆", "試撮開高", "停損", "開盤", "出場", "報酬（未扣成本）"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                </tr></thead>
                <tbody>{last.rows.map((r) => (
                  <tr key={r.code} className="border-b border-[#1a2436]">
                    <td className="px-3 py-2 text-slate-200">{r.name ?? r.code} <span className="font-mono text-[#8b97ab]">{r.code}</span></td>
                    <td className="px-3 py-2 font-mono">{r.score == null ? "不知道" : r.score}</td>
                    <td className={`px-3 py-2 font-mono ${tone(r.ev)}`}>{r.ev == null ? "不知道" : sg(r.ev)}</td>
                    <td className="px-3 py-2 font-mono">{sg(r.simGap)}</td>
                    <td className="px-3 py-2 font-mono text-[#22c55e]">{num(r.stop)}</td>
                    <td className="px-3 py-2 font-mono">{num(r.open)}{r.filled === false ? <span className="ml-1 text-[#7c8aa0]">沒進場</span> : null}</td>
                    <td className="px-3 py-2 font-mono">{num(r.exit)}{r.exitRule ? <span className="ml-1 text-[10px] text-[#7c8aa0]">{r.exitRule}</span> : null}</td>
                    <td className={`px-3 py-2 font-mono ${tone(r.retPct)}`}>{sg(r.retPct)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔{last.triggered ? "" : "：當天沒觸發"}</div>}
          {data.days.length > 1 ? (
            <div className="border-t border-[#243247] px-4 py-2 text-[11px] text-[#8b97ab]">
              近 {data.days.length} 天：觸發 {data.days.filter((d) => d.triggered).length} 天
              {data.days.filter((d) => d.triggered).slice(0, 10).map((d) => `・${d.date}（${d.rows.length} 檔）`).join("")}
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
