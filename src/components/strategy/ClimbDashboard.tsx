"use client";

import { useStaticJson } from "@/lib/static-json";

type Watch = { code: string; name?: string; close?: number; hi250?: number; volX?: number; steps?: number; valueYi?: number; chasePx?: number; note?: string };
type Intra = { code: string; name?: string; time?: string; px?: number; ret?: number; kind?: string; locked?: boolean | null; note?: string };
type Cand = { code: string; name?: string; close?: number; ret?: number; volX?: number; steps?: number; valueYi?: number; kind?: string; buy?: boolean | null; note?: string };
type Pos = { code: string; name?: string; entryDate?: string; entry?: number; kind?: string; last?: number; ret?: number; ma20?: number; exitTomorrow?: boolean | null; day?: number };
type Trade = { code: string; name?: string; entryDate?: string; entry?: number; exitDate?: string; exit?: number; ret?: number; kind?: string; why?: string };
type BtTr = { code: string; name: string; in: string; out: string; days: number; ret: number; why?: string };
type Data = {
  ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; params: Record<string, unknown> | null;
  watch: Watch[]; intraday: Intra[]; cand: Cand[]; pos: Pos[]; trades: Trade[];
  bt: { name: string; verdict: string; sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null; live: string | null } | null;
  btTrades: { n: number; from: string; to: string; avg: number; med: number; win: number; daysAvg: number; daysMed: number; daysMax: number; byYear: [string, number, number][] } | null;
  btRecent: BtTr[];
};

const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: d }));
const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const kindTxt = (k?: string) => (k === "chase" ? "盤中追" : k === "close" ? "收盤買" : k ?? "—");
const name = (code: string, n?: string) => <><span className="text-slate-200">{n ?? code}</span><span className="ml-1.5 font-mono text-[#8b97ab]">{code}</span></>;

