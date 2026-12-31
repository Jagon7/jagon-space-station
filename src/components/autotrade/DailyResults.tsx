"use client";

import { useEffect, useMemo, useState } from "react";
import { Kpi, KpiRow } from "@/components/data-ui";
import { API, box, money, px, tone } from "./shared";
import RuleCompare from "./RuleCompare";

// 每日結果：scripts/autotrade_daily.py 收盤後送進 workers/live（?days=1 日期清單、?day= 一天的明細＋1 分 K）。和即時部位同一組密碼。
type Sum = { n: number; win: number; pnl: number; ret: number | null; amount: number; stops: number; open: number; fills?: number; odd?: number; adj?: number };
type Row = { strat: string; code: string; name: string; qty: number; covered: number; entry: number; exit: number | null; in: [string, string]; out: [string, string] | null;
  amount: number; stop: number | null; why: string | null; pnl: number | null; ret: number | null; fills: [number, "S" | "B", number, number][] };
type Chart = { prev: number | null; bars: [number, number, number, number, number][]; vwap: (number | null)[]; vol: number };
type Miss = { strat: string; code: string; name: string; why: string; kind?: string };
type Day = { date: string; mode: string; cost: number; rows: Row[]; skips: Miss[]; pool?: Miss[]; strats?: string[]; charts: Record<string, Chart>; sum: Sum };

