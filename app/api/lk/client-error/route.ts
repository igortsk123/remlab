// Приём ошибок браузера кабинета (Z3491): `POST /api/lk/client-error` `{ message, url?, digest? }` → 204. Вход без сессии (ошибка бывает и на экране входа), в базу НЕ пишем —
// одна строка в журнал сервера (`[lk-client-error] {…}`), что в ней и как режется — `lib/lk/client-error.ts`.
// Чужой Origin — 403; частота — 20 запросов в минуту с одного адреса (как у соседних ручек `/api/lk/*`, счёт `lib/ratelimit`), выше — 429 с Retry-After;
// тело больше 4 КБ — 413; не JSON-объект — 400 `bad_body`; нет сообщения — 400 `bad_message`. Другие методы — 405. Ручка никогда не падает: любой сбой — 4xx, не 500.
// Адрес человека, устройство, куки и заголовки в журнал не идут; счётчик по адресу лежит в `rate_limits` под ключом `lk-client-error:ip:…` (как у входа).

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { BODY_MAX_BYTES, ochistitOshibku, strokaZhurnala } from "@/lib/lk/client-error";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };
const PER_MINUTE = 20;   // из файла ручки Next разрешает экспортировать только обработчики и настройки — число не выносим; тест проверяет его поведением

const tooBig = () => NextResponse.json({ error: "too_large" }, { status: 413, headers: H });

export async function POST(req: Request): Promise<Response> {
  try {
    if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
    const lim = await checkLimits({ paid: false, rules: [{ key: `lk-client-error:ip:${clientIp(req.headers)}`, limit: PER_MINUTE, windowSec: 60 }] });
    if (!lim.ok) return NextResponse.json({ error: "rate" }, { status: 429, headers: { ...H, "Retry-After": String(Math.max(1, lim.retryAfterSec ?? 60)) } });
    if (Number(req.headers.get("content-length") ?? 0) > BODY_MAX_BYTES) return tooBig();
    const text = await req.text();
    if (new TextEncoder().encode(text).length > BODY_MAX_BYTES) return tooBig();
    let raw: unknown = null;
    try {
      raw = JSON.parse(text);
    } catch {
      raw = null;
    }
    const r = ochistitOshibku(raw);
    if (!r.ok) return NextResponse.json({ error: r.error }, { status: 400, headers: H });
    console.warn(strokaZhurnala(r.e));
    return new Response(null, { status: 204, headers: H });
  } catch {
    return NextResponse.json({ error: "bad_body" }, { status: 400, headers: H });
  }
}

const notAllowed = (): Response => NextResponse.json({ error: "method_not_allowed" }, { status: 405, headers: { ...H, Allow: "POST" } });
export const GET = notAllowed;
export const PUT = notAllowed;
export const PATCH = notAllowed;
export const DELETE = notAllowed;
