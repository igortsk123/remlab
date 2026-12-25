// Сообщения партнёру — вебхук (план partner-api-01 § «Ручки v1» п. 8, v4 § 5; П2). Ступень 1: `plan.ready`, `plan.failed`
// (+ `limit.low`/`limit.exhausted` — `limit.ts`); `plan.review`/`plan.vector` — с окнами, ступень 2.
// Подпись — Standard Webhooks: заголовки `webhook-id` (номер события, при повторе прежний), `webhook-timestamp` (секунды),
// `webhook-signature: v1,<base64 HMAC-SHA256(секрет, "id.время.тело")>`; при смене секрета — две подписи через пробел.
// Повторы: не ответил 2xx за 15 с — через 1, 5, 15 мин, 1, 3, 8, 24, 24 ч, потом `failed`; `429` — ждём, сколько просит (до 24 ч).
// Защита (§ «Защита»): только https, без логина в адресе, без внутренних адресов (IPv4/IPv6, docker) — и по имени после DNS,
// на каждом соединении (подмена DNS между проверкой и отправкой не проходит); перенаправления не выполняются; ответ читаем не больше 64 КБ.
// Всё — только при включённом API (`switch.ts`); выключен — таймер сюда не заходит.

import { createHmac, randomBytes } from "node:crypto";
import { lookup as dnsLookup } from "node:dns";
import { request } from "node:https";
import net from "node:net";
import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { hintOf } from "@/lib/partner-api/keys";
import { open, seal } from "@/lib/partner-api/secret-box";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { rows } from "@/lib/trial/sql";

type Env = Record<string, string | undefined>;

export const BACKOFF_MIN = [1, 5, 15, 60, 180, 480, 1440, 1440] as const;
export const TIMEOUT_MS = 15_000;
const LEASE_MS = 2 * 60_000;
/** Сколько партнёров получают сообщения разом за один проход (внутри партнёра — по очереди). */
export const PARTNERS_AT_ONCE = 5;
const READ_MAX = 64 * 1024;

// ── подпись ──
export const newWebhookSecret = (): string => `whsec_${randomBytes(24).toString("base64")}`;

/** Подпись Standard Webhooks одним секретом `whsec_…` (тело — ровно те байты, что уйдут). */
export function signOne(secret: string, id: string, ts: number, body: string): string {
  const key = Buffer.from(secret.replace(/^whsec_/, ""), "base64");
  return `v1,${createHmac("sha256", key).update(`${id}.${ts}.${body}`).digest("base64")}`;
}

export const signatureHeader = (secrets: string[], id: string, ts: number, body: string): string =>
  secrets.map((s) => signOne(s, id, ts, body)).join(" ");

// ── адрес ──
/** IPv6 → 8 чисел по 16 бит (любая запись: `::`, ведущие нули, IPv4 в хвосте, зона `%eth0` отброшена); не IPv6 — null. */
export function v6Groups(ip: string): number[] | null {
  let s = ip.toLowerCase().replace(/%.*$/, "");
  if (!net.isIPv6(s)) return null;
  const v4 = /^(.*:)(\d+)\.(\d+)\.(\d+)\.(\d+)$/.exec(s);
  if (v4) {
    const [a, b, c, d] = v4.slice(2).map(Number) as [number, number, number, number];
    s = `${v4[1]}${((a << 8) | b).toString(16)}:${((c << 8) | d).toString(16)}`;
  }
  const [head, tail] = s.includes("::") ? (s.split("::") as [string, string]) : [s, null];
  const h = head ? head.split(":") : [];
  const t = tail ? tail.split(":") : [];
  const g = [...h, ...Array<string>(tail === null ? 0 : 8 - h.length - t.length).fill("0"), ...t].map((x) => parseInt(x, 16));
  return g.length === 8 && g.every((x) => x >= 0 && x <= 0xffff) ? g : null;
}

