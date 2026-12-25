// Вход владельца в «Админ» (дыра 3 проверки API r11, Z130): ключ владельца идёт в ТЕЛЕ запроса (форма `/admin/vhod`), а не в адресе —
// из адреса он уходит в историю браузера, пересылки и журналы промежуточных входов.
// POST: чужой Origin — 403; частота с одного адреса — 10 за 10 минут и 100 за сутки (как у входа партнёра), дальше 429;
// не тот ключ — 404, как у любой несуществующей страницы; верный — cookie `lk_admin` и переход на «Партнёры».
// GET (старая ссылка `?o=`): ключ из адреса НЕ принимается — переход на форму без ключа (закладка владельца не ломается, но ключ больше не читается).
// Ответы не кешируются и не отдают Referer.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";
import { ownerKeyMatches } from "@/lib/trial/owner-key";
import { ADMIN_COOKIE, ADMIN_TTL_MS, signAdminToken } from "@/lib/admin/session";

export const dynamic = "force-dynamic";

const HEADERS = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };
/** Ключ владельца — до 128 знаков; всё, что больше, — не вход, тело не читаем. */
const MAX_BODY = 1024;

const notFound = (): Response => new Response("Not found", { status: 404, headers: HEADERS });

/** Ключ из тела формы (`o`); иначе null. Тело больше `MAX_BODY` или не форма — null. */
async function bodyKey(req: Request): Promise<string | null> {
  const len = Number(req.headers.get("content-length") ?? "0");
  if (Number.isFinite(len) && len > MAX_BODY) return null;
  const form = await req.formData().catch(() => null);
  const o = form?.get("o");
  return typeof o === "string" ? o : null;
}

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: HEADERS });

  const ip = clientIp(req.headers);
  const lim = await checkLimits({
    paid: false,
    rules: [
      { key: `admin-enter:ip:${ip}`, limit: 10, windowSec: 600 },
      { key: `admin-enter:ip-day:${ip}`, limit: 100, windowSec: 86_400 },
    ],
  });
  if (!lim.ok) {
    return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...HEADERS, "Retry-After": String(lim.retryAfterSec) } });
  }

  const key = await bodyKey(req);
  const token = ownerKeyMatches(key) ? signAdminToken(Date.now()) : null;
  if (!token) return notFound();
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  const cookie = `${ADMIN_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(ADMIN_TTL_MS / 1000)}${secure}`;
  return new Response(null, { status: 303, headers: { ...HEADERS, Location: "/admin/partners", "Set-Cookie": cookie } });
}

/** Старая ссылка с ключом в адресе: ключ не читаем, ведём на форму без него. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- запрос не читаем намеренно: ключ из адреса не принимается
export async function GET(_req: Request): Promise<Response> {
  return new Response(null, { status: 303, headers: { ...HEADERS, Location: "/admin/vhod" } });
}
