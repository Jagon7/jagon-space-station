"use client";

import { useMemo, useState } from "react";
import { ExternalLink } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Kpi, KpiRow, Note, Pills } from "@/components/data-ui";

type News = {
  id: string; date: string; time: string; t: number; title: string; srcs: string[]; url: string | null;
  big: string[]; codes: [string, string][]; dir: number; score: number;
};
type Target = {
  id: string; date: string; code: string; name: string; broker: string; rating: string | null;
  target: number; prev: number | null; chg: number | null; kind: string; title: string; url: string | null;
};
type Day = { date: string; coop: News[]; capex: News[]; policy: News[]; guide: News[]; target: Target[] };
type Data = { updatedAt: string | null; cats: { id: string; name: string }[]; days: Day[] };
type Cat = "all" | "coop" | "capex" | "policy" | "guide" | "target";

const NEWS_CATS = [
  { id: "coop", name: "大廠合作案", color: "#4f8cff" },
  { id: "capex", name: "資本支出", color: "#f59e0b" },
  { id: "policy", name: "政府政策", color: "#a78bfa" },
  { id: "guide", name: "財測／展望", color: "#22d3ee" },
] as const;
const WEEK = ["日", "一", "二", "三", "四", "五", "六"];
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}（${WEEK[new Date(d + "T00:00:00+08:00").getDay()]}）`;
const price = (v: number | null) => (v == null ? "—" : v >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : String(v));

function Dir({ d }: { d: number }) {
  if (!d) return null;
  return (
    <span className={`shrink-0 text-[10px] font-bold px-1.5 py-px rounded border ${d > 0 ? "border-[#f05252]/40 text-[#f05252] bg-[#f05252]/10" : "border-[#22c55e]/40 text-[#22c55e] bg-[#22c55e]/10"}`}>
      {d > 0 ? "上修／擴大" : "下修／縮減"}
    </span>
  );
}

function NewsRow({ x }: { x: News }) {
  return (
    <li className="py-2.5 border-b border-[#1c2738] last:border-0">
      <div className="flex items-start gap-2 min-w-0">
        <Dir d={x.dir} />
        <div className="min-w-0 flex-1">
          {x.url ? (
            <a href={x.url} target="_blank" rel="noreferrer" className={`text-[13.5px] leading-snug break-words hover:text-[#4f8cff] ${x.score >= 4 ? "text-white font-semibold" : "text-slate-200"}`}>
              {x.title} <ExternalLink className="inline w-3 h-3 opacity-60" />
            </a>
          ) : (
            <span className="text-[13.5px] text-slate-200 break-words">{x.title}</span>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-[#7c8aa0]">
            <span className="font-mono">{x.time}</span>
            <span>{x.srcs[0]}{x.srcs.length > 1 ? ` 等 ${x.srcs.length} 家` : ""}</span>
            {x.big.map((b) => <span key={b} className="px-1.5 py-px rounded bg-[#1c2738] text-[#c7d2e3]">{b}</span>)}
            {x.codes.map(([c, n]) => <span key={c} className="px-1.5 py-px rounded bg-[#4f8cff]/10 text-[#8fb4ff] font-mono">{n}{c}</span>)}
            <span className="font-mono" title="重要性＝報導家數（最多算 6）＋1.5×大廠數＋有金額 1＋有方向 0.5＋有台股 0.5">重要性 {x.score}</span>
          </div>
        </div>
      </div>
    </li>
  );
}

function TargetRow({ r }: { r: Target }) {
  const up = r.chg != null && r.chg > 0;
  const down = r.chg != null && r.chg < 0;
  return (
    <li className="py-2.5 border-b border-[#1c2738] last:border-0 flex items-start justify-between gap-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-white font-semibold text-[13.5px]">{r.name}</span>
          <span className="font-mono text-[11px] text-[#8b97ab]">{r.code}</span>
          <span className="text-[11px] px-1.5 py-px rounded border border-[#4f8cff]/40 text-[#4f8cff] bg-[#4f8cff]/10">{r.broker}</span>
          {r.rating && <span className="text-[11px] text-[#c7d2e3]">{r.rating}</span>}
        </div>
        <div className="mt-1 text-[11px] text-[#7c8aa0] break-words">
          {r.url ? <a href={r.url} target="_blank" rel="noreferrer" className="hover:text-[#4f8cff]">{r.title}</a> : r.title}
        </div>
      </div>
      <div className="text-right shrink-0">
        <div className="font-mono text-[15px] font-bold text-white">{price(r.target)}</div>
        <div className={`text-[11px] font-mono ${up ? "text-[#f05252]" : down ? "text-[#22c55e]" : "text-[#8b97ab]"}`}>
          {r.chg == null ? "首次／未註明前次" : r.chg === 0 ? "維持" : `${price(r.prev)}→ ${up ? "+" : ""}${r.chg}%`}
        </div>
      </div>
    </li>
  );
}

