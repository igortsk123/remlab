// «Проверка API» кабинета (Z177-n43, только тест-сайт, выключатель — `lib/lk/api-proverka-on.ts`): кнопки страницы идут в ручки `/api/lk/api-proverka/*`,
// а те — через НАСТОЯЩИЙ путь API партнёров: вызывают обработчики `app/api/partner/v1/*` запросом с `Authorization: Bearer <служебный ключ компании>`.
// Так проверяется именно API (ключ, лимит, приём, статус, ссылка тура), а человеку не нужны ни ключ, ни терминал.
//
// Служебный ключ «Проверка подключения (тест-сайт)»: открытый текст — только в памяти этого процесса сервера (не в базе — там хеш, не в ответе, не в журнале).
// Первое обращение после старта сервера отзывает прежние служебные ключи компании и выпускает один новый — живой служебный ключ всегда ≤ 1.
// Отличается от ключей людей правом `proverka` в `partner_keys.scopes` (не названием); в пределе ключей компании (`api_keys_max`) он не считается
// (`lib/lk/keys.ts:createKey`). В «Ключи и секрет» он виден со своим названием — так и задумано.
//
// Кто может: вошедший администратор компании (как «Ключи и секрет»); владелец (вход «Админ») — от имени выбранной компании (`?p=<id>`).
// Бухгалтер и агент — 403, без входа — 401, чужой Origin — 403. Частота — на компанию, окно 10 минут.

import { sql } from "drizzle-orm";
import { adminCookieFromHeader, adminTokenLive } from "@/lib/admin/session";
import { ACTOR_LK, accessEvent, lkStaffActor } from "@/lib/access/events";
import { foreignOrigin } from "@/lib/http/origin";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { staffOfRequest } from "@/lib/lk/auth";
import { companyStopped, json } from "@/lib/lk/gate";
import { keyId } from "@/lib/lk/keys";
import { API_SCOPE, hintOf, newApiKey } from "@/lib/partner-api/keys";
import { checkLimits } from "@/lib/ratelimit";
import { rows } from "@/lib/trial/sql";

export const PROVERKA_KEY_LABEL = "Проверка подключения (тест-сайт)";
/** Право-метка служебного ключа в `partner_keys.scopes` (рядом с `api`): по ней ключ отзывается и не считается в пределе компании. */
export const PROVERKA_SCOPE = "proverka";
/** Запросов страницы на компанию за 10 минут (кнопки человека; загрузка — ещё и предел API партнёра). */
export const PROVERKA_RATE10 = 120;

export type ProverkaWho = { partnerId: string; by: number | null };

