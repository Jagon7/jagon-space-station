"use client";

import { useState } from "react";
import { useStaticJson } from "@/lib/static-json";
import { useWatchlist } from "@/lib/watchlist";
import { Kpi, KpiRow, Note, Pills, SortTable, type Column } from "@/components/data-ui";

type Sig = "TW" | "US" | "BOND";
type Gem = { provisional?: boolean; date: string; from: string; r: Partial<Record<Sig, number>>; tbill: number; best: Sig; sig: Sig; spread: number; edge: number };
type Row = { code: string; name: string; r6: number; r12: number; r1: number; close: number; val20: number; rank: number };
type Pos = { code: string; name: string; date: string; ret: number; w: number | null };
type Trade = { code: string; name: string; in: string; out: string; days: number; ret: number; why: string; etf?: boolean };
type Ver = { label: string; cagr: number; sharpe: number; mdd: number; mddDays: number; n?: number; perYear?: number; avg?: number; win?: number;
  holdAvg?: number; holdMed?: number; holdMax?: number; yearly: Record<string, number>; parts: Record<string, { cagr: number; mdd: number; sharpe: number }>;
  curve: [string, number][] };
type Data = { date: string | null; start: string | null; gem: Gem | null; gemNow: Gem | null; gemHist: [string, Sig, number, number, number | null, number][];
  rows: Row[]; nRows: number | null; pre: { d1: string; month: boolean; w: number | null; wChange: boolean } | null; pos: Pos[];
  w: number; idle: string | null; vol: number | null; wWant: number | null;
  pending: { date: string | null; w: number | null; idle: string | null | "keep"; sell: string[]; buy: string[] };
  nav: [string, number][]; trades: Trade[]; backtest: { versions: Record<string, Ver>; randomCombo: number | null; randomVol: number | null } };

const LABEL: Record<Sig, string> = { TW: "台股（閒置資金放現金）", US: "美股（閒置資金買 00646）", BOND: "美債（閒置資金買 00679B）" };
const IDLE_NAME = (c: string | null) => (c === "00646" ? "00646 美股" : c === "00679B" ? "00679B 美債" : "現金");
const wp = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(0)}%`);
const SHORT: Record<Sig, string> = { TW: "0050／台股", US: "00646 美股", BOND: "00679B 美債" };
const VER_ORDER = ["volgem", "stocks", "combo", "gem", "bh0050"];
const COLORS: Record<string, string> = { volgem: "#f05252", gem: "#38bdf8", combo: "#a78bfa", stocks: "#f59e0b", bh0050: "#94a3b8" };
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const pct = (v: number | null | undefined, nd = 1) => (v == null ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(nd)}%`);
const pp = (v: number | null | undefined, nd = 1) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(nd)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const num = (v: React.ReactNode, cls = "text-slate-300") => <span className={`font-mono ${cls}`}>{v}</span>;
const H2 = ({ children }: { children: React.ReactNode }) => <h2 className="mt-8 mb-3 text-sm font-semibold text-slate-200">{children}</h2>;

function HowTo({ w, idle, vol }: { w: number | null; idle: string | null; vol: number | null }) {
  if (w == null) return <div className="text-sm text-[#8b97ab]">等波動資料</div>;
  const stock = Math.round(w * 100), per = Math.round(w * 10);
  const rows: [string, string][] = [
    ["1. 股票部位", `${stock} 萬，分成 10 檔、每檔約 ${per} 萬，買下面排名前 10（已持有的留著）`],
    ["2. 閒置資金", `${100 - stock} 萬 → ${IDLE_NAME(idle)}`],
    ["3. 每週五（最後一個交易日）收盤後", "看 Telegram：掉出前 20 名的賣、空位補排名最高的；隔天開盤下單，開盤漲停買不到換備位"],
    ["4. 每週調比例", `股票近 3 個月年化波動${vol != null ? `（現在 ${(vol * 100).toFixed(0)}%）` : ""}越高、股票越少：比例＝25% ÷ 波動，差 5 個百分點以上才調，所有股票等比例加減碼`],
    ["5. 每月底", "資產雙動能決定閒置資金放 00646（美股強）、00679B（都輸國庫券）或現金（台股強）"],
  ];
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4 text-sm">
      {rows.map(([k, v]) => <div key={k} className="py-1"><span className="text-slate-200 font-semibold">{k}：</span><span className="text-[#cbd5e1]">{v}</span></div>)}
      <div className="mt-2 text-xs text-[#8b97ab]">一年約 52 筆股票換手、10 次左右比例調整；零股可以做到每檔幾萬元。紙上試行，不是下單建議。</div>
    </div>
  );
}

