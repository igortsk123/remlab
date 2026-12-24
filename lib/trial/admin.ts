// Админ: все загрузки /try — дата, статус, активирована ли, ссылка покупателя, IP и браузер загрузки и подтверждения; ссылка агента — по одной,
// кнопкой, каждый просмотр — в журнал (T-20261223-admin-klyuchi, план п. 2; владелец ✅336 — доступ админа внутри ЛК партнёра).
// Договор с экраном ЛК (рабочий 6) — `remlab-logs/T-20261223-admin-klyuchi/kontrakt-ruchki.md`; ручки — `app/api/admin/v1/uploads/**`.
// Вход: `Authorization: Bearer rl_admin_…`; на сервере — только sha256 ключа (`TRIAL_ADMIN_KEY_HASH`). Нет переменной — ручек нет (404).
// Список — живые задания и записи журнала уже удалённых заданий (журнал живёт 365 дней, задание — около 30).

import { createHash } from "node:crypto";
import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { safeEqual } from "@/lib/safe-equal";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { keyBoxOn, openEditKey } from "@/lib/trial/key-box";
import { accessLogOn, logAccess, type Seen } from "@/lib/trial/access-log";
import { rows } from "@/lib/trial/sql";
import { TOKEN_RE } from "@/lib/token";

type Env = Record<string, string | undefined>;

export const ADMIN_KEY_RE = /^rl_admin_[A-Za-z0-9_-]{43}$/;
const HASH_RE = /^[0-9a-f]{64}$/;
export const IP_Q_RE = /^[0-9a-fA-F.:]{1,45}$/;
export const LIST_MAX = 200;
export const CSV_MAX = 5000;

export const adminKeyHash = (key: string): string => createHash("sha256").update(key, "utf8").digest("hex");

/** Админ ли: ключ нужного вида в `Authorization: Bearer` и его sha256 — `TRIAL_ADMIN_KEY_HASH`. Нет переменной — никто. */
export function isAdmin(h: Headers, env: Env = process.env): boolean {
  const want = (env.TRIAL_ADMIN_KEY_HASH ?? "").trim().toLowerCase();
  if (!HASH_RE.test(want)) return false;
  const m = /^Bearer (\S+)$/.exec(h.get("authorization") ?? "");
  return !!m && ADMIN_KEY_RE.test(m[1]!) && safeEqual(adminKeyHash(m[1]!), want);
}

export type Side = { ip: string | null; ua: string | null; at: string } | null;
export type AdminRow = {
  id: string; source: "try" | "partner"; createdAt: string | null; status: string;
  activated: boolean; activatedAt: string | null; buyerUrl: string | null;
  agentLink: "saved" | "not_saved" | "gone"; upload: Side; confirm: Side;
};
export type ListIn = { active: boolean; ip: string | null; limit: number; before: { at: string; id: string } | null };

/** Курсор страницы: время создания последней строки С МИКРОСЕКУНДАМИ (как в базе) и её номер, base64url. Битый — null.
 *  Время до миллисекунд (`toISOString`) нельзя: строка из той же миллисекунды выпала бы со следующей страницы. */
const CUR_AT_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/;
export const cursorOf = (r: { at: string; id: string }): string => Buffer.from(`${r.at}|${r.id}`, "utf8").toString("base64url");
export function parseCursor(s: string): { at: string; id: string } | null {
  const [at, id, ...rest] = Buffer.from(s, "base64url").toString("utf8").split("|");
  if (rest.length || !id || !TOKEN_RE.test(id) || !at || !CUR_AT_RE.test(at) || Number.isNaN(Date.parse(at))) return null;
  return { at, id };
}

type Raw = {
  id: string; created_at: Date | null; cur_at: string | null; status: string; saved: boolean; alive: boolean; activated_at: Date | null;
  up_ip: string | null; up_ua: string | null; up_at: Date | null; cf_ip: string | null; cf_ua: string | null; cf_at: Date | null;
};
const iso = (d: Date | string | null): string | null => (d === null ? null : new Date(d).toISOString());
const side = (ip: string | null, ua: string | null, at: Date | null): Side => (at === null ? null : { ip, ua, at: iso(at)! });

function toRow(r: Raw): AdminRow {
  const live = r.alive && r.status !== "expired";
  return {
    id: r.id, source: "try", createdAt: iso(r.created_at), status: r.alive ? r.status : "deleted",
    activated: r.activated_at !== null, activatedAt: iso(r.activated_at),
    buyerUrl: live ? `/try/${r.id}` : null,
    agentLink: !live ? "gone" : r.saved ? "saved" : "not_saved",
    upload: side(r.up_ip, r.up_ua, r.up_at), confirm: side(r.cf_ip, r.cf_ua, r.cf_at),
  };
}

