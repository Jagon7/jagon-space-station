export const API = `${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/api/autotrade`;
export const box = "rounded-xl border border-[#243247] bg-[#0d1220]";
export const tone = (v: number | null) => (!v ? "text-slate-300" : v > 0 ? "text-[#f05252]" : "text-[#22c55e]");
export const money = (v: number | null) => (v == null ? "不知道" : `${v > 0 ? "+" : ""}${v.toLocaleString("en-US")}`);
export const px = (v: number | null) => (v == null ? "—" : v.toLocaleString("en-US", { maximumFractionDigits: 2 }));
