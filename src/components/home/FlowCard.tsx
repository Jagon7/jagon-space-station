"use client";

import Link from "next/link";
import { Activity, ArrowRight } from "lucide-react";
import { Bar, useFlow } from "@/components/flow/FlowDashboard";

const yi = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)} 億`;
const tone = (v: number) => (v > 0 ? "text-[#f05252]" : v < 0 ? "text-[#22c55e]" : "text-[#8b97ab]");
const N = 8;

/** 首頁的即時資金流：個股主動買賣淨額（流入前 8、流出前 8），每 90 秒自動更新（2026-12-25 使用者要求從產業改成個股） */
export default function FlowCard() {
  const { data } = useFlow();
  if (!data) return null;
  const stk = data.stocks.filter((s) => s.amt > 0);
  const inflow = stk.filter((s) => s.net > 0).sort((a, b) => b.net - a.net).slice(0, N);
  const outflow = stk.filter((s) => s.net < 0).sort((a, b) => a.net - b.net).slice(0, N);
  const max = Math.max(...[...inflow, ...outflow].map((s) => Math.abs(s.net)), 1);
  const hm = new Date(data.updatedAt).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Taipei" });
  const row = (s: (typeof stk)[number]) => (
    <Link key={s.code} href="/flow" title={`${s.code} ${s.name}・${s.sector}`} className="grid grid-cols-[6.5rem_3.5rem_1fr_4.5rem] items-center gap-2 rounded px-1 py-1 hover:bg-white/5 text-[13px]">
      <span className="truncate text-slate-200">{s.name}<span className="ml-1 font-mono text-[10px] text-[#7c8aa0]">{s.code}</span></span>
      <span className={`text-right font-mono text-[11px] ${tone(s.chg)}`}>{s.chg > 0 ? "+" : ""}{s.chg.toFixed(1)}%</span>
      <Bar v={s.net} max={max} />
      <span className={`text-right font-mono text-xs ${tone(s.net)}`}>{yi(s.net)}</span>
    </Link>
  );
  return (
    <div className="rounded-xl border border-[#243247] bg-[#0d1220] p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-[#f59e0b]" />
          <h3 className="text-sm font-semibold text-white">即時資金流（個股）</h3>
          <span className="text-[11px] text-[#8b97ab]">
            {data.status === "live" ? <span className="text-[#22c55e]">● 盤中</span> : data.status === "pre" ? "盤前" : "已收盤"}・{Number(data.date.slice(5, 7))}/{Number(data.date.slice(8, 10))} {hm}
          </span>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-[11px] text-[#8b97ab]">全市場主動買賣 <span className={`font-mono ${tone(data.total.net)}`}>{yi(data.total.net)}</span>{data.paused ? <span className="ml-1 text-[#fbbf24]">（不完整：今天省行情流量）</span> : null}</span>
          <Link href="/flow" className="flex items-center gap-1 text-xs text-[#8b97ab] hover:text-[#4f8cff] font-mono">詳情 <ArrowRight className="w-3 h-3" /></Link>
        </div>
      </div>
      <div className="grid gap-x-8 gap-y-1 md:grid-cols-2">
        <div>
          <div className="text-[11px] text-[#8b97ab] mb-1">主動買超（資金流入）・漲跌幅</div>
          {inflow.length ? inflow.map(row) : <p className="text-xs text-[#7c8aa0]">沒有個股淨流入</p>}
        </div>
        <div>
          <div className="text-[11px] text-[#8b97ab] mb-1">主動賣超（資金流出）・漲跌幅</div>
          {outflow.length ? outflow.map(row) : <p className="text-xs text-[#7c8aa0]">沒有個股淨流出</p>}
        </div>
      </div>
      <p className="mt-2 text-[10px] text-[#7c8aa0]">外盤（主動買）− 內盤（主動賣）成交金額，前 200 大個股；每 90 秒自動更新。產業加總在詳情頁。</p>
    </div>
  );
}
