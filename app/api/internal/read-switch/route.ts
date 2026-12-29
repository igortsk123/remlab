import { NextResponse } from "next/server";

import { safeEqual } from "@/lib/safe-equal";
import { getPaidRead, setPaidRead } from "@/lib/trial/read-switch";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z195-Э4: рубильник платного чтения на сервере. GET — состояние; POST {paidOff: boolean, reason?, by?} — выключить/включить. Снаружи Caddy отвечает 404; без INTERNAL_API_TOKEN — 403.
// Выключен → сервер учёта вызовов отвечает `api_off` и воркер дома, и запасной исполнитель вне дома (платный вызов не уходит). Подписка не затрагивается.
const denied = (req: Request): boolean => {
  const token = process.env.INTERNAL_API_TOKEN;
  return !token || !safeEqual(req.headers.get("x-internal-token") ?? "", token);
};

export async function GET(req: Request): Promise<Response> {
  if (denied(req)) return NextResponse.json({ ok: false }, { status: 403 });
  return NextResponse.json({ ok: true, ...(await getPaidRead()) }, { headers: { "cache-control": "no-store" } });
}

export async function POST(req: Request): Promise<Response> {
  if (denied(req)) return NextResponse.json({ ok: false }, { status: 403 });
  const body = (await req.json().catch(() => null)) as { paidOff?: unknown; reason?: unknown; by?: unknown } | null;
  if (!body || typeof body.paidOff !== "boolean") return NextResponse.json({ ok: false, error: "paidOff_boolean" }, { status: 400 });
  const str = (v: unknown) => (typeof v === "string" ? v : "");
  return NextResponse.json({ ok: true, ...(await setPaidRead(body.paidOff, str(body.reason), str(body.by) || "internal")) }, { headers: { "cache-control": "no-store" } });
}
