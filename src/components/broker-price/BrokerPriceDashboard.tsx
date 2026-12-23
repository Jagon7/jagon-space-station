"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { atPrice, byBroker, ladder, parseFile, type BrokerRow, type Parsed } from "./parse";
import KChart, { useDayBar } from "./KChart";
import { useBranchFlow } from "./branchFlow";
import { useStaticJson } from "@/lib/static-json";

const KEY = "jss.brokerPrice.v1";
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const n0 = (v: number | null | undefined, d = 0) => (v == null || !Number.isFinite(v) ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: d, minimumFractionDigits: 0 }));
const tone = (v: number) => (v > 0 ? "text-[#f05252]" : v < 0 ? "text-[#22c55e]" : "text-[#8b97ab]");
type SortKey = "net" | "buy" | "sell" | "total" | "netAmt" | "buyAvg" | "sellAvg";
type Filter = "all" | "buy" | "sell";

function load(): Parsed[] {
  try { return JSON.parse(localStorage.getItem(KEY) ?? "[]") as Parsed[]; } catch { return []; }
}

export default function BrokerPriceDashboard() {
  const [files, setFiles] = useState<Parsed[]>([]);
  const [cur, setCur] = useState<string | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [sort, setSort] = useState<{ k: SortKey; desc: boolean }>({ k: "net", desc: true });
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"stock" | "branch">("stock");
  const [saveErr, setSaveErr] = useState(false);
  const [drag, setDrag] = useState(false);
  const inp = useRef<HTMLInputElement>(null);
  const { data: idx } = useStaticJson<Record<string, [string, ...unknown[]]>>("stocks.json");
  const nm = (f: Parsed) => f.name || idx?.[f.code]?.[0] || "";

  useEffect(() => {
    const f = load();
    setFiles(f);
    if (f.length) setCur(f[f.length - 1].id);
  }, []);
  const persist = (f: Parsed[]) => {
    setFiles(f);
    try { localStorage.setItem(KEY, JSON.stringify(f)); setSaveErr(false); } catch { setSaveErr(true); }
  };
  const add = async (list: FileList | null) => {
    if (!list?.length) return;
    const got = await Promise.all([...list].map(parseFile));
    const ids = new Set(got.map((g) => g.id));
    const next = [...files.filter((f) => !ids.has(f.id)), ...got];
    persist(next);
    setCur(got[got.length - 1].id);
    setPick(null);
  };

  const p = files.find((f) => f.id === cur) ?? null;
  const agg = useMemo(() => (p ? byBroker(p) : null), [p]);
  const rows = useMemo(() => {
    if (!agg) return [];
    const t = q.trim();
    const r = agg.rows.filter((x) => (filter === "buy" ? x.net > 0 : filter === "sell" ? x.net < 0 : true) && (!t || x.b.includes(t) || x.n.includes(t)));
    const v = (x: BrokerRow) => (x[sort.k] ?? -Infinity) as number;
    return r.sort((a, b) => (sort.desc ? v(b) - v(a) : v(a) - v(b)));
  }, [agg, sort, filter, q]);
  const sel = pick ?? rows[0]?.b ?? null;
  const selRow = agg?.rows.find((r) => r.b === sel) ?? null;
  const lad = useMemo(() => (p ? ladder(p, sel) : []), [p, sel]);
  const day = useDayBar(p?.code ?? null, p?.date ?? "");
  const mx = Math.max(1, ...lad.map((l) => Math.max(l.buy, l.sell)));
  const { flow, msg: flowMsg } = useBranchFlow(p?.code ?? "", selRow?.b ?? null, selRow?.n ?? "", p?.date ?? "");
  const pxRef = useRef<HTMLElement>(null);
  const [pxPick, setPx] = useState<number | null | undefined>(undefined);
  const prices = useMemo(() => (p ? [...new Set(p.fills.map((f) => f.p))].sort((a, b) => b - a) : []), [p]);
  const px = pxPick === undefined ? (day && prices.includes(day[4]) ? day[4] : prices[0] ?? null) : pxPick;
  const pxAll = useMemo(() => (p && px != null ? atPrice(p, px) : []), [p, px]);
  const pxBuy = useMemo(() => pxAll.filter((r) => r.buy > 0).sort((a, b) => b.buy - a.buy), [pxAll]);
  const pxSell = useMemo(() => pxAll.filter((r) => r.sell > 0).sort((a, b) => b.sell - a.sell), [pxAll]);
  const pxMx = Math.max(1, pxBuy[0]?.buy ?? 0, pxSell[0]?.sell ?? 0);

  const th = (k: SortKey, label: string) => (
    <th className="cursor-pointer whitespace-nowrap px-2 py-2 text-right font-normal hover:text-slate-200" onClick={() => setSort({ k, desc: sort.k === k ? !sort.desc : true })}>
      {label}{sort.k === k ? (sort.desc ? " ▼" : " ▲") : ""}
    </th>
  );
  const mark = (price: number) => {
    const m: string[] = [];
    if (day) { if (price === day[1]) m.push("開"); if (price === day[2]) m.push("高"); if (price === day[3]) m.push("低"); if (price === day[4]) m.push("收"); }
    else { if (price === agg?.hi) m.push("高"); if (price === agg?.lo) m.push("低"); }
    return m.join(" ");
  };

  return (
    <div className="space-y-4">
      <section
        className={`${box} p-4 ${drag ? "border-[#4f8cff]" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files); }}>
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => inp.current?.click()} className="rounded-md bg-[#4f8cff] px-3 py-1.5 text-sm font-semibold text-white hover:bg-[#3b7af0]">上傳 CSV</button>
          <input ref={inp} type="file" accept=".csv,text/csv" multiple className="hidden" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <span className="text-xs text-[#8b97ab]">可一次選多檔、或拖進這個框。檔案只在你的瀏覽器裡解析，不會傳到任何伺服器；會記在這台裝置的瀏覽器，下次打開還在。</span>
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-[#7c8aa0]">
          格式：證交所「個股買賣日報表」或櫃買「券商買賣證券成交價量資訊」下載的 CSV（Big5 或 UTF-8 都可以，單位股會換成張）。
          上傳多檔不同股票，下面「單一分點進出」才看得到同一個分點在這些股票的買賣。
        </p>
        {saveErr && <p className="mt-1 text-[11px] text-[#f59e0b]">瀏覽器儲存空間不夠，這次的檔案關掉頁面後就不見了；可以先刪掉舊檔。</p>}
        {files.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2">
            {files.map((f) => (
              <span key={f.id} className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${f.id === cur ? "border-[#4f8cff] bg-[#4f8cff]/15 text-white" : "border-[#243247] text-[#a3adbd]"}`}>
                <button onClick={() => { setCur(f.id); setPick(null); setPx(undefined); setTab("stock"); }}>{f.code} {nm(f)}・{f.date || "日期不知道"}</button>
                <button aria-label="刪除" className="text-[#7c8aa0] hover:text-[#f05252]" onClick={() => { const nx = files.filter((x) => x.id !== f.id); persist(nx); if (cur === f.id) setCur(nx[nx.length - 1]?.id ?? null); }}>✕</button>
              </span>
            ))}
            <button className="text-[11px] text-[#7c8aa0] hover:text-[#f05252]" onClick={() => { persist([]); setCur(null); }}>全部清除</button>
          </div>
        )}
      </section>

      {!files.length ? (
        <section className={`${box} p-8 text-center text-sm text-[#8b97ab]`}>還沒有檔案。上傳某檔股票當天的分點買賣 CSV，就會列出所有分點的買賣超和各價位明細。</section>
      ) : (
        <>
          <div className="flex gap-2 text-xs">
            {([["stock", "分點排行（單一股票）"], ["branch", "單一分點進出（已上傳的股票）"]] as const).map(([k, l]) => (
              <button key={k} onClick={() => setTab(k)} className={`rounded-md px-3 py-1.5 ${tab === k ? "bg-[#4f8cff] text-white" : "bg-[#141c2e] text-[#a3adbd]"}`}>{l}</button>
            ))}
          </div>
          {tab === "stock" && p && agg && (
            <>
              {p.warn.length > 0 && <div className="rounded-md border border-[#f59e0b]/40 bg-[#f59e0b]/10 px-3 py-2 text-[11px] text-[#f59e0b]">{p.file}：{p.warn.join("；")}</div>}
              <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
                <span className="text-base font-semibold text-white">{p.code} {nm(p)}</span>
                <label className="flex items-center gap-1">交易日
                  <input type="date" value={p.date} onChange={(e) => persist(files.map((f) => (f.id === p.id ? { ...f, date: e.target.value, warn: f.warn.filter((w) => !w.includes("日期")) } : f)))}
                    className="rounded bg-[#141c2e] px-1.5 py-0.5 font-mono text-slate-200 [color-scheme:dark]" />
                  {!p.date && <span className="text-[#f59e0b]">檔案沒有日期，請選</span>}
                </label>
                <span>成交 {n0(agg.vol)} 張（CSV 合計）</span>
                <span>{agg.rows.length} 個分點</span>
                {day && <span>收盤 <span className="font-mono text-slate-200">{day[4]}</span>・站內成交量 {n0(day[5])} 張</span>}
              </div>
              <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
                <div className="min-w-0 space-y-4">
                <section className={`${box} min-w-0`}>
                  <div className="flex flex-wrap items-center gap-2 px-3 pt-3 pb-2 text-xs">
                    {([["all", "全部"], ["buy", "買超"], ["sell", "賣超"]] as const).map(([k, l]) => (
                      <button key={k} onClick={() => { setFilter(k); setSort({ k: "net", desc: k !== "sell" }); }}
                        className={`rounded px-2.5 py-1 ${filter === k ? "bg-[#4f8cff] text-white" : "bg-[#141c2e] text-[#a3adbd]"}`}>{l}</button>
                    ))}
                    <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="找分點（代號或名稱）" className="ml-auto w-40 rounded bg-[#141c2e] px-2 py-1 text-slate-200 placeholder:text-[#5b6b82]" />
                  </div>
                  <div className="max-h-[640px] overflow-auto">
                    <table className="w-full min-w-[860px] text-xs">
                      <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                        <th className="px-2 py-2 text-left font-normal">分點代號</th><th className="px-2 py-2 text-left font-normal">券商分點</th>
                        {th("buy", "買進張數")}{th("sell", "賣出張數")}{th("net", "淨買賣超")}{th("buyAvg", "買進均價")}{th("sellAvg", "賣出均價")}
                        <th className="whitespace-nowrap px-2 py-2 text-right font-normal" title="淨買超 ÷ 所有買超分點的淨買超合計（賣超同理）">佔買／賣超 %</th>
                        <th className="whitespace-nowrap px-2 py-2 text-right font-normal" title="(買進＋賣出) ÷ (2 × 成交量)">佔成交 %</th>
                        {th("total", "買賣總和")}{th("netAmt", "淨額（千元）")}
                      </tr></thead>
                      <tbody className="font-mono">
                        {rows.map((r) => (
                          <tr key={r.b} onClick={() => setPick(r.b)} className={`cursor-pointer border-b border-[#1a2436] hover:bg-[#141c2e] ${r.b === sel ? "bg-[#4f8cff]/15" : ""}`}>
                            <td className="px-2 py-1.5 text-[#8b97ab]">{r.b}</td>
                            <td className={`whitespace-nowrap px-2 font-sans ${r.net > 0 ? "text-[#f9a8b4]" : r.net < 0 ? "text-[#86efac]" : "text-slate-300"}`}>{r.n}</td>
                            <td className="px-2 text-right text-slate-300">{n0(r.buy)}</td><td className="px-2 text-right text-slate-300">{n0(r.sell)}</td>
                            <td className={`px-2 text-right font-semibold ${tone(r.net)}`}>{n0(r.net)}</td>
                            <td className="px-2 text-right text-slate-300">{n0(r.buyAvg, 2)}</td><td className="px-2 text-right text-slate-300">{n0(r.sellAvg, 2)}</td>
                            <td className={`px-2 text-right ${tone(r.net)}`}>{n0(r.share, 1)}</td><td className="px-2 text-right text-[#8b97ab]">{n0(r.volShare, 1)}</td>
                            <td className="px-2 text-right text-slate-300">{n0(r.total)}</td><td className={`px-2 text-right ${tone(r.netAmt)}`}>{n0(r.netAmt)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className="px-3 py-2 text-[11px] text-[#7c8aa0]">點一列：右邊換成這個分點在各價位的買賣，日 K 下方換成它近半年每日買賣超和累計（不是實際庫存）。張數有小數是零股。</p>
                </section>
                {px != null ? (
                  <section ref={pxRef} className={`${box} min-w-0`}>
                    <div className="flex items-center gap-2 rounded-t-xl bg-[#8b5cf6]/20 px-3 py-2 text-sm">
                      <span className="font-semibold text-white">股價</span>
                      <select value={px} onChange={(e) => setPx(Number(e.target.value))} className="rounded bg-[#141c2e] px-2 py-1 font-mono text-slate-200 [color-scheme:dark]" aria-label="選價位">
                        {prices.map((v) => <option key={v} value={v}>{v}{mark(v) ? ` ${mark(v)}` : ""}</option>)}
                      </select>
                      <span className="text-xs text-[#8b97ab]">買方 {pxBuy.length} 個・賣方 {pxSell.length} 個分點</span>
                      <button onClick={() => setPx(null)} className="ml-auto text-xs text-[#8b97ab] hover:text-white" aria-label="關閉">✕</button>
                    </div>
                    <div className="grid max-h-[480px] grid-cols-2 items-start overflow-auto">
                      {([["買張", pxBuy, "buy", "bg-[#f05252]/60"], ["賣張", pxSell, "sell", "bg-[#22c55e]/60"]] as const).map(([h, list, k, bar], i) => (
                        <table key={k} className={`w-full table-fixed text-xs ${i ? "border-l border-[#243247]" : ""}`}>
                          <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                            <th className="hidden w-14 px-2 py-1.5 text-left font-normal sm:table-cell">代號</th>
                            <th className="px-2 py-1.5 text-left font-normal">券商名稱</th>
                            <th className="w-[42%] px-2 py-1.5 text-right font-normal">{h}</th>
                          </tr></thead>
                          <tbody className="font-mono">
                            {list.map((r) => (
                              <tr key={r.b} onClick={() => setPick(r.b)} title={`${r.n}（${r.b}）：點一下切換分點`} className={`cursor-pointer border-b border-[#1a2436] hover:bg-[#141c2e] ${r.b === sel ? "bg-[#4f8cff]/15" : ""}`}>
                                <td className="hidden px-2 py-1 text-[#8b97ab] sm:table-cell">{r.b}</td>
                                <td className="truncate px-2 py-1 font-sans text-slate-200">{r.n}</td>
                                <td className="px-2"><div className="flex items-center justify-end gap-1"><div className={`h-3 rounded-sm ${bar}`} style={{ width: `${(r[k] / pxMx) * 70}%` }} /><span className="text-slate-300">{n0(r[k])}</span></div></td>
                              </tr>
                            ))}
                            {!list.length && <tr><td colSpan={3} className="px-2 py-2 text-[#7c8aa0]">這個價位沒有分點{k === "buy" ? "買" : "賣"}。</td></tr>}
                          </tbody>
                        </table>
                      ))}
                    </div>
                    <p className="px-3 py-1.5 text-[10px] text-[#7c8aa0]">兩邊各自由大到小排；點右邊分價表的價位也會切換到這裡。點分點可切換分價表和歷史圖。</p>
                  </section>
                ) : (
                  <button onClick={() => setPx(undefined)} className="text-xs text-[#4f8cff] hover:underline">顯示某價位的分點買賣明細</button>
                )}
                </div>

                <div className="space-y-4">
                  <section className={box}>
                    <div className="flex items-baseline justify-between rounded-t-xl bg-[#f05252]/20 px-3 py-2">
                      <span className="text-sm font-semibold text-white">{selRow ? `${selRow.n}（${selRow.b}）` : "全部分點"}</span>
                      {selRow && <span className={`font-mono text-xs ${tone(selRow.net)}`}>淨 {n0(selRow.net)} 張</span>}
                    </div>
                    <div className="max-h-[360px] overflow-auto">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
                          <th className="px-2 py-1.5 text-left font-normal">價格</th><th className="px-2 py-1.5 text-left font-normal">買</th><th className="px-2 py-1.5 text-left font-normal">賣</th>
                        </tr></thead>
                        <tbody className="font-mono">
                          {lad.map((l) => (
                            <tr key={l.p} onClick={() => { setPx(l.p); requestAnimationFrame(() => pxRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })); }} title="點價位：看這個價位所有分點的買賣" className={`cursor-pointer border-b border-[#1a2436] hover:bg-[#141c2e] ${px === l.p ? "bg-[#f59e0b]/15" : ""}`}>
                              <td className="whitespace-nowrap px-2 py-1 text-slate-200">{l.p} <span className="font-sans text-[10px] text-[#f59e0b]">{mark(l.p)}</span></td>
                              <td className="w-[40%] px-2"><div className="flex items-center gap-1"><div className="h-3 rounded-sm bg-[#f05252]/70" style={{ width: `${(l.buy / mx) * 75}%` }} /><span className="text-slate-300">{n0(l.buy)}</span></div></td>
                              <td className="w-[40%] px-2"><div className="flex items-center gap-1"><div className="h-3 rounded-sm bg-[#22c55e]/70" style={{ width: `${(l.sell / mx) * 75}%` }} /><span className="text-slate-300">{n0(l.sell)}</span></div></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="px-3 py-1.5 text-[10px] text-[#7c8aa0]">點價位看這個價位所有分點的買賣。{day ? "開高低收取站內當天日 K。" : "站內沒有當天日 K，只標 CSV 裡的最高、最低成交價。"}</p>
                  </section>
                  {/^[0-9A-Z]{4,6}$/.test(p.code) && <section className={box}><KChart code={p.code} date={p.date} flow={flow} flowMsg={flowMsg} /></section>}
                </div>
              </div>
            </>
          )}
          {tab === "branch" && <BranchTab files={files} initial={sel} nm={nm} />}
        </>
      )}
    </div>
  );
}

function BranchTab({ files, initial, nm }: { files: Parsed[]; initial: string | null; nm: (f: Parsed) => string }) {
  const all = useMemo(() => files.map((f) => ({ f, agg: byBroker(f) })), [files]);
  const brokers = useMemo(() => {
    const m = new Map<string, { n: string; tot: number }>();
    for (const { agg } of all) for (const r of agg.rows) { const x = m.get(r.b) ?? { n: r.n, tot: 0 }; x.tot += Math.abs(r.netAmt); m.set(r.b, x); }
    return [...m.entries()].sort((a, b) => b[1].tot - a[1].tot);
  }, [all]);
  const [b, setB] = useState<string | null>(initial);
  const [q, setQ] = useState("");
  const cur = b ?? brokers[0]?.[0] ?? null;
  const list = all.map(({ f, agg }) => ({ f, r: agg.rows.find((x) => x.b === cur) })).filter((x) => x.r).sort((x, y) => Math.abs(y.r!.netAmt) - Math.abs(x.r!.netAmt));
  const opts = brokers.filter(([k, v]) => !q || k.includes(q) || v.n.includes(q)).slice(0, 300);
  return (
    <section className={box}>
      <div className="flex flex-wrap items-center gap-2 px-3 pt-3 pb-2 text-xs">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="找分點" className="w-32 rounded bg-[#141c2e] px-2 py-1 text-slate-200 placeholder:text-[#5b6b82]" />
        <select value={cur ?? ""} onChange={(e) => setB(e.target.value)} className="max-w-[16rem] rounded bg-[#141c2e] px-2 py-1 text-slate-200">
          {opts.map(([k, v]) => <option key={k} value={k}>{k} {v.n}</option>)}
        </select>
        <span className="text-[#7c8aa0]">只看得到已上傳的 {files.length} 個檔案；這個分點當天其他股票的買賣不知道。</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-xs">
          <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
            {["股票", "日期", "買進張數", "賣出張數", "淨買賣超", "買進均價", "賣出均價", "淨額（千元）"].map((h, i) => <th key={h} className={`px-2 py-2 font-normal ${i < 2 ? "text-left" : "text-right"}`}>{h}</th>)}
          </tr></thead>
          <tbody className="font-mono">
            {list.map(({ f, r }) => (
              <tr key={f.id} className="border-b border-[#1a2436]">
                <td className="whitespace-nowrap px-2 py-1.5 font-sans"><span className="text-slate-200">{nm(f) || f.code}</span><span className="ml-1.5 font-mono text-[#8b97ab]">{f.code}</span></td>
                <td className="px-2 text-[#8b97ab]">{f.date || "—"}</td>
                <td className="px-2 text-right text-slate-300">{n0(r!.buy)}</td><td className="px-2 text-right text-slate-300">{n0(r!.sell)}</td>
                <td className={`px-2 text-right font-semibold ${tone(r!.net)}`}>{n0(r!.net)}</td>
                <td className="px-2 text-right text-slate-300">{n0(r!.buyAvg, 2)}</td><td className="px-2 text-right text-slate-300">{n0(r!.sellAvg, 2)}</td>
                <td className={`px-2 text-right ${tone(r!.netAmt)}`}>{n0(r!.netAmt)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.length && <div className="px-3 py-4 text-xs text-[#7c8aa0]">這個分點在已上傳的檔案裡沒有買賣。</div>}
      </div>
    </section>
  );
}
