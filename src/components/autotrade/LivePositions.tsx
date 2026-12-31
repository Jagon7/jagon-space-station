"use client";

import { useCallback, useEffect, useState } from "react";
import { Kpi, KpiRow, Pills } from "@/components/data-ui";
import DailyResults from "./DailyResults";
import { API, box, money, px, tone } from "./shared";

// 即時部位：/api/autotrade（functions/api/autotrade.js → workers/live）。狀態由 scripts/autotrade_feed.py 每輪送進來。
// 瀏覽器只存 HMAC(密碼, "read")，不存密碼本身。
type Row = { strat: string; code: string; name: string; side: string; stop: number | null; last: number | null; qty: number; covered: number; left: number;
  entry: number | null; exit: number | null; orderE: number; orderX: number; why: string | null; real: number; unreal: number | null; status: string; skip?: string };
type State = { mode: string; at: string; synced: string | null; halt: boolean; open: number; openValue: number; used: number; real: number; unreal: number | null;
  rows: Row[]; events: { t: string; kind: string; text: string }[] };

const STORE = "autotrade-read", EVERY = 3000;
const RANK: Record<string, number> = { 回補中: 0, 持有中: 1, 委託中: 2, 等進場: 3, 已平倉: 4, 沒做: 5 };
const KIND: Record<string, string> = { 停損: "text-[#fbbf24]", 退單: "text-[#fbbf24]", 成交: "text-white" };

