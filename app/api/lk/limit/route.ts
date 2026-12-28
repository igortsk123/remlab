// Экран «Лимит»: остаток, пакет, 14 дней, открытая заявка — только свой партнёр (из сессии). Нет сессии — 401. Почты и ключей в ответе нет.

import { NextResponse } from "next/server";
import { gate } from "@/lib/lk/gate";
import { lkLimit } from "@/lib/lk/limit";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request): Promise<Response> {
  const g = await gate(req, "lk-limit", 120, { perm: "finance.view", readStopped: true });   // Р2: остановленная компания читает; a6 C15: деньги — только с правом finance.view (агенту нет)
  if (g instanceof Response) return g;
  const p = { id: g.id };
  const data = await lkLimit(p.id);
  if (!data) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  return NextResponse.json(data, { headers: NO_STORE });
}
