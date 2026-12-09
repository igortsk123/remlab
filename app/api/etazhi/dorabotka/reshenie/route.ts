import { dorabotkaReshenieIn } from "@/contracts/etazhi-dorabotka";
import { reshit } from "@/lib/etazhi/dorabotka";
import { dopusk } from "@/lib/etazhi/dorabotka-dostup";
import { foreignOrigin } from "@/lib/http/origin";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Решение человека по «Доработать» (тот же ключ `?o=` и выключатель, что у соседней ручки).
// POST {id, delo: "ostavit" | "otmenit", pered_novoj?} или {stranica, list, delo: "vernut", versiya} → {ok, tekushaya}.

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const denied = await dopusk(req);
  if (denied) return denied;
  const body = await parseBody(req, dorabotkaReshenieIn, 4 * 1024);
  if (body instanceof Response) return body;
  const r = await reshit(body);
  if (r.ok) return trialJson({ ok: true, tekushaya: r.tekushaya });
  return fail(r.error === "not_found" ? 404 : 409, r.error);
}
