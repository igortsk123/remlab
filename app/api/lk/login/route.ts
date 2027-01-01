// Запрос кода входа: телефон → код в Телеграм-бот. Ответ — состояние для экрана: `sent` (код ушёл — или такого телефона нет: по ответу не видно),
// `no_bot` (бот на сервере не настроен — только постоянный код). `need_bot` сервер больше не отдаёт: он выдавал настоящий телефон без бота (дыра 5, Z130).
// Не телефон — 400. Чужой Origin — 403.
// Частота: с одного адреса 10 запросов за 10 минут и 100 за сутки; с одного адреса на один телефон — 5 за 15 минут (чужой не может исчерпать запросы человека);
// код в бота на одного сотрудника — не чаще раза в 192 с и не больше трёх запросов за 10 минут на один вход (`requestTgCode`, Z3423), поэтому чужие запросы с многих адресов Телеграм-чат тоже не заваливают.

import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { adminPhones, requestAdminCode } from "@/lib/admin/login";
import { requestTgCode } from "@/lib/lk/login-code";
import { normalizePhone } from "@/lib/lk/phone";
import { codeFormat, lkTgSender } from "@/lib/lk/tg-bot";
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
      { key: `lk-login:tel:${who}:${ip}`, limit: 5, windowSec: 900 },
    ],
  });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });

  const out: { retryAfterSec?: number } = {};
  const state = await requestTgCode(phone, lkTgSender(), ip, codeFormat(false), out);
  // Больше трёх запросов кода за 10 минут на один вход (настоящий или выдуманный телефон — одинаково): 429, экран покажет «слишком много попыток» (`lib/lk/login-errors.ts`).
  // Номер администратора тут тоже считается — иначе по 429 было бы видно, что номер особый; вход в «Админ» своей формой (`requestAdminCode`) это не меняет.
  if (state === "rate_limit") {
    const sec = Math.max(1, out.retryAfterSec ?? 600);
    return NextResponse.json({ error: "rate", retryAfterSec: sec }, { status: 429, headers: { ...H, "Retry-After": String(sec) } });
  }
  // Номер администратора: код в бот приходит и для входа в «Админ» (владелец TG 5995); ответ экрану тот же — «sent» или «no_bot» зависит только от бота на сервере.
  if (adminPhones().has(phone)) await requestAdminCode(phone, lkTgSender(), ip, process.env, codeFormat(true));
  return NextResponse.json({ state }, { headers: H });
}
