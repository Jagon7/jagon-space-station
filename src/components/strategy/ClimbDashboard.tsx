"use client";

import { useStaticJson } from "@/lib/static-json";

type Watch = { code: string; name?: string; close?: number; ref?: number; pxThr?: number; dist?: number; volThrLots?: number; limitUp?: number; chasePx?: number; volX?: number; steps?: number; valueYi?: number; note?: string };
type Intra = { code: string; name?: string; time?: string; px?: number; action?: string; kind?: string; late?: boolean; note?: string };
type Cand = { code: string; name?: string; px?: number; amountYi?: number; buy?: boolean | null; note?: string };
type Pos = { code: string; name?: string; entryDate?: string; entry?: number; kind?: string; last?: number; ret?: number; ma20?: number; exitTomorrow?: boolean | null; exitOn?: string; exitWhy?: string; day?: number };
type Trade = { code: string; name?: string; entryDate?: string; entry?: number; exitDate?: string; exit?: number; ret?: number; kind?: string; why?: string };
type BtTr = { code: string; name: string; in: string; out: string; days: number; ret: number; why?: string };
type Data = {
  ready: boolean; asof: string | null; next: string | null; updatedAt: string | null; params: Record<string, unknown> | null;
  watchN?: number; free?: number | null; nav: [string, number][]; watch: Watch[]; intraday: Intra[]; cand: Cand[]; pos: Pos[]; trades: Trade[];
  bt: { name: string; verdict: string; sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null; live: string | null;
    from?: string | null; sharpeMedian?: number | null; annMedian?: number | null; mddMedian?: number | null; mddWorst?: number | null; annTo2025?: number | null; sharpeTo2025?: number | null } | null;
  btTrades: { n: number; from: string; to: string; avg: number; med: number; win: number; daysAvg: number; daysMed: number; daysMax: number; byYear: [string, number, number][] } | null;
  btRecent: BtTr[];
};

