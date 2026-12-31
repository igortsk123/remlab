// «Выйти» партнёра: cookie гасится, переход на вход. Только POST (форма в меню) — ссылкой выйти нельзя.
// Чужой Origin — 403 и cookie цела (как у «Выйти» владельца, `app/admin/exit`): чужая страница не может «выкинуть» сотрудника из кабинета.
// Вход кабинета — подписанная cookie без записи на сервере (`lib/lk/session.ts`): выйти значит погасить её; отзыв постоянного кода гасит входы отдельно (`sessions_after`, `auth.ts`).

import { foreignOrigin } from "@/lib/http/origin";
import { lkSetCookie } from "@/lib/lk/session";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return new Response("Forbidden", { status: 403, headers: { "Cache-Control": "no-store" } });
  return new Response(null, { status: 303, headers: { Location: "/lk/vhod", "Cache-Control": "no-store", "Set-Cookie": lkSetCookie(null) } });
}
