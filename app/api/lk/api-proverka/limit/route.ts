// «Проверка подключения» → «Остаток» (Z177-n43, только тест-сайт): GET /api/partner/v1/limit служебным ключом компании. Ответ API — как есть.
// Выключено (`LK_API_PROVERKA` не 1) — 404; кто может — `lib/lk/api-proverka.ts:proverkaWho`.

import { GET as apiLimit } from "@/app/api/partner/v1/limit/route";
import { proverkaWho, viaPartnerApi } from "@/lib/lk/api-proverka";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const who = await proverkaWho(req);
  if (who instanceof Response) return who;
  return viaPartnerApi(who, req, "/api/partner/v1/limit", apiLimit);
}
