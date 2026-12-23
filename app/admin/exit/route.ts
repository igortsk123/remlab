// «Выйти» владельца: cookie гасится, переход на главную. Только POST (форма в боковом меню) — ссылкой выйти нельзя.

import { ADMIN_COOKIE } from "@/lib/admin/session";

export const dynamic = "force-dynamic";

export async function POST(): Promise<Response> {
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
