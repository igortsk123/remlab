// Контракт «матрица менеджера по продажам» (план Астры № 058, § 2.4 «Роли и права» — `T-20261231-astra-plan-lk/otvet.md`).
// Только описание: роль в базе, меню и серверные ручки подключают задачи 059–060 и 943–950. Здесь решается одно — что менеджеру можно и что нельзя.
// Менеджер ведёт ссылки покупателей: свои или (с флагом «просмотр отдела») ещё и ссылки отдела; исход отмечает только у своих. Денег компании не видит.

import { z } from "zod";

/** Права менеджера — только про ссылки. Названия из плана Астры § 2.4 «Предлагаемые новые права». */
export const MANAGER_BASE_PERMS = ["links.view.own", "links.create", "links.outcome.own"] as const;
/** Права, которые менеджер получает только с флагом «просмотр отдела» (`view_dept`). */
export const MANAGER_DEPT_PERMS = ["links.view.team"] as const;
/** Все права, которые менеджер вообще может иметь. Любое другое значение схема отклоняет. */
export const MANAGER_ALL_PERMS = [...MANAGER_BASE_PERMS, ...MANAGER_DEPT_PERMS] as const;
export type ManagerPerm = (typeof MANAGER_ALL_PERMS)[number];

/**
 * Права, которых у менеджера нет ни с каким флагом: деньги компании и всё, что даёт бухгалтер или админ.
 * Среди них все финансовые права из таблицы § 2.4 (счета, лимит, подписка, возврат, акт, доход) и подключение сайта.
 * Это защита от повторения «менеджер = бухгалтер через старое представление роли» (`legacyRole` в `lib/lk/auth.ts` отдаёт бухгалтера любой роли кроме admin).
 */
export const MANAGER_NEVER_PERMS = [
  "finance.view", "finance.invoice", "balance.can_generate",
  "commission.view", "incentive.manage",
  "integration.view", "integration.check",
  "company.manage", "staff.manage", "keys.company",
  "plans.create.try", "plans.create.lk", "plans.create.api", "plans.view.all", "plans.view.own", "plans.edit", "plans.extend", "plans.revoke",
  "docs.view",
] as const;

/** Что настроено у конкретного менеджера: единственный флаг. */
export const managerFlags = z.object({ view_dept: z.boolean() });
export type ManagerFlags = z.infer<typeof managerFlags>;

/** Чьи ссылки менеджер видит: только свои или ещё и отдела. */
export type LinkScope = "own" | "team";

/** Права менеджера с данным флагом. Порядок стабильный: сначала базовые, потом отдел. */
export function managerPerms(flags: ManagerFlags): ManagerPerm[] {
  return flags.view_dept ? [...MANAGER_BASE_PERMS, ...MANAGER_DEPT_PERMS] : [...MANAGER_BASE_PERMS];
}

/** Чьи ссылки показывать менеджеру в списке и в итоговых числах. */
export function linkScopeOf(flags: ManagerFlags): LinkScope {
  return flags.view_dept ? "team" : "own";
}

/** Может ли менеджер с этим флагом сделать действие. Незнакомое право — всегда «нет». */
export function managerCan(flags: ManagerFlags, perm: string): boolean {
  return (managerPerms(flags) as string[]).includes(perm);
}

/**
 * Решение по конкретной ссылке: просмотр и исход.
 * Исход меняется только у своей ссылки, даже если отдел виден (§ 2.4: «Исход ссылки — Свои»).
 */
export function linkAccess(flags: ManagerFlags, managerId: number, link: { managerId: number | null }): { view: boolean; outcome: boolean } {
  const own = link.managerId !== null && link.managerId === managerId;
  return {
    view: own ? managerCan(flags, "links.view.own") : managerCan(flags, "links.view.team"),
    outcome: own && managerCan(flags, "links.outcome.own"),
  };
}

/** Описание матрицы для сверки с серверным ответом: роль, флаг и итоговый набор прав. */
export const managerMatrix = z.object({
  role: z.literal("manager"),
  view_dept: z.boolean(),
  perms: z.array(z.enum(MANAGER_ALL_PERMS)),
});
export type ManagerMatrix = z.infer<typeof managerMatrix>;

export function managerMatrixOf(flags: ManagerFlags): ManagerMatrix {
  return managerMatrix.parse({ role: "manager", view_dept: flags.view_dept, perms: managerPerms(flags) });
}
