"use client";

import { useState } from "react";
import { useStaticJson } from "@/lib/static-json";
import { Kpi, KpiRow } from "@/components/data-ui";

// 每日復盤（現行六個當沖空，2026-12-30 起）：營運 scripts/dt_review_live.py 每晚 23:10 用 1 分 K 照規則重播 → data/strategy/dt_review.json
// → build_daytrade_review.py 複製成 public/data/dt-review.json。名單是盤中推播／模擬單實際定案的那份，不是另外重選。
// 模擬單的實際成交是使用者的交易資料，只放在要密碼的 /autotrade，這頁不放。
export type RvRow = { code: string; name: string; status: string; in?: string; px?: number; out?: string; outPx?: number; stop?: number; stopped?: boolean; why?: string; ret?: number | null; src?: string };
export type RvStat = { n: number; avg: number | null; win: number | null; sum: number | null };
export type RvDoc = { since: string; names: Record<string, string>; order: string[]; summary: Record<string, RvStat>;
  days: Record<string, { at: string; strats: Record<string, { rows: RvRow[] } & RvStat>; missing?: unknown }> };

const pct = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
// 空單損益：賺＝紅（台股慣例紅賺）
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const stCls = (s: string) => (s === "進場" ? "text-slate-200" : s === "缺資料" ? "text-[#fbbf24]" : "text-[#7c8aa0]");

export default function DtReview() {
  const { data, error } = useStaticJson<RvDoc>("dt-review.json");
  const dates = data ? Object.keys(data.days).sort().reverse() : [];
  const [pick, setPick] = useState("");
  const date = pick || dates[0] || "";
  if (!data) {
    return (
      <section className="rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-sm text-[#8b97ab]">
        {error ? "現行六個策略的每日復盤：照規則的結果每天 23:10 後更新（第一次是 2026-12-30 晚上）。" : "載入中…"}
      </section>
    );
  }
  const day = data.days[date];
  return (
    <section className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-white">現行六個當沖策略・每日復盤（{data.since} 起）</h2>
        <p className="mt-1 text-xs leading-relaxed text-[#8b97ab]">
          名單是當天盤中推播（也是模擬單）實際定案的那份；照策略規則用 1 分 K 重播：進場那一分鐘開盤價放空，碰到停損價（昨收 +7.5%）停損，否則收盤回補。
          報酬已扣成本 0.23% 和滑價 0.10%。每天 23:10 後更新。模擬單的實際成交和兩邊對照在「自動下單」頁（要密碼）。
        </p>
      </div>
      <KpiRow>
        {data.order.map((k) => {
          const s = data.summary[k];
          return <Kpi key={k} label={data.names[k]} value={pct(s?.avg)} color={tone(s?.avg)}
            sub={s?.n ? `${data.since} 起 ${s.n} 筆・勝率 ${s.win?.toFixed(0)}%・累計 ${pct(s.sum, 1)}` : "還沒有進場紀錄"} />;
        })}
      </KpiRow>
      <div className="flex flex-wrap items-center gap-2 text-xs text-[#8b97ab]">
        <label htmlFor="rvd">日期</label>
        <select id="rvd" value={date} onChange={(e) => setPick(e.target.value)} className="rounded-lg border border-[#243247] bg-[#080c16] px-3 py-1.5 font-mono text-sm text-white">
          {dates.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        {day && <span>重播時間 {day.at.slice(5, 16).replace("T", " ")}</span>}
      </div>
      {day && data.order.map((k) => {
        const s = day.strats[k];
        if (!s) return <div key={k} className="rounded-xl border border-[#243247] bg-[#0d1220] px-4 py-3 text-xs text-[#7c8aa0]"><b className="text-slate-300">{data.names[k]}</b>：這天拿不到名單（不知道）</div>;
        return (
          <div key={k} className="rounded-xl border border-[#243247] bg-[#0d1220]">
            <div className="flex flex-wrap items-baseline gap-x-3 px-4 pt-3 text-xs">
              <b className="text-sm text-white">{data.names[k]}</b>
              <span className="text-[#8b97ab]">進場 {s.n} 筆{s.n ? `・平均 ` : ""}{s.n ? <span className={tone(s.avg)}>{pct(s.avg)}</span> : null}{s.n ? `・勝率 ${s.win?.toFixed(0)}%・合計 ` : ""}{s.n ? <span className={tone(s.sum)}>{pct(s.sum)}</span> : null}</span>
            </div>
            {s.rows.length ? (
              <div className="overflow-x-auto px-2 pb-2">
                <table className="mt-2 w-full min-w-[720px] text-xs">
                  <thead className="text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
                    {["股票", "結果", "進場", "進場價", "出場", "出場價", "停損價", "報酬（扣成本）", "說明"].map((h, i) => <th key={h} className={`whitespace-nowrap px-2 py-1.5 font-normal ${[3, 5, 6, 7].includes(i) ? "text-right" : "text-left"}`}>{h}</th>)}
                  </tr></thead>
                  <tbody>{s.rows.map((r) => (
                    <tr key={r.code} className="border-b border-[#1a2436]">
                      <td className="whitespace-nowrap px-2 py-1.5 text-slate-200">{r.name} <span className="font-mono text-[#8b97ab]">{r.code}</span></td>
                      <td className={`whitespace-nowrap px-2 ${stCls(r.status)}`}>{r.status}</td>
                      <td className="px-2 font-mono">{r.in ?? "—"}</td>
                      <td className="px-2 text-right font-mono">{r.px ?? "—"}</td>
                      <td className="px-2 font-mono">{r.out ?? "—"}</td>
                      <td className="px-2 text-right font-mono">{r.outPx ?? "—"}</td>
                      <td className="px-2 text-right font-mono text-[#8b97ab]">{r.stop ?? "—"}</td>
                      <td className={`px-2 text-right font-mono ${tone(r.ret)}`}>{pct(r.ret)}</td>
                      <td className="px-2 text-[#8b97ab]">{r.why || ""}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            ) : <div className="px-4 py-2 text-xs text-[#7c8aa0]">這天 0 檔。</div>}
          </div>
        );
      })}
    </section>
  );
}
