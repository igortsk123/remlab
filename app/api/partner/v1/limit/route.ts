import type { PartnerLimitView } from "@/contracts/partner-api";
import { papiFail, papiJson, partnerOf } from "@/lib/partner-api/http";
import { limitView } from "@/lib/partner-api/limit";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Лимит генераций партнёра (план partner-api-01 v4 § «Ручки v1» п. 7): режим (тест / боевой), остаток, всего пополнено, в резерве.
// Бесплатного срока нет (TG 4851). Срок пакета — 12 месяцев с зачисления (п. 2.5.1 договора): `nextExpiry` — сколько планировок и когда сгорят.
export async function GET(req: Request): Promise<Response> {
  const who = await partnerOf(req, { readStopped: true });   // Р2 (директор 28.12): остановленная компания читает всё — остаток тоже; менять нельзя (403 company_stopped)
  if ("res" in who) return who.res;
  const v = await limitView(who.partner.partnerId);
  if (!v) return papiFail(404, "not_found");
  const view: PartnerLimitView = { mode: v.mode, remaining: v.remaining, total: v.total, reserved: v.reserved, nextExpiry: v.nextExpiry };
  return papiJson(view);
}
