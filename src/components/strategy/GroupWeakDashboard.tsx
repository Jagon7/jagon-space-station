"use client";

import { useStaticJson } from "@/lib/static-json";
import { byPreview, lowCount, lowText, ScoreCell, scoreNote, usePreviewRank } from "./previewRank";

type C = { code: string; name: string; mk: string; close: number; ret: number; valYi: number; group: string; leader: string; leaderName: string;
  nLU: number; breadth: number; corr: number; stop: number; noShort: boolean; disposed: boolean };
type Data = { updatedAt: string; asof: string; next: string; rule?: { corr?: number }; cand: C[]; all: C[] };
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;

export default function GroupWeakDashboard() {
  const { data, error } = useStaticJson<Data>("group_weak.json");
  const rank = usePreviewRank("gWeak", data?.next);
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const cand = byPreview(data.cand, rank);
  const nLow = lowCount(data.cand, rank);
  const ex = data.all.filter((c) => c.noShort || c.disposed);
  return (
    <div>
      <section className="mb-6 rounded-xl border border-[#7c3aed]/50 bg-[#0d1220] p-4">
        <div className="mb-1 text-sm font-semibold text-white">{md(data.next)} 放空候選（{md(data.asof)} 收盤，{cand.length} 檔）</div>
        <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">
          2026-12-19 起：09:00 開盤在昨收～+3%（開平～開高 3%）才做，<b className="text-white">09:20 市價放空</b>；09:20 前已碰到停損價（昨收 +7.5%）就不做；收盤回補，漲到停損價就回補。研究比較各分鐘進場，09:20 前後最穩（docs/research/dt_besttime.md）。
        </p>
        {nLow > 0 && <p className="mb-1 text-[11px] text-[#7c8aa0]">{lowText(nLow)}</p>}
        {cand.length ? (
          <div className="overflow-x-auto">
            <p className="mb-1 text-[11px] text-[#7c8aa0]">{scoreNote(rank)}</p>
            <table className="w-full text-xs">
              <thead className="text-[#7c8aa0]">
                <tr className="border-b border-[#243247]">
                  <th className="py-1.5 text-left font-normal">股票</th><th className="text-right font-normal">分數</th><th className="text-left font-normal">族群：強勢股漲停帶動</th>
                  <th className="text-right font-normal">昨收（掛單價）</th><th className="text-right font-normal">昨漲</th><th className="text-right font-normal">走勢相關</th>
                  <th className="text-right font-normal">停損</th><th className="text-right font-normal">成交（億）</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                {cand.map((c) => (
                  <tr key={c.code} className="border-b border-[#1a2336]">
                    <td className="py-1.5 font-sans whitespace-nowrap"><span className="text-slate-200">{c.name}</span><span className="ml-1.5 text-[#8b97ab]">{c.code}</span></td>
                    <ScoreCell code={c.code} rank={rank} />
                    <td className="font-sans text-slate-300 whitespace-nowrap">{c.group}：{c.leaderName}{c.nLU > 1 && <span className="text-[#8b97ab]">（族群 {c.nLU} 檔漲停）</span>}</td>
                    <td className="text-right text-slate-200">{c.close}</td>
                    <td className="text-right text-[#f05252]">+{c.ret.toFixed(1)}%</td>
                    <td className="text-right text-slate-300">{c.corr.toFixed(2)}</td>
                    <td className="text-right text-[#f05252]">{c.stop}</td>
                    <td className="text-right text-[#8b97ab]">{c.valYi}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <span className="text-xs text-[#7c8aa0]">0 檔：{nLow ? "候選的分數都低於門檻" : "明天沒有候選"}。</span>}
        {ex.length > 0 && <p className="mt-2 text-[11px] text-[#7c8aa0]">不列（暫停先賣後買／處置中）：{ex.map((c) => c.name).join("、")}</p>}
      </section>
      <p className="text-xs leading-relaxed text-[#8b97ab] max-w-4xl">
        規則：同族群（MoneyDJ 產業分類併寬，一檔可屬多個族群）有股票收漲停＝強勢股；同族群、前 60 天日報酬相關 ≥ {data.rule?.corr ?? "不知道"}、今天漲 +2%～+9%（被帶上去、沒漲停）、成交 ≥ 5,000 萬＝弱勢股；
        明天開平～開高 3% 才做、09:20 市價空（2026-12-19 起，原本開盤空）、收盤補，停損昨收 +7.5%。回測（09:20 空，2026-12-25 重跑）夏普 1.98、每筆 +0.35%、勝率 60%、最大回撤 −11.8%；2012-18／2019-22／2023 起每筆 +0.67%／+0.27%／+0.30%、夏普 1.94／1.84／2.35。
        盤中版（強勢股鎖漲停當下空最弱股）回測是虧的，弱勢股當下常會補漲，所以只做隔天開盤版。
      </p>
    </div>
  );
}
