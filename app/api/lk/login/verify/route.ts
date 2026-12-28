// Вход по коду: телефон + код из бота (`kind: "tg"`) или постоянный код (`kind: "perm"`) → cookie `lk_partner`.
// Ошибка одна для «нет такого телефона» и «неверный код» (401 `bad`); пять неверных подряд с ОДНОГО адреса закрывают вход этому адресу на 15 минут (429 `locked`) —
// и для настоящего, и для несуществующего телефона одинаково; чужой адрес партнёра не закрывает (`lib/lk/login-code.ts`, дыра 5 Z130).
// Частота с одного адреса: 30 попыток за 10 минут. Чужой Origin — 403.

import { NextResponse } from "next/server";
import { safeNext } from "@/lib/lk/next";
import { foreignOrigin } from "@/lib/http/origin";
import { adminPhones, verifyAdminCode } from "@/lib/admin/login";
import { adminSetCookie, signAdminToken } from "@/lib/admin/session";
import { verifyCode } from "@/lib/lk/login-code";
import { normalizePhone } from "@/lib/lk/phone";
import { lkSetCookie, signLkToken } from "@/lib/lk/session";
import { markLogin } from "@/lib/lk/company";
import { checkLimits } from "@/lib/ratelimit";
import { clientIp } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

const H = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: H });
  const lim = await checkLimits({ paid: false, rules: [{ key: `lk-verify:ip:${clientIp(req.headers)}`, limit: 30, windowSec: 600 }] });
  if (!lim.ok) return NextResponse.json({ error: "rate", retryAfterSec: lim.retryAfterSec }, { status: 429, headers: { ...H, "Retry-After": String(lim.retryAfterSec) } });
  const b = (await req.json().catch(() => null)) as { phone?: unknown; code?: unknown; kind?: unknown; next?: unknown } | null;
  const kind = b?.kind === "perm" ? "perm" : b?.kind === "tg" ? "tg" : null;
  if (!kind) return NextResponse.json({ error: "bad" }, { status: 400, headers: H });
  const ip = clientIp(req.headers);
  // Номер администратора, введённый на входе партнёра: верный код → вход в «Админ» (владелец TG 5995). Неверный — ответ и счёт те же, что у любого номера:
  // по странице нельзя узнать, администратор ли это и есть ли такой номер у партнёров.
  const phone = normalizePhone(b?.phone);
  if (phone && adminPhones().has(phone)) {
    const a = await verifyAdminCode(b?.phone, b?.code, kind, ip);
    if (a.ok) {
      const token = signAdminToken(Date.now(), process.env, a.phone);   // маска телефона — в cookie: журнал `admin_audit_log` пишет «кто сделал»
      if (!token) return NextResponse.json({ error: "server" }, { status: 500, headers: H });
      return NextResponse.json({ ok: true, next: "/admin/partners" }, { headers: { ...H, "Set-Cookie": adminSetCookie(token) } });
    }
    if (a.reason === "locked") return NextResponse.json({ error: "locked" }, { status: 429, headers: H });
  }
  const r = await verifyCode(b?.phone, b?.code, kind, ip);
  if (!r.ok) return NextResponse.json({ error: r.reason }, { status: r.reason === "locked" ? 429 : 401, headers: H });
  const cookie = signLkToken(r.staffId, Date.now());
  if (!cookie) return NextResponse.json({ error: "server" }, { status: 500, headers: H });
  await markLogin(r.staffId);   // «последний вход» в списке сотрудников компании (Z139)
  return NextResponse.json({ ok: true, next: safeNext(b?.next) ?? "/lk/limit" }, { headers: { ...H, "Set-Cookie": lkSetCookie(cookie) } });
}
