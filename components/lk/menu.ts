// Пункты бокового меню ЛК и «Админ» (макет, кадр 7). Один список на ПК (боковое меню) и телефон (чипы + выезжающее меню).
// Пункты ЛК партнёра появятся вместе со своими страницами; владелец видит их в одном меню с «Админ» (владелец TG 5027).

import type { ComponentType, SVGProps } from "react";
import type { Perm } from "@/lib/access/roles";
import { BookOpen01, Building07, CheckVerified02, ClockRewind, CodeSnippet02, Cube01, Eye, File05, Key01, List, Repeat01, Scissors01, ShoppingBag01, Speedometer02, Table, UserPlus01, Users01 } from "@untitledui/icons";

export type MenuIcon = ComponentType<SVGProps<SVGSVGElement>>;
export type MenuItem = {
  href: string; label: string; icon: MenuIcon;
  /** Пункт виден, если у вошедшего есть ХОТЯ БЫ ОДНО из этих прав (`lib/access/roles.ts`, Z177): меню строится из `permsOf`, а не из роли. */
  need?: readonly Perm[];
  /** Открыт остановленной компании (только чтение готового, решения директора №2 п. 8): пока — «Задания» и «Отчёт». */
  readOnlyOk?: boolean;
  /** Внешняя страница со своим входом (`/lab/*`: ключ проверяющего): открывается в новой вкладке, встроить нельзя. */
  external?: boolean;
  /** Подпись под названием (у внешних: чем откроется). */
  hint?: string;
  /** Страница конвейера `/lab/*`, открытая внутри рамки «Админ» (Z177-q24): обычная ссылка с подсветкой; в общую полосу телефона на `/admin/*` не идёт
   *  (там полоса прежняя), на самих `/lab/*` — полоса группы «Каталог» (`LkShell stripSection`). */
  lab?: boolean;
};
export type MenuSection = { title?: string; items: MenuItem[] };

export const LK_ITEMS: MenuItem[] = [
  { href: "/lk/zadaniya", label: "Задания", icon: List, need: ["plans.view.all", "plans.view.own"], readOnlyOk: true },
  { href: "/lk/klyuchi", label: "Подключение сайта", icon: Key01, need: ["keys.company"] },
  { href: "/lk/kompaniya", label: "Компания", icon: Building07, need: ["company.manage", "staff.manage"] },
  { href: "/lk/limit", label: "Лимит", icon: Speedometer02, need: ["finance.view"], readOnlyOk: true },
  { href: "/lk/istoriya", label: "История", icon: ClockRewind, need: ["finance.view"], readOnlyOk: true },
  { href: "/lk/otchet", label: "Отчёт", icon: Table, need: ["finance.view"], readOnlyOk: true },
  { href: "/lk/podpiska", label: "Подписка", icon: Repeat01, need: ["finance.view"], readOnlyOk: true },
  { href: "/lk/dokumentaciya", label: "Инструкция для программиста", icon: BookOpen01, need: ["docs.view"] },
];

export const ADMIN_ITEMS: MenuItem[] = [
  { href: "/admin/partners", label: "Партнёры", icon: Users01 },
  { href: "/admin/scheta", label: "Счета", icon: File05 },
  { href: "/admin/podpiski", label: "Подписки", icon: Repeat01 },
  { href: "/admin/uploads", label: "Все загрузки", icon: Table },
  { href: "/admin/journal", label: "Журнал просмотров", icon: Eye },
  { href: "/admin/magaziny", label: "Магазины", icon: ShoppingBag01 },
  { href: "/admin/dokumentaciya", label: "Инструкция для программиста", icon: BookOpen01 },
  { href: "/admin/kak-zavesti-partnera", label: "Как завести партнёра", icon: UserPlus01 },
];

