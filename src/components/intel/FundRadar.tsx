"use client";

import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, ExternalLink } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Kpi, KpiRow, Note, Pills } from "@/components/data-ui";

type Verdict = "好" | "偏好" | "普通" | "偏差" | "差";
type Rev = { code: string; name: string; ind: string; month: string; rev: number; yoy: number; mom: number | null; acc: number | null; high: number; cum: number | null; verdict: Verdict; why: string[]; note: string };
type Self = { code: string; name: string; per: string; pt: number; base: number; yoy: number | null; verdict: Verdict; tag: string; eps: number | null; src: string; note: string };
type Conf = {
  code: string; name: string; date: string; verdict: Verdict; basis: string[]; thin: boolean; tone: number | null; pct: number | null; pos: number; neg: number; ai: boolean;
  topPos: string[]; topNeg: string[]; prev: { date: string; tone: number | null; pos: number; neg: number } | null; delta: number | null;
  newPos: string[]; gonePos: string[]; newNeg: string[]; nums: string[]; revMonth: string | null; revYoy: number | null; revMom: number | null;
  good: string[]; bad: string[]; titles: string[]; url: string | null;
};
type Data = { updatedAt: string; today: string; revMonth: string | null; rev: Rev[]; self: Self[]; conf: Conf[]; counts: Record<string, Record<string, number>> };
type Tab = "conf" | "rev" | "self";
type Filter = "all" | "good" | "bad";

const COLOR: Record<Verdict, string> = {
  好: "text-[#ef4444] border-[#ef4444]/40 bg-[#ef4444]/10",
  偏好: "text-[#f97316] border-[#f97316]/40 bg-[#f97316]/10",
  普通: "text-[#94a3b8] border-[#94a3b8]/30 bg-[#94a3b8]/10",
  偏差: "text-[#4ade80] border-[#4ade80]/40 bg-[#4ade80]/10",
  差: "text-[#22c55e] border-[#22c55e]/50 bg-[#22c55e]/15",
};
const pct = (x: number | null | undefined, d = 0) => (x == null ? "不知道" : `${x >= 0 ? "+" : ""}${(x * 100).toFixed(d)}%`);
const yi = (k: number) => `${(k / 1e5).toFixed(k >= 1e6 ? 0 : 1)} 億`;
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const keep = (v: Verdict, f: Filter) => f === "all" || (f === "good" ? v === "好" || v === "偏好" : v === "差" || v === "偏差");

function Badge({ v }: { v: Verdict }) {
  return <span className={`text-[11px] px-1.5 py-px rounded border font-semibold ${COLOR[v]}`}>{v}</span>;
}

function Head({ name, code, v, right }: { name: string; code: string; v: Verdict; right?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge v={v} />
      <span className="text-white font-semibold">{name}</span>
      <span className="font-mono text-xs text-[#8b97ab]">{code}</span>
      {right && <span className="ml-auto text-[11px] text-[#8b97ab]">{right}</span>}
    </div>
  );
}

function ConfCard({ c }: { c: Conf }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
      <Head name={c.name} code={c.code} v={c.verdict} right={`${md(c.date)} 法說${c.ai ? "・有 AI 摘要（含 Q&A）" : "・只有新聞"}`} />
      <div className="mt-2 grid gap-1 text-[12.5px] text-slate-300 sm:grid-cols-2">
        <div>樂觀程度：{c.thin ? <span className="text-[#f59e0b]">資料太少不判讀（正面字 {c.pos}、負面字 {c.neg}，多半只有新聞標題）</span> : <><b className="font-mono">{c.tone == null ? "不知道" : c.tone.toFixed(2)}</b>（近一年法說第 {c.pct == null ? "?" : Math.round(c.pct * 100)} 百分位；正面字 {c.pos}、負面字 {c.neg}）</>}</div>
        <div>
          跟上次比：{c.prev ? <>{md(c.prev.date)} 是 {c.prev.tone?.toFixed(2) ?? "不知道"} → <b className={c.delta != null && c.delta < 0 ? "text-[#22c55e]" : "text-[#ef4444]"}>{c.delta != null ? `${c.delta >= 0 ? "+" : ""}${c.delta.toFixed(2)}` : "不知道"}</b></> : "沒有上一次的紀錄"}
        </div>
        <div>最近月營收（{c.revMonth ?? "—"}）：年增 {pct(c.revYoy)}、月增 {pct(c.revMom)}</div>
        <div className="text-[#8b97ab]">正面：{c.topPos.join("、") || "—"}｜負面：{c.topNeg.join("、") || "—"}</div>
      </div>
      <div className="mt-2 text-[12px] text-[#cbd5e1]">判讀依據：{c.basis.join("；")}</div>
      {c.prev && (c.newPos.length > 0 || c.gonePos.length > 0 || c.newNeg.length > 0) && (
        <div className="mt-2 text-[12px] text-slate-400">
          用字變化：{c.newPos.length > 0 && <>這次多了 <span className="text-[#ef4444]">{c.newPos.join("、")}</span>；</>}
          {c.gonePos.length > 0 && <>少了 <span className="text-[#94a3b8]">{c.gonePos.join("、")}</span>；</>}
          {c.newNeg.length > 0 && <>新的負面字 <span className="text-[#22c55e]">{c.newNeg.join("、")}</span></>}
        </div>
      )}
      {c.nums.length > 0 && <div className="mt-1 text-[12px] text-slate-400">數字：{c.nums.join("｜")}</div>}
      <button onClick={() => setOpen(!open)} className="mt-2 inline-flex items-center gap-1 text-[12px] text-[#a78bfa]">
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}最正面／最負面的句子
      </button>
      {open && (
        <div className="mt-2 space-y-1.5 text-[12.5px] leading-relaxed">
          {c.titles.map((t, i) => <div key={`t${i}`} className="text-slate-200">{t}</div>)}
          {c.good.map((t, i) => <div key={`g${i}`} className="text-[#fca5a5]">＋ {t}</div>)}
          {c.bad.map((t, i) => <div key={`b${i}`} className="text-[#86efac]">－ {t}</div>)}
          {c.url && <a href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[#60a5fa]">原文 <ExternalLink className="w-3 h-3" /></a>}
        </div>
      )}
    </div>
  );
}