/** Адрес можно звать: не внутренний, не служебный (RFC 1918, петля, link-local, CGNAT, ULA, многоадресные, зарезервированные).
 *  IPv6 сверяется по числам, не по записи (`0:0::1`, `2001:0db8::` — те же адреса). Наружу — только 2000::/3, и в нём не туннели
 *  с вложенным IPv4 (6to4 2002::/16, Teredo 2001::/32 — внутри может быть 127.0.0.1; приёмка r5 Н3), не документация и не NAT64. */
export function addressAllowed(ip: string): boolean {
  if (net.isIPv4(ip)) {
    const [a, b, c] = ip.split(".").map(Number) as [number, number, number];
    if (a === 0 || a === 10 || a === 127 || a >= 224) return false;
    if (a === 169 && b === 254) return false;
    if (a === 172 && b >= 16 && b <= 31) return false;
    if (a === 192 && b === 168) return false;
    if (a === 100 && b >= 64 && b <= 127) return false;
    if (a === 198 && (b === 18 || b === 19)) return false;
    if (a === 192 && b === 0 && (c === 0 || c === 2)) return false;
    if (a === 192 && b === 88 && c === 99) return false;                  // ретрансляторы 6to4
    return true;
  }
  const g = v6Groups(ip);
  if (!g) return false;
  if (g.slice(0, 5).every((x) => x === 0) && g[5] === 0xffff) return addressAllowed(`${g[6]! >> 8}.${g[6]! & 255}.${g[7]! >> 8}.${g[7]! & 255}`);
  if ((g[0]! & 0xe000) !== 0x2000) return false;                          // ::, ::1, ::a.b.c.d, 64:ff9b::, 100::, fc00::/7, fe80::/10, ff00::/8 …
  if (g[0] === 0x2002) return false;                                       // 6to4
  if (g[0] === 0x2001 && (g[1] === 0 || g[1] === 0xdb8)) return false;     // Teredo, документация
  if (g[0] === 0x3fff && g[1]! < 0x1000) return false;                     // документация 3fff::/20 (RFC 9637)
  return true;
}

/** Только стенд (Z130): `PARTNER_WEBHOOK_INTERNAL_ALLOW="имя:порт[, имя:порт]"` — приёмник сообщений ВНУТРИ закрытой сети стенда (контейнер, у которого нет
 *  ни точки в имени, ни наружного адреса). Пусто или не задано (на проде всегда) — как было. Только точные пары «имя:порт» (имя — буквы, цифры, точка, дефис;
 *  IP-адреса, звёздочки и порт «по умолчанию» не принимаются): прочие внутренние адреса остаются закрытыми. */
export function internalAllowList(env: Env = process.env): Set<string> {
  const out = new Set<string>();
  for (const part of (env.PARTNER_WEBHOOK_INTERNAL_ALLOW ?? "").split(",")) {
    const m = /^([a-z][a-z0-9.-]*):(\d{1,5})$/.exec(part.trim().toLowerCase());
    const port = m ? Number(m[2]) : 0;
    if (m && port >= 1 && port <= 65535 && !net.isIP(m[1]!)) out.add(`${m[1]!.replace(/\.+$/, "")}:${port}`);
  }
  return out;
}

/** Адрес из списка `internalAllowList`: https, без логина, имя и порт — точно как в списке. */
export function internalAllowed(raw: string, env: Env = process.env): boolean {
  const list = internalAllowList(env);
  if (!list.size || raw.length > 2048) return false;
  try {
    const u = new URL(raw);
    if (u.protocol !== "https:" || u.username || u.password) return false;
    return list.has(`${u.hostname.toLowerCase().replace(/\.+$/, "")}:${u.port || 443}`);
  } catch {
    return false;
  }
}

/** Адрес вебхука из карточки партнёра годен: https, без логина, не `localhost`/`.local`/`.internal`, IP-адрес — только наружный
 *  (кроме точной пары из `PARTNER_WEBHOOK_INTERNAL_ALLOW` — только стенд). */
