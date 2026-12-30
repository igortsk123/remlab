// «Секрет подписи» кабинета партнёра: адрес для сообщений о готовности, секрет подписи (показывается один раз) и ключи сайта (`partner_keys`, право `api`).
// Только свой партнёр (id из сессии). Ключ и секрет в базе — хеш и шифр; в ответ список отдаёт название, дату и статус, но не сам ключ.
// Z177 зона А: личный ключ агента (`partner_keys.staff_id`) — выпускает администратор компании агенту с правом API (`can_api`); предел ключей компании общий.
// Ключ агента принимается, пока агент активен и `can_api` (`lib/partner-api/keys.ts`); отзыв — тем же `revokeKey`.

import type { lookup as dnsLookup } from "node:dns";
import { sql } from "drizzle-orm";
import { ACTOR_LK, accessEvent, lkStaffActor } from "@/lib/access/events";
import { iso, rows } from "@/lib/trial/sql";
import { API_SCOPE, hintOf, isTestKeyHint, newApiKey } from "@/lib/partner-api/keys";
import { internalAllowed, nameLeadsInside, setWebhook, urlAllowed } from "@/lib/partner-api/webhook";
import { KEY_DEFAULT_LABEL } from "@/lib/lk/keys-view";
import { predelyOf, type PredelyRow } from "@/lib/partner-api/predely";

/** `label` — null, если название не вводили (экран назовёт «Ключ от 24.12, 19:32»); `hint` — «rl_test_vh8V…W1BU» (у старых ключей null). */
export type KeyItem = { id: string; label: string | null; hint: string | null; createdAt: string; active: boolean;
  /** Действующий ключ выдан как тестовый, а партнёр уже в боевом режиме: ключ работает как боевой (Z130 №8). Только пометка — ключ не отзываем. */
  testInLive: boolean;
  /** Z177: личный ключ агента — его номер и имя; ключ компании — null. */
  staffId: number | null; staffName: string | null;
  /** Служебный ключ страницы «Проверка подключения» (право `proverka`, Z177-n43): на сайте не стоит — окно отзыва говорит про него иначе (Z177-n47 ч.3). */
  service?: boolean };
export type KeysData = {
  keys: KeyItem[];
  /** Сколько действующих ключей можно держать (предел партнёра, по умолчанию 10; меняет админ). */
  keysMax: number;
  webhook: { url: string | null; hasSecret: boolean; /** Начало и конец секрета («whsec_U3uq…2WFm»), когда выдан (ISO); у секретов, выданных раньше, null. */ secretHint: string | null; secretAt: string | null; /** До какого часа ещё подписывает прежний секрет после смены (ISO), иначе null. */ prevUntil: string | null };
};

/** Номер ключа для кнопки «Отозвать»: начало хеша (сам хеш наружу не отдаём). */
export const keyId = (hash: string): string => hash.slice(0, 16);
export const validKeyId = (id: string): boolean => /^[0-9a-f]{16}$/.test(id);

export async function lkKeys(partnerId: string): Promise<KeysData | null> {
  const [p] = await rows<{ url: string | null; has_secret: boolean; mode: string; hint: string | null; at: string | null; prev_until: string | null } & PredelyRow>(sql`
    select mode, api_concurrent, api_keys_max, api_rate10, webhook_url as url, webhook_secret_enc is not null as has_secret, webhook_secret_hint as hint, ${iso(sql`webhook_secret_at`)} as at,
      case when webhook_secret_prev_until > now() then ${iso(sql`webhook_secret_prev_until`)} end as prev_until
    from partners where id = ${partnerId}`);
  if (!p) return null;
  const ks = await rows<{ key_hash: string; label: string | null; hint: string | null; active: boolean; created_at: string; staff_id: string | null; staff_name: string | null; service: boolean }>(sql`
    select k.key_hash, k.label, k.hint, k.active, 'proverka' = any(k.scopes) as service, ${iso(sql`k.created_at`)} as created_at, k.staff_id, s.name as staff_name
    from partner_keys k left join partner_staff s on s.id = k.staff_id
    where k.partner_id = ${partnerId} and ${API_SCOPE} = any(k.scopes) order by k.active desc, k.created_at desc, k.key_hash limit 50`);
  return {
    keysMax: predelyOf(p).keys,
    keys: ks.map((k) => ({ id: keyId(k.key_hash), label: k.label && k.label !== KEY_DEFAULT_LABEL ? k.label : null, hint: k.hint, createdAt: k.created_at, active: k.active,
      testInLive: k.active && p.mode === "live" && isTestKeyHint(k.hint),
      staffId: k.staff_id === null ? null : Number(k.staff_id), staffName: k.staff_id === null ? null : k.staff_name, service: k.service === true })),
    webhook: { url: p.url, hasSecret: p.has_secret, secretHint: p.has_secret ? p.hint : null, secretAt: p.has_secret ? p.at : null, prevUntil: p.prev_until },
  };
}

