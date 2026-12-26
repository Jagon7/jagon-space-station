"use client";

import { useMemo, useState } from "react";
import { ExternalLink } from "lucide-react";
import { useStaticJson } from "@/lib/static-json";
import { Empty, Kpi, KpiRow, Note, Pills, SearchBox } from "@/components/data-ui";

type Stock = { code: string; name: string; img: boolean };
type Expo = {
  id: string; name: string; place: string; region: string; theme: string; hi: boolean;
  status: "ok" | "tentative" | "pending"; start?: string | null; end?: string; eve?: string; month?: string; last?: string;
  stocks: Stock[]; missing: string[]; addWhy?: string; note?: string; fix?: string;
  src: string; srcKind: string; check?: { state: string; at: string | null };
};
type Data = { verifiedAt: string; checkedAt: string | null; events: Expo[] };
type Region = "all" | "台灣" | "海外";
type Show = "all" | "hi" | "past";

const WD = ["日", "一", "二", "三", "四", "五", "六"];
const TODAY = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
const wd = (d: string) => WD[new Date(`${d}T00:00:00Z`).getUTCDay()];
const left = (d: string) => Math.round((Date.parse(d) - Date.parse(TODAY)) / 86400e3);
const monthOf = (e: Expo) => (e.start ?? e.month ?? "").slice(0, 7);

