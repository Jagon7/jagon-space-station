"use client";

import { useState } from "react";
import { useStaticJson } from "@/lib/static-json";

// 疑似投信連續賣（11:30）：營運 data/flow/wap_list.json（#430），研究 docs/research/wap.md。參考資訊，不是交易訊號
type Row = { code: string; name?: string; tstat?: number | null; imb?: number | null; bars?: number | null; buy?: number | null; sell?: number | null;
  px?: number | null; chg?: number | null; trust?: number | null; trustPct?: number | null; trustNext?: number | null; trustNextPct?: number | null;
  nextDate?: string | null; hit: boolean | null; hitNext: boolean | null };
type Day = { date: string; at?: string | null; pool?: number | null; valid?: number | null; th?: number | null; rows: Row[] };
type Data = { ready: boolean; updatedAt: string | null; th: number | null; days: Day[]; nVerified: number; hitRate: number | null; nVerifiedNext: number; hitRateNext: number | null };

const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: d }));
const sg = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const lots = (v: number | null | undefined, pct: number | null | undefined, wait: string) =>
  v == null ? <span className="text-[#8b97ab]">{wait}</span> : <span className={v < 0 ? "text-[#22c55e]" : "text-[#f05252]"}>{v > 0 ? "+" : ""}{num(v, 0)}{pct != null ? <span className="ml-1 text-[10px] text-[#7c8aa0]">{sg(pct, 1)}</span> : null}</span>;

export default function WapSection() {
  const { data, error } = useStaticJson<Data>("wap_list.json");
  const [di, setDi] = useState(0);
  if (error) return <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-xs text-[#7c8aa0]">疑似投信連續賣：資料讀取失敗（不知道）</section>;
  if (!data) return null;
  const d = data.days[Math.min(di, Math.max(data.days.length - 1, 0))];
  return (
    <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220]">
      <div className="px-4 pt-3 pb-2">
        <div className="text-sm font-semibold text-white">疑似投信連續賣（11:30）<span className="ml-2 rounded bg-[#64748b]/25 px-1.5 py-px text-[10px] font-normal text-[#94a3b8]">參考資訊，不是交易訊號</span></div>
        <div className="text-[11px] text-[#8b97ab]">
          盤中看不到是誰下單。這份名單是用「每 5 分鐘都穩定站在賣方」的成交型態（t 值越大越穩定）推測投信在拆單賣，晚上 22:00 再用證交所公布的投信買賣超驗證當天和隔天。
          研究的樣本外準確度 AUC 約 0.69～0.72；偵測到之後順勢做並不賺錢，所以只當參考（docs/research/wap.md）。
          {data.hitRate != null ? ` 已驗證 ${data.nVerified} 檔：當天投信真的賣 ${data.hitRate}%` : ""}
          {data.hitRateNext != null ? `、隔天繼續賣 ${data.hitRateNext}%（${data.nVerifiedNext} 檔）。` : data.hitRate != null ? "。" : ""}
        </div>
      </div>
      {!data.ready || !d ? (
        <div className="px-4 pb-3 text-xs text-[#7c8aa0]">還沒有名單：營運每天 11:30 產生，22:00 補上投信實際買賣超。第一份預計 12/18 11:30 出來，之後這裡會自動顯示。</div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 border-t border-[#243247] px-4 py-2 text-xs">
            <select value={di} onChange={(e) => setDi(Number(e.target.value))} className="rounded border border-[#243247] bg-[#0d1220] px-2 py-1 font-mono text-slate-200">
              {data.days.map((x, i) => <option key={x.date} value={i}>{x.date}</option>)}
            </select>
            <span className="text-[#8b97ab]">{d.at ? `${d.at} 判斷` : ""}{d.valid != null && d.pool != null ? `・股池 ${d.pool} 檔、有效 ${d.valid} 檔` : ""}{d.th != null ? `・門檻 t ≥ ${d.th}` : ""}</span>
          </div>
          {d.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-xs">
                <thead className="text-[#8b97ab]"><tr className="border-b border-[#1a2436]">
                  {["股票", "t 值", "買賣失衡", "主動買／賣（億）", "11:30 價／漲跌", "投信當天（張，佔量）", "投信隔天", "命中"].map((h) => <th key={h} className="px-3 py-2 text-left font-normal">{h}</th>)}
                </tr></thead>
                <tbody>{d.rows.map((r) => (
                  <tr key={r.code} className="border-b border-[#1a2436]">
                    <td className="px-3 py-2 text-slate-200">{r.name ?? r.code} <span className="font-mono text-[#8b97ab]">{r.code}</span></td>
                    <td className="px-3 py-2 font-mono">{num(r.tstat)}</td>
                    <td className="px-3 py-2 font-mono">{num(r.imb)}</td>
                    <td className="px-3 py-2 font-mono">{num(r.buy)}／{num(r.sell)}</td>
                    <td className="px-3 py-2 font-mono">{num(r.px)}<span className={`ml-1 ${r.chg == null ? "" : r.chg > 0 ? "text-[#f05252]" : "text-[#22c55e]"}`}>{sg(r.chg)}</span></td>
                    <td className="px-3 py-2 font-mono">{lots(r.trust, r.trustPct, "22:00 後")}</td>
                    <td className="px-3 py-2 font-mono">{lots(r.trustNext, r.trustNextPct, r.nextDate ? `${r.nextDate} 22:00 後` : "隔天 22:00 後")}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.hit == null ? "—" : r.hit ? <span className="text-[#4ade80]">當天有賣</span> : <span className="text-[#94a3b8]">當天沒賣</span>}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔：這天 11:30 沒有股票達到門檻。</div>}
        </>
      )}
    </section>
  );
}
