// Ключи сайта партнёра. GET — список (название, дата, статус, чей ключ; самих ключей нет) и состояние адреса/секрета для сообщений; POST `{ label, staffId? }` — новый ключ,
// сам ключ в ответе ОДИН раз (`staffId` — личный ключ агента с правом API, Z177). Нет сессии — 401; чужой Origin — 403; не администратор — 403;
// больше предела действующих — 409; `staffId` не агент этой компании с правом API — 400 `bad_staff`.
// Z177: список ключей компании — только тем, у кого `keys.company` (администратор); агенту и бухгалтеру — 403 `forbidden_perm`.

import { requirePerm } from "@/lib/access/guard";
import { bodyOf, gate, json } from "@/lib/lk/gate";
import { createKey, lkKeys } from "@/lib/lk/keys";
import { cleanKeyLabel } from "@/lib/lk/keys-view";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const a = await requirePerm(req, "keys.company", { read: true });
  if (a instanceof Response) return a;
  const data = await lkKeys(a.partnerId);
  return data ? json(data) : json({ error: "unauthorized" }, 401);
}

export async function POST(req: Request): Promise<Response> {
  const b = await bodyOf(req);
  const label = cleanKeyLabel(b.label);
  if (label === undefined) return json({ error: "bad_label" }, 400);
  const staffId = b.staffId === undefined || b.staffId === null ? null : typeof b.staffId === "number" ? b.staffId : NaN;
  const g = await gate(req, "lk-key-new", 20, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await createKey(g.id, label, staffId, g.staffId);
  if (!r.ok) return r.error === "too_many" ? json({ error: "too_many" }, 409) : r.error === "bad_staff" ? json({ error: "bad_staff" }, 400) : json({ error: "unauthorized" }, 401);
  return json({ ok: true, key: r.key });
}