/** «Проверка подключения» (Z177-n43) — ТОЛЬКО тест-сайт: пункт есть, лишь когда включено `LK_API_PROVERKA=1` (`lib/lk/api-proverka-on.ts`; решает сервер и
 *  передаёт каркасу `apiProverka`). Не в `LK_ITEMS`/`ADMIN_ITEMS`: по умолчанию (прод) пункта нет нигде. Партнёру — как «Подключение сайта» (администратор). */
export const PROVERKA_ITEM: MenuItem = { href: "/lk/api-proverka", label: "Проверка подключения", icon: CodeSnippet02, need: ["keys.company"] };

/** Пункты ЛК партнёра по правам (`permsOf` из `lib/access/roles.ts`): есть хоть одно из `need` — пункт виден. Остановленной компании — только пункты с `readOnlyOk`. */
export const lkItemsFor = (perms: readonly Perm[], readOnly = false, opts: { apiProverka?: boolean } = {}): MenuItem[] =>
  [...LK_ITEMS, ...(opts.apiProverka ? [PROVERKA_ITEM] : [])].filter((i) => (!i.need || i.need.some((p) => perms.includes(p))) && (!readOnly || i.readOnlyOk));

/** Пункты «Админ»; с включённой «Проверкой API» (тест-сайт) — и она: владелец проверяет от имени выбранной компании. */
export const adminItemsFor = (opts: { apiProverka?: boolean } = {}): MenuItem[] => [...ADMIN_ITEMS, ...(opts.apiProverka ? [PROVERKA_ITEM] : [])];

/** Верно ли, что пункт `href` — текущий раздел (сам адрес или вложенный). */
export const isActive = (pathname: string, href: string): boolean => pathname === href || pathname.startsWith(`${href}/`);

/** Страницы конвейера со своим входом: ссылки в новой вкладке (c2 №3, правка 8 по сверке c3); единый вход — позже. */
const KEY_HINT = "откроется с вашим ключом проверяющего";
export const KATALOG_EXTERNAL: MenuItem[] = [
  { href: "/lab/mesh-audit", label: "Приёмка мешей", icon: CheckVerified02, external: true, hint: KEY_HINT },
  { href: "/lab/mesh-check", label: "Проверка мешей", icon: Cube01, external: true, hint: KEY_HINT },
  { href: "/lab/cutout-check", label: "Проверка вырезок", icon: Scissors01, external: true, hint: KEY_HINT },
];

/** Страницы конвейера для меню: на тест-сайте с `LAB_OPEN_FOR_ADMIN=1` (`lib/lab/otkryt-adminu.ts`, решает сервер) они открываются вошедшему администратору без ключа
 *  ВНУТРИ рамки «Админ» (Z177-q24, владелец TG 1169/1170): та же вкладка, пункт подсвечен, подсказки про ключ нет. Не включено (прод, по умолчанию) —
 *  те же `KATALOG_EXTERNAL`: новая вкладка и подсказка «откроется с вашим ключом проверяющего». */
export const katalogExternalFor = (labOpen = false): MenuItem[] => (labOpen
  ? KATALOG_EXTERNAL.map((i) => {
      const c: MenuItem = { ...i, lab: true };
      delete c.hint;
      delete c.external;
      return c;
    })
  : KATALOG_EXTERNAL);

/** Разделы бокового меню «Админ» (макет n59): «Админ» — партнёры и деньги, «Каталог» — магазины и страницы конвейера, ниже без заголовка — справка. */
export const adminSectionsFor = (opts: { apiProverka?: boolean; labOpen?: boolean } = {}): MenuSection[] => {
  const all = adminItemsFor(opts);
  const katalog = all.filter((i) => i.href === "/admin/magaziny");
  const sprav = all.filter((i) => ["/admin/dokumentaciya", "/admin/kak-zavesti-partnera", PROVERKA_ITEM.href].includes(i.href));
  return [{ title: "Админ", items: all.filter((i) => !katalog.includes(i) && !sprav.includes(i)) }, { title: "Каталог", items: [...katalog, ...katalogExternalFor(opts.labOpen)] }, { items: sprav }];
};