function Table({ head, children, min = 560 }: { head: string[]; children: React.ReactNode; min?: number }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs [&_td]:px-3 [&_td]:py-1.5 [&_td]:whitespace-nowrap" style={{ minWidth: min }}>
        <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">{head.map((h) => <th key={h} className="px-3 py-2 text-left font-normal whitespace-nowrap">{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export default function ClimbDashboard() {
  const { data, error } = useStaticJson<Data>("climb.json");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const t = data.btTrades;
  const b = data.bt;
  return (
    <div className="space-y-6">
      <section className={`${box} p-4 text-xs leading-relaxed text-[#a3adbd]`}>
        <div className="mb-1 text-sm font-semibold text-white">怎麼做（混合進場）</div>
        <ul className="list-disc space-y-1 pl-5">
          <li>條件：連 2 天以上收漲而且量一天比一天大、今天量 ≥ 起漲前 20 日均量 3 倍、股價過一年（250 日）新高；成交 ≥ 5,000 萬、股價 ≥ 10 元。</li>
          <li><b className="text-[#f59e0b]">盤中漲到 +8.5%、還沒鎖漲停 → 馬上追</b>（Telegram 即時推；已鎖漲停就買不到、不追）。</li>
          <li>其他符合的：<b className="text-slate-200">等收盤仍符合條件才在收盤買</b>。</li>
          <li>出場：收盤跌破 20 日線 → 隔天開盤賣；最多抱 60 天。不另設固定停損，跌破 20 日線就是停損。</li>
          <li>資金：10 格等權，格子滿了不買；同時觸發先到先買。</li>
        </ul>
      </section>

      <section className="grid grid-cols-2 gap-3 sm:grid-cols-6">
        {[
          ["回測期間（混合 +8.5%）", t ? `${t.from.slice(0, 7)}～${t.to.slice(0, 7)}` : "不知道"],
          ["每筆平均（扣成本）", t ? sg(t.avg) : "不知道"],
          ["每筆中位", t ? sg(t.med) : "不知道"],
          ["勝率", t ? `${t.win}%` : "不知道"],
          ["筆數", t ? String(t.n) : "不知道"],
          ["持有天數 平均／中位／最長", t ? `${t.daysAvg}／${t.daysMed}／${t.daysMax}` : "不知道"],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
            <div className="text-[11px] text-[#7c8aa0]">{k}</div>
            <div className="font-mono text-sm text-slate-200">{v}</div>
          </div>
        ))}
      </section>
      <p className="text-[11px] leading-relaxed text-[#8b97ab]">
        混合 +8.5%（2020-03 起，1 分 K 才有）：夏普 1.73、年化 +71.6%、最大回撤 −33.8%；隨機拿掉 20% 訊號抽樣 12 次，夏普中位 1.46、回撤中位 −36.4%，最差 −49.2%（docs/research/sw_climb.md「混合進場」）。
        {b && <> 原版（隔天開盤買，2012 起）：夏普 {b.sharpe ?? "不知道"}、樣本外 {b.oosSharpe ?? "不知道"}、年化 {sg(b.ann, 1)}、最大回撤 {b.mdd == null ? "不知道" : `${b.mdd}%`}，研究判定「{b.verdict}」。</>}
        勝率不到四成、靠少數大賺撐；2026-06 起進場的已出場平均 −3.52%，實際請用回撤 −40% 準備。
      </p>
      {t && (
        <div className="flex flex-wrap gap-2 text-[11px]">
          {t.byYear.map(([y, n, a]) => (
            <span key={y} className="rounded-md bg-[#141c2e] px-2 py-1"><span className="text-[#8b97ab]">{y}</span> <span className={`font-mono ${tone(a)}`}>{sg(a)}</span><span className="text-[#7c8aa0]">（{n} 筆）</span></span>
          ))}
          <span className="self-center text-[#7c8aa0]">每筆平均，依進場年</span>
        </div>
      )}

      {!data.ready ? (
        <section className={`${box} p-6 text-center text-sm text-[#8b97ab]`}>
          還沒有上線資料：觀察名單、盤中觸發、收盤名單和持股由推播程式產生（data/strategy/climb_live.json），開始跑之後這裡會自動顯示。
        </section>
      ) : (
        <>
          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">今天盤中要盯（{data.asof ?? "—"} 收盤後產生{data.next ? `，${data.next} 盤中` : ""}，{data.watch.length} 檔）</div>
            {data.watch.length ? (
              <Table head={["股票", "昨收", "+8.5% 追價價位", "一年高點", "量倍數", "連漲連量天數", "成交（億）", "備註"]} min={760}>
                {data.watch.map((w) => (
                  <tr key={w.code} className="border-b border-[#1a2436]">
                    <td>{name(w.code, w.name)}</td><td className="font-mono">{num(w.close)}</td>
                    <td className="font-mono text-[#f59e0b]">{num(w.chasePx ?? (w.close != null ? Math.round(w.close * 1.085 * 100) / 100 : null))}</td>
                    <td className="font-mono">{num(w.hi250)}</td><td className="font-mono">{w.volX == null ? "—" : `${num(w.volX, 1)} 倍`}</td>
                    <td className="font-mono">{w.steps ?? "—"}</td><td className="font-mono">{num(w.valueYi, 1)}</td><td className="text-[#a3adbd]">{w.note ?? "—"}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔：沒有接近觸發的股票。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">今天觸發（盤中追＋收盤買，{data.intraday.length + data.cand.length} 筆）</div>
            {data.intraday.length || data.cand.length ? (
              <Table head={["股票", "方式", "時間", "價格", "漲幅", "量倍數", "買不買", "備註"]} min={720}>
                {data.intraday.map((r) => (
                  <tr key={`i-${r.code}-${r.time}`} className="border-b border-[#1a2436]">
                    <td>{name(r.code, r.name)}</td><td className="text-[#f59e0b]">{kindTxt(r.kind ?? "chase")}</td><td className="font-mono">{r.time ?? "—"}</td>
                    <td className="font-mono">{num(r.px)}</td><td className={`font-mono ${tone(r.ret)}`}>{sg(r.ret)}</td><td className="font-mono">—</td>
                    <td>{r.locked ? <span className="text-[#7c8aa0]">已鎖漲停、買不到</span> : "買"}</td><td className="text-[#a3adbd]">{r.note ?? "—"}</td>
                  </tr>))}
                {data.cand.map((c) => (
                  <tr key={`c-${c.code}`} className="border-b border-[#1a2436]">
                    <td>{name(c.code, c.name)}</td><td>{kindTxt(c.kind ?? "close")}</td><td className="font-mono">13:30</td>
                    <td className="font-mono">{num(c.close)}</td><td className={`font-mono ${tone(c.ret)}`}>{sg(c.ret)}</td><td className="font-mono">{c.volX == null ? "—" : `${num(c.volX, 1)} 倍`}</td>
                    <td>{c.buy === false ? <span className="text-[#7c8aa0]">不買</span> : "買"}</td><td className="text-[#a3adbd]">{c.note ?? "—"}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 筆：今天沒有符合條件的股票。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">目前持股（{data.pos.length}／10 格）</div>
            {data.pos.length ? (
              <Table head={["股票", "進場日", "方式", "進場價", "最新價", "報酬", "20 日線", "明天開盤賣？", "第幾天"]} min={780}>
                {data.pos.map((p) => (
                  <tr key={`${p.code}-${p.entryDate}`} className="border-b border-[#1a2436]">
                    <td>{name(p.code, p.name)}</td><td className="font-mono">{p.entryDate ?? "—"}</td><td>{kindTxt(p.kind)}</td>
                    <td className="font-mono">{num(p.entry)}</td><td className="font-mono">{num(p.last)}</td><td className={`font-mono ${tone(p.ret)}`}>{sg(p.ret)}</td>
                    <td className="font-mono">{num(p.ma20)}</td>
                    <td>{p.exitTomorrow ? <span className="font-semibold text-[#22c55e]">賣（收盤跌破 20 日線）</span> : p.exitTomorrow === false ? "續抱" : "—"}</td>
                    <td className="font-mono">{p.day ?? "—"}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">目前沒有持股。</div>}
          </section>

          {data.trades.length > 0 && (
            <section className={box}>
              <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">已出場（最近 {data.trades.length} 筆）</div>
              <Table head={["股票", "方式", "進場", "出場", "報酬", "原因"]} min={640}>
                {[...data.trades].reverse().map((r, i) => (
                  <tr key={i} className="border-b border-[#1a2436]">
                    <td>{name(r.code, r.name)}</td><td>{kindTxt(r.kind)}</td>
                    <td className="font-mono">{r.entryDate ?? "—"} @ {num(r.entry)}</td><td className="font-mono">{r.exitDate ?? "—"} @ {num(r.exit)}</td>
                    <td className={`font-mono ${tone(r.ret)}`}>{sg(r.ret)}</td><td className="text-[#a3adbd]">{r.why ?? "—"}</td>
                  </tr>))}
              </Table>
            </section>
          )}
        </>
      )}

      {data.btRecent.length > 0 && (
        <section className={box}>
          <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">回測最近 {data.btRecent.length} 筆（混合 +8.5%，已出場；完整 {t?.n ?? "—"} 筆在研究報告）</div>
          <Table head={["股票", "進場日", "出場日", "持有天數", "報酬（扣成本）", "出場原因"]} min={600}>
            {data.btRecent.map((r) => (
              <tr key={`${r.code}-${r.in}`} className="border-b border-[#1a2436]">
                <td>{name(r.code, r.name)}</td><td className="font-mono">{r.in}</td><td className="font-mono">{r.out}</td>
                <td className="font-mono">{r.days}</td><td className={`font-mono ${tone(r.ret)}`}>{sg(r.ret)}</td><td className="text-[#a3adbd]">{r.why ?? "—"}</td>
              </tr>))}
          </Table>
        </section>
      )}
    </div>
  );
}
