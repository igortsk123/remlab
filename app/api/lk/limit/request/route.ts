// «Пополнить пакет» — заявка админу с расчётом `{ qty }`. Чужой Origin — 403; нет сессии — 401; частота — 5 заявок за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { partnerOfRequest } from "@/lib/lk/auth";
import { isQty, requestTopup } from "@/lib/lk/limit";
import { checkLimits } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  let qty: unknown = null;
  try {
    qty = ((await req.json()) as { qty?: unknown } | null)?.qty;
  } catch {
    qty = null;
  }
  if (!isQty(qty)) return NextResponse.json({ error: "bad_qty" }, { status: 400, headers: NO_STORE });   // кривое число — отказ без счёта попыток
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-topup:${p.id}`, limit: 5, windowSec: 600 }] });
  if (!rate.ok) return NextResponse.json({ error: "rate" }, { status: 429, headers: { ...NO_STORE, "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) } });
  const r = await requestTopup(p.id, p.staffId, qty);
  if (!r.ok) return NextResponse.json({ error: r.error }, { status: r.error === "bad_qty" ? 400 : 404, headers: NO_STORE });
  return NextResponse.json({ ok: true, qty: r.qty, sum: r.sum, unit: r.unit }, { headers: NO_STORE });
}
