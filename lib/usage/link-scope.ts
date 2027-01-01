// Свои ссылки и ссылки отдела (план Астры №088, T-20261231-astra-plan-lk, § 2.4 «Ссылки покупателей — свои или отдел» и M9d/M15).
// Один вопрос: какие строки списка ссылок видит менеджер и из каких строк считаются итоговые числа над списком.
// Главное правило приёмки: флаг «просмотр отдела» меняет И строки, И итоговые числа — итоги всегда считаются по тем же строкам, что показаны,
// отдельным проходом по всем ссылкам их считать нельзя (иначе менеджер без флага увидит по итогам чужие цифры).
// Чистая функция: базу не читает; ссылки и их числа даёт вызывающий, принадлежность — `lib/usage/link-owner.ts` (автор и получатель отдельно),
// права и флаг — `contracts/lk-manager.ts` (матрица менеджера).
// «Отдел» — все ссылки ТОЙ ЖЕ компании, получателем отчёта которых она является. Ссылки другой компании, личные ссылки человека и ссылки
// без владельца менеджеру не видны ни с каким флагом (они видны только владельцу в Админе).

import { linkScopeOf, managerCan, type LinkScope, type ManagerFlags } from "@/contracts/lk-manager";
import { inRecipientReport, isOwnLinkOfStaff, type LinkOwner } from "@/lib/usage/link-owner";

/** Кто смотрит список: сотрудник-менеджер своей компании и его флаг. `managerId` — номер в старой таблице `managers` (если у сотрудника есть запись). */
export type ScopeViewer = {
  companyId: string;
  staffId: string;
  managerId: string | null;
  flags: ManagerFlags;
};

/** Числа по одной ссылке. Исход сделки считается отдельно от переходов в магазин: переход в магазин — ещё не покупка. */
export type LinkMetrics = { visits: number; picks: number; shopClicks: number };

/** Одна строка списка ссылок на входе: номер, принадлежность (из `resolveLinkOwner`), числа и последний исход, отмеченный менеджером. */
export type LinkRow = {
  id: string;
  owner: LinkOwner;
  metrics: LinkMetrics;
  outcome: string | null;
};

/** Чья ссылка для этого зрителя: своя или коллеги по отделу. */
export type LinkRelation = "own" | "team";

/** Строка на выходе: то же, что на входе, плюс «своя/отдела» и можно ли менять исход (только у своей — § 2.4 «Исход ссылки — Свои»). */
export type ScopedRow = LinkRow & { relation: LinkRelation; canOutcome: boolean };

/** Итоговые числа над списком. Посчитаны из показанных строк и больше ниоткуда. */
export type LinkTotals = {
  links: number;
  visits: number;
  picks: number;
  shopClicks: number;
  /** Сколько ссылок с каждым исходом; ссылки без отметки — в `noOutcome`. */
  byOutcome: Record<string, number>;
  noOutcome: number;
};

export type ScopedLinks = { scope: LinkScope; rows: ScopedRow[]; totals: LinkTotals };

/** Номер менеджера старой отправки совпал: автор — менеджер этой же компании (связи с сотрудником нет), а зритель — этот менеджер. */
function isOwnLinkOfManager(o: LinkOwner, v: ScopeViewer): boolean {
  return o.ok && o.author.kind === "manager" && v.managerId !== null && o.author.managerId === v.managerId && o.author.companyId === v.companyId;
}

/**
 * Отношение ссылки к зрителю, либо `null` — ссылка ему не видна.
 * Сначала компания: ссылка не из отчёта компании зрителя не видна вообще, даже «своя» по номеру (тот же номер сотрудника в другой компании — чужой человек).
 * Потом «своя»: автор — этот сотрудник или этот менеджер. Потом «отдела»: только с флагом «просмотр отдела».
 */
export function relationOf(viewer: ScopeViewer, owner: LinkOwner): LinkRelation | null {
  if (!inRecipientReport(owner, { kind: "company", companyId: viewer.companyId })) return null;
  if (managerCan(viewer.flags, "links.view.own") && (isOwnLinkOfStaff(owner, { staffId: viewer.staffId, companyId: viewer.companyId }) || isOwnLinkOfManager(owner, viewer))) return "own";
  return managerCan(viewer.flags, "links.view.team") ? "team" : null;
}

/** Итоги по строкам — единственное место, где они считаются. */
export function totalsOf(rows: readonly LinkRow[]): LinkTotals {
  const t: LinkTotals = { links: 0, visits: 0, picks: 0, shopClicks: 0, byOutcome: {}, noOutcome: 0 };
  for (const r of rows) {
    t.links += 1;
    t.visits += r.metrics.visits;
    t.picks += r.metrics.picks;
    t.shopClicks += r.metrics.shopClicks;
    if (r.outcome === null) t.noOutcome += 1;
    else t.byOutcome[r.outcome] = (t.byOutcome[r.outcome] ?? 0) + 1;
  }
  return t;
}

/** Список ссылок для зрителя: отобранные строки (порядок входа сохранён) и итоги по ним. */
export function scopeLinks(viewer: ScopeViewer, all: readonly LinkRow[]): ScopedLinks {
  const rows: ScopedRow[] = [];
  for (const r of all) {
    const relation = relationOf(viewer, r.owner);
    if (relation === null) continue;
    rows.push({ ...r, relation, canOutcome: relation === "own" && managerCan(viewer.flags, "links.outcome.own") });
  }
  return { scope: linkScopeOf(viewer.flags), rows, totals: totalsOf(rows) };
}
