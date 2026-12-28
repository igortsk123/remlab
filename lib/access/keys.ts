// Чей ключ API и действует ли он по правам (Z177 зона А; решения директора №2: `lib/partner-api/**` — зона В, проверки полномочий А даёт только отсюда).
// Ключ компании (`partner_keys.staff_id` null) — как раньше. Личный ключ агента действует, только пока агент активен, он всё ещё агент и у него `can_api`:
// сняли флаг или остановили агента — ключ сразу не принимается (строку ключа не трогаем; вернули флаг — ключ снова работает).
// Зона В встраивает `apiKeyAllowedSql("k")` в выборку ключа (`partnerByApiKey`); `actorFromApiKey` проверяет то же сам — на случай ручки, что зовёт `partnerOf` напрямую.

import { sql, type SQL } from "drizzle-orm";
import { apiKeyHash } from "@/lib/partner-api/keys";
import { rows } from "@/lib/trial/sql";

/** Условие «ключ действует по правам владельца» на строке `partner_keys` с алиасом `alias`: `where … and ${apiKeyAllowedSql("k")}`. */
export function apiKeyAllowedSql(alias = "k"): SQL {
  const k = sql.raw(alias);
  return sql`(${k}.staff_id is null or exists (select 1 from partner_staff s where s.id = ${k}.staff_id and s.partner_id = ${k}.partner_id
    and s.active and s.role = 'agent' and s.can_api))`;
}

/** Номер ключа (`left(key_hash, 16)`, как `lib/lk/keys.ts:keyId`). */
export const apiKeyIdOf = (key: string): string => apiKeyHash(key).slice(0, 16);

/** Владелец действующего ключа: сотрудник (личный ключ агента) или null (ключ компании). Ключа нет, отозван или не действует по правам — null целиком. */
export async function apiKeyOwner(key: string): Promise<{ keyId: string; staffId: number | null } | null> {
  const hash = apiKeyHash(key);
  const [r] = await rows<{ staff_id: string | null }>(sql`select k.staff_id from partner_keys k where k.key_hash = ${hash} and k.active and ${apiKeyAllowedSql("k")}`);
  if (!r) return null;
  return { keyId: hash.slice(0, 16), staffId: r.staff_id === null ? null : Number(r.staff_id) };
}
