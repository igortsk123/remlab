import { TRIAL_KOMNATY_MAX_BYTES, trialWorkerKomnatyIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { acceptWorkerKomnaty } from "@/lib/trial/repo-komnaty";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /try С1 (план try-skvoznoy-02, Э2): воркер прочитал подписи и собрал таблицу комнат — задание встаёт ЖДАТЬ «Далее» человека
// (аренда снимается, попытка не тратится). Агент Этажей до «Далее» не зовётся. 409 — аренда потеряна.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialWorkerKomnatyIn, TRIAL_KOMNATY_MAX_BYTES);
  if (body instanceof Response) return body;
  const r = await acceptWorkerKomnaty(body, body.doc);
  return r.ok ? trialJson({ ok: true }) : fail(r.status, r.error);
}
