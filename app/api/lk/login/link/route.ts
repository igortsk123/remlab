// Вход по ссылке из бота (Z177-n76): страница `/lk/vhod/t/<токен>` отправляет сюда POST с токеном. Только POST гасит ссылку: GET страницы токен не трогает
// (Телеграм показывает предпросмотр, антивирусы открывают адреса). Вошёл — та же сессия, что при вводе кода (cookie кабинета или «Админ»), переход 303;
// не вошёл — ОДИН ответ на все причины (нет такой, чужая, просрочена, уже использована, вход закрыт, слишком часто): страница «Ссылка устарела».
// Чужой Origin — как и везде, неудача. Частота: 30 попыток за 10 минут с адреса.

import { adminSetCookie, signAdminToken } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { markLogin } from "@/lib/lk/company";
import { consumeLoginLink } from "@/lib/lk/login-link";
import { lkSetCookie, signLkToken } from "@/lib/lk/session";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };
const STALE = "/lk/vhod/ustarela";
const MAX_BODY = 1024;

const go = (to: string, cookie?: string): Response => new Response(null, { status: 303, headers: { ...H, Location: to, ...(cookie ? { "Set-Cookie": cookie } : {}) } });

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return go(STALE);
  const len = Number(req.headers.get("content-length") ?? "0");
  if (Number.isFinite(len) && len > MAX_BODY) return go(STALE);
  const ip = clientIp(req.headers);
  const lim = await checkLimits({ paid: false, rules: [{ key: `lk-link:ip:${ip}`, limit: 30, windowSec: 600 }] });
  if (!lim.ok) return go(STALE);
  const form = await req.formData().catch(() => null);
  const login = await consumeLoginLink(form?.get("token") ?? new URL(req.url).searchParams.get("t"), ip);   // токен: из тела (прежний вид) или из ?t= (форма страницы)
  if (!login) return go(STALE);
  if (login.kind === "admin") {
    const token = signAdminToken(Date.now(), process.env, login.phone);
    return token ? go("/admin/partners", adminSetCookie(token)) : go(STALE);
  }
  const cookie = signLkToken(login.staffId, Date.now());
  if (!cookie) return go(STALE);
  await markLogin(login.staffId);   // «последний вход» в списке сотрудников компании, как при вводе кода
  return go("/lk/limit", lkSetCookie(cookie));
}
