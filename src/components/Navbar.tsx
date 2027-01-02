"use client";

import { useState, useRef, useEffect } from "react";
import Link from "next/link";
import { ChevronDown, Satellite, Menu, X } from "lucide-react";

type MenuItem = { label: string; href: string; badge?: string };
type NavItem  = { label: string; href?: string; children?: MenuItem[] };

const navItems: NavItem[] = [
  { label: "首頁", href: "/" },
  {
    label: "即時戰情",
    children: [
      { label: "氣氛評估", href: "/atmosphere" },
      { label: "國際類股連動", href: "/global" },
      { label: "美國事件夜盤", href: "/us-events" },
      { label: "市場風險監控", href: "/risk" },
      { label: "抄底雷達", href: "/bottom" },
      { label: "即時資金流", href: "/flow" },
      { label: "成交排行", href: "/ranking" },
      { label: "技術選股", href: "/screener" },
      { label: "族群強弱", href: "/sectors" },
      { label: "產業細分類", href: "/industry" },
      { label: "產業鏈地圖", href: "/industry-map" },
    ],
  },
  {
    label: "波段",
    children: [
      { label: "十日波段策略", href: "/strategy" },
      { label: "族群點火", href: "/theme-ignite" },
      { label: "營收搶跑（紙上）", href: "/rev-early" },
      { label: "處置股下跌（紙上）", href: "/disp-drop" },
      { label: "分點買賣超", href: "/broker" },
      { label: "分點分價（上傳 CSV）", href: "/broker-price" },
      { label: "公司事件（內部人・庫藏股）", href: "/insider" },
      { label: "CB 詢圈偵察", href: "/cb-watch" },
      { label: "主動ETF停損監控", href: "/active-stop" },
      { label: "除權息黑K", href: "/exdiv" },
      { label: "動能輪動", href: "/momo-rotation" },
      { label: "大型低當沖比新高（試行）", href: "/nh-lowdt" },
      { label: "量價齊揚", href: "/climb" },
    ],
  },
  {
    label: "當沖",
    children: [
      { label: "明日當沖名單（推播順序）", href: "/dt-preview" },
      { label: "自動下單部位與每日結果", href: "/autotrade" },
      { label: "散戶擁擠力竭", href: "/turnover" },
      { label: "85g 當沖策略", href: "/85g" },
      { label: "空族群弱勢", href: "/group-weak" },
      { label: "漲停隔日黑K", href: "/limitup-lock" },
      { label: "恐慌開盤／連跌開低", href: "/panic-rebound" },
      { label: "股性黑K", href: "/blackbody" },
      { label: "隔夜強日內弱（紙上）", href: "/overnight-weak" },
      { label: "人氣王收紅（紙上）", href: "/hot-red" },
      { label: "當沖比暴增（紙上）", href: "/dt-surge" },
      { label: "融券最後回補日隔天放空（紙上）", href: "/covernext" },
      { label: "台指期當沖", href: "/tx-daytrade" },
    ],
  },
  {
    label: "策略總表與檢討",
    children: [
      { label: "策略總表", href: "/scorecard" },
      { label: "復盤檢討", href: "/weekly-review" },
      { label: "每日研究", href: "/daily-research" },
      { label: "測試觀察（紙上追蹤）", href: "/paper-watch" },
    ],
  },
  {
    label: "隔日沖",
    children: [
      { label: "漲停訊號", href: "/limit-up" },
      { label: "隔日追蹤", href: "/next-day" },
      { label: "鎖漲停打開低接（紙上）", href: "/ovndip" },
    ],
  },
  {
    label: "基礎情報",
    children: [
      { label: "每日重要資訊", href: "/brief" },
      { label: "公告雷達", href: "/fund-radar" },
      { label: "券商報告", href: "/reports" },
      { label: "法說會", href: "/conferences" },
      { label: "自結盈餘", href: "/eps" },
      { label: "季報偵查", href: "/quarterly" },
      { label: "月營收", href: "/revenue" },
      { label: "庫藏股", href: "/insider?tab=buyback" },
      { label: "重大事件", href: "/events" },
      { label: "展會行事曆", href: "/expo" },
    ],
  },
  {
    label: "籌碼",
    children: [
      { label: "融資融券", href: "/margin" },
      { label: "券差偵察", href: "/short" },
      { label: "處置預警",      href: "/disposition" },
      { label: "三大法人",       href: "/institutional" },
      { label: "期貨選擇權",     href: "/futures" },
      { label: "結算策略",       href: "/settlement" },
      { label: "大戶持股",       href: "/holders" },
      { label: "籌碼透視鏡",     href: "/holders-lens" },
      { label: "ETF 持股",       href: "/etf-flow" },
    ],
  },
  { label: "情報", href: "/announcements" },
  { label: "自選股", href: "/watchlist" },
  { label: "個股查詢", href: "/search" },
  { label: "資料健檢", href: "/health" },
];

