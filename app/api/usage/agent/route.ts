import { NextResponse } from "next/server";

import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { readLimited } from "@/lib/trial/http";
import { agentIn, recordAgent } from "@/lib/usage/buyer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Действия агента на странице задания (Z177, зона З): «ссылка скопирована», «редактор открыт». Ключ правки `k` — в теле (как у `rebuild-status`):
// чужой — 403, нет задания — 404, срок вышел — 410. Автор и компания берутся из задания на сервере; клиенту не верим.
export async function POST(req: Request): Promise<Response> {
  const limited = await guard(req, "pageEvent");
  if (limited) return limited;
  if (foreignOrigin(req)) return new Response(null, { status: 403 });
  const raw = await readLimited(req, 1024);
  if (raw === null) return new NextResponse(null, { status: 413 });
  let body: unknown = null;
  try { body = JSON.parse(raw); } catch { /* 400 ниже */ }
  const parsed = agentIn.safeParse(body);
  if (!parsed.success) return new NextResponse(null, { status: 400 });
  try {
    return new NextResponse(null, { status: await recordAgent(parsed.data) });
  } catch {
    return new NextResponse(null, { status: 204 }); // статистика не ломает страницу агента
  }
}
