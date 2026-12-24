// Вход партнёра в кабинет: ключ доступа → cookie. Не тот ключ — всегда один ответ 401 «bad_key» (ни «нет такого», ни «отозван»).
// Частота: 10 попыток за 10 минут и 100 за сутки с одного адреса (ключ длинный, но перебирать всё равно не даём). Чужой Origin — 403.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { partnerByAccessKey } from "@/lib/lk/auth";
import { lkSetCookie, signLkToken } from "@/lib/lk/session";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const ip = clientIp(req.headers);
  const lim = await checkLimits({
    paid: false,
    rules: [
      { key: `lk-login:ip:${ip}`, limit: 10, windowSec: 600 },
      { key: `lk-login:ip-day:${ip}`, limit: 100, windowSec: 86_400 },
    ],
  });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });

  const body = (await req.json().catch(() => null)) as { key?: unknown } | null;
  const key = typeof body?.key === "string" && body.key.length <= 200 ? body.key : "";
  const partner = key ? await partnerByAccessKey(key) : null;
  const token = partner ? signLkToken(partner.id, Date.now()) : null;
  if (!partner || !token) return NextResponse.json({ error: "bad_key" }, { status: 401, headers: H });
  return NextResponse.json({ ok: true, next: "/lk/limit" }, { headers: { ...H, "Set-Cookie": lkSetCookie(token) } });
}
