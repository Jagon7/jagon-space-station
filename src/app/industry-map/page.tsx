import Navbar from "@/components/Navbar";

// 產業鏈地圖：頁面本體 public/maps/industry.html（含轉場、資料說明），資料 public/data/industry_map.json、industry_map_more.json（build_industry_map.py 合併人工查證資料和每日更新的公開資料）
// 地圖要大畫面才好讀：不用 PageShell，讓地圖占滿選單以下的整個視窗，也避免頁面和地圖各有一條捲軸。
export default function IndustryMapPage() {
  const base = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
  return (
    <>
      <Navbar />
      <main>
        <h1 className="sr-only">產業鏈地圖</h1>
        <iframe
          src={`${base}/maps/industry.html`}
          title="產業鏈地圖"
          className="block w-full bg-[#0e1116]"
          style={{ height: "calc(100dvh - 57px)" }}
        />
      </main>
    </>
  );
}