export function urlAllowed(raw: string, env: Env = process.env): boolean {
  if (internalAllowed(raw, env)) return true;
  if (raw.length > 2048) return false;
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return false;
  }
  if (u.protocol !== "https:" || u.username || u.password) return false;
  const host = u.hostname.replace(/^\[|\]$/g, "").toLowerCase().replace(/\.+$/, "");   // «localhost.» — тот же localhost (приёмка r5 Н3)
  if (!host || host === "localhost" || /\.(localhost|local|internal|lan|home|arpa)$/.test(host) || !host.includes(".") && !net.isIP(host)) return false;
  return net.isIP(host) ? addressAllowed(host) : true;
}

type LookupCb = (err: NodeJS.ErrnoException | null, address: string | { address: string; family: number }[], family?: number) => void;

export const SAVE_DNS_MS = 2_000;

/** При сохранении адреса: имя уже сейчас ведёт внутрь (`127.0.0.1.nip.io`, запись DNS на 10.x) — true, адрес не берём (приёмка r5 Н3).
 *  Имя не нашлось, DNS молчит дольше `SAVE_DNS_MS` или IP в адресе — false: решает проверка на каждом соединении (`guardedLookup`). */
export function nameLeadsInside(host: string, lookup: typeof dnsLookup = dnsLookup, ms = SAVE_DNS_MS): Promise<boolean> {
  if (net.isIP(host)) return Promise.resolve(false);
  return new Promise((resolve) => {
    const t = setTimeout(() => resolve(false), ms);
    lookup(host, { all: true }, (err, list) => {
      clearTimeout(t);
      const all = (err ? [] : list) as unknown as { address: string }[];
      resolve(all.some((a) => !addressAllowed(a.address)));
    });
  });
}

/** DNS для соединения: все адреса имени должны быть наружными, иначе отказ `blocked_address` (проверка на КАЖДОМ соединении). */
export function guardedLookup(lookup: typeof dnsLookup = dnsLookup, env: Env = process.env) {
  const hosts = new Set([...internalAllowList(env)].map((e) => e.slice(0, e.lastIndexOf(":"))));   // имена приёмников стенда (порт сверен при сохранении адреса)
  return (host: string, opts: { all?: boolean } | number | undefined, cb: LookupCb): void => {
    lookup(host, { all: true }, (err, list) => {
      if (err) return cb(err, "");
      const all = list as unknown as { address: string; family: number }[];
      const own = hosts.has(host.toLowerCase().replace(/\.+$/, ""));
      if (!all.length || (!own && all.some((a) => !addressAllowed(a.address)))) {
        const e = new Error("blocked_address") as NodeJS.ErrnoException;
        e.code = "EBLOCKED";
        return cb(e, "");
      }
      if (typeof opts === "object" && opts?.all) return cb(null, all);
      cb(null, all[0]!.address, all[0]!.family);
    });
  };
}

export type WebhookReply = { status: number; retryAfter?: string | null };
export type WebhookPost = (url: string, body: string, headers: Record<string, string>) => Promise<WebhookReply>;

/** Отправка по https: без перенаправлений (3xx — как сбой), срок 15 с на всё, ответ — не больше 64 КБ, DNS — `guardedLookup`. */
export const httpsPost: WebhookPost = (url, body, headers) =>
  new Promise((resolve, reject) => {
    const req = request(url, { method: "POST", headers: { ...headers, "content-length": String(Buffer.byteLength(body)) }, lookup: guardedLookup() as never, timeout: TIMEOUT_MS }, (res) => {
      let n = 0;
      res.on("data", (ch: Buffer) => {
        n += ch.length;
        if (n > READ_MAX) res.destroy();
      });
      res.on("end", () => resolve({ status: res.statusCode ?? 0, retryAfter: (res.headers["retry-after"] as string | undefined) ?? null }));
      res.on("close", () => resolve({ status: res.statusCode ?? 0, retryAfter: (res.headers["retry-after"] as string | undefined) ?? null }));
    });
    const all = setTimeout(() => req.destroy(new Error("timeout")), TIMEOUT_MS);
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", (e) => reject(e));
    req.on("close", () => clearTimeout(all));
    req.end(body);
  });