function Tag({ children, cls }: { children: React.ReactNode; cls: string }) {
  return <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] ${cls}`}>{children}</span>;
}

function Stocks({ label, xs, onPick }: { label: string; xs: Stock[]; onPick: (c: string) => void }) {
  if (!xs.length) return null;
  return (
    <div className="flex gap-2 text-xs">
      <span className="shrink-0 pt-0.5 text-[#8b97ab]">{label}</span>
      <div className="flex flex-wrap gap-1.5">
        {xs.map((s) => (
          <button key={s.code} onClick={() => onPick(s.code)} className="rounded border border-[#243247] px-1.5 py-0.5 text-slate-200 hover:border-[#4f8cff]">
            {s.name}<span className="ml-1 font-mono text-[11px] text-[#8b97ab]">{s.code}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function Card({ e, onPick }: { e: Expo; onPick: (c: string) => void }) {
  const n = e.start ? left(e.start) : null;
  const img = e.stocks.filter((s) => s.img);
  const add = e.stocks.filter((s) => !s.img);
  const when = !e.start || n == null ? null : n > 0 ? `還有 ${n} 天` : (e.end ?? "") >= TODAY ? "展出中" : "已結束";
  return (
    <div className="grid gap-x-5 gap-y-2 px-4 py-4 sm:grid-cols-[8.5rem_1fr]">
      <div>
        {e.start && e.end ? (
          <>
            <div className="font-mono text-base font-semibold text-white">{md(e.start)}–{md(e.end)}</div>
            <div className="text-xs text-[#8b97ab]">週{wd(e.start)}～週{wd(e.end)}</div>
            <div className={`mt-0.5 text-xs ${n != null && n <= 14 && when !== "已結束" ? "text-[#f59e0b]" : "text-[#8b97ab]"}`}>{when}</div>
          </>
        ) : (
          <>
            <div className="text-sm font-semibold text-[#f59e0b]">日期待確認</div>
            <div className="text-xs text-[#8b97ab]">2026 年：{e.last}</div>
          </>
        )}
      </div>
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {e.hi && <span className="text-[#f59e0b]" title="台股題材較大">★</span>}
          <span className="font-semibold text-white">{e.name}</span>
          <span className="text-xs text-[#8b97ab]">{e.place}</span>
          {e.status === "tentative" && <Tag cls="bg-[#f59e0b]/15 text-[#f59e0b]">日期待再確認</Tag>}
          {e.check?.state === "changed" && <Tag cls="bg-[#f05252]/15 text-[#f05252]">官網日期可能有變</Tag>}
        </div>
        <div className="text-sm text-slate-300">{e.theme}</div>
        <Stocks label="概念股" xs={img} onPick={onPick} />
        <Stocks label={img.length ? "補充" : "相關股"} xs={add} onPick={onPick} />
        {e.missing.length > 0 && <div className="text-xs text-[#f59e0b]">查不到行情的代號：{e.missing.join("、")}</div>}
        {[e.fix, e.note, e.addWhy].filter(Boolean).map((t) => <div key={t} className="text-xs leading-relaxed text-[#8b97ab]">{t}</div>)}
        <a href={e.src} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-[#60a5fa] hover:underline">
          {e.status === "pending" ? "2026 年資料來源" : `日期來源（${e.srcKind}）`}<ExternalLink className="h-3 w-3" />
        </a>
      </div>
    </div>
  );
}

export default function ExpoCalendar() {
  const { data, error } = useStaticJson<Data>("expo.json");
  const [region, setRegion] = useState<Region>("all");
  const [show, setShow] = useState<Show>("all");
  const [only, setOnly] = useState<string | null>(null);

  const months = useMemo(() => {
    const m = new Map<string, Expo[]>();
    for (const e of data?.events ?? []) {
      const past = !!e.end && e.end < TODAY;
      if (only ? !e.stocks.some((s) => s.code === only) : (region !== "all" && e.region !== region) || past !== (show === "past") || (show === "hi" && !e.hi)) continue;
      m.set(monthOf(e), [...(m.get(monthOf(e)) ?? []), e]);
    }
    return [...m.entries()];
  }, [data, region, show, only]);

  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const live = data.events.filter((e) => !e.end || e.end >= TODAY);
  const next = live.find((e) => e.hi && e.start && e.start > TODAY);
  const stocks = [...new Map(data.events.flatMap((e) => e.stocks).map((s) => [s.code, { code: s.code, name: s.name }])).values()];
  const picked = stocks.find((s) => s.code === only);

  return (
    <div>
      <Note>
        ★ 是台股題材較大的展會。Telegram 會在 ★ 開幕前 14 天提醒一次，所有展會在開幕前最後一個交易日再提醒一次；每週一自動核對讀得到的官網，打不開的要靠人工確認。
        「概念股」是使用者給的清單，代號已核對；「補充」「相關股」多半依主要業務對應，不等於參展名單。
      </Note>
      <KpiRow>
        <Kpi label="下一場 ★" value={next?.start ? md(next.start) : "—"} sub={next?.name} />
        <Kpi label="未來 30 天" value={live.filter((e) => e.start && left(e.start) >= 0 && left(e.start) <= 30).length} unit="場" />
        <Kpi label="已有日期" value={live.filter((e) => e.status !== "pending").length} unit="場" />
        <Kpi label="日期待確認" value={live.filter((e) => e.status === "pending").length} unit="場" color="text-[#f59e0b]" />
      </KpiRow>
      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center">
        <Pills<Region> value={region} onChange={(v) => { setRegion(v); setOnly(null); }} options={[{ value: "all", label: "全部" }, { value: "台灣", label: "台灣" }, { value: "海外", label: "海外" }]} />
        <Pills<Show> value={show} onChange={(v) => { setShow(v); setOnly(null); }} options={[{ value: "all", label: "未結束" }, { value: "hi", label: "只看 ★" }, { value: "past", label: "已結束" }]} />
        <div className="lg:ml-auto"><SearchBox placeholder="查股票對應的展會" items={stocks} onPick={setOnly} /></div>
      </div>
      {only && (
        <button onClick={() => setOnly(null)} className="mb-3 text-xs text-[#8b97ab] hover:text-[#4f8cff]">← {picked?.name} {only} 相關的展會，按這裡回到全部</button>
      )}
      {!months.length ? <Empty>沒有符合的展會。</Empty> : (
        <div className="space-y-5">
          {months.map(([m, xs]) => (
            <section key={m} className="overflow-hidden rounded-xl border border-[#243247] bg-[#0d1220]">
              <h2 className="flex items-baseline border-b border-[#243247] bg-[#0a0f1a] px-4 py-2.5 text-sm font-semibold text-white">
                {m.slice(0, 4)} 年 {Number(m.slice(5))} 月<span className="ml-auto text-xs font-normal text-[#8b97ab]">{xs.length} 場</span>
              </h2>
              <div className="divide-y divide-[#243247]/60">{xs.map((e) => <Card key={e.id} e={e} onPick={setOnly} />)}</div>
            </section>
          ))}
        </div>
      )}
      <p className="mt-3 text-xs text-[#7c8aa0]">人工查證日期：{data.verifiedAt}{data.checkedAt ? `・官網自動核對：${data.checkedAt.slice(0, 10)}（${data.events.filter((e) => e.check?.state === "ok").length} 場對得上）` : ""}</p>
    </div>
  );
}
