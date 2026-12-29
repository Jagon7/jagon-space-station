"use client";

import { useStaticJson } from "@/lib/static-json";

type BT = { name: string; parts: string[]; perDay: (number | null)[]; win: number; rule: string; note?: string };
type Ev = { kind: string; m: number; dir: number; px: number; pts?: number; why?: string };
type Day = { d: string; branch: string; plan: string | null; orh: number; orl: number; atr: number; pnl: number | null; best: string | null; right: boolean | null;
  bo: number | null; mr: number | null; scalpPts: number | null; scalpN: number | null; scalp: Ev[] };
type Night = { d: string; orh?: number; orl?: number; w?: number; last?: number; skip?: string; fNet?: { tx: number; mtx: number } };
type Data = { updatedAt: string; backtest: Record<string, BT>; days: Day[]; nights: Night[] };

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const pts = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${Math.round(v).toLocaleString()}`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const hm = (m: number) => { const t = 8 * 60 + 45 + m; return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
const PLAN: Record<string, string> = { BO: "突破", MR: "均值回歸" };

export default function TxDaytradeDashboard() {
  const { data, error } = useStaticJson<Data>("tx_daytrade.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const today = data.days[0];
  return (
    <div>
      <div className="mb-6 grid gap-3 lg:grid-cols-3">
        {Object.entries(data.backtest).map(([k, b]) => (
          <div key={k} className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
            <div className="mb-2 text-sm font-semibold text-white">{b.name}</div>
            <div className="mb-2 flex flex-wrap gap-x-3 gap-y-1 font-mono text-xs">
              {b.parts.map((p, i) => <span key={p} className="text-[#8b97ab]">{p} <span className={tone(b.perDay[i])}>{pts(b.perDay[i])}</span></span>)}
            </div>
            <div className="mb-2 text-[11px] text-[#7c8aa0]">每天平均點數（大台、每筆扣 3 點）・勝率約 {b.win}%</div>
            {b.note && <div className="mb-2 text-[11px] text-[#d4a72c]">{b.note}</div>}
            <p className="text-xs leading-relaxed text-slate-300">{b.rule}</p>
          </div>
        ))}
      </div>

      {today && (
        <section className="mb-6 rounded-xl border border-[#243247] bg-[#0d1220] p-4">
          <div className="mb-2 text-sm font-semibold text-white">最近一天：{md(today.d)} 判斷 {today.plan ? PLAN[today.plan] : "不做"}（分支 {today.branch}）</div>
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
            <span>開盤區間 <span className="font-mono text-slate-300">{today.orl.toLocaleString()}～{today.orh.toLocaleString()}</span></span>
            <span>ATR20 <span className="font-mono text-slate-300">{Math.round(today.atr)}</span></span>
            <span>2:1 停損／停利 <span className="font-mono text-slate-300">{Math.round(today.atr * 0.4)}／{Math.round(today.atr * 0.8)} 點</span></span>
            {today.pnl != null && <span>型態單結果 <span className={`font-mono ${tone(today.pnl)}`}>{pts(today.pnl)}</span></span>}
          </div>
          {today.scalp.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {today.scalp.map((e, i) => (
                <span key={i} className="rounded border border-[#243247] bg-[#0b1020] px-2 py-0.5 font-mono text-xs text-slate-300">
                  {e.kind === "signal" ? `${hm(e.m + 1)} ${e.dir > 0 ? "做多" : "做空"} ≈${Math.round(e.px)}` : `${hm(e.m)} ${e.why} ${pts(e.pts)}`}
                </span>
              ))}
            </div>
          )}
        </section>
      )}

      <h2 className="mb-3 text-base font-semibold text-white">每日紀錄</h2>
      <div className="mb-8 overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
        <table className="w-full text-xs">
          <thead className="text-[#7c8aa0]">
            <tr className="border-b border-[#243247]">
              <th className="px-3 py-2 text-left font-normal">日期</th><th className="text-left font-normal">09:15 判斷</th>
              <th className="text-right font-normal">型態單</th><th className="text-right font-normal">突破／回歸（事後）</th><th className="text-right font-normal">判斷對</th>
              <th className="px-3 text-right font-normal">2:1 筆數／點數</th>
            </tr>
          </thead>
          <tbody className="font-mono">
            {data.days.map((r) => (
              <tr key={r.d} className="border-b border-[#1a2336]">
                <td className="px-3 py-1.5 text-slate-300">{md(r.d)}</td>
                <td className="font-sans text-slate-300">{r.plan ? PLAN[r.plan] : "不做"}<span className="ml-1 text-[10px] text-[#7c8aa0]">{r.branch}</span></td>
                <td className={`text-right ${tone(r.pnl)}`}>{pts(r.pnl)}</td>
                <td className="text-right text-[#8b97ab]">{pts(r.bo)}／{pts(r.mr)}</td>
                <td className="text-right">{r.right == null ? "—" : r.right ? <span className="text-[#f05252]">✓</span> : <span className="text-[#475569]">✗</span>}</td>
                <td className={`px-3 text-right ${tone(r.scalpPts)}`}>{r.scalpN == null ? "—" : `${r.scalpN} 筆 ${pts(r.scalpPts)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {data.nights.length > 0 && (
        <>
          <h2 className="mb-3 text-base font-semibold text-white">夜盤：美股開盤區間、外資夜盤增減</h2>
          <div className="mb-6 flex flex-wrap gap-2">
            {data.nights.map((n) => (
              <span key={n.d} className="rounded border border-[#243247] bg-[#0d1220] px-2.5 py-1 font-mono text-xs text-slate-300">
                {md(n.d)} 晚{n.skip && <span className="ml-1 text-[#8b97ab]">（{n.skip}）</span>}
                {n.orl != null && n.orh != null && <> 區間 {n.orl.toLocaleString()}～{n.orh.toLocaleString()}（{Math.round(n.w ?? 0)} 點）</>}
                {n.fNet && <span className={`ml-1.5 ${tone(n.fNet.tx + n.fNet.mtx / 4)}`}>外資 台指 {pts(n.fNet.tx)}・小台 {pts(n.fNet.mtx)} 口</span>}
              </span>
            ))}
          </div>
        </>
      )}
      <p className="text-xs leading-relaxed text-[#8b97ab] max-w-4xl">
        09:15 型態判斷推 LINE；2:1 的每個進場與出場、早盤力竭反轉等盤中即時訊號只推 Telegram（不佔 LINE 額度）。永豐 API 只查行情、不會下單。
        回測 2020/3～2026/11，即時版每分鐘用已收完的 1 分 K 重跑同一套程式，歷史 1,614 天重播與回測完全一致。
      </p>
    </div>
  );
}
