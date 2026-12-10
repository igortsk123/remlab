import { dorabotkaPlan1In, dorabotkaSlug } from "@/contracts/etazhi-dorabotka";
import { dorabotkaOn, imenaPlan1, PLAN1_MAX, polozhitPlan1, znakomayaStranica } from "@/lib/etazhi/dorabotka";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Воркер DEV кладёт на сайт план и сборку листа версии 1 — их читает страница листа сотни (`GET /api/etazhi/dorabotka?…&plan=1`).
// Сайт на exit-fi, папки пачки на DEV и сайту не видны, поэтому план отдаёт воркер в своём конвейере (Bearer воркера пробы).
// GET ?stranica= — листы страницы, у которых файл уже есть (докладывать только недостающие); POST {stranica, list, plan, result} — положить файл.
// Выключено (ETAZHI_DORABOTKA≠1) — 404.

export async function GET(req: Request): Promise<Response> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const denied = workerGuard(req);
  if (denied) return denied;
  const stranica = new URL(req.url).searchParams.get("stranica") ?? "";
  if (!dorabotkaSlug.safeParse(stranica).success) return fail(400, "bad_request");
  if (!znakomayaStranica(stranica)) return fail(404, "unknown_page");
  return trialJson({ ok: true, est: await imenaPlan1(stranica) });
}

export async function POST(req: Request): Promise<Response> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, dorabotkaPlan1In, PLAN1_MAX + 4096);
  if (body instanceof Response) return body;
  const r = await polozhitPlan1(body);
  if (r === "ok") return trialJson({ ok: true });
  return fail({ unknown_page: 404, bad_form: 400, too_big: 413 }[r], r);
}
