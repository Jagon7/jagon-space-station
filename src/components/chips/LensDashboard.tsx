"use client";

import { useMemo, useState } from "react";
import { ComposedChart, Bar, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend, ReferenceLine } from "recharts";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Kpi, KpiRow, Note, Pills, SearchBox } from "@/components/data-ui";
import ExpandTable, { StockCell, type XColumn } from "@/components/ExpandTable";

type Row = { code: string; name: string; sector: string; tags: string[]; d400: number; d1000: number; dRetail: number; dPeople: number; p400: number; p1000: number; people: number; chg: number | null };
type SwapRow = { code: string; name: string; prev: number; now: number; chg: number | null };
type Swap = { n: number; avg: number | null; med: number | null; upN: number; rows: SwapRow[] };
type Pick = { code: string; name: string; ret: number };
type Card = { week: string; entry: string; exit: string; big: number | null; small: number | null; bigMed: number | null; smallMed: number | null; bigUp: number; bigN: number; smallUp: number; smallN: number; taiex: number | null; best: Pick[]; worst: Pick[] };
type Stat = { n: number; avg: number | null; up: number; down: number };
type Split = { a: string; b: string; curA: Stat; curB: Stat; allA: Stat; allB: Stat; wins: number; weeks: number };
type Lens = {
  week: string | null; prev: string; weeks: string[]; nStocks: number; up: Row[]; down: Row[]; swap: Record<string, Swap>; cards: Card[]; split: Split[];
  summary: { weeks: number; bigWins: number; bigAvg: number | null; smallAvg: number | null; taiexAvg: number | null; downWeeks: number; bigWinsDown: number; upWeeks: number; smallWinsUp: number };
  levelNames: string[]; levelsFrom: string | null;
};
type View = "up" | "down" | "swap" | "card" | "stock";

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const pp = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}`);
const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const int = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toLocaleString()}`);

function Tags({ tags }: { tags: string[] }) {
  if (!tags.length) return null;
  return (
    <span className="ml-1 inline-flex gap-1">
      {tags.map((t) => (
        <span key={t} className={`text-[10px] px-1.5 py-px rounded border ${t.startsWith("連賣") || t === "下車" || t === "千張降級" ? "border-[#22c55e]/40 text-[#22c55e]" : "border-[#14b8a6]/40 text-[#14b8a6]"}`}>{t}</span>
      ))}
    </span>
  );
}

// chips/holders/<代號>.json：[週, 股東人數, 千張%, 400張%, 50張以下%, 千張人數, 週收盤]
type H = [string, number, number, number, number, number | null, number | null];