const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toLocaleString("zh-TW", { maximumFractionDigits: d }));
const sg = (v: number | null | undefined, n = 2) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-[#8b97ab]" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
const kindTxt = (k?: string) => (k === "chase" ? "盤中追" : k === "close" ? "收盤買" : k ?? "—");
const ACT: Record<string, string> = { trigger: "觸發（先不買）", locked: "已鎖漲停，不追", full: "格子滿，不列入", late: "⏰ 補發，不要追" };
const actTxt = (r: Intra) => (r.action === "buy" ? (r.kind === "close" ? "收盤集合競價買" : "追價買") : ACT[r.action ?? ""] ?? r.action ?? "—");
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
  const { data: sc } = useStaticJson<{ rows: { key: string; sharpe?: number | null; mdd?: number | null }[] }>("scorecard.json");
  const scRow = sc?.rows.find((r) => r.key === "climb");
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const t = data.btTrades;
  const b = data.bt;
  return (
    <div className="space-y-6">
      <section className={`${box} p-4 text-xs leading-relaxed text-[#a3adbd]`}>
        <div className="mb-1 text-sm font-semibold text-white">怎麼做（混合進場）</div>
        <ul className="list-disc space-y-1 pl-5">
          <li>條件：連 2 天以上收漲而且量一天比一天大、今天量 ≥ 起漲前 20 日均量 3 倍、股價過一年（250 日）新高；成交 ≥ 5,000 萬、股價 ≥ 10 元。</li>
          <li>前一晚列觀察名單；盤中量和價都過門檻（成交 ≥ 5,000 萬）算觸發，先不買。</li>
          <li><b className="text-[#f59e0b]">觸發後漲到 +8.5%、還沒鎖漲停 → 馬上追</b>（13:20 前，限價掛漲停價；Telegram 即時推；已鎖漲停不追，晚超過 5 分鐘標補發不要追）。</li>
          <li>其他的：<b className="text-slate-200">13:15 仍符合條件、還沒漲停，就掛收盤集合競價買</b>（13:25～13:30，限價掛漲停價；空格依 13:15 累積成交金額大到小）。</li>
          <li>出場：收盤跌破 20 日線 → 隔天開盤賣；最多抱 60 天。不另設固定停損，跌破 20 日線就是停損。</li>
          <li>資金：10 格等權，格子滿了不買；追價先到先買。只發推播和放網頁，不下單。</li>
        </ul>
      </section>

      <section className="grid grid-cols-2 gap-3 sm:grid-cols-6">
        {[
          ["夏普（抽樣中位）", b?.sharpe == null ? "不知道" : `${b.sharpe.toFixed(2)}（${b.sharpeMedian ?? "不知道"}）`],
          ["樣本外夏普", b ? (b.oosSharpe == null ? "沒有" : b.oosSharpe.toFixed(2)) : "不知道"],
          ["年化（抽樣中位）", b?.ann == null ? "不知道" : `${sg(b.ann, 1)}（${b.annMedian == null ? "不知道" : sg(b.annMedian, 1)}）`],
          ["最大回撤（中位／最差）", b?.mdd == null ? "不知道" : `${b.mdd.toFixed(1)}%（${b.mddMedian == null ? "—" : b.mddMedian.toFixed(1)}%／${b.mddWorst == null ? "—" : b.mddWorst.toFixed(1)}%）`],
          ["回測筆數", b?.n == null ? "不知道" : String(b.n)],
          ["回測期間", b?.from ? `${b.from.slice(0, 7)} 起` : "不知道"],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#243247] bg-[#0d1220] px-3 py-2">
            <div className="text-[11px] text-[#7c8aa0]">{k}</div>
            <div className="font-mono text-sm text-slate-200">{v}</div>
          </div>
        ))}
      </section>
      <p className="text-[11px] leading-relaxed text-[#8b97ab]">
        上面是上線的 13:15 確認版（研究 registry sw_climb_hybrid{b?.live ? `，${b.live}` : ""}）：10 檔等權、扣成本 0.471%；每筆平均 +4.48%、中位 −3.50%、勝率 38.3%、平均持有 18.8 天、資金使用率 93%（docs/research/sw_climb_live.md 第 7 節）。
        {b?.annTo2025 != null && <>算到 2025 年底（不含今年大漲）：年化 {sg(b.annTo2025, 1)}、夏普 {b.sharpeTo2025?.toFixed(2) ?? "不知道"}。</>}
        {scRow && <>策略總表的夏普 {scRow.sharpe ?? "不知道"}、回撤 {scRow.mdd ?? "不知道"}% 是每日損益、不複利的口徑，跟這裡（複利）不同。</>}
        抽樣＝隨機拿掉 20% 訊號重做 12 次。只有 2020-03 起的 1 分 K，+8.5% 門檻也是用同一段挑的，所以沒有乾淨的樣本外。
        勝率不到四成、靠少數大賺撐；實際請用回撤 −40% 以上準備。
      </p>
      {t && (
        <div className="flex flex-wrap gap-2 text-[11px]">
          {t.byYear.map(([y, n, a]) => (
            <span key={y} className="rounded-md bg-[#141c2e] px-2 py-1"><span className="text-[#8b97ab]">{y}</span> <span className={`font-mono ${tone(a)}`}>{sg(a)}</span><span className="text-[#7c8aa0]">（{n} 筆）</span></span>
          ))}
          <span className="self-center text-[#7c8aa0]">每筆平均，依進場年（上線 13:15 版回測逐筆 {t.n} 筆）</span>
        </div>
      )}

      {!data.ready ? (
        <section className={`${box} p-6 text-center text-sm text-[#8b97ab]`}>
          還沒有上線資料：觀察名單、盤中觸發、收盤名單和持股由推播程式產生（data/strategy/climb_live.json），開始跑之後這裡會自動顯示。
        </section>
      ) : (
        <>
          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">{data.next ?? "明天"} 觀察名單（{data.asof ?? "—"} 收盤後產生，{data.watchN ?? data.watch.length} 檔；依離新高門檻由近到遠）</div>
            <div className="px-4 pb-2 text-[11px] text-[#8b97ab]">盤中累積量 &gt; 量門檻、現價 &gt; 新高門檻、累積成交 ≥ 5,000 萬＝觸發（先不買）；觸發後漲到追價價、還沒鎖漲停才追。真正買哪一檔要盤中才知道。</div>
            {data.watch.length ? (
              <Table head={["股票", "參考價", "新高門檻", "離門檻", "量門檻（張）", "+8.5% 追價", "漲停價", "量倍數", "連漲連量", "今天成交（億）"]} min={900}>
                {data.watch.map((w) => (
                  <tr key={w.code} className="border-b border-[#1a2436]">
                    <td>{name(w.code, w.name)}</td><td className="font-mono">{num(w.ref ?? w.close)}</td><td className="font-mono">{num(w.pxThr)}</td>
                    <td className="font-mono">{w.dist == null ? "—" : sg(w.dist, 1)}</td><td className="font-mono">{num(w.volThrLots, 0)}</td>
                    <td className="font-mono text-[#f59e0b]">{num(w.chasePx)}</td><td className="font-mono text-[#f05252]">{num(w.limitUp)}</td>
                    <td className="font-mono">{w.volX == null ? "—" : `${num(w.volX, 1)} 倍`}</td><td className="font-mono">{w.steps == null ? "—" : `${w.steps} 天`}</td>
                    <td className="font-mono">{num(w.valueYi, 1)}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔：今天沒有收漲且量增、接近一年新高的股票。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">{data.asof ?? "今天"} 盤中紀錄（{data.intraday.length} 筆）</div>
            {data.intraday.length ? (
              <Table head={["時間", "股票", "事件", "價格"]} min={480}>
                {data.intraday.map((r, i) => (
                  <tr key={`${r.code}-${r.time}-${i}`} className="border-b border-[#1a2436]">
                    <td className="font-mono">{r.time ?? "—"}</td><td>{name(r.code, r.name)}</td>
                    <td className={r.action === "buy" ? "text-[#f59e0b]" : "text-[#a3adbd]"}>{actTxt(r)}</td><td className="font-mono">{num(r.px)}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 筆：沒有觸發。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">{data.asof ?? "今天"} 13:15 收盤前確認（{data.cand.length} 檔）</div>
            {data.cand.length ? (
              <Table head={["股票", "13:15 價格", "累積成交（億）", "買不買", "備註"]} min={560}>
                {data.cand.map((c) => (
                  <tr key={c.code} className="border-b border-[#1a2436]">
                    <td>{name(c.code, c.name)}</td><td className="font-mono">{num(c.px)}</td><td className="font-mono">{num(c.amountYi, 1)}</td>
                    <td>{c.buy === false ? <span className="text-[#7c8aa0]">不買</span> : <span className="text-[#f59e0b]">收盤集合競價買</span>}</td><td className="text-[#a3adbd]">{c.note ?? "—"}</td>
                  </tr>))}
              </Table>
            ) : <div className="px-4 pb-3 text-xs text-[#7c8aa0]">0 檔：13:15 沒有仍符合條件的股票。</div>}
          </section>

          <section className={box}>
            <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">目前持股（{data.pos.length}／10 格{data.free != null ? `，明天空 ${data.free} 格` : ""}{data.nav.length ? `，紙上淨值 ${data.nav[data.nav.length - 1][1].toFixed(3)}` : ""}）</div>
            {data.pos.length ? (
              <Table head={["股票", "進場日", "方式", "進場價", "最新價", "報酬", "20 日線", "明天開盤賣？", "第幾天"]} min={780}>
                {data.pos.map((p) => (
                  <tr key={`${p.code}-${p.entryDate}`} className="border-b border-[#1a2436]">
                    <td>{name(p.code, p.name)}</td><td className="font-mono">{p.entryDate ?? "—"}</td><td>{kindTxt(p.kind)}</td>
                    <td className="font-mono">{num(p.entry)}</td><td className="font-mono">{num(p.last)}</td><td className={`font-mono ${tone(p.ret)}`}>{sg(p.ret)}</td>
                    <td className="font-mono">{num(p.ma20)}</td>
                    <td>{p.exitTomorrow ? <span className="font-semibold text-[#22c55e]">{p.exitOn ?? "明天"} 開盤賣（{p.exitWhy ?? "收盤跌破 20 日線"}）</span> : p.exitTomorrow === false ? "續抱" : "—"}</td>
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
          <div className="px-4 pt-3 pb-2 text-sm font-semibold text-white">回測最近 {data.btRecent.length} 筆（13:15 版，已出場；完整 {t?.n ?? "—"} 筆在研究報告）</div>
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
