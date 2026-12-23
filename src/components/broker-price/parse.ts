// 分點分價 CSV 解析（全部在瀏覽器裡做，檔案不會上傳到任何伺服器）
// 支援證交所「買賣日報表」與櫃買「券商買賣證券成交價量資訊」下載的 CSV：
//   表頭有 股票代碼／證券代碼（可能寫成 ="2330"）、名稱、日期；資料列一列可能並排兩組「序號,券商,價格,買進股數,賣出股數」。
//   編碼常是 Big5，也接受 UTF-8；單位是股（表頭寫「張數」就當張）。

export type Fill = { b: string; n: string; p: number; buy: number; sell: number }; // 張
export type Parsed = { id: string; file: string; code: string; name: string; date: string; unit: "股" | "張"; fills: Fill[]; warn: string[] };

function decode(buf: ArrayBuffer): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^\uFEFF/, "");
  } catch {
    return new TextDecoder("big5").decode(buf);
  }
}

function splitCsv(line: string): string[] {
  const out: string[] = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; } else if (ch === '"') q = false; else cur += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { out.push(cur); cur = ""; } else cur += ch;
  }
  out.push(cur);
  return out.map((c) => c.trim().replace(/^="?|"$/g, "").trim());
}

const toNum = (s: string | undefined) => {
  if (s == null) return NaN;
  const t = s.replace(/[,\s]/g, "");
  return t === "" ? NaN : Number(t);
};
const isInt = (s: string | undefined) => !!s && /^\d+$/.test(s.replace(/\s/g, ""));

