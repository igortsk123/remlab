// «Пополнить» — сразу счёт на оплату: `{ qty, name, inn, kpp? }` → номер счёта и сумма (PDF — по `/api/lk/limit/invoice/{id}`).
// Чужой Origin — 403; нет сессии — 401; остановленная компания — 403 `company_stopped`; частота — 5 счетов за 10 минут на партнёра. Сумму считает сервер, с экрана берутся только штуки и данные покупателя.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { lkWriter } from "@/lib/lk/gate";
import { isQty, requestTopup } from "@/lib/lk/limit";
import { checkBuyer } from "@/lib/lk/buyer";
import { checkLimits } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const p = await lkWriter(req, "finance.invoice");   // нет сессии — 401, остановленная компания — 403 company_stopped (Р2)
  if (p instanceof Response) return p;
  let body: { qty?: unknown; name?: unknown; inn?: unknown; kpp?: unknown } = {};
  try {
    const j = (await req.json()) as unknown;
    if (j && typeof j === "object") body = j as typeof body;
  } catch {
    body = {};
  }
  if (!isQty(body.qty)) return NextResponse.json({ error: "bad_qty" }, { status: 400, headers: NO_STORE });   // кривое число — отказ без счёта попыток
  const buyer = checkBuyer(body);
  if (!buyer.ok) return NextResponse.json({ error: buyer.error }, { status: 400, headers: NO_STORE });
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-topup:${p.id}`, limit: 5, windowSec: 600 }] });
  if (!rate.ok) return NextResponse.json({ error: "rate" }, { status: 429, headers: { ...NO_STORE, "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) } });
  const r = await requestTopup(p.id, p.staffId, body.qty, body);
  if (!r.ok) return NextResponse.json({ error: r.error }, { status: r.error === "not_found" ? 404 : r.error === "no_contract" ? 409 : 400, headers: NO_STORE });
  return NextResponse.json({ ok: true, id: r.id, nomer: r.nomer, qty: r.qty, sum: r.sum, unit: r.unit }, { headers: NO_STORE });
}
