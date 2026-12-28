// Права вошедшего для кабинета (Z177 зона Б): из `LkPartner` (`lib/lk/auth.ts`, зона А) — к `lib/access/roles.ts`.
// Меню (`menu.ts`), страницы и кнопки спрашивают права ЗДЕСЬ, а не по роли. Серверные ручки решает `lib/access/guard.ts` (зона А) — это только экраны.

import { redirect } from "next/navigation";
import { homeOf, permsOf, type ActorLite, type Perm } from "@/lib/access/roles";
import { requirePartner, type LkPartner } from "@/lib/lk/auth";

export const actorLiteOf = (p: LkPartner): ActorLite => ({ role: p.staffRole, staffId: p.staffId, canTry: p.canTry, canApi: p.canApi, readOnly: p.stopped });
export const permsOfPartner = (p: LkPartner): Perm[] => permsOf(actorLiteOf(p));

/** Нет ни одного нужного права → куда вести: туда, где у человека есть права (`homeOf`). */
export const homeOfPartner = (p: LkPartner): string => homeOf(actorLiteOf(p));

/**
 * Страница кабинета с правом: не вошёл — на вход; остановленную компанию — на «Задания» (кроме страниц `readStopped`: чтение готового);
 * нет ни одного из `need` — на свой «дом». Возвращает вошедшего.
 */
export async function requireLkPerm(need: readonly Perm[], opts: { readStopped?: boolean } = {}): Promise<LkPartner> {
  const p = await requirePartner(true);
  if (p.stopped && !opts.readStopped) redirect("/lk/zadaniya");
  const perms = permsOfPartner(p);
  if (!need.some((x) => perms.includes(x))) redirect(homeOfPartner(p));
  return p;
}
