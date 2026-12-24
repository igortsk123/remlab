// Экран «Задания»: список своих заданий партнёра (статусы, срок тура, «Ваш номер»), страницы по 20, фильтр и поиск. Нет сессии — 401.
// Чужих заданий, файлов, ключей и текста объявления в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";
import { listPlans } from "@/lib/lk/plans";
import { parseQuery } from "@/lib/lk/plans-view";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const q = parseQuery(new URL(req.url).searchParams);
  return NextResponse.json(await listPlans(p.id, q), { headers: NO_STORE });
}