export default function FundRadar() {
  const { data, error } = useStaticJson<Data>("fund_radar.json");
  const [tab, setTab] = useState<Tab>("conf");
  const [f, setF] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const hit = (name: string, code: string) => !q || name.includes(q) || code.includes(q);
  const conf = useMemo(() => (data?.conf ?? []).filter((r) => keep(r.verdict, f) && hit(r.name, r.code)), [data, f, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const rev = useMemo(() => (data?.rev ?? []).filter((r) => keep(r.verdict, f) && hit(r.name, r.code)), [data, f, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const slf = useMemo(() => (data?.self ?? []).filter((r) => keep(r.verdict, f) && hit(r.name, r.code)), [data, f, q]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <Empty>資料讀取失敗</Empty>;
  if (!data) return <Empty>載入中…</Empty>;
  const c = data.counts;
  const gb = (k: string) => `好 ${(c[k]?.["好"] ?? 0) + (c[k]?.["偏好"] ?? 0)}／差 ${(c[k]?.["差"] ?? 0) + (c[k]?.["偏差"] ?? 0)}`;
  return (
    <div>
      <Note>
        月營收、自結、法說會放在同一頁，每一筆都給「好／偏好／普通／偏差／差」判讀，判讀依據都列出來。
        法說的樂觀程度是關鍵字計分（正面字 − 負面字），換成在近一年所有法說裡的百分位，再跟同一家上一次法說比，不是逐字稿的語意判讀。
        更新：{data.updatedAt.replace("T", " ")}
      </Note>
      <KpiRow>
        <Kpi label="近 60 天法說" value={data.conf.length} unit="場" sub={gb("conf")} />
        <Kpi label={`月營收（最新 ${data.revMonth ?? "—"}）`} value={data.rev.length} unit="家" sub={gb("rev")} />
        <Kpi label="自結" value={data.self.length} unit="家" sub={gb("self")} />
        <Kpi label="今天" value={data.today} />
      </KpiRow>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <Pills value={tab} onChange={setTab} options={[{ value: "conf", label: "法說會" }, { value: "rev", label: "月營收" }, { value: "self", label: "自結" }]} />
        <Pills value={f} onChange={setF} options={[{ value: "all", label: "全部" }, { value: "good", label: "好／偏好" }, { value: "bad", label: "差／偏差" }]} />
        <input value={q} onChange={(e) => setQ(e.target.value.trim())} placeholder="代號或名稱" className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-1.5 text-sm text-white w-40" />
      </div>
      {tab === "conf" && (conf.length ? <div className="grid gap-3 lg:grid-cols-2">{conf.map((r) => <ConfCard key={`${r.code}${r.date}`} c={r} />)}</div> : <Empty>沒有符合的法說</Empty>)}
      {tab === "rev" && (rev.length ? (
        <div className="grid gap-2 lg:grid-cols-2">
          {rev.slice(0, 300).map((r) => (
            <div key={`${r.code}${r.month}`} className="rounded-xl border border-[#243247] bg-[#0d1220] p-3">
              <Head name={r.name} code={r.code} v={r.verdict} right={`${r.month}・${yi(r.rev)}・${r.ind}`} />
              <div className="mt-1.5 text-[12.5px] text-slate-300">{r.why.join("・")}{r.cum != null && `・累計年增 ${pct(r.cum)}`}</div>
              {r.note && <div className="mt-1 text-[11.5px] text-[#8b97ab]">公司說明：{r.note}</div>}
            </div>
          ))}
        </div>
      ) : <Empty>沒有符合的公司</Empty>)}
      {tab === "self" && (slf.length ? (
        <div className="grid gap-2 lg:grid-cols-2">
          {slf.map((r) => (
            <div key={`${r.code}${r.per}`} className="rounded-xl border border-[#243247] bg-[#0d1220] p-3">
              <Head name={r.name} code={r.code} v={r.verdict} right={r.per} />
              <div className="mt-1.5 text-[12.5px] text-slate-300">
                {r.tag}・稅前 {yi(r.pt)}（去年 {yi(r.base)}，{r.src}）{r.eps != null && `・估稅前 EPS ${r.eps.toFixed(2)} 元`}
              </div>
              {r.note && <div className="mt-1 text-[11.5px] text-[#8b97ab]">公司說明：{r.note}</div>}
            </div>
          ))}
        </div>
      ) : <Empty>沒有符合的公司</Empty>)}
    </div>
  );
}
