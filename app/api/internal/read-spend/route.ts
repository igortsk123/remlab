import { NextResponse } from "next/server";

import { safeEqual } from "@/lib/safe-equal";
import { readSpend } from "@/lib/trial/read-spend";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z195-Э4: расходы на чтение планов за сутки (вызовы, деньги, по источнику) для строки «Статистика» бота Azure. Снаружи Caddy отвечает 404; без INTERNAL_API_TOKEN — 403. Только чтение.
export async function GET(req: Request): Promise<Response> {
  const token = process.env.INTERNAL_API_TOKEN;
  if (!token || !safeEqual(req.headers.get("x-internal-token") ?? "", token)) return NextResponse.json({ ok: false }, { status: 403 });
  return NextResponse.json({ ok: true, ...(await readSpend(24)) }, { headers: { "cache-control": "no-store" } });
}
