// Кто вошёл и что ему можно (Z177 зона А, просьба зоны И — kontrakt-i § 3): GET → `{ partner: {id, name}, staffId, role, canTry, canApi, readOnly, perms, home }` (`readOnly` — компания остановлена, только чтение).
// Права — `lib/access/roles.ts:permsOf` (те же, что проверяет сервер); `home` — куда вести после входа (агента — на /try). Нет входа — 401.

import { NextResponse } from "next/server";
import { actorFromRequest } from "@/lib/access/actor";
import { homeOf, permsOf } from "@/lib/access/roles";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const a = await actorFromRequest(req);
  const h = { "Cache-Control": "no-store" };
  if (!a) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: h });
  return NextResponse.json({ partner: { id: a.partnerId, name: a.partnerName }, staffId: a.staffId, role: a.role, canTry: a.canTry, canApi: a.canApi,
    readOnly: a.readOnly, perms: permsOf(a), home: homeOf(a) }, { headers: h });
}
