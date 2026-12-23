"use client";

import { useStaticJson } from "@/lib/static-json";

type Bar = [string, number, number, number, number, number]; // 日期, 開, 高, 低, 收, 量(張)

/** 日 K（站內每日收盤資料，最近 60 天）＋5／20 日線＋成交量；標出 CSV 的日期 */
export default function KChart({ code, date }: { code: string; date: string }) {
  const { data, error } = useStaticJson<Bar[]>(`ohlc/${code}.json`);
  if (error) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">站內沒有 {code} 的日 K（不知道）</div>;
  if (!data) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">日 K 載入中…</div>;
  const end = data.findIndex((b) => b[0] > date);
  const bars = (end === -1 ? data : data.slice(0, end)).slice(-60);
  if (!bars.length) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">沒有 {date} 以前的日 K</div>;
  const W = 600, H = 220, VH = 60, pad = 4;
  const hi = Math.max(...bars.map((b) => b[2])), lo = Math.min(...bars.map((b) => b[3]));
  const vmax = Math.max(...bars.map((b) => b[5]), 1);
  const bw = (W - pad * 2) / bars.length;
  const y = (v: number) => pad + ((hi - v) / (hi - lo || 1)) * (H - pad * 2);
  const ma = (n: number) => bars.map((_, i) => {
    const all = data.slice(0, data.indexOf(bars[i]) + 1).slice(-n);
    return all.length < n ? null : all.reduce((a, b) => a + b[4], 0) / n;
  });
  const line = (v: (number | null)[]) => v.map((m, i) => (m == null ? "" : `${i && v[i - 1] != null ? "L" : "M"}${pad + bw * (i + 0.5)},${y(m)}`)).join("");
  const last = bars[bars.length - 1];
  const hit = last[0] === date;
  return (
    <div className="px-2 pb-2">
      <div className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-[11px] text-[#8b97ab]">
        <span>{last[0]} 收 <span className="font-mono text-slate-200">{last[4]}</span></span>
        <span>開 {last[1]}・高 {last[2]}・低 {last[3]}・量 {last[5].toLocaleString("zh-TW")} 張</span>
        <span className="text-[#f59e0b]">5 日線</span><span className="text-[#4f8cff]">20 日線</span>
        {!hit && <span className="text-[#f59e0b]">站內還沒有 {date} 的日 K，最後一根是 {last[0]}</span>}
      </div>
      <svg viewBox={`0 0 ${W} ${H + VH + 6}`} className="w-full" role="img" aria-label={`${code} 日 K`}>
        {bars.map((b, i) => {
          const x = pad + bw * (i + 0.5), up = b[4] >= b[1], col = up ? "#f05252" : "#22c55e";
          return (
            <g key={b[0]}>
              <line x1={x} x2={x} y1={y(b[2])} y2={y(b[3])} stroke={col} strokeWidth={1} />
              <rect x={x - bw * 0.35} width={bw * 0.7} y={y(Math.max(b[1], b[4]))} height={Math.max(1, Math.abs(y(b[1]) - y(b[4])))} fill={col} />
              <rect x={x - bw * 0.35} width={bw * 0.7} y={H + 6 + VH * (1 - b[5] / vmax)} height={VH * (b[5] / vmax)} fill={col} opacity={0.6} />
            </g>
          );
        })}
        <path d={line(ma(5))} fill="none" stroke="#f59e0b" strokeWidth={1.2} />
        <path d={line(ma(20))} fill="none" stroke="#4f8cff" strokeWidth={1.2} />
        {hit && <line x1={pad + bw * (bars.length - 0.5)} x2={pad + bw * (bars.length - 0.5)} y1={0} y2={H + VH + 6} stroke="#94a3b8" strokeDasharray="3 3" strokeWidth={0.8} />}
      </svg>
    </div>
  );
}

export function useDayBar(code: string | null, date: string): Bar | null {
  const { data } = useStaticJson<Bar[]>(code && /^[0-9A-Z]{4,6}$/.test(code) ? `ohlc/${code}.json` : null);
  return data?.find((b) => b[0] === date) ?? null;
}
