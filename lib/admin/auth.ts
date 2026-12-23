// Проверка входа владельца в серверных страницах «Админ» (читает cookie, `lib/admin/session.ts`).
// Не вошёл — «нет такой страницы» (404), а не форма входа: раздел не должен выдавать, что он есть.

import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { ADMIN_COOKIE, verifyAdminToken } from "@/lib/admin/session";

export async function isAdminSession(): Promise<boolean> {
  const jar = await cookies();
  return verifyAdminToken(jar.get(ADMIN_COOKIE)?.value, Date.now());
}

/** Для страниц и макетов: нет входа — 404. */
export async function requireAdmin(): Promise<void> {
  if (!(await isAdminSession())) notFound();
}
