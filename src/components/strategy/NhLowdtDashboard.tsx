"use client";

import { useStaticJson } from "@/lib/static-json";

type Pos = { code: string; name?: string; entryDate?: string; entry?: number; stop?: number; expire?: string; last?: number; ret?: number; day?: number };
type Cand = { code: string; name?: string; close?: number; valueYi?: number; dtRatio?: number; note?: string };
type Data = {
  ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; cand: Cand[]; pos: Pos[]; trades: Record<string, unknown>[];
  bt: { verdict: string; sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null; live: string | null } | null;
};

const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: d }));
const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const show = (v: unknown) => (v == null ? "—" : typeof v === "number" ? num(v) : String(v));

export default function NhLowdtDashboard() {
  const { data, error } = useStaticJson<Data>("nh_lowdt.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const b = data.bt;
  return (
    <div className="space-y-6">
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        {[
          ["回測夏普", b?.sharpe?.toFixed(2) ?? "不知道"],
          ["樣本外夏普", b?.oosSharpe?.toFixed(2) ?? "不知道"],
          ["年化", b?.ann == null ? "不知道" : sg(b.ann, 1)],
          ["最大回撤", b?.mdd == null ? "不知道" : `${b.mdd.toFixed(1)}%`],
          ["回測筆數", b?.n == null ? "不知道" : String(b.n)],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
            <div className="text-[11px] text-[#7c8aa0]">{k}</div>
            <div className="font-mono text-sm text-slate-200">{v}</div>
          </div>
        ))}
      </section>
      <p className="text-[11px] text-[#8b97ab]">狀態：{b?.live ?? "不知道"}。回測數字是沒有停損的版本；停損 −12% 的版本夏普 0.94、最大回撤 −31.6%（docs/research/sw_nh_lowdt.md）。</p>

      {!data.ready ? (
        <section className={`${box} p-6 text-center text-sm text-[#8b97ab]`}>
          還沒有試行資料：每天的名單和持倉由營運產生（data/strategy/nh_lowdt_live.json），開始跑之後這裡會自動顯示。
        </section>
      ) : (
        <>
          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">
              當天名單（{data.asof ?? "—"} 收盤訊號{data.next ? `，${data.next} 開盤買` : ""}）
            </div>
            {data.cand.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-xs">
                  <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
                    {["股票", "收盤", "20 日均成交（億）", "當沖比", "備註"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                  </tr></thead>
                  <tbody>{data.cand.map((c) => (
                    <tr key={c.code} className="border-b border-[#1a2436]">
                      <td className="px-3 py-2 text-slate-200">{c.name ?? c.code} <span className="font-mono text-[#8b97ab]">{c.code}</span></td>
                      <td className="px-3 py-2 font-mono">{num(c.close)}</td>
                      <td className="px-3 py-2 font-mono">{num(c.valueYi, 1)}</td>
                      <td className="px-3 py-2 font-mono">{c.dtRatio == null ? "—" : `${num(c.dtRatio, 1)}%`}</td>
                      <td className="px-3 py-2 text-[#a3adbd]">{c.note ?? "—"}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔：當天沒有符合條件的股票。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">持倉（{data.pos.length} 檔）</div>
            {data.pos.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-xs">
                  <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
                    {["股票", "進場日", "進場價", "停損價（−12%）", "賣出日（第 21 天 09:00 開盤賣）", "最新價", "報酬", "第幾天"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                  </tr></thead>
                  <tbody>{data.pos.map((p) => (
                    <tr key={`${p.code}-${p.entryDate}`} className="border-b border-[#1a2436]">
                      <td className="px-3 py-2 text-slate-200">{p.name ?? p.code} <span className="font-mono text-[#8b97ab]">{p.code}</span></td>
                      <td className="px-3 py-2 font-mono">{p.entryDate ?? "—"}</td>
                      <td className="px-3 py-2 font-mono">{num(p.entry)}</td>
                      <td className="px-3 py-2 font-mono text-[#22c55e]">{num(p.stop)}</td>
                      <td className="px-3 py-2 font-mono">{p.expire ?? "不知道"}</td>
                      <td className="px-3 py-2 font-mono">{num(p.last)}</td>
                      <td className={`px-3 py-2 font-mono ${tone(p.ret)}`}>{sg(p.ret)}</td>
                      <td className="px-3 py-2 font-mono">{p.day ?? "—"}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">目前沒有持倉。</div>}
          </section>

          {data.trades.length ? (
            <section className={box}>
              <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">已出場（最近 {data.trades.length} 筆）</div>
              <div className="overflow-x-auto px-4 pb-3 text-xs text-[#a3adbd] space-y-1">
                {data.trades.map((t, i) => <div key={i} className="font-mono whitespace-nowrap">{Object.entries(t).map(([k, v]) => `${k} ${show(v)}`).join("・")}</div>)}
              </div>
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
