// «Выйти» партнёра: cookie гасится, переход на вход. Только POST (форма в меню) — ссылкой выйти нельзя.

import { lkSetCookie } from "@/lib/lk/session";

export const dynamic = "force-dynamic";

export async function POST(): Promise<Response> {
  return new Response(null, { status: 303, headers: { Location: "/lk/vhod", "Cache-Control": "no-store", "Set-Cookie": lkSetCookie(null) } });
}
