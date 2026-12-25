// Вход по коду: телефон + код из бота (`kind: "tg"`) или постоянный код (`kind: "perm"`) → cookie `lk_partner`.
// Ошибка одна для «нет такого телефона» и «неверный код» (401 `bad`); пять неверных подряд с ОДНОГО адреса закрывают вход этому адресу на 15 минут (429 `locked`) —
// и для настоящего, и для несуществующего телефона одинаково; чужой адрес партнёра не закрывает (`lib/lk/login-code.ts`, дыра 5 Z130).
// Частота с одного адреса: 30 попыток за 10 минут. Чужой Origin — 403.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { verifyCode } from "@/lib/lk/login-code";
import { lkSetCookie, signLkToken } from "@/lib/lk/session";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const lim = await checkLimits({ paid: false, rules: [{ key: `lk-verify:ip:${clientIp(req.headers)}`, limit: 30, windowSec: 600 }] });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });
  const b = (await req.json().catch(() => null)) as { phone?: unknown; code?: unknown; kind?: unknown } | null;
  const kind = b?.kind === "perm" ? "perm" : b?.kind === "tg" ? "tg" : null;
  if (!kind) return NextResponse.json({ error: "bad" }, { status: 400, headers: H });
  const r = await verifyCode(b?.phone, b?.code, kind, clientIp(req.headers));
  if (!r.ok) return NextResponse.json({ error: r.reason }, { status: r.reason === "locked" ? 429 : 401, headers: H });
  const cookie = signLkToken(r.staffId, Date.now());
  if (!cookie) return NextResponse.json({ error: "server" }, { status: 500, headers: H });
  return NextResponse.json({ ok: true, next: "/lk/limit" }, { headers: { ...H, "Set-Cookie": lkSetCookie(cookie) } });
}
