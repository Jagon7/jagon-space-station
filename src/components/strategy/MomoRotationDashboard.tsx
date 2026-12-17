"use client";

import { useStaticJson } from "@/lib/static-json";

type Pos = Record<string, unknown>;
type Data = { start: string; cash: number; pos: Record<string, Pos>; pending: { date: string; sell: unknown[]; buy: unknown[]; free: number } | null;
  trades: Record<string, unknown>[]; nav: [string, number][]; lastRun: string; checkWeek: string; volW: number | null; volAdj: unknown[];
  bt: { verdict: string; sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null; live: string | null } | null };

const md = (d?: string) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const sg = (v: number | null | undefined, n = 1) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const show = (v: unknown) => (v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));
const label = (x: unknown) => (typeof x === "string" ? x : x && typeof x === "object" ? [("name" in x ? (x as { name: unknown }).name : ""), ("code" in x ? (x as { code: unknown }).code : "")].filter(Boolean).join(" ") || JSON.stringify(x) : String(x));

export default function MomoRotationDashboard() {
  const { data, error } = useStaticJson<Data>("momo_rotation.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const nav = data.nav ?? [];
  const last = nav.at(-1);
  const ret = last ? (last[1] - 1) * 100 : null;
  const pos = Object.entries(data.pos ?? {});
  const pd = data.pending;
  const b = data.bt;
  return (
    <div>
      <section className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["紙上淨值", last ? `${last[1].toFixed(4)}（${sg(ret, 2)}）` : "不知道"],
          ["起始日", data.start ?? "—"],
          ["持股", `${pos.length} 檔`],
          ["股票比例（波動控制）", data.volW == null ? "不知道" : `${Math.round(data.volW * 100)}%`],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
            <div className="text-[11px] text-[#7c8aa0]">{k}</div>
            <div className="font-mono text-sm text-slate-200">{v}</div>
          </div>
        ))}
      </section>

      <section className="mb-6 rounded-xl border border-[#4f8cff]/40 bg-[#0d1220] p-4">
        <div className="mb-2 text-sm font-semibold text-white">{md(data.lastRun)} 收盤後的動作（隔天開盤執行）</div>
        {pd ? (
          <div className="space-y-1 text-xs text-slate-300">
            <div>賣出：{pd.sell?.length ? pd.sell.map(label).join("、") : "無"}</div>
            <div>買進：{pd.buy?.length ? pd.buy.map(label).join("、") : "無"}</div>
            <div className="text-[#8b97ab]">空位 {pd.free} 個。只有加權、櫃買都在季線上才買新股；資料沒有記錄沒買的原因（不知道）。</div>
          </div>
        ) : <div className="text-xs text-[#7c8aa0]">沒有待執行的動作。</div>}
      </section>

      <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4">
        <div className="mb-2 text-sm font-semibold text-white">目前持股</div>
        {pos.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-xs [&_td]:px-2 [&_th]:px-2 [&_td]:whitespace-nowrap [&_th]:whitespace-nowrap [&_td:first-child]:pl-0 [&_th:first-child]:pl-0">
              <tbody className="font-mono">
                {pos.map(([code, p]) => (
                  <tr key={code} className="border-b border-[#1a2336]">
                    <td className="py-1.5 font-sans text-slate-200 whitespace-nowrap">{show(p.name)} <span className="text-[#8b97ab]">{code}</span></td>
                    {Object.entries(p).filter(([k]) => k !== "name").map(([k, v]) => <td key={k} className="px-2 text-right text-slate-300 whitespace-nowrap"><span className="text-[#7c8aa0]">{k} </span>{show(v)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="text-xs text-[#7c8aa0]">目前空手（{data.start} 起還沒有買進）。</div>}
        <div className="mt-3 text-xs text-[#8b97ab]">已完成交易：{data.trades?.length ?? 0} 筆{data.volAdj?.length ? `；波動控制調整 ${data.volAdj.length} 次` : ""}。週檢查：{data.checkWeek ?? "—"}。</div>
      </section>

      <p className="text-xs leading-relaxed text-[#8b97ab] max-w-4xl">
        規則：近 5 天內收盤創 250 日新高、在 50 日線上、收盤 ≥ 10 元、20 日均成交 ≥ 1 億；有空位而且加權、櫃買都在季線上，買 20 日漲幅最高、還沒持有的（隔天開盤買，漲停買不到換下一檔）。
        持有滿 20 個交易日，或週二收盤掉出前 20 名 → 隔天開盤賣。5 檔等權；股票比例＝min(100%, 40% ÷ 近 63 日年化波動)。
        {b && <> 回測（{b.verdict}）：夏普 {b.sharpe ?? "—"}（樣本外 {b.oosSharpe ?? "—"}）、年化 {sg(b.ann)}、最大回撤 {sg(b.mdd)}（未含 40% 波動控制）、{b.n?.toLocaleString()} 筆。</>}
        這是紙上組合，不是實際下單紀錄。
      </p>
    </div>
  );
}
