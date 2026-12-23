import { papiFail, papiJson, partnerOf } from "@/lib/partner-api/http";
import { queuePing } from "@/lib/partner-api/proba";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { limitResponse } from "@/lib/ratelimit/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Пробное сообщение (П5, совет v4 § 7 «дошло обратно»): ставим партнёру сообщение `ping` на его адрес — тот же путь, подпись и повторы,
// что у прочих (`lib/partner-api/proba.ts` → очередь отправки). Ответ `202` с номером сообщения (это его `webhook-id`); адреса нет — 409.
// Не чаще 10 в час на партнёра.
export async function POST(req: Request): Promise<Response> {
  const who = await partnerOf(req);
  if ("res" in who) return who.res;
  const lim = await checkLimits(PRESETS.partnerPing(who.partner.partnerId));
  if (!lim.ok) return limitResponse(lim);
  const r = await queuePing(who.partner.partnerId);
  if (r === "no_webhook") return papiFail(409, "no_webhook");
  return papiJson({ eventId: r.eventId, type: "ping" }, 202);
}
