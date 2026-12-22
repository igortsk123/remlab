import { NextResponse } from "next/server";
import { buildHealth, dbCheck, showcaseCheck, showcasePublicCheck } from "@/lib/health";

export const dynamic = "force-dynamic";

export async function GET() {
  const [db, showcase, showcasePublic] = await Promise.all([dbCheck(), showcaseCheck(), showcasePublicCheck()]);
  const h = buildHealth(new Date(), { db, showcase, showcasePublic });
  return NextResponse.json(h, { status: h.ok ? 200 : 503, headers: { "Cache-Control": "no-store" } });
}