/** 民國或西元日期 → YYYY-MM-DD */
function normDate(s: string): string | null {
  const m = s.match(/(\d{2,4})\s*[\/\-.年]\s*(\d{1,2})\s*[\/\-.月]\s*(\d{1,2})/) ?? s.match(/(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)/)
    ?? s.match(/(?<!\d)(1\d{2})(\d{2})(\d{2})(?!\d)/);
  if (!m) return null;
  let y = Number(m[1]);
  if (y < 1000) y += 1911;
  const mo = Number(m[2]), d = Number(m[3]);
  if (y < 1990 || y > 2100 || mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function splitBroker(s: string): { b: string; n: string } {
  const t = s.replace(/\u3000/g, " ").trim();
  const m = t.match(/^([0-9A-Za-z]{3,6}?)\s*([^0-9A-Za-z\s].*)$/) ?? t.match(/^([0-9A-Za-z]+)\s+(.*)$/);
  return m ? { b: m[1], n: m[2].replace(/\s+/g, "") } : { b: t, n: t };
}

export async function parseFile(f: File): Promise<Parsed> {
  return parseText(decode(await f.arrayBuffer()), f.name);
}

export function parseText(text: string, file: string): Parsed {
  const lines = text.split(/\r?\n/);
  let code = "", name = "", date = "", unit: "股" | "張" = "股";
  const warn: string[] = [];
  const fills: Fill[] = [];
  for (const raw of lines) {
    if (!raw.trim()) continue;
    const c = splitCsv(raw);
    // 表頭資訊
    for (let i = 0; i < c.length; i++) {
      const k = c[i];
      if (!code && /(股票|證券)代[碼號]/.test(k)) {
        const inline = k.replace(/.*代[碼號]\s*[:：]?\s*/, "");
        const v = (inline || c[i + 1] || "").replace(/^="?|"$/g, "");
        const m = v.match(/([0-9A-Z]{4,6})\s*(.*)/);
        if (m) { code = m[1]; if (m[2] && !name) name = m[2].trim(); }
      }
      if (!name && /(股票|證券)名稱/.test(k)) name = (k.replace(/.*名稱\s*[:：]?\s*/, "") || c[i + 1] || "").trim();
      if (!date && /日期/.test(k)) date = normDate(k) ?? normDate(c[i + 1] ?? "") ?? "";
      if (/張數/.test(k)) unit = "張";
    }
    // 資料：序號, 券商, 價格, 買進, 賣出（一列可能兩組）
    for (let i = 0; i + 4 < c.length; i++) {
      if (!isInt(c[i]) || !c[i + 1] || /^[\d.,\s]+$/.test(c[i + 1])) continue;
      const p = toNum(c[i + 2]), b = toNum(c[i + 3]), s = toNum(c[i + 4]);
      if (!(p > 0) || !Number.isFinite(b) || !Number.isFinite(s) || b < 0 || s < 0) continue;
      const { b: bc, n } = splitBroker(c[i + 1]);
      fills.push({ b: bc, n, p, buy: b, sell: s });
      i += 4;
    }
  }
  if (!code) {
    const m = file.match(/(?<![0-9A-Z])([0-9]{4}[0-9A-Z]{0,2})(?![0-9A-Z])/i);
    if (m) { code = m[1].toUpperCase(); warn.push("檔案裡找不到股票代碼，用檔名猜的"); }
  }
  if (!date) {
    const d = normDate(file);
    if (d) { date = d; warn.push("檔案裡找不到日期，用檔名的日期"); } else warn.push("找不到日期");
  }
  if (unit === "股") for (const f of fills) { f.buy /= 1000; f.sell /= 1000; }
  if (!fills.length) warn.push("沒有讀到任何「序號、券商、價格、買進、賣出」資料列，可能格式不同");
  const tb = fills.reduce((a, f) => a + f.buy, 0), ts = fills.reduce((a, f) => a + f.sell, 0);
  if (fills.length && Math.abs(tb - ts) > Math.max(1, tb * 0.001)) warn.push(`買進合計 ${tb.toFixed(0)} 張、賣出合計 ${ts.toFixed(0)} 張，對不起來，檔案可能不完整`);
  return { id: `${code || file}|${date}`, file, code: code || "不知道", name, date, unit, fills, warn };
}

export type BrokerRow = { b: string; n: string; buy: number; sell: number; net: number; buyAvg: number | null; sellAvg: number | null;
  total: number; netAmt: number; share: number | null; volShare: number | null };

/** 每個分點加總；share＝淨買超佔全部買超分點淨買超合計（賣超同理），volShare＝(買+賣)÷(2×總成交量) */
export function byBroker(p: Parsed): { rows: BrokerRow[]; vol: number; hi: number | null; lo: number | null } {
  const m = new Map<string, { n: string; buy: number; sell: number; bv: number; sv: number }>();
  let hi: number | null = null, lo: number | null = null;
  for (const f of p.fills) {
    const x = m.get(f.b) ?? { n: f.n, buy: 0, sell: 0, bv: 0, sv: 0 };
    x.buy += f.buy; x.sell += f.sell; x.bv += f.buy * f.p; x.sv += f.sell * f.p;
    m.set(f.b, x);
    hi = hi == null ? f.p : Math.max(hi, f.p);
    lo = lo == null ? f.p : Math.min(lo, f.p);
  }
  const vol = [...m.values()].reduce((a, x) => a + x.buy, 0);
  const rows: BrokerRow[] = [...m.entries()].map(([b, x]) => ({
    b, n: x.n, buy: x.buy, sell: x.sell, net: x.buy - x.sell, buyAvg: x.buy ? x.bv / x.buy : null, sellAvg: x.sell ? x.sv / x.sell : null,
    total: x.buy + x.sell, netAmt: x.bv - x.sv, share: null, volShare: vol ? ((x.buy + x.sell) / (2 * vol)) * 100 : null,
  }));
  const pos = rows.reduce((a, r) => a + Math.max(r.net, 0), 0), neg = rows.reduce((a, r) => a + Math.max(-r.net, 0), 0);
  for (const r of rows) r.share = r.net > 0 ? (pos ? (r.net / pos) * 100 : null) : r.net < 0 ? (neg ? (r.net / neg) * 100 : null) : 0;
  return { rows, vol, hi, lo };
}

/** 單一分點（或全部）各價位買賣張數，價格由高到低 */
export function ladder(p: Parsed, broker: string | null): { p: number; buy: number; sell: number }[] {
  const m = new Map<number, { buy: number; sell: number }>();
  for (const f of p.fills) {
    if (broker && f.b !== broker) continue;
    const x = m.get(f.p) ?? { buy: 0, sell: 0 };
    x.buy += f.buy; x.sell += f.sell;
    m.set(f.p, x);
  }
  return [...m.entries()].map(([price, x]) => ({ p: price, ...x })).sort((a, b) => b.p - a.p);
}

/** 某個價位：每個分點在這個價位買賣多少張 */
export function atPrice(p: Parsed, price: number): { b: string; n: string; buy: number; sell: number; net: number }[] {
  const m = new Map<string, { n: string; buy: number; sell: number }>();
  for (const f of p.fills) {
    if (f.p !== price) continue;
    const x = m.get(f.b) ?? { n: f.n, buy: 0, sell: 0 };
    x.buy += f.buy; x.sell += f.sell;
    m.set(f.b, x);
  }
  return [...m.entries()].map(([b, x]) => ({ b, ...x, net: x.buy - x.sell }));
}
