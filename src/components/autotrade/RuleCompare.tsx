"use client";

import { useStaticJson } from "@/lib/static-json";
import type { RvDoc, RvRow } from "@/components/strategy/DtReview";
import { box, px } from "./shared";

// 照規則 vs 模擬單（2026-12-30 使用者「每日復盤的標的為什麼和進場明細的不同」）：
// 照規則＝公開的 dt-review.json（營運 dt_review_live.py 23:10）；模擬單＝這頁要密碼的每日結果。在瀏覽器端用（策略、代號）對，不另存。
// 差異原因的判斷順序和營運講好的一樣（見下方 reason()）。
type SimRow = { strat: string; code: string; name: string; qty: number; covered: number; entry: number; exit: number | null; why: string | null; ret: number | null };
type Miss = { strat: string; code: string; name: string; why: string };
type SimDay = { date: string; rows: SimRow[]; skips: Miss[]; pool?: Miss[] };

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || Math.abs(v) < 1e-9 ? "text-slate-300" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

function reason(rule: RvRow | undefined, sim: SimRow | undefined, miss: Miss | undefined): string {
  const ruleIn = rule?.status === "進場";
  if (ruleIn && !sim) return miss?.why ? `模擬單沒進場：${miss.why}` : "模擬單沒進場（原因不知道）";
  if (sim && !ruleIn) {
    if (rule?.status === "缺資料") return "規則缺 1 分 K，算不出照規則的結果";
    return `規則沒選但模擬有下${rule?.why ? `（規則：${rule.why}）` : ""}`;
  }
  if (!sim || !rule) return "";
  if (sim.covered < sim.qty) return `沒補回（還有 ${sim.qty - sim.covered} 張）`;
  const simStop = sim.why === "停損";
  if (!!rule.stopped !== simStop) return `停損結果不同（規則${rule.stopped ? "停損" : "沒停損"}、模擬${simStop ? "停損" : "沒停損"}）`;
  const eIn = rule.px ? (sim.entry - rule.px) / rule.px * 100 : 0;          // 放空：模擬賣得比規則高＝好
  const eOut = rule.outPx && sim.exit != null ? (rule.outPx - sim.exit) / rule.outPx * 100 : 0;   // 回補：模擬買得比規則低＝好
  if (Math.abs(eIn) < 0.005 && Math.abs(eOut) < 0.005) return "一樣";
  if (Math.abs(eIn) >= Math.abs(eOut)) return `進場價不同（模擬 ${px(sim.entry)} 對規則 ${px(rule.px ?? null)}，影響 ${pct(eIn)}）`;
  return `${rule.stopped && simStop ? "停損成交價不同" : "回補時間不同（13:20 對 13:30）"}（模擬 ${px(sim.exit)} 對規則 ${px(rule.outPx ?? null)}，影響 ${pct(eOut)}）`;
}

export default function RuleCompare({ day }: { day: SimDay }) {
  const { data, error } = useStaticJson<RvDoc>("dt-review.json");
  const rv = data?.days[day.date];
  const head = <h2 className="px-4 pt-3 text-sm font-semibold text-white">照規則 vs 模擬單</h2>;
  if (!rv) return (
    <section className={box}>{head}
      <p className="px-4 pb-3 pt-1 text-xs text-[#8b97ab]">{error || !data ? "照規則的結果今晚 23:10 後更新（第一次是 2026-12-30）。" : `照規則的結果今晚 23:10 後更新（還沒有 ${day.date} 的重播）。`}</p>
    </section>);
  const lines: { key: string; strat: string; code: string; name: string; rule?: RvRow; sim?: SimRow; why: string; diff: number | null }[] = [];
  for (const k of data!.order) {
    const nm = data!.names[k];
    const rr = rv.strats[k]?.rows ?? [];
    const ss = day.rows.filter((r) => r.strat === nm);
    const mm = [...day.skips, ...(day.pool ?? [])].filter((r) => r.strat === nm);
    const codes = [...new Set([...rr.filter((r) => r.status === "進場").map((r) => r.code), ...ss.map((r) => r.code)])];
    for (const c of codes) {
      const rule = rr.find((r) => r.code === c), sim = ss.find((r) => r.code === c);
      const ruleRet = rule?.status === "進場" ? rule.ret ?? null : null;
      lines.push({ key: k + c, strat: nm, code: c, name: rule?.name ?? sim?.name ?? "", rule, sim, why: reason(rule, sim, mm.find((r) => r.code === c)),
        diff: sim?.ret != null && ruleRet != null ? sim.ret - ruleRet : null });
    }
  }
  const tot = (f: (x: (typeof lines)[number]) => number | null | undefined) => lines.reduce((a, x) => a + (f(x) ?? 0), 0);
  return (
    <section className={box}>{head}
      <p className="px-4 pb-2 pt-1 text-[11px] leading-relaxed text-[#8b97ab]">
        照規則＝同一份盤中名單用 1 分 K 重播（進場那一分鐘開盤價、碰昨收 +7.5% 停損、否則收盤回補），比模擬單多扣 0.10% 滑價估計；差異＝模擬 − 規則（百分點）。
        只列至少一邊有進場的。合計：規則 <b className={tone(tot((x) => (x.rule?.status === "進場" ? x.rule.ret : null)))}>{pct(tot((x) => (x.rule?.status === "進場" ? x.rule.ret : null)))}</b>、模擬 <b className={tone(tot((x) => x.sim?.ret))}>{pct(tot((x) => x.sim?.ret))}</b>（各筆報酬相加）。
      </p>
      {lines.length ? <div className="overflow-x-auto">
        <table className="w-full min-w-[860px] text-xs">
          <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
            {["股票", "策略", "照規則", "模擬單", "差異", "原因"].map((h, i) => <th key={h} className={`whitespace-nowrap px-3 py-2 font-normal ${[2, 3, 4].includes(i) ? "text-right" : "text-left"}`}>{h}</th>)}
          </tr></thead>
          <tbody>{lines.map((x) => (
            <tr key={x.key} className="border-b border-[#1a2436]">
              <td className="whitespace-nowrap px-3 py-2 text-slate-200">{x.name} <span className="font-mono text-[#8b97ab]">{x.code}</span></td>
              <td className="whitespace-nowrap px-3">{x.strat}</td>
              <td className={`px-3 text-right font-mono ${tone(x.rule?.status === "進場" ? x.rule.ret : null)}`}>{x.rule?.status === "進場" ? pct(x.rule.ret) : <span className="font-sans text-[#7c8aa0]">{x.rule?.status ?? "沒選"}</span>}</td>
              <td className={`px-3 text-right font-mono ${tone(x.sim?.ret)}`}>{x.sim ? pct(x.sim.ret) : <span className="font-sans text-[#7c8aa0]">沒進場</span>}</td>
              <td className={`px-3 text-right font-mono ${tone(x.diff)}`}>{x.diff == null ? "—" : `${x.diff > 0 ? "+" : ""}${x.diff.toFixed(2)}`}</td>
              <td className="px-3 text-[#a3adbd]">{x.why}</td>
            </tr>))}</tbody>
        </table>
      </div> : <p className="px-4 pb-3 text-xs text-[#7c8aa0]">兩邊都沒有進場。</p>}
    </section>
  );
}
