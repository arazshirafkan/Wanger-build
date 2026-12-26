// Cloudflare Pages: passes /api to the backend so that the session cookie stays on one origin.
// Set API_ORIGIN (for example https://api.example.com) in the Pages project. Not deployed or verified yet.
export async function onRequest({ request, env }) {
  if (!env.API_ORIGIN) return new Response("API_ORIGIN is not configured", { status: 500 });
  const from = new URL(request.url);
  const out = new Request(new URL(from.pathname + from.search, env.API_ORIGIN), request);
  out.headers.set("X-Forwarded-For", request.headers.get("CF-Connecting-IP") ?? "");
  return fetch(out, { redirect: "manual" });
}
