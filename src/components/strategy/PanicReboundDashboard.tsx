"use client";

import { useStaticJson } from "@/lib/static-json";
import { byPreview, lowText, ScoreCell, scoreNote, usePreviewRank } from "./previewRank";

type Row = { code: string; name: string; sim: number | null; gap: number | null; limit: number | null; open: number | null; filled: boolean | null;
  p0915: number | null; tier: string | null; status: string | null; score: number | null; scoreParts: string[]; scoreStatus: string | null; ev: number | null };
type Day = { date: string; shareSim: number | null; nSim: number | null; shareOpen: number | null; tw0915: number | null; panic: Row[]; mc: Row[]; mcLow?: number };
type PreCand = { code: string; name: string; close: number; drop3: number; valueYi: number; limit: number; marginChg3: number | null; tier: string; disp: boolean };
type BT = { name: string; verdict: string; sharpe: number | null; oosSharpe: number | null; ann: number | null; mdd: number | null; n: number | null } | null;
type Data = { updatedAt: string; days: Day[]; evNote: string | null; bt: { panic: BT; mcpre: BT };
  pre: { asof: string; next: string; ready: boolean; params: { drop: number; n: number } | null; cand: PreCand[]; nLow?: number; skipped: unknown[] } };

const md = (d?: string) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const sg = (v: number | null | undefined, n = 1, unit = "%") => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(n)}${unit}`);
const sc = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}`.replace("-", "−"));

function BtLine({ b, label }: { b: BT; label: string }) {
  if (!b) return <div className="text-[11px] text-[#7c8aa0]">{label}回測：不知道</div>;
  return (
    <div className="text-[11px] text-[#7c8aa0]">
      {label}回測（{b.verdict}）：夏普 {b.sharpe ?? "—"}（樣本外 {b.oosSharpe ?? "—"}）・年化 {sg(b.ann)}・最大回撤 {sg(b.mdd)}・{b.n?.toLocaleString() ?? "—"} 筆
    </div>
  );
}