const pct = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const clock = (m: number) => `${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const span = (t: [string, string] | null) => (!t ? "—" : t[0] === t[1] ? t[0] : `${t[0]}～${t[1].slice(3)}`);

/** 相對昨收的漲跌幅 */
const chg = (p: number | null | undefined, prev: number | null) => (p == null || !prev ? null : (p / prev - 1) * 100);
const axisPct = (v: number | null) => (v == null ? "" : Math.abs(v) < 1e-6 ? "0%" : `${v > 0 ? "+" : ""}${+v.toFixed(1)}%`);
const ink = (v: number | null) => (!v || Math.abs(v) < 1e-6 ? "#8b97ab" : v > 0 ? "#f87171" : "#4ade80");
/** 價格（漲跌幅） */
function P({ p, prev }: { p: number | null; prev: number | null }) {
  const v = chg(p, prev);
  return <>{px(p)}{v != null && <span style={{ color: ink(v) }}>（{pct(v)}）</span>}</>;
}

/** 同一分鐘同方向的成交合成一點 */
function marks(rows: Row[]) {
  const g = new Map<string, { t: number; side: "S" | "B"; v: number; q: number; strat: string }>();
  for (const r of rows) for (const [t, side, p, q] of r.fills) {
    const k = `${r.strat}${Math.floor(t / 60)}${side}`, o = g.get(k) ?? { t: 0, side, v: 0, q: 0, strat: r.strat };
    o.t += (t / 60 - 540) * q; o.v += p * q; o.q += q; g.set(k, o);
  }
  return [...g.values()].map((o) => ({ m: o.t / o.q, side: o.side, p: o.v / o.q, q: o.q, strat: o.strat }));
}

function IntradayChart({ c, rows }: { c: Chart; rows: Row[] }) {
  const [at, setAt] = useState<number | null>(null);
  const W = 480, H = 330, L = 50, R = 54, T = 10, PB = 226, VT = 244, VB = 304;
  const M = useMemo(() => marks(rows), [rows]);
  const g = useMemo(() => {
    const ys = [...c.bars.flatMap((b) => [b[1], b[2]]), ...M.map((m) => m.p), ...(c.prev ? [c.prev] : [])];
    let lo = Math.min(...ys), hi = Math.max(...ys);
    const s = rows.find((r) => r.stop)?.stop ?? null, stop = s && (c.prev || s <= hi + (hi - lo) * 0.35) ? s : null;
    // 固定相對昨收 −10%～+10%；新股等沒有漲跌幅限制、超出範圍的才放大並標明
    const wide = !!c.prev && Math.max(hi / c.prev - 1, 1 - lo / c.prev) > 0.1005;
    if (c.prev && !wide) { lo = c.prev * 0.9; hi = c.prev * 1.1; }
    else {
      if (stop) hi = Math.max(hi, stop);
      const pad = (hi - lo) * 0.13 || 1;
      lo -= pad; hi += pad;
    }
    const top = c.bars.reduce((a, b) => (b[1] > a[1] ? b : a)), bot = c.bars.reduce((a, b) => (b[2] < a[2] ? b : a));
    return { lo, hi, wide, stop, top, bot, vm: Math.max(1, ...c.bars.map((b) => b[4])) };
  }, [c, M, rows]);
  const X = (m: number) => L + ((m + 3) / 276) * (W - L - R), Y = (p: number) => T + ((g.hi - p) / (g.hi - g.lo)) * (PB - T);
  const line = (f: (i: number) => number | null) => c.bars.map((b, i) => { const v = f(i); return v == null ? "" : `${X(b[0]).toFixed(1)},${Y(v).toFixed(1)}`; }).filter(Boolean).join(" ");
  const cur = at == null ? null : c.bars[at];
  const hit = cur ? M.filter((m) => Math.abs(m.m - cur[0]) < 1.5) : [];
  // 刻度取整數 %（以昨收為 0），價格是換算回來的
  const base = c.prev || g.lo, pLo = (g.lo / base - 1) * 100, pHi = (g.hi / base - 1) * 100;
  const step = c.prev && !g.wide ? 2 : [0.1, 0.2, 0.5, 1, 2, 2.5, 5, 10].find((x) => (pHi - pLo) / x <= 6) ?? 20;
  const k0 = Math.ceil(pLo / step - 1e-6), k1 = Math.floor(pHi / step + 1e-6);
  const ticks = Array.from({ length: k1 - k0 + 1 }, (_, i) => base * (1 + ((k0 + i) * step) / 100));
  const near = (v: number, dy: number) => !!c.prev && !g.wide && (dy < 0 ? v / c.prev - 1 : 1 - v / c.prev) > 0.085; // 靠近上下緣的字放到裡面
  return (
    <div>
      <div className="flex min-h-9 flex-wrap items-center gap-x-3 gap-y-0.5 px-1 font-mono text-[11px] text-[#a3adbd]" aria-live="off">
        {cur ? <><span className="text-white">{clock(cur[0])}</span><span>股價 <P p={cur[3]} prev={c.prev} /></span><span>均價 <P p={c.vwap[at!]} prev={c.prev} /></span><span>量 {cur[4].toLocaleString("en-US")} 張</span>
          {hit.map((m, i) => <span key={i} className={m.side === "S" ? "text-[#4ade80]" : "text-[#f87171]"}>{m.side === "S" ? "進場" : "回補"} {m.q} 張 @<P p={m.p} prev={c.prev} /></span>)}</>
          : <><span><i className="mr-1 inline-block h-0.5 w-3 bg-[#f5c542] align-middle" />股價</span><span><i className="mr-1 inline-block h-0.5 w-3 bg-[#c084fc] align-middle" />當日均價</span>
            {c.prev && <span><i className="mr-1 inline-block h-px w-3 bg-[#8b97ab] align-middle" />昨收 {px(c.prev)}</span>}{g.stop && <span><i className="mr-1 inline-block w-3 border-t border-dashed border-[#fb923c] align-middle" />停損 <P p={g.stop} prev={c.prev} /></span>}{g.wide && <span className="text-[#fbbf24]">沒有漲跌幅限制，刻度超過 ±10%</span>}</>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full touch-pan-y select-none" role="img" aria-label="分時走勢與進出場點" onPointerLeave={() => setAt(null)}
        onPointerMove={(e) => {
          const b = e.currentTarget.getBoundingClientRect(), m = ((e.clientX - b.left) / b.width * W - L) / (W - L - R) * 276 - 3;
          let k = 0;
          c.bars.forEach((q, i) => { if (Math.abs(q[0] - m) < Math.abs(c.bars[k][0] - m)) k = i; });
          setAt(k);
        }}>
        {ticks.map((p) => <g key={p}><line x1={L} x2={W - R} y1={Y(p)} y2={Y(p)} stroke="#1a2436" /><text x={L - 6} y={Y(p) + 4} textAnchor="end" fontSize="13" fill="#8b97ab">{px(p < 100 ? Math.round(p * 100) / 100 : Math.round(p * 10) / 10)}</text>{c.prev && <text x={W - R + 5} y={Y(p) + 4} fontSize="13" fill={ink(chg(p, c.prev))}>{axisPct(chg(p, c.prev))}</text>}</g>)}
        {[0, 60, 120, 180, 240].map((m) => <g key={m}><line x1={X(m)} x2={X(m)} y1={T} y2={VB} stroke="#1a2436" /><text x={X(m)} y={H - 8} textAnchor="middle" fontSize="13" fill="#8b97ab">{clock(m)}</text></g>)}
        {c.prev && <line x1={L} x2={W - R} y1={Y(c.prev)} y2={Y(c.prev)} stroke="#8b97ab" />}
        {g.stop && <line x1={L} x2={W - R} y1={Y(g.stop)} y2={Y(g.stop)} stroke="#fb923c" strokeDasharray="5 4" />}
        <polyline points={line((i) => c.vwap[i])} fill="none" stroke="#c084fc" strokeWidth="1.3" />
        <polyline points={line((i) => c.bars[i][3])} fill="none" stroke="#f5c542" strokeWidth="1.6" />
        {c.bars.map((b) => <rect key={b[0]} x={X(b[0]) - 0.8} width="1.6" y={VB - (b[4] / g.vm) * (VB - VT)} height={(b[4] / g.vm) * (VB - VT)} fill="#7aa2f7" />)}
        <text x={L - 6} y={VT + 8} textAnchor="end" fontSize="13" fill="#8b97ab">{g.vm.toLocaleString("en-US")}</text><text x={L - 6} y={VB} textAnchor="end" fontSize="13" fill="#8b97ab">張</text>
        {[{ b: g.top, v: g.top[1], dy: -6 }, { b: g.bot, v: g.bot[2], dy: 15 }].map(({ b, v, dy }) => {
          const left = X(b[0]) > W * 0.6;
          return <text key={dy} x={X(b[0]) + (left ? -4 : 4)} y={Y(v) + (near(v, dy) ? (dy < 0 ? 15 : -6) : dy)} textAnchor={left ? "end" : "start"} fontSize="12" fill="#e2e8f0" stroke="#0d1220" strokeWidth="3" paintOrder="stroke">{dy < 0 ? "高" : "低"} {px(v)}{c.prev ? ` ${pct(chg(v, c.prev))}` : ""}</text>;
        })}
        {cur && <line x1={X(cur[0])} x2={X(cur[0])} y1={T} y2={VB} stroke="#4f8cff" />}
        {M.map((m, i) => <g key={i}><circle cx={X(m.m)} cy={Y(m.p)} r="8.5" fill={m.side === "S" ? "#16803c" : "#d23b3b"} stroke="#fff" strokeWidth="1.3" /><text x={X(m.m)} y={Y(m.p) + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill="#fff">{m.side}</text></g>)}
      </svg>
    </div>
  );
}

/** 候選名單裡每一檔沒進場的原因，照策略分組、再照原因分類 */
function Pool({ day }: { day: Day }) {
  const all = [...day.skips.map((x) => ({ ...x, sent: true })), ...day.pool!.map((x) => ({ ...x, sent: false }))];
  const strats = (day.strats ?? [...new Set(all.map((x) => x.strat))]).filter((s) => all.some((x) => x.strat === s) || day.rows.some((r) => r.strat === s));
  return (
    <section className={`${box} p-4`}>
      <h2 className="text-sm font-semibold text-white">候選名單裡沒進場的（{all.length} 檔）和原因</h2>
      <p className="mb-3 mt-1 text-xs leading-relaxed text-[#8b97ab]">點策略看每一檔。同一檔股票可能出現在不同策略的名單。</p>
      <div className="space-y-2">{strats.map((s) => {
        const L = all.filter((x) => x.strat === s), n = day.rows.filter((r) => r.strat === s).length;
        const kinds = [...new Set(L.map((x) => x.kind ?? "其他"))].map((k) => ({ k, L: L.filter((x) => (x.kind ?? "其他") === k) })).sort((a, b) => b.L.length - a.L.length);
        return (
          <details key={s} className="rounded-lg border border-[#243247]">
            <summary className="cursor-pointer px-3 py-2.5 text-xs leading-relaxed text-[#a3adbd]"><b className="text-sm text-white">{s}</b>　名單 {n + L.length} 檔，進場 {n} 檔{kinds.map(({ k, L }) => <span key={k}>・{k} {L.length}</span>)}</summary>
            {kinds.map(({ k, L }) => <div key={k} className="border-t border-[#1a2436] px-3 py-2">
              <h3 className="mb-1 text-xs font-semibold text-slate-200">{k}（{L.length}）</h3>
              <ul className="grid gap-x-6 gap-y-1 text-xs leading-relaxed text-[#a3adbd] md:grid-cols-2">{L.map((r) => <li key={r.code}><span className="text-slate-200">{r.name}</span> <span className="font-mono text-[#8b97ab]">{r.code}</span>：{r.why}</li>)}</ul>
            </div>)}
          </details>);
      })}</div>
    </section>
  );
}

export default function DailyResults({ tok, onBad }: { tok: string; onBad: () => void }) {
  const [days, setDays] = useState<({ date: string } & Sum)[] | null>(null);
  const [date, setDate] = useState("");
  const [day, setDay] = useState<Day | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let on = true;
    fetch(`${API}?days=1`, { headers: { "x-read": tok }, cache: "no-store" }).then(async (r) => {
      const j = await r.json();
      if (!on) return;
      if (r.status === 401) return onBad();
      if (!r.ok) return setErr(j.error ?? `HTTP ${r.status}`);
      setDays(j.days); setDate((d) => d || (j.days[0]?.date ?? ""));
    }).catch(() => on && setErr("連不上，請重新整理"));
    return () => { on = false; };
  }, [tok, onBad]);

  useEffect(() => {
    if (!date) return;
    let on = true;
    fetch(`${API}?day=${date}`, { headers: { "x-read": tok }, cache: "no-store" }).then(async (r) => {
      const j = await r.json();
      if (!on) return;
      if (r.ok) { setDay(j.day); setErr(""); } else setErr(j.error ?? `HTTP ${r.status}`);
    }).catch(() => on && setErr("連不上，請重新整理"));
    return () => { on = false; };
  }, [date, tok]);

  if (err) return <div role="alert" className="py-16 text-center text-sm text-[#fbbf24]">{err}</div>;
  if (!days) return <div className="py-16 text-center text-sm text-[#8b97ab]">載入中…</div>;
  if (!days.length) return <div className="py-16 text-center text-sm text-[#8b97ab]">還沒有每日結果：每個交易日約 13:35 更新。</div>;
  const total = days.reduce((a, d) => a + d.pnl, 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3 text-xs text-[#8b97ab]">
        <label htmlFor="d">日期</label>
        <select id="d" value={date} onChange={(e) => setDate(e.target.value)} className="rounded-lg border border-[#243247] bg-[#080c16] px-3 py-2 font-mono text-sm text-white">
          {days.map((d) => <option key={d.date} value={d.date}>{d.date}　{money(d.pnl)} 元</option>)}
        </select>
        <span>共 {days.length} 天，累計 <b className={`font-mono ${tone(total)}`}>{money(total)}</b> 元</span>
      </div>
      {!day || day.date !== date ? <div className="py-16 text-center text-sm text-[#8b97ab]">載入中…</div> : <>
        <KpiRow>
          <Kpi label="損益（元）" value={money(day.sum.pnl)} color={tone(day.sum.pnl)} />
          <Kpi label="平均每筆" value={pct(day.sum.ret)} color={tone(day.sum.ret)} />
          <Kpi label="賺／全部" value={`${day.sum.win}／${day.sum.n}`} unit="筆" sub={`停損 ${day.sum.stops}`} />
          <Kpi label="累計進場（萬元）" value={Math.round(day.sum.amount / 1e4).toLocaleString("en-US")} />
        </KpiRow>
        {!!day.sum.odd && <p className="text-xs leading-relaxed text-[#a3adbd]">模擬環境的成交價不完全真實：{day.sum.fills} 筆成交中有 {day.sum.odd} 筆，價格超出那一分鐘市場真正的高低價。改用當分鐘碰得到的價格算，損益約 <b className={`font-mono ${tone(day.sum.adj ?? null)}`}>{money(day.sum.adj ?? null)}</b> 元（估計）。</p>}
        {day.sum.open > 0 && <div role="alert" className="rounded-xl border border-[#f59e0b]/50 bg-[#f59e0b]/10 px-4 py-3 text-sm text-[#fbbf24]">有 {day.sum.open} 筆收盤前沒有補回。</div>}

        <section className={box}>
          <h2 className="px-4 pt-3 text-sm font-semibold text-white">明細表</h2>
          <p className="px-4 pb-2 text-[11px] leading-relaxed text-[#8b97ab]">{day.mode === "sim" ? "永豐模擬環境，不是真的成交。" : ""}全部先賣後買；時間是第一筆到最後一筆成交。損益已扣估計成本（來回約 {(day.cost * 100).toFixed(2)}%）。</p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-xs">
              <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
                {["股票", "策略", "張數", "進場時間", "進場均價", "出場時間", "出場均價", "出場原因", "報酬", "損益（元）", "當天總量（張）"].map((h, i) => <th key={h} className={`whitespace-nowrap px-3 py-2 font-normal ${[2, 4, 6, 8, 9, 10].includes(i) ? "text-right" : "text-left"} ${i ? "" : "sticky left-0 bg-[#0d1220]"}`}>{h}</th>)}
              </tr></thead>
              <tbody className="font-mono text-slate-300">{day.rows.map((r) => (
                <tr key={r.strat + r.code} className="border-b border-[#1a2436]">
                  <td className="sticky left-0 whitespace-nowrap bg-[#0d1220] px-3 py-2 font-sans"><a href={`#c${r.code}`} className="text-white underline decoration-[#4f8cff]/50 underline-offset-2">{r.name}</a> <span className="font-mono text-[#8b97ab]">{r.code}</span></td>
                  <td className="whitespace-nowrap px-3 font-sans">{r.strat}</td><td className="px-3 text-right">{r.qty}</td>
                  <td className="whitespace-nowrap px-3">{span(r.in)}</td><td className="px-3 text-right">{px(r.entry)}</td><td className="whitespace-nowrap px-3">{span(r.out)}</td><td className="px-3 text-right">{px(r.exit)}</td>
                  <td className="whitespace-nowrap px-3 font-sans">{r.covered < r.qty ? `還有 ${r.qty - r.covered} 張沒補回` : r.why ?? "—"}</td>
                  <td className={`px-3 text-right ${tone(r.ret)}`}>{pct(r.ret)}</td><td className={`px-3 text-right ${tone(r.pnl)}`}>{r.pnl == null ? "—" : money(r.pnl)}</td>
                  <td className="px-3 text-right">{day.charts[r.code]?.vol ? day.charts[r.code].vol.toLocaleString("en-US") : "不知道"}</td>
                </tr>))}</tbody>
            </table>
          </div>
        </section>

        <RuleCompare day={day} />

        <section>
          <h2 className="mb-1 text-sm font-semibold text-white">進出場圖</h2>
          <p className="mb-3 text-xs text-[#8b97ab]"><b className="text-[#4ade80]">S</b> 是放空進場，<b className="text-[#f87171]">B</b> 是回補出場；同一分鐘的成交合成一點。下方是每分鐘成交量。股價旁邊的 % 是相對昨收的漲跌幅；標題右邊的 % 是這筆交易的報酬。</p>
          <div className="grid gap-4 lg:grid-cols-2">{[...new Set(day.rows.map((r) => r.code))].map((code) => {
            const c = day.charts[code];
            const rs = day.rows.filter((r) => r.code === code);
            return (
              <article key={code} id={`c${code}`} className={`${box} scroll-mt-20 p-3`}>
                {rs.map((r) => <div key={r.strat} className="flex flex-wrap items-baseline justify-between gap-x-3 px-1 text-xs text-[#a3adbd]">
                  <span><b className="text-sm text-white">{r.name}</b> <span className="font-mono">{code}</span>・{r.strat}・{r.qty} 張</span><span className={`font-mono font-semibold ${tone(r.ret)}`}>{pct(r.ret)}　{r.pnl == null ? "" : money(r.pnl)}</span>
                  <span className="w-full font-mono">S <P p={r.entry} prev={c.prev} />{r.exit != null && <> → B <P p={r.exit} prev={c.prev} /></>}</span></div>)}
                {c.bars.length ? <IntradayChart c={c} rows={rs} /> : <p className="px-1 py-10 text-center text-xs text-[#8b97ab]">拿不到 1 分 K，畫不出圖。</p>}
              </article>);
          })}</div>
        </section>

        {!!day.pool?.length && <Pool day={day} />}
        {day.skips.length > 0 && !day.pool?.length && <section className={`${box} p-4`}>
          <h2 className="mb-2 text-sm font-semibold text-white">沒進場的（{day.skips.length} 筆）和原因</h2>
          <ul className="space-y-1 text-xs leading-relaxed text-[#a3adbd]">{day.skips.map((r) => <li key={r.strat + r.code}>{r.name}{r.code}（{r.strat}）：{r.why}</li>)}</ul>
        </section>}
      </>}
    </div>
  );
}
