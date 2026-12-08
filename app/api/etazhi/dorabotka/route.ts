import { dorabotkaIn } from "@/contracts/etazhi-dorabotka";
import { dorabotkaOn, istoriya, postavit, vid, zadanie } from "@/lib/etazhi/dorabotka";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Доработать» на этажах (план etazhi-dorabotka-01). ТОЛЬКО по ссылке владельца (`?o=`) и только при ETAZHI_DORABOTKA=1;
// иначе 404 как «нет такого». POST — поставить доработку {stranica, list, baza, uroven, oblast, tekst, request_id} → {id}.
// GET ?id= — состояние и итог одной доработки; GET ?stranica=&list= — история листа.

async function dopusk(req: Request): Promise<Response | null> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  return isOwnerRequest(req) ? null : fail(404, "not_found");
}

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const denied = await dopusk(req);
  if (denied) return denied;
  const body = await parseBody(req, dorabotkaIn, 16 * 1024);
  if (body instanceof Response) return body;
  const r = await postavit(body);
  if (r.ok) return trialJson({ ok: true, id: r.id }, r.povtor ? 200 : 201);
  const status = { unknown_page: 404, busy: 409, limit_hour: 429, limit_day: 429 }[r.error];
  return fail(status, r.error);
}

export async function GET(req: Request): Promise<Response> {
  const denied = await dopusk(req);
  if (denied) return denied;
  const p = new URL(req.url).searchParams;
  const id = p.get("id");
  if (id !== null) {
    const z = await zadanie(id);
    return z ? trialJson({ ok: true, zadanie: vid(z) }) : fail(404, "not_found");
  }
  const stranica = p.get("stranica");
  const list = p.get("list");
  if (!stranica || !list) return fail(400, "bad_request");
  return trialJson({ ok: true, istoriya: await istoriya(stranica, list) });
}
