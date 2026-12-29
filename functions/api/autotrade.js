// Cloudflare Pages Function：/api/autotrade → 轉給 workers/live（驗密碼、存即時部位都在那邊）。
// 綁定名稱 LIVE 由 .github/workflows/deploy-live.yml 設定；還沒設定時回 503，頁面會寫明。
export const onRequest = ({ request, env }) =>
  env.LIVE ? env.LIVE.fetch(request) : new Response(JSON.stringify({ error: "即時部位的後端還沒部署" }), { status: 503, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