function Table({ rows, kind }: { rows: Row[]; kind: "panic" | "mc" }) {
  if (!rows.length) return <div className="text-xs text-[#7c8aa0]">{kind === "panic" ? "沒有觸發（試撮跌 ≥ 2% 的比例 < 30%）" : "沒有名單"}</div>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs [&_td]:px-2 [&_th]:px-2 [&_td]:whitespace-nowrap [&_th]:whitespace-nowrap [&_td:first-child]:pl-0 [&_th:first-child]:pl-0">
        <thead className="text-[#7c8aa0]">
          <tr className="border-b border-[#243247]">
            <th className="py-1.5 text-left font-normal">股票</th>
            <th className="text-right font-normal">分數</th>
            <th className="text-right font-normal whitespace-nowrap">預期每筆</th>
            <th className="text-right font-normal">試撮</th>
            <th className="text-right font-normal">限價</th>
            <th className="text-right font-normal">開盤</th>
            <th className="text-right font-normal whitespace-nowrap">成交？</th>
            <th className="text-right font-normal whitespace-nowrap">09:15（相對開盤）</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {rows.map((r) => (
            <tr key={r.code} className="border-b border-[#1a2336] align-top">
              <td className="py-1.5 font-sans whitespace-nowrap"><span className="text-slate-200">{r.name}</span><span className="ml-1.5 text-[#8b97ab]">{r.code}</span>
                {r.tier === "A" && <span className="ml-1 text-[#d4a72c]">🅰</span>}</td>
              <td className="text-right text-slate-200" title={r.scoreParts.join("・")}>{sc(r.score)}</td>
              <td className="text-right text-slate-300">{r.ev == null ? "不知道" : sg(r.ev, 2)}</td>
              <td className="text-right text-slate-300">{r.sim ?? "—"}<span className="ml-1 text-[#8b97ab]">{sg(r.gap)}</span></td>
              <td className="text-right text-slate-300">{r.limit ?? "—"}</td>
              <td className="text-right text-slate-300">{r.open ?? "—"}</td>
              <td className={`text-right ${r.filled ? "text-[#f05252]" : "text-[#8b97ab]"}`}>{r.filled == null ? "—" : r.filled ? "成交" : "沒成交"}</td>
              <td className="text-right text-slate-300">{r.p0915 == null || r.open == null ? "—" : <>{r.p0915}<span className="ml-1 text-[#8b97ab]">{sg((r.p0915 / r.open - 1) * 100)}</span></>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type JRow = { strat: string; code: string; name: string; limit: number | null; open: number | null; filled: boolean | null; exit: number | null;
  exitRule: string | null; retPct: number | null; score: number | null; ev: number | null };
type JDay = { date: string; panicTriggered: boolean | null; panicWhy: string | null; nFilled: number | null; avgRetPct: number | null; rows: JRow[] };
const STRAT: Record<string, string> = { panic: "恐慌開盤", mcpre: "連跌開低" };
const tone = (v: number | null | undefined) => (v == null || v === 0 ? "text-slate-300" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");

function Journal() {
  const { data, error } = useStaticJson<{ days: JDay[]; missing?: boolean }>("preopen_journal.json");
  const days = data?.days ?? [];
  return (
    <section className="mb-6">
      <h2 className="mb-1 text-base font-semibold text-white">每天實際結果</h2>
      <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">開盤價 ≤ 限價才算成交；出場價、出場規則、報酬照營運每天的紀錄（preopen_journal.json）。</p>
      {!data ? <div className="text-xs text-[#7c8aa0]">{error ? "資料載入失敗" : "載入中…"}</div>
        : !days.length ? <div className="text-xs text-[#7c8aa0]">還沒有資料{data.missing ? "（營運的實際結果紀錄還沒產生）" : ""}。</div>
        : (
          <div className="space-y-4">
            {days.map((d) => (
              <div key={d.date} className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
                <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
                  <span className="text-sm font-semibold text-white">{md(d.date)}</span>
                  <span>恐慌開盤：<b className="text-slate-300">{d.panicTriggered == null ? "不知道" : d.panicTriggered ? "觸發" : "沒觸發"}</b>{d.panicWhy ? `（${d.panicWhy}）` : ""}</span>
                  <span>成交 <b className="font-mono text-slate-300">{d.nFilled ?? "—"}</b> 筆</span>
                  <span>平均 <b className={`font-mono ${tone(d.avgRetPct)}`}>{d.avgRetPct == null ? "—" : sg(d.avgRetPct, 2)}</b></span>
                </div>
                {d.rows?.length ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs [&_td]:px-2 [&_th]:px-2 [&_td]:whitespace-nowrap [&_th]:whitespace-nowrap [&_td:first-child]:pl-0 [&_th:first-child]:pl-0">
                      <thead className="text-[#7c8aa0]">
                        <tr className="border-b border-[#243247]">
                          <th className="py-1.5 text-left font-normal">策略</th><th className="text-left font-normal">股票</th>
                          <th className="text-right font-normal">分數</th><th className="text-right font-normal">預期每筆</th>
                          <th className="text-right font-normal">限價</th><th className="text-right font-normal">開盤</th>
                          <th className="text-right font-normal">成交？</th><th className="text-right font-normal">出場</th>
                          <th className="text-left font-normal">出場規則</th><th className="text-right font-normal">報酬</th>
                        </tr>
                      </thead>
                      <tbody className="font-mono">
                        {d.rows.map((r) => (
                          <tr key={`${r.strat}-${r.code}`} className="border-b border-[#1a2336]">
                            <td className="py-1.5 font-sans text-[#8b97ab]">{STRAT[r.strat] ?? r.strat}</td>
                            <td className="font-sans"><span className="text-slate-200">{r.name}</span><span className="ml-1.5 text-[#8b97ab]">{r.code}</span></td>
                            <td className="text-right text-slate-300">{sc(r.score)}</td>
                            <td className="text-right text-slate-300">{r.ev == null ? "不知道" : sg(r.ev, 2)}</td>
                            <td className="text-right text-slate-300">{r.limit ?? "—"}</td>
                            <td className="text-right text-slate-300">{r.open ?? "—"}</td>
                            <td className={`text-right ${r.filled ? "text-[#f05252]" : "text-[#8b97ab]"}`}>{r.filled == null ? "—" : r.filled ? "成交" : "沒成交"}</td>
                            <td className="text-right text-slate-300">{r.exit ?? "—"}</td>
                            <td className="font-sans text-[#8b97ab]">{r.exitRule ?? "—"}</td>
                            <td className={`text-right ${tone(r.retPct)}`}>{r.retPct == null ? "—" : sg(r.retPct, 2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : <div className="text-xs text-[#7c8aa0]">當天沒有名單。</div>}
              </div>
            ))}
          </div>
        )}
    </section>
  );
}

export default function PanicReboundDashboard() {
  const { data, error } = useStaticJson<Data>("panic_rebound.json");
  const rank = usePreviewRank("mcpre", data?.pre?.next);
  if (!data) return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">{error ? "資料載入失敗" : "載入中…"}</div>;
  const pre = data.pre;
  return (
    <div>
      <section className="mb-6 rounded-xl border border-[#22c55e]/40 bg-[#0d1220] p-4">
        <div className="mb-1 text-sm font-semibold text-white">連跌開低：{md(pre.next)} 掛單名單（{md(pre.asof)} 收盤，{pre.cand.length} 檔）</div>
        <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">
          09:00 前掛限價買（開盤價 ≤ 限價才成交，沒成交就刪單、不追），13:25 前賣；收盤跌停賣不掉就隔天開盤賣。不設停損。
          分數要等 08:58:40 試撮時才算（用前一晚 VIX、昨天量比），分數 &lt; 0 的不做，推播會通知刪單。{pre.nLow ? lowText(pre.nLow) : ""}
        </p>
        {pre.cand.length ? (
          <div className="overflow-x-auto">
            <p className="mb-1 text-[11px] text-[#7c8aa0]">{scoreNote(rank)}</p>
            <table className="w-full text-xs [&_td]:px-2 [&_th]:px-2 [&_td]:whitespace-nowrap [&_th]:whitespace-nowrap [&_td:first-child]:pl-0 [&_th:first-child]:pl-0">
              <thead className="text-[#7c8aa0]">
                <tr className="border-b border-[#243247]">
                  <th className="py-1.5 text-left font-normal">股票</th><th className="text-right font-normal">分數</th><th className="text-right font-normal">昨收</th>
                  <th className="text-right font-normal whitespace-nowrap">近 3 天</th><th className="text-right font-normal">限價</th>
                  <th className="text-right font-normal whitespace-nowrap">融資 3 日</th><th className="text-right font-normal whitespace-nowrap">成交（億）</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                {byPreview(pre.cand, rank).map((c) => (
                  <tr key={c.code} className="border-b border-[#1a2336]">
                    <td className="py-1.5 font-sans whitespace-nowrap"><span className="text-slate-200">{c.name}</span><span className="ml-1.5 text-[#8b97ab]">{c.code}</span>
                      {c.tier === "A" && <span className="ml-1 text-[#d4a72c]">🅰</span>}</td>
                    <ScoreCell code={c.code} rank={rank} />
                    <td className="text-right text-slate-300">{c.close}</td>
                    <td className="text-right text-[#22c55e]">{sg(c.drop3)}</td>
                    <td className="text-right text-slate-300">{c.limit}</td>
                    <td className="text-right text-[#8b97ab]">{c.marginChg3 == null ? "不知道" : sg(c.marginChg3)}</td>
                    <td className="text-right text-[#8b97ab]">{c.valueYi}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <span className="text-xs text-[#7c8aa0]">明天 0 檔：{pre.nLow ? "候選的分數都低於門檻" : <>沒有近 3 天跌 ≥ {pre.params?.drop ?? "—"}% 的股票</>}。</span>}
        <div className="mt-2"><BtLine b={data.bt.mcpre} label="連跌開低" /></div>
      </section>

      <Journal />

      <section className="mb-6">
        <h2 className="mb-1 text-base font-semibold text-white">每天開盤前的紀錄</h2>
        <p className="mb-3 text-xs leading-relaxed text-[#8b97ab]">
          恐慌開盤：08:58:40 成交金額前 200 大試撮跌 ≥ 2% 的比例 ≥ 30% 才觸發，列試撮跌最多、跌 4%～9% 的 5 檔，限價＝參考價 −4%。
          2027-01-04 起停損＝昨收 −9%：掛買單時先設好觸價賣單，碰到就賣、不買回；跌超過 9% 的不買。
          09:15 前 200 大相對開盤（近似加權）比開盤低 ≥ 0.5% → 有成交的全部賣。
          順序跟推播一樣：因子分數高→低，同分看預期每筆；預期每筆＝研究依分數換算（扣成本），不是保證。
        </p>
        <div className="space-y-4">
          {data.days.map((d) => (
            <div key={d.date} className="rounded-xl border border-[#243247] bg-[#0d1220] p-4">
              <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#8b97ab]">
                <span className="text-sm font-semibold text-white">{md(d.date)}</span>
                <span>試撮跌 ≥ 2%：<b className={`font-mono ${(d.shareSim ?? 0) >= 0.3 ? "text-[#22c55e]" : "text-slate-300"}`}>{d.shareSim == null ? "—" : `${Math.round(d.shareSim * 100)}%`}</b>（{d.nSim ?? "—"} 檔）</span>
                <span>開盤跌 ≥ 2%：<b className="font-mono text-slate-300">{d.shareOpen == null ? "—" : `${Math.round(d.shareOpen * 100)}%`}</b></span>
                <span>09:15 相對開盤：<b className={`font-mono ${d.tw0915 != null && d.tw0915 <= -0.5 ? "text-[#22c55e]" : "text-slate-300"}`}>{sg(d.tw0915, 2)}</b>{d.tw0915 != null && d.tw0915 <= -0.5 && "（全部賣）"}</span>
              </div>
              <div className="mb-1 text-xs text-slate-300">恐慌開盤</div>
              <Table rows={d.panic} kind="panic" />
              <div className="mb-1 mt-3 text-xs text-slate-300">連跌開低（前一晚名單）</div>
              <Table rows={d.mc} kind="mc" />
              {d.mcLow ? <div className="mt-1 text-[11px] text-[#7c8aa0]">{lowText(d.mcLow)}</div> : null}
            </div>
          ))}
          {!data.days.length && <div className="text-xs text-[#7c8aa0]">還沒有開盤前紀錄。</div>}
        </div>
        <div className="mt-2"><BtLine b={data.bt.panic} label="恐慌開盤" /></div>
      </section>
      <p className="text-[11px] text-[#7c8aa0]">資料更新：{data.updatedAt?.replace("T", " ").slice(0, 16) ?? "不知道"}。{data.evNote}</p>
    </div>
  );
}
