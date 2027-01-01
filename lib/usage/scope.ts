// Чьи задания видит отчёт (Z177, зона З). Права решает зона А (`lib/access/**`, `jobScopeSql(actor)`): пока она не влита, область строится из сессии кабинета
// (`lib/lk/auth.ts`) здесь же, и при слиянии заменяется одной функцией `scopeOf`. Параметр «компания» из запроса не принимается никогда.

import { sql, type SQL } from "drizzle-orm";

export type UsageRole = "admin" | "accountant" | "agent";
export type UsageActor = { partnerId: string; staffId: number; role: UsageRole };
export type TestMode = "real" | "test" | "all";

/** Вид отчёта по НАСТОЯЩЕЙ роли сотрудника (`LkPartner.staffRole`, не старому `role`: там агент и любой новый тип выглядят «бухгалтером» и получили бы вид бухгалтера).
 *  Широкий вид (вся компания, остаток пакета, итоги по агентам) — только admin и accountant; любая другая роль, в том числе ещё не заведённая, получает самый узкий — «agent»:
 *  только свои задания, без остатка пакета и списка сотрудников (Z4231). */
export const usageRoleOf = (staffRole: string | null | undefined): UsageRole =>
  staffRole === "admin" || staffRole === "accountant" ? staffRole : "agent";

export type Scope = {
  /** undefined — все компании (только владелец); null — задания без компании. */
  partnerId?: string | null;
  /** Только задания этого сотрудника (агент видит своё). */
  staffId?: number | null;
  /** real — без тестовых; test — только тестовые; all — все. */
  test: TestMode;
  /** Считать тестовыми и задания компаний в режиме «тест» (для владельца; кабинет компании в этом режиме работает как обычный). */
  partnerModeIsTest?: boolean;
};

export type Win = { from: Date; to: Date };

export const MAX_WINDOW_DAYS = 92;

/** Область партнёрского отчёта по сессии: администратор и бухгалтер — вся компания, агент — только свои задания. */
export function scopeOf(a: UsageActor, staffFilter?: number | null): Scope {
  if (a.role === "agent") return { partnerId: a.partnerId, staffId: a.staffId, test: "real" };
  return { partnerId: a.partnerId, staffId: staffFilter ?? undefined, test: "real" };
}

/** Окно отчёта: по умолчанию 30 дней до сейчас; не больше 92; `to` не раньше `from`. */
export function windowOf(fromIso: string | null | undefined, toIso: string | null | undefined, now = new Date()): Win {
  const day = (s: string | null | undefined) => (s && /^\d{4}-\d{2}-\d{2}$/.test(s) ? new Date(`${s}T00:00:00Z`) : null);
  const to0 = day(toIso);
  const to = to0 ? new Date(Math.min(to0.getTime() + 86_400_000, now.getTime() + 86_400_000)) : new Date(now.getTime() + 1);
  const from0 = day(fromIso) ?? new Date(to.getTime() - 30 * 86_400_000);
  const from = new Date(Math.max(from0.getTime(), to.getTime() - MAX_WINDOW_DAYS * 86_400_000));
  return from.getTime() < to.getTime() ? { from, to } : { from: new Date(to.getTime() - 86_400_000), to };
}

/** ОБЩИЙ фильтр «тестовых» для всех запросов отчётов (задания, события, дневная сводка): `isTest` — признак записи, `partnerMode` — режим компании записи
 *  (учитывается только у владельца: `partnerModeIsTest`). null — условия нет (считаем всё). Один источник правды: отчёты не пишут своё условие. */
export function testWhere(s: Scope, isTest: SQL, partnerMode: SQL): SQL | null {
  if (s.test === "all") return null;
  const t = s.partnerModeIsTest ? sql`(${isTest} or coalesce(${partnerMode} = 'test', false))` : isTest;
  return s.test === "test" ? t : sql`not ${t}`;
}

/** Строка условия по заданиям `jb` (представление `usage_jobs_v`, алиас `v`; `p` — партнёры): компания, сотрудник, тест, окно по `created_at`. */
export function scopeWhere(s: Scope, w: Win): SQL {
  const parts: SQL[] = [sql`v.created_at >= ${w.from.toISOString()}::timestamptz and v.created_at < ${w.to.toISOString()}::timestamptz`];
  if (s.partnerId === null) parts.push(sql`v.partner_id is null`);
  else if (s.partnerId !== undefined) parts.push(sql`v.partner_id = ${s.partnerId}`);
  if (s.staffId !== undefined && s.staffId !== null) parts.push(sql`v.staff_id = ${s.staffId}`);
  const tw = testWhere(s, sql`v.is_test`, sql`p.mode`);
  if (tw) parts.push(tw);
  return sql.join(parts, sql` and `);
}
