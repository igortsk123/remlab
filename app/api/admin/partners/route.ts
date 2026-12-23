// GET /api/admin/partners — список партнёров с остатком (кадр 8). Только владелец, вошедший в «Админ»; иначе «нет такой» (404), без намёка, что ручка есть.

import { isAdminRequest } from "@/lib/admin/session";
import { listPartners } from "@/lib/admin/partners";

export const dynamic = "force-dynamic";

const HEADERS = { "Cache-Control": "no-store" };

export async function GET(req: Request): Promise<Response> {
  if (!isAdminRequest(req)) return new Response("Not found", { status: 404, headers: HEADERS });
  try {
    return Response.json({ partners: await listPartners() }, { headers: HEADERS });
  } catch {
    return Response.json({ error: "server" }, { status: 500, headers: HEADERS });
  }
}
