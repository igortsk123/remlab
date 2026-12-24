// Кто вошёл: `{ partner: { id, name }, role }`; не вошёл — 401. Почты и ключей в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  return NextResponse.json({ partner: { id: p.id, name: p.name }, role: p.role }, { headers: { "Cache-Control": "no-store" } });
}
