import { dorabotkaRuchnaya } from "@/contracts/etazhi-dorabotka";
import { postavitRuchnuyu } from "@/lib/etazhi/dorabotka";
import { dopusk } from "@/lib/etazhi/dorabotka-dostup";
import { foreignOrigin } from "@/lib/http/origin";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Ручная правка комнаты на странице сотни (T-20261211-nazvanie-ploshchad, владелец TG 5237/5284): название и/или площадь — НОВАЯ версия листа сразу,
// без воркера и нейросети; прежняя версия цела, возврат — `…/reshenie` (`vernut`). Тот же вход, что у соседних ручек: выключатель ETAZHI_DORABOTKA,
// ключ владельца `?o=` (нет или чужой — 404 «нет такого»), свой источник запроса.
// POST {stranica, list, baza, komnata, name?, ploshchad?, drugie?, kak_bylo?, request_id} → {ok, id, versiya}; повтор того же request_id — 200 с тем же id.

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const denied = await dopusk(req);
  if (denied) return denied;
  const body = await parseBody(req, dorabotkaRuchnaya, 8 * 1024);
  if (body instanceof Response) return body;
  const r = await postavitRuchnuyu(body);
  if (r.ok) return trialJson({ ok: true, id: r.id, versiya: r.versiya }, r.povtor ? 200 : 201);
  const status = { unknown_page: 404, busy: 409, stale: 409, no_base: 404, net_komnaty: 404, net_izmeneniya: 422, net_pravki: 422 }[r.error];
  return fail(status, r.error);
}
