// Вход ручек кабинета по праву (Z177 зона А, kontrakt-A § 4) — обобщённый `lib/lk/gate.ts:gate`: чужой Origin — 403 `forbidden`, нет входа — 401 `unauthorized`,
// остановленная компания (Р2) — изменение 403 `company_stopped`, чтение — по правам роли (200), нет права — 403 `forbidden_perm`, частота — 429 `rate` (на компанию, окно 10 минут). Права — `lib/access/roles.ts:can`; на задание — `lib/access/jobs.ts:jobAccess`.

import { actorFromRequest, type Actor } from "@/lib/access/actor";
import { can, type Perm } from "@/lib/access/roles";
import { json } from "@/lib/lk/gate";
import { foreignOrigin } from "@/lib/http/origin";
import { checkLimits } from "@/lib/ratelimit";

export type PermOpts = {
  /** Счётчик частоты: имя и сколько запросов за 10 минут на компанию. Нет — частоту не считаем (чтение). */
  rate?: [key: string, limit: number];
  /** Только чтение (GET): Origin не сверяем — браузер его на GET того же сайта может не прислать. */
  read?: boolean;
};

export async function requirePerm(req: Request, perm: Perm, opts: PermOpts = {}): Promise<Actor | Response> {
  if (!opts.read && foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const a = await actorFromRequest(req);
  if (!a) return json({ error: "unauthorized" }, 401);
  if (a.readOnly && !opts.read) return json({ error: "company_stopped" }, 403);
  if (!can(opts.read ? { ...a, readOnly: false } : a, perm)) return json({ error: "forbidden_perm" }, 403);
  if (opts.rate) {
    const [key, limit] = opts.rate;
    const r = await checkLimits({ paid: false, rules: [{ key: `${key}:${a.partnerId}`, limit, windowSec: 600 }] });
    if (!r.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, r.retryAfterSec ?? 60)) });
  }
  return a;
}
