"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** 靜態網站的頁面搬家：開舊網址時自動換到新網址 */
export default function Redirect({ to }: { to: string }) {
  const router = useRouter();
  useEffect(() => { router.replace(to); }, [router, to]);
  return <div className="py-16 text-center text-sm text-[#8b97ab] font-mono">頁面已搬到「公司事件」，轉址中…</div>;
}
