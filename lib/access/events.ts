// События доступа (Z177 зона А, kontrakt-A § 6; список имён — kontrakt-z § 80): `login.success`, `api_key.created`, `api_key.revoked`, `perm_code.revoked`.
// Запись — общая `lib/admin/audit.ts:auditInsert` (a3, Z130: в каждой строке «кто сделал»). Пока у зоны З нет `lib/usage/emit.ts:usageEvent`, пишем в журнал «Админ» (`admin_audit_log`, как остальные действия кабинета) — с тем же именем события.
// Когда `usageEvent` появится — заменить тело одной строкой (сигнатура та же). Сотрудники: `lk.staff.add` / `lk.staff.change` пишет `lib/lk/company.ts`
// (З читает их как `staff.created` / `staff.changed` / `staff.disabled`). Телефон и код в событие не кладём. Сбой записи действие не ломает.

import { auditInsert } from "@/lib/admin/audit";
import { rows } from "@/lib/trial/sql";

export type AccessEventName = "login.success" | "api_key.created" | "api_key.revoked" | "perm_code.revoked";
/** `actor` — кто сделал (колонка `admin_audit_log.actor`, правило Z130): `lkStaffActor(id)` или `ACTOR_OWNER`. `staffId` — о каком сотруднике событие. */
export type AccessEventFields = { partnerId: string; actor: string; staffId?: number | null; detail?: Record<string, unknown> };

/** «Кто сделал» для сотрудника кабинета — одна строка на кабинет (`lib/lk/company.ts` берёт её же): «кабинет: сотрудник N». */
export const lkStaffActor = (staffId: number): string => `кабинет: сотрудник ${staffId}`;
/** Действие владельца («Админ»), когда маски телефона под рукой нет. */
export const ACTOR_OWNER = "админ";
/** Вызвавший не назвал себя (старый вызов без `by`) — строка всё равно не безымянная. */
export const ACTOR_LK = "кабинет";

export async function accessEvent(name: AccessEventName, f: AccessEventFields): Promise<void> {
  try {
    await rows(auditInsert(name, f.partnerId, { staffId: f.staffId ?? null, ...(f.detail ?? {}) }, f.actor));
  } catch {
    /* журнал — не условие действия */
  }
}
