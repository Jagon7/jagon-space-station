"use client";

import { useEffect, useState } from "react";
import { useStaticJson } from "@/lib/static-json";

type Hist = { days: string[]; branches: Record<string, [string, number, number, number][]> };
type Api = { rows: [string, number, number, number][]; from: string; to: string; fetchedAt: string } | { error: string };
type Pt = { d: string; net: number | null; cum: number; est: boolean };

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const norm = (s: string) => s.replace(/總公司$/, "").replace(/[-－\s]/g, "");
const apiCache = new Map<string, Promise<Api>>();

function useApi(stock: string, branch: string, to: string): { data: Api | null; failed: boolean } {
  const ok = /^[0-9A-Z]{4,6}$/.test(stock) && /^[0-9A-Za-z]{4}$/.test(branch);
  const key = ok ? `${BASE}/api/branch-history?stock=${stock}&branch=${branch}${to ? `&to=${to}` : ""}` : null;
  const [st, setSt] = useState<{ key: string | null; data: Api | null; failed: boolean }>({ key: null, data: null, failed: false });
  useEffect(() => {
    if (!key) return;
    let alive = true;
    if (!apiCache.has(key)) {
      apiCache.set(key, fetch(key).then(async (r) => {
        const ct = r.headers.get("content-type") ?? "";
        if (!ct.includes("json")) throw new Error("no api"); // 靜態備援站沒有這支 API
        return (await r.json()) as Api;
      }));
    }
    apiCache.get(key)!.then((d) => alive && setSt({ key, data: d, failed: "error" in d }))
      .catch(() => { apiCache.delete(key); if (alive) setSt({ key, data: null, failed: true }); });
    return () => { alive = false; };
  }, [key]);
  if (!key) return { data: null, failed: true };
  return st.key === key ? { data: st.data, failed: st.failed } : { data: null, failed: false };
}

function Chart({ pts, label }: { pts: Pt[]; label: string }) {
  const W = 600, H = 150, pad = 4, mid = H / 2;
  const mx = Math.max(1, ...pts.map((p) => Math.abs(p.net ?? 0)));
  const cmx = Math.max(1, ...pts.map((p) => Math.abs(p.cum)));
  const bw = (W - pad * 2) / Math.max(1, pts.length);
  const cy = (v: number) => mid - (v / cmx) * (mid - pad);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={label}>
      <line x1={0} x2={W} y1={mid} y2={mid} stroke="#243247" />
      {pts.map((p, i) => p.net == null ? null : (
        <rect key={p.d} x={pad + bw * i + bw * 0.15} width={bw * 0.7} y={p.net >= 0 ? mid - (p.net / mx) * (mid - pad) : mid}
          height={Math.max(1, (Math.abs(p.net) / mx) * (mid - pad))} fill={p.net >= 0 ? "#f05252" : "#22c55e"} opacity={p.est ? 0.45 : 0.85}>
          <title>{`${p.d} 淨 ${Math.round(p.net)} 張${p.est ? "（用金額估）" : ""}`}</title>
        </rect>
      ))}
      <path d={pts.map((p, i) => `${i ? "L" : "M"}${pad + bw * (i + 0.5)},${cy(p.cum)}`).join("")} fill="none" stroke="#f59e0b" strokeWidth={1.4} />
    </svg>
  );
}

function cumOf(list: { d: string; net: number | null; est: boolean }[]): Pt[] {
  const out: Pt[] = [];
  for (const x of list) out.push({ ...x, cum: (out[out.length - 1]?.cum ?? 0) + (x.net ?? 0) });
  return out;
}

function Summary({ pts, extra }: { pts: Pt[]; extra?: string }) {
  const last = pts[pts.length - 1];
  const c = last?.cum ?? 0;
  return (
    <div className="flex flex-wrap gap-x-3 px-3 pt-1 text-[11px] text-[#8b97ab]">
      <span>{pts[0]?.d}～{last?.d}（{pts.length} 天{extra ? `，${extra}` : ""}）</span>
      <span>期間累計 <span className={`font-mono ${c > 0 ? "text-[#f05252]" : c < 0 ? "text-[#22c55e]" : "text-slate-300"}`}>{c > 0 ? "+" : ""}{Math.round(c).toLocaleString("zh-TW")} 張</span></span>
      <span className="text-[#f59e0b]">— 累計線</span>
    </div>
  );
}

