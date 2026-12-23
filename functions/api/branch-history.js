// Cloudflare Pages Function：/api/branch-history?stock=3596&branch=8440[&from=YYYY-MM-DD&to=YYYY-MM-DD]
// 分點分價頁點某個分點時才查：富邦證券（MoneyDJ）公開頁「個股主力券商」的單一分點每日進出（張），一次一個分點×一檔股票。
// 只回解析後的 JSON；結果放在 Cloudflare 快取（今天以前的區間 7 天、含今天 1 小時），同樣的查詢不會重複打對方網站。
// 網站其他部分是靜態檔；這支只有部署在 Cloudflare Pages 時才有，GitHub Pages 備援沒有（頁面會顯示不知道）。

const SITE = "https://fubon-ebrokerdj.fbs.com.tw";
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36";
const DAY = 86400000;

const hex = (s) => [...s].map((c) => c.charCodeAt(0).toString(16).padStart(4, "0")).join("");
const ymd = (d) => d.toISOString().slice(0, 10);
const tpeToday = () => ymd(new Date(Date.now() + 8 * 3600000));
const djDate = (s) => { const [y, m, d] = s.split("-").map(Number); return `${y}-${m}-${d}`; };
const num = (s) => Number(s.replace(/,/g, ""));

export function parse(html) {
  const rows = [];
  const re = /<td[^>]*>\s*(\d{4})\/(\d{2})\/(\d{2})\s*<\/td>\s*<td[^>]*>\s*([\d,]+)\s*<\/td>\s*<td[^>]*>\s*([\d,]+)\s*<\/td>\s*<td[^>]*>\s*([\d,]+)\s*<\/td>\s*<td[^>]*>\s*(-?[\d,]+)\s*<\/td>/gi;
  let m;
  while ((m = re.exec(html))) rows.push([`${m[1]}-${m[2]}-${m[3]}`, num(m[4]), num(m[5]), num(m[7])]);
  rows.sort((a, b) => (a[0] < b[0] ? -1 : 1));
  return rows;
}

const json = (obj, status = 200, maxAge = 0) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": maxAge ? `public, max-age=${maxAge}` : "no-store" },
});

export async function onRequestGet({ request, waitUntil }) {
  const u = new URL(request.url);
  const stock = (u.searchParams.get("stock") || "").toUpperCase();
  const branch = u.searchParams.get("branch") || "";
  const today = tpeToday();
  const to = u.searchParams.get("to") || today;
  const from = u.searchParams.get("from") || ymd(new Date(Date.parse(to) - 183 * DAY));
  if (!/^[0-9A-Z]{4,6}$/.test(stock) || !/^[0-9A-Za-z]{4}$/.test(branch)) return json({ error: "股票代號或分點代號格式不對" }, 400);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to) || from > to || Date.parse(to) - Date.parse(from) > 400 * DAY) return json({ error: "日期區間不對（最多 400 天）" }, 400);

  const key = new Request(`${u.origin}/api/branch-history?stock=${stock}&branch=${branch}&from=${from}&to=${to}`);
  const cache = caches.default;
  const hit = await cache.match(key);
  if (hit) return hit;

  const src = `${SITE}/z/zc/zco/zco0/zco0.djhtm?A=${stock}&BHID=${branch}&b=${hex(branch)}&C=1&D=${djDate(from)}&E=${djDate(to)}&ver=V3`;
  let html;
  try {
    const r = await fetch(src, { headers: { "user-agent": UA } });
    if (!r.ok) return json({ error: `來源回 HTTP ${r.status}` }, 502);
    html = await r.text(); // 頁面是 Big5，但需要的日期和數字都是 ASCII，不影響解析
  } catch (e) {
    return json({ error: `來源連不上：${String(e).slice(0, 80)}` }, 502);
  }
  const rows = parse(html).filter((x) => x[0] >= from && x[0] <= to);
  const maxAge = to < today ? 7 * 86400 : 3600;
  const res = json({ stock, branch, from, to, rows, source: "富邦證券（MoneyDJ）個股主力券商・單一分點每日進出", fetchedAt: new Date().toISOString() }, 200, maxAge);
  waitUntil(cache.put(key, res.clone()));
  return res;
}
