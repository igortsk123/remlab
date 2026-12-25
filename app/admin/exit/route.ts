// «Выйти» владельца: вход отзывается (прежняя cookie больше не проходит, дыра 9 Z130), cookie гасится, переход на главную.
// Только POST (форма в боковом меню) — ссылкой выйти нельзя. Чужой Origin — 403: чужая страница не может «выкинуть» владельца.

import { ADMIN_COOKIE, adminCookieFromHeader, revokeAdminToken } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return new Response("Forbidden", { status: 403, headers: { "Cache-Control": "no-store" } });
  // сбой базы не мешает выйти из браузера; но отзыв при этом не записан — вход доживёт свой срок (2 часа)
  await revokeAdminToken(adminCookieFromHeader(req.headers.get("cookie")), Date.now()).catch(() => false);
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  return new Response(null, {
    status: 303,
    headers: {
      Location: "/",
      "Cache-Control": "no-store",
      "Set-Cookie": `${ADMIN_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0${secure}`,
    },
  });
}
