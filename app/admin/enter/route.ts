// Вход в «Админ» по телефону (Z144, владелец TG 5762; раньше — по ключу владельца, ключ из формы убран). Одна ручка, два действия в теле JSON:
//   {action:"request", phone}              → код в Телеграм-бот; ответ — состояние для экрана: `sent` (код ушёл — или такого телефона нет: по ответу не видно) или `no_bot` (бота нет — только постоянный код);
//   {action:"verify", phone, code, kind}   → `kind` «tg» (код из бота) или «perm» (постоянный); верный — cookie `lk_admin` и `next` = «Партнёры»; неверный — 401 `bad`, закрытый вход — 429 `locked`.
// Чужой Origin — 403. Частота: код — с адреса 10 за 10 минут и 100 за сутки, на пару «адрес + телефон» 5 за 15 минут; проверка — 30 за 10 минут с адреса.
// Проверка кода, счёт ошибок и закрытие — `lib/admin/login.ts` поверх общего ядра `lib/login/engine.ts` (то же, что у кабинета партнёра).
// GET (старая ссылка `?o=` с ключом): ключ не читается — переход на форму. Ответы не кешируются и не отдают Referer.

import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { requestAdminCode, verifyAdminCode } from "@/lib/admin/login";
import { ADMIN_COOKIE, ADMIN_TTL_MS, signAdminToken } from "@/lib/admin/session";
import { normalizePhone } from "@/lib/lk/phone";
import { lkTgSender } from "@/lib/lk/tg-bot";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };
/** Тело — телефон и код; всё, что больше, — не вход, тело не читаем. */
const MAX_BODY = 1024;
const NEXT = "/admin/partners";

type Body = { action?: unknown; phone?: unknown; code?: unknown; kind?: unknown };

async function bodyOf(req: Request): Promise<Body | null> {
  const len = Number(req.headers.get("content-length") ?? "0");
  if (Number.isFinite(len) && len > MAX_BODY) return null;
  const b = (await req.json().catch(() => null)) as unknown;
  return b && typeof b === "object" && !Array.isArray(b) ? (b as Body) : null;
}

const rate = (retryAfterSec: number): Response =>
  NextResponse.json({ error: "rate", retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(retryAfterSec) } });

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const body = await bodyOf(req);
  if (!body) return NextResponse.json({ error: "bad" }, { status: 400, headers: H });
  const ip = clientIp(req.headers);

  if (body.action === "request") {
    const phone = normalizePhone(body.phone);
    if (!phone) return NextResponse.json({ error: "bad_phone" }, { status: 400, headers: H });
    const who = createHash("sha256").update(phone).digest("hex").slice(0, 24);   // телефон в счётчиках не храним
    const lim = await checkLimits({
      paid: false,
      rules: [
        { key: `admin-enter:ip:${ip}`, limit: 10, windowSec: 600 },
        { key: `admin-enter:ip-day:${ip}`, limit: 100, windowSec: 86_400 },
        { key: `admin-enter:tel:${who}:${ip}`, limit: 5, windowSec: 900 },
      ],
    });
    if (!lim.ok) return rate(lim.retryAfterSec);
    return NextResponse.json({ state: await requestAdminCode(phone, lkTgSender(), ip) }, { headers: H });
  }

  if (body.action === "verify") {
    const kind = body.kind === "perm" ? "perm" : body.kind === "tg" ? "tg" : null;
    if (!kind) return NextResponse.json({ error: "bad" }, { status: 400, headers: H });
    const lim = await checkLimits({ paid: false, rules: [{ key: `admin-verify:ip:${ip}`, limit: 30, windowSec: 600 }] });
    if (!lim.ok) return rate(lim.retryAfterSec);
    const r = await verifyAdminCode(body.phone, body.code, kind, ip);
    if (!r.ok) return NextResponse.json({ error: r.reason }, { status: r.reason === "locked" ? 429 : 401, headers: H });
    const token = signAdminToken(Date.now());
    if (!token) return NextResponse.json({ error: "server" }, { status: 500, headers: H });
    const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
    const cookie = `${ADMIN_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(ADMIN_TTL_MS / 1000)}${secure}`;
    return NextResponse.json({ ok: true, next: NEXT }, { headers: { ...H, "Set-Cookie": cookie } });
  }

  return NextResponse.json({ error: "bad" }, { status: 400, headers: H });
}

/** Старая ссылка с ключом в адресе: ключ не читаем, ведём на форму. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- запрос не читаем намеренно: ключ из адреса не принимается
export async function GET(_req: Request): Promise<Response> {
  return new Response(null, { status: 303, headers: { ...H, Location: "/admin/vhod" } });
}