function Curve({ vs }: { vs: Record<string, Ver> }) {
  const keys = VER_ORDER.filter((k) => vs[k]?.curve?.length);
  if (!keys.length) return null;
  const W = 900, H = 260, L = 44, R = 10, T = 10, B = 24;
  const all = keys.flatMap((k) => vs[k].curve.map((p) => p[1]));
  const lo = Math.log(Math.min(...all)), hi = Math.log(Math.max(...all));
  const dates = vs[keys[0]].curve.map((p) => p[0]);
  const x = (i: number, n: number) => L + (i / Math.max(1, n - 1)) * (W - L - R);
  const y = (v: number) => T + (1 - (Math.log(v) - lo) / (hi - lo || 1)) * (H - T - B);
  const ticks = [1, 2, 5, 10, 20, 50].filter((t) => Math.log(t) >= lo && Math.log(t) <= hi);
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-3">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="#243247" strokeDasharray="3 3" />
            <text x={L - 6} y={y(t) + 3} textAnchor="end" fontSize="10" fill="#7c8aa0">{t}x</text>
          </g>
        ))}
        {dates.filter((d, i) => d.slice(5, 7) === "01" || i === 0).map((d) => {
          const i = dates.indexOf(d);
          return <text key={d} x={x(i, dates.length)} y={H - 6} textAnchor="middle" fontSize="10" fill="#7c8aa0">{d.slice(2, 4)}</text>;
        })}
        {keys.map((k) => {
          const c = vs[k].curve;
          return <polyline key={k} fill="none" stroke={COLORS[k]} strokeWidth={k === "bh0050" ? 1.2 : 1.8} strokeDasharray={k === "bh0050" ? "4 3" : undefined}
            points={c.map((p, i) => `${x(i, c.length)},${y(p[1])}`).join(" ")} />;
        })}
      </svg>
      <div className="flex flex-wrap gap-4 px-2 text-[11px] text-[#8b97ab]">
        {keys.map((k) => <span key={k}><span className="inline-block w-3 h-0.5 mr-1.5 align-middle" style={{ background: COLORS[k] }} />{vs[k].label}</span>)}
        <span>（對數座標、每月底淨值）</span>
      </div>
    </div>
  );
}

