"use client";

import { useRef, useState } from "react";
import { useStaticJson } from "@/lib/static-json";
import { Kpi, KpiRow, Note, SortTable, type Column } from "@/components/data-ui";

type Member = { code: string; name: string; r20: number | null; newHigh: boolean; valYi: number; score: number; r60: number; hi250: number;
  volr: number | null; mcap: number | null; yoy: number | null; align: boolean };
type Grp = Feat & { group: string; n: number; gap: number; ignited: string | null; strongIg: boolean; members: Member[] };
type Feat = { r20: number; r60: number; rs60: number; ab50: number; br60: number; vol: number | null };
type Ev = Feat & { group: string; date: string; n: number; strong: boolean; since: number; exSince: number; maxSince: number; members?: Member[] };
type Near = Feat & { group: string; n: number; gap: number; members: Member[] };
type Data = {
  updatedAt: string; asof: string; today: Ev[]; recent: Ev[]; near: Near[]; groups: Grp[];
  scoreNote: { top10: number[]; bottom10: number[]; inGroupTop3: number[]; inGroupAll: number[]; parts: string[] };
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
          {m.valYi >= 0.3 && m.score != null && <span className="ml-1.5 font-mono text-[10px] text-[#f59e0b]">{m.score.toFixed(1)}</span>}
        </span>
      ))}
    </div>
  );
}

function Card({ e, near, onOpen }: { e: Ev | Near; near?: boolean; onOpen: (g: string) => void }) {
  const strong = "strong" in e && e.strong;
  return (
    <div onClick={() => onOpen(e.group)} className={`cursor-pointer rounded-xl border ${strong ? "border-[#ea580c]/60" : "border-[#243247]"} bg-[#0d1220] p-4 hover:border-[#4f8cff]`}>
      <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-base font-semibold text-white">{strong && "⭐ "}{e.group}</span>
        <span className="text-xs text-[#7c8aa0]">{e.n} 檔</span>
        {near && "gap" in e && <span className="text-xs text-[#f59e0b]">離一年相對新高 {pct(e.gap)}</span>}
        <span className="ml-auto text-xs text-[#4f8cff]">看全部股票 →</span>
      </div>
      <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
        <span>20 日 {num(pct(e.r20), tone(e.r20))}</span>
        <span>60 日 {num(pct(e.r60), tone(e.r60))}</span>
        <span>相對強弱 60 日 {num(pct(e.rs60), tone(e.rs60))}</span>
        <span>量比 {num(e.vol ?? "—", (e.vol ?? 0) >= 1.5 ? "text-[#f59e0b]" : "text-slate-300")}</span>
        <span>站上 MA50 {num(`${e.ab50}%`, e.ab50 >= 80 ? "text-[#f59e0b]" : "text-slate-300")}</span>
        <span>創 60 日高 {num(`${e.br60}%`)}</span>
      </div>
      {e.members && <Members ms={e.members.slice(0, 8)} />}
    </div>
  );
}