// ── адрес и секрет партнёра ──
/** Адрес вебхука и новый секрет партнёру (кабинет админа / консоль владельца). Секрет отдаётся ОДИН раз; прежний подписывает ещё 24 ч. */
export async function setWebhook(
  partnerId: string,
  url: string,
  env: Env = process.env,
  lookup: typeof dnsLookup = dnsLookup,
): Promise<{ ok: true; secret: string } | { ok: false; error: "bad_url" | "no_server_key" | "not_found" }> {
  if (!urlAllowed(url, env)) return { ok: false, error: "bad_url" };
  if (!internalAllowed(url, env) && await nameLeadsInside(new URL(url).hostname.replace(/^\[|\]$/g, "").replace(/\.+$/, ""), lookup)) return { ok: false, error: "bad_url" };
  if (!partnerId) return { ok: false, error: "not_found" };
  const secret = newWebhookSecret();
  let enc: string;
  try {
    enc = seal(secret, partnerId, env);                                  // шифр привязан к партнёру: в чужой карточке не откроется
  } catch {
    return { ok: false, error: "no_server_key" };
  }
  const r = await rows<{ id: string }>(sql`update partners set webhook_url = ${url}, webhook_secret_enc = ${enc}, webhook_secret_hint = ${hintOf(secret, 10)}, webhook_secret_at = now(),
      webhook_secret_prev_enc = webhook_secret_enc, webhook_secret_prev_until = case when webhook_secret_enc is null then null else now() + interval '24 hours' end
    where id = ${partnerId} returning id`);
  return r.length ? { ok: true, secret } : { ok: false, error: "not_found" };
}

// ── отправка ──
type Due = { id: number; event_id: string; partner_id: string; type: string; payload: unknown; attempts: number; created_at: string;
  url: string | null; enc: string | null; prev_enc: string | null; prev_live: boolean };

export type WebhookFlush = { sent: number; retried: number; failed: number; noUrl: number };

const retryAfterSec = (v: string | null | undefined, now: Date): number | null => {
  if (!v) return null;
  const n = Number(v);
  if (Number.isFinite(n) && n >= 0) return Math.min(n, 86_400);
  const t = Date.parse(v);
  return Number.isNaN(t) ? null : Math.min(Math.max(0, (t - now.getTime()) / 1000), 86_400);
};

