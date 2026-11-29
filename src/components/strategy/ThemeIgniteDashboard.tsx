"use client";

import { useStaticJson } from "@/lib/static-json";
import { Kpi, KpiRow, Note, SortTable, type Column } from "@/components/data-ui";

type Member = { code: string; name: string; r20: number | null; newHigh: boolean; valYi: number };
type Feat = { r20: number; r60: number; rs60: number; ab50: number; br60: number; vol: number | null };
type Ev = Feat & { group: string; date: string; n: number; strong: boolean; since: number; exSince: number; maxSince: number; members?: Member[] };
type Near = Feat & { group: string; n: number; gap: number; members: Member[] };
type Data = {
  updatedAt: string; asof: string; today: Ev[]; recent: Ev[]; near: Near[];
  backtest: { base120: number[]; ignite120: number[]; vol120: number[]; ab50120: number[]; dblBase: number[]; dblIgnite: number[]; dblVol: number[]; dblAb50: number[]; parts: string[] };
};

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const pct = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const num = (v: React.ReactNode, cls = "text-slate-300") => <span className={`font-mono ${cls}`}>{v}</span>;

function Members({ ms }: { ms: Member[] }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {ms.map((m) => (
        <span key={m.code} className="rounded border border-[#243247] bg-[#0b1020] px-2 py-0.5 text-xs whitespace-nowrap">
          {m.newHigh && <span className="mr-1 text-[#f59e0b]">●</span>}
          <span className="text-slate-200">{m.name}</span>
          <span className="ml-1 font-mono text-[10px] text-[#7c8aa0]">{m.code}</span>
          <span className={`ml-1.5 font-mono ${tone(m.r20)}`}>{pct(m.r20)}</span>
        </span>
      ))}
    </div>
  );
}

function Card({ e, near }: { e: Ev | Near; near?: boolean }) {
  const strong = "strong" in e && e.strong;
  return (
    <div className={`rounded-xl border ${strong ? "border-[#ea580c]/60" : "border-[#243247]"} bg-[#0d1220] p-4`}>
      <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-base font-semibold text-white">{strong && "⭐ "}{e.group}</span>
        <span className="text-xs text-[#7c8aa0]">{e.n} 檔</span>
        {near && "gap" in e && <span className="text-xs text-[#f59e0b]">離一年相對新高 {pct(e.gap)}</span>}
      </div>
      <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
        <span>20 日 {num(pct(e.r20), tone(e.r20))}</span>
        <span>60 日 {num(pct(e.r60), tone(e.r60))}</span>
        <span>相對強弱 60 日 {num(pct(e.rs60), tone(e.rs60))}</span>
        <span>量比 {num(e.vol ?? "—", (e.vol ?? 0) >= 1.5 ? "text-[#f59e0b]" : "text-slate-300")}</span>
        <span>站上 MA50 {num(`${e.ab50}%`, e.ab50 >= 80 ? "text-[#f59e0b]" : "text-slate-300")}</span>
        <span>創 60 日高 {num(`${e.br60}%`)}</span>
      </div>
      {e.members && <Members ms={e.members} />}
    </div>
  );
}

