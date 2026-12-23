"use client";

import { useStaticJson } from "@/lib/static-json";

type Hist = { days: string[]; branches: Record<string, [string, number, number, number][]> };

/** CSV 的分點名稱（如「元大松江」「康和」）對到重點分點的顯示名稱（如「元大松江」「康和總公司」） */
const norm = (s: string) => s.replace(/總公司$/, "").replace(/[-－\s]/g, "");

/** 重點分點近半年每日買賣這檔股票（data/broker，富邦 MoneyDJ 每天買超／賣超各前 50 名）：每日淨買賣超柱狀＋期間累計線 */
export default function BranchHistory({ code, branchName, upto }: { code: string; branchName: string; upto: string }) {
  const { data, error } = useStaticJson<Hist>(/^[0-9A-Z]{4,6}$/.test(code) ? `broker_hist/${code}.json` : null);
  const idx = useStaticJson<{ branches: string[] }>("broker_hist/_index.json").data;
  const names = idx?.branches ?? [];
  const key = names.find((k) => norm(k) === norm(branchName));
  const head = <div className="px-3 pt-2 text-xs font-semibold text-white">{branchName} 近半年每日買賣 {code}</div>;
  if (!idx) return null;
  if (!key) {
    return (
      <div className="pb-2">
        {head}
        <p className="px-3 pt-1 text-[11px] leading-relaxed text-[#8b97ab]">
          站內只有 11 個重點分點的歷史（{names.join("、")}），這個分點沒有，所以不知道。
        </p>
      </div>
    );
  }
  if (error || !data) return <div className="pb-2">{head}<p className="px-3 pt-1 text-[11px] text-[#8b97ab]">{error ? `${key} 近半年沒有買賣 ${code} 進前 50 名的紀錄。` : "載入中…"}</p></div>;
  const days = data.days.filter((d) => !upto || d <= upto);
  const rows = new Map((data.branches[key] ?? []).map((r) => [r[0], r]));
  const pts: { d: string; net: number | null; cum: number; est: boolean }[] = [];
  for (const d of days) {
    const r = rows.get(d);
    const net = r ? r[1] - r[2] : null;
    pts.push({ d, net, cum: (pts[pts.length - 1]?.cum ?? 0) + (net ?? 0), est: r?.[3] === 1 });
  }
  const seen = pts.filter((p) => p.net != null).length;
  const W = 600, H = 150, pad = 4;
  const mx = Math.max(1, ...pts.map((p) => Math.abs(p.net ?? 0)));
  const cmx = Math.max(1, ...pts.map((p) => Math.abs(p.cum)));
  const bw = (W - pad * 2) / Math.max(1, pts.length);
  const mid = H / 2;
  const cy = (v: number) => mid - (v / cmx) * (mid - pad);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${pad + bw * (i + 0.5)},${cy(p.cum)}`).join("");
  const last = pts[pts.length - 1];
  return (
    <div className="pb-2">
      {head}
      <div className="flex flex-wrap gap-x-3 px-3 pt-1 text-[11px] text-[#8b97ab]">
        <span>{days[0]}～{last?.d}（{days.length} 個交易日，有紀錄 {seen} 天）</span>
        <span>期間累計 <span className={`font-mono ${last && last.cum > 0 ? "text-[#f05252]" : last && last.cum < 0 ? "text-[#22c55e]" : "text-slate-300"}`}>{last ? `${last.cum > 0 ? "+" : ""}${Math.round(last.cum).toLocaleString("zh-TW")}` : "—"} 張</span></span>
        <span className="text-[#f59e0b]">— 累計線</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${key} 每日買賣超`}>
        <line x1={0} x2={W} y1={mid} y2={mid} stroke="#243247" />
        {pts.map((p, i) => p.net == null ? null : (
          <rect key={p.d} x={pad + bw * i + bw * 0.15} width={bw * 0.7} y={p.net >= 0 ? mid - (p.net / mx) * (mid - pad) : mid}
            height={Math.max(1, (Math.abs(p.net) / mx) * (mid - pad))} fill={p.net >= 0 ? "#f05252" : "#22c55e"} opacity={p.est ? 0.45 : 0.85}>
            <title>{`${p.d} 淨 ${Math.round(p.net)} 張${p.est ? "（用金額估）" : ""}`}</title>
          </rect>
        ))}
        <path d={path} fill="none" stroke="#f59e0b" strokeWidth={1.4} />
      </svg>
      <p className="px-3 text-[10px] leading-relaxed text-[#7c8aa0]">
        柱＝每日淨買賣超（張，紅買綠賣；淡色是只有金額、用收盤價換算的估計）。累計線從 {days[0]} 起加總，<b>不是實際庫存</b>。
        資料是富邦網站每天各列買超、賣超前 50 檔，沒進前 50 的日子不知道、累計當 0 算。
      </p>
    </div>
  );
}
