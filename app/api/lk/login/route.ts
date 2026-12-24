// Запрос ссылки входа: почта → письмо со ссылкой (если такая почта подключена). Ответ ВСЕГДА один — `{ ok: true }`: по нему нельзя узнать,
// есть ли почта в кабинете. Не похожее на почту — 400 (форма проверяет это сама). Чужой Origin — 403.
// Частота: с одного адреса 10 запросов за 10 минут и 100 за сутки; на одну почту — 5 за 15 минут (письма — не оружие против чужого ящика).

import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { foreignOrigin, publicOrigin } from "@/lib/http/origin";
import { EMAIL_RE, normalizeEmail, requestLoginLink } from "@/lib/lk/login-link";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const body = (await req.json().catch(() => null)) as { email?: unknown } | null;
  const email = typeof body?.email === "string" && body.email.length <= 254 ? normalizeEmail(body.email) : "";
  if (!EMAIL_RE.test(email)) return NextResponse.json({ error: "bad_email" }, { status: 400, headers: H });

  const ip = clientIp(req.headers);
  const who = createHash("sha256").update(email).digest("hex").slice(0, 24);   // почту в счётчиках не храним
  const lim = await checkLimits({
    paid: false,
    rules: [
      { key: `lk-login:ip:${ip}`, limit: 10, windowSec: 600 },
      { key: `lk-login:ip-day:${ip}`, limit: 100, windowSec: 86_400 },
      { key: `lk-login:mail:${who}`, limit: 5, windowSec: 900 },
    ],
  });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });

  const r = await requestLoginLink(email, publicOrigin(req));
  void r.send;   // письмо уходит само, ответ его не ждёт (иначе по времени ответа видно, есть ли почта)
  return NextResponse.json({ ok: true }, { headers: H });
}