/** Раз в минуту (таймер сигналов): созревшие сообщения — партнёрам. Строки берутся арендой (SKIP LOCKED): два запуска одно не шлют. */
export async function flushPartnerWebhooks(now = new Date(), post: WebhookPost = httpsPost, env: Env = process.env, limit = 50): Promise<WebhookFlush> {
  const r: WebhookFlush = { sent: 0, retried: 0, failed: 0, noUrl: 0 };
  if (!partnerApiOn(env as NodeJS.ProcessEnv)) return r;
  // выбор — отдельным CTE с FOR UPDATE (такой CTE считается ровно один раз): LIMIT не «размножится» при повторном проходе подзапроса
  const due = await rows<Due>(sql`with pick as (
      select id from partner_webhook_outbox where status = 'pending' and next_at <= ${now.toISOString()} order by id limit ${limit} for update skip locked),
    c as (
      update partner_webhook_outbox o set next_at = ${new Date(now.getTime() + LEASE_MS).toISOString()}
      from pick where o.id = pick.id
      returning o.id, o.event_id, o.type, o.payload, o.attempts, o.partner_id, o.created_at)
    select c.id, c.event_id, c.partner_id, c.type, c.payload, c.attempts, to_char(c.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') as created_at,
      p.webhook_url as url, p.webhook_secret_enc as enc, p.webhook_secret_prev_enc as prev_enc,
      coalesce(p.webhook_secret_prev_until > now(), false) as prev_live
    from c join partners p on p.id = c.partner_id order by c.id`);
  // «Сейчас» внутри прохода = `now` начала + сколько прошло на самом деле: проход идёт минуты, а время подписи, аренда и повтор считаются
  // от момента отправки, не от начала прохода (дыра 2, Z130). Тесты подменяют `now` и сами двигают часы (`Date`).
  const t0 = Date.now();
  const tick = (): Date => new Date(now.getTime() + (Date.now() - t0));
  const mark = (id: number, s: SQL) => db().execute(sql`update partner_webhook_outbox set ${s} where id = ${id}`);
  // Аренда ещё не законченных строк прохода (ждущих и идущих): продлеваем перед каждой отправкой, пока проход жив. Следующий минутный проход
  // не берёт чужие строки (дублей нет); оборвался проход — аренда кончается через `LEASE_MS`, и строки уходят снова.
  const unfinished = new Set<number>(due.map((d) => d.id));
  const extendLease = async () => {
    if (!unfinished.size) return;
    const ids = sql.join([...unfinished].map((i) => sql`${i}`), sql`, `);
    await db().execute(sql`update partner_webhook_outbox set next_at = ${new Date(tick().getTime() + LEASE_MS).toISOString()}
      where status = 'pending' and id in (${ids})`);
  };
  const retry = async (d: Due, err: string, waitSec?: number | null) => {
    const n = d.attempts + 1;
    if (n > BACKOFF_MIN.length) {
      r.failed++;
      return mark(d.id, sql`status = 'failed', attempts = ${n}, last_error = ${err}`);
    }
    r.retried++;
    const sec = waitSec ?? BACKOFF_MIN[n - 1]! * 60;
    return mark(d.id, sql`attempts = ${n}, last_error = ${err}, next_at = ${new Date(tick().getTime() + sec * 1000).toISOString()}`);
  };
  const one = async (d: Due): Promise<void> => {
    if (!d.url || !d.enc) {
      r.noUrl++;
      await mark(d.id, sql`status = 'no_url'`);
      return;
    }
    if (!urlAllowed(d.url, env)) {
      r.failed++;
      await mark(d.id, sql`status = 'failed', last_error = 'bad_url'`);
      return;
    }
    const secrets = [open(d.enc, d.partner_id, env), d.prev_live && d.prev_enc ? open(d.prev_enc, d.partner_id, env) : null].filter((s): s is string => !!s);
    if (!secrets.length) {
      await retry(d, "no_server_key");                                   // ключ сервера не задан или сменён без PREV — ждём, не теряем
      return;
    }
    await extendLease();
    const body = JSON.stringify({ type: d.type, timestamp: d.created_at, data: d.payload });
    const ts = Math.floor(tick().getTime() / 1000);                      // время подписи — этой отправки: получатель отклоняет старше 5 минут
    const headers = { "content-type": "application/json", "user-agent": "remont-lab-webhooks/1", "webhook-id": d.event_id,
      "webhook-timestamp": String(ts), "webhook-signature": signatureHeader(secrets, d.event_id, ts, body) };
    let reply: WebhookReply;
    try {
      reply = await post(d.url, body, headers);
    } catch (e) {
      await retry(d, e instanceof Error ? e.message.slice(0, 200) : "error");
      return;
    }
    if (reply.status >= 200 && reply.status < 300) {
      r.sent++;
      await mark(d.id, sql`status = 'sent', attempts = ${d.attempts + 1}, sent_at = ${tick().toISOString()}, last_error = null`);
    } else {
      await retry(d, `http_${reply.status}`, reply.status === 429 ? retryAfterSec(reply.retryAfter, tick()) : null);
    }
  };
  // Партнёры — параллельно (не больше PARTNERS_AT_ONCE), сообщения одного партнёра — по очереди, в порядке номеров: медленный адрес
  // одного не держит остальных, порядок событий у каждого сохраняется.
  const byPartner = new Map<string, Due[]>();
  for (const d of due) byPartner.set(d.partner_id, [...(byPartner.get(d.partner_id) ?? []), d]);
  const groups = [...byPartner.values()];
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(PARTNERS_AT_ONCE, groups.length) }, async () => {
    while (next < groups.length) {
      for (const d of groups[next++]!) {
        try {
          await one(d);
        } finally {
          unfinished.delete(d.id);
        }
      }
    }
  }));
  return r;
}
