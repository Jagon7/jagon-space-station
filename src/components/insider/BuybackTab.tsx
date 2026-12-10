"use client";

import { useMemo, useState } from "react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Kpi, KpiRow, Note, Pills } from "@/components/data-ui";
import ExpandTable, { StockCell, type XColumn } from "@/components/ExpandTable";
import InsiderChart, { type Company } from "./InsiderChart";

// [代號, 名稱, 市場, 董事會日, 目的, 預定股數, 價格下限, 上限, 期間起, 迄, 完畢, 已買回股數, 平均價, 佔股本%, 宣告日收盤, 後1日%, 後5日%, 後20日%, 後60日%, 至今%, 最新收盤]
export type BB = [string, string, string, string, string, number | null, number | null, number | null, string, string, string,
  number | null, number | null, number | null, number | null, number | null, number | null, number | null, number | null, number | null, number | null];
type View = "recent" | "history";
type Co = { code: string; name: string; mk: string; rows: BB[] };

const PURPOSE: Record<string, string> = { "1": "轉讓員工", "2": "股權轉換", "3": "維護股東權益" };
const md = (d: string) => (d ? `${d.slice(2, 4)}/${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const lots = (v: number | null) => (v == null ? "—" : Math.round(v / 1000).toLocaleString());
const TODAY = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
const CUT_1M = new Date(Date.now() + 8 * 3600e3 - 30 * 86400e3).toISOString().slice(0, 10);
const active = (r: BB) => r[10] !== "Y" && r[9] >= TODAY && r[8] <= TODAY;
const avg = (xs: (number | null)[]) => { const v = xs.filter((x): x is number => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };

function Pct({ v }: { v: number | null | undefined }) {
  if (v == null) return <span className="text-[#7c8aa0]">—</span>;
  return <span className={v > 0 ? "text-[#f05252]" : v < 0 ? "text-[#22c55e]" : "text-slate-400"}>{v > 0 ? "+" : ""}{v.toFixed(1)}%</span>;
}

function position(r: BB) {
  const p = r[20], lo = r[6], hi = r[7];
  if (p == null || lo == null || hi == null) return null;
  if (p < lo) return { text: "低於區間", cls: "text-[#f05252]" };
  if (p > hi) return { text: "高於上限", cls: "text-[#8b97ab]" };
  return { text: `區間內 ${Math.round(((p - lo) / (hi - lo || 1)) * 100)}%`, cls: "text-[#f59e0b]" };
}

/** 股價走勢＋每次宣告的位置（垂直線）；最近一次的買回價格區間畫虛線 */
export function BuybackChart({ code, rows }: { code: string; rows: BB[] }) {
  const { data, error } = useStaticJson<[string, number][]>(`insider/bb/${code}.json`);
  const [hover, setHover] = useState<number | null>(null);
  const g = useMemo(() => {
    if (!data || data.length < 2) return null;
    const W = 1000, H = 260, PL = 8, PR = 56, PT = 14, PB = 22;
    const t0 = Date.parse(data[0][0]), t1 = Date.parse(data[data.length - 1][0]) || t0 + 1;
    const x = (d: string) => PL + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (W - PL - PR);
    const last = rows[0];
    const vals = data.map((p) => p[1]).concat(last && active(last) ? [last[6] ?? NaN, last[7] ?? NaN].filter((v) => !Number.isNaN(v)) : []);
    const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.08 || hi * 0.05 || 1;
    const y = (p: number) => PT + (H - PT - PB) - ((p - (lo - pad)) / (hi - lo + 2 * pad)) * (H - PT - PB);
    const path = data.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
    const ticks = [lo, (lo + hi) / 2, hi];
    const years = [...new Set(data.map((p) => p[0].slice(0, 7)))].filter((m, i, a) => i % Math.max(1, Math.ceil(a.length / 8)) === 0);
    return { W, H, PL, PR, PT, PB, x, y, path, ticks, years, last };
  }, [data, rows]);
  if (!data) return <div className="text-xs text-[#8b97ab] py-6">{error ? "沒有股價資料" : "載入中…"}</div>;
  if (!g) return <div className="text-xs text-[#8b97ab] py-6">沒有股價資料</div>;
  const fmt = (p: number) => (p >= 100 ? p.toFixed(0) : p.toFixed(p >= 10 ? 1 : 2));
  const h = hover != null ? data[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${g.W} ${g.H}`} className="w-full h-auto"
        onMouseMove={(e) => {
          const b = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - b.left) / b.width) * g.W;
          let best = 0, bd = Infinity;
          data.forEach((p, i) => { const d = Math.abs(g.x(p[0]) - px); if (d < bd) { bd = d; best = i; } });
          setHover(best);
        }}
        onMouseLeave={() => setHover(null)}>
        {g.ticks.map((t) => (
          <g key={t}>
            <line x1={g.PL} x2={g.W - g.PR} y1={g.y(t)} y2={g.y(t)} stroke="#1c2738" />
            <text x={g.W - g.PR + 6} y={g.y(t) + 4} fontSize="11" fill="#7c8aa0" fontFamily="monospace">{fmt(t)}</text>
          </g>
        ))}
        {g.years.map((m) => <text key={m} x={g.x(`${m}-01`)} y={g.H - 6} fontSize="11" fill="#7c8aa0" fontFamily="monospace">{m.slice(2).replace("-", "/")}</text>)}
        {g.last && active(g.last) && g.last[6] != null && g.last[7] != null && [g.last[6], g.last[7]].map((v, i) => (
          <line key={i} x1={Math.min(g.x(g.last[8] || g.last[3]), g.W - g.PR - 60)} x2={g.W - g.PR} y1={g.y(v)} y2={g.y(v)} stroke="#f59e0b" strokeDasharray="5 4" strokeOpacity="0.7" />
        ))}
        <path d={g.path} fill="none" stroke="#4f8cff" strokeWidth="1.6" />
        {rows.map((r) => {
          if (r[3] < data[0][0]) return null;
          const c = r[4] === "3" ? "#f59e0b" : "#a78bfa";
          return (
            <g key={r[3]}>
              <line x1={g.x(r[3])} x2={g.x(r[3])} y1={g.PT} y2={g.H - g.PB} stroke={c} strokeOpacity="0.55" strokeDasharray="3 3" />
              {r[14] != null && <circle cx={g.x(r[3])} cy={g.y(r[14])} r="4.5" fill={c} />}
            </g>
          );
        })}
        {h && <line x1={g.x(h[0])} x2={g.x(h[0])} y1={g.PT} y2={g.H - g.PB} stroke="#475569" />}
      </svg>
      {h && <div className="absolute top-1 left-2 text-[11px] font-mono text-slate-300 bg-[#0d1220]/90 px-2 py-0.5 rounded">{h[0]}　收 {h[1]}</div>}
      <div className="mt-1 flex flex-wrap gap-4 text-[11px] text-[#8b97ab]">
        <span><span className="inline-block w-2.5 h-2.5 rounded-full bg-[#f59e0b] mr-1 align-middle" />維護股東權益（護盤）宣告</span>
        <span><span className="inline-block w-2.5 h-2.5 rounded-full bg-[#a78bfa] mr-1 align-middle" />轉讓員工／股權轉換宣告</span>
        <span><span className="inline-block w-4 border-t border-dashed border-[#f59e0b] mr-1 align-middle" />執行中的買回價格區間</span>
      </div>
    </div>
  );
}