function DropdownMenu({ items }: { items: MenuItem[] }) {
  return (
    <div className="absolute top-full left-0 mt-1 w-44 bg-[#0d1220] border border-[#243247] rounded-lg shadow-xl overflow-hidden z-50">
      {items.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className="flex items-center justify-between px-4 py-2.5 text-sm text-slate-300 hover:bg-[#243247] hover:text-[#4f8cff] transition-colors"
        >
          <span>{item.label}</span>
          {item.badge && (
            <span className="text-xs text-[#8b97ab] font-mono">{item.badge}</span>
          )}
        </Link>
      ))}
    </div>
  );
}

export default function Navbar() {
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const navRef = useRef<HTMLDivElement>(null);

  // 手機選單打開時鎖住背後頁面，滑動只捲選單本身
  useEffect(() => {
    if (!mobileOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [mobileOpen]);

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (navRef.current && !navRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, []);

  return (
    <nav className="sticky top-0 z-50 border-b border-[#243247] bg-[#080c1a]/95 backdrop-blur-sm">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-14" ref={navRef}>

          {/* Logo */}
          <Link href="/" className="flex items-center gap-2.5 group">
            <div className="w-7 h-7 rounded-lg bg-[#4f8cff]/10 border border-[#4f8cff]/30 flex items-center justify-center group-hover:bg-[#4f8cff]/20 transition-colors">
              <Satellite className="w-4 h-4 text-[#4f8cff]" />
            </div>
            <div className="flex flex-col leading-none">
              <span className="font-bold text-white text-sm tracking-widest uppercase">Jagon</span>
              <span className="text-[9px] text-[#4f8cff]/70 tracking-[0.2em] uppercase font-mono">Space Station</span>
            </div>
          </Link>

          {/* Desktop nav */}
          <div className="hidden md:flex items-center gap-1">
            {navItems.map((item) => (
              <div key={item.label} className="relative">
                {item.children ? (
                  <button
                    onClick={() => setOpenMenu(openMenu === item.label ? null : item.label)}
                    className="flex items-center gap-1 whitespace-nowrap px-3 py-1.5 text-sm text-slate-400 hover:text-white transition-colors rounded-md hover:bg-white/5"
                  >
                    {item.label}
                    <ChevronDown className={`w-3.5 h-3.5 transition-transform ${openMenu === item.label ? "rotate-180" : ""}`} />
                  </button>
                ) : (
                  <Link href={item.href!} className="whitespace-nowrap px-3 py-1.5 text-sm text-slate-400 hover:text-white transition-colors rounded-md hover:bg-white/5 block">
                    {item.label}
                  </Link>
                )}
                {item.children && openMenu === item.label && <DropdownMenu items={item.children} />}
              </div>
            ))}
          </div>

          {/* Status badge */}
          <div className="hidden md:flex items-center gap-3">
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-[#4f8cff]/20 bg-[#4f8cff]/5">
              <span className="w-1.5 h-1.5 rounded-full bg-[#4f8cff] animate-pulse" />
              <span className="whitespace-nowrap text-[11px] text-[#4f8cff] font-mono tracking-wide">訊號接收中</span>
            </div>
          </div>

          {/* Mobile */}
          <button className="md:hidden p-2 text-slate-400 hover:text-white" onClick={() => setMobileOpen(!mobileOpen)}>
            {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <div className="md:hidden border-t border-[#243247] bg-[#0d1220] max-h-[calc(100dvh-3.5rem)] overflow-y-auto overscroll-contain pb-[env(safe-area-inset-bottom)]">
          {navItems.map((item) => (
            <div key={item.label}>
              {item.href ? (
                <Link href={item.href} className="block px-4 py-3 text-sm text-slate-300 hover:text-[#4f8cff] border-b border-[#243247]/50" onClick={() => setMobileOpen(false)}>
                  {item.label}
                </Link>
              ) : (
                <>
                  <div className="px-4 py-2 text-[10px] text-[#8b97ab] uppercase tracking-widest border-b border-[#243247]/50 font-mono">{item.label}</div>
                  {item.children?.map((child) => (
                    <Link key={child.href} href={child.href} className="flex items-center justify-between px-6 py-2.5 text-sm text-slate-400 hover:text-[#4f8cff] border-b border-[#243247]/30" onClick={() => setMobileOpen(false)}>
                      <span>{child.label}</span>
                      {child.badge && <span className="text-xs text-[#7c8aa0] font-mono">{child.badge}</span>}
                    </Link>
                  ))}
                </>
              )}
            </div>
          ))}
        </div>
      )}
    </nav>
  );
}
