// Запрос кода входа: телефон → код в Телеграм-бот. Ответ — состояние для экрана: `sent` (код ушёл — или такого телефона нет: по ответу не видно),
// `need_bot` (телефон подключён, но бот ещё не открыт), `no_bot` (бот не настроен — только постоянный код). Не телефон — 400. Чужой Origin — 403.
// Частота: с одного адреса 10 запросов за 10 минут и 100 за сутки; на один телефон — 5 за 15 минут (код в чужой Телеграм — не оружие).

import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { requestTgCode } from "@/lib/lk/login-code";
import { normalizePhone } from "@/lib/lk/phone";
import { lkTgSender } from "@/lib/lk/tg-bot";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const body = (await req.json().catch(() => null)) as { phone?: unknown } | null;
  const phone = normalizePhone(body?.phone);
  if (!phone) return NextResponse.json({ error: "bad_phone" }, { status: 400, headers: H });

  const ip = clientIp(req.headers);
  const who = createHash("sha256").update(phone).digest("hex").slice(0, 24);   // телефон в счётчиках не храним
  const lim = await checkLimits({
    paid: false,
    rules: [
      { key: `lk-login:ip:${ip}`, limit: 10, windowSec: 600 },
      { key: `lk-login:ip-day:${ip}`, limit: 100, windowSec: 86_400 },
      { key: `lk-login:tel:${who}`, limit: 5, windowSec: 900 },
    ],
  });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });

  const state = await requestTgCode(phone, lkTgSender());
  return NextResponse.json({ state }, { headers: H });
}