/** 有內部人申報的公司：內部人每月買賣＋庫藏股宣告畫在同一張圖；沒有就只畫股價＋宣告 */
function CompanyChart({ co, latest, insider }: { co: Co; latest: string | null; insider: boolean }) {
  const ins = useStaticJson<Company>(insider ? `insider/${co.code}.json` : null);
  if (insider && !ins.data && !ins.error) return <div className="py-10 text-center text-xs text-[#8b97ab] font-mono">載入中…</div>;
  if (ins.data && ins.data.px.length > 1) return (
    <div>
      <div className="text-xs text-[#8b97ab] mb-2">股價、內部人每月買賣（紅＝淨買、綠＝淨賣）與庫藏股宣告（「庫」）</div>
      <InsiderChart co={ins.data} latest={latest} mode="market" bb={co.rows} />
    </div>
  );
  return <BuybackChart code={co.code} rows={co.rows} />;
}

function CompanyBuyback({ co, after, latest, insider }: { co: Co; after: number[]; latest: string | null; insider: boolean }) {
  return (
    <div>
      <CompanyChart co={co} latest={latest} insider={insider} />
      <div className="overflow-x-auto mt-3">
        <table className="w-full text-xs whitespace-nowrap">
          <thead className="text-[#8b97ab]">
            <tr className="border-b border-[#243247]">
              <th className="text-left py-1.5 pr-3 font-normal">宣告日</th><th className="text-left pr-3 font-normal">目的</th>
              <th className="text-right pr-3 font-normal">預定（張）</th><th className="text-right pr-3 font-normal">價格區間</th>
              <th className="text-right pr-3 font-normal">宣告日收盤</th>
              {after.map((n) => <th key={n} className="text-right pr-3 font-normal">後 {n} 日</th>)}
              <th className="text-right pr-3 font-normal">至今</th><th className="text-left font-normal">執行結果</th>
            </tr>
          </thead>
          <tbody className="font-mono">
            {co.rows.map((r) => (
              <tr key={r[3]} className="border-b border-[#1c2738]">
                <td className="py-1.5 pr-3 text-slate-300">{md(r[3])}</td>
                <td className={`pr-3 font-sans ${r[4] === "3" ? "text-[#f59e0b]" : "text-slate-400"}`}>{PURPOSE[r[4]] ?? r[4]}</td>
                <td className="text-right pr-3 text-slate-200">{lots(r[5])}</td>
                <td className="text-right pr-3 text-slate-400">{r[6]} ～ {r[7]}</td>
                <td className="text-right pr-3 text-slate-200">{r[14] ?? "—"}</td>
                {[15, 16, 17, 18].map((i) => <td key={i} className="text-right pr-3"><Pct v={r[i] as number | null} /></td>)}
                <td className="text-right pr-3"><Pct v={r[19]} /></td>
                <td className="font-sans text-slate-400">
                  {r[10] === "Y" || r[11] != null
                    ? `買回 ${lots(r[11])} 張${r[5] && r[11] != null ? `（${Math.round((r[11] / r[5]) * 100)}%）` : ""}${r[12] ? `，均價 ${r[12]}` : ""}`
                    : active(r) ? <span className="text-[#4f8cff]">執行中（{md(r[8])}～{md(r[9])}）</span> : "期滿，待公告"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-2 text-[11px] text-[#7c8aa0]">漲跌以董事會當天（沒開盤就往前找）收盤為基準；董事會多在盤後決議，「後 1 日」＝隔天的反應。</div>
    </div>
  );
}

export default function BuybackTab({ latest = null, hasInsider = () => false }: { latest?: string | null; hasInsider?: (code: string) => boolean }) {
  const { data, error } = useStaticJson<{ after: number[]; rows: BB[] }>("insider/buyback.json");
  const [view, setView] = useState<View>("recent");
  const [support, setSupport] = useState(false);
  const cos = useMemo(() => {
    const m = new Map<string, Co>();
    for (const r of data?.rows ?? []) {
      const c = m.get(r[0]) ?? { code: r[0], name: r[1], mk: r[2], rows: [] };
      c.rows.push(r);
      m.set(r[0], c);
    }
    for (const c of m.values()) c.rows.sort((a, b) => (a[3] < b[3] ? 1 : -1));
    return m;
  }, [data]);

  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  if (!data.rows.length) return <Empty>庫藏股資料累積中。</Empty>;
  const after = data.after;
  const all = support ? data.rows.filter((r) => r[4] === "3") : data.rows;
  const recent = all.filter((r) => r[3] >= CUT_1M);
  const act = data.rows.filter(active);
  const r20 = all.map((r) => r[17]).filter((v): v is number => v != null);

  const recentCols: XColumn<BB>[] = [
    { key: "name", label: "公司", render: (r) => <StockCell code={r[0]} name={r[1]} mk={r[2]} /> },
    { key: "board", label: "宣告日", sort: (r) => r[3], render: (r) => <span className="font-mono text-xs text-slate-400">{md(r[3])}</span> },
    { key: "purpose", label: "目的", render: (r) => <span className={`text-xs ${r[4] === "3" ? "text-[#f59e0b]" : "text-slate-400"}`}>{PURPOSE[r[4]] ?? r[4]}</span> },
    { key: "shares", label: "預定（張）", align: "right", sort: (r) => r[5], render: (r) => <span className="text-slate-200">{lots(r[5])}</span> },
    { key: "range", label: "價格區間", align: "right", render: (r) => <span className="text-slate-400">{r[6]} ～ {r[7]}</span> },
    { key: "base", label: "宣告日收盤", align: "right", render: (r) => <span className="text-slate-300">{r[14] ?? "—"}</span> },
    { key: "price", label: "最新收盤", align: "right", sort: (r) => r[20], render: (r) => { const p = position(r); return <span className="text-slate-200">{r[20] ?? "—"}{p && <span className={`ml-2 text-xs font-sans ${p.cls}`}>{p.text}</span>}</span>; } },
    { key: "now", label: "宣告後至今", align: "right", sort: (r) => r[19], render: (r) => <Pct v={r[19]} /> },
    { key: "times", label: "歷史宣告", align: "right", sort: (r) => cos.get(r[0])?.rows.length, render: (r) => <span className="text-xs text-slate-400">{cos.get(r[0])?.rows.length ?? 1} 次</span> },
  ];

  const hist = [...cos.values()].filter((c) => !support || c.rows.some((r) => r[4] === "3"));
  const histCols: XColumn<Co>[] = [
    { key: "name", label: "公司", render: (c) => <StockCell code={c.code} name={c.name} mk={c.mk} /> },
    { key: "n", label: "宣告次數", align: "right", sort: (c) => c.rows.length, render: (c) => <span className="text-slate-200">{c.rows.length}</span> },
    { key: "last", label: "最近宣告", sort: (c) => c.rows[0][3], render: (c) => <span className="font-mono text-xs text-slate-400">{md(c.rows[0][3])}<span className="ml-1.5 font-sans text-[#7c8aa0]">{PURPOSE[c.rows[0][4]] ?? ""}</span></span> },
    ...after.map((n, k): XColumn<Co> => ({
      key: `a${n}`, label: `平均後 ${n} 日`, align: "right", sort: (c) => avg(c.rows.map((r) => r[15 + k] as number | null)),
      render: (c) => <Pct v={avg(c.rows.map((r) => r[15 + k] as number | null))} />,
    })),
    { key: "now", label: "最近一次至今", align: "right", sort: (c) => c.rows[0][19], render: (c) => <Pct v={c.rows[0][19]} /> },
    { key: "status", label: "狀態", render: (c) => (active(c.rows[0]) ? <span className="text-xs text-[#4f8cff]">執行中</span> : <span className="text-xs text-[#7c8aa0]">—</span>) },
  ];

  return (
    <div>
      <Note>
        <b>庫藏股</b>：公司董事會決議在市場上買回自家股票，要公告預定買回張數、價格區間與期間（最長 2 個月）。
        「維護股東權益」通常是股價下跌時的護盤；「轉讓員工」是員工獎酬用。現價低於區間下限時，公司可能積極買進。
        歷史宣告每天累積保存（最早 2024-10），點一列看股價走勢與每次宣告後的漲跌。資料來源：公開資訊觀測站。
      </Note>
      <KpiRow>
        <Kpi label="近 30 天宣告" value={new Set(recent.map((r) => r[0])).size} unit="家" color="text-[#4f8cff]" sub={`其中護盤 ${new Set(recent.filter((r) => r[4] === "3").map((r) => r[0])).size} 家`} />
        <Kpi label="執行中" value={act.length} unit="家" sub={`現價低於區間下限 ${act.filter((r) => r[20] != null && r[6] != null && r[20] < r[6]).length} 家`} />
        <Kpi label="歷史宣告" value={hist.length} unit="家" sub={`${all.length} 次`} />
        <Kpi label="宣告後 20 日平均" value={r20.length ? `${(avg(r20) ?? 0) >= 0 ? "+" : ""}${(avg(r20) ?? 0).toFixed(1)}%` : "—"}
          sub={r20.length ? `上漲 ${Math.round((r20.filter((v) => v > 0).length / r20.length) * 100)}%（${r20.length} 次）` : undefined} />
      </KpiRow>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <Pills<View> value={view} onChange={setView} options={[{ value: "recent", label: "近 1 個月宣告" }, { value: "history", label: "歷史宣告公司" }]} />
        <label className="flex items-center gap-1.5 text-xs text-slate-400"><input type="checkbox" checked={support} onChange={(e) => setSupport(e.target.checked)} />只看維護股東權益（護盤）</label>
      </div>
      {view === "recent" ? (
        !recent.length ? <Empty>近 30 天沒有符合條件的宣告。</Empty> :
          <ExpandTable<BB> key={`r${support}`} rows={recent} columns={recentCols} rowKey={(r) => `${r[0]}-${r[3]}`} initialSort={{ key: "board", desc: true }}
            detail={(r) => <CompanyBuyback co={cos.get(r[0])!} after={after} latest={latest} insider={hasInsider(r[0])} />} />
      ) : (
        <ExpandTable<Co> key={`h${support}`} rows={hist} columns={histCols} rowKey={(c) => c.code} initialSort={{ key: "last", desc: true }}
          detail={(c) => <CompanyBuyback co={c} after={after} latest={latest} insider={hasInsider(c.code)} />} limit={200} />
      )}
    </div>
  );
}
