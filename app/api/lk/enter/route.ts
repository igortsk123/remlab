// Вход по ссылке из письма: страница «Войти в кабинет» (`/lk/vhod/ssylka?t=…`) шлёт сюда форму. Гасим ссылку и ставим cookie.
// Сама ссылка из письма ничего не гасит (её могут «открыть» почтовые проверки на вирусы) — гасит только нажатие кнопки, это POST.
// Не годится (старая, использованная, чужая, сотрудник остановлен) — на вход с пометкой `?e=link`. Чужой Origin — 403.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { consumeLoginLink } from "@/lib/lk/login-link";
import { lkSetCookie, signLkToken } from "@/lib/lk/session";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const to = (path: string, cookie?: string): Response =>
  new Response(null, { status: 303, headers: { Location: path, "Cache-Control": "no-store", ...(cookie ? { "Set-Cookie": cookie } : {}) } });

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: { "Cache-Control": "no-store" } });
  const lim = await checkLimits({ paid: false, rules: [{ key: `lk-enter:ip:${clientIp(req.headers)}`, limit: 30, windowSec: 600 }] });
  if (!lim.ok) return to("/lk/vhod?e=rate");
  const form = await req.formData().catch(() => null);
  const t = form?.get("t");
  const staffId = typeof t === "string" ? await consumeLoginLink(t) : null;
  const cookie = staffId ? signLkToken(staffId, Date.now()) : null;
  return cookie ? to("/lk/limit", lkSetCookie(cookie)) : to("/lk/vhod?e=link");
}
