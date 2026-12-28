// Кто действует (Z177 зона А, kontrakt-A § 4): человек по cookie кабинета или программа по ключу API. Роль, флаги и «компания остановлена» — из базы на каждом запросе.
// Права по `Actor` решает `lib/access/roles.ts:can`. Ключ API: ключ компании (`partner_keys.staff_id` null) или личный ключ агента — он действует,
// только пока агент активен и у него `can_api` (`lib/access/keys.ts`). Остановленный сотрудник — null (ни чтения, ни правок);
// остановленная компания — `readOnly: true` (решения директора №2, п. 8).

import { sql } from "drizzle-orm";
import { apiKeyOwner } from "@/lib/access/keys";
import type { ActorLite, StaffRole } from "@/lib/access/roles";
import { staffOfRequest, staffSession, type LkPartner } from "@/lib/lk/auth";
import { bearerKey, type ApiPartner } from "@/lib/partner-api/keys";
import { papiFail, partnerOf } from "@/lib/partner-api/http";
import { predelyOf, type PredelyRow } from "@/lib/partner-api/predely";
import { rows } from "@/lib/trial/sql";

export type Actor = ActorLite & {
  partnerId: string;
  partnerName: string;
  role: StaffRole | "company_key";
  readOnly: boolean;
  via: "session" | "api_key";
  /** Номер ключа API (`left(key_hash, 16)`), у входа по cookie — null. */
  keyId: string | null;
  /** Режим и пределы компании (для приёма заданий, зона В). */
  partner: ApiPartner;
};

/** Режим и пределы компании по id — тот же `ApiPartner`, что даёт ключ API (у входа по cookie вид ключа = режим компании). */
export async function companyOf(partnerId: string): Promise<ApiPartner | null> {
  const [p] = await rows<{ mode: "test" | "live"; speed: "online" | "queue" } & PredelyRow>(sql`
    select mode, speed, api_concurrent, api_keys_max, api_rate10 from partners where id = ${partnerId}`);
  if (!p) return null;
  const lim = predelyOf(p);
  // `keyHash` — по какому ключу (ветка a3): из кабинета ключа нет — null. Через переменную: на базе без поля в `ApiPartner` лишнее поле не ошибка.
  const partner = { partnerId, mode: p.mode, speed: p.speed, keyKind: p.mode, concurrent: lim.concurrent, rate10: lim.rate10, keyHash: null as string | null };
  return partner;
}

async function fromSession(s: LkPartner | null): Promise<Actor | null> {
  if (!s) return null;
  const partner = await companyOf(s.id);
  if (!partner) return null;
  return { partnerId: s.id, partnerName: s.name, staffId: s.staffId, role: s.staffRole, canTry: s.canTry, canApi: s.canApi, readOnly: s.companyStopped,
    via: "session", keyId: null, partner };
}

/** Вошедший в кабинет по cookie запроса (ручки) или null. */
export const actorFromRequest = async (req: Request): Promise<Actor | null> => fromSession(await staffOfRequest(req));

/** Вошедший в кабинет (серверные страницы) или null. */
export const actorFromSession = async (): Promise<Actor | null> => fromSession(await staffSession());

/** Программа по ключу API: `partnerOf` (выключатель API, частота, отзыв) + чей ключ и действует ли он по правам. Отказ — готовый ответ, как у `partnerOf`.
 *  `readStopped` — как у `partnerOf`: ключ остановленной компании пускается только на чтение (`readOnly: true`). */
export async function actorFromApiKey(req: Request, opts: { readStopped?: boolean } = {}): Promise<{ actor: Actor; partner: ApiPartner } | { res: Response }> {
  const who = await partnerOf(req, opts);
  if ("res" in who) return who;
  const key = bearerKey(req.headers)!;
  const owner = await apiKeyOwner(key);
  if (!owner) return { res: papiFail(401, "unauthorized", { "WWW-Authenticate": "Bearer" }) };   // личный ключ агента без права API / остановленного
  const partner = who.partner;
  const [r] = await rows<{ name: string; stopped: boolean; role: StaffRole | null }>(sql`
    select p.name, p.stopped, s.role from partners p left join partner_staff s on s.id = ${owner.staffId} where p.id = ${partner.partnerId}`);
  const staffRole = owner.staffId !== null ? r?.role ?? null : null;
  const actor: Actor = {
    partnerId: partner.partnerId, partnerName: r?.name ?? "", staffId: owner.staffId, role: staffRole ?? "company_key",
    canTry: false, canApi: staffRole === "agent", readOnly: Boolean(r?.stopped), via: "api_key", keyId: owner.keyId, partner,
  };
  return { actor, partner };
}
