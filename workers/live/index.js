// 自動下單的即時部位：下單程式（scripts/autotrade_feed.py）PUT 進來，網頁 /autotrade GET 出去。
// 網站是公開的，所以這裡要驗密碼。密碼＝secret AUTOTRADE_PAGE_KEY；傳輸時只送 HMAC(密碼, "write"／"read")，不送密碼本身。
// 即時狀態只存最新一份；?day=YYYY-MM-DD 是每日結果（明細＋1 分 K），每天一份，?days=1 是日期清單。放在 Durable Object：寫入後馬上讀得到（KV 免費版一天只能寫 1,000 次，不夠）。
import { DurableObject } from "cloudflare:workers";

const MAX = 1024 * 1024, TRIES = 10, WINDOW = 10 * 60000;
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });

export async function token(key, use) {
  const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return [...new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(use)))].map((b) => b.toString(16).padStart(2, "0")).join("");
}
const same = (a, b) => {
  let d = a.length ^ b.length;
  for (let i = 0; i < b.length; i++) d |= (a.charCodeAt(i) || 0) ^ b.charCodeAt(i);
  return d === 0;
};

export class Box extends DurableObject {
  bad = new Map(); // IP → [次數, 起算時間]

  async fetch(req) {
    // 先讀完內容再判斷：沒讀就回覆，連線會卡住
    const text = req.method === "PUT" && Number(req.headers.get("content-length") || 0) <= MAX ? await req.text() : "";
    return this.handle(req, text);
  }

  async handle(req, text) {
    const key = this.env.AUTOTRADE_PAGE_KEY || "";
    if (key.length < 16) return json({ error: "還沒設定密碼（至少 16 個字）" }, 503);
    const ip = req.headers.get("cf-connecting-ip") || "?", now = Date.now();
    let b = this.bad.get(ip);
    if (b && now - b[1] > WINDOW) { this.bad.delete(ip); b = undefined; }
    if (b && b[0] >= TRIES) return json({ error: "密碼錯太多次，10 分鐘後再試" }, 429);
    const write = req.method === "PUT";
    if (!write && req.method !== "GET") return json({ error: "不支援" }, 405);
    if (!same(req.headers.get(write ? "x-write" : "x-read") || "", await token(key, write ? "write" : "read"))) {
      if (this.bad.size > 5000) this.bad.clear();
      this.bad.set(ip, [(b?.[0] || 0) + 1, b?.[1] || now]);
      return json({ error: "密碼不對" }, 401);
    }
    const q = new URL(req.url).searchParams, day = q.get("day");
    if (day && !/^\d{4}-\d{2}-\d{2}$/.test(day)) return json({ error: "日期不對" }, 400);
    if (write) {
      if (!text || text.length > MAX) return json({ error: "太大" }, 413);
      let doc;
      try { doc = JSON.parse(text); } catch { return json({ error: "格式不對" }, 400); }
      if (day) {
        const days = ((await this.ctx.storage.get("days")) || []).filter((x) => x.date !== day);
        days.push({ date: day, ...doc.sum });
        await this.ctx.storage.put({ ["day:" + day]: text, days: days.sort((a, b) => (a.date < b.date ? 1 : -1)) });
        return json({ ok: true });
      }
      await this.ctx.storage.put("state", text);
      return json({ ok: true });
    }
    if (q.get("days")) return json({ days: (await this.ctx.storage.get("days")) || [] });
    if (day) return json({ day: JSON.parse((await this.ctx.storage.get("day:" + day)) || "null") });
    return json({ now: new Date().toISOString(), state: JSON.parse((await this.ctx.storage.get("state")) || "null") });
  }
}

const worker = {
  fetch: (req, env) => env.BOX.get(env.BOX.idFromName("main")).fetch(req),
};
export default worker;