// Первая загрузка и первое подтверждение из журнала; подтверждение живого задания — и по строке пересборки (запись IP могла быть выключена).
// `source` — 'try': заданий партнёров в этой ветке нет; после слияния API партнёров — по `partner_id` (договор, поле `source`).
const BASE = sql`with ev as (
    select job_id,
      min(at) filter (where event = 'upload') as up_at,
      (array_agg(ip order by at, id) filter (where event = 'upload'))[1] as up_ip,
      (array_agg(user_agent order by at, id) filter (where event = 'upload'))[1] as up_ua,
      min(at) filter (where event = 'confirm') as cf_at,
      (array_agg(ip order by at, id) filter (where event = 'confirm'))[1] as cf_ip,
      (array_agg(user_agent order by at, id) filter (where event = 'confirm'))[1] as cf_ua
    from trial_access_log where event in ('upload', 'confirm') group by job_id
  ), conf as (
    select job_id, min(created_at) as at from trial_rebuilds where kind = 'edit' and progress @> '{"confirm": true}'::jsonb group by job_id
  ), u as (
    select coalesce(j.id, ev.job_id) as id, coalesce(j.created_at, ev.up_at, ev.cf_at) as created_at, coalesce(j.status, 'deleted') as status,
      j.edit_key_enc is not null as saved, j.id is not null as alive, coalesce(conf.at, ev.cf_at) as activated_at,
      ev.up_ip, ev.up_ua, ev.up_at, ev.cf_ip, ev.cf_ua, ev.cf_at
    from trial_jobs j full join ev on ev.job_id = j.id left join conf on conf.job_id = coalesce(j.id, ev.job_id)
  )
  select *, to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') as cur_at from u`;

/** Страница списка (новые сверху) и курсор следующей; `limit` — уже проверенный 1…LIST_MAX. */
export async function listUploads(inp: ListIn): Promise<{ items: AdminRow[]; next: string | null }> {
  const where: SQL[] = [sql`true`];
  if (inp.active) where.push(sql`activated_at is not null`);
  if (inp.ip) where.push(sql`(up_ip like ${inp.ip + "%"} or cf_ip like ${inp.ip + "%"})`);   // IP_Q_RE: в строке нет % и _
  if (inp.before) where.push(sql`(created_at, id) < (${inp.before.at}::timestamptz, ${inp.before.id})`);
  const raw = await rows<Raw>(sql`${BASE} where ${sql.join(where, sql` and `)} order by created_at desc nulls last, id desc limit ${inp.limit + 1}`);
  const items = raw.slice(0, inp.limit).map(toRow);
  const last = raw[inp.limit - 1];
  return { items, next: raw.length > inp.limit && last?.cur_at ? cursorOf({ at: last.cur_at, id: last.id }) : null };
}

export const adminFlags = (env: Env = process.env) => ({ keysReadable: keyBoxOn(env), accessLog: accessLogOn(env) });

export type Reveal = { ok: true; agentUrl: string } | { ok: false; status: 404 | 409 | 410 | 503; error: string };

/** Ссылка агента одного задания. Каждый вызов по существующему заданию — строка `key_view` в журнале (IP и браузер админа). */
export async function revealAgentLink(id: string, admin: Seen, env: Env = process.env): Promise<Reveal> {
  return db().transaction(async (tx): Promise<Reveal> => {
    const [j] = (await tx.execute(sql`select status, edit_key_enc, edit_key_hash, coalesce(result_expires_at < now(), false) as past_term
      from trial_jobs where id = ${id}`)) as unknown as { status: string; edit_key_enc: string | null; edit_key_hash: string | null; past_term: boolean }[];
    if (!j) return { ok: false, status: 404, error: "not_found" };
    await logAccess(tx, id, "key_view", admin);
    if (j.status === "expired" || j.past_term) return { ok: false, status: 410, error: "gone" };
    if (!j.edit_key_enc) return { ok: false, status: 409, error: "not_saved" };
    const key = openEditKey(id, j.edit_key_enc, env);
    // ключ сверяется с отпечатком: отдаём только ту ссылку, что действительно открывает правку
    if (key === null || !editKeyMatches(key, j.edit_key_hash)) return { ok: false, status: 503, error: "no_secret" };
    return { ok: true, agentUrl: `/try/${id}?k=${key}` };
  });
}

// ── выгрузка для Excel ──────────────────────────────────────────────────────────────────────────────────────────────
const CSV_HEAD = ["Загружено", "Номер", "Откуда", "Статус", "Активирована", "Когда активирована", "Ссылка покупателя", "Ссылка агента",
  "IP загрузки", "Браузер загрузки", "IP подтверждения", "Браузер подтверждения"];
const LINK_RU = { saved: "сохранена", not_saved: "не сохранялась (до 23.12)", gone: "нет — задание истекло" } as const;

/** Ячейка CSV: в кавычках; формулы (`= + - @`, таб, перевод строки в начале) обезврежены апострофом — Excel их не исполнит. */
export function csvCell(v: string | null): string {
  const s = v ?? "";
  const safe = /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
  return `"${safe.replace(/"/g, '""')}"`;
}

export function toCsv(items: AdminRow[], origin: string): string {
  const lines = [CSV_HEAD.map(csvCell).join(";")];
  for (const r of items) {
    lines.push([r.createdAt, r.id, r.source === "try" ? "/try" : "партнёр", r.status, r.activated ? "да" : "нет", r.activatedAt,
      r.buyerUrl ? origin + r.buyerUrl : null, LINK_RU[r.agentLink], r.upload?.ip ?? null, r.upload?.ua ?? null,
      r.confirm?.ip ?? null, r.confirm?.ua ?? null].map(csvCell).join(";"));
  }
  return "\uFEFF" + lines.join("\r\n") + "\r\n";
}
