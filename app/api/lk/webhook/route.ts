// Адрес для сообщений о готовности и секрет подписи. PUT `{ url }` — сохранить адрес (пусто — убрать); первый адрес сразу выдаёт секрет (в ответе один раз).
// POST — сменить секрет (новый один раз в ответе, прежний подписывает ещё 24 часа; `{ revokeOld: true }` — прежний отозвать сразу, если секрет утёк). Закрытые адреса (внутренние сети, не https) — 400 bad_url.

import { bodyOf, gate, json } from "@/lib/lk/gate";
import { rotateWebhookSecret, saveWebhookUrl } from "@/lib/lk/keys";
import { cleanWebhookUrl } from "@/lib/lk/keys-view";

export const dynamic = "force-dynamic";

export async function PUT(req: Request): Promise<Response> {
  const url = cleanWebhookUrl((await bodyOf(req)).url);
  if (url === undefined) return json({ error: "bad_url" }, 400);
  const g = await gate(req, "lk-webhook-url", 20, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await saveWebhookUrl(g.id, url);
  if (r.ok) return json({ ok: true, ...(r.secret ? { secret: r.secret } : {}) });
  if (r.error === "bad_url") return json({ error: "bad_url" }, 400);
  if (r.error === "not_found") return json({ error: "unauthorized" }, 401);
  return json({ error: "server" }, 503);
}

export async function POST(req: Request): Promise<Response> {
  const g = await gate(req, "lk-webhook-secret", 10, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await rotateWebhookSecret(g.id, process.env, { revokeOld: (await bodyOf(req)).revokeOld === true });
  if (r.ok) return json({ ok: true, secret: r.secret });
  if (r.error === "no_url") return json({ error: "no_url" }, 409);
  if (r.error === "not_found") return json({ error: "unauthorized" }, 401);
  return json({ error: "server" }, 503);
}
