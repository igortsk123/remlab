// Права вошедшего для кабинета (Z177 зона Б): из `LkPartner` (`lib/lk/auth.ts`, зона А) — к `lib/access/roles.ts`.
// Меню (`menu.ts`), страницы и кнопки спрашивают права ЗДЕСЬ, а не по роли. Серверные ручки решает `lib/access/guard.ts` (зона А) — это только экраны.

import { redirect } from "next/navigation";
import { homeOf, permsOf, type ActorLite, type Perm } from "@/lib/access/roles";
import { requirePartner, type LkPartner } from "@/lib/lk/auth";

export const actorLiteOf = (p: LkPartner): ActorLite => ({ role: p.staffRole, staffId: p.staffId, canTry: p.canTry, canApi: p.canApi, readOnly: p.stopped });
export const permsOfPartner = (p: LkPartner): Perm[] => permsOf(actorLiteOf(p));

/** Нет ни одного нужного права → куда вести: туда, где у человека есть права (`homeOf`). */
export const homeOfPartner = (p: LkPartner): string => homeOf(actorLiteOf(p));

/** Язык из `?lang=`: только ru или en (первое значение, если их несколько), всё остальное — null. */
export const langOfParam = (v: unknown): "ru" | "en" | null => {
  const x = Array.isArray(v) ? v[0] : v;
  return x === "en" || x === "ru" ? x : null;
};

/** «Дом» с выбранным языком: только `/try` понимает `?lang=` (кабинет языка не имеет); иначе адрес как есть. */
export const homeWithLang = (home: string, lang?: unknown): string => {
  const l = langOfParam(lang);
  return home === "/try" && l ? `/try?lang=${l}` : home;
};

/**
 * Страница кабинета с правом: не вошёл — на вход; остановленную компанию — на «Задания» (кроме страниц `readStopped`: чтение готового);
 * нет ни одного из `need` — на свой «дом» (с `?lang=` из `opts.lang`, если «дом» — /try). Возвращает вошедшего.
 */
export async function requireLkPerm(need: readonly Perm[], opts: { readStopped?: boolean; lang?: unknown } = {}): Promise<LkPartner> {
  const p = await requirePartner(true);
  if (p.stopped && !opts.readStopped) redirect("/lk/zadaniya");
  const perms = permsOfPartner(p);
  if (!need.some((x) => perms.includes(x))) redirect(homeWithLang(homeOfPartner(p), opts.lang));   // язык из ?lang= не теряется по дороге на /try (Z545-s3, находка 2б)
  return p;
}
