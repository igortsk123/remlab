// Кто вошёл: `{ partner: { id, name } }`; не вошёл — 401. Ключа и почты в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  return NextResponse.json({ partner: { id: p.id, name: p.name } }, { headers: { "Cache-Control": "no-store" } });
}
