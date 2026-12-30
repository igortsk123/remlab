// «Проверка подключения» → «Загрузить планировку» (Z177-n43, только тест-сайт): тот же multipart (`file`, `externalRef`) — в POST /api/partner/v1/plans
// служебным ключом компании. Списание — как у любого POST /plans (резерв −1, возврат при отказе); повтор того же файла с тем же номером — тот же
// заказ (200), второго списания нет; другой файл с тем же номером — 422 `ref_conflict`. Ответ API — как есть.

import { POST as apiPlans } from "@/app/api/partner/v1/plans/route";
import { proverkaWho, viaPartnerApi } from "@/lib/lk/api-proverka";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  const who = await proverkaWho(req, { write: true });
  if (who instanceof Response) return who;
  const body = await req.arrayBuffer();
  return viaPartnerApi(who, req, "/api/partner/v1/plans", apiPlans, { method: "POST", body, contentType: req.headers.get("content-type") });
}
