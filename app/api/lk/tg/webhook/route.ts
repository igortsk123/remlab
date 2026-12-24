// Вебхук бота кабинета: Telegram присылает сюда сообщения. Секрет — в заголовке `x-telegram-bot-api-secret-token` (его задаёт `setWebhook`);
// без токена или секрета на сервере, или с чужим секретом — «нет такой» (404/403), бот не отвечает. Telegram всегда получает 200 на принятое.

import { handleLkUpdate, lkTgSecret, lkTgSender } from "@/lib/lk/tg-bot";
import { safeEqual } from "@/lib/safe-equal";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  const send = lkTgSender();
  const secret = lkTgSecret();
  if (!send || !secret) return new Response("Not found", { status: 404 });
  if (!safeEqual(req.headers.get("x-telegram-bot-api-secret-token") ?? "", secret)) return new Response("Forbidden", { status: 403 });
  const update: unknown = await req.json().catch(() => null);
  await handleLkUpdate(update, send).catch(() => undefined);
  return new Response("ok");
}