/** 某分點近半年每日買賣這檔股票：先問 /api/branch-history（富邦公開頁、點了才查、有快取）；問不到才用站內 11 個重點分點的前 50 名資料 */
export default function BranchHistory({ code, branchCode, branchName, upto }: { code: string; branchCode: string; branchName: string; upto: string }) {
  const api = useApi(code, branchCode, upto);
  const useLocal = api.failed;
  const idx = useStaticJson<{ branches: string[] }>(useLocal ? "broker_hist/_index.json" : null).data;
  const local = useStaticJson<Hist>(useLocal && /^[0-9A-Z]{4,6}$/.test(code) ? `broker_hist/${code}.json` : null);
  const head = <div className="px-3 pt-2 text-xs font-semibold text-white">{branchName}（{branchCode}）近半年每日買賣 {code}</div>;

  if (api.data && !("error" in api.data)) {
    const pts = cumOf(api.data.rows.map((r) => ({ d: r[0], net: r[3], est: false })));
    return (
      <div className="pb-2">
        {head}
        {pts.length ? <><Summary pts={pts} extra="有買賣的日子" /><Chart pts={pts} label={`${branchName} 每日買賣超`} /></>
          : <p className="px-3 pt-1 text-[11px] text-[#8b97ab]">{api.data.from}～{api.data.to} 這個分點沒有買賣 {code}。</p>}
        <p className="px-3 text-[10px] leading-relaxed text-[#7c8aa0]">
          柱＝每日淨買賣超（張，紅買綠賣），只列有買賣的日子。累計線從 {api.data.from} 起加總，<b>不是實際庫存</b>（期間以前買的不知道）。
          資料：富邦證券網站「個股主力券商」單一分點每日進出，點分點時才查，結果會快取。
        </p>
      </div>
    );
  }
  if (!useLocal) return <div className="pb-2">{head}<p className="px-3 pt-1 text-[11px] text-[#8b97ab]">查詢中…</p></div>;

  // 備援：站內重點分點（前 50 名）
  const why = api.data && "error" in api.data ? `即時查詢失敗（${api.data.error}）` : "這個網址沒有即時查詢功能";
  if (!idx) return <div className="pb-2">{head}<p className="px-3 pt-1 text-[11px] text-[#8b97ab]">{why}，改用站內資料…</p></div>;
  const key = idx.branches.find((k) => norm(k) === norm(branchName));
  if (!key) return <div className="pb-2">{head}<p className="px-3 pt-1 text-[11px] leading-relaxed text-[#8b97ab]">{why}；站內只有 {idx.branches.join("、")} 的歷史，這個分點不知道。</p></div>;
  if (!local.data) return <div className="pb-2">{head}<p className="px-3 pt-1 text-[11px] text-[#8b97ab]">{local.error ? `${key} 站內沒有買賣 ${code} 進前 50 名的紀錄。` : "載入中…"}</p></div>;
  const days = local.data.days.filter((d) => !upto || d <= upto);
  const rows = new Map((local.data.branches[key] ?? []).map((r) => [r[0], r]));
  const pts = cumOf(days.map((d) => { const r = rows.get(d); return { d, net: r ? r[1] - r[2] : null, est: r?.[3] === 1 }; }));
  return (
    <div className="pb-2">
      {head}
      <Summary pts={pts} extra={`有紀錄 ${pts.filter((p) => p.net != null).length} 天`} />
      <Chart pts={pts} label={`${key} 每日買賣超`} />
      <p className="px-3 text-[10px] leading-relaxed text-[#7c8aa0]">
        {why}，改用站內重點分點資料：每天只記買超、賣超前 50 檔，沒進前 50 的日子不知道、累計當 0 算；淡色柱是只有金額、用收盤價換算。累計線<b>不是實際庫存</b>。
      </p>
    </div>
  );
}