export default function DualMomentumDashboard() {
  const { data, error } = useStaticJson<Data>("dual_momentum.json");
  const wl = useWatchlist();
  const [tab, setTab] = useState<"now" | "bt">("now");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const g = data.gem, gn = data.gemNow;
  const vs = data.backtest?.versions ?? {};
  const held = new Set(data.pos.map((p) => p.code));
  const nameOf = (c: string) => data.rows.find((r) => r.code === c)?.name ?? data.pos.find((p) => p.code === c)?.name ?? c;
  const navLast = data.nav.length ? data.nav[data.nav.length - 1][1] : null;
  const star = (code: string) => (
    <button onClick={() => wl.toggle(code)} className={`mr-1.5 ${wl.has(code) ? "text-[#f59e0b]" : "text-[#475569] hover:text-[#f59e0b]"}`}>★</button>
  );
  const stock = (code: string, name: string) => (
    <span className="whitespace-nowrap">{star(code)}<span className="text-slate-200">{name}</span><span className="ml-1.5 font-mono text-xs text-[#8b97ab]">{code}</span></span>
  );

  const rCols: Column<Row>[] = [
    { key: "rank", label: "#", align: "right", sort: (r) => r.rank, render: (r) => num(r.rank, r.rank <= 10 ? "text-[#38bdf8] font-semibold" : r.rank <= 20 ? "text-slate-300" : "text-[#8b97ab]") },
    { key: "name", label: "股票", render: (r) => <span>{stock(r.code, r.name)}{held.has(r.code) && <span className="ml-1.5 rounded bg-[#38bdf8]/15 px-1.5 py-px text-[10px] text-[#38bdf8]">持有</span>}</span> },
    { key: "r6", label: "6 個月（排名用）", align: "right", sort: (r) => r.r6, render: (r) => num(pct(r.r6, 0), tone(r.r6)) },
    { key: "r12", label: "12 個月", align: "right", sort: (r) => r.r12, render: (r) => num(pct(r.r12, 0), tone(r.r12)) },
    { key: "r1", label: "近 1 個月", align: "right", sort: (r) => r.r1, render: (r) => num(pct(r.r1, 0), tone(r.r1)) },
    { key: "close", label: "收盤", align: "right", sort: (r) => r.close, render: (r) => num(r.close.toLocaleString()) },
    { key: "val20", label: "日均成交（億）", align: "right", sort: (r) => r.val20, render: (r) => num((r.val20 / 1e8).toFixed(1), "text-[#8b97ab]") },
  ];
  const pCols: Column<Pos>[] = [
    { key: "name", label: "持股", render: (r) => stock(r.code, r.name) },
    { key: "date", label: "買進", align: "right", sort: (r) => r.date, render: (r) => num(md(r.date), "text-[#8b97ab]") },
    { key: "ret", label: "報酬", align: "right", sort: (r) => r.ret, render: (r) => num(pp(r.ret), tone(r.ret)) },
    { key: "w", label: "權重", align: "right", sort: (r) => r.w ?? 0, render: (r) => num(r.w != null ? `${r.w.toFixed(1)}%` : "—") },
    { key: "rank", label: "目前排名", align: "right", sort: (r) => data.rows.find((x) => x.code === r.code)?.rank ?? 999,
      render: (r) => { const k = data.rows.find((x) => x.code === r.code)?.rank; return num(k ?? "30 名外", k && k <= 20 ? "text-slate-300" : "text-[#f59e0b]"); } },
  ];
  const tCols: Column<Trade>[] = [
    { key: "name", label: "標的", render: (r) => stock(r.code, r.name) },
    { key: "in", label: "買進", align: "right", sort: (r) => r.in, render: (r) => num(md(r.in), "text-[#8b97ab]") },
    { key: "out", label: "賣出", align: "right", sort: (r) => r.out, render: (r) => num(md(r.out), "text-[#8b97ab]") },
    { key: "days", label: "天數", align: "right", sort: (r) => r.days, render: (r) => num(r.days) },
    { key: "ret", label: "報酬（扣成本）", align: "right", sort: (r) => r.ret, render: (r) => num(pp(r.ret), tone(r.ret)) },
    { key: "why", label: "原因", render: (r) => <span className="text-xs text-[#8b97ab]">{r.why}</span> },
  ];
  const years = Array.from(new Set(VER_ORDER.flatMap((k) => Object.keys(vs[k]?.yearly ?? {})))).sort();

  return (
    <>
      <KpiRow>
        <Kpi label="股票比例（每週調）" value={wp(data.w)} color="text-[#f05252]"
          sub={data.vol != null ? `股票近 63 日波動 ${(data.vol * 100).toFixed(0)}% → 目標 ${wp(data.wWant)}` : "等波動資料"} />
        <Kpi label="閒置資金（月底決定）" value={IDLE_NAME(g ? ({ TW: null, US: "00646", BOND: "00679B" } as const)[g.sig] : data.idle)}
          color={g?.sig === "TW" ? "text-slate-200" : "text-[#f59e0b]"} sub={g ? `資產訊號 ${SHORT[g.sig]}・${g.provisional ? `${md(g.date)} 暫定` : md(g.date)}` : undefined} />
        <Kpi label="符合資格的個股" value={data.nRows ?? "—"} unit="檔" sub="12 個月漲、日均 ≥ 1 億" />
        <Kpi label="紙上投組" value={navLast != null ? pp((navLast - 1) * 100) : "—"} color={tone(navLast != null ? navLast - 1 : null)}
          sub={data.start ? `${md(data.start)} 起` : undefined} />
      </KpiRow>
      <Note>
        ✅ 進場條件：股票買個股動能前 10 檔——近 12 個月還原報酬 &gt; 0（絕對動能）、依近 6 個月漲幅排名（相對動能）、股價 ≥ 10 元、20 日均成交 ≥ 1 億；
        每週最後一個交易日（和月底）收盤檢查，掉出前 20 名就換，下一個交易日開盤成交，開盤漲停買不到換下一檔，不設停損。
        股票比例＝25% ÷ 股票部位近 63 個交易日年化波動（最多 100%），每週最後一個交易日算、差 5 個百分點以上才調。
        沒投入的錢看資產雙動能（每月最後一個交易日比 0050 和 00646 近 12 個月報酬，較強的贏過美國國庫券）：美股 → 00646、債券 → 00679B、台股 → 放現金。
        前一天晚上 Telegram 預告、檢查日晚上推明天要做的單。{data.date && `資料日 ${data.date}。`}
      </Note>
      <div className="mb-4"><Pills value={tab} onChange={setTab} options={[{ value: "now", label: "今日訊號與標的" }, { value: "bt", label: "回測" }]} /></div>

      {tab === "now" && (
        <>
          {gn && g && gn.sig !== g.sig && (
            <div className="mb-4 rounded-lg border border-[#f05252]/40 bg-[#f05252]/10 px-4 py-2 text-sm text-[#f05252]">
              如果今天就是月底，資產訊號會從「{LABEL[g.sig]}」變成「{LABEL[gn.sig]}」（月底收盤才確認）
            </div>
          )}
          {(data.pending.sell.length > 0 || data.pending.buy.length > 0 || data.pending.w != null || data.pending.idle !== "keep") && data.pending.date && (
            <div className="mb-4 rounded-lg border border-[#38bdf8]/40 bg-[#38bdf8]/10 px-4 py-2 text-sm text-slate-200">
              📋 {md(data.pending.date)} 收盤決定、下一個交易日開盤：
              {data.pending.w != null && ` 股票比例 ${wp(data.w)} → ${wp(data.pending.w)}（每檔約 ${(data.pending.w * 10).toFixed(1)}%）`}
              {data.pending.idle !== "keep" && ` 閒置資金 ${IDLE_NAME(data.idle)} → ${IDLE_NAME(data.pending.idle)}`}
              {data.pending.sell.map((c) => ` 賣 ${nameOf(c)}`).join("、")}
              {data.pending.buy.map((c) => ` 買 ${nameOf(c)}`).join("、")}
            </div>
          )}
          {data.pre && <div className="mb-4 text-xs text-[#8b97ab]">🔔 {md(data.pre.d1)} 收盤是{data.pre.month ? "月底＋" : ""}週檢查日
            {data.pre.w != null && `；股票比例以今天算是 ${wp(data.pre.w)}（現在 ${wp(data.w)}）${data.pre.wChange ? "，會調整" : "，差不到 5 個百分點不調"}`}</div>}

          <H2>怎麼用（以 100 萬為例）</H2>
          <HowTo w={data.pending.w ?? (data.w || data.wWant)} idle={data.pending.idle !== "keep" ? data.pending.idle : data.idle} vol={data.vol} />

          <H2>資產雙動能（12 個月報酬，台幣計價）</H2>
          <div className="overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] text-[#8b97ab]">
                <th className="px-3 py-2 text-left">月底</th><th className="px-3 py-2 text-right">0050</th><th className="px-3 py-2 text-right">00646 美股</th>
                <th className="px-3 py-2 text-right">00679B 美債</th><th className="px-3 py-2 text-right">國庫券</th><th className="px-3 py-2 text-left">訊號</th>
              </tr></thead>
              <tbody>
                {gn && (
                  <tr className="border-t border-[#243247] bg-[#111a2b]">
                    <td className="px-3 py-1.5 font-mono text-slate-300">{md(gn.date)}（今天）</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(gn.r.TW)}`}>{pct(gn.r.TW)}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(gn.r.US)}`}>{pct(gn.r.US)}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(gn.r.BOND)}`}>{pct(gn.r.BOND)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#8b97ab]">{pct(gn.tbill)}</td>
                    <td className="px-3 py-1.5 text-[#8b97ab]">若今天是月底：{LABEL[gn.sig]}</td>
                  </tr>
                )}
                {[...data.gemHist].reverse().map(([d, s, tw, us, bd, tb]) => (
                  <tr key={d} className="border-t border-[#243247]">
                    <td className="px-3 py-1.5 font-mono text-slate-300">{d}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(tw)}`}>{pct(tw)}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(us)}`}>{pct(us)}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(bd)}`}>{pct(bd)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#8b97ab]">{pct(tb)}</td>
                    <td className="px-3 py-1.5 text-slate-200">{LABEL[s]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <H2>紙上投組：股票 {wp(data.w)}・{IDLE_NAME(data.idle)} {wp(1 - data.w)}</H2>
          {data.w === 0 && <div className="mb-2 text-xs text-[#8b97ab]">試行剛開始，下一個週檢查日才建倉；下表是股票部位（往前重播 90 天的紙上帳）目前的 10 檔</div>}
          {data.pos.length ? <SortTable rows={data.pos} columns={pCols} rowKey={(r) => r.code} /> : <div className="text-sm text-[#8b97ab]">還沒有持股</div>}

          <H2>推薦標的：個股動能排名（前 10 名買進、掉出前 20 名賣出）</H2>
          <SortTable rows={data.rows} columns={rCols} rowKey={(r) => r.code} initialSort={{ key: "rank", desc: false }} />

          {data.trades.length > 0 && (<><H2>試行成交紀錄</H2><SortTable rows={data.trades} columns={tCols} rowKey={(r) => `${r.code}${r.in}${r.out}`} limit={20} /></>)}
        </>
      )}

      {tab === "bt" && (
        <>
          <Note>
            2012/1～2026/12，扣成本（股票來回 ≈ 0.47%、ETF ≈ 0.27%）。資產雙動能用 0050 還原、S&amp;P 500 總報酬 × 匯率、美債 20 年（TLT）× 匯率回測，
            月底訊號、隔一個交易日收盤換；個股用 Yahoo 還原日線，只有現在還掛牌的股票（存活者偏差，實際會比較差）。
            波動控制：每週最後一個交易日用股票部位近 63 日波動算比例、差 5 個百分點以上才調、調整量扣 0.235%；空出的錢依資產雙動能抱 00646／00679B（台股訊號時放現金）。
            個股改隨機挑：GEM 組合年化 {data.backtest.randomCombo ?? "—"}%、波動控制版 {data.backtest.randomVol ?? "—"}%（排名本身有用）。2025、2026 兩年輸 0050。
          </Note>
          <Curve vs={vs} />
          <div className="mt-4 overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] text-[#8b97ab]">
                <th className="px-3 py-2 text-left">版本</th><th className="px-3 py-2 text-right">年化</th><th className="px-3 py-2 text-right">夏普</th>
                <th className="px-3 py-2 text-right">最大回撤</th><th className="px-3 py-2 text-right">最長回撤</th><th className="px-3 py-2 text-right">筆數／年</th>
                <th className="px-3 py-2 text-right">每筆平均</th><th className="px-3 py-2 text-right">勝率</th><th className="px-3 py-2 text-right">持有（平均／中位／最長）</th>
                <th className="px-3 py-2 text-right">2012-18</th><th className="px-3 py-2 text-right">2019-22</th><th className="px-3 py-2 text-right">2023+</th>
              </tr></thead>
              <tbody>
                {VER_ORDER.filter((k) => vs[k]).map((k) => { const v = vs[k]; return (
                  <tr key={k} className="border-t border-[#243247]">
                    <td className="px-3 py-1.5 whitespace-nowrap" style={{ color: COLORS[k] }}>{v.label}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(v.cagr)}`}>{pp(v.cagr)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-slate-300">{v.sharpe.toFixed(2)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#22c55e]">{pp(v.mdd)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#8b97ab]">{v.mddDays} 天</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#8b97ab]">{v.n != null ? `${v.n}／${v.perYear?.toFixed(0)}` : "—"}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${tone(v.avg)}`}>{pp(v.avg)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-slate-300">{v.win != null ? `${v.win.toFixed(0)}%` : "—"}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#8b97ab]">{v.holdAvg != null ? `${v.holdAvg.toFixed(0)}／${v.holdMed}／${v.holdMax} 天` : "—"}</td>
                    {["2012-18", "2019-22", "2023+"].map((p) => <td key={p} className="px-3 py-1.5 text-right font-mono text-[11px] text-[#8b97ab]">
                      {v.parts?.[p] ? `${pp(v.parts[p].cagr, 0)}／${v.parts[p].mdd.toFixed(0)}%／${v.parts[p].sharpe.toFixed(2)}` : "—"}</td>)}
                  </tr>); })}
              </tbody>
            </table>
          </div>
          <H2>逐年報酬</H2>
          <div className="overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] text-[#8b97ab]"><th className="px-3 py-2 text-left">年</th>
                {VER_ORDER.filter((k) => vs[k]).map((k) => <th key={k} className="px-3 py-2 text-right" style={{ color: COLORS[k] }}>{vs[k].label}</th>)}</tr></thead>
              <tbody>
                {years.map((y) => (
                  <tr key={y} className="border-t border-[#243247]"><td className="px-3 py-1.5 font-mono text-slate-300">{y}</td>
                    {VER_ORDER.filter((k) => vs[k]).map((k) => { const v = vs[k].yearly?.[y]; return <td key={k} className={`px-3 py-1.5 text-right font-mono ${tone(v)}`}>{pp(v, 0)}</td>; })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