/** Кто проверяет и от имени какой компании — или готовый отказ. Выключено — 404 (как будто ручки нет). `write` — загрузка: остановленной компании 403. */
export async function proverkaWho(req: Request, opts: { write?: boolean } = {}): Promise<ProverkaWho | Response> {
  if (!lkApiProverkaOn()) return json({ error: "not_found" }, 404);
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  let who: ProverkaWho;
  const s = await staffOfRequest(req);
  if (s) {                                                                    // сотрудник компании: только администратор; компания — из сессии (`?p=` не слушаем)
    if (s.staffRole !== "admin") return json({ error: "forbidden_role" }, 403);
    if (s.companyStopped && opts.write) return companyStopped();
    who = { partnerId: s.id, by: s.staffId };
  } else if (await adminTokenLive(adminCookieFromHeader(req.headers.get("cookie")), Date.now())) {
    const p = new URL(req.url).searchParams.get("p") ?? "";                   // владелец: от имени выбранной компании
    if (!(await partnerExists(p))) return json({ error: "bad_partner" }, 400);
    who = { partnerId: p, by: null };
  } else return json({ error: "unauthorized" }, 401);
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-api-proverka:${who.partnerId}`, limit: PROVERKA_RATE10, windowSec: 600 }] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  return who;
}

async function partnerExists(id: string): Promise<boolean> {
  if (!/^[A-Za-z0-9_.:-]{1,80}$/.test(id)) return false;
  return (await rows<{ n: number }>(sql`select 1 as n from partners where id = ${id}`)).length > 0;
}

/** Компании для выбора владельцем (название, id; остановленные — с пометкой). */
export async function proverkaPartners(): Promise<{ id: string; name: string; stopped: boolean; mode: "test" | "live" }[]> {
  return rows<{ id: string; name: string; stopped: boolean; mode: "test" | "live" }>(sql`select id, name, stopped, case when mode = 'live' then 'live' else 'test' end as mode from partners order by stopped, name, id limit 500`);
}

/** Режим компании (`partners.mode`): от него зависит, тратит ли проверка настоящие планировки. Компании нет — null: метки режима на странице не будет, обещаний про деньги тоже. */
export async function proverkaModeOf(id: string): Promise<"test" | "live" | null> {
  const [p] = await rows<{ mode: string }>(sql`select mode from partners where id = ${id}`);
  return p ? (p.mode === "live" ? "live" : "test") : null;
}

// ── служебный ключ: только в памяти процесса ──────────────────────────────────────────────────────────────────────────────────────────
const mem = new Map<string, string>();
const making = new Map<string, Promise<string>>();

/** Для тестов: «рестарт сервера» — память ключей пуста. */
export function forgetProverkaKeys(): void { mem.clear(); making.clear(); }

async function issue(partnerId: string, by: number | null): Promise<string> {
  await rows(sql`update partner_keys set active = false where partner_id = ${partnerId} and ${PROVERKA_SCOPE} = any(scopes) and active returning 1`);
  const [p] = await rows<{ mode: string }>(sql`select mode from partners where id = ${partnerId}`);
  const { key, hash } = newApiKey(p?.mode === "live" ? "live" : "test");
  await rows(sql`insert into partner_keys (key_hash, partner_id, label, hint, scopes, staff_id)
    values (${hash}, ${partnerId}, ${PROVERKA_KEY_LABEL}, ${hintOf(key, 12)}, array[${API_SCOPE}, ${PROVERKA_SCOPE}]::text[], null) returning 1`);
  await accessEvent("api_key.created", { partnerId, staffId: null, actor: by === null ? ACTOR_LK : lkStaffActor(by), detail: { keyId: keyId(hash), proverka: true } });
  return key;
}

async function serviceKey(partnerId: string, by: number | null): Promise<string> {
  const have = mem.get(partnerId);
  if (have) return have;
  let p = making.get(partnerId);                                                // два первых запроса разом — один ключ
  if (!p) {
    p = issue(partnerId, by).then((k) => { mem.set(partnerId, k); return k; }).finally(() => making.delete(partnerId));
    making.set(partnerId, p);
  }
  return p;
}

const PASS = ["host", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-for", "x-real-ip", "user-agent"];

/** Запрос через обработчик API партнёров со служебным ключом компании. Ответ API — как есть (статус, тело, Retry-After), без ключа.
 *  Ключ отозвали руками в «Ключи и секрет» (API ответил 401) — выпускаем новый и повторяем один раз. */
export async function viaPartnerApi(
  who: ProverkaWho, src: Request, path: string, call: (req: Request) => Promise<Response>, init: { method?: string; body?: ArrayBuffer; contentType?: string | null } = {},
): Promise<Response> {
  for (let attempt = 0; ; attempt++) {
    const key = await serviceKey(who.partnerId, who.by);
    const h = new Headers();
    for (const n of PASS) { const v = src.headers.get(n); if (v) h.set(n, v); }
    h.set("authorization", `Bearer ${key}`);
    if (init.contentType) h.set("content-type", init.contentType);
    const r = await call(new Request(new URL(path, src.url), { method: init.method ?? "GET", headers: h, body: init.body }));
    if (r.status === 401 && attempt === 0) { mem.delete(who.partnerId); continue; }
    const body = (await r.json().catch(() => null)) as unknown;
    const extra: Record<string, string> = {};
    const ra = r.headers.get("retry-after");
    if (ra) extra["Retry-After"] = ra;
    return json(body, r.status, extra);
  }
}
