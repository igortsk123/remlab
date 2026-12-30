import { NextResponse } from "next/server";
import { buildHealth, dbCheck, showcaseCheck, showcasePublicCheck, stendSignal } from "@/lib/health";

export const dynamic = "force-dynamic";

export async function GET() {
  const [db, showcase, showcasePublic, stend] = await Promise.all([dbCheck(), showcaseCheck(), showcasePublicCheck(), stendSignal()]);
  const h = buildHealth(new Date(), { db, showcase, showcasePublic });
  return NextResponse.json(stend ? { ...h, stend } : h, { status: h.ok ? 200 : 503, headers: { "Cache-Control": "no-store" } });
}
