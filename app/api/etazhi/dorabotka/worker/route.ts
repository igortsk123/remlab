import { dorabotkaWorkerIn } from "@/contracts/etazhi-dorabotka";
import { dorabotkaOn, vzyat, zakonchit } from "@/lib/etazhi/dorabotka";
import CFG from "@/lib/etazhi/dorabotka.json";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Воркер DEV «Доработать» (Bearer воркера пробы). GET — взять одно задание (null — пусто); POST — ответ: gotovo / otkaz / pozzhe.
// Выключено (ETAZHI_DORABOTKA≠1) — 404.

export async function GET(req: Request): Promise<Response> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const denied = workerGuard(req);
  if (denied) return denied;
  const z = await vzyat();
  return trialJson({
    ok: true,
    zadanie: z && { id: z.id, lease: z.lease, stranica: z.stranica, list: z.list, baza: z.baza, uroven: z.uroven, oblast: z.oblast, tekst: z.tekst },
  });
}

export async function POST(req: Request): Promise<Response> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const denied = workerGuard(req);
  if (denied) return denied;
  // план + result.json новой версии и той, что была до правки: каждый не больше plan_max_bytes, плюс запас на пометки; тур версии — до tur_max_bytes
  const body = await parseBody(req, dorabotkaWorkerIn, CFG.plan_max_bytes * 5 + CFG.tur_max_bytes);
  if (body instanceof Response) return body;
  return (await zakonchit(body)) ? trialJson({ ok: true }) : fail(409, "lease_lost");
}
