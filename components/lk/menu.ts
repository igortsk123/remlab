// Пункты бокового меню ЛК и «Админ» (макет, кадр 7). Один список на ПК (боковое меню) и телефон (чипы + выезжающее меню).
// Пункты ЛК партнёра появятся вместе со своими страницами; владелец видит их в одном меню с «Админ» (владелец TG 5027).

import type { ComponentType, SVGProps } from "react";
import { BookOpen01, Building07, ClockRewind, Eye, File05, Key01, List, Repeat01, Speedometer02, Table, UserPlus01, Users01 } from "@untitledui/icons";

export type MenuIcon = ComponentType<SVGProps<SVGSVGElement>>;
export type MenuItem = { href: string; label: string; icon: MenuIcon; /** Только администратору компании (бухгалтеру пункта нет). */ adminOnly?: boolean };
export type MenuSection = { title?: string; items: MenuItem[] };

export const LK_ITEMS: MenuItem[] = [
  { href: "/lk/zadaniya", label: "Задания", icon: List },
  { href: "/lk/klyuchi", label: "Ключи и секрет", icon: Key01 },
  { href: "/lk/kompaniya", label: "Компания", icon: Building07, adminOnly: true },
  { href: "/lk/limit", label: "Лимит", icon: Speedometer02 },
  { href: "/lk/istoriya", label: "История", icon: ClockRewind },
  { href: "/lk/otchet", label: "Отчёт", icon: Table },
  { href: "/lk/podpiska", label: "Подписка", icon: Repeat01 },
  { href: "/lk/dokumentaciya", label: "Документация API", icon: BookOpen01 },
];

/** Остановленному партнёру открыто только чтение готового: задания (смотреть и скачивать чертёж) и отчёт для акта. */
export const LK_ITEMS_READONLY: MenuItem[] = LK_ITEMS.filter((i) => i.href === "/lk/zadaniya" || i.href === "/lk/otchet");

export const ADMIN_ITEMS: MenuItem[] = [
  { href: "/admin/partners", label: "Партнёры", icon: Users01 },
  { href: "/admin/scheta", label: "Счета", icon: File05 },
  { href: "/admin/podpiski", label: "Подписки", icon: Repeat01 },
  { href: "/admin/uploads", label: "Все загрузки", icon: Table },
  { href: "/admin/journal", label: "Журнал просмотров", icon: Eye },
  { href: "/admin/dokumentaciya", label: "Документация API", icon: BookOpen01 },
  { href: "/admin/kak-zavesti-partnera", label: "Как завести партнёра", icon: UserPlus01 },
];

/** Пункты ЛК партнёра для роли: бухгалтеру «только администратору» не показываем (Компания). */
export const lkItemsFor = (role: "admin" | "accountant" | undefined): MenuItem[] => LK_ITEMS.filter((i) => !i.adminOnly || role !== "accountant");

/** Верно ли, что пункт `href` — текущий раздел (сам адрес или вложенный). */
export const isActive = (pathname: string, href: string): boolean => pathname === href || pathname.startsWith(`${href}/`);
