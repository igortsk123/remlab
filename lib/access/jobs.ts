// Задания компании глазами действующего (Z177 зона А, kontrakt-A § 4): какие строки ему видны (`jobScopeSql`) и можно ли открыть/править одно (`jobAccess`).
// Админ и бухгалтер видят все задания компании, агент — только созданные им (`trial_jobs.created_by_staff_id`). Править: админ — любое, агент — своё, бухгалтер — нет.
// Чужая компания и несуществующее задание — одинаково 404 (по ответу не узнать, что такое задание есть); своё, но не по правам — 403.
// Решения директора №2: права проверяются при КАЖДОЙ правке (п. 2) — и по сессии (`jobAccess`), и по ссылке правки без входа (`linkEditAllowed`, зовёт /try, зона Г);
// старые задания кабинета (`legacy`, п. 3) правятся только из сессии кабинета компании; остановленная компания — только чтение (п. 8).

import { sql, type SQL } from "drizzle-orm";
import type { Actor } from "@/lib/access/actor";
import { can, canView, type ActorLite, type StaffRole } from "@/lib/access/roles";
import { rows } from "@/lib/trial/sql";

export type JobChannel = "api" | "lk" | "try" | "public";
export type JobRef = { id: string; partnerId: string; createdBy: number | null; channel: JobChannel | null; legacy: boolean };

/** Условие на `trial_jobs` (без алиаса: колонки по имени; с алиасом — `jobScopeSql(a, "j")`). Вставлять в `where … and ${jobScopeSql(a)}`. */
export function jobScopeSql(a: Pick<Actor, "partnerId"> & ActorLite, alias?: string): SQL {
  const col = (c: string) => sql.raw(alias ? `${alias}.${c}` : c);
  if (can(a, "plans.view.all")) return sql`${col("partner_id")} = ${a.partnerId}`;
  if (can(a, "plans.view.own") && a.staffId !== null) return sql`(${col("partner_id")} = ${a.partnerId} and ${col("created_by_staff_id")} = ${a.staffId})`;
  return sql`false`;
}

/** Задание по id и решение: `need` — смотреть или править. */
/** Отказ: 404 `not_found` (нет или чужая компания), 403 `company_stopped` (остановленная компания правит, Р2), 403 `forbidden_perm` (остальное). */
export type JobDenied = { ok: false; status: 403 | 404; error: "not_found" | "company_stopped" | "forbidden_perm" };

export async function jobAccess(a: Actor, jobId: string, need: "view" | "edit"): Promise<{ ok: true; job: JobRef } | JobDenied> {
  if (!/^[A-Za-z0-9_-]{6,64}$/.test(jobId)) return { ok: false, status: 404, error: "not_found" };
  const [r] = await rows<{ id: string; partner_id: string | null; created_by_staff_id: string | null; source_channel: JobChannel | null; legacy: boolean }>(sql`
    select id, partner_id, created_by_staff_id, source_channel, legacy from trial_jobs where id = ${jobId}`);
  if (!r || r.partner_id !== a.partnerId) return { ok: false, status: 404, error: "not_found" };
  const job: JobRef = { id: r.id, partnerId: r.partner_id, createdBy: r.created_by_staff_id === null ? null : Number(r.created_by_staff_id), channel: r.source_channel, legacy: r.legacy };
  if (need === "edit" && a.readOnly) return { ok: false, status: 403, error: "company_stopped" };
  if (need === "edit" && job.legacy && a.via !== "session") return { ok: false, status: 403, error: "forbidden_perm" };
  const ok = need === "edit" ? can(a, "plans.edit", job) : canView(a, job);
  return ok ? { ok: true, job } : { ok: false, status: 403, error: "forbidden_perm" };
}

export type LinkEdit = { ok: true } | { ok: false; reason: "legacy" | "company_stopped" | "author_off" };

/** Правка по ссылке правки (`k`) без входа — на КАЖДУЮ правку (решения №2, п. 2). Задание не партнёра (публичный /try) — да, правил тут нет.
 *  Старое задание кабинета — нет (только из сессии); компания остановлена — нет; автор-сотрудник остановлен или больше не может править — нет;
 *  задание ключа компании — да, пока компания работает. Несуществующее — `ok: true` не даём: `author_off` (вызывающий и так ответит 404 по своей проверке ключа). */
export async function linkEditAllowed(jobId: string): Promise<LinkEdit> {
  const [r] = await rows<{ partner_id: string | null; legacy: boolean; stopped: boolean | null; by: string | null; role: StaffRole | null; active: boolean | null;
    can_try: boolean | null; can_api: boolean | null }>(sql`
    select j.partner_id, j.legacy, p.stopped, j.created_by_staff_id as by, s.role, s.active, s.can_try, s.can_api
    from trial_jobs j left join partners p on p.id = j.partner_id left join partner_staff s on s.id = j.created_by_staff_id where j.id = ${jobId}`);
  if (!r) return { ok: false, reason: "author_off" };
  if (r.partner_id === null) return { ok: true };
  if (r.legacy) return { ok: false, reason: "legacy" };
  if (r.stopped !== false) return { ok: false, reason: "company_stopped" };
  if (r.by === null) return { ok: true };
  if (!r.active || !r.role) return { ok: false, reason: "author_off" };
  const author: ActorLite = { role: r.role, staffId: Number(r.by), canTry: Boolean(r.can_try), canApi: Boolean(r.can_api) };
  return can(author, "plans.edit", { createdBy: Number(r.by) }) ? { ok: true } : { ok: false, reason: "author_off" };
}
