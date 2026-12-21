"use client";

import { useMemo, useState } from "react";
import type { CoreData } from "./data";
import { fmtLots, fmtSignedLots, isTw, useEtfJson } from "./data";
import { Note } from "@/components/data-ui";

// public/data/etf/matrix/<code>.json（build_etf_views.py）
// rows：[股票, 名稱, 目前股數, 目前權重, 每份的 [股數增減, 金額(億), 對前一份股數 %, 異動後剩餘股數] 或 null（沒變）]
type Cell = [number, number | null, number | null, number?] | null;
type MatrixData = { code: string; name: string; kind: string; dates: string[]; prev: string[]; rows: [string, string, number, number | null, Cell[]][] };

const tone = (v: number) => (v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
const yi = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2)}億`);
const pc = (v: number | null) => (v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);

export default function MatrixTab({ core, etf, setEtf }: { core: CoreData; etf: string; setEtf: (c: string) => void }) {
  const code = etf || core.etfs[0]?.c || "";
  const { data, error } = useEtfJson<MatrixData>(code ? `matrix/${code}.json` : null);
  const [onlyChg, setOnlyChg] = useState(true);
  const [days, setDays] = useState(10);

  const view = useMemo(() => {
    if (!data || data.code !== code) return null;
    const n = Math.min(days, data.dates.length);
    const rows = data.rows.filter((r) => !onlyChg || r[4].slice(0, n).some(Boolean));
    return { n, rows };
  }, [data, code, onlyChg, days]);

  return (
    <div>
      <Note>
        選一檔 ETF，看最近每一份持股和前一份比的增減：每格是 張數（海外股為股數）、金額（以當天收盤價估）、占前一份股數的 %、異動後這檔 ETF 還剩多少張（「餘」）；股票欄下面是最新一份的持有張數與權重。
        紅色＝增加、綠色＝減少、「新增」＝前一份沒有。被動式 ETF 的股數變化包含申購贖回（整份持股同方向一起動），不一定是換股；各投信公告日不同，日期是持股資料日，跟前一份之間若隔好幾天，變化是那幾天合計。
      </Note>
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
        <select value={code} onChange={(e) => setEtf(e.target.value)} className="rounded-md border border-[#243247] bg-[#0d1220] px-2 py-1.5 text-slate-200 max-w-full">
          {core.etfs.map((e) => <option key={e.c} value={e.c}>{e.c} {e.n}{e.k === "A" ? "（主動）" : ""}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-xs text-slate-300">
          <input type="checkbox" checked={onlyChg} onChange={(e) => setOnlyChg(e.target.checked)} />只顯示異動
        </label>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-md border border-[#243247] bg-[#0d1220] px-2 py-1 text-xs text-slate-300">
          {[5, 10, 20].map((d) => <option key={d} value={d}>最近 {d} 份</option>)}
        </select>
        {data && data.code === code && <span className="text-xs text-[#7c8aa0]">{data.rows.filter((r) => r[2] > 0).length} 檔成分股・最新 {data.dates[0]}</span>}
      </div>

      {!view ? (
        <div className="py-12 text-center text-sm text-[#8b97ab]">{error ? "這檔 ETF 沒有兩份以上的持股資料（不知道）" : "載入中…"}</div>
      ) : !view.rows.length ? (
        <div className="py-12 text-center text-sm text-[#8b97ab]">這段期間持股都沒有變。</div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-[#243247] bg-[#0d1220]">
          <table className="text-xs whitespace-nowrap">
            <thead>
              <tr className="border-b border-[#243247] text-[11px] text-[#8b97ab]">
                <th className="sticky left-0 z-10 bg-[#0d1220] px-3 py-2 text-left font-normal">股票</th>
                {data!.dates.slice(0, view.n).map((d, i) => (
                  <th key={d} className="px-3 py-2 text-right font-normal font-mono" title={`和 ${data!.prev[i]} 比`}>{d}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {view.rows.map(([c, name, shares, w, cells]) => (
                <tr key={c} className="border-b border-[#243247]/60 last:border-0">
                  <td className="sticky left-0 z-10 bg-[#0d1220] px-3 py-2">
                    <span className="font-mono text-[#8b97ab]">{c}</span> <span className="text-slate-200">{name}</span>
                    <div className="text-[10px] text-[#7c8aa0]">{shares > 0 ? `${fmtLots(shares, c).replace(" ", "")}・權重 ${w ?? "—"}%` : "已剔除"}</div>
                  </td>
                  {cells.slice(0, view.n).map((x, i) => (
                    <td key={i} className="px-3 py-2 text-right font-mono leading-tight">
                      {x ? (
                        <>
                          <div className={`font-semibold ${tone(x[0])}`}>{fmtSignedLots(x[0], c).replace(" ", "")}</div>
                          <div className={`opacity-80 ${tone(x[0])}`}>{isTw(c) ? yi(x[1]) : "—"}</div>
                          <div className={`opacity-80 ${tone(x[0])}`}>{x[2] == null ? (x[0] > 0 ? "新增" : "") : pc(x[2])}</div>
                          {x[3] != null && <div className="text-[#8b97ab]">{x[3] > 0 ? `餘 ${fmtLots(x[3], c).replace(" ", "")}` : "已出清"}</div>}
                        </>
                      ) : <span className="text-[#475569]">—</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
