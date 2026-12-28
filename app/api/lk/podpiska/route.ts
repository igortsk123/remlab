// Экран «Подписка» (Приложение № 2 к договору, п. 1–4, 9): подписка, счета, код партнёра, аванс — только свой партнёр (из сессии).
//   GET   — состояние.
//   POST  — подать заявку `{ qty, day, firstMonth, invoiceEmail, edoOperator?, edoId?, name?, inn?, kpp? }`: подписка заводится и тут же подтверждается письмом (п. 2).
//   PATCH — изменить объём/число/почту или отменить `{ qty?, day?, invoiceEmail?, cancel? }` (п. 4: за 5 рабочих дней — с ближайшего счёта, позже — со следующего);
//           `{ lowMail }` — включить/выключить справочные уведомления об остатке (п. 9).
// Чужой Origin — 403; нет сессии — 401; остановленная компания: чтение — 200, изменение — 403 `company_stopped`; частота — 10 действий за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { gate, lkWriter } from "@/lib/lk/gate";
import { checkLimits } from "@/lib/ratelimit";
import { activeSubscriptionId, changeSubscription, confirmSubscription, requestSubscription, setNotifications, subscriptionView } from "@/lib/subscription/repo";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };
const json = (body: unknown, status = 200, extra: Record<string, string> = {}) => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

async function bodyOf(req: Request): Promise<Record<string, unknown>> {
  try {
    const j = (await req.json()) as unknown;
    return j && typeof j === "object" && !Array.isArray(j) ? (j as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export async function GET(req: Request): Promise<Response> {
  const g = await gate(req, "lk-podpiska-read", 120, { perm: "finance.view", readStopped: true });   // Р2: остановленная читает; деньги — только с finance.view (агенту нет)
  if (g instanceof Response) return g;
  const p = { id: g.id };
  return json(await subscriptionView(p.id));
}

async function limited(partnerId: string): Promise<Response | null> {
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-podpiska:${partnerId}`, limit: 10, windowSec: 600 }] });
  return rate.ok ? null : json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
}

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await lkWriter(req, "finance.invoice");   // нет сессии — 401, остановленная компания — 403 company_stopped (Р2)
  if (p instanceof Response) return p;
  const b = await bodyOf(req);
  const slow = await limited(p.id);
  if (slow) return slow;
  const r = await requestSubscription({
    partnerId: p.id, qty: b.qty, day: b.day, firstMonth: b.firstMonth, invoiceEmail: b.invoiceEmail, edoOperator: b.edoOperator, edoId: b.edoId,
    source: "cabinet", staffId: p.staffId, buyer: b.name || b.inn ? { name: b.name, inn: b.inn, kpp: b.kpp } : null,
  });
  if (!r.ok) return json({ error: r.error }, r.error === "not_found" ? 404 : r.error === "no_contract" ? 409 : 400);
  const c = await confirmSubscription(r.id);
  if (!c.ok) return json({ error: "server" }, 500);
  return json({ ok: true, id: r.id, firstInvoice: c.firstInvoice, mailed: c.mailed });
}

export async function PATCH(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await lkWriter(req, "finance.invoice");   // нет сессии — 401, остановленная компания — 403 company_stopped (Р2)
  if (p instanceof Response) return p;
  const b = await bodyOf(req);
  const slow = await limited(p.id);
  if (slow) return slow;
  if (typeof b.lowMail === "boolean") {
    await setNotifications(p.id, b.lowMail);
    return json({ ok: true, lowMail: b.lowMail });
  }
  const id = await activeSubscriptionId(p.id);
  if (!id) return json({ error: "not_active" }, 404);
  const r = await changeSubscription({
    subscriptionId: id, partnerId: p.id, source: "cabinet", staffId: p.staffId, cancel: b.cancel === true,
    ...(b.qty !== undefined ? { qty: b.qty } : {}), ...(b.day !== undefined ? { day: b.day } : {}), ...(b.invoiceEmail !== undefined ? { invoiceEmail: b.invoiceEmail } : {}),
  });
  if (!r.ok) return json({ error: r.error }, r.error === "not_found" || r.error === "not_active" ? 404 : 400);
  return json({ ok: true, fromMonth: r.fromMonth, effectiveDate: r.effectiveDate, mailed: r.mailed });
}
