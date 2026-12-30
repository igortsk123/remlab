// «Проверка подключения» → «Статус» (Z177-n43, только тест-сайт): GET /api/partner/v1/plans/{id} служебным ключом компании (`?id=`). Ответ API — как есть
// (статус, причина отказа, `tourUrl` у готового). Чужое задание API не отдаёт (404) — компания та, от чьего имени проверяют.

import { GET as apiPlan } from "@/app/api/partner/v1/plans/[id]/route";
import { proverkaWho, viaPartnerApi } from "@/lib/lk/api-proverka";
import { json } from "@/lib/lk/gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const who = await proverkaWho(req);
  if (who instanceof Response) return who;
  const id = new URL(req.url).searchParams.get("id") ?? "";
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(id)) return json({ error: "bad_id" }, 400);
  return viaPartnerApi(who, req, `/api/partner/v1/plans/${id}`, (r) => apiPlan(r, { params: Promise.resolve({ id }) }));
}