export default function ThemeIgniteDashboard() {
  const { data, error } = useStaticJson<Data>("theme_ignite.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const bt = data.backtest;
  const strongRecent = data.recent.filter((r) => r.strong);
  const cols: Column<Ev>[] = [
    { key: "date", label: "點火日", sort: (r) => r.date, render: (r) => num(md(r.date)) },
    { key: "group", label: "族群", render: (r) => <span className="whitespace-nowrap text-slate-200">{r.strong && <span className="text-[#ea580c]">⭐ </span>}{r.group}<span className="ml-1 text-[10px] text-[#7c8aa0]">{r.n} 檔</span></span> },
    { key: "since", label: "點火後", align: "right", sort: (r) => r.since, render: (r) => num(pct(r.since), tone(r.since)) },
    { key: "exSince", label: "相對全市場", align: "right", sort: (r) => r.exSince, render: (r) => num(pct(r.exSince), tone(r.exSince)) },
    { key: "maxSince", label: "點火後最高", align: "right", sort: (r) => r.maxSince, render: (r) => num(pct(r.maxSince), tone(r.maxSince)) },
    { key: "r60", label: "點火時 60 日", align: "right", sort: (r) => r.r60, render: (r) => num(pct(r.r60), tone(r.r60)) },
    { key: "vol", label: "量比", align: "right", sort: (r) => r.vol, render: (r) => num(r.vol ?? "—", (r.vol ?? 0) >= 1.5 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "ab50", label: "站上 MA50", align: "right", sort: (r) => r.ab50, render: (r) => num(`${r.ab50}%`, r.ab50 >= 80 ? "text-[#f59e0b]" : "text-slate-300") },
  ];
  return (
    <div>
      <KpiRow>
        <Kpi label={`今天點火（${md(data.asof)} 收盤）`} value={data.today.length} unit="個族群" sub={`⭐ 較強 ${data.today.filter((x) => x.strong).length} 個`} color={data.today.length ? "text-[#ea580c]" : "text-white"} />
        <Kpi label="接近點火（相對新高 3% 內）" value={data.near.length} unit="個族群" />
        <Kpi label="近 120 個交易日點火" value={data.recent.length} unit="次" sub={`⭐ ${strongRecent.length} 次`} />
        <Kpi label="點火後 120 日超額（回測 2023+）" value={pct(bt.ignite120[2])} sub={`一般族群 ${pct(bt.base120[2])}；⭐ 一年內翻倍 ${bt.dblVol[2]}%（一般 ${bt.dblBase[2]}%）`} color="text-[#f05252]" />
      </KpiRow>

      <h2 className="mb-3 text-base font-semibold text-white">今天點火</h2>
      {data.today.length ? (
        <div className="mb-8 grid gap-3 lg:grid-cols-2">{data.today.map((e) => <Card key={e.group} e={e} />)}</div>
      ) : (
        <p className="mb-8 text-sm text-[#8b97ab]">{md(data.asof)} 沒有族群第一次創一年相對新高。</p>
      )}

      <h2 className="mb-3 text-base font-semibold text-white">接近點火（觀察）</h2>
      {data.near.length ? (
        <div className="mb-8 grid gap-3 lg:grid-cols-2">{data.near.map((e) => <Card key={e.group} e={e} near />)}</div>
      ) : (
        <p className="mb-8 text-sm text-[#8b97ab]">目前沒有族群的相對強弱在一年新高 3% 以內。</p>
      )}

      <h2 className="mb-3 text-base font-semibold text-white">近 120 個交易日點火紀錄與之後表現</h2>
      <SortTable<Ev> rows={data.recent} columns={cols} rowKey={(r) => r.group + r.date} initialSort={{ key: "date", desc: true }} limit={40} />

      <div className="mt-8">
        <Note>
          族群＝MoneyDJ 產業分類併寬（例：記憶體、銅箔基板、被動元件），成員等權指數；相對強弱＝族群指數 ÷ 全市場等權指數。
          點火＝相對強弱創 250 日新高、而且之前 120 個交易日都沒創過（第一次轉強）；⭐＝量比（族群成交 20 日 ÷ 120 日）≥ 1.5 或成員站上 MA50 ≥ 80%。
        </Note>
        <Note>
          回測 2013 起 241 個族群（{bt.parts.join("／")}）：點火後 120 日相對全市場超額 {bt.ignite120.map((v) => pct(v)).join("／")}（一般族群 {bt.base120.map((v) => pct(v)).join("／")}）；
          ＋量比 ≥ 1.5 {bt.vol120.map((v) => pct(v)).join("／")}，一年內翻倍 {bt.dblVol.map((v) => `${v}%`).join("／")}（一般 {bt.dblBase.map((v) => `${v}%`).join("／")}）；
          ＋站上 MA50 ≥ 80% {bt.ab50120.map((v) => pct(v)).join("／")}。個案：銅箔基板 2025/5/28、PCB 7/29、記憶體 9/5、被動元件 9/18 點火，當時都已離 4/9 低點約 +50%，之後再漲 1～7 倍。
          點火是「題材成形」的確認，不是最低點，而且多數點火不會變成大題材；個股進場再看 EP、突破與停損。● ＝個股今天創 60 日新高。
        </Note>
      </div>
    </div>
  );
}
