"use client";

import { useStaticJson } from "@/lib/static-json";

type C = { code: string; name: string; close: number; ret: number; rank: number; turnover: number; dt: number | null; valYi: number; tier: "A" | "B";
  hiLo: number; hiHi: number; gapMax: number; stopCap: number };
type Data = { asof: string; next: string; cand: C[]; backtest: { A: { avg: number; n: number; win: number }; B: { avg: number; n: number; win: number };
  all: { avg: number; n: number; win: number; t: number }; period: string } };
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;

/** 散戶擁擠＋早盤力竭反轉（build_exhaust.py → exhaust.json）：明天的候選與打法 */
export default function ExhaustSection() {
  const { data } = useStaticJson<Data>("exhaust.json");
  if (!data) return null;
  const bt = data.backtest;
  return (
    <section className="mb-6 rounded-xl border border-[#0891b2]/50 bg-[#0d1220] p-4">
      <div className="mb-1 text-sm font-semibold text-white">散戶擁擠＋早盤力竭反轉：{md(data.next)} 候選（{md(data.asof)} 收盤）</div>
      <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">
        不要開盤就空（2025/6 起開盤空已不賺）；開高 ≥ 3% 整天不做。09:00～10:00 開盤後拉高 ≥ 2%、最高在下面的區間（+3%～+9%），之後第一根 5 分 K 收盤跌破前一根 5 分 K 最低 → 放空（盤中即時推 Telegram）；
        停損＝當天最高（最多昨收 +7.5%）、13:25 前回補。1 分 K 回測 {bt.period}：每筆 +{bt.all.avg}%、勝率 {bt.all.win}%、{bt.all.n.toLocaleString()} 筆（散戶擁擠 +{bt.A.avg}%、高週轉 +{bt.B.avg}%）。
      </p>
      {data.cand.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-[#7c8aa0]">
              <tr className="border-b border-[#243247]">
                <th className="py-1.5 text-left font-normal">股票</th><th className="text-left font-normal">類型</th><th className="text-right font-normal">昨收</th>
                <th className="text-right font-normal">開高超過不做</th><th className="text-right font-normal">最高要到</th><th className="text-right font-normal">停損上限</th>
                <th className="text-right font-normal">週轉率</th><th className="text-right font-normal">當沖比</th><th className="text-right font-normal">成交（億）</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {data.cand.map((c) => (
                <tr key={c.code} className="border-b border-[#1a2336]">
                  <td className="py-1.5 font-sans whitespace-nowrap"><span className="text-slate-200">{c.name}</span><span className="ml-1.5 text-[#8b97ab]">{c.code}</span></td>
                  <td className={`font-sans ${c.tier === "A" ? "text-[#0891b2]" : "text-[#8b97ab]"}`}>{c.tier === "A" ? "散戶擁擠" : "高週轉"}</td>
                  <td className="text-right text-slate-300">{c.close}</td>
                  <td className="text-right text-[#f59e0b]">{c.gapMax}</td>
                  <td className="text-right text-slate-300 whitespace-nowrap">{c.hiLo}～{c.hiHi}</td>
                  <td className="text-right text-[#f05252]">{c.stopCap}</td>
                  <td className="text-right text-slate-300">第 {c.rank} 名 {c.turnover}%</td>
                  <td className="text-right text-slate-300">{c.dt ?? "—"}%</td>
                  <td className="text-right text-[#8b97ab]">{c.valYi}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <span className="text-xs text-[#7c8aa0]">明天沒有候選。</span>}
    </section>
  );
}
