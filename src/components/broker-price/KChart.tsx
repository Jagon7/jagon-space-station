"use client";

import { useStaticJson } from "@/lib/static-json";
import type { Flow } from "./branchFlow";

type Bar = [string, number, number, number, number, number]; // 日期, 開, 高, 低, 收, 量(張)

const N = 120;

/** 日 K（站內每日收盤資料，最近 120 天）＋5／20 日線＋成交量；下方同一個日期軸畫所選分點的每日淨買賣超柱與累計線 */
export default function KChart({ code, date, flow, flowMsg }: { code: string; date: string; flow?: Flow | null; flowMsg?: string | null }) {
  const { data: g, error: gErr } = useStaticJson<Record<string, Bar[]>>(`ohlc/${code.slice(0, 2)}.json`);
  const data = g ? g[code] ?? null : null;
  const error = gErr || (!!g && !g[code]);
  if (error) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">站內沒有 {code} 的日 K（不知道）</div>;
  if (!data) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">日 K 載入中…</div>;
  const end = data.findIndex((b) => b[0] > date);
  const upto = end === -1 ? data : data.slice(0, end);
  const bars = upto.slice(-N);
  if (!bars.length) return <div className="px-3 py-6 text-center text-xs text-[#7c8aa0]">沒有 {date} 以前的日 K</div>;
  const W = 600, H = 200, VH = 50, FH = flow ? 110 : 0, gap = 8, pad = 4;
  const hi = Math.max(...bars.map((b) => b[2])), lo = Math.min(...bars.map((b) => b[3]));
  const vmax = Math.max(...bars.map((b) => b[5]), 1);
  const bw = (W - pad * 2) / bars.length;
  const x = (i: number) => pad + bw * (i + 0.5);
  const y = (v: number) => pad + ((hi - v) / (hi - lo || 1)) * (H - pad * 2);
  const off = upto.length - bars.length;
  const ma = (n: number) => bars.map((_, i) => {
    const k = off + i;
    if (k + 1 < n) return null;
    let s = 0;
    for (let j = k - n + 1; j <= k; j++) s += upto[j][4];
    return s / n;
  });
  const line = (v: (number | null)[], yy: (n: number) => number) => v.map((m, i) => (m == null ? "" : `${i && v[i - 1] != null ? "L" : "M"}${x(i)},${yy(m)}`)).join("");
  const last = bars[bars.length - 1];
  const hit = last[0] === date;
  const vTop = H + gap, fTop = vTop + VH + gap;

  // 分點：每根 K 對應的淨買賣超；累計從資料起點（flow.from）加總
  const fl: { net: number | null; cum: number | null }[] = [];
  let total = 0;
  if (flow) {
    const firstVisible = bars[0][0];
    let cum = 0;
    for (const [d, v] of flow.byDate) if (d < firstVisible && d >= flow.from) cum += v ?? 0;
    for (const b of bars) {
      if (b[0] < flow.from) { fl.push({ net: null, cum: null }); continue; }
      const v = flow.byDate.has(b[0]) ? flow.byDate.get(b[0])! : flow.mode === "api" ? 0 : null;
      cum += v ?? 0;
      fl.push({ net: v, cum });
    }
    for (const [d, v] of flow.byDate) if (d <= date) total += v ?? 0;
  }
  const fmx = Math.max(1, ...fl.map((f) => Math.abs(f.net ?? 0)));
  const cvals = fl.map((f) => f.cum).filter((c): c is number => c != null);
  const cmin = Math.min(0, ...cvals), cmax = Math.max(0, ...cvals);
  const fMid = fTop + FH / 2;
  const cy = (v: number) => fTop + 4 + ((cmax - v) / (cmax - cmin || 1)) * (FH - 8);

  return (
    <div className="px-2 pb-2">
      <div className="flex flex-wrap items-baseline gap-x-3 px-1 py-1 text-[11px] text-[#8b97ab]">
        <span>{last[0]} 收 <span className="font-mono text-slate-200">{last[4]}</span></span>
        <span>開 {last[1]}・高 {last[2]}・低 {last[3]}・量 {last[5].toLocaleString("zh-TW")} 張</span>
        <span className="text-[#f59e0b]">5 日線</span><span className="text-[#4f8cff]">20 日線</span>
        {!hit && <span className="text-[#f59e0b]">站內還沒有 {date} 的日 K，最後一根是 {last[0]}</span>}
      </div>
      <svg viewBox={`0 0 ${W} ${fTop + FH + 2}`} className="w-full" role="img" aria-label={`${code} 日 K${flow ? `與 ${flow.label} 每日買賣超` : ""}`}>
        {bars.map((b, i) => {
          const up = b[4] >= b[1], col = up ? "#f05252" : "#22c55e";
          return (
            <g key={b[0]}>
              <line x1={x(i)} x2={x(i)} y1={y(b[2])} y2={y(b[3])} stroke={col} strokeWidth={1} />
              <rect x={x(i) - bw * 0.35} width={bw * 0.7} y={y(Math.max(b[1], b[4]))} height={Math.max(1, Math.abs(y(b[1]) - y(b[4])))} fill={col} />
              <rect x={x(i) - bw * 0.35} width={bw * 0.7} y={vTop + VH * (1 - b[5] / vmax)} height={VH * (b[5] / vmax)} fill={col} opacity={0.5} />
            </g>
          );
        })}
        <path d={line(ma(5), y)} fill="none" stroke="#f59e0b" strokeWidth={1.2} />
        <path d={line(ma(20), y)} fill="none" stroke="#4f8cff" strokeWidth={1.2} />
        {flow && (
          <g>
            <rect x={0} y={fTop} width={W} height={FH} fill="#0a0f1a" />
            <line x1={0} x2={W} y1={fMid} y2={fMid} stroke="#243247" />
            {fl.map((f, i) => f.net == null || f.net === 0 ? null : (
              <rect key={bars[i][0]} x={x(i) - bw * 0.35} width={bw * 0.7} y={f.net > 0 ? fMid - (f.net / fmx) * (FH / 2 - 4) : fMid}
                height={Math.max(1, (Math.abs(f.net) / fmx) * (FH / 2 - 4))} fill={f.net > 0 ? "#f05252" : "#22c55e"} opacity={0.85}>
                <title>{`${bars[i][0]} ${flow.label} 淨 ${Math.round(f.net)} 張`}</title>
              </rect>
            ))}
            <path d={line(fl.map((f) => f.cum), cy)} fill="none" stroke="#e5e7eb" strokeWidth={1.3} />
            <text x={6} y={fTop + 12} fontSize={10} fill="#cbd5e1">{flow.label} 每日淨買賣超（柱）・累計（白線）</text>
          </g>
        )}
        {hit && <line x1={x(bars.length - 1)} x2={x(bars.length - 1)} y1={0} y2={fTop + FH} stroke="#94a3b8" strokeDasharray="3 3" strokeWidth={0.8} />}
      </svg>
      {flow ? (
        <p className="px-1 text-[10px] leading-relaxed text-[#7c8aa0]">
          <span className="text-slate-300">{flow.label}</span>：{flow.from} 起累計
          <span className={`ml-1 font-mono ${total > 0 ? "text-[#f05252]" : total < 0 ? "text-[#22c55e]" : ""}`}>{total > 0 ? "+" : ""}{Math.round(total).toLocaleString("zh-TW")} 張</span>。
          累計從 {flow.from} 起加總，<b>不是實際庫存</b>（之前買的不知道）。{flow.note}
        </p>
      ) : flowMsg ? <p className="px-1 text-[10px] leading-relaxed text-[#7c8aa0]">{flowMsg}</p> : null}
    </div>
  );
}

export function useDayBar(code: string | null, date: string): Bar | null {
  const { data } = useStaticJson<Record<string, Bar[]>>(code && /^[0-9A-Z]{4,6}$/.test(code) ? `ohlc/${code.slice(0, 2)}.json` : null);
  return (code && data?.[code]?.find((b) => b[0] === date)) || null;
}