/** Новый ключ сайта: вид (`live`/`test`) — по режиму партнёра. Сам ключ отдаём один раз; больше предела партнёра (по умолчанию 10, меняет админ) действующих не выдаём. */
/** `staffId` (Z177) — личный ключ агента: агент этой компании, активен, с правом API; иначе `bad_staff` (чужой и несуществующий — так же).
 *  `by` — кто выпускает (сотрудник из сессии), для журнала. */
export async function createKey(partnerId: string, label: string, staffId: number | null = null, by: number | null = null): Promise<{ ok: true; key: string } | { ok: false; error: "too_many" | "not_found" | "bad_staff" }> {
  const [p] = await rows<{ mode: string; n: number } & PredelyRow>(sql`
    select p.mode, p.api_concurrent, p.api_keys_max, p.api_rate10, (select count(*)::int from partner_keys k where k.partner_id = p.id and k.active and ${API_SCOPE} = any(k.scopes) and not ('proverka' = any(k.scopes))) as n
    from partners p where p.id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  if (staffId !== null) {
    if (!Number.isSafeInteger(staffId) || staffId < 1) return { ok: false, error: "bad_staff" };
    const [s] = await rows<{ n: number }>(sql`select 1 as n from partner_staff where id = ${staffId} and partner_id = ${partnerId} and active and role = 'agent' and can_api`);
    if (!s) return { ok: false, error: "bad_staff" };
  }
  if (p.n >= predelyOf(p).keys) return { ok: false, error: "too_many" };
  const { key, hash } = newApiKey(p.mode === "live" ? "live" : "test");
  await rows(sql`insert into partner_keys (key_hash, partner_id, label, hint, scopes, staff_id)
    values (${hash}, ${partnerId}, ${label}, ${hintOf(key, 12)}, array[${API_SCOPE}]::text[], ${staffId}) returning 1`);
  await accessEvent("api_key.created", { partnerId, staffId, actor: by === null ? ACTOR_LK : lkStaffActor(by), detail: { keyId: keyId(hash), personal: staffId !== null } });
  return { ok: true, key };
}

/** Отозвать ключ: с этой минуты он не принимается. Чужой, несуществующий и уже отозванный — одинаково «нет». */
export async function revokeKey(partnerId: string, id: string, by: number | null = null): Promise<boolean> {
  if (!validKeyId(id)) return false;
  const r = await rows<{ staff_id: string | null }>(sql`update partner_keys set active = false
    where partner_id = ${partnerId} and left(key_hash, 16) = ${id} and ${API_SCOPE} = any(scopes) and active returning staff_id`);
  if (r.length > 0) await accessEvent("api_key.revoked", { partnerId, actor: by === null ? ACTOR_LK : lkStaffActor(by), staffId: r[0]!.staff_id === null ? null : Number(r[0]!.staff_id), detail: { keyId: id } });
  return r.length > 0;
}

export type UrlResult = { ok: true; secret?: string } | { ok: false; error: "bad_url" | "no_server_key" | "not_found" };

/** Сохранить адрес для сообщений. Пусто (null) — убрать адрес. Первый адрес выдаёт и секрет (отдаём один раз); смена адреса секрет не трогает. */
export async function saveWebhookUrl(partnerId: string, url: string | null, env = process.env, lookup?: typeof dnsLookup): Promise<UrlResult> {
  if (url === null) {
    const r = await rows<{ id: string }>(sql`update partners set webhook_url = null where id = ${partnerId} returning id`);
    return r.length ? { ok: true } : { ok: false, error: "not_found" };
  }
  if (!urlAllowed(url, env)) return { ok: false, error: "bad_url" };
  const [p] = await rows<{ has_secret: boolean }>(sql`select webhook_secret_enc is not null as has_secret from partners where id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  if (!p.has_secret) return setWebhook(partnerId, url, env, lookup);
  // та же проверка имени по DNS, что у первого адреса (`setWebhook`): подставное имя вроде 127.0.0.1.nip.io не берём и при смене адреса (дыра 8, Z130)
  if (!internalAllowed(url, env) && await nameLeadsInside(new URL(url).hostname.replace(/^\[|\]$/g, "").replace(/\.+$/, ""), lookup)) return { ok: false, error: "bad_url" };
  await rows(sql`update partners set webhook_url = ${url} where id = ${partnerId} returning id`);
  return { ok: true };
}

/** Сменить секрет: новый отдаём один раз, прежний подписывает ещё 24 часа — или, если секрет утёк (`revokeOld`), не подписывает с этой секунды. Нужен сохранённый адрес. */
export async function rotateWebhookSecret(partnerId: string, env = process.env, opts: { revokeOld?: boolean } = {}): Promise<{ ok: true; secret: string } | { ok: false; error: "no_url" | "no_server_key" | "not_found" }> {
  const [p] = await rows<{ url: string | null }>(sql`select webhook_url as url from partners where id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  if (!p.url) return { ok: false, error: "no_url" };
  const r = await setWebhook(partnerId, p.url, env);
  if (r.ok && opts.revokeOld) await rows(sql`update partners set webhook_secret_prev_until = now(), webhook_secret_prev_enc = null where id = ${partnerId} returning id`);
  if (r.ok) return r;
  return { ok: false, error: r.error === "bad_url" ? "no_url" : r.error };
}
