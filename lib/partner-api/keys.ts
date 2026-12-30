// Ключ API партнёра (план partner-api-01 v4 § «Ключи, допуск, приоритет»; v4 советника § 9): `rl_live_`/`rl_test_` + 32 случайных байта,
// в базе только sha256 (`partner_keys.key_hash`, как ключи отчёта застройщика), одно право `api` (`partner_keys.scopes`; старые ключи — `report`).
// Ключ показывается один раз — при выпуске; дальше его знает только партнёр.

import { createHash, randomBytes } from "node:crypto";
import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { predelyOf, type PredelyRow } from "@/lib/partner-api/predely";
import { KEY_RE } from "@/lib/partner-api/key-format";

export const API_SCOPE = "api";
export { KEY_RE };

/** `concurrent` — сколько запросов партнёра принимаем разом, `rate10` — порог «за 10 минут» (null — выключен): пределы партнёра, `lib/partner-api/predely.ts`. */
export type ApiPartner = { partnerId: string; mode: "test" | "live"; speed: "online" | "queue"; keyKind: "live" | "test"; concurrent: number; rate10: number | null; /** По какому ключу принято (для отчёта по ключам); из кабинета — null. */ keyHash: string | null };

export const apiKeyHash = (key: string): string => createHash("sha256").update(key).digest("hex");

/** Как узнать ключ или секрет в списке, не раскрывая его: начало и конец («rl_test_vh8V…W1BU»); середины не храним. */
export const hintOf = (secret: string, head: number): string => `${secret.slice(0, head)}…${secret.slice(-4)}`;

/** Ключ выдан как тестовый (`rl_test_…`)? Вид ключа в базе отдельно не хранится — он виден по началу подсказки; у старых ключей без подсказки — неизвестно (false). */
export const isTestKeyHint = (hint: string | null | undefined): boolean => typeof hint === "string" && hint.startsWith("rl_test_");

/** Новый ключ: сам ключ (отдать один раз) и его хеш (в базу). */
export function newApiKey(kind: "live" | "test", gen: (n: number) => Buffer = randomBytes): { key: string; hash: string } {
  const key = `rl_${kind}_${gen(32).toString("base64url")}`;
  return { key, hash: apiKeyHash(key) };
}

/** `Authorization: Bearer <ключ>` → ключ нужного вида или null (ключ в адресе и в других заголовках не принимаем). */
export function bearerKey(headers: Headers): string | null {
  const m = /^Bearer (\S+)$/.exec(headers.get("authorization") ?? "");
  return m && KEY_RE.test(m[1]!) ? m[1]! : null;
}

/** Ключ был, но партнёр его отозвал? (Вызывать только после отказа `partnerByApiKey`: чужой выдуманный ключ в базе не найдётся — тот же 401, что и раньше.) */
export async function apiKeyRevoked(key: string): Promise<boolean> {
  const [r] = await rows<{ n: number }>(sql`select 1 as n from partner_keys where key_hash = ${apiKeyHash(key)} and not active limit 1`);
  return Boolean(r);
}

/** Такой ключ есть в таблице ключей вообще (любой: рабочий, отозванный, старый ключ отчёта)? Нет — выдуманный: `partnerOf` запоминает его на `missKeySec` секунд (Z130 №5). */
export async function apiKeyKnown(key: string): Promise<boolean> {
  const [r] = await rows<{ n: number }>(sql`select 1 as n from partner_keys where key_hash = ${apiKeyHash(key)} limit 1`);
  return Boolean(r);
}

/** Партнёр по ключу: ключ активен, есть право `api`, партнёр не остановлен. Иначе null (ответ — 401 без подробностей).
 *  `readStopped` (Z134, договор: готовое хранится 365 дней): ключ остановленного партнёра ещё читает готовые планировки и чертежи; принимать новые,
 *  продлевать и смотреть лимит он не может — они зовут без этого признака. */
export async function partnerByApiKey(key: string, readStopped = false): Promise<ApiPartner | null> {
  const [r] = await rows<{ partner_id: string; mode: "test" | "live"; speed: "online" | "queue"; key_hash: string } & PredelyRow>(sql`
    select p.id as partner_id, p.mode, p.speed, k.key_hash, p.api_concurrent, p.api_keys_max, p.api_rate10 from partner_keys k join partners p on p.id = k.partner_id
    where k.key_hash = ${apiKeyHash(key)} and k.active and ${API_SCOPE} = any(k.scopes) and (${readStopped} or not p.stopped) limit 1`);
  if (!r) return null;
  const lim = predelyOf(r);
  return { partnerId: r.partner_id, mode: r.mode, speed: r.speed, keyKind: key.startsWith("rl_live_") ? "live" : "test", concurrent: lim.concurrent, rate10: lim.rate10, keyHash: r.key_hash };
}
