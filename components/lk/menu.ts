// Пункты бокового меню ЛК и «Админ» (макет, кадр 7). Один список на ПК (боковое меню) и телефон (чипы + выезжающее меню).
// Пункты ЛК партнёра появятся вместе со своими страницами; владелец видит их в одном меню с «Админ» (владелец TG 5027).

import type { ComponentType, SVGProps } from "react";
import { BookOpen01, ClockRewind, Eye, File05, Key01, List, Speedometer02, Table, Users01 } from "@untitledui/icons";

export type MenuIcon = ComponentType<SVGProps<SVGSVGElement>>;
export type MenuItem = { href: string; label: string; icon: MenuIcon };
export type MenuSection = { title?: string; items: MenuItem[] };

export const LK_ITEMS: MenuItem[] = [
  { href: "/lk/zadaniya", label: "Задания", icon: List },
  { href: "/lk/klyuchi", label: "Ключи и секрет", icon: Key01 },
  { href: "/lk/limit", label: "Лимит", icon: Speedometer02 },
  { href: "/lk/istoriya", label: "История", icon: ClockRewind },
  { href: "/lk/dokumentaciya", label: "Документация API", icon: BookOpen01 },
];

export const ADMIN_ITEMS: MenuItem[] = [
  { href: "/admin/partners", label: "Партнёры", icon: Users01 },
  { href: "/admin/scheta", label: "Счета", icon: File05 },
  { href: "/admin/uploads", label: "Все загрузки", icon: Table },
  { href: "/admin/journal", label: "Журнал просмотров", icon: Eye },
];

/** Верно ли, что пункт `href` — текущий раздел (сам адрес или вложенный). */
export const isActive = (pathname: string, href: string): boolean => pathname === href || pathname.startsWith(`${href}/`);