async function readToken(key: string) {
  const enc = new TextEncoder();
  const k = await crypto.subtle.importKey("raw", enc.encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return [...new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode("read")))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default function LivePositions() {
  const [tok, setTok] = useState<string | null | undefined>(undefined);
  const [state, setState] = useState<State | null>(null);
  const [age, setAge] = useState<number | null>(null); // 秒，用伺服器時間算，不受裝置時鐘影響
  const [today, setToday] = useState("");
  const [err, setErr] = useState("");
  const [input, setInput] = useState("");
  const [tab, setTab] = useState<"live" | "daily">("live");

  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => setTok(localStorage.getItem(STORE)), []);

  const load = useCallback(async (t: string) => {
    try {
      const r = await fetch(API, { headers: { "x-read": t }, cache: "no-store" });
      const j = await r.json();
      if (r.status === 401) { localStorage.removeItem(STORE); setTok(null); setState(null); }
      if (!r.ok) { setErr(j.error ?? `HTTP ${r.status}`); return; }
      setErr("");
      setState(j.state);
      setAge(j.state ? (Date.parse(j.now) - Date.parse(j.state.at)) / 1000 : null);
      setToday(new Date(Date.parse(j.now) + 8 * 3600000).toISOString().slice(0, 10));
    } catch { setErr("連不上，3 秒後再試"); }
  }, []);

  useEffect(() => {
    if (!tok || tab !== "live") return;
    const go = () => { if (!document.hidden) void load(tok); };
    const first = setTimeout(go, 0), id = setInterval(go, EVERY);
    document.addEventListener("visibilitychange", go);
    return () => { clearTimeout(first); clearInterval(id); document.removeEventListener("visibilitychange", go); };
  }, [tok, load, tab]);

  const bad = useCallback(() => { localStorage.removeItem(STORE); setTok(null); setErr("密碼不對"); }, []);

  if (tok === undefined) return null;
  if (!tok) return (
    <form className={`${box} mx-auto max-w-sm space-y-3 p-5`} onSubmit={async (e) => {
      e.preventDefault();
      const t = await readToken(input.trim());
      localStorage.setItem(STORE, t); setInput(""); setErr(""); setTok(t);
    }}>
      <label htmlFor="k" className="block text-sm font-semibold text-white">輸入這一頁的密碼</label>
      <input id="k" type="password" autoComplete="current-password" value={input} onChange={(e) => setInput(e.target.value)}
        className="w-full rounded-lg border border-[#243247] bg-[#080c16] px-3 py-2 text-base text-white outline-none focus:border-[#4f8cff]" />
      <button disabled={!input.trim()} className="w-full rounded-lg bg-[#2563eb] px-3 py-2 text-sm font-semibold text-white disabled:opacity-40">看部位</button>
      <p className="text-xs leading-relaxed text-[#8b97ab]">就是你設在 GitHub Secrets 的 AUTOTRADE_PAGE_KEY。這台裝置輸入一次就好。</p>
      {err && <p role="alert" className="text-xs text-[#fbbf24]">{err}</p>}
    </form>
  );
  const pills = <div className="mb-5"><Pills value={tab} onChange={setTab} options={[{ value: "live", label: "即時部位" }, { value: "daily", label: "每日結果" }]} /></div>;
  if (tab === "daily") return <>{pills}<DailyResults tok={tok} onBad={bad} /></>;
  if (!state) return <>{pills}<div className="py-16 text-center text-sm text-[#8b97ab]">{err || "還沒有資料：交易日 08:50 起才會更新。"}</div></>;

  const old = state.at.slice(0, 10) !== today, closed = state.at.slice(11, 16) >= "13:30";
  const stale = !old && !closed && age != null && age > 45;
  const rows = [...state.rows].sort((a, b) => (RANK[a.status] ?? 9) - (RANK[b.status] ?? 9));
  const act = rows.filter((r) => r.qty || r.orderE), rest = rows.filter((r) => !r.qty && !r.orderE);

  return (
    <div className="space-y-6">
      {pills}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-[#8b97ab]">
        <span className="rounded-full border border-[#4f8cff]/50 px-2.5 py-0.5 font-semibold text-[#8fb4ff]">{state.mode === "sim" ? "永豐模擬環境，不是真的成交" : "正式環境"}</span>
        {state.halt && <span className="rounded-full border border-[#f59e0b]/50 px-2.5 py-0.5 text-[#fbbf24]">暫停開關打開，不進場</span>}
        <span className="font-mono">{state.at.slice(0, 19).replace("T", " ")}{old || closed ? "" : `（${Math.max(0, Math.round(age ?? 0))} 秒前）`}</span>
        <button className="ml-auto underline underline-offset-2" onClick={() => { localStorage.removeItem(STORE); setTok(null); setState(null); }}>登出這台裝置</button>
      </div>
      {(stale || err || old) && <div role="alert" className="rounded-xl border border-[#f59e0b]/50 bg-[#f59e0b]/10 px-4 py-3 text-sm text-[#fbbf24]">
        {err ? `更新失敗：${err}。下面是舊資料。` : old ? "這是上一個交易日的結果，今天還沒有資料。" : `下單程式已經 ${Math.round(age ?? 0)} 秒沒有更新，下面的價格和損益可能是舊的。`}</div>}
      <KpiRow>
        <Kpi label="未實現損益（元）" value={money(state.unreal)} color={tone(state.unreal)} />
        <Kpi label="已實現損益（元）" value={money(state.real)} color={tone(state.real)} />
        <Kpi label="未平倉" value={state.open} unit="檔" />
        <Kpi label="未平倉金額（元）" value={state.openValue.toLocaleString("en-US")} />
      </KpiRow>

      <section className={box}>
        <h2 className="px-4 pt-3 text-sm font-semibold text-white">進場標的（{act.length} 檔）</h2>
        <p className="px-4 pb-2 text-[11px] leading-relaxed text-[#8b97ab]">全部是先賣後買的空單。損益已扣估計成本（來回約 0.23%），和券商對帳單會有小差。這六個策略沒有停利：碰停損（昨收 +7.5%）或 13:20 回補。</p>
        {!act.length ? <p className="px-4 pb-4 text-sm text-[#8b97ab]">今天還沒有進場。</p> : <>
          <ul className="divide-y divide-[#1a2436] md:hidden">{act.map((r) => (
            <li key={r.strat + r.code} className="px-4 py-3">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-semibold text-white">{r.name} <span className="font-mono text-xs font-normal text-[#8b97ab]">{r.code}</span></span>
                <span className={`font-mono text-sm font-semibold ${tone(r.left > 0 ? r.unreal : r.real)}`}>{r.qty ? money(r.left > 0 ? r.unreal : r.real) : "—"}</span>
              </div>
              <div className="mt-1 flex justify-between gap-3 text-xs text-[#a3adbd]"><span>{r.strat}・{r.status}{r.why && r.left <= 0 ? `（${r.why}）` : ""}</span><span>{r.left > 0 ? "未實現" : r.qty ? "已實現" : ""}</span></div>
              <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-slate-300">
                <span>空 {r.qty} 張{r.covered ? `、已補 ${r.covered}` : ""}</span><span>均價 {px(r.entry)}</span>{r.exit != null && <span>回補 {px(r.exit)}</span>}<span>現價 {px(r.last)}</span><span>停損 {px(r.stop)}</span>
                {r.left > 0 && r.covered > 0 && <span className={tone(r.real)}>已實現 {money(r.real)}</span>}
              </div>
            </li>))}</ul>
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-xs">
              <thead className="text-[#8b97ab]"><tr className="border-b border-[#243247]">
                {["股票", "策略", "狀態", "空單（張）", "已回補", "進場均價", "回補均價", "現價", "停損價", "未實現（元）", "已實現（元）"].map((h, i) => <th key={h} className={`whitespace-nowrap px-3 py-2 font-normal ${i > 2 ? "text-right" : "text-left"}`}>{h}</th>)}
              </tr></thead>
              <tbody className="font-mono text-slate-300">{act.map((r) => (
                <tr key={r.strat + r.code} className="border-b border-[#1a2436]">
                  <td className="whitespace-nowrap px-3 py-2 font-sans text-white">{r.name} <span className="font-mono text-[#8b97ab]">{r.code}</span></td>
                  <td className="whitespace-nowrap px-3 font-sans">{r.strat}</td>
                  <td className="whitespace-nowrap px-3 font-sans">{r.status}{r.why && r.left <= 0 ? `（${r.why}）` : ""}</td>
                  <td className="px-3 text-right">{r.qty}{r.orderE ? `（掛 ${r.orderE}）` : ""}</td><td className="px-3 text-right">{r.covered}{r.orderX ? `（掛 ${r.orderX}）` : ""}</td>
                  <td className="px-3 text-right">{px(r.entry)}</td><td className="px-3 text-right">{px(r.exit)}</td><td className="px-3 text-right">{px(r.last)}</td><td className="px-3 text-right">{px(r.stop)}</td>
                  <td className={`px-3 text-right ${tone(r.unreal)}`}>{r.left > 0 ? money(r.unreal) : "—"}</td><td className={`px-3 text-right ${tone(r.real)}`}>{r.covered ? money(r.real) : "—"}</td>
                </tr>))}</tbody>
            </table>
          </div></>}
      </section>

      <section className={box}>
        <h2 className="px-4 py-3 text-sm font-semibold text-white">委託與成交紀錄</h2>
        {!state.events.length ? <p className="px-4 pb-4 text-sm text-[#8b97ab]">今天還沒有委託。</p> :
          <ol className="max-h-[420px] overflow-y-auto pb-2">{[...state.events].reverse().map((e, i) => (
            <li key={state.events.length - i} className="flex gap-3 px-4 py-1.5 text-xs leading-relaxed text-[#a3adbd]">
              <span className="font-mono text-[#8b97ab]">{e.t}</span><span className={`w-8 shrink-0 ${KIND[e.kind] ?? ""}`}>{e.kind}</span><span className="min-w-0 break-words">{e.text}</span>
            </li>))}</ol>}
      </section>

      {rest.length > 0 && <details className={box}>
        <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-white">沒進場的（{rest.length} 檔）和原因</summary>
        <ul className="space-y-1 px-4 pb-4 text-xs leading-relaxed text-[#a3adbd]">{rest.map((r) => <li key={r.strat + r.code}>{r.name}{r.code}（{r.strat}）：{r.skip ?? r.status}</li>)}</ul>
      </details>}
    </div>
  );
}
