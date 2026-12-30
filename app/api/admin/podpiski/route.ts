// «Админ → Подписки»: обзор и действия владельца (только `isAdminRequest`, иначе 404; чужой источник — 403).
//   GET  — подписки, счета, платежи «разобрать» / «ждём доплату», аванс.
//   POST — `{ action }`:
//     "create"  — оформить подписку по письму клиента (+ данные покупателя, договор) и сразу подтвердить: `{ partnerId, qty, day, firstMonth, invoiceEmail, edoOperator?, edoId?, name?, inn?, kpp?, contractNo?, contractDate? }`;
//     "change"  — изменить или отменить по письму: `{ partnerId, qty?, day?, invoiceEmail?, cancel? }`;
//     "assign"  — платёж «разобрать» → к счёту: `{ paymentId, invoiceNo }`;   "to-advance" — платёж целиком в аванс: `{ paymentId, partnerId }`;
//     "largest" — счёт оплачен не полностью: зачесть наибольшим целым по ступени, остаток в аванс: `{ invoiceNo }`;
//     "refund"  — вернуть аванс: `{ partnerId, amountRub? }` (без суммы — весь).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { adminOverview } from "@/lib/subscription/admin";
import { activeSubscriptionId, changeSubscription, confirmSubscription, requestSubscription } from "@/lib/subscription/repo";
import { assignPayment, creditLargest, paymentToAdvance, refundAdvance } from "@/lib/subscription/repo-pay";

export const dynamic = "force-dynamic";

const json = (body: unknown, status = 200): Response => Response.json(body, { status, headers: NO_STORE });
const str = (v: unknown): string => (typeof v === "string" ? v.trim() : "");
const positive = (v: unknown): number | null => (typeof v === "number" && Number.isInteger(v) && v > 0 ? v : null);

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  try {
    return json(await adminOverview());
  } catch {
    return serverError();
  }
}

export async function POST(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const b = await readJson(req);
  if (!b) return json({ error: "bad_request" }, 400);
  const actor = adminActorOfRequest(req);   // «кто сделал» — в журнал `admin_audit_log` в той же транзакции (Z130-n2 В3)
  try {
    switch (b.action) {
      case "create": {
        const r = await requestSubscription({
          partnerId: str(b.partnerId), qty: b.qty, day: b.day, firstMonth: b.firstMonth, invoiceEmail: b.invoiceEmail, edoOperator: b.edoOperator, edoId: b.edoId,
          source: "email", buyer: b.name || b.inn ? { name: b.name, inn: b.inn, kpp: b.kpp } : null, contractNo: b.contractNo, contractDate: b.contractDate, actor,
        });
        if (!r.ok) return json({ error: r.error }, r.error === "not_found" ? 404 : r.error === "no_contract" ? 409 : 400);
        const c = await confirmSubscription(r.id);
        return c.ok ? json({ ok: true, id: r.id, firstInvoice: c.firstInvoice, mailed: c.mailed }) : serverError();
      }
      case "change": {
        const partnerId = str(b.partnerId);
        const id = await activeSubscriptionId(partnerId);
        if (!id) return json({ error: "not_active" }, 404);
        const r = await changeSubscription({
          subscriptionId: id, partnerId, source: "email", cancel: b.cancel === true, actor,
          ...(b.qty !== undefined ? { qty: b.qty } : {}), ...(b.day !== undefined ? { day: b.day } : {}), ...(b.invoiceEmail !== undefined ? { invoiceEmail: b.invoiceEmail } : {}),
        });
        return r.ok ? json({ ok: true, fromMonth: r.fromMonth, effectiveDate: r.effectiveDate, mailed: r.mailed }) : json({ error: r.error }, r.error === "not_found" || r.error === "not_active" ? 404 : 400);
      }
      case "assign": {
        const id = positive(b.paymentId);
        if (!id || !str(b.invoiceNo)) return json({ error: "bad_request" }, 400);
        const r = await assignPayment(id, str(b.invoiceNo), actor);
        return r.ok ? json({ ok: true, outcome: r.outcome }) : json({ error: r.error }, r.error === "not_found" || r.error === "not_open" ? 404 : 400);
      }
      case "to-advance": {
        const id = positive(b.paymentId);
        if (!id || !str(b.partnerId)) return json({ error: "bad_request" }, 400);
        const r = await paymentToAdvance(id, str(b.partnerId), actor);
        return r.ok ? json({ ok: true }) : json({ error: r.error }, 404);
      }
      case "largest": {
        if (!str(b.invoiceNo)) return json({ error: "bad_request" }, 400);
        const r = await creditLargest(str(b.invoiceNo), actor);
        return r.ok ? json({ ok: true, qty: r.qty, unit: r.unit, restKop: r.restKop }) : json({ error: r.error }, r.error === "not_open" ? 404 : 400);
      }
      case "refund": {
        const rub = b.amountRub === undefined || b.amountRub === null ? null : typeof b.amountRub === "number" ? Math.round(b.amountRub * 100) : NaN;
        if (!str(b.partnerId) || (rub !== null && !Number.isFinite(rub))) return json({ error: "bad_request" }, 400);
        const r = await refundAdvance(str(b.partnerId), rub, actor);
        return r.ok ? json({ ok: true, refundedKop: r.refundedKop }) : json({ error: r.error }, 400);
      }
      default:
        return json({ error: "bad_request" }, 400);
    }
  } catch {
    return serverError();
  }
}
