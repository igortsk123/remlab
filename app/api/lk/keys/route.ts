// Ключи сайта партнёра. GET — список (название, дата, статус; самих ключей нет) и состояние адреса/секрета для сообщений; POST `{ label }` — новый ключ,
// сам ключ в ответе ОДИН раз. Нет сессии — 401; чужой Origin — 403; больше десяти действующих — 409.

import { bodyOf, gate, json } from "@/lib/lk/gate";
import { partnerOfRequest } from "@/lib/lk/auth";
import { createKey, lkKeys } from "@/lib/lk/keys";
import { cleanKeyLabel } from "@/lib/lk/keys-view";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return json({ error: "unauthorized" }, 401);
  const data = await lkKeys(p.id);
  return data ? json(data) : json({ error: "unauthorized" }, 401);
}

export async function POST(req: Request): Promise<Response> {
  const label = cleanKeyLabel((await bodyOf(req)).label);
  if (label === undefined) return json({ error: "bad_label" }, 400);
  const g = await gate(req, "lk-key-new", 20, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await createKey(g.id, label);
  if (!r.ok) return r.error === "too_many" ? json({ error: "too_many" }, 409) : json({ error: "unauthorized" }, 401);
  return json({ ok: true, key: r.key });
}
