"use client";

import { useStaticJson } from "@/lib/static-json";

// 融券最後回補日隔天放空：public/data/covernext.json（build_dt_extra.build_covernext）
// 名單、預告、紀錄是 scripts/covernext_live.py 寫的；回測數值照抄 docs/research/dt_covernext.md，沒有重算。
type Cand = { code: string; name: string; why: string; market?: string; rank?: number; close?: number; stop?: number; valYi?: number; shortRatio?: number | null; noDaytrade?: boolean };
type Trade = Cand & { date: string; open?: number | null; gap?: number | null; exit?: number | null; exitWhy?: string | null; ret?: number | null; fut?: string | null; futIn?: number | null; futOut?: number | null;
  futRet?: number | null; gapPct?: number | null; futWhy?: string; note?: string };
type Stat = { n: number; avg: number | null; win: number | null; nFut: number; futAvg: number | null; gapAvg: number | null };
type Sum = Stat & { reviewN: number; review: string; since: string; big: Stat; highShort: Stat };
type Data = { ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; start: string | null; cand: Cand[] | null; excluded: (Cand & { skip: string })[] | null;
  upcoming: { code: string; name: string; last: string; short: string; why: string }[] | null; stale: string[] | null; trades: Trade[] | null; summary: Sum | null;
  live: string | null; table: [string, string][]; img: string | null; btRecent: { date: string; code: string; name: string; ret: number | null; exit: string }[]; cases: string[] };

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const sg = (v: number | null | undefined) => (v == null ? "不知道" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

function Table({ head, min, children }: { head: string[]; min: string; children: React.ReactNode }) {
  return (
    <div className="max-h-[460px] overflow-auto">
      <table className={`w-full text-xs ${min}`}>
        <thead className="sticky top-0 bg-[#0d1220] text-[#8b97ab]"><tr className="border-b border-[#243247]">
          {head.map((h) => <th key={h} className="whitespace-nowrap px-3 py-2 text-left font-normal">{h}</th>)}
        </tr></thead>
        <tbody className="font-mono text-slate-300">{children}</tbody>
      </table>
    </div>
  );
}
const tr = "border-b border-[#1a2436]";
const td = "whitespace-nowrap px-3 py-1.5";
const Stock = ({ x }: { x: { code: string; name: string } }) => <td className={`${td} font-sans text-slate-200`}>{x.code} {x.name}</td>;

export default function CovernextDashboard() {
  const { data, error } = useStaticJson<Data>("covernext.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const cand = data.cand ?? [], out = data.excluded ?? [], up = data.upcoming ?? [], trades = data.trades ?? [], s = data.summary;
  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-[#f59e0b]/50 bg-[#f59e0b]/10 px-4 py-3 text-sm text-[#fbbf24]">
        <div className="font-semibold">已上線：程式只推播和記錄，不會下單。</div>
        <div className="mt-1 text-xs leading-relaxed">
          用股票價格回測，每筆 +0.36%、夏普 1.84。但那天現股多半不能先賣後買，實際只能用個股期，期貨能不能賺到一樣多還不知道。所以每筆都同時記股票價和個股期買賣價，滿 {s?.reviewN ?? 30} 筆再比較。
        </div>
      </div>

      <section className={box}>
        <div className="px-4 pt-3 pb-1 text-sm font-semibold text-white">{data.next ? `${data.next} 要放空的名單` : "名單"}</div>
        <p className="px-4 pb-2 text-[11px] leading-relaxed text-[#8b97ab]">
          {data.asof ? `${data.asof} 是最後回補日的股票。` : ""}09:00 開盤空個股期，13:30 收盤後回補。開盤漲停、跌停或已超過停損價的不空。
          {data.updatedAt ? ` 更新 ${data.updatedAt.slice(0, 16).replace("T", " ")}` : ""}
        </p>
        {(data.stale ?? []).map((x) => <p key={x} className="px-4 pb-2 text-xs text-[#f05252]">{x}，名單可能不完整。</p>)}
        {!data.ready ? <p className="px-4 pb-4 text-xs text-[#7c8aa0]">名單還沒產生。</p>
          : !cand.length ? <p className="px-4 pb-4 text-xs text-[#7c8aa0]">0 檔：{out.length ? `有 ${out.length} 檔是最後回補日，但都不符合條件。` : "這天沒有股票是融券最後回補日。"}</p> : (
          <Table min="min-w-[640px]" head={["名次", "股票", "原因", "昨收", "停損價（+7.5%）", "20 日均成交（億）", "5 天前券資比", "現股當沖"]}>
            {cand.map((c) => (
              <tr key={c.code} className={tr}>
                <td className={td}>{c.rank}</td><Stock x={c} /><td className={`${td} font-sans`}>{c.why}</td><td className={td}>{c.close}</td><td className={td}>{c.stop}</td>
                <td className={td}>{c.valYi}</td><td className={td}>{c.shortRatio == null ? "不知道" : `${c.shortRatio}%`}</td><td className={`${td} font-sans`}>{c.noDaytrade ? "不能先賣後買" : "沒列在暫停名單"}</td>
              </tr>))}
          </Table>)}
        {out.length > 0 && <p className="px-4 py-3 text-[11px] leading-relaxed text-[#7c8aa0]">不做：{out.map((x) => `${x.name} ${x.code}（${x.skip}）`).join("、")}</p>}
      </section>

      <section className={box}>
        <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">接下來的預告（有個股期的 {up.length} 檔）</div>
        {!up.length ? <p className="px-4 pb-4 text-xs text-[#7c8aa0]">目前沒有。</p> : (
          <Table min="min-w-[420px]" head={["放空日", "股票", "原因", "最後回補日"]}>
            {up.map((x) => <tr key={x.code + x.last} className={tr}><td className={td}>{x.short}</td><Stock x={x} /><td className={`${td} font-sans`}>{x.why}</td><td className={td}>{x.last}</td></tr>)}
          </Table>)}
        <p className="px-4 py-3 text-[11px] text-[#7c8aa0]">成交金額和股價條件要到最後回補日收盤才確定；日期以交易所公告為準，公司可能改期。</p>
      </section>

      <section className={box}>
        <div className="px-4 pt-3 pb-1 text-sm font-semibold text-white">上線後紀錄（只記錄、不下單）</div>
        <p className="px-4 pb-2 text-xs leading-relaxed text-[#8b97ab]">
          {s && s.n > 0 ? <>用股票價 {s.n} 筆，每筆 <span className={tone(s.avg)}>{sg(s.avg)}</span>、勝率 {s.win}%；用個股期 {s.nFut} 筆，每筆 <span className={tone(s.futAvg)}>{sg(s.futAvg)}</span>，比股票價 <span className={tone(s.gapAvg)}>{sg(s.gapAvg)}</span>。</> : `還沒有紀錄，從 ${data.start ?? "—"} 開始。`}
          {s ? ` ${s.review}。平均少賺超過 0.36% 就不能做。` : ""}
        </p>
        {trades.length > 0 && (
          <Table min="min-w-[900px]" head={["日期", "股票", "股票開盤", "股票出場", "用股票價", "個股期買賣價", "用個股期", "期貨 − 股票（成本前）", "備註"]}>
            {[...trades].reverse().map((t) => (
              <tr key={t.date + t.code} className={`${tr} ${t.ret == null ? "opacity-60" : ""}`}>
                <td className={td}>{t.date}</td><Stock x={t} /><td className={td}>{t.open ?? "—"}{t.gap != null ? `（${sg(t.gap)}）` : ""}</td>
                <td className={td}>{t.exit ?? "—"} <span className="font-sans text-[#8b97ab]">{t.exitWhy ?? ""}</span></td>
                <td className={`${td} ${tone(t.ret)}`}>{t.ret == null ? "—" : sg(t.ret)}</td>
                <td className={td}>{t.futIn ?? "不知道"} → {t.futOut ?? "不知道"}</td><td className={`${td} ${tone(t.futRet)}`}>{sg(t.futRet)}</td><td className={`${td} ${tone(t.gapPct)}`}>{sg(t.gapPct)}</td>
                <td className={`${td} font-sans text-[#8b97ab]`}>{[t.note, t.futWhy].filter(Boolean).join("；")}</td>
              </tr>))}
          </Table>)}
        <p className="px-4 py-3 text-[11px] text-[#7c8aa0]">股票價扣 0.23% 成本（和回測相同），個股期扣約 0.10%。個股期用開盤當下的買價進、收盤後的賣價出。</p>
      </section>

      <section className={`${box} p-4`}>
        <div className="mb-2 text-sm font-semibold text-white">回測數值（用股票價格，2015 年起）</div>
        <table className="w-full text-xs"><tbody>{data.table.map(([a, b]) => (
          <tr key={a} className={tr}><td className="w-[36%] py-1.5 pr-2 align-top text-[#8b97ab]">{a}</td><td className="py-1.5 text-slate-200">{b}</td></tr>))}</tbody></table>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-xs leading-relaxed text-[#a3adbd]">
          <li>很怕滑價：進出各多付 0.1%，夏普剩 0.85；各多付 0.2% 就虧。</li>
          <li>日期差一天就沒用：最後回補日當天空，夏普 −0.35；隔天 1.84；再隔一天 0.89。</li>
          <li>為什麼會跌：融券戶被迫在期限前買回，把股價墊高；期限過後這批買盤消失。</li>
        </ul>
      </section>

      {data.img && (
        <section className={`${box} p-4`}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`${BASE}/data/${data.img}`} alt="權益曲線、回撤、逐年報酬" className="w-full rounded-md bg-white" loading="lazy" />
          <p className="mt-1 text-[11px] text-[#7c8aa0]">權益曲線、回撤、逐年報酬（回測）</p>
        </section>)}

      <section className={box}>
        <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">回測最近 {data.btRecent.length} 筆與歷史案例</div>
        <Table min="min-w-[420px]" head={["日期", "股票", "報酬（扣成本）", "出場"]}>
          {data.btRecent.map((t) => <tr key={t.date + t.code} className={tr}><td className={td}>{t.date}</td><Stock x={t} /><td className={`${td} ${tone(t.ret)}`}>{sg(t.ret)}</td><td className={`${td} font-sans`}>{t.exit}</td></tr>)}
        </Table>
        <ul className="list-disc space-y-0.5 px-4 py-3 pl-8 text-[11px] text-[#8b97ab]">{data.cases.map((c) => <li key={c}>{c}</li>)}</ul>
      </section>
    </div>
  );
}