function GroupPanel({ g, note, onClose }: { g: Grp; note: Data["scoreNote"]; onClose: () => void }) {
  const cols: Column<Member>[] = [
    { key: "name", label: "股票", render: (m) => (
      <span className="whitespace-nowrap">{m.newHigh && <span className="mr-1 text-[#f59e0b]">●</span>}<span className="text-slate-200">{m.name}</span>
        <span className="ml-1.5 font-mono text-xs text-[#8b97ab]">{m.code}</span></span>) },
    { key: "score", label: "噴出分數", align: "right", sort: (m) => (m.valYi < 0.3 ? -1 : m.score), render: (m) => m.valYi < 0.3
      ? num("量少", "text-[#475569]") : num(m.score.toFixed(2), m.score >= 3 ? "text-[#f05252] font-semibold" : m.score >= 1.5 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "r20", label: "20 日", align: "right", sort: (m) => m.r20, render: (m) => num(pct(m.r20), tone(m.r20)) },
    { key: "r60", label: "60 日", align: "right", sort: (m) => m.r60, render: (m) => num(pct(m.r60), tone(m.r60)) },
    { key: "hi250", label: "離一年高", align: "right", sort: (m) => m.hi250, render: (m) => num(`${(m.hi250 - 100).toFixed(1)}%`, m.hi250 >= 95 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "volr", label: "今日量比", align: "right", sort: (m) => m.volr, render: (m) => num(m.volr ?? "—", (m.volr ?? 0) >= 1.5 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "yoy", label: "營收年增", align: "right", sort: (m) => m.yoy, render: (m) => num(m.yoy == null ? "—" : pct(m.yoy, 0), tone(m.yoy)) },
    { key: "align", label: "多頭排列", align: "right", sort: (m) => (m.align ? 1 : 0), render: (m) => num(m.align ? "✓" : "—", m.align ? "text-[#f05252]" : "text-[#475569]") },
    { key: "mcap", label: "市值（億）", align: "right", sort: (m) => m.mcap, render: (m) => num(m.mcap?.toLocaleString() ?? "—", "text-[#8b97ab]") },
    { key: "valYi", label: "日均成交（億）", align: "right", sort: (m) => m.valYi, render: (m) => num(m.valYi, "text-[#8b97ab]") },
  ];
  return (
    <div className="mb-8 rounded-xl border border-[#4f8cff]/50 bg-[#0d1220] p-4">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-lg font-semibold text-white">{g.group}</span>
        <span className="text-xs text-[#7c8aa0]">{g.n} 檔</span>
        {g.ignited && <span className="text-xs text-[#ea580c]">{g.strongIg ? "⭐ " : ""}{md(g.ignited)} 點火</span>}
        <span className="text-xs text-[#8b97ab]">離一年相對新高 {pct(g.gap)}・20 日 {pct(g.r20)}・60 日 {pct(g.r60)}・量比 {g.vol ?? "—"}・站上 MA50 {g.ab50}%</span>
        <button onClick={onClose} className="ml-auto rounded border border-[#243247] px-2 py-0.5 text-xs text-[#8b97ab] hover:text-white">關閉</button>
      </div>
      <SortTable<Member> rows={g.members} columns={cols} rowKey={(m) => m.code} initialSort={{ key: "score", desc: true }} limit={60} rank />
      <p className="mt-3 text-[11px] leading-relaxed text-[#7c8aa0]">
        噴出分數＝各因子「之後 60 日漲 ≥ 50%」機率的倍數相乘（近 60 日漲幅、離一年高點、今日量比、市值、營收年增、多頭排列、創 60 日新高；倍數只用 2012-18 回測）。
        樣本外驗證（{note.parts.join("／")}）：全市場分數最高 1/10 之後 60 日漲 ≥ 50% 的機率 {note.top10.join("％／")}%，最低 1/10 只有 {note.bottom10.join("％／")}%；
        族群內前 3 名 {note.inGroupTop3.join("％／")}%（族群平均 {note.inGroupAll.join("％／")}%）。小型股、已經強勢、接近一年高點的分數高——是「比較會噴」，不代表一定會漲、也比較會跌。日均成交 &lt; 3,000 萬的不給分數。
      </p>
    </div>
  );
}

export default function ThemeIgniteDashboard() {
  const { data, error } = useStaticJson<Data>("theme_ignite.json");
  const [sel, setSel] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const open = (g: string) => {
    setSel(g);
    setTimeout(() => panelRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  };
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const bt = data.backtest;
  const selected = sel ? (data.groups ?? []).find((g) => g.group === sel) ?? null : null;
  const gcols: Column<Grp>[] = [
    { key: "group", label: "族群", render: (r) => <span className="whitespace-nowrap text-[#4f8cff]">{r.ignited && <span className="text-[#ea580c]">{r.strongIg ? "⭐" : "🔥"} </span>}{r.group}<span className="ml-1 text-[10px] text-[#7c8aa0]">{r.n} 檔</span></span> },
    { key: "gap", label: "離一年相對新高", align: "right", sort: (r) => r.gap, render: (r) => num(pct(r.gap), r.gap >= -3 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "ignited", label: "點火日", align: "right", sort: (r) => r.ignited ?? "", render: (r) => num(r.ignited ? md(r.ignited) : "—", r.ignited ? "text-[#ea580c]" : "text-[#475569]") },
    { key: "r20", label: "20 日", align: "right", sort: (r) => r.r20, render: (r) => num(pct(r.r20), tone(r.r20)) },
    { key: "r60", label: "60 日", align: "right", sort: (r) => r.r60, render: (r) => num(pct(r.r60), tone(r.r60)) },
    { key: "vol", label: "量比", align: "right", sort: (r) => r.vol, render: (r) => num(r.vol ?? "—", (r.vol ?? 0) >= 1.5 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "ab50", label: "站上 MA50", align: "right", sort: (r) => r.ab50, render: (r) => num(`${r.ab50}%`, r.ab50 >= 80 ? "text-[#f59e0b]" : "text-slate-300") },
    { key: "top", label: "分數最高", render: (r) => <span className="whitespace-nowrap text-xs text-slate-300">{r.members.filter((m) => m.valYi >= 0.3).slice(0, 3).map((m) => m.name).join("、")}</span> },
  ];
  const today = data.today.filter((x) => x.strong), nWeak = data.today.length - today.length;   // 沒過量能／站上 50 日線條件的不推、不列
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
        <Kpi label={`今天點火（${md(data.asof)} 收盤）`} value={today.length} unit="個族群" sub={nWeak ? `另有 ${nWeak} 個不符合條件，已排除` : undefined} color={today.length ? "text-[#ea580c]" : "text-white"} />
        <Kpi label="接近點火（相對新高 3% 內）" value={data.near.length} unit="個族群" />
        <Kpi label="近 120 個交易日點火" value={data.recent.length} unit="次" sub={`⭐ ${strongRecent.length} 次`} />
        <Kpi label="點火後 120 日超額（回測 2023+）" value={pct(bt.ignite120[2])} sub={`一般族群 ${pct(bt.base120[2])}；⭐ 一年內翻倍 ${bt.dblVol[2]}%（一般 ${bt.dblBase[2]}%）`} color="text-[#f05252]" />
      </KpiRow>

      <h2 className="mb-3 text-base font-semibold text-white">今天點火</h2>
      {nWeak > 0 && <p className="mb-2 text-xs text-[#7c8aa0]">另有 {nWeak} 個族群創新高，但量沒放大 1.5 倍、也不到 8 成成員站上 50 日線，已排除。</p>}
      {today.length ? (
        <div className="mb-8 grid gap-3 lg:grid-cols-2">{today.map((e) => <Card key={e.group} e={e} onOpen={open} />)}</div>
      ) : (
        <p className="mb-8 text-sm text-[#8b97ab]">{md(data.asof)} 沒有族群符合點火條件。</p>
      )}

      <h2 className="mb-3 text-base font-semibold text-white">接近點火（觀察）</h2>
      {data.near.length ? (
        <div className="mb-8 grid gap-3 lg:grid-cols-2">{data.near.map((e) => <Card key={e.group} e={e} near onOpen={open} />)}</div>
      ) : (
        <p className="mb-8 text-sm text-[#8b97ab]">目前沒有族群的相對強弱在一年新高 3% 以內。</p>
      )}

      <div ref={panelRef} />
      {selected && <GroupPanel g={selected} note={data.scoreNote} onClose={() => setSel(null)} />}

      <h2 className="mb-3 text-base font-semibold text-white">全部族群（點族群看股票，依噴出分數排序）</h2>
      <div className="mb-8">
        <SortTable<Grp> rows={data.groups ?? []} columns={gcols} rowKey={(r) => r.group} initialSort={{ key: "gap", desc: true }} limit={40} onRowClick={(r) => open(r.group)} />
      </div>

      <h2 className="mb-3 text-base font-semibold text-white">近 120 個交易日點火紀錄與之後表現</h2>
      <SortTable<Ev> rows={data.recent} columns={cols} rowKey={(r) => r.group + r.date} initialSort={{ key: "date", desc: true }} limit={40} onRowClick={(r) => open(r.group)} />

      <div className="mt-8">
        <Note>
          怎麼買賣（2026-12-23 起）：族群點火隔天 13:25～13:30 收盤集合競價買，買族群內近 60 日漲幅前 3 名（隔天收盤漲停的那檔不買）；抱到第 121 個交易日 09:00 開盤賣。原則是台股常態開高走低，買收盤、賣早盤。
        </Note>
        <Note>
          族群＝每檔只歸一個主要業務（2026-12-25 起；例：記憶體、電路板材料、被動元件），成員等權指數；相對強弱＝族群指數 ÷ 全市場等權指數。
          點火＝相對強弱創 250 日新高、而且之前 120 個交易日都沒創過（第一次轉強）；⭐＝量比（族群成交 20 日 ÷ 120 日）≥ 1.5 或成員站上 MA50 ≥ 80%。
        </Note>
        <Note>
          回測 2013 起 164 個族群（{bt.parts.join("／")}）：點火後 120 日相對全市場超額 {bt.ignite120.map((v) => pct(v)).join("／")}（一般族群 {bt.base120.map((v) => pct(v)).join("／")}）；
          ＋量比 ≥ 1.5 {bt.vol120.map((v) => pct(v)).join("／")}，一年內翻倍 {bt.dblVol.map((v) => `${v}%`).join("／")}（一般 {bt.dblBase.map((v) => `${v}%`).join("／")}）；
          ＋站上 MA50 ≥ 80% {bt.ab50120.map((v) => pct(v)).join("／")}。個案：電路板材料 2025/5/23、PCB（印刷電路板＋載板＋軟板合併）8/1、記憶體 9/8、被動元件 9/22 點火，當時已離 4/9 低點 +40%～+56%，之後最多再漲 1.1～4.6 倍。
          點火是「題材成形」的確認，不是最低點，而且多數點火不會變成大題材；個股進場再看 EP、突破與停損。● ＝個股今天創 60 日新高。
        </Note>
      </div>
    </div>
  );
}