function Spotlight({ code, lens }: { code: string; lens: Lens }) {
  const { data, error } = useStaticJson<H[]>(`chips/holders/${code}.json`);
  const { data: lv } = useStaticJson<Record<string, [number, number][]>>("chips/lens_levels.json");
  if (!data) return <div className="py-8 text-center text-xs text-[#8b97ab]">{error ? "這檔只有一週資料，下週起可看變化" : "載入中…"}</div>;
  const rows = data.slice(-13).map(([d, people, a, b, c, n1000, close]) => ({ d, people, a, b, c, n1000, close }));
  const first = rows[0], last = rows[rows.length - 1], prev = rows[rows.length - 2];
  const levels = lv?.[code];
  return (
    <div className="space-y-4 py-2">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
        <div className="rounded-lg border border-[#243247] px-3 py-2"><div className="text-[#8b97ab]">千張大戶</div><div className="font-mono text-lg text-slate-100">{last.a.toFixed(2)}%</div><div className={tone(prev ? last.a - prev.a : null)}>本週 {pp(prev ? last.a - prev.a : null)}pp・{last.n1000 ?? "—"} 人</div></div>
        <div className="rounded-lg border border-[#243247] px-3 py-2"><div className="text-[#8b97ab]">400 張大戶</div><div className="font-mono text-lg text-slate-100">{last.b.toFixed(2)}%</div><div className={tone(prev ? last.b - prev.b : null)}>本週 {pp(prev ? last.b - prev.b : null)}pp</div></div>
        <div className="rounded-lg border border-[#243247] px-3 py-2"><div className="text-[#8b97ab]">股東人數</div><div className="font-mono text-lg text-slate-100">{last.people.toLocaleString()}</div><div className={tone(-(last.people - first.people))}>{rows.length} 週 {int(last.people - first.people)} 人</div></div>
        <div className="rounded-lg border border-[#243247] px-3 py-2"><div className="text-[#8b97ab]">週收盤</div><div className="font-mono text-lg text-slate-100">{last.close ?? "不知道"}</div><div className={tone(first.close && last.close ? last.close - first.close : null)}>{first.close && last.close ? `${md(first.d)} ${first.close} → ${pct((last.close / first.close - 1) * 100)}` : "—"}</div></div>
      </div>
      <ResponsiveContainer width="100%" height={240}>
        <ComposedChart data={rows} margin={{ top: 5, right: 0, bottom: 0, left: -5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#243247" vertical={false} />
          <XAxis dataKey="d" tickFormatter={md} tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
          <YAxis yAxisId="pct" unit="%" domain={["auto", "auto"]} tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
          <YAxis yAxisId="px" orientation="right" domain={["auto", "auto"]} tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={{ background: "#0d1220", border: "1px solid #243247", fontSize: 12 }} labelStyle={{ color: "#94a3b8" }}
            formatter={(v, n) => [typeof v === "number" ? (n === "週收盤" ? String(v) : `${v.toFixed(2)}%`) : String(v), String(n)]} />
          <Legend formatter={(v) => <span className="text-xs text-slate-400">{v}</span>} />
          <Bar yAxisId="pct" dataKey="b" name="400 張以上" fill="#14b8a6" fillOpacity={0.35} />
          <Bar yAxisId="pct" dataKey="a" name="千張以上" fill="#2dd4bf" fillOpacity={0.8} />
          <Line yAxisId="px" dataKey="close" name="週收盤" stroke="#f05252" strokeWidth={2} dot connectNulls />
        </ComposedChart>
      </ResponsiveContainer>
      <div className="overflow-x-auto rounded-lg border border-[#243247]">
        <table className="w-full text-xs whitespace-nowrap font-mono">
          <thead><tr className="text-[#8b97ab] border-b border-[#243247]"><th className="px-2 py-1.5 text-left font-normal">週</th>{rows.map((r) => <th key={r.d} className="px-2 py-1.5 text-right font-normal">{md(r.d)}</th>)}</tr></thead>
          <tbody>
            {([["400 張%", (r: typeof last) => r.b.toFixed(2)], ["千張%", (r: typeof last) => r.a.toFixed(2)], ["千張人數", (r: typeof last) => r.n1000 ?? "—"],
              ["股東人數", (r: typeof last) => r.people.toLocaleString()], ["週收盤", (r: typeof last) => r.close ?? "—"]] as [string, (r: typeof last) => React.ReactNode][]).map(([lab, f]) => (
              <tr key={lab} className="border-b border-[#243247]/50 last:border-0"><td className="px-2 py-1.5 text-[#8b97ab] font-sans">{lab}</td>{rows.map((r) => <td key={r.d} className="px-2 py-1.5 text-right text-slate-300">{f(r)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <div className="text-xs text-[#8b97ab] mb-1.5">本週各持股分級位移（{md(lens.prev)} → {md(lens.week!)}）：人數變化／持股比重變化</div>
        {!levels ? (
          <div className="text-xs text-[#8b97ab]">不知道：各分級資料從 {lens.levelsFrom ? md(lens.levelsFrom) : "12/18"} 起才開始存，要兩週都有才算得出來（前一週只回補成交值前 300 名）。</div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 text-xs">
            {levels.map(([dp, dpct], k) => ({ k, dp, dpct })).reverse().map(({ k, dp, dpct }) => (
              <div key={k} className="flex items-center gap-2 py-1 border-b border-[#243247]/50">
                <span className="w-20 text-slate-300">{lens.levelNames[k]}</span>
                <span className={`w-16 text-right font-mono ${tone(-dp)}`}>{int(dp)} 人</span>
                <span className="flex-1 h-1.5 rounded bg-[#243247] overflow-hidden"><span className={`block h-full ${dpct >= 0 ? "bg-[#f05252]" : "bg-[#22c55e]"}`} style={{ width: `${Math.min(100, Math.abs(dpct) * 25)}%` }} /></span>
                <span className={`w-16 text-right font-mono ${tone(dpct)}`}>{pp(dpct)}pp</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function RankTable({ rows, lens, desc }: { rows: Row[]; lens: Lens; desc: boolean }) {
  const cols: XColumn<Row>[] = [
    { key: "name", label: "股票", render: (r) => <span className="inline-flex items-center"><StockCell code={r.code} name={r.name} />{r.sector && r.sector !== "其他" && <span className="ml-1 text-[10px] text-[#64748b]">{r.sector}</span>}<Tags tags={r.tags} /></span> },
    { key: "d400", label: "大戶Δ", align: "right", sort: (r) => r.d400, render: (r) => <span className={`font-mono ${tone(r.d400)}`}>{pp(r.d400)}</span> },
    { key: "d1000", label: "千張Δ", align: "right", sort: (r) => r.d1000, render: (r) => <span className={`font-mono ${tone(r.d1000)}`}>{pp(r.d1000)}</span> },
    { key: "dRetail", label: "散戶Δ", align: "right", sort: (r) => r.dRetail, render: (r) => <span className={`font-mono ${tone(r.dRetail)}`}>{pp(r.dRetail)}</span> },
    { key: "dPeople", label: "人數Δ", align: "right", sort: (r) => r.dPeople, render: (r) => <span className={`font-mono ${tone(r.dPeople)}`}>{int(r.dPeople)}</span> },
    { key: "chg", label: "本週漲跌", align: "right", sort: (r) => r.chg, render: (r) => <span className={`font-mono ${tone(r.chg)}`}>{pct(r.chg)}</span> },
    { key: "p400", label: "大戶%", align: "right", sort: (r) => r.p400, render: (r) => <span className="font-mono text-slate-400">{r.p400.toFixed(1)}</span> },
  ];
  return <ExpandTable<Row> rows={rows} columns={cols} rowKey={(r) => r.code} detail={(r) => <Spotlight code={r.code} lens={lens} />} initialSort={{ key: "d400", desc }} />;
}

function SwapView({ lens }: { lens: Lens }) {
  const groups: [string, string][] = [["續買", "上週增、本週再增"], ["回頭車", "上週減、本週增"], ["下車", "上週增、本週減"], ["續賣", "上週減、本週再減"]];
  return (
    <div className="space-y-4">
      {groups.map(([k, why]) => {
        const g = lens.swap[k];
        return (
          <div key={k} className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 mb-2">
              <span className="text-base font-bold text-slate-100">{k} <span className="text-[#14b8a6]">{g.n}</span> 檔</span>
              <span className="text-xs text-[#8b97ab]">{why}</span>
              <span className="ml-auto text-xs text-[#8b97ab]">本週漲跌 平均 <span className={tone(g.avg)}>{pct(g.avg)}</span>・中位 <span className={tone(g.med)}>{pct(g.med)}</span>・上漲 {g.upN}/{g.n}</span>
            </div>
            {!g.rows.length ? <div className="text-xs text-[#8b97ab]">0 檔</div> : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-x-4 text-xs">
                {g.rows.map((x) => (
                  <div key={x.code} className="flex items-center gap-2 py-1 border-b border-[#243247]/50">
                    <span className="flex-1 truncate text-slate-200">{x.name || x.code} <span className="text-[#64748b]">{x.code}</span></span>
                    <span className="font-mono text-[#8b97ab]">{pp(x.prev)}→{pp(x.now)}</span>
                    <span className={`w-14 text-right font-mono ${tone(x.chg)}`}>{pct(x.chg)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
      <Note>只列本週大戶（400 張以上）變動 ≥ 1pp 的股票；箭頭是「上週 → 本週」大戶增減（pp）；漲跌是兩個資料日收盤比。</Note>
    </div>
  );
}

function CardView({ lens }: { lens: Lens }) {
  const c = lens.cards[lens.cards.length - 1];
  const s = lens.summary;
  if (!c) return <Empty>成績單要兩週以上全市場資料。</Empty>;
  const chart = lens.cards.map((x) => ({ w: md(x.week), big: x.big, small: x.small, taiex: x.taiex }));
  return (
    <div className="space-y-6">
      <KpiRow>
        <Kpi label={`大戶買組（${md(c.week)} 增前 50）`} value={pct(c.big)} color={tone(c.big)} sub={`上漲 ${c.bigUp}/${c.bigN}`} />
        <Kpi label="大戶賣組（減前 50＝散戶買）" value={pct(c.small)} color={tone(c.small)} sub={`上漲 ${c.smallUp}/${c.smallN}`} />
        <Kpi label="加權同期（收→收）" value={pct(c.taiex)} color={tone(c.taiex)} />
        <Kpi label={`累計 ${s.weeks} 週 買組勝`} value={`${s.bigWins}/${s.weeks}`} unit="週" sub={`買組 ${pct(s.bigAvg)}・賣組 ${pct(s.smallAvg)}`} />
      </KpiRow>
      <div className="text-xs text-[#8b97ab]">
        {md(c.entry)} 開盤買 → {md(c.exit)} 收盤。最好：{c.best.map((p) => `${p.name} ${pct(p.ret)}`).join("、")}；最差：{c.worst.map((p) => `${p.name} ${pct(p.ret)}`).join("、")}
      </div>
      <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
        <div className="text-sm text-slate-200 mb-2">每週成績（名單週 → 下一週報酬）</div>
        <ResponsiveContainer width="100%" height={240}>
          <ComposedChart data={chart} margin={{ top: 5, right: 0, bottom: 0, left: -10 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#243247" vertical={false} />
            <XAxis dataKey="w" tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
            <YAxis unit="%" tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
            <ReferenceLine y={0} stroke="#475569" />
            <Tooltip contentStyle={{ background: "#0d1220", border: "1px solid #243247", fontSize: 12 }} labelStyle={{ color: "#94a3b8" }} formatter={(v, n) => [typeof v === "number" ? `${v.toFixed(2)}%` : "—", String(n)]} />
            <Legend formatter={(v) => <span className="text-xs text-slate-400">{v}</span>} />
            <Bar dataKey="big" name="大戶買組" fill="#14b8a6" isAnimationActive={false} />
            <Bar dataKey="small" name="大戶賣組" fill="#64748b" isAnimationActive={false} />
            <Bar dataKey="taiex" name="加權" fill="#f59e0b" fillOpacity={0.6} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="rounded-xl border border-[#243247] bg-[#0d1220] overflow-hidden">
        <div className="px-4 pt-3 text-sm text-slate-200">把大戶買組切開看（本週 {md(c.week)} 名單／{s.weeks} 週累計）</div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs whitespace-nowrap">
            <thead><tr className="text-[#8b97ab] border-b border-[#243247]">
              <th className="px-3 py-2 text-left font-normal">條件</th><th className="px-3 py-2 text-right font-normal">本週 檔數／平均</th><th className="px-3 py-2 text-left font-normal">對照</th><th className="px-3 py-2 text-right font-normal">本週 檔數／平均</th>
              <th className="px-3 py-2 text-right font-normal">累計 條件／對照</th><th className="px-3 py-2 text-right font-normal">條件勝週數</th>
            </tr></thead>
            <tbody>
              {lens.split.map((x) => (
                <tr key={x.a} className="border-b border-[#243247]/50 last:border-0">
                  <td className="px-3 py-2 text-slate-200">{x.a}</td>
                  <td className="px-3 py-2 text-right font-mono"><span className="text-[#8b97ab]">{x.curA.n}</span> <span className={tone(x.curA.avg)}>{pct(x.curA.avg)}</span></td>
                  <td className="px-3 py-2 text-[#8b97ab]">{x.b}</td>
                  <td className="px-3 py-2 text-right font-mono"><span className="text-[#8b97ab]">{x.curB.n}</span> <span className={tone(x.curB.avg)}>{pct(x.curB.avg)}</span></td>
                  <td className="px-3 py-2 text-right font-mono"><span className={tone(x.allA.avg)}>{pct(x.allA.avg)}</span> <span className="text-[#64748b]">／</span> <span className={tone(x.allB.avg)}>{pct(x.allB.avg)}</span></td>
                  <td className="px-3 py-2 text-right font-mono text-slate-300">{x.wins}/{x.weeks}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <Note>
        規律檢查（{s.weeks} 週）：加權下跌的 {s.downWeeks} 週裡，大戶買組比賣組抗跌 {s.bigWinsDown} 週；加權上漲的 {s.upWeeks} 週裡，賣組（散戶買）漲得比較多 {s.smallWinsUp} 週。
        大戶買組＝該週大戶（400 張以上）增加前 50 檔，賣組＝減少前 50 檔；集保資料週五晚上才公布，所以用下個交易日開盤買、下個資料日收盤算，等權平均、不含交易成本，漲停開盤買不到沒處理（偏樂觀）。
        只用全市場資料（10/08 起），樣本只有 {s.weeks} 週，是觀察紀錄，不是回測驗證過的策略。
      </Note>
    </div>
  );
}

function StockView({ lens, all }: { lens: Lens; all: { code: string; name: string }[] }) {
  const [code, setCode] = useState<string | null>(lens.up[0]?.code ?? null);
  const name = all.find((x) => x.code === code)?.name;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <div className="text-sm text-slate-200">{code ? `${name ?? ""} ${code}・籌碼特寫` : "選一檔股票"}</div>
        <div className="ml-auto"><SearchBox placeholder="查個股（代號或名稱）" items={all} onPick={setCode} /></div>
      </div>
      {code && <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4"><Spotlight key={code} code={code} lens={lens} /></div>}
    </div>
  );
}

export default function LensDashboard() {
  const { data, error } = useStaticJson<Lens>("chips/lens.json");
  const { data: holders } = useStaticJson<{ rows: [string, string][] }>("chips/holders.json");
  const [view, setView] = useState<View>("up");
  const all = useMemo(() => (holders?.rows ?? []).filter((r) => /^[1-9]\d{3}$/.test(r[0]) && r[1]).map((r) => ({ code: r[0], name: r[1] })), [holders]);

  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  if (!data.week) return <Empty>全市場集保資料不到 2 週，還算不出變化。</Empty>;
  const sw = data.swap;

  return (
    <div>
      <KpiRow>
        <Kpi label="資料週" value={md(data.week)} sub={`比 ${md(data.prev)}・${data.nStocks.toLocaleString()} 檔`} />
        <Kpi label="大戶增 ≥ 1pp" value={data.up.filter((r) => r.d400 >= 1).length} unit="檔" color="text-[#f05252]" />
        <Kpi label="大戶減 ≥ 1pp" value={data.down.length} unit="檔" color="text-[#22c55e]" />
        <Kpi label="續買／回頭車" value={`${sw["續買"]?.n ?? 0}／${sw["回頭車"]?.n ?? 0}`} unit="檔" color="text-[#14b8a6]" />
      </KpiRow>
      <div className="mb-3 overflow-x-auto">
        <Pills<View> value={view} onChange={setView} options={[
          { value: "up", label: "週增 TOP50" }, { value: "down", label: "週減榜" }, { value: "swap", label: "大戶換手" },
          { value: "card", label: "成績單" }, { value: "stock", label: "個股特寫" },
        ]} />
      </div>
      {view === "up" && <RankTable rows={data.up} lens={data} desc />}
      {view === "down" && (data.down.length ? <RankTable rows={data.down} lens={data} desc={false} /> : <Empty>0 檔：本週沒有大戶減少 ≥ 1pp 的股票。</Empty>)}
      {view === "swap" && <SwapView lens={data} />}
      {view === "card" && <CardView lens={data} />}
      {view === "stock" && <StockView lens={data} all={all} />}
      {(view === "up" || view === "down") && (
        <Note>
          點一列看「籌碼特寫」：13 週大戶走勢、股東人數、各持股分級位移。大戶＝400 張以上合計持股比例、千張＝1000 張以上、散戶＝50 張以下，Δ 單位 pp（百分點）；人數Δ＝股東人數增減。
          標籤：連買N／連賣N＝連續 N 週大戶增／減 ≥ 1pp；回頭車＝上週減、本週增 ≥ 1pp；下車＝上週增、本週減 ≥ 1pp；中大戶升格＝千張增 ≥ 0.3pp 且比大戶增得多；千張降級＝大戶減、千張減得更多。
          已剔除 ETF、興櫃、新上市／停牌；股本異動（增資、減資）要有各分級資料才剔得掉，12/18 以前的週沒剔除。紅＝增／漲，綠＝減／跌。
        </Note>
      )}
    </div>
  );
}
