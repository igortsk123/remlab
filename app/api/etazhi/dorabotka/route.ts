import { dorabotkaIn, dorabotkaSlug } from "@/contracts/etazhi-dorabotka";
import { plan1, postavit, sostoyanieLista, svodkaStranicy, turIPravki, vid, zadanie, znakomayaStranica } from "@/lib/etazhi/dorabotka";
import { dopusk } from "@/lib/etazhi/dorabotka-dostup";
import { foreignOrigin } from "@/lib/http/origin";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Доработать» на этажах (план etazhi-dorabotka-01). ТОЛЬКО по ссылке владельца (`?o=`) и только при ETAZHI_DORABOTKA=1;
// иначе 404 как «нет такого». POST — поставить доработку {stranica, list, baza, uroven, oblast, tekst, request_id} → {id}.
// GET ?id= — состояние и итог одной доработки; GET ?stranica= — листы, где есть что показать; GET ?stranica=&list= — история листа,
// показанная версия и исчерпанный потолок; …&list=&plan=1 — план и сборка листа версии 1 (файл `plan1/`, только чтение; нет — 404 no_plan); …&list=&tur=1 — тур показанной версии (нет — 404 no_tur). Решения человека — соседняя ручка `reshenie`.

export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const denied = await dopusk(req);
  if (denied) return denied;
  const body = await parseBody(req, dorabotkaIn, 16 * 1024);
  if (body instanceof Response) return body;
  const r = await postavit(body);
  if (r.ok) return trialJson({ ok: true, id: r.id }, r.povtor ? 200 : 201);
  const status = { unknown_page: 404, busy: 409, stale: 409, limit_hour: 429, limit_day: 429 }[r.error];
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
  if (!stranica) return fail(400, "bad_request");
  if (!znakomayaStranica(stranica)) return fail(404, "unknown_page");       // на чужой странице кнопки быть не должно
  const list = p.get("list");
  if (list === null) return trialJson({ ok: true, listy: await svodkaStranicy(stranica) });
  if (!dorabotkaSlug.safeParse(list).success) return fail(400, "bad_request"); // имя листа идёт в имя файла
  if (p.get("plan") === "1") {                                                  // план версии 1 для страницы сотни: только чтение файла
    const plan = await plan1(stranica, list);
    return plan ? trialJson({ ok: true, ...plan }) : fail(404, "no_plan");
  }
  if (p.get("tur") === "1") {                                                   // тур показанной версии (страница сотни); версия 1 или тура нет — 404 no_tur, страница берёт свой файл
    const tur = await turIPravki(stranica, list);                               // `pravki` — ручные правки названий и площадей поверх тура (T-20261211-nazvanie-ploshchad)
    return tur ? trialJson({ ok: true, versiya: tur.versiya, ...(tur.tur ? { tur: tur.tur } : {}), ...(tur.pravki.length ? { pravki: tur.pravki } : {}) }) : fail(404, "no_tur");
  }
  return trialJson({ ok: true, ...(await sostoyanieLista(stranica, list)) });
}
