// Экран «Лимит»: остаток, пакет, 14 дней, открытая заявка — только свой партнёр (из сессии). Нет сессии — 401. Почты и ключей в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";
import { lkLimit } from "@/lib/lk/limit";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const data = await lkLimit(p.id);
  if (!data) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  return NextResponse.json(data, { headers: NO_STORE });
}
