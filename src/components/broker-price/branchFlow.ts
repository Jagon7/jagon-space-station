"use client";

import { useEffect, useState } from "react";
import { useStaticJson } from "@/lib/static-json";

type Hist = { days: string[]; stocks: Record<string, Record<string, [string, number, number, number][]>> };
type Api = { rows: [string, number, number, number][]; from: string; to: string; fetchedAt: string } | { error: string };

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




export type Flow = { label: string; from: string; byDate: Map<string, number | null>; mode: "api" | "local"; note: string };

/** 某分點近半年每日買賣這檔股票：先問 /api/branch-history（富邦公開頁、點了才查、有快取）；問不到才用站內 11 個重點分點的前 50 名資料。
 * 回傳 { flow（給日 K 下方畫柱）, msg（沒資料時的說明） } */
export function useBranchFlow(code: string, branchCode: string | null, branchName: string, upto: string): { flow: Flow | null; msg: string | null } {
  const api = useApi(code, branchCode ?? "", upto);
  const useLocal = !!branchCode && api.failed;
  const idx = useStaticJson<{ branches: string[] }>(useLocal ? "broker_hist/_index.json" : null).data;
  const local = useStaticJson<Hist>(useLocal && /^[0-9A-Z]{4,6}$/.test(code) ? `broker_hist/${code.slice(0, 2)}.json` : null);
  const label = `${branchName}（${branchCode}）`;
  if (!branchCode) return { flow: null, msg: null };
  if (api.data && !("error" in api.data)) {
    return { flow: { label, from: api.data.from, mode: "api", byDate: new Map(api.data.rows.map((r) => [r[0], r[3]])),
      note: `沒有柱的日子是沒買賣。資料：富邦證券網站「個股主力券商」單一分點每日進出（點分點時才查、會快取）。` }, msg: null };
  }
  if (!useLocal) return { flow: null, msg: `${label} 歷史查詢中…` };
  const why = api.data && "error" in api.data ? `即時查詢失敗（${api.data.error}）` : "這個網址沒有即時查詢功能";
  if (!idx) return { flow: null, msg: `${why}，改用站內資料…` };
  const key = idx.branches.find((k) => norm(k) === norm(branchName));
  if (!key) return { flow: null, msg: `${label}：${why}；站內只有 ${idx.branches.join("、")} 的歷史，這個分點不知道。` };
  if (!local.data) return { flow: null, msg: local.error ? `${key} 站內沒有買賣 ${code} 進前 50 名的紀錄。` : "載入中…" };
  const rows = new Map((local.data.stocks[code]?.[key] ?? []).map((r) => [r[0], r[1] - r[2]]));
  const days = local.data.days.filter((d) => !upto || d <= upto);
  return { flow: { label, from: days[0] ?? "", mode: "local", byDate: new Map(days.map((d) => [d, rows.get(d) ?? null])),
    note: `${why}，改用站內重點分點資料：每天只記買超、賣超前 50 檔，沒進前 50 的日子不知道、累計當 0 算。` }, msg: null };
}
