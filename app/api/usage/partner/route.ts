import { NextResponse } from "next/server";

import { partnerOfRequest } from "@/lib/lk/auth";
import { guard } from "@/lib/ratelimit/http";
import { buildPartnerUsage, usageCsv } from "@/lib/usage/partner-report";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

// Отчёт использования для кабинета компании (Z177, зона З): компания и роль — из сессии кабинета; параметра «компания» нет. Только чтение.
// ?from=ГГГГ-ММ-ДД&to=…&agent=<номер сотрудника своей компании>&format=csv
export async function GET(req: Request): Promise<Response> {
  const limited = await guard(req, "partnerReport");
  if (limited) return limited;
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const q = new URL(req.url).searchParams;
  const out = await buildPartnerUsage({ partnerId: p.id, staffId: p.staffId, role: p.role }, { from: q.get("from"), to: q.get("to"), agent: q.get("agent") });
  if (q.get("format") === "csv") {
    return new Response(usageCsv(out), { headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="ispolzovanie.csv"' } });
  }
  return NextResponse.json(out, { headers: NO_STORE });
}