function Section({ title, color, n, children }: { title: string; color: string; n: number; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
        <span className="inline-block w-2 h-2 rounded-full" style={{ background: color }} />
        {title}<span className="text-[11px] font-normal text-[#8b97ab]">{n} 則</span>
      </h3>
      {children}
    </section>
  );
}

export default function BriefDashboard() {
  const { data, error } = useStaticJson<Data>("intel/brief.json");
  const [cat, setCat] = useState<Cat>("all");
  const [day, setDay] = useState<string | null>(null);
  const [moveOnly, setMoveOnly] = useState(true);
  const cur = useMemo(() => (data?.days ?? []).find((d) => d.date === (day ?? data?.days[0]?.date)) ?? null, [data, day]);

  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  if (!data.days.length || !cur) return <Empty>還沒有快報資料（排程第一次抓完後才會出現）</Empty>;

  const nNews = NEWS_CATS.reduce((s, c) => s + cur[c.id].length, 0);
  const moved = cur.target.filter((r) => r.chg);
  const targets = moveOnly ? moved : cur.target;
  const show = (id: Cat) => cat === "all" || cat === id;

  return (
    <div>
      <Note>
        每天自動抓新聞標題，依關鍵字分成大廠合作案、資本支出、政府政策、財測／展望；同一件事多家媒體報導會合併，<b>報導家數越多、提到的國際大廠越多、有寫金額，重要性越高</b>，排越前面。
        「上修／下修」是從標題字眼判斷。Telegram 每天 07:00 後推一次最近 24 小時的重點。只是資訊整理，不是交易訊號。
      </Note>
      <KpiRow>
        <Kpi label="新聞" value={nNews} unit="則" sub={md(cur.date)} />
        {NEWS_CATS.slice(0, 3).map((c) => <Kpi key={c.id} label={c.name} value={cur[c.id].length} unit="則" />)}
        <Kpi label="目標價調整" value={moved.length} unit="檔" sub={`調升 ${moved.filter((r) => r.chg! > 0).length}・調降 ${moved.filter((r) => r.chg! < 0).length}`} />
      </KpiRow>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1.5">
          {data.days.slice(0, 7).map((d) => (
            <button key={d.date} onClick={() => setDay(d.date)}
              className={`text-xs px-2.5 py-1 rounded-md border ${d.date === cur.date ? "border-[#4f8cff] bg-[#4f8cff]/15 text-white" : "border-[#243247] text-[#8b97ab] hover:text-white"}`}>
              {md(d.date)}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-3 overflow-x-auto [&_button]:whitespace-nowrap">
        <Pills<Cat> value={cat} onChange={setCat}
          options={[{ value: "all", label: "全部" }, ...NEWS_CATS.map((c) => ({ value: c.id as Cat, label: c.name })), { value: "target", label: "券商目標價" }]} />
      </div>
      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        {NEWS_CATS.filter((c) => show(c.id)).map((c) => (
          <Section key={c.id} title={c.name} color={c.color} n={cur[c.id].length}>
            {cur[c.id].length ? <ul className="mt-1">{cur[c.id].slice(0, 40).map((x) => <NewsRow key={x.id} x={x} />)}</ul>
              : <p className="mt-2 text-[12px] text-[#8b97ab]">0 則：這天沒有抓到這類新聞</p>}
          </Section>
        ))}
        {show("target") && (
          <Section title="券商目標價" color="#f05252" n={targets.length}>
            <label className="mt-2 flex items-center gap-2 text-[11px] text-[#8b97ab]">
              <input type="checkbox" checked={moveOnly} onChange={(e) => setMoveOnly(e.target.checked)} /> 只看有寫前次的調升／調降（另有 {cur.target.length - moved.length} 份首次或未註明）
            </label>
            {targets.length ? <ul className="mt-1">{targets.slice(0, 60).map((r) => <TargetRow key={r.id} r={r} />)}</ul>
              : <p className="mt-2 text-[12px] text-[#8b97ab]">0 檔</p>}
          </Section>
        )}
      </div>
      {data.updatedAt && <p className="mt-4 text-[11px] text-[#7c8aa0] font-mono">新聞更新：{data.updatedAt.replace("T", " ").slice(0, 16)}</p>}
    </div>
  );
}
